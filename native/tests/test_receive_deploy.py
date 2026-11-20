from pathlib import Path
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

    def test_receiver_rejects_missing_or_relative_interpreter(self):
        self.selection.unlink()
        with self.assertRaisesRegex(RuntimeError, 'Configure the VPS Hermes dependency interpreter'):
            receiver.deploy_python(self.root)
        self.selection.write_text('bin/python', encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'interpreter is unavailable'):
            receiver.deploy_python(self.root)
