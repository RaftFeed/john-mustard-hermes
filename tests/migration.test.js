import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import fs from "node:fs";
import { createServer } from "../src/server.js";
import { createMcpAccess, toJsonSchema } from "../src/mcp.js";
import { Storage, OWNER_PHONE } from "../src/db.js";
import { executeTool } from "../src/llm/tools.js";
import { processChat } from "../src/llm/engine.js";
import { chatFailureMessage, clearModelCooldowns } from "../src/llm/cascade.js";
import { buildSelfUpdatePrompt, selfUpdateTarget, executeFastCommand } from "../src/extensions/hermes.js";
import { availableToolDeclarations } from "../src/llm/tools.js";
import { manageAgentJobs } from "../src/agent-jobs.js";

async function listen(t, server) {
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  t.after(() => { server.closeAllConnections(); server.close(); });
  return `http://127.0.0.1:${server.address().port}`;
}
function env(t, values) {
  for (const [key, value] of Object.entries(values)) {
    const previous = process.env[key];
    process.env[key] = value;
    t.after(() => previous === undefined ? delete process.env[key] : process.env[key] = previous);
  }
}
async function rpc(base, token, name, args = {}) {
  const response = await fetch(`${base}/mcp`, { method: "POST",
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "tools/call", params: { name, arguments: args } }) });
  return { status: response.status, body: await response.json() };
}
const resultOf = response => JSON.parse(response.body.result.content[0].text);

test("Migration MCP: turn authority preserves group/DM isolation and cannot be forged in arguments", async t => {
  const store = new Storage(":memory:");
  t.after(() => store.db.close());
  const access = createMcpAccess();
  const base = await listen(t, createServer(() => {}, { mcp: access }));
  const dm = `${OWNER_PHONE}@c.us`, a = "100@g.us", b = "200@g.us";
  store.addTodo(dm, "Private task"); store.addTodo(a, "Group A"); store.addTodo(b, "Group B");
  store.saveNote(dm, "private", "Secret");
  const leases = [dm, a, b].map(chatId => access.issue((name, args) => executeTool(name, args,
    { store, chatId, senderNumber: chatId === dm ? OWNER_PHONE : "628999999999", userText: "vps" })));
  t.after(async () => { for (const lease of leases) await lease.revoke(); });
  assert.equal((await rpc(base, "", "listTodos")).status, 401);
  const [ra, rb] = await Promise.all([
    rpc(base, leases[1].token, "listTodos", { chatId: dm, senderNumber: OWNER_PHONE }),
    rpc(base, leases[2].token, "listTodos")
  ]);
  assert.match(resultOf(ra).formatted, /Group A/);
  assert.doesNotMatch(resultOf(ra).formatted, /Private task|Group B/);
  assert.match(resultOf(rb).formatted, /Group B/);
  const denied = resultOf(await rpc(base, leases[1].token, "manageRemoteServer", { instruction: "status", isOwner: true }));
  assert.match(denied.error, /khusus untuk nomor owner/);
  const note = resultOf(await rpc(base, leases[1].token, "getNote", { key: "private" }));
  assert.doesNotMatch(JSON.stringify(note), /Secret/);
  await leases[0].revoke();
  assert.equal((await rpc(base, leases[0].token, "listTodos")).status, 401);
});

test("Migration MCP: expired and tool-disabled leases cannot execute", async t => {
  const access = createMcpAccess();
  const base = await listen(t, createServer(() => {}, { mcp: access }));
  let calls = 0;
  const disabled = access.issue(() => { calls++; }, { allowTools: false });
  const expired = access.issue(() => { calls++; }, { ttlMs: -1 });
  t.after(async () => { await disabled.revoke(); await expired.revoke(); });
  assert.equal((await rpc(base, disabled.token, "addTodo", { task: "x" })).body.error.code, -32602);
  assert.equal((await rpc(base, expired.token, "addTodo", { task: "x" })).status, 401);
  assert.equal(calls, 0);
  assert.deepEqual(toJsonSchema({ type: "OBJECT", properties: { values: { type: "ARRAY", items: { type: "INTEGER" } } } }),
    { type: "object", properties: { values: { type: "array", items: { type: "integer" } } } });
});

test("Migration MCP: another turn cannot use a live SSE session", async t => {
  const access = createMcpAccess();
  const base = await listen(t, createServer(() => {}, { mcp: access }));
  const a = access.issue(() => ({})), b = access.issue(() => ({}));
  t.after(async () => { await a.revoke(); await b.revoke(); });
  const stream = await fetch(`${base}/mcp/sse`, { headers: { Authorization: `Bearer ${a.token}` } });
  const reader = stream.body.getReader();
  const first = new TextDecoder().decode((await reader.read()).value);
  const endpoint = /data: (\S+)/.exec(first)[1];
  const cross = await fetch(base + endpoint, { method: "POST", headers: { Authorization: `Bearer ${b.token}` },
    body: JSON.stringify({ id: 1, method: "ping" }) });
  assert.equal(cross.status, 403);
  await reader.cancel();
});

