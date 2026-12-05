import http from 'node:http';
import { DatabaseSync } from 'node:sqlite';
import { mkdirSync, readFileSync, writeFileSync, renameSync, existsSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { randomUUID, randomBytes } from 'node:crypto';
import { lookup } from 'node:dns/promises';
import { isIP } from 'node:net';

const here = dirname(fileURLToPath(import.meta.url));
const fail = (status, message) => Object.assign(new Error(message), { status });
const idPattern = /^[a-f0-9-]{36}$/;
const active = ['running', 'queued', 'collecting'];

export async function publicURL(value) {
  let url;
  if (typeof value !== 'string' || value.length > 2048) throw fail(400, 'URL tidak valid.');
  try { url = new URL(value); } catch { throw fail(400, 'Masukkan URL lengkap, misalnya https://example.org.'); }
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || (url.port && !['80', '443'].includes(url.port))) throw fail(400, 'Gunakan URL HTTP/HTTPS publik tanpa kredensial atau port khusus.');
  const host = url.hostname.replace(/^\[|\]$/g, '');
  if (!host.includes('.') || /\.(local|internal|localhost)$/i.test(host) || isIP(host) === 6) throw fail(400, 'Alamat lokal atau privat tidak didukung.');
  const addresses = isIP(host) ? [{ address: host }] : await lookup(host, { all: true }).catch(() => { throw fail(400, 'Domain tidak dapat ditemukan. Periksa URL.'); });
  if (!addresses.length || addresses.some(({ address }) => {
    if (isIP(address) === 6) return !/^2[0-9a-f]{3}:/i.test(address) || /^2001:(db8|0):/i.test(address);
    const [a,b] = address.split('.').map(Number);
    return a === 0 || a === 10 || a === 127 || a >= 224 || (a === 169 && b === 254) || (a === 172 && b >= 16 && b <= 31) || (a === 192 && [0,168].includes(b)) || (a === 100 && b >= 64 && b <= 127) || (a === 198 && [18,19].includes(b));
  })) throw fail(400, 'Alamat lokal atau privat tidak didukung.');
  url.hash = '';
  return url.href;
}

