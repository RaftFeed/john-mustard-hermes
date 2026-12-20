import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import fs from 'node:fs';
import vm from 'node:vm';
const require = createRequire(import.meta.url);
const policy = require('../native/router/account-latency.cjs');
const overlay = require('../native/router/prepare-overlay.cjs');
const bytes = text => new TextEncoder().encode(text);
const packet = text => `data: ${JSON.stringify({ response: { candidates: [{ content: { parts: [{ text }] } }] } })}\n\n`;
function fixture() {
  const accounts = [{ id: 'one' }, { id: 'two' }], calls = [];
  const store = { async updateProviderConnection(id, update) { Object.assign(accounts.find(x => x.id === id), update); } };
  const args = { modelInfo: { provider: 'antigravity', model: 'gemini-3.8-flash-low' }, body: { stream: true }, connectionId: 'one' };
  return { accounts, calls, store, args };
}
async function core(executor, args) {
  try {
    const result = await policy.execute(executor, { signal: new AbortController().signal });
    return { success: true, response: result.response };
  } catch { return { success: false, status: 502 }; }
}
const hanging = { async execute({ signal }) { return new Promise((_, reject) => signal.addEventListener('abort', () => reject(new Error('aborted')), { once: true })); } };
const healthy = { async execute() { return { response: new Response(packet('OK'), { headers: { 'content-type': 'text/event-stream' } }) }; } };

test('45s policy; persisted account cooldown survives success and expires; no model lock', async () => {
  const f = fixture();
  assert.equal(policy.TIMEOUT_MS, 45000);
  let releaseSuccess;
  const concurrentSuccess = policy.run(async () => {
    await new Promise(resolve => { releaseSuccess = resolve; });
    await f.store.updateProviderConnection('one', { testStatus: 'active' });
    return { success: true };
  }, f.args, null, f.store);
  const result = await policy.run(a => core(hanging, a), f.args, null, f.store, { timeoutMs: 10 });
  assert.equal(result.johnSlow, true);
  assert.equal(policy.eligible(f.accounts[0]), false);
  assert.equal(policy.eligible(f.accounts[1]), true);
  assert.equal(policy.eligible(f.accounts[0], Date.now() + policy.COOLDOWN_MS + 100), true);
  assert.deepEqual(Object.keys(f.accounts[0]).sort(), ['id', policy.FIELD].sort());
  const persisted = JSON.parse(JSON.stringify(f.accounts));
  assert.equal(policy.eligible(persisted[0]), false);
  const until = f.accounts[0][policy.FIELD];
  releaseSuccess();
  await concurrentSuccess;
  await policy.run(a => core(healthy, a), f.args, null, f.store);
  assert.equal(f.accounts[0][policy.FIELD], until);
});

test('heartbeat/headers/role not meaningful; reasoning and tools commit', () => {
  assert.equal(policy.meaningful(': ping\n\ndata: {"role":"assistant"}\n\n', true), false);
  assert.equal(policy.meaningful(packet('reasoning'), true), true);
  assert.equal(policy.meaningful('data: {"response":{"candidates":[{"content":{"parts":[{"functionCall":{"name":"tool"}}]}}]}}\n\n', true), true);
});

test('headers and heartbeats do not defeat first response timeout', async () => {
  const f = fixture(); let cancelled = false;
  const executor = { async execute() { return { response: new Response(new ReadableStream({
    start(out) { out.enqueue(bytes(': ping\n\n')); }, cancel() { cancelled = true; }
  }), { headers: { 'content-type': 'text/event-stream' } }) }; } };
  assert.equal((await policy.run(a => core(executor, a), f.args, null, f.store, { timeoutMs: 10 })).johnSlow, true);
  assert.equal(cancelled, true);
});

test('client cancellation aborts attempt without penalty or rotation', async () => {
  const f = fixture(), cancel = new AbortController();
  const pending = policy.run(a => core(hanging, a), f.args, cancel.signal, f.store, { timeoutMs: 100 });
  cancel.abort();
  assert.equal((await pending).johnCancelled, true);
  assert.equal(f.accounts[0][policy.FIELD], undefined);
});

