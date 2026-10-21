import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { timingSafeEqual } from 'node:crypto';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

export function createBridgeProxy({key,upstream='http://127.0.0.1:3000',outbox='/app/whatsapp/outbox'}={}){
 if(typeof key!=='string'||key.length<32)throw new Error('HERMES_WHATSAPP_KEY requires at least 32 characters');
 const secret=Buffer.from(`Bearer ${key}`);
 return http.createServer(async(req,res)=>{
  const send=(status,data)=>{res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(data));};
  const supplied=Buffer.from(req.headers.authorization || '');
  if(supplied.length!==secret.length||!timingSafeEqual(supplied,secret))return send(401,{error:'Unauthorized'});
  const url=new URL(req.url,'http://localhost');
  if(url.search||!((req.method==='GET'&&['/health','/messages'].includes(url.pathname))||(req.method==='POST'&&['/send','/send-media','/typing'].includes(url.pathname))))return send(404,{error:'Not found'});
  try{
   let body;
   if(req.method==='POST'){
    if(!req.headers['content-type']?.startsWith('application/json'))return send(415,{error:'JSON required'});
    const chunks=[];let size=0;for await(const chunk of req){size+=chunk.length;if(size>65536)return send(413,{error:'Request too large'});chunks.push(chunk);}
    try{body=JSON.parse(Buffer.concat(chunks).toString('utf8'));}catch{return send(400,{error:'Invalid JSON'});}
    if(!body||typeof body!=='object'||Array.isArray(body))return send(400,{error:'Invalid body'});
    const validJid=value=>/^\d+@(?:s\.whatsapp\.net|g\.us|lid)$/.test(value || '');
    if(!validJid(body.chatId)||body.mentions&&(!Array.isArray(body.mentions)||body.mentions.length>100||!body.mentions.every(validJid)))return send(400,{error:'Invalid destination'});
    if(url.pathname==='/send'&&(typeof body.message!=='string'||!body.message||body.message.length>50000))return send(400,{error:'Invalid message'});
    if(url.pathname==='/send-media'){
     if(typeof body.filePath!=='string')return send(400,{error:'Invalid media'});
     const root=fs.realpathSync(outbox),file=fs.realpathSync(body.filePath),relative=path.relative(root,file);
     if(!relative||relative.startsWith('..')||path.isAbsolute(relative)||!fs.statSync(file).isFile()||fs.statSync(file).size>30*1024*1024)return send(403,{error:'Media outside outbox'});
    }
   }
   const response=await fetch(upstream+url.pathname,{method:req.method,redirect:'error',headers:body?{'Content-Type':'application/json'}:{},...(body?{body:JSON.stringify(body)}:{}),signal:AbortSignal.timeout(65_000)});
   const chunks=[];let size=0;for await(const chunk of response.body){size+=chunk.length;if(size>4*1024*1024)throw new Error('Response too large');chunks.push(chunk);}
   res.writeHead(response.status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(Buffer.concat(chunks));
  }catch{if(!res.headersSent)send(502,{error:'Hermes WhatsApp bridge unavailable'});else res.destroy();}
 });
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url)){
 const server=createBridgeProxy({key:process.env.HERMES_WHATSAPP_KEY});
 const child=spawn(process.execPath,['bridge.js','--port','3000','--session','/session','--mode','bot'],{cwd:'/opt/hermes/scripts/whatsapp-bridge',stdio:'inherit'});
 child.once('exit',code=>{server.close();process.exit(code || 1);});
 for(const signal of ['SIGTERM','SIGINT'])process.once(signal,()=>{child.kill(signal);server.close();setTimeout(()=>process.exit(0),3000).unref();});
 server.listen(3001,'0.0.0.0');
}