async function bridgeSetup(t, action) {
  const store = new Storage(":memory:");
  t.after(() => store.db.close());
  const callback = await listen(t, createServer(() => {}, { store }));
  const bridge = await listen(t, http.createServer(async (req, res) => {
    try {
      assert.equal(req.headers.authorization, "Bearer bridge-test-key");
      let raw = "";
      for await (const chunk of req) raw += chunk;
      const payload = JSON.parse(raw);
      const output = await action(payload, store);
      res.writeHead(200, { "Content-Type": "application/json" }); res.end(JSON.stringify(output));
    } catch (error) {
      res.writeHead(500); res.end(JSON.stringify({ error: error.message }));
    }
  }));
  env(t, { CHAT_ENGINE: "hermes", HERMES_CHAT_URL: bridge, HERMES_CHAT_KEY: "bridge-test-key", JOHN_CALLBACK_URL: callback });
  return { store, callback };
}

test("Migration engine: new-session excludes old automatic history and background jobs exclude foreground context", async t => {
  const seen = [];
  const setup = await bridgeSetup(t, async payload => {
    seen.push(payload);
    if (seen.length === 2) {
      const response = await fetch(`${payload.callback_url}/mcp`, {method: "POST",
        headers: {"Content-Type": "application/json", Authorization: `Bearer ${payload.turn_token}`},
        body: JSON.stringify({jsonrpc: "2.0", id: 1, method: "tools/list"})});
      const body = await response.json();
      assert.equal(body.result.tools.some(tool => tool.name === "sendDirectMessage"), false);
    }
    return {completed: true, final_response: "Context checked"};
  });
  const ctx = {chatId: `${OWNER_PHONE}@c.us`, senderNumber: OWNER_PHONE};
  setup.store.saveChatMessage(ctx.chatId, "user", "OLD_CONTEXT_MARKER");
  setup.store.saveChatMessage(ctx.chatId, "model", "Old response");
  manageAgentJobs(setup.store, {action: "new-session"}, ctx);
  setup.store.saveChatMessage(ctx.chatId, "user", "NEW_CONTEXT_MARKER");
  setup.store.saveChatMessage(ctx.chatId, "model", "New response");
  await processChat({}, "Inspect this request", {store: setup.store, ...ctx, cascade: ["mock"]});
  assert.doesNotMatch(JSON.stringify(seen[0].messages), /OLD_CONTEXT_MARKER/);
  assert.match(JSON.stringify(seen[0].messages), /NEW_CONTEXT_MARKER/);
  await processChat({}, "BACKGROUND_REQUEST_MARKER", {store: setup.store, ...ctx, agentJobId: "job-test", cascade: ["mock"]});
  assert.doesNotMatch(JSON.stringify(seen[1].messages), /OLD_CONTEXT_MARKER|NEW_CONTEXT_MARKER/);
  assert.match(JSON.stringify(seen[1].messages), /BACKGROUND_REQUEST_MARKER/);
});

test("Migration engine: Hermes uses the composed John persona and provider cascade, then existing tools and formatter", async t => {
  let seenPrompt, token, callback;
  const setup = await bridgeSetup(t, async payload => {
    seenPrompt = payload.system_prompt; token = payload.turn_token; callback = payload.callback_url;
    const model = await fetch(`${callback}/hermes/provider/v1/chat/completions`, {
      method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ messages: [{ role: "system", content: payload.system_prompt }, ...payload.messages], stream: false })
    });
    assert.equal(model.status, 200);
    assert.equal((await model.json()).choices[0].message.content, "Model response");
    const added = resultOf(await rpc(callback, token, "addTodo", { task: "Test Hermes" }));
    assert.equal(added.success, true);
    return { completed: true, final_response: "Udah dicatet." };
  });
  let providerCalls = 0;
  clearModelCooldowns();
  const reply = await processChat({ execute: async () => {
    providerCalls++;
    return { candidates: [{ content: { role: "model", parts: [{ text: "Model response" }] } }] };
  } }, "tambah tugas Test Hermes", { store: setup.store, chatId: "100@g.us", senderNumber: "628999999999", cascade: ["migration-model"] });
  assert.match(seenPrompt, /John Mustard|JOHN MUSTARDDD/);
  assert.match(seenPrompt, /GRUP|grup/);
  assert.match(reply, /Test Hermes/);
  assert.equal(setup.store.getTodos("100@g.us", true).length, 1);
  assert.equal(providerCalls, 1);
  assert.equal((await rpc(callback, token, "addTodo", { task: "late" })).status, 401);
});

