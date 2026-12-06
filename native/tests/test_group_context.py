"""Passive rolling 60-minute group context capture and ephemeral injection tests."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.group_context import (
    clear_memory,
    install_group_observer,
    install_group_queue_policy,
    latest_observed_group_video,
    observe_skipped_group_event,
    observe_unmentioned_message,
    observed_group_prompt,
)
from john.inbound import pre_gateway_dispatch


class FakeAdapter:
    def __init__(self, allowed_groups):
        self.allowed_groups = set(allowed_groups)

    @staticmethod
    def _is_broadcast_chat(chat_id):
        return chat_id.endswith('@broadcast') or chat_id == 'status@broadcast'

    def _is_group_allowed(self, chat_id):
        return chat_id in self.allowed_groups


def _seed_john_db(path, *, full_schema=True):
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(
            'CREATE TABLE contacts(name TEXT,phone TEXT,role TEXT,relationship TEXT);'
            'CREATE TABLE notes(id INTEGER,chat_id TEXT,key TEXT,content TEXT,updated_at INTEGER);'
        )
        if full_schema:
            connection.executescript(
                'CREATE TABLE todos(id INTEGER);'
                'CREATE TABLE reminders(id INTEGER);'
                'CREATE TABLE bot_settings(key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER);'
                'CREATE TABLE logbook_books(id INTEGER);'
                'CREATE TABLE logbook_entries(id INTEGER);'
            )
        connection.executemany(
            'INSERT INTO contacts VALUES (?,?,?,?)',
            [
                ('Mami', '15551230002', '', 'ibu'),
                ('Rafid', '15551230001', 'owner', 'anak'),
            ],
        )
        connection.commit()


class GroupContextTests(unittest.TestCase):
    def setUp(self):
        clear_memory()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / 'john.db'
        _seed_john_db(self.db_path, full_schema=True)
        self.session_dir = self.root / 'wa_session'
        self.session_dir.mkdir()
        (self.session_dir / 'lid-mapping-90002_reverse.json').write_text(json.dumps('15551230002'))
        (self.session_dir / 'lid-mapping-15551230002.json').write_text(json.dumps('90002'))
        self.cache_dir = self.root / 'image_cache'
        self.cache_dir.mkdir()
        self.config = {
            'JOHN_OWNER_IDS': '15551230001',
            'JOHN_DB_PATH': str(self.db_path),
            'JOHN_WHATSAPP_SESSION': str(self.session_dir),
            'JOHN_MEDIA_CACHE_ROOTS': str(self.cache_dir),
        }
        self.adapter = FakeAdapter(['12345@g.us'])

    def _addressed_event(self, chat_id='12345@g.us', sender='90002@lid', text='ini @John Mustard', msg_id='m-now'):
        source = SimpleNamespace(
            platform=SimpleNamespace(value='whatsapp'),
            chat_id=chat_id,
            user_id=sender,
            chat_type='group',
            user_name='Mami',
        )
        return SimpleNamespace(
            source=source,
            text=text,
            message_id=msg_id,
            channel_prompt='',
            media_urls=[],
            media_types=[],
            message_type=SimpleNamespace(value='text'),
            raw_message={
                'botIds': ['90000@lid'],
                'mentionedIds': ['90000@lid'],
                'body': text,
            },
        )

    def test_unmentioned_group_messages_and_photo_persist_across_cache_reset(self):
        photo = self.cache_dir / 'motor.jpg'
        photo.write_bytes(b'fake-jpeg')
        outside = self.root / 'secret.jpg'
        outside.write_bytes(b'nope')
        base_ts = 1795872540.0  # 20:29 WIB

        self.assertTrue(observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us',
            'isGroup': True,
            'senderId': '90002@lid',
            'botIds': ['90000@lid'],
            'messageId': 'm-photo',
            'timestamp': base_ts,
            'body': 'strip ma pelek...nye bagusss...biru tp stangnya knpa dbikin begitu yak',
            'hasMedia': True,
            'mediaType': 'image',
            'mediaUrls': [str(photo)],
        }, read_config=self.config.get, now=base_ts))

        self.assertTrue(observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us',
            'isGroup': True,
            'senderId': '15551230001@s.whatsapp.net',
            'botIds': ['90000@lid'],
            'messageId': 'm-rafid',
            'timestamp': base_ts + 180,
            'body': 'ngikutin stylenya motor listrik kali',
            'hasQuotedMessage': True,
            'quotedParticipant': '90002@lid',
            'quotedText': 'strip ma pelek...',
            'hasMedia': True,
            'mediaType': 'image',
            'mediaUrls': [str(outside)],  # Outside cache root must be rejected
        }, read_config=self.config.get, now=base_ts + 180))

        # Cold restart: clear memory and confirm SQLite bot_settings hydrates back.
        clear_memory()
        prompt = observed_group_prompt(
            self._addressed_event(),
            read_config=self.config.get,
            now=base_ts + 300,
        )
        self.assertIn('KONTEKS OBROLAN GRUP TERAKHIR', prompt)
        self.assertIn('Mami [Foto, file:', prompt)
        self.assertIn(str(photo.resolve()), prompt)
        self.assertNotIn(str(outside), prompt)
        self.assertIn('Rafid (membalas Mami: "strip ma pelek..."): ngikutin stylenya motor listrik kali', prompt)
        self.assertIn('vision_analyze', prompt)
        self.assertIn('web_search', prompt)

        from datetime import datetime, timedelta, timezone
        from john.store import Store
        date_wib = datetime.fromtimestamp(base_ts, timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        store = Store(self.db_path)
        try:
            logs = store.read_chat_logs_for_date(date_wib)
        finally:
            store.close()
        self.assertIn('12345@g.us', logs)
        self.assertEqual(len(logs['12345@g.us']['messages']), 2)

    def test_ttl_expiry_isolation_dedup_and_non_member_safety(self):
        from datetime import datetime, timedelta, timezone
        wib = timezone(timedelta(hours=7))
        # Yesterday 22:00 WIB -> today 00:35 WIB should expire; today 08:00 -> 14:00 (>1h same day) stays!
        t_yest = datetime(2026, 12, 2, 22, 0, tzinfo=wib).timestamp()
        t0 = datetime(2026, 12, 3, 14, 0, tzinfo=wib).timestamp()
        t_morning = datetime(2026, 12, 3, 8, 0, tzinfo=wib).timestamp()

        observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us', 'isGroup': True, 'senderId': '90002@lid',
            'botIds': ['90000@lid'], 'messageId': 'old-1', 'timestamp': t_yest, 'body': 'obrolan kemarin',
        }, read_config=self.config.get, now=t0)
        self.assertEqual(observed_group_prompt(self._addressed_event(), read_config=self.config.get, now=t0), '')

        # Same-day message >1h ago is retained
        observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us', 'isGroup': True, 'senderId': '90002@lid',
            'botIds': ['90000@lid'], 'messageId': 'same-day', 'timestamp': t_morning, 'body': 'pesan pagi tadi',
        }, read_config=self.config.get, now=t0)

        # Duplicate message_id, bot echo, broadcast, and unallowed group are ignored/isolated.
        observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us', 'isGroup': True, 'senderId': '90002@lid',
            'botIds': ['90000@lid'], 'messageId': 'dup-1', 'timestamp': t0, 'body': 'pesan baru',
        }, read_config=self.config.get, now=t0)
        observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us', 'isGroup': True, 'senderId': '90002@lid',
            'botIds': ['90000@lid'], 'messageId': 'dup-1', 'timestamp': t0, 'body': 'pesan baru',
        }, read_config=self.config.get, now=t0)
        self.assertFalse(observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us', 'isGroup': True, 'senderId': '90000@lid',
            'botIds': ['90000@lid'], 'messageId': 'bot-1', 'timestamp': t0, 'body': 'pesan bot',
        }, read_config=self.config.get, now=t0))
        self.assertFalse(observe_unmentioned_message(self.adapter, {
            'chatId': '67890@g.us', 'isGroup': True, 'senderId': '90002@lid',
            'botIds': ['90000@lid'], 'messageId': 'other-1', 'timestamp': t0, 'body': 'rahasia grup lain',
        }, read_config=self.config.get, now=t0))

        # Other group never sees 12345@g.us history.
        self.assertEqual(observed_group_prompt(self._addressed_event(chat_id='67890@g.us'), read_config=self.config.get, now=t0), '')
        prompt = observed_group_prompt(self._addressed_event(chat_id='12345@g.us'), read_config=self.config.get, now=t0)
        self.assertIn('pesan pagi tadi', prompt)
        self.assertEqual(prompt.count('pesan baru'), 1)
        self.assertNotIn('pesan bot', prompt)

        # Midnight grace check: 23:50 Dec 3 is kept at 00:15 Dec 4, dropped at 00:35 Dec 4.
        clear_memory()
        t_late = datetime(2026, 12, 3, 23, 50, tzinfo=wib).timestamp()
        t_grace = datetime(2026, 12, 4, 0, 15, tzinfo=wib).timestamp()
        t_after = datetime(2026, 12, 4, 0, 35, tzinfo=wib).timestamp()
        observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us', 'isGroup': True, 'senderId': '90002@lid',
            'botIds': ['90000@lid'], 'messageId': 'late-1', 'timestamp': t_late, 'body': 'lanjut besok ya',
        }, read_config=self.config.get, now=t_late)
        grace_prompt = observed_group_prompt(self._addressed_event(), read_config=self.config.get, now=t_grace)
        self.assertIn('lanjut besok ya', grace_prompt)
        self.assertNotIn('pesan pagi tadi', grace_prompt)
        self.assertEqual(observed_group_prompt(self._addressed_event(), read_config=self.config.get, now=t_after), '')

    def test_unmentioned_group_video_captured_and_isolated(self):
        vid = self.cache_dir / 'clip.mp4'
        vid.write_bytes(b'fake-mp4')
        outside = self.root / 'outside.mp4'
        outside.write_bytes(b'nope')
        t0 = 20000.0

        self.assertTrue(observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us',
            'isGroup': True,
            'senderId': '90002@lid',
            'botIds': ['90000@lid'],
            'messageId': 'm-vid-1',
            'timestamp': t0,
            'body': 'nih videonya',
            'hasMedia': True,
            'mediaType': 'video',
            'mediaUrls': [str(vid)],
        }, read_config=self.config.get, now=t0))

        # Outside cache rejected
        observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us',
            'isGroup': True,
            'senderId': '90002@lid',
            'botIds': ['90000@lid'],
            'messageId': 'm-vid-bad',
            'timestamp': t0 + 10,
            'body': 'video luar',
            'hasMedia': True,
            'mediaType': 'video',
            'mediaUrls': [str(outside)],
        }, read_config=self.config.get, now=t0 + 10)

        self.assertEqual(
            latest_observed_group_video('12345@g.us', database=self.db_path, now=t0 + 20),
            str(vid.resolve()),
        )
        self.assertEqual(
            latest_observed_group_video('67890@g.us', database=self.db_path, now=t0 + 20),
            '',
        )
        prompt = observed_group_prompt(self._addressed_event(), read_config=self.config.get, now=t0 + 20)
        self.assertIn('[Video, file:', prompt)
        self.assertIn('john_attached_video', prompt)

    def test_pre_gateway_dispatch_composes_observed_group_history(self):
        import importlib.util
        observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us', 'isGroup': True, 'senderId': '90002@lid',
            'botIds': ['90000@lid'], 'messageId': 'm-ctx', 'body': 'biru kocak stangnya',
        }, read_config=self.config.get)
        event = self._addressed_event()
        if importlib.util.find_spec('agent') is None:
            agent_pkg = SimpleNamespace()
            secret_mod = SimpleNamespace(get_secret=lambda k, d='': self.config.get(k, d))
            agent_pkg.secret_scope = secret_mod
            ctx_mgr = patch.dict(sys.modules, {'agent': agent_pkg, 'agent.secret_scope': secret_mod})
        else:
            ctx_mgr = patch('agent.secret_scope.get_secret', side_effect=lambda k, d='': self.config.get(k, d))
        with ctx_mgr:
            result = pre_gateway_dispatch(event)
        self.assertIsNone(result)
        self.assertIn('biru kocak stangnya', event.channel_prompt)
        self.assertIn('[KONTEKS JOHN UNTUK PENGIRIM PESAN SAAT INI]', event.channel_prompt)

    def test_stage2_skipped_group_event_still_persists_to_passive_buffer_and_daily_log(self):
        import importlib.util
        from datetime import datetime, timedelta, timezone
        from john.store import Store

        source = SimpleNamespace(
            platform=SimpleNamespace(value='whatsapp'),
            chat_id='12345@g.us',
            user_id='90002@lid',
            chat_type='group',
            user_name='Mami',
            chat_name='HS2R',
        )
        skipped_event = SimpleNamespace(
            source=source,
            text='brrti jon bisa baca chat kita dong',
            message_id='m-skip-1',
            channel_prompt='',
            media_urls=[],
            media_types=[],
            message_type=SimpleNamespace(value='text'),
            raw_message={
                'botIds': ['90000@lid'],
                'mentionedIds': [],
                'body': 'brrti jon bisa baca chat kita dong',
                'chatName': 'HS2R',
            },
        )
        if importlib.util.find_spec('agent') is None:
            agent_pkg = SimpleNamespace()
            secret_mod = SimpleNamespace(get_secret=lambda k, d='': self.config.get(k, d))
            agent_pkg.secret_scope = secret_mod
            ctx_mgr = patch.dict(sys.modules, {'agent': agent_pkg, 'agent.secret_scope': secret_mod})
        else:
            ctx_mgr = patch('agent.secret_scope.get_secret', side_effect=lambda k, d='': self.config.get(k, d))
        with ctx_mgr, patch('john.persona.addressed_group', return_value=False):
            result = pre_gateway_dispatch(skipped_event)
        self.assertEqual(result, {'action': 'skip'})
        prompt = observed_group_prompt(self._addressed_event(), read_config=self.config.get)
        self.assertIn('brrti jon bisa baca chat kita dong', prompt)

        today_wib = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        store = Store(self.db_path)
        try:
            logs = store.read_chat_logs_for_date(today_wib)
        finally:
            store.close()
        self.assertIn('12345@g.us', logs)
        self.assertTrue(any('brrti jon bisa baca chat kita dong' in m['body'] for m in logs['12345@g.us']['messages']))

    @unittest.skipUnless(os.environ.get('HERMES_SOURCE'), 'Requires pinned HERMES_SOURCE')
    def test_adapter_hook_observes_unmentioned_without_dispatching(self):
        import asyncio
        import upstream  # noqa: F401
        from gateway.config import Platform
        from plugins.platforms.whatsapp.adapter import WhatsAppAdapter

        install_group_observer()
        adapter = WhatsAppAdapter.__new__(WhatsAppAdapter)
        adapter.platform = Platform.WHATSAPP
        adapter.build_source = lambda **values: SimpleNamespace(platform=Platform.WHATSAPP, **values)
        adapter.config = SimpleNamespace(extra={'require_mention': True})
        adapter._is_group_allowed = lambda chat: chat == '12345@g.us'
        adapter._is_dm_intake_allowed = lambda _: True
        adapter._whatsapp_free_response_chats = lambda: set()
        adapter._mention_patterns = []
        adapter._profile_home = None
        adapter._session_path = self.session_dir

        async def run():
            unmentioned = {
                'chatId': '12345@g.us', 'senderId': '90002@lid', 'isGroup': True,
                'botIds': ['90000@lid'], 'messageId': 'obs-1', 'body': 'produk gagal katanya',
            }
            with patch.dict(os.environ, {'JOHN_DB_PATH': str(self.db_path), 'JOHN_WHATSAPP_SESSION': str(self.session_dir)}):
                self.assertIsNone(await adapter._build_message_event(unmentioned))
            prompt = observed_group_prompt(self._addressed_event(), read_config=self.config.get)
            self.assertIn('produk gagal katanya', prompt)

        asyncio.run(run())

    def test_install_group_observer_patches_hermes_plugins_and_platform_registry(self):
        import asyncio
        from john.wa_hooks import clear_hooks

        class HermesWhatsAppAdapter:
            def __init__(self, allowed_groups):
                self.allowed_groups = set(allowed_groups)

            @staticmethod
            def _is_broadcast_chat(chat_id):
                return chat_id.endswith('@broadcast') or chat_id == 'status@broadcast'

            def _is_group_allowed(self, chat_id):
                return chat_id in self.allowed_groups

            async def _build_message_event(self, _data):
                return None

        class LateWhatsAppAdapter(HermesWhatsAppAdapter):
            pass

        class FakeRegistry:
            def __init__(self, pre_entry):
                self.entries = {'whatsapp': pre_entry}

            def get(self, name):
                return self.entries.get(name)

            def register(self, entry, **_kwargs):
                self.entries[entry.name] = entry

            def create_adapter(self, name, _config):
                entry = self.entries.get(name)
                return entry.adapter_factory(['12345@g.us']) if entry else None

        pre_mod = SimpleNamespace(WhatsAppAdapter=HermesWhatsAppAdapter)
        pre_entry = SimpleNamespace(name='whatsapp', adapter_factory=HermesWhatsAppAdapter)
        late_entry = SimpleNamespace(name='whatsapp', adapter_factory=LateWhatsAppAdapter)
        registry = FakeRegistry(pre_entry)
        fake_gateway = SimpleNamespace(platform_registry=SimpleNamespace(platform_registry=registry))

        clear_hooks()
        self.addCleanup(clear_hooks)
        with patch.dict(sys.modules, {
            'hermes_plugins.whatsapp_platform.adapter': pre_mod,
            'gateway': fake_gateway,
            'gateway.platform_registry': fake_gateway.platform_registry,
        }), patch.dict(os.environ, self.config):
            install_group_observer()
            pre_adapter = HermesWhatsAppAdapter(['12345@g.us'])
            asyncio.run(pre_adapter._build_message_event({
                'chatId': '12345@g.us', 'senderId': '90002@lid', 'isGroup': True,
                'botIds': ['90000@lid'], 'messageId': 'obs-pre', 'body': 'Inget co',
            }))
            registry.register(late_entry)
            late_adapter = registry.create_adapter('whatsapp', None)
            asyncio.run(late_adapter._build_message_event({
                'chatId': '12345@g.us', 'senderId': '90002@lid', 'isGroup': True,
                'botIds': ['90000@lid'], 'messageId': 'obs-late', 'body': 'Tiap Jam 00.00 update knowledge',
            }))

        prompt = observed_group_prompt(self._addressed_event(), read_config=self.config.get)
        self.assertIn('Inget co', prompt)
        self.assertIn('Tiap Jam 00.00 update knowledge', prompt)

    def test_install_group_queue_policy_forces_queue_only_for_whatsapp_groups(self):
        class FakeConfigLoadersMixin:
            def _effective_busy_input_mode(self, _source):
                return 'interrupt'

            def _effective_busy_text_mode(self, _source):
                return 'interrupt'

        fake_gateway = SimpleNamespace(
            run_config_loaders=SimpleNamespace(GatewayConfigLoadersMixin=FakeConfigLoadersMixin)
        )
        with patch.dict(sys.modules, {
            'gateway': fake_gateway,
            'gateway.run_config_loaders': fake_gateway.run_config_loaders,
        }):
            install_group_queue_policy()
            first_input = FakeConfigLoadersMixin._effective_busy_input_mode
            first_text = FakeConfigLoadersMixin._effective_busy_text_mode
            install_group_queue_policy()
            self.assertIs(FakeConfigLoadersMixin._effective_busy_input_mode, first_input)
            self.assertIs(FakeConfigLoadersMixin._effective_busy_text_mode, first_text)
            self.assertTrue(getattr(first_input, '_john_group_queue_policy', False))
            self.assertTrue(getattr(first_text, '_john_group_queue_policy', False))

            loader = FakeConfigLoadersMixin()
            wa_group = SimpleNamespace(platform=SimpleNamespace(value='whatsapp'), chat_type='group')
            wa_group_str = SimpleNamespace(platform='whatsapp', chat_type='group')
            wa_dm = SimpleNamespace(platform=SimpleNamespace(value='whatsapp'), chat_type='dm')
            tg_group = SimpleNamespace(platform=SimpleNamespace(value='telegram'), chat_type='group')

            self.assertEqual(loader._effective_busy_input_mode(wa_group), 'queue')
            self.assertEqual(loader._effective_busy_text_mode(wa_group), 'queue')
            self.assertEqual(loader._effective_busy_input_mode(wa_group_str), 'queue')
            self.assertEqual(loader._effective_busy_text_mode(wa_group_str), 'queue')
            self.assertEqual(loader._effective_busy_input_mode(wa_dm), 'interrupt')
            self.assertEqual(loader._effective_busy_text_mode(wa_dm), 'interrupt')
            self.assertEqual(loader._effective_busy_input_mode(tg_group), 'interrupt')
            self.assertEqual(loader._effective_busy_text_mode(tg_group), 'interrupt')

    def test_passive_group_video_does_not_force_video_directive_on_unrelated_text_turn(self):
        import importlib.util
        vid = self.cache_dir / 'earlier.mp4'
        vid.write_bytes(b'fake-mp4')
        observe_unmentioned_message(self.adapter, {
            'chatId': '12345@g.us', 'isGroup': True, 'senderId': '90002@lid',
            'botIds': ['90000@lid'], 'messageId': 'm-vid-old',
            'body': 'nih video tadi', 'hasMedia': True, 'mediaType': 'video', 'mediaUrls': [str(vid)],
        }, read_config=self.config.get)
        text_event = self._addressed_event(text='@John Mustard rapat jam berapa?', msg_id='m-unrelated')
        if importlib.util.find_spec('agent') is None:
            agent_pkg = SimpleNamespace()
            secret_mod = SimpleNamespace(get_secret=lambda k, d='': self.config.get(k, d))
            agent_pkg.secret_scope = secret_mod
            ctx_mgr = patch.dict(sys.modules, {'agent': agent_pkg, 'agent.secret_scope': secret_mod})
        else:
            ctx_mgr = patch('agent.secret_scope.get_secret', side_effect=lambda k, d='': self.config.get(k, d))
        with ctx_mgr:
            self.assertIsNone(pre_gateway_dispatch(text_event))
        self.assertNotIn('[Lampiran video terdeteksi:', text_event.channel_prompt)
        self.assertIn('KONTEKS OBROLAN GRUP TERAKHIR', text_event.channel_prompt)


if __name__ == '__main__':
    unittest.main()
