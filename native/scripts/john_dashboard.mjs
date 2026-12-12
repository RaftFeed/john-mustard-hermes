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

const memoryErrors = {
  400: 'Permintaan memori tidak valid.',
  403: 'Catatan ini tidak dapat diubah.',
  404: 'Catatan atau endpoint memori tidak ditemukan.',
  409: 'Catatan berubah. Muat ulang sebelum menyimpan.'
};

export function decodeNativeResponse(output, code, action = '') {
  const fallback = action.startsWith('memory_')
    ? 'Operasi memori belum terverifikasi. Muat ulang catatan sebelum mencoba lagi.'
    : 'Data mungkin tersimpan, tetapi operasi Hermes belum terverifikasi. Periksa jadwal sebelum mengulang.';
  let data;
  try { data = JSON.parse(output); } catch { throw new DashboardError(fallback, 503); }
  if (code === 0 && data?.ok === true && Object.hasOwn(data, 'result')) return data.result;
  if (action.startsWith('memory_') && data?.ok === false && Number.isInteger(data.error_status) && Object.hasOwn(memoryErrors,data.error_status))
    throw new DashboardError(memoryErrors[data.error_status], data.error_status);
  throw new DashboardError(fallback, 503);
}

function runNative(nativeRoot, payload) {
  return new Promise((resolve,reject)=>{
    const child=spawn(path.join(nativeRoot,'python'),['-I',fileURLToPath(new URL('./dashboard_native.py',import.meta.url))],{
      env:{...process.env,HERMES_HOME:path.join(nativeRoot,'home/profiles/owner'),
        JOHN_HERMES_SOURCE:path.join(nativeRoot,'hermes-source')},stdio:['pipe','pipe','ignore']});
    let output='', size=0, invalid=false;
    const timer=setTimeout(()=>{invalid=true;child.kill();},30000);
    child.stdout.setEncoding('utf8');
    child.stdout.on('data',chunk=>{size+=Buffer.byteLength(chunk);if(size>1500000){invalid=true;child.kill();return;}output+=chunk;});
    child.on('error',()=>{clearTimeout(timer);reject(new DashboardError('Adapter native tidak tersedia.',503));});
    child.on('close',code=>{clearTimeout(timer);try{resolve(decodeNativeResponse(invalid?'':output,code,payload.action));}
      catch(error){reject(error);}});
    child.stdin.on('error',()=>{});child.stdin.end(JSON.stringify(payload));
  });
}

