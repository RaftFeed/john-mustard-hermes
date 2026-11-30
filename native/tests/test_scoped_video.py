import asyncio
import base64
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.attachments import analyze_video, current_video, record_video, register


class ScopedVideoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.video = self.root / 'incoming.mp4'
        self.video.write_bytes(b'synthetic-video')
        self.config = {'JOHN_OWNER_IDS': '15551230001', 'JOHN_MEDIA_CACHE_ROOTS': str(self.root)}
        self.source = SimpleNamespace(platform=SimpleNamespace(value='whatsapp'), chat_type='group',
                                      chat_id='12345@g.us', user_id='15551239999')
        self.event = SimpleNamespace(source=self.source, message_type=SimpleNamespace(value='video'),
                                     media_urls=[str(self.video)], message_id='fixture-message')
        self.session = {'HERMES_SESSION_PLATFORM': 'whatsapp', 'HERMES_SESSION_CHAT_TYPE': 'group',
                        'HERMES_SESSION_CHAT_ID': self.source.chat_id,
                        'HERMES_SESSION_USER_ID': self.source.user_id,
                        'HERMES_SESSION_MESSAGE_ID': self.event.message_id}

    def test_only_current_chat_sender_message_can_resolve_video(self):
        record_video(self.event, read_config=self.config.get, clock=lambda: 10)
        self.assertEqual(current_video(self.session.get, self.config.get, clock=lambda: 20), self.video)
        for field in ['CHAT_ID', 'USER_ID', 'MESSAGE_ID']:
            altered = {**self.session, 'HERMES_SESSION_' + field: 'other'}
            with self.assertRaises((ValueError, PermissionError)):
                current_video(altered.get, self.config.get, clock=lambda: 20)

    def test_expired_record_is_not_reused(self):
        record_video(self.event, read_config=self.config.get, clock=lambda: 10)
        with self.assertRaises(PermissionError):
            current_video(self.session.get, self.config.get, clock=lambda: 611)

    def test_arbitrary_owner_path_outside_attachment_cache_is_refused(self):
        self.config['JOHN_MEDIA_CACHE_ROOTS'] = str(self.root / 'other')
        with self.assertRaises(PermissionError):
            record_video(self.event, read_config=self.config.get, clock=lambda: 10)

    def test_registered_tool_awaits_analysis_for_the_authenticated_group_turn(self):
        from gateway.session_context import clear_session_vars, set_session_vars
        from tools.registry import ToolRegistry

        registry = ToolRegistry()
        register(SimpleNamespace(register_tool=registry.register))
        self.event.message_id = 'fixture-video-tool'
        record_video(self.event, read_config=self.config.get)
        tokens = set_session_vars(platform='whatsapp', chat_type='group', chat_id=self.source.chat_id,
                                  user_id=self.source.user_id, message_id=self.event.message_id)
        loop = asyncio.new_event_loop()
        self.addCleanup(loop.close)
        answer = {'success': True, 'analysis': 'A synthetic road scene.'}
        try:
            with patch('agent.secret_scope.get_secret', self.config.get), \
                    patch('model_tools._get_tool_loop', return_value=loop), \
                    patch('tools.vision_tools._handle_video_analyze',
                          AsyncMock(return_value=json.dumps(answer))) as analyze:
                result = registry.dispatch('john_attached_video', {'question': 'Apa yang terlihat?'})
                self.assertEqual(json.loads(result), answer)
                analyze.assert_awaited_once_with({'video_url': str(self.video), 'question': 'Apa yang terlihat?'})
        finally:
            clear_session_vars(tokens)

    def test_gemini_router_preserves_video_mime_in_supported_content_part(self):
        route = {'provider': 'custom', 'base_url': 'http://localhost:20128/v1'}
        with patch('tools.vision_tools._configured_aux_model', return_value='ag/test-model'), \
                patch('tools.vision_tools._cfg_auxiliary', return_value=route), \
                patch('tools.vision_tools._call_vision_llm',
                      AsyncMock(return_value='Layar merah.')) as gateway:
            result = asyncio.run(analyze_video(self.video, 'Apa warnanya?'))
        self.assertEqual(json.loads(result), {'success': True, 'analysis': 'Layar merah.'})
        gateway.assert_awaited_once()
        options = gateway.await_args.args[0]
        self.assertEqual(options['model'], 'ag/test-model')
        part = options['messages'][0]['content'][1]
        self.assertEqual(part, {'type': 'image_url', 'image_url': {
            'url': 'data:video/mp4;base64,' + base64.b64encode(self.video.read_bytes()).decode('ascii')}})

    def test_quoted_video_and_multi_attachment_recorded_by_record_video(self):
        photo = self.root / 'pic.jpg'
        photo.write_bytes(b'jpg')
        quoted_event = SimpleNamespace(
            source=self.source,
            message_type=SimpleNamespace(value='text'),
            media_urls=[str(photo), str(self.video)],
            media_types=['image/jpeg', 'video/mp4'],
            message_id='quoted-vid-msg',
        )
        self.assertTrue(record_video(quoted_event, read_config=self.config.get, clock=lambda: 100))
        sess = {**self.session, 'HERMES_SESSION_MESSAGE_ID': 'quoted-vid-msg'}
        self.assertEqual(current_video(sess.get, self.config.get, clock=lambda: 110), self.video)

    def test_gif_storyboard_analysis_uses_vision_on_non_ag_model(self):
        from PIL import Image

        gif_path = self.root / 'anim.gif'
        f1 = Image.new('RGB', (20, 20), (255, 0, 0))
        f2 = Image.new('RGB', (20, 20), (0, 255, 0))
        f1.save(gif_path, format='GIF', save_all=True, append_images=[f2], duration=100, loop=0)

        captured = {}

        async def fake_vision(image_url, prompt, model=None, **_kw):
            captured['exists'] = Path(image_url).is_file()
            captured['prompt'] = prompt
            captured['model'] = model
            return json.dumps({'success': True, 'analysis': 'GIF merah ke hijau.'})

        vision_mod = SimpleNamespace(
            _configured_aux_model=lambda *_args, **_kw: 'cx/gpt-6-luna',
            _cfg_auxiliary=lambda *_args, **_kw: {'provider': 'custom', 'base_url': 'http://localhost:20128/v1'},
            _detect_video_mime_type=lambda _p: None,
            vision_analyze_tool=fake_vision,
        )
        tools_pkg = SimpleNamespace(vision_tools=vision_mod)
        with patch.dict(sys.modules, {'tools': tools_pkg, 'tools.vision_tools': vision_mod}):
            result = asyncio.run(analyze_video(gif_path, 'Apa isi GIF ini?'))

        self.assertEqual(json.loads(result), {'success': True, 'analysis': 'GIF merah ke hijau.'})
        self.assertTrue(captured['exists'])
        self.assertEqual(captured['model'], 'cx/gpt-6-luna')
        self.assertIn('Apa isi GIF ini?', captured['prompt'])

    def test_non_custom_provider_delegates_to_upstream_handle_video_analyze(self):
        answer = {'success': True, 'analysis': 'Video via upstream handler.'}
        vision_mod = SimpleNamespace(
            _configured_aux_model=lambda *_args, **_kw: 'openai/gpt-4o',
            _cfg_auxiliary=lambda *_args, **_kw: {},
            _detect_video_mime_type=lambda _p: 'video/mp4',
            _handle_video_analyze=AsyncMock(return_value=json.dumps(answer)),
        )
        tools_pkg = SimpleNamespace(vision_tools=vision_mod)
        with patch.dict(sys.modules, {'tools': tools_pkg, 'tools.vision_tools': vision_mod}):
            result = asyncio.run(analyze_video(self.video, 'Ada apa di video?'))
        self.assertEqual(json.loads(result), answer)
        vision_mod._handle_video_analyze.assert_awaited_once_with(
            {'video_url': str(self.video), 'question': 'Ada apa di video?'}
        )
