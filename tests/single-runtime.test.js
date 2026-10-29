import test from 'node:test';
import assert from 'node:assert/strict';
import { withHermesBridge } from './helpers/hermes.js';
import { processChat } from '../src/llm/engine.js';
import { Storage, OWNER_PHONE } from '../src/db.js';
import { createHermesProvider } from '../src/llm/hermes-provider.js';
import { clearModelCooldowns } from '../src/llm/cascade.js';

const owner = {chatId: `${OWNER_PHONE}@c.us`, senderNumber: OWNER_PHONE};
function setting(t, key, value) {
  const previous = process.env[key]; process.env[key] = value;
  t.after(() => previous === undefined ? delete process.env[key] : process.env[key] = previous);
}
function store(t) {const s = new Storage(':memory:'); t.after(() => s.db.close()); return s;}

test('single runtime: coding requests reach Hermes without addTodo steering or task mutation', async t => {
  const s = store(t);
  setting(t, 'HERMES_NATIVE_TOOLS_ENABLED', 'true');
  const seen = [];
  await withHermesBridge(t, async payload => {
    seen.push(payload);
    assert.equal(payload.native_tools, true);
    assert.doesNotMatch(JSON.stringify(payload.messages), /Gunakan addTodo|bukan addReminder/i);
    return {completed: true, final_response: 'Repo siap diperiksa dengan tools coding.'};
  });
  for (const text of ['bantu koding program Python', 'bikin script untuk analisis CSV']) {
    await processChat({}, text, {store: s, ...owner, cascade: ['ag/test']});
  }
  assert.equal(seen.length, 2);
  assert.equal(s.getTodos(owner.chatId).length, 0);
});

test('single runtime: successful remote output replaces fabricated server paraphrase', async t => {
  const s = store(t);
  setting(t, 'HERMES_API_URL', 'http://remote-test.invalid/v1');
  const originalFetch = globalThis.fetch;
  let remoteCalls = 0;
  globalThis.fetch = async (url, options) => {
    if (String(url).startsWith('http://remote-test.invalid/')) {
      remoteCalls++;
      return {ok: true, json: async () => ({choices: [{message: {content: 'Server nginx: konfigurasi diperiksa; belum diubah.'}}]})};
    }
    return originalFetch(url, options);
  };
  t.after(() => {globalThis.fetch = originalFetch;});
  await withHermesBridge(t, async payload => {
    const response = await fetch(`${payload.callback_url}/mcp`, {method: 'POST',
      headers: {'Content-Type': 'application/json', Authorization: `Bearer ${payload.turn_token}`},
      body: JSON.stringify({jsonrpc: '2.0', id: 1, method: 'tools/call', params: {
        name: 'manageRemoteServer', arguments: {instruction: 'periksa konfigurasi nginx'}
      }})});
    const result = await response.json();
    assert.equal(JSON.parse(result.result.content[0].text).success, true);
    return {completed: true, final_response: remoteCalls === 1
      ? 'Sudah aku ubah konfigurasi server dan restart nginx.' : 'Sudah aku ubah konfigurasinya.'};
  });
  for (let request = 0; request < 2; request++) {
    const reply = await processChat({}, 'periksa konfigurasi nginx', {store: s, ...owner, cascade: ['ag/test']});
    assert.match(reply, /Server nginx: konfigurasi diperiksa; belum diubah/);
    assert.doesNotMatch(reply, /restart nginx|belum sempat ke-update/);
  }
  assert.equal(remoteCalls, 2);
});

test('single runtime: cancelling an in-flight Hermes provider aborts fetch without cascade retry', async t => {
  const controller = new AbortController();
  const originalFetch = globalThis.fetch;
  let requests = 0, upstreamSignal;
  clearModelCooldowns();
  globalThis.fetch = async (_url, options) => {
    requests++; upstreamSignal = options.signal;
    return new Promise((_resolve, reject) => {
      options.signal.addEventListener('abort', () => reject(options.signal.reason), {once: true});
      controller.abort(new Error('Owner ended this turn'));
    });
  };
  t.after(() => {globalThis.fetch = originalFetch; clearModelCooldowns();});
  const provide = createHermesProvider({execute: request => request('test-key')},
    ['ag/cancel-primary', 'ag/cancel-fallback'], Date.now() + 5000, 5, null, null, controller.signal);
  await assert.rejects(provide({stream: false, messages: [{role: 'user', content: 'Check this request'}]}), /Owner ended this turn/);
  assert.equal(requests, 1);
  assert.equal(upstreamSignal.aborted, true);
  await assert.rejects(provide({stream: false, messages: [{role: 'user', content: 'Do not retry'}]}), /Owner ended this turn/);
  assert.equal(requests, 1);
});
