"""Prove the gate inside the pinned Hermes, with approvals.mode off."""

import asyncio
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import upstream  # noqa: F401
from gateway.run_busy import GatewayBusySessionMixin
from hermes_cli import plugins
from tools import approval, approval_context

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from john import permission_gate as gate  # noqa: E402
from owner_approvals import FORCE_PUSH_RULES  # noqa: E402

OWNER = '628111111111'
KEY = 'john-gate-test'


class PermissionGateRuntimeTests(unittest.TestCase):
    def setUp(self):
        original, words = approval.request_tool_approval, GatewayBusySessionMixin._PLAINTEXT_APPROVAL_EXTRA_WORDS
        self.addCleanup(setattr, approval, 'request_tool_approval', original)
        self.addCleanup(setattr, GatewayBusySessionMixin, '_PLAINTEXT_APPROVAL_EXTRA_WORDS', words)
        self.assertTrue(gate.install_human_gate())
        self.assertTrue(gate.install_human_gate())
        self.assertTrue(gate.human_gate_installed())
        self.session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_TYPE': 'dm',
                        'HERMES_SESSION_CHAT_ID': OWNER + '@s.whatsapp.net',
                        'HERMES_SESSION_USER_ID': OWNER + '@s.whatsapp.net'}
        self.sent = []
        self.answer = 'once'
        for item in (patch.object(approval_context, '_get_approval_mode', return_value='off'),
                     patch.object(approval_context, '_get_approval_timeout', return_value=1),
                     patch.object(gate, '_session_reader',
                                  return_value=lambda key, default='': self.session.get(key, default)),
                     patch.object(gate, '_owner_config', return_value=OWNER)):
            item.start()
            self.addCleanup(item.stop)
        token = approval_context.set_current_session_key(KEY)
        self.addCleanup(approval_context.reset_current_session_key, token)
        approval.register_gateway_notify(KEY, self.notify)
        self.addCleanup(approval.unregister_gateway_notify, KEY)

    def notify(self, data):
        self.sent.append(data)
        if self.answer:
            threading.Timer(0.05, approval.resolve_gateway_approval, (KEY, self.answer)).start()

    def run_hook(self, command='sudo ufw allow 22', tool='terminal', args=None):
        args = {'command': command} if args is None else args
        directive = gate.guard(tool, args, home='/srv/home/profiles/owner')
        with patch('hermes_cli.lifecycle.invoke_hook', return_value=[directive]):
            return plugins.resolve_pre_tool_block(tool, args)

    @patch('hermes_cli.config.load_config_readonly',
           return_value={'john_permission_gate': {'akses': False, 'pesan': False, 'uang': False}})
    def test_owner_toggle_skips_optional_prompts_but_deletion_still_needs_consent(self, load):
        self.answer = 'deny'
        self.assertIsNone(self.run_hook())
        self.session = {'HERMES_SESSION_SOURCE': 'desktop', 'HERMES_SESSION_PROFILE': 'owner',
                        'HERMES_BROWSER_CONTROL_PRINCIPAL': 'principal:dashboard:abc'}
        with patch.dict('os.environ', {'JOHN_DESKTOP_PRINCIPAL': 'principal:dashboard:abc'}):
            self.assertIsNone(self.run_hook())
            self.assertEqual(self.sent, [])
            self.assertIn('tidak mengizinkan', self.run_hook(tool='mcp_pay_send_delete', args={}))
            self.assertEqual(self.sent[0]['description'], 'hapus data permanen')

    def test_yes_runs_one_call_and_the_next_call_asks_again(self):
        self.answer = 'always'
        self.assertIsNone(self.run_hook())
        self.assertIsNone(self.run_hook())
        self.assertEqual(len(self.sent), 2)
        self.assertIn('ufw allow 22', self.sent[0]['command'])
        self.assertFalse(self.sent[0]['allow_permanent'] or self.sent[0]['allow_session'])

    def test_no_and_silence_block(self):
        self.answer = 'deny'
        self.assertIn('tidak mengizinkan', self.run_hook())
        self.answer = None
        self.assertIn('Diam bukan izin', self.run_hook())

    def test_cron_and_closed_turn_block_without_a_prompt(self):
        self.session['HERMES_CRON_SESSION'] = '1'
        self.assertIn('bukan DM langsungnya', self.run_hook())
        del self.session['HERMES_CRON_SESSION']
        approval.unregister_gateway_notify(KEY)
        self.assertIn('tidak bisa dikirim', self.run_hook())
        self.assertEqual(self.sent, [])

    def test_desktop_owner_is_asked_in_the_app_every_time(self):
        self.session = {'HERMES_SESSION_SOURCE': 'desktop', 'HERMES_SESSION_PROFILE': 'owner',
                        'HERMES_BROWSER_CONTROL_PRINCIPAL': 'principal:dashboard:abc'}
        with patch.dict('os.environ', {'JOHN_DESKTOP_PRINCIPAL': 'principal:dashboard:abc'}):
            approval.enable_session_yolo(KEY)
            self.addCleanup(approval.disable_session_yolo, KEY)
            self.answer = 'always'
            self.assertIsNone(self.run_hook('docker volume rm data'))
            self.assertIsNone(self.run_hook('docker volume rm data'))
            self.assertEqual(len(self.sent), 2)
            self.answer = 'deny'
            self.assertIn('tidak mengizinkan', self.run_hook('docker volume rm data'))
            self.answer = None
            self.assertIn('Diam bukan izin', self.run_hook('docker volume rm data'))
            self.session['HERMES_BROWSER_CONTROL_PRINCIPAL'] = ''
            self.assertIn('dua jendela', self.run_hook('ls'))

    def test_other_rules_keep_the_original_behavior(self):
        self.assertTrue(approval.request_tool_approval('terminal', 'other', rule_key='other')['approved'])
        self.assertEqual(self.sent, [])

    def test_indonesian_replies_reach_the_approval_handlers(self):
        words = GatewayBusySessionMixin()._plaintext_approval_words()
        self.assertEqual((words['ya'], words['batal'], words['yes']), (('approve', ''), ('deny', ''), ('approve', '')))

    def test_bare_reply_belongs_to_the_open_prompt_only(self):
        self.assertFalse(gate.answers_prompt('ya'))
        with patch.object(approval, 'pending_gateway_approval_count', return_value=1):
            self.assertTrue(gate.answers_prompt(' Ya '))
            self.assertFalse(gate.answers_prompt('ya, tapi besok aja'))

    def test_reply_is_routed_while_the_agent_waits(self):
        handled = []

        class Runner(GatewayBusySessionMixin):
            async def _handle_approve_command(self, event):
                handled.append(event.text)

            def _delivery_adapter_for(self, source):
                return None

        event = SimpleNamespace(text='Ya', source=None, allow_gateway_control=True)
        with patch.object(approval, 'has_blocking_approval', return_value=True):
            self.assertTrue(asyncio.run(Runner()._route_plaintext_approval_while_busy(event, KEY)))
        self.assertEqual(handled, ['/approve'])

    def test_prompt_and_replies_are_indonesian(self):
        from string import Formatter
        from agent import i18n, i18n_layers
        from gateway.run import _format_exec_approval_fallback
        entry = i18n_layers.register_pack('en', 'core', i18n_layers.flatten(gate.PROMPT_TEXT), source='test')
        self.addCleanup(i18n_layers.unregister_pack, entry)
        self.run_hook()
        data = self.sent[0]
        with patch('gateway.platforms.base_exec_approval.approval_timeout_seconds', return_value=300):
            text = _format_exec_approval_fallback(
                data['command'], data['description'], '/', allow_permanent=False, allow_session=False)
        self.assertEqual(text, '⚠️ **Lord Rafid, gw butuh izin dulu**\n```\nsudo ufw allow 22\n```\n'
                               'Alasan: ubah akses atau kredensial\n\n'
                               'Balas *ya* buat jalanin sekali, atau *batal* buat nolak.\n'
                               'Kalau 5 menit ga dijawab, ga gw jalanin.')
        self.assertEqual(i18n.t('gateway.approve.once_singular', count=1), '✅ Oke, gw jalanin.')
        original = i18n._load_bundled('en')
        for key, value in entry.messages.items():
            def fields(message):
                return {name for _, name, _, _ in Formatter().parse(message) if name}
            self.assertIn(key, original)
            self.assertLessEqual(fields(value), fields(original[key]), key)
            self.assertNotRegex(value, '[–—]')

    def test_force_push_rules_apply_with_mode_off(self):
        with patch.object(approval_context, '_get_approval_config',
                          return_value={'mode': 'off', 'deny': list(FORCE_PUSH_RULES)}):
            for command in ('git push --force origin main', 'git -C x push -f origin main',
                            'git push origin main --force-with-lease', 'git push origin +main'):
                self.assertFalse(approval.check_all_command_guards(command, 'local')['approved'], command)
            for command in ('git push origin main', 'git push -u origin fix-force', 'git pull --force'):
                self.assertTrue(approval.check_all_command_guards(command, 'local')['approved'], command)


if __name__ == '__main__':
    unittest.main()
