import test from 'node:test';
import assert from 'node:assert/strict';
import {synthesizeSpeech} from '../src/voice-tts.js';
test('Fish accepts bounded audio and rejects provider errors and nonaudio responses',async()=>{
 let payload;
 const fetchFn=async(url,opts)=>{assert.equal(url,'https://api.fish.audio/v1/tts');payload=JSON.parse(opts.body);return new Response('ID3test',{headers:{'Content-Type':'audio/mpeg'}});};
 assert.equal((await synthesizeSpeech('Halo',{key:'secret',fetchFn})).toString(),'ID3test');assert.equal(payload.reference_id,'a7fe8190d9f042298c8d585418c09f2d');
 for(const response of [new Response('private error',{status:401}),new Response('{}',{headers:{'Content-Type':'application/json'}}),new Response(Buffer.alloc(5*1024*1024+1),{headers:{'Content-Type':'audio/mpeg'}})]){
 await assert.rejects(synthesizeSpeech('Halo',{key:'secret',fetchFn:async()=>response}));
 }
});
