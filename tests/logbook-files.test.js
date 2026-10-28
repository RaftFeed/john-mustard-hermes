import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { Storage } from "../src/db.js";
import { createLogbook, selectLogbook, activeLogbook, syncLogbook, logbookStatus, initLogbook } from "../src/logbook.js";
import { sheetsToken, ensureBookSpreadsheet, writeSheet } from "../src/google-sheets.js";

function env(t, name, value) {
  const prior = process.env[name];
  process.env[name] = value;
  t.after(() => { if (prior === undefined) delete process.env[name]; else process.env[name] = prior; });
}

test("Logbook files: each book keeps its own spreadsheet and returns the active book link", async t => {
  const store = new Storage(":memory:"); t.after(() => store.db.close());
  env(t, "LOGBOOK_FOLDER_ID", "folder-123");
  createLogbook(store, "Magang"); selectLogbook(store, 1);
  let creates = 0;
  const writes = [];
  const options = {
    provisioner: async (book, config) => { creates++; assert.equal(config.folderId, "folder-123"); return `book-file-${book.id}`; },
    writer: async (_values, config) => { writes.push(config.spreadsheetId); return `url-${config.spreadsheetId}`; }
  };
  let result = await syncLogbook(store, options);
  assert.equal(result.url, "https://docs.google.com/spreadsheets/d/book-file-1/edit");
  assert.equal(activeLogbook(store).spreadsheet_id, "book-file-1");
  assert.deepEqual(writes, ["book-file-1", "book-file-2"]);
  selectLogbook(store, 2);
  assert.ok(logbookStatus(store).includes("/book-file-2/edit"));
  result = await syncLogbook(store, options);
  assert.ok(result.url.includes("/book-file-2/edit"));
  assert.equal(creates, 2, "retry must reuse persisted file IDs");
});

test("Logbook files: failed value write retains the newly created file ID for retry", async t => {
  const store = new Storage(":memory:"); t.after(() => store.db.close());
  env(t, "LOGBOOK_FOLDER_ID", "folder-123");
  let creates = 0;
  const provisioner = async () => { creates++; return "persisted-file"; };
  const failed = await syncLogbook(store, { provisioner, writer: async () => { throw new Error("offline"); } });
  assert.equal(failed.synced, false);
  assert.equal(activeLogbook(store).spreadsheet_id, "persisted-file");
  await syncLogbook(store, { provisioner, writer: async () => "url" });
  assert.equal(creates, 1);
});

test("Logbook files: migration preserves existing books and entries", t => {
  const store = new Storage(":memory:"); t.after(() => store.db.close());
  store.db.exec("DROP TABLE logbook_books; CREATE TABLE logbook_books(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)");
  store.db.prepare("INSERT INTO logbook_books(id,name) VALUES (?,?)").run(4, "Existing");
  initLogbook(store.db);
  const row = store.db.prepare("SELECT * FROM logbook_books WHERE id = ?").get(4);
  assert.equal(row.name, "Existing");
  assert.equal(row.spreadsheet_id, "");
});

test("Google Drive: discovers retry-created files before creating another spreadsheet", async () => {
  const requests = [];
  const options = { folderId: "parent", bookKey: "instance:7", tokenProvider: async () => "token",
    fetcher: async (url, request) => { requests.push({ url, request }); return { ok: true, json: async () => ({ files: [{ id: "existing-file" }] }) }; }
  };
  assert.equal(await ensureBookSpreadsheet({ name: "Riset" }, options), "existing-file");
  assert.equal(requests.length, 1);
  assert.ok(decodeURIComponent(requests[0].url).includes("appProperties"));
  assert.equal(await ensureBookSpreadsheet({ spreadsheet_id: "saved-file" }, { fetcher: () => { throw new Error("must not fetch"); } }), "saved-file");
});

test("Google Drive: creates one spreadsheet file inside the configured folder", async () => {
  const calls = [];
  const id = await ensureBookSpreadsheet({ name: "Magang" }, { folderId: "parent", bookKey: "instance:2", tokenProvider: async () => "token",
    fetcher: async (url, request) => { calls.push({ url, request }); return { ok: true, json: async () => calls.length === 1 ? { files: [] } : { id: "new-file" } }; }
  });
  assert.equal(id, "new-file");
  const body = JSON.parse(calls[1].request.body);
  assert.deepEqual(body.parents, ["parent"]);
  assert.equal(body.mimeType, "application/vnd.google-apps.spreadsheet");
  assert.equal(body.appProperties.johnLogbook, "instance:2");
});

test("Google OAuth: refreshes user credentials without a service-account signature", async t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "logbook-oauth-test-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const filename = path.join(dir, "credentials.json");
  fs.writeFileSync(filename, JSON.stringify({ type: "authorized_user", client_id: "client", client_secret: "secret", refresh_token: "refresh" }));
  env(t, "LOGBOOK_GOOGLE_CREDENTIALS", filename);
  const token = await sheetsToken(async (url, options) => {
    assert.equal(url, "https://oauth2.googleapis.com/token");
    assert.equal(options.body.get("grant_type"), "refresh_token");
    assert.equal(options.body.get("refresh_token"), "refresh");
    assert.equal(options.redirect, "error");
    return { ok: true, json: async () => ({ access_token: "access" }) };
  });
  assert.equal(token, "access");
});

test("Google Sheets: explicit file ID overrides the old shared destination and uses the first tab", async t => {
  env(t, "LOGBOOK_SHEET_ID", "old-shared-file");
  const urls = [];
  await writeSheet([["header"]], { spreadsheetId: "own-file", tab: null, tokenProvider: async () => "token",
    fetcher: async (url) => { urls.push(url); return { ok: true, json: async () => ({ sheets: [{ properties: { title: "Sheet1", sheetId: 0, gridProperties: { rowCount: 1000, columnCount: 26 } } }] }) }; }
  });
  assert.equal(urls.length, 2);
  assert.ok(urls.every(url => url.includes("/own-file")));
  assert.ok(decodeURIComponent(urls[1]).includes("'Sheet1'!A1:J1"));
});
