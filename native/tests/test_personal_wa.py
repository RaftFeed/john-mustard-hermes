import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))


def _init_minimal_business_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.executescript('''
        CREATE TABLE todos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT, task TEXT, deadline INTEGER, tag TEXT,
            category TEXT, assignee TEXT, description TEXT,
            done INTEGER DEFAULT 0, reminded INTEGER DEFAULT 0,
            deleted_at INTEGER, created_at INTEGER
        );
        CREATE TABLE notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT, key TEXT, content TEXT, updated_at INTEGER
        );
        CREATE TABLE reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id TEXT, message TEXT, remind_at INTEGER, event_at INTEGER,
            task_type TEXT, status TEXT DEFAULT 'pending',
            recurrence TEXT, deleted_at INTEGER
        );
        CREATE TABLE contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT, phone TEXT, role TEXT, relationship TEXT, notes TEXT
        );
        CREATE TABLE bot_settings (
            key TEXT PRIMARY KEY, value TEXT, updated_at INTEGER
        );
        CREATE TABLE logbook_books (id INTEGER PRIMARY KEY, name TEXT, spreadsheet_id TEXT);
        CREATE TABLE logbook_entries (id INTEGER PRIMARY KEY, book_id INTEGER);
    ''')
    conn.commit()
    conn.close()


class PersonalWaPluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='john-pwa-py-')
        self.root = Path(self.tmp.name)
        self.pwa_dir = self.root / 'personal-wa'
        self.pwa_dir.mkdir(parents=True)
        self.bot_db = self.root / 'bot.db'
        _init_minimal_business_db(self.bot_db)
        self.config = {
            'JOHN_DB_PATH': str(self.bot_db),
            'JOHN_OWNER_IDS': '628111,90001@lid',
            'JOHN_PERSONAL_WA_DIR': str(self.pwa_dir),
            'JOHN_PERSONAL_WA_URL': 'http://127.0.0.1:3015',
            'JOHN_PERSONAL_WA_TOKEN': 'secret-token',
        }
        self.owner_session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '90001@lid',
            'HERMES_SESSION_USER_ID': '90001@lid',
            'HERMES_SESSION_CHAT_TYPE': 'dm',
        }

    def tearDown(self):
        self.tmp.cleanup()

    def _run_tool(self, args, session=None, config=None):
        from john.tools import execute
        sess = self.owner_session if session is None else session
        cfg = self.config if config is None else config
        return json.loads(execute('john_personal_wa', args, read_session=sess.get, read_config=cfg.get))

    def test_access_restricted_to_owner_dm_only(self):
        group_session = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '1203630111222@g.us',
            'HERMES_SESSION_USER_ID': '90001@lid',
            'HERMES_SESSION_CHAT_TYPE': 'group',
        }
        res_group = self._run_tool({'action': 'status'}, session=group_session)
        self.assertFalse(res_group['ok'])
        self.assertEqual(res_group['error_type'], 'PermissionError')

        other_dm = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '628999000111@s.whatsapp.net',
            'HERMES_SESSION_USER_ID': '628999000111@s.whatsapp.net',
            'HERMES_SESSION_CHAT_TYPE': 'dm',
        }
        res_other = self._run_tool({'action': 'list_chats'}, session=other_dm)
        self.assertFalse(res_other['ok'])
        self.assertEqual(res_other['error_type'], 'PermissionError')

    def test_loopback_validation_rejects_non_loopback_url(self):
        from john.personal_wa import validate_loopback_url
        self.assertEqual(validate_loopback_url('http://127.0.0.1:3015/'), 'http://127.0.0.1:3015')
        self.assertEqual(validate_loopback_url('http://localhost:3015'), 'http://localhost:3015')
        with self.assertRaises(ValueError):
            validate_loopback_url('https://evil.example.com')
        with self.assertRaises(ValueError):
            validate_loopback_url('http://169.254.169.254:3015')

    def test_status_unpaired_and_connected(self):
        from john.identity import Caller
        from john.personal_wa import execute_personal_wa

        caller = Caller('90001@lid', ('628111', '90001@lid'), owner=True)
        unpaired = execute_personal_wa(
            'john_personal_wa',
            {'action': 'status'},
            caller=caller,
            read_config=self.config.get,
            http_get=lambda url, **kw: (_ for _ in ()).throw(ConnectionRefusedError('refused')),
        )
        self.assertFalse(unpaired['paired'])
        self.assertTrue(unpaired['read_only'])
        self.assertIn('pair_personal_wa.py', unpaired['note'])
        self.assertFalse(unpaired['sidecar']['reachable'])

        session_dir = self.pwa_dir / 'session'
        session_dir.mkdir(parents=True)
        (session_dir / 'creds.json').write_text('{"me":{"id":"628111@s.whatsapp.net"}}', encoding='utf-8')

        seen_headers = {}

        def fake_get(url, *, headers=None, timeout=3):
            seen_headers.update(headers or {})
            return 200, {
                'ok': True,
                'read_only': True,
                'status': 'connected',
                'connected': True,
                'qr_pending': False,
                'whitelist_count': 1,
                'directory_count': 3,
            }

        connected = execute_personal_wa(
            'john_personal_wa',
            {'action': 'status'},
            caller=caller,
            read_config=self.config.get,
            http_get=fake_get,
        )
        self.assertTrue(connected['paired'])
        self.assertTrue(connected['sidecar']['connected'])
        self.assertEqual(seen_headers.get('Authorization'), 'Bearer secret-token')

    def test_whitelist_add_list_remove_and_ambiguity_guards(self):
        from john.personal_wa import PersonalWaStore

        db_path = self.pwa_dir / 'personal_wa.db'
        store = PersonalWaStore(db_path)
        try:
            with store.db:
                store.db.execute(
                    'INSERT INTO chat_directory(chat_id, chat_name, chat_type, updated_at) VALUES (?,?,?,?)',
                    ('1203630111222@g.us', 'InformatIEEEon', 'group', 200),
                )
                store.db.execute(
                    'INSERT INTO chat_directory(chat_id, chat_name, chat_type, updated_at) VALUES (?,?,?,?)',
                    ('1203630111333@g.us', 'Rapat Divisi A', 'group', 150),
                )
                store.db.execute(
                    'INSERT INTO chat_directory(chat_id, chat_name, chat_type, updated_at) VALUES (?,?,?,?)',
                    ('1203630111444@g.us', 'Rapat Divisi B', 'group', 100),
                )
        finally:
            store.close()

        listed = self._run_tool({'action': 'list_chats'})
        self.assertTrue(listed['ok'])
        self.assertEqual(listed['result']['total'], 3)

        added = self._run_tool({'action': 'whitelist_add', 'chat_name': 'InformatIEEEon', 'role_label': 'organisasi'})
        self.assertTrue(added['ok'])
        self.assertEqual(added['result']['chat_id'], '1203630111222@g.us')
        self.assertEqual(added['result']['role_label'], 'organisasi')
        self.assertTrue(added['result']['enabled'])

        added_phone = self._run_tool({'action': 'whitelist_add', 'chat_id': '+628555666777', 'chat_name': 'Dosen PA', 'role_label': 'dosen'})
        self.assertTrue(added_phone['ok'])
        self.assertEqual(added_phone['result']['chat_id'], '628555666777@s.whatsapp.net')

        ambiguous = self._run_tool({'action': 'whitelist_add', 'chat_name': 'Rapat Divisi'})
        self.assertFalse(ambiguous['ok'])
        self.assertIn('lebih dari satu chat', ambiguous['error'])

        invalid = self._run_tool({'action': 'whitelist_add', 'chat_id': 'not-a-jid'})
        self.assertFalse(invalid['ok'])

        wl_only = self._run_tool({'action': 'list_chats', 'whitelisted_only': True})
        self.assertTrue(wl_only['ok'])
        self.assertEqual(wl_only['result']['total'], 2)

        removed = self._run_tool({'action': 'whitelist_remove', 'chat_name': 'InformatIEEEon'})
        self.assertTrue(removed['ok'])
        self.assertTrue(removed['result']['removed'])

        # Ensure bot.db was not polluted by personal_wa tables
        bot_conn = sqlite3.connect(self.bot_db)
        try:
            tables = {row[0] for row in bot_conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertNotIn('chat_directory', tables)
            self.assertNotIn('messages', tables)
        finally:
            bot_conn.close()

    def test_heartbeat_sensor_silent_when_unpaired_and_alerts_when_paired_unhealthy(self):
        from john.heartbeat import collect_signals
        from john.store import Store

        store = Store(self.bot_db)
        try:
            # Unpaired & no explicit URL -> zero signals, zero http_get calls
            def fail_if_called(url, **kw):
                if '3015' in url:
                    raise AssertionError('Should not probe sidecar when unpaired')
                return 200, {'data': []}

            sigs = collect_signals(
                store,
                ('628111@s.whatsapp.net',),
                install_root=self.root,
                http_get=fail_if_called,
            )
            self.assertEqual([s for s in sigs if s['kind'] == 'personal_wa_health'], [])

            # Paired -> connected returns [], disconnected/logged_out returns signal
            session_dir = self.pwa_dir / 'session'
            session_dir.mkdir(parents=True)
            (session_dir / 'creds.json').write_text('{"me":{"id":"628111"}}', encoding='utf-8')

            sigs_ok = collect_signals(
                store,
                ('628111@s.whatsapp.net',),
                install_root=self.root,
                http_get=lambda url, **kw: (200, {'ok': True, 'connected': True, 'status': 'connected'}),
            )
            self.assertEqual([s for s in sigs_ok if s['kind'] == 'personal_wa_health'], [])

            sigs_down = collect_signals(
                store,
                ('628111@s.whatsapp.net',),
                install_root=self.root,
                http_get=lambda url, **kw: (200, {'ok': True, 'connected': False, 'status': 'logged_out'}),
            )
            pwa_sigs = [s for s in sigs_down if s['kind'] == 'personal_wa_health']
            self.assertEqual(len(pwa_sigs), 1)
            self.assertEqual(pwa_sigs[0]['fingerprint'], 'personal_wa:health:logged_out')
        finally:
            store.close()

    def test_pair_script_prepares_dirs_token_and_command(self):
        import pair_personal_wa

        fake_home = self.root / 'home_dir'
        fake_home.mkdir()
        install_root = self.root / 'john-native'
        repo_root = Path(__file__).parents[2]
        prepared = pair_personal_wa.prepare_personal_wa_dirs(
            install_root,
            install_unit=True,
            home_dir=fake_home,
            repo_root=repo_root,
        )
        self.assertTrue(prepared['session_dir'].is_dir())
        self.assertTrue(prepared['tmp_dir'].is_dir())
        self.assertTrue(prepared['token_path'].is_file())
        self.assertEqual(len(prepared['token']), 64)
        self.assertTrue(prepared['unit_path'].is_file())

        cmd = pair_personal_wa.build_pair_command(
            repo_root / 'native' / 'personal_wa' / 'listener.mjs',
            prepared['data_dir'],
            mode='pairing-code',
            phone='+62 812-3456-7890',
        )
        self.assertIn('--pair', cmd)
        self.assertIn('--phone', cmd)
        self.assertIn('6281234567890', cmd)


if __name__ == '__main__':
    unittest.main()
