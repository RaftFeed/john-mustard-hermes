import unittest
from pathlib import Path
import sys
from unittest.mock import patch

import upstream  # noqa: F401
from gateway.config import Platform
from gateway.platforms.event import MessageEvent, MessageType
from gateway.session import SessionSource
sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.inbound import capture_photo, pre_gateway_dispatch
import test_logbook as fixtures


class InboundLogbookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.LogbookTests.setUpClass()
        cls.addClassCleanup(fixtures.LogbookTests.doClassCleanups)

    setUp = fixtures.LogbookTests.setUp

    def event(self, text='logbook kegiatan', *, group=False, user_id='90001@lid'):
        source = SessionSource(platform=Platform.WHATSAPP, chat_type='group' if group else 'dm',
                               chat_id='12345@g.us' if group else user_id, user_id=user_id)
        return MessageEvent(text=text, message_type=MessageType.PHOTO, source=source,
                            message_id='inbound-fixture', media_urls=[str(self.photo)], media_types=['image/jpeg'])

    def config(self, key, default=''):
        return {'JOHN_OWNER_IDS': '15551230001,90001@lid', 'JOHN_DB_PATH': str(self.database),
                'JOHN_VAULT_ROOT': str(self.vault.root), 'JOHN_MEDIA_CACHE_ROOTS': str(self.cache),
                'JOHN_KNOWLEDGE_ROOT': str(self.vault.root.parent / 'knowledge')}.get(key, default)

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

    def test_native_group_guard_skips_before_context_or_storage_access(self):
        event = self.event(group=True)
        event.raw_message = {'botIds': ['90000@lid'], 'body': '/help'}
        with patch('agent.secret_scope.get_secret', side_effect=AssertionError('must not read storage/config')):
            self.assertEqual(pre_gateway_dispatch(event), {'action': 'skip'})

    def test_speaker_context_and_photo_rewrite_are_composed(self):
        event = self.event()
        event.channel_prompt = 'existing platform hint'
        with patch('agent.secret_scope.get_secret', side_effect=self.config):
            result = pre_gateway_dispatch(event)
        self.assertIn('existing platform hint', event.channel_prompt)
        self.assertIn('KONTEKS JOHN UNTUK PENGIRIM', event.channel_prompt)
        self.assertIn('Draft ID', result['text'])

    def test_non_logbook_photo_is_ignored_unless_enabled(self):
        self.assertIsNone(capture_photo(self.event('lihat gambar ini'), read_config=self.config))
        self.assertEqual(capture_photo(self.event('ini nota makan'), read_config=self.config)['action'], 'rewrite')
        self.store.set_setting('logbook_enabled', '1')
        self.assertEqual(capture_photo(self.event('lihat gambar ini'), read_config=self.config)['action'], 'rewrite')

    def test_non_owner_dm_financial_photo_is_captured(self):
        self.store.save_contact(self.caller, 'Teman Whitelist', '628999999999')
        non_owner_event = self.event('ini struk belanja', user_id='628999999999@s.whatsapp.net')
        res = capture_photo(non_owner_event, read_config=self.config)
        self.assertIsNotNone(res)
        self.assertEqual(res['action'], 'rewrite')

        # Non-whitelisted user photo must be ignored completely
        stranger_event = self.event('ini struk belanja', user_id='628111111111@s.whatsapp.net')
        self.assertIsNone(capture_photo(stranger_event, read_config=self.config))

    def test_plain_text_reset_rewrites_for_owner(self):
        event = MessageEvent(text='reset chat', message_type=MessageType.TEXT,
                             source=SessionSource(platform=Platform.WHATSAPP, chat_type='dm',
                                                  chat_id='90001@lid', user_id='90001@lid'),
                             message_id='test-reset-1')
        with patch('agent.secret_scope.get_secret', side_effect=self.config):
            result = pre_gateway_dispatch(event)
        self.assertEqual(result, {'action': 'rewrite', 'text': '/reset'})

    def test_plain_text_reset_ignores_non_owner(self):
        event = MessageEvent(text='reset chat', message_type=MessageType.TEXT,
                             source=SessionSource(platform=Platform.WHATSAPP, chat_type='dm',
                                                  chat_id='11111@c.us', user_id='11111@c.us'),
                             message_id='test-reset-2')
        with patch('agent.secret_scope.get_secret', side_effect=self.config):
            result = pre_gateway_dispatch(event)
        self.assertNotEqual(result, {'action': 'rewrite', 'text': '/reset'})

    def test_failed_capture_does_not_claim_draft_saved(self):
        original = self.config
        def config(key, default=''):
            return '/missing/native.db' if key == 'JOHN_DB_PATH' else original(key, default)
        result = capture_photo(self.event(), read_config=config)
        self.assertNotIn('Draft ID', result['text'])
        self.assertIn('belum tersimpan', result['text'])

    def test_pending_action_rewrite_preserves_speaker_context(self):
        dm_source = SessionSource(platform=Platform.WHATSAPP, chat_type='dm',
                                  chat_id='90001@lid', user_id='90001@lid')
        first = MessageEvent(text='tambahin ke todo', message_type=MessageType.TEXT,
                             source=dm_source, message_id='pending-1')
        second = MessageEvent(text='beli ayam', message_type=MessageType.TEXT,
                              source=dm_source, message_id='pending-2')
        with patch('agent.secret_scope.get_secret', side_effect=self.config):
            self.assertIsNone(pre_gateway_dispatch(first))
            result = pre_gateway_dispatch(second)
        self.assertEqual(result, {'action': 'rewrite', 'text': 'tambahin ke todo: beli ayam'})
        self.assertIn('KONTEKS JOHN UNTUK PENGIRIM', second.channel_prompt)
        self.assertIn('Lord Rafid', second.channel_prompt)
        self.assertIn('dilarang keras memanggil Mas', second.channel_prompt)

    def test_whitelisted_lid_dm_captures_photo_and_handles_draft_error_without_closed_store(self):
        import json
        import tempfile
        self.store.save_contact(self.caller, 'Teman LID', '628999999999')
        with tempfile.TemporaryDirectory() as session_dir:
            sdir = Path(session_dir)
            (sdir / 'lid-mapping-628999999999.json').write_text(json.dumps('77777'), encoding='utf-8')
            (sdir / 'lid-mapping-77777_reverse.json').write_text(json.dumps('628999999999'), encoding='utf-8')
            cfg = lambda k, d='': session_dir if k == 'JOHN_WHATSAPP_SESSION' else self.config(k, d)
            lid_event = self.event('ini struk belanja', user_id='77777@lid')
            res = capture_photo(lid_event, read_config=cfg)
            self.assertIsNotNone(res)
            self.assertEqual(res['action'], 'rewrite')
            self.assertIn('Draft ID', res['text'])

            # If drafting raises after store closes, except block must not touch closed store.
            with patch('john.inbound.Logbook.draft', side_effect=RuntimeError('boom')):
                err_res = capture_photo(self.event('ini struk belanja', user_id='77777@lid'), read_config=cfg)
            self.assertIsNotNone(err_res)
            self.assertIn('belum tersimpan', err_res['text'])

    def test_learning_hook_skipped_in_group_and_gated_in_dm(self):
        def cfg(key, default=''):
            if key == 'JOHN_LEARNING_ENABLED':
                return '1'
            return self.config(key, default)

        group_evt = MessageEvent(
            text='bukan gitu, panggil aku boss',
            message_type=MessageType.TEXT,
            source=SessionSource(platform=Platform.WHATSAPP, chat_type='group',
                                 chat_id='12345@g.us', user_id='90001@lid'),
            message_id='learn-grp-1',
            raw_message={'botIds': ['90000@lid'], 'mentionedIds': ['90000@lid'],
                         'body': 'bukan gitu, panggil aku boss'},
        )
        with patch('agent.secret_scope.get_secret', side_effect=cfg), \
             patch('john.learning.apply_hook') as mock_hook:
            pre_gateway_dispatch(group_evt)
        mock_hook.assert_not_called()

        dm_evt = MessageEvent(
            text='panggil aku lord',
            message_type=MessageType.TEXT,
            source=SessionSource(platform=Platform.WHATSAPP, chat_type='dm',
                                 chat_id='90001@lid', user_id='90001@lid'),
            message_id='learn-dm-1',
        )
        with patch('agent.secret_scope.get_secret', side_effect=cfg), \
             patch('john.learning.apply_hook') as mock_hook:
            pre_gateway_dispatch(dm_evt)
        mock_hook.assert_called_once()
        kwargs = mock_hook.call_args.kwargs
        self.assertTrue(kwargs['allow_preferences'])
        self.assertTrue(kwargs['allow_commitments'])
        self.assertTrue(kwargs['allow_corrections'])
        self.assertTrue(kwargs['allow_world'])