export function createNativeAdapter({ nativeRoot, store, requestNative = runNative }) {
  return async function nativeAdapter({ method, resource, id, body = {}, params = new URLSearchParams() }) {
    if (!nativeRoot) return null;
    if (resource === 'memory') {
      const methods = {
        graph: ['GET'], search: ['GET'], note: ['GET','PUT'],
        create: ['POST'], restore: ['POST'], delete: ['POST'],
        supersede: ['POST'], reindex: ['POST'], sync: ['POST'],
      };
      if (!Object.hasOwn(methods,id)) throw new DashboardError('Endpoint memori tidak ditemukan.',404);
      if (!methods[id].includes(method)) throw new DashboardError('Metode memori tidak didukung.',405);
      const value = (input, label) => {
        if (typeof input !== 'string' || !input.trim() || input.length > 4096) throw new DashboardError(`${label} tidak valid.`,400);
        return input;
      };
      const include = () => {
        const input=params.get('include_superseded') ?? '0';
        if (!['0','1'].includes(input)) throw new DashboardError('Filter status memori tidak valid.',400);
        return input==='1';
      };
      let payload;
      if (id==='graph') payload={action:'memory_graph',include_superseded:include()};
      else if (id==='search') {
        const limit=Number(params.get('limit') ?? 8);
        if (!Number.isInteger(limit)||limit<1||limit>20) throw new DashboardError('Batas hasil memori tidak valid.',400);
        const folders=params.has('folders')?params.getAll('folders').flatMap(item=>item.split(',').filter(Boolean)):undefined;
        payload={action:'memory_search',query:value(params.get('q'),'Pencarian'),...(folders===undefined?{}:{folders}),limit,include_superseded:include()};
      } else if (id==='note'&&method==='GET') payload={action:'memory_note',path:value(params.get('path'),'Path catatan')};
      else if (id==='note') {
        if (typeof body.content!=='string'||Buffer.byteLength(body.content,'utf8')>50000||typeof body.revision!=='string'||!/^[a-f0-9]{64}$/i.test(body.revision))
          throw new DashboardError('Isi atau revisi catatan tidak valid.',400);
        payload={action:'memory_save',path:value(body.path,'Path catatan'),content:body.content,revision:body.revision};
      } else if (id==='create') {
        const content=body.content ?? '';
        if (typeof content!=='string'||Buffer.byteLength(content,'utf8')>50000)
          throw new DashboardError('Isi catatan tidak valid.',400);
        payload={
          action:'memory_create',
          folder:value(body.folder,'Folder catatan'),
          slug:value(body.slug,'Nama berkas catatan'),
          title:typeof body.title==='string'?body.title.slice(0,200):'',
          content,
        };
      } else if (id==='restore') payload={action:'memory_restore',path:value(body.path,'Path catatan')};
      else if (id==='delete') {
        if (typeof body.revision!=='string'||!/^[a-f0-9]{64}$/i.test(body.revision))
          throw new DashboardError('Revisi catatan tidak valid.',400);
        payload={action:'memory_delete',path:value(body.path,'Path catatan'),revision:body.revision};
      } else if (id==='supersede') payload={action:'memory_supersede',path:value(body.path,'Path catatan'),
        superseded_by:body.superseded_by?value(body.superseded_by,'Catatan pengganti'):''};
      else if (id==='sync') payload={action:'memory_sync'};
      else payload={action:'memory_reindex'};
      return {handled:true,result:await requestNative(nativeRoot,payload)};
    }
    if (resource === 'local-machine') {
      if (method === 'GET') {
        return { handled: true, result: await requestNative(nativeRoot, { action: 'local_machine_status' }) };
      }
      if (method === 'POST') {
        const op = body.action;
        if (!['approve', 'reject', 'policy'].includes(op)) {
          throw new DashboardError('Aksi local machine tidak valid.', 400);
        }
        if (op === 'policy') {
          if (typeof body.read_only_auto !== 'boolean') throw new DashboardError('read_only_auto harus boolean.', 400);
          return { handled: true, result: await requestNative(nativeRoot, {
            action: 'local_machine_policy',
            read_only_auto: body.read_only_auto,
            ...(body.ttl_minutes !== undefined ? { ttl_minutes: Number(body.ttl_minutes) } : {})
          }) };
        }
        if (typeof body.approval_id !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(body.approval_id)) {
          throw new DashboardError('ID persetujuan tidak valid.', 400);
        }
        return { handled: true, result: await requestNative(nativeRoot, { action: `local_machine_${op}`, approval_id: body.approval_id }) };
      }
      throw new DashboardError('Metode local machine tidak didukung.', 405);
    }
    if (resource === 'backup') {
      if (method === 'GET' && !id) {
        return { handled: true, result: await requestNative(nativeRoot, { action: 'backup_list' }) };
      }
      if (method === 'POST' && !id) {
        return { handled: true, result: await requestNative(nativeRoot, { action: 'backup_create' }) };
      }
      if (method === 'GET' && id) {
        if (!/^[a-zA-Z0-9_-]{1,80}$/.test(id)) throw new DashboardError('ID backup tidak valid.', 400);
        const info = await requestNative(nativeRoot, { action: 'backup_archive', id });
        return { handled: true, download: { file: info.file, name: info.name, contentType: 'application/gzip' } };
      }
      throw new DashboardError('Endpoint backup tidak ditemukan.', 404);
    }
    if (resource === 'native') {
      return {
        handled: true,
        result: await requestNative(nativeRoot, method === 'GET' ? { action: 'snapshot' } :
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
  const sessionDir = [
    process.env.JOHN_WHATSAPP_SESSION,
    nativeRoot ? path.join(nativeRoot, 'home/platforms/whatsapp/session') : '',
    nativeRoot ? path.join(nativeRoot, 'home/whatsapp/session') : '',
  ].find(dir => dir && fs.existsSync(dir)) || '';
  const dashboard = createDashboard(store, {
    root,
    skillsDir: path.join(root, 'skills'),
    sessionDir,
    nativeAdapter: createNativeAdapter({ nativeRoot, store }),
    async afterMutation({ resource, id, result }) {
      if (nativeRoot && ['todos', 'agenda'].includes(resource)) {
        await runNative(nativeRoot, { action: 'reconcile', resource, id: Number(result.id || id) });
      }
      if (nativeRoot && ['notes', 'contacts', 'vault'].includes(resource)) {
        await runNative(nativeRoot, { action: 'memory_sync' }).catch(() => {});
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
