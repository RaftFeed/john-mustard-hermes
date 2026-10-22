import test from 'node:test';
import assert from 'node:assert/strict';
import {ChatQueue} from '../src/queue.js';
import {handleVoiceTurn} from '../src/voice-calls.js';
test('voice items remain atomic, FIFO and outside the active mailbox',async()=>{
 const seen=[];let release;let started;const start=new Promise(r=>started=r);const block=new Promise(r=>release=r);
 const q=new ChatQueue(async m=>{seen.push(m);if(seen.length===1){started();await block;}},5);
 q.enqueue({from:'x',body:'first'});await start;
 q.enqueue({from:'x',body:'',voiceCall:{sequence:1}});q.enqueue({from:'x',body:'',voiceCall:{sequence:2}});
 assert.equal(q.getMailbox('x').length,0);release();
 await new Promise(r=>setTimeout(r,100));assert.equal(seen.length,3);assert.equal(seen[1].voiceCall.sequence,1);assert.equal(seen[2].voiceCall.sequence,2);
});
test('call handler skips canceled work and never sends a late reply/history',async()=>{
 let calls=0,writes=0;const ctl=new AbortController();let rejection;
 const voiceCall={signal:ctl.signal,isActive:()=>!ctl.signal.aborted,reject:e=>rejection=e,resolve:()=>assert.fail('late result')};
 const deps={store:{saveChatMessage:()=>writes++},processChat:async()=>{calls++;ctl.abort();return 'late';}};
 await handleVoiceTurn({voiceCall,from:'x'},deps);assert.equal(calls,1);assert.equal(writes,0);assert.ok(rejection);
 await handleVoiceTurn({voiceCall,from:'x'},deps);assert.equal(calls,1);
});
