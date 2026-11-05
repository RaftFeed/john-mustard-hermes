from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.attachments import current_video, record_video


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
