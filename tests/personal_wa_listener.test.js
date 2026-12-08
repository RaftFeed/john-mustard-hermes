import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import {
  MAX_MEDIA_BYTES,
  MAX_MEDIA_CACHE_AGE_MS,
  MAX_MEDIA_CACHE_BYTES,
  MEDIA_RELEVANCE_RE,
  PersonalWaStore,
  createPersonalWaListener,
  ensureApiToken,
  expandWhitelistAliases,
  extractMessagePayload,
  installBaileysQueueResilience,
  isRelevantMediaCandidate,
  normalizeJid,
  pruneMediaCache,
  startPersonalWaServer,
} from '../native/personal_wa/listener.mjs';

function makeTempDir(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'john-pwa-test-'));
  const cleanups = [];
  t.after(async () => {
    while (cleanups.length > 0) {
      const fn = cleanups.pop();
      await fn();
    }
    fs.rmSync(dir, { recursive: true, force: true });
  });
  return { dir, defer: (fn) => cleanups.push(fn) };
}

test('listener.mjs is strictly read-only with safe Baileys flags', () => {
  const src = fs.readFileSync(path.resolve('native/personal_wa/listener.mjs'), 'utf-8');
  for (const forbidden of ['.sendMessage(', '.relayMessage(', '.readMessages(', '.sendPresenceUpdate(', "'/send'", '"/send"']) {
    assert.equal(src.includes(forbidden), false, `Found forbidden outbound primitive: ${forbidden}`);
  }
  assert.ok(src.includes('markOnlineOnConnect: false'));
  assert.ok(src.includes('syncFullHistory: false'));
});

test('normalizeJid handles device suffixes, c.us, bare digits, groups, and lids', () => {
  assert.equal(normalizeJid('628123456789:12@s.whatsapp.net'), '628123456789@s.whatsapp.net');
  assert.equal(normalizeJid('628123456789@c.us'), '628123456789@s.whatsapp.net');
  assert.equal(normalizeJid('628123456789'), '628123456789@s.whatsapp.net');
  assert.equal(normalizeJid('1203630111222@g.us'), '1203630111222@g.us');
  assert.equal(normalizeJid('90001234567890:3@lid'), '90001234567890@lid');
});

test('RAM whitelist drop ignores non-whitelisted messages while indexing chat metadata only', (t) => {
  const { dir, defer } = makeTempDir(t);
  const store = new PersonalWaStore(path.join(dir, 'personal_wa.db'));
  defer(() => store.close());

  const wlGroup = '1203630111222@g.us';
  const privateGroup = '1203639998887@g.us';
  const privateDm = '628999000111@s.whatsapp.net';

  store.addWhitelist(wlGroup, 'InformatIEEEon', 'organisasi');

  const listener = createPersonalWaListener({
    store,
    sessionDir: path.join(dir, 'session'),
  });

  const outcome = listener.processUpsert({
    messages: [
      {
        key: { remoteJid: privateGroup, participant: '628555111222@s.whatsapp.net', id: 'm-drop-1', fromMe: false },
        pushName: 'Rahasia',
        messageTimestamp: 1796300000,
        message: { conversation: 'Secret private group message' },
      },
      {
        key: { remoteJid: privateDm, id: 'm-drop-2', fromMe: false },
        pushName: 'Teman Privat',
        messageTimestamp: 1796300010,
        message: { conversation: 'Private DM body that must never hit disk' },
      },
      {
        key: { remoteJid: wlGroup, participant: '628777888999@s.whatsapp.net', id: 'm-keep-1', fromMe: false },
        pushName: 'Ketua',
        messageTimestamp: 1796300020,
        message: {
          extendedTextMessage: {
            text: 'Rapat besok jam 19:00 WIB di sekre',
            contextInfo: {
              quotedMessage: { conversation: 'Kapan rapat minggu ini?' },
            },
          },
        },
      },
      {
        key: { remoteJid: wlGroup, id: 'm-keep-2', fromMe: true },
        messageTimestamp: 1796300030,
        message: { conversation: 'Oke nanti gw bawain proyektor' },
      },
      // Duplicate message ID should be ignored cleanly.
      {
        key: { remoteJid: wlGroup, id: 'm-keep-2', fromMe: true },
        messageTimestamp: 1796300030,
        message: { conversation: 'Oke nanti gw bawain proyektor' },
      },
    ],
  });

  assert.equal(outcome.droppedCount, 2);
  assert.equal(outcome.storedCount, 2);

  const rows = store.db.prepare('SELECT * FROM messages ORDER BY id ASC').all();
  assert.equal(rows.length, 2);
  assert.equal(rows[0].chat_id, wlGroup);
  assert.equal(rows[0].body, 'Rapat besok jam 19:00 WIB di sekre');
  assert.equal(rows[0].quoted_body, 'Kapan rapat minggu ini?');
  assert.equal(rows[0].from_me, 0);
  assert.equal(rows[1].from_me, 1);
  assert.equal(rows[1].sender_name, 'Owner');

  // Verify non-whitelisted chat bodies never hit SQLite, while metadata directory exists.
  assert.equal(
    store.db.prepare('SELECT COUNT(*) AS c FROM messages WHERE chat_id IN (?, ?)').get(privateGroup, privateDm).c,
    0,
  );
  const directory = store.listDirectory();
  assert.equal(directory.length, 3);
  const dmEntry = directory.find((item) => item.chat_id === privateDm);
  assert.equal(dmEntry.chat_name, 'Teman Privat');
  assert.equal(dmEntry.chat_type, 'dm');
});

