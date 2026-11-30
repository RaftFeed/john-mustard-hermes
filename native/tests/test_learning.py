import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / 'knowledge'
        for sub in ('people', 'facts', 'preferences', 'tools', 'world', 'learned'):
            (self.root / sub).mkdir(parents=True)

    def test_record_preference_appends(self):
        from john.learning import record_preference
        path = record_preference('rafid', 'lebih suka jawaban singkat', knowledge_root=self.root)
        self.assertTrue(path.is_file())
        self.assertIn('singkat', path.read_text(encoding='utf-8'))

    def test_record_world_and_correction(self):
        from john.learning import record_correction, record_world
        self.assertTrue(record_world('firecrawl', 'API key di env', knowledge_root=self.root).is_file())
        self.assertTrue(record_correction('rafid', 'bukan gitu, pakai gw/lu', knowledge_root=self.root).is_file())

    def test_explicit_only_categories_are_not_auto_written(self):
        from john.learning import AUTO_WRITE_CATEGORIES
        self.assertNotIn('facts', AUTO_WRITE_CATEGORIES)
        self.assertNotIn('people', AUTO_WRITE_CATEGORIES)

    def test_writes_are_idempotent_per_note(self):
        from john.learning import record_preference
        first = record_preference('rafid', 'sama', knowledge_root=self.root)
        record_preference('rafid', 'sama', knowledge_root=self.root)
        self.assertEqual(first.read_text(encoding='utf-8').count('sama'), 1)

    def test_path_escape_is_sanitized(self):
        from john.learning import record_world
        path = record_world('../escape', 'nope', knowledge_root=self.root)
        self.assertEqual(path.parent, (self.root / 'world').resolve())

    def test_hook_is_off_by_default(self):
        from john.learning import apply_hook
        event = SimpleNamespace(text='bukan gitu, maksudku besok', source=SimpleNamespace(user_id='u1'))
        self.assertEqual(apply_hook(event), [])

    def test_hook_records_correction_and_preference(self):
        from john.learning import apply_hook
        event = SimpleNamespace(text='bukan gitu, panggil aku Rafid aja', source=SimpleNamespace(user_id='u1'))
        written = apply_hook(event, enabled=True, knowledge_root=self.root)
        folders = {path.parent.name for path in written}
        self.assertIn('learned', folders)
        self.assertIn('preferences', folders)

    def test_hook_records_shared_url(self):
        from john.learning import apply_hook
        event = SimpleNamespace(text='baca https://example.org/riset ya', source=SimpleNamespace(user_id='u1'))
        written = apply_hook(event, enabled=True, knowledge_root=self.root)
        self.assertTrue(any(path.parent.name == 'world' for path in written))

    def test_hook_never_writes_people_or_facts(self):
        from john.learning import apply_hook
        event = SimpleNamespace(text='catat nama saya Budi, rekening BCA 123', source=SimpleNamespace(user_id='u1'))
        written = apply_hook(event, enabled=True, knowledge_root=self.root)
        self.assertFalse(any(path.parent.name in ('people', 'facts') for path in written))

    def test_hook_supports_resolved_sender_and_disables_prefs_in_groups(self):
        from john.learning import apply_hook
        event = SimpleNamespace(text='panggil aku Mas, bukan gitu', source=SimpleNamespace(user_id='90001@lid'))
        written = apply_hook(event, enabled=True, knowledge_root=self.root,
                             sender='Rafid', allow_preferences=False)
        self.assertEqual([path.parent.name for path in written], ['learned'])
        self.assertEqual(written[0].name, 'rafid_corrections.md')

    def test_hook_records_commitment_only_when_owner_dm_enabled(self):
        from john.evolution import list_commitments
        from john.learning import apply_hook

        event = SimpleNamespace(text='nanti malam gw kirim laporan ke Budi', source=SimpleNamespace(user_id='628111'))
        apply_hook(event, enabled=True, knowledge_root=self.root, allow_commitments=False)
        self.assertEqual(list_commitments(self.root, status='open'), [])

        written = apply_hook(event, enabled=True, knowledge_root=self.root, allow_commitments=True)
        self.assertTrue(any(p.name == 'commitments.json' for p in written))
        self.assertEqual(len(list_commitments(self.root, status='open')), 1)


if __name__ == '__main__':
    unittest.main()
