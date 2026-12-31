"""Owner-disabled scheduled delivery uses one authorized primary bridge."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import upstream
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.shared_delivery import install, primary_whatsapp_config
from gateway.config import GatewayConfig, Platform, PlatformConfig
from gateway.profile_routing import parse_profile_routes
from hermes_constants import (get_hermes_home, set_hermes_home_override,
                             reset_hermes_home_override)


class DeliveryFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.owner = self.home / 'profiles/owner'
        token = set_hermes_home_override(self.owner)
        self.addCleanup(reset_hermes_home_override, token)
        self.primary = PlatformConfig(enabled=True, extra={'bridge_port': 3010})
        self.config = GatewayConfig(platforms={Platform.WHATSAPP: self.primary})
        self.routes = parse_profile_routes([{'platform': 'whatsapp', 'profile': 'owner',
                                             'chat_id': '15551230001@c.us'}])
        for name, value in [
            ('hermes_constants.get_default_hermes_root', self.home),
            ('agent.secret_scope.get_secret', '15551230001'),
            ('cron.scheduler_preflight._primary_profile_routes_for_current_home', self.routes),
            ('gateway.config.load_gateway_config', self.config),
        ]:
            mock = patch(name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)


class SharedDeliveryTests(DeliveryFixture):
    def test_requires_owner_home_current_identity_exact_route_and_enabled_primary(self):
        self.assertIs(primary_whatsapp_config('15551230001@c.us'), self.primary)
        self.assertEqual(get_hermes_home(), self.owner)
        for target in ['15559990001@c.us', '15551230001@g.us', '']:
            self.assertIsNone(primary_whatsapp_config(target))
        with patch('cron.scheduler_preflight._primary_profile_routes_for_current_home', return_value=[]):
            self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        with patch('agent.secret_scope.get_secret', return_value='15559990001'):
            self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        self.primary.enabled = False
        self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        self.primary.enabled = True
        self.primary.extra['bridge_port'] = 9999
        self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        token = set_hermes_home_override(self.home)
        try:
            self.assertIsNone(primary_whatsapp_config('15551230001@c.us'))
        finally:
            reset_hermes_home_override(token)

    def test_cron_and_digest_use_primary_without_enabling_owner_and_reset_on_error(self):
        from cron import scheduler_delivery
        from tools import send_message_tool
        installed = scheduler_delivery._resolve_target_transport
        original = getattr(installed, '__wrapped__', installed)
        original_send = send_message_tool._handle_send
        self.addCleanup(setattr, scheduler_delivery, '_resolve_target_transport', installed)
        self.addCleanup(setattr, send_message_tool, '_handle_send', original_send)
        self.addCleanup(setattr, send_message_tool, '_mirror_sent_message', send_message_tool._mirror_sent_message)
        self.addCleanup(setattr, scheduler_delivery, '_maybe_mirror_cron_delivery',
                        scheduler_delivery._maybe_mirror_cron_delivery)
        scheduler_delivery._resolve_target_transport = original
        seen = []
        def native_send(args):
            seen.append(get_hermes_home())
            raise RuntimeError('synthetic failure')
        send_message_tool._handle_send = native_send
        install()
        wrapped = scheduler_delivery._resolve_target_transport
        install()
        self.assertIs(wrapped, scheduler_delivery._resolve_target_transport)
        own = PlatformConfig(enabled=False, extra={'bridge_port': 3010})
        config = GatewayConfig(platforms={Platform.WHATSAPP: own})
        # Exact production symptom without the outbound-only fix.
        failed, before_error = original({}, Platform.WHATSAPP, 'whatsapp',
                                        {'chat_id': '15551230001@c.us'}, None, config)
        self.assertIsNone(failed)
        self.assertIn('not configured/enabled', before_error)
        result, error = wrapped({}, Platform.WHATSAPP, 'whatsapp',
                                {'chat_id': '15551230001@c.us'}, None, config)
        self.assertIsNone(error)
        self.assertIs(result[1], self.primary)
        self.assertFalse(config.platforms[Platform.WHATSAPP].enabled)
        result, error = wrapped({}, Platform.WHATSAPP, 'whatsapp',
                                {'chat_id': '15559990001@c.us'}, None, config)
        self.assertIsNone(result)
        self.assertIn('not configured/enabled', error)
        with self.assertRaises(RuntimeError):
            send_message_tool._handle_send({'target': 'whatsapp:15551230001@c.us', 'message': 'fixture'})
        self.assertEqual(seen, [self.home])
        self.assertEqual(get_hermes_home(), self.owner)


class OwnerDeliveryTests(DeliveryFixture):
    chat = '15551230001@s.whatsapp.net'

    def setUp(self):
        from cron import scheduler_delivery
        from tools import send_message_tool
        from test_heartbeat import _init_business_db
        from john.store import Store
        from hermes_state_registry import close_all_under

        super().setUp()
        self.routes.extend(parse_profile_routes([{
            'platform': 'whatsapp', 'profile': 'owner', 'chat_id': self.chat}]))
        self.owner.mkdir(parents=True)
        self.addCleanup(close_all_under, self.home)
        path = self.owner / 'john.db'
        _init_business_db(path)
        self.store = Store(path)
        self.addCleanup(self.store.close)
        self.settings = {'JOHN_DB_PATH': str(path), 'JOHN_OWNER_IDS': '15551230001'}
        self.enterContext(patch('agent.secret_scope.get_secret', side_effect=self.settings.get))
        self.sender = send_message_tool
        self.cron = scheduler_delivery
        already_installed = getattr(self.cron._resolve_target_transport, '_john_shared_delivery', False)
        for module, name in [(self.sender, '_handle_send'), (self.sender, '_mirror_sent_message'),
                             (self.cron, '_resolve_target_transport'), (self.cron, '_maybe_mirror_cron_delivery')]:
            installed = getattr(module, name)
            self.addCleanup(setattr, module, name, installed)
            # Earlier plugin discovery may have installed closures from a different
            # module instance. Rebind all four hooks to this fixture's clock.
            if already_installed:
                setattr(module, name, getattr(installed, '__wrapped__', installed))
        install()
        install()
        self.event = SimpleNamespace(source=SimpleNamespace(
            platform=Platform.WHATSAPP, chat_type='dm', chat_id=self.chat, user_id=self.chat),
            text='Ok masukin todo', channel_prompt='')
        self.bridge = self.enterContext(patch.object(self.sender, '_send_to_platform',
                                                     return_value={'success': True}))

    def send(self, text='Isi EPBM sampai 22 Desember https://studentportal.ipb.ac.id'):
        return json.loads(self.sender._handle_send({'target': 'whatsapp:' + self.chat, 'message': text}))

    def pending(self, **kw):
        from john.shared_delivery import take_pending_delivery
        return take_pending_delivery(self.store, self.event, self.settings.get, **kw)

    def test_real_session_receives_one_copy_and_primary_receives_none(self):
        from hermes_state_registry import acquire, release_or_close
        db = acquire()
        self.addCleanup(release_or_close, db)
        db.create_session('owner-dm', 'whatsapp', session_key='dm', chat_id=self.chat, user_id=self.chat)
        result = self.send()
        self.assertTrue(result.get('mirrored'), result)
        self.bridge.assert_awaited_once()
        messages = db.get_messages('owner-dm')
        self.assertEqual(len(messages), 1)
        self.assertIn('Isi EPBM sampai 22 Desember https://studentportal.ipb.ac.id', messages[0]['content'])
        self.assertFalse((self.home / 'state.db').exists())
        self.assertEqual(self.pending(), '')

    def test_no_session_next_owner_dm_only_and_only_once(self):
        self.assertTrue(self.send()['success'])
        self.event.source.chat_type = 'group'
        self.assertEqual(self.pending(), '')
        self.event.source.chat_type = 'dm'
        self.event.source.user_id = '999@c.us'
        self.assertEqual(self.pending(), '')
        self.event.source.chat_id = self.event.source.user_id = '15551230001@c.us'
        self.assertIn('EPBM', self.pending())
        self.assertEqual(self.pending(), '')

    def test_unquoted_followup_gets_reference_below_system_prompt(self):
        from gateway.platforms.event import MessageEvent, MessageType
        from gateway.session import SessionSource
        from john.inbound import pre_gateway_dispatch

        self.assertTrue(self.send()['success'])
        self.event.raw_message = {'timestamp': 1234567890}
        self.assertEqual(self.pending(), '')
        event = MessageEvent(text='Ok masukin todo', message_type=MessageType.TEXT,
                             source=SessionSource(platform=Platform.WHATSAPP, chat_type='dm',
                                                  chat_id=self.chat, user_id=self.chat))
        self.settings['JOHN_KNOWLEDGE_ROOT'] = str(self.owner / 'knowledge')
        with patch('john.persona.speaker_prompt', return_value='speaker'):
            pre_gateway_dispatch(event)
        self.assertIn('EPBM', event.channel_context)
        self.assertNotIn('EPBM', event.channel_prompt)
        self.assertEqual(event.text, 'Ok masukin todo')
        self.event.raw_message = {}
        self.assertEqual(self.pending(), '')

    def test_failed_partial_skipped_and_context_error_never_resend(self):
        for receipt in ({'success': False}, {'success': True, 'partial_success': True},
                        {'success': True, 'skipped': True}):
            self.bridge.return_value = receipt
            self.send()
            self.assertEqual(self.pending(), '')
        self.bridge.return_value = {'success': True}
        with patch('john.shared_delivery._remember', side_effect=OSError):
            self.assertTrue(self.send()['success'])
        self.assertEqual(self.bridge.await_count, 4)
        self.assertEqual(get_hermes_home(), self.owner)

    def test_cron_fallback_expires_and_respects_quotes_and_reset(self):
        def notify(message):
            self.cron._maybe_mirror_cron_delivery({'no_agent': True, 'script': 'john-agenda-1.py'},
                                                   'whatsapp', self.chat, message)
        with patch('john.shared_delivery.now_ms', return_value=100000000):
            notify('lama')
            notify('baru')
            context = self.pending()
            self.assertLess(context.index('lama'), context.index('baru'))
            notify('expired')
        self.assertEqual(self.pending(), '')
        notify('reset')
        self.assertEqual(self.pending(discard=True), '')
        notify('other topic')
        self.event.reply_to_text = 'quoted'
        self.assertEqual(self.pending(), '')
        self.event.reply_to_text = ''
        self.assertEqual(self.pending(), '')


class ImitatedLabelTests(unittest.TestCase):
    """2026-12-31: notices welded onto replies taught the model to write labels until it was cut."""

    def test_notices_move_to_the_user_side_without_losing_text(self):
        from john.shared_delivery import _LABEL, _notices_to_user

        notice = _LABEL + '\nAudit lulus.'
        call = [{'id': 'c1', 'type': 'function', 'function': {'name': 'x', 'arguments': '{}'}}]
        history = [
            {'role': 'user', 'content': 'cek'},
            {'role': 'assistant', 'content': 'Siap.\n' + notice + '\n' + notice},
            {'role': 'user', 'content': 'gas'},
            {'role': 'assistant', 'content': notice},
            {'role': 'user', 'content': 'lagi'},
            {'role': 'assistant', 'content': notice, 'tool_calls': call},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': 'ok'},
            {'role': 'assistant', 'content': 'Beres.'},
            {'role': 'user', 'content': [{'type': 'text', 'text': 'foto'}]}]
        before = json.dumps(history)
        moved = _notices_to_user(history)
        self.assertEqual(json.dumps(history), before)
        self.assertEqual(moved, [
            {'role': 'user', 'content': 'cek'},
            {'role': 'assistant', 'content': 'Siap.'},
            {'role': 'user', 'content': f'{notice}\n{notice}\n\ngas\n\n{notice}\n\nlagi'},
            {'role': 'assistant', 'content': '', 'tool_calls': call},
            history[6], history[7],
            {'role': 'user', 'content': [{'type': 'text', 'text': notice}, {'type': 'text', 'text': 'foto'}]}])
        self.assertIs(_notices_to_user(moved), moved)
        # Nothing to attach a trailing notice to: leave the request alone.
        tail = history[:2]
        self.assertIs(_notices_to_user(tail), tail)

    def run_turn(self, reply, loop, history):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from hermes_cli.plugins import _delivery_manager
        from run_agent import AIAgent
        from john.shared_delivery import keep_labels_out_of_replies

        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if not data.get('model'):
                    self.send_response(404)
                    self.end_headers()
                    return
                requests.append(data['messages'])
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                try:
                    for piece in [reply, *[loop] * 2000]:
                        self.wfile.write(('data: ' + json.dumps({
                            'id': 'fixture', 'object': 'chat.completion.chunk', 'created': 0, 'model': 'fixture',
                            'choices': [{'index': 0, 'delta': {'content': piece}, 'finish_reason': None}],
                        }) + '\n\n').encode())
                except (BrokenPipeError, ConnectionResetError):
                    pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with patch.dict(_delivery_manager()._middleware, {'llm_execution': [keep_labels_out_of_replies]}):
            agent = AIAgent(
                model='fixture', provider='custom', base_url=f'http://127.0.0.1:{server.server_port}/v1',
                api_mode='chat_completions', api_key='fixture-not-a-secret', enabled_toolsets=[],
                max_iterations=2, quiet_mode=True, skip_context_files=True, skip_memory=True,
                skip_background_review=True, platform='verification', run_budget_seconds=20)
            agent._persist_disabled = True
            return agent.run_conversation('Gas', conversation_history=history), requests

    def test_real_loop_keeps_the_reply_and_still_stops_true_repetition(self):
        from john.shared_delivery import _LABEL

        notice = _LABEL + '\nLord Rafid, gw mulai audit independen hasilnya.\n'
        history = [{'role': 'user', 'content': 'cek'}, {'role': 'assistant', 'content': 'Siap.\n' + notice}]
        result, requests = self.run_turn('Udah jalan, tinggal audit.\n', notice, history)
        self.assertEqual(result['final_response'], 'Udah jalan, tinggal audit.')
        self.assertTrue(result['completed'])
        self.assertNotIn(_LABEL, json.dumps([m for m in requests[0] if m['role'] == 'assistant']))
        self.assertIn('Pesan otomatis John', json.dumps([m for m in requests[0] if m['role'] == 'user']))
        self.assertEqual(len(requests), 1)

        result, requests = self.run_turn('Oke. ', 'Gw cek lagi antreannya sekarang dan langsung gw kabarin hasilnya. ' * 3, [])
        self.assertIn('Repetition Detected', result['final_response'])
        self.assertFalse(result['completed'])
        self.assertEqual(len(requests), 1)