test('partial tool/content failure closes explicitly; no retry', async () => {
  const f = fixture(); let calls = 0;
  const executor = { async execute() { calls++; let sent = false; return { response: new Response(new ReadableStream({
    pull(out) { if (!sent) { sent = true; out.enqueue(bytes(packet('partial'))); } else out.error(new Error('broken')); }
  }), { headers: { 'content-type': 'text/event-stream' } }) }; } };
  const result = await policy.run(a => core(executor, a), f.args, null, f.store);
  const text = await result.response.text();
  assert.match(text, /partial/);
  assert.match(text, /john_partial_upstream_failure/);
  assert.equal(calls, 1);
  assert.equal(f.accounts[0][policy.FIELD], undefined);
});

test('other models/providers bypass policy', async () => {
  const f = fixture(); f.args.modelInfo.model = 'other';
  assert.equal(await policy.run(() => 'unchanged', f.args, null, f.store), 'unchanged');
});

test('Flash High uses the same account timeout and cooldown as Low', async () => {
  const f = fixture();
  f.args.modelInfo.model = 'gemini-3.8-flash-high';
  const result = await policy.run(a => core(hanging, a), f.args, null, f.store, { timeoutMs: 10 });
  assert.equal(result.johnSlow, true);
  assert.equal(policy.eligible(f.accounts[0]), false);
  assert.equal(policy.eligible(f.accounts[1]), true);
  const remaining = Date.parse(f.accounts[0][policy.FIELD]) - Date.now();
  assert.ok(remaining > policy.COOLDOWN_MS - 1000 && remaining <= policy.COOLDOWN_MS);
});

for (const model of ['gemini-4-hydrogen-medium', 'gemini-helium-medium']) {
  test(model + ' uses the same account timeout and cooldown as Flash Low and High', async () => {
    const f = fixture();
    f.args.modelInfo.model = model;
    const result = await policy.run(a => core(hanging, a), f.args, null, f.store, { timeoutMs: 10 });
    assert.equal(result.johnSlow, true);
    assert.equal(policy.eligible(f.accounts[0]), false);
    assert.equal(policy.eligible(f.accounts[1]), true);
    const remaining = Date.parse(f.accounts[0][policy.FIELD]) - Date.now();
    assert.ok(remaining > policy.COOLDOWN_MS - 1000 && remaining <= policy.COOLDOWN_MS);
  });
}

test('overlay fails closed on unknown runtime', () => {
  assert.throws(() => overlay.patch('238.js', 'unknown'), /hash mismatch/);
});

