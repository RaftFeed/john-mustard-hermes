"""Harden upstream WhatsApp bridge.js against 405 stale WA version and transient media fetch failures."""

from pathlib import Path
import re

_OLD_VERSION_LINE = 'const getWAVersion = createVersionResolver(fetchLatestBaileysVersion);'
_NEW_VERSION_BLOCK = (
    'const getWAVersion = createVersionResolver(async () => {\n'
    '  try {\n'
    '    const live = await fetchLatestWaWebVersion();\n'
    '    if (live?.version) return live;\n'
    '  } catch {}\n'
    '  return fetchLatestBaileysVersion();\n'
    '});'
)

_OLD_DOWNLOAD_LINE = (
    "downloadMedia: async (mediaMsg) => downloadMediaMessage(mediaMsg, 'buffer', {}, "
    "{ logger, reuploadRequest: sock.updateMediaMessage }),"
)
_NEW_DOWNLOAD_BLOCK = (
    'downloadMedia: async (mediaMsg) => {\n'
    '          let lastErr;\n'
    '          for (let attempt = 0; attempt < 3; attempt++) {\n'
    '            try {\n'
    "              return await downloadMediaMessage(mediaMsg, 'buffer', {}, { logger, reuploadRequest: sock.updateMediaMessage });\n"
    '            } catch (err) {\n'
    '              lastErr = err;\n'
    '              if (attempt < 2) await new Promise((r) => setTimeout(r, attempt === 0 ? 400 : 1000));\n'
    '            }\n'
    '          }\n'
    '          throw lastErr;\n'
    '        },'
)

_IMPORT_RE = re.compile(r'(import\s*\{[^}]*\bfetchLatestBaileysVersion\b)([^}]*\}\s*from\s*[\'"]@whiskeysockets/baileys[\'"])')

_OLD_SEND_BLOCK = (
    "app.post('/send', async (req, res) => {\n"
    "  if (!sock || connectionState !== 'connected') {\n"
    "    return res.status(503).json({ error: 'Not connected to WhatsApp' });\n"
    "  }\n"
    "\n"
    "  const { chatId, message, replyTo, mentions } = req.body;\n"
    "  if (!chatId || !message) {\n"
    "    return res.status(400).json({ error: 'chatId and message are required' });\n"
    "  }\n"
    "\n"
    "  try {\n"
    "    const chunks = splitLongMessage(formatOutgoingMessage(message));\n"
    "    const messageIds = [];\n"
    "    for (let i = 0; i < chunks.length; i += 1) {\n"
    "      const { content: payload, options } = buildTextSendPayload(chunks[i], {\n"
    "        chatId,\n"
    "        replyTo: i === 0 ? replyTo : undefined,\n"
    "        mentions: i === 0 ? mentions : undefined,\n"
    "        messageStore,\n"
    "      });"
)

