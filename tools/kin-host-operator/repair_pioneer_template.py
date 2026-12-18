#!/usr/bin/env python3
"""Install the reviewed Pioneer recovery core and preserve existing receipts.

Run through the owner's local sudo route. Gateway exposure is checked separately.
The compressed source is reviewed installation data, not a courier grant.
"""
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import shutil
import sqlite3
import subprocess
import tempfile
import zlib

PAYLOAD_B64 = 'REPLACE_WITH_REVIEWED_RECOVERY_PAYLOAD'
ROOTS = tuple(Path('/opt') / p / 'component'
              for p in ('kin-host-operator', 'kin-host-operator-shell'))
DB = Path('/var/lib/kin-host-operator/identity-state/jobs.sqlite3')
BACKUPS = Path('/var/lib/kin-host-operator/rollback')
UNITS = ('kin-host-operator.socket', 'kin-host-operator.service')
LOCK = '/run/kin-host-capacity-repair.lock'
SOURCE_UID = 0

def sha(data):
    return hashlib.sha256(data).hexdigest()

def payload():
    if PAYLOAD_B64 == 'REPLACE_' + 'WITH_REVIEWED_RECOVERY_PAYLOAD':
        raise RuntimeError('Build the reviewed installer first.')
    return json.loads(zlib.decompress(base64.b64decode(PAYLOAD_B64)))

def replacements():
    return payload()['components']

def checked_source(item, hashes):
    path = Path(item['path'])
    info = path.lstat()
    if (path.is_symlink() or not path.is_file()
            or info.st_uid != item['expected_owner_uid']
            or info.st_gid != item['expected_owner_gid']
            or info.st_mode & 0o777 != item['expected_mode']):
        raise RuntimeError('Transport source ownership or mode differs.')
    data = path.read_bytes()
    if sha(data) not in hashes:
        raise RuntimeError('Transport source fingerprint differs.')
    return path, data

def find_gateway(spec):
    relative = Path(spec['gateway_relative_path'])
    if relative.is_absolute() or '..' in relative.parts:
        raise RuntimeError('Gateway path must be relative to its existing owner home.')
    matches = []
    for owner in pwd.getpwall():
        path = Path(owner.pw_dir) / relative
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_uid != owner.pw_uid:
                continue
            text = path.read_text()
        except (OSError, UnicodeError):
            continue
        if all(fragment in text for fragment in spec['required_source_fragments']):
            matches.append((owner.pw_name, owner.pw_uid, spec['reload_user_unit']))
    if len(matches) != 1:
        raise RuntimeError('A unique existing dynamic gateway was not found.')
    return matches[0]

def transport_plan():
    """Optional recognized bridge update; drift must not undo core recovery."""
    try:
        spec = payload()['transport']
        for item in spec['required_source_files']:
            checked_source(item, (item['sha256'],))
        bridge = spec['bridge']
        path, old = checked_source(bridge, (bridge['before_sha256'], bridge['after_sha256']))
        new = bridge['replacement_utf8'].encode()
        if sha(new) != bridge['after_sha256']:
            raise RuntimeError('Replacement bridge fingerprint mismatch.')
        compile(new, str(path), 'exec')
        gateway = find_gateway(spec['gateway'])
        return {path: old}, {path: new}, gateway, None
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        return {}, {}, None, type(exc).__name__