test('bidirectional LID mapping expands whitelisted DMs safely and rejects one-way mappings', (t) => {
  const { dir, defer } = makeTempDir(t);
  const sessionDir = path.join(dir, 'session');
  fs.mkdirSync(sessionDir, { recursive: true });

  // Verified bidirectional pair: 628123456789 <-> 55555555555555
  fs.writeFileSync(path.join(sessionDir, 'lid-mapping-628123456789.json'), JSON.stringify('55555555555555'));
  fs.writeFileSync(path.join(sessionDir, 'lid-mapping-55555555555555_reverse.json'), JSON.stringify('628123456789'));

  // One-way unverified pair: 628000111222 -> 77777777777777 (no reverse file)
  fs.writeFileSync(path.join(sessionDir, 'lid-mapping-628000111222.json'), JSON.stringify('77777777777777'));

  const expanded = expandWhitelistAliases(
    new Set(['628123456789@s.whatsapp.net', '628000111222@s.whatsapp.net']),
    sessionDir,
  );
  assert.equal(expanded.has('55555555555555@lid'), true);
  assert.equal(expanded.has('77777777777777@lid'), false);

  const store = new PersonalWaStore(path.join(dir, 'personal_wa.db'));
  defer(() => store.close());
  store.addWhitelist('628123456789@s.whatsapp.net', 'Dosen');
  const listener = createPersonalWaListener({ store, sessionDir });
  const outcome = listener.processUpsert({
    messages: [
      {
        key: { remoteJid: '55555555555555@lid', id: 'lid-msg-1', fromMe: false },
        pushName: 'Dosen',
        messageTimestamp: 1796300050,
        message: { conversation: 'Besok asistensi jam 10' },
      },
      {
        key: { remoteJid: '77777777777777@lid', id: 'lid-msg-2', fromMe: false },
        pushName: 'Unverified',
        messageTimestamp: 1796300060,
        message: { conversation: 'Should be dropped' },
      },
    ],
  });
  assert.equal(outcome.storedCount, 1);
  assert.equal(outcome.droppedCount, 1);
});

test('extractMessagePayload unwraps ephemeral/viewOnce wrappers and media hints', () => {
  const payload = extractMessagePayload({
    key: { remoteJid: '12345@g.us', participant: '628111@s.whatsapp.net', id: 'doc-1', fromMe: false },
    pushName: 'Sekretaris',
    messageTimestamp: { low: 1796300100, high: 0 },
    message: {
      ephemeralMessage: {
        message: {
          documentWithCaptionMessage: {
            message: {
              documentMessage: {
                caption: 'Jadwal UTS Semester Ganjil',
                mimetype: 'application/pdf',
                fileName: 'jadwal_uts.pdf',
              },
            },
          },
        },
      },
    },
  });
  assert.equal(payload.body, 'Jadwal UTS Semester Ganjil');
  assert.equal(payload.mediaKind, 'document');
  assert.equal(payload.mediaHint, 'application/pdf | jadwal_uts.pdf');
  assert.equal(payload.ts, 1796300100);
});

