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
    def exercise(self, fail):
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
            for name in ('desktop_runtime.py', 'host_runtime.py', 'session_policy.py', 'model_latency.py'):
                (scripts / name).write_text('# fixture launcher')
            launcher = root / 'launchers/desktop_runtime.py'
            launcher.parent.mkdir()
            launcher.write_text('old launcher')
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
            failed = False
            test_interpreters = []

            def checked(args, **kwargs):
                nonlocal failed
                if '-c' in args:
                    test_interpreters.append(args[0])
                if fail and not failed and args == ['systemctl', '--user', 'restart', 'john-native']:
                    failed = True
                    raise RuntimeError('fixture activation failed')

            with patch.object(Path, 'home', return_value=home), \
                    patch.object(deploy_host.subprocess, 'check_output', return_value='https://github.com/RaftFeed/john-mustard-hermes.git'), \
                    patch.object(deploy_host.subprocess, 'run', return_value=SimpleNamespace(returncode=0)), \
                    patch.object(deploy_host, 'checked', side_effect=checked), \
                    patch.object(deploy_host, 'healthy', return_value=True):
                if fail:
                    with self.assertRaisesRegex(RuntimeError, 'fixture activation failed'):
                        deploy_host.deploy(repo, sha, root)
                else:
                    deploy_host.deploy(repo, sha, root)
            self.assertEqual(test_interpreters, [sys.executable])
            self.assertEqual((root / 'code').resolve(), previous if fail else release)
            self.assertEqual(launcher.read_text(), 'old launcher' if fail else '# fixture launcher')
            self.assertEqual(unit.read_text(), 'old unit' if fail else 'new unit')
            for profile in profiles:
                self.assertEqual((profile / 'SOUL.md').read_text(), 'old policy' if fail else 'new secretary policy')

    def test_success_installs_policy_in_both_profiles(self):
        self.exercise(False)

    def test_failed_activation_restores_policy_and_code(self):
        self.exercise(True)

    def test_incomplete_release_is_rejected_before_activation(self):
        with tempfile.TemporaryDirectory() as directory:
            release = Path(directory)
            scripts = release / 'native/scripts'
            scripts.mkdir(parents=True)
            for name in ('host_runtime.py', 'session_policy.py', 'model_latency.py'):
                (scripts / name).write_text('# fixture')
            with self.assertRaisesRegex(ValueError, 'missing desktop_runtime.py'):
                deploy_host.validate_runtime_release(release)
            (scripts / 'desktop_runtime.py').write_text('# complete')
            deploy_host.validate_runtime_release(release)
