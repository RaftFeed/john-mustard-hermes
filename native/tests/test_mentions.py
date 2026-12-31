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
    UNEXPECTED_SILENCE_FALLBACK,
    cache_group_participants,
    clear_memory,
    consume_direct_tag_suppression,
    install_outbound_mentions,
    install_silence_guard,
    is_bare_silence_marker,
    record_direct_tag_send,
    remember_chat_member_name,
    remember_chat_participants,
    resolve_outbound_mentions,
)
from john.shared_delivery import _LABEL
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

    def test_is_bare_silence_marker_variants_and_prose(self):
        for marker in ('[NO_REPLY]', 'NO_REPLY', ' [no_reply] ', 'NO  REPLY', '*[NO_REPLY]*', '[SILENT]', 'SILENT', '`NO_REPLY`'):
            self.assertTrue(is_bare_silence_marker(marker), msg=marker)
        for non_marker in ('gw ngeluarin [NO_REPLY]', 'NO_REPLY berarti diam', '', '   ', None, '[NO_REPLY'):
            self.assertFalse(is_bare_silence_marker(non_marker), msg=repr(non_marker))

    def test_response_guard_marker_and_repeated_blocks(self):
        from john.mentions import sanitize_whatsapp_response as clean

        prefix = _LABEL.split('.')[0]
        for marker in (_LABEL, prefix, '```\n' + prefix, '> **' + prefix.upper() + '**',
                       '```text\n' + prefix + '\n```', prefix.replace(' ', '  \n> ')):
            self.assertEqual(clean('Jawaban.\n' + marker + ' @secret'), 'Jawaban.')
            self.assertEqual(clean(marker), 'Maaf, jawabanku tadi kepotong. Bisa ulangi pertanyaannya?')
        block = 'Kalimat panjang untuk pengujian. ' * 4
        for repeated in (block * 3, '\n'.join([block] * 3),
                         '\n\n'.join([block[:65] + '\n' + block[65:]] * 3)):
            result = clean('Awal\n' + repeated + '\nAkhir')
            self.assertEqual(result.replace('\n', ''), 'Awal' + block + 'Akhir')
            self.assertEqual(clean(result), result)
        self.assertEqual(clean(f'{block}\nUnik\n{block}\nPenutup'), f'{block}\nUnik\nPenutup')
        for unchanged in ('NO_REPLY', '', block, block * 2, 'singkat\n' * 4,
                          '\n'.join(f'_{i}._ 🟡 {block} Hari ini {i}' for i in range(50))):
            self.assertEqual(clean(unchanged), unchanged)

    def test_response_guard_before_chunking_and_transport(self):
        import asyncio
        from john.mentions import _patch_whatsapp_adapter

        sent = []

        class Adapter:
            async def send(self, chat_id, content, **kwargs):
                for i in range(0, len(content), 12):
                    await self._post_bridge_message('send', {'message': content[i:i+12]}, timeout=1)

            async def _post_bridge_message(self, path, payload, *, timeout):
                sent.append(payload.get('message', payload.get('caption')))

        async def standalone(config, chat, message, **kwargs):
            sent.append((message, kwargs['caption']))

        mod = SimpleNamespace(_standalone_send=standalone, to_whatsapp_jid=str)
        _patch_whatsapp_adapter(Adapter, mod)
        methods = Adapter.send, Adapter._post_bridge_message, mod._standalone_send
        _patch_whatsapp_adapter(Adapter, mod)
        self.assertEqual(methods, (Adapter.send, Adapter._post_bridge_message, mod._standalone_send))
        adapter = Adapter()
        block = 'x' * 120
        asyncio.run(adapter.send('chat', content=block * 3 + _LABEL))
        self.assertEqual(''.join(sent), block)
        sent.clear()
        with patch('john.mentions.resolve_outbound_mentions', side_effect=AssertionError):
            self.assertFalse(asyncio.run(adapter.send('chat', _LABEL)).success)
            for path, key in [('send', 'message'), ('send-media', 'caption')]:
                payload = {'chatId': 'chat', key: _LABEL + '@secret'}
                self.assertFalse(asyncio.run(adapter._post_bridge_message(path, payload, timeout=1)).success)
            for message, caption in [(_LABEL, None), ('ok', _LABEL)]:
                result = asyncio.run(mod._standalone_send(None, 'chat', message, caption=caption))
                self.assertIn('error', result)
                self.assertFalse(result.get('success'))
            self.assertEqual(sent, [])
            asyncio.run(adapter._post_bridge_message(
                'send-media', {'caption': 'aman' + _LABEL + '@secret', 'chatId': 'chat'}, timeout=1))
            self.assertEqual(sent.pop(), 'aman')
            asyncio.run(mod._standalone_send(None, 'chat', 'ok' + _LABEL, caption='foto' + _LABEL))
            self.assertEqual(sent, [('ok', 'foto')])

    def test_install_silence_guard_rejects_unexpected_silence_and_allows_post_tag_or_machinery(self):
        import asyncio

        def fake_silence_allowed(display_kind, reply_expected=None):
            return display_kind == 'internal_notification' or reply_expected is False

        class FakeTurnPersistenceMixin:
            async def _hmwa_shape_agent_response(
                self, agent_result, source, history, session_entry, session_key,
                _quick_key, run_generation, _run_start_session_id, _platform_name, _msg_start_time,
                persist_user_display_kind=None, reply_expected=None,
            ):
                resp = agent_result.get('final_response') or ''
                msgs = agent_result.get('messages', [])
                if resp == 'NO_REPLY':
                    if fake_silence_allowed(persist_user_display_kind, reply_expected):
                        return resp, True, msgs
                    return '⚠️ The model returned only a silence marker.', False, msgs
                return resp, False, msgs

        fake_gateway = SimpleNamespace(
            run_turn_persistence=SimpleNamespace(GatewayTurnPersistenceMixin=FakeTurnPersistenceMixin),
            response_filters=SimpleNamespace(silence_allowed=fake_silence_allowed),
            session_context=SimpleNamespace(get_session_env=lambda _k, d='': d),
        )
        with patch.dict(sys.modules, {
            'gateway': fake_gateway,
            'gateway.run_turn_persistence': fake_gateway.run_turn_persistence,
            'gateway.response_filters': fake_gateway.response_filters,
            'gateway.session_context': fake_gateway.session_context,
        }):
            install_silence_guard()
            wrapped = FakeTurnPersistenceMixin._hmwa_shape_agent_response
            install_silence_guard()
            self.assertIs(FakeTurnPersistenceMixin._hmwa_shape_agent_response, wrapped)
            self.assertTrue(getattr(wrapped, '_john_silence_guard', False))

            runner = FakeTurnPersistenceMixin()
            wa_group = SimpleNamespace(platform=SimpleNamespace(value='whatsapp'), chat_id=self.group_id)
            tg_group = SimpleNamespace(platform=SimpleNamespace(value='telegram'), chat_id='12345')
            msgs = [{'role': 'user', 'content': 'hi'}]

            def call(agent_result, src=wa_group, *, kind=None, reply_expected=None):
                return asyncio.run(runner._hmwa_shape_agent_response(
                    agent_result, src, [], None, 'sess', 'qk', 1, 's1', 'whatsapp', 0.0,
                    persist_user_display_kind=kind, reply_expected=reply_expected,
                ))

            echo = {'final_response': _LABEL, 'messages': msgs}
            self.assertEqual(call(echo), ('Maaf, jawabanku tadi kepotong. Bisa ulangi pertanyaannya?', False, msgs))
            self.assertEqual(call(echo, src=tg_group), (_LABEL, False, msgs))
            self.assertEqual(call(echo, reply_expected=False), ('', True, msgs))
            with patch.object(fake_gateway.session_context, 'get_session_env', return_value='1'):
                self.assertEqual(call(echo), ('', True, msgs))
            # The upstream loop stop is English advice for a terminal; WhatsApp gets the plain apology.
            stopped = {'final_response': '⚠️ **Response Stopped — Repetition Detected**\n\nThe model fell into a '
                                         'repetition loop\n\n→ Switch to a different model with `/model`', 'messages': msgs}
            self.assertEqual(call(stopped), ('Maaf, jawabanku tadi kepotong. Bisa ulangi pertanyaannya?', False, msgs))
            self.assertEqual(call(stopped, src=tg_group), (stopped['final_response'], False, msgs))
            record_direct_tag_send(self.group_id)
            self.assertEqual(call(echo), ('', True, msgs))

            # Post-john_tag_members [NO_REPLY] and NO_REPLY turn into clean intentional silence.
            for marker in ('[NO_REPLY]', 'NO_REPLY'):
                record_direct_tag_send(self.group_id)
                with self.assertLogs('john.mentions', level='INFO') as logs:
                    resp, silent, out_msgs = call({'final_response': marker, 'messages': msgs})
                self.assertEqual((resp, silent, out_msgs), ('', True, msgs))
                self.assertFalse(consume_direct_tag_suppression(self.group_id))
                self.assertTrue(any('Suppressed post-tag silence marker' in line for line in logs.output))

            # Addressed human WA turns without direct tag send must never stay silent.
            for marker in ('[NO_REPLY]', 'NO_REPLY', '[SILENT]'):
                with self.assertLogs('john.mentions', level='WARNING') as logs:
                    resp, silent, out_msgs = call({'final_response': marker, 'messages': msgs})
                self.assertEqual((resp, silent, out_msgs), (UNEXPECTED_SILENCE_FALLBACK, False, msgs))
                self.assertTrue(any('Rejected unexpected silence marker' in line for line in logs.output))

            # Machinery / reply_expected=False / failed / non-WhatsApp pass through unchanged.
            self.assertEqual(call({'final_response': 'NO_REPLY', 'messages': msgs}, kind='internal_notification'),
                             ('NO_REPLY', True, msgs))
            self.assertEqual(call({'final_response': '[NO_REPLY]', 'messages': msgs}, reply_expected=False),
                             ('[NO_REPLY]', False, msgs))
            self.assertEqual(call({'failed': True, 'final_response': '[NO_REPLY]', 'messages': msgs}),
                             ('[NO_REPLY]', False, msgs))
            self.assertEqual(call({'final_response': '[NO_REPLY]', 'messages': msgs}, src=tg_group),
                             ('[NO_REPLY]', False, msgs))

    def test_outbound_no_reply_logs_warning_without_active_tag_send(self):
        import asyncio

        class FakeAdapter:
            def __init__(self):
                self._profile_home = None
                self._session_path = None
                self._running = False
                self._http_session = None

            async def _post_bridge_message(self, path, payload, *, timeout):
                return SimpleNamespace(success=True, message_id='ok')

        fake_mod = SimpleNamespace(WhatsAppAdapter=FakeAdapter, _standalone_send=None, to_whatsapp_jid=lambda v: v)
        fake_plugins = SimpleNamespace(platforms=SimpleNamespace(whatsapp=SimpleNamespace(adapter=fake_mod)))
        with patch.dict(sys.modules, {
            'plugins': fake_plugins,
            'plugins.platforms': fake_plugins.platforms,
            'plugins.platforms.whatsapp': fake_plugins.platforms.whatsapp,
            'plugins.platforms.whatsapp.adapter': fake_mod,
        }):
            install_outbound_mentions()
            adapter = FakeAdapter()
            with self.assertLogs('john.mentions', level='WARNING') as warn_logs:
                res = asyncio.run(adapter._post_bridge_message(
                    'send', {'chatId': self.group_id, 'message': '[NO_REPLY]'}, timeout=30,
                ))
            self.assertTrue(res.success)
            self.assertTrue(any('Suppressed unexpected outbound' in line for line in warn_logs.output))

            record_direct_tag_send(self.group_id)
            with self.assertLogs('john.mentions', level='INFO') as info_logs:
                res_tag = asyncio.run(adapter._post_bridge_message(
                    'send', {'chatId': self.group_id, 'message': '[NO_REPLY]'}, timeout=30,
                ))
            self.assertTrue(res_tag.success)
            self.assertTrue(any('after direct john_tag_members send' in line for line in info_logs.output))

    def test_outbound_dash_sanitization_authoritative_numeric_guard_and_tag_digits_and_logbook_group_block(self):
        from john.mentions import sanitize_outbound_dashes

        # Em/en dashes sanitized in prose, preserved in inline code, code blocks, and URLs
        raw = 'Halo \u2014 jadwal 08.00\u201310.00, kode `a\u2014b`, link https://ex.test/a\u2013b\n```\nx\u2014y\n```'
        cleaned = sanitize_outbound_dashes(raw)
        self.assertIn('Halo - jadwal 08.00-10.00', cleaned)
        self.assertIn('`a\u2014b`', cleaned)
        self.assertIn('https://ex.test/a\u2013b', cleaned)
        self.assertIn('```\nx\u2014y\n```', cleaned)

        # Authoritative group must not resolve non-member numeric phone/LID
        cache_group_participants(self.group_id, ['90002@lid', '58995838566582@lid'], authoritative=True)
        txt, mentions = resolve_outbound_mentions(
            'Cek @089514718700 dan @51934979461357 ya',
            chat_id=self.group_id,
            database=str(self.db_path),
            session_dir=str(self.session_dir),
        )
        self.assertEqual(mentions, [])
        self.assertNotIn('@51934979461357', txt.replace('@51934979461357', '', 1))

        # john_logbook must be blocked in WhatsApp groups (including status/sync)
        group_sess = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': self.group_id,
            'HERMES_SESSION_USER_ID': '90002@lid',
            'HERMES_SESSION_CHAT_TYPE': 'group',
        }
        res_lb = json.loads(execute('john_logbook', {'action': 'status'},
                                    read_session=group_sess.get, read_config=self.config.get))
        self.assertFalse(res_lb['ok'])
        self.assertEqual(res_lb['error_type'], 'PermissionError')

        # john_tag_members must not wildcard-tag members on short digits in target name like "Andi 1"
        group_data = {
            'name': 'Test Group',
            'isGroup': True,
            'members': [
                {'id': '111000111@lid', 'username': 'Budi'},
                {'id': '222000111@lid', 'username': 'Cici'},
            ],
            'participants': ['111000111@lid', '222000111@lid'],
        }
        chat_resp = MagicMock()
        chat_resp.read.return_value = json.dumps(group_data).encode('utf-8')
        with patch('urllib.request.urlopen') as mock_urlopen:
            mock_urlopen.return_value.__enter__.return_value = chat_resp
            res_tag = json.loads(execute(
                'john_tag_members',
                {'action': 'members', 'targets': ['Andi 1']},
                read_session=group_sess.get,
                read_config=self.config.get,
            ))
        self.assertFalse(res_tag['ok'])
        self.assertEqual(res_tag['error_type'], 'ValueError')


if __name__ == '__main__':
    unittest.main()