test('read-only localhost control API enforces loopback, bearer auth, GET-only, and metadata responses', async (t) => {
  const { dir, defer } = makeTempDir(t);
  const store = new PersonalWaStore(path.join(dir, 'personal_wa.db'));
  defer(() => store.close());

  store.upsertDirectory('1203630111222@g.us', 'Grup Kuliah', 'group', 1796300000000);
  store.addWhitelist('1203630111222@g.us', 'Grup Kuliah', 'kuliah');
  const token = ensureApiToken(dir);
  assert.equal(token.length, 64);

  await assert.rejects(
    async () => startPersonalWaServer({ host: '0.0.0.0', port: 0, token, store, getState: () => ({}) }),
    /loopback only/i,
  );

  const server = await startPersonalWaServer({
    host: '127.0.0.1',
    port: 0,
    token,
    store,
    getState: () => ({ status: 'connected', connected: true, qr_pending: false, last_event_at: 1796300000 }),
  });
  defer(() => new Promise((resolve) => {
    server.closeAllConnections?.();
    server.close(() => resolve());
  }));

  const { port } = server.address();
  const base = `http://127.0.0.1:${port}`;

  // Unauthorized
  const unauth = await fetch(`${base}/health`);
  assert.equal(unauth.status, 401);

  const badAuth = await fetch(`${base}/health`, { headers: { Authorization: 'Bearer wrong' } });
  assert.equal(badAuth.status, 401);

  // Method Not Allowed (strict read-only)
  for (const method of ['POST', 'PUT', 'DELETE']) {
    const res = await fetch(`${base}/send`, { method, headers: { Authorization: `Bearer ${token}` } });
    assert.equal(res.status, 405);
  }

  // GET /health
  const healthRes = await fetch(`${base}/health`, { headers: { Authorization: `Bearer ${token}` } });
  assert.equal(healthRes.status, 200);
  const health = await healthRes.json();
  assert.equal(health.ok, true);
  assert.equal(health.read_only, true);
  assert.equal(health.connected, true);
  assert.equal(health.whitelist_count, 1);
  assert.equal(health.directory_count, 1);
  assert.equal(health.unprocessed_count, 0);

  // GET /chats
  const chatsRes = await fetch(`${base}/chats`, { headers: { Authorization: `Bearer ${token}` } });
  assert.equal(chatsRes.status, 200);
  const chatsPayload = await chatsRes.json();
  assert.equal(chatsPayload.chats.length, 1);
  assert.equal(chatsPayload.chats[0].chat_name, 'Grup Kuliah');
  assert.equal('body' in chatsPayload.chats[0], false);

  // Unknown route -> 404
  const notFound = await fetch(`${base}/unknown`, { headers: { Authorization: `Bearer ${token}` } });
  assert.equal(notFound.status, 404);
});

test('listener.mjs CLI entrypoint resolves symlinks (realpathSync)', async (t) => {
  const { dir } = makeTempDir(t);
  const target = path.resolve('native/personal_wa/listener.mjs');
  const linkPath = path.join(dir, 'listener-link.mjs');
  try {
    fs.symlinkSync(target, linkPath, 'file');
  } catch {
    // Windows without Developer Mode / admin symlink privilege: verify source contains realpathSync.
    assert.ok(fs.readFileSync(target, 'utf-8').includes('realpathSync('));
    return;
  }
  const { spawnSync } = await import('node:child_process');
  const res = spawnSync(process.execPath, [linkPath, '--pair', '--data-dir', dir], {
    env: { PATH: process.env.PATH || '' },
    encoding: 'utf-8',
    timeout: 5000,
  });
  assert.notEqual(res.status, 0);
  assert.ok(res.stderr.includes('JOHN_HERMES_SOURCE'), `Expected CLI to run via symlink, got stderr=${res.stderr}`);
});

