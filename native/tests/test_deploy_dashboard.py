"""Dashboard activation shares the tested native release and its rollback boundary."""

from contextlib import ExitStack
import io
import itertools
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
if os.name != 'nt':
    import deploy_host


@unittest.skipIf(os.name == 'nt', 'Native deployment uses Linux fcntl/systemd.')
class DeployDashboardTests(unittest.TestCase):
    def exercise(self, *, installed=True, active=True, failure=''):
        with tempfile.TemporaryDirectory(prefix='john-dashboard-deploy-') as directory:
            home = Path(directory)
            root, repo = home / 'native', home / 'repo'
            repo.mkdir()
            sha = 'a' * 40
            release = root / 'releases' / sha
            scripts = release / 'native/scripts'
            scripts.mkdir(parents=True)
            for name in ('desktop_runtime.py', 'host_runtime.py', 'session_policy.py', 'model_latency.py', 'release_guard.py', 'john_dashboard.mjs', 'dashboard_native.py'):
                (scripts / name).write_text('# fixture')
            host = release / 'native/host'
            host.mkdir()
            (host / 'SOUL.md').write_text('new policy')
            (host / 'john-native.service').write_text('new native unit')
            (host / 'john-dashboard.service').write_text('new dashboard unit')
            (release / 'dashboard').mkdir()
            (release / 'dashboard/app.js').write_bytes(b'new dashboard app')
            (release / 'src/dashboard').mkdir(parents=True)
            (release / 'src/dashboard/index.js').write_text('// fixture')
            worker = release / 'skills/john-delegate-opencode'
            worker.mkdir(parents=True)
            (worker / 'SKILL.md').write_text('worker')
            previous = root / 'releases/previous-native'
            previous.mkdir()
            dashboard_previous = root / 'releases/previous-dashboard'
            (dashboard_previous / 'dashboard').mkdir(parents=True)
            (dashboard_previous / 'dashboard/app.js').write_bytes(b'old dashboard app')
            (root / 'code').symlink_to(previous, target_is_directory=True)
            (root / 'dashboard-release').symlink_to(dashboard_previous, target_is_directory=True)
            systemd = home / '.config/systemd/user'
            systemd.mkdir(parents=True)
            (systemd / 'john-native.service').write_text('old native unit')
            dashboard_unit = systemd / 'john-dashboard.service'
            if installed:
                dashboard_unit.write_text('old dashboard unit')
            for profile in (root / 'home', root / 'home/profiles/owner'):
                (profile / 'plugins').mkdir(parents=True)
                (profile / 'SOUL.md').write_text('old policy')
            events = []

            def run(args, **kwargs):
                if args == ['systemctl', '--user', 'is-active', '--quiet', 'john-dashboard']:
                    return SimpleNamespace(returncode=0 if active else 3)
                return SimpleNamespace(returncode=0)

            def checked(args, **kwargs):
                if args == ['systemctl', '--user', 'restart', 'john-native']:
                    events.append('native restart')
                    if failure == 'native' and events.count('native restart') == 1:
                        raise RuntimeError('fixture native failed')
                if args == ['systemctl', '--user', 'restart', 'john-dashboard']:
                    events.append('dashboard restart')
                    if events.count('dashboard restart') == 1:
                        self.assertIn('native healthy', events)
                        self.assertEqual((root / 'dashboard-release').resolve(), release)
                        if failure == 'restart':
                            raise RuntimeError('fixture dashboard restart failed')

            def native_health(_):
                events.append('native healthy')
                return True

            def urlopen(url, **kwargs):
                self.assertEqual(url, 'http://127.0.0.1:4600/dashboard/app.js')
                events.append('dashboard probe')
                content = (root / 'dashboard-release/dashboard/app.js').read_bytes()
                if failure == 'health' and (root / 'dashboard-release').resolve() == release:
                    content = b'stale dashboard app'
                return io.BytesIO(content)

            with ExitStack() as stack:
                stack.enter_context(patch.object(Path, 'home', return_value=home))
                stack.enter_context(patch.object(deploy_host.subprocess, 'run', side_effect=run))
                stack.enter_context(patch.object(deploy_host, 'checked', side_effect=checked))
                stack.enter_context(patch.object(deploy_host, 'healthy', side_effect=native_health))
                stack.enter_context(patch.object(deploy_host.urllib.request, 'urlopen', side_effect=urlopen))
                stack.enter_context(patch.object(deploy_host.time, 'sleep'))
                stack.enter_context(patch.object(deploy_host.time, 'monotonic', side_effect=itertools.count(step=10)))
                for module in ('owner_approvals', 'bridge_resilience', 'natural_reminders', 'group_sessions', 'mention_patterns', 'default_model', 'media_models'):
                    stack.enter_context(patch(module + '.apply'))
                if failure:
                    with self.assertRaises(RuntimeError):
                        deploy_host.activate_release(repo, sha, root)
                else:
                    deploy_host.activate_release(repo, sha, root)
            changed = installed and active and not failure
            self.assertEqual((root / 'dashboard-release').resolve(), release if changed else dashboard_previous)
            self.assertEqual((root / 'code').resolve(), previous if failure else release)
            if installed:
                self.assertEqual(dashboard_unit.read_text(), 'new dashboard unit' if changed else 'old dashboard unit')
            else:
                self.assertFalse(dashboard_unit.exists())
            self.assertTrue(dashboard_previous.is_dir(), 'Dashboard rollback target must survive pruning')
            return events

    def test_active_installed_dashboard_uses_tested_release_after_native_health(self):
        events = self.exercise()
        self.assertEqual(events.count('dashboard restart'), 1)
        self.assertGreaterEqual(events.count('dashboard probe'), 1)

    def test_missing_or_inactive_dashboard_is_not_installed_or_started(self):
        for installed, active in ((False, False), (False, True), (True, False)):
            with self.subTest(installed=installed, active=active):
                events = self.exercise(installed=installed, active=active)
                self.assertNotIn('dashboard restart', events)
                self.assertNotIn('dashboard probe', events)

    def test_dashboard_restart_failure_restores_both_releases_and_exact_units(self):
        events = self.exercise(failure='restart')
        self.assertEqual(events.count('dashboard restart'), 2)

    def test_stale_http_assets_roll_back_dashboard_and_native(self):
        events = self.exercise(failure='health')
        self.assertEqual(events.count('dashboard restart'), 2)

    def test_native_failure_does_not_switch_dashboard(self):
        self.assertNotIn('dashboard restart', self.exercise(failure='native'))

    def test_pruning_protects_dashboard_current_and_fallback(self):
        with tempfile.TemporaryDirectory(prefix='john-dashboard-prune-') as directory:
            root = Path(directory)
            releases = root / 'releases'
            releases.mkdir()
            for name in ('active', 'old-dashboard', 'fallback-dashboard', 'obsolete'):
                (releases / name).mkdir()
            (root / 'dashboard-release').symlink_to(releases / 'old-dashboard', target_is_directory=True)
            deploy_host.prune_old_releases(root, active_sha='active', keep_releases=0,
                dashboard_previous_path=releases / 'fallback-dashboard')
            self.assertEqual({path.name for path in releases.iterdir()}, {'active', 'old-dashboard', 'fallback-dashboard'})

    def test_dashboard_cannot_kill_its_own_deployer_before_rollback(self):
        with tempfile.TemporaryDirectory(prefix='john-dashboard-cgroup-') as directory:
            cgroup = Path(directory) / 'cgroup'
            cgroup.write_text('0::/user.slice/app.slice/john-dashboard.service\n')
            with self.assertRaisesRegex(RuntimeError, 'separate systemd'):
                deploy_host.ensure_external_deploy(cgroup)


if __name__ == '__main__':
    unittest.main()
