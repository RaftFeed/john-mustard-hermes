import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createDashboard } from '../src/dashboard/index.js';
import { Storage } from '../src/db.js';
import { createNativeAdapter } from '../native/scripts/john_dashboard.mjs';

test('Dashboard serves PWA manifest and static-only service worker with security headers', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'john-pwa-'));
  const store = new Storage(':memory:');
  const dashboard = createDashboard(store, { root, password: 'test-password-for-pwa' });
  const server = http.createServer((req, res) => dashboard(req, res, new URL(req.url, 'http://localhost')));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  t.after(() => { server.closeAllConnections(); server.close(); store.db.close(); fs.rmSync(root, { recursive: true, force: true }); });

  const manifestRes = await fetch(`${origin}/dashboard/manifest.webmanifest`);
  assert.equal(manifestRes.status, 200);
  assert.match(manifestRes.headers.get('content-type') || '', /application\/manifest\+json/);
  const manifest = await manifestRes.json();
  assert.equal(manifest.start_url, '/dashboard/');
  assert.equal(manifest.display, 'standalone');

  const swRes = await fetch(`${origin}/dashboard/sw.js`);
  assert.equal(swRes.status, 200);
  assert.match(swRes.headers.get('content-type') || '', /text\/javascript/);
  const swText = await swRes.text();
  assert.match(swText, /\/dashboard\/api\//);
  assert.match(swText, /request\.mode === 'navigate'/);
});

test('Dashboard backup API enforces owner auth/CSRF and streams verified tar.gz with sandbox CSP', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'john-backup-api-'));
  const nativeRoot = path.join(root, 'native');
  fs.mkdirSync(path.join(nativeRoot, 'home/profiles/owner'), { recursive: true });
  const store = new Storage(':memory:');
  const archiveFile = path.join(root, 'john-backup-test.tar.gz');
  fs.writeFileSync(archiveFile, Buffer.from('1f8b0800', 'hex'));

  const requestNative = async (_root, payload) => {
    if (payload.action === 'backup_list') {
      return { backups: [{ id: 'john-backup-test', created_at: '2026-12-13T00:00:00Z', version: 2, files: 3, total_bytes: 1200, has_archive: true, verified: true }] };
    }
    if (payload.action === 'backup_create') {
      return { id: 'john-backup-test', created_at: '2026-12-13T00:00:00Z', version: 2, files: 3, total_bytes: 1200, has_archive: true, verified: true };
    }
    if (payload.action === 'backup_archive') {
      return { file: archiveFile, name: 'john-backup-test.tar.gz' };
    }
    return null;
  };

  const dashboard = createDashboard(store, {
    root,
    password: 'test-password-for-backup',
    nativeAdapter: createNativeAdapter({ nativeRoot, store, requestNative }),
  });
  const server = http.createServer((req, res) => dashboard(req, res, new URL(req.url, 'http://localhost')));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  t.after(() => { server.closeAllConnections(); server.close(); store.db.close(); fs.rmSync(root, { recursive: true, force: true }); });

  let cookie = '', csrf = '';
  const req = (resource, method = 'GET', body, override = {}) => fetch(`${origin}/dashboard/api/${resource}`, {
    method,
    headers: { Origin: origin, 'Content-Type': 'application/json', Cookie: cookie, 'X-CSRF-Token': csrf, ...override },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });

  assert.equal((await req('backup')).status, 401);
  assert.equal((await req('backup', 'POST', {})).status, 401);

  const login = await req('login', 'POST', { password: 'test-password-for-backup' });
  cookie = login.headers.get('set-cookie').split(';')[0];
  csrf = (await login.json()).csrf;

  assert.equal((await req('backup', 'POST', {}, { 'X-CSRF-Token': 'bad' })).status, 403);

  const listRes = await req('backup');
  assert.equal(listRes.status, 200);
  const listed = await listRes.json();
  assert.equal(listed.backups[0].id, 'john-backup-test');

  const createRes = await req('backup', 'POST', {});
  assert.equal(createRes.status, 200);
  assert.equal((await createRes.json()).verified, true);

  const dlRes = await req('backup/john-backup-test');
  assert.equal(dlRes.status, 200);
  assert.equal(dlRes.headers.get('content-security-policy'), "sandbox; default-src 'none'");
  assert.match(dlRes.headers.get('content-disposition') || '', /john-backup-test\.tar\.gz/);
  assert.equal((await dlRes.arrayBuffer()).byteLength, 4);
});