test('selective media candidate filter and queuing respect relevance keywords and 5MB cap', async (t) => {
  assert.equal(isRelevantMediaCandidate({ mediaKind: 'image', body: 'Ini jadwal kuliah semester baru' }), true);
  assert.equal(isRelevantMediaCandidate({ mediaKind: 'document', mediaHint: 'application/pdf | Jadwal_UAS.pdf' }), true);
  assert.equal(isRelevantMediaCandidate({ mediaKind: 'image', body: '', recentSenderText: 'cek surat edaran berikut' }), true);
  assert.equal(isRelevantMediaCandidate({ mediaKind: 'image', body: 'makan siang bareng yuk' }), false);
  assert.equal(isRelevantMediaCandidate({ mediaKind: 'sticker', body: 'jadwal' }), false);
  assert.equal(isRelevantMediaCandidate({ mediaKind: 'document', mediaHint: 'application/zip | tugas.zip', body: 'tugas' }), false);

  const { dir, defer } = makeTempDir(t);
  const store = new PersonalWaStore(path.join(dir, 'personal_wa.db'));
  defer(() => store.close());

  const wlGroup = '1203630111222@g.us';
  store.addWhitelist(wlGroup, 'InformatIEEEon', 'kuliah');

  let downloads = 0;
  const listener = createPersonalWaListener({
    store,
    sessionDir: path.join(dir, 'session'),
    tmpDir: path.join(dir, 'tmp'),
    downloadMedia: async (msg) => {
      downloads += 1;
      if (msg.key.id === 'img-big') {
        return Buffer.alloc(MAX_MEDIA_BYTES + 10);
      }
      return Buffer.from('%PDF-1.4 fake payload');
    },
  });

  const outcome = listener.processUpsert({
    messages: [
      {
        key: { remoteJid: wlGroup, participant: '628111@s.whatsapp.net', id: 'txt-pre', fromMe: false },
        pushName: 'Koor',
        messageTimestamp: 1796300100,
        message: { conversation: 'Berikut pengumuman jadwal praktikum' },
      },
      {
        // Uncaptioned image right after relevant text from same sender -> downloaded & queued
        key: { remoteJid: wlGroup, participant: '628111@s.whatsapp.net', id: 'img-ok', fromMe: false },
        pushName: 'Koor',
        messageTimestamp: 1796300120,
        message: { imageMessage: { mimetype: 'image/jpeg', fileLength: 1024 } },
      },
      {
        // Relevant PDF -> downloaded & queued
        key: { remoteJid: wlGroup, participant: '628222@s.whatsapp.net', id: 'pdf-ok', fromMe: false },
        pushName: 'Sekre',
        messageTimestamp: 1796300130,
        message: {
          documentMessage: {
            mimetype: 'application/pdf',
            fileName: 'Jadwal_Rapat.pdf',
            caption: 'Lampiran rapat',
            fileLength: 2048,
          },
        },
      },
      {
        // Non-keyword whitelisted image -> still downloaded & cached in media/ with status='cached'
        key: { remoteJid: wlGroup, participant: '628333@s.whatsapp.net', id: 'img-meme', fromMe: false },
        pushName: 'Teman',
        messageTimestamp: 1796300140,
        message: { imageMessage: { mimetype: 'image/jpeg', caption: 'lucu banget wkwk', fileLength: 1024 } },
      },
      {
        // Uncaptioned screenshot from fresh sender without prior text -> downloaded & auto-OCR ready
        key: { remoteJid: wlGroup, participant: '628555@s.whatsapp.net', id: 'img-uncaptioned', fromMe: false },
        pushName: 'Dhikral',
        messageTimestamp: 1796300142,
        message: { imageMessage: { mimetype: 'image/jpeg', fileLength: 1024 } },
      },
      {
        // Non-PDF doc -> skipped
        key: { remoteJid: wlGroup, participant: '628333@s.whatsapp.net', id: 'doc-zip', fromMe: false },
        pushName: 'Teman',
        messageTimestamp: 1796300145,
        message: { documentMessage: { mimetype: 'application/zip', fileName: 'arsip.zip', caption: 'tugas', fileLength: 1024 } },
      },
      {
        // Video -> skipped
        key: { remoteJid: wlGroup, participant: '628333@s.whatsapp.net', id: 'vid-skip', fromMe: false },
        pushName: 'Teman',
        messageTimestamp: 1796300147,
        message: { videoMessage: { mimetype: 'video/mp4', caption: 'meet', fileLength: 1024 } },
      },
      {
        // Oversized (>5MB) -> skipped safely
        key: { remoteJid: wlGroup, participant: '628222@s.whatsapp.net', id: 'img-big', fromMe: false },
        pushName: 'Sekre',
        messageTimestamp: 1796300150,
        message: { imageMessage: { mimetype: 'image/png', caption: 'jadwal besar', fileLength: MAX_MEDIA_BYTES + 1 } },
      },
      {
        // Non-whitelisted image -> dropped in RAM, never downloaded
        key: { remoteJid: '1203639998887@g.us', participant: '628444@s.whatsapp.net', id: 'img-unwl', fromMe: false },
        pushName: 'Stranger',
        messageTimestamp: 1796300155,
        message: { imageMessage: { mimetype: 'image/jpeg', caption: 'jadwal', fileLength: 1024 } },
      },
    ],
  });

  await outcome.mediaPromise;
  assert.equal(downloads, 4);
  const queued = store.db.prepare('SELECT * FROM media_queue ORDER BY id ASC').all();
  assert.equal(queued.length, 4);
  assert.equal(queued[0].status, 'ready');
  const meta0 = JSON.parse(queued[0].media_key_json);
  assert.equal(fs.existsSync(meta0.tmp_path), true);
  assert.ok(meta0.tmp_path.includes(`${path.sep}media${path.sep}`));
  assert.equal(queued[1].status, 'ready');
  assert.equal(queued[1].mime_type, 'application/pdf');
  const meta1 = JSON.parse(queued[1].media_key_json);
  assert.ok(meta1.tmp_path.includes(`${path.sep}tmp${path.sep}`));
  assert.equal(queued[2].status, 'cached');
  const meta2 = JSON.parse(queued[2].media_key_json);
  assert.equal(fs.existsSync(meta2.tmp_path), true);
  assert.ok(meta2.tmp_path.includes(`${path.sep}media${path.sep}`));
  assert.equal(queued[3].status, 'ready');
  const meta3 = JSON.parse(queued[3].media_key_json);
  assert.equal(fs.existsSync(meta3.tmp_path), true);
  assert.ok(meta3.tmp_path.includes(`${path.sep}media${path.sep}`));
});

