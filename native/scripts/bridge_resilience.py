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

_OLD_FS_IMPORT = "import { mkdirSync, readFileSync, existsSync, readdirSync, unlinkSync } from 'fs';"
_NEW_FS_IMPORT = (
    "import { mkdirSync, readFileSync, existsSync, readdirSync, unlinkSync } from 'fs';\n"
    "import { writeFileSync as _johnWriteFileSync, renameSync as _johnRenameSync } from 'fs';"
)

_OLD_SESSION_DIR_LINE = "const SESSION_DIR = getArg('session', path.join(process.env.HOME || '~', '.hermes', 'whatsapp', 'session'));"
_NEW_SESSION_DIR_BLOCK = (
    "const SESSION_DIR = getArg('session', path.join(process.env.HOME || '~', '.hermes', 'whatsapp', 'session'));\n"
    "const CONTACT_CACHE_FILE = path.join(SESSION_DIR, 'john-contacts-cache.json');\n"
    "const contactNamesCache = new Map();\n"
    "let _contactCacheLoaded = false;\n"
    "let _contactFlushTimer = null;\n"
    "\n"
    "function loadContactNamesCache() {\n"
    "  if (_contactCacheLoaded) return;\n"
    "  _contactCacheLoaded = true;\n"
    "  try {\n"
    "    if (!existsSync(CONTACT_CACHE_FILE)) return;\n"
    "    const parsed = JSON.parse(readFileSync(CONTACT_CACHE_FILE, 'utf-8'));\n"
    "    if (parsed && typeof parsed === 'object') {\n"
    "      for (const [k, v] of Object.entries(parsed)) {\n"
    "        if (/^\\d{5,20}$/.test(k) && typeof v === 'string' && v.trim()) {\n"
    "          contactNamesCache.set(k, { name: v.trim().slice(0, 80), saved: false });\n"
    "        }\n"
    "      }\n"
    "    }\n"
    "  } catch {\n"
    "    // Best-effort cache hydration.\n"
    "  }\n"
    "}\n"
    "\n"
    "function flushContactNamesCache() {\n"
    "  _contactFlushTimer = null;\n"
    "  try {\n"
    "    mkdirSync(SESSION_DIR, { recursive: true });\n"
    "    const out = {};\n"
    "    for (const [k, entry] of contactNamesCache.entries()) {\n"
    "      if (entry?.name) out[k] = entry.name;\n"
    "    }\n"
    "    const tmp = CONTACT_CACHE_FILE + '.tmp';\n"
    "    _johnWriteFileSync(tmp, JSON.stringify(out), { encoding: 'utf-8', mode: 0o600 });\n"
    "    _johnRenameSync(tmp, CONTACT_CACHE_FILE);\n"
    "  } catch {\n"
    "    // Best-effort persistence.\n"
    "  }\n"
    "}\n"
    "\n"
    "function cleanContactDisplayName(value) {\n"
    "  const text = String(value || '').replace(/[\\r\\n\\t\\[\\]@]+/g, ' ').replace(/\\s+/g, ' ').trim().slice(0, 80);\n"
    "  if (text.length < 2 || !/\\p{L}/u.test(text)) return '';\n"
    "  return text;\n"
    "}\n"
    "\n"
    "function recordContactNames(entries) {\n"
    "  if (!Array.isArray(entries) || entries.length === 0) return;\n"
    "  loadContactNamesCache();\n"
    "  let changed = false;\n"
    "  for (const item of entries) {\n"
    "    if (!item || typeof item !== 'object') continue;\n"
    "    const savedName = cleanContactDisplayName(item.name);\n"
    "    const fallbackName = cleanContactDisplayName(item.verifiedName || item.notify || item.pushName);\n"
    "    const displayName = savedName || fallbackName;\n"
    "    if (!displayName) continue;\n"
    "    const isSaved = Boolean(savedName);\n"
    "    for (const cand of [item.id, item.lid, item.phoneNumber, item.jid]) {\n"
    "      const bare = String(cand || '').trim().replace(/:\\d+(?=@)/, '').split('@')[0].replace(/\\D/g, '');\n"
    "      if (!/^\\d{5,20}$/.test(bare)) continue;\n"
    "      const prev = contactNamesCache.get(bare);\n"
    "      if (prev && prev.saved && !isSaved) continue;\n"
    "      if (prev && prev.name === displayName && prev.saved === isSaved) continue;\n"
    "      contactNamesCache.delete(bare);\n"
    "      contactNamesCache.set(bare, { name: displayName, saved: isSaved });\n"
    "      while (contactNamesCache.size > 2000) {\n"
    "        contactNamesCache.delete(contactNamesCache.keys().next().value);\n"
    "      }\n"
    "      changed = true;\n"
    "    }\n"
    "  }\n"
    "  if (changed && !_contactFlushTimer) {\n"
    "    _contactFlushTimer = setTimeout(flushContactNamesCache, 300);\n"
    "    if (typeof _contactFlushTimer.unref === 'function') _contactFlushTimer.unref();\n"
    "  }\n"
    "}"
)

