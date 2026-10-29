import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import dns from "node:dns/promises";
import { createServer } from "../src/server.js";
import { Storage } from "../src/db.js";
import { activePrompt, externalMcpForTurn } from "../src/dashboard/config.js";
import { processChat } from "./helpers/hermes.js";
import { proposeSkill, syncDiskToDb } from "../src/skills_sync.js";

async function setup(t) {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'john-dashboard-'));
  const store=new Storage(':memory:');
  const password='dashboard-test-password-only';
  fs.mkdirSync(path.join(root,'config'));fs.writeFileSync(path.join(root,'config/system-prompt.md'),'Original John prompt {{CURRENT_TIME}}');
  const server=createServer(()=>{},{store,dashboardOptions:{root,password}});
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const origin=`http://127.0.0.1:${server.address().port}`;
  let cookie='',csrf='';
  t.after(()=>{server.closeAllConnections();server.close();store.db.close();fs.rmSync(root,{recursive:true,force:true});});
  async function request(resource,{method='GET',body,headers={}}={}){
    const response=await fetch(origin+'/dashboard/api/'+resource,{method,headers:{Origin:origin,'Content-Type':'application/json',Cookie:cookie,'X-CSRF-Token':csrf,...headers},...(body!==undefined?{body:JSON.stringify(body)}:{})});
    const result=await response.json();return {status:response.status,body:result,headers:response.headers};
  }
  async function login(){const response=await request('login',{method:'POST',body:{password}});cookie=response.headers.get('set-cookie').split(';')[0];csrf=response.body.csrf;return response;}
  return {root,store,password,origin,request,login};
}

test('Dashboard auth: all data requires owner session, origin and CSRF protect writes, logout revokes',async t=>{
  const x=await setup(t);
  assert.equal((await x.request('overview')).status,401);
  assert.equal((await x.request('login',{method:'POST',body:{password:x.password},headers:{Origin:'https://attacker.test'}})).status,403);
  const login=await x.login();assert.equal(login.status,200);
  assert.match(login.headers.get('set-cookie'),/HttpOnly; SameSite=Strict; Path=\/dashboard/);
  assert.equal((await x.request('overview')).status,200);
  assert.equal((await x.request('runtime',{method:'DELETE',body:{engine:'legacy'}})).status,405);
  assert.equal((await x.request('notes',{method:'POST',body:{scope:'user1',key:'a',content:'b'},headers:{'X-CSRF-Token':'wrong'}})).status,403);
  assert.equal((await x.request('logout',{method:'POST',body:{}})).status,200);
  assert.equal((await x.request('overview')).status,401);
  const page=await fetch(x.origin+'/dashboard');assert.equal(page.status,200);assert.match(page.headers.get('content-security-policy'),/script-src 'self'/);
  const model=await fetch(x.origin+'/dashboard/assets/john-frontier.png');
  assert.equal(model.status,200);assert.match(model.headers.get('content-type'),/image\/png/);
  assert.deepEqual([...Buffer.from(await model.arrayBuffer()).subarray(0,8)],[137,80,78,71,13,10,26,10]);
  const module=await fetch(x.origin+'/dashboard/vendor/three.module.js');
  assert.equal(module.status,200);assert.match(await module.text(),/three\.core\.min\.js/);
  const ascii=await fetch(x.origin+'/dashboard/vendor/AsciiEffect.js');
  assert.equal(ascii.status,200);assert.match(await ascii.text(),/export \{ AsciiEffect \}/);
  assert.equal((await fetch(x.origin+'/dashboard/vendor/unlisted.js')).status,404);
  assert.equal((await fetch(x.origin+'/dashboard/../../.env')).status,404);
});

test('Dashboard auth: failed logins are throttled',async t=>{
  const x=await setup(t);for(let i=0;i<5;i++)assert.equal((await x.request('login',{method:'POST',body:{password:'wrong'}})).status,401);
  assert.equal((await x.request('login',{method:'POST',body:{password:x.password}})).status,429);
});

test('Dashboard todos: mutations use real IDs and exact scope, CRUD shares bot storage',async t=>{
  const x=await setup(t);await x.login();
  const deleted=x.store.addTodo('100@g.us','Deleted');x.store.deleteTodo(deleted,'100@g.us',{rawId:true});
  const a=x.store.addTodo('100@g.us','Actual A'),b=x.store.addTodo('100@g.us','Actual B');
  assert.equal((await x.request('todos/'+a,{method:'PUT',body:{scope:'200@g.us',action:'complete'}})).status,404);
  assert.equal((await x.request('todos/'+a,{method:'PUT',body:{scope:'100@g.us',action:'complete'}})).status,200);
  assert.equal(x.store.getTodoRaw(a).done,1);assert.equal(x.store.getTodoRaw(b).done,0);
  const created=await x.request('todos',{method:'POST',body:{scope:'100@g.us',task:'New task',deadline:'2030-01-01T09:00:00+07:00'}});
  assert.equal(created.status,200);assert.equal(x.store.getTodoRaw(created.body.id).task,'New task');
  const listed=await x.request('todos?scope=200%40g.us');assert.equal(listed.body.length,0);
  assert.equal((await x.request('todos',{method:'POST',body:{scope:"' OR 1=1",task:'bad'}})).status,400);
});

