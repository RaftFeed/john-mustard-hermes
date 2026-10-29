import test from 'node:test';
import assert from 'node:assert/strict';
import { TOOLS, availableToolDeclarations, executeTool } from '../src/llm/tools.js';
import { Storage, OWNER_PHONE } from '../src/db.js';
import { beginRun } from '../src/monitor.js';
import { createHermesProvider } from '../src/llm/hermes-provider.js';

test('Tool schemas: optional metadata never uses empty enum values', () => {
  function visit(value) {
    if (!value || typeof value !== 'object') return;
    if (Array.isArray(value.enum)) assert.ok(!value.enum.includes(''));
    for (const child of Object.values(value)) visit(child);
  }
  visit(TOOLS[0].functionDeclarations);
});

test('Tool discovery: group and guest scopes omit unavailable tools, owner DM retains them', () => {
  const names = context => availableToolDeclarations(context).map(t => t.name);
  const group = { chatId: '100@g.us', senderNumber: OWNER_PHONE, userText: 'bilangin papi' };
  const tools = names(group);
  for (const name of ['getPerson', 'listPersons', 'listVaultFiles', 'manageLogbook', 'executePython', 'manageRemoteServer', 'sendDirectMessage']) {
    assert.ok(!tools.includes(name), name);
    assert.ok(names({ chatId: OWNER_PHONE + '@c.us', senderNumber: OWNER_PHONE }).includes(name), name);
  }
  assert.ok(tools.includes('searchWeb'));
  assert.ok(tools.includes('getNote'));
  assert.ok(tools.includes('submitFeatureRequest'));
  assert.ok(names({ ...group, userText: 'japri papi' }).includes('sendDirectMessage'));
  assert.ok(!names({ chatId: '628111111111@c.us' }).includes('executePython'));
});

test('Search failure never exposes upstream bodies or credentials and does not poison later searches', async t => {
  let available = false;
  t.mock.method(globalThis, 'fetch', async () => available
    ? new Response('<html><a class="result__a" href="https://example.org/info">Official</a></html>' )
    : new Response('private upstream body test-search-key', { status: 503 }));
  const context = { chatId: '100@g.us', rotator: { execute: f => f('test-search-key') } };
  const failed = (await executeTool('searchWeb', { query: 'first' }, context)).toolResult;
  assert.equal(failed.code, 'SEARCH_UNAVAILABLE');
  assert.equal(failed.retryable, false);
  assert.doesNotMatch(JSON.stringify(failed), /private upstream body|test-search-key/);
  available = true;
  const result = (await executeTool('searchWeb', { query: 'second', engine: 'web' }, context)).toolResult;
  assert.equal(result.results[0].url, 'https://example.org/info');
});

test('Missing scoped notes are an empty result, not an operational failure', async t => {
  const store = new Storage(':memory:'); t.after(() => store.db.close());
  store.saveNote(OWNER_PHONE, 'private', 'Secret');
  const { toolResult } = await executeTool('getNote', { key: 'private' }, { store, chatId: '100@g.us' });
  assert.equal(toolResult.found, false);
  assert.equal(toolResult.error, undefined);
  assert.doesNotMatch(JSON.stringify(toolResult), /Secret/);
});

test('Monitor: completed turns with failed tools are warnings; fatal failures retain safe codes', t => {
  const store = new Storage(':memory:'); t.after(() => store.db.close());
  const run = beginRun(store, 'search', { chatId: '100@g.us' }, 'hermes');
  run.result({ name: 'searchWeb', success: false, code: 'SEARCH_UNAVAILABLE' }); run.finish();
  assert.equal(store.db.prepare('SELECT status FROM dashboard_runs').get().status, 'warning');
  const failed = beginRun(store, 'test', {}, 'hermes');
  failed.finish(Object.assign(new Error('Incomplete'), { failureCode: 'WORKER_TIMEOUT' }));
  assert.match(store.db.prepare("SELECT error FROM dashboard_runs WHERE status='error'").get().error, /^WORKER_TIMEOUT:/);
});

test('Hermes provider reserves its last call and short remaining budget for final text', async t => {
  const modes = [];
  const rotator = { execute: request => request('test-key') };
  t.mock.method(globalThis, 'fetch', async (_url, options) => {
    const payload = JSON.parse(options.body);
    modes.push(payload.toolConfig.functionCallingConfig.mode);
    return new Response(JSON.stringify({ candidates: [{ content: { role: 'model', parts: [{ text: 'Verified answer' }] } }] }));
  });
  const request = { messages: [{ role: 'user', content: 'test' }], tools: [{type: 'function', function: {name: 'listTodos', description: 'List scoped tasks', parameters: {type: 'object', properties: {}}}}], tool_choice: 'required' };
  const provider = createHermesProvider(rotator, ['tool-failure-finalize'], Date.now() + 90_000, 2);
  await provider(request); await provider(request);
  assert.deepEqual(modes, ['ANY', 'NONE']);
  await assert.rejects(provider(request), /budget exhausted/);
  await createHermesProvider(rotator, ['tool-failure-finalize'], Date.now() + 10_000)(request);
  assert.equal(modes.at(-1), 'NONE');
});
