"""Deployment ordering and best-effort completion reporting on disposable profiles."""

import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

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

    def test_failed_snapshot_or_host_tools_in_default_profile_stop_before_any_change(self):
        for name in ('snapshot_before_deploy', 'check_default_toolsets'):
            switched = []
            with patch.object(deploy_host, name, side_effect=RuntimeError('fixture stop')), \
                    patch.object(deploy_host, 'start_native', side_effect=lambda: switched.append(1)), \
                    patch.object(deploy_host, 'notify_owner', create=True) as notify:
                with self.assertRaisesRegex(Exception, 'fixture stop|SystemExit'):
                    fixture.DeploySoulTests().exercise(False)
                notify.assert_not_called()
            self.assertEqual(switched, [], name)

    def test_default_profile_toolsets(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            deploy_host.check_default_toolsets(home)
            for tools, allowed in ((['john', 'web', 'clarify', 'vision', 'image_gen'], True),
                                   (['john', 'terminal'], False), (['john', 'delegation'], False), (None, False)):
                (home / 'config.yaml').write_text(json.dumps({
                    'platforms': {'whatsapp': {'enabled': True}}, 'platform_toolsets': {'whatsapp': tools}}))
                if allowed:
                    deploy_host.check_default_toolsets(home)
                else:
                    with self.assertRaises(RuntimeError):
                        deploy_host.check_default_toolsets(home)

    def test_deploy_waits_five_minutes_for_idle(self):
        self.assertEqual(deploy_host.IDLE_WAIT_SECONDS, 300)
        with patch.object(deploy_host, 'ensure_idle') as idle, \
                patch.object(deploy_host, 'notify_owner', create=True):
            fixture.DeploySoulTests().exercise(False)
        # Wait before the switch, but never between the switch and the restart.
        self.assertEqual([call.kwargs for call in idle.call_args_list], [{'timeout': 300}, {}])

    def test_notice_uses_the_owner_address_that_names_its_domain(self):
        for owners, expected in (
                ('111,111@lid,628222,628222@s.whatsapp.net', '111@lid'),
                ('628222', '628222@s.whatsapp.net')):
            with self.subTest(owners=owners), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'home/profiles/owner').mkdir(parents=True)
                (root / 'home/profiles/owner/.env').write_text(f'JOHN_OWNER_IDS="{owners}"\n', encoding='utf-8')
                notice = Mock()
                notice.render_deploy_notice.return_value = 'fixture'
                with patch.object(deploy_host, '_load_workflow_notice', return_value=notice), \
                        patch.object(deploy_host.urllib.request, 'urlopen') as send:
                    send.return_value.__enter__.return_value.status = 200
                    self.assertTrue(deploy_host.notify_owner(root, 'a' * 40, success=True))
                self.assertEqual(json.loads(send.call_args.args[0].data)['chatId'], expected)
                notice.mirror_owner_delivery.assert_called_once_with(root, expected, 'fixture')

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