_OLD_UPSERT_BLOCK = (
    "  sock.ev.on('messages.upsert', async ({ messages, type }) => {\n"
    "    // In self-chat mode, your own messages commonly arrive as 'append' rather\n"
    "    // than 'notify'. Accept both and filter agent echo-backs below.\n"
    "    if (type !== 'notify' && type !== 'append') return;"
)

_OLD_PUSHNAME_LOOP = (
    "    for (const m of messages) {\n"
    "      if (m?.pushName) {\n"
    "        recordContactNames([{ id: m.key?.participant || m.key?.remoteJid, phoneNumber: m.key?.participantPn, notify: m.pushName }]);\n"
    "      }\n"
    "    }"
)

_NEW_PUSHNAME_LOOP = (
    "    for (const m of messages) {\n"
    "      if (m?.pushName && !m?.key?.fromMe) {\n"
    "        const contactId = m.key?.participant || m.key?.remoteJid;\n"
    "        if (contactId && !String(contactId).endsWith('@g.us') && !String(contactId).endsWith('@broadcast')) {\n"
    "          recordContactNames([{ id: contactId, phoneNumber: m.key?.participantPn, notify: m.pushName }]);\n"
    "        }\n"
    "      }\n"
    "    }"
)

_NEW_UPSERT_BLOCK = (
    "  // johnContactsListeners\n"
    "  sock.ev.on('messaging-history.set', ({ contacts }) => recordContactNames(contacts));\n"
    "  sock.ev.on('contacts.upsert', (contacts) => recordContactNames(contacts));\n"
    "  sock.ev.on('contacts.update', (updates) => recordContactNames(updates));\n"
    "\n"
    "  sock.ev.on('messages.upsert', async ({ messages, type }) => {\n"
    "    // In self-chat mode, your own messages commonly arrive as 'append' rather\n"
    "    // than 'notify'. Accept both and filter agent echo-backs below.\n"
    "    if (type !== 'notify' && type !== 'append') return;\n"
    + _NEW_PUSHNAME_LOOP
)

