import { timingSafeEqual, randomBytes } from 'node:crypto';
import {
  chmodSync,
  existsSync,
  lstatSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  realpathSync,
  renameSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs';
import http from 'node:http';
import { createRequire } from 'node:module';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { pathToFileURL } from 'node:url';

const WHITELIST_REFRESH_MS = 10_000;
const MAX_BODY_CHARS = 4000;
const MAX_QUOTED_CHARS = 1000;
const MAX_NAME_CHARS = 120;
const RECENT_TEXT_WINDOW_SEC = 120;
export const MAX_MEDIA_BYTES = 5 * 1024 * 1024;
export const MAX_MEDIA_CACHE_BYTES = 150 * 1024 * 1024;
export const MAX_MEDIA_CACHE_AGE_MS = 7 * 24 * 60 * 60 * 1000;
export const MEDIA_RELEVANCE_RE = /\b(?:jadwal|tugas|pengumuman|deadline|surat|rapat|acara|ujian|kuis|kuliah|seminar|lomba|beasiswa|kumpul|materi|agenda|revisi|kelas|praktikum|edaran|link|meet|zoom|absen|presensi|daftar|form|qr|ruang|dosen|asprak|pindah|batal|cancel|urgent|penting)\b/i;

export function isRelevantMediaCandidate({
  mediaKind = '',
  mediaHint = '',
  body = '',
  recentSenderText = '',
} = {}) {
  const kind = String(mediaKind || '').trim().toLowerCase();
  const hint = String(mediaHint || '').trim();
  const isImage = kind === 'image';
  const isPdf = kind === 'document' && (/application\/pdf/i.test(hint) || /\.pdf\b/i.test(hint));
  if (!isImage && !isPdf) return false;
  const combined = `${body || ''} ${hint} ${recentSenderText || ''}`.replace(/_/g, ' ');
  return MEDIA_RELEVANCE_RE.test(combined);
}

export function normalizeJid(raw) {
  const trimmed = String(raw || '').trim();
  if (!trimmed) return '';
  const withoutDevice = trimmed.replace(/:\d+(?=@)/, '');
  if (withoutDevice.endsWith('@c.us')) {
    return `${withoutDevice.slice(0, -5)}@s.whatsapp.net`;
  }
  if (/^\d{5,20}$/.test(withoutDevice)) {
    return `${withoutDevice}@s.whatsapp.net`;
  }
  if (/^\d+(?:-\d+)?@g\.us$/.test(withoutDevice)) {
    return withoutDevice;
  }
  if (/^\d{5,20}@(?:s\.whatsapp\.net|lid)$/.test(withoutDevice)) {
    return withoutDevice;
  }
  return withoutDevice;
}

export function chatTypeForJid(jid) {
  return String(jid || '').endsWith('@g.us') ? 'group' : 'dm';
}

function cleanText(value, limit = MAX_BODY_CHARS) {
  return String(value ?? '')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, limit);
}

function resolveEpochSeconds(rawTimestamp) {
  let stamp = rawTimestamp;
  if (
    stamp &&
    typeof stamp === 'object' &&
    typeof stamp.low === 'number' &&
    typeof stamp.high === 'number'
  ) {
    stamp = (stamp.high >>> 0) * 4294967296 + (stamp.low >>> 0);
  } else if (typeof stamp === 'string' && /^\d+$/.test(stamp)) {
    stamp = Number(stamp);
  }
  if (typeof stamp === 'number' && Number.isFinite(stamp) && stamp > 0) {
    return stamp > 1e12 ? stamp / 1000 : stamp;
  }
  return Date.now() / 1000;
}

function unwrapMessageContent(rawContent) {
  let current = rawContent;
  for (let i = 0; i < 6; i += 1) {
    if (!current || typeof current !== 'object') break;
    if (current.ephemeralMessage?.message) {
      current = current.ephemeralMessage.message;
      continue;
    }
    if (current.viewOnceMessage?.message) {
      current = current.viewOnceMessage.message;
      continue;
    }
    if (current.viewOnceMessageV2?.message) {
      current = current.viewOnceMessageV2.message;
      continue;
    }
    if (current.viewOnceMessageV2Extension?.message) {
      current = current.viewOnceMessageV2Extension.message;
      continue;
    }
    if (current.documentWithCaptionMessage?.message) {
      current = current.documentWithCaptionMessage.message;
      continue;
    }
    break;
  }
  return current || null;
}

function resolveOptionalSize(rawSize) {
  if (rawSize == null) return 0;
  let val = rawSize;
  if (val && typeof val === 'object' && typeof val.low === 'number' && typeof val.high === 'number') {
    val = (val.high >>> 0) * 4294967296 + (val.low >>> 0);
  } else if (typeof val === 'string' && /^\d+$/.test(val)) {
    val = Number(val);
  }
  return typeof val === 'number' && Number.isFinite(val) && val > 0 ? val : 0;
}

function extractBodyAndMedia(content) {
  if (!content || typeof content !== 'object') {
    return { body: '', mediaKind: '', mediaHint: '', mimeType: '', fileName: '', fileLength: 0 };
  }
  if (typeof content.conversation === 'string') {
    return {
      body: cleanText(content.conversation),
      mediaKind: '',
      mediaHint: '',
      mimeType: '',
      fileName: '',
      fileLength: 0,
    };
  }
  if (content.extendedTextMessage) {
    return {
      body: cleanText(content.extendedTextMessage.text || ''),
      mediaKind: '',
      mediaHint: '',
      mimeType: '',
      fileName: '',
      fileLength: 0,
    };
  }
  if (content.imageMessage) {
    const mimeType = cleanText(content.imageMessage.mimetype || 'image/jpeg', 160);
    return {
      body: cleanText(content.imageMessage.caption || ''),
      mediaKind: 'image',
      mediaHint: mimeType,
      mimeType,
      fileName: '',
      fileLength: resolveOptionalSize(content.imageMessage.fileLength),
    };
  }
  if (content.documentMessage) {
    const mimeType = cleanText(content.documentMessage.mimetype || '', 80);
    const fileName = cleanText(content.documentMessage.fileName || '', 120);
    const hint = [mimeType, fileName].filter(Boolean).join(' | ');
    return {
      body: cleanText(content.documentMessage.caption || ''),
      mediaKind: 'document',
      mediaHint: cleanText(hint, 200),
      mimeType,
      fileName,
      fileLength: resolveOptionalSize(content.documentMessage.fileLength),
    };
  }
  if (content.videoMessage) {
    return {
      body: cleanText(content.videoMessage.caption || ''),
      mediaKind: 'video',
      mediaHint: cleanText(content.videoMessage.mimetype || '', 120),
      mimeType: '',
      fileName: '',
      fileLength: 0,
    };
  }
  if (content.audioMessage) {
    return {
      body: '',
      mediaKind: 'audio',
      mediaHint: cleanText(content.audioMessage.mimetype || '', 120),
      mimeType: '',
      fileName: '',
      fileLength: 0,
    };
  }
  if (content.stickerMessage) {
    return {
      body: '',
      mediaKind: 'sticker',
      mediaHint: '',
      mimeType: '',
      fileName: '',
      fileLength: 0,
    };
  }
  return { body: '', mediaKind: '', mediaHint: '', mimeType: '', fileName: '', fileLength: 0 };
}

