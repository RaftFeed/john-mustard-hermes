import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import receive_deploy as receiver


class NativeReleaseReceiverTests(unittest.TestCase):
    main = 'a' * 40
    previous = 'b' * 40

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.root = self.home / '.local/share/john-native'
        self.selection = self.root / 'launchers/receive-deploy-python'
        self.selection.parent.mkdir(parents=True)
        self.selection.write_text(sys.executable, encoding='utf-8')

    def test_malformed_and_legacy_commands_never_access_git_or_systemd(self):
        with patch.object(receiver, 'git_environment') as credentials, \
                patch.object(receiver.subprocess, 'run') as launch:
            for command in ('', f'deploy {self.main}', f'john-native-deploy {self.main}; whoami',
                            'john-native-check main'):
                with self.subTest(command=command), self.assertRaises(ValueError):
                    receiver.run([], command, self.home)
            with self.assertRaises(ValueError):
                receiver.run(['--activate', self.main], f'john-native-check {self.main}', self.home)
        credentials.assert_not_called()
        launch.assert_not_called()

    def test_check_is_read_only_and_returns_the_active_revision(self):
        with patch.object(receiver, 'git_environment'), patch.object(receiver, 'main_commit', return_value=self.main), \
                patch.object(receiver, 'check_deploy_python') as python_check, \
                patch.object(receiver, 'active_commit', return_value=self.previous), \
                patch.object(receiver.subprocess, 'run') as launch, patch('builtins.print') as output:
            receiver.run([], f'john-native-check {self.main}', self.home)
        launch.assert_not_called()
        python_check.assert_called_once_with(self.root)
        self.assertIn(self.previous, output.call_args.args[0])

    def test_deploy_rejects_stale_main_and_requires_exact_healthy_readback(self):
        command = f'john-native-deploy {self.main}'
        with patch.object(receiver, 'git_environment'), patch.object(receiver, 'main_commit') as main, \
                patch.object(receiver, 'check_deploy_python'), \
                patch.object(receiver, 'active_commit', return_value=self.previous), \
                patch.object(receiver.subprocess, 'run') as launch:
            main.return_value = self.previous
            with self.assertRaisesRegex(RuntimeError, 'no longer GitHub main'):
                receiver.run([], command, self.home)
            launch.assert_not_called()
            main.return_value = self.main
            with self.assertRaisesRegex(RuntimeError, 'requested healthy release'):
                receiver.run([], command, self.home)
        argv = launch.call_args.args[0]
        self.assertEqual(argv[:4], ['systemd-run', '--user', '--wait', '--collect'])
        self.assertEqual(argv[-2:], ['--activate', self.main])

    def test_activate_deploys_only_the_tested_checkout(self):
        with patch.object(receiver, 'git_environment'), \
                patch.object(receiver, 'main_commit', return_value=self.main), \
                patch.object(receiver.subprocess, 'check_output') as head, \
                patch.object(receiver.subprocess, 'run') as execute:
            head.return_value = self.previous
            with self.assertRaisesRegex(RuntimeError, 'no longer GitHub main'):
                receiver.run(['--activate', self.main], '', self.home)
            self.assertEqual(execute.call_count, 1)
            execute.reset_mock()
            head.return_value = self.main
            receiver.run(['--activate', self.main], '', self.home)
        clone, deploy = [call.args[0] for call in execute.call_args_list]
        self.assertEqual(clone[:7], ['git', 'clone', '--depth=1', '--single-branch',
                                    '--branch', 'main', receiver.REPOSITORY])
        self.assertEqual(deploy[2], str(Path(clone[-1]) / 'native/scripts/deploy_host.py'))
        self.assertEqual(deploy[0], sys.executable)
        self.assertEqual(deploy[3:], ['--repo', clone[-1], '--sha', self.main, '--root', str(self.root)])

    def deploy_with_exit(self, code, log=None, age=0):
        def launch(*args, **kwargs):
            if log is not None:
                path = self.root / f'tests-{self.main}.log'
                path.write_text(log, encoding='utf-8')
                stamp = path.stat().st_mtime + 5 - age
                os.utime(path, (stamp, stamp))
            raise subprocess.CalledProcessError(code, 'systemd-run')
        with patch.object(receiver, 'git_environment'), \
                patch.object(receiver, 'main_commit', return_value=self.main), \
                patch.object(receiver, 'check_deploy_python'), \
                patch.object(receiver.subprocess, 'run', side_effect=launch), \
                patch('builtins.print') as output:
            with self.assertRaises((RuntimeError, subprocess.CalledProcessError)) as raised:
                receiver.run([], f'john-native-deploy {self.main}', self.home)
        return raised.exception, [call.args[0] for call in output.call_args_list]

    def test_failed_vps_tests_are_named_without_dumping_the_log(self):
        log = ('private setup output\n' + '=' * 70 + '\nFAIL: test_a (native.tests.test_x.X.test_a)\n'
               + '-' * 70 + '\nTraceback (most recent call last):\n  File "x.py", line 1\n'
               'AssertionError: 1 != 2\n\n' + '=' * 70 + '\nERROR: test_b (native.tests.test_x.X.test_b)\n'
               + '-' * 70 + '\nTraceback (most recent call last):\n  File "x.py", line 2\n'
               'FileNotFoundError: missing\n\n' + '-' * 70 + '\nRan 2 tests in 0.1s\n\nFAILED (failures=1, errors=1)\n')
        error, lines = self.deploy_with_exit(1, log)
        self.assertIsInstance(error, subprocess.CalledProcessError)
        self.assertEqual(lines, ['| FAIL: test_a (native.tests.test_x.X.test_a)', '| AssertionError: 1 != 2',
                                 '| ERROR: test_b (native.tests.test_x.X.test_b)', '| FileNotFoundError: missing',
                                 '| FAILED (failures=1, errors=1)'])
        self.assertEqual(self.deploy_with_exit(1, log, age=3600)[1], [])
        many = ''.join('=' * 70 + f'\nFAIL: test_{i} (x)\n' for i in range(25))
        self.assertEqual(self.deploy_with_exit(1, many)[1][-1], '| ... and 5 more')

    def test_superseded_commit_has_its_own_result(self):
        error, lines = self.deploy_with_exit(receiver.SUPERSEDED_EXIT)
        self.assertIsInstance(error, receiver.Superseded)
        self.assertEqual(lines, [])
        workflow = (Path(__file__).parents[2] / '.github/workflows/deploy-native.yml').read_text(encoding='utf-8')
        self.assertIn(f'"$status" == {receiver.SUPERSEDED_EXIT} ', workflow)
        self.assertIn(f"grep -qxF '{error}'", workflow)

    def test_receiver_rejects_missing_or_relative_interpreter(self):
        self.selection.unlink()
        with self.assertRaisesRegex(RuntimeError, 'Configure the VPS Hermes dependency interpreter'):
            receiver.deploy_python(self.root)
        self.selection.write_text('bin/python', encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'interpreter is unavailable'):
            receiver.deploy_python(self.root)
