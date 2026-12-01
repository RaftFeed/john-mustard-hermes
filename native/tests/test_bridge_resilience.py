from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).parents[1] / 'scripts'))
import bridge_resilience as br

SAMPLE_BRIDGE = """import { makeWASocket, fetchLatestBaileysVersion, downloadMediaMessage } from '@whiskeysockets/baileys';

const getWAVersion = createVersionResolver(fetchLatestBaileysVersion);

async function handle(msg, sock, logger) {
  const event = await extractBridgeEvent({
    msg,
    downloadMedia: async (mediaMsg) => downloadMediaMessage(mediaMsg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage }),
  });
  return event;
}
"""


class BridgeResilienceTests(unittest.TestCase):
    def test_patches_version_resolver_and_media_retry_idempotently(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            bridge = source / 'scripts/whatsapp-bridge/bridge.js'
            bridge.parent.mkdir(parents=True)
            bridge.write_bytes(SAMPLE_BRIDGE.encode('utf-8'))
            backups = []

            self.assertTrue(br.apply(source, backups))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0][0], bridge)
            self.assertEqual(backups[0][1], SAMPLE_BRIDGE.encode('utf-8'))

            patched = bridge.read_text(encoding='utf-8')
            self.assertIn('fetchLatestWaWebVersion', patched)
            self.assertIn('const live = await fetchLatestWaWebVersion();', patched)
            self.assertIn('for (let attempt = 0; attempt < 3; attempt++)', patched)
            self.assertNotIn(br._OLD_VERSION_LINE, patched)
            self.assertNotIn(br._OLD_DOWNLOAD_LINE, patched)

            # Second call is a clean no-op.
            self.assertFalse(br.apply(source, backups))
            self.assertEqual(len(backups), 1)

            node = shutil.which('node')
            if node:
                check = subprocess.run([node, '--check', str(bridge)], capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stderr)

    def test_missing_bridge_file_is_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            backups = []
            self.assertFalse(br.apply(Path(tmp), backups))
            self.assertEqual(backups, [])


if __name__ == '__main__':
    unittest.main()
