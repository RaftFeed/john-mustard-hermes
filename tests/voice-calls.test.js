import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import {createVoiceCalls, validateVoiceWav} from '../src/voice-calls.js';

function wav(n=1600){const b=Buffer.alloc(44+n*2);b.write('RIFF');b.writeUInt32LE(b.length-8,4);b.write('WAVEfmt ',8);b.writeUInt32LE(16,16);b.writeUInt16LE(1,20);b.writeUInt16LE(1,22);b.writeUInt32LE(16000,24);b.writeUInt32LE(32000,28);b.writeUInt16LE(2,32);b.writeUInt16LE(16,34);b.write('data',36);b.writeUInt32LE(n*2,40);return b;}
test('voice WAV rejects incompatible/truncated/oversize audio',()=>{
 assert.equal(validateVoiceWav(wav()),true);
 for(const b of [Buffer.alloc(5),wav(320001),wav().subarray(0,50)])assert.throws(()=>validateVoiceWav(b));
 const bad=wav();bad.writeUInt32LE(48000,24);assert.throws(()=>validateVoiceWav(bad));
});
async function fixture(t,opts={}){
 const queued=[];const service=createVoiceCalls({enabled:true,key:'x'.repeat(40),ownerPhone:'6285236467838',isWhitelisted:()=>true,enqueue:m=>{queued.push(m);m.voiceCall.resolve('Jawaban uji');},synthesize:async()=>Buffer.from('ID3test'),...opts});
 const server=http.createServer(service.handle);await new Promise(r=>server.listen(0,'127.0.0.1',r));
 t.after(()=>{service.close();server.closeAllConnections();server.close();});
 const call=(p,method='GET',body,headers={})=>fetch(`http://127.0.0.1:${server.address().port}/internal/voice${p}`,{method,headers:{Authorization:'Bearer '+'x'.repeat(40),...headers},body});
 return {service,queued,call,port:server.address().port};
}
test('voice boundary authenticates, selects owner and consumes sequence exactly once',async t=>{
 const {call,queued}=await fixture(t);
 assert.equal((await call('/sessions','POST',undefined,{Authorization:'Bearer bad'})).status,401);
 const start=await call('/sessions','POST');assert.equal(start.status,201);const s=await start.json();assert.equal(s.targetPhone,'6285236467838');
 assert.equal((await call('/sessions','POST')).status,409);
 assert.equal((await call(`/sessions/${s.callId}/connected`,'POST')).status,200);
 assert.equal((await call(`/sessions/${s.callId}/turn`,'POST',wav(),{'X-Voice-Sequence':'1','Content-Type':'audio/wav'})).status,200);
 assert.equal((await call(`/sessions/${s.callId}/turn`,'POST',wav(),{'X-Voice-Sequence':'1','Content-Type':'audio/wav'})).status,409);
 assert.equal(queued.length,1);
 assert.equal((await call(`/sessions/${s.callId}`,'DELETE')).status,200);
 assert.equal((await call(`/sessions/${s.callId}/turn`,'POST',wav(),{'X-Voice-Sequence':'2'})).status,404);
});
test('ending a call closes a stalled WAV upload promptly',async t=>{
 const {call,service,port}=await fixture(t);const s=await (await call('/sessions','POST')).json();await call(`/sessions/${s.callId}/connected`,'POST');
 const req=http.request({hostname:'127.0.0.1',port,method:'POST',path:`/internal/voice/sessions/${s.callId}/turn`,headers:{Authorization:'Bearer '+'x'.repeat(40),'X-Voice-Sequence':'1','Content-Length':'10000'}});
 let closed=false;req.on('error',()=>{});req.on('close',()=>closed=true);req.write(Buffer.alloc(50));await new Promise(r=>setTimeout(r,30));service.close();await new Promise(r=>setTimeout(r,60));req.destroy();assert.equal(closed,true);
});
test('voice disabled, non-owner authorization, invalid WAV and cancellation',async t=>{
 let f=await fixture(t,{enabled:false});assert.equal((await f.call('/sessions','POST')).status,404);
 f=await fixture(t,{isWhitelisted:()=>false});assert.equal((await f.call('/sessions','POST')).status,403);
 const queued=[];f=await fixture(t,{enqueue:m=>queued.push(m)});const s=await (await f.call('/sessions','POST')).json();await f.call(`/sessions/${s.callId}/connected`,'POST');
 assert.equal((await f.call(`/sessions/${s.callId}/turn`,'POST',Buffer.alloc(3),{'X-Voice-Sequence':'1'})).status,400);
 const pending=f.call(`/sessions/${s.callId}/turn`,'POST',wav(),{'X-Voice-Sequence':'1'});
 while(!queued.length)await new Promise(r=>setTimeout(r,5));
 await f.call(`/sessions/${s.callId}`,'DELETE');assert.equal(queued[0].voiceCall.signal.aborted,true);
 queued[0].voiceCall.resolve('late');assert.notEqual((await pending).status,200);
});