test('Dashboard notes: exact deletion, case-normalized duplicate protection and group isolation',async t=>{
  const x=await setup(t);await x.login();
  x.store.saveNote('100@g.us','bank','one');x.store.saveNote('100@g.us','bank_lain','two');x.store.saveNote('200@g.us','bank','other group');
  const rows=(await x.request('notes?scope=100%40g.us')).body;
  await x.request('notes/'+rows.find(r=>r.key==='bank').id,{method:'DELETE',body:{scope:'100@g.us'}});
  assert.equal(x.store.listNotes('100@g.us').length,1);assert.equal(x.store.listNotes('200@g.us').length,1);
  assert.equal((await x.request('notes',{method:'POST',body:{scope:'100@g.us',key:'BANK_LAIN',content:'overwrite'}})).status,409);
  assert.equal(x.store.getNote('100@g.us','bank_lain').content,'two');
});

test('Dashboard agenda: raw scope, input validation, processing lock and explicit rearm',async t=>{
  const x=await setup(t);await x.login();
  const payload={scope:'100@g.us',message:'Meeting',remind_at:Date.now()+600000,task_type:'event',event_at:Date.now()+1200000,recurrence:null};
  const created=await x.request('agenda',{method:'POST',body:payload});assert.equal(created.status,200);
  const id=created.body.id;x.store.claimReminder(id);
  assert.equal((await x.request('agenda/'+id,{method:'DELETE',body:{scope:'100@g.us'}})).status,409);
  x.store.markReminderDone(id);
  assert.equal((await x.request('agenda/'+id,{method:'PUT',body:{...payload,rearm:true}})).status,200);
  assert.equal(x.store.getReminderById(id).status,'pending');
  assert.equal((await x.request('agenda',{method:'POST',body:{...payload,recurrence:'monthly'}})).status,400);
});

test('Dashboard prompt: draft is separate, activation checks revisions and rollback restores',async t=>{
  const x=await setup(t);await x.login();
  const original=(await x.request('prompt')).body;
  await x.request('prompt',{method:'PUT',body:{action:'draft',content:'Draft only'}});
  assert.equal(activePrompt(x.store,x.root).content,original.content);
  assert.equal((await x.request('prompt',{method:'PUT',body:{content:'New active prompt',expected:original.revision}})).status,200);
  assert.equal(activePrompt(x.store,x.root).content,'New active prompt');
  assert.equal((await x.request('prompt',{method:'PUT',body:{content:'Stale write',expected:original.revision}})).status,409);
  const changed=(await x.request('prompt')).body;
  assert.equal((await x.request('prompt',{method:'PUT',body:{action:'rollback',expected:changed.revision,version:changed.history[0].id}})).status,200);
  assert.equal(activePrompt(x.store,x.root).content,original.content);
});

test('Dashboard skills: saves sync to disk, versions survive rollback and proposals need review',async t=>{
  const x=await setup(t);await x.login();
  const first={name:'test_skill',description:'A reusable SOP',content:'Original content'};
  assert.equal((await x.request('skills',{method:'POST',body:first})).status,200);
  const skill=(await x.request('skills')).body.find(s=>s.name===first.name);
  assert.equal((await x.request('skills/test_skill',{method:'PUT',body:{...first,content:'Changed content',expected:skill.revision}})).status,200);
  assert.equal((await x.request('skills/test_skill',{method:'PUT',body:{...first,content:'Stale',expected:skill.revision}})).status,409);
  assert.equal((await x.request('skills/test_skill',{method:'PUT',body:{action:'rollback',version:1}})).status,200);
  syncDiskToDb(x.store,path.join(x.root,'skills'));assert.equal(x.store.getSkill('test_skill').prompt_template,'Original content');
  proposeSkill('review_me','Review description','Read this SOP before approval',{proposalsDir:path.join(x.root,'skills/.proposals')});
  assert.match((await x.request('proposals')).body.pending[0].content,/Read this SOP/);
  assert.equal((await x.request('proposals/review_me',{method:'PUT',body:{action:'approve'}})).status,200);
  assert.ok(x.store.getSkill('review_me'));
  assert.equal((await x.request('skills/test_skill',{method:'DELETE',body:{}})).status,200);
  assert.ok((await x.request('skills')).body.find(s=>s.name==='test_skill').archived);
  assert.equal((await x.request('skills/test_skill',{method:'PUT',body:{action:'rollback',version:1}})).status,200);
  assert.equal(x.store.getSkill('test_skill').prompt_template,'Original content');
  assert.equal((await x.request('skills',{method:'POST',body:{...first,name:'../../escape'}})).status,400);
});

