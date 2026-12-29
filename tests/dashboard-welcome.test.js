import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import { serveWelcome } from '../src/dashboard/welcome.js';

test('Public welcome serves only explicit static routes; dashboard and API are never public', async t => {
  const server=http.createServer((req,res)=>{if(!serveWelcome(req,res,new URL(req.url,'http://localhost'))){res.writeHead(404);res.end();}});
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  t.after(()=>{server.closeAllConnections();server.close();});
  const base='http://127.0.0.1:'+server.address().port;
  const response=await fetch(base+'/');
  assert.equal(response.status,200);
  assert.match(await response.text(),/href="\/dashboard#overview"/);
  assert.match(response.headers.get('content-security-policy'),/default-src 'none'/);
  for(const route of ['/welcome/style.css','/welcome/icon.png','/welcome/JohnNarrow.ttf']) assert.equal((await fetch(base+route)).status,200);
  for(const route of ['/dashboard/api/overview','/welcome/api/session','/welcome/index.html','/health','/mcp','/welcome/%2e%2e/config/system-prompt.md']) assert.equal((await fetch(base+route)).status,404);
  assert.equal((await fetch(base+'/',{method:'POST'})).status,404);
});

test('Every file the welcome page loads is one the public tunnel lets through', () => {
  const doc=fs.readFileSync(new URL('../docs/PUBLIC_DASHBOARD.md',import.meta.url),'utf8');
  const tunnel=new RegExp(doc.match(/public (\^\/\(\?:welcome\S+)/)[1]);
  const pages=['welcome.html','welcome.css'].map(file=>fs.readFileSync(new URL('../dashboard/'+file,import.meta.url),'utf8')).join('\n');
  const loaded=[...new Set(pages.match(/\/welcome\/[\w.-]+/g))];
  assert.ok(loaded.length>=3);
  for(const path of loaded) assert.match(path,tunnel);
});