test('pruneMediaCache enforces age and byte budgets safely and link/meet/absen keywords trigger relevance', (t) => {
  assert.equal(MAX_MEDIA_CACHE_BYTES, 150 * 1024 * 1024);
  assert.equal(MAX_MEDIA_CACHE_AGE_MS, 7 * 24 * 60 * 60 * 1000);
  assert.equal(MEDIA_RELEVANCE_RE.test('infokan link absen'), true);
  assert.equal(MEDIA_RELEVANCE_RE.test('join zoom / meet sekarang'), true);

  const { dir } = makeTempDir(t);
  const mediaDir = path.join(dir, 'media');
  fs.mkdirSync(mediaDir, { recursive: true });

  const nowMs = Date.now();
  const expired = path.join(mediaDir, 'expired.jpg');
  const oldKeep = path.join(mediaDir, 'old.jpg');
  const newerKeep = path.join(mediaDir, 'new.jpg');
  const freshStaging = path.join(mediaDir, 'wip.jpg.new');
  const outside = path.join(dir, 'outside.jpg');

  fs.writeFileSync(expired, Buffer.alloc(50, 1));
  fs.writeFileSync(oldKeep, Buffer.alloc(60, 2));
  fs.writeFileSync(newerKeep, Buffer.alloc(60, 3));
  fs.writeFileSync(freshStaging, Buffer.alloc(100, 4));
  fs.writeFileSync(outside, 'keep');

  fs.utimesSync(expired, new Date(nowMs - 8 * 24 * 3600 * 1000), new Date(nowMs - 8 * 24 * 3600 * 1000));
  fs.utimesSync(oldKeep, new Date(nowMs - 3600 * 1000), new Date(nowMs - 3600 * 1000));
  fs.utimesSync(newerKeep, new Date(nowMs - 1000), new Date(nowMs - 1000));

  const symlinkPath = path.join(mediaDir, 'sym.jpg');
  let hasSymlink = false;
  try {
    fs.symlinkSync(outside, symlinkPath);
    hasSymlink = true;
  } catch {
    hasSymlink = false;
  }

  // Age cap removes expired.jpg; byte cap (80) evicts oldest remaining (old.jpg) while keeping newerKeep & fresh .new
  const removed = pruneMediaCache(mediaDir, { maxBytes: 80, maxAgeMs: MAX_MEDIA_CACHE_AGE_MS, nowMs });
  assert.equal(removed, 2);
  assert.equal(fs.existsSync(expired), false);
  assert.equal(fs.existsSync(oldKeep), false);
  assert.equal(fs.existsSync(newerKeep), true);
  assert.equal(fs.existsSync(freshStaging), true);
  assert.equal(fs.existsSync(outside), true);
  if (hasSymlink) {
    assert.equal(fs.lstatSync(symlinkPath).isSymbolicLink(), true);
  }
});