_STATUS_ACK_ANCHOR = "  // johnContactsListeners\n"
_STATUS_ACK_BLOCK = (
    "  // johnStatusAckResilience\n"
    "  if (sock?.ws && typeof sock.ws.on === 'function') {\n"
    "    const _johnWs = sock.ws;\n"
    "    let _johnOfflineClosed = false;\n"
    "    let _johnOfflineDone = false;\n"
    "    let _johnOfflinePreviewSeen = false;\n"
    "    let _johnOfflineStanzas = 0;\n"
    "    let _johnOfflineTimer = null;\n"
    "    let _johnStatusHandler = null;\n"
    "    const _johnDetach = (evt, fn) => {\n"
    "      if (!fn) return;\n"
    "      if (typeof _johnWs.off === 'function') _johnWs.off(evt, fn);\n"
    "      else if (typeof _johnWs.removeListener === 'function') _johnWs.removeListener(evt, fn);\n"
    "    };\n"
    "    if (typeof sock.sendMessageAck === 'function') {\n"
    "      const existing = typeof _johnWs.listenerCount === 'function' ? _johnWs.listenerCount('CB:status') : 0;\n"
    "      if (existing === 0) {\n"
    "        _johnStatusHandler = async (node) => {\n"
    "          try {\n"
    "            await sock.sendMessageAck(node);\n"
    "          } catch (err) {\n"
    "            console.warn('[bridge] failed to ack status stanza:', err?.message || err);\n"
    "          }\n"
    "        };\n"
    "        _johnWs.on('CB:status', _johnStatusHandler);\n"
    "      }\n"
    "    }\n"
    "    const _johnRequestOfflineBatch = async () => {\n"
    "      if (_johnOfflineClosed || _johnOfflineDone || typeof sock.sendNode !== 'function') return;\n"
    "      if ('isOpen' in _johnWs && !_johnWs.isOpen) return;\n"
    "      _johnOfflineStanzas = 0;\n"
    "      try {\n"
    "        await sock.sendNode({\n"
    "          tag: 'ib',\n"
    "          attrs: {},\n"
    "          content: [{ tag: 'offline_batch', attrs: { count: '100' } }],\n"
    "        });\n"
    "      } catch (err) {\n"
    "        console.warn('[bridge] failed to request offline batch:', err?.message || err);\n"
    "      }\n"
    "    };\n"
    "    const _johnOnOfflinePreview = () => {\n"
    "      if (_johnOfflineClosed || _johnOfflineDone) return;\n"
    "      _johnOfflinePreviewSeen = true;\n"
    "      _johnOfflineStanzas = 0;\n"
    "      if (_johnOfflineTimer) { clearInterval(_johnOfflineTimer); _johnOfflineTimer = null; }\n"
    "      _johnOfflineTimer = setInterval(() => { void _johnRequestOfflineBatch(); }, 10000);\n"
    "      _johnOfflineTimer.unref?.();\n"
    "    };\n"
    "    const _johnOnFrame = (frame) => {\n"
    "      if (_johnOfflineClosed || _johnOfflineDone || !_johnOfflinePreviewSeen) return;\n"
    "      if (!frame || frame instanceof Uint8Array || frame.attrs?.offline === undefined) return;\n"
    "      _johnOfflineStanzas += 1;\n"
    "      if (_johnOfflineStanzas >= 100) void _johnRequestOfflineBatch();\n"
    "    };\n"
    "    const _johnOnOfflineDone = () => {\n"
    "      _johnOfflineDone = true;\n"
    "      if (_johnOfflineTimer) { clearInterval(_johnOfflineTimer); _johnOfflineTimer = null; }\n"
    "    };\n"
    "    const _johnCleanupWs = () => {\n"
    "      if (_johnOfflineClosed) return;\n"
    "      _johnOfflineClosed = true;\n"
    "      if (_johnOfflineTimer) { clearInterval(_johnOfflineTimer); _johnOfflineTimer = null; }\n"
    "      _johnDetach('CB:status', _johnStatusHandler);\n"
    "      _johnDetach('CB:ib,,offline_preview', _johnOnOfflinePreview);\n"
    "      _johnDetach('frame', _johnOnFrame);\n"
    "      _johnDetach('CB:ib,,offline', _johnOnOfflineDone);\n"
    "      _johnDetach('close', _johnCleanupWs);\n"
    "    };\n"
    "    _johnWs.on('CB:ib,,offline_preview', _johnOnOfflinePreview);\n"
    "    _johnWs.on('frame', _johnOnFrame);\n"
    "    _johnWs.on('CB:ib,,offline', _johnOnOfflineDone);\n"
    "    _johnWs.on('close', _johnCleanupWs);\n"
    "    if (typeof sock.registerSocketEndHandler === 'function') sock.registerSocketEndHandler(_johnCleanupWs);\n"
    "  }\n"
    "\n"
    "  // johnContactsListeners\n"
)

_OLD_6287236_PAYLOAD_BLOCK = (
    "      const { content: payload, options } = buildTextSendPayload(aligned.text, {\n"
    "        chatId,\n"
    "        replyTo: i === 0 ? replyTo : undefined,\n"
    "        mentions: aligned.mentions.length > 0 ? aligned.mentions : undefined,\n"
    "        messageStore,\n"
    "      });"
)

_NEW_PAYLOAD_BLOCK = (
    "      const { content: payload, options } = buildTextSendPayload(aligned.text, {\n"
    "        chatId,\n"
    "        replyTo: i === 0 ? replyTo : undefined,\n"
    "        mentions: aligned.mentions.length > 0 ? aligned.mentions : undefined,\n"
    "        messageStore,\n"
    "      });\n"
    "      if (aligned.mentions.length > 0) {\n"
    "        // Baileys 7.0.0-rc13 drops `mentions` when extendedTextMessage lacks contextInfo.\n"
    "        payload.mentions = aligned.mentions;\n"
    "        payload.contextInfo = { ...(payload.contextInfo || {}), mentionedJid: aligned.mentions };\n"
    "      }"
)

