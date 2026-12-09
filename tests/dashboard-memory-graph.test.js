import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createDashboard } from '../src/dashboard/index.js';
import { Storage } from '../src/db.js';
import { DashboardError } from '../src/dashboard/service.js';
import { createNativeAdapter } from '../native/scripts/john_dashboard.mjs';

test('Memory routes retain owner auth, CSRF, same-origin and JSON boundaries', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'john-memory-http-'));
  const store = new Storage(':memory:');
  const calls = [];
  const dashboard = createDashboard(store, { root, password: 'memory-fixture-password',
    nativeAdapter: async request => {
      calls.push(request);
      if (request.resource !== 'memory') return null;
      if (request.id === 'note' && request.method === 'PUT' && request.body.revision === 'stale')
        throw new DashboardError('Catatan berubah. Muat ulang sebelum menyimpan.', 409);
      return { handled: true, result: { fixture: request.id } };
    } });
  const server = http.createServer((req, res) => dashboard(req, res, new URL(req.url, 'http://localhost')));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  t.after(() => { server.closeAllConnections(); server.close(); store.db.close(); fs.rmSync(root, { recursive: true, force: true }); });
  let cookie = '', csrf = '';
  const call = (resource, method = 'GET', body, headers = {}) => fetch(origin + '/dashboard/api/' + resource, {
    method, headers: { Origin: origin, 'Content-Type': 'application/json', Cookie: cookie, 'X-CSRF-Token': csrf, ...headers },
    ...(body === undefined ? {} : { body: JSON.stringify(body) })
  });
  for (const route of ['memory/graph', 'memory/search?q=test', 'memory/note?path=facts%2Ftest.md'])
    assert.equal((await call(route)).status, 401);
  assert.equal(calls.length, 0);
  const login = await call('login', 'POST', { password: 'memory-fixture-password' });
  cookie = login.headers.get('set-cookie').split(';')[0]; csrf = (await login.json()).csrf;
  for (const route of ['memory/graph', 'memory/search?q=test', 'memory/note?path=facts%2Ftest.md'])
    assert.equal((await call(route)).status, 200);
  const before = calls.length;
  for (const [route, method] of [['memory/note', 'PUT'], ['memory/supersede', 'POST'], ['memory/reindex', 'POST']]) {
    assert.equal((await call(route, method, {}, { 'X-CSRF-Token': 'wrong' })).status, 403);
    assert.equal((await call(route, method, {}, { Origin: 'https://other.example' })).status, 403);
    assert.equal((await call(route, method, {}, { 'Content-Type': 'text/plain' })).status, 415);
    assert.equal((await call(route, method, {}, { 'Content-Type': 'application/jsonp' })).status, 415);
    assert.equal((await call(route, method, {})).status, 200);
  }
  assert.equal(calls.length, before + 3);
  assert.equal((await call('memory/note/extra')).status, 404);
  assert.equal((await call('memory/note/extra', 'PUT', {})).status, 404);
  const conflict = await call('memory/note', 'PUT', { revision: 'stale' });
  assert.equal(conflict.status, 409);
  assert.doesNotMatch(JSON.stringify(await conflict.json()), /Traceback|\/home\/|C:\\/);
  for (const name of ['memory-graph.js', 'memory-explorer.js']) {
    const response = await fetch(origin + '/dashboard/' + name);
    assert.equal(response.status, 200);
    assert.match(response.headers.get('content-type'), /^text\/javascript/);
    assert.equal(response.headers.get('content-security-policy'), "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");
  }
});