function extractContextInfo(content) {
  if (!content || typeof content !== 'object') return null;
  return (
    content.extendedTextMessage?.contextInfo ||
    content.imageMessage?.contextInfo ||
    content.documentMessage?.contextInfo ||
    content.videoMessage?.contextInfo ||
    content.audioMessage?.contextInfo ||
    content.stickerMessage?.contextInfo ||
    null
  );
}

export function extractMessagePayload(msg) {
  const key = msg?.key || {};
  const remoteJid = normalizeJid(key.remoteJid || '');
  const senderJid = normalizeJid(key.participant || remoteJid);
  const fromMe = key.fromMe ? 1 : 0;
  const senderName = cleanText(
    msg?.pushName || (fromMe ? 'Owner' : ''),
    MAX_NAME_CHARS,
  );
  const ts = resolveEpochSeconds(msg?.messageTimestamp);

  const unwrapped = unwrapMessageContent(msg?.message);
  const { body, mediaKind, mediaHint, mimeType, fileName, fileLength } = extractBodyAndMedia(unwrapped);

  let quotedBody = '';
  const ctxInfo = extractContextInfo(unwrapped);
  if (ctxInfo?.quotedMessage) {
    const quotedUnwrapped = unwrapMessageContent(ctxInfo.quotedMessage);
    const extractedQuote = extractBodyAndMedia(quotedUnwrapped);
    quotedBody = cleanText(extractedQuote.body, MAX_QUOTED_CHARS);
  }

  return {
    chatId: remoteJid,
    messageId: cleanText(key.id || '', 200),
    senderName,
    senderJid,
    fromMe,
    ts,
    body,
    quotedBody,
    mediaKind,
    mediaHint,
    mimeType,
    fileName,
    fileLength,
  };
}

