#!/usr/bin/env node
'use strict';
// Offline only: read copied runtime, emit changed chunks; never edit container.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const hashes = {
  '238.js': '0bfc61941a3020b3a3aceed41969367a059c7edf4000c10bca1fc2c5b95cc9f1',
  '8895.js': '10a2e61333e1bde115868bd6d6050b72457c505081c668b91bdb4dabfba0e0c4',
  '9489.js': 'f7d0f214d8ec449884bb302ede0117503d98c7c48199d09f12c844bedcf36e87'
};
function replaceOnce(source, before, after) {
  if (source.split(before).length !== 2) throw new Error('Runtime anchor mismatch');
  return source.replace(before, after);
}
function patch(name, source) {
  if (crypto.createHash('sha256').update(source).digest('hex') !== hashes[name])
    throw new Error('Runtime hash mismatch: ' + name);
  if (name === '238.js') return replaceOnce(source,
    'if(n.has(a.id)||(0,f.Bl)(a,c))return!1;',
    'if(n.has(a.id)||(0,f.Bl)(a,c)||("antigravity"===g&&!require("/app/john-overlay/account-latency.cjs").eligible(a)))return!1;');
  if (name === '8895.js') {
    const before = 'await a2.execute({model:av,body:an,stream:aP,credentials:c,providerSessionId:ax,clientTool:aU,signal:a4.signal,log:d,proxyOptions:a5,providerOverrides:am})';
    if (source.split(before).length !== 3) throw new Error('Executor anchors mismatch');
    return source.replaceAll(before,
      'await require("/app/john-overlay/account-latency.cjs").execute(a2,{model:av,body:an,stream:aP,credentials:c,providerSessionId:ax,clientTool:aU,signal:a4.signal,log:d,proxyOptions:a5,providerOverrides:am})');
  }
  source = replaceOnce(source, 'u=await (0,j.wk)({body:',
    'u=await require("/app/john-overlay/account-latency.cjs").run(j.wk,{body:');
  source = replaceOnce(source,
    '(0,g.vO)(b.connectionId,C)}});if(u.success)return u.response;',
    '(0,g.vO)(b.connectionId,C)}},d?.signal,h);if(u.johnCancelled)return u.response;if(u.johnSlow){F.add(b.connectionId),G=u.error,H=u.status;if(++johnSlowAttempts>=2)return(0,n.yj)(503,"Antigravity accounts unavailable after two slow attempts");continue}if(u.success)return u.response;');
  source = replaceOnce(source, 'F=new Set,G=null,H=null,I=null;for(;;)',
    'F=new Set,G=null,H=null,I=null,johnSlowAttempts=0;for(;;)');
  return source;
}
function prepare(input, output) {
  if (JSON.parse(fs.readFileSync(path.join(input, 'package.json'))).version !== '0.5.116')
    throw new Error('Requires 9Router 0.5.116');
  const files = Object.keys(hashes).map(n => [n, patch(n,
    fs.readFileSync(path.join(input, '.next/server/chunks', n), 'utf8'))]);
  fs.mkdirSync(path.join(output, 'chunks'), { recursive: true });
  for (const [name, content] of files) fs.writeFileSync(path.join(output, 'chunks', name), content);
  fs.copyFileSync(path.join(__dirname, 'account-latency.cjs'), path.join(output, 'account-latency.cjs'));
}
module.exports = { patch, prepare, hashes };
if (require.main === module) {
  if (process.argv.length !== 4) throw new Error('Usage: prepare-overlay.cjs COPIED_APP OUTPUT');
  prepare(process.argv[2], process.argv[3]);
}
