import test from 'node:test';
import assert from 'node:assert/strict';
import {generateContent} from '../src/llm/cascade.js';
test('canceled voice model requests never dispatch or retry',async()=>{
 const ctl=new AbortController();ctl.abort();let calls=0;
 await assert.rejects(generateContent({execute:async fn=>{calls++;return fn('key');}},{contents:[]},['cancel-test-model'],{signal:ctl.signal}));
 assert.equal(calls,0);
});
