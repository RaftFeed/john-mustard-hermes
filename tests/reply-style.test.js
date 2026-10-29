import test from "node:test";
import assert from "node:assert/strict";
import { Storage, OWNER_PHONE } from "../src/db.js";
import { logbookStatus } from "../src/logbook.js";
import { parseFastCommand, executeFastCommand } from "../src/commands.js";
import { executeTool } from "../src/llm/tools.js";
import { processChat } from "./helpers/hermes.js";

test("Reply style: logbook status uses WIB date/time with no unsolicited usage footer", t => {
  const store = new Storage(":memory:");
  t.after(() => store.db.close());
  store.setSetting("logbook_synced_at", "2026-10-28T05:37:23.440Z");
  const status = logbookStatus(store);
  assert.ok(status.includes("Sync terakhir: 28/10/2026 12:37 WIB"));
  assert.ok(status.includes("Foto otomatis ke logbook: nonaktif"));
  assert.ok(!status.includes("T05:"));
  assert.ok(!status.includes("#logbook new"));
  assert.ok(!status.includes("Koreksi:"));
});

test("Reply style: creation and selection preserve explicit photo mode; tutorials require help", async t => {
  const store = new Storage(":memory:");
  t.after(() => store.db.close());
  const sheetId = process.env.LOGBOOK_SHEET_ID;
  delete process.env.LOGBOOK_SHEET_ID;
  t.after(() => { if (sheetId !== undefined) process.env.LOGBOOK_SHEET_ID = sheetId; });
  const ctx = { store, chatId: `${OWNER_PHONE}@c.us`, senderNumber: OWNER_PHONE, isOwner: true };
  const created = await executeFastCommand(parseFastCommand("#logbook new Skripsi"), ctx);
  assert.notEqual(store.getSetting("logbook_enabled"), "1");
  assert.ok(!created.includes("Foto berikutnya"));
  assert.ok(!(await executeFastCommand(parseFastCommand("#logbook books"), ctx)).includes("#logbook use"));
  await executeFastCommand(parseFastCommand("#logbook on"), ctx);
  await executeFastCommand(parseFastCommand("#logbook use 1"), ctx);
  assert.equal(store.getSetting("logbook_enabled"), "1");
  await executeFastCommand(parseFastCommand("#logbook off"), ctx);
  await executeTool("manageLogbook", { action: "new", name: "Magang" }, ctx);
  assert.equal(store.getSetting("logbook_enabled"), "0");
  const help = await executeFastCommand(parseFastCommand("#logbook help"), ctx);
  assert.ok(help.includes("Panduan logbook"));
  assert.ok(help.includes("#logbook new"));
  const naturalHelp = await executeTool("manageLogbook", { action: "help" }, { ...ctx, userText: "tutorial logbook" });
  assert.equal(naturalHelp.formattedList, help);
});

test("Reply style: regular task confirmations and daily status omit tutorials, explicit help remains", async t => {
  const store = new Storage(":memory:");
  t.after(() => store.db.close());
  const ctx = { store, chatId: "user-style", isOwner: true, showUsageTips: false };
  const id = store.addTodo(ctx.chatId, "Tulis laporan");
  const completed = await executeFastCommand({ type: "done", id, rawId: true, target: "todo" }, ctx);
  assert.ok(completed.includes("selesai"));
  assert.ok(!completed.includes("Ketik"));
  const cleared = await executeFastCommand({ type: "clearDone" }, ctx);
  assert.ok(cleared.includes("Berhasil menghapus"));
  assert.ok(!cleared.includes("#undo"));
  assert.ok(!(await executeFastCommand({ type: "daily" }, ctx)).includes("Format:"));
  assert.ok((await executeFastCommand({ type: "help" }, ctx)).includes("#undo"));
});

test("Reply style: every LLM turn receives on-demand-only tutorial guidance", async t => {
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  let payload;
  globalThis.fetch = async (_url, options) => {
    payload = JSON.parse(options.body);
    return { ok: true, status: 200, json: async () => ({ candidates: [{ content: { parts: [{ text: "Status aman." }] } }] }) };
  };
  await processChat({ execute: async fn => fn("test-key") }, "cek status tugas", {
    store: { getPerson: () => null, getRecentChatHistory: () => [], getUserTonePreference: () => null },
    chatId: "user-style"
  });
  const system = payload.systemInstruction.parts[0].text;
  assert.ok(system.includes("Untuk SEMUA fitur"));
  assert.ok(system.includes("HANYA ditampilkan jika pengguna meminta"));
});
