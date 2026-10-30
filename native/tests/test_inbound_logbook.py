import unittest
from pathlib import Path
import sys

import upstream  # noqa: F401
from gateway.config import Platform
from gateway.platforms.event import MessageEvent, MessageType
from gateway.session import SessionSource
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.inbound import capture_photo
import test_logbook as fixtures


class InboundLogbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.LogbookTests.setUpClass()
        cls.addClassCleanup(fixtures.LogbookTests.doClassCleanups)

    setUp = fixtures.LogbookTests.setUp

    def event(self, text='logbook kegiatan', *, group=False):
        source = SessionSource(platform=Platform.WHATSAPP, chat_type='group' if group else 'dm',
                               chat_id='12345@g.us' if group else '90001@lid', user_id='90001@lid')
        return MessageEvent(text=text, message_type=MessageType.PHOTO, source=source,
                            message_id='inbound-fixture', media_urls=[str(self.photo)], media_types=['image/jpeg'])

    def config(self, key, default=''):
        return {'JOHN_OWNER_IDS': '15551230001,90001@lid', 'JOHN_DB_PATH': str(self.database),
                'JOHN_VAULT_ROOT': str(self.vault.root), 'JOHN_MEDIA_CACHE_ROOTS': str(self.cache)}.get(key, default)

    def test_hook_saves_draft_and_original_without_running_analysis(self):
        event = self.event()
        result = capture_photo(event, read_config=self.config)
        self.assertEqual(result['action'], 'rewrite')
        self.assertIn('Draft ID', result['text'])
        self.assertTrue(result['text'].startswith(event.text))
        self.assertEqual(len(self.logbook.entries(self.caller)), 1)
        capture_photo(event, read_config=self.config)
        self.assertEqual(len(self.logbook.entries(self.caller)), 1)

    def test_group_never_triggers_owner_logbook(self):
        def forbidden(*args):
            self.fail('Group must be rejected before reading owner configuration')
        self.assertIsNone(capture_photo(self.event(group=True), read_config=forbidden))

    def test_non_logbook_photo_is_ignored_unless_enabled(self):
        self.assertIsNone(capture_photo(self.event('lihat gambar ini'), read_config=self.config))
        self.store.set_setting('logbook_enabled', '1')
        self.assertEqual(capture_photo(self.event('lihat gambar ini'), read_config=self.config)['action'], 'rewrite')

    def test_failed_capture_does_not_claim_draft_saved(self):
        original = self.config
        def config(key, default=''):
            return '/missing/native.db' if key == 'JOHN_DB_PATH' else original(key, default)
        result = capture_photo(self.event(), read_config=config)
        self.assertNotIn('Draft ID', result['text'])
        self.assertIn('belum tersimpan', result['text'])
