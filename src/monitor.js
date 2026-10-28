import { randomUUID } from "node:crypto";
import { redactSecrets } from "./llm/guards.js";

const active = new Map();
const initialized = new WeakSet();
export function initMonitor(store) {
  if (!store?.db || initialized.has(store.db)) return;
  store.db.exec(`CREATE TABLE IF NOT EXISTS dashboard_runs (
    id TEXT PRIMARY KEY, chat_id TEXT, started_at INTEGER, duration_ms INTEGER,
    engine TEXT, status TEXT, prompt TEXT, tools TEXT, error TEXT
  )`);
  try { store.db.exec("ALTER TABLE dashboard_runs ADD COLUMN tool_details TEXT DEFAULT '[]'"); } catch {}
  initialized.add(store.db);
}
export function activeRuns() { return [...active.values()].map(r => ({ ...r, tools: [...r.tools] })); }
export function beginRun(store, text, options, engine) {
  const id = randomUUID(), started = Date.now();
  const row = { id, chat_id: options.chatId || "", started_at: started, engine, tools: [], tool_details: [],
    prompt: redactSecrets(String(text || (options.audio ? "[Voice note]" : "[Media]"))).slice(0, 500) };
  if (active.size >= 200) active.delete(active.keys().next().value);
  active.set(id, row);
  return { tool(name) { row.tools.push(name); }, result(result) { row.tool_details.push(result); }, finish(error = null) {
    active.delete(id);
    try {
      initMonitor(store);
      store?.db?.prepare("INSERT INTO dashboard_runs(id,chat_id,started_at,duration_ms,engine,status,prompt,tools,error,tool_details) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)").run(
        id, row.chat_id, started, Date.now() - started, engine, error ? "error" : row.tool_details.some(t => t.success === false) ? "warning" : "success",
        row.prompt, JSON.stringify(row.tools), error ? redactSecrets(String((error.failureCode ? error.failureCode + ": " : "") + (error.message || "Turn failed"))).slice(0, 300) : "", JSON.stringify(row.tool_details));
      store?.db?.prepare("DELETE FROM dashboard_runs WHERE id IN (SELECT id FROM dashboard_runs ORDER BY started_at DESC LIMIT -1 OFFSET 2000)").run();
    } catch { /* Monitoring must never interrupt a WhatsApp turn. */ }
  } };
}
