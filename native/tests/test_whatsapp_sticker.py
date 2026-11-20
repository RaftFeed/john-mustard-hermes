from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

import upstream  # noqa: F401
from gateway.config import Platform
from gateway.run import _event_media_is_image
from plugins.platforms.whatsapp.adapter import WhatsAppAdapter

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.inbound import pre_gateway_dispatch


class WhatsAppStickerTests(unittest.IsolatedAsyncioTestCase):
    async def test_direct_and_addressed_quoted_stickers_reach_native_vision(self):
        adapter = WhatsAppAdapter.__new__(WhatsAppAdapter)
        adapter.platform = Platform.WHATSAPP
        adapter.build_source = lambda **values: SimpleNamespace(platform=Platform.WHATSAPP, **values)
        adapter.config = SimpleNamespace(extra={'require_mention': True})
        adapter._is_group_allowed = lambda _: True
        adapter._is_dm_intake_allowed = lambda _: True
        adapter._whatsapp_free_response_chats = lambda: set()
        adapter._mention_patterns = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / 'cache'
            cache.mkdir()
            sticker = cache / 'sticker.webp'
            Image.new('RGB', (4, 4), 'red').save(sticker)
            outside = root / 'outside.webp'
            outside.touch()
            direct = {'chatId': '15551230002@s.whatsapp.net', 'senderId': '15551230002@s.whatsapp.net',
                      'messageId': 'sticker-id', 'body': '[Sticker]', 'hasMedia': True,
                      'mediaType': 'sticker', 'mime': 'image/webp',
                      'mediaUrls': [str(sticker), str(outside), 'relative.webp']}
            group = {'chatId': '12345@g.us', 'senderId': direct['senderId'], 'isGroup': True,
                     'botIds': ['90000@lid'], 'messageId': 'reply-id', 'body': '@John lihat ini',
                     'hasQuotedMessage': True, 'quotedMessageId': direct['messageId'],
                     'quotedParticipant': direct['senderId'], 'quotedMediaType': 'sticker',
                     'quotedMediaUrls': [str(sticker)], 'quotedText': 'sent a sticker'}
            with (patch('plugins.platforms.whatsapp.adapter._cache_dirs', return_value=(cache,)),
                  patch('agent.secret_scope.get_secret', return_value=''),
                  patch('john.message_evidence.capture_message')):
                dm = await adapter._build_message_event(direct)
                self.assertFalse(_event_media_is_image(dm, 0))
                pre_gateway_dispatch(dm)
                self.assertEqual(dm.media_urls, [str(sticker)])
                self.assertEqual(dm.media_types, ['image/webp'])
                self.assertTrue(_event_media_is_image(dm, 0))

                self.assertIsNone(await adapter._build_message_event(group))
                quote = await adapter._build_message_event({**group, 'mentionedIds': ['90000@lid']})
                self.assertIsNone(pre_gateway_dispatch(quote))
                self.assertEqual(quote.media_urls, [str(sticker)])
                self.assertTrue(_event_media_is_image(quote, 0))

                sticker.unlink()
                missing = await adapter._build_message_event(direct)
                pre_gateway_dispatch(missing)
                self.assertEqual(missing.media_urls, [])
                self.assertEqual(missing.text, '[Sticker]')