export class PersonalWaStore {
  constructor(dbPath) {
    this.dbPath = path.resolve(String(dbPath));
    mkdirSync(path.dirname(this.dbPath), { recursive: true, mode: 0o700 });
    this.db = new DatabaseSync(this.dbPath);
    this.db.exec('PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000;');
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS chat_directory (
        chat_id TEXT PRIMARY KEY,
        chat_name TEXT NOT NULL DEFAULT '',
        chat_type TEXT NOT NULL DEFAULT 'dm',
        updated_at INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS whitelist (
        chat_id TEXT PRIMARY KEY,
        chat_name TEXT NOT NULL DEFAULT '',
        role_label TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1,
        added_at INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        chat_id TEXT NOT NULL,
        message_id TEXT NOT NULL,
        sender_name TEXT NOT NULL DEFAULT '',
        sender_jid TEXT NOT NULL DEFAULT '',
        from_me INTEGER NOT NULL DEFAULT 0,
        ts REAL NOT NULL,
        body TEXT NOT NULL DEFAULT '',
        quoted_body TEXT NOT NULL DEFAULT '',
        media_kind TEXT NOT NULL DEFAULT '',
        media_hint TEXT NOT NULL DEFAULT '',
        processed_at REAL,
        UNIQUE(chat_id, message_id)
      );
      CREATE TABLE IF NOT EXISTS media_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        message_row_id INTEGER NOT NULL,
        chat_id TEXT NOT NULL,
        media_key_json TEXT NOT NULL,
        mime_type TEXT NOT NULL DEFAULT '',
        file_size INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL DEFAULT 'pending',
        created_at INTEGER NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_personal_wa_messages_unprocessed
        ON messages(processed_at, ts);
      CREATE INDEX IF NOT EXISTS idx_personal_wa_messages_chat_ts
        ON messages(chat_id, ts);
    `);
    if (process.platform !== 'win32') {
      try {
        chmodSync(this.dbPath, 0o600);
      } catch {
        // Best-effort file mode hardening.
      }
    }
  }

  upsertDirectory(chatId, chatName = '', chatType = '', nowMs = Date.now()) {
    const normId = normalizeJid(chatId);
    if (!normId || normId === 'status@broadcast' || normId.endsWith('@broadcast')) {
      return false;
    }
    const cleanName = cleanText(chatName, MAX_NAME_CHARS);
    const resolvedType = chatType === 'group' || chatType === 'dm'
      ? chatType
      : chatTypeForJid(normId);
    this.db
      .prepare(
        `INSERT INTO chat_directory (chat_id, chat_name, chat_type, updated_at)
         VALUES (?, ?, ?, ?)
         ON CONFLICT(chat_id) DO UPDATE SET
           chat_name = CASE WHEN excluded.chat_name != '' THEN excluded.chat_name ELSE chat_directory.chat_name END,
           chat_type = excluded.chat_type,
           updated_at = excluded.updated_at`,
      )
      .run(normId, cleanName, resolvedType, Math.floor(nowMs));
    return true;
  }

  listDirectory(limit = 200) {
    const safeLimit = Math.max(1, Math.min(500, Number(limit) || 200));
    return this.db
      .prepare(
        `SELECT chat_id, chat_name, chat_type, updated_at
         FROM chat_directory
         ORDER BY updated_at DESC, chat_id ASC
         LIMIT ?`,
      )
      .all(safeLimit);
  }

  getWhitelistSet() {
    const rows = this.db
      .prepare('SELECT chat_id FROM whitelist WHERE enabled = 1')
      .all();
    const out = new Set();
    for (const row of rows) {
      const norm = normalizeJid(row.chat_id);
      if (norm) out.add(norm);
    }
    return out;
  }

  addWhitelist(chatId, chatName = '', roleLabel = '', nowMs = Date.now()) {
    const normId = normalizeJid(chatId);
    if (!normId) {
      throw new Error('chat_id is required for whitelist.');
    }
    const cleanName = cleanText(chatName, MAX_NAME_CHARS);
    const cleanRole = cleanText(roleLabel, 60);
    this.db
      .prepare(
        `INSERT INTO whitelist (chat_id, chat_name, role_label, enabled, added_at)
         VALUES (?, ?, ?, 1, ?)
         ON CONFLICT(chat_id) DO UPDATE SET
           chat_name = CASE WHEN excluded.chat_name != '' THEN excluded.chat_name ELSE whitelist.chat_name END,
           role_label = CASE WHEN excluded.role_label != '' THEN excluded.role_label ELSE whitelist.role_label END,
           enabled = 1,
           added_at = excluded.added_at`,
      )
      .run(normId, cleanName, cleanRole, Math.floor(nowMs));
    return normId;
  }

  removeWhitelist(chatId) {
    const normId = normalizeJid(chatId);
    if (!normId) return false;
    const res = this.db
      .prepare('UPDATE whitelist SET enabled = 0 WHERE chat_id = ? AND enabled = 1')
      .run(normId);
    return Number(res?.changes || 0) > 0;
  }

  insertMessage(record) {
    const normChat = normalizeJid(record.chatId);
    const msgId = cleanText(record.messageId, 200);
    if (!normChat || !msgId) return false;
    const res = this.db
      .prepare(
        `INSERT OR IGNORE INTO messages
         (chat_id, message_id, sender_name, sender_jid, from_me, ts, body, quoted_body, media_kind, media_hint, processed_at)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)`,
      )
      .run(
        normChat,
        msgId,
        cleanText(record.senderName || '', MAX_NAME_CHARS),
        normalizeJid(record.senderJid || ''),
        record.fromMe ? 1 : 0,
        Number(record.ts) || Date.now() / 1000,
        cleanText(record.body || '', MAX_BODY_CHARS),
        cleanText(record.quotedBody || '', MAX_QUOTED_CHARS),
        cleanText(record.mediaKind || '', 32),
        cleanText(record.mediaHint || '', 200),
      );
    return Number(res?.changes || 0) > 0;
  }

  getMessageRowId(chatId, messageId) {
    const normChat = normalizeJid(chatId);
    const msgId = cleanText(messageId, 200);
    if (!normChat || !msgId) return 0;
    const row = this.db
      .prepare('SELECT id FROM messages WHERE chat_id = ? AND message_id = ?')
      .get(normChat, msgId);
    return Number(row?.id || 0);
  }

  enqueueMedia({
    messageRowId,
    chatId,
    tmpPath,
    filename = '',
    mimeType = '',
    fileSize = 0,
    status = 'ready',
    nowMs = Date.now(),
  }) {
    const normChat = normalizeJid(chatId);
    const rowId = Number(messageRowId || 0);
    if (!normChat || rowId <= 0 || !tmpPath) return false;
    const existing = this.db
      .prepare('SELECT id FROM media_queue WHERE message_row_id = ? LIMIT 1')
      .get(rowId);
    if (existing) return false;
    const safeStatus = status === 'cached' ? 'cached' : 'ready';
    const metaJson = JSON.stringify({
      tmp_path: String(tmpPath),
      filename: cleanText(filename, 120),
    });
    const res = this.db
      .prepare(
        `INSERT INTO media_queue
         (message_row_id, chat_id, media_key_json, mime_type, file_size, status, created_at)
         VALUES (?, ?, ?, ?, ?, ?, ?)`,
      )
      .run(
        rowId,
        normChat,
        metaJson,
        cleanText(mimeType, 120),
        Math.max(0, Number(fileSize) || 0),
        safeStatus,
        Math.floor(nowMs),
      );
    return Number(res?.changes || 0) > 0;
  }

  stats() {
    const whitelistCount = this.db
      .prepare('SELECT COUNT(*) AS count FROM whitelist WHERE enabled = 1')
      .get().count;
    const directoryCount = this.db
      .prepare('SELECT COUNT(*) AS count FROM chat_directory')
      .get().count;
    const messageCount = this.db
      .prepare('SELECT COUNT(*) AS count FROM messages')
      .get().count;
    const unprocessedCount = this.db
      .prepare('SELECT COUNT(*) AS count FROM messages WHERE processed_at IS NULL')
      .get().count;
    return {
      whitelist_count: Number(whitelistCount || 0),
      directory_count: Number(directoryCount || 0),
      message_count: Number(messageCount || 0),
      unprocessed_count: Number(unprocessedCount || 0),
    };
  }

  close() {
    this.db.close();
  }
}

function readLidMappingFile(sessionDir, fileName) {
  try {
    const fullPath = path.join(sessionDir, fileName);
    if (!existsSync(fullPath)) return null;
    const parsed = JSON.parse(readFileSync(fullPath, 'utf-8').replace(/^\uFEFF/, ''));
    if (typeof parsed !== 'string') return null;
    const match = /^(\d+)(?:@(?:s\.whatsapp\.net|c\.us|lid))?$/.exec(parsed.trim());
    return match ? match[1] : null;
  } catch {
    return null;
  }
}

export function expandWhitelistAliasMap(baseSet, sessionDir) {
  const aliasMap = new Map();
  const canonicals = [];
  for (const raw of baseSet || []) {
    const norm = normalizeJid(raw);
    if (norm && !aliasMap.has(norm)) {
      aliasMap.set(norm, norm);
      canonicals.push(norm);
    }
  }
  if (!sessionDir || !existsSync(sessionDir)) {
    return aliasMap;
  }
  for (const jid of canonicals) {
    const phoneMatch = /^(\d{5,20})@s\.whatsapp\.net$/.exec(jid);
    if (phoneMatch) {
      const phoneDigits = phoneMatch[1];
      const mappedLid = readLidMappingFile(sessionDir, `lid-mapping-${phoneDigits}.json`);
      if (mappedLid) {
        const reversePhone = readLidMappingFile(sessionDir, `lid-mapping-${mappedLid}_reverse.json`);
        if (reversePhone === phoneDigits && !aliasMap.has(`${mappedLid}@lid`)) {
          aliasMap.set(`${mappedLid}@lid`, jid);
        }
      }
      continue;
    }
    const lidMatch = /^(\d{5,20})@lid$/.exec(jid);
    if (lidMatch) {
      const lidDigits = lidMatch[1];
      const mappedPhone = readLidMappingFile(sessionDir, `lid-mapping-${lidDigits}_reverse.json`);
      if (mappedPhone) {
        const forwardLid = readLidMappingFile(sessionDir, `lid-mapping-${mappedPhone}.json`);
        if (forwardLid === lidDigits && !aliasMap.has(`${mappedPhone}@s.whatsapp.net`)) {
          aliasMap.set(`${mappedPhone}@s.whatsapp.net`, jid);
        }
      }
    }
  }
  return aliasMap;
}

export function expandWhitelistAliases(baseSet, sessionDir) {
  return new Set(expandWhitelistAliasMap(baseSet, sessionDir).keys());
}

export async function loadBaileys({ baileysPath = '', hermesSource = '' } = {}) {
  const explicit = baileysPath || process.env.JOHN_PERSONAL_WA_BAILEYS_PATH || '';
  if (explicit) {
    return import(pathToFileURL(path.resolve(explicit)).href);
  }
  const sourceRoot = hermesSource || process.env.JOHN_HERMES_SOURCE || '';
  if (!sourceRoot) {
    throw new Error('JOHN_HERMES_SOURCE or baileysPath is required to load Baileys.');
  }
  const bridgePkg = path.join(path.resolve(sourceRoot), 'scripts', 'whatsapp-bridge', 'package.json');
  const req = createRequire(bridgePkg);
  const resolved = req.resolve('@whiskeysockets/baileys');
  return import(pathToFileURL(resolved).href);
}

function tryLoadQrTerminal(hermesSource = '') {
  try {
    if (!hermesSource) return null;
    const bridgePkg = path.join(path.resolve(hermesSource), 'scripts', 'whatsapp-bridge', 'package.json');
    const req = createRequire(bridgePkg);
    return req('qrcode-terminal');
  } catch {
    return null;
  }
}

export function installBaileysQueueResilience(sock, { logger = console, batchIntervalMs = 10_000 } = {}) {
  const ws = sock?.ws;
  if (!ws || typeof ws.on !== 'function') {
    return () => {};
  }

  let closed = false;
  let offlineDone = false;
  let offlinePreviewSeen = false;
  let offlineStanzas = 0;
  let offlineTimer = null;

  const detach = (eventName, fn) => {
    if (!fn) return;
    if (typeof ws.off === 'function') {
      ws.off(eventName, fn);
    } else if (typeof ws.removeListener === 'function') {
      ws.removeListener(eventName, fn);
    }
  };

  let onStatus = null;
  if (typeof sock.sendMessageAck === 'function') {
    const existingStatusListeners =
      typeof ws.listenerCount === 'function' ? ws.listenerCount('CB:status') : 0;
    if (existingStatusListeners === 0) {
      onStatus = async (node) => {
        try {
          await sock.sendMessageAck(node);
        } catch (err) {
          logger?.warn?.('[personal-wa] failed to ack status stanza:', err?.message || err);
        }
      };
      ws.on('CB:status', onStatus);
    }
  }

  const requestOfflineBatch = async () => {
    if (closed || offlineDone || typeof sock.sendNode !== 'function') return;
    if ('isOpen' in ws && !ws.isOpen) return;
    offlineStanzas = 0;
    try {
      await sock.sendNode({
        tag: 'ib',
        attrs: {},
        content: [{ tag: 'offline_batch', attrs: { count: '100' } }],
      });
    } catch (err) {
      logger?.warn?.('[personal-wa] failed to request offline batch:', err?.message || err);
    }
  };

  const onOfflinePreview = () => {
    if (closed || offlineDone) return;
    offlinePreviewSeen = true;
    offlineStanzas = 0;
    if (offlineTimer) {
      clearInterval(offlineTimer);
      offlineTimer = null;
    }
    offlineTimer = setInterval(() => {
      void requestOfflineBatch();
    }, batchIntervalMs);
    offlineTimer.unref?.();
  };

  const onFrame = (frame) => {
    if (closed || offlineDone || !offlinePreviewSeen) return;
    if (!frame || frame instanceof Uint8Array || frame.attrs?.offline === undefined) return;
    offlineStanzas += 1;
    if (offlineStanzas >= 100) {
      void requestOfflineBatch();
    }
  };

  const onOfflineDone = (node) => {
    offlineDone = true;
    if (offlineTimer) {
      clearInterval(offlineTimer);
      offlineTimer = null;
    }
    const count = node?.content?.[0]?.attrs?.count ?? '0';
    logger?.log?.(`[personal-wa] Offline catch-up complete (${count} items)`);
  };

  const cleanup = () => {
    if (closed) return;
    closed = true;
    if (offlineTimer) {
      clearInterval(offlineTimer);
      offlineTimer = null;
    }
    detach('CB:status', onStatus);
    detach('CB:ib,,offline_preview', onOfflinePreview);
    detach('frame', onFrame);
    detach('CB:ib,,offline', onOfflineDone);
    detach('close', cleanup);
  };

  ws.on('CB:ib,,offline_preview', onOfflinePreview);
  ws.on('frame', onFrame);
  ws.on('CB:ib,,offline', onOfflineDone);
  ws.on('close', cleanup);
  if (typeof sock.registerSocketEndHandler === 'function') {
    sock.registerSocketEndHandler(cleanup);
  }
  return cleanup;
}

export function pruneMediaCache(
  mediaDir,
  {
    maxBytes = MAX_MEDIA_CACHE_BYTES,
    maxAgeMs = MAX_MEDIA_CACHE_AGE_MS,
    nowMs = Date.now(),
  } = {},
) {
  if (!mediaDir) return 0;
  const targetDir = path.resolve(String(mediaDir));
  let dirResolved = '';
  try {
    const dirStat = lstatSync(targetDir);
    if (dirStat.isSymbolicLink() || !dirStat.isDirectory()) return 0;
    dirResolved = realpathSync(targetDir);
  } catch {
    return 0;
  }

  let entries = [];
  try {
    entries = readdirSync(dirResolved, { withFileTypes: true });
  } catch {
    return 0;
  }

  const kept = [];
  let totalBytes = 0;
  let removed = 0;
  const ageCutoff = Number(nowMs) - Math.max(0, Number(maxAgeMs) || 0);
  const stagingCutoff = Number(nowMs) - 600_000;

  for (const entry of entries) {
    if (entry.isSymbolicLink?.()) continue;
    const candidate = path.join(dirResolved, entry.name);
    let st;
    try {
      st = lstatSync(candidate);
      if (st.isSymbolicLink() || !st.isFile()) continue;
      const realFile = realpathSync(candidate);
      if (!realFile.startsWith(dirResolved + path.sep)) continue;
    } catch {
      continue;
    }

    if (entry.name.endsWith('.new') && st.mtimeMs > stagingCutoff) {
      continue;
    }
    if (st.mtimeMs < ageCutoff) {
      try {
        unlinkSync(candidate);
        removed += 1;
      } catch {
        // Best-effort cleanup.
      }
      continue;
    }
    const size = Math.max(0, Number(st.size) || 0);
    kept.push({ path: candidate, size, mtimeMs: st.mtimeMs });
    totalBytes += size;
  }

  const byteLimit = Math.max(0, Number(maxBytes) || 0);
  if (totalBytes > byteLimit) {
    kept.sort((a, b) => a.mtimeMs - b.mtimeMs);
    for (const item of kept) {
      if (totalBytes <= byteLimit) break;
      try {
        unlinkSync(item.path);
        totalBytes -= item.size;
        removed += 1;
      } catch {
        // Best-effort cleanup.
      }
    }
  }
  return removed;
}

export function createPersonalWaListener({
  store,
  sessionDir,
  tmpDir = '',
  mediaDir = '',
  baileysModule = null,
  hermesSource = '',
  baileysPath = '',
  downloadMedia = null,
  pairMode = false,
  pairingPhone = '',
  onQr = null,
  onPaired = null,
  logger = console,
} = {}) {
  if (!store) throw new Error('PersonalWaStore is required.');
  const resolvedSession = path.resolve(String(sessionDir || './session'));
  const resolvedTmpDir = path.resolve(
    tmpDir ? String(tmpDir) : path.join(path.dirname(resolvedSession), 'tmp'),
  );
  const resolvedMediaDir = path.resolve(
    mediaDir ? String(mediaDir) : path.join(path.dirname(resolvedSession), 'media'),
  );
  mkdirSync(resolvedSession, { recursive: true, mode: 0o700 });
  mkdirSync(resolvedTmpDir, { recursive: true, mode: 0o700 });
  mkdirSync(resolvedMediaDir, { recursive: true, mode: 0o700 });

  let whitelistMap = expandWhitelistAliasMap(store.getWhitelistSet(), resolvedSession);
  let lastWhitelistRefresh = Date.now();
  let refreshTimer = null;
  let reconnectTimer = null;
  let reconnectDelayMs = 5000;
  let stopped = false;
  let activeSock = null;
  let cleanupSocketResilience = null;
  let pairingCodeRequested = false;
  let mediaDownloader = typeof downloadMedia === 'function' ? downloadMedia : null;
  const recentSenderTexts = new Map();

  const state = {
    status: 'starting',
    connected: false,
    qr_pending: false,
    last_event_at: null,
    last_error: '',
  };

  function reloadWhitelist() {
    whitelistMap = expandWhitelistAliasMap(store.getWhitelistSet(), resolvedSession);
    lastWhitelistRefresh = Date.now();
    return new Set(whitelistMap.keys());
  }

  function resolveWhitelistedChatId(remoteJid) {
    const norm = normalizeJid(remoteJid);
    if (!norm) return '';
    if (Date.now() - lastWhitelistRefresh >= WHITELIST_REFRESH_MS) {
      reloadWhitelist();
    }
    return whitelistMap.get(norm) || '';
  }

  function isWhitelisted(remoteJid) {
    return Boolean(resolveWhitelistedChatId(remoteJid));
  }

  function scheduleReconnect(delayMs = reconnectDelayMs) {
    if (stopped) return;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    const waitMs = Math.max(2000, Math.min(60_000, Number(delayMs) || 5000));
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      if (!stopped) {
        start().catch((err) => {
          state.status = 'error';
          state.last_error = String(err?.message || err);
          reconnectDelayMs = Math.min(waitMs * 2, 60_000);
          scheduleReconnect(reconnectDelayMs);
        });
      }
    }, waitMs);
    reconnectTimer.unref?.();
  }

  function recordDirectoryItems(items, fallbackType = '') {
    if (!Array.isArray(items)) return;
    for (const item of items) {
      if (!item || typeof item !== 'object') continue;
      const jid = normalizeJid(item.id || item.jid || '');
      if (!jid || jid === 'status@broadcast' || jid.endsWith('@broadcast')) continue;
      const name = cleanText(
        item.subject || item.name || item.verifiedName || item.notify || '',
        MAX_NAME_CHARS,
      );
      const type = fallbackType || chatTypeForJid(jid);
      store.upsertDirectory(jid, name, type);
    }
  }

  function rememberSenderText(chatId, senderJid, ts, body) {
    const cleanBody = cleanText(body, 400);
    if (!cleanBody) return;
    const nowSec = Number(ts) || Date.now() / 1000;
    const key = `${chatId}|${senderJid || chatId}`;
    recentSenderTexts.set(key, { text: cleanBody, ts: nowSec });
    if (recentSenderTexts.size > 500) {
      for (const [k, entry] of recentSenderTexts.entries()) {
        if (nowSec - entry.ts > RECENT_TEXT_WINDOW_SEC) {
          recentSenderTexts.delete(k);
        }
      }
    }
  }

  function lookupRecentSenderText(chatId, senderJid, ts) {
    const key = `${chatId}|${senderJid || chatId}`;
    const entry = recentSenderTexts.get(key);
    if (!entry) return '';
    const nowSec = Number(ts) || Date.now() / 1000;
    if (nowSec - entry.ts > RECENT_TEXT_WINDOW_SEC) {
      recentSenderTexts.delete(key);
      return '';
    }
    return entry.text;
  }

  function mediaExtensionFor(payload) {
    if (payload.mediaKind === 'document') return 'pdf';
    const mime = String(payload.mimeType || '').toLowerCase();
    if (mime.includes('png')) return 'png';
    if (mime.includes('webp')) return 'webp';
    return 'jpg';
  }

  async function maybeQueueSelectiveMedia(msg, payload, messageRowId) {
    if (typeof mediaDownloader !== 'function' || messageRowId <= 0) return false;
    const isImage = String(payload.mediaKind || '').trim().toLowerCase() === 'image';
    const recentText = lookupRecentSenderText(payload.chatId, payload.senderJid, payload.ts);
    const relevant = isRelevantMediaCandidate({
      mediaKind: payload.mediaKind,
      mediaHint: payload.mediaHint,
      body: payload.body,
      recentSenderText: recentText,
    });
    if (!isImage && !relevant) {
      return false;
    }
    const autoOcr = relevant || (isImage && !String(payload.body || '').trim());
    if (payload.fileLength > MAX_MEDIA_BYTES) {
      return false;
    }
    let finalPath = '';
    let stagingPath = '';
    try {
      const buffer = await mediaDownloader(msg);
      if (!Buffer.isBuffer(buffer) || buffer.length === 0 || buffer.length > MAX_MEDIA_BYTES) {
        return false;
      }
      const targetDir = isImage ? resolvedMediaDir : resolvedTmpDir;
      mkdirSync(targetDir, { recursive: true, mode: 0o700 });
      const safeId = String(payload.messageId || Date.now()).replace(/[^a-zA-Z0-9_-]+/g, '_').slice(0, 64);
      const ext = mediaExtensionFor(payload);
      finalPath = path.join(targetDir, `${Date.now()}_${safeId}.${ext}`);
      stagingPath = `${finalPath}.new`;
      writeFileSync(stagingPath, buffer, { mode: 0o600 });
      renameSync(stagingPath, finalPath);
      if (process.platform !== 'win32') {
        try {
          chmodSync(finalPath, 0o600);
        } catch {
          // Best-effort.
        }
      }
      const queued = store.enqueueMedia({
        messageRowId,
        chatId: payload.chatId,
        tmpPath: finalPath,
        filename: payload.fileName || path.basename(finalPath),
        mimeType: payload.mimeType || (ext === 'pdf' ? 'application/pdf' : 'image/jpeg'),
        fileSize: buffer.length,
        status: autoOcr ? 'ready' : 'cached',
      });
      if (!queued) {
        try {
          unlinkSync(finalPath);
        } catch {
          // Best-effort cleanup.
        }
      } else if (isImage) {
        try {
          pruneMediaCache(resolvedMediaDir);
        } catch {
          // Best-effort cleanup.
        }
      }
      return queued;
    } catch {
      for (const orphan of [stagingPath, finalPath]) {
        if (!orphan) continue;
        try {
          unlinkSync(orphan);
        } catch {
          // Best-effort cleanup.
        }
      }
      return false;
    }
  }

  function processUpsert(event) {
    const messages = Array.isArray(event?.messages) ? event.messages : [];
    let storedCount = 0;
    let droppedCount = 0;
    const mediaTasks = [];
    for (const msg of messages) {
      const rawJid = msg?.key?.remoteJid;
      const normJid = normalizeJid(rawJid || '');
      if (!normJid || normJid === 'status@broadcast' || normJid.endsWith('@broadcast')) {
        continue;
      }
      state.last_event_at = Math.floor(Date.now() / 1000);

      // Update chat metadata directory without storing message body.
      const type = chatTypeForJid(normJid);
      const dmName =
        type === 'dm' && !msg?.key?.fromMe ? cleanText(msg?.pushName || '', MAX_NAME_CHARS) : '';
      store.upsertDirectory(normJid, dmName, type);

      // Drop non-whitelisted messages immediately in RAM before extraction or SQLite insert.
      const canonicalChatId = resolveWhitelistedChatId(normJid);
      if (!canonicalChatId) {
        droppedCount += 1;
        continue;
      }

      const payload = extractMessagePayload(msg);
      if (!payload.messageId || (!payload.body && !payload.mediaKind)) {
        continue;
      }
      // Canonicalize LID/phone alias JID to the whitelist row's chat_id so triage, search,
      // media OCR, and reflection always match whitelist.chat_id.
      payload.chatId = canonicalChatId;
      const inserted = store.insertMessage(payload);
      if (inserted) {
        storedCount += 1;
        if (payload.body) {
          rememberSenderText(payload.chatId, payload.senderJid, payload.ts, payload.body);
        }
        if (payload.mediaKind && typeof mediaDownloader === 'function') {
          const rowId = store.getMessageRowId(payload.chatId, payload.messageId);
          if (rowId > 0) {
            mediaTasks.push(maybeQueueSelectiveMedia(msg, payload, rowId));
          }
        }
      }
    }
    const mediaPromise = mediaTasks.length ? Promise.all(mediaTasks) : Promise.resolve([]);
    return { storedCount, droppedCount, mediaPromise };
  }

  function handleEvents(ev) {
    if (!ev) return;
    ev.on('chats.upsert', (chats) => recordDirectoryItems(chats));
    ev.on('chats.update', (chats) => recordDirectoryItems(chats));
    ev.on('groups.upsert', (groups) => recordDirectoryItems(groups, 'group'));
    ev.on('groups.update', (groups) => recordDirectoryItems(groups, 'group'));
    ev.on('contacts.upsert', (contacts) => recordDirectoryItems(contacts, 'dm'));
    ev.on('contacts.update', (contacts) => recordDirectoryItems(contacts, 'dm'));
    ev.on('messages.upsert', (event) => {
      processUpsert(event);
    });
  }

  async function start() {
    stopped = false;
    const mod =
      baileysModule ||
      (await loadBaileys({ baileysPath, hermesSource }));
    const makeWASocket = mod.default || mod.makeWASocket;
    const {
      useMultiFileAuthState,
      DisconnectReason,
      downloadMediaMessage,
      fetchLatestWaWebVersion,
      fetchLatestBaileysVersion,
    } = mod;

    if (typeof makeWASocket !== 'function' || typeof useMultiFileAuthState !== 'function') {
      throw new Error('Loaded Baileys module is missing makeWASocket or useMultiFileAuthState.');
    }

    const { state: authState, saveCreds } = await useMultiFileAuthState(resolvedSession);
    let version;
    try {
      const live = await fetchLatestWaWebVersion?.();
      if (live?.version) version = live.version;
    } catch {
      // Fallback below.
    }
    if (!version && typeof fetchLatestBaileysVersion === 'function') {
      try {
        const fallback = await fetchLatestBaileysVersion();
        version = fallback?.version;
      } catch {
        // Proceed with Baileys built-in default version.
      }
    }

    const silentLogger = {
      level: 'silent',
      trace: () => {},
      debug: () => {},
      info: () => {},
      warn: (...args) => logger?.warn?.('[personal-wa]', ...args),
      error: (...args) => logger?.error?.('[personal-wa]', ...args),
      child: () => silentLogger,
    };

    const sock = makeWASocket({
      version,
      auth: authState,
      logger: silentLogger,
      printQRInTerminal: false,
      markOnlineOnConnect: false,
      syncFullHistory: false,
      generateHighQualityLinkPreview: false,
      shouldIgnoreJid: (jid) =>
        !jid || jid === 'status@broadcast' || jid.endsWith('@broadcast'),
    });
    activeSock = sock;
    cleanupSocketResilience?.();
    cleanupSocketResilience = installBaileysQueueResilience(sock, { logger });
    if (!mediaDownloader && typeof downloadMediaMessage === 'function') {
      mediaDownloader = async (mediaMsg) => {
        let lastErr;
        for (let attempt = 0; attempt < 3; attempt += 1) {
          try {
            return await downloadMediaMessage(
              mediaMsg,
              'buffer',
              {},
              { logger: silentLogger, reuploadRequest: activeSock?.updateMediaMessage },
            );
          } catch (err) {
            lastErr = err;
            if (attempt < 2) {
              await new Promise((r) => setTimeout(r, attempt === 0 ? 400 : 1000));
            }
          }
        }
        throw lastErr;
      };
    }

    if (!refreshTimer) {
      refreshTimer = setInterval(() => {
        try {
          reloadWhitelist();
        } catch {
          // Best-effort refresh.
        }
      }, WHITELIST_REFRESH_MS);
      refreshTimer.unref?.();
    }

    sock.ev.on('creds.update', saveCreds);
    handleEvents(sock.ev);

    if (pairMode && pairingPhone && !authState.creds?.registered && !pairingCodeRequested) {
      const digits = String(pairingPhone).replace(/\D/g, '');
      if (digits && typeof sock.requestPairingCode === 'function') {
        pairingCodeRequested = true;
        setTimeout(async () => {
          try {
            const code = await sock.requestPairingCode(digits);
            logger?.log?.(`[personal-wa] Pairing code: ${code}`);
          } catch (err) {
            state.last_error = String(err?.message || err);
            logger?.error?.('[personal-wa] Pairing code request failed:', state.last_error);
          }
        }, 1500);
      }
    }

    sock.ev.on('connection.update', async (update) => {
      const { connection, lastDisconnect, qr } = update || {};
      if (qr) {
        state.qr_pending = true;
        state.status = 'qr_pending';
        if (typeof onQr === 'function') {
          onQr(qr);
        } else if (pairMode && !pairingPhone) {
          if (process.env.JOHN_PERSONAL_WA_PRINT_RAW_QR === '1') {
            logger?.log?.(`QR_RAW:${qr}`);
          }
          const qrTerm = tryLoadQrTerminal(hermesSource);
          if (qrTerm?.generate) {
            qrTerm.generate(qr, { small: true });
          } else {
            logger?.log?.(`[personal-wa] QR string: ${qr}`);
          }
        }
      }
      if (connection === 'open') {
        state.connected = true;
        state.qr_pending = false;
        state.status = 'connected';
        state.last_error = '';
        reconnectDelayMs = 5000;
        try {
          if (typeof sock.groupFetchAllParticipating === 'function') {
            const groups = await sock.groupFetchAllParticipating();
            recordDirectoryItems(Object.values(groups || {}), 'group');
          }
        } catch {
          // Non-fatal directory hydration.
        }
        if (typeof onPaired === 'function') {
          onPaired(state);
        }
      } else if (connection === 'close') {
        state.connected = false;
        const code = lastDisconnect?.error?.output?.statusCode;
        const loggedOutCode = DisconnectReason?.loggedOut ?? 401;
        if (code === loggedOutCode) {
          state.status = 'logged_out';
          state.last_error = 'Session logged out from WhatsApp.';
          return;
        }
        state.status = 'disconnected';
        state.last_error = String(lastDisconnect?.error?.message || `closed (${code || 'unknown'})`);
        if (!stopped) {
          scheduleReconnect(reconnectDelayMs);
        }
      }
    });

    return sock;
  }

  async function stop() {
    stopped = true;
    if (refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
    }
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    cleanupSocketResilience?.();
    cleanupSocketResilience = null;
    try {
      activeSock?.end?.();
    } catch {
      // Ignore shutdown errors.
    }
    activeSock = null;
  }

  return {
    start,
    stop,
    handleEvents,
    processUpsert,
    reloadWhitelist,
    isWhitelisted,
    getState: () => ({ ...state }),
  };
}

export function ensureApiToken(dataDir, envToken = '') {
  const fromEnv = String(envToken || '').trim();
  if (fromEnv) return fromEnv;
  const resolvedDir = path.resolve(String(dataDir));
  mkdirSync(resolvedDir, { recursive: true, mode: 0o700 });
  const tokenPath = path.join(resolvedDir, 'api.token');
  if (existsSync(tokenPath)) {
    const existing = readFileSync(tokenPath, 'utf-8').trim();
    if (existing) return existing;
  }
  const generated = randomBytes(32).toString('hex');
  writeFileSync(tokenPath, `${generated}\n`, { encoding: 'utf-8', mode: 0o600 });
  if (process.platform !== 'win32') {
    try {
      chmodSync(tokenPath, 0o600);
    } catch {
      // Best-effort.
    }
  }
  return generated;
}

function tokensMatch(provided, expected) {
  if (!provided || !expected) return false;
  const a = Buffer.from(String(provided), 'utf-8');
  const b = Buffer.from(String(expected), 'utf-8');
  if (a.length !== b.length) return false;
  return timingSafeEqual(a, b);
}

function sendJson(res, statusCode, payload) {
  const body = JSON.stringify(payload);
  res.writeHead(statusCode, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
  });
  res.end(body);
}

export function startPersonalWaServer({
  host = '127.0.0.1',
  port = 3015,
  token,
  store,
  getState,
} = {}) {
  const normalizedHost = String(host || '').trim();
  if (normalizedHost !== '127.0.0.1' && normalizedHost !== '::1' && normalizedHost !== 'localhost') {
    throw new Error(`Personal WA control API must bind to loopback only, got: ${normalizedHost}`);
  }
  if (!token) {
    throw new Error('Bearer token is required for Personal WA control API.');
  }

  const server = http.createServer((req, res) => {
    if (req.method !== 'GET') {
      sendJson(res, 405, { ok: false, error: 'Method Not Allowed. Listener is strictly read-only.' });
      return;
    }
    const authHeader = String(req.headers.authorization || '');
    const supplied = authHeader.startsWith('Bearer ') ? authHeader.slice(7).trim() : '';
    if (!tokensMatch(supplied, token)) {
      sendJson(res, 401, { ok: false, error: 'Unauthorized' });
      return;
    }

    const url = new URL(req.url || '/', 'http://127.0.0.1');
    if (url.pathname === '/health') {
      const current = typeof getState === 'function' ? getState() : {};
      const dbStats = store.stats();
      sendJson(res, 200, {
        ok: true,
        read_only: true,
        status: current.status || 'unknown',
        connected: Boolean(current.connected),
        qr_pending: Boolean(current.qr_pending),
        last_event_at: current.last_event_at ?? null,
        last_error: current.last_error || '',
        ...dbStats,
      });
      return;
    }
    if (url.pathname === '/chats') {
      const limit = Number(url.searchParams.get('limit') || 200);
      sendJson(res, 200, {
        ok: true,
        chats: store.listDirectory(limit),
      });
      return;
    }
    sendJson(res, 404, { ok: false, error: 'Not Found' });
  });

  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, normalizedHost, () => {
      server.removeListener('error', reject);
      resolve(server);
    });
  });
}

function parseCliArgs(argv) {
  const opts = {
    pair: false,
    phone: '',
    dataDir: process.env.JOHN_PERSONAL_WA_DIR || './personal-wa',
    port: Number(process.env.JOHN_PERSONAL_WA_PORT || 3015),
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--pair') opts.pair = true;
    else if (arg === '--phone' && argv[i + 1]) {
      opts.phone = argv[++i];
    } else if (arg === '--data-dir' && argv[i + 1]) {
      opts.dataDir = argv[++i];
    } else if (arg === '--port' && argv[i + 1]) {
      opts.port = Number(argv[++i]);
    }
  }
  return opts;
}

async function runCli() {
  const opts = parseCliArgs(process.argv.slice(2));
  const dataDir = path.resolve(opts.dataDir);
  const sessionDir = path.join(dataDir, 'session');
  const dbPath = process.env.JOHN_PERSONAL_WA_DB || path.join(dataDir, 'personal_wa.db');
  const store = new PersonalWaStore(dbPath);
  const token = ensureApiToken(dataDir, process.env.JOHN_PERSONAL_WA_TOKEN || '');

  let server = null;
  let listener = null;

  if (opts.pair) {
    let resolved = false;
    await new Promise((resolve, reject) => {
      listener = createPersonalWaListener({
        store,
        sessionDir,
        hermesSource: process.env.JOHN_HERMES_SOURCE || '',
        baileysPath: process.env.JOHN_PERSONAL_WA_BAILEYS_PATH || '',
        pairMode: true,
        pairingPhone: opts.phone,
        onPaired: async () => {
          if (resolved) return;
          resolved = true;
          console.log('[personal-wa] Pairing complete (connected). Shutting down pairing session...');
          setTimeout(async () => {
            await listener.stop();
            store.close();
            resolve();
          }, 1500);
        },
      });
      listener.start().catch(reject);
    });
    return;
  }

  listener = createPersonalWaListener({
    store,
    sessionDir,
    hermesSource: process.env.JOHN_HERMES_SOURCE || '',
    baileysPath: process.env.JOHN_PERSONAL_WA_BAILEYS_PATH || '',
  });
  server = await startPersonalWaServer({
    host: '127.0.0.1',
    port: opts.port,
    token,
    store,
    getState: listener.getState,
  });
  await listener.start();

  const shutdown = async () => {
    await listener.stop();
    server.closeAllConnections?.();
    await new Promise((r) => server.close(() => r()));
    store.close();
    process.exit(0);
  };
  process.on('SIGINT', shutdown);
  process.on('SIGTERM', shutdown);
}

let isMain = false;
if (process.argv[1]) {
  try {
    isMain = import.meta.url === pathToFileURL(realpathSync(path.resolve(process.argv[1]))).href;
  } catch {
    isMain = import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href;
  }
}
if (isMain) {
  runCli().catch((err) => {
    console.error('[personal-wa] Fatal error:', err);
    process.exit(1);
  });
}
