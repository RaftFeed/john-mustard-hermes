"""Check document and archive lookups in the generated WhatsApp helper."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import bridge_resilience as br


class BridgeMimeExtensionTests(unittest.TestCase):
    def test_extended_mime_map_in_both_key_styles(self):
        expected = {
            'md': 'text/markdown',
            'markdown': 'text/markdown',
            'json': 'application/json',
            'yaml': 'application/yaml',
            'yml': 'application/yaml',
            'html': 'text/html',
            'rtf': 'application/rtf',
            'odt': 'application/vnd.oasis.opendocument.text',
            '7z': 'application/x-7z-compressed',
            'gz': 'application/gzip',
        }
        for prefix, key in [('', 'pdf'), ('.', "'.pdf'")]:
            with self.subTest(prefix=prefix):
                source = f"const MIME_MAP = {{\n  {key}: 'application/pdf'\n}};\n"
                patched = br.patch_bridge_helpers(source)
                self.assertEqual(br.patch_bridge_helpers(patched), patched)
                subprocess.run(['node', '--check'], input=patched, text=True, check=True)
                output = subprocess.check_output(
                    ['node'], input=patched + '\nconsole.log(JSON.stringify(MIME_MAP));', text=True
                )
                mapping = json.loads(output)
                for ext, mime in expected.items():
                    self.assertEqual(mapping.get(prefix + ext), mime, prefix + ext)