test('maybeQueueSelectiveMedia unlinks tmp file if store.enqueueMedia returns false or throws', async (t) => {
  const { dir, defer } = makeTempDir(t);
  const store = new PersonalWaStore(path.join(dir, 'personal_wa.db'));
  defer(() => store.close());

  const wlGroup = '1203630111222@g.us';
  const tmpDir = path.join(dir, 'tmp');
  store.addWhitelist(wlGroup, 'InformatIEEEon', 'kuliah');

  let mode = 'false';
  store.enqueueMedia = () => {
    if (mode === 'throw') throw new Error('sqlite busy');
    return false;
  };

  const listener = createPersonalWaListener({
    store,
    sessionDir: path.join(dir, 'session'),
    tmpDir,
    downloadMedia: async () => Buffer.from('fake-jpeg-bytes'),
  });

  const out1 = listener.processUpsert({
    messages: [{
      key: { remoteJid: wlGroup, participant: '628111@s.whatsapp.net', id: 'img-false', fromMe: false },
      pushName: 'Koor',
      messageTimestamp: 1796300200,
      message: { imageMessage: { mimetype: 'image/jpeg', caption: 'jadwal kuliah', fileLength: 15 } },
    }],
  });
  const res1 = await out1.mediaPromise;
  assert.deepEqual(res1, [false]);
  assert.deepEqual(fs.readdirSync(tmpDir), []);

  mode = 'throw';
  const out2 = listener.processUpsert({
    messages: [{
      key: { remoteJid: wlGroup, participant: '628111@s.whatsapp.net', id: 'img-throw', fromMe: false },
      pushName: 'Koor',
      messageTimestamp: 1796300210,
      message: { imageMessage: { mimetype: 'image/jpeg', caption: 'jadwal praktikum', fileLength: 15 } },
    }],
  });
  const res2 = await out2.mediaPromise;
  assert.deepEqual(res2, [false]);
  assert.deepEqual(fs.readdirSync(tmpDir), []);
});

