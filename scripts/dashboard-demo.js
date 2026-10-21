import fs from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { Storage } from "../src/db.js";
import { createServer } from "../src/server.js";
import { initMonitor } from "../src/monitor.js";
import { serializeSkillToMarkdown, writeSkillToDisk, recordSkillVersion, proposeSkill } from "../src/skills_sync.js";

const root=path.resolve('.runtime/dashboard-preview');fs.mkdirSync(root,{recursive:true});
const store=new Storage(':memory:');
store.db.prepare('DELETE FROM contacts').run();
store.addPerson({name:'Raka (contoh)',phone:'6281234567890',role:'Owner',relationship:'Pemilik workspace contoh'});
store.addPerson({name:'Dina (contoh)',phone:'6281234567891',role:'Keluarga',relationship:'Anggota keluarga contoh'});
const owner='6281234567890@c.us', family='120363000000000000@g.us', now=Date.now();
store.addTodo(owner,'Review rancangan dashboard John',now+3*3600_000,'#john','work','Raka','Periksa navigasi dan editor sebelum dipakai untuk data asli.');
store.addTodo(owner,'Rapikan catatan riset mingguan',now+86400000,'#riset','work','Raka');
store.addTodo(family,'Pesan kebutuhan rumah',now+5*3600_000,'#rumah','work','Dina');
store.addTodo(owner,'Kirim revisi proposal',now-2*3600_000,'#kampus','work','Raka');
const done=store.addTodo(owner,'Siapkan ruang kerja pengujian',null,'#john');store.completeTodo(done,owner,{rawId:true});
store.addReminder(owner,'Review mingguan',now+45*60_000,null,'event',now+105*60_000);
store.addReminder(family,'Belanja kebutuhan rumah',now+140*60_000,null,'event',now+200*60_000);
store.addReminder(owner,'Baca rangkuman riset',now+210*60_000,'daily');
store.saveNote(owner,'panduan_workspace','Data ini hanya contoh. Dashboard mengelola John yang sama, dengan pemilik data tetap terlihat.');
store.saveNote(family,'daftar_belanja','Beras, susu, buah, dan kebutuhan dapur.');
const skillsDir=path.join(root,'skills');
for(const [name,description,prompt] of [['rekap_harian','Rangkum agenda dan tugas yang perlu diperhatikan.','Baca listTodos dan listReminders. Sajikan agenda terdekat, tugas prioritas, lalu hal yang belum selesai.'],['review_mingguan','Siapkan bahan review mingguan.','Baca tugas yang selesai minggu ini dan catatan kerja. Jangan mengarang progres.']]){
 const skill=store.saveSkill(name,description,prompt,{skipDisk:true});writeSkillToDisk(skill,skillsDir);recordSkillVersion(name,serializeSkillToMarkdown(skill),{skillsDir,source:'demo'});
}
proposeSkill('rekap_pengeluaran','Ringkas catatan pengeluaran terpilih.','Baca hanya catatan pemilik yang meminta. Hitung dari data yang tersedia.',{proposalsDir:path.join(skillsDir,'.proposals')});
fs.mkdirSync(path.join(root,'vault/documents'),{recursive:true});const doc=path.join(root,'vault/documents/panduan.txt');fs.writeFileSync(doc,'Dokumen contoh dashboard John.');
store.saveVaultFile({ownerId:owner,filename:'Panduan workspace.txt',category:'documents',filepath:doc,mimetype:'text/plain',filesize:30,summary:'Panduan singkat ruang kerja contoh dan pemisahan data.'});
store.setSetting('dashboard.prompt.active','Kamu adalah John Mustard, asisten pribadi berbasis WhatsApp.\nWaktu sekarang: {{CURRENT_TIME}}.\nJawab dalam bahasa Indonesia, ringkas dan jelas. Pertahankan privasi pemilik data.\nKonfirmasikan mutasi hanya setelah tool berhasil.');
initMonitor(store);
for(const [i,prompt,tools,status] of [[1,'Tampilkan agenda hari ini',['listReminders'],'success'],[2,'Tambah tugas review dashboard',['addTodo'],'success'],[3,'Cari ringkasan catatan riset',['getNote'],'success'],[4,'Periksa koneksi pencarian',['searchWeb'],'error']])store.db.prepare('INSERT INTO dashboard_runs(id,chat_id,started_at,duration_ms,engine,status,prompt,tools,error) VALUES(?,?,?,?,?,?,?,?,?)').run('demo-'+i,owner,now-i*18*60_000,1300+i*240,'legacy',status,prompt,JSON.stringify(tools),status==='error'?'Layanan contoh tidak tersedia':'');
const password=process.env.DASHBOARD_PASSWORD || randomBytes(24).toString('base64url');
process.env.DASHBOARD_DEMO='true';
const server=createServer(()=>{},{store,dashboardOptions:{root,skillsDir,password}});
const port=Number(process.env.DASHBOARD_DEMO_PORT || 4610);
server.listen(port,'127.0.0.1',()=>{
 const address=`http://127.0.0.1:${port}/dashboard`;
 fs.writeFileSync(path.join(root,'access.txt'),`Dashboard contoh\nURL: ${address}\nPassword: ${password}\n`,{mode:0o600});
 console.log(`Dashboard contoh: ${address}\nAkses tersimpan di .runtime/dashboard-preview/access.txt`);
});
