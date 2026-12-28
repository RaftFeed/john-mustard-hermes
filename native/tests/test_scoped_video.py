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
        import upstream  # noqa: F401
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
        import upstream  # noqa: F401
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

    def test_video_size_limit_allows_whatsapp_clips_above_10mb_and_rejects_above_64mb(self):
        from john.attachments import MAX_VIDEO_BYTES, permitted

        target_name = self.video.name
        orig_stat = Path.stat

        def fake_stat(self_path, *args, **kwargs):
            st = orig_stat(self_path, *args, **kwargs)
            if self_path.name == target_name:
                return SimpleNamespace(st_mode=st.st_mode, st_size=size_box[0])
            return st

        size_box = [11 * 1024 * 1024]  # 11 MiB (normal 30s 1080p WA clip)
        with patch.object(Path, 'stat', fake_stat):
            self.assertEqual(permitted(self.video, [str(self.root)]), self.video.resolve())
            self.assertTrue(record_video(self.event, read_config=self.config.get, clock=lambda: 50))
            size_box[0] = MAX_VIDEO_BYTES + 1
            with self.assertRaises(PermissionError):
                permitted(self.video, [str(self.root)])

    def test_oversized_native_video_transcodes_compact_mp4_and_handles_str_path(self):
        from john.attachments import MAX_NATIVE_INLINE_BYTES

        compact_bytes = b'compact-mp4-data'

        def fake_transcode(_src, dst, **_kw):
            out = Path(dst)
            out.write_bytes(compact_bytes)
            return out

        seen = {}

        async def fake_run_analysis(kind, media_ref, prompt, model, stage):
            analysis, _ = await stage(prompt, {}, [])
            return json.dumps({'success': True, 'analysis': analysis})

        async def fake_call_llm(options, _msg):
            seen['options'] = options
            return 'Video Red Strings teranalisis utuh.'

        def fake_data_url(p, mime):
            self.assertIsInstance(p, Path)
            return f'data:{mime};base64,' + base64.b64encode(p.read_bytes()).decode('ascii')

        vision_mod = SimpleNamespace(
            _configured_aux_model=lambda *_a, **_k: 'ag/gemini-4-hydrogen-medium',
            _cfg_auxiliary=lambda *_a, **_k: {'provider': 'custom', 'base_url': 'http://localhost:20128/v1'},
            _detect_video_mime_type=lambda _p: 'video/mp4',
            _video_to_base64_data_url=fake_data_url,
            _media_messages=lambda prompt, part_type, url: [{'role': 'user', 'content': [{'type': 'text', 'text': prompt}, {'type': part_type, 'image_url': {'url': url}}]}],
            _aux_call_kwargs=lambda messages, model, timeout, min_timeout=None: {'messages': messages, 'model': model, 'timeout': timeout},
            _call_vision_llm=fake_call_llm,
            _run_analysis=fake_run_analysis,
        )
        safety_mod = SimpleNamespace(raise_if_read_blocked=lambda _p: None)
        target_name = self.video.name
        orig_stat = Path.stat

        def fake_stat(self_path, *args, **kwargs):
            st = orig_stat(self_path, *args, **kwargs)
            if self_path.name == target_name:
                return SimpleNamespace(st_mode=st.st_mode, st_size=MAX_NATIVE_INLINE_BYTES + 5 * 1024 * 1024)
            return st

        with patch.dict(sys.modules, {
            'tools': SimpleNamespace(vision_tools=vision_mod),
            'tools.vision_tools': vision_mod,
            'agent': SimpleNamespace(file_safety=safety_mod),
            'agent.file_safety': safety_mod,
        }), patch.object(Path, 'stat', fake_stat), \
                patch('john.attachments._transcode_compact_mp4', side_effect=fake_transcode) as mock_tc:
            # Pass str path (not Path) to verify Path normalization avoids str.read_bytes bug.
            res = asyncio.run(analyze_video(str(self.video), 'Apa isi videonya?'))

        self.assertEqual(json.loads(res), {'success': True, 'analysis': 'Video Red Strings teranalisis utuh.'})
        mock_tc.assert_called_once()
        part = seen['options']['messages'][0]['content'][1]
        self.assertEqual(
            part['image_url']['url'],
            'data:video/mp4;base64,' + base64.b64encode(compact_bytes).decode('ascii'),
        )

    def test_oversized_native_video_falls_back_to_storyboard_when_transcode_unavailable(self):
        from john.attachments import MAX_NATIVE_INLINE_BYTES

        async def fake_vision(image_url, prompt, model=None, **_kw):
            return json.dumps({'success': True, 'analysis': 'Fallback storyboard sukses.'})

        vision_mod = SimpleNamespace(
            _configured_aux_model=lambda *_a, **_k: 'ag/gemini-4-hydrogen-medium',
            _cfg_auxiliary=lambda *_a, **_k: {'provider': 'custom', 'base_url': 'http://localhost:20128/v1'},
            _detect_video_mime_type=lambda _p: 'video/mp4',
            _run_analysis=AsyncMock(side_effect=AssertionError('Must not send >6MB raw video to native endpoint')),
            vision_analyze_tool=fake_vision,
        )
        target_name = self.video.name
        orig_stat = Path.stat

        def fake_stat(self_path, *args, **kwargs):
            st = orig_stat(self_path, *args, **kwargs)
            if self_path.name == target_name:
                return SimpleNamespace(st_mode=st.st_mode, st_size=MAX_NATIVE_INLINE_BYTES + 1024)
            return st

        with patch.dict(sys.modules, {
            'tools': SimpleNamespace(vision_tools=vision_mod),
            'tools.vision_tools': vision_mod,
        }), patch.object(Path, 'stat', fake_stat), \
                patch('john.attachments._transcode_compact_mp4', return_value=None), \
                patch('john.attachments._build_storyboard_jpeg', side_effect=lambda _s, dst: Path(dst).write_bytes(b'jpg')), \
                patch('john.attachments._extract_video_transcript', return_value='halo semua'):
            res = asyncio.run(analyze_video(self.video, 'Isi video?'))

        self.assertEqual(json.loads(res), {'success': True, 'analysis': 'Fallback storyboard sukses.'})
        vision_mod._run_analysis.assert_not_awaited()

    def test_5mb_video_transcodes_under_9router_5mb_base64_drop_limit_and_missing_reply_falls_back(self):
        from john.attachments import MAX_NATIVE_INLINE_BYTES

        # Raw threshold must stay strictly below 5 MiB base64 (5,242,880 * 3/4 = 3,932,160 bytes)
        self.assertLessEqual(MAX_NATIVE_INLINE_BYTES, 3_900_000)

        # If native provider silently drops media and replies "tidak ada video yang terlampir",
        # analyze_video must reject that false-success and fall back to storyboard + transcript.
        async def fake_vision(image_url, prompt, model=None, **_kw):
            return json.dumps({'success': True, 'analysis': 'Storyboard melihat Razita menggambar.'})

        vision_mod = SimpleNamespace(
            _configured_aux_model=lambda *_a, **_k: 'ag/gemini-4-hydrogen-medium',
            _cfg_auxiliary=lambda *_a, **_k: {'provider': 'custom', 'base_url': 'http://localhost:20128/v1'},
            _detect_video_mime_type=lambda _p: 'video/mp4',
            _run_analysis=AsyncMock(return_value=json.dumps({
                'success': True,
                'analysis': 'Maaf, tidak ada video yang terlampir atau tersedia untuk saya lihat dan dengar.',
            })),
            vision_analyze_tool=fake_vision,
        )
        with patch.dict(sys.modules, {
            'tools': SimpleNamespace(vision_tools=vision_mod),
            'tools.vision_tools': vision_mod,
        }), patch('john.attachments._build_storyboard_jpeg', side_effect=lambda _s, dst: Path(dst).write_bytes(b'jpg')), \
                patch('john.attachments._extract_video_transcript', return_value=''):
            res = asyncio.run(analyze_video(self.video, 'Razita lagi apa?'))

        self.assertEqual(json.loads(res), {'success': True, 'analysis': 'Storyboard melihat Razita menggambar.'})

    def test_adaptive_video_profiles_scale_bitrate_by_duration_and_skip_extreme_lengths(self):
        from john.attachments import MAX_NATIVE_INLINE_BYTES, _adaptive_video_profiles, _transcode_compact_mp4

        # 30s clip: fast CRF pass first, followed by VBV fallback
        short = _adaptive_video_profiles(30.0)
        self.assertEqual(short[0]['mode'], 'crf')
        self.assertEqual(short[1]['mode'], 'cbr')

        # 180s (3 min) & 300s (5 min) clips: go straight to duration-targeted VBV bitrate fitting <= 3.8 MB
        for dur in (180.0, 300.0):
            profs = _adaptive_video_profiles(dur)
            self.assertGreaterEqual(len(profs), 2)
            self.assertEqual(profs[0]['mode'], 'cbr')
            est_bytes = (profs[0]['video_kbps'] + profs[0]['audio_kbps']) * 1000 / 8 * dur
            self.assertLessEqual(est_bytes, MAX_NATIVE_INLINE_BYTES)

        # 15 min clip (900s): skip native transcode immediately (falls back to storyboard + Whisper)
        self.assertEqual(_adaptive_video_profiles(900.0), ())
        with patch('john.attachments._find_binary', return_value='/usr/bin/ffmpeg'), \
                patch('john.attachments._probe_duration_seconds', return_value=900.0), \
                patch('john.attachments.subprocess.run') as mock_run:
            self.assertIsNone(_transcode_compact_mp4(self.video, self.root / 'out.mp4'))
            mock_run.assert_not_called()

        # 3 min clip invokes ffmpeg with -b:v and -maxrate VBV flags
        out_path = self.root / 'compact_3m.mp4'

        def fake_run(cmd, **_kw):
            out_path.write_bytes(b'x' * 1024)
            return SimpleNamespace(returncode=0)

        with patch('john.attachments._find_binary', return_value='/usr/bin/ffmpeg'), \
                patch('john.attachments._probe_duration_seconds', return_value=180.0), \
                patch('john.attachments.subprocess.run', side_effect=fake_run) as mock_run:
            result = _transcode_compact_mp4(self.video, out_path)
        self.assertEqual(result, out_path)
        argv = mock_run.call_args.args[0]
        self.assertIn('-b:v', argv)
        self.assertIn('-maxrate', argv)
        self.assertIn('-bufsize', argv)
