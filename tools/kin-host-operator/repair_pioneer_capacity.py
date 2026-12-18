#!/usr/bin/env python3
"""Fingerprint-bound capacity repair. Run as root; preserve every receipt.
The embedded reviewed source diff is compressed only to fit the courier.
No ledger rows, tunnel policy, credentials or command limits are changed.
"""
import base64, fcntl, hashlib, json, os, shutil, sqlite3, subprocess, tempfile, zlib
from pathlib import Path

PATCH = json.loads(zlib.decompress(base64.b64decode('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')))
ROOTS = tuple(Path('/opt') / p / 'component' for p in ('kin-host-operator', 'kin-host-operator-shell'))
DB = Path('/var/lib/kin-host-operator/identity-state/jobs.sqlite3')
BACKUPS = Path('/var/lib/kin-host-operator/rollback')
UNITS = ('kin-host-operator.socket', 'kin-host-operator.service')
LOCK = '/run/kin-host-capacity-repair.lock'
SOURCE_UID = 0

def sha(data):
    return hashlib.sha256(data).hexdigest()

def ctl(action, check=True):
    groups = [(u,) for u in UNITS] if action == 'is-active' else [UNITS]
    for group in groups:
        result = subprocess.run(['systemctl', action, *group], check=check,
                                timeout=30, capture_output=True)
    return result.returncode

def records(terminal=True):
    with sqlite3.connect('file:' + str(DB) + '?mode=ro', uri=True) as db:
        if terminal and db.execute("SELECT 1 FROM jobs WHERE state IN ('running','unknown') LIMIT 1").fetchone():
            raise RuntimeError('Active or uncertain job; repair stopped.')
        return {r[0]: r for r in db.execute('SELECT * FROM jobs ORDER BY job_id')}

def write(path, data):
    info = path.stat()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.repair-')
    try:
        with os.fdopen(fd, 'wb') as f:
            os.fchmod(f.fileno(), info.st_mode & 0o777)
            os.fchown(f.fileno(), info.st_uid, info.st_gid)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def main():
    if os.geteuid() != 0:
        raise SystemExit('Run with sudo python3.')
    os.umask(0o077)
    lock = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        repair()
    finally:
        os.close(lock)

def repair():
    old, new = {}, {}
    for root in ROOTS:
        for name, patch in PATCH.items():
            p = root / name
            if p.is_symlink() or p.stat().st_uid != SOURCE_UID:
                raise RuntimeError('Unexpected source ownership or symlink.')
            old[p] = p.read_bytes()
            if sha(old[p]) == patch['after']:
                new[p] = old[p]
                continue
            if sha(old[p]) != patch['before']:
                raise RuntimeError('Installed source differs from reviewed fingerprint.')
            text = old[p].decode()
            for before, after in patch['patches']:
                if text.count(before) != 1:
                    raise RuntimeError('Patch context mismatch.')
                text = text.replace(before, after, 1)
            new[p] = text.encode()
            if sha(new[p]) != patch['after']:
                raise RuntimeError('Patched fingerprint mismatch.')
            compile(text, str(p), 'exec')
    if old == new:
        print('Capacity repair source already installed; verify through MCP.')
        return
    before = records()
    if len(before) < 128:
        raise RuntimeError('Expected the full 128-receipt ledger; no changes made.')
    backup = Path(tempfile.mkdtemp(prefix='receipt-capacity.', dir=BACKUPS))
    for i, p in enumerate(old):
        shutil.copy2(p, backup / ('source-' + str(i) + '.py'))
    try:
        ctl('stop')
        if records() != before:
            raise RuntimeError('Ledger changed before repair.')
        with sqlite3.connect('file:' + str(DB) + '?mode=ro', uri=True) as src:
            with sqlite3.connect(backup / 'jobs.sqlite3') as dst:
                src.backup(dst)
        for p in new:
            write(p, new[p])
        ctl('start')
        ctl('is-active')
        after = records(terminal=False)
        if any(after.get(k) != v for k, v in before.items()):
            raise RuntimeError('Existing receipt data changed.')
    except BaseException:
        print('Repair failed; restoring source. Backup:', backup)
        ctl('stop', check=False)
        for p in old:
            write(p, old[p])
        ctl('start', check=False)
        raise
    print('Repaired source; services active;', len(before), 'original receipts unchanged.')
    print('Source and SQLite backup:', backup)
    print('Next: verify kin_host_status and a fresh command through authenticated MCP.')

if __name__ == '__main__':
    main()
