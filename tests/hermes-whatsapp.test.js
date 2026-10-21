import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import { pathToFileURL } from 'node:url';
import { bridgeEnvelope, bridgeRequest, readBridgeMedia, toBridgeJid, sendBridgeFile, requireNativeAllowlist } from '../src/hermes-whatsapp.js';
import { createBridgeProxy } from '../whatsapp_bridge/proxy.js';
import { parseIncoming, setBotNumber, sendText, startTyping, stopTyping } from '../src/waha.js';
import { createServer } from '../src/server.js';
import { Storage } from '../src/db.js';
import { parseFastCommand, executeFastCommand } from '../src/commands.js';

const key='test-only-hermes-transport-key-1234567890';
const owner='628111111111',bot='628999999999';
const event=(extra={})=>({messageId:'native-one',chatId:owner+'@s.whatsapp.net',senderId:owner+'@s.whatsapp.net',senderName:'Owner',body:'hello',timestamp:123,...extra});
function env(t,values){const prior={...process.env};Object.assign(process.env,values);t.after(()=>{for(const name of Object.keys(values)){if(prior[name]===undefined)delete process.env[name];else process.env[name]=prior[name];}});}
async function listen(t,server){await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));t.after(()=>{server.closeAllConnections();server.close();});return 'http://127.0.0.1:'+server.address().port;}
function temp(t){const root=fs.mkdtempSync(path.join(os.tmpdir(),'john-native-wa-'));t.after(()=>fs.rmSync(root,{recursive:true,force:true}));return root;}

test('Hermes transport: native DM/group/quote identity uses John policies and rejects spoofed LID aliases',t=>{
 setBotNumber(bot);const store=new Storage(':memory:');t.after(()=>store.db.close());
 let envelope=bridgeEnvelope(event());assert.equal(parseIncoming(envelope,owner,store).senderNumber,owner);
 assert.equal(parseIncoming(bridgeEnvelope(event({chatId:'628222222222@s.whatsapp.net',senderId:'628222222222@s.whatsapp.net'})),owner,store),null);
 assert.equal(bridgeEnvelope(event({fromOwner:true})),null);
 assert.equal(bridgeEnvelope(event({readReceiptKey:{fromMe:true}})),null);
 const group={chatId:'123456@g.us',senderId:'628222222222@s.whatsapp.net'};
 assert.equal(parseIncoming(bridgeEnvelope(event(group)),owner,store),null);
 assert.equal(parseIncoming(bridgeEnvelope(event({...group,mentionedIds:[bot+'@s.whatsapp.net']})),owner,store).isGroup,true);
 const quoted=parseIncoming(bridgeEnvelope(event({...group,quotedMessageId:'quoted-id',quotedParticipant:bot+'@s.whatsapp.net',quotedText:'previous reply'})),owner,store);
 assert.equal(quoted.quoted.id,'quoted-id');assert.match(quoted.body,/previous reply/);
 store.addPerson({name:'Owner',phone:owner});
 assert.equal(parseIncoming(bridgeEnvelope(event({chatId:'999997838@lid',senderId:'999997838@lid',senderName:'Owner'})),owner,store),null);
 const mapped=parseIncoming(bridgeEnvelope(event({chatId:'99999@lid',senderId:owner+'@s.whatsapp.net'})),owner,store);
 assert.equal(mapped.senderNumber,owner);assert.equal(mapped.from,'99999@lid');
 assert.equal(toBridgeJid(owner+'@c.us'),owner+'@s.whatsapp.net');assert.equal(toBridgeJid('123@g.us'),'123@g.us');assert.throws(()=>toBridgeJid('https://bad.test'));
});

test('Hermes transport: incoming media and quoted attachments stay inside real shared cache',t=>{
 const root=temp(t),inbound=path.join(root,'inbound');fs.mkdirSync(inbound);env(t,{HERMES_WHATSAPP_INBOUND:inbound});
 const media=path.join(inbound,'voice.ogg');fs.writeFileSync(media,'audio fixture');
 const outside=path.join(root,'secret.txt');fs.writeFileSync(outside,'private');
 const envelope=bridgeEnvelope(event({hasMedia:true,mediaType:'ptt',mime:'audio/ogg',mediaUrls:[media],quotedMessageId:'quoted',quotedParticipant:bot+'@s.whatsapp.net',quotedMediaUrls:[media],quotedMediaType:'ptt'}));
 const parsed=parseIncoming(envelope,owner);assert.equal(parsed.mimetype,'audio/ogg');assert.equal(parsed.quoted.media.url,pathToFileURL(media).href);
 assert.equal(readBridgeMedia(parsed.mediaUrl).toString(),'audio fixture');
 assert.throws(()=>bridgeEnvelope(event({mediaUrls:[outside]})),/outside/);
 assert.throws(()=>readBridgeMedia(pathToFileURL(outside).href),/outside/);
 assert.throws(()=>readBridgeMedia('https://attacker.test'),/shared cache/);
});