test('reconnect clears pending reconnectTimer and mediaDownloader uses current activeSock.updateMediaMessage', async (t) => {
  const { EventEmitter } = await import('node:events');
  const { dir, defer } = makeTempDir(t);
  const store = new PersonalWaStore(path.join(dir, 'personal_wa.db'));
  defer(() => store.close());

  const wlGroup = '1203630111222@g.us';
  const tmpDir = path.join(dir, 'tmp');
  store.addWhitelist(wlGroup, 'Grup Kuliah', 'kuliah');

  const socks = [];
  const reuploadRequestsSeen = [];
  const scheduledCallbacks = [];
  const clearedIds = [];
  let nextTimerId = 100;

  const origSetTimeout = globalThis.setTimeout;
  const origClearTimeout = globalThis.clearTimeout;
  t.mock.method(globalThis, 'setTimeout', (fn, delay, ...args) => {
    if (delay === 5000) {
      const id = nextTimerId++;
      scheduledCallbacks.push({ id, fn });
      return id;
    }
    return origSetTimeout(fn, delay, ...args);
  });
  t.mock.method(globalThis, 'clearTimeout', (id) => {
    if (typeof id === 'number' && id >= 100) {
      clearedIds.push(id);
      return;
    }
    return origClearTimeout(id);
  });

  const fakeBaileys = {
    DisconnectReason: { loggedOut: 401 },
    useMultiFileAuthState: async () => ({ state: { creds: { registered: true } }, saveCreds: async () => {} }),
    fetchLatestWaWebVersion: async () => ({ version: [2, 3000, 1] }),
    downloadMediaMessage: async (msg, type, opts, ctx) => {
      reuploadRequestsSeen.push(ctx?.reuploadRequest);
      return Buffer.from('downloaded-image');
    },
    makeWASocket: () => {
      const ev = new EventEmitter();
      const idx = socks.length + 1;
      const sock = {
        ev,
        updateMediaMessage: async () => `reupload-${idx}`,
        end: () => {},
      };
      socks.push(sock);
      return sock;
    },
  };

  const listener = createPersonalWaListener({
    store,
    sessionDir: path.join(dir, 'session'),
    tmpDir,
    baileysModule: fakeBaileys,
  });
  defer(() => listener.stop());

  await listener.start();
  assert.equal(socks.length, 1);

  // Rapid duplicate close events must clear the prior reconnectTimer before scheduling a new one
  socks[0].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { message: 'drop-1' } } });
  socks[0].ev.emit('connection.update', { connection: 'close', lastDisconnect: { error: { message: 'drop-2' } } });
  assert.equal(scheduledCallbacks.length, 2);
  assert.deepEqual(clearedIds, [scheduledCallbacks[0].id]);

  // Trigger the active reconnect timer -> creates sock2 as activeSock
  scheduledCallbacks[1].fn();
  await new Promise((resolve) => origSetTimeout(resolve, 20));
  assert.equal(socks.length, 2);

  // Media download after reconnect must reference sock2.updateMediaMessage dynamically
  const outcome = listener.processUpsert({
    messages: [{
      key: { remoteJid: wlGroup, participant: '628111@s.whatsapp.net', id: 'img-reconn', fromMe: false },
      pushName: 'Dosen',
      messageTimestamp: 1796300300,
      message: { imageMessage: { mimetype: 'image/jpeg', caption: 'jadwal ujian', fileLength: 16 } },
    }],
  });
  await outcome.mediaPromise;
  assert.equal(reuploadRequestsSeen.length, 1);
  assert.equal(reuploadRequestsSeen[0], socks[1].updateMediaMessage);
});

