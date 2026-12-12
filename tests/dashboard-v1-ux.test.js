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

test('Dashboard local-machine API enforces owner auth/CSRF and forwards status/policy/approve', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'john-local-api-'));
  const nativeRoot = path.join(root, 'native');
  fs.mkdirSync(path.join(nativeRoot, 'home/profiles/owner'), { recursive: true });
  const store = new Storage(':memory:');
  const calls = [];
  const requestNative = async (_root, payload) => {
    calls.push(payload);
    if (payload.action === 'local_machine_status') return { configured: true, connected: true, health: { read_only_auto: false }, pending: [] };
    if (payload.action === 'local_machine_policy') return { ok: true, read_only_auto: payload.read_only_auto };
    if (payload.action === 'local_machine_approve') return { status: 'executed', approval_id: payload.approval_id };
    return null;
  };
  const dashboard = createDashboard(store, {
    root,
    password: 'test-password-for-local-machine',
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

  assert.equal((await req('local-machine')).status, 401);
  const login = await req('login', 'POST', { password: 'test-password-for-local-machine' });
  cookie = login.headers.get('set-cookie').split(';')[0];
  csrf = (await login.json()).csrf;

  assert.equal((await req('local-machine', 'POST', { action: 'policy', read_only_auto: true }, { 'X-CSRF-Token': 'bad' })).status, 403);
  assert.equal(calls.length, 0);

  const statusRes = await req('local-machine');
  assert.equal(statusRes.status, 200);
  assert.equal((await statusRes.json()).connected, true);

  const policyRes = await req('local-machine', 'POST', { action: 'policy', read_only_auto: true, ttl_minutes: 30 });
  assert.equal(policyRes.status, 200);
  assert.equal((await policyRes.json()).read_only_auto, true);

  const approveRes = await req('local-machine', 'POST', { action: 'approve', approval_id: 'abc123' });
  assert.equal(approveRes.status, 200);
  assert.equal((await approveRes.json()).status, 'executed');
});
