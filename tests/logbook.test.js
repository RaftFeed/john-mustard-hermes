import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { gunzipSync } from "node:zlib";
import { generateKeyPairSync, verify } from "node:crypto";
import { Storage, OWNER_PHONE } from "../src/db.js";
import { activeLogbook, createLogbook, selectLogbook, listLogbooks, createPhotoDraft, updateLogbook, logbookRows, exportLogbook, syncLogbook, isLogbookOwner } from "../src/logbook.js";
import { wantsPhotoLogbook, processLogbookPhoto } from "../src/logbook-photo.js";
import { parseFastCommand, executeFastCommand } from "../src/commands.js";
import { executeTool } from "../src/llm/tools.js";
import { sheetsToken, writeSheet } from "../src/google-sheets.js";

function fixture(t) {
  const store = new Storage(":memory:");
  fs.mkdirSync(path.resolve("vault"), { recursive: true });
  const dir = fs.mkdtempSync(path.resolve("vault", "logbook-test-"));
  const file = path.join(dir, "proof.jpg");
  fs.writeFileSync(file, "image-proof");
  const vaultId = store.saveVaultFile({ ownerId: OWNER_PHONE, filename: "proof.jpg", category: "media", filepath: file, mimetype: "image/jpeg", filesize: 11, summary: "Bukti" });
  t.after(() => { store.db.close(); fs.rmSync(dir, { recursive: true, force: true }); });
  return { store, vaultId, file, dir };
}
function env(t, name, value) {
  const previous = process.env[name];
  if (value === undefined) delete process.env[name]; else process.env[name] = value;
  t.after(() => { if (previous === undefined) delete process.env[name]; else process.env[name] = previous; });
}
const complete = { tanggal: "28/10/2026", mulai: "08:00", selesai: "10:00", keterangan: 'Diskusi, "laporan"\nRevisi', tipe: "offline", lokasi: "IPB", berita: "kegiatan" };

test("Logbook: books isolate drafts, deduplicate retries and validate before writing", t => {
  const { store, vaultId } = fixture(t);
  const id = createPhotoDraft(store, { vaultId, source: "event" });
  assert.equal(createPhotoDraft(store, { vaultId, source: "event" }), id);
  assert.equal(logbookRows(store).length, 1);
  assert.equal(updateLogbook(store, id, { keterangan: "Diskusi" }).missing.length, 6);
  for (const patch of [{ tanggal: "31/02/2026" }, { mulai: "25:00" }, { tipe: "lain" }, { berita: "lain" }, { lokasi: 3 }, { mulai: "11:00", selesai: "10:00" }]) {
    assert.throws(() => updateLogbook(store, id, patch));
  }
  assert.equal(logbookRows(store)[0].tanggal, "");
  const second = createLogbook(store, "Magang");
  assert.equal(activeLogbook(store).name, "Magang");
  assert.equal(logbookRows(store).length, 0);
  assert.throws(() => updateLogbook(store, id, complete));
  assert.notEqual(createPhotoDraft(store, { vaultId, source: "event" }), id);
  assert.equal(createLogbook(store, "Magang").id, second.id);
  assert.equal(listLogbooks(store).length, 2);
  selectLogbook(store, 1);
  assert.equal(updateLogbook(store, id, complete).missing.length, 0);
});

test("Logbook: export contains exact CSV and real evidence, excludes drafts", t => {
  const { store, vaultId, dir } = fixture(t);
  const id = createPhotoDraft(store, { vaultId, source: "complete" });
  updateLogbook(store, id, complete);
  createPhotoDraft(store, { vaultId, source: "draft" });
  const target = path.join(dir, "output.tar.gz");
  assert.equal(exportLogbook(store, target), 1);
  const archive = gunzipSync(fs.readFileSync(target));
  const name = archive.subarray(0, 100).toString().replace(/\0.*$/s, "");
  assert.equal(name, "data.csv");
  const size = parseInt(archive.subarray(124, 136).toString(), 8);
  const csv = archive.subarray(512, 512 + size).toString();
  assert.ok(csv.startsWith("tanggal,mulai,selesai,keterangan,file,tipe,lokasi,berita\r\n"));
  assert.ok(csv.includes('"Diskusi, ""laporan""\nRevisi"'));
  const nextHeader = 512 + Math.ceil(size / 512) * 512;
  assert.ok(archive.subarray(nextHeader, nextHeader + 100).toString().startsWith(`files/${id}.jpg`));
  assert.equal(archive.subarray(nextHeader + 512, nextHeader + 523).toString(), "image-proof");
  const original = Buffer.from(archive.subarray(0, 512));
  const checksum = parseInt(original.subarray(148, 156).toString(), 8);
  original.fill(32, 148, 156);
  assert.equal(original.reduce((a, b) => a + b, 0), checksum);
});

