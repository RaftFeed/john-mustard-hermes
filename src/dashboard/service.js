import fs from "node:fs";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { OWNER_PHONE, normalizePhone } from "../db.js";
import { initLogbook, logbookDashboard } from "../logbook.js";
import { redactSecrets } from "../llm/guards.js";
import { activeRuns, initMonitor } from "../monitor.js";

const BUILT_IN_TOOLS = [
  { name: "john_tasks", description: "Kelola tugas/to-do dan deadline (WIB)." },
  { name: "john_agenda", description: "Kelola jadwal acara dan pengingat WhatsApp." },
  { name: "john_notes", description: "Simpan dan baca catatan tetap terstruktur." },
  { name: "john_contacts", description: "Kelola daftar kontak dan relasi (owner DM)." },
  { name: "john_vault", description: "Simpan, cari, dan ambil berkas di vault pribadi." },
  { name: "john_logbook", description: "Catat, perbarui, dan sinkronkan logbook & keuangan ke Sheets." },
  { name: "john_briefing", description: "Atur dan cek status briefing harian owner (07:00 WIB)." },
  { name: "john_heartbeat", description: "Kelola loop kesadaran proaktif dan jam senyap owner." },
  { name: "john_reflection", description: "Jalankan dan pantau konsolidasi memori malam." },
  { name: "john_evolve", description: "Kelola proposal inti beku, draft skill, komitmen, dan review mingguan." },
  { name: "john_personal_wa", description: "Kelola whitelist, triase, konfirmasi, dan undo WA #1 read-only." },
  { name: "john_tag_members", description: "Mention anggota grup WhatsApp secara native." },
  { name: "john_runtime", description: "Inspeksi status runtime dan rilis aktif John native." },
  { name: "john_workflow", description: "Delegasi tugas rekayasa terisolasi untuk owner DM." },
  { name: "john_attached_video", description: "Analisis video/GIF WhatsApp terlampir atau terbaru." },
];
import { activePrompt, configuredMcp, validateMcp, probeMcp, hash } from "./config.js";
import { serializeSkillToMarkdown, recordSkillVersion, writeSkillToDisk, deleteSkillFromDisk, readSkillRegistry,
  listSkillVersions, rollbackSkill, listSkillProposals, approveSkillProposal, rejectSkillProposal } from "../skills_sync.js";

export class DashboardError extends Error { constructor(message, status = 400) { super(message); this.status = status; } }
function text(value, label, max = 2000, optional = false) {
  if (optional && (value === undefined || value === null || value === "")) return "";
  if (typeof value !== "string" || !value.trim() || value.length > max) throw new DashboardError(`${label} wajib diisi, maksimal ${max} karakter.`);
  return value.trim();
}
function scope(value) { const v = text(value, "Pemilik", 100); if (!/^[a-zA-Z0-9_@.+-]+$/.test(v)) throw new DashboardError("Pemilik tidak valid."); return v; }
function date(value, optional = true) {
  if ((value === "" || value === null || value === undefined) && optional) return null;
  const n = typeof value === "number" ? value : Date.parse(value);
  if (!Number.isFinite(n) || n < 0) throw new DashboardError("Tanggal tidak valid.");
  return n;
}
function skillName(value) { if (typeof value !== "string" || !/^[a-z0-9][a-z0-9_-]{0,79}$/.test(value)) throw new DashboardError("Nama skill: huruf kecil, angka, underscore, atau tanda minus."); return value; }
const categories = ["documents", "receipts", "id_cards", "media"];
const recurrenceOptions = [null, "daily", "weekly", "every_6h", "every_12h"];