test('Dashboard vault: private ownership, safe download, metadata and soft archive',async t=>{
  const x=await setup(t);const login=await x.login();
  const payload={scope:'6281234567890@c.us',filename:'test.html',category:'documents',summary:'Document summary',base64:Buffer.from('<script>alert(1)</script>').toString('base64')};
  const created=await x.request('vault',{method:'POST',body:payload});assert.equal(created.status,200);
  const row=(await x.request('vault?scope='+encodeURIComponent(payload.scope))).body[0];assert.equal(row.owner_id,'6281234567890');
  const downloaded=await fetch(x.origin+'/dashboard/api/download/'+row.id,{headers:{Cookie:login.headers.get('set-cookie').split(';')[0]}});
  assert.equal(downloaded.status,200);assert.match(downloaded.headers.get('content-disposition'),/^attachment/);assert.match(downloaded.headers.get('content-security-policy'),/sandbox/);
  assert.equal(await downloaded.text(),'<script>alert(1)</script>');
  assert.equal((await x.request('vault',{method:'POST',body:{...payload,scope:'100@g.us'}})).status,400);
  assert.equal((await x.request('vault/'+row.id,{method:'PUT',body:{scope:row.owner_id,filename:'bad',category:'../../escape'}})).status,400);
  await x.request('vault/'+row.id,{method:'DELETE',body:{scope:row.owner_id}});
  assert.equal((await x.request('vault')).body.length,0);assert.ok(x.store.getVaultFileById(row.id).deleted_at);
  assert.equal((await x.request('vault-archive')).body.length,1);
  assert.equal((await x.request('vault/'+row.id,{method:'PUT',body:{scope:row.owner_id,action:'restore'}})).status,200);
  assert.equal((await x.request('vault')).body.length,1);
});

test('Dashboard MCP: reserved names/private URLs rejected; secret references reach isolated workers without leaking API values',async t=>{
  const x=await setup(t);await x.login();
  const current=(await x.request('mcp')).body;
  for(const server of [{name:'john',url:'https://example.com/mcp'},{name:'test',url:'http://127.0.0.1:80/mcp'},{name:'test',url:'https://example.com/mcp',authEnv:'GEMINI_KEYS'}])assert.equal((await x.request('mcp',{method:'PUT',body:{expected:current.revision,servers:[server]}})).status,400);
  t.mock.method(dns,'lookup',async()=>[{address:'93.184.216.34',family:4}]);
  process.env.MCP_DASH_TEST='temporary-test-value';t.after(()=>delete process.env.MCP_DASH_TEST);
  assert.equal((await x.request('mcp',{method:'PUT',body:{expected:current.revision,servers:[{name:'sample',url:'https://example.com/mcp',authEnv:'MCP_DASH_TEST',enabled:true}]}})).status,200);
  const saved=(await x.request('mcp')).body;
  assert.doesNotMatch(JSON.stringify(saved),/temporary-test-value/);
  const workers=await externalMcpForTurn(x.store);assert.equal(workers[0].headers.Authorization,'Bearer temporary-test-value');
  assert.equal((await x.request('mcp',{method:'PUT',body:{expected:current.revision,servers:[]}})).status,409);
});

test('Dashboard monitoring records actual chat turns; Hermes is the only runtime and secrets stay redacted',async t=>{
  const x=await setup(t);await x.login();
  x.store.setSetting('dashboard.prompt.active','Dashboard persona');
  const reply=await processChat({execute:async()=>({candidates:[{content:{role:'model',parts:[{text:'A test response'}]}}]})},'What is a task?',{store:x.store,chatId:'100@g.us',cascade:['dashboard-test-model']});
  assert.equal(reply,'A test response');
  const activity=(await x.request('activity')).body;assert.equal(activity.runs.length,1);assert.equal(activity.runs[0].chat_id,'100@g.us');
  assert.equal((await x.request('runtime',{method:'PUT',body:{engine:'legacy'}})).status,400);
  x.store.setSetting('dashboard.engine','legacy');
  assert.equal((await x.request('runtime')).body.engine,'hermes');
  assert.equal((await x.request('runtime',{method:'PUT',body:{engine:'hermes'}})).status,400, 'Missing bridge configuration must be rejected');
  assert.equal((await x.request('runtime',{method:'PUT',body:{engine:'not-an-engine'}})).status,400);
});
