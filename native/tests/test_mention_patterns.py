"""Tests for vocative WhatsApp mention patterns and config helper."""

import os
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'plugins'))
sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
from john.persona import NAME_MENTION_PATTERN
from mention_patterns import DEFAULT_MENTION_PATTERNS, apply


class MentionPatternTests(unittest.TestCase):
    def test_script_and_plugin_patterns_stay_in_sync(self):
        self.assertEqual(DEFAULT_MENTION_PATTERNS, [NAME_MENTION_PATTERN])
        compiled = [re.compile(p) for p in DEFAULT_MENTION_PATTERNS]
        for text in ('john', 'john lg ngapain', 'John suruh pd isi', 'oi john',
                     'ngetes doang john', 'John, tolong', 'bener gak john'):
            self.assertTrue(any(p.search(text) for p in compiled), msg=text)
        for text in ('jon', 'jhon', 'jogn', 'johm', 'mustard', 'johnson', 'wkwk', 'cek dulu guys', '🤣🤣🤣'):
            self.assertFalse(any(p.search(text) for p in compiled), msg=text)

    @unittest.skipUnless(os.environ.get('HERMES_SOURCE'), 'Requires pinned HERMES_SOURCE')
    def test_apply_writes_mention_patterns_with_backup(self):
        import upstream
        import hermes_yaml as yaml

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            path = home / 'config.yaml'
            original = 'whatsapp: {require_mention: true}\n'
            path.write_bytes(original.encode())
            backups = []
            apply(home, upstream.SOURCE, backups)
            self.assertEqual(backups, [(path, original.encode())])
            config = yaml.safe_load(path.read_text())
            self.assertEqual(config['whatsapp']['mention_patterns'], DEFAULT_MENTION_PATTERNS)


if __name__ == '__main__':
    unittest.main()
