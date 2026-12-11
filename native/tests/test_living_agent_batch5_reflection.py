"""Isolated cross-source reflection, commitment evidence and preference regressions."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import test_reflection as fixtures
from john import evolution, persona, reflection
from john.store import Store


class Batch5ReflectionTests(unittest.TestCase):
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
        self.now = datetime(2026, 12, 11, 23, 50, tzinfo=reflection.WIB)
        self.day = '2026-12-11'

    def commitment(self, text='Aku akan kirim laporan proyek'):
        evolution.record_commitment(self.knowledge, text, now=self.now)
        return evolution.list_commitments(self.knowledge)[-1]

    def hygiene(self):
        with closing(Store(self.db)) as store:
            return reflection.run_deterministic_hygiene(store, self.knowledge, owner_aliases_set=self.aliases)

    def save_preference(self, text, alias=None):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("DELETE FROM notes WHERE key='preferensi_komunikasi_john' AND chat_id=?",
                         (alias or self.aliases[0],))
            conn.execute('INSERT INTO notes(chat_id,key,content,updated_at) VALUES (?,?,?,?)',
                         (alias or self.aliases[0], 'preferensi_komunikasi_john', text, 5))
            conn.commit()

    def test_optional_context_preserves_four_positional_arg_distillation(self):
        payloads = []
        reflection.distill_day(self.day, [], [], {}, llm_call=lambda p: payloads.append(json.loads(p)) or '{}')
        self.assertEqual(payloads[0]['extra_context'], {})
        context = {'open_commitments': [{'id': 'abc', 'text': 'laporan'}]}
        output = reflection.distill_day(
            self.day, [], [], {}, extra_context=context,
            llm_call=lambda p: payloads.append(json.loads(p)) or json.dumps({
                'fulfilled_commitment_ids': [{'id': 'abc', 'turn_index': 0, 'evidence': 'laporan selesai'}]}))
        self.assertEqual(payloads[1]['extra_context'], context)
        self.assertEqual(output['fulfilled_commitment_ids'][0]['id'], 'abc')

    def test_personal_summary_precedes_distill_and_context_is_bounded_and_owner_scoped(self):
        commitment = self.commitment()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute('ALTER TABLE todos ADD COLUMN done INTEGER DEFAULT 0')
            conn.execute('ALTER TABLE todos ADD COLUMN deleted_at INTEGER')
            conn.executemany('INSERT INTO todos(chat_id,task,done,deleted_at) VALUES (?,?,?,?)', [
                (self.aliases[0], 'owner done', 1, None),
                (self.aliases[1], 'owner alias done', 1, None),
                (self.aliases[0], 'deleted', 1, 100),
                ('other@lid', 'private', 1, None),
                (self.aliases[0], 'open', 0, None),
            ])
            conn.commit()
        captured = []
        def summarize(*args, **kwargs):
            path = self.knowledge / 'personal_chats/friend' / f'{self.day}.md'
            path.parent.mkdir(parents=True)
            path.write_text('# Summary\n' + ''.join(f'- highlight {i}: ' + 'x' * 200 + '\n' for i in range(8)), encoding='utf-8')
            return {'summarized_personal_chats': ['friend'], 'failed_personal_chats': []}
        with patch.object(reflection, 'summarize_personal_wa_chats', side_effect=summarize):
            result = reflection.run_reflection(
                self.db, self.aliases, now=int(self.now.timestamp() * 1000),
                home=self.root / 'profile', knowledge_root=self.knowledge, state_db=self.state,
                llm_call=lambda p: captured.append(json.loads(p)) or '{}')
        self.assertEqual(result['status'], 'completed')
        context = captured[0]['extra_context']
        self.assertEqual(context['open_commitments'][0]['id'], commitment['id'])
        self.assertEqual(context['completed_todos_count'], 2)
        self.assertEqual(len(context['personal_wa_highlights']), 5)
        self.assertTrue(all(len(item) <= 180 for item in context['personal_wa_highlights']))

    def test_closure_requires_explicit_grounded_owner_completion(self):
        commitment = self.commitment()
        turns = [{'role': 'user', 'text': 'Laporan proyek sudah selesai dan terkirim.'}]
        candidate = {'id': commitment['id'], 'turn_index': 0, 'evidence': turns[0]['text']}
        closed = reflection._apply_fulfilled_commitments(self.knowledge, [commitment], turns, [candidate, candidate])
        self.assertEqual(closed, [commitment['id']])
        self.assertEqual(evolution.list_commitments(self.knowledge, status='done')[0]['id'], commitment['id'])

    def test_closure_rejects_hallucinated_ids_roles_indices_quotes_and_mere_mentions(self):
        commitment = self.commitment()
        user = {'role': 'user', 'text': 'Laporan proyek sudah selesai.'}
        cases = [
            ([user], {'id': 'invented', 'turn_index': 0, 'evidence': user['text']}),
            ([{'role': 'assistant', 'text': user['text']}], {'id': commitment['id'], 'turn_index': 0, 'evidence': user['text']}),
            ([user], {'id': commitment['id'], 'turn_index': True, 'evidence': user['text']}),
            ([user], {'id': commitment['id'], 'turn_index': 9, 'evidence': user['text']}),
            ([user], {'id': commitment['id'], 'turn_index': 0, 'evidence': 'fake quote'}),
            ([{'role': 'user', 'text': 'Aku sedang baca laporan proyek'}], {'id': commitment['id'], 'turn_index': 0, 'evidence': 'laporan proyek'}),
            ([{'role': 'user', 'text': 'Makan siang selesai'}], {'id': commitment['id'], 'turn_index': 0, 'evidence': 'Makan siang selesai'}),
        ]
        for turns, candidate in cases:
            with self.subTest(turns=turns, candidate=candidate):
                self.assertEqual(reflection._apply_fulfilled_commitments(self.knowledge, [commitment], turns, [candidate]), [])
        self.assertEqual(len(evolution.list_commitments(self.knowledge)), 1)

    def test_closure_rejects_quotes_omitting_source_negation_or_condition(self):
        commitment = self.commitment()
        for text in ('Belum laporan proyek selesai', 'Kalau laporan proyek selesai, kabari aku',
                     'Laporan proyek selesai?', 'Laporan proyek akan selesai', 'Laporan proyek tidak selesai',
                     'Besok laporan proyek selesai', 'Kalau sempat, laporan proyek selesai',
                     'Laporan hampir selesai', 'Laporan 90% selesai', 'Laporan 99,5% selesai',
                     'Target laporan selesai Jumat', 'Laporan selesai minggu depan'):
            with self.subTest(text=text):
                candidate = {'id': commitment['id'], 'turn_index': 0, 'evidence': 'selesai'}
                self.assertEqual(reflection._apply_fulfilled_commitments(
                    self.knowledge, [commitment], [{'role': 'user', 'text': text}], [candidate]), [])

    def test_run_reflection_records_grounded_closure(self):
        commitment = self.commitment()
        with closing(sqlite3.connect(self.state)) as conn:
            conn.execute("INSERT INTO sessions(id,source) VALUES ('owner','whatsapp')")
            conn.execute("INSERT INTO messages(session_id,role,content,timestamp) VALUES ('owner','user',?,?)",
                         ('Laporan proyek sudah selesai.', self.now.timestamp()))
            conn.commit()
        result = reflection.run_reflection(
            self.db, self.aliases, now=int(self.now.timestamp() * 1000), home=self.root / 'profile',
            knowledge_root=self.knowledge, state_db=self.state, personal_wa_dir=self.root / 'absent-wa',
            llm_call=lambda p: json.dumps({'fulfilled_commitment_ids': [
                {'id': commitment['id'], 'turn_index': 0, 'evidence': 'Laporan proyek sudah selesai.'}]}))
        self.assertEqual(result['closed_commitments'], [commitment['id']])
        self.assertEqual(result['status'], 'completed')

    def test_preference_sync_preserves_manual_bullets_and_frontmatter_and_refreshes_only_managed_block(self):
        self.save_preference('Jawab singkat')
        path = self.knowledge / 'preferences/rafid_comm.md'
        path.parent.mkdir()
        manual = '---\nstatus: active\n---\n# Preferensi\n- [2026-12-10] Pakai bahasa natural\n'
        path.write_text(manual, encoding='utf-8')
        self.assertEqual(self.hygiene()['synced_preferences'], 1)
        self.assertIn('# Preferensi\n- [2026-12-10] Pakai bahasa natural\n', path.read_text(encoding='utf-8'))
        self.assertEqual(self.hygiene()['synced_preferences'], 0)
        self.save_preference('Jawab dengan paragraf pendek')
        self.hygiene()
        content = path.read_text(encoding='utf-8')
        self.assertIn('Pakai bahasa natural', content)
        self.assertIn('status: "active"', content)
        self.assertNotIn('Jawab singkat', content)
        self.assertEqual(content.count('<!-- john:sqlite-pref -->'), 1)
        self.assertIn('Jawab dengan paragraf pendek', content)

    def test_deleted_sqlite_preference_removes_managed_block_and_keeps_manual_content(self):
        self.save_preference('Jawab singkat')
        self.hygiene()
        path = self.knowledge / 'preferences/rafid_comm.md'
        with path.open('a', encoding='utf-8') as handle:
            handle.write('- [2026-12-10] Manual preference\n')
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute('DELETE FROM notes')
            conn.commit()
        self.hygiene()
        self.assertNotIn('Jawab singkat', path.read_text(encoding='utf-8'))
        self.assertIn('Manual preference', path.read_text(encoding='utf-8'))

    def test_preference_alias_timestamp_ties_select_latest_row_like_persona(self):
        self.save_preference('Older preference', self.aliases[0])
        self.save_preference('Latest preference', self.aliases[1])
        self.hygiene()
        content = (self.knowledge / 'preferences/rafid_comm.md').read_text(encoding='utf-8')
        self.assertIn('Latest preference', content)
        self.assertNotIn('Older preference', content)

    def test_nightly_compaction_preserves_managed_preference_block(self):
        self.save_preference('Jawab singkat')
        self.hygiene()
        path = self.knowledge / 'preferences/rafid_comm.md'
        with path.open('a', encoding='utf-8') as handle:
            handle.write(''.join(f'- [2026-12-11] Manual item {i}\n' for i in range(28)))
        result = reflection.run_reflection(
            self.db, self.aliases, now=int(self.now.timestamp() * 1000), home=self.root / 'profile',
            knowledge_root=self.knowledge, state_db=self.state, personal_wa_dir=self.root / 'absent-wa',
            llm_call=lambda _: json.dumps({'consolidated_preferences': ['Manual compacted preference']}))
        self.assertIn('preferences/rafid_comm.md', result['compacted_files'])
        content = path.read_text(encoding='utf-8')
        self.assertIn('<!-- john:sqlite-pref -->\n- SQLite: Jawab singkat\n<!-- /john:sqlite-pref -->', content)
        self.assertIn('Manual compacted preference', content)

    def test_persona_dedup_keeps_authoritative_preference_and_distinct_context(self):
        knowledge = ('[PREFERENSI]\n# Preferences\n- [2026-12-10] Jawab singkat\n'
                     '- [2026-12-11] Gunakan bahasa natural\n<!-- john:sqlite-pref -->\n'
                     '- SQLite: Old preference\n<!-- /john:sqlite-pref -->\n\n'
                     '[FAKTA]\nJawab singkat\n')
        result = persona._dedupe_communication_preference(knowledge, 'Jawab singkat')
        self.assertIn('Gunakan bahasa natural', result)
        self.assertNotIn('Old preference', result)
        self.assertNotIn('- [2026-12-10] Jawab singkat', result)
        self.assertIn('[FAKTA]\nJawab singkat', result)

    def test_persona_dedup_drops_empty_preference_header(self):
        knowledge = ('[PREFERENSI]\n<!-- john:sqlite-pref -->\n'
                     '- SQLite: Jawab singkat\n<!-- /john:sqlite-pref -->\n'
                     '- [2026-12-10] Jawab singkat\n\n'
                     '[FAKTA]\n- Fakta aktif\n')
        result = persona._dedupe_communication_preference(knowledge, 'Jawab singkat')
        self.assertNotIn('[PREFERENSI]', result)
        self.assertEqual(result, '[FAKTA]\n- Fakta aktif')


if __name__ == '__main__':
    unittest.main()