test('Hermes transport: native allowlist fails closed for wildcard and malformed entries',t=>{
 env(t,{WHITELIST_PHONE:'*'});assert.throws(requireNativeAllowlist,/wildcards/);
 process.env.WHITELIST_PHONE=',,,';assert.throws(requireNativeAllowlist,/allowlist/);
 process.env.WHITELIST_PHONE=owner+',not-a-number';assert.throws(requireNativeAllowlist,/allowlist/);
 process.env.WHITELIST_PHONE=owner;assert.deepEqual(requireNativeAllowlist(),[owner]);
});

test('Hermes transport: authenticated proxy preserves messages, typing, media staging and blocks arbitrary reads',async t=>{
 const root=temp(t),outbox=path.join(root,'outbox');fs.mkdirSync(outbox);const received=[];
 const upstream=http.createServer(async(req,res)=>{let raw='';for await(const chunk of req)raw+=chunk;const body=raw?JSON.parse(raw):null;received.push({path:req.url,body,bytes:body?.filePath?fs.readFileSync(body.filePath).toString():null});res.setHeader('Content-Type','application/json');res.end(JSON.stringify(req.url==='/health'?{status:'connected',me:{id:bot+'@s.whatsapp.net'}}:{success:true,messageId:'sent-native',messageIds:['sent-native']}));});
 const upstreamUrl=await listen(t,upstream);const proxy=await listen(t,createBridgeProxy({key,upstream:upstreamUrl,outbox}));env(t,{WHATSAPP_TRANSPORT:'hermes',HERMES_WHATSAPP_URL:proxy,HERMES_WHATSAPP_KEY:key,HERMES_WHATSAPP_OUTBOX:outbox});
 assert.equal((await fetch(proxy+'/health')).status,401);assert.equal((await fetch(proxy+'/session',{headers:{Authorization:'Bearer '+key}})).status,404);
 const sent=await sendText(owner+'@c.us','unchanged John text','quoted-native');assert.equal(sent.id,'sent-native');
 assert.equal(received.at(-1).body.message,'unchanged John text');assert.equal(received.at(-1).body.replyTo,'quoted-native');
 await startTyping(owner);assert.equal(received.at(-1).body.active,true);await stopTyping(owner);assert.equal(received.at(-1).body.active,false);
 const source=path.join(root,'photo.png');fs.writeFileSync(source,'image fixture');await sendBridgeFile(owner,source,'photo.png','caption',false);
 assert.equal(received.at(-1).body.mediaType,'image');assert.equal(received.at(-1).bytes,'image fixture');assert.deepEqual(fs.readdirSync(outbox),[]);
 await assert.rejects(bridgeRequest('/send-media',{chatId:toBridgeJid(owner),filePath:source}),/403/);
 env(t,{HERMES_WHATSAPP_KEY:'short'});await assert.rejects(bridgeRequest('/health'),/32 characters/);
});

test('Hermes transport: polled native events share FIFO, persistent dedup and deterministic fast commands',async t=>{
 const batch=[event({body:'#add Native transport task'}),event({body:'#add Native transport task'})];
 const upstream=http.createServer((req,res)=>{res.setHeader('Content-Type','application/json');res.end(JSON.stringify(req.url==='/health'?{status:'connected',me:{id:bot+'@s.whatsapp.net',lid:'777777@lid'}}:batch.splice(0)));});
 const url=await listen(t,upstream);env(t,{WHATSAPP_TRANSPORT:'hermes',HERMES_WHATSAPP_URL:url,HERMES_WHATSAPP_KEY:key,ALLOWED_PHONE:owner,WHITELIST_PHONE:''});
 const store=new Storage(':memory:');t.after(()=>store.db.close());let handled=0,resolveTask;const done=new Promise(resolve=>{resolveTask=resolve;});
 const server=createServer(async incoming=>{handled++;const cmd=parseFastCommand(incoming.body);assert.equal(cmd.type,'add');await executeFastCommand(cmd,{store,chatId:incoming.from,senderNumber:incoming.senderNumber,isOwner:true});resolveTask();},{store});
 const botUrl=await listen(t,server);assert.equal((await fetch(botUrl+'/webhook',{method:'POST',body:'{}'})).status,404);
 await Promise.race([done,new Promise((_,reject)=>{const timer=setTimeout(()=>reject(new Error('Native message was not processed')),5000);timer.unref();})]);
 assert.equal(handled,1);assert.equal(store.getTodos(owner).length,1);assert.equal(store.getTodos(owner)[0].task,'Native transport task');
});
