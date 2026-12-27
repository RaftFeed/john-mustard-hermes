"""Commitment retention, bounded weekly synthesis and feedback calibration."""
from contextlib import closing
import json
import unittest

import test_evolution as fixtures


class EvolutionBatch2Tests(unittest.TestCase):
    setUp = fixtures.EvolutionTests.setUp
    tearDown = fixtures.EvolutionTests.tearDown

    def test_retention_preserves_every_open_commitment(self):
        from john.evolution import _save_commitments, list_commitments
        entries = [{'id': str(i), 'text': f'Commitment {i}', 'status': 'open'} for i in range(105)]
        entries.extend({'id': f'closed-{i}', 'status': 'done'} for i in range(110))
        _save_commitments(self.kroot, entries)
        self.assertEqual(len(list_commitments(self.kroot)), 105)
        self.assertEqual(list_commitments(self.kroot)[0]['id'], '0')

    def test_stale_commitments_remain_actionable_after_seven_days(self):
        from john.evolution import record_commitment, due_commitments
        old_ms = self.now_ms - 9 * 86400_000
        record_commitment(self.kroot, 'besok gw kirim laporan', now=old_ms)
        due = due_commitments(self.kroot, now_sec=self.now_ms / 1000)
        self.assertEqual(len(due), 1)
        self.assertTrue(due[0]['stale'])
        self.assertEqual(due[0]['status'], 'open')

    def test_recent_due_commitment_is_not_starved_by_five_stale_items(self):
        from john.evolution import record_commitment, due_commitments
        for index in range(5):
            record_commitment(self.kroot, f'Old report {index}', now=self.now_ms - 9 * 86400_000)
        record_commitment(self.kroot, 'Recent promised report', now=self.now_ms - 2 * 86400_000)
        due = due_commitments(self.kroot, now_sec=self.now_ms / 1000)
        self.assertEqual(len(due), 5)
        self.assertEqual(due[0]['text'], 'Recent promised report')
        self.assertFalse(due[0]['stale'])
        self.assertTrue(any(item['stale'] for item in due))

    def test_automatic_commitments_require_a_clear_deliverable(self):
        from john.evolution import is_commitment_candidate
        for text in ('besok gw makan siang', 'nanti malam gw tidur', 'besok gw mungkin kirim laporan',
                     'besok gw gak kirim laporan', 'kalau sempat besok gw cek server'):
            with self.subTest(text=text):
                self.assertFalse(is_commitment_candidate(text))
        for text in ('besok gw beresin laporan', 'nanti malam aku kirim draft proposal ke dosen',
                     'nanti gw cek tagihan listrik', 'ingetin gw follow up dosen'):
            with self.subTest(text=text):
                self.assertTrue(is_commitment_candidate(text))

    def test_automatic_commitments_reject_questions_even_without_question_mark(self):
        from john.evolution import is_commitment_candidate
        for text in ('besok gw kirim laporan?', 'apa besok gw kirim laporan',
                     'jadi apakah besok gw kirim laporan', 'boleh besok gw cek server',
                     'besok gw kirim laporan kah'):
            with self.subTest(text=text):
                self.assertFalse(is_commitment_candidate(text))

    def test_weekly_review_stages_suggestions_and_includes_honest_done_inventory(self):
        from john.evolution import run_weekly_review, list_skill_drafts, list_proposals
        from john.store import Store
        with closing(Store(self.db)) as store:
            with store.db:
                store.db.executemany('INSERT INTO todos(chat_id,task,done) VALUES (?,?,1)', [
                    (self.owner_chat, 'Finished owner task'), ('other@lid', 'Private other task')])
            captured = []
            def llm(payload):
                captured.append(json.loads(payload))
                return json.dumps({'summary': '- Owner progress', 'skill_draft': {
                    'slug': 'weekly-owner-check', 'description': 'Owner weekly check', 'instructions': 'Read owner tasks'},
                    'core_proposal': {'target_file': 'native/host/PERSONALITY.md', 'slug': 'weekly-tone',
                                     'evidence': 'Repeated request', 'rationale': 'Clearer replies',
                                     'suggested_change': 'Shorter replies'}})
            result = run_weekly_review(store, self.owner_aliases, self.kroot, now=self.now_ms, llm_call=llm)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['summary'], '- Owner progress')
        self.assertEqual(captured[0]['completed_todos'][0]['title'], 'Finished owner task')
        self.assertEqual(captured[0]['completed_todos_window'], 'current_done_inventory_no_completion_timestamp')
        self.assertNotIn('Private other task', json.dumps(captured))
        self.assertEqual(result['skill_draft_saved'], 'weekly-owner-check')
        self.assertTrue(result['core_proposal_saved'])
        self.assertEqual(len(list_skill_drafts(self.kroot)), 1)
        self.assertEqual(len(list_proposals(self.kroot)), 1)

    def test_weekly_plain_summary_can_process_legacy_sunday_suggestions(self):
        from john.evolution import run_weekly_review
        result = run_weekly_review(None, self.owner_aliases, self.kroot, now=self.now_ms,
            llm_call=lambda _: '- Weekly progress', suggestions={'skill_draft': {
                'slug': 'legacy-weekly', 'description': 'd', 'instructions': 'step'}})
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['skill_draft_saved'], 'legacy-weekly')

    def test_weekly_synthesis_rejects_non_frozen_core_target_without_writing_it(self):
        from john.evolution import run_weekly_review
        (self.kroot / 'episodes' / '2026-11-29.md').write_text('- Owner progress', encoding='utf-8')
        result = run_weekly_review(None, self.owner_aliases, self.kroot, now=self.now_ms,
            llm_call=lambda _: json.dumps({'summary': '- Good', 'core_proposal': {
                'target_file': 'native/plugins/john/heartbeat.py', 'slug': 'bad',
                'evidence': 'e', 'rationale': 'r', 'suggested_change': 'change'}}))
        self.assertEqual(result['status'], 'completed')
        self.assertIsNone(result['core_proposal_saved'])
        self.assertEqual(list((self.kroot / 'proposals').glob('*.md')), [])

    def test_weekly_invalid_json_never_saves_partial_suggestions(self):
        from john.evolution import run_weekly_review
        (self.kroot / 'episodes' / '2026-11-29.md').write_text('- Owner progress', encoding='utf-8')
        result = run_weekly_review(None, self.owner_aliases, self.kroot, now=self.now_ms,
            llm_call=lambda _: '{"summary":"partial", "skill_draft":')
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(result['error'], 'INVALID_WEEKLY_JSON')
        self.assertFalse((self.kroot / 'episodes' / 'weekly-2026-W49.md').exists())

    def test_weekly_calibration_exposes_effective_decayed_floor(self):
        from john.evolution import run_weekly_review
        from john.personal_wa_triage import _bump_feedback
        from john.store import Store
        captured = []
        with closing(Store(self.db)) as store:
            _bump_feedback(store.db, 'group', undo=3, now_ts=self.now_ms - 8 * 86400_000)
            run_weekly_review(store, self.owner_aliases, self.kroot, now=self.now_ms,
                llm_call=lambda payload: captured.append(json.loads(payload)) or '- Calibration check')
        calibration = captured[0]['personal_wa_calibration'][0]
        self.assertEqual(calibration['undo_count'], 3)
        self.assertEqual(calibration['effective_confidence_floor'], 0.85)


