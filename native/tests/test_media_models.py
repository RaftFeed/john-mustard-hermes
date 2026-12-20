import asyncio
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))


class MediaModelsAndStickerTests(unittest.TestCase):
    def test_resolve_media_model_replaces_dead_ag_and_tracks_active_vision_default(self):
        from media_models import resolve_media_model

        self.assertEqual(resolve_media_model({'model': {'default': 'cx/gpt-6-luna'}}), 'cx/gpt-6-luna')
        self.assertEqual(resolve_media_model({'model': {'default': 'cx/gpt-6.2-sol'}}), 'cx/gpt-6.2-sol')
        self.assertEqual(resolve_media_model({'model': {'default': 'qd/gmodel'}}), 'qd/gmodel')
        self.assertEqual(resolve_media_model({'model': {'default': 'ag/gemini-3.8-flash-high'}}), 'cx/gpt-6-luna')
        self.assertEqual(resolve_media_model({}), 'cx/gpt-6-luna')

    def test_resolve_video_model_selects_native_gemini_for_video_audio(self):
        from media_models import resolve_video_model

        self.assertEqual(resolve_video_model({'model': {'default': 'ag/gemini-4-hydrogen-medium'}}), 'ag/gemini-4-hydrogen-medium')
        self.assertEqual(resolve_video_model({'model': {'default': 'cx/gpt-6-luna'}}), 'ag/gemini-helium-medium')
        self.assertEqual(resolve_video_model({'model': {'default': 'ag/gemini-helium-high'}}), 'ag/gemini-helium-high')
        self.assertEqual(resolve_video_model({}), 'ag/gemini-helium-medium')

    def test_animated_webp_renders_storyboard_in_cache_while_static_stays_webp(self):
        from john.inbound import route_sticker_to_vision

        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / 'image_cache'
            cache.mkdir()
            anim_path = cache / 'animated.webp'
            f1 = Image.new('RGB', (16, 16), (255, 0, 0))
            f2 = Image.new('RGB', (16, 16), (0, 255, 0))
            f1.save(anim_path, format='WEBP', save_all=True, append_images=[f2], duration=120, loop=0)

            static_path = cache / 'static.webp'
            f1.save(static_path, format='WEBP')

            outside_path = Path(tmp) / 'outside.webp'
            f1.save(outside_path, format='WEBP')

            source = SimpleNamespace(platform=SimpleNamespace(value='whatsapp'), chat_id='123@s.whatsapp.net')
            cfg = {'JOHN_MEDIA_CACHE_ROOTS': str(cache)}.get

            ev_anim = SimpleNamespace(
                source=source,
                message_type=SimpleNamespace(value='sticker'),
                media_urls=[str(anim_path)],
                media_types=['unknown'],
            )
            route_sticker_to_vision(ev_anim, read_config=cfg)
            self.assertEqual(len(ev_anim.media_urls), 1)
            self.assertTrue(ev_anim.media_urls[0].endswith('_frames.jpg'))
            self.assertTrue(Path(ev_anim.media_urls[0]).is_file())
            self.assertEqual(Path(ev_anim.media_urls[0]).parent, cache)
            self.assertEqual(ev_anim.media_types, ['image/jpeg'])

            # Quoted animated WebP on text message
            ev_quoted = SimpleNamespace(
                source=source,
                message_type=SimpleNamespace(value='text'),
                media_urls=[str(anim_path)],
                media_types=['image/webp'],
            )
            route_sticker_to_vision(ev_quoted, read_config=cfg)
            self.assertTrue(ev_quoted.media_urls[0].endswith('_frames.jpg'))
            self.assertEqual(ev_quoted.media_types, ['image/jpeg'])

            # Static WebP stays image/webp
            ev_static = SimpleNamespace(
                source=source,
                message_type=SimpleNamespace(value='sticker'),
                media_urls=[str(static_path)],
                media_types=['unknown'],
            )
            route_sticker_to_vision(ev_static, read_config=cfg)
            self.assertEqual(ev_static.media_urls, [str(static_path)])
            self.assertEqual(ev_static.media_types, ['image/webp'])

            # Outside cache dropped for sticker turn
            ev_outside = SimpleNamespace(
                source=source,
                message_type=SimpleNamespace(value='sticker'),
                media_urls=[str(outside_path)],
                media_types=['unknown'],
            )
            route_sticker_to_vision(ev_outside, read_config=cfg)
            self.assertEqual(ev_outside.media_urls, [])

    def test_vision_resilience_retries_once_on_502_with_fallback_model(self):
        from john.attachments import install_vision_resilience

        calls = []

        async def fake_vision_analyze_tool(image_url, user_prompt, model=None, task_id=None, region=None):
            calls.append(model)
            if len(calls) == 1:
                return json.dumps({
                    'success': False,
                    'error': "Error code: 502 - {'error': {'code': 'bad_gateway', 'message': 'upstream error: no active connections for provider: antigravity'}}",
                })
            return json.dumps({'success': True, 'analysis': 'Terlihat screenshot WhatsApp.'})

        vision_mod = SimpleNamespace(
            vision_analyze_tool=fake_vision_analyze_tool,
            _configured_aux_model=lambda *_args, **_kw: 'ag/gemini-3.8-flash',
        )
        tools_pkg = SimpleNamespace(vision_tools=vision_mod)
        aux_mod = SimpleNamespace(_read_main_model=lambda: 'cx/gpt-6-luna')
        agent_pkg = SimpleNamespace(auxiliary_client=aux_mod)

        with patch.dict(sys.modules, {
            'tools': tools_pkg,
            'tools.vision_tools': vision_mod,
            'agent': agent_pkg,
            'agent.auxiliary_client': aux_mod,
        }):
            install_vision_resilience()
            result = asyncio.run(vision_mod.vision_analyze_tool('/tmp/img.jpg', 'jelaskan', 'ag/gemini-3.8-flash'))

        parsed = json.loads(result)
        self.assertTrue(parsed['success'])
        self.assertIn('screenshot', parsed['analysis'])
        self.assertEqual(calls, ['ag/gemini-3.8-flash', 'cx/gpt-6-luna'])


if __name__ == '__main__':
    unittest.main()
