import json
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

    def test_patches_no_reply_guard_on_fresh_and_prior_send_block_idempotently(self):
        prior_bridge = (
            "function getArg(_k, d) { return d; }\n"
            "async function alignGroupMentions(c, t, m) { return { text: t, mentions: m || [] }; }\n"
            "function splitLongMessage(m) { return [m]; }\n"
            "function formatOutgoingMessage(m) { return m; }\n"
            "function buildTextSendPayload(text, opts) { return { content: { text, mentions: opts.mentions }, options: {} }; }\n"
            "let sock = {};\n"
            "let connectionState = 'connected';\n"
            "const app = { post() {} };\n"
            "app.post('/send', async (req, res) => {\n"
            "  if (!sock || connectionState !== 'connected') {\n"
            "    return res.status(503).json({ error: 'Not connected to WhatsApp' });\n"
            "  }\n\n"
            "  const { chatId, message, replyTo, mentions } = req.body;\n"
            "  if (!chatId || !message) {\n"
            "    return res.status(400).json({ error: 'chatId and message are required' });\n"
            "  }\n\n"
            "  try { res.json({ success: true }); } catch {} });\n"
        )
        patched_once = br.patch_bridge_source(prior_bridge)
        self.assertIn("messageId: 'suppressed'", patched_once)
        self.assertIn('/^\\[?no_reply\\]?$/i', patched_once)
        self.assertEqual(br.patch_bridge_source(patched_once), patched_once)

        fresh_send = br.patch_bridge_source(
            "import { makeWASocket, fetchLatestBaileysVersion, downloadMediaMessage } from '@whiskeysockets/baileys';\n"
            + br._OLD_SEND_BLOCK
            + "\n    }\n  } catch {} });\n"
        )
        self.assertIn("messageId: 'suppressed'", fresh_send)
        self.assertEqual(br.patch_bridge_source(fresh_send), fresh_send)

        node = shutil.which('node')
        if node:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'bridge.js'
                path.write_text(patched_once, encoding='utf-8')
                check = subprocess.run([node, '--check', str(path)], capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stderr)

    def test_upgrades_6287236_send_block_patches_media_and_syncs_contact_names_in_node(self):
        # Simulate bridge.js already patched at 6287236 (without contextInfo.mentionedJid or contact cache)
        v628_send_block = (
            "    for (let i = 0; i < chunks.length; i += 1) {\n"
            "      const aligned = await alignGroupMentions(chatId, chunks[i], i === 0 ? mentions : []);\n"
            + br._OLD_6287236_PAYLOAD_BLOCK
            + "\n"
        )
        prior_bridge = (
            "import { makeWASocket, fetchLatestBaileysVersion, downloadMediaMessage } from '@whiskeysockets/baileys';\n"
            + br._OLD_FS_IMPORT + "\n"
            + br._OLD_SESSION_DIR_LINE + "\n"
            + "function getArg(_k, d) { return d; }\n"
            + "const app = { post() {} };\n"
            + "function addMentions(p, m) { if (m?.length) p.mentions = m; return p; }\n"
            + "async function alignGroupMentions(c, t, m) { return { text: t, mentions: m || [] }; }\n"
            + "const sock = { ev: { on() {} } };\n"
            + br._OLD_UPSERT_BLOCK + "\n    }\n  });\n"
            + "app.post('/send', async (req, res) => {\n  try {\n"
            + v628_send_block
            + "    }\n  } catch {} });\n"
            + "app.post('/send-media', async (req, res) => {\n  try {\n    let msgPayload = { caption };\n"
            + br._OLD_SEND_MEDIA_LINE + "\n  } catch {} });\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            bridge = source / 'scripts/whatsapp-bridge/bridge.js'
            bridge.parent.mkdir(parents=True)
            bridge.write_bytes(prior_bridge.encode('utf-8'))
            backups = []
            self.assertTrue(br.apply(source, backups))
            patched = bridge.read_text(encoding='utf-8')
            self.assertIn('mentionedJid: aligned.mentions', patched)
            self.assertIn('alignedMedia', patched)
            self.assertIn('john-contacts-cache.json', patched)
            self.assertIn('johnContactsListeners', patched)
            self.assertFalse(br.apply(source, backups))

            node = shutil.which('node')
            if node:
                # Test recordContactNames helper writes john-contacts-cache.json preferring saved name over pushName
                start = patched.index('const CONTACT_CACHE_FILE')
                end = patched.index('function getArg(')
                cache_js = patched[start:end]
                session_dir = Path(tmp) / 'sess'
                harness = (
                    "const assert = require('node:assert');\n"
                    "const path = require('node:path');\n"
                    "const { existsSync, mkdirSync, readFileSync, writeFileSync: _johnWriteFileSync, renameSync: _johnRenameSync } = require('node:fs');\n"
                    f"const SESSION_DIR = {json.dumps(str(session_dir))};\n"
                    + cache_js
                    + "\nrecordContactNames([\n"
                    "  { id: '94721745653901@lid', phoneNumber: '6281234567890@s.whatsapp.net', notify: 'Bejonaldo Bejonjonjonjon' },\n"
                    "  { id: '94721745653901@lid', name: 'Bejonaldo Saved' },\n"
                    "  { id: '94721745653901@lid', notify: 'Bejonaldo PushLater' },\n"
                    "]);\n"
                    "flushContactNamesCache();\n"
                    "const data = JSON.parse(readFileSync(CONTACT_CACHE_FILE, 'utf-8'));\n"
                    "assert.strictEqual(data['94721745653901'], 'Bejonaldo Saved');\n"
                    "assert.strictEqual(data['6281234567890'], 'Bejonaldo Bejonjonjonjon');\n"
                )
                run = subprocess.run([node, '--input-type=commonjs', '-e', harness], capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)

    def test_patches_no_reply_guard_on_fresh_and_prior_send_block_idempotently(self):
        prior_bridge = (
            "function getArg(_k, d) { return d; }\n"
            "async function alignGroupMentions(c, t, m) { return { text: t, mentions: m || [] }; }\n"
            "function splitLongMessage(m) { return [m]; }\n"
            "function formatOutgoingMessage(m) { return m; }\n"
            "function buildTextSendPayload(text, opts) { return { content: { text, mentions: opts.mentions }, options: {} }; }\n"
            "let sock = {};\n"
            "let connectionState = 'connected';\n"
            "const app = { post() {} };\n"
            "app.post('/send', async (req, res) => {\n"
            "  if (!sock || connectionState !== 'connected') {\n"
            "    return res.status(503).json({ error: 'Not connected to WhatsApp' });\n"
            "  }\n\n"
            "  const { chatId, message, replyTo, mentions } = req.body;\n"
            "  if (!chatId || !message) {\n"
            "    return res.status(400).json({ error: 'chatId and message are required' });\n"
            "  }\n\n"
            "  try { res.json({ success: true }); } catch {} });\n"
        )
        patched_once = br.patch_bridge_source(prior_bridge)
        self.assertIn("messageId: 'suppressed'", patched_once)
        self.assertIn('/^\\[?no_reply\\]?$/i', patched_once)
        self.assertEqual(br.patch_bridge_source(patched_once), patched_once)

        fresh_send = br.patch_bridge_source(
            "import { makeWASocket, fetchLatestBaileysVersion, downloadMediaMessage } from '@whiskeysockets/baileys';\n"
            + br._OLD_SEND_BLOCK
            + "\n    }\n  } catch {} });\n"
        )
        self.assertIn("messageId: 'suppressed'", fresh_send)
        self.assertEqual(br.patch_bridge_source(fresh_send), fresh_send)

        node = shutil.which('node')
        if node:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'bridge.js'
                path.write_text(patched_once, encoding='utf-8')
                check = subprocess.run([node, '--check', str(path)], capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stderr)

    def test_patches_status_ack_and_offline_batch_resilience_idempotently_and_runs_in_node(self):
        # 1. Fresh bridge with _OLD_UPSERT_BLOCK
        fresh_src = (
            "import { makeWASocket, fetchLatestBaileysVersion, downloadMediaMessage } from '@whiskeysockets/baileys';\n"
            + br._OLD_FS_IMPORT + "\n"
            + br._OLD_SESSION_DIR_LINE + "\n"
            + "function getArg(_k, d) { return d; }\n"
            + br._OLD_UPSERT_BLOCK + "\n    }\n  });\n"
        )
        patched_fresh = br.patch_bridge_source(fresh_src)
        self.assertIn('johnStatusAckResilience', patched_fresh)
        self.assertIn("_johnWs.on('CB:status'", patched_fresh)
        self.assertIn("offline_batch", patched_fresh)
        self.assertEqual(br.patch_bridge_source(patched_fresh), patched_fresh)

        # 2. Upgrade from prior patched bridge that already has johnContactsListeners
        prior_src = (
            "  // johnContactsListeners\n"
            "  sock.ev.on('messaging-history.set', () => {});\n"
        )
        upgraded = br.patch_bridge_source(prior_src)
        self.assertIn('johnStatusAckResilience', upgraded)
        self.assertEqual(br.patch_bridge_source(upgraded), upgraded)

        node = shutil.which('node')
        if node:
            start = upgraded.index('  // johnStatusAckResilience')
            end = upgraded.index('  // johnContactsListeners')
            snippet = upgraded[start:end]
            harness = (
                "const assert = require('node:assert');\n"
                "const { EventEmitter } = require('node:events');\n"
                "const ws = new EventEmitter();\n"
                "ws.isOpen = true;\n"
                "const acked = [];\n"
                "const sent = [];\n"
                "const sock = {\n"
                "  ws,\n"
                "  ev: { on() {} },\n"
                "  sendMessageAck: async (n) => acked.push(n),\n"
                "  sendNode: async (n) => sent.push(n),\n"
                "};\n"
                + snippet
                + "\n(async () => {\n"
                "  ws.emit('CB:status', { tag: 'status', attrs: { id: 'S1' } });\n"
                "  ws.emit('CB:ib,,offline_preview', {});\n"
                "  for (let i = 0; i < 100; i++) ws.emit('frame', { tag: 'message', attrs: { offline: '1' } });\n"
                "  await new Promise((r) => setTimeout(r, 20));\n"
                "  assert.strictEqual(acked.length, 1);\n"
                "  assert.strictEqual(sent.length, 1);\n"
                "  ws.emit('CB:ib,,offline', {});\n"
                "  for (let i = 0; i < 100; i++) ws.emit('frame', { tag: 'message', attrs: { offline: '1' } });\n"
                "  await new Promise((r) => setTimeout(r, 20));\n"
                "  assert.strictEqual(sent.length, 1);\n"
                "  ws.emit('close');\n"
                "  assert.strictEqual(ws.listenerCount('CB:status'), 0);\n"
                "})().catch((e) => { console.error(e); process.exit(1); });\n"
            )
            run = subprocess.run([node, '--input-type=commonjs', '-e', harness], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_patches_upstream_mention_all_send_block_repairs_align_helper_and_skips_fromme_pushname(self):
        # Simulate live upstream bridge.js where send-media already had alignedMedia while /send had mentionAll
        live_like = (
            SAMPLE_BRIDGE
            + "\nconst app = { post() {} };\n"
            + "const connectionState = 'connected';\n"
            + "let sock = { ev: { on() {} } };\n"
            + "const messageStore = { remember() {} };\n"
            + "function splitLongMessage(m) { return [m]; }\n"
            + "function formatOutgoingMessage(m) { return m; }\n"
            + "function buildTextSendPayload(text, opts) { return { content: { text, mentions: opts.mentions }, options: {} }; }\n"
            + "function sendWithTimeout() {}\n"
            + "function addMentions(p, m) { return p; }\n"
            + "function recordContactNames() {}\n"
            + "  sock.ev.on('messages.upsert', async ({ messages, type }) => {\n"
            + "    if (type !== 'notify' && type !== 'append') return;\n"
            + br._OLD_PUSHNAME_LOOP + "\n  });\n"
            + br._OLD_SEND_BLOCK_MENTION_ALL
            + "\n      const sent = await sendWithTimeout(chatId, payload, options);\n"
            + "    }\n    res.json({ success: true });\n  } catch (err) { res.status(500).json({ error: err.message }); }\n});\n"
            + "app.post('/send-media', async (req, res) => {\n  try {\n    let msgPayload = { caption: '' };\n"
            + br._NEW_SEND_MEDIA_BLOCK + "\n  } catch {} });\n"
        )
        patched = br.patch_bridge_source(live_like)
        self.assertIn('async function alignGroupMentions(', patched)
        self.assertIn("messageId: 'suppressed'", patched)
        self.assertIn('mentionedJid: aligned.mentions', patched)
        self.assertIn('mentionAll: i === 0 ? isMentionAll : undefined', patched)
        self.assertIn('if (m?.pushName && !m?.key?.fromMe)', patched)
        self.assertEqual(br.patch_bridge_source(patched), patched)

        node = shutil.which('node')
        if node:
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'bridge.js'
                path.write_text(patched, encoding='utf-8')
                check = subprocess.run([node, '--check', str(path)], capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stderr)


if __name__ == '__main__':
    unittest.main()