test('Dashboard scopes include all contacts, resolve bidirectional LIDs, and reject one-way LIDs', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'john-scopes-lid-'));
  const sessionDir = path.join(root, 'session');
  fs.mkdirSync(sessionDir, { recursive: true });
  // Bidirectional verified pair: 6285236467838 <-> 51934979461357@lid
  fs.writeFileSync(path.join(sessionDir, 'lid-mapping-6285236467838.json'), JSON.stringify('51934979461357'));
  fs.writeFileSync(path.join(sessionDir, 'lid-mapping-51934979461357_reverse.json'), JSON.stringify('6285236467838'));
  // One-way unverified pair: 628111222333 -> 999888777666 (no reverse)
  fs.writeFileSync(path.join(sessionDir, 'lid-mapping-628111222333.json'), JSON.stringify('999888777666'));

  const store = new Storage(':memory:');
  store.db.prepare("INSERT INTO contacts(name,phone,relationship,role,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET phone=excluded.phone, updated_at=excluded.updated_at").run('Rafid', '6285236467838', 'Owner', 'Owner', Date.now());
  store.db.prepare("INSERT INTO contacts(name,phone,relationship,role,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET phone=excluded.phone, updated_at=excluded.updated_at").run('Karimah', '6289514718700', 'Pacar', 'Pacar', Date.now());
  store.db.prepare("INSERT INTO todos(chat_id,task,done,created_at) VALUES (?,?,0,?)").run('51934979461357@lid', 'Task via LID', Date.now());
  store.db.prepare("INSERT INTO todos(chat_id,task,done,created_at) VALUES (?,?,0,?)").run('6285236467838', 'Task via phone', Date.now());
  store.db.prepare("INSERT INTO todos(chat_id,task,done,created_at) VALUES (?,?,0,?)").run('999888777666@lid', 'Unverified LID task', Date.now());

  const dashboard = createDashboard(store, { root, password: 'test-password-for-scopes', sessionDir });
  const server = http.createServer((req, res) => dashboard(req, res, new URL(req.url, 'http://localhost')));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  t.after(() => { server.closeAllConnections(); server.close(); store.db.close(); fs.rmSync(root, { recursive: true, force: true }); });

  const login = await fetch(`${origin}/dashboard/api/login`, {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify({ password: 'test-password-for-scopes' }),
  });
  const cookie = login.headers.get('set-cookie').split(';')[0];

  const scopesRes = await fetch(`${origin}/dashboard/api/scopes`, { headers: { Cookie: cookie } });
  assert.equal(scopesRes.status, 200);
  const scopes = await scopesRes.json();

  const rafid = scopes.find(s => s.value === '6285236467838');
  assert.equal(rafid?.label, 'Rafid');
  assert.ok(rafid?.aliases.includes('51934979461357@lid'));
  assert.equal(scopes.some(s => s.value === '51934979461357@lid'), false);
  assert.equal(scopes.find(s => s.value === '6289514718700')?.label, 'Karimah');
  assert.ok(scopes.some(s => s.value === '999888777666@lid'));

  const todosRes = await fetch(`${origin}/dashboard/api/todos?scope=6285236467838`, { headers: { Cookie: cookie } });
  const todos = await todosRes.json();
  assert.deepEqual(todos.map(t => t.task).sort(), ['Task via LID', 'Task via phone']);
});

test('Service worker prefers fresh static files and falls back to the cache offline', async () => {
  const source = fs.readFileSync(new URL('../dashboard/sw.js', import.meta.url), 'utf8');
  const listeners = {}, stored = new Map([['/dashboard/app.js', new Response('old')]]);
  const cache = { addAll: async () => {}, put: async (request, response) => { stored.set(new URL(request.url).pathname, response); } };
  const caches = { open: async () => cache, keys: async () => [], match: async request => stored.get(new URL(request.url).pathname)?.clone() };
  let online = true;
  const fetchStub = async () => { if (!online) throw new TypeError('offline'); return new Response('new'); };
  const self = { addEventListener: (type, fn) => { listeners[type] = fn; }, location: { origin: 'https://john.test' }, skipWaiting() {}, clients: { claim() {} } };
  new Function('self', 'caches', 'fetch', source)(self, caches, fetchStub);
  const ask = async path => {
    let answer; const waits = [];
    listeners.fetch({ request: new Request('https://john.test' + path), respondWith: value => { answer = value; }, waitUntil: value => waits.push(value) });
    const text = answer && await (await answer).text();
    await Promise.all(waits);
    return text;
  };
  assert.equal(await ask('/dashboard/app.js'), 'new');
  online = false;
  assert.equal(await ask('/dashboard/app.js'), 'new', 'the refreshed copy serves offline');
  assert.equal(await ask('/dashboard/api/overview'), undefined, 'API calls are never intercepted');
});

test('Every module and asset the dashboard page needs is served, and retired ones are gone', async t => {
  const store = new Storage(':memory:');
  const dashboard = createDashboard(store, { password: 'test-password-for-assets' });
  const server = http.createServer((req, res) => dashboard(req, res, new URL(req.url, 'http://localhost')));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => { server.closeAllConnections(); server.close(); store.db.close(); });
  const read = name => fs.readFileSync(new URL('../dashboard/' + name, import.meta.url), 'utf8');
  const wanted = new Set(['index.html', 'style.css', 'sw.js', 'portrait.js'].flatMap(name => read(name).match(/\/dashboard\/[\w./-]+\.(?:ttf|png|jpg|js|css|webmanifest)/g) || []));
  for (const name of ['app.js', 'memory-explorer.js']) for (const [, file] of read(name).matchAll(/(?:from |import\()'\.\/([\w-]+\.js)'/g)) wanted.add('/dashboard/' + file);
  assert.ok(wanted.has('/dashboard/view-model.js') && wanted.size > 8);
  for (const route of wanted) assert.equal((await fetch(`http://127.0.0.1:${server.address().port}${route}`)).status, 200, route);
  assert.equal((await fetch(`http://127.0.0.1:${server.address().port}/dashboard/vendor/three.module.js`)).status, 404);
});
