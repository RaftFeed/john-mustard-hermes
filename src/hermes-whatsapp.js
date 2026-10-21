import fs from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { fileURLToPath, pathToFileURL } from 'node:url';

export function whatsappTransport(){const value=process.env.WHATSAPP_TRANSPORT || 'waha';if(!['waha','hermes'].includes(value))throw new Error('WHATSAPP_TRANSPORT must be waha or hermes');return value;}
export function requireNativeAllowlist(){
 const values=(process.env.WHITELIST_PHONE || process.env.ALLOWED_PHONE || '').split(',').map(s=>s.trim()).filter(Boolean);
 if(!values.length||values.some(value=>!/^\+?\d{7,15}(?:@c\.us|@s\.whatsapp\.net)?$/.test(value)))throw new Error('Explicit numeric John WhatsApp allowlist required; wildcards are not permitted');
 return values;
}
export function bridgeConfig(){
 const url=new URL(process.env.HERMES_WHATSAPP_URL || 'http://127.0.0.1:3001');
 const key=process.env.HERMES_WHATSAPP_KEY || '';
 if(!['http:','https:'].includes(url.protocol)||url.username||url.password||url.search||url.hash||url.pathname!=='/')throw new Error('Invalid Hermes WhatsApp bridge URL');
 if(key.length<32)throw new Error('HERMES_WHATSAPP_KEY requires at least 32 characters');
 return {url:url.origin,key};
}
export async function bridgeRequest(endpoint,body,{signal}={}){
 const {url,key}=bridgeConfig();
 const response=await fetch(url+endpoint,{method:body===undefined?'GET':'POST',redirect:'error',headers:{Authorization:`Bearer ${key}`,...(body===undefined?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body:JSON.stringify(body)}),signal:signal?AbortSignal.any([signal,AbortSignal.timeout(70_000)]):AbortSignal.timeout(70_000)});
 if(!response.ok)throw new Error(`Hermes WhatsApp ${endpoint} failed (${response.status})`);
 const chunks=[];let size=0;for await(const chunk of response.body){size+=chunk.length;if(size>4*1024*1024)throw new Error('Hermes WhatsApp response too large');chunks.push(chunk);}
 const result=JSON.parse(Buffer.concat(chunks).toString('utf8'));
 if(result?.success===false)throw new Error(`Hermes WhatsApp ${endpoint} did not succeed`);
 return result;
}
export function toBridgeJid(value){const text=String(value || '');if(/^\d+@(?:g\.us|lid|s\.whatsapp\.net)$/.test(text))return text;const number=text.replace(/@c\.us$/,'');if(!/^\d{7,20}$/.test(number))throw new Error('Invalid WhatsApp destination');return number+'@s.whatsapp.net';}
const johnJid=value=>String(value || '').replace(/:\d+(?=@)/,'').replace(/@s\.whatsapp\.net$/,'@c.us');
function contained(file,root){const realRoot=fs.realpathSync(root),realFile=fs.realpathSync(file);const relative=path.relative(realRoot,realFile);if(!relative||relative.startsWith('..')||path.isAbsolute(relative)||!fs.statSync(realFile).isFile())throw new Error('WhatsApp media outside shared cache');return realFile;}
export function mediaReference(value){if(!value)return null;const root=process.env.HERMES_WHATSAPP_INBOUND || path.resolve('data/whatsapp/inbound');const file=String(value).startsWith('file:')?fileURLToPath(value):value;return pathToFileURL(contained(file,root)).href;}
export function readBridgeMedia(value){if(!String(value).startsWith('file:'))throw new Error('Hermes media must use the shared cache');const file=contained(fileURLToPath(value),process.env.HERMES_WHATSAPP_INBOUND || path.resolve('data/whatsapp/inbound'));if(fs.statSync(file).size>30*1024*1024)throw new Error('WhatsApp media exceeds 30 MB');return fs.readFileSync(file);}
export async function sendBridgeFile(chatId,filepath,filename,caption,asDocument,mentions=[]){
 const root=process.env.HERMES_WHATSAPP_OUTBOX || path.resolve('data/whatsapp/outbox');fs.mkdirSync(root,{recursive:true});
 const ext=path.extname(filename || filepath).toLowerCase();if(!/^\.[a-z0-9]{1,8}$/.test(ext))throw new Error('Invalid outbound file extension');
 if(fs.statSync(filepath).size>30*1024*1024)throw new Error('WhatsApp file exceeds 30 MB');
 const staged=path.join(root,randomUUID()+ext);fs.copyFileSync(filepath,staged);
 try{return await bridgeRequest('/send-media',{chatId:toBridgeJid(chatId),filePath:staged,fileName:path.basename(filename || filepath),caption,mediaType:!asDocument&&['.png','.jpg','.jpeg','.webp','.gif'].includes(ext)?'image':'document',mentions:mentions.map(toBridgeJid)});}
 finally{try{fs.unlinkSync(staged);}catch{}}
}
// Convert the native Hermes event into John's existing intake contract.
export function bridgeEnvelope(event){
 if(!event||event.fromOwner||event.readReceiptKey?.fromMe||!event.messageId)return null;
 if(!/^\d+@(?:s\.whatsapp\.net|c\.us|g\.us|lid)$/.test(event.chatId || '')||!/^\d+@(?:s\.whatsapp\.net|c\.us|lid)$/.test(event.senderId || ''))return null;
 const media=mediaReference(event.mediaUrls?.[0]);const quotedMedia=mediaReference(event.quotedMediaUrls?.[0]);
 const quotedMime={image:'image/jpeg',sticker:'image/webp',audio:'audio/ogg',ptt:'audio/ogg',video:'video/mp4',document:'application/octet-stream'}[event.quotedMediaType];
 return {event:'message',transport:'hermes',payload:{id:event.messageId,from:johnJid(event.chatId),participant:johnJid(event.senderId),_data:{key:{participantPn:/@(?:s\.whatsapp\.net|c\.us)$/.test(event.senderId)?event.senderId:undefined}},fromMe:false,pushName:String(event.senderName || ''),body:String(event.body || ''),timestamp:Number(event.timestamp)||0,hasMedia:Boolean(media),type:event.mediaType==='sticker'?'sticker':undefined,media:media?{url:media,mimetype:event.mime,filename:event.fileName}:undefined,mentionedIds:(event.mentionedIds || []).map(johnJid),replyTo:event.quotedMessageId?{id:event.quotedMessageId,from:johnJid(event.quotedParticipant),body:String(event.quotedText || ''),hasMedia:Boolean(quotedMedia),media:quotedMedia?{url:quotedMedia,mimetype:quotedMime,filename:'quoted'}:undefined}:undefined}};
}
export function startBridgePolling(accept,{intervalMs=1000,onError=()=>{},beforePoll=async()=>{}}={}){
 bridgeConfig();requireNativeAllowlist();
 const controller=new AbortController();let timer;
 async function poll(){try{await beforePoll();const events=await bridgeRequest('/messages',undefined,{signal:controller.signal});if(!Array.isArray(events))throw new Error('Invalid Hermes message batch');for(const event of events){if(controller.signal.aborted)break;try{const body=bridgeEnvelope(event);if(body)await accept(body);}catch(error){onError(error);}}}catch(error){if(!controller.signal.aborted)onError(error);}finally{if(!controller.signal.aborted){timer=setTimeout(poll,intervalMs);timer.unref();}}}
 void poll();return ()=>{controller.abort();clearTimeout(timer);};
}
