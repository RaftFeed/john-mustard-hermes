"""Deployment ordering and best-effort completion reporting on disposable profiles."""

import io
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

if os.name != 'nt':
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    try:
        import test_deploy_soul as fixture
    finally:
        sys.path.remove(str(Path(__file__).resolve().parent))
    deploy_host = fixture.deploy_host


@unittest.skipIf(os.name == 'nt', 'Native deployment uses Linux fcntl/systemd.')
class DeployNotifyIdleTests(unittest.TestCase):
    def setUp(self):
        # Keep unrelated profile migrations out of the deployment fixture.
        for name in ('check_whatsapp_policy', 'ensure_learning_enabled'):
            mock = patch.object(deploy_host, name)
            mock.start()
            self.addCleanup(mock.stop)
        for module in ('bridge_resilience', 'natural_reminders', 'group_sessions',
                       'mention_patterns', 'default_model', 'media_models'):
            mock = patch(module + '.apply')
            mock.start()
            self.addCleanup(mock.stop)

    def test_gate_precedes_switch_and_busy_turn_prevents_restart(self):
        idle = deploy_host.ensure_idle
        checkpoints = []

        def observe(root, *args, **kwargs):
            commands = deploy_host.checked.call_args_list
            self.assertEqual(sum('-c' in call.args[0] for call in commands), 2)
            self.assertTrue(any(call.kwargs.get('cwd') == root / 'releases' / ('a' * 40)
                                for call in commands))
            self.assertFalse(any(call.args[0][-2:] == ['restart', 'john-native']
                                 for call in commands))
            checkpoints.append((root / 'code').resolve().name)
            return idle(root, *args, **kwargs)

        # The fixture starts a turn at daemon-reload and checks rollback.
        with patch.object(deploy_host, 'ensure_idle', side_effect=observe), \
                patch.object(deploy_host, 'notify_owner', create=True):
            fixture.DeploySoulTests().exercise(True, busy=True)
        self.assertEqual(checkpoints, ['previous', 'a' * 40])

    def test_deploy_waits_five_minutes_for_idle(self):
        self.assertEqual(deploy_host.IDLE_WAIT_SECONDS, 300)
        with patch.object(deploy_host, 'ensure_idle') as idle, \
                patch.object(deploy_host, 'notify_owner', create=True):
            fixture.DeploySoulTests().exercise(False)
        # Wait before the switch, but never between the switch and the restart.
        self.assertEqual([call.kwargs for call in idle.call_args_list], [{'timeout': 300}, {}])

    def test_notification_failure_preserves_success_and_original_failure(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                output = io.StringIO()
                observed = []

                def unavailable(root, sha, *, success):
                    observed.append((success, (root / 'code').resolve().name,
                                     (root / 'active-release.json').exists(),
                                     (root / 'last-healthy-release.json').exists()))
                    raise OSError('private bridge error')

                # Proposed helper contract. The fixture verifies the original
                # activation exception on failure and normal return on success.
                with patch.object(deploy_host, 'notify_owner', create=True,
                                  side_effect=unavailable) as notify, \
                        redirect_stdout(output), redirect_stderr(output):
                    fixture.DeploySoulTests().exercise(failed)
                notify.assert_called_once()
                self.assertEqual(observed, [(not failed, 'previous' if failed else 'a' * 40,
                                             not failed, not failed)])
                self.assertNotIn('private bridge error', output.getvalue())
