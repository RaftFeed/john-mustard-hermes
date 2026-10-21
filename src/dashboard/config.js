import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { isSafeUrl } from "../llm/guards.js";

export const hash = text => createHash("sha256").update(text).digest("hex");
export function activePrompt(store, root = process.cwd()) {
  const override = store?.getSetting?.("dashboard.prompt.active", "");
  if (override) return { content: override, source: "Dashboard override", revision: hash(override) };
  for (const relative of ["config/system-prompt.md", "system-prompt.md"]) {
    const file = path.join(root, relative);
    if (fs.existsSync(file)) {
      const content = fs.readFileSync(file, "utf8");
      if (content) return { content, source: relative, revision: hash(content) };
    }
  }
  const content = "Kamu adalah John Mustard, asisten pribadi eksekutif berbasis WhatsApp.\nWaktu sekarang: {{CURRENT_TIME}}.";
  return { content, source: "Default", revision: hash(content) };
}
export function configuredMcp(store) {
  try { return JSON.parse(store?.getSetting?.("dashboard.mcp.active", "[]") || "[]"); }
  catch { return []; }
}
export async function validateMcp(servers) {
  if (!Array.isArray(servers) || servers.length > 12) throw new Error("Maksimal 12 koneksi MCP.");
  const names = new Set();
  const output = [];
  for (const server of servers) {
    if (!server || !/^[a-z][a-z0-9_]{0,30}$/.test(server.name) || server.name === "john" || names.has(server.name)) throw new Error("Nama MCP harus unik; nama john dicadangkan.");
    names.add(server.name);
    if(server.enabled!==undefined&&typeof server.enabled!=="boolean")throw new Error("Status aktif MCP harus boolean.");
    let url;
    try { url = new URL(server.url); } catch { throw new Error("URL MCP tidak valid."); }
    if (url.protocol !== "https:" || url.username || url.password || url.search || url.hash || !(await isSafeUrl(url.href))) throw new Error("MCP eksternal harus memakai HTTPS publik tanpa kredensial pada URL.");
    if (server.authEnv && !/^MCP_[A-Z0-9_]{1,80}$/.test(server.authEnv)) throw new Error("Secret MCP harus merujuk environment variable berawalan MCP_.");
    if(server.allowedTools!==undefined&&server.allowedTools!==null&&(!Array.isArray(server.allowedTools)||server.allowedTools.length>200||server.allowedTools.some(n=>typeof n!=="string"||!n||n.length>100)))throw new Error("Daftar tools MCP tidak valid.");
    output.push({ name: server.name, url: url.href, enabled: Boolean(server.enabled), authEnv: server.authEnv || "", allowedTools:server.allowedTools ?? null });
  }
  return output;
}
export async function externalMcpForTurn(store) {
  const servers=[],observed={};
  for(const configured of configuredMcp(store).filter(s=>s.enabled)) {
    try {
      const [s]=await validateMcp([configured]);
      if(s.authEnv&&!process.env[s.authEnv])throw new Error();
      servers.push({name:s.name,url:s.url,headers:s.authEnv?{Authorization:`Bearer ${process.env[s.authEnv]}`}:{},allowedTools:s.allowedTools});
      observed[s.name]={status:"eligible",checkedAt:Date.now()};
    } catch { observed[configured.name]={status:"unavailable",checkedAt:Date.now()}; }
  }
  store?.setSetting?.("dashboard.mcp.runtime",JSON.stringify(observed));
  return servers;
}
export async function probeMcp(server) {
  const [config] = await validateMcp([server]);
  if (config.authEnv && !process.env[config.authEnv]) throw new Error("Environment variable secret belum tersedia pada server John.");
  const headers = { "Content-Type": "application/json", Accept: "application/json, text/event-stream",
    ...(config.authEnv ? { Authorization: `Bearer ${process.env[config.authEnv]}` } : {}) };
  let session = "";
  async function rpc(method, params, id) {
    const response = await fetch(config.url, { method: "POST", redirect: "error", headers: { ...headers, ...(session ? { "Mcp-Session-Id": session } : {}) },
      body: JSON.stringify({ jsonrpc: "2.0", ...(id ? { id } : {}), method, params }), signal: AbortSignal.timeout(6000) });
    if (!response.ok) throw new Error(`MCP HTTP ${response.status}`);
    session = response.headers.get("mcp-session-id") || session;
    if (!id) { await response.body?.cancel(); return {}; }
    const reader = response.body.getReader(); let raw = "";
    try {
      while (raw.length < 512_000) {
        const { value, done } = await reader.read();
        if (done) break;
        raw += new TextDecoder().decode(value);
        if (response.headers.get("content-type")?.includes("text/event-stream")) {
          for (const line of raw.split("\n")) if (line.startsWith("data:")) {
            try { const item = JSON.parse(line.slice(5)); if (item.id === id) return item; } catch {}
          }
        }
      }
      if (raw.length >= 512_000) throw new Error("Respons MCP terlalu besar.");
      return JSON.parse(raw);
    } finally { await reader.cancel(); }
  }
  const init = await rpc("initialize", { protocolVersion: "2025-03-26", capabilities: {}, clientInfo: { name: "john-dashboard", version: "1" } }, 1);
  if (init.error) throw new Error("MCP menolak inisialisasi.");
  headers["MCP-Protocol-Version"] = init.result?.protocolVersion || "2025-03-26";
  await rpc("notifications/initialized", {}, null);
  const result = await rpc("tools/list", {}, 2);
  if (result.error || !Array.isArray(result.result?.tools)) throw new Error("Discovery tools MCP gagal.");
  return { checkedAt: Date.now(), status: "connected", tools: result.result.tools.slice(0, 200).map(t => ({ name: String(t.name).slice(0, 100), description: String(t.description || "").slice(0, 500) })) };
}
