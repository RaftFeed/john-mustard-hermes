import { serveWelcome } from "./dashboard/welcome.js";
import { createDashboard } from "./dashboard/index.js";
import http from "node:http";
import { mcpAccess } from "./mcp.js";
import { whatsappTransport, bridgeConfig, requireNativeAllowlist, startBridgePolling } from "./hermes-whatsapp.js";
import { parseIncoming, fetchBotNumber } from "./waha.js";
import { createDebounceQueue } from "./queue.js";
import { tickScheduler } from "./scheduler.js";

const seenMessages = new Map();
const DEDUP_TTL_MS = 60_000;

function isDuplicate(messageId) {
  if (!messageId) return false;
  const now = Date.now();
  if (seenMessages.size > 500) {
    for (const [id, time] of seenMessages.entries()) {
      if (now - time > DEDUP_TTL_MS) seenMessages.delete(id);
    }
  }
  if (seenMessages.has(messageId)) return true;
  seenMessages.set(messageId, now);
  return false;
}

export function createServer(handler, { store = null, rotator = null, mcp = mcpAccess, dashboardOptions = {} } = {}) {
  const debouncedHandler = createDebounceQueue(handler, 1000);
  const dashboard = createDashboard(store, dashboardOptions);

  const transport = whatsappTransport();
  if(transport==='hermes') {
    bridgeConfig();
    requireNativeAllowlist();
  }
  const accept = body => {
    if(body.event!=='message')return 'ignored';
    const incoming=parseIncoming(body,process.env.WHITELIST_PHONE || process.env.ALLOWED_PHONE,store);
    if(!incoming)return 'ignored';
    const id=body.payload?.id;
    const duplicate=store?.isMessageDuplicate ? store.isMessageDuplicate(id) : isDuplicate(id);
    if(id&&duplicate)return 'duplicate';
    debouncedHandler(incoming);return 'ok';
  };
  const server = http.createServer(async (req, res) => {
    const urlObj = new URL(req.url, `http://${req.headers.host || "localhost"}`);
    if (dashboard && process.env.DASHBOARD_AUTH === "cloudflare" && serveWelcome(req, res, urlObj)) return;
    if (req.method === "GET" && urlObj.pathname === "/") urlObj.pathname = "/dashboard";
    const pathname = urlObj.pathname;

    if (pathname === "/dashboard" || pathname.startsWith("/dashboard/")) {
      if (dashboard) return dashboard(req, res, urlObj);
      res.writeHead(404); return res.end();
    }

    // WAHA Webhook
    if (req.method === "POST" && pathname === "/webhook") {
      if(transport!=="waha"){res.writeHead(404);return res.end();}
      let data = "";
      for await (const chunk of req) data += chunk;

      try {
        const body = JSON.parse(data);
        const status=accept(body);
        res.writeHead(200, { "Content-Type": "application/json" });
        return res.end(JSON.stringify({status}));
      } catch (err) {
        console.error("Webhook parse error:", err.message);
      }
      res.writeHead(200, { "Content-Type": "application/json" });
      return res.end(JSON.stringify({ status: "ok" }));
    }

    // Health Check
    if (req.method === "GET" && pathname === "/health") {
      res.writeHead(200, { "Content-Type": "application/json" });
      return res.end(JSON.stringify({ status: "healthy", timestamp: Date.now() }));
    }

    // External Scheduler Container (Supercronic) Trigger
    if (req.method === "POST" && pathname === "/api/scheduler/tick") {
      try {
        const result = await tickScheduler(store, { rotator });
        res.writeHead(200, { "Content-Type": "application/json" });
        return res.end(JSON.stringify(result));
      } catch (err) {
        res.writeHead(500, { "Content-Type": "application/json" });
        return res.end(JSON.stringify({ error: err.message }));
      }
    }

    if (["/mcp", "/mcp/sse", "/mcp/message", "/hermes/provider/v1/chat/completions"].includes(pathname)) {
      return mcp.handle(req, res, urlObj);
    }

    res.writeHead(404);
    res.end();
  });
  if(transport==='hermes') {
    let stop;
    server.once('listening',()=>{stop=startBridgePolling(accept,{beforePoll:fetchBotNumber,onError:error=>console.warn('[Hermes WhatsApp]',error.message)});});
    server.once('close',()=>stop?.());
  }
  server.enqueueInternal = debouncedHandler;
  return server;
}

if (process.argv[1]?.replace(/\\/g, "/").endsWith("src/server.js")) {
  import("node:assert").then(async ({ default: assert }) => {
    const storeMock = {
      getPendingReminders: () => [],
      markReminderDone: () => {}
    };
    const server = createServer(() => {}, { store: storeMock });
    await new Promise((resolve) => server.listen(0, resolve));
    const port = server.address().port;
    const base = `http://127.0.0.1:${port}`;

    // 1. Health check
    const hRes = await fetch(`${base}/health`);
    assert.strictEqual(hRes.status, 200);
    const hData = await hRes.json();
    assert.strictEqual(hData.status, "healthy");

    // 2. Scheduler tick
    const tickRes = await fetch(`${base}/api/scheduler/tick`, { method: "POST" });
    assert.strictEqual(tickRes.status, 200);
    const tickData = await tickRes.json();
    assert.strictEqual(tickData.ticked, true);

    // 3. FastMCP initialization
    const initRes = await fetch(`${base}/mcp/message`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 1,
        method: "initialize",
        params: {}
      })
    });
    assert.strictEqual(initRes.status, 200);
    const initData = await initRes.json();
    assert.strictEqual(initData.result.serverInfo.name, "john-mustard-fastmcp");

    // 4. FastMCP Tools list
    const toolsRes = await fetch(`${base}/mcp/message`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 2,
        method: "tools/list",
        params: {}
      })
    });
    assert.strictEqual(toolsRes.status, 200);
    const toolsData = await toolsRes.json();
    assert.ok(toolsData.result.tools.some((t) => t.name === "executePython"));
    assert.ok(toolsData.result.tools.some((t) => t.name === "saveSkill"));

    server.close();
    console.log("Server & FastMCP self-test OK");
  });
}

