import test from 'node:test';
import assert from 'node:assert/strict';
import {generateContent} from '../src/llm/cascade.js';
import {processChat} from '../src/llm/engine.js';
import {Storage} from '../src/db.js';
test('canceled voice model requests never dispatch or retry',async()=>{
 const ctl=new AbortController();ctl.abort();let calls=0;
 await assert.rejects(generateContent({execute:async fn=>{calls++;return fn('key');}},{contents:[]},['cancel-test-model'],{signal:ctl.signal}));
 assert.equal(calls,0);
});
test('hangup after one tool prevents the next mutation tool from dispatching',async()=>{
 const store=new Storage(':memory:');const ctl=new AbortController();const names=[];let inTool=false;
 const original=store.getTodos.bind(store);store.getTodos=(...args)=>{const rows=original(...args);if(inTool)ctl.abort();return rows;};
 const rotator={execute:async()=>({candidates:[{content:{role:'model',parts:[{functionCall:{name:'listTodos',args:{}}},{functionCall:{name:'addTodo',args:{title:'Must not be created'}}}]}}]})};
 try{await assert.rejects(processChat(rotator,'lihat tugas',{store,chatId:'6285236467838@c.us',senderNumber:'6285236467838',cascade:['ag/voice-cancel-test'],signal:ctl.signal,onToolCall:name=>{names.push(name);inTool=true;}}));assert.deepEqual(names,['listTodos']);assert.equal(original('6285236467838@c.us').length,0);}finally{store.db.close();}
});
