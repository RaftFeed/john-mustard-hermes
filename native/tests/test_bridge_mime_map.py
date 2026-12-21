"""Idempotent Office/common MIME_MAP patch and exact rollback in bridge_resilience."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import bridge_resilience as br


BARE_HELPERS = """const MIME_MAP = {
  jpg: 'image/jpeg',
  pdf: 'application/pdf',
  doc: 'application/msword',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
};

function extract(contextInfo, hasQuotedMessage) {
  return {
    hasQuotedMessage,
    botIds,
  };
}
"""

DOTTED_HELPERS = """const MIME_MAP = {
  '.pdf': 'application/pdf',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
};
"""


class BridgeMimeMapTests(unittest.TestCase):
    def test_patches_office_mime_entries_idempotently_with_exact_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            helper = source / 'scripts/whatsapp-bridge/bridge_helpers.js'
            helper.parent.mkdir(parents=True)
            original = BARE_HELPERS.encode('utf-8')
            helper.write_bytes(original)
            backups = []

            self.assertTrue(br.apply(source, backups))
            self.assertEqual(backups, [(helper, original)])
            patched = helper.read_text(encoding='utf-8')
            self.assertIn('isForwarded:', patched)
            for ext, mime in br._EXTRA_MIME_ENTRIES:
                self.assertIn(f"{ext}: '{mime}'", patched)

            # Second apply is a strict no-op.
            self.assertFalse(br.apply(source, backups))
            self.assertEqual(len(backups), 1)

            node = shutil.which('node')
            if node:
                check = subprocess.run([node, '--check', str(helper)], capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stderr)
                eval_js = (
                    'const botIds = [];\n' + patched + '\n'
                    'const assert = require("node:assert/strict");\n'
                    'assert.equal(MIME_MAP.pptx, "application/vnd.openxmlformats-officedocument.presentationml.presentation");\n'
                    'assert.equal(MIME_MAP.ppt, "application/vnd.ms-powerpoint");\n'
                    'assert.equal(MIME_MAP.xls, "application/vnd.ms-excel");\n'
                    'assert.equal(MIME_MAP.csv, "text/csv");\n'
                    'assert.equal(MIME_MAP.txt, "text/plain");\n'
                    'assert.equal(MIME_MAP.zip, "application/zip");\n'
                    'assert.equal(extract({isForwarded: true}, false).isForwarded, true);\n'
                )
                run = subprocess.run([node, '--input-type=commonjs', '-e', eval_js], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)

            # Byte-for-byte rollback restores original file exactly.
            for target, content in reversed(backups):
                target.write_bytes(content)
            self.assertEqual(helper.read_bytes(), original)

    def test_preserves_dotted_key_style_and_is_idempotent(self):
        patched = br.patch_bridge_helpers(DOTTED_HELPERS)
        for ext, mime in br._EXTRA_MIME_ENTRIES:
            self.assertIn(f"'.{ext}': '{mime}'", patched)
        self.assertEqual(br.patch_bridge_helpers(patched), patched)
        node = shutil.which('node')
        if node:
            eval_js = (
                patched + '\n'
                'const assert = require("node:assert/strict");\n'
                'assert.equal(MIME_MAP[".pptx"], "application/vnd.openxmlformats-officedocument.presentationml.presentation");\n'
                'assert.equal(MIME_MAP[".zip"], "application/zip");\n'
            )
            run = subprocess.run([node, '--input-type=commonjs', '-e', eval_js], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
