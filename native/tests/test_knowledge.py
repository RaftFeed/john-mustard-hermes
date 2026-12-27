import sys
import tempfile
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))


class KnowledgeLoadingTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.knowledge = Path(self.tmpdir) / 'knowledge'
        for sub in ('people', 'facts', 'preferences', 'tools', 'world', 'learned'):
            (self.knowledge / sub).mkdir(parents=True)

    def test_loads_sender_people_file(self):
        (self.knowledge / 'people' / 'rafid.md').write_text('# Rafid\n- Owner\n', encoding='utf-8')
        from john.knowledge import load_context
        ctx = load_context('rafid', knowledge_root=self.knowledge)
        self.assertIn('Rafid', ctx)
        self.assertIn('Owner', ctx)

    def test_loads_inventory(self):
        (self.knowledge / 'tools' / 'inventory.md').write_text('# Tools\n- john_tasks\n', encoding='utf-8')
        from john.knowledge import load_context
        ctx = load_context('rafid', knowledge_root=self.knowledge)
        self.assertIn('john_tasks', ctx)

    def test_loads_preferences(self):
        (self.knowledge / 'preferences' / 'rafid_comm.md').write_text('gw/lu style\n', encoding='utf-8')
        from john.knowledge import load_context
        ctx = load_context('rafid', knowledge_root=self.knowledge)
        self.assertIn('gw/lu style', ctx)

    def test_keyword_search_facts(self):
        (self.knowledge / 'facts' / 'jadwal_kuliah.md').write_text('# Jadwal\nSenin Fisika\n', encoding='utf-8')
        (self.knowledge / 'facts' / 'rekening.md').write_text('# Rekening\nBCA 123\n', encoding='utf-8')
        from john.knowledge import load_context
        ctx = load_context('rafid', topic_hints=['kuliah', 'jadwal'],
                           knowledge_root=self.knowledge)
        self.assertIn('Fisika', ctx)
        self.assertNotIn('BCA', ctx)

    def test_learned_only_loads_on_match(self):
        (self.knowledge / 'learned' / 'nada_boss.md').write_text('Jangan pakai emoji berlebihan\n', encoding='utf-8')
        from john.knowledge import load_context
        self.assertNotIn('emoji', load_context('rafid', knowledge_root=self.knowledge))
        self.assertIn('emoji', load_context('rafid', topic_hints=['nada'],
                                            knowledge_root=self.knowledge))

    def test_missing_sender_file_no_error(self):
        from john.knowledge import load_context
        ctx = load_context('unknown_person', knowledge_root=self.knowledge)
        self.assertIsInstance(ctx, str)

    def test_sender_name_is_sanitized(self):
        (self.knowledge / 'people' / 'rafid.md').write_text('# Rafid\n', encoding='utf-8')
        from john.knowledge import load_context
        self.assertIn('# Rafid', load_context('../../Rafid', knowledge_root=self.knowledge))

    def test_total_context_within_budget(self):
        for i in range(20):
            (self.knowledge / 'facts' / f'fact_{i}.md').write_text('x' * 500, encoding='utf-8')
        from john.knowledge import load_context
        ctx = load_context('rafid', topic_hints=[f'fact_{i}' for i in range(20)],
                           knowledge_root=self.knowledge)
        self.assertLess(len(ctx), 15000)

    def test_extract_topic_hints_filters_stop_words(self):
        from john.knowledge import extract_topic_hints
        hints = extract_topic_hints('tolong ingetin jadwal kuliah besok ya')
        self.assertIn('jadwal', hints)
        self.assertIn('kuliah', hints)
        self.assertNotIn('tolong', hints)
        self.assertLessEqual(len(hints), 5)

    def test_private_facts_and_inventory_can_be_disabled_for_groups(self):
        (self.knowledge / 'facts' / 'rekening.md').write_text('BCA 123', encoding='utf-8')
        (self.knowledge / 'tools' / 'inventory.md').write_text('john_workflow', encoding='utf-8')
        (self.knowledge / 'world' / 'news.md').write_text('artikel', encoding='utf-8')
        from john.knowledge import load_context
        ctx = load_context('mami', topic_hints=['rekening', 'news'],
                           knowledge_root=self.knowledge,
                           include_facts=False, include_inventory=False, include_world=False)
        self.assertNotIn('BCA', ctx)
        self.assertNotIn('john_workflow', ctx)
        self.assertNotIn('artikel', ctx)

    def test_release_layout_resolves_persistent_knowledge_root(self):
        from john.knowledge import default_knowledge_root
        base = Path(self.tmpdir).resolve() / 'native-root'
        fake = base / 'releases' / ('a' * 40) / 'native/plugins/john/knowledge.py'
        self.assertEqual(default_knowledge_root(fake), base / 'knowledge')

    def test_migrate_knowledge_sync_is_owner_scoped_and_skip_existing(self):
        import sqlite3
        scripts_dir = str(Path(__file__).parents[2] / 'scripts')
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import migrate_knowledge
        db_path = Path(self.tmpdir) / 'john.db'
        conn = sqlite3.connect(db_path)
        try:
            conn.execute('CREATE TABLE contacts (name TEXT, phone TEXT, role TEXT, relationship TEXT, notes TEXT)')
            conn.execute('INSERT INTO contacts VALUES (?, ?, ?, ?, ?)',
                         ('Rafid', '628111', 'owner', 'self', 'Admin'))
            conn.execute('CREATE TABLE notes (key TEXT, content TEXT, chat_id TEXT, updated_at INTEGER)')
            conn.execute('INSERT INTO notes VALUES (?, ?, ?, ?)',
                         ('jadwal', 'Senin 08:00', 'owner@lid', 10))
            conn.execute('INSERT INTO notes VALUES (?, ?, ?, ?)',
                         ('rahasia_lain', 'Private user B', 'other@c.us', 20))
            conn.commit()
        finally:
            conn.close()
        (self.knowledge / 'people' / 'rafid.md').write_text('# Rafid custom\n- Kept\n', encoding='utf-8')
        contacts, notes = migrate_knowledge.sync_knowledge(
            db_path, self.knowledge, owner_ids='owner@lid', skip_existing=True,
        )
        self.assertEqual(contacts, 0)
        self.assertEqual(notes, 1)
        self.assertIn('Rafid custom', (self.knowledge / 'people' / 'rafid.md').read_text(encoding='utf-8'))
        self.assertTrue((self.knowledge / 'facts' / 'jadwal.md').is_file())
        self.assertFalse((self.knowledge / 'facts' / 'rahasia_lain.md').exists())

    def test_episodes_loaded_only_when_enabled_and_latest_two_only(self):
        ep_dir = self.knowledge / 'episodes'
        ep_dir.mkdir(parents=True, exist_ok=True)
        (ep_dir / '2026-11-28.md').write_text('# Old\n- lama banget\n', encoding='utf-8')
        (ep_dir / '2026-11-29.md').write_text('# Kemarin\n- refactor heartbeat\n', encoding='utf-8')
        (ep_dir / '2026-11-30.md').write_text('# Hari ini\n- tes refleksi\n', encoding='utf-8')
        from john.knowledge import load_context
        owner_ctx = load_context('rafid', knowledge_root=self.knowledge, include_episodes=True)
        self.assertIn('tes refleksi', owner_ctx)
        self.assertIn('refactor heartbeat', owner_ctx)
        self.assertNotIn('lama banget', owner_ctx)
        group_ctx = load_context('mami', knowledge_root=self.knowledge, include_episodes=False)
        self.assertNotIn('tes refleksi', group_ctx)

    def test_body_keyword_match_finds_learned_without_filename_hit(self):
        (self.knowledge / 'learned' / 'rafid_corrections.md').write_text(
            '# Koreksi\n- [2026-11-30 10:00 WIB] Jangan pakai format tabel markdown di WhatsApp\n',
            encoding='utf-8',
        )
        from john.knowledge import load_context
        ctx = load_context('rafid', topic_hints=['tabel'], knowledge_root=self.knowledge)
        self.assertIn('tabel markdown', ctx)

    def test_evolution_summary_injected_only_when_enabled(self):
        from john.evolution import create_core_proposal, record_commitment, save_skill_draft
        from john.knowledge import load_context

        create_core_proposal(
            self.knowledge, target_file='native/host/PERSONALITY.md', slug='tone-check',
            evidence='e', rationale='r', suggested_change='s',
        )
        save_skill_draft(self.knowledge, slug='daily-audit', description='d', instructions='i')
        record_commitment(self.knowledge, 'besok gw cek logbook')

        owner_ctx = load_context('rafid', knowledge_root=self.knowledge, include_evolution=True)
        self.assertIn('EVOLUSI & KOMITMEN', owner_ctx)
        self.assertIn('daily-audit', owner_ctx)
        self.assertIn('john_evolve', owner_ctx)

        group_ctx = load_context('mami', knowledge_root=self.knowledge, include_evolution=False)
        self.assertNotIn('EVOLUSI & KOMITMEN', group_ctx)
        self.assertNotIn('daily-audit', group_ctx)

    def test_chat_summaries_are_strictly_isolated_per_chat_id_and_capped_to_latest_two(self):
        from john.knowledge import load_context, safe_chat_key
        key_a = safe_chat_key('12345@g.us')
        key_b = safe_chat_key('67890@g.us')
        dir_a = self.knowledge / 'chats' / key_a
        dir_b = self.knowledge / 'chats' / key_b
        dir_a.mkdir(parents=True)
        dir_b.mkdir(parents=True)
        (dir_a / '2026-12-01.md').write_text('# Old\n- bahas tugas lama\n', encoding='utf-8')
        (dir_a / '2026-12-02.md').write_text('# Kemarin\n- rapat jam 8\n', encoding='utf-8')
        (dir_a / '2026-12-03.md').write_text('# Hari ini\n- deadline Jumat\n', encoding='utf-8')
        (dir_b / '2026-12-03.md').write_text('# Grup B\n- rahasia grup B\n', encoding='utf-8')

        ctx_a = load_context('mami', knowledge_root=self.knowledge,
                             chat_id='12345@g.us', include_chat_summaries=True)
        self.assertIn('deadline Jumat', ctx_a)
        self.assertIn('rapat jam 8', ctx_a)
        self.assertNotIn('bahas tugas lama', ctx_a)
        self.assertNotIn('rahasia grup B', ctx_a)

        ctx_off = load_context('mami', knowledge_root=self.knowledge,
                               chat_id='12345@g.us', include_chat_summaries=False)
        self.assertNotIn('deadline Jumat', ctx_off)

    def test_keyword_match_uses_word_boundaries_not_substrings(self):
        from john.knowledge import _keyword_match
        self.assertFalse(_keyword_match('papi_notes.md', ['api'], 'tapi kemarin lupa'))
        self.assertTrue(_keyword_match('api_keys.md', ['api'], 'kunci produksi'))
        self.assertTrue(_keyword_match('style.md', ['tabel'], 'jangan pakai _tabel_ markdown'))
        self.assertTrue(_keyword_match('jadwal_kuliah.md', ['kuliah'], 'catatan'))

    def test_extract_topic_hints_filters_indonesian_fillers(self):
        from john.knowledge import extract_topic_hints
        hints = extract_topic_hints(
            'apa kalo udah buat sama tapi gak tau nih kok banget bgt cuman jadwal rapat'
        )
        self.assertEqual(hints, ['jadwal', 'rapat'])

    def test_evolution_summary_loaded_before_keyword_hints_when_budget_full(self):
        from john.evolution import record_commitment
        from john.knowledge import load_context
        for i in range(10):
            (self.knowledge / 'facts' / f'alpha_{i}.md').write_text(
                f'alpha detail {i} ' + ('x' * 1900),
                encoding='utf-8',
            )
        record_commitment(self.knowledge, 'besok gw cek server produksi')
        ctx = load_context(
            'rafid',
            topic_hints=['alpha'],
            knowledge_root=self.knowledge,
            include_evolution=True,
        )
        self.assertIn('EVOLUSI & KOMITMEN', ctx)
        self.assertIn('besok gw cek server produksi', ctx)


if __name__ == '__main__':
    unittest.main()