_NEW_SEND_BLOCK = (
    "const groupParticipantsCache = new Map();\n"
    "\n"
    "function normalizeMentionJid(value) {\n"
    "  return String(value || '').trim().replace(/:\\d+(?=@)/, '');\n"
    "}\n"
    "\n"
    "async function getGroupParticipantMap(chatId) {\n"
    "  const cached = groupParticipantsCache.get(chatId);\n"
    "  if (cached && Date.now() - cached.at < 60000) {\n"
    "    return cached.byDigits;\n"
    "  }\n"
    "  const byDigits = new Map();\n"
    "  try {\n"
    "    const metadata = await sock.groupMetadata(chatId);\n"
    "    for (const p of metadata?.participants || []) {\n"
    "      const targetId = normalizeMentionJid(p?.id);\n"
    "      if (!targetId) continue;\n"
    "      for (const cand of [p?.id, p?.lid, p?.phoneNumber, p?.jid]) {\n"
    "        const bare = normalizeMentionJid(cand).split('@')[0].replace(/\\D/g, '');\n"
    "        if (bare) byDigits.set(bare, targetId);\n"
    "      }\n"
    "    }\n"
    "    groupParticipantsCache.delete(chatId);\n"
    "    groupParticipantsCache.set(chatId, { at: Date.now(), byDigits });\n"
    "    while (groupParticipantsCache.size > 200) {\n"
    "      groupParticipantsCache.delete(groupParticipantsCache.keys().next().value);\n"
    "    }\n"
    "  } catch {\n"
    "    // Best-effort alignment; fall back to caller-supplied mentions.\n"
    "  }\n"
    "  return byDigits;\n"
    "}\n"
    "\n"
    "async function alignGroupMentions(chatId, text, mentions) {\n"
    "  const rawMentions = Array.isArray(mentions) ? mentions : [];\n"
    "  if (!String(chatId || '').endsWith('@g.us')) {\n"
    "    return { text, mentions: rawMentions };\n"
    "  }\n"
    "  const hasNumericMention = /@\\d{8,20}(?=$|[\\s,.;:!?()\\[\\]{}\"'~*_])/.test(String(text || ''));\n"
    "  if (!hasNumericMention && rawMentions.length === 0) {\n"
    "    return { text, mentions: rawMentions };\n"
    "  }\n"
    "  const byDigits = await getGroupParticipantMap(chatId);\n"
    "  if (byDigits.size === 0) {\n"
    "    return { text, mentions: rawMentions };\n"
    "  }\n"
    "  const resolvedSet = new Set();\n"
    "  const outText = String(text || '').replace(\n"
    "    /(?<![A-Za-z0-9._%+/-])@(\\d{8,20})(?=$|[\\s,.;:!?()\\[\\]{}\"'~*_])/g,\n"
    "    (match, digits) => {\n"
    "      const lookup = digits.startsWith('0') ? '62' + digits.slice(1) : digits;\n"
    "      const targetId = byDigits.get(digits) || byDigits.get(lookup);\n"
    "      if (!targetId) return match;\n"
    "      resolvedSet.add(targetId);\n"
    "      return '@' + targetId.split('@')[0];\n"
    "    },\n"
    "  );\n"
    "  for (const item of rawMentions) {\n"
    "    const norm = normalizeMentionJid(item);\n"
    "    if (!norm) continue;\n"
    "    const bare = norm.split('@')[0].replace(/\\D/g, '');\n"
    "    const lookup = bare.startsWith('0') ? '62' + bare.slice(1) : bare;\n"
    "    resolvedSet.add((bare && (byDigits.get(bare) || byDigits.get(lookup))) || norm);\n"
    "  }\n"
    "  return { text: outText, mentions: Array.from(resolvedSet) };\n"
    "}\n"
    "\n"
    "app.post('/send', async (req, res) => {\n"
    "  if (!sock || connectionState !== 'connected') {\n"
    "    return res.status(503).json({ error: 'Not connected to WhatsApp' });\n"
    "  }\n"
    "\n"
    "  const { chatId, message, replyTo, mentions } = req.body;\n"
    "  if (!chatId || !message) {\n"
    "    return res.status(400).json({ error: 'chatId and message are required' });\n"
    "  }\n"
    "\n"
    "  try {\n"
    "    const chunks = splitLongMessage(formatOutgoingMessage(message));\n"
    "    const messageIds = [];\n"
    "    for (let i = 0; i < chunks.length; i += 1) {\n"
    "      const aligned = await alignGroupMentions(chatId, chunks[i], i === 0 ? mentions : []);\n"
    "      const { content: payload, options } = buildTextSendPayload(aligned.text, {\n"
    "        chatId,\n"
    "        replyTo: i === 0 ? replyTo : undefined,\n"
    "        mentions: aligned.mentions.length > 0 ? aligned.mentions : undefined,\n"
    "        messageStore,\n"
    "      });"
)


def patch_bridge_source(text):
    """Return patched bridge.js text; idempotent when already patched."""
    updated = text
    if 'fetchLatestWaWebVersion' not in updated:
        updated = _IMPORT_RE.sub(r'\1, fetchLatestWaWebVersion\2', updated, count=1)
    if _OLD_VERSION_LINE in updated:
        updated = updated.replace(_OLD_VERSION_LINE, _NEW_VERSION_BLOCK, 1)
    if _OLD_DOWNLOAD_LINE in updated:
        updated = updated.replace(_OLD_DOWNLOAD_LINE, _NEW_DOWNLOAD_BLOCK, 1)
    if 'alignGroupMentions' not in updated and _OLD_SEND_BLOCK in updated:
        updated = updated.replace(_OLD_SEND_BLOCK, _NEW_SEND_BLOCK, 1)
    return updated


def apply(source, backups):
    """Back up bridge.js bytes and apply WA version + media retry resilience."""
    bridge = Path(source) / 'scripts/whatsapp-bridge/bridge.js'
    if not bridge.is_file():
        return False
    original_bytes = bridge.read_bytes()
    original_text = original_bytes.decode('utf-8')
    patched_text = patch_bridge_source(original_text)
    if patched_text == original_text:
        return False
    backups.append((bridge, original_bytes))
    bridge.write_bytes(patched_text.encode('utf-8'))
    return True
