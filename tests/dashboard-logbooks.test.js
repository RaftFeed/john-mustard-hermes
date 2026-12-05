import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { Storage } from "../src/db.js";
import { createDashboard } from "../src/dashboard/index.js";
import { createLogbook, createPhotoDraft, updateLogbook } from "../src/logbook.js";

test("Dashboard logbooks: owner-only read access, separate links and accurate draft counts without entry contents", async t => {
  const store = new Storage(":memory:");
  const password = "dashboard-logbook-test-only";
  const dashboard = createDashboard(store, { password });
  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://127.0.0.1");
    if (url.pathname === "/dashboard" || url.pathname.startsWith("/dashboard/")) {
      await dashboard(req, res, url);
      return;
    }
    res.writeHead(404);
    res.end();
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  t.after(() => { server.closeAllConnections(); server.close(); store.db.close(); });
  const origin = `http://127.0.0.1:${server.address().port}`;
  let cookie = "", csrf = "";
  const request = async (resource, method = "GET", body) => {
    const response = await fetch(`${origin}/dashboard/api/${resource}`, {
      method, headers: { Origin: origin, Cookie: cookie, "X-CSRF-Token": csrf, "Content-Type": "application/json" },
      ...(body === undefined ? {} : { body: JSON.stringify(body) })
    });
    return { response, data: await response.json() };
  };
  assert.equal((await request("logbooks")).response.status, 401);
  const login = await request("login", "POST", { password });
  cookie = login.response.headers.get("set-cookie").split(";")[0]; csrf = login.data.csrf;
  const id = createPhotoDraft(store, { vaultId: 1, source: "complete" });
  updateLogbook(store, id, { tanggal: "28/10/2026", mulai: "08:00", selesai: "10:00", keterangan: "Private entry must not be returned", tipe: "offline", lokasi: "IPB", berita: "kegiatan" });
  createPhotoDraft(store, { vaultId: 1, source: "draft-1" });
  const second = createLogbook(store, "Magang");
  createPhotoDraft(store, { vaultId: 2, source: "draft-2" });
  store.db.prepare("UPDATE logbook_books SET spreadsheet_id = ? WHERE id = ?").run("file-one", 1);
  store.db.prepare("UPDATE logbook_books SET spreadsheet_id = ? WHERE id = ?").run("file-two", second.id);
  store.setSetting("logbook_synced_at", "2026-10-28T05:30:00Z");
  const result = await request("logbooks");
  assert.equal(result.response.status, 200);
  assert.deepEqual(result.data.books.map(({ entries, complete, drafts }) => ({ entries, complete, drafts })), [
    { entries: 2, complete: 1, drafts: 1 }, { entries: 1, complete: 0, drafts: 1 }
  ]);
  assert.equal(result.data.books[1].active, true);
  assert.equal(result.data.books[0].active, false);
  assert.equal(result.data.books[0].spreadsheet_url, "https://docs.google.com/spreadsheets/d/file-one/edit");
  assert.equal(result.data.books[1].spreadsheet_url, "https://docs.google.com/spreadsheets/d/file-two/edit");
  assert.equal(result.data.sync.synced_at, Date.parse("2026-10-28T05:30:00Z"));
  assert.equal(result.data.sync.pending, true);
  assert.ok(!JSON.stringify(result.data).includes("Private entry"));
  assert.equal((await request("logbooks", "POST", {})).response.status, 405);
  store.db.prepare("UPDATE logbook_books SET spreadsheet_id = ? WHERE id = ?").run("invalid/id", second.id);
  assert.equal((await request("logbooks")).data.books[1].spreadsheet_url, null);
});
