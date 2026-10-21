// Run inside the built WhatsApp image with --network none and no session mount.
// Usage: docker run --rm --network none -i --entrypoint node <image> --input-type=module < scripts/smoke-whatsapp-image.js
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
assert.ok(fs.existsSync('/john-bridge/proxy.js'),'Run inside the WhatsApp bridge image');
assert.equal(fs.existsSync('/session/creds.json'),false,'Never use a paired session for this smoke');
const key='offline-smoke-key-with-no-account-123456789';
const child=spawn(process.execPath,['/john-bridge/proxy.js'],{env:{...process.env,HERMES_WHATSAPP_KEY:key},stdio:'ignore'});
let exited=false;child.once('exit',()=>{exited=true;});
try{
 let health;
 for(let i=0;i<100;i++){
  if(exited)throw new Error('Bridge supervisor exited before health check');
  try{const response=await fetch('http://127.0.0.1:3001/health',{headers:{Authorization:'Bearer '+key},signal:AbortSignal.timeout(500)});if(response.ok){health=await response.json();break;}}catch{}
  await delay(200);
 }
 assert.ok(health,'Native bridge did not start');
 assert.equal(typeof health.status,'string');assert.equal(health.me.id,'');
 assert.equal((await fetch('http://127.0.0.1:3001/health')).status,401);
 assert.equal((await fetch('http://127.0.0.1:3001/session',{headers:{Authorization:'Bearer '+key}})).status,404);
 const media=await fetch('http://127.0.0.1:3001/send-media',{method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},body:JSON.stringify({chatId:'628111111111@s.whatsapp.net',filePath:'/etc/passwd'})});
 assert.equal(media.status,403);
 console.log('Native WhatsApp image smoke passed: actual bridge boot, patched identity, proxy authentication and media boundary; no account or external network.');
}finally{
 child.kill('SIGTERM');
 if(!exited)await Promise.race([new Promise(resolve=>child.once('exit',resolve)),delay(3500)]);
}
