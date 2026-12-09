"""Reflection day boundaries, newest-turn budgets and conservative SQLite mirrors."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import test_reflection as fixtures
from john import reflection
from john.store import Store


class ReflectionBatch2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = self.root / 'business.db'
        self.state = self.root / 'state.db'
        self.knowledge = self.root / 'knowledge'
        self.knowledge.mkdir()
        fixtures._init_business_db(self.db)
        fixtures._init_state_db(self.state)
        self.aliases = ('628111', '628111@s.whatsapp.net')

    def hygiene(self):
        with closing(Store(self.db)) as store:
            return reflection.run_deterministic_hygiene(
                store, self.knowledge, owner_aliases_set=self.aliases)

    def add_messages(self, messages):
        with closing(sqlite3.connect(self.state)) as conn:
            conn.execute("INSERT INTO sessions(id,source) VALUES ('owner','whatsapp')")
            conn.executemany("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('owner','user',?,?)",
                             messages)
            conn.commit()

    def seed_rows(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("INSERT INTO contacts(name,phone,role,notes) VALUES ('Karimah','628222','family','Old note')")
            conn.execute("INSERT INTO notes(chat_id,key,content,updated_at) VALUES (?,'jadwal','Senin 08:00',1)",
                         (self.aliases[0],))
            conn.commit()

    def update_rows(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE contacts SET notes='Updated note' WHERE name='Karimah'")
            conn.execute("UPDATE notes SET content='Selasa 09:00',updated_at=2 WHERE key='jadwal'")
            conn.commit()

    def test_naive_iso_timestamp_is_utc_like_native_session_policy(self):
        expected = datetime(2026, 12, 8, 18, 30, tzinfo=timezone.utc).timestamp()
        self.assertEqual(reflection._to_epoch_seconds('2026-12-08T18:30:00'), expected)
        self.assertEqual(reflection._to_epoch_seconds('2026-12-08T18:30:00Z'), expected)
        self.assertEqual(reflection._to_epoch_seconds('2026-12-09T01:30:00+07:00'), expected)

    def test_wib_day_filter_interprets_naive_state_timestamps_as_utc(self):
        self.add_messages([
            ('Previous UTC evening belongs today WIB', '2026-12-08T18:30:00'),
            ('Current UTC evening belongs tomorrow WIB', '2026-12-09T18:30:00'),
        ])
        turns = reflection.read_today_owner_messages(self.state, '2026-12-09')
        self.assertEqual([t['text'] for t in turns], ['Previous UTC evening belongs today WIB'])

    def test_transcript_character_budget_keeps_newest_whole_turns_in_order(self):
        stamp = datetime(2026, 12, 9, 9, tzinfo=timezone.utc).timestamp()
        self.add_messages([(name * 10, stamp + i) for i, name in enumerate(('old', 'mid', 'new'))])
        with patch.object(reflection, 'MAX_TRANSCRIPT_CHARS', 65):
            turns = reflection.read_today_owner_messages(self.state, '2026-12-09')
        self.assertEqual([t['text'] for t in turns], ['mid' * 10, 'new' * 10])
        self.assertLessEqual(sum(len(t['text']) for t in turns), 65)

    def test_managed_contacts_and_owner_facts_refresh_on_sqlite_edits(self):
        self.seed_rows()
        first = self.hygiene()
        self.assertEqual(first['seeded_contacts'], 1)
        self.assertEqual(first['seeded_notes'], 1)
        self.update_rows()
        result = self.hygiene()
        self.assertIn('Updated note', (self.knowledge / 'people/karimah.md').read_text(encoding='utf-8'))
        self.assertIn('Selasa 09:00', (self.knowledge / 'facts/jadwal.md').read_text(encoding='utf-8'))
        self.assertEqual(result['seeded_contacts'], 0)
        self.assertEqual(result['seeded_notes'], 0)
        self.assertEqual(result['refreshed_contacts'], 1)
        self.assertEqual(result['refreshed_notes'], 1)
        again = self.hygiene()
        self.assertEqual(again['refreshed_contacts'], 0)
        self.assertEqual(again['refreshed_notes'], 0)

    def test_manual_edits_after_seeding_are_preserved(self):
        self.seed_rows()
        self.hygiene()
        person = self.knowledge / 'people/karimah.md'
        note = self.knowledge / 'facts/jadwal.md'
        person.write_text('# Manually curated person\n', encoding='utf-8')
        note.write_text('# Manually curated fact\n', encoding='utf-8')
        self.update_rows()
        self.hygiene()
        self.assertEqual(person.read_text(encoding='utf-8'), '# Manually curated person\n')
        self.assertEqual(note.read_text(encoding='utf-8'), '# Manually curated fact\n')

    def test_unknown_existing_files_are_never_adopted_by_guessing(self):
        self.seed_rows()
        for relative in ('people/karimah.md', 'facts/jadwal.md'):
            path = self.knowledge / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('Untracked hand-maintained content\n', encoding='utf-8')
        self.hygiene()
        self.update_rows()
        self.hygiene()
        self.assertEqual((self.knowledge / 'people/karimah.md').read_text(encoding='utf-8'),
                         'Untracked hand-maintained content\n')
        self.assertEqual((self.knowledge / 'facts/jadwal.md').read_text(encoding='utf-8'),
                         'Untracked hand-maintained content\n')

    def test_exact_existing_sqlite_mirror_can_be_adopted_without_rewriting(self):
        self.seed_rows()
        person = self.knowledge / 'people/karimah.md'
        person.parent.mkdir()
        person.write_text('# Karimah\n- Role: family\n- Nomor: 628222\n- Catatan: Old note\n', encoding='utf-8')
        before = person.stat().st_mtime_ns
        self.hygiene()
        self.assertEqual(person.stat().st_mtime_ns, before)
        self.update_rows()
        self.hygiene()
        self.assertIn('Updated note', person.read_text(encoding='utf-8'))

    def test_owner_alias_note_collision_keeps_newest_value_and_other_scopes_private(self):
        self.seed_rows()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("INSERT INTO notes(chat_id,key,content,updated_at) VALUES (?,'jadwal','Newest alias value',10)",
                         (self.aliases[1],))
            conn.execute("INSERT INTO notes(chat_id,key,content,updated_at) VALUES ('other@lid','rahasia','Private other user',20)")
            conn.commit()
        self.hygiene()
        self.hygiene()
        self.assertIn('Newest alias value', (self.knowledge / 'facts/jadwal.md').read_text(encoding='utf-8'))
        self.assertFalse((self.knowledge / 'facts/rahasia.md').exists())


if __name__ == '__main__':
    unittest.main()
