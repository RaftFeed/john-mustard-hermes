import { externalMcpForTurn } from "../dashboard/config.js";
import { mcpAccess } from "../mcp.js";

export const NATIVE_TOOL_NAMES = new Set(["terminal", "process_manage", "read_file", "write_file", "patch", "search_files", "todo_list", "skills_list", "skill_view", "skill_manage", "browser_exec", "delegate_task", "session_search", "memory"]);
export function nativeToolsEnabled(ownerDm) { return ownerDm && process.env.HERMES_NATIVE_TOOLS_ENABLED === "true"; }

export function chatEngine(store) {
  const configured = store?.getSetting?.("dashboard.engine", "") || process.env.CHAT_ENGINE;
  if (configured && configured !== "hermes" && store?.setSetting) {
    store.setSetting("dashboard.engine", "hermes");
    console.warn("[Hermes] Previous engine setting normalized to Hermes.");
  }
  return "hermes";
}

export async function runHermesChat({ systemPrompt, contents, execute, provider, allowTools, deadline, store, onExternalTool, ownerDm = false, declarations = null, sessionKey = null, signal = null }) {
  const bridge = process.env.HERMES_CHAT_URL;
  const apiKey = process.env.HERMES_CHAT_KEY;
  const callback = process.env.JOHN_CALLBACK_URL;
  if (!bridge || !apiKey || !callback) throw new Error("Hermes chat bridge is not configured");
  const externalServers = allowTools && ownerDm ? await externalMcpForTurn(store) : [];
  const native = allowTools && nativeToolsEnabled(ownerDm);
  const lease = mcpAccess.issue(execute, { ttlMs: Math.max(1, deadline - Date.now()), allowTools, provider, declarations });
  try {
    const messages = contents.map(c => ({ role: c.role === "model" ? "assistant" : "user",
      content: c.parts.map(p => p.text || "").join("\n") }));
    const response = await fetch(`${bridge.replace(/\/$/, "")}/turn`, {
      method: "POST", redirect: "error",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${apiKey}` },
      body: JSON.stringify({ system_prompt: systemPrompt, messages, native_tools: native, session_key: native ? sessionKey : undefined,
        external_servers: externalServers, callback_url: callback, turn_token: lease.token, timeout_seconds: Math.max(1, Math.floor((deadline - Date.now()) / 1000) - 2) }),
      signal: signal ? AbortSignal.any([signal, AbortSignal.timeout(Math.max(1, deadline - Date.now()))]) : AbortSignal.timeout(Math.max(1, deadline - Date.now()))
    });
    if (!response.ok) throw Object.assign(new Error("Hermes bridge rejected the turn"), { failureCode: response.status === 503 ? "BRIDGE_BUSY" : "BRIDGE_HTTP" });
    const result = await response.json();
    for(const tool of (result.external_tools || []).slice(0,100)) {
      if((native && NATIVE_TOOL_NAMES.has(tool.name)) || externalServers.some(s=>String(tool.name).startsWith(`mcp__${s.name}__`))) {
        onExternalTool?.({name:String(tool.name).slice(0,100),success:tool.success===true,durationMs:Math.max(0,Number(tool.durationMs)||0)});
      }
    }
    if (result.failed || !result.completed || typeof result.final_response !== "string" || !result.final_response.trim()) {
      const known = new Set(["WORKER_TIMEOUT", "WORKER_EXIT", "WORKER_OUTPUT", "WORKER_EXCEPTION", "AGENT_INCOMPLETE", "WORKSPACE_UNAVAILABLE"]);
      throw Object.assign(new Error("Hermes turn incomplete"), { failureCode: known.has(result.error_code) ? result.error_code : "AGENT_INCOMPLETE" });
    }
    return result.final_response;
  } catch (cause) {
    const error = new Error("Hermes belum menyelesaikan respons. Status aksi mungkin sudah berubah; periksa sebelum mengulang.");
    error.code = "HERMES_TURN_UNCERTAIN";
    error.failureCode = cause.failureCode || (cause.name === "TimeoutError" ? "BRIDGE_TIMEOUT" : "BRIDGE_UNAVAILABLE");
    console.warn(`[Hermes] turn failed code=${error.failureCode}`);
    throw error;
  } finally {
    if (native && signal?.aborted) {
      try { await fetch(`${bridge.replace(/\/$/, "")}/cancel`, {method:"POST",redirect:"error",
        headers:{"Content-Type":"application/json",Authorization:`Bearer ${apiKey}`},
        body:JSON.stringify({turn_token:lease.token}),signal:AbortSignal.timeout(10000)}); } catch {}
    }
    await lease.revoke();
  }
}
