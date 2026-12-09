"""Selective memory recall without widening restricted chat scope."""

from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))

from john.knowledge import _keyword_match, extract_topic_hints, load_context
from john.persona import _knowledge_context


class KnowledgeRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'knowledge'
        self.root.mkdir()

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def context(self, text='', *, owner=True, group=False, chat='owner@lid'):
        event = SimpleNamespace(text=text, source=SimpleNamespace(chat_id=chat))
        return _knowledge_context(event, 'rafid' if owner else 'teman',
                                  {'JOHN_KNOWLEDGE_ROOT': str(self.root)}.get,
                                  owner=owner, group=group, user_id=chat)

    def test_owner_corrections_load_without_keyword_and_share_a_small_budget(self):
        self.write('learned/rafid_corrections.md', 'KOREKSI UTAMA\n' + 'a' * 800)
        self.write('learned/ownerlid_corrections.md', 'ALIAS KOREKSI\n' + 'b' * 800)
        ctx = self.context()
        self.assertIn('KOREKSI UTAMA', ctx)
        self.assertNotIn('ALIAS KOREKSI', ctx)
        correction_section = ctx.split('[KOREKSI]\n', 1)[1].split('\n\n[', 1)[0]
        self.assertLessEqual(len(correction_section), 600)
        self.assertNotIn('KOREKSI UTAMA', self.context('koreksi', group=True))
        self.assertNotIn('KOREKSI UTAMA', self.context('koreksi', owner=False))

    def test_owner_can_recall_a_different_person_by_topic(self):
        self.write('people/karimah.md', '# Karimah\nJurusan agronomi')
        self.assertIn('Jurusan agronomi', self.context('Karimahnya kuliah apa?'))
        self.assertNotIn('Jurusan agronomi', self.context('Karimah', group=True))
        self.assertNotIn('Jurusan agronomi', self.context('Karimah', owner=False))

    def test_keyword_match_does_not_bypass_sender_correction_budget_via_alias(self):
        self.write('learned/rafid_corrections.md', 'KOREKSI UTAMA\n' + 'a' * 800)
        self.write('learned/ownerlid_corrections.md', 'KOREKSI ALIAS\n' + 'b' * 800)
        ctx = self.context('koreksi')
        self.assertIn('KOREKSI UTAMA', ctx)
        self.assertNotIn('KOREKSI ALIAS', ctx)

    def test_indonesian_suffixes_match_in_both_directions_without_substrings(self):
        for suffix in ('nya', 'ku', 'mu', '-nya'):
            with self.subTest(suffix=suffix):
                self.assertTrue(_keyword_match('jadwal.md', ['jadwal' + suffix]))
                self.assertTrue(_keyword_match('catatan.md', ['jadwal'], 'jadwal' + suffix))
        self.assertFalse(_keyword_match('papi_notes.md', ['api'], 'tapi kemarin lupa'))
        self.assertFalse(_keyword_match('papi.md', ['apinya'], 'tapinya lupa'))

    def test_topic_hints_keep_relevant_words_after_the_first_five(self):
        hints = extract_topic_hints('alpha beta gamma delta epsilon zeta eta theta iota kappa lambda')
        self.assertIn('kappa', hints)
        self.assertNotIn('lambda', hints)

    def test_episode_keyword_recall_reaches_older_retained_days(self):
        self.write('episodes/2026-12-07.md', 'Rencana spektrometer hari Senin')
        self.write('episodes/2026-12-08.md', 'Baru satu\n' + 'x' * 1300)
        self.write('episodes/2026-12-09.md', 'Baru dua\n' + 'y' * 1300)
        self.assertIn('Rencana spektrometer', self.context('spektrometernya kapan?'))
        self.assertNotIn('Rencana spektrometer', self.context())
        self.assertNotIn('Rencana spektrometer', self.context('spektrometer', group=True))

    def test_own_chat_keyword_recall_cannot_read_other_chats_or_owner_episodes(self):
        self.write('chats/group_a/2026-12-07.md', 'Eksperimen spektrometer A')
        self.write('chats/group_a/2026-12-08.md', 'Terbaru A1\n' + 'x' * 1300)
        self.write('chats/group_a/2026-12-09.md', 'Terbaru A2\n' + 'y' * 1300)
        self.write('chats/group_b/2026-12-07.md', 'Rahasia spektrometer B')
        self.write('episodes/2026-12-07.md', 'Rahasia spektrometer owner')
        ctx = self.context('spektrometer', owner=False, group=True, chat='group_a')
        self.assertIn('Eksperimen spektrometer A', ctx)
        self.assertNotIn('Rahasia spektrometer B', ctx)
        self.assertNotIn('Rahasia spektrometer owner', ctx)

    def test_owner_cross_chat_recall_searches_older_summaries_only_on_topic(self):
        self.write('chats/group_a/2026-12-07.md', 'Pembahasan spektrometer grup')
        self.write('chats/group_a/2026-12-08.md', 'Berita terbaru A')
        self.write('chats/group_a/2026-12-09.md', 'Berita terbaru B')
        self.assertIn('Pembahasan spektrometer grup', self.context('spektrometer'))
        self.assertNotIn('Pembahasan spektrometer grup', self.context())

    def test_personal_chat_recall_prioritizes_older_topic_over_newer_noise(self):
        self.write('personal_chats/group_a/2026-12-07.md', 'Kode spektrometer 123')
        self.write('personal_chats/group_a/2026-12-08.md', 'Terbaru A\n' + 'x' * 1800)
        self.write('personal_chats/group_a/2026-12-09.md', 'Terbaru B\n' + 'y' * 1800)
        self.assertIn('Kode spektrometer 123', self.context('spektrometer'))
        self.assertNotIn('Kode spektrometer 123', self.context('spektrometer', owner=False))

    def test_archive_scan_is_bounded_to_fourteen_daily_files(self):
        self.write('episodes/2026-11-24.md', 'Spektrometer diluar retensi')
        for day in range(25, 31):
            self.write(f'episodes/2026-11-{day}.md', 'Info biasa')
        for day in range(1, 10):
            self.write(f'episodes/2026-12-{day:02d}.md', 'Info biasa')
        self.assertNotIn('diluar retensi', self.context('spektrometer'))

    def test_recalled_excerpt_includes_the_topic_late_in_a_summary(self):
        self.write('episodes/2026-12-07.md', 'Catatan lain\n' + 'x' * 1800 + '\nSpektrometer jam 9')
        self.assertIn('Spektrometer jam 9', self.context('spektrometer'))

    def test_unrelated_query_does_not_expand_recent_personal_continuity(self):
        self.write('personal_chats/group_a/2026-12-07.md', 'Cerita lama tidak relevan')
        self.write('personal_chats/group_a/2026-12-08.md', 'Cerita baru pertama')
        self.write('personal_chats/group_a/2026-12-09.md', 'Cerita baru kedua')
        ctx = self.context('spektrometer')
        self.assertIn('Cerita baru kedua', ctx)
        self.assertNotIn('Cerita lama tidak relevan', ctx)

    def test_actual_rendered_context_respects_total_budget(self):
        for i in range(12):
            self.write(f'facts/alpha_{i}.md', 'alpha ' + 'x' * 2989)
        ctx = load_context('rafid', ['alpha'], knowledge_root=self.root)
        self.assertLessEqual(len(ctx), 12000)


if __name__ == '__main__':
    unittest.main()
