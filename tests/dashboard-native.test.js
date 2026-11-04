import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createDashboard } from '../src/dashboard/index.js';
import { Storage } from '../src/db.js';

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
