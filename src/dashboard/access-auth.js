import { createPublicKey, verify, createHmac, randomBytes } from 'node:crypto';
import { createDashboardAuth } from './auth.js';

export function createAccessAuth({team, audience, email, origin, fetchKeys=fetch}) {
  if(!/^[a-z0-9-]+$/.test(team||'') || !/^[a-f0-9]{64}$/.test(audience||'') || !email || !origin?.startsWith('https://')) throw new Error('Invalid dashboard Access configuration');
  const issuer=`https://${team}.cloudflareaccess.com`;
  const csrfKey=randomBytes(32);
  const base=createDashboardAuth(randomBytes(32).toString('hex'),{secure:true,origin});
  let keys=[], expires=0, pending;
  async function refresh(){
    if(!pending) pending=(async()=>{
      const response=await fetchKeys(issuer+'/cdn-cgi/access/certs',{redirect:'error',signal:AbortSignal.timeout(5000)});
      if(!response.ok)throw new Error('Access keys unavailable');
      const text=await response.text();if(text.length>100000)throw new Error('Invalid Access keys');
      const data=JSON.parse(text);if(!Array.isArray(data.keys)||data.keys.length>20)throw new Error('Invalid Access keys');
      keys=data.keys.filter(k=>k.kty==='RSA'&&k.alg==='RS256'&&k.use==='sig').map(k=>({kid:k.kid,key:createPublicKey({key:k,format:'jwk'})}));
      expires=Date.now()+300000;
    })().finally(()=>{pending=null;});
    return pending;
  }
  return {...base,
    async session(req){
      try{
        const token=req.headers['cf-access-jwt-assertion'];
        if(typeof token!=='string'||token.length>16000)return null;
        const parts=token.split('.');if(parts.length!==3||parts.some(p=>!p||!/^[A-Za-z0-9_-]+$/.test(p)))return null;
        const header=JSON.parse(Buffer.from(parts[0],'base64url'));
        if(header.alg!=='RS256'||typeof header.kid!=='string')return null;
        if(Date.now()>=expires)await refresh();
        const key=keys.find(k=>k.kid===header.kid);if(!key)return null;
        if(!verify('RSA-SHA256',Buffer.from(parts[0]+'.'+parts[1]),key.key,Buffer.from(parts[2],'base64url')))return null;
        const claims=JSON.parse(Buffer.from(parts[1],'base64url')), now=Date.now()/1000;
        if(claims.iss!==issuer||!Array.isArray(claims.aud)||!claims.aud.includes(audience)||!Number.isFinite(claims.exp)||claims.exp<=now||!Number.isFinite(claims.iat)||claims.iat>now+30||(claims.nbf!==undefined&&(!Number.isFinite(claims.nbf)||claims.nbf>now+30))||claims.email?.toLowerCase()!==email.toLowerCase()||claims.type!=='app')return null;
        return {csrf:createHmac('sha256',csrfKey).update(token).digest('hex'),expires:claims.exp*1000};
      }catch{return null;}
    },
    login(){return {status:403,error:'Gunakan login Google.'};},
    logout(){return 'john_dashboard=; HttpOnly; Secure; SameSite=Strict; Path=/dashboard; Max-Age=0';}
  };
}