class PersonalWaCalibrationTests(unittest.TestCase):
    setUp = fixtures.EvolutionTests.setUp
    tearDown = fixtures.EvolutionTests.tearDown

    def test_rejects_raise_calibration_floor_and_decay_without_resetting_lifetime_counts(self):
        from john.personal_wa_triage import _bump_feedback, _chat_confidence_floor
        from john.store import Store
        with closing(Store(self.db)) as store:
            _bump_feedback(store.db, 'group', auto=4, reject=3, now_ts=self.now_ms)
            self.assertEqual(_chat_confidence_floor(store.db, 'group', now_ts=self.now_ms), 0.90)
            self.assertEqual(_chat_confidence_floor(store.db, 'group', now_ts=self.now_ms + 8 * 86400_000), 0.85)
            row = store.db.execute('SELECT * FROM personal_wa_feedback WHERE chat_id=?', ('group',)).fetchone()
            self.assertEqual(row['reject_count'], 3)
            self.assertEqual(row['auto_count'], 4)
            _bump_feedback(store.db, 'group', confirm=1, now_ts=self.now_ms + 8 * 86400_000)
            self.assertEqual(_chat_confidence_floor(store.db, 'group', now_ts=self.now_ms + 8 * 86400_000), 0.85)
            row = store.db.execute('SELECT * FROM personal_wa_feedback WHERE chat_id=?', ('group',)).fetchone()
            self.assertEqual(row['reject_count'], 3)
            self.assertEqual(row['confirm_count'], 1)

    def test_auto_activity_does_not_postpone_negative_feedback_decay(self):
        from john.personal_wa_triage import _bump_feedback, _chat_confidence_floor
        from john.store import Store
        with closing(Store(self.db)) as store:
            _bump_feedback(store.db, 'group', undo=3, now_ts=self.now_ms)
            for day in range(1, 9):
                _bump_feedback(store.db, 'group', auto=1, now_ts=self.now_ms + day * 86400_000)
            self.assertEqual(_chat_confidence_floor(store.db, 'group', now_ts=self.now_ms + 8 * 86400_000), 0.85)
            self.assertEqual(_chat_confidence_floor(store.db, 'other', now_ts=self.now_ms), 0.85)


if __name__ == '__main__':
    unittest.main()