export function createDashboard({ dataDir = process.env.DATA_DIR || join(here, 'data'), upstream = process.env.FIRECRAWL_URL || 'http://127.0.0.1:3002', origin = process.env.PUBLIC_ORIGIN || 'https://firecrawl.raftfeed.dev', pollMs = 5000, validateURL = publicURL } = {}) {
  mkdirSync(dataDir, { recursive: true });
  const db = new DatabaseSync(join(dataDir, 'jobs.sqlite'));
  db.exec(`PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, kind TEXT NOT NULL, url TEXT NOT NULL, options TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL, remote_id TEXT, completed INTEGER DEFAULT 0, total INTEGER DEFAULT 0, error TEXT DEFAULT '', bytes INTEGER DEFAULT 0);`);
  // A synchronous request interrupted by restart must never be silently replayed.
  db.prepare("UPDATE jobs SET status='interrupted', error='Layanan dimulai ulang sebelum hasil tersimpan. Jalankan ulang bila diperlukan.' WHERE status IN ('queued','running','collecting') AND remote_id IS NULL").run();
  const get = id => db.prepare('SELECT * FROM jobs WHERE id=?').get(id);
  const view = row => row && { ...row, options: JSON.parse(row.options) };
  function update(id, fields) {
    const allowed = ['status','remote_id','completed','total','error','bytes'];
    const keys = Object.keys(fields).filter(k => allowed.includes(k));
    db.prepare(`UPDATE jobs SET ${keys.map(k => `${k}=?`).join(',')}, updated=? WHERE id=?`).run(...keys.map(k => fields[k]), new Date().toISOString(), id);
  }
  async function request(path, method = 'GET', body) {
    const response = await fetch(new URL(path, upstream), { method, redirect: 'error', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(95000) });
    const chunks = []; let size = 0;
    for await (const chunk of response.body) {
      size += chunk.length;
      if (size > 16 * 1024 * 1024) { await response.body.cancel().catch(() => {}); throw fail(413, 'Respons terlalu besar. Kurangi batas halaman.'); }
      chunks.push(chunk);
    }
    let data;
    try { data = JSON.parse(Buffer.concat(chunks).toString()); } catch { throw fail(502, 'Firecrawl mengembalikan respons yang tidak valid.'); }
    if (!response.ok || data.success === false) throw Object.assign(fail(502, String(data.error || data.message || `Firecrawl HTTP ${response.status}`).slice(0, 500)),{upstreamStatus:response.status});
    return data;
  }
  function save(id, data) {
    const text = JSON.stringify(data);
    if (Buffer.byteLength(text) > 32 * 1024 * 1024) throw fail(413, 'Hasil melebihi 32 MB. Gunakan crawl yang lebih kecil.');
    const path = join(dataDir, `${id}.json`);
    writeFileSync(`${path}.tmp`, text, { mode: 0o600 }); renameSync(`${path}.tmp`, path);
    update(id, { bytes: Buffer.byteLength(text) });
  }
  const busy = new Set();
  async function refresh(row) {
    if (busy.has(row.id)) return;
    busy.add(row.id);
    try {
      const result = await request(`/v2/crawl/${row.remote_id}`);
      if (get(row.id).status === 'cancelled') return;
      update(row.id, { completed: result.completed || 0, total: result.total || 0, error: '' });
      if (result.status === 'failed' || result.status === 'cancelled') { save(row.id, result); update(row.id, { status: result.status, error: result.error || '' }); return; }
      if (result.status !== 'completed') return;
      update(row.id, { status: 'collecting' });
      const pages = [...(result.data || [])]; let next = result.next; const seen = new Set(); let bytes = Buffer.byteLength(JSON.stringify(pages));
      while (next) {
        const url = new URL(next, upstream);
        // Never fetch an upstream-provided host or unrelated path (SSRF boundary).
        if (url.pathname !== `/v2/crawl/${row.remote_id}` || seen.has(url.search) || pages.length > 1000) throw fail(422, 'Pagination hasil tidak valid.');
        seen.add(url.search);
        const page = await request(url.pathname + url.search);
        bytes += Buffer.byteLength(JSON.stringify(page.data || []));
        if (bytes > 32 * 1024 * 1024) throw fail(413, 'Hasil melebihi 32 MB. Gunakan crawl yang lebih kecil.');
        pages.push(...(page.data || [])); next = page.next;
      }
      if (get(row.id).status === 'cancelled') return;
      save(row.id, { ...result, next: undefined, data: pages });
      update(row.id, { status: 'completed' });
    } catch (error) {
      // Temporary outage leaves the remote ID intact so polling resumes after recovery.
      if (get(row.id)?.status !== 'cancelled') update(row.id, { ...(error.upstreamStatus===404 || [413,422].includes(error.status)?{status:'failed'}:{}),error: String(error.message).slice(0,500) });
    } finally { busy.delete(row.id); }
  }
  async function start(row) {
    const options = JSON.parse(row.options);
    try {
      update(row.id, { status: 'running' });
      const result = await request(`/v2/${row.kind}`, 'POST', { url: row.url, ...options });
      if (row.kind === 'crawl') {
        if (!idPattern.test(result.id || '')) throw fail(502, 'Firecrawl tidak mengembalikan ID crawl yang valid.');
        update(row.id, { remote_id: result.id }); await refresh(get(row.id));
      } else {
        save(row.id, result);
        const count = row.kind === 'map' ? (result.links || []).length : 1;
        update(row.id, { status: 'completed', total: count, completed: count });
      }
    } catch (error) { update(row.id, { status: 'failed', error: error.message }); }
  }
  const timer = setInterval(() => {
    for (const row of db.prepare("SELECT * FROM jobs WHERE status IN ('running','collecting') AND remote_id IS NOT NULL").all()) void refresh(row);
  }, pollMs); timer.unref();
  const token = randomBytes(32).toString('hex');
  const json = (res, code, data) => { res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' }); res.end(JSON.stringify(data)); };
  const server = http.createServer(async (req, res) => {
    const headers = { 'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff', 'Referrer-Policy':'no-referrer', 'X-Frame-Options':'DENY', 'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'" };
    for (const [k,v] of Object.entries(headers)) res.setHeader(k,v);
    try {
      const url = new URL(req.url, origin);
      if (req.headers.origin && req.headers.origin !== origin) throw fail(403, 'Origin tidak diizinkan.');
      // Keep existing public API integrations. Access authenticates external callers;
      // browser mutations must still pass this workspace's CSRF guard.
      const rawRoute=/^\/v2\/(scrape|map|crawl)(?:\/([a-f0-9-]{36}))?$/.exec(url.pathname);
      if (rawRoute && ((req.method==='POST'&&!rawRoute[2]) || (rawRoute[1]==='crawl'&&rawRoute[2]&&['GET','DELETE'].includes(req.method)))) {
        if (req.headers.origin && req.method!=='GET' && req.headers['x-csrf-token']!==token) throw fail(403,'Gunakan permintaan workspace yang terverifikasi.');
        let body='';for await (const chunk of req){body+=chunk;if(Buffer.byteLength(body)>16384)throw fail(413,'Permintaan terlalu besar.');}
        let parsed;try{parsed=body?JSON.parse(body):undefined;}catch{throw fail(400,'JSON tidak valid.');}
        if (req.method === 'POST') {
          if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw fail(400, 'JSON harus berupa objek.');
          parsed.url = await validateURL(parsed.url);
        }
        return json(res,200,await request(url.pathname+url.search,req.method,parsed));
      }
      if (!['GET','HEAD'].includes(req.method) && req.headers['x-csrf-token'] !== token) throw fail(403, 'Sesi berubah. Muat ulang halaman dan coba lagi.');
      if (req.method === 'GET' && url.pathname === '/api/session') return json(res,200,{ csrf:token, origin, email:req.headers['cf-access-authenticated-user-email'] || '', maxPages:500 });
      if (req.method === 'GET' && url.pathname === '/api/health') {
        try { await request('/v0/health/readiness'); return json(res,200,{ status:'ok' }); } catch { return json(res,503,{ status:'unavailable' }); }
      }
      if (req.method === 'GET' && url.pathname === '/api/jobs') return json(res,200,db.prepare('SELECT * FROM jobs ORDER BY created DESC LIMIT 200').all().map(view));
      if (req.method === 'POST' && url.pathname === '/api/jobs') {
        if (!String(req.headers['content-type']).startsWith('application/json')) throw fail(415,'Kirim JSON.');
        let input = ''; for await (const chunk of req) { input += chunk; if (Buffer.byteLength(input)>16384) throw fail(413,'Permintaan terlalu besar.'); }
        let body; try { body=JSON.parse(input); } catch { throw fail(400,'JSON tidak valid.'); }
        if (!body || typeof body!=='object' || Array.isArray(body)) throw fail(400,'JSON harus berupa objek.');
        for(const key of ['include','exclude'])if(body[key]!==undefined && typeof body[key]!=='string')throw fail(400,'Pola path harus berupa teks.');
        if (!['scrape','crawl','map'].includes(body.kind)) throw fail(400,'Pilih Scrape, Crawl, atau Map.');
        const target = await validateURL(body.url);
        const limit=Number(body.limit ?? 50), depth=Number(body.depth ?? 2);
        if (!Number.isInteger(limit) || limit<1 || limit>500 || !Number.isInteger(depth) || depth<0 || depth>10) throw fail(400,'Batas halaman 1–500 dan kedalaman 0–10.');
        if (db.prepare("SELECT count(*) AS n FROM jobs WHERE status IN ('queued','running','collecting')").get().n >= 5) throw fail(429,'Lima pekerjaan masih aktif. Tunggu atau batalkan crawl terlebih dahulu.');
        const used = db.prepare('SELECT coalesce(sum(bytes),0) AS n FROM jobs').get().n;
        if (used > 1024*1024*1024) throw fail(507,'Penyimpanan hasil mencapai 1 GB. Arsipkan hasil di server sebelum melanjutkan.');
        const formats=['markdown', ...(body.html === true ? ['html'] : [])];
        const options=body.kind==='crawl' ? {limit,maxDiscoveryDepth:depth,allowExternalLinks:false,scrapeOptions:{formats,onlyMainContent:body.mainContent!==false,timeout:60000},...(body.include?.trim()?{includePaths:body.include.split('\n').filter(Boolean).slice(0,20)}:{}),...(body.exclude?.trim()?{excludePaths:body.exclude.split('\n').filter(Boolean).slice(0,20)}:{})} : body.kind==='map' ? {limit,sitemap:'include',includeSubdomains:false} : {formats,onlyMainContent:body.mainContent!==false,timeout:60000};
        const id=randomUUID(), now=new Date().toISOString();
        db.prepare('INSERT INTO jobs (id,kind,url,options,status,created,updated) VALUES (?,?,?,?,?,?,?)').run(id,body.kind,target,JSON.stringify(options),'queued',now,now);
        json(res,202,view(get(id))); void start(get(id)); return;
      }
      const match=url.pathname.match(/^\/api\/jobs\/([a-f0-9-]{36})(?:\/(result|download|cancel))?$/);
      if (match) {
        const row=get(match[1]); if (!row) throw fail(404,'Pekerjaan tidak ditemukan.');
        if (req.method==='POST' && match[2]==='cancel') {
          if (row.kind!=='crawl' || !row.remote_id || !active.includes(row.status)) throw fail(409,'Crawl belum siap dibatalkan atau sudah selesai.');
          await request(`/v2/crawl/${row.remote_id}`,'DELETE'); update(row.id,{status:'cancelled',error:''}); return json(res,200,view(get(row.id)));
        }
        if (req.method==='GET' && !match[2]) return json(res,200,view(row));
        if (req.method==='GET' && ['result','download'].includes(match[2])) {
          const path=join(dataDir,`${row.id}.json`); if (!existsSync(path)) throw fail(409,'Hasil belum tersedia.');
          const result=JSON.parse(readFileSync(path,'utf8'));
          if (match[2]==='result') {
            const pages=row.kind==='map'?(result.links || []).map(x=>({metadata:{sourceURL:typeof x==='string'?x:x.url,title:x.title || ''},markdown:typeof x==='string'?x:x.url})):Array.isArray(result.data)?result.data:[result.data].filter(Boolean);
            const index=Math.max(0,Math.min(Number(url.searchParams.get('page'))||0,pages.length-1));
            return json(res,200,{job:view(row),count:pages.length,index,page:pages[index]||null});
          }
          const format=url.searchParams.get('format')==='md'?'md':'json';
          res.setHeader('Content-Disposition',`attachment; filename="firecrawl-${row.kind}-${row.id}.${format}"`);
          if (format==='json') { res.writeHead(200,{'Content-Type':'application/json'}); res.end(JSON.stringify(result,null,2)); }
          else { const pages=Array.isArray(result.data)?result.data:[result.data].filter(Boolean); const text=row.kind==='map'?(result.links||[]).map(x=>typeof x==='string'?x:x.url).join('\n'):pages.map(x=>`# ${x.metadata?.sourceURL || row.url}\n\n${x.markdown || ''}`).join('\n\n---\n\n');res.writeHead(200,{'Content-Type':'text/markdown; charset=utf-8'});res.end(text); }
          return;
        }
      }
      const assets={'/':'index.html','/app.js':'app.js','/style.css':'style.css','/font.ttf':'font.ttf'};
      if (req.method==='GET' && assets[url.pathname]) {
        const file=join(here,assets[url.pathname]); if (!existsSync(file)) throw fail(404,'Berkas tidak ditemukan.');
        res.writeHead(200,{'Content-Type':url.pathname.endsWith('.js')?'text/javascript':url.pathname.endsWith('.css')?'text/css':url.pathname.endsWith('.ttf')?'font/ttf':'text/html; charset=utf-8'});res.end(readFileSync(file));return;
      }
      throw fail(404,'Halaman tidak ditemukan.');
    } catch(error) { if (!res.headersSent) json(res,error.status || 500,{error:error.status?error.message:'Permintaan gagal. Coba lagi atau periksa status layanan.'});else res.end(); }
  });
  return {server,db,close:()=>{clearInterval(timer);server.close();db.close();}};
}
if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  const app=createDashboard();app.server.listen(Number(process.env.PORT || 3102),process.env.HOST || '127.0.0.1',()=>console.log('Firecrawl dashboard listening'));
}
