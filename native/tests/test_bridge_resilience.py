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

    def test_patches_send_mentions_alignment_idempotently_and_executes_in_node(self):
        send_sample = (
            SAMPLE_BRIDGE
            + "\nconst app = { post() {} };\n"
            + "const connectionState = 'connected';\n"
            + "let sock = null;\n"
            + "const messageStore = { remember() {} };\n"
            + "function splitLongMessage(m) { return [m]; }\n"
            + "function formatOutgoingMessage(m) { return m; }\n"
            + "function buildTextSendPayload(text, opts) { return { content: { text, mentions: opts.mentions }, options: {} }; }\n"
            + "function sendWithTimeout() {}\n"
            + "function trackSentMessageId() {}\n"
            + "function sleep() {}\n"
            + br._OLD_SEND_BLOCK
            + "\n      const sent = await sendWithTimeout(chatId, payload, options);\n"
            + "    }\n    res.json({ success: true });\n  } catch (err) { res.status(500).json({ error: err.message }); }\n});\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            bridge = source / 'scripts/whatsapp-bridge/bridge.js'
            bridge.parent.mkdir(parents=True)
            bridge.write_bytes(send_sample.encode('utf-8'))
            backups = []
            self.assertTrue(br.apply(source, backups))
            patched = bridge.read_text(encoding='utf-8')
            self.assertIn('alignGroupMentions', patched)
            self.assertIn('const aligned = await alignGroupMentions', patched)
            self.assertFalse(br.apply(source, backups))

            node = shutil.which('node')
            if node:
                check = subprocess.run([node, '--check', str(bridge)], capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stderr)

                # Extract injected helpers and exercise alignGroupMentions against mock sock.groupMetadata
                start = patched.index('const groupParticipantsCache')
                end = patched.index("app.post('/send'")
                helper_js = patched[start:end]
                harness = (
                    "const assert = require('node:assert');\n"
                    "const sock = { async groupMetadata() { return { participants: [\n"
                    "  { id: '262783346155697@lid', phoneNumber: '6281111111111@s.whatsapp.net' },\n"
                    "  { id: '6282222222222@s.whatsapp.net', lid: '999888777666555@lid' },\n"
                    "] }; } };\n"
                    + helper_js
                    + "\n(async () => {\n"
                    "  const r1 = await alignGroupMentions('12345@g.us', '@6281111111111 batu', ['6281111111111@s.whatsapp.net']);\n"
                    "  assert.strictEqual(r1.text, '@262783346155697 batu');\n"
                    "  assert.deepStrictEqual(r1.mentions, ['262783346155697@lid']);\n"
                    "  const r2 = await alignGroupMentions('12345@g.us', '@999888777666555 cek', []);\n"
                    "  assert.strictEqual(r2.text, '@6282222222222 cek');\n"
                    "  assert.deepStrictEqual(r2.mentions, ['6282222222222@s.whatsapp.net']);\n"
                    "})().catch((e) => { console.error(e); process.exit(1); });\n"
                )
                run = subprocess.run([node, '--input-type=commonjs', '-e', harness], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