test('Native memory adapter forwards only exact method/subroute payloads', async () => {
  const payloads = [];
  const adapter = createNativeAdapter({ nativeRoot: '/fixture', store: {},
    requestNative: async (_root, payload) => { payloads.push(payload); return { fixture: true }; } });
  const invoke = (method, id, body = {}, query = '') => adapter({ method, resource: 'memory', id, body, params: new URLSearchParams(query) });
  await invoke('GET', 'graph', {}, 'include_superseded=1');
  await invoke('GET', 'search', {}, 'q=jadwal&folders=facts,people&limit=12');
  await invoke('GET', 'note', {}, 'path=facts%2Fjadwal.md');
  await invoke('PUT', 'note', { path: 'facts/jadwal.md', content: 'New', revision: 'a'.repeat(64), nativeRoot: '/bad' });
  await invoke('POST', 'supersede', { path: 'facts/jadwal.md', superseded_by: 'facts/new.md' });
  await invoke('POST', 'reindex');
  assert.deepEqual(payloads, [
    { action: 'memory_graph', include_superseded: true },
    { action: 'memory_search', query: 'jadwal', folders: ['facts', 'people'], limit: 12, include_superseded: false },
    { action: 'memory_note', path: 'facts/jadwal.md' },
    { action: 'memory_save', path: 'facts/jadwal.md', content: 'New', revision: 'a'.repeat(64) },
    { action: 'memory_supersede', path: 'facts/jadwal.md', superseded_by: 'facts/new.md' },
    { action: 'memory_reindex' }
  ]);
  await assert.rejects(invoke('GET', 'note/extra'), error => error.status === 404);
  await assert.rejects(invoke('POST', 'note'), error => error.status === 405);
  await assert.rejects(invoke('PUT', 'note', { path: 'facts/jadwal.md', content: 'New' }), error => error.status === 400);
  await assert.rejects(invoke('PUT', 'note', { path: 'facts/jadwal.md', content: 'é'.repeat(25001), revision: 'a'.repeat(64) }), error => error.status === 400);
  await assert.rejects(invoke('GET', 'graph', {}, 'include_superseded=yes'), error => error.status === 400);
  assert.equal(payloads.length, 6);
});

test('Native structured errors use fixed public messages and retain crash fallback', async () => {
  const { decodeNativeResponse } = await import('../native/scripts/john_dashboard.mjs');
  assert.equal(typeof decodeNativeResponse, 'function');
  for (const status of [400, 403, 404, 409]) {
    assert.throws(() => decodeNativeResponse(JSON.stringify({ ok: false, error_status: status,
      error_message: 'Traceback /home/private/credentials.json secret' }), 1, 'memory_save'), error =>
      error.status === status && !/Traceback|private|secret/.test(error.message));
  }
  assert.deepEqual(decodeNativeResponse('{"ok":true,"result":{"saved":true}}', 0, 'memory_save'), { saved: true });
  for (const [output, code] of [['not json', 1], ['{"ok":false,"error_status":500}', 1], ['{"ok":true,"result":{}}', 1]])
    assert.throws(() => decodeNativeResponse(output, code, 'memory_save'), error => error.status === 503);
  for (const status of ['toString', '__proto__', '409'])
    assert.throws(() => decodeNativeResponse(JSON.stringify({ ok: false, error_status: status }), 1, 'memory_save'), error => error.status === 503);
});

test('Memory CRUD/sync subroutes forward payloads and Perbarui lives in topbar', async () => {
  const payloads = [];
  const adapter = createNativeAdapter({ nativeRoot: '/fixture', store: {},
    requestNative: async (_root, payload) => { payloads.push(payload); return { ok: true }; } });
  const invoke = (method, id, body = {}) => adapter({ method, resource: 'memory', id, body, params: new URLSearchParams() });
  await invoke('POST', 'create', { folder: 'facts', slug: 'baru', title: 'Baru', content: '# Baru' });
  await invoke('POST', 'restore', { path: 'facts/baru.md' });
  await invoke('POST', 'delete', { path: 'facts/baru.md', revision: 'b'.repeat(64) });
  await invoke('POST', 'sync', {});
  assert.deepEqual(payloads, [
    { action: 'memory_create', folder: 'facts', slug: 'baru', title: 'Baru', content: '# Baru' },
    { action: 'memory_restore', path: 'facts/baru.md' },
    { action: 'memory_delete', path: 'facts/baru.md', revision: 'b'.repeat(64) },
    { action: 'memory_sync' },
  ]);
  await assert.rejects(invoke('POST', 'delete', { path: 'facts/baru.md', revision: 'bad' }), error => error.status === 400);
  const html = fs.readFileSync(new URL('../dashboard/index.html', import.meta.url), 'utf8');
  assert.match(html, /class="top-actions">[\s\S]*id="refresh"[\s\S]*id="logout"/);
  const appJs = fs.readFileSync(new URL('../dashboard/app.js', import.meta.url), 'utf8');
  assert.match(appJs, /const memoryView = \(\) => state\.page === 'knowledge';/);
  assert.doesNotMatch(appJs, /'memory-graph','Graf Memori'/);
});
