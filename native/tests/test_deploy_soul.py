"""A failed native activation must restore both code and secretary policy."""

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
class DeploySoulTests(unittest.TestCase):
    def test_busy_and_malformed_registry_defer_without_service_calls(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            registry = root / 'home/runtime/active_sessions.json'
            registry.parent.mkdir(parents=True)
            for state in [{'entries': [{'session_id': 'fixture'}]}, {'invalid': True}]:
                registry.write_text(json.dumps(state))
                with patch.object(deploy_host, 'checked') as checked:
                    with self.assertRaises(RuntimeError):
                        deploy_host.ensure_idle(root)
                    checked.assert_not_called()
            registry.write_text('{"entries": []}')
            deploy_host.ensure_idle(root)

    def test_open_desktop_chat_does_not_hold_a_deploy_but_a_running_turn_does(self):
        import json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / 'home/profiles/owner'
            (home / 'runtime').mkdir(parents=True)
            (home / 'desktop').mkdir()
            registry, markers = home / 'runtime/active_sessions.json', home / 'desktop/interrupted_turns.json'

            def busy(entries, turns=None):
                registry.write_text(json.dumps({'entries': entries}))
                markers.unlink(missing_ok=True)
                if turns is not None:
                    markers.write_text(json.dumps(turns))
                try:
                    deploy_host.ensure_idle(root)
                except RuntimeError:
                    return True
                return False

            pid = os.getpid()
            chat = {'session_id': 's', 'surface': 'desktop', 'pid': pid}
            self.assertFalse(busy([chat]))
            self.assertFalse(busy([chat], {'old': {'writer_pid': 2 ** 30}}))
            self.assertTrue(busy([chat], {'s': {'writer_pid': pid}}))
            self.assertTrue(busy([chat], {'s': {}}))
            self.assertTrue(busy([chat], ['unknown']))
            self.assertFalse(busy([{**chat, 'pid': 2 ** 30}], {'s': {'writer_pid': 2 ** 30}}))
            self.assertTrue(busy([chat, {'session_id': 'wa', 'surface': 'gateway', 'pid': pid}]))
            self.assertTrue(busy([{**chat, 'pid': None}]))

    def exercise(self, fail, smoke=False, recovered=False, busy=False, config_failure=False, desktop=None):
        with tempfile.TemporaryDirectory(prefix='john-deploy-test-') as directory:
            home = Path(directory)
            root = home / 'native'
            repo = home / 'repo'
            repo.mkdir()
            sha = 'a' * 40
            release = root / 'releases' / sha
            (release / 'native/host').mkdir(parents=True)
            (release / 'native/host/SOUL.md').write_text('new secretary policy')
            (release / 'native/host/john-native.service').write_text('new unit')
            scripts = release / 'native/scripts'
            scripts.mkdir()
            for name in ('desktop_runtime.py', 'host_runtime.py', 'session_policy.py', 'model_latency.py', 'release_guard.py'):
                (scripts / name).write_text('# fixture launcher')
            launcher = root / 'launchers/desktop_runtime.py'
            launcher.parent.mkdir()
            launcher.write_text('old launcher')
            worker_skill = release / 'skills/john-delegate-opencode'
            worker_skill.mkdir(parents=True)
            (worker_skill / 'SKILL.md').write_text('new worker procedure')
            self_update_skill = release / 'skills/john-self-update'
            self_update_skill.mkdir(parents=True)
            (self_update_skill / 'SKILL.md').write_text('native self-update procedure')
            owner_skill = root / 'home/profiles/owner/skills/john-delegate-opencode'
            owner_skill.mkdir(parents=True)
            (owner_skill / 'SKILL.md').write_text('existing worker procedure')
            previous = root / 'releases/previous'
            previous.mkdir()
            (root / 'code').symlink_to(previous, target_is_directory=True)
            unit = home / '.config/systemd/user/john-native.service'
            unit.parent.mkdir(parents=True)
            unit.write_text('old unit')
            desktop_unit = unit.with_name('john-desktop.service')
            if desktop is not None:
                (release / 'native/host/john-desktop.service').write_text('new desktop unit')
                if desktop:
                    desktop_unit.write_text('old desktop unit')
            order = []
            profiles = [root / 'home', root / 'home/profiles/owner']
            for profile in profiles:
                (profile / 'plugins').mkdir(parents=True)
                (profile / 'plugins/john').symlink_to(previous / 'native/plugins/john', target_is_directory=True)
                (profile / 'SOUL.md').write_text('old policy')
                (profile / 'config.yaml').write_text('approvals: {mode: smart}\n')
                (profile / 'scripts').mkdir()
                (profile / 'scripts/john-briefing-digest.py').write_text(
                    'from john.briefing import _run_digest_delivery\n_run_digest_delivery("fixture.db", ())\n')
            failed = False
            test_interpreters = []

            def service(args, **kwargs):
                order.append(args[2:])
                return SimpleNamespace(returncode=0)

            def checked(args, **kwargs):
                nonlocal failed
                order.append(args[2:])
                if busy and args == ['systemctl', '--user', 'daemon-reload']:
                    registry = root / 'home/runtime/active_sessions.json'
                    registry.parent.mkdir(parents=True, exist_ok=True)
                    registry.write_text('{"entries": [{"session_id": "fixture"}]}')
                if '-c' in args:
                    test_interpreters.append(args[0])
                    test_home = Path(kwargs['env']['HERMES_HOME'])
                    self.assertNotEqual(test_home, root / 'home')
                    self.assertFalse(test_home.is_relative_to(root / 'home'))
                    self.assertTrue(test_home.is_dir())
                    for key in ('JOHN_DB_PATH', 'JOHN_OWNER_IDS', 'HERMES_PROFILE', 'OPENAI_API_KEY'):
                        self.assertNotIn(key, kwargs['env'])
                    if smoke:
                        raise RuntimeError('fixture upstream import failed')
                if recovered and not failed and args == ['systemctl', '--user', 'restart', 'john-native']:
                    failed = True
                    (root / 'code').unlink()
                    (root / 'code').symlink_to(previous, target_is_directory=True)
                elif fail and not failed and args == ['systemctl', '--user', 'restart', 'john-native']:
                    failed = True
                    raise RuntimeError('fixture activation failed')

            def configure_owner(owner_home, source, backups):
                self.assertEqual(owner_home, root / 'home/profiles/owner')
                path = owner_home / 'config.yaml'
                backups.append((path, path.read_bytes()))
                path.write_text('new owner approval policy')
                if config_failure:
                    raise RuntimeError('fixture config failed')

            with patch.dict(os.environ, {'JOHN_DB_PATH': str(root / 'home/bot.db'),
                                         'JOHN_OWNER_IDS': 'synthetic',
                                         'HERMES_PROFILE': 'owner',
                                         'OPENAI_API_KEY': 'synthetic'}), \
                    patch.object(Path, 'home', return_value=home), \
                    patch.object(deploy_host.subprocess, 'check_output', return_value='https://github.com/RaftFeed/john-mustard-hermes.git'), \
                    patch.object(deploy_host.subprocess, 'run', side_effect=service) as service_calls, \
                    patch.object(deploy_host, 'checked', side_effect=checked), \
                    patch.object(deploy_host, 'healthy', return_value=True), \
                    patch.object(deploy_host.time, 'sleep'), \
                    patch('owner_approvals.apply', side_effect=configure_owner), \
                    patch.object(deploy_host, 'ensure_external_deploy'):
                if fail:
                    with self.assertRaisesRegex(RuntimeError, 'fixture config failed' if config_failure else 'Active conversation' if busy else 'fixture upstream import failed' if smoke else 'activation rejected' if recovered else 'fixture activation failed'):
                        deploy_host.deploy(repo, sha, root)
                else:
                    deploy_host.deploy(repo, sha, root)
            if busy:
                self.assertFalse(any(call.args[0][:4] == ['systemctl', '--user', 'stop', 'john-native']
                                     for call in service_calls.call_args_list))
            changes = [args for args in order if args[-1:] == ['john-desktop'] and args[0] in {'stop', 'start'}]
            self.assertEqual(changes, [['stop', 'john-desktop'], ['start', 'john-desktop']] if desktop else [])
            if desktop:
                restarts = [index for index, args in enumerate(order) if args == ['restart', 'john-native']]
                self.assertLess(order.index(changes[0]), restarts[0])
                self.assertGreater(order.index(changes[1]), restarts[-1])
            if desktop is not None:
                self.assertEqual(desktop_unit.read_text() if desktop_unit.exists() else None,
                                 ('old desktop unit' if desktop else None) if fail else 'new desktop unit')
            self.assertEqual(test_interpreters, [sys.executable] if smoke else [sys.executable, sys.executable])
            self.assertEqual((root / 'code').resolve(), previous if fail else release)
            self.assertEqual((owner_skill / 'SKILL.md').read_text(),
                             'existing worker procedure' if fail else 'new worker procedure')
            installed_update = root / 'home/profiles/owner/skills/john-self-update'
            self.assertEqual(installed_update.exists(), not fail)
            if not fail:
                self.assertEqual((installed_update / 'SKILL.md').read_text(), 'native self-update procedure')
            self.assertEqual(launcher.read_text(), 'old launcher' if fail else '# fixture launcher')
            self.assertEqual(unit.read_text(), 'old unit' if fail else 'new unit')
            for profile in profiles:
                self.assertEqual((profile / 'config.yaml').read_text(),
                                 'approvals: {mode: smart}\n' if fail or profile == profiles[0]
                                 else 'new owner approval policy')
                self.assertEqual((profile / 'SOUL.md').read_text(), 'old policy' if fail else 'new secretary policy')
                entrypoint = (profile / 'scripts/john-briefing-digest.py').read_text()
                self.assertIn('_run_digest_delivery' if fail else '_digest_main', entrypoint)

    def test_new_turn_at_restart_boundary_restores_release_without_stopping(self):
        self.exercise(True, busy=True)

    def test_success_installs_policy_in_both_profiles(self):
        self.exercise(False)

    def test_desktop_stops_before_john_and_returns_after_release_or_rollback(self):
        for fail in (False, True):
            for enabled in (True, False):
                with self.subTest(fail=fail, enabled=enabled):
                    self.exercise(fail, desktop=enabled)

    def test_failed_activation_restores_policy_and_code(self):
        self.exercise(True)

    def test_partial_owner_config_failure_restores_exact_previous_config(self):
        self.exercise(True, config_failure=True)

    def test_incomplete_release_is_rejected_before_activation(self):
        with tempfile.TemporaryDirectory() as directory:
            release = Path(directory)
            scripts = release / 'native/scripts'
            scripts.mkdir(parents=True)
            for name in ('host_runtime.py', 'session_policy.py', 'model_latency.py', 'release_guard.py'):
                (scripts / name).write_text('# fixture')
            with self.assertRaisesRegex(ValueError, 'missing desktop_runtime.py'):
                deploy_host.validate_runtime_release(release)
            (scripts / 'desktop_runtime.py').write_text('# complete')
            with self.assertRaisesRegex(ValueError, 'required deployment worker skill'):
                deploy_host.validate_runtime_release(release)
            skill = release / 'skills/john-delegate-opencode'
            skill.mkdir(parents=True)
            (skill / 'SKILL.md').write_text('worker policy')
            deploy_host.validate_runtime_release(release)

    def test_activation_requires_consecutive_healthy_checks(self):
        with patch.object(deploy_host, 'healthy', side_effect=[True, False, True, True, True]) as health, \
                patch.object(deploy_host.time, 'sleep'):
            deploy_host.wait_healthy(Path('/fixture'))
        self.assertEqual(health.call_count, 5)

    def test_deployer_cannot_be_killed_with_gateway_cgroup(self):
        with tempfile.TemporaryDirectory() as directory:
            cgroup = Path(directory) / 'cgroup'
            cgroup.write_text('0::/user.slice/user-1001.slice/user@1001.service/app.slice/john-native.service\n')
            with self.assertRaisesRegex(RuntimeError, 'separate systemd'):
                deploy_host.ensure_external_deploy(cgroup)
            cgroup.write_text('0::/user.slice/app.slice/john-native-deploy.service\n')
            deploy_host.ensure_external_deploy(cgroup)

    def test_failed_upstream_import_leaves_running_release_untouched(self):
        self.exercise(True, smoke=True)

    def test_guard_recovery_cannot_be_mistaken_for_activation_success(self):
        self.exercise(True, recovered=True)

    def test_deploy_enables_learning_seeds_knowledge_and_rolls_back_env(self):
        import sqlite3
        with tempfile.TemporaryDirectory(prefix='john-deploy-learn-') as directory:
            root = Path(directory)
            release = root / 'releases' / ('c' * 40)
            (release / 'knowledge/tools').mkdir(parents=True)
            (release / 'knowledge/tools/inventory.md').write_text('# Inventory\n', encoding='utf-8')
            (release / 'scripts').mkdir()
            repo_migrate = Path(__file__).parents[2] / 'scripts/migrate_knowledge.py'
            (release / 'scripts/migrate_knowledge.py').write_text(repo_migrate.read_text(encoding='utf-8'), encoding='utf-8')
            db_path = root / 'bot.db'
            conn = sqlite3.connect(db_path)
            try:
                conn.execute('CREATE TABLE contacts (name TEXT, phone TEXT)')
                conn.execute('INSERT INTO contacts VALUES (?, ?)', ('Karimah', '628222'))
                conn.execute('CREATE TABLE notes (key TEXT, content TEXT, chat_id TEXT, updated_at INTEGER)')
                conn.execute('INSERT INTO notes VALUES (?, ?, ?, ?)', ('rekening', 'BCA 123', 'owner@lid', 1))
                conn.execute('INSERT INTO notes VALUES (?, ?, ?, ?)', ('other_user', 'Skip me', 'other@c.us', 2))
                conn.commit()
            finally:
                conn.close()
            default_home = root / 'home'
            owner_home = default_home / 'profiles/owner'
            for home in (default_home, owner_home):
                home.mkdir(parents=True)
            (default_home / '.env').write_text(f'JOHN_DB_PATH="{db_path}"\nJOHN_OWNER_IDS="owner@lid"\n', encoding='utf-8')
            (owner_home / '.env').write_text('JOHN_LEARNING_ENABLED="0"\n', encoding='utf-8')
            backups = []
            deploy_host.ensure_learning_enabled(default_home, backups)
            deploy_host.ensure_learning_enabled(owner_home, backups)
            self.assertIn('JOHN_LEARNING_ENABLED="1"', (default_home / '.env').read_text(encoding='utf-8'))
            self.assertEqual((owner_home / '.env').read_text(encoding='utf-8'), 'JOHN_LEARNING_ENABLED="0"\n')
            kroot = root / 'knowledge'
            deploy_host.seed_knowledge_from_sqlite(release, root, kroot)
            self.assertTrue((kroot / 'people/karimah.md').is_file())
            self.assertTrue((kroot / 'facts/rekening.md').is_file())
            self.assertFalse((kroot / 'facts/other_user.md').exists())
            # Rollback restores default .env bytes exactly.
            for target, content in reversed(backups):
                target.write_bytes(content)
            self.assertNotIn('JOHN_LEARNING_ENABLED', (default_home / '.env').read_text(encoding='utf-8'))

    def test_prune_old_releases_keeps_recent_and_protected_releases_and_logs(self):
        with tempfile.TemporaryDirectory(prefix='john-prune-test-') as directory:
            root = Path(directory)
            releases = root / 'releases'
            releases.mkdir()
            shas = [f'{i:040x}' for i in range(8)]
            for idx, sha in enumerate(shas):
                d = releases / sha
                d.mkdir()
                (d / 'marker').write_text(str(idx))
                mtime = 1_700_000_000 + idx * 100
                os.utime(d, (mtime, mtime))
            # Make active (shas[0]) and previous (shas[1]) the oldest by mtime to verify protection.
            active_sha = shas[0]
            previous_path = releases / shas[1]
            for idx in range(13):
                log_sha = shas[0] if idx == 0 else f'{idx:040x}'
                log_file = root / f'tests-{log_sha}.log'
                log_file.write_text(f'log {idx}')
                mtime = 1_700_000_000 + idx * 100
                os.utime(log_file, (mtime, mtime))

            deploy_host.prune_old_releases(
                root, active_sha=active_sha, previous_path=previous_path,
                keep_releases=5, keep_logs=10,
            )

            remaining_releases = {p.name for p in releases.iterdir()}
            self.assertEqual(remaining_releases, {shas[0], shas[1], *shas[3:]})
            remaining_logs = {p.name for p in root.glob('tests-*.log')}
            expected_logs = {f'tests-{shas[0]}.log', *(f'tests-{idx:040x}.log' for idx in range(3, 13))}
            self.assertEqual(remaining_logs, expected_logs)

    def test_personal_wa_restarts_only_when_active_and_unit_or_listener_changed(self):
        for case in ('unchanged', 'listener_changed', 'unit_changed', 'inactive_changed'):
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix='john-pwa-restart-') as directory:
                home = Path(directory)
                root = home / 'native'
                repo = home / 'repo'
                repo.mkdir()
                sha = 'd' * 40
                release = root / 'releases' / sha
                (release / 'native/host').mkdir(parents=True)
                (release / 'native/host/SOUL.md').write_text('soul')
                (release / 'native/host/john-native.service').write_text('native-unit')
                unit_bytes = b'pwa-unit-v2' if case in ('unit_changed', 'inactive_changed') else b'pwa-unit-v1'
                (release / 'native/host/john-personal-wa.service').write_bytes(unit_bytes)
                (release / 'native/personal_wa').mkdir(parents=True)
                listener_bytes = b'listener-v2' if case in ('listener_changed', 'inactive_changed') else b'listener-v1'
                (release / 'native/personal_wa/listener.mjs').write_bytes(listener_bytes)
                scripts = release / 'native/scripts'
                scripts.mkdir(parents=True)
                for name in ('desktop_runtime.py', 'host_runtime.py', 'session_policy.py', 'model_latency.py', 'release_guard.py'):
                    (scripts / name).write_text('# fixture')
                worker_skill = release / 'skills/john-delegate-opencode'
                worker_skill.mkdir(parents=True)
                (worker_skill / 'SKILL.md').write_text('worker')
                previous = root / 'releases/previous'
                (previous / 'native/personal_wa').mkdir(parents=True)
                (previous / 'native/personal_wa/listener.mjs').write_bytes(b'listener-v1')
                (root / 'code').symlink_to(previous, target_is_directory=True)
                systemd_dir = home / '.config/systemd/user'
                systemd_dir.mkdir(parents=True)
                (systemd_dir / 'john-native.service').write_text('native-unit')
                (systemd_dir / 'john-personal-wa.service').write_bytes(b'pwa-unit-v1')
                for profile in (root / 'home', root / 'home/profiles/owner'):
                    (profile / 'plugins').mkdir(parents=True)
                    (profile / 'SOUL.md').write_text('old')
                    (profile / 'config.yaml').write_text('approvals: {mode: smart}\n')

                def fake_run(argv, **kwargs):
                    if argv == ['systemctl', '--user', 'is-active', '--quiet', 'john-personal-wa']:
                        return SimpleNamespace(returncode=1 if case == 'inactive_changed' else 0)
                    return SimpleNamespace(returncode=0)

                with patch.object(Path, 'home', return_value=home), \
                        patch.object(deploy_host.subprocess, 'check_output', return_value='https://github.com/RaftFeed/john-mustard-hermes.git'), \
                        patch.object(deploy_host.subprocess, 'run', side_effect=fake_run) as service_calls, \
                        patch.object(deploy_host, 'checked'), \
                        patch.object(deploy_host, 'healthy', return_value=True), \
                        patch.object(deploy_host.time, 'sleep'), \
                        patch('owner_approvals.apply'), \
                        patch('bridge_resilience.apply'), \
                        patch('natural_reminders.apply'), \
                        patch('group_sessions.apply'), \
                        patch('mention_patterns.apply'), \
                        patch('default_model.apply'), \
                        patch('media_models.apply'), \
                        patch.object(deploy_host, 'ensure_external_deploy'):
                    deploy_host.deploy(repo, sha, root)

                restarts = [c.args[0] for c in service_calls.call_args_list
                            if c.args[0] == ['systemctl', '--user', 'restart', 'john-personal-wa']]
                expected_restart = case in ('listener_changed', 'unit_changed')
                self.assertEqual(bool(restarts), expected_restart)