function loadIdentityMaps(sessionDir) {
  const lidToPhone = new Map();
  const phoneToLids = new Map();
  const cacheNames = new Map();
  if (!sessionDir || !fs.existsSync(sessionDir)) return { lidToPhone, phoneToLids, cacheNames };
  const readDigits = file => {
    try {
      const raw = JSON.parse(fs.readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
      if (typeof raw !== "string") return "";
      const match = /^(\d+)(?:@(?:s\.whatsapp\.net|c\.us|lid))?$/.exec(raw.trim());
      return match ? match[1] : "";
    } catch { return ""; }
  };
  let entries = [];
  try { entries = fs.readdirSync(sessionDir); } catch { entries = []; }
  for (const name of entries) {
    const m = /^lid-mapping-(\d+)\.json$/.exec(name);
    if (!m) continue;
    const phone = m[1];
    const lid = readDigits(path.join(sessionDir, name));
    if (!lid) continue;
    const reverse = readDigits(path.join(sessionDir, `lid-mapping-${lid}_reverse.json`));
    if (reverse === phone) {
      lidToPhone.set(lid, phone);
      if (!phoneToLids.has(phone)) phoneToLids.set(phone, new Set());
      phoneToLids.get(phone).add(lid);
    }
  }
  try {
    const cache = JSON.parse(fs.readFileSync(path.join(sessionDir, "john-contacts-cache.json"), "utf8"));
    if (cache && typeof cache === "object") {
      for (const [key, val] of Object.entries(cache)) {
        const display = typeof val === "string" ? val : (val?.name || val?.notify || val?.verifiedName || "");
        if (display && String(display).trim()) cacheNames.set(key, String(display).trim());
      }
    }
  } catch { /* Optional bridge cache */ }
  return { lidToPhone, phoneToLids, cacheNames };
}
function loadGroupNames(db) {
  const names = new Map();
  try {
    for (const row of db.prepare("SELECT key, value FROM bot_settings WHERE key LIKE 'group_ctx:%'").all()) {
      const chatId = row.key.slice("group_ctx:".length);
      try {
        const parsed = JSON.parse(row.value || "{}");
        if (parsed.group_name && String(parsed.group_name).trim()) names.set(chatId, String(parsed.group_name).trim());
      } catch { /* ignore malformed group ctx */ }
    }
  } catch { /* ignore missing table */ }
  return names;
}
export function createDashboardService(store, { root = process.cwd(), skillsDir = process.env.SKILLS_DIR || path.join(root, "skills"), sessionDir = process.env.JOHN_WHATSAPP_SESSION || "" } = {}) {
  const db = store.db;
  initLogbook(db);
  const setSetting=(key,value)=>db.prepare("INSERT INTO bot_settings(key,value,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at").run(key,String(value),Date.now());
  initMonitor(store);
  db.exec(`CREATE TABLE IF NOT EXISTS dashboard_versions (id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL, content TEXT NOT NULL, created_at INTEGER NOT NULL, label TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS dashboard_audit (id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp INTEGER NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL, scope TEXT NOT NULL)`);
  const audit = (action, target = "", owner = "global") => db.prepare("INSERT INTO dashboard_audit(timestamp,action,target,scope) VALUES(?,?,?,?)").run(Date.now(), action, String(target), owner);
  const versions = kind => db.prepare("SELECT id,created_at,label FROM dashboard_versions WHERE kind=? ORDER BY id DESC LIMIT 100").all(kind);
  function revision(kind, content, label) { db.prepare("INSERT INTO dashboard_versions(kind,content,created_at,label) VALUES(?,?,?,?)").run(kind, content, Date.now(), label); }
  function currentMcp() { const servers = configuredMcp(store); return { servers, revision: hash(JSON.stringify(servers)), history: versions("mcp"), probes: JSON.parse(store.getSetting("dashboard.mcp.probes", "{}")), runtime:JSON.parse(store.getSetting("dashboard.mcp.runtime","{}")) }; }
  function owned(table, id, owner) {
    const allowed = ["todos", "reminders", "notes", "vault_files"];
    if (!allowed.includes(table)) throw new DashboardError("Resource tidak valid.");
    const row = db.prepare(`SELECT * FROM ${table} WHERE id=?`).get(Number(id));
    const key = table === "vault_files" ? "owner_id" : "chat_id";
    if (!row || row[key] !== owner || row.deleted_at) throw new DashboardError("Item tidak ditemukan pada pemilik tersebut.", 404);
    return row;
  }
  function list(table, params, fields = "*") {
    const owner = table === "vault_files" && params.get("scope") ? normalizePhone(params.get("scope")) : params.get("scope") || "";
    const key = table === "vault_files" ? "owner_id" : "chat_id";
    const conditions = ["1=1"], args = [];
    if (owner) {
      if (table !== "vault_files" && /^\d+$/.test(owner)) {
        const { phoneToLids } = loadIdentityMaps(sessionDir);
        const candidates = [owner, `${owner}@c.us`, `${owner}@s.whatsapp.net`];
        for (const lid of phoneToLids.get(owner) || []) candidates.push(`${lid}@lid`, lid);
        conditions.push(`${key} IN (${candidates.map(() => "?").join(",")})`);
        args.push(...candidates);
      } else { conditions.push(`${key}=?`); args.push(owner); }
    }
    if (table !== "notes") conditions.push(params.get("archived")==="true"?"deleted_at IS NOT NULL":"deleted_at IS NULL");
    return db.prepare(`SELECT ${fields} FROM ${table} WHERE ${conditions.join(" AND ")} ORDER BY id DESC LIMIT 500`).all(...args);
  }
  function checkedConflict(expected, actual) { if (expected !== actual) throw new DashboardError("Data berubah sejak dibuka. Muat ulang sebelum menyimpan.", 409); }
  async function handle(method, resource, id, body, params) {
    if (method === "GET") {
      if (resource === "overview") {
        const count = sql => db.prepare(sql).get().n;
        return { engine: "hermes", uptime: process.uptime(), memory: process.memoryUsage().rss,
          active: activeRuns(), pending: count("SELECT count(*) n FROM todos WHERE done=0 AND deleted_at IS NULL"),
          reminders: count("SELECT count(*) n FROM reminders WHERE status='pending' AND deleted_at IS NULL"),
          errors: count("SELECT count(*) n FROM dashboard_runs WHERE status='error' AND started_at > strftime('%s','now')*1000-86400000"),
          skills: store.getSkills().length, knowledge: count("SELECT count(*) n FROM notes"), vault: count("SELECT count(*) n FROM vault_files WHERE deleted_at IS NULL"),
          next: db.prepare("SELECT id,chat_id,message,remind_at,task_type FROM reminders WHERE status='pending' AND deleted_at IS NULL ORDER BY remind_at LIMIT 6").all(),
          recent: db.prepare("SELECT * FROM dashboard_runs ORDER BY started_at DESC LIMIT 8").all(),
          services: [ { name: "John", status: "running", detail: "HTTP server dan SQLite tersedia" },
            { name: "Hermes chat", status: process.env.HERMES_CHAT_URL && process.env.HERMES_CHAT_KEY ? "configured" : "unconfigured", detail: "Status konfigurasi; gunakan tes runtime untuk mengecek koneksi" },
            { name: "Scheduler", status: "managed", detail: "Menggunakan scheduler John yang sama" } ],
          demo: process.env.DASHBOARD_DEMO === "true", now: Date.now() };
      }
      if (resource === "scopes") {
        const rows = db.prepare("SELECT chat_id scope FROM todos UNION SELECT chat_id FROM reminders UNION SELECT chat_id FROM notes UNION SELECT owner_id FROM vault_files").all();
        const contacts = store.listPersons();
        const { lidToPhone, phoneToLids, cacheNames } = loadIdentityMaps(sessionDir);
        const groupNames = loadGroupNames(db);
        const canonical = value => {
          const v = String(value || "").trim();
          if (/^\d+(?:@(?:c\.us|s\.whatsapp\.net))?$/.test(v)) return normalizePhone(v);
          const lidMatch = /^(\d+)@lid$/.exec(v);
          if (lidMatch && lidToPhone.has(lidMatch[1])) return normalizePhone(lidToPhone.get(lidMatch[1]));
          return v;
        };
        const contactByPhone = new Map();
        for (const c of contacts) {
          if (c.phone) contactByPhone.set(normalizePhone(c.phone), c.name);
        }
        const rawScopes = [
          ...(process.env.DASHBOARD_DEMO === "true" ? [] : [OWNER_PHONE]),
          ...contacts.map(c => c.phone).filter(Boolean),
          ...rows.map(r => r.scope).filter(Boolean),
        ];
        const all = new Set(rawScopes.map(canonical).filter(Boolean));
        return [...all].map(value => {
          const group = value.endsWith("@g.us");
          const bare = value.replace(/@.*$/, "");
          const aliases = /^\d+$/.test(value)
            ? [value, `${value}@c.us`, `${value}@s.whatsapp.net`, ...[...(phoneToLids.get(value) || [])].map(l => `${l}@lid`)]
            : [value];
          const label = contactByPhone.get(value)
            || groupNames.get(value)
            || cacheNames.get(value)
            || cacheNames.get(bare)
            || (group ? "Grup " + value.split("@")[0].slice(-6) : value);
          return { value, group, label, aliases };
        });
      }
      if (resource === "todos") return list("todos", params);
      if (resource === "logbooks") return logbookDashboard(store);
      if (resource === "agenda") return list("reminders", params);
      if (resource === "notes") return list("notes", params);
      if (resource === "vault") return list("vault_files", params, "id,owner_id,filename,category,mimetype,filesize,summary,created_at");
      if (resource === "vault-archive") {params.set("archived","true");return list("vault_files",params,"id,owner_id,filename,category,filesize,deleted_at");}
      if (resource === "contacts") return store.listPersons();
      if (resource === "skills") {
        if(id)return {skill:store.getSkill(skillName(id)),versions:listSkillVersions(id,{skillsDir})};
        const active=store.getSkills().map(s=>({...s,revision:hash(JSON.stringify(s))}));
        return [...active,...Object.keys(readSkillRegistry(skillsDir)).filter(name=>!active.some(s=>s.name===name)).map(name=>({name,archived:true,description:"Skill diarsipkan. Buka versi untuk memulihkan."}))];
      }
      if (resource === "skill-version") {
        const name=skillName(id),version=Number(params.get("version"));
        if(!Number.isInteger(version)||version<1)throw new DashboardError("Versi tidak valid.");
        const file=path.join(skillsDir,name,".versions",`v${String(version).padStart(3,"0")}.md`);
        if(!fs.existsSync(file))throw new DashboardError("Versi tidak ditemukan.",404);
        return {content:fs.readFileSync(file,"utf8")};
      }
      if (resource === "proposals") {
        const result=listSkillProposals({ proposalsDir: path.join(skillsDir, ".proposals") });
        return {...result,pending:result.pending.map(p=>({name:p.name,description:p.description,content:fs.readFileSync(p.path,"utf8")})),approved:result.approved.map(p=>({name:p.name})),rejected:result.rejected.map(p=>({name:p.name}))};
      }
      if (resource === "prompt") return { ...activePrompt(store, root), draft: store.getSetting("dashboard.prompt.draft", ""), history: versions("prompt") };
      if (resource === "version") {
        const row = db.prepare("SELECT * FROM dashboard_versions WHERE id=?").get(Number(id));
        if (!row) throw new DashboardError("Versi tidak ditemukan.", 404);
        return row;
      }
      if (resource === "mcp") return { ...currentMcp(), builtIn: BUILT_IN_TOOLS };
      if (resource === "activity") return { active: activeRuns(), runs: db.prepare("SELECT * FROM dashboard_runs WHERE (?='' OR chat_id=? OR chat_id=?) ORDER BY started_at DESC LIMIT 200").all(params.get("scope") || "", params.get("scope") || "", (params.get("scope") || "")+"@c.us"),
        legacy: db.prepare("SELECT id,timestamp,prompt,tools_used,status,error_msg FROM usage_logs ORDER BY id DESC LIMIT 100").all().map(r => ({ ...r, prompt: redactSecrets(r.prompt).slice(0,500), error_msg: redactSecrets(r.error_msg || "").slice(0,300) })),
        audit: db.prepare("SELECT * FROM dashboard_audit ORDER BY id DESC LIMIT 100").all() };
      if (resource === "runtime") return { engine: "hermes", hermesConfigured: Boolean(process.env.HERMES_CHAT_URL && process.env.HERMES_CHAT_KEY), node: process.version, uptime: process.uptime(), memory: process.memoryUsage().rss, selfUpdate: process.env.ENABLE_SELF_UPDATE === "true", journal: db.prepare("PRAGMA journal_mode").get().journal_mode };
      throw new DashboardError("Resource tidak ditemukan.", 404);
    }
    if (resource === "logbooks") throw new DashboardError("Logbook di dashboard hanya dapat dibaca.", 405);
    if (resource === "todos") {
      const owner = scope(body.scope);
      if (method === "POST") {
        const newId = store.addTodo(owner, text(body.task,"Tugas",1000), date(body.deadline), text(body.tag,"Tag",100,true), body.category === "routine" ? "routine" : "work", text(body.assignee,"Penanggung jawab",100,true), text(body.description,"Deskripsi",10000,true));
        audit("todo.created", newId, owner); return { id: newId };
      }
      owned("todos", id, owner);
      if (method === "DELETE") store.deleteTodo(Number(id), owner, { rawId: true });
      else if (body.action === "complete") store.completeTodo(Number(id), owner, { rawId: true });
      else if (body.action === "reopen") store.uncompleteTodo(Number(id), owner, { rawId: true });
      else store.updateTodo(Number(id), owner, { task: text(body.task,"Tugas",1000), deadline: date(body.deadline), tag: text(body.tag,"Tag",100,true), category: body.category === "routine" ? "routine" : "work", assignee: text(body.assignee,"Penanggung jawab",100,true), description: text(body.description,"Deskripsi",10000,true) }, { rawId: true });
      audit(`todo.${method === "DELETE" ? "deleted" : body.action || "updated"}`, id, owner); return { ok: true };
    }
    if (resource === "agenda") {
      const owner = scope(body.scope);
      if (method === "DELETE") { const row=owned("reminders",id,owner);if(row.status==='processing')throw new DashboardError("Pengingat sedang diproses. Coba setelah selesai.",409); store.deleteReminder(owner, Number(id), { rawId: true }); }
      else {
        if (!recurrenceOptions.includes(body.recurrence || null)) throw new DashboardError("Pengulangan tidak valid.");
        const message = text(body.message,"Judul",2000), remindAt = date(body.remind_at, false), taskType = body.task_type === "event" ? "event" : "reminder", eventAt = taskType === "event" ? date(body.event_at, false) : null;
        if (eventAt && remindAt > eventAt) throw new DashboardError("Pengingat harus sebelum atau saat acara.");
        if (method === "POST") id = store.addReminder(owner,message,remindAt,body.recurrence || null,taskType,eventAt);
        else { const row=owned("reminders",id,owner);if(row.status==='processing')throw new DashboardError("Pengingat sedang diproses.",409);if(body.rearm&&remindAt<=Date.now())throw new DashboardError("Waktu pengingat ulang harus di masa depan."); store.updateReminder(owner,Number(id),{message,remindAt,recurrence:body.recurrence || null,taskType,eventAt},{rawId:true});if(body.rearm)db.prepare("UPDATE reminders SET status='pending' WHERE id=?").run(Number(id)); }
      }
      audit(`agenda.${method === "DELETE" ? "deleted" : method === "POST" ? "created" : "updated"}`,id,owner); return { ok:true,id };
    }
    if (resource === "notes") {
      const owner = scope(body.scope);
      if (method === "DELETE") { const row = owned("notes",id,owner); db.prepare("DELETE FROM notes WHERE id=? AND chat_id=? AND key=?").run(row.id,owner,row.key); }
      else {
        const key = text(body.key,"Nama catatan",120).toLowerCase(), content = text(body.content,"Isi catatan",200000);
        if (method !== "POST") { const row = owned("notes",id,owner); if (row.key !== key) throw new DashboardError("Nama catatan aktif tidak dapat diganti; buat catatan baru."); }
        else if (db.prepare("SELECT id FROM notes WHERE chat_id=? AND key=?").get(owner,key)) throw new DashboardError("Nama catatan sudah ada.",409);
        store.saveNote(owner,key,content);
      }
      audit(`note.${method === "DELETE" ? "deleted" : "saved"}`,id || body.key,owner); return {ok:true};
    }
    if (resource === "vault") {
      const owner = normalizePhone(scope(body.scope));
      if(String(body.scope).endsWith("@g.us"))throw new DashboardError("Dokumen vault harus dimiliki pengguna pribadi.");
      if (method === "POST") {
        const filename = text(body.filename,"Nama berkas",180).replace(/[\\/\x00-\x1f]/g,"_");
        if (!categories.includes(body.category)) throw new DashboardError("Kategori berkas tidak valid.");
        if (typeof body.base64 !== "string" || !/^[A-Za-z0-9+/]*={0,2}$/.test(body.base64)) throw new DashboardError("Isi berkas tidak valid.");
        const buffer = Buffer.from(body.base64,"base64");
        if (!buffer.length || buffer.length > 6*1024*1024) throw new DashboardError("Berkas harus berukuran 1 byte sampai 6 MB.");
        const folder = path.join(root,"vault",body.category); fs.mkdirSync(folder,{recursive:true});
        if(!fs.realpathSync(folder).startsWith(fs.realpathSync(path.join(root,"vault"))+path.sep))throw new DashboardError("Folder berkas tidak aman.",403);
        const types={'.pdf':'application/pdf','.txt':'text/plain','.md':'text/markdown','.csv':'text/csv','.json':'application/json','.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document','.xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','.pptx':'application/vnd.openxmlformats-officedocument.presentationml.presentation'};
        const extension=path.extname(filename).toLowerCase(),mimetype=types[extension] || "application/octet-stream";
        const file = path.join(folder,randomUUID()+(types[extension]?extension:".bin")); fs.writeFileSync(file,buffer,{flag:"wx"});
        try { id=store.saveVaultFile({ownerId:owner,filename,category:body.category,filepath:file,mimetype,filesize:buffer.length,summary:text(body.summary,"Ringkasan",10000,true)}); }
        catch(error){fs.unlinkSync(file);throw error;}
      } else {
        if(body.action==='restore') {
          const row=db.prepare("SELECT owner_id FROM vault_files WHERE id=? AND deleted_at IS NOT NULL").get(Number(id));
          if(!row || row.owner_id!==owner)throw new DashboardError("Arsip tidak ditemukan pada pemilik tersebut.",404);
          db.prepare("UPDATE vault_files SET deleted_at=NULL WHERE id=?").run(Number(id));audit("vault.restored",id,owner);return {ok:true};
        }
        owned("vault_files",id,owner);
        if (method === "DELETE") db.prepare("UPDATE vault_files SET deleted_at=? WHERE id=?").run(Date.now(),Number(id));
        else {
          if (!categories.includes(body.category)) throw new DashboardError("Kategori tidak valid.");
          db.prepare("UPDATE vault_files SET filename=?,category=?,summary=? WHERE id=?").run(text(body.filename,"Nama berkas",180),body.category,text(body.summary,"Ringkasan",10000,true),Number(id));
        }
      }
      audit(`vault.${method === "DELETE" ? "archived" : "saved"}`,id,owner); return {ok:true,id};
    }
    if (resource === "contacts") {
      const name=text(body.name,"Nama",100),existing=db.prepare("SELECT name FROM contacts WHERE name=? COLLATE NOCASE").get(name);
      if(method==="POST"&&existing)throw new DashboardError("Nama kontak sudah ada.",409);
      if(method!=="POST"&&!existing)throw new DashboardError("Kontak tidak ditemukan.",404);
      if(body.phone&&!/^\+?[0-9]{7,20}$/.test(body.phone))throw new DashboardError("Nomor kontak harus 7–20 digit, boleh diawali +.");
      if (method === "DELETE") store.deletePerson(text(body.name,"Nama",100));
      else if (method === "POST") store.addPerson({name:text(body.name,"Nama",100),phone:text(body.phone,"Nomor",30,true),role:text(body.role,"Peran",100,true),relationship:text(body.relationship,"Hubungan",100,true),notes:text(body.notes,"Catatan",2000,true)});
      else store.updatePerson(text(body.name,"Nama",100),{phone:text(body.phone,"Nomor",30,true),role:text(body.role,"Peran",100,true),relationship:text(body.relationship,"Hubungan",100,true),notes:text(body.notes,"Catatan",2000,true)});
      audit("contact.saved",body.name); return {ok:true};
    }
    if (resource === "skills") {
      const name = skillName(id || body.name);
      if (method === "DELETE") {
        const current=store.getSkill(name);if(!current)throw new DashboardError("Skill aktif tidak ditemukan.",404);
        recordSkillVersion(name,serializeSkillToMarkdown(current),{skillsDir,source:"before_archive"});
        store.deleteSkill(name,{skipDisk:true}); deleteSkillFromDisk(name,skillsDir);
      }
      else if (body.action === "rollback") {
        const version=Number(body.version); if(!Number.isInteger(version)||version<1)throw new DashboardError("Versi tidak valid.");
        const result=rollbackSkill(name,{toVersion:version,store,skillsDir}); if(result.error)throw new DashboardError(result.error);
      } else {
        const previous=store.getSkill(name);
        if(previous) checkedConflict(body.expected,hash(JSON.stringify(previous)));
        if(previous && readSkillRegistry(skillsDir)[name]?.sha256!==hash(serializeSkillToMarkdown(previous))) recordSkillVersion(name,serializeSkillToMarkdown(previous),{skillsDir,source:"baseline"});
        const skill=store.saveSkill(name,text(body.description,"Deskripsi",1000),text(body.content,"SOP",200000),{skipDisk:true});
        const standard=path.join(skillsDir,name,"SKILL.md");fs.mkdirSync(path.dirname(standard),{recursive:true});if(!fs.existsSync(standard))fs.writeFileSync(standard,"");
        writeSkillToDisk(skill,skillsDir); recordSkillVersion(name,serializeSkillToMarkdown(skill),{skillsDir,source:"dashboard"});
      }
      const flat=path.join(skillsDir,name+".md");if(method!=="DELETE"&&fs.existsSync(flat))fs.unlinkSync(flat);
      audit(`skill.${body.action || (method === "DELETE" ? "deleted" : "saved")}`,name); return {ok:true};
    }
    if (resource === "proposals") {
      const name=skillName(id); const proposalsDir=path.join(skillsDir,".proposals");
      if(!listSkillProposals({proposalsDir}).pending.some(p=>p.name===name))throw new DashboardError("Proposal tidak ditemukan.",404);
      const result=body.action==="approve" ? approveSkillProposal(name,{store,skillsDir,proposalsDir}) : rejectSkillProposal(name,{reason:text(body.reason,"Alasan",500,true)||"Rejected from dashboard",proposalsDir});
      if(result.error)throw new DashboardError(result.error);
      audit(`proposal.${body.action}`,name); return {ok:true};
    }
    if (resource === "prompt") {
      if(body.action==="draft"){setSetting("dashboard.prompt.draft",text(body.content,"Draft prompt",200000));audit("prompt.draft");return {ok:true};}
      const current=activePrompt(store,root); checkedConflict(body.expected,current.revision);
      let content;
      if(body.action==="rollback") {
        const v=db.prepare("SELECT content FROM dashboard_versions WHERE id=? AND kind='prompt'").get(Number(body.version));
        if(!v)throw new DashboardError("Versi prompt tidak ditemukan.",404); content=v.content;
      } else content=text(body.content,"System prompt",200000);
      db.exec("BEGIN IMMEDIATE");
      try {revision("prompt",current.content,"Sebelum perubahan"); setSetting("dashboard.prompt.active",content);setSetting("dashboard.prompt.draft","");audit(`prompt.${body.action || "activated"}`);db.exec("COMMIT");}catch(e){db.exec("ROLLBACK");throw e;}
      return {ok:true,revision:hash(content)};
    }
    if (resource === "mcp") {
      const current=currentMcp();
      if(body.action==="probe") {
        const server=current.servers.find(s=>s.name===body.name);if(!server)throw new DashboardError("Koneksi tidak ditemukan.",404);
        let result;
        try{result=await probeMcp(server);}catch{result={checkedAt:Date.now(),status:"error",error:"Koneksi gagal. Periksa URL, protokol, dan secret environment."};}
        const probes=JSON.parse(store.getSetting("dashboard.mcp.probes","{}"));probes[server.name]=result;setSetting("dashboard.mcp.probes",JSON.stringify(probes));audit("mcp.probed",server.name);return result;
      }
      checkedConflict(body.expected,current.revision);
      let servers=body.servers;
      if(body.action==="rollback") {const version=db.prepare("SELECT content FROM dashboard_versions WHERE id=? AND kind='mcp'").get(Number(body.version));if(!version)throw new DashboardError("Versi MCP tidak ditemukan.",404);servers=JSON.parse(version.content);}
      servers=await validateMcp(servers);
      // Validation may await DNS; check optimistic lock again before committing.
      checkedConflict(body.expected,currentMcp().revision);
      db.exec("BEGIN IMMEDIATE");try{revision("mcp",JSON.stringify(current.servers),"Sebelum perubahan");setSetting("dashboard.mcp.active",JSON.stringify(servers));setSetting("dashboard.mcp.probes","{}");audit("mcp.saved");db.exec("COMMIT");}catch(e){db.exec("ROLLBACK");throw e;}
      return {ok:true};
    }
    if(resource==="runtime") {
      if(body.engine !== "hermes")throw new DashboardError("John hanya menggunakan runtime Hermes.");
      if(body.engine==="hermes" && !(process.env.HERMES_CHAT_URL && process.env.HERMES_CHAT_KEY))throw new DashboardError("Bridge Hermes belum dikonfigurasi.");
      setSetting("dashboard.engine",body.engine);audit("engine.changed",body.engine);return {ok:true};
    }
    throw new DashboardError("Aksi tidak tersedia.",404);
  }
  function download(id) {
    const row=db.prepare("SELECT * FROM vault_files WHERE id=? AND deleted_at IS NULL").get(Number(id));
    if(!row || !fs.existsSync(row.filepath))throw new DashboardError("Berkas tidak tersedia.",404);
    const base=fs.realpathSync(path.join(root,"vault")), file=fs.realpathSync(row.filepath);
    if(!file.startsWith(base+path.sep))throw new DashboardError("Akses berkas ditolak.",403);
    return {file,name:row.filename};
  }
  return {handle,download};
}
