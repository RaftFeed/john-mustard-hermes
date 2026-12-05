// John UI only: deliberately does not import the legacy server/transport/scheduler.
import http from 'node:http';
import path from 'node:path';
import fs from 'node:fs';
import { spawn } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { hash } from '../../src/dashboard/config.js';
import { DashboardError } from '../../src/dashboard/service.js';
import { Storage } from '../../src/db.js';
import { createDashboard } from '../../src/dashboard/index.js';
import { serveWelcome } from '../../src/dashboard/welcome.js';

function runNative(nativeRoot, payload) {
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

export function createNativeAdapter({ nativeRoot, store }) {
  return async function nativeAdapter({ method, resource, body }) {
    if (!nativeRoot) return null;
    if (resource === 'native') {
      return {
        handled: true,
        result: await runNative(nativeRoot, method === 'GET' ? { action: 'snapshot' } :
          { action: 'cron', operation: body.operation, job_id: body.job_id })
      };
    }
    if (resource === 'runtime') {
      return {
        handled: true,
        result: {
          engine: 'hermes', hermesConfigured: true, node: process.version,
          uptime: process.uptime(), memory: process.memoryUsage().rss, selfUpdate: false, journal: 'wal'
        }
      };
    }
    if (resource === 'prompt') {
      const files = ['home/SOUL.md', 'home/profiles/owner/SOUL.md'].map(name => path.join(nativeRoot, name));
      const content = fs.readFileSync(files[1], 'utf8');
      if (method === 'GET') {
        return {
          handled: true,
          result: {
            content,
            source: 'Hermes native SOUL.md',
            readOnly: true,
            revision: hash(content),
            draft: store.getSetting('dashboard.prompt.draft', ''),
            history: store.db.prepare("SELECT id,created_at,label FROM dashboard_versions WHERE kind='prompt' ORDER BY id DESC LIMIT 100").all()
          }
        };
      }
      throw new DashboardError('SOUL.md dibekukan (frozen.py) dan dikelola lewat Git; edit di repo agar tidak tertimpa deploy.', 403);
    }
    return null;
  };
}

if (process.argv[1] && import.meta.url === pathToFileURL(fs.realpathSync(process.argv[1])).href) {
  const root = process.env.JOHN_LEGACY_ROOT;
  if (!root || process.env.DASHBOARD_AUTH !== 'cloudflare') throw new Error('John dashboard requires its existing Access configuration.');
  const database = process.env.JOHN_DB_PATH || path.join(root, 'data/bot.db');
  const store = new Storage(database);
  const nativeRoot = process.env.JOHN_NATIVE_ROOT;
  const dashboard = createDashboard(store, {
    root,
    skillsDir: path.join(root, 'skills'),
    nativeAdapter: createNativeAdapter({ nativeRoot, store }),
    async afterMutation({ resource, id, result }) {
      if (nativeRoot && ['todos', 'agenda'].includes(resource)) {
        await runNative(nativeRoot, { action: 'reconcile', resource, id: Number(result.id || id) });
      }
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
}
