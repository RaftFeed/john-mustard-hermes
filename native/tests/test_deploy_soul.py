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

    def exercise(self, fail, smoke=False, recovered=False, busy=False, config_failure=False):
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

            def checked(args, **kwargs):
                nonlocal failed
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
                    patch.object(deploy_host.subprocess, 'run', return_value=SimpleNamespace(returncode=0)) as service_calls, \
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
