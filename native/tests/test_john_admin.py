"""Check the independently installed frozen policy without invoking real services."""

import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

NATIVE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NATIVE / 'admin'))
sys.path.insert(0, str(NATIVE / 'plugins'))
import john_admin as admin
from john.frozen import FROZEN_PATTERNS


class AdminTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / 'releases' / 'example'
        reference = patch.object(admin, 'BASELINE', self.root / 'reference')
        reference.start()
        self.addCleanup(reference.stop)
        for name in admin.FROZEN:
            for base in (admin.BASELINE, self.repo):
                (base / name).parent.mkdir(parents=True, exist_ok=True)
                (base / name).write_text(name)
        (self.repo / 'native/plugins/john').mkdir(parents=True, exist_ok=True)

    def test_independent_policy_matches_frozen_personality_and_installed_units(self):
        self.assertEqual(set(admin.FROZEN), FROZEN_PATTERNS)
        self.assertEqual(len(admin.FROZEN), 1)
        self.assertEqual(admin.FROZEN, ('native/host/PERSONALITY.md',))
        for name in admin.UNITS:
            self.assertTrue((NATIVE / 'host' / (name + '.service')).is_file())
        self.assertIn('ExecStartPre=/usr/bin/python3 -I /usr/local/bin/john-admin verify',
                      (NATIVE / 'admin/john-frozen.conf').read_text())
        with patch.object(admin, '_trusted'):
            self.assertEqual(admin.dispatch(self.root, ['check', str(self.repo)], 1001), 0)
            for name in admin.FROZEN:
                with self.subTest(name=name), self.assertRaises(ValueError):
                    (self.repo / name).write_text(name + '\n')
                    admin.check(self.repo)
                (self.repo / name).write_text(name)

    def test_invalid_reference_permissions_or_ownership_fail_closed(self):
        for uid, mode in [(1001, stat.S_IFREG | 0o440), (0, stat.S_IFREG | 0o644),
                          (0, stat.S_IFLNK | 0o440)]:
            metadata = SimpleNamespace(st_uid=uid, st_mode=mode)
            with patch.object(Path, 'lstat', return_value=metadata), self.assertRaises(ValueError):
                admin._trusted(admin.BASELINE / 'file')
        metadata = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o440)
        parent = SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o775)
        with patch.object(Path, 'lstat', side_effect=[metadata, parent]), self.assertRaises(ValueError):
            admin._trusted(admin.BASELINE / 'file')

    @patch.object(admin, '_trusted')
    def test_active_plugins_profiles_and_source_symlinks(self, _):
        try:
            (self.root / 'code').symlink_to(self.repo, target_is_directory=True)
        except OSError:
            if os.name == 'nt':
                self.skipTest('Windows requires symlink privileges')
            raise
        for home in (self.root / 'home', self.root / 'home/profiles/owner'):
            (home / 'plugins').mkdir(parents=True)
            (home / 'plugins/john').symlink_to(self.repo / 'native/plugins/john', target_is_directory=True)
            (home / 'SOUL.md').write_text('# John Mustard\n\nnative/host/PERSONALITY.md\n')
        self.assertEqual(admin.dispatch(self.root, ['verify'], 1001), 0)
        soul = self.root / 'home/profiles/owner/SOUL.md'
        soul.write_text('changed')
        with self.assertRaises(ValueError):
            admin.verify(self.root)
        soul.write_text('# John Mustard\n\nnative/host/PERSONALITY.md\n')
        source = self.repo / 'native/host/PERSONALITY.md'
        source.unlink()
        source.symlink_to(soul)
        with self.assertRaises(ValueError):
            admin.verify(self.root)

    @patch.object(admin.subprocess, 'run')
    def test_no_privilege_escalation_or_service_argument_injection(self, run):
        for args in (['restart', 'john-native'], ['status', 'sshd'], ['try-restart', '--system'],
                     ['status', 'john-native', '--host=other'], ['check', 'relative']):
            with self.assertRaises(ValueError):
                admin.dispatch(self.root, args, 1001)
        with self.assertRaises(ValueError):
            admin.dispatch(self.root, ['status', 'john-native'], 0)
        run.assert_not_called()
        admin.dispatch(self.root, ['status', 'john-native'], 1001)
        self.assertEqual(run.call_args.args[0], ['/usr/bin/systemctl', '--user', '--no-pager',
                                                 'is-active', 'john-native.service'])
        self.assertEqual(run.call_args.kwargs['env']['XDG_RUNTIME_DIR'], '/run/user/1001')
        self.assertNotIn('DBUS_SESSION_BUS_ADDRESS', run.call_args.kwargs['env'])

    @patch.object(admin.subprocess, 'run')
    @patch.object(admin, 'verify')
    def test_restart_requires_verification_and_idle_conversations(self, verify, run):
        args = ['try-restart', 'john-dashboard']
        registry = self.root / 'home/profiles/owner/runtime/active_sessions.json'
        registry.parent.mkdir(parents=True)
        for content in ('{"entries":[1]}', '{}', 'invalid JSON'):
            registry.write_text(content)
            with self.assertRaises(ValueError):
                admin.dispatch(self.root, args, 1001)
        registry.write_text('{"entries":[]}')
        verify.side_effect = ValueError('bad release')
        with self.assertRaises(ValueError):
            admin.dispatch(self.root, args, 1001)
        run.assert_not_called()
        verify.side_effect = None
        admin.dispatch(self.root, args, 1001)
        self.assertEqual(run.call_args.args[0][-3:], ['--no-block', 'try-restart', 'john-dashboard.service'])
