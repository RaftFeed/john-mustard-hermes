import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import boot_watchdog  # noqa: E402
from release_guard import RUNTIME_FILES, guard


@unittest.skipIf(os.name == 'nt', 'Production recovery uses Linux symlinks.')
class ReleaseGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.good = self.root / 'releases' / ('a' * 40)
        self.bad = self.root / 'releases' / ('b' * 40)
        for release in (self.good, self.bad):
            scripts = release / 'native/scripts'
            scripts.mkdir(parents=True)
            for name in RUNTIME_FILES:
                (scripts / name).write_text('# valid fixture')
            (release / 'native/host').mkdir()
            (release / 'native/host/SOUL.md').write_text(release.name)
            for name in ('john', 'john_hour'):
                (release / 'native/plugins' / name).mkdir(parents=True)
        (self.bad / 'native/scripts/desktop_runtime.py').unlink()
        (self.root / 'code').symlink_to(self.bad, target_is_directory=True)
        (self.root / 'last-healthy-release.json').write_text(json.dumps({'sha': self.good.name}))
        for profile in (self.root / 'home', self.root / 'home/profiles/owner'):
            (profile / 'plugins').mkdir(parents=True)
            (profile / 'SOUL.md').write_text('broken release policy')
            for name in ('john', 'john_hour'):
                (profile / 'plugins' / name).symlink_to(self.bad / 'native/plugins' / name)

    def test_manual_incomplete_switch_recovers_before_gateway_start(self):
        result = guard(self.root)
        self.assertEqual(result['status'], 'recovered')
        self.assertEqual((self.root / 'code').resolve(), self.good)
        for profile in (self.root / 'home', self.root / 'home/profiles/owner'):
            self.assertEqual((profile / 'SOUL.md').read_text(), self.good.name)
            for name in ('john', 'john_hour'):
                self.assertEqual((profile / 'plugins' / name).resolve(), self.good / 'native/plugins' / name)
        self.assertEqual(guard(self.root)['status'], 'valid')
        backups = list((self.root / 'backups').glob('*/default-SOUL.md'))
        self.assertEqual(backups[0].read_text(), 'broken release policy')

    def test_owner_prompt_is_restored_for_the_owner_profile(self):
        (self.good / 'native/host/OWNER_SOUL.md').write_text('owner prompt')
        guard(self.root)
        self.assertEqual((self.root / 'home/SOUL.md').read_text(), self.good.name)
        self.assertEqual((self.root / 'home/profiles/owner/SOUL.md').read_text(), 'owner prompt')

    def test_invalid_fallback_does_not_switch_or_overwrite_policy(self):
        (self.good / 'native/scripts/host_runtime.py').write_text('invalid python !!!')
        with self.assertRaises(SyntaxError):
            guard(self.root)
        self.assertEqual((self.root / 'code').resolve(), self.bad)
        self.assertEqual((self.root / 'home/SOUL.md').read_text(), 'broken release policy')

    def test_fallback_cannot_escape_release_directory(self):
        (self.root / 'last-healthy-release.json').write_text(json.dumps({'sha': '../home'}))
        with self.assertRaises(ValueError):
            guard(self.root)
        self.assertEqual((self.root / 'code').resolve(), self.bad)


