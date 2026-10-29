import http from 'node:http';
import { createServer } from '../../src/server.js';
import { processChat as runProcessChat } from '../../src/llm/engine.js';
export * from '../../src/llm.js';

// Capture before individual tests replace global fetch with provider doubles.
const nativeFetch = globalThis.fetch;
async function listen(server) {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return `http://127.0.0.1:${server.address().port}`;
}
async function close(server) {
  server.closeAllConnections();
  await new Promise(resolve => server.close(resolve));
}
async function rpc(payload, method, params) {
  const response = await nativeFetch(`${payload.callback_url}/mcp`, {
    method: 'POST', headers: {'Content-Type': 'application/json', Authorization: `Bearer ${payload.turn_token}`},
    body: JSON.stringify({jsonrpc: '2.0', id: 1, method, params})
  });
  const value = await response.json();
  if (!response.ok || value.error) {
    if (method === 'tools/call') return {isError: true, content: [{type: 'text', text: JSON.stringify({error: value.error?.message || 'Fixture MCP request failed'})}]};
    throw new Error(value.error?.message || 'Fixture MCP request failed');
  }
  return value.result;
}

async function converse(payload) {
  const discovery = await rpc(payload, 'tools/list');
  const tools = discovery.tools.map(tool => ({type: 'function', function: {
    name: `mcp__john__${tool.name}`, description: tool.description, parameters: tool.inputSchema
  }}));
  const messages = [{role: 'system', content: payload.system_prompt}, ...payload.messages];
  for (let iteration = 0; iteration < 20; iteration++) {
    const response = await nativeFetch(`${payload.callback_url}/hermes/provider/v1/chat/completions`, {
      method: 'POST', headers: {'Content-Type': 'application/json', Authorization: `Bearer ${payload.turn_token}`},
      body: JSON.stringify({stream: false, messages, tools})
    });
    if (!response.ok) return {completed: false, failed: true, error_code: 'AGENT_INCOMPLETE'};
    const completion = await response.json();
    const message = completion.choices?.[0]?.message;
    if (!message) return {completed: false, failed: true, error_code: 'AGENT_INCOMPLETE'};
    if (!message.tool_calls?.length) {
      return {completed: true, failed: false, final_response: message.content || '', external_tools: []};
    }
    messages.push(message);
    for (const call of message.tool_calls) {
      const name = call.function.name.replace(/^mcp__john__/, '');
      const result = await rpc(payload, 'tools/call', {name, arguments: JSON.parse(call.function.arguments || '{}')});
      messages.push({role: 'tool', tool_call_id: call.id, content: result.content.map(item => item.text || '').join('\n')});
    }
  }
  return {completed: false, failed: true, error_code: 'AGENT_INCOMPLETE'};
}

export async function withHermesBridge(t, respond = converse) {
  const callbackServer = createServer(() => {});
  const callback = await listen(callbackServer);
  const bridgeServer = http.createServer(async (request, response) => {
    try {
      if (request.headers.authorization !== 'Bearer test-hermes-bridge') throw new Error('Fixture authorization failed');
      let body = '';
      for await (const chunk of request) body += chunk;
      const result = await respond(JSON.parse(body));
      response.writeHead(200, {'Content-Type': 'application/json'});
      response.end(JSON.stringify(result));
    } catch {
      response.writeHead(500); response.end();
    }
  });
  const bridge = await listen(bridgeServer);
  const values = {CHAT_ENGINE: 'hermes', HERMES_CHAT_URL: bridge, HERMES_CHAT_KEY: 'test-hermes-bridge', JOHN_CALLBACK_URL: callback};
  const previous = Object.fromEntries(Object.keys(values).map(key => [key, process.env[key]]));
  Object.assign(process.env, values);
  const restore = async () => {
    for (const [key, value] of Object.entries(previous)) {
      if (value === undefined) delete process.env[key]; else process.env[key] = value;
    }
    await Promise.all([close(bridgeServer), close(callbackServer)]);
  };
  t?.after(restore);
  return {bridge, callback, restore};
}

// Existing model doubles still see only provider traffic. The actual engine,
// provider callback, scoped declaration discovery and MCP executor remain real.
export async function processChat(rotator, text, options) {
  const fixture = await withHermesBridge();
  const providerFetch = globalThis.fetch;
  globalThis.fetch = (url, ...args) => String(url).startsWith(fixture.bridge) || String(url).startsWith(fixture.callback)
    ? nativeFetch(url, ...args) : providerFetch(url, ...args);
  try { return await runProcessChat(rotator, text, options); }
  finally { globalThis.fetch = providerFetch; await fixture.restore(); }
}
