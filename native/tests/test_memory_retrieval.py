"""Ranked Markdown context preserves scoped recall and temporal status."""
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
from john.knowledge import load_context


class MemoryRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'knowledge'
        self.root.mkdir()

    def write(self, relative, content):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        return path

    def test_ranked_fact_enters_budget_before_alphabetical_noise(self):
        self.write('facts/a_noise.md', '# Catatan\nJadwal umum. NOISE_MARKER\n' + 'x ' * 1450)
        self.write('facts/z_jadwal_kuliah.md', '# Jadwal kuliah\nJadwal kuliah jadwal riset. RANKED_MARKER\n' + 'y ' * 1400)
        with patch('john.knowledge.MAX_CONTEXT_CHARS', 3300):
            context = load_context('rafid', ['jadwalnya'], knowledge_root=self.root)
        self.assertIn('RANKED_MARKER', context)
        self.assertNotIn('NOISE_MARKER', context)

    def test_inactive_notes_are_excluded_from_every_automatic_source(self):
        for relative, marker in (
            ('people/rafid.md', 'PERSON_MARKER'),
            ('preferences/rafid_comm.md', 'PREF_MARKER'),
            ('learned/rafid_corrections.md', 'CORRECTION_MARKER'),
            ('tools/inventory.md', 'INVENTORY_MARKER'),
            ('episodes/2026-12-09.md', 'EPISODE_MARKER'),
            ('episodes/weekly-2026-W49.md', 'WEEKLY_MARKER'),
            ('chats/group_a/2026-12-09.md', 'CHAT_MARKER'),
            ('personal_chats/group_a/2026-12-09.md', 'PERSONAL_MARKER'),
            ('facts/obsolete.md', 'FACT_MARKER'),
            ('world/obsolete.md', 'WORLD_MARKER'),
        ):
            self.write(relative, f'---\r\nstatus: "superseded"\r\n---\r\n# obsolete\r\n{marker}')
        context = load_context('rafid', ['obsolete'], knowledge_root=self.root,
            include_episodes=True, include_chat_summaries=True, chat_id='group_a',
            include_personal_chats=True)
        self.assertEqual(context, '')

    def test_active_frontmatter_is_not_dumped_into_context(self):
        self.write('facts/active.md', '---\nstatus: active\nupdated_at: 2026-12-09\n---\n# Active fact\nVISIBLE_BODY')
        context = load_context('rafid', ['active'], knowledge_root=self.root)
        self.assertIn('VISIBLE_BODY', context)
        self.assertNotIn('updated_at:', context)

    def test_index_failure_fallback_still_hides_archived_notes(self):
        self.write('facts/current.md', '# Spektrometer\nCURRENT_BODY')
        self.write('facts/archive.md', '---\nstatus: archived\n---\n# Spektrometer\nARCHIVE_BODY')
        failing_index = types.SimpleNamespace(search_memory=lambda *_a, **_k: (_ for _ in ()).throw(OSError('fixture')))
        with patch.dict(sys.modules, {'john.memory_index': failing_index}):
            context = load_context('rafid', ['spektrometer'], knowledge_root=self.root)
        self.assertIn('CURRENT_BODY', context)
        self.assertNotIn('ARCHIVE_BODY', context)

    def test_fallback_honors_last_status_and_json_escaped_status(self):
        self.write('facts/duplicate.md', '---\nstatus: active\nstatus: superseded\n---\n# Obsolete\nDUPLICATE_STATUS')
        self.write('learned/rafid_corrections.md', '---\nstatus: "\\u0073uperseded"\n---\nESCAPED_STATUS')
        failing_index = types.SimpleNamespace(ensure_index_fresh=lambda *_: (_ for _ in ()).throw(OSError('fixture')),
                                              _search_index_fresh=lambda *_: [])
        with patch.dict(sys.modules, {'john.memory_index': failing_index}):
            context = load_context('rafid', ['obsolete'], knowledge_root=self.root, include_episodes=True)
        self.assertNotIn('DUPLICATE_STATUS', context)
        self.assertNotIn('ESCAPED_STATUS', context)

    def test_indented_temporal_status_is_hidden_in_sender_and_fallback_notes(self):
        self.write('people/rafid.md', '---\n  status: superseded\n---\n# Rafid\nINACTIVE_PERSON')
        self.write('facts/obsolete.md', '---\n\tstatus: archived\n---\n# Obsolete\nINACTIVE_FACT')
        failing_index = types.SimpleNamespace(ensure_index_fresh=lambda *_: (_ for _ in ()).throw(OSError('fixture')),
                                              _search_index_fresh=lambda *_: [])
        with patch.dict(sys.modules, {'john.memory_index': failing_index}):
            context = load_context('rafid', ['obsolete'], knowledge_root=self.root)
        self.assertNotIn('INACTIVE_PERSON', context)
        self.assertNotIn('INACTIVE_FACT', context)

    def test_ranked_group_search_cannot_use_other_group_or_private_sources(self):
        self.write('chats/group_a/2026-12-07.md', '# Spektrometer\nALLOWED_GROUP_A')
        for day in range(1, 15):
            self.write(f'chats/group_b/2026-11-{day:02d}.md', '# Spektrometer spektrometer\nPRIVATE_GROUP_B')
        for relative in ('people/rafid.md', 'facts/owner.md', 'episodes/2026-12-09.md',
                         'personal_chats/group_b/2026-12-09.md'):
            self.write(relative, '# Spektrometer spektrometer\nPRIVATE_OWNER')
        context = load_context('someone', ['spektrometer'], knowledge_root=self.root,
            include_people=False, include_preferences=False, include_facts=False,
            include_inventory=False, include_world=False, include_episodes=False,
            include_personal_chats=False, include_chat_summaries=True, chat_id='group_a')
        self.assertIn('ALLOWED_GROUP_A', context)
        self.assertNotIn('PRIVATE_', context)

    def test_scoped_queries_share_one_freshness_walk_per_turn(self):
        self.write('episodes/2026-12-09.md', '# Today')
        self.write('chats/group_a/2026-12-09.md', '# Group')
        self.write('personal_chats/group_a/2026-12-09.md', '# Personal')
        freshness, queries = [], []
        def search(_root, _query, **kwargs):
            queries.append(kwargs)
            return []
        index = types.SimpleNamespace(ensure_index_fresh=lambda root: freshness.append(root),
                                      _search_index_fresh=search)
        with patch.dict(sys.modules, {'john.memory_index': index}):
            load_context('rafid', ['spektrometer'], knowledge_root=self.root,
                         include_episodes=True, include_personal_chats=True)
        self.assertEqual(len(freshness), 1)
        self.assertGreaterEqual(len(queries), 3)
        freshness.clear()
        queries.clear()
        with patch.dict(sys.modules, {'john.memory_index': index}):
            load_context('someone', ['spektrometer'], knowledge_root=self.root,
                include_people=False, include_preferences=False, include_facts=False,
                include_inventory=False, include_world=False, include_chat_summaries=True,
                chat_id='group_a')
        self.assertEqual(len(freshness), 1)
        self.assertEqual(len(queries), 1)
        self.assertEqual(queries[0]['folders'], ('chats',))
        self.assertEqual(queries[0]['chat_key'], 'group_a')

    def test_no_hints_continuity_never_opens_the_index(self):
        self.write('episodes/2026-12-09.md', '# Recent\nRECENT_BODY')
        index = types.SimpleNamespace(ensure_index_fresh=lambda *_: self.fail('Unexpected index scan'),
                                      _search_index_fresh=lambda *_: self.fail('Unexpected index query'))
        with patch.dict(sys.modules, {'john.memory_index': index}):
            context = load_context('rafid', knowledge_root=self.root, include_episodes=True)
        self.assertIn('RECENT_BODY', context)

    def test_ranked_archives_keep_recent_fourteen_file_boundary(self):
        self.write('episodes/2026-11-01.md', '# Spektrometer spektrometer\nOUTSIDE_WINDOW')
        for day in range(1, 15):
            self.write(f'episodes/2026-12-{day:02d}.md', '# Plain daily\nCURRENT_DAY')
        context = load_context('rafid', ['spektrometer'], knowledge_root=self.root, include_episodes=True)
        self.assertNotIn('OUTSIDE_WINDOW', context)

    def test_symlink_fallback_cannot_import_external_note(self):
        outside = Path(self.tmp.name) / 'outside.md'
        outside.write_text('# Spektrometer\nEXTERNAL_PRIVATE', encoding='utf-8')
        (self.root / 'facts').mkdir()
        try:
            (self.root / 'facts' / 'escape.md').symlink_to(outside)
        except OSError:
            self.skipTest('Symlink creation requires Windows privilege')
        failing_index = types.SimpleNamespace(search_memory=lambda *_a, **_k: (_ for _ in ()).throw(OSError('fixture')))
        with patch.dict(sys.modules, {'john.memory_index': failing_index}):
            context = load_context('rafid', ['spektrometer'], knowledge_root=self.root)
        self.assertNotIn('EXTERNAL_PRIVATE', context)


if __name__ == '__main__':
    unittest.main()