def reload_gateway(gateway):
    if gateway is None:
        print('Gateway recovery controls remain pending installed-source verification.')
        return False
    username, uid, unit = gateway
    prefix = ['runuser', '-u', username, '--', 'env',
              'XDG_RUNTIME_DIR=/run/user/' + str(uid),
              'DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/' + str(uid) + '/bus',
              'systemctl', '--user']
    try:
        for action in ('restart', 'is-active'):
            subprocess.run([*prefix, action, unit], check=True, timeout=30,
                           capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        print('Core restored; gateway reload needs follow-up:', type(exc).__name__)
        return False
    print('Gateway restarted. Refresh connector metadata if force/clear are not advertised.')
    return True

def ctl(action, check=True):
    groups = [(unit,) for unit in UNITS] if action == 'is-active' else [UNITS]
    for group in groups:
        result = subprocess.run(['systemctl', action, *group], check=check,
                                timeout=30, capture_output=True)
    return result.returncode

def records(terminal=True):
    with sqlite3.connect('file:' + str(DB) + '?mode=ro', uri=True) as db:
        if terminal and db.execute(
                "SELECT 1 FROM jobs WHERE state='running' LIMIT 1"
        ).fetchone():
            raise RuntimeError('Active job; installation stopped.')
        return {row[0]: row for row in db.execute('SELECT * FROM jobs ORDER BY job_id')}

def restore_legacy_receipt_visibility():
    """Preserve deduplication if old source is restored after clear was used."""
    with sqlite3.connect(DB) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='archived_jobs'").fetchone():
            db.execute('INSERT INTO jobs SELECT * FROM archived_jobs')
            db.execute('DELETE FROM archived_jobs')
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_admin'").fetchone():
                db.execute('UPDATE job_admin SET archived_at=NULL WHERE archived_at IS NOT NULL')

def write(path, data):
    info = path.stat()
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.repair-')
    try:
        with os.fdopen(fd, 'wb') as stream:
            os.fchmod(stream.fileno(), info.st_mode & 0o777)
            os.fchown(stream.fileno(), info.st_uid, info.st_gid)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def repair():
    old, new = {}, {}
    for root in ROOTS:
        for name, item in replacements().items():
            path = root / name
            if path.is_symlink() or path.stat().st_uid != SOURCE_UID:
                raise RuntimeError('Unexpected source ownership or symlink.')
            old[path] = path.read_bytes()
            new[path] = item['content'].encode()
            if sha(new[path]) != item['sha256']:
                raise RuntimeError('Replacement fingerprint mismatch.')
            if sha(old[path]) not in item['accepted_sha256'] + [item['sha256']]:
                raise RuntimeError('Installed source differs from reviewed fingerprints.')
            compile(new[path], str(path), 'exec')
    transport_old, transport_new, gateway, transport_error = transport_plan()
    old.update(transport_old)
    new.update(transport_new)
    if transport_error:
        print('Optional transport update deferred:', transport_error)
    if old == new:
        ctl('is-active')
        reload_gateway(gateway)
        print('Recovery core already installed; services active. Verify API exposure through MCP.')
        return
    before = records()
    BACKUPS.mkdir(mode=0o700, parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix='operator-recovery.', dir=BACKUPS))
    for number, path in enumerate(old):
        shutil.copy2(path, backup / ('source-' + str(number) + '.py'))
    (backup / 'sources.json').write_text(json.dumps(
        {str(number): str(path) for number, path in enumerate(old)}, indent=2) + '\n')
    try:
        ctl('stop')
        if records() != before:
            raise RuntimeError('Ledger changed before installation.')
        with sqlite3.connect('file:' + str(DB) + '?mode=ro', uri=True) as source:
            with sqlite3.connect(backup / 'jobs.sqlite3') as destination:
                source.backup(destination)
        for path in new:
            write(path, new[path])
        ctl('start')
        ctl('is-active')
        after = records(terminal=False)
        if any(after.get(key) != value for key, value in before.items()):
            raise RuntimeError('Existing receipt data changed.')
    except BaseException:
        print('Installation failed; restoring source. Backup:', backup)
        ctl('stop', check=False)
        restore_legacy_receipt_visibility()
        for path in old:
            write(path, old[path])
        # Never restore an old DB over receipts accepted after startup.
        ctl('start', check=False)
        raise
    print('Recovery core installed; services active;', len(before), 'original receipts unchanged.')
    print('Source and SQLite backup:', backup)
    reload_gateway(gateway)
    print('Next: verify a fresh MCP command and advertised force/clear controls.')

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

if __name__ == '__main__':
    main()
