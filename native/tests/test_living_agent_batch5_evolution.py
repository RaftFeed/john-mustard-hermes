"""Bounded weekly fact review stages owner decisions without changing facts."""
import json
import os
from pathlib import Path
import unittest

import test_evolution as fixtures


class WeeklyFactReviewTests(unittest.TestCase):
    setUp = fixtures.EvolutionTests.setUp
    tearDown = fixtures.EvolutionTests.tearDown

    def fact(self, name, *, status='active', updated_at='2026-11-29T10:00:00+07:00', body=None):
        path = self.kroot / 'facts' / name
        path.write_text(f'---\nstatus: {status}\nupdated_at: "{updated_at}"\n---\n'
                        + (body or '# Contact\n- Email is old@example.test'), encoding='utf-8')
        return path

    def review(self, candidates=None, capture=None):
        from john.evolution import run_weekly_review
        def llm(payload):
            if capture is not None:
                capture.append(json.loads(payload))
            return json.dumps({'summary': '- Tinjau perubahan fakta.', 'supersede_candidates': candidates or []})
        return run_weekly_review(None, self.owner_aliases, self.kroot, now=self.now_ms, llm_call=llm)

    def test_stages_valid_pair_with_reason_and_never_modifies_fact_files(self):
        old = self.fact('old.md')
        new = self.fact('new.md', body='# Contact\n- Email is new@example.test')
        before = {path: path.read_bytes() for path in (old, new)}
        pair = {'old_path': 'facts/old.md', 'new_path': 'facts/new.md', 'reason': 'Alamat email berubah.'}
        captured = []
        result = self.review([pair, pair], captured)
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['supersede_candidates'], [pair])
        text = Path(result['path']).read_text(encoding='utf-8')
        self.assertIn('## Kandidat Superseded (Perlu Konfirmasi Owner)', text)
        self.assertIn('facts/old.md -> facts/new.md', text)
        self.assertEqual({path: path.read_bytes() for path in (old, new)}, before)
        self.assertEqual({item['path'] for item in captured[0]['active_facts_snapshot']},
                         {'facts/old.md', 'facts/new.md'})

    def test_deduplicates_reversed_supersede_pair(self):
        self.fact('old.md')
        self.fact('new.md', body='# Contact\n- Email is new@example.test')
        pair = {'old_path': 'facts/old.md', 'new_path': 'facts/new.md', 'reason': 'Alamat email berubah.'}
        reversed_pair = {'old_path': 'facts/new.md', 'new_path': 'facts/old.md', 'reason': 'Duplikat terbalik.'}
        result = self.review([pair, reversed_pair])
        self.assertEqual(result['supersede_candidates'], [pair])

    def test_snapshot_is_recent_bounded_and_skips_temporal_and_oversized_notes(self):
        from john.evolution import _active_facts_snapshot
        for day in range(1, 26):
            self.fact(f'{day:02d}.md', updated_at=f'2026-11-{day:02d}T10:00:00+07:00', body='x' * 500)
        self.fact('archived.md', status='archived', updated_at='2026-12-01T10:00:00+07:00')
        self.fact('superseded.md', status='superseded', updated_at='2026-12-01T10:00:00+07:00')
        self.fact('large.md', body='x' * 50001)
        snapshot = _active_facts_snapshot(self.kroot)
        self.assertEqual(len(snapshot), 20)
        self.assertEqual(snapshot[0]['path'], 'facts/25.md')
        self.assertEqual(snapshot[-1]['path'], 'facts/06.md')
        self.assertTrue(all(len(item['excerpt']) <= 220 for item in snapshot))

    def test_snapshot_uses_mtime_when_updated_at_is_absent_or_invalid(self):
        from john.evolution import _active_facts_snapshot
        older = self.fact('older.md', updated_at='invalid')
        newer = self.fact('newer.md', updated_at='')
        os.utime(older, (1000000000, 1000000000))
        os.utime(newer, (1000000001, 1000000001))
        self.assertEqual(_active_facts_snapshot(self.kroot)[0]['path'], 'facts/newer.md')

    def test_rejects_traversal_nonexistent_inactive_self_and_nonfact_paths(self):
        self.fact('old.md')
        self.fact('new.md')
        self.fact('archived.md', status='archived')
        self.fact('superseded.md', status='superseded')
        (self.kroot / 'people' / 'other.md').write_text('# Private person', encoding='utf-8')
        candidates = [{'old_path': path, 'new_path': 'facts/new.md', 'reason': 'Conflict'} for path in (
            '../outside.md', 'facts/../people/other.md', 'facts/missing.md', 'facts/archived.md',
            'facts/superseded.md', 'facts/new.md', 'people/other.md', str(self.kroot / 'facts' / 'old.md'))]
        candidates += [None, {'old_path': ['facts/old.md'], 'new_path': 'facts/new.md', 'reason': 'x'},
                       {'old_path': 'facts/old.md', 'new_path': 'facts/new.md', 'reason': ''}]
        result = self.review(candidates)
        self.assertEqual(result['supersede_candidates'], [])
        self.assertNotIn('Kandidat Superseded', Path(result['path']).read_text(encoding='utf-8'))

    def test_revalidates_active_status_after_llm_returns(self):
        from john.evolution import run_weekly_review
        self.fact('old.md')
        self.fact('new.md')
        def llm(_):
            self.fact('old.md', status='superseded')
            return json.dumps({'summary': '- Review', 'supersede_candidates': [
                {'old_path': 'facts/old.md', 'new_path': 'facts/new.md', 'reason': 'Conflict'}]})
        result = run_weekly_review(None, self.owner_aliases, self.kroot, now=self.now_ms, llm_call=llm)
        self.assertEqual(result['supersede_candidates'], [])

    def test_symlinks_are_excluded_and_rejected(self):
        from john.evolution import _active_facts_snapshot, _validated_supersede_candidates
        old = self.fact('old.md')
        self.fact('new.md')
        link = self.kroot / 'facts' / 'linked.md'
        try:
            link.symlink_to(old)
        except OSError:
            self.skipTest('Symlink creation unavailable on this platform')
        snapshot = _active_facts_snapshot(self.kroot)
        self.assertNotIn('facts/linked.md', {item['path'] for item in snapshot})
        self.assertEqual(_validated_supersede_candidates(self.kroot, [{
            'old_path': 'facts/linked.md', 'new_path': 'facts/new.md', 'reason': 'Conflict'}],
            snapshot + [{'path': 'facts/linked.md'}]), [])

    def test_candidate_count_and_reason_are_bounded(self):
        for index in range(8):
            self.fact(f'{index}.md')
        result = self.review([{'old_path': f'facts/{index}.md', 'new_path': f'facts/{index + 1}.md',
                               'reason': 'Reason\n' * 100} for index in range(7)])
        self.assertEqual(len(result['supersede_candidates']), 5)
        self.assertTrue(all(len(item['reason']) <= 240 and '\n' not in item['reason']
                            for item in result['supersede_candidates']))

    def test_plain_summary_and_absent_candidate_field_remain_compatible(self):
        from john.evolution import run_weekly_review
        self.fact('old.md')
        for output in ('- Plain review', json.dumps({'summary': '- JSON review'})):
            with self.subTest(output=output):
                result = run_weekly_review(None, self.owner_aliases, self.kroot, now=self.now_ms,
                                           llm_call=lambda _, value=output: value)
                self.assertEqual(result['status'], 'completed')
                self.assertEqual(result['supersede_candidates'], [])


if __name__ == '__main__':
    unittest.main()