test("Logbook: CSV neutralizes formulas and missing evidence aborts export", t => {
  const { store, vaultId, dir, file } = fixture(t);
  const id = createPhotoDraft(store, { vaultId, source: "formula" });
  updateLogbook(store, id, { ...complete, keterangan: '=HYPERLINK("evil")' });
  const target = path.join(dir, "output.tar.gz");
  exportLogbook(store, target);
  assert.ok(gunzipSync(fs.readFileSync(target)).toString().includes("'=HYPERLINK"));
  fs.unlinkSync(file);
  assert.throws(() => exportLogbook(store, target));
});

test("Logbook: sync retries idempotently per book and does not lose concurrent edits", async t => {
  const { store, vaultId } = fixture(t);
  env(t, "LOGBOOK_SHEET_ID", "test-sheet");
  const id = createPhotoDraft(store, { vaultId, source: "sync" });
  const failed = await syncLogbook(store, { writer: async () => { throw new Error("secret response"); } });
  assert.equal(failed.synced, false);
  assert.equal(store.getSetting("logbook_dirty"), "1");
  assert.ok(!store.getSetting("logbook_sync_error").includes("secret"));
  const calls = [];
  let result = await syncLogbook(store, { writer: async (values, options) => {
    calls.push({ values, options });
    updateLogbook(store, id, { keterangan: "Edit saat sync" });
    return "sheet-url";
  } });
  assert.equal(result.synced, false);
  assert.equal(store.getSetting("logbook_dirty"), "1");
  createLogbook(store, "Skripsi");
  result = await syncLogbook(store, { writer: async (values, options) => { calls.push({ values, options }); return "sheet-url"; } });
  assert.equal(result.synced, true);
  assert.equal(store.getSetting("logbook_dirty"), "0");
  assert.equal(calls.at(-1).options.tab, "Logbook 2 - Skripsi");
  assert.equal(calls[0].values[0].join(","), "tanggal,mulai,selesai,keterangan,file,tipe,lokasi,berita,id,status");
});

test("Logbook: commands and tool protect owner DM, including suffix impersonation", async t => {
  const { store } = fixture(t);
  env(t, "LOGBOOK_SHEET_ID", undefined);
  const owner = { store, chatId: `${OWNER_PHONE}@c.us`, senderNumber: OWNER_PHONE, isOwner: true };
  assert.equal(parseFastCommand("#logbook new Magang IPB").name, "Magang IPB");
  assert.ok((await executeFastCommand(parseFastCommand("#logbook new Magang IPB"), owner)).includes("Magang IPB"));
  assert.equal(activeLogbook(store).id, 2);
  await executeFastCommand(parseFastCommand("#logbook use 1"), owner);
  assert.equal(activeLogbook(store).id, 1);
  const stranger = "629999" + OWNER_PHONE.slice(-4);
  assert.equal(isLogbookOwner(`${stranger}@c.us`, OWNER_PHONE), false);
  assert.ok((await executeFastCommand(parseFastCommand("#logbook"), { ...owner, chatId: "123@g.us" })).includes("DM owner"));
  assert.ok((await executeTool("manageLogbook", { action: "books" }, { ...owner, chatId: `${stranger}@c.us`, senderNumber: stranger })).toolResult.error);
  const created = await executeTool("manageLogbook", { action: "new", name: "Riset" }, owner);
  assert.equal(created.toolResult.activeBook.name, "Riset");
});

test("Logbook: photo route persists draft before analysis, retries without duplicate and keeps data when AI fails", async t => {
  const { store, vaultId } = fixture(t);
  env(t, "LOGBOOK_SHEET_ID", undefined);
  const msg = { id: "message-1", from: `${OWNER_PHONE}@c.us`, senderNumber: OWNER_PHONE, mimetype: "image/jpeg", body: "logbook diskusi", mediaUrl: "media" };
  assert.equal(wantsPhotoLogbook(msg, store, true), true);
  assert.equal(wantsPhotoLogbook({ ...msg, isGroup: true }, store, true), false);
  assert.equal(wantsPhotoLogbook({ ...msg, isQuotedMedia: true }, store, true), false);
  assert.equal(wantsPhotoLogbook(msg, store, false), false);
  let ingestions = 0;
  const messages = [];
  const deps = {
    store, download: async () => Buffer.from("same photo"), ingest: async () => { ingestions++; return { id: vaultId }; },
    chat: async () => { assert.equal(logbookRows(store).length, 1); throw new Error("AI down"); },
    send: async (_chatId, text) => messages.push(text)
  };
  await processLogbookPhoto(msg, deps);
  await processLogbookPhoto(msg, deps);
  assert.equal(ingestions, 1);
  assert.equal(logbookRows(store).length, 1);
  assert.ok(messages[0].includes("Draft; lengkapi:"));
  assert.equal(logbookRows(store)[0].tanggal, "");
});