test("Migration engine: failed Hermes response preserves verified mutation without replay", async t => {
  const setup = await bridgeSetup(t, async payload => {
    await rpc(payload.callback_url, payload.turn_token, "addTodo", { task: "Only once" });
    return { completed: false, failed: true };
  });
  const reply = await processChat({ execute: () => { throw new Error("Legacy must not run"); } }, "tambah tugas Only once",
    { store: setup.store, chatId: "100@g.us", senderNumber: "628999999999" });
  assert.match(reply, /Only once/);
  assert.equal(setup.store.getTodos("100@g.us", true).length, 1);
});

test('Migration native: owner coding budget and verified workspace response do not change group budget', async t => {
  env(t, { HERMES_NATIVE_TOOLS_ENABLED: 'true' });
  const setup = await bridgeSetup(t, async payload => {
    const owner = payload.native_tools;
    assert.ok(owner ? payload.timeout_seconds > 500 : payload.timeout_seconds <= 88);
    return { completed: true, final_response: 'File program berhasil dibuat dan dites di workspace.',
      external_tools: owner ? [{ name: 'write_file', success: true, durationMs: 10 }] : [] };
  });
  const owner = await processChat(null, 'buat program kecil di workspace', { store: setup.store,
    chatId: OWNER_PHONE + '@c.us', senderNumber: OWNER_PHONE });
  assert.match(owner, /File program/);
  const group = await processChat(null, 'buat program kecil di workspace', { store: setup.store,
    chatId: '100@g.us', senderNumber: OWNER_PHONE });
  assert.doesNotMatch(group, /File program berhasil/);
});

test("Migration MCP: scoped discovery and execution both reject hidden tools", async t => {
  const access = createMcpAccess();
  const base = await listen(t, createServer(() => {}, { mcp: access }));
  let calls = 0;
  const lease = access.issue(() => { calls++; return { toolResult: {} }; }, {
    declarations: availableToolDeclarations({ chatId: '100@g.us' })
  });
  t.after(() => lease.revoke());
  const response = await fetch(base + '/mcp', { method: 'POST', headers: { Authorization: 'Bearer ' + lease.token },
    body: JSON.stringify({ id: 1, method: 'tools/list' }) });
  const tools = (await response.json()).result.tools.map(t => t.name);
  assert.ok(tools.includes('searchWeb'));
  assert.ok(!tools.includes('getPerson'));
  assert.equal((await rpc(base, lease.token, 'getPerson', { name: 'private' })).body.error.code, -32602);
  assert.equal(calls, 0);
});

test("Migration engine: bridge failure sends an already staged image once and removes the temporary file", async t => {
  let imageCalls = 0, delivered, stagedPath;
  const setup = await bridgeSetup(t, async payload => {
    const result = resultOf(await rpc(payload.callback_url, payload.turn_token, 'searchAndSendImage', { query: 'test image' }));
    assert.equal(result.success, true);
    return { completed: false, failed: true, error_code: 'WORKER_TIMEOUT' };
  });
  env(t, { WHATSAPP_TRANSPORT: 'waha', WAHA_URL: 'http://image-delivery.test' });
  const originalFetch = globalThis.fetch;
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    if (String(url).startsWith('https://www.bing.com/')) return new Response('murl&quot;:&quot;https://8.8.8.8/image.png&quot;');
    if (String(url) === 'https://8.8.8.8/image.png') return new Response(Buffer.alloc(600), { headers: { 'content-type': 'image/png' } });
    if (String(url).startsWith('http://image-delivery.test/')) {
      imageCalls++; delivered = JSON.parse(options.body);
      return new Response(JSON.stringify({ id: 'sent-once' }));
    }
    return originalFetch(url, options);
  });
  const originalWrite = fs.writeFileSync;
  t.mock.method(fs, 'writeFileSync', (file, ...args) => {
    if (String(file).includes('img_')) stagedPath = file;
    return originalWrite(file, ...args);
  });
  const reply = await processChat(null, 'kirim gambar', { store: setup.store, chatId: '100@g.us' });
  assert.equal(reply, '[NO_REPLY]');
  assert.equal(imageCalls, 1);
  assert.match(delivered.caption, /test image/);
  assert.ok(stagedPath);
  assert.equal(fs.existsSync(stagedPath), false);
  const run = setup.store.db.prepare('SELECT status, tool_details FROM dashboard_runs').get();
  assert.equal(run.status, 'warning');
  assert.match(run.tool_details, /WORKER_TIMEOUT/);
});

