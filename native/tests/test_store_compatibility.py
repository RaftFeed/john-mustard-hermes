from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.identity import Caller
from john.store import Store


class LegacyStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_home = tempfile.TemporaryDirectory(prefix='john-legacy-fixture-')
        cls.addClassCleanup(cls.fixture_home.cleanup)
        cls.fixture = Path(cls.fixture_home.name) / 'legacy.db'
        subprocess.run(['node', str(Path(__file__).parent / 'fixtures/create_legacy_db.mjs'),
                        str(cls.fixture)], check=True, capture_output=True)

    def setUp(self):
        self.home = tempfile.TemporaryDirectory(prefix='john-store-')
        self.addCleanup(self.home.cleanup)
        self.path = Path(self.home.name) / 'bot.db'
        with closing(sqlite3.connect(self.fixture)) as source, closing(sqlite3.connect(self.path)) as target:
            source.backup(target)
        self.owner = Caller('15551230001@s.whatsapp.net',
                            ('15551230001@s.whatsapp.net', '15551230001@c.us', '90001@lid'), True)
        self.group = Caller('12345@g.us', ('12345@g.us',), False)
        self.store = Store(self.path)
        self.addCleanup(self.store.close)

    def test_open_preserves_schema_and_existing_rows(self):
        with closing(sqlite3.connect(self.fixture)) as source:
            before = source.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name').fetchall()
        after = [tuple(row) for row in self.store.db.execute(
            'SELECT type,name,sql FROM sqlite_master ORDER BY type,name')]
        self.assertEqual(before, after)
        self.assertEqual(self.store.tasks(self.owner)[0]['task'], 'Existing task')
        self.assertEqual(self.store.notes(self.owner)[0]['content'], 'Existing private note')
        self.assertEqual(self.store.db.execute('PRAGMA journal_mode').fetchone()[0], 'wal')

    def test_missing_database_does_not_create_empty_state(self):
        missing = Path(self.home.name) / 'absent.db'
        with self.assertRaises(sqlite3.OperationalError):
            Store(missing)
        self.assertFalse(missing.exists())

    def test_task_roundtrip_and_soft_delete(self):
        row = self.store.add_task(self.owner, "Owner's task'); DROP TABLE todos;--", deadline=1800000000001)
        self.assertEqual(row['deadline'], 1800000000001)
        self.assertFalse(row['done'])
        row = self.store.update_task(self.owner, row['id'], {'done': True, 'description': 'verified'})
        self.assertEqual(row['done'], 1)
        self.assertEqual(row['description'], 'verified')
        self.store.update_task(self.owner, row['id'], {'deleted_at': 1700000000000})
        self.assertNotIn(row['id'], [task['id'] for task in self.store.tasks(self.owner)])
        self.assertIsNotNone(self.store.db.execute('SELECT deleted_at FROM todos WHERE id=?',
                                                  (row['id'],)).fetchone()[0])

    def test_group_cannot_read_or_update_owner_task(self):
        self.assertEqual(self.store.tasks(self.group), [])
        with self.assertRaises(LookupError):
            self.store.update_task(self.group, 1, {'done': True})
        self.assertEqual(self.store.tasks(self.owner)[0]['done'], 0)

    def test_notes_update_legacy_alias_without_duplicate(self):
        row = self.store.save_note(self.owner, 'fixture', 'Updated')
        self.assertEqual(row['chat_id'], '15551230001@c.us')
        self.assertEqual(len(self.store.notes(self.owner)), 1)
        self.assertEqual(self.store.notes(self.group), [])

    def test_contacts_remain_owner_only(self):
        self.assertEqual(self.store.contacts(self.owner)[0]['name'], 'Fixture contact')
        with self.assertRaises(PermissionError):
            self.store.contacts(self.group)

    def test_reminder_state_roundtrip_and_scope(self):
        row = self.store.add_reminder(self.owner, 'Meeting', 1800000000002, task_type='acara',
                                      event_at=1800003600002)
        self.assertEqual(row['task_type'], 'acara')
        self.assertEqual(row['event_at'], 1800003600002)
        self.assertEqual(self.store.reminders(self.group), [])

    def test_settings_preserve_strings(self):
        self.store.set_setting('logbook_dirty', '1')
        self.assertEqual(self.store.get_setting('logbook_dirty'), '1')
        self.assertEqual(self.store.get_setting('absent', 'fallback'), 'fallback')

    def test_unknown_update_field_and_invalid_deadline_are_rejected(self):
        with self.assertRaises(ValueError):
            self.store.update_task(self.owner, 1, {'chat_id': self.group.chat_id})
        with self.assertRaises(ValueError):
            self.store.add_task(self.owner, 'invalid', deadline='tomorrow')

    def test_logbook_and_mapping_data_survive_open(self):
        self.assertEqual(self.store.db.execute('SELECT name FROM logbook_books WHERE id=1').fetchone()[0],
                         'Logbook utama')
        self.assertEqual(self.store.db.execute('SELECT verified FROM lid_mappings WHERE lid=?',
                                              ('90001',)).fetchone()[0], 1)

    def test_scope_static_removed_and_scope_has_no_hardcoded_personal_aliases(self):
        self.assertFalse(hasattr(Store, '_scope_static'))
        clause, aliases = Store._scope(self.owner, include_shared=True)
        self.assertEqual(set(aliases), set(self.owner.aliases))
        self.assertNotIn('6289514718700', aliases)
        self.assertNotIn('51934979461357@lid', aliases)
        self.assertIn('chat_id IN', clause)

    def test_ensure_chat_daily_log_runs_once_per_store_instance(self):
        from datetime import datetime, timedelta, timezone
        self.assertFalse(self.store._chat_daily_log_ready)
        self.assertTrue(self.store.append_chat_log('12345@g.us', sender='Mami', body='pagi', message_id='m1'))
        self.assertTrue(self.store._chat_daily_log_ready)
        # Drop an index manually; if _ensure_chat_daily_log short-circuits as expected, it won't be recreated.
        with self.store.db:
            self.store.db.execute('DROP INDEX idx_chat_daily_log_date_chat')
        today_wib = datetime.now(timezone(timedelta(hours=7))).strftime('%Y-%m-%d')
        logs = self.store.read_chat_logs_for_date(today_wib)
        self.assertEqual([m['body'] for m in logs['12345@g.us']['messages']], ['pagi'])
        recreated = self.store.db.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_chat_daily_log_date_chat'"
        ).fetchone()
        self.assertIsNone(recreated)
        # Verify second append works normally.
        self.assertTrue(self.store.append_chat_log('12345@g.us', sender='Mami', body='siang', message_id='m2'))
        rows = self.store.db.execute('SELECT body FROM chat_daily_log ORDER BY id').fetchall()
        self.assertEqual([r[0] for r in rows], ['pagi', 'siang'])

    def test_logbook_lid_whitelist_and_owner_only_enable_disable(self):
        import json
        from john.tools import execute

        session_dir = Path(self.home.name) / 'wa_session'
        session_dir.mkdir()
        (session_dir / 'lid-mapping-15551230002.json').write_text(json.dumps('90002'), encoding='utf-8')
        (session_dir / 'lid-mapping-90002_reverse.json').write_text(json.dumps('15551230002'), encoding='utf-8')
        cfg = {
            'JOHN_DB_PATH': str(self.path),
            'JOHN_OWNER_IDS': '15551230001,90001@lid',
            'JOHN_WHATSAPP_SESSION': str(session_dir),
            'JOHN_VAULT_ROOT': str(Path(self.home.name) / 'vault'),
        }
        lid_dm = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '90002@lid',
            'HERMES_SESSION_USER_ID': '90002@lid',
            'HERMES_SESSION_CHAT_TYPE': 'dm',
        }
        # 15551230002 is seeded in contacts by create_legacy_db.mjs; @lid DM must pass whitelist via caller.aliases.
        listed = json.loads(execute('john_logbook', {'action': 'list'},
                                    read_session=lid_dm.get, read_config=cfg.get))
        self.assertTrue(listed['ok'])

        # Whitelisted non-owner DM cannot toggle global automatic_photos setting.
        for action in ('enable', 'disable'):
            denied = json.loads(execute('john_logbook', {'action': action},
                                        read_session=lid_dm.get, read_config=cfg.get))
            self.assertFalse(denied['ok'])
            self.assertEqual(denied['error_type'], 'PermissionError')

        # Owner DM can toggle automatic_photos.
        owner_dm = {
            'HERMES_SESSION_PLATFORM': 'whatsapp',
            'HERMES_SESSION_CHAT_ID': '90001@lid',
            'HERMES_SESSION_USER_ID': '90001@lid',
            'HERMES_SESSION_CHAT_TYPE': 'dm',
        }
        enabled = json.loads(execute('john_logbook', {'action': 'enable'},
                                     read_session=owner_dm.get, read_config=cfg.get))
        self.assertTrue(enabled['ok'])
        self.assertTrue(enabled['result']['automatic_photos'])
