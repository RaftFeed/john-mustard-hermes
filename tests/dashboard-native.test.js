import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createDashboard } from '../src/dashboard/index.js';
import { Storage } from '../src/db.js';
import { createNativeAdapter } from '../native/scripts/john_dashboard.mjs';

test('Native adapter remains behind dashboard auth/CSRF and reports failed reconciliation honestly',async t=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'john-native-ui-'));
  const store=new Storage(':memory:');
  const calls=[];
  const dashboard=createDashboard(store,{root,password:'test-password-for-native-ui',
    nativeAdapter:async request=>{calls.push(request);return request.resource==='native'?{handled:true,result:{jobs:[]}}:null;},
    afterMutation:async()=>{throw new Error('synthetic reconciliation failure');}});
  const server=http.createServer((req,res)=>dashboard(req,res,new URL(req.url,'http://localhost')));
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const origin=`http://127.0.0.1:${server.address().port}`;
  t.after(()=>{server.closeAllConnections();server.close();store.db.close();fs.rmSync(root,{recursive:true,force:true});});
  let cookie='',csrf='';
  async function request(resource,method='GET',body,override={}){
    return fetch(origin+'/dashboard/api/'+resource,{method,headers:{Origin:origin,'Content-Type':'application/json',Cookie:cookie,'X-CSRF-Token':csrf,...override},...(body?{body:JSON.stringify(body)}:{})});
  }
  assert.equal((await request('native')).status,401);assert.equal(calls.length,0);
  const login=await request('login','POST',{password:'test-password-for-native-ui'});
  cookie=login.headers.get('set-cookie').split(';')[0];csrf=(await login.json()).csrf;
  assert.equal((await request('native','PUT',{operation:'pause',job_id:'fixture'},{'X-CSRF-Token':'wrong'})).status,403);
  assert.equal(calls.length,0);
  const native=await request('native');assert.equal(native.status,200);assert.deepEqual(await native.json(),{jobs:[]});
  const saved=await request('todos','POST',{scope:'15551230001',task:'Saved despite cron failure'});
  assert.equal(saved.status,400);
  assert.equal(store.db.prepare('SELECT task FROM todos').get().task,'Saved despite cron failure');
});

test('John dashboard-only launcher never starts legacy transport or scheduler',()=>{
  const launcher=fs.readFileSync('native/scripts/john_dashboard.mjs','utf8');
  assert.doesNotMatch(launcher,/from ['"]\.\.\/\.\.\/src\/(?:server|queue|scheduler|waha|index)\.js['"]/);
  assert.match(launcher,/DASHBOARD_AUTH !== 'cloudflare'/);
});

test('John dashboard serves native SOUL.md as read-only and rejects prompt writes/rollbacks with 403', async t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'john-native-prompt-'));
  const nativeRoot = path.join(root, 'native');
  fs.mkdirSync(path.join(nativeRoot, 'home/profiles/owner'), { recursive: true });
  const defaultSoul = path.join(nativeRoot, 'home/SOUL.md');
  const ownerSoul = path.join(nativeRoot, 'home/profiles/owner/SOUL.md');
  fs.writeFileSync(defaultSoul, 'Frozen SOUL content\n');
  fs.writeFileSync(ownerSoul, 'Frozen SOUL content\n');
  const store = new Storage(':memory:');
  const dashboard = createDashboard(store, {
    root,
    password: 'test-password-for-native-ui',
    nativeAdapter: createNativeAdapter({ nativeRoot, store })
  });
  const server = http.createServer((req, res) => dashboard(req, res, new URL(req.url, 'http://localhost')));
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const origin = `http://127.0.0.1:${server.address().port}`;
  t.after(() => { server.closeAllConnections(); server.close(); store.db.close(); fs.rmSync(root, { recursive: true, force: true }); });

  const login = await fetch(origin + '/dashboard/api/login', {
    method: 'POST',
    headers: { Origin: origin, 'Content-Type': 'application/json' },
    body: JSON.stringify({ password: 'test-password-for-native-ui' })
  });
  const cookie = login.headers.get('set-cookie').split(';')[0];
  const csrf = (await login.json()).csrf;

  const call = (method, body) => fetch(origin + '/dashboard/api/prompt', {
    method,
    headers: { Origin: origin, 'Content-Type': 'application/json', Cookie: cookie, 'X-CSRF-Token': csrf },
    ...(body ? { body: JSON.stringify(body) } : {})
  });

  const got = await call('GET');
  assert.equal(got.status, 200);
  const data = await got.json();
  assert.equal(data.content, 'Frozen SOUL content\n');
  assert.equal(data.readOnly, true);

  for (const payload of [
    { content: 'Edited', expected: data.revision },
    { action: 'rollback', version: 1, expected: data.revision },
    { action: 'draft', content: 'Draft' }
  ]) {
    const res = await call('PUT', payload);
    assert.equal(res.status, 403);
    const err = await res.json();
    assert.equal(err.error, 'SOUL.md dibekukan (frozen.py) dan dikelola lewat Git; edit di repo agar tidak tertimpa deploy.');
  }
  assert.equal(fs.readFileSync(defaultSoul, 'utf8'), 'Frozen SOUL content\n');
  assert.equal(fs.readFileSync(ownerSoul, 'utf8'), 'Frozen SOUL content\n');
});

test('reopening dashboard storage preserves pending agenda times and task types', t => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'john-agenda-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const file = path.join(root, 'agenda.db');
  const { db } = new Storage(file);
  const minute = 60_000;
  const now = Date.now();
  const query = "SELECT remind_at, event_at, task_type FROM reminders WHERE status = 'pending' ORDER BY id";
  let before;
  try {
    const insert = db.prepare(
      'INSERT INTO reminders (chat_id, message, remind_at, event_at, task_type) VALUES (?, ?, ?, ?, ?)'
    );
    insert.run('user', 'Kolokium', now - 5 * minute, now + 55 * minute, 'event');
    insert.run('user', 'Seminar', now + 90 * minute, now + 120 * minute, 'event');
    insert.run('user', 'Rapat', now + 180 * minute, null, 'reminder');
    before = db.prepare(query).all();
  } finally {
    db.close();
  }

  const reopened = new Storage(file);
  let after;
  try { after = reopened.db.prepare(query).all(); }
  finally { reopened.db.close(); } // Windows cannot remove the folder while the file is open.
  assert.deepEqual(after, before);
});