// Actual deployed compiled account loop and executor call, not unused source.
test('deployed compiled runtime rotates same model through account store', { skip: !process.env.ROUTER_RUNTIME_FIXTURE }, async () => {
  const dir = process.env.ROUTER_RUNTIME_FIXTURE;
  const patched = name => overlay.patch(name, fs.readFileSync(`${dir}/${name}`, 'utf8'));
  const source = patched('9489.js');
  const start = source.indexOf('async function D(a,b,c=null,d=null,e=null,r=null)');
  const end = source.indexOf('[e,j]=B.then?', start);
  assert.ok(start > 0 && end > start);
  const f = fixture();
  const silent = new Proxy({}, { get: () => () => {} });
  const imports = name => { assert.equal(name, '/app/john-overlay/account-latency.cjs'); return {
    ...policy, run: (fn, args, signal, store) => policy.run(fn, args, signal, store, { timeoutMs: 10 })
  }; };
  const sandbox = { require: imports, Set, console, Date,
    i: { mA: async () => ({ provider: 'antigravity', model: 'gemini-3.8-flash-low' }) },
    f: { c1: async (_, excluded) => {
      const account = f.accounts.find(x => !excluded.has(x.id) && policy.eligible(x));
      return account && { ...account, connectionId: account.id };
    } },
    w: { checkAndRefreshToken: async (_, a) => ({ ...a, projectId: 'fixture' }) },
    h: { ...f.store, mt: async () => ({}) },
    j: { wk: async args => { f.calls.push(args.modelInfo.model); return core(args.connectionId === 'one' ? hanging : healthy, args); } },
    k: {}, l: {}, m: {}, t: {}, v: silent, g: {}, o: {}, n: { yj: () => new Response('unavailable', { status: 503 }) }, s: { gx: {} }
  };
  const run = vm.runInNewContext(`(${source.slice(start, end)})`, sandbox);
  const response = await run({ stream: true }, 'ag/gemini-3.8-flash-low');
  assert.match(await response.text(), /OK/);
  assert.deepEqual(f.calls, ['gemini-3.8-flash-low', 'gemini-3.8-flash-low']);
  assert.equal(policy.eligible(f.accounts[0]), false);
  // Same compiled loop: two stalls are bounded; third account never attempted.
  f.accounts.splice(0, f.accounts.length, { id: 'one' }, { id: 'two' }, { id: 'three' });
  f.calls.length = 0;
  sandbox.j.wk = async args => { f.calls.push(args.connectionId); return core(hanging, args); };
  const bounded = await run({ stream: true }, 'ag/gemini-3.8-flash-low');
  assert.equal(bounded.status, 503);
  assert.deepEqual(f.calls, ['one', 'two']);
  assert.equal(f.accounts[2][policy.FIELD], undefined);
  for (const account of f.accounts.slice(0, 2)) {
    const duration = Date.parse(account[policy.FIELD]) - Date.now();
    assert.ok(duration <= policy.COOLDOWN_MS && duration > policy.COOLDOWN_MS - 1000);
  }
  // Actual outer loop cancellation returns 499, without another attempt/penalty.
  f.accounts.splice(0, f.accounts.length, { id: 'one' }, { id: 'two' }, { id: 'three' });
  f.calls.length = 0;
  const cancel = new AbortController();
  sandbox.j.wk = async args => {
    f.calls.push(args.connectionId);
    const pending = core(hanging, args);
    cancel.abort();
    return pending;
  };
  const cancelled = await run({ stream: true }, 'ag/gemini-3.8-flash-low', null, { signal: cancel.signal });
  assert.equal(cancelled.status, 499);
  assert.deepEqual(f.calls, ['one']);
  assert.ok(f.accounts.every(a => !a[policy.FIELD]));
  const executorSource = patched('8895.js');
  assert.match(executorSource, /account-latency.cjs"\)\.execute\(a2/);
  assert.match(patched('238.js'), /account-latency.cjs"\)\.eligible\(a\)/);
  // Execute patched credential selector itself, retaining native auth/quota gate.
  const chunk = { exports: {} };
  vm.runInNewContext(patched('238.js'), { exports: chunk.exports, require: imports,
    Map, Set, Date, Promise, Object });
  const selected = {};
  const connections = [
    { id: 'slow', [policy.FIELD]: new Date(Date.now() + 10800000).toISOString() },
    { id: 'quota', modelLock_fixture: true }, { id: 'healthy' }
  ];
  const deps = {
    89718: { getProviderConnections: async () => connections, mt: async () => ({}) },
    39326: { B: async () => ({}) },
    12557: { Bl: a => !!a.modelLock_fixture, kJ: () => null },
    3662: {}, 40615: { rs: x => x, IS: {} }, 45974: { d0: () => new Map(), CY: () => null }, 7803: silent
  };
  const loader = id => deps[id];
  loader.d = (target, getters) => { for (const [key, get] of Object.entries(getters)) Object.defineProperty(target, key, { get }); };
  chunk.exports.modules[80238]({}, selected, loader);
  assert.equal((await selected.c1('antigravity', null, 'gemini-3.8-flash-low')).connectionId, 'healthy');
  connections[0][policy.FIELD] = new Date(0).toISOString();
  assert.equal((await selected.c1('antigravity', null, 'gemini-3.8-flash-low')).connectionId, 'slow');
  // Existing transactional store merges custom field; success normalization cannot clear it.
  const storeSource = fs.readFileSync(`${dir}/9100.js`, 'utf8');
  const normalizeStart = storeSource.indexOf('function h(a,b){if(b?.testStatus');
  const normalize = storeSource.slice(normalizeStart, storeSource.indexOf('function i(a){', normalizeStart));
  const successUpdate = vm.runInNewContext(`(${normalize})`)({ [policy.FIELD]: 'persisted', modelLock_quota: 'locked' }, { testStatus: 'active' });
  assert.equal(Object.hasOwn(successUpdate, policy.FIELD), false);
  assert.match(storeSource, /g=h\(f,b\),k=\{\.\.\.f,\.\.\.g,updatedAt:/);
  // Execute exact patched compiled executor expression under policy context.
  const expression = executorSource.match(/await require\("\/app\/john-overlay\/account-latency.cjs"\)\.execute\(a2,\{model:av[^;]+?providerOverrides:am\}\)/)[0];
  const execute = vm.runInNewContext(`(async()=>${expression})`, { require: imports, a2: healthy, av: 'gemini-3.8-flash-low', an: {}, aP: true, c: {}, ax: '', aU: '', a4: new AbortController(), d: silent, a5: {}, am: null });
  assert.match(await (await execute()).response.text(), /OK/);
});
