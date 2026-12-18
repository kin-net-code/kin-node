import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import repair_pioneer_template as installer


class PioneerRepairTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.roots = (self.root / 'first', self.root / 'second')
        self.db = self.root / 'jobs.sqlite3'
        self.backups = self.root / 'rollback'
        self.old = b'VALUE = "old"\n'
        self.new = b'VALUE = "new"\n'
        self.payload = {'operator_core.py': {
            'content': self.new.decode(),
            'sha256': hashlib.sha256(self.new).hexdigest(),
            'accepted_sha256': [hashlib.sha256(self.old).hexdigest()],
        }}
        for root in self.roots:
            root.mkdir()
            (root / 'operator_core.py').write_bytes(self.old)
        with sqlite3.connect(self.db) as db:
            db.execute('CREATE TABLE jobs (job_id TEXT PRIMARY KEY, state TEXT, output TEXT)')
            db.execute('INSERT INTO jobs VALUES (?,?,?)', ('original', 'succeeded', 'kept'))
        self.patches = [patch.object(installer, 'ROOTS', self.roots),
                        patch.object(installer, 'DB', self.db),
                        patch.object(installer, 'BACKUPS', self.backups),
                        patch.object(installer, 'SOURCE_UID', os.geteuid()),
                        patch.object(installer, 'transport_plan', return_value=({}, {}, None, None)),
                        patch.object(installer, 'replacements', return_value=self.payload)]
        for item in self.patches:
            item.start()
        self.addCleanup(self.temporary.cleanup)
        for item in self.patches:
            self.addCleanup(item.stop)

    def rows(self):
        with sqlite3.connect(self.db) as db:
            return db.execute('SELECT * FROM jobs ORDER BY job_id').fetchall()

    def test_updates_both_sources_preserves_receipts_and_takes_consistent_backup(self):
        with patch.object(installer, 'ctl') as ctl:
            installer.repair()
        self.assertEqual([call.args[0] for call in ctl.call_args_list],
                         ['stop', 'start', 'is-active'])
        self.assertEqual(self.rows(), [('original', 'succeeded', 'kept')])
        for root in self.roots:
            self.assertEqual((root / 'operator_core.py').read_bytes(), self.new)
        backup, = self.backups.iterdir()
        with sqlite3.connect(backup / 'jobs.sqlite3') as db:
            self.assertEqual(db.execute('SELECT * FROM jobs').fetchall(), self.rows())
        self.assertTrue((backup / 'sources.json').is_file())
        with patch.object(installer, 'ctl') as ctl:
            installer.repair()
        ctl.assert_called_once_with('is-active')

    def test_unrecognized_source_does_not_stop_service_or_change_ledger(self):
        path = self.roots[0] / 'operator_core.py'
        path.write_text('VALUE = "unreviewed"\n')
        with patch.object(installer, 'ctl') as ctl, self.assertRaises(RuntimeError):
            installer.repair()
        ctl.assert_not_called()
        self.assertIn('unreviewed', path.read_text())
        self.assertFalse(self.backups.exists())
        self.assertEqual(self.rows(), [('original', 'succeeded', 'kept')])

    def test_active_work_refuses_before_service_changes(self):
        for state in ('running',):
            with self.subTest(state=state):
                with sqlite3.connect(self.db) as db:
                    db.execute('UPDATE jobs SET state=?', (state,))
                with patch.object(installer, 'ctl') as ctl, self.assertRaises(RuntimeError):
                    installer.repair()
                ctl.assert_not_called()
                self.assertFalse(self.backups.exists())

    def test_unknown_receipts_survive_upgrade_for_explicit_api_reconciliation(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE jobs SET state='unknown'")
        with patch.object(installer, 'ctl'):
            installer.repair()
        self.assertEqual(self.rows(), [('original', 'unknown', 'kept')])

    def test_failed_start_rolls_back_source_but_never_overwrites_new_receipt(self):
        starts = 0
        def ctl(action, check=True):
            nonlocal starts
            if action == 'start':
                starts += 1
                if starts == 1:
                    with sqlite3.connect(self.db) as db:
                        db.execute('INSERT INTO jobs VALUES (?,?,?)',
                                   ('newly-admitted', 'succeeded', 'also-kept'))
                    raise RuntimeError('synthetic startup failure')
        with patch.object(installer, 'ctl', side_effect=ctl), self.assertRaises(RuntimeError):
            installer.repair()
        self.assertEqual(starts, 2)
        for root in self.roots:
            self.assertEqual((root / 'operator_core.py').read_bytes(), self.old)
        self.assertEqual(self.rows(), [('newly-admitted', 'succeeded', 'also-kept'),
                                       ('original', 'succeeded', 'kept')])

    def test_each_unit_must_be_active(self):
        def systemctl(argv, **kwargs):
            if argv[-1] == installer.UNITS[1]:
                raise subprocess.CalledProcessError(3, argv)
            return subprocess.CompletedProcess(argv, 0)
        with patch.object(installer.subprocess, 'run', side_effect=systemctl) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                installer.ctl('is-active')
        self.assertEqual([call.args[0] for call in run.call_args_list],
                         [['systemctl', 'is-active', unit] for unit in installer.UNITS])

    def test_rollback_restores_visibility_of_receipts_archived_after_startup(self):
        starts = 0
        def ctl(action, check=True):
            nonlocal starts
            if action == 'start':
                starts += 1
                if starts == 1:
                    with sqlite3.connect(self.db) as db:
                        db.execute('CREATE TABLE archived_jobs AS SELECT * FROM jobs')
                        db.execute('DELETE FROM jobs')
                    raise RuntimeError('synthetic failure after archival')
        with patch.object(installer, 'ctl', side_effect=ctl), self.assertRaises(RuntimeError):
            installer.repair()
        self.assertEqual(self.rows(), [('original', 'succeeded', 'kept')])
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM archived_jobs').fetchone()[0], 0)
        for root in self.roots:
            self.assertEqual((root / 'operator_core.py').read_bytes(), self.old)

    def test_newly_admitted_receipt_after_startup_is_preserved(self):
        def ctl(action, check=True):
            if action == 'start':
                with sqlite3.connect(self.db) as db:
                    db.execute('INSERT INTO jobs VALUES (?,?,?)',
                               ('newly-admitted', 'running', ''))
        with patch.object(installer, 'ctl', side_effect=ctl):
            installer.repair()
        self.assertEqual(self.rows(), [('newly-admitted', 'running', ''),
                                       ('original', 'succeeded', 'kept')])

    def test_generated_installer_embeds_exact_current_core_and_adapter(self):
        import importlib.util
        source = Path(__file__).with_name('repair_pioneer_capacity.py')
        spec = importlib.util.spec_from_file_location('generated_recovery_installer', source)
        generated = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generated)
        for name, item in generated.replacements().items():
            expected = source.with_name(name).read_bytes()
            self.assertEqual(item['content'].encode(), expected)
            self.assertEqual(item['sha256'], hashlib.sha256(expected).hexdigest())


class TransportInstallationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.old = b'VALUE = "old"\n'
        self.new = b'VALUE = "new"\n'
        self.bridge = self.root / 'bridge_server.py'
        self.bridge.write_bytes(self.old)
        self.bridge.chmod(0o644)
        self.owner = SimpleNamespace(pw_name='synthetic-owner', pw_uid=os.geteuid(),
                                     pw_dir=str(self.root / 'owner'))
        gateway = Path(self.owner.pw_dir) / 'kin-access' / 'mcp_server.py'
        gateway.parent.mkdir(parents=True)
        gateway.write_text('TOOLS.extend(HOST_TOOLS)\n')
        self.spec = {
            'required_source_files': [],
            'bridge': {'path': str(self.bridge), 'expected_owner_uid': os.geteuid(),
                       'expected_owner_gid': os.getegid(), 'expected_mode': 0o644,
                       'before_sha256': hashlib.sha256(self.old).hexdigest(),
                       'after_sha256': hashlib.sha256(self.new).hexdigest(),
                       'replacement_utf8': self.new.decode()},
            'gateway': {'gateway_relative_path': 'kin-access/mcp_server.py',
                        'required_source_fragments': ['TOOLS.extend(HOST_TOOLS)'],
                        'reload_user_unit': 'synthetic-gateway.service'},
        }
        for item in (patch.object(installer, 'payload', return_value={'transport': self.spec}),
                     patch.object(installer.pwd, 'getpwall', return_value=[self.owner])):
            item.start()
            self.addCleanup(item.stop)

    def test_recognized_transport_is_planned_without_execution(self):
        with patch.object(installer.subprocess, 'run') as run:
            old, new, gateway, error = installer.transport_plan()
        run.assert_not_called()
        self.assertEqual(old, {self.bridge: self.old})
        self.assertEqual(new, {self.bridge: self.new})
        self.assertEqual(gateway, ('synthetic-owner', os.geteuid(), 'synthetic-gateway.service'))
        self.assertIsNone(error)
        self.assertEqual(self.bridge.read_bytes(), self.old)

    def test_transport_drift_skips_optional_update(self):
        self.bridge.write_text('VALUE = "unrecognized"\n')
        old, new, gateway, error = installer.transport_plan()
        self.assertEqual((old, new, gateway), ({}, {}, None))
        self.assertEqual(error, 'RuntimeError')

    def test_ambiguous_gateway_owner_is_not_selected(self):
        with patch.object(installer.pwd, 'getpwall', return_value=[self.owner, self.owner]):
            old, new, gateway, error = installer.transport_plan()
        self.assertEqual((old, new, gateway), ({}, {}, None))
        self.assertEqual(error, 'RuntimeError')

    def test_reload_uses_resolved_owner_and_checks_service(self):
        with patch.object(installer.subprocess, 'run') as run:
            self.assertTrue(installer.reload_gateway(('synthetic-owner', 12345, 'synthetic-gateway.service')))
        self.assertEqual(len(run.call_args_list), 2)
        self.assertEqual(run.call_args_list[0].args[0][:4], ['runuser', '-u', 'synthetic-owner', '--'])
        self.assertIn('XDG_RUNTIME_DIR=/run/user/12345', run.call_args_list[0].args[0])
        self.assertEqual(run.call_args_list[1].args[0][-2:], ['is-active', 'synthetic-gateway.service'])

    def test_reload_failure_is_reported_without_rolling_back_core(self):
        with patch.object(installer.subprocess, 'run', side_effect=subprocess.TimeoutExpired('synthetic', 30)):
            self.assertFalse(installer.reload_gateway(('synthetic-owner', 12345, 'synthetic-gateway.service')))


if __name__ == '__main__':
    unittest.main()
