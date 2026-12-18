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

PAYLOAD_B64 = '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'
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
