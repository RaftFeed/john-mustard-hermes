import fs from 'node:fs';
const file=process.argv[2] || '/opt/hermes/scripts/whatsapp-bridge/bridge.js';
let source=fs.readFileSync(file,'utf8');
for(const [from,to] of [
 ["session: path.resolve(SESSION_DIR),","session: path.resolve(SESSION_DIR),\n    me: { id: sock?.user?.id || '', lid: sock?.user?.lid || '' },"],
 ["await sock.sendPresenceUpdate('composing', chatId);","await sock.sendPresenceUpdate(req.body.active === false ? 'paused' : 'composing', chatId);"]
]){if(source.split(from).length!==2)throw new Error('Pinned Hermes bridge patch does not match');source=source.replace(from,to);}
fs.writeFileSync(file,source);
