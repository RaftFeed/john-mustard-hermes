import { createAccessAuth } from './access-auth.js';
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createDashboardAuth } from "./auth.js";
import { createDashboardService, DashboardError } from "./service.js";

const assets = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../dashboard");
const files = { "": ["index.html","text/html"], "/": ["index.html","text/html"],
  "/app.js": ["app.js","text/javascript"], "/style.css": ["style.css","text/css"], "/mark.svg": ["mark.svg","image/svg+xml"],
  "/portrait.js": ["portrait.js","text/javascript"],
  "/memory-graph.js": ["memory-graph.js","text/javascript"],
  "/memory-explorer.js": ["memory-explorer.js","text/javascript"],
  "/manifest.webmanifest": ["manifest.webmanifest","application/manifest+json"],
  "/sw.js": ["sw.js","text/javascript"],
  ...Object.fromEntries(["three.module.js","three.core.min.js","AsciiEffect.js"].map(name=>["/vendor/"+name,["vendor/"+name,"text/javascript"]])),
  ...Object.fromEntries(["JohnNarrow.ttf","Rye.ttf","DMSans.ttf","ChineseRocks.ttf"].map(name=>["/assets/"+name,["assets/"+name,"font/ttf"]])),
  "/assets/john-marston.jpg": ["assets/john-marston.jpg","image/jpeg"],
  "/assets/john-mustard-source.png": ["assets/john-mustard-source.png","image/png"],
  "/assets/john-frontier.png": ["assets/john-frontier.png","image/png"] };

export function createDashboard(store, options = {}) {
  const password = options.password ?? process.env.DASHBOARD_PASSWORD;
  const access = process.env.DASHBOARD_AUTH === "cloudflare";
  if ((!password && !access) || process.env.DASHBOARD_ENABLED === "false") return null;
  if (!store?.db) throw new Error("Dashboard membutuhkan Storage.");
  const auth = access ? createAccessAuth({team:process.env.DASHBOARD_ACCESS_TEAM,audience:process.env.DASHBOARD_ACCESS_AUD,email:process.env.DASHBOARD_ACCESS_EMAIL,origin:process.env.DASHBOARD_ORIGIN}) : createDashboardAuth(password, { secure: process.env.DASHBOARD_SECURE_COOKIE === "true", origin: process.env.DASHBOARD_ORIGIN || "", ...options.auth });
  const service = createDashboardService(store, options);
  return async function handle(req,res,url) {
    res.setHeader("Cache-Control","no-store");
    res.setHeader("X-Content-Type-Options","nosniff");
    res.setHeader("X-Frame-Options","DENY");
    res.setHeader("Referrer-Policy","no-referrer");
    res.setHeader("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");
    const send=(status,data)=>{res.writeHead(status,{"Content-Type":"application/json; charset=utf-8"});res.end(JSON.stringify(data));};
    try {
      const route=url.pathname.slice("/dashboard".length);
      if(req.method==="GET" && files[route]) {
        const [name,mime]=files[route],content=fs.readFileSync(path.join(assets,name));res.writeHead(200,{"Content-Type":`${mime}; charset=utf-8`});return res.end(content);
      }
      if(!route.startsWith("/api/"))return send(404,{error:"Halaman tidak ditemukan."});
      if(!["GET","POST","PUT","DELETE"].includes(req.method))return send(405,{error:"Metode tidak didukung."});
      const parts=route.slice(5).split("/").map(decodeURIComponent), [resource,id]=parts;
      if(parts.length>2)return send(404,{error:"Endpoint tidak ditemukan."});
      const entry=await auth.session(req);
      if(req.method==="GET" && resource==="session")return entry ? send(200,{owner:true,csrf:entry.csrf,expires:entry.expires}) : send(401,{error:"Silakan masuk.",auth:access?"cloudflare":"password"});
      const login=resource==="login" && req.method==="POST";
      if(!login && !entry)return send(401,{error:"Sesi berakhir. Silakan masuk lagi."});
      if(req.method!=="GET") {
        if(!auth.sameOrigin(req) || (!login && !auth.authorizeWrite(req,entry)))return send(403,{error:"Permintaan tidak sah. Muat ulang halaman."});
        if(!/^application\/json(?:\s*;|$)/i.test(req.headers["content-type"]||""))return send(415,{error:"Gunakan application/json."});
        const allowed={login:["POST"],logout:["POST"],todos:["POST","PUT","DELETE"],agenda:["POST","PUT","DELETE"],notes:["POST","PUT","DELETE"],vault:["POST","PUT","DELETE"],contacts:["POST","PUT","DELETE"],skills:["POST","PUT","DELETE"],proposals:["PUT"],prompt:["PUT"],mcp:["PUT"],runtime:["PUT"],native:["PUT"],memory:["POST","PUT"],backup:["POST"],"local-machine":["POST"]};
        if(!allowed[resource]?.includes(req.method))return send(405,{error:"Aksi tidak didukung pada resource ini."});
      }
      let body={};
      if(req.method!=="GET") {
        const chunks=[];let size=0;
        for await(const chunk of req){size+=chunk.length;if(size>(login?4096:9*1024*1024))return send(413,{error:"Permintaan terlalu besar."});chunks.push(chunk);}
        try{body=JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");if(!body||typeof body!=="object"||Array.isArray(body))throw new Error();}catch{return send(400,{error:"JSON tidak valid."});}
      }
      if(login){const result=auth.login(req,body.password);if(result.cookie)res.setHeader("Set-Cookie",result.cookie);return send(result.status,result.error?{error:result.error}:{owner:true,csrf:result.csrf});}
      if(resource==="logout" && req.method==="POST"){res.setHeader("Set-Cookie",auth.logout(req));return send(200,{ok:true,...(access?{redirect:"/cdn-cgi/access/logout"}:{})});}
      if(resource==="download" && req.method==="GET") {
        const file=service.download(id);res.setHeader("Content-Security-Policy","sandbox; default-src 'none'");
        res.writeHead(200,{"Content-Type":"application/octet-stream","Content-Disposition":`attachment; filename*=UTF-8''${encodeURIComponent(file.name)}`});
        const stream=fs.createReadStream(file.file);stream.on("error",()=>res.destroy());stream.pipe(res);return;
      }
      if(options.nativeAdapter) {
        const native=await options.nativeAdapter({method:req.method,resource,id,body,params:url.searchParams});
        if(native?.handled && native.download){
          res.setHeader("Content-Security-Policy","sandbox; default-src 'none'");
          res.writeHead(200,{"Content-Type":native.download.contentType || "application/octet-stream","Content-Disposition":`attachment; filename*=UTF-8''${encodeURIComponent(native.download.name)}`});
          const stream=fs.createReadStream(native.download.file);stream.on("error",()=>res.destroy());stream.pipe(res);return;
        }
        if(native?.handled)return send(200,native.result);
      }
      const result=await service.handle(req.method,resource,id,body,url.searchParams);
      if(options.afterMutation && req.method!=="GET")await options.afterMutation({resource,id,body,result});
      return send(200,result);
    } catch(error) { return send(error instanceof DashboardError?error.status:400,{error:error instanceof DashboardError?error.message:"Permintaan gagal. Periksa data dan coba kembali."}); }
  };
}