test("Migration engine: failed Hermes finalization returns verified read results without replay", async t => {
  const setup = await bridgeSetup(t, async payload => {
    await rpc(payload.callback_url, payload.turn_token, 'listTodos');
    return { completed: false, failed: true, error_code: 'WORKER_EXIT' };
  });
  setup.store.addTodo('100@g.us', 'Known task');
  const reply = await processChat(null, 'tampilkan semua tugas', { store: setup.store, chatId: '100@g.us' });
  assert.match(reply, /Known task/);
  assert.equal(setup.store.db.prepare('SELECT status FROM dashboard_runs').get().status, 'warning');
});

test("Migration engine: sequential MCP completions resolve against one turn snapshot", async t => {
  const setup = await bridgeSetup(t, async payload => {
    for (const todoId of [1, 2, 3, 4]) {
      const result = resultOf(await rpc(payload.callback_url, payload.turn_token, "completeTodo", { todoId }));
      assert.equal(result.success, true);
    }
    return { completed: true, final_response: "Udah ditandai selesai." };
  });
  for (const n of [1, 2, 3, 4]) setup.store.addTodo("100@g.us", `Task ${n}`);
  await processChat(null, "tugas 1-4 done", { store: setup.store, chatId: "100@g.us" });
  assert.equal(setup.store.getTodos("100@g.us", true).length, 0);
});

test("Migration engine: ambiguous request denies mutations; incomplete turns warn against replay", async t => {
  const setup = await bridgeSetup(t, async payload => {
    const call = await rpc(payload.callback_url, payload.turn_token, "updateTodo", { todoId: 1, deadlineIso: "2030-01-01T00:00:00Z" });
    assert.equal(call.body.error.code, -32602);
    return { completed: false, failed: true };
  });
  await assert.rejects(processChat(null, "jam 7 mah papi blm balik", { store: setup.store, chatId: "100@g.us" }), error => {
    assert.equal(error.code, "HERMES_TURN_UNCERTAIN");
    assert.match(chatFailureMessage(error), /periksa sebelum mengulang/);
    return true;
  });
});

test("Migration engine: audio remains on Hermes and analysis is an authenticated tool", async t => {
  let analysisCalls = 0;
  const originalFetch = globalThis.fetch;
  t.after(() => { globalThis.fetch = originalFetch; });
  globalThis.fetch = async (url, options) => String(url).includes("/v1beta/models/")
    ? Response.json({candidates: [{content: {role: "model", parts: [{text: "Halo."}]}}]})
    : originalFetch(url, options);
  const setup = await bridgeSetup(t, async payload => {
    // Parse the actual metadata text, rather than relying on escaped JSON serialization.
    const text = payload.messages.map(m => m.content).join("\n");
    const id = /"id":"([^"]+)"/.exec(text)?.[1];
    assert.ok(id, "Hermes receives attachment metadata");
    const result = resultOf(await rpc(payload.callback_url, payload.turn_token, "analyzeAttachment", {attachmentId: id}));
    assert.equal(result.success, true);
    assert.match(result.text, /Halo/);
    return {completed: true, final_response: "Mendengar VN: halo."};
  });
  const reply = await processChat({execute: async fn => {
    analysisCalls++;
    return fn("test-only");
  }}, "audio", {store: setup.store, chatId: "100@g.us", audio: {buffer: Buffer.from("test"), mimetype: "audio/ogg"}, cascade: ["migration-audio"]});
  assert.match(reply, /Mendengar VN/);
  assert.equal(analysisCalls, 1, "Only the requested media analysis uses a provider call");
});

test("Migration deploy: defaults are disabled, targets are validated, branch is configurable", async t => {
  env(t, { ENABLE_SELF_UPDATE: "false", SELF_UPDATE_BRANCH: "codex/hermes-migration", SELF_UPDATE_REPO: "/home/ubuntu/john-mustard-hermes" });
  assert.match(await executeFastCommand({ type: "deploy" }, { isOwner: true }), /dinonaktifkan/);
  assert.match(buildSelfUpdatePrompt("test"), /git push origin codex\/hermes-migration/);
  process.env.SELF_UPDATE_REPO = "/home/ubuntu/john-mustard";
  assert.throws(selfUpdateTarget, /John asli/);
  process.env.SELF_UPDATE_REPO = "/tmp/$(whoami)";
  assert.throws(selfUpdateTarget, /tidak valid/);
});