_OLD_SEND_MEDIA_LINE = "    msgPayload = addMentions(msgPayload, mentions);"
_NEW_SEND_MEDIA_BLOCK = (
    "    const alignedMedia = await alignGroupMentions(chatId, caption || '', mentions);\n"
    "    if (alignedMedia.text !== (caption || '') && typeof msgPayload.caption === 'string') {\n"
    "      msgPayload.caption = alignedMedia.text;\n"
    "    }\n"
    "    msgPayload = addMentions(msgPayload, alignedMedia.mentions);\n"
    "    if (alignedMedia.mentions.length > 0) {\n"
    "      msgPayload.contextInfo = { ...(msgPayload.contextInfo || {}), mentionedJid: alignedMedia.mentions };\n"
    "    }"
)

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

_OLD_SEND_BLOCK_MENTION_ALL = (
    "app.post('/send', async (req, res) => {\n"
    "  if (!sock || connectionState !== 'connected') {\n"
    "    return res.status(503).json({ error: 'Not connected to WhatsApp' });\n"
    "  }\n"
    "\n"
    "  const { chatId, message, replyTo, mentions, mentionAll } = req.body;\n"
    "  if (!chatId || !message) {\n"
    "    return res.status(400).json({ error: 'chatId and message are required' });\n"
    "  }\n"
    "\n"
    "  try {\n"
    "    const isMentionAll = Boolean(mentionAll || /@all\\b|@semua\\b/i.test(message));\n"
    "    const chunks = splitLongMessage(formatOutgoingMessage(message));\n"
    "    const messageIds = [];\n"
    "    for (let i = 0; i < chunks.length; i += 1) {\n"
    "      const { content: payload, options } = buildTextSendPayload(chunks[i], {\n"
    "        chatId,\n"
    "        replyTo: i === 0 ? replyTo : undefined,\n"
    "        mentions: i === 0 ? mentions : undefined,\n"
    "        mentionAll: i === 0 ? isMentionAll : undefined,\n"
    "        messageStore,\n"
    "      });"
)

_OLD_NO_REPLY_ANCHOR = (
    "app.post('/send', async (req, res) => {\n"
    "  if (!sock || connectionState !== 'connected') {\n"
    "    return res.status(503).json({ error: 'Not connected to WhatsApp' });\n"
    "  }\n"
    "\n"
    "  const { chatId, message, replyTo, mentions } = req.body;\n"
    "  if (!chatId || !message) {\n"
    "    return res.status(400).json({ error: 'chatId and message are required' });\n"
    "  }"
)

_OLD_NO_REPLY_ANCHOR_MENTION_ALL = (
    "app.post('/send', async (req, res) => {\n"
    "  if (!sock || connectionState !== 'connected') {\n"
    "    return res.status(503).json({ error: 'Not connected to WhatsApp' });\n"
    "  }\n"
    "\n"
    "  const { chatId, message, replyTo, mentions, mentionAll } = req.body;\n"
    "  if (!chatId || !message) {\n"
    "    return res.status(400).json({ error: 'chatId and message are required' });\n"
    "  }"
)

_NO_REPLY_GUARD_JS = (
    "\n  if (/^\\[?no_reply\\]?$/i.test(String(message).trim()) || /^[*_`~\"'\\s]*\\[?(?:no[_ ]?reply|silent)\\]?[*_`~\"'\\s.]*$/i.test(String(message).trim())) {\n"
    "    return res.json({ success: true, messageId: 'suppressed', suppressed: true });\n"
    "  }"
)

_NEW_NO_REPLY_ANCHOR = _OLD_NO_REPLY_ANCHOR + _NO_REPLY_GUARD_JS
_NEW_NO_REPLY_ANCHOR_MENTION_ALL = _OLD_NO_REPLY_ANCHOR_MENTION_ALL + _NO_REPLY_GUARD_JS

_ALIGN_MENTIONS_HELPERS = (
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
    "    if (typeof recordContactNames === 'function') recordContactNames(metadata?.participants);\n"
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
)

_NEW_SEND_BLOCK = (
    _ALIGN_MENTIONS_HELPERS
    + _NEW_NO_REPLY_ANCHOR
    + "\n\n"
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
    "      });\n"
    "      if (aligned.mentions.length > 0) {\n"
    "        // Baileys 7.0.0-rc13 drops `mentions` when extendedTextMessage lacks contextInfo.\n"
    "        payload.mentions = aligned.mentions;\n"
    "        payload.contextInfo = { ...(payload.contextInfo || {}), mentionedJid: aligned.mentions };\n"
    "      }"
)

