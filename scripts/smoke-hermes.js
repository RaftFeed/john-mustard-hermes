// Optional upstream integration smoke test; no real provider or WhatsApp account.
// Usage: node scripts/smoke-hermes.js <Hermes Python executable>
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { createServer } from "../src/server.js";
import { Storage } from "../src/db.js";
import { processChat } from "../src/llm/engine.js";

const python = process.argv[2];
if (!python) throw new Error("Supply the Python 3.14 interpreter with pinned Hermes installed");
const external = python === "--external";
if(external && (!process.env.HERMES_CHAT_KEY || !process.env.HERMES_CHAT_URL || !process.env.SMOKE_CALLBACK_PORT))throw new Error("External smoke requires HERMES_CHAT_URL, HERMES_CHAT_KEY and SMOKE_CALLBACK_PORT");
const store = new Storage(":memory:");
const callback = createServer(() => {}, { store });
await new Promise(resolve => callback.listen(external ? Number(process.env.SMOKE_CALLBACK_PORT) : 0, "127.0.0.1", resolve));
const callbackUrl = `http://127.0.0.1:${callback.address().port}`;
const key = external ? process.env.HERMES_CHAT_KEY : randomBytes(32).toString("hex");
const bridge = external ? null : spawn(python, ["hermes_bridge/server.py"], { env: { ...process.env,
  HERMES_CHAT_KEY: key, JOHN_CALLBACK_URL: callbackUrl,
  HERMES_BRIDGE_HOST: "127.0.0.1", HERMES_BRIDGE_PORT: "0", PYTHONUTF8: "1" },
  stdio: ["ignore", "pipe", "inherit"], windowsHide: true });
try {
  const port = external ? new URL(process.env.HERMES_CHAT_URL).port : await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("Bridge startup timed out")), 15000);
    let data = "";
    bridge.stdout.on("data", chunk => {
      data += chunk;
      if (data.includes("\n")) {
        clearTimeout(timer);
        try { resolve(JSON.parse(data.split("\n")[0]).port); } catch (error) { reject(error); }
      }
    });
    bridge.once("error", error => { clearTimeout(timer); reject(error); });
    bridge.once("exit", code => { clearTimeout(timer); reject(new Error(`Bridge exited: ${code}`)); });
  });
  Object.assign(process.env, { CHAT_ENGINE: "hermes", HERMES_CHAT_URL: external ? process.env.HERMES_CHAT_URL : `http://127.0.0.1:${port}`,
    HERMES_CHAT_KEY: key, JOHN_CALLBACK_URL: callbackUrl });
  let calls = 0;
  const reply = await processChat({ execute: async request => {
    calls++;
    // This is the actual Hermes -> John provider callback, replacing only the model.
    if (calls === 1) return { candidates: [{ content: { role: "model", parts: [
      { functionCall: { name: "mcp__john__addTodo", args: { task: "Native Hermes smoke" } } }
    ] } }] };
    return { candidates: [{ content: { role: "model", parts: [{ text: "Udah dicatet." }] } }] };
  } }, "tambah tugas Native Hermes smoke", { store, chatId: "100@g.us", senderNumber: "628999999999", cascade: ["native-smoke"] });
  assert.equal(store.getTodos("100@g.us", true).length, 1, "Hermes must actually call John's MCP tool");
  assert.match(reply, /Native Hermes smoke/);
  assert.ok(calls >= 2, "Hermes must receive the MCP result and finish its loop");
  console.log(`Native Hermes smoke passed: ${calls} provider callbacks, one verified mutation.`);
} finally {
  if (bridge && process.platform === "win32") spawnSync("taskkill", ["/PID", String(bridge.pid), "/T", "/F"], { stdio: "ignore", windowsHide: true });
  else bridge?.kill();
  callback.closeAllConnections(); callback.close(); store.db.close();
}
