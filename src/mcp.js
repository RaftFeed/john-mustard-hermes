import { randomBytes } from "node:crypto";
import { TOOLS } from "./llm/tools.js";

export function toJsonSchema(value) {
  if (Array.isArray(value)) return value.map(toJsonSchema);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value).map(([key, item]) => [key,
    key === "type" && typeof item === "string" ? item.toLowerCase() : toJsonSchema(item)
  ]));
}

// Bearers are issued by the trusted chat handler, never from model arguments.
export function createMcpAccess() {
  const turns = new Map();
  const sessions = new Map();
  function issue(execute, { ttlMs = 90_000, allowTools = true, provider = null, declarations = null } = {}) {
    const token = randomBytes(32).toString("hex");
    const entry = { execute, provider, expires: Date.now() + ttlMs, tail: Promise.resolve(), allowTools, declarations };
    turns.set(token, entry);
    return {
      token,
      async revoke() {
        turns.delete(token);
        for (const [id, session] of sessions) {
          if (session.token === token) { session.res.end(); sessions.delete(id); }
        }
        await entry.tail.catch(() => {});
      }
    };
  }
  async function handle(req, res, url) {
    const token = /^Bearer ([a-f0-9]{64})$/.exec(req.headers.authorization || "")?.[1];
    const entry = turns.get(token);
    const authenticated = entry && entry.expires > Date.now();
    const send = (status, body) => {
      res.writeHead(status, { "Content-Type": "application/json" });
      res.end(JSON.stringify(body));
    };
    if (req.method === "GET" && url.pathname === "/mcp/sse") {
      if (!authenticated) return send(401, { error: "Turn authorization required" });
      const id = randomBytes(16).toString("hex");
      sessions.set(id, { token, res });
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
      res.write(`event: endpoint\ndata: /mcp/message?sessionId=${id}\n\n`);
      req.on("close", () => sessions.delete(id));
      return;
    }
    if (req.method !== "POST") return send(405, { error: "Method not allowed" });
    const isProvider = url.pathname === "/hermes/provider/v1/chat/completions";
    if (isProvider && (!authenticated || !entry.provider)) return send(401, { error: "Turn authorization required" });
    let rpc;
    try {
      const chunks = [];
      let length = 0;
      for await (const chunk of req) {
        length += chunk.length;
        if (length > 1_048_576) return send(413, { error: "Request too large" });
        chunks.push(chunk);
      }
      rpc = JSON.parse(Buffer.concat(chunks).toString());
      if (!rpc || typeof rpc !== "object" || Array.isArray(rpc)) throw new Error();
    } catch {
      return send(400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "Invalid JSON-RPC request" } });
    }
    if (isProvider) {
      try {
        const completion = await entry.provider({ ...rpc, stream: false });
        if (!rpc.stream) return send(200, completion);
        // Hermes requests SSE even without a UI stream callback. Buffer the John
        // cascade result, then emit standard OpenAI chunks without a second call.
        res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" });
        const choice = completion.choices[0];
        const delta = { ...choice.message };
        if (delta.tool_calls) delta.tool_calls = delta.tool_calls.map((call, index) => ({ index, ...call }));
        const chunk = { id: completion.id, object: "chat.completion.chunk", created: Math.floor(Date.now() / 1000), model: completion.model };
        res.write(`data: ${JSON.stringify({ ...chunk, choices: [{ index: 0, delta, finish_reason: null }] })}\n\n`);
        res.write(`data: ${JSON.stringify({ ...chunk, choices: [{ index: 0, delta: {}, finish_reason: choice.finish_reason }], usage: completion.usage })}\n\n`);
        return res.end("data: [DONE]\n\n");
      }
      catch { return send(502, { error: { message: "John provider unavailable" } }); }
    }
    const { method, params, id = null } = rpc;
    // Public discovery keeps existing clients/self-tests working; it never grants execution.
    if (method === "tools/call" && !authenticated) return send(401, { error: "Turn authorization required" });
    const session = url.searchParams.get("sessionId");
    if (session && (!authenticated || sessions.get(session)?.token !== token)) {
      return send(403, { error: "Session does not belong to this turn" });
    }
    let result;
    let error;
    if (method === "initialize") {
      result = { protocolVersion: "2024-11-05", capabilities: { tools: {} },
        serverInfo: { name: "john-mustard-fastmcp", version: "1.1.0" } };
    } else if (method === "notifications/initialized" || method === "notifications/cancelled") {
      res.writeHead(202); return res.end();
    } else if (method === "tools/list") {
      result = { tools: (authenticated ? (entry.allowTools ? entry.declarations ?? TOOLS[0].functionDeclarations : []) : TOOLS[0].functionDeclarations).map(t => ({
        name: t.name, description: t.description, inputSchema: toJsonSchema(t.parameters || { type: "object", properties: {} })
      })) };
    } else if (method === "tools/call") {
      const declaration = (entry.declarations ?? TOOLS[0].functionDeclarations).find(t => t.name === params?.name);
      const args = params?.arguments ?? {};
      if (!entry.allowTools || !declaration || typeof args !== "object" || Array.isArray(args)) {
        error = { code: -32602, message: "Tool or arguments unavailable" };
      } else {
        const call = entry.tail.then(async () => {
          if (turns.get(token) !== entry || entry.expires <= Date.now()) throw new Error("Turn expired");
          return entry.execute(params.name, args);
        });
        entry.tail = call.catch(() => {});
        try {
          const output = await call;
          result = { content: [{ type: "text", text: JSON.stringify(output.toolResult ?? output) }],
            isError: Boolean(output.toolResult?.error || output.toolResult?.success === false) };
        } catch {
          error = { code: -32000, message: "Tool execution failed or turn expired" };
        }
      }
    } else if (method === "ping") result = {};
    else error = { code: -32601, message: "Method not found" };
    const response = { jsonrpc: "2.0", id, ...(error ? { error } : { result }) };
    if (session) sessions.get(session)?.res.write(`event: message\ndata: ${JSON.stringify(response)}\n\n`);
    send(200, response);
  }
  return { issue, handle };
}

export const mcpAccess = createMcpAccess();