_NEW_SEND_BLOCK_MENTION_ALL = (
    _ALIGN_MENTIONS_HELPERS
    + _NEW_NO_REPLY_ANCHOR_MENTION_ALL
    + "\n\n"
    "  try {\n"
    "    const isMentionAll = Boolean(mentionAll || /@all\\b|@semua\\b/i.test(message));\n"
    "    const chunks = splitLongMessage(formatOutgoingMessage(message));\n"
    "    const messageIds = [];\n"
    "    for (let i = 0; i < chunks.length; i += 1) {\n"
    "      const aligned = await alignGroupMentions(chatId, chunks[i], i === 0 ? mentions : []);\n"
    "      const { content: payload, options } = buildTextSendPayload(aligned.text, {\n"
    "        chatId,\n"
    "        replyTo: i === 0 ? replyTo : undefined,\n"
    "        mentions: aligned.mentions.length > 0 ? aligned.mentions : undefined,\n"
    "        mentionAll: i === 0 ? isMentionAll : undefined,\n"
    "        messageStore,\n"
    "      });\n"
    "      if (aligned.mentions.length > 0) {\n"
    "        // Baileys 7.0.0-rc13 drops `mentions` when extendedTextMessage lacks contextInfo.\n"
    "        payload.mentions = aligned.mentions;\n"
    "        payload.contextInfo = { ...(payload.contextInfo || {}), mentionedJid: aligned.mentions };\n"
    "      }"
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
    if '_johnWriteFileSync' not in updated and _OLD_FS_IMPORT in updated:
        updated = updated.replace(_OLD_FS_IMPORT, _NEW_FS_IMPORT, 1)
    if 'john-contacts-cache.json' not in updated and _OLD_SESSION_DIR_LINE in updated:
        updated = updated.replace(_OLD_SESSION_DIR_LINE, _NEW_SESSION_DIR_BLOCK, 1)
    if 'johnContactsListeners' not in updated and _OLD_UPSERT_BLOCK in updated:
        updated = updated.replace(_OLD_UPSERT_BLOCK, _NEW_UPSERT_BLOCK, 1)
    elif _OLD_PUSHNAME_LOOP in updated:
        updated = updated.replace(_OLD_PUSHNAME_LOOP, _NEW_PUSHNAME_LOOP, 1)
    if 'johnStatusAckResilience' not in updated and _STATUS_ACK_ANCHOR in updated:
        updated = updated.replace(_STATUS_ACK_ANCHOR, _STATUS_ACK_BLOCK, 1)
    if 'async function alignGroupMentions' not in updated:
        if _OLD_SEND_BLOCK in updated:
            updated = updated.replace(_OLD_SEND_BLOCK, _NEW_SEND_BLOCK, 1)
        elif _OLD_SEND_BLOCK_MENTION_ALL in updated:
            updated = updated.replace(_OLD_SEND_BLOCK_MENTION_ALL, _NEW_SEND_BLOCK_MENTION_ALL, 1)
    elif 'mentionedJid: aligned.mentions' not in updated and _OLD_6287236_PAYLOAD_BLOCK in updated:
        updated = updated.replace(_OLD_6287236_PAYLOAD_BLOCK, _NEW_PAYLOAD_BLOCK, 1)
    if "messageId: 'suppressed'" not in updated:
        if _OLD_NO_REPLY_ANCHOR in updated:
            updated = updated.replace(_OLD_NO_REPLY_ANCHOR, _NEW_NO_REPLY_ANCHOR, 1)
        elif _OLD_NO_REPLY_ANCHOR_MENTION_ALL in updated:
            updated = updated.replace(_OLD_NO_REPLY_ANCHOR_MENTION_ALL, _NEW_NO_REPLY_ANCHOR_MENTION_ALL, 1)
    if 'alignedMedia' not in updated and 'async function alignGroupMentions' in updated and _OLD_SEND_MEDIA_LINE in updated:
        updated = updated.replace(_OLD_SEND_MEDIA_LINE, _NEW_SEND_MEDIA_BLOCK, 1)
    return updated


_EXTRA_MIME_ENTRIES = (
    ('xls', 'application/vnd.ms-excel'),
    ('ppt', 'application/vnd.ms-powerpoint'),
    ('pptx', 'application/vnd.openxmlformats-officedocument.presentationml.presentation'),
    ('csv', 'text/csv'),
    ('txt', 'text/plain'),
    ('zip', 'application/zip'),
    ('md', 'text/markdown'),
    ('markdown', 'text/markdown'),
    ('json', 'application/json'),
    ('yaml', 'application/yaml'),
    ('yml', 'application/yaml'),
    ('toml', 'application/toml'),
    ('xml', 'application/xml'),
    ('html', 'text/html'),
    ('css', 'text/css'),
    ('js', 'text/javascript'),
    ('ts', 'text/typescript'),
    ('py', 'text/x-python'),
    ('sh', 'application/x-sh'),
    ('sql', 'application/sql'),
    ('log', 'text/plain'),
    ('rtf', 'application/rtf'),
    ('odt', 'application/vnd.oasis.opendocument.text'),
    ('ods', 'application/vnd.oasis.opendocument.spreadsheet'),
    ('odp', 'application/vnd.oasis.opendocument.presentation'),
    ('rar', 'application/vnd.rar'),
    ('tar', 'application/x-tar'),
    ('gz', 'application/gzip'),
    ('svg', 'image/svg+xml'),
)

# These keys need quotes even in a dotless JavaScript object.
_QUOTED_MIME_ENTRIES = (('7z', 'application/x-7z-compressed'),)

_MIME_MAP_RE = re.compile(r'(const\s+MIME_MAP\s*=\s*\{)(.*?)(\n[ \t]*\};)', re.S)


def _patch_mime_map(text):
    """Ensure Office/common document extensions exist in bridge_helpers.js MIME_MAP."""
    match = _MIME_MAP_RE.search(text)
    if not match:
        return text
    header, body, footer = match.groups()
    dotted = bool(re.search(r"""['"]\.[a-z0-9]+['"]\s*:""", body))
    indent_match = re.search(r'\n([ \t]+)(?:[\'"]?\.?[a-z0-9]+[\'"]?\s*:)', body)
    indent = indent_match.group(1) if indent_match else '  '
    missing = []
    for ext, mime in _EXTRA_MIME_ENTRIES + _QUOTED_MIME_ENTRIES:
        key_re = re.compile(r"""(?:^|[\s,{])['"]?\.?""" + re.escape(ext) + r"""['"]?\s*:""", re.M)
        if not key_re.search(body):
            key = f'.{ext}' if dotted else ext
            if not key.isidentifier():
                key = f"'{key}'"
            missing.append(f"{indent}{key}: '{mime}',")
    if not missing:
        return text
    stripped = body.rstrip()
    if stripped and not stripped.endswith((',', '{')):
        stripped += ','
    new_body = stripped + '\n' + '\n'.join(missing)
    return text[:match.start()] + header + new_body + footer + text[match.end():]


def patch_bridge_helpers(text):
    """Preserve Baileys forwarding metadata and Office MIME_MAP entries idempotently."""
    anchor = '    hasQuotedMessage,\n    botIds,'
    updated = text.replace(anchor, '    hasQuotedMessage,\n'
                           '    isForwarded: Boolean(contextInfo?.isForwarded || contextInfo?.forwardingScore),\n'
                           '    botIds,', 1)
    # The display string only includes the first TEL and can also be typed.
    if 'quotedContactPhone:' not in updated:
        updated = updated.replace('    quotedText,\n', r"""    quotedText,
    quotedContactPhone: (() => {
      const quote = unwrapMessageEnvelopes(contextInfo?.quotedMessage);
      if (quote?.contactsArrayMessage) return '';
      if (!quote?.contactMessage) return null;
      const card = quote.contactMessage;
      const lines = (card.vcard || '').split(/\r\n?|\n/);
      const phones = lines.filter(line => /^\s*(?:[\w-]+\.)?TEL\b/i.test(line));
      if (phones.length !== 1 || quotedText !== formatContactText(card)) return '';
      return phones[0].match(/^(?:[\w-]+\.)?TEL(?:;[^:]*)?:(.+)$/i)?.[1] || '';
    })(),
""", 1)
    return _patch_mime_map(updated)


def apply(source, backups):
    """Include both bridge files in the deployer's byte-for-byte rollback."""
    directory = Path(source) / 'scripts/whatsapp-bridge'
    changed = False
    for name, patch in [('bridge.js', patch_bridge_source), ('bridge_helpers.js', patch_bridge_helpers)]:
        path = directory / name
        if not path.is_file():
            continue
        original = path.read_bytes()
        patched = patch(original.decode('utf-8')).encode('utf-8')
        if patched != original:
            backups.append((path, original))
            path.write_bytes(patched)
            changed = True
    return changed
