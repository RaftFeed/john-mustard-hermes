"""Tests for WhatsApp inbound/outbound mention resolution and group tagging."""

from contextlib import closing
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.inbound import pre_gateway_dispatch
from john.mentions import (
    cache_group_participants,
    clear_memory,
    consume_direct_tag_suppression,
    install_outbound_mentions,
    record_direct_tag_send,
    remember_chat_member_name,
    remember_chat_participants,
    resolve_outbound_mentions,
)
from john.tools import execute


def _seed_db(path):
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(
            'CREATE TABLE todos(id INTEGER);'
            'CREATE TABLE reminders(id INTEGER);'
            'CREATE TABLE contacts(name TEXT, phone TEXT, role TEXT, notes TEXT, relationship TEXT);'
            'CREATE TABLE notes(id INTEGER, chat_id TEXT, key TEXT, content TEXT, updated_at INTEGER);'
            'CREATE TABLE lid_mappings(lid TEXT PRIMARY KEY, phone TEXT, name TEXT, updated_at INTEGER, verified INTEGER DEFAULT 0);'
            'CREATE TABLE bot_settings(key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER);'
            'CREATE TABLE logbook_books(id INTEGER);'
            'CREATE TABLE logbook_entries(id INTEGER);'
        )
        conn.executemany(
            'INSERT INTO contacts VALUES (?,?,?,?,?)',
            [
                ('Rafid', '6285236467838', 'owner', 'Alias: simas, mas rafid.', 'owner'),
                ('Mami', '6282297432850', 'ibu', '', 'ibu'),
                ('Papi', '62819703133', 'ayah', '', 'ayah'),
                ('Karimah', '6289514718700', 'pasangan', '', 'pasangan'),
                ('Razita Ndut', '6282217584569', 'adik', '', 'adik'),
            ],
        )
        conn.commit()


