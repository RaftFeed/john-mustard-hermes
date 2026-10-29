import { randomUUID, createHash } from "node:crypto";
import { isOwner } from "./db.js";
import { redactSecrets } from "./llm/guards.js";

const runtimes = new WeakMap();
export function ownerSessionKey(store, chatId, suffix = "") {
  return createHash("sha256").update(`john-owner:${chatId}:${suffix || store?.getSetting?.("agent.session", "main") || "main"}`).digest("hex");
}
function database(store) {
  store.db.exec(`CREATE TABLE IF NOT EXISTS agent_jobs (
    id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, prompt TEXT NOT NULL, kind TEXT NOT NULL,
    status TEXT NOT NULL, cron TEXT, due_at INTEGER NOT NULL, lease_until INTEGER NOT NULL DEFAULT 0,
    turns INTEGER NOT NULL DEFAULT 0, max_turns INTEGER NOT NULL, report TEXT NOT NULL DEFAULT '',
    notify INTEGER NOT NULL DEFAULT 1, last_slot TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL)`);
  return store.db;
}
function fieldMatches(value, field, min, max) {
  return field.split(",").map(part => {
    const match = part.match(/^(\*|\d+(?:-\d+)?)(?:\/(\d+))?$/);
    if (!match) throw new Error("Cron numerik lima kolom diperlukan (WIB).");
    const [lo, hi] = match[1] === "*" ? [min, max] : match[1].split("-").map(Number);
    const upper = hi ?? (match[2] ? max : lo), step = Number(match[2] || 1);
    if (lo < min || upper > max || lo > upper || step < 1) throw new Error("Rentang cron tidak valid.");
    return value >= lo && value <= upper && (value - lo) % step === 0;
  }).some(Boolean);
}
export function cronMatches(cron, now) {
  const fields = String(cron).trim().split(/\s+/);
  if (fields.length !== 5) throw new Error("Cron memerlukan lima kolom: menit jam tanggal bulan hari (WIB).");
  const d = new Date(now + 7 * 3600_000);
  const values = [d.getUTCMinutes(), d.getUTCHours(), d.getUTCDate(), d.getUTCMonth() + 1, d.getUTCDay()];
  const ranges = [[0,59],[0,23],[1,31],[1,12],[0,6]];
  const matches = fields.map((f,i) => fieldMatches(values[i], f, ...ranges[i]));
  // Standard cron: restricted day-of-month and day-of-week are alternatives.
  const day = !fields[2].startsWith("*") && !fields[4].startsWith("*") ? matches[2] || matches[4] : matches[2] && matches[4];
  return matches[0] && matches[1] && day && matches[3];
}
export function manageAgentJobs(store, args, { chatId, senderNumber = "", agentJobId = null } = {}) {
  if (String(chatId).endsWith("@g.us") || !isOwner(chatId, senderNumber)) throw new Error("Agent jobs khusus DM owner.");
  const db = database(store), now = Date.now(), action = args.action || "list";
  if (action === "new-session") {
    if (agentJobId) throw new Error("Job tidak boleh mengganti sesi chat owner.");
    db.exec("BEGIN IMMEDIATE");
    try {
      const afterId = db.prepare("SELECT COALESCE(MAX(id),0) AS after_id FROM chat_history").get().after_id;
      store.setSetting("agent.history.afterId", String(afterId));
      store.setSetting("agent.session", randomUUID());
      db.exec("COMMIT");
    } catch (error) { db.exec("ROLLBACK"); throw error; }
    return { success: true, message: "Sesi baru aktif; sesi lama tetap dapat dicari." };
  }
  if (["start", "goal", "schedule"].includes(action)) {
    if (agentJobId) throw new Error("Job tidak boleh membuat job lain.");
    const prompt = redactSecrets(String(args.prompt || "").trim());
    if (!prompt || prompt.length > 12000) throw new Error("Instruksi job diperlukan (maksimal 12000 karakter).");
    if (db.prepare("SELECT count(*) AS n FROM agent_jobs WHERE status IN ('queued','recovering','running','paused')").get().n >= 50) throw new Error("Maksimal 50 job aktif.");
    const cron = action === "schedule" ? String(args.cron || "").trim() : null;
    if (cron) cronMatches(cron, now);
    if (action === "schedule" && !cron) throw new Error("Jadwal cron WIB diperlukan.");
    const id = randomUUID().slice(0,8);
    db.prepare("INSERT INTO agent_jobs(id,chat_id,prompt,kind,status,cron,due_at,max_turns,notify,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)")
      .run(id, chatId, prompt, action, "queued", cron, now, Math.max(1, Math.min(12, Math.floor(Number(args.maxTurns) || (action === "goal" ? 3 : 1)))), args.notify === false ? 0 : 1, now);
    return { success: true, job: db.prepare("SELECT * FROM agent_jobs WHERE id=?").get(id) };
  }
  if (action === "list") return { jobs: db.prepare("SELECT id,kind,status,cron,turns,max_turns,substr(report,1,300) AS report FROM agent_jobs WHERE chat_id=? ORDER BY created_at DESC LIMIT 30").all(chatId) };
  const id = String(args.id || agentJobId || "");
  const job = db.prepare("SELECT * FROM agent_jobs WHERE id=? AND chat_id=?").get(id,chatId);
  if (!job) throw new Error("Job tidak ditemukan.");
  if (agentJobId && id !== agentJobId) throw new Error("Job hanya boleh mengubah dirinya sendiri.");
  if (action === "status") return { job };
  if (agentJobId && ["paused", "cancelled"].includes(job.status)) throw new Error("Job sudah dihentikan.");
  if (action === "complete") {
    db.prepare("UPDATE agent_jobs SET status='done',report=?,lease_until=0 WHERE id=?").run(redactSecrets(String(args.report || "Selesai")).slice(0,12000),id);
  } else if (["pause","cancel","resume"].includes(action)) {
    const status = {pause:"paused",cancel:"cancelled",resume:"queued"}[action];
    if (action === "resume" && runtimes.get(store)?.active?.id === id) throw new Error("Tunggu worker sebelumnya berhenti sebelum resume.");
    db.prepare("UPDATE agent_jobs SET status=?,due_at=?,lease_until=0 WHERE id=?").run(status,now,id);
    if (action !== "resume") runtimes.get(store)?.active?.id === id && runtimes.get(store).active.controller.abort();
  } else throw new Error("Aksi job tidak dikenal.");
  return { success:true, job:db.prepare("SELECT * FROM agent_jobs WHERE id=?").get(id) };
}
export function configureAgentJobs(store, execute, notify) {
  database(store);
  runtimes.set(store,{execute,active:null,notify:async(...args)=>{
    try { await notify?.(...args); } catch { console.warn("[AgentJobs] Notification failed"); }
  }});
}
export function tickAgentJobs(store, now = Date.now()) {
  const runtime = runtimes.get(store);
  if (!runtime || runtime.active) return;
  const db = database(store);
  db.prepare("UPDATE agent_jobs SET status='recovering',report='Worker terputus. Periksa status tool dan workspace sebelum melanjutkan.' WHERE status='running' AND lease_until<?").run(now);
  const slot = String(Math.floor(now / 60000));
  const job = db.prepare("SELECT * FROM agent_jobs WHERE status IN ('queued','recovering') AND due_at<=? ORDER BY due_at LIMIT 50").all(now)
    .find(j => j.status === "recovering" || !j.cron || j.last_slot !== slot && cronMatches(j.cron,now));
  if (!job) return;
  if (!db.prepare("UPDATE agent_jobs SET status='running',lease_until=?,last_slot=? WHERE id=? AND status IN ('queued','recovering')").run(now+660000,slot,job.id).changes) return;
  const controller = new AbortController();
  runtime.active = {id:job.id,controller};
  const instruction = `BACKGROUND JOB ${job.id}, turn ${job.turns+1}/${job.max_turns}.\n${job.prompt}\nPrevious report: ${job.report}\nPeriksa workspace/git dan hasil sebelumnya sebelum mengulang aksi. Jangan membuat job baru atau mengirim pesan ke orang lain. Untuk goal yang selesai, panggil manageAgentJobs action complete dengan report terverifikasi. Laporan akhir harus menyebut hasil dan kendala.`;
  Promise.resolve().then(() => runtime.execute(instruction,{chatId:job.chat_id,agentJobId:job.id,sessionKey:ownerSessionKey(store,job.chat_id,job.id),signal:controller.signal}))
    .then(async result => {
      const current = db.prepare("SELECT * FROM agent_jobs WHERE id=?").get(job.id);
      if (["paused","cancelled"].includes(current.status)) return;
      const report = redactSecrets(String(current.status === "done" ? current.report : result?.reply || result?.text || result || "Tidak ada laporan.")).slice(0,12000);
      const turns = job.turns+1;
      const status = job.cron ? "queued" : current.status === "done" || job.kind !== "goal" ? "done" : turns < job.max_turns ? "queued" : "needs_attention";
      db.prepare("UPDATE agent_jobs SET status=?,turns=?,report=?,lease_until=0,due_at=? WHERE id=?")
        .run(status,job.cron ? 0 : turns,report,Date.now()+15000,job.id);
      if (job.notify && (status !== "queued" || job.cron)) await runtime.notify?.(job.chat_id,`Agent #${job.id}: ${status}\n${report}`);
    }).catch(async error => {
      const current = db.prepare("SELECT status FROM agent_jobs WHERE id=?").get(job.id);
      if (["paused","cancelled"].includes(current.status)) return;
      const busy = error.failureCode === "BRIDGE_BUSY";
      db.prepare("UPDATE agent_jobs SET status=?,report=?,lease_until=0,due_at=? WHERE id=?")
        .run(busy ? "recovering" : "needs_attention",busy ? "Menunggu slot worker." : "Turn terputus; periksa workspace sebelum resume.",Date.now()+15000,job.id);
      if (!busy && job.notify) await runtime.notify?.(job.chat_id,`Agent #${job.id} perlu diperiksa. Gunakan #agent status ${job.id}.`);
    }).catch(() => console.warn("[AgentJobs] Notification failed")).finally(() => { runtime.active=null; });
}
