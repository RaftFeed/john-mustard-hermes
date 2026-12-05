import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createDashboard, publicURL } from '../native/firecrawl-ui/server.mjs';

test('Firecrawl workspace: CSRF, durable crawl pagination, cancellation, exports and restart', async () => {
  const ids={crawl:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',cancel:'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'};
  let submitted=0, cancelled=false;
  const engine=http.createServer(async(req,res)=>{
    let body='';for await(const c of req)body+=c;
    res.setHeader('Content-Type','application/json');
    const page={markdown:'<script>untrusted content</script>\nReadable document',html:'<img src=x onerror=alert(1)>',metadata:{sourceURL:'https://example.org/page',statusCode:200}};
    if(req.url==='/v0/health/readiness')return res.end(JSON.stringify({status:'ok'}));
    if(req.url==='/v2/scrape')return res.end(JSON.stringify({success:true,data:page}));
    if(req.url==='/v2/map')return res.end(JSON.stringify({success:true,links:[{url:'https://example.org/a'},{url:'https://example.org/b'}]}));
    if(req.method==='POST'&&req.url==='/v2/crawl'){submitted++;return res.end(JSON.stringify({success:true,id:submitted===1?ids.crawl:ids.cancel}));}
    if(req.method==='DELETE'){cancelled=true;return res.end(JSON.stringify({success:true,status:'cancelled'}));}
    if(req.url.startsWith('/v2/crawl/'+ids.cancel))return res.end(JSON.stringify({status:'scraping',completed:0,total:2,data:[]}));
    if(req.url.endsWith('?skip=1'))return res.end(JSON.stringify({status:'completed',completed:2,total:2,data:[page]}));
    return res.end(JSON.stringify({status:'completed',completed:2,total:2,data:[page],next:`https://untrusted.example/v2/crawl/${ids.crawl}?skip=1`}));
  });
  await new Promise(r=>engine.listen(0,'127.0.0.1',r));
  const dataDir=mkdtempSync(join(tmpdir(),'firecrawl-ui-'));
  let app;
  async function open(){app=createDashboard({dataDir,upstream:`http://127.0.0.1:${engine.address().port}`,origin:'https://firecrawl.test',pollMs:30,validateURL:async v=>v});await new Promise(r=>app.server.listen(0,'127.0.0.1',r));return`http://127.0.0.1:${app.server.address().port}`;}
  let base=await open();
  const call=async(path,options={})=>{const r=await fetch(base+path,options);return{status:r.status,data:await r.json()};};
  let token=(await call('/api/session')).data.csrf;
  const post=body=>({method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':token,Origin:'https://firecrawl.test'},body:JSON.stringify(body)});
  const wait=async(id)=>{for(let i=0;i<100;i++){const j=(await call('/api/jobs/'+id)).data;if(j.status==='completed'||j.status==='failed')return j;await new Promise(r=>setTimeout(r,20));}throw Error('Job did not finish');};
  try{
    assert.equal((await call('/api/jobs',{method:'POST'})).status,403);
    assert.equal((await call('/api/jobs',{...post({}),headers:{...post({}).headers,Origin:'https://evil.example'}})).status,403);
    assert.equal((await call('/api/jobs',post({kind:'agent',url:'https://example.org'}))).status,400);
    assert.equal((await call('/api/jobs',post({kind:'crawl',url:'https://example.org',limit:501}))).status,400);
    assert.equal((await call('/api/jobs',post({kind:'crawl',url:'https://example.org',include:[]}))).status,400);
    const scrape=(await call('/api/jobs',post({kind:'scrape',url:'https://example.org',html:true}))).data;
    assert.equal((await wait(scrape.id)).status,'completed');
    const result=(await call(`/api/jobs/${scrape.id}/result`)).data;
    assert.match(result.page.markdown,/<script>/); // Stored as data; frontend uses textContent.
    const download=await fetch(base+`/api/jobs/${scrape.id}/download?format=md`);assert.match(download.headers.get('content-disposition'),/attachment/);assert.match(await download.text(),/Readable document/);
    const crawl=(await call('/api/jobs',post({kind:'crawl',url:'https://example.org',limit:2}))).data;
    assert.equal((await wait(crawl.id)).completed,2);
    const second=(await call(`/api/jobs/${crawl.id}/result?page=1`)).data;assert.equal(second.count,2);assert.equal(second.index,1);
    const map=(await call('/api/jobs',post({kind:'map',url:'https://example.org'}))).data;assert.equal((await wait(map.id)).completed,2);
    const cancel=(await call('/api/jobs',post({kind:'crawl',url:'https://example.org'}))).data;
    for(let i=0;i<50;i++){if((await call('/api/jobs/'+cancel.id)).data.remote_id)break;await new Promise(r=>setTimeout(r,20));}
    assert.equal((await call(`/api/jobs/${cancel.id}/cancel`,post({}))).data.status,'cancelled');assert.ok(cancelled);
    await new Promise(r=>setTimeout(r,50));app.close();base=await open();token=(await call('/api/session')).data.csrf;
    assert.equal((await call(`/api/jobs/${crawl.id}/result?page=1`)).data.count,2);
    assert.equal((await call('/api/jobs')).data.length,4);
    const html=await fetch(base+'/');assert.match(html.headers.get('content-security-policy'),/script-src 'self'/);assert.match(await html.text(),/Playground/);
    assert.equal((await call('/api/jobs/../../secret')).status,404);
  }finally{app.close();await new Promise(r=>engine.close(r));rmSync(dataDir,{recursive:true,force:true});}
});

test('workspace refuses internal and non-web scrape targets',async()=>{
  for(const url of ['file:///etc/passwd','http://localhost','http://127.0.0.1','http://169.254.169.254','http://10.0.0.1','http://192.168.1.2','http://[::1]','https://user:pass@example.org','https://example.org:444'])await assert.rejects(publicURL(url));
});

test('raw POST /v2/(scrape|map|crawl) validates object body and URL before hitting upstream', async () => {
  let upstreamHits = 0;
  const engine = http.createServer(async (req, res) => {
    upstreamHits++;
    let body = '';
    for await (const c of req) body += c;
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({ success: true, received: body ? JSON.parse(body) : null }));
  });
  await new Promise(r => engine.listen(0, '127.0.0.1', r));
  const dataDir = mkdtempSync(join(tmpdir(), 'firecrawl-ssrf-'));
  const app = createDashboard({ dataDir, upstream: `http://127.0.0.1:${engine.address().port}`, origin: 'https://firecrawl.test', pollMs: 60000 });
  await new Promise(r => app.server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${app.server.address().port}`;
  try {
    for (const endpoint of ['/v2/scrape', '/v2/map', '/v2/crawl']) {
      for (const badTarget of ['http://127.0.0.1:3010/health', 'http://169.254.169.254/']) {
        const res = await fetch(base + endpoint, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url: badTarget })
        });
        assert.equal(res.status, 400);
      }
      for (const badBody of ['[]', 'null', '']) {
        const res = await fetch(base + endpoint, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: badBody
        });
        assert.equal(res.status, 400);
      }
    }
    assert.equal(upstreamHits, 0);
  } finally {
    app.close();
    await new Promise(r => engine.close(r));
    rmSync(dataDir, { recursive: true, force: true });
  }
});
