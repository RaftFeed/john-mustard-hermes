import {randomUUID,timingSafeEqual} from 'node:crypto';
import {synthesizeSpeech} from './voice-tts.js';

export function validateVoiceWav(b){
 if(b.length<46||b.length>700*1024||b.toString('ascii',0,4)!=='RIFF'||b.toString('ascii',8,16)!=='WAVEfmt '||b.readUInt32LE(16)!==16||b.readUInt16LE(20)!==1||b.readUInt16LE(22)!==1||b.readUInt32LE(24)!==16000||b.readUInt32LE(28)!==32000||b.readUInt16LE(32)!==2||b.readUInt16LE(34)!==16||b.toString('ascii',36,40)!=='data'||b.readUInt32LE(4)!==b.length-8||b.readUInt32LE(40)!==b.length-44||(b.length-44)%2||(b.length-44)>640000)throw Object.assign(new Error('Invalid WAV'),{status:400});
 return true;
}
const clips={greeting:'Halo Rafid, ini John. Kita ngobrol bergantian ya. Tunggu saya selesai menjawab, lalu silakan bicara.',idle:'Masih di sana? Silakan bicara setelah pesan ini selesai.',error:'Maaf, jawaban saya belum bisa diproses. Coba ulangi sebentar lagi.'};
const fail=status=>{throw Object.assign(new Error('Voice request rejected'),{status});};

export function createVoiceCalls({enabled=false,key='',ownerPhone='',isWhitelisted=()=>false,enqueue,synthesize=synthesizeSpeech,clock=Date.now}={}){
 if(enabled&&(!/^\d{7,15}$/.test(ownerPhone)||key.length<32))throw new Error('Invalid voice configuration');
 const secret=Buffer.from(`Bearer ${key}`);let session=null,starting=false;const audio={};
 const finish=()=>{if(session){clearTimeout(session.timer);session.controller.abort();session=null;}};
 const active=s=>session===s&&!s.controller.signal.aborted;
 const arm=(s,ms)=>{clearTimeout(s.timer);s.timer=setTimeout(()=>{if(active(s))finish();},ms);s.timer.unref?.();};
 async function prepare(signal){for(const [name,text] of Object.entries(clips))if(!audio[name])audio[name]=await synthesize(text,{signal});}
 const json=(res,status,data)=>{res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(data));};
 async function handle(req,res){
  try{
   if(!enabled)return json(res,404,{error:'disabled'});
   const supplied=Buffer.from(req.headers.authorization||'');if(supplied.length!==secret.length||!timingSafeEqual(secret,supplied))return json(res,401,{error:'unauthorized'});
   const url=new URL(req.url,'http://internal');if(url.search||req.headers['x-forwarded-for']||req.headers['cf-connecting-ip'])fail(404);
   if(url.pathname==='/internal/voice/sessions'&&req.method==='POST'){
    if(session||starting)fail(409);if(!isWhitelisted(ownerPhone))fail(403);starting=true;
    try{await prepare(AbortSignal.timeout(75000));session={id:randomUUID(),seq:0,busy:false,connected:false,controller:new AbortController(),created:clock()};arm(session,30000);return json(res,201,{callId:session.id,targetPhone:ownerPhone});}finally{starting=false;}
   }
   const clip=url.pathname.match(/^\/internal\/voice\/audio\/(greeting|idle|error)$/);
   if(clip&&req.method==='GET'){if(!session||!audio[clip[1]])fail(404);res.writeHead(200,{'Content-Type':'audio/mpeg','Cache-Control':'no-store'});return res.end(audio[clip[1]]);}
   const m=url.pathname.match(/^\/internal\/voice\/sessions\/([a-f0-9-]{36})(?:\/(connected|turn))?$/);
   const s=session;if(!m||!s||s.id!==m[1]||!active(s))fail(404);
   if(req.method==='DELETE'&&!m[2]){finish();return json(res,200,{ended:true});}
   if(req.method==='GET'&&!m[2])return json(res,200,{state:s.busy?'thinking':s.connected?'connected':'dialing'});
   if(req.method==='POST'&&m[2]==='connected'){if(!s.connected){s.connected=true;arm(s,180000);}return json(res,200,{connected:true});}
   if(req.method!=='POST'||m[2]!=='turn')fail(404);
   const seq=Number(req.headers['x-voice-sequence']);if(!s.connected||s.busy||!Number.isSafeInteger(seq)||seq!==s.seq+1)fail(409);
   s.busy=true;const controller=new AbortController();const signal=AbortSignal.any([controller.signal,s.controller.signal,AbortSignal.timeout(60000)]);
   const onClose=()=>{if(!res.writableEnded&&active(s))finish();};res.once('close',onClose);
   const abortUpload=()=>{if(!req.complete)req.destroy();};signal.addEventListener('abort',abortUpload,{once:true});
   try{
    const chunks=[];let size=0;for await(const chunk of req){signal.throwIfAborted();size+=chunk.length;if(size>700*1024)fail(413);chunks.push(chunk);}signal.throwIfAborted();const b=Buffer.concat(chunks);validateVoiceWav(b);s.seq=seq;
    const reply=await new Promise((resolve,reject)=>{
     const aborted=()=>reject(Object.assign(new Error('Call ended'),{status:410}));signal.addEventListener('abort',aborted,{once:true});
     const done=fn=>value=>{signal.removeEventListener('abort',aborted);fn(value);};
     if(signal.aborted)return aborted();
     try{enqueue({from:`${ownerPhone}@c.us`,senderNumber:ownerPhone,senderName:'Rafid',body:'',hasMedia:false,voiceCall:{callId:s.id,sequence:seq,audioBuffer:b,signal,isActive:()=>active(s)&&!signal.aborted,resolve:done(resolve),reject:done(reject)}});}catch(e){done(reject)(e);}
    });
    signal.throwIfAborted();const bytes=await synthesize(reply,{signal});signal.throwIfAborted();if(!active(s))fail(410);
    res.writeHead(200,{'Content-Type':'audio/mpeg','Cache-Control':'no-store'});res.end(bytes);
   }finally{s.busy=false;signal.removeEventListener('abort',abortUpload);controller.abort();res.removeListener('close',onClose);}
  }catch(error){if(!res.headersSent&&!res.destroyed)json(res,error.status||((error.name==='AbortError'||error.name==='TimeoutError')?410:502),{error:'voice_request_failed'});else if(!res.writableEnded)res.destroy();}
 }
 return {handle,close:finish};
}

export async function handleVoiceTurn(msg,{store,rotator,processChat}){
 const v=msg.voiceCall;
 try{
  if(!v.isActive())throw new Error('Call ended');
  const reply=await processChat(rotator,'[Percakapan telepon] Jawab singkat maksimal dua kalimat tanpa markdown. Dengarkan ucapan audio dan gunakan konteks percakapan sebelumnya. Jika tidak jelas, minta ulang; jangan mengarang.',{store,chatId:msg.from,senderNumber:msg.senderNumber,senderName:msg.senderName,audio:{buffer:v.audioBuffer,mimetype:'audio/wav',filename:'call.wav'},mailbox:msg.mailbox,signal:v.signal,isActive:v.isActive});
  if(!v.isActive())throw new Error('Call ended');
  store.saveChatMessage(msg.from,'user','[Ucapan dalam panggilan telepon]');store.saveChatMessage(msg.from,'model',reply);v.resolve(reply);
 }catch(e){v.reject(e);}
}
