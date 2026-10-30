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
