import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))


class FrozenFilesTests(unittest.TestCase):
    def test_personality_is_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/host/PERSONALITY.md'))
        self.assertTrue(is_frozen('/absolute/path/native/host/PERSONALITY.md'))

    def test_secretary_rules_is_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/host/SECRETARY_RULES.md'))

    def test_soul_md_is_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/host/SOUL.md'))

    def test_quick_lists_is_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/plugins/john/quick_lists.py'))

    def test_reminder_formatters_are_frozen(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen('native/plugins/john/jobs.py'))
        self.assertTrue(is_frozen('native/plugins/john/agenda.py'))

    def test_windows_and_relative_paths_are_normalized(self):
        from john.frozen import is_frozen
        self.assertTrue(is_frozen(r'C:\repo\native\host\PERSONALITY.md'))
        self.assertTrue(is_frozen('./native/host/../host/SOUL.md'))

    def test_knowledge_is_not_frozen(self):
        from john.frozen import is_frozen
        self.assertFalse(is_frozen('knowledge/world/topic.md'))

    def test_playground_is_not_frozen(self):
        from john.frozen import is_frozen
        self.assertFalse(is_frozen('plugins/_playground/test/handler.js'))

    def test_skills_is_not_frozen(self):
        from john.frozen import is_frozen
        self.assertFalse(is_frozen('skills/internet-search/SKILL.md'))

    def test_other_native_plugin_files_are_not_frozen(self):
        from john.frozen import is_frozen
        self.assertFalse(is_frozen('native/plugins/john/persona.py'))

    def test_check_write_raises_on_frozen(self):
        from john.frozen import check_write_allowed
        with self.assertRaises(PermissionError):
            check_write_allowed('native/host/PERSONALITY.md')

    def test_check_write_allows_non_frozen(self):
        from john.frozen import check_write_allowed
        check_write_allowed('knowledge/people/rafid.md')  # Should not raise


if __name__ == '__main__':
    unittest.main()
