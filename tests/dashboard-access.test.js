import test from 'node:test';
import assert from 'node:assert/strict';
import {generateKeyPairSync,sign} from 'node:crypto';
import {createAccessAuth} from '../src/dashboard/access-auth.js';
test('Access verifies signature, identity, audience and expiry; preserves CSRF and disables password',async()=>{
 const {publicKey,privateKey}=generateKeyPairSync('rsa',{modulusLength:2048});
 const audience='a'.repeat(64),origin='https://john.example';
 const jwk={...publicKey.export({format:'jwk'}),kid:'test',alg:'RS256',use:'sig'};
 const auth=createAccessAuth({team:'john-test',audience,email:'owner@example.com',origin,fetchKeys:async()=>new Response(JSON.stringify({keys:[jwk]}))});
 const claims={iss:'https://john-test.cloudflareaccess.com',aud:[audience],email:'owner@example.com',type:'app',iat:Date.now()/1000,exp:Date.now()/1000+3600};
 const token=(patch={})=>{const a=Buffer.from(JSON.stringify({alg:'RS256',kid:'test'})).toString('base64url')+'.'+Buffer.from(JSON.stringify({...claims,...patch})).toString('base64url');return a+'.'+sign('RSA-SHA256',Buffer.from(a),privateKey).toString('base64url');};
 const request=t=>({headers:{'cf-access-jwt-assertion':t,origin},socket:{}});
 assert.equal(await auth.session(request(undefined)),null);
 const req=request(token()),entry=await auth.session(req);assert.ok(entry);
 assert.equal(auth.authorizeWrite(req,entry),false);req.headers['x-csrf-token']=entry.csrf;assert.equal(auth.authorizeWrite(req,entry),true);req.headers.origin='https://evil.example';assert.equal(auth.authorizeWrite(req,entry),false);
 for(const patch of [{email:'other@example.com'},{aud:['b'.repeat(64)]},{exp:0},{iss:'https://evil.example'},{type:'service'},{nbf:Date.now()/1000+1000}])assert.equal(await auth.session(request(token(patch))),null);
 const valid=token();assert.equal(await auth.session(request(valid.slice(0,-10)+'AAAAAAAAAA')),null);
 assert.equal(auth.login({},'any-password').status,403);
});
