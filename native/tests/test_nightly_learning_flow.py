"""Nightly source-indexed learning and weekly-only proposal integration."""
from datetime import datetime
import json
import sqlite3
import unittest
from unittest.mock import patch

import test_reflection as fixtures


class NightlyLearningFlowTests(unittest.TestCase):
    setUp = fixtures.ReflectionTests.setUp
    tearDown = fixtures.ReflectionTests.tearDown

    def add_turns(self):
        conn = sqlite3.connect(self.state_db)
        try:
            conn.execute("INSERT INTO sessions(id,source,started_at) VALUES ('s','whatsapp',?)", (self.now_dt.timestamp(),))
            conn.executemany('INSERT INTO messages(session_id,role,content,timestamp) VALUES (?,?,?,?)', [
                ('s', 'assistant', 'Aku akan memakai tabel panjang.', self.now_dt.timestamp() - 100),
                ('s', 'user', 'bukan gitu, jangan pakai tabel untuk ringkasan WA', self.now_dt.timestamp() - 90),
            ])
            conn.commit()
        finally:
            conn.close()

    def run_reflection(self, response, *, enabled=True, **kwargs):
        from john.reflection import run_reflection
        def secret(key, default='', **_):
            return ('1' if enabled else '0') if key == 'JOHN_LEARNING_ENABLED' else default
        with patch('john.reflection._resolve_secret', side_effect=secret):
            return run_reflection(self.db, self.owner_aliases, now=self.now_ms,
                state_db=self.state_db, knowledge_root=self.kroot,
                llm_call=lambda _: json.dumps(response), **kwargs)

    def test_nightly_applies_evidenced_owner_correction_after_full_turn(self):
        self.add_turns()
        result = self.run_reflection({'new_corrections': [
            {'source_turn': 1, 'note': 'Ringkasan WhatsApp memakai paragraf singkat, tanpa tabel.'}]})
        path = self.kroot / 'learned' / 'rafid_corrections.md'
        self.assertTrue(path.is_file())
        self.assertIn('tanpa tabel', path.read_text(encoding='utf-8'))
        self.assertEqual(result['learned_notes'], 1)

    def test_learning_opt_out_and_assistant_source_never_write(self):
        self.add_turns()
        response = {'new_corrections': [{'source_turn': 1, 'note': 'Gunakan paragraf.'}]}
        result = self.run_reflection(response, enabled=False)
        self.assertEqual(result['learned_notes'], 0)
        self.assertFalse((self.kroot / 'learned' / 'rafid_corrections.md').exists())
        result = self.run_reflection({'new_corrections': [{'source_turn': 0, 'note': 'Gunakan paragraf.'}]})
        self.assertEqual(result['learned_notes'], 0)

    def test_daily_proposal_output_is_not_saved_before_weekly_review(self):
        self.add_turns()
        result = self.run_reflection({'skill_draft': {'slug': 'daily-noise', 'description': 'D', 'instructions': 'I'}})
        self.assertIsNone(result['skill_draft_saved'])
        self.assertFalse((self.kroot / 'skill_drafts' / 'daily-noise' / 'SKILL.md').exists())

    def test_early_monday_review_belongs_to_sundays_iso_week(self):
        self.now_dt = datetime(2026, 11, 30, 2, tzinfo=fixtures.WIB)
        self.now_ms = int(self.now_dt.timestamp() * 1000)
        from john.evolution import record_commitment
        record_commitment(self.kroot, 'besok gw cek laporan', now=self.now_ms - 86400_000)
        result = self.run_reflection({}, weekly_llm_call=lambda _: '- Ada komitmen terbuka.')
        self.assertEqual(result['weekly_review_status'], 'completed')
        self.assertTrue((self.kroot / 'episodes' / 'weekly-2026-W48.md').is_file())
        self.assertFalse((self.kroot / 'episodes' / 'weekly-2026-W49.md').exists())

    def test_idle_sunday_does_not_spend_weekly_model_tokens(self):
        self.now_dt = datetime(2026, 11, 29, 23, 50, tzinfo=fixtures.WIB)
        self.now_ms = int(self.now_dt.timestamp() * 1000)
        calls = []
        result = self.run_reflection({}, weekly_llm_call=lambda _: calls.append(1) or '- Empty')
        self.assertEqual(result['status'], 'idle')
        self.assertEqual(result['weekly_review_status'], 'idle')
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