@unittest.skipIf(os.name == 'nt', 'Production recovery uses Linux symlinks.')
class WatchdogTests(ReleaseGuardTests):
    """The fixture comes from ReleaseGuardTests, with a complete but failing release."""

    def setUp(self):
        super().setUp()
        (self.bad / 'native/scripts/desktop_runtime.py').write_text('raise SystemExit(1)')
        self.unit = self.root / 'john-native.service'
        self.unit.write_text('broken unit')
        (self.good / 'native/host/john-native.service').write_text('good unit')
        (self.good / 'native/host/OWNER_SOUL.md').write_text('owner prompt')
        self.commands = []
        self.failed = 0
        for item in (patch.object(boot_watchdog, '_systemctl', side_effect=self.systemctl),
                     patch.object(boot_watchdog, '_wait_healthy', return_value=True)):
            item.start()
            self.addCleanup(item.stop)

    # The parent cases cover release_guard, not the watchdog.
    test_manual_incomplete_switch_recovers_before_gateway_start = None
    test_owner_prompt_is_restored_for_the_owner_profile = None
    test_invalid_fallback_does_not_switch_or_overwrite_policy = None
    test_fallback_cannot_escape_release_directory = None

    def systemctl(self, *args):
        self.commands.append(args)
        return self.failed if args[0] == 'is-failed' else 0

    def run_watchdog(self):
        with patch.object(boot_watchdog, '_notify_owner', return_value=True) as notify, \
                patch.object(boot_watchdog.time, 'sleep') as sleep:
            return boot_watchdog.run_watchdog(self.root, unit_file=self.unit), notify, sleep

    def test_failing_release_returns_to_the_healthy_one(self):
        result, notify, sleep = self.run_watchdog()
        self.assertEqual((result['status'], result['release']), ('recovered', self.good.name))
        self.assertEqual((self.root / 'code').resolve(), self.good)
        self.assertEqual(self.unit.read_text(), 'good unit')
        self.assertEqual((self.root / 'home/profiles/owner/SOUL.md').read_text(), 'owner prompt')
        self.assertEqual((self.root / 'home/plugins/john').resolve(), self.good / 'native/plugins/john')
        self.assertEqual([command[0] for command in self.commands], ['daemon-reload', 'reset-failed', 'restart'])
        self.assertIn(self.bad.name[:7], notify.call_args.args[1])
        sleep.assert_not_called()

    def test_healthy_release_is_retried_slowly_and_never_rolled_back(self):
        self.run_watchdog()
        self.commands.clear()
        result, notify, sleep = self.run_watchdog()
        self.assertEqual(result['status'], 'healthy_release_failed')
        sleep.assert_called_once_with(900)
        self.assertEqual(self.commands[-1], ('--no-block', 'start', 'john-native.service'))
        notify.assert_not_called()
        self.commands.clear()
        self.failed = 1  # Someone already started it during the wait.
        self.run_watchdog()
        self.assertEqual([command[0] for command in self.commands], ['is-failed'])

    def test_running_deploy_keeps_control(self):
        import fcntl
        with (self.root / '.deploy.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            result, _, _ = self.run_watchdog()
        self.assertEqual(result, {'status': 'deploy_running'})
        self.assertEqual((self.root / 'code').resolve(), self.bad)
        self.assertEqual(self.commands, [])

    def test_invalid_fallback_changes_nothing(self):
        (self.good / 'native/scripts/host_runtime.py').write_text('invalid python !!!')
        with self.assertRaises(SyntaxError):
            self.run_watchdog()
        self.assertEqual((self.root / 'code').resolve(), self.bad)

    def test_owner_address_names_its_domain(self):
        (self.root / 'home/profiles/owner/.env').write_text('JOHN_OWNER_IDS="111,222@lid"')
        self.assertEqual(boot_watchdog._read_owner_chat(self.root), '222@lid')


class ServiceUnitTests(unittest.TestCase):
    def test_repeated_failures_reach_the_root_owned_watchdog(self):
        host = Path(__file__).parents[1] / 'host'
        native = (host / 'john-native.service').read_text(encoding='utf-8')
        unit_section = native.split('[Service]')[0]
        for line in ('StartLimitIntervalSec=300', 'StartLimitBurst=5', 'OnFailure=john-watchdog.service'):
            self.assertIn(line, unit_section)
        watchdog = (host / 'john-watchdog.service').read_text(encoding='utf-8')
        self.assertIn('/usr/local/lib/john-native/boot_watchdog.py', watchdog)
        self.assertNotIn('/code/', watchdog)
