// John UI only: deliberately does not import the legacy server/transport/scheduler.
import http from 'node:http';
import path from 'node:path';
import fs from 'node:fs';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { hash } from '../../src/dashboard/config.js';
import { DashboardError } from '../../src/dashboard/service.js';
import { Storage } from '../../src/db.js';
import { createDashboard } from '../../src/dashboard/index.js';
import { serveWelcome } from '../../src/dashboard/welcome.js';

const root = process.env.JOHN_LEGACY_ROOT;
if (!root || process.env.DASHBOARD_AUTH !== 'cloudflare') throw new Error('John dashboard requires its existing Access configuration.');
const database = process.env.JOHN_DB_PATH || path.join(root, 'data/bot.db');
const store = new Storage(database);
const nativeRoot = process.env.JOHN_NATIVE_ROOT;
function native(payload) {
  return new Promise((resolve,reject)=>{
    const child=spawn(path.join(nativeRoot,'python'),['-I',fileURLToPath(new URL('./dashboard_native.py',import.meta.url))],{
      env:{...process.env,HERMES_HOME:path.join(nativeRoot,'home/profiles/owner'),
        JOHN_HERMES_SOURCE:path.join(nativeRoot,'hermes-source')},stdio:['pipe','pipe','ignore']});
    let output=''; const timer=setTimeout(()=>child.kill(),30000);
    child.stdout.on('data',chunk=>{output+=chunk;if(output.length>1500000)child.kill();});
    child.on('error',()=>{clearTimeout(timer);reject(new DashboardError('Adapter native tidak tersedia.',503));});
    child.on('close',code=>{clearTimeout(timer);try{const data=JSON.parse(output);if(code!==0||!data.ok)throw new Error();resolve(data.result);}
      catch{reject(new DashboardError('Data mungkin tersimpan, tetapi operasi Hermes belum terverifikasi. Periksa jadwal sebelum mengulang.',503));}});
    child.stdin.on('error',()=>{});child.stdin.end(JSON.stringify(payload));
  });
}
const dashboard = createDashboard(store, { root, skillsDir: path.join(root, 'skills'),
  async nativeAdapter({method,resource,body}) {
    if(!nativeRoot)return null;
    if(resource==='native')return {handled:true,result:await native(method==='GET'?{action:'snapshot'}:
      {action:'cron',operation:body.operation,job_id:body.job_id})};
    if(resource==='runtime')return {handled:true,result:{engine:'hermes',hermesConfigured:true,node:process.version,
      uptime:process.uptime(),memory:process.memoryUsage().rss,selfUpdate:false,journal:'wal'}};
    if(resource==='prompt') {
      const files=['home/SOUL.md','home/profiles/owner/SOUL.md'].map(name=>path.join(nativeRoot,name));
      const content=fs.readFileSync(files[1],'utf8');
      if(method==='GET')return {handled:true,result:{content,source:'Hermes native SOUL.md',revision:hash(content),
        draft:store.getSetting('dashboard.prompt.draft',''),history:store.db.prepare("SELECT id,created_at,label FROM dashboard_versions WHERE kind='prompt' ORDER BY id DESC LIMIT 100").all()}};
      if(body.action==='draft')return null;
      if(body.expected!==hash(content))throw new DashboardError('Prompt berubah. Muat ulang sebelum menyimpan.',409);
      let next=body.content;
      if(body.action==='rollback')next=store.db.prepare("SELECT content FROM dashboard_versions WHERE id=? AND kind='prompt'").get(Number(body.version))?.content;
      if(typeof next!=='string'||!next.trim()||next.length>200000)throw new DashboardError('Isi prompt tidak valid.');
      store.db.prepare('INSERT INTO dashboard_versions(kind,content,created_at,label) VALUES(?,?,?,?)').run('prompt',content,Date.now(),'Sebelum perubahan native');
      const originals=files.map(file=>fs.readFileSync(file));
      try {for(const file of files){fs.writeFileSync(file+'.dashboard-new',next,{mode:0o600});fs.renameSync(file+'.dashboard-new',file);}}
      catch(error){files.forEach((file,i)=>fs.writeFileSync(file,originals[i]));throw error;}
      store.db.prepare("DELETE FROM bot_settings WHERE key='dashboard.prompt.draft'").run();
      return {handled:true,result:{ok:true,revision:hash(next)}};
    }
    return null;
  },
  async afterMutation({resource,id,result}) {
    if(nativeRoot&&['todos','agenda'].includes(resource))await native({action:'reconcile',resource,id:Number(result.id||id)});
  }
});
if (!dashboard) throw new Error('John dashboard is not configured.');
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  if (serveWelcome(req, res, url)) return;
  if (url.pathname === '/dashboard' || url.pathname.startsWith('/dashboard/')) {
    await dashboard(req, res, url); return;
  }
  res.writeHead(404); res.end();
});
server.listen(4600, '127.0.0.1');
for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => server.close(() => {
  store.db.close(); process.exit(0);
}));