class MentionResolutionTests(unittest.TestCase):
    def setUp(self):
        clear_memory()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / 'john.db'
        _seed_db(self.db_path)
        self.session_dir = self.root / 'session'
        self.session_dir.mkdir()
        pairs = [
            ('6285236467838', '228140156772422'),
            ('6282297432850', '90002'),
            ('62819703133', '58995838566582'),
            ('6289514718700', '51934979461357'),
            ('6282217584569', '90005'),
        ]
        for phone, lid in pairs:
            (self.session_dir / f'lid-mapping-{phone}.json').write_text(json.dumps(lid))
            (self.session_dir / f'lid-mapping-{lid}_reverse.json').write_text(json.dumps(phone))
        self.config = {
            'JOHN_DB_PATH': str(self.db_path),
            'JOHN_OWNER_IDS': '6285236467838,228140156772422@lid',
            'JOHN_WHATSAPP_SESSION': str(self.session_dir),
            'JOHN_WHATSAPP_BRIDGE_URL': 'http://127.0.0.1:3010',
        }
        self.group_id = '120363029582992016@g.us'

    def test_echoed_raw_lid_in_group_reply_attaches_mentions_jid(self):
        # Simulate inbound group message where Mami mentions Papi (@58995838566582)
        source = SimpleNamespace(
            platform=SimpleNamespace(value='whatsapp'),
            chat_id=self.group_id,
            user_id='90002@lid',
            chat_type='group',
            user_name='Mami',
        )
        event = SimpleNamespace(
            source=source,
            text='artiin biar @58995838566582 paham',
            message_id='msg-1',
            channel_prompt='',
            media_urls=[],
            media_types=[],
            message_type=SimpleNamespace(value='text'),
            raw_message={
                'botIds': ['90000@lid'],
                'mentionedIds': ['90000@lid', '58995838566582@lid'],
                'body': '@90000 artiin biar @58995838566582 paham',
            },
        )
        if importlib.util.find_spec('agent') is None:
            agent_pkg = SimpleNamespace()
            secret_mod = SimpleNamespace(get_secret=lambda k, d='': self.config.get(k, d))
            agent_pkg.secret_scope = secret_mod
            ctx_mgr = patch.dict(sys.modules, {'agent': agent_pkg, 'agent.secret_scope': secret_mod})
        else:
            ctx_mgr = patch('agent.secret_scope.get_secret', side_effect=lambda k, d='': self.config.get(k, d))
        with ctx_mgr:
            self.assertIsNone(pre_gateway_dispatch(event))
        self.assertIn('"name": "Papi"', event.channel_prompt)
        self.assertIn('"id": "58995838566582"', event.channel_prompt)

        # Outbound reply echoing @58995838566582 gets mentions=['58995838566582@lid']
        text, mentions = resolve_outbound_mentions(
            '@58995838566582, maksud videonya begini.',
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(text, '@58995838566582, maksud videonya begini.')
        self.assertEqual(mentions, ['58995838566582@lid'])

    def test_named_and_phone_mentions_resolve_to_lid_in_lid_group(self):
        cache_group_participants(
            self.group_id,
            ['90002@lid', '58995838566582@lid', '228140156772422@lid', '90005@lid'],
            authoritative=True,
        )
        text, mentions = resolve_outbound_mentions(
            'Halo,@Papi, @Razita, @simas, dan @082297432850!',
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(text, 'Halo,@58995838566582, @90005, @228140156772422, dan @90002!')
        self.assertEqual(
            mentions,
            ['58995838566582@lid', '90005@lid', '228140156772422@lid', '90002@lid'],
        )

    def test_non_member_is_not_resolved_in_authoritative_group(self):
        cache_group_participants(
            self.group_id,
            ['90002@lid', '58995838566582@lid'],
            authoritative=True,
        )
        text, mentions = resolve_outbound_mentions(
            'Halo @Karimah dan @Papi',
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(text, 'Halo @Karimah dan @58995838566582')
        self.assertEqual(mentions, ['58995838566582@lid'])

    def test_emails_urls_and_code_blocks_are_never_rewritten(self):
        sample = (
            'Email user@papi.com, link https://youtube.com/@Papi, '
            'inline `@Papi`, block:\n```\n@58995838566582 @Papi\n```\n'
            'Tapi @Papi asli harus ke-tag.'
        )
        text, mentions = resolve_outbound_mentions(
            sample,
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertIn('user@papi.com', text)
        self.assertIn('https://youtube.com/@Papi', text)
        self.assertIn('`@Papi`', text)
        self.assertIn('```\n@58995838566582 @Papi\n```', text)
        self.assertTrue(text.endswith('Tapi @58995838566582 asli harus ke-tag.'))
        self.assertEqual(mentions, ['58995838566582@lid'])

    def test_dm_prefers_phone_jid_for_named_mention(self):
        text, mentions = resolve_outbound_mentions(
            'Tanya @Papi dulu ya',
            chat_id='6282297432850@s.whatsapp.net',
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(text, 'Tanya @62819703133 dulu ya')
        self.assertEqual(mentions, ['62819703133@s.whatsapp.net'])

    def test_seen_unmapped_lid_participant_still_produces_mention(self):
        remember_chat_participants(self.group_id, ['777888999000@lid'])
        text, mentions = resolve_outbound_mentions(
            'Halo @777888999000',
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(text, 'Halo @777888999000')
        self.assertEqual(mentions, ['777888999000@lid'])

    @patch('urllib.request.urlopen')
    def test_john_tag_members_resolves_lid_participants_by_contact_name(self, mock_urlopen):
        group_data = {
            'name': 'HS2R',
            'isGroup': True,
            'participants': ['90002@lid', '58995838566582@lid'],
        }
        chat_resp = MagicMock()
        chat_resp.read.return_value = json.dumps(group_data).encode('utf-8')
        send_resp = MagicMock()
        send_resp.read.return_value = json.dumps({'success': True, 'messageId': 'msg-tag'}).encode('utf-8')
        mock_urlopen.return_value.__enter__.side_effect = [chat_resp, chat_resp, send_resp]

        session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': self.group_id,
            'HERMES_SESSION_USER_ID': '90002@lid',
            'HERMES_SESSION_CHAT_TYPE': 'group',
        }
        listed = json.loads(execute('john_tag_members', {'action': 'list'},
                                    read_session=session.get, read_config=self.config.get))
        self.assertTrue(listed['ok'])
        usernames = {m.get('username') for m in listed['result']['members']}
        self.assertEqual(usernames, {'Mami', 'Papi'})

        tagged = json.loads(execute(
            'john_tag_members',
            {'action': 'members', 'targets': ['Papi'], 'message': 'Halo @Papi cek video ini'},
            read_session=session.get,
            read_config=self.config.get,
        ))
        self.assertTrue(tagged['ok'])
        self.assertEqual(tagged['result']['tagged_members'], ['58995838566582@lid'])
        send_req = mock_urlopen.call_args_list[-1][0][0]
        sent = json.loads(send_req.data.decode('utf-8'))
        self.assertEqual(sent['message'], 'Halo @58995838566582 cek video ini')
        self.assertEqual(sent['mentions'], ['58995838566582@lid'])

    def test_install_outbound_mentions_wraps_adapter_post_and_standalone_send(self):
        import asyncio

        posted = []
        standalone_calls = []

        class FakeAdapter:
            def __init__(self, session_path):
                self._profile_home = None
                self._session_path = session_path
                self._running = False
                self._http_session = None

            async def _post_bridge_message(self, path, payload, *, timeout):
                posted.append((path, payload))
                return SimpleNamespace(success=True, message_id='fake-1')

        async def fake_standalone(pconfig, chat_id, message, *, thread_id=None, media_files=None,
                                  force_document=False, caption=None, mentions=None):
            standalone_calls.append((chat_id, message, caption, mentions))
            return {'success': True}

        fake_mod = SimpleNamespace(
            WhatsAppAdapter=FakeAdapter,
            _standalone_send=fake_standalone,
            to_whatsapp_jid=lambda v: v if '@' in v else f'{v}@s.whatsapp.net',
        )
        fake_plugins = SimpleNamespace()
        fake_platforms = SimpleNamespace()
        fake_whatsapp = SimpleNamespace(adapter=fake_mod)
        fake_plugins.platforms = fake_platforms
        fake_platforms.whatsapp = fake_whatsapp

        with patch.dict(sys.modules, {
            'plugins': fake_plugins,
            'plugins.platforms': fake_platforms,
            'plugins.platforms.whatsapp': fake_whatsapp,
            'plugins.platforms.whatsapp.adapter': fake_mod,
        }), patch.dict(os.environ, self.config):
            install_outbound_mentions()
            adapter = FakeAdapter(self.session_dir)
            remember_chat_participants(self.group_id, ['58995838566582@lid'])
            asyncio.run(adapter._post_bridge_message(
                'send',
                {'chatId': self.group_id, 'message': '@Papi cek video'},
                timeout=30,
            ))
            asyncio.run(fake_mod._standalone_send(
                SimpleNamespace(extra={'session_path': str(self.session_dir)}),
                self.group_id,
                'Halo @Papi',
            ))

        self.assertEqual(posted[0][1]['message'], '@58995838566582 cek video')
        self.assertEqual(posted[0][1]['mentions'], ['58995838566582@lid'])
        self.assertEqual(standalone_calls[0][1], 'Halo @58995838566582')
        self.assertEqual(standalone_calls[0][3], ['58995838566582@lid'])

    def test_suppresses_no_reply_and_one_shot_duplicate_after_direct_tag_send(self):
        import asyncio

        posted = []

        class FakeAdapter:
            def __init__(self):
                self._profile_home = None
                self._session_path = None
                self._running = False
                self._http_session = None

            async def _post_bridge_message(self, path, payload, *, timeout):
                posted.append((path, payload))
                return SimpleNamespace(success=True, message_id='fake-next')

        fake_mod = SimpleNamespace(
            WhatsAppAdapter=FakeAdapter,
            _standalone_send=None,
            to_whatsapp_jid=lambda v: v,
        )
        fake_plugins = SimpleNamespace()
        fake_platforms = SimpleNamespace()
        fake_whatsapp = SimpleNamespace(adapter=fake_mod)
        fake_plugins.platforms = fake_platforms
        fake_platforms.whatsapp = fake_whatsapp

        with patch.dict(sys.modules, {
            'plugins': fake_plugins,
            'plugins.platforms': fake_platforms,
            'plugins.platforms.whatsapp': fake_whatsapp,
            'plugins.platforms.whatsapp.adapter': fake_mod,
        }), patch.dict(os.environ, self.config):
            install_outbound_mentions()
            adapter = FakeAdapter()

            # Literal [NO_REPLY] is suppressed and drains any pending token.
            record_direct_tag_send(self.group_id)
            r_no_reply = asyncio.run(adapter._post_bridge_message(
                'send',
                {'chatId': self.group_id, 'message': ' [NO_REPLY] '},
                timeout=30,
            ))
            self.assertTrue(r_no_reply.success)
            self.assertEqual(posted, [])
            self.assertFalse(consume_direct_tag_suppression(self.group_id))

            # Duplicate assistant follow-up right after direct tag send is suppressed once.
            record_direct_tag_send(self.group_id)
            r_dup = asyncio.run(adapter._post_bridge_message(
                'send',
                {'chatId': self.group_id, 'message': 'Jawa, main yuk! @Jawa'},
                timeout=30,
            ))
            self.assertTrue(r_dup.success)
            self.assertEqual(posted, [])

            # Subsequent next-turn message is NOT suppressed.
            r_next = asyncio.run(adapter._post_bridge_message(
                'send',
                {'chatId': self.group_id, 'message': 'Gas mabar!'},
                timeout=30,
            ))
            self.assertTrue(r_next.success)
            self.assertEqual(len(posted), 1)
            self.assertEqual(posted[0][1]['message'], 'Gas mabar!')

    @unittest.skipUnless(os.environ.get('HERMES_SOURCE'), 'Requires pinned HERMES_SOURCE')
    def test_whatsapp_adapter_post_bridge_message_attaches_mentions(self):
        import asyncio
        import upstream  # noqa: F401
        from plugins.platforms.whatsapp.adapter import WhatsAppAdapter

        install_outbound_mentions()
        adapter = WhatsAppAdapter.__new__(WhatsAppAdapter)
        adapter._profile_home = None
        adapter._session_path = self.session_dir
        adapter._running = False
        adapter._http_session = None

        posted = []

        class _Resp:
            status = 200

            async def json(self):
                return {'messageId': 'm-out-1'}

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        adapter._bridge_req = lambda method, path, timeout, json=None: posted.append((path, json)) or _Resp()

        async def run():
            remember_chat_participants(self.group_id, ['58995838566582@lid'])
            with patch.dict(os.environ, self.config):
                res = await adapter._post_bridge_message(
                    'send',
                    {'chatId': self.group_id, 'message': '@Papi tolong lihat ini'},
                    timeout=30,
                )
            self.assertTrue(res.success)

        asyncio.run(run())
        self.assertEqual(posted[0][0], 'send')
        self.assertEqual(posted[0][1]['message'], '@58995838566582 tolong lihat ini')
        self.assertEqual(posted[0][1]['mentions'], ['58995838566582@lid'])

    def test_unknown_15_digit_lid_in_group_resolves_as_lid_and_cached_member_name_resolves(self):
        # Even without cached participants, a 15-digit non-62/0 ID in a group is a LID, not @s.whatsapp.net.
        text_raw, mentions_raw = resolve_outbound_mentions(
            '@262783346155697 batu banget emang',
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(text_raw, '@262783346155697 batu banget emang')
        self.assertEqual(mentions_raw, ['262783346155697@lid'])

        # Observed group member display names (@Ponal Jawa / @Ponal) also resolve cleanly.
        remember_chat_member_name(self.group_id, '262783346155697@lid', 'Ponal Jawa')
        text_named, mentions_named = resolve_outbound_mentions(
            'Satirin @Ponal dulu, @Ponal Jawa!',
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(text_named, 'Satirin @262783346155697 dulu, @262783346155697!')
        self.assertEqual(mentions_named, ['262783346155697@lid'])

    def test_bridge_contacts_cache_resolves_unsaved_group_member_without_prior_chat(self):
        (self.session_dir / 'john-contacts-cache.json').write_text(
            json.dumps({'94721745653901': 'Bejonaldo Bejonjonjonjon'}),
            encoding='utf-8',
        )
        remember_chat_participants(self.group_id, ['94721745653901@lid'])
        text, mentions = resolve_outbound_mentions(
            'Tanya @Bejonaldo dulu!',
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(text, 'Tanya @94721745653901 dulu!')
        self.assertEqual(mentions, ['94721745653901@lid'])

    def test_install_outbound_mentions_patches_hermes_plugins_and_registry(self):
        import asyncio
        from john.wa_hooks import clear_hooks

        posted = []

        class HermesWhatsAppAdapter:
            def __init__(self):
                self._profile_home = None
                self._session_path = None
                self._running = False
                self._http_session = None

            async def _post_bridge_message(self, path, payload, *, timeout):
                posted.append((path, payload))
                return SimpleNamespace(success=True, message_id='hermes-1')

        class RegistryRegistry:
            def __init__(self, entry):
                self.entries = {'whatsapp': entry}

            def get(self, name):
                return self.entries.get(name)

            def register(self, entry, **_kwargs):
                self.entries[entry.name] = entry

            def create_adapter(self, name, _config):
                entry = self.entries.get(name)
                return entry.adapter_factory() if entry else None

        fake_mod = SimpleNamespace(WhatsAppAdapter=HermesWhatsAppAdapter, _standalone_send=None)
        registry = RegistryRegistry(SimpleNamespace(name='whatsapp', adapter_factory=HermesWhatsAppAdapter))
        fake_gateway = SimpleNamespace(platform_registry=SimpleNamespace(platform_registry=registry))

        clear_hooks()
        self.addCleanup(clear_hooks)
        with patch.dict(sys.modules, {
            'hermes_plugins.whatsapp_platform.adapter': fake_mod,
            'gateway': fake_gateway,
            'gateway.platform_registry': fake_gateway.platform_registry,
        }), patch.dict(os.environ, self.config):
            install_outbound_mentions()
            adapter = registry.create_adapter('whatsapp', None)
            r1 = asyncio.run(adapter._post_bridge_message(
                'send',
                {'chatId': self.group_id, 'message': '[NO_REPLY]'},
                timeout=30,
            ))
            record_direct_tag_send(self.group_id)
            r2 = asyncio.run(adapter._post_bridge_message(
                'send',
                {'chatId': self.group_id, 'message': 'Duplicate follow-up'},
                timeout=30,
            ))
            r3 = asyncio.run(adapter._post_bridge_message(
                'send',
                {'chatId': self.group_id, 'message': 'Pesan normal'},
                timeout=30,
            ))

        self.assertTrue(r1.success)
        self.assertTrue(r2.success)
        self.assertTrue(r3.success)
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0][1]['message'], 'Pesan normal')

    def test_cron_session_does_not_suppress_or_consume_direct_tag_suppression(self):
        import asyncio

        posted = []

        class FakeAdapter:
            def __init__(self):
                self._profile_home = None
                self._session_path = None
                self._running = False
                self._http_session = None

            async def _post_bridge_message(self, path, payload, *, timeout):
                posted.append((path, payload))
                return SimpleNamespace(success=True, message_id='cron-1')

        fake_mod = SimpleNamespace(
            WhatsAppAdapter=FakeAdapter,
            _standalone_send=None,
            to_whatsapp_jid=lambda v: v,
        )
        fake_plugins = SimpleNamespace()
        fake_platforms = SimpleNamespace()
        fake_whatsapp = SimpleNamespace(adapter=fake_mod)
        fake_plugins.platforms = fake_platforms
        fake_platforms.whatsapp = fake_whatsapp
        fake_gateway = SimpleNamespace(
            session_context=SimpleNamespace(
                get_session_env=lambda k, d='': '1' if k == 'HERMES_CRON_SESSION' else d
            )
        )

        with patch.dict(sys.modules, {
            'plugins': fake_plugins,
            'plugins.platforms': fake_platforms,
            'plugins.platforms.whatsapp': fake_whatsapp,
            'plugins.platforms.whatsapp.adapter': fake_mod,
            'gateway': fake_gateway,
            'gateway.session_context': fake_gateway.session_context,
        }), patch.dict(os.environ, self.config):
            install_outbound_mentions()
            adapter = FakeAdapter()
            record_direct_tag_send(self.group_id)
            res = asyncio.run(adapter._post_bridge_message(
                'send',
                {'chatId': self.group_id, 'message': 'Pengingat jadwal grup!'},
                timeout=30,
            ))

        self.assertTrue(res.success)
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0][1]['message'], 'Pengingat jadwal grup!')
        # Token must remain unconsumed for the interactive turn.
        self.assertTrue(consume_direct_tag_suppression(self.group_id))

    def test_pre_gateway_dispatch_opens_single_store_and_gates_learning(self):
        import john.inbound as inbound_mod
        from john.store import Store

        cfg = {**self.config, 'JOHN_LEARNING_ENABLED': '1'}
        if importlib.util.find_spec('agent') is None:
            agent_pkg = SimpleNamespace()
            secret_mod = SimpleNamespace(get_secret=lambda k, d='': cfg.get(k, d))
            agent_pkg.secret_scope = secret_mod
            ctx_mgr = patch.dict(sys.modules, {'agent': agent_pkg, 'agent.secret_scope': secret_mod})
        else:
            ctx_mgr = patch('agent.secret_scope.get_secret', side_effect=lambda k, d='': cfg.get(k, d))

        group_event = SimpleNamespace(
            source=SimpleNamespace(
                platform=SimpleNamespace(value='whatsapp'),
                chat_id=self.group_id,
                user_id='228140156772422@lid',
                chat_type='group',
                user_name='Rafid',
                chat_name='HS2R',
            ),
            text='john bukan gitu',
            message_id='msg-single-store',
            channel_prompt='',
            media_urls=[],
            media_types=[],
            message_type=SimpleNamespace(value='text'),
            raw_message={'botIds': ['90000@lid'], 'mentionedIds': ['90000@lid'], 'body': 'john bukan gitu'},
        )
        with ctx_mgr, \
             patch('john.inbound.Store', wraps=Store) as mock_store, \
             patch('john.learning.apply_hook') as mock_hook:
            pre_gateway_dispatch(group_event)
        self.assertEqual(mock_store.call_count, 1)
        mock_hook.assert_not_called()

        dm_event = SimpleNamespace(
            source=SimpleNamespace(
                platform=SimpleNamespace(value='whatsapp'),
                chat_id='90002@lid',
                user_id='90002@lid',
                chat_type='dm',
                user_name='Mami',
            ),
            text='panggil aku bunda, bukan gitu',
            message_id='msg-dm-learn',
            channel_prompt='',
            internal=False,
            timestamp=None,
            media_urls=[],
            media_types=[],
            message_type=SimpleNamespace(value='text'),
            raw_message={'body': 'panggil aku bunda, bukan gitu'},
        )
        with ctx_mgr, \
             patch('john.inbound.Store', wraps=Store) as mock_store, \
             patch('john.persona.verified_sender_name', return_value='Mami') as mock_vsn, \
             patch('john.learning.apply_hook') as mock_hook:
            pre_gateway_dispatch(dm_event)
        self.assertEqual(mock_store.call_count, 1)
        self.assertEqual(mock_vsn.call_count, 1)
        mock_hook.assert_called_once()
        kwargs = mock_hook.call_args.kwargs
        self.assertEqual(kwargs['sender'], 'Mami')
        self.assertTrue(kwargs['allow_preferences'])
        self.assertFalse(kwargs['allow_commitments'])
        self.assertFalse(kwargs['allow_corrections'])
        self.assertFalse(kwargs['allow_world'])


if __name__ == '__main__':
    unittest.main()