test("Google Sheets: service account JWT is correctly signed and scopes restricted", async t => {
  const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "logbook-auth-test-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const credentials = path.join(dir, "credentials.json");
  fs.writeFileSync(credentials, JSON.stringify({ client_email: "test@example.iam.gserviceaccount.com", private_key: privateKey.export({ type: "pkcs8", format: "pem" }) }));
  env(t, "LOGBOOK_GOOGLE_CREDENTIALS", credentials);
  const token = await sheetsToken(async (url, options) => {
    assert.equal(url, "https://oauth2.googleapis.com/token");
    assert.equal(options.redirect, "error");
    const assertion = options.body.get("assertion");
    const [head, body, signature] = assertion.split(".");
    assert.equal(verify("RSA-SHA256", Buffer.from(`${head}.${body}`), publicKey, Buffer.from(signature, "base64url")), true);
    assert.equal(JSON.parse(Buffer.from(body, "base64url")).scope, "https://www.googleapis.com/auth/spreadsheets");
    return { ok: true, json: async () => ({ access_token: "mock-token" }) };
  });
  assert.equal(token, "mock-token");
});

test("Google Sheets: creates missing book tab and writes RAW to fixed range for retry safety", async t => {
  env(t, "LOGBOOK_SHEET_ID", "test-sheet");
  const calls = [];
  const values = [["tanggal", "keterangan"], ["28/10/2026", "=formula"]];
  await writeSheet(values, { tab: "Logbook 2 - Riset", tokenProvider: async () => "mock-token", fetcher: async (url, options) => {
    calls.push({ url, options });
    return { ok: true, json: async () => ({ sheets: [] }) };
  } });
  assert.equal(calls.length, 3);
  assert.ok(calls[1].url.endsWith(":batchUpdate"));
  assert.equal(JSON.parse(calls[1].options.body).requests[0].addSheet.properties.title, "Logbook 2 - Riset");
  assert.ok(calls[2].url.includes("valueInputOption=RAW"));
  assert.equal(calls[2].options.method, "PUT");
  assert.deepEqual(JSON.parse(calls[2].options.body).values, values);
  assert.ok(!calls[2].url.includes(":append"));
});

test("Logbook: saves and recovers separate books across process restarts", t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "john-logbook-db-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const filename = path.join(dir, "bot.db");
  const first = new Storage(filename);
  const book = createLogbook(first, "Persisted");
  const id = createPhotoDraft(first, { vaultId: 1, source: "persistent-message" });
  updateLogbook(first, id, complete);
  first.db.close();
  const second = new Storage(filename);
  try {
    assert.equal(activeLogbook(second).id, book.id);
    assert.equal(logbookRows(second)[0].keterangan, complete.keterangan);
    assert.equal(second.getSetting("logbook_dirty"), "1");
    assert.equal(second.db.prepare("PRAGMA journal_mode").get().journal_mode, "wal");
  } finally { second.db.close(); }
});

test("Logbook: overlapping syncs use a single writer and preserve data on HTTP failure", async t => {
  const { store, vaultId } = fixture(t);
  env(t, "LOGBOOK_SHEET_ID", "test-sheet");
  createPhotoDraft(store, { vaultId, source: "sync-lock" });
  let release;
  const gate = new Promise(resolve => { release = resolve; });
  let writes = 0;
  const options = { writer: async () => { writes++; await gate; return "url"; } };
  const first = syncLogbook(store, options);
  const second = syncLogbook(store, options);
  assert.equal(writes, 1);
  release();
  const results = await Promise.all([first, second]);
  assert.ok(results.every(result => result.synced));
  assert.equal(writes, 1);
});

test("Google Sheets: expands existing tab, propagates HTTP failure without leaking response", async t => {
  env(t, "LOGBOOK_SHEET_ID", "test-sheet");
  const calls = [];
  await assert.rejects(writeSheet([["header"], ["row"]], {
    tab: "Existing", tokenProvider: async () => "token", fetcher: async (url, options) => {
      calls.push({ url, options });
      if (calls.length === 1) return { ok: true, json: async () => ({ sheets: [{ properties: { title: "Existing", sheetId: 42, gridProperties: { rowCount: 1, columnCount: 5 } } }] }) };
      if (calls.length === 2) return { ok: true };
      return { ok: false, status: 403, text: async () => "secret upstream response" };
    }
  }), /^Error: Google Sheets HTTP 403$/);
  assert.deepEqual(JSON.parse(calls[1].options.body).requests, [
    { appendDimension: { sheetId: 42, dimension: "ROWS", length: 1 } },
    { appendDimension: { sheetId: 42, dimension: "COLUMNS", length: 5 } }
  ]);
});