test('installBaileysQueueResilience acks CB:status without double-binding and drains offline_batch >100', async () => {
  const { EventEmitter } = await import('node:events');

  // 1. Binds CB:status when none exists, calls sendMessageAck, and drains >100 offline batches until CB:ib,,offline
  const ws = new EventEmitter();
  ws.isOpen = true;
  const acked = [];
  const sentNodes = [];
  const endHandlers = [];
  const logs = [];
  const sock = {
    ws,
    sendMessageAck: async (node) => { acked.push(node); },
    sendNode: async (node) => { sentNodes.push(node); },
    registerSocketEndHandler: (fn) => { endHandlers.push(fn); },
  };

  const cleanup = installBaileysQueueResilience(sock, {
    logger: { log: (m) => logs.push(m), warn: () => {} },
    batchIntervalMs: 60_000,
  });
  assert.equal(ws.listenerCount('CB:status'), 1);

  const statusNode = {
    tag: 'status',
    attrs: { id: 'ST-1', from: 'status@broadcast', participant: '111@lid', type: 'media' },
  };
  ws.emit('CB:status', statusNode);
  await new Promise((r) => setTimeout(r, 10));
  assert.deepEqual(acked, [statusNode]);

  ws.emit('CB:ib,,offline_preview', { tag: 'ib', attrs: {} });
  for (let i = 0; i < 100; i += 1) {
    ws.emit('frame', { tag: 'message', attrs: { id: `m-${i}`, offline: String(i) } });
  }
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(sentNodes.length, 1);
  assert.deepEqual(sentNodes[0], {
    tag: 'ib',
    attrs: {},
    content: [{ tag: 'offline_batch', attrs: { count: '100' } }],
  });

  // Complete offline catch-up: further offline frames must not trigger extra batches
  ws.emit('CB:ib,,offline', { tag: 'ib', attrs: {}, content: [{ tag: 'offline', attrs: { count: '215' } }] });
  for (let i = 0; i < 100; i += 1) {
    ws.emit('frame', { tag: 'message', attrs: { id: `m2-${i}`, offline: String(i) } });
  }
  await new Promise((r) => setTimeout(r, 10));
  assert.equal(sentNodes.length, 1);
  assert.ok(logs.some((l) => l.includes('215 items')));

  cleanup();
  assert.equal(ws.listenerCount('CB:status'), 0);
  assert.equal(ws.listenerCount('frame'), 0);
  assert.equal(endHandlers.length, 1);

  // 2. Does not double-bind CB:status if upstream Baileys already registered one
  const ws2 = new EventEmitter();
  ws2.on('CB:status', () => {});
  const cleanup2 = installBaileysQueueResilience({ ws: ws2, sendMessageAck: async () => {} });
  assert.equal(ws2.listenerCount('CB:status'), 1);
  cleanup2();
  assert.equal(ws2.listenerCount('CB:status'), 1);
});

test('LID-aliased whitelisted DM canonicalizes stored chat_id to whitelist.chat_id for messages and media', async (t) => {
  const { dir, defer } = makeTempDir(t);
  const store = new PersonalWaStore(path.join(dir, 'personal_wa.db'));
  defer(() => store.close());

  const sessionDir = path.join(dir, 'session');
  const tmpDir = path.join(dir, 'tmp');
  fs.mkdirSync(sessionDir, { recursive: true });
  const phone = '6281234567890';
  const lid = '123456789012345';
  fs.writeFileSync(path.join(sessionDir, `lid-mapping-${phone}.json`), JSON.stringify(lid));
  fs.writeFileSync(path.join(sessionDir, `lid-mapping-${lid}_reverse.json`), JSON.stringify(phone));

  const canonicalChatId = `${phone}@s.whatsapp.net`;
  store.addWhitelist(canonicalChatId, 'Dosen PA', 'dosen');

  const listener = createPersonalWaListener({
    store,
    sessionDir,
    tmpDir,
    downloadMedia: async () => Buffer.from('fake-jpeg-bytes'),
  });

  const outcome = listener.processUpsert({
    messages: [{
      key: { remoteJid: `${lid}@lid`, id: 'lid-dm-1', fromMe: false },
      pushName: 'Dosen PA',
      messageTimestamp: 1796300300,
      message: { imageMessage: { mimetype: 'image/jpeg', caption: 'jadwal bimbingan besok', fileLength: 15 } },
    }],
  });
  await outcome.mediaPromise;
  assert.equal(outcome.storedCount, 1);

  const joined = store.db.prepare(
    'SELECT m.chat_id, m.message_id FROM messages m JOIN whitelist w ON w.chat_id = m.chat_id WHERE w.enabled = 1'
  ).all();
  assert.equal(joined.length, 1);
  assert.equal(joined[0].chat_id, canonicalChatId);

  const queued = store.db.prepare(
    'SELECT q.chat_id FROM media_queue q JOIN whitelist w ON w.chat_id = q.chat_id WHERE w.enabled = 1'
  ).all();
  assert.equal(queued.length, 1);
  assert.equal(queued[0].chat_id, canonicalChatId);
});
