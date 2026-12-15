"""Single-job SQLite outbox experiment; trusted service integration required.

One owner, reserved job, subscription and terminal receipt per private DB.
No network, scheduler, authentication implementation or MCP handlers here.
"""
import hashlib
import json
import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime

TTL = 900
MAX_ATTEMPTS = 3
BACKOFF = (5, 15, 30)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def valid_event(job, event_id, body):
    if type(body) is not bytes or not 0 < len(body) <= 4096:
        return False
    expected = "evt_" + hashlib.sha256(json.dumps(["kin.job.finished",job],separators=(",", ":")).encode()).hexdigest()
    try:
        event = json.loads(body, object_pairs_hook=unique_pairs)
        if type(event) is not dict or set(event) != {"eventId","name","timestamp","cursor","data"}:
            return False
        data = event["data"]
        stamp = datetime.fromisoformat(event["timestamp"])
        return (event_id == expected == event["eventId"] and event["name"] == "kin.job.finished"
                and stamp.utcoffset() is not None and event["cursor"] is None
                and type(data) is dict and set(data) == {"job_id","state"}
                and data["job_id"] == job and data["state"] in ("completed","failed","cancelled","expired"))
    except (ValueError,TypeError,RecursionError,OverflowError):
        return False


class Trial:
    def __init__(self, directory, owner, job, authorized, now):
        root = Path(directory)
        root.mkdir(mode=0o700, exist_ok=True)
        st = root.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise PermissionError("private state directory required")
        self.path = root / "trial.sqlite3"
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077 or st.st_nlink != 1:
                raise PermissionError("private state file required")
        finally:
            os.close(fd)
        self.owner, self.job, self.authorized, self.now = owner, job, authorized, now
        with self.tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS trial (one INTEGER PRIMARY KEY CHECK(one=1), owner TEXT NOT NULL, job TEXT NOT NULL, sid TEXT, url TEXT, key BLOB, expires INTEGER, revoked INTEGER NOT NULL DEFAULT 0, event_id TEXT, body BLOB, attempts INTEGER NOT NULL DEFAULT 0, due INTEGER, outcome TEXT)")
            db.execute("INSERT OR IGNORE INTO trial(one,owner,job) VALUES(1,?,?)", (owner,job))
            row = self.row(db)
            if (row['owner'],row['job']) != (owner,job):
                raise PermissionError("trial identity mismatch")

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, timeout=2)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def row(db):
        return db.execute("SELECT * FROM trial WHERE one=1").fetchone()

    def allowed(self, principal):
        if principal != self.owner:
            return False
        try:
            return self.authorized(principal, self.job) is True
        except Exception:
            return False

    @staticmethod
    def revoke(db):
        db.execute("UPDATE trial SET revoked=1,url=NULL,key=NULL,outcome=CASE WHEN outcome='acknowledged' THEN outcome ELSE 'revoked' END WHERE one=1")

    def active(self, db, row):
        if row['revoked'] or not row['sid']:
            return False
        if self.now() >= row['expires'] or not self.allowed(self.owner):
            self.revoke(db)
            return False
        return True

    def subscribe(self, principal, sub, verify):
        """sub is a validated events.Candidate; verify is trusted bounded challenge transport."""
        if principal != sub.principal or sub.job_id != self.job or not self.allowed(principal):
            return None
        with self.tx() as db:
            row = self.row(db)
            if row['revoked'] or (row['sid'] and row['sid'] != sub.id):
                return None
            if row['sid'] and not self.active(db,row):
                return None
            start = self.now()
            if verify(sub) is not True or not self.allowed(principal) or self.now() >= start+TTL:
                return None
            expires = start+TTL if not row['sid'] else row['expires']
            if self.now() >= expires:
                self.revoke(db)
                return None
            db.execute("UPDATE trial SET sid=?,url=?,key=?,expires=? WHERE one=1", (sub.id,sub.url,sub.key,expires))
            return expires

    def unsubscribe(self, principal, sid):
        with self.tx() as db:
            row = self.row(db)
            if principal != self.owner or not row['sid'] or row['sid'] != sid:
                return False
            self.revoke(db)
            return True

    def queue(self, job, event_id, body):
        """Trusted terminal-receipt hook only; event bytes built once by events.terminal_event."""
        if job != self.job or not valid_event(job,event_id,body):
            return False
        with self.tx() as db:
            row = self.row(db)
            if not self.active(db,row):
                return False
            if row['event_id']:
                return row['event_id'] == event_id and row['body'] == body
            db.execute("UPDATE trial SET event_id=?,body=?,due=?,outcome='pending' WHERE one=1", (event_id,body,self.now()))
            return True

    def deliver(self, send):
        """Trusted send(url,key,sid,id,body) signs fresh and returns classified outcome.

        Reserve an attempt durably before any send. A crash can consume an
        attempt or duplicate a delivery; IDs/bytes stay stable. Hold the DB
        write lock during the bounded send to serialize unsubscribe and sends.
        """
        with self.tx() as db:
            row = self.row(db)
            if not self.active(db,row) or row['outcome'] != 'pending' or self.now() < row['due']:
                return 'idle'
            if row['attempts'] >= MAX_ATTEMPTS:
                db.execute("UPDATE trial SET outcome='exhausted' WHERE one=1")
                return 'exhausted'
            attempt = row['attempts']+1
            db.execute("UPDATE trial SET attempts=?,due=? WHERE one=1", (attempt,self.now()+BACKOFF[attempt-1]))
        with self.tx() as db:
            row = self.row(db)
            if not self.active(db,row) or row['outcome'] != 'pending' or row['attempts'] != attempt:
                return 'idle'
            try:
                result = send(row['url'],row['key'],row['sid'],row['event_id'],row['body'])
            except Exception:
                result = 'retry'
            if result == 'revoke':
                self.revoke(db)
                return 'revoked'
            outcome = ('pending' if attempt < MAX_ATTEMPTS else 'exhausted') if result == 'retry' else ('acknowledged' if result == 'acknowledged' else 'stopped')
            db.execute("UPDATE trial SET outcome=? WHERE one=1", (outcome,))
            return outcome
