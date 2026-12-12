const $ = selector => document.querySelector(selector);
const e = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const paths = {
  overview:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  todos:'M9 5h11 M9 12h11 M9 19h11 M3 5l1 1 2-3 M3 12l1 1 2-3 M3 19l1 1 2-3',
  agenda:'M5 3v4 M19 3v4 M3 9h18 M3 5h18v16H3z M7 13h3 M14 13h3 M7 17h3',
  logbooks:'M4 3h13a3 3 0 0 1 3 3v15H7a3 3 0 0 1-3-3V3z M4 17h16 M8 7h8 M8 11h5',
  external:'M14 3h7v7 M10 14 21 3 M21 14v7H3V3h7',
  knowledge:'M4 3h12l4 4v14H4z M15 3v5h5 M8 12h8 M8 16h6',
  skills:'M13 2 4 14h7l-1 8 10-13h-7z',
  mcp:'M8 2v5 M16 2v5 M6 7h12v4a6 6 0 0 1-12 0z M12 17v5',
  prompt:'M4 5h16 M12 5v15 M8 20h8',
  contacts:'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2 M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8 M17 4a4 4 0 0 1 0 8 M22 21v-2a4 4 0 0 0-3-4',
  activity:'M3 12h4l3-8 4 16 3-8h4',
  runtime:'M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M10 2h4l1 3 3 1 3-1 2 4-2 2v3l2 2-2 4-3-1-3 1-1 3h-4l-1-3-3-1-3 1-2-4 2-2v-3L1 9l2-4 3 1 3-1z',
  search:'m21 21-5-5 M10 3a7 7 0 1 0 0 14 7 7 0 0 0 0-14'
};
const icon = name => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name] || paths.overview}"/></svg>`;
const pages = {
  overview:['Ringkasan','Status, pekerjaan, dan hal yang perlu diperhatikan.'],
  todos:['To-do','Tugas yang perlu dikerjakan, siapa pemiliknya, dan kapan jatuh tempo.'],
  agenda:['Agenda & pengingat','Kelola jadwal tanpa menggandakan pengiriman pengingat.'],
  logbooks:['Logbook','Catatan kegiatan dan spreadsheet untuk setiap logbook.'],
  knowledge:['Knowledge','Catatan dan dokumen yang menjadi pegangan John.'],
  skills:['Skills','SOP yang bisa dipakai John, dengan riwayat versi dan persetujuan.'],
  mcp:['Koneksi MCP','Atur koneksi eksternal dan periksa tools yang tersedia.'],
  prompt:['System prompt','Tulis draft, bandingkan perubahan, lalu aktifkan untuk turn berikutnya.'],
  contacts:['Kontak','Identitas dan preferensi konteks untuk keluarga serta pengguna John.'],
  activity:['Aktivitas','Ikuti pekerjaan agent dan perubahan dari dashboard.'],
  native:['Hermes','Sesi agent, jadwal otomatis, memori dan kondisi runtime native.'],
  runtime:['Pengaturan','Periksa runtime dan pilih engine percakapan.']
};
let portraitModule, memoryModule, memoryExplorer;
const memoryView = () => state.page === 'knowledge';
function unmountMemory(){memoryExplorer?.destroy();memoryExplorer=null;}
const state = {page:'overview',tab:'',scope:'',query:'',data:null,scopes:[],edit:null,csrf:'',load:0,busy:false,dirty:false,simple:localStorage.getItem('john.dashboard.simpleMode')==='1',splitPage:'',splitLoad:0};
const CONFIG_PAGES = new Set(['prompt','skills','mcp','contacts','runtime']);
const fmt = (timestamp, timeOnly=false) => timestamp ? new Intl.DateTimeFormat('id-ID',{timeZone:'Asia/Jakarta',...(timeOnly?{hour:'2-digit',minute:'2-digit'}:{day:'numeric',month:'short',year:'numeric',hour:'2-digit',minute:'2-digit'})}).format(new Date(timestamp)) : 'Tanpa tanggal';
const day = timestamp => timestamp ? new Intl.DateTimeFormat('id-ID',{timeZone:'Asia/Jakarta',day:'numeric',month:'short'}).format(timestamp) : '';
const localInput = timestamp => timestamp ? new Date(Number(timestamp)+7*3600_000).toISOString().slice(0,16) : '';
const iso = value => value ? new Date(value+'+07:00').toISOString() : null;
const pill = (label,tone='gray') => `<span class="pill ${tone}">${e(label)}</span>`;
const status = value => value==='error'?pill('Gagal','red'):value==='success'?pill('Selesai','green'):value==='warning'?pill('Selesai dengan kendala','amber'):value==='pending'?pill('Menunggu','amber'):pill(value);
function scopeLabel(value){ const item=state.scopes.find(s=>s.value===value || s.value===value?.replace(/@c\.us$/,""));return `<span class="scope-label ${value?.endsWith('@g.us')?'group':''}" title="${e(value)}">${e(item?.label || value || 'Global')}${item?.group?' · Grup':''}</span>`; }
function toast(message){$('#toast').textContent=message;$('#toast').hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('#toast').hidden=true,4000);}
function notice(message,error=false){$('#notice').innerHTML=message?`<div class="callout ${error?'error':''}">${e(message)}</div>`:'';}
async function api(resource,{method='GET',body}={}){
  const response=await fetch('/dashboard/api/'+resource,{method,credentials:'same-origin',headers:{...(method!=='GET'?{'Content-Type':'application/json','X-CSRF-Token':state.csrf}:{})},...(body!==undefined?{body:JSON.stringify(body)}:{})});
  const result=await response.json();
  if(result.auth==='cloudflare'){ $('#login-form').hidden=true; if(!$('#google-login'))$('#login-form').insertAdjacentHTML('afterend','<a id="google-login" class="primary-link" href="/cdn-cgi/access/login">Masuk dengan Google</a>'); }
  if(response.status===401 && resource!=='login'){showLogin();throw new Error(result.error);}
  if(!response.ok){const error=new Error(result.error || 'Permintaan gagal.');error.status=response.status;throw error;}
  return result;
}
function showLogin(){unmountMemory();$('#login').hidden=false;$('#app').hidden=true;state.csrf='';if(!$('#login-form').hidden)$('#password').focus();}
function applySimpleMode(){
  document.body.classList.toggle('simple-mode',state.simple);
  $('#simple-toggle')?.setAttribute('aria-pressed',String(state.simple));
  nav();
  if(state.simple && CONFIG_PAGES.has(state.page) && !state.dirty)location.hash='#overview';
}
function renderSkeleton(page){
  const rows=(n,cls='skel-row')=>Array.from({length:n},()=>`<div class="${cls}"><span class="skel skel-line w-lg"></span><span class="skel skel-line w-sm"></span></div>`).join('');
  if(page==='overview'){
    return `<div class="skel-hero"><div class="skel-hero-copy"><span class="skel skel-title"></span><span class="skel skel-line w-md"></span><div class="skel-actions"><span class="skel skel-pill"></span><span class="skel skel-pill"></span></div></div><div class="skel skel-portrait"></div></div>`+
      `<div class="summary-line">${Array.from({length:4},()=>`<div class="summary-item"><span class="skel skel-line w-xs"></span></div>`).join('')}</div>`+
      `<div class="overview-grid"><div class="overview-column">${rows(4)}</div><div class="overview-column">${rows(4)}</div></div>`;
  }
  if(page==='runtime'||page==='prompt'){
    return `<div class="prompt-layout"><div class="skel-card">${rows(5)}</div><div class="skel-card">${rows(3)}</div></div>`;
  }
  if(page==='split'){
    return `<div class="split-skel">${rows(6)}</div>`;
  }
  return `<div class="table-wrap skel-table">${Array.from({length:6},()=>`<div class="skel-table-row"><span class="skel skel-line w-lg"></span><span class="skel skel-line w-sm"></span><span class="skel skel-pill"></span></div>`).join('')}</div>`;
}
function nav(){ const configHtml=state.simple?'':`<div class="nav-group">Konfigurasi</div>`+['prompt','skills','mcp','contacts','runtime'].map(link).join('');$('#navigation').innerHTML=`<div class="nav-group">Operasional</div>`+['overview','todos','agenda','logbooks','knowledge','activity','native'].map(link).join('')+configHtml;$('#search-icon').innerHTML=icon('search'); }
function link(page){return `<div class="nav-item"><a class="nav-link" href="#${page}" ${state.page===page?'aria-current="page"':''}>${icon(page)}<span>${e(pages[page][0])}</span></a><button type="button" class="nav-split-btn split-only" data-split-open="${page}" title="Buka di panel pendamping" aria-label="Buka ${e(pages[page][0])} di panel pendamping">◫</button></div>`;}
async function boot(){try{const session=await api('session');state.csrf=session.csrf;$('#login').hidden=true;$('#app').hidden=false;const [scopes,overview]=await Promise.all([api('scopes'),api('overview')]);state.scopes=scopes;$('#engine-badge').textContent='Hermes aktif';$('#demo-banner').hidden=!overview.demo;applySimpleMode();renderScopes();await navigate();}catch{showLogin();}}
function renderScopes(){const previous=state.scope;$('#scope').innerHTML='<option value="">Semua pemilik</option>'+state.scopes.map(s=>`<option value="${e(s.value)}">${e(s.label)}${s.group?' · Grup':''}</option>`).join('');$('#scope').value=previous;}
async function navigate(){unmountMemory();state.page=location.hash.slice(1) in pages?location.hash.slice(1):'overview';state.tab='';state.edit=null;state.dirty=false;state.query='';$('#search').value='';nav();$('#page-title').textContent=pages[state.page][0];$('#breadcrumb').textContent=pages[state.page][0];$('#page-description').textContent=pages[state.page][1];await load();}

function endpoint(){return state.page==='knowledge'?(state.tab || 'notes'):state.page==='skills'&&state.tab==='proposals'?'proposals':state.page;}
async function load({quiet=false}={}){
  const sequence=++state.load;
  if(memoryView()&&memoryExplorer){$('#refresh').disabled=true;try{await memoryExplorer.refresh();$('#last-update').textContent='Diperbarui '+fmt(Date.now(),true);}finally{$('#refresh').disabled=false;}return;}
  unmountMemory();
  if(!quiet){$('#content').innerHTML=renderSkeleton(state.page);$('#content').setAttribute('aria-busy','true');}
  $('#refresh').disabled=true;$('#refresh').classList.add('is-loading');$('#refresh').textContent='Memperbarui…';
  try{const data=memoryView()?null:await api(endpoint()+'?scope='+encodeURIComponent(state.scope));if(sequence!==state.load)return;state.data=data;notice('');await render();if(!quiet&&!memoryView())animateArrival();$('#last-update').textContent='Diperbarui '+fmt(Date.now(),true);$('#content').setAttribute('aria-busy','false');}
  catch(error){if(sequence===state.load){notice(error.message,true);$('#content').innerHTML=empty('Data belum bisa dimuat','Periksa koneksi, lalu pilih Perbarui.');}}
  finally{if(sequence===state.load){$('#refresh').disabled=false;$('#refresh').classList.remove('is-loading');$('#refresh').textContent='Perbarui';$('#content').setAttribute('aria-busy','false');}}
}
// Anime.js-inspired short timelines and capped staggering, using native WAAPI.
function animateArrival(){
  if(matchMedia('(prefers-reduced-motion: reduce)').matches||document.hidden)return;
  const content=$('#content');
  const heading=$('.page-heading');
  if(heading&&getComputedStyle(heading).display!=='none')heading.animate([{opacity:.5,transform:'translateY(4px)'},{opacity:1,transform:'translateY(0)'}],{duration:200,easing:'cubic-bezier(.16,1,.3,1)'});
  const groups=Array.from(content.children).slice(0,4);
  groups.forEach((node,index)=>node.animate(
    [{opacity:.45,transform:'translateY(6px)'},{opacity:1,transform:'translateY(0)'}],
    {duration:240,delay:index*25,easing:'cubic-bezier(.16,1,.3,1)'}));
  const rows=Array.from(content.querySelectorAll('tbody tr,.schedule-row,.connection')).slice(0,6);
  rows.forEach((node,index)=>node.animate([{opacity:.35},{opacity:1}],
    {duration:180,delay:Math.min(index*18,90),easing:'ease-out'}));
}
function empty(title,description,action=''){return `<div class="empty"><h2>${e(title)}</h2><p>${e(description)}</p>${action}</div>`;}
const button = (label,action,style='secondary',extra='') => `<button type="button" class="${style}" data-action="${action}" ${extra}>${label}</button>`;
const actionId = row => `data-id="${e(row.id ?? row.name)}"`;
function tabs(items){return `<div class="tabs" role="group" aria-label="Pilih tampilan">${items.map(([value,label])=>button(e(label),'tab',value===(state.tab || items[0][0])?'active':'',`data-tab="${value}"`)).join('')}</div>`;}
function filtered(rows){return rows.filter(row=>!state.query || JSON.stringify(row).toLowerCase().includes(state.query.toLowerCase()));}
function table(headers,rows){return `<div class="table-wrap" role="region" aria-label="Daftar ${e(pages[state.page][0])}" tabindex="0"><table><thead><tr>${headers.map(h=>`<th scope="col">${e(h)}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;}
function rowButtons(row,extra=''){return `<div class="row-actions">${extra}${button('Edit','edit','quiet',actionId(row))}${button('Hapus','delete','quiet',actionId(row))}</div>`;}
function render(){
  $('#main').dataset.page=state.page;
  if(state.page!=='overview')portraitModule?.unmountPortrait();
  $('.search-wrap').hidden=['overview','prompt','runtime'].includes(state.page)||memoryView();
  $('.scope-filter').hidden=!['todos','agenda','knowledge','activity'].includes(state.page)||(state.page==='activity'&&state.tab!==''&&state.tab!=='runs')||memoryView();
  $('.filterbar').hidden=$('.search-wrap').hidden&&$('.scope-filter').hidden;
  $('#page-actions').innerHTML=['todos','agenda','skills','contacts','mcp'].includes(state.page) && state.tab!=='proposals'?button('+ '+({todos:'Tugas',agenda:'Agenda',skills:'Skill',contacts:'Kontak',mcp:'Koneksi'}[state.page]),'new','primary'):'';
  if(memoryView())return renderMemory();
  if(state.page==='overview')return renderOverview();
  if(state.page==='prompt')return renderPrompt();
  if(state.page==='mcp')return renderMcp();
  if(state.page==='activity')return renderActivity();
  if(state.page==='logbooks')return renderLogbooks();
  if(state.page==='runtime')return renderRuntime();
  if(state.page==='native')return renderNative();
  if(state.page==='skills'&&state.tab==='proposals')return renderProposals();
  renderCollection();
}
async function renderMemory(){
  const sequence=state.load;
  $('#content').innerHTML='<div id="memory-explorer"></div>';
  memoryModule ||= import('./memory-explorer.js');
  const {createMemoryExplorer}=await memoryModule;
  if(sequence!==state.load||!memoryView())return;
  memoryExplorer=createMemoryExplorer($('#memory-explorer'),{api,confirm:confirmAction,toast,onDirty:value=>{state.dirty=value;}});
}
function renderNative(){
  const data=state.data, tab=state.tab||'sessions';
  let content='';
  if(tab==='sessions')content=table(['Sesi','Asal / model','Pesan','Mulai'],filtered(data.sessions).map(row=>`<tr><td>${e(row.title||row.id)}</td><td><span class="row-title">${e(row.source||'—')}</span><span class="row-sub">${e(row.model||'')}</span></td><td>${e(row.message_count??'—')}</td><td>${fmt(Number(row.started_at)*(Number(row.started_at)<1e12?1000:1))}</td></tr>`));
  if(tab==='jobs')content=table(['Pekerjaan','Jadwal / penerima','Status','Tindakan'],filtered(data.jobs).map(job=>`<tr><td>${e(job.name)}</td><td><span class="row-title">${e(job.schedule)}</span><span class="row-sub">${e(job.deliver)}</span></td><td>${pill(job.enabled?'Aktif':'Dijeda',job.enabled?'green':'gray')}</td><td><div class="row-actions">${button(job.enabled?'Jeda':'Lanjutkan','native-cron','secondary',`data-id="${e(job.job_id)}" data-operation="${job.enabled?'pause':'resume'}"`)}${button('Jalankan sekarang','native-cron','quiet',`data-id="${e(job.job_id)}" data-operation="run"`)}</div></td></tr>`));
  if(tab==='memory')content=Object.entries(data.memories).map(([name,value])=>`<section><h2>${e(name)}</h2><pre>${e(value.content||'Belum ada memori tersimpan.')}</pre></section>`).join('');
  if(tab==='system')content=`<div class="runtime-row"><span>Model owner</span><b>${e(data.model)}</b></div><div class="runtime-row"><span>Profile</span><b>${e(data.profile)}</b></div><div class="runtime-row"><span>Plugin aktif</span><b>${e(data.plugins.join(', '))}</b></div><div class="section-title section-spaced"><h2>Perbedaan yang perlu adapter</h2></div>${data.conflicts.map(value=>`<p class="callout">${e(value)}</p>`).join('')}`;
  $('#content').innerHTML=tabs([['sessions','Sesi'],['jobs','Cron & pekerjaan'],['memory','Memori'],['system','Runtime & perbedaan']])+content;
}
function renderLogbooks(){
  const data=state.data, rows=filtered(data.books);
  if(data.sync.error)notice(data.sync.error,true);
  $('#content').innerHTML=`<div class="section-title"><span class="count-label">${rows.length} logbook</span>${data.folder_url?`<a href="${e(data.folder_url)}" target="_blank" rel="noopener noreferrer" aria-label="Buka folder logbook di tab baru">Folder logbook ${icon('external')}</a>`:''}</div>`+
    `<p class="muted">Sync terakhir: ${data.sync.synced_at?fmt(data.sync.synced_at):'Belum pernah'}${data.sync.pending?' · Pembaruan menunggu sinkronisasi':''}</p>`+
    (rows.length?table(['Logbook','Entri','Lengkap','Draft','Status','Spreadsheet'],rows.map(row=>`<tr><td><span class="row-title">${e(row.name)}</span><span class="row-sub">ID ${e(row.id)}</span></td><td class="time">${e(row.entries)}</td><td class="time">${e(row.complete)}</td><td class="time">${e(row.drafts)}</td><td>${row.active?pill('Aktif','green'):pill('Tersimpan')}</td><td>${row.spreadsheet_url?`<a class="primary-link quiet" href="${e(row.spreadsheet_url)}" target="_blank" rel="noopener noreferrer" aria-label="Buka spreadsheet ${e(row.name)} di tab baru">Buka spreadsheet ${icon('external')}</a>`:'<span class="muted">Belum tersedia</span>'}</td></tr>`)):empty(state.query?'Tidak ada logbook yang cocok':'Belum ada logbook','Logbook yang tersimpan akan muncul di sini.'));
}
function renderOverview(){queueMicrotask(mountPortrait);const d=state.data;$('#engine-badge').textContent='Hermes aktif';$('#demo-banner').hidden=!d.demo;
  const summary=`<div class="summary-line"><a class="summary-item summary-link" href="#todos"><strong>${d.pending}</strong><span>tugas aktif</span></a><a class="summary-item summary-link" href="#agenda"><strong>${d.reminders}</strong><span>pengingat menunggu</span></a><a class="summary-item summary-link" href="#activity"><strong>${d.active.length}</strong><span>turn berjalan</span></a><a class="summary-item summary-link" href="#activity"><strong>${d.errors}</strong><span>error dalam 24 jam</span></a></div>`;
  const next=d.next.length?d.next.map(r=>`<div class="schedule-row"><div class="schedule-time">${fmt(r.remind_at,true)}<small>${day(r.remind_at)}</small></div><div><h3>${e(r.message)}</h3>${scopeLabel(r.chat_id)}</div>${pill(r.task_type==='event'?'Acara':'Pengingat',r.remind_at<Date.now()?'amber':'gray')}</div>`).join(''):empty('Belum ada agenda terdekat','Tambahkan acara atau pengingat dari halaman Agenda.');
  const runs=d.active.length?d.active.map(r=>`<div class="activity-row"><span class="status-dot"></span><div><p>${e(r.prompt)}</p>${scopeLabel(r.chat_id)}</div>${pill('Berjalan','amber')}</div>`).join(''):'';
  const recent=d.recent.length?d.recent.map(r=>`<div class="activity-row"><span class="status-dot"></span><div><p>${e(r.prompt || 'Turn tanpa teks')}</p><small>${e(r.engine)} · ${Math.round(r.duration_ms/100)/10}s · ${scopeLabel(r.chat_id)}</small></div><span class="time">${fmt(r.started_at,true)}</span></div>`).join(''):empty('Aktivitas akan muncul di sini','Percakapan yang diproses John akan tercatat beserta tools dan hasilnya.');
  const intro=`<div class="overview-intro"><div class="overview-copy"><h1 class="overview-title">John<br>Mustard.</h1><p>Agenda, pengetahuan, dan aktivitas asistenmu.</p><div class="overview-links"><a class="primary-link" href="#todos">Buka to-do</a><a href="#activity">Lihat aktivitas</a></div></div><div><button type="button" class="portrait" id="portrait" aria-label="Sapa John Mustard" title="Gerakkan pointer atau tekan untuk menyapa"><img class="portrait-fallback" src="/dashboard/assets/john-marston.jpg" width="735" height="920" alt=""></button><div class="john-dialogue"><span class="dialogue-name">John Mustard</span><p class="portrait-hint" aria-hidden="true">Klik John untuk menyapa.</p><span class="dialogue-live sr-only" role="status" aria-live="polite"></span><span class="dialogue-key" aria-hidden="true">↵</span></div></div></div>`;
  $('#content').innerHTML=intro+summary+`<div class="overview-grid"><section class="overview-column"><div class="section-title"><h2>Berikutnya di agenda</h2><a href="#agenda">Lihat agenda</a></div>${next}<div class="section-title section-spaced"><h2>Jejak aktivitas</h2><a href="#activity">Lihat aktivitas</a></div>${runs}${recent}</section><section class="overview-column"><div class="tech-detail"><div class="section-title"><h2>Kondisi sistem</h2><a href="#runtime">Pengaturan</a></div><div class="service-list">${d.services.map(s=>`<div class="service-row"><div><h3>${e(s.name)}</h3><small>${e(s.detail)}</small></div>${pill({running:'Berjalan',configured:'Dikonfigurasi',unconfigured:'Belum diatur',managed:'Dikelola John'}[s.status],s.status==='running'?'green':s.status==='unconfigured'?'amber':'gray')}</div>`).join('')}</div></div><div class="section-title"><h2>Pengetahuan & kemampuan</h2></div><div class="runtime-row"><span>Catatan tersimpan</span><b>${d.knowledge}</b></div><div class="runtime-row"><span>Dokumen di vault</span><b>${d.vault}</b></div><div class="runtime-row"><span>Skills aktif</span><b>${d.skills}</b></div><div class="runtime-row tech-detail"><span>Memori proses</span><b>${Math.round(d.memory/1024/1024)} MB</b></div><div class="callout section-spaced tech-detail">Prompt, skills, dan data dikelola dari sumber yang sama dengan WhatsApp. Pemilik setiap item tetap dipertahankan.</div></section></div>`;
}
async function mountPortrait(){try{portraitModule ??= await import('./portrait.js');const target=$('#portrait');if(target&&state.page==='overview')portraitModule.mountPortrait(target);}catch{$('#portrait')?.setAttribute('data-fallback','true');}}
function renderCollection(){const kind=endpoint(),rows=filtered(state.data || []);let headers=[],content=[];
  if(kind==='todos'){headers=['Tugas','Pemilik','Deadline','Status','Aksi'];content=rows.map(r=>`<tr data-row-edit="${e(r.id)}"><td><div class="todo-cell"><button type="button" class="todo-check ${r.done?'checked':''}" data-action="${r.done?'reopen':'complete'}" ${actionId(r)} aria-label="${r.done?'Buka lagi tugas':'Tandai selesai'}" title="${r.done?'Buka lagi':'Tandai selesai'}">${r.done?'✓':''}</button><div><span class="row-title ${r.done?'is-done':''}">${e(r.task)}</span><span class="row-sub">${e([r.assignee,r.tag,r.category==='routine'?'Rutin':''].filter(Boolean).join(' · '))}</span></div></div></td><td>${scopeLabel(r.chat_id)}</td><td class="time">${fmt(r.deadline)}</td><td>${pill(r.done?'Selesai':r.deadline&&r.deadline<Date.now()?'Terlewat':'Aktif',r.done?'green':r.deadline&&r.deadline<Date.now()?'red':'gray')}</td><td>${rowButtons(r,button(r.done?'Buka lagi':'Selesai',r.done?'reopen':'complete','quiet',actionId(r)))}</td></tr>`);}
  if(kind==='agenda'){headers=['Agenda','Pemilik','Waktu','Status','Aksi'];content=rows.map(r=>`<tr ${r.task_type==='scheduled_action'?'':`data-row-edit="${e(r.id)}"`}><td><span class="row-title">${e(r.message)}</span><span class="row-sub">${e(r.task_type==='event'?'Acara':r.task_type==='scheduled_action'?'Otomasi terjadwal':'Pengingat')}${r.recurrence?' · '+e(r.recurrence):''}</span></td><td>${scopeLabel(r.chat_id)}</td><td><span class="time">${fmt(r.event_at || r.remind_at)}</span><div class="row-sub">Pengingat ${fmt(r.remind_at)}</div></td><td>${status(r.status)}</td><td>${r.task_type==='scheduled_action'?'<span class="muted">Dikelola bot</span>':rowButtons(r)}</td></tr>`);}
  if(kind==='notes'){headers=['Catatan','Pemilik','Diperbarui','Aksi'];content=rows.map(r=>`<tr><td><span class="row-title">${e(r.key)}</span><span class="row-sub">${e(r.content.slice(0,150))}${r.content.length>150?'…':''}</span></td><td>${scopeLabel(r.chat_id)}</td><td class="time">${fmt(r.updated_at)}</td><td>${rowButtons(r)}</td></tr>`);}
  if(kind==='vault-archive'){headers=['Dokumen diarsipkan','Pemilik','Diarsipkan','Aksi'];content=rows.map(r=>`<tr><td><span class="row-title">${e(r.filename)}</span><span class="row-sub">${e(r.category)}</span></td><td>${scopeLabel(r.owner_id)}</td><td class="time">${fmt(r.deleted_at)}</td><td>${button('Pulihkan','vault-restore','secondary',actionId(r))}</td></tr>`);}
  if(kind==='vault'){headers=['Dokumen','Pemilik','Kategori','Ukuran','Aksi'];content=rows.map(r=>`<tr><td><span class="row-title">${e(r.filename)}</span><span class="row-sub">${e((r.summary || 'Belum ada ringkasan').slice(0,130))}</span></td><td>${scopeLabel(r.owner_id)}</td><td>${e(r.category)}</td><td class="time">${Math.ceil(r.filesize/1024)} KB</td><td><div class="row-actions"><a class="download-link" href="/dashboard/api/download/${r.id}">Unduh</a>${button('Edit','edit','quiet',actionId(r))}${button('Arsipkan','delete','quiet',actionId(r))}</div></td></tr>`);}
  if(kind==='skills'){headers=['Skill','Deskripsi','Aksi'];content=rows.map(r=>`<tr ${r.archived?'':`data-row-edit="${e(r.name)}"`}><td><span class="row-title">${e(r.name)}</span><span class="row-sub">${r.archived?'Diarsipkan':'SOP aktif'}</span></td><td class="row-sub">${e(r.description)}</td><td>${r.archived?button('Versi & pemulihan','skill-history','secondary',`data-id="${e(r.name)}"`):rowButtons({...r,id:r.name},button('Versi','skill-history','quiet',`data-id="${e(r.name)}"`))}</td></tr>`);}
  if(kind==='contacts'){headers=['Nama','Nomor','Hubungan','Aksi'];content=rows.map(r=>`<tr data-row-edit="${e(r.name)}"><td><span class="row-title">${e(r.name)}</span><span class="row-sub">${e(r.role)}</span></td><td class="time">${e(r.phone || 'Belum diisi')}</td><td>${e(r.relationship)}</td><td>${rowButtons(r)}</td></tr>`);}
  const intro=state.page==='skills'?tabs([['skills','Skills aktif'],['proposals','Proposal']]):'';
  $('#content').innerHTML=intro+`<div class="section-title"><span class="count-label">${rows.length} item${state.scope?' · pemilik terpilih':''}</span></div><div class="work-grid ${state.edit?'has-editor':''}"><div>${content.length?table(headers,content):empty(state.query?'Tidak ada hasil yang cocok':'Belum ada item','Gunakan tombol tambah untuk mengisi bagian ini. Setiap data akan diberi pemilik yang jelas.')}</div>${state.edit?editor(kind,state.edit):''}</div>`;
}
function field(name,label,value='',type='text',options={}){const {required=false,max=2000,hint='',items=[]}=options;let input;
  if(type==='textarea')input=`<textarea aria-label="${e(label)}" name="${name}" maxlength="${max}" ${required?'required':''}>${e(value)}</textarea>`;
  else if(type==='select')input=`<select aria-label="${e(label)}" name="${name}" ${required?'required':''}>${items.map(([v,l])=>`<option value="${e(v)}" ${String(value)===String(v)?'selected':''}>${e(l)}</option>`).join('')}</select>`;
  else input=`<input aria-label="${e(label)}" name="${name}" type="${type}" value="${e(value)}" maxlength="${max}" ${required?'required':''}>`;
  return `<label class="field"><span>${e(label)}</span>${input}${hint?`<small>${e(hint)}</small>`:''}</label>`;
}
function ownerField(row){const existing=row.chat_id || row.owner_id;return existing?`<input type="hidden" name="scope" value="${e(existing)}"><div class="field"><span>Pemilik</span>${scopeLabel(existing)}</div>`:field('scope','Pemilik',state.scope || state.scopes.find(s=>!s.group)?.value || state.scopes[0]?.value,'select',{required:true,items:state.scopes.map(s=>[s.value,s.label+(s.group?' · Grup':'')])})+field('customScope','Atau pemilik baru','','text',{hint:'Opsional: nomor@c.us atau ID grup@g.us.'});}
function editor(kind,row){let fields='';const existing=Boolean(row.id || row.name);
  if(['todos','agenda','notes','vault'].includes(kind))fields+=ownerField(row);
  if(kind==='todos')fields+=field('task','Tugas',row.task,'text',{required:true,max:1000})+field('deadline','Deadline · WIB',localInput(row.deadline),'datetime-local')+`<div class="field-pair">${field('category','Jenis',row.category || 'work','select',{items:[['work','Pekerjaan'],['routine','Rutin']]})}${field('assignee','Penanggung jawab',row.assignee,'text',{max:100})}</div>`+field('tag','Tag',row.tag,'text',{max:100})+field('description','Deskripsi',row.description,'textarea',{max:10000});
  if(kind==='agenda')fields+=field('message','Judul',row.message,'text',{required:true,max:2000})+field('task_type','Jenis',row.task_type || 'reminder','select',{items:[['reminder','Pengingat'],['event','Acara']]})+field('remind_at','Kirim pengingat · WIB',localInput(row.remind_at),'datetime-local',{required:true})+field('event_at','Mulai acara · WIB',localInput(row.event_at),'datetime-local',{hint:'Wajib untuk jenis Acara.'})+field('recurrence','Pengulangan',row.recurrence || '','select',{items:[['','Tidak berulang'],['daily','Harian'],['weekly','Mingguan'],['every_6h','Setiap 6 jam'],['every_12h','Setiap 12 jam']]});
  if(kind==='agenda'&&row.status==='sent')fields+=`<label class="check-label"><input name="rearm" type="checkbox"> Jadwalkan ulang pengingat ini</label><small class="muted">Tanpa centang ini, pengingat yang sudah terkirim tidak dikirim ulang.</small>`;
  if(kind==='notes')fields+=existing?`<input name="key" type="hidden" value="${e(row.key)}"><div class="field"><span>Nama catatan</span><strong>${e(row.key)}</strong></div>`:field('key','Nama catatan',row.key,'text',{required:true,max:120});
  if(kind==='notes')fields+=field('content','Isi catatan',row.content,'textarea',{required:true,max:200000,hint:'Catatan ini tersedia pada scope pemilik yang dipilih.'});
  if(kind==='vault')fields+=existing?field('filename','Nama berkas',row.filename,'text',{required:true,max:180}):field('file','Berkas','','file',{required:true,hint:'Maksimal 6 MB. Berkas diunduh sebagai attachment.'});
  if(kind==='vault')fields+=field('category','Kategori',row.category || 'documents','select',{items:[['documents','Dokumen'],['receipts','Struk'],['id_cards','Identitas'],['media','Media']]})+field('summary','Ringkasan pengetahuan',row.summary,'textarea',{max:10000,hint:'Isi ringkasan agar John dapat menemukan konteks dokumen. Upload ini tidak menjalankan OCR otomatis.'});
  if(kind==='skills')fields+=existing?`<input type="hidden" name="name" value="${e(row.name)}"><div class="field"><span>Nama skill</span><strong>${e(row.name)}</strong></div>`:field('name','Nama skill','','text',{required:true,max:80,hint:'Huruf kecil, angka, underscore, dan tanda minus.'});
  if(kind==='skills')fields+=field('description','Deskripsi',row.description,'text',{required:true,max:1000})+field('content','SOP / instruksi',row.prompt_template,'textarea',{required:true,max:200000});
  if(kind==='contacts')fields+=existing?`<input type="hidden" name="name" value="${e(row.name)}"><div class="field"><span>Nama</span><strong>${e(row.name)}</strong></div>`:field('name','Nama','','text',{required:true,max:100});
  if(kind==='contacts')fields+=field('phone','Nomor WhatsApp',row.phone,'tel',{max:30})+field('relationship','Hubungan',row.relationship,'text',{max:100})+field('role','Peran',row.role,'text',{max:100})+field('notes','Catatan konteks',row.notes,'textarea',{max:2000});
  return `<aside class="editor" aria-label="Editor ${e(kind)}"><div class="editor-head"><h2>${existing?'Edit':'Tambah'} ${e({todos:'tugas',agenda:'agenda',notes:'catatan',vault:'dokumen',skills:'skill',contacts:'kontak'}[kind])}</h2>${button('Tutup','close','quiet')}</div><form id="editor-form" data-kind="${kind}"><div class="fields">${fields}</div><p class="form-error error" role="alert"></p><div class="button-row"><button type="submit" class="primary">Simpan perubahan</button>${button('Batal','close','quiet')}</div></form></aside>`;
}
function renderPrompt(){const d=state.data;$('#content').innerHTML=`<div class="callout">Sumber aktif: <strong>${e(d.source)}</strong>. Aktivasi berlaku mulai turn berikutnya; percakapan yang sedang berjalan tidak diubah.</div><div class="prompt-layout"><section><form id="prompt-form"><label class="field"><span>Draft system prompt</span><textarea aria-label="Draft system prompt" name="content" class="code-editor" maxlength="200000" required spellcheck="false">${e(d.draft || d.content)}</textarea></label><p class="form-error error" role="alert"></p><div class="button-row">${button('Simpan draft','prompt-draft','secondary')}${button('Lihat perubahan','prompt-diff','quiet')}<button class="primary push" type="submit">Aktifkan prompt</button></div><div id="prompt-diff"></div></form></section><aside class="history-panel"><div class="section-title"><h2>Riwayat prompt</h2></div><p class="row-sub">Versi sebelum setiap aktivasi disimpan untuk pemulihan.</p><div class="versions">${history(d.history,'prompt')}</div></aside></div>`;}
function history(rows,kind){return rows.length?rows.map(r=>`<div class="version-row"><span>Versi #${r.id}</span><small>${fmt(r.created_at)}</small><div>${button('Lihat','version','quiet',`data-id="${r.id}"`)}${button('Pulihkan','rollback','secondary',`data-id="${r.id}" data-kind="${kind}"`)}</div></div>`).join(''):'<p class="row-sub">Belum ada perubahan konfigurasi.</p>';}
function renderMcp(){const d=state.data;const connections=filtered(d.servers);const tools=filtered(d.builtIn);
  $('#content').innerHTML=`<div class="callout">John tools selalu tersedia melalui koneksi internal per turn. Koneksi eksternal yang diaktifkan dimuat pada turn Hermes berikutnya. Tes koneksi tidak mengeksekusi tools.</div><div class="work-grid ${state.edit?'has-editor':''}"><section>${connections.length?connections.map(s=>{const p=d.probes[s.name];return `<article class="connection"><div class="connection-head"><h2>${e(s.name)}</h2>${pill(s.enabled?'Diaktifkan':'Nonaktif',s.enabled?'green':'gray')}</div><p>${e(s.url)}</p><p>Secret: ${e(s.authEnv || 'Tanpa autentikasi')} · ${p?'Dites '+fmt(p.checkedAt):'Belum diuji'}</p>${d.runtime?.[s.name]?.status==='unavailable'?'<div class="error">Tidak dimuat pada turn terakhir. Periksa URL atau secret environment.</div>':''}${p?pill(p.status==='connected'?'Terhubung saat dites':'Tes gagal',p.status==='connected'?'green':'red'):pill('Belum diuji','amber')}<div class="button-row">${button('Tes koneksi','mcp-probe','secondary',`data-id="${e(s.name)}"`)}${button('Edit','mcp-edit','quiet',`data-id="${e(s.name)}"`)}${button(s.enabled?'Nonaktifkan':'Aktifkan','mcp-toggle','quiet',`data-id="${e(s.name)}"`)}${button('Hapus','mcp-delete','quiet',`data-id="${e(s.name)}"`)}</div>${p?.tools?`<details><summary>${p.tools.length} tools ditemukan</summary><div class="tool-list">${toolRows(p.tools)}</div></details>`:''}</article>`;}).join(''):empty('Tambahkan koneksi pertama','Hubungkan server MCP HTTPS publik. Secret disimpan sebagai referensi environment variable, bukan di browser.')}<section class="connection"><div class="connection-head"><h2>John · internal</h2>${pill('Wajib','green')}</div><p>Tools yang sama dengan WhatsApp, dengan identitas dan izin pemanggil yang ditentukan John.</p><details><summary>${tools.length} tools terdaftar</summary><div class="tool-list">${toolRows(tools)}</div></details></section><details><summary>Riwayat konfigurasi MCP</summary>${history(d.history,'mcp')}</details></section>${state.edit?mcpEditor(state.edit):''}</div>`;
}
function toolRows(tools){return tools.map(t=>`<div class="tool-row"><code>${e(t.name)}</code><small>${e(t.description)}</small></div>`).join('');}
function mcpEditor(row){return `<aside class="editor"><div class="editor-head"><h2>${row.name?'Edit':'Tambah'} koneksi</h2>${button('Tutup','close','quiet')}</div><form id="mcp-form"><div class="fields">${row.name?`<input name="name" type="hidden" value="${e(row.name)}"><strong>${e(row.name)}</strong>`:field('name','Nama koneksi','','text',{required:true,max:31,hint:'Huruf kecil, angka, underscore. Nama john dicadangkan.'})}${field('url','URL MCP HTTPS',row.url,'url',{required:true,max:2000,hint:'Endpoint HTTP publik. URL lokal dan kredensial pada URL ditolak.'})}${field('authEnv','Environment variable secret',row.authEnv,'text',{max:84,hint:'Opsional, contoh MCP_NOTION_TOKEN. Isi secret di environment server John.'})}${field('allowedTools','Tools yang diizinkan',(row.allowedTools || []).join('\n'),'textarea',{max:20000,hint:'Satu nama tool asli per baris. Kosong berarti semua tools server. Lihat nama tools dari hasil tes koneksi.'})}<label class="check-label"><input name="enabled" type="checkbox" ${row.enabled?'checked':''}> Aktifkan pada turn Hermes berikutnya</label></div><p class="form-error error" role="alert"></p><div class="button-row"><button class="primary" type="submit">Simpan koneksi</button></div></form></aside>`;}
function renderProposals(){const d=state.data;$('#content').innerHTML=tabs([['skills','Skills aktif'],['proposals','Proposal']])+`<div class="callout">Periksa isi SOP sebelum menyetujui. Proposal yang disetujui menjadi skill aktif John.</div>`+(d.pending.length?d.pending.map(p=>`<section class="connection"><h2>${e(p.name)}</h2><p>${e(p.description)}</p><details><summary>Baca SOP proposal</summary><pre>${e(p.content)}</pre></details><div class="button-row">${button('Setujui','proposal-approve','primary',`data-id="${e(p.name)}"`)}${button('Tolak','proposal-reject','secondary',`data-id="${e(p.name)}"`)}</div></section>`).join(''):empty('Tidak ada proposal menunggu','Skill hasil pembelajaran John akan muncul di sini sebelum disetujui.'))+`<p class="row-sub">${d.approved.length} disetujui · ${d.rejected.length} ditolak</p>`;}
function parse(value){try{return JSON.parse(value || '[]');}catch{return [];}}
function renderActivity(){const d=state.data;const rows=filtered(d.runs);$('#content').innerHTML=tabs([['runs','Percakapan'],['audit','Perubahan dashboard'],['legacy','Log sebelumnya']])+(state.tab==='audit'?table(['Waktu','Aksi','Target','Pemilik'],filtered(d.audit).map(r=>`<tr><td class="time">${fmt(r.timestamp)}</td><td>${e(r.action)}</td><td>${e(r.target)}</td><td>${scopeLabel(r.scope)}</td></tr>`)):state.tab==='legacy'?table(['Waktu','Permintaan','Tools','Hasil'],filtered(d.legacy).map(r=>`<tr><td class="time">${fmt(r.timestamp)}</td><td><span class="row-title">${e(r.prompt)}</span><span class="row-sub">${e(r.error_msg)}</span></td><td>${e(parse(r.tools_used).join(', ') || '—')}</td><td>${status(r.status)}</td></tr>`)):(d.active.length?`<div class="callout">${d.active.length} turn sedang berjalan. Daftar diperbarui otomatis saat tidak ada editor terbuka.</div>`:'')+(rows.length?table(['Waktu','Permintaan','Pemilik','Tools / engine','Durasi','Hasil'],rows.map(r=>`<tr><td class="time">${fmt(r.started_at)}</td><td><span class="row-title">${e(r.prompt)}</span>${r.error?`<span class="error">${e(r.error)}</span>`:''}</td><td>${scopeLabel(r.chat_id)}</td><td><span class="row-sub">${e(parse(r.tools).join(', ') || 'Tanpa tool')}<br>${e(r.engine)}</span>${parse(r.tool_details).length?`<details><summary>Detail tools</summary>${parse(r.tool_details).map(t=>`<div class="tool-row"><code>${e(t.name)}</code><small>${t.success?'Berhasil':'Gagal'}${t.code?' · '+e(t.code):''} · ${t.durationMs} ms</small></div>`).join('')}</details>`:''}</td><td class="time">${(r.duration_ms/1000).toFixed(1)}s</td><td>${status(r.status)}</td></tr>`)):empty('Belum ada percakapan tercatat','Turn baru akan mencatat waktu, engine, tools, dan hasil tanpa menampilkan reasoning internal.')));}
async function renderRuntime(){
  const d=state.data;
  const [backupRes,localRes]=await Promise.all([api('backup').catch(()=>null),api('local-machine').catch(()=>null)]);
  const backups=backupRes?.backups || [];
  const backupHtml=backupRes?`<section class="editor section-spaced"><div class="section-title"><h2>Backup &amp; Transfer</h2>${button('Buat snapshot','backup-create','primary')}</div><p class="row-sub">Paket snapshot terverifikasi (bot.db, vault, knowledge, state.db tanpa secrets) siap unduh sebagai .tar.gz.</p>${backups.length?backups.map(b=>`<div class="version-row"><span>${e(b.id)} ${pill(b.verified?'Terverifikasi':'Perlu cek',b.verified?'green':'amber')}</span><small>${e(b.created_at || '')} · ${e(b.files)} berkas · ${Math.max(1,Math.round((b.total_bytes || 0)/1024))} KB</small><div>${b.has_archive?`<a class="download-link" href="/dashboard/api/backup/${encodeURIComponent(b.id)}">Unduh .tar.gz</a>`:''}</div></div>`).join(''):'<p class="row-sub">Belum ada snapshot backup tersimpan.</p>'}</section>`:'';
  let localHtml='';
  if(localRes){
    const h=localRes.health||{};
    const pending=localRes.pending||[];
    const statusPill=!localRes.configured?pill('Belum dikonfigurasi','gray'):localRes.connected?pill('Terhubung','green'):pill('Offline','amber');
    const policyBtn=localRes.connected?button(h.read_only_auto?'Matikan Read-Only Auto':'Aktifkan Read-Only Auto (30m)','local-machine-policy','secondary',`data-next="${!h.read_only_auto}"`):'';
    const rootsHtml=(h.allowed_roots||[]).length?`<p class="row-sub">Whitelist: ${e(h.allowed_roots.join(', '))}</p>`:'';
    const pendingHtml=pending.length?pending.map(p=>`<div class="version-row"><span>${e(p.op)} · ${e(p.summary)}</span><small>${e(p.reason || 'Menunggu persetujuan owner')}</small><div>${button('Setujui','local-machine-approve','primary',`data-id="${e(p.approval_id)}"`)}${button('Tolak','local-machine-reject','quiet',`data-id="${e(p.approval_id)}"`)}</div></div>`).join(''):`<p class="row-sub">${localRes.connected?'Tidak ada aksi lokal yang menunggu persetujuan.':'Jalankan start_tunnel.ps1 di Windows untuk menghubungkan bridge.'}</p>`;
    localHtml=`<section class="editor section-spaced"><div class="section-title"><h2>Mesin Lokal (Windows Bridge)</h2>${statusPill}</div><p class="row-sub">Default ask-every-time via reverse SSH tunnel loopback. Write dan command selalu butuh persetujuan.</p>${rootsHtml}${policyBtn?`<div class="button-row">${policyBtn}</div>`:''}${pendingHtml}</section>`;
  }
  $('#content').innerHTML=`<div class="prompt-layout"><section class="editor"><h2>Engine percakapan</h2><p class="row-sub">Hermes menjalankan percakapan teks dan media dengan tools John.</p><div class="runtime-row"><span>Runtime</span><strong>Hermes agent</strong></div><div class="runtime-row"><span>Bridge Hermes</span>${pill(d.hermesConfigured?'Dikonfigurasi':'Belum diatur',d.hermesConfigured?'green':'amber')}</div><div class="runtime-row"><span>Node.js</span><strong>${e(d.node)}</strong></div><div class="runtime-row"><span>SQLite journal</span><strong>${e(d.journal).toUpperCase()}</strong></div><div class="runtime-row"><span>Uptime</span><strong>${Math.floor(d.uptime/3600)}j ${Math.floor(d.uptime%3600/60)}m</strong></div><div class="runtime-row"><span>Memori proses</span><strong>${Math.round(d.memory/1024/1024)} MB</strong></div><div class="runtime-row"><span>Self-update / deploy</span>${pill(d.selfUpdate?'Diaktifkan':'Dinonaktifkan',d.selfUpdate?'amber':'gray')}</div></section><aside><div class="callout">Dashboard memakai database dan scheduler John yang sama. Menyimpan agenda tidak mengirim pesan langsung.</div><div class="callout warning">Status konfigurasi belum berarti koneksi sehat. Pengujian provider nyata, akun WhatsApp, dan container tetap dilakukan terpisah dari dashboard ini.</div></aside></div>${backupHtml}${localHtml}`;
}
async function confirmAction(title,description){const dialog=$('#confirm-dialog');$('#confirm-title').textContent=title;$('#confirm-description').textContent=description;dialog.returnValue='cancel';dialog.showModal();return new Promise(resolve=>dialog.addEventListener('close',()=>resolve(dialog.returnValue==='confirm'),{once:true}));}
async function save(resource,method,body){await api(resource,{method,body});state.edit=null;state.dirty=false;state.scopes=await api('scopes');renderScopes();await load();toast('Perubahan tersimpan.');}
function currentRow(id){return (Array.isArray(state.data)?state.data:[]).find(r=>String(r.id)===String(id) || r.name===id);}
function focusEditor(){requestAnimationFrame(()=>{const editor=$('.editor');editor?.scrollIntoView({block:'nearest',behavior:'smooth'});editor?.querySelector('input:not([type=hidden]),select,textarea')?.focus();});}
async function handleAction(target){const action=target.dataset.action,id=target.dataset.id;
  if(action==='tab'&&memoryView()&&target.dataset.tab===state.tab)return;
  if(action==='native-cron') {
    const operation=target.dataset.operation;
    if(operation==='run'&&!await confirmAction('Jalankan pekerjaan sekarang?','Pekerjaan ini dapat menjalankan tools dan mengirim hasil ke penerima yang sudah dikonfigurasi.'))return;
    target.disabled=true;
    try {await api('native',{method:'PUT',body:{operation,job_id:id}});await load();toast('Aksi diterima Hermes.');}
    finally {target.disabled=false;}
    return;
  }
  if(['close','new','tab','edit','mcp-edit'].includes(action)&&state.dirty){if(!(await confirmAction('Tinggalkan perubahan?','Ada perubahan yang belum disimpan. Pilih Batal untuk melanjutkan mengedit.')))return;state.dirty=false;}
  if(action==='tab'){state.tab=target.dataset.tab;state.edit=null;return ['knowledge','skills'].includes(state.page)?load():render();}
  if(action==='new'){state.edit={};render();return focusEditor();}
  if(action==='edit'){state.edit={...currentRow(id)};render();return focusEditor();}
  if(action==='close'){state.edit=null;return render();}
  if(action==='delete'){const row=currentRow(id);if(await confirmAction(endpoint()==='vault'?'Arsipkan dokumen?':'Hapus item ini?',`Item “${row.task || row.message || row.key || row.filename || row.name}” akan dihapus dari daftar aktif.`))await save(endpoint()+'/'+encodeURIComponent(id),'DELETE',{scope:row.chat_id || row.owner_id,name:row.name});return;}
  if(action==='vault-restore'){const row=currentRow(id);await save('vault/'+id,'PUT',{scope:row.owner_id,action:'restore'});return;}
  if(action==='complete' || action==='reopen'){const row=currentRow(id);const tr=target.closest('tr');tr?.classList.add('is-toggling');try{await api('todos/'+id,{method:'PUT',body:{scope:row.chat_id,action}});await load({quiet:true});toast(action==='complete'?'Tugas selesai.':'Tugas dibuka kembali.');}finally{tr?.classList.remove('is-toggling');}return;}
  if(action==='prompt-draft'){await api('prompt',{method:'PUT',body:{action:'draft',content:$('#prompt-form textarea').value}});state.dirty=false;toast('Draft tersimpan. Prompt aktif belum berubah.');return;}
  if(action==='prompt-diff'){const old=state.data.content.split('\n'),next=$('#prompt-form textarea').value.split('\n');let start=0;while(start<old.length&&start<next.length&&old[start]===next[start])start++;let end=0;while(end<old.length-start&&end<next.length-start&&old.at(-1-end)===next.at(-1-end))end++;const diff=[...old.slice(start,old.length-end).map(l=>'- '+l),...next.slice(start,next.length-end).map(l=>'+ '+l)].join('\n');$('#prompt-diff').innerHTML=`<h3 class="section-spaced">Perbandingan dengan prompt aktif</h3><pre>${e(diff || 'Tidak ada perubahan.')}</pre>`;return;}
  if(action==='version'){const version=await api('version/'+id);$('#notice').innerHTML=`<details open class="callout"><summary>Isi versi #${id}</summary><pre>${e(version.content)}</pre></details>`;return;}
  if(action==='rollback'){if(await confirmAction('Pulihkan konfigurasi?', 'Versi aktif akan diarsipkan sebelum versi pilihan dipulihkan.'))return save(target.dataset.kind,'PUT',{action:'rollback',version:Number(id),expected:state.data.revision});return;}
  if(action==='skill-history'){const result=await api('skills/'+encodeURIComponent(id));$('#notice').innerHTML=`<div class="callout"><strong>Riwayat ${e(id)}</strong><p>Versi aktif: ${e(result.versions.active_version || 'Belum dicatat')}</p>${(result.versions.archived_versions || []).map(v=>`<div class="version-row"><span>${e(v)}</span>${button('Baca SOP','skill-version','quiet',`data-name="${e(id)}" data-version="${Number(v.slice(1))}"`)}${button('Pulihkan','skill-rollback','secondary',`data-name="${e(id)}" data-version="${Number(v.slice(1))}"`)}</div>`).join(' ')}</div>`;return;}
  if(action==='skill-version'){const version=await api('skill-version/'+encodeURIComponent(target.dataset.name)+'?version='+target.dataset.version);$('#notice').innerHTML=`<details open class="callout"><summary>SOP ${e(target.dataset.name)} · versi ${e(target.dataset.version)}</summary><pre>${e(version.content)}</pre></details>`;return;}
  if(action==='skill-rollback'){if(await confirmAction('Pulihkan versi skill?','Versi aktif akan diarsipkan sebelum pemulihan.'))return save('skills/'+encodeURIComponent(target.dataset.name),'PUT',{action:'rollback',version:Number(target.dataset.version)});return;}
  if(action==='proposal-approve' || action==='proposal-reject'){if(await confirmAction(action==='proposal-approve'?'Aktifkan skill ini?':'Tolak proposal?', 'Perubahan akan dicatat pada riwayat pengelolaan.'))return save('proposals/'+encodeURIComponent(id),'PUT',{action:action==='proposal-approve'?'approve':'reject',reason:'Ditolak oleh owner melalui dashboard'});return;}
  if(action==='mcp-edit'){state.edit={...state.data.servers.find(s=>s.name===id)};render();return focusEditor();}
  if(action==='mcp-probe'){target.disabled=true;try{const result=await api('mcp',{method:'PUT',body:{action:'probe',name:id}});await load();toast(result.status==='connected'?'Koneksi terhubung saat dites.':'Tes koneksi gagal.');}finally{target.disabled=false;}return;}
  if(action==='backup-create'){target.disabled=true;target.textContent='Membuat snapshot…';try{const res=await api('backup',{method:'POST',body:{}});toast(`Snapshot ${res.id} dibuat (${res.files} berkas).`);await load();}finally{target.disabled=false;target.textContent='Buat snapshot';}return;}
  if(action==='local-machine-policy'){const next=target.dataset.next==='true';target.disabled=true;try{await api('local-machine',{method:'POST',body:{action:'policy',read_only_auto:next,ttl_minutes:30}});toast(next?'Read-Only Auto aktif 30 menit.':'Kembali ke ask-every-time.');await load();}finally{target.disabled=false;}return;}
  if(action==='local-machine-approve' || action==='local-machine-reject'){const approve=action==='local-machine-approve';if(approve && !(await confirmAction('Setujui aksi di PC lokal?','Perintah atau akses berkas akan dijalankan langsung di mesin Windows lokal.')))return;target.disabled=true;try{const res=await api('local-machine',{method:'POST',body:{action:approve?'approve':'reject',approval_id:id}});toast(approve?`Aksi ${res.status}.`:'Aksi ditolak.');await load();}finally{target.disabled=false;}return;}
  if(action==='mcp-toggle' || action==='mcp-delete'){if(action==='mcp-delete' && !(await confirmAction('Hapus koneksi MCP?','Turn yang sedang berjalan tidak diubah.')))return;const servers=action==='mcp-delete'?state.data.servers.filter(s=>s.name!==id):state.data.servers.map(s=>s.name===id?{...s,enabled:!s.enabled}:s);return save('mcp','PUT',{servers,expected:state.data.revision});}
}
document.addEventListener('input',event=>{if(event.target.closest('#editor-form,#prompt-form,#mcp-form'))state.dirty=true;});
document.addEventListener('click',async event=>{const anchor=event.target.closest('a[href^="#"]');if(anchor&&state.dirty){event.preventDefault();if(await confirmAction('Tinggalkan perubahan?','Ada perubahan yang belum disimpan.')){state.dirty=false;const href=anchor.getAttribute('href');if(location.hash===href)navigate();else{unmountMemory();location.hash=href;}}return;}const target=event.target.closest('[data-action]');if(target)handleAction(target).catch(error=>notice(error.message,true));});
document.addEventListener('submit',async event=>{const form=event.target;if(form.id==='login-form' || form.closest('dialog'))return;event.preventDefault();if(state.busy)return;state.busy=true;const submit=form.querySelector('[type=submit]');if(submit)submit.disabled=true;const errorBox=form.querySelector('.form-error');if(errorBox)errorBox.textContent='';
  try{const values=Object.fromEntries(new FormData(form));
    if(form.id==='editor-form'){const kind=form.dataset.kind,row=state.edit;const existing=Boolean(row.id || row.name);if(values.customScope)values.scope=values.customScope;delete values.customScope;if(kind==='skills'&&existing)values.expected=row.revision;if(kind==='todos')values.deadline=iso(values.deadline);if(kind==='agenda'){values.remind_at=iso(values.remind_at);values.event_at=iso(values.event_at);}
      if(kind==='vault'&&!existing){const file=form.querySelector('[name=file]').files[0];if(!file || file.size>6*1024*1024)throw new Error('Pilih berkas berukuran maksimal 6 MB.');values.filename=file.name;values.base64=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file);});delete values.file;}
      const id=kind==='skills'?row.name:row.id;await save(kind+(existing?'/'+encodeURIComponent(id):''),existing?'PUT':'POST',values);
    }else if(form.id==='prompt-form'){if(await confirmAction('Aktifkan prompt baru?','Turn berikutnya akan menggunakan prompt ini. Versi sebelumnya disimpan.'))await save('prompt','PUT',{content:values.content,expected:state.data.revision});}
    else if(form.id==='mcp-form'){values.enabled=form.querySelector('[name=enabled]').checked;values.allowedTools=values.allowedTools.trim()?values.allowedTools.split(/[,\n]/).map(s=>s.trim()).filter(Boolean):null;const servers=state.data.servers.filter(s=>s.name!==state.edit.name);servers.push(values);await save('mcp','PUT',{servers,expected:state.data.revision});}
  }catch(error){if(errorBox)errorBox.textContent=error.message;else notice(error.message,true);}finally{state.busy=false;if(submit)submit.disabled=false;}});
$('#login-form').addEventListener('submit',async event=>{event.preventDefault();const button=$('#login-form button');button.disabled=true;$('#login-error').textContent='';try{const result=await api('login',{method:'POST',body:{password:$('#password').value}});state.csrf=result.csrf;$('#password').value='';await boot();}catch(error){$('#login-error').textContent=error.message;}finally{button.disabled=false;}});
$('#logout').addEventListener('click',async()=>{if(memoryExplorer?.isDirty()&&!(await confirmAction('Keluar dari dashboard?','Perubahan catatan yang belum disimpan akan ditinggalkan.')))return;try{const result=await api('logout',{method:'POST',body:{}});if(result.redirect){location.assign(result.redirect);return;}showLogin();}catch(error){notice(error.message,true);}});
$('#refresh').addEventListener('click',async()=>{if(state.dirty&&!(await confirmAction('Muat ulang data?','Perubahan yang belum disimpan akan ditinggalkan.')))return;state.dirty=false;state.edit=null;if(memoryView()&&memoryExplorer)return memoryExplorer.refresh({discard:true});load();});$('#scope').addEventListener('change',async()=>{if(state.dirty&&!(await confirmAction('Ganti pemilik?','Perubahan yang belum disimpan akan ditinggalkan.'))){$('#scope').value=state.scope;return;}state.dirty=false;state.scope=$('#scope').value;state.edit=null;load();});
$('#search').addEventListener('input',()=>{if(memoryView()){memoryExplorer?.setSearch($('#search').value);return;}state.query=$('#search').value;if(!state.edit)render();});window.addEventListener('hashchange',async()=>{if(memoryExplorer?.isDirty()&&!(await confirmAction('Tinggalkan perubahan?','Perubahan catatan belum disimpan.'))){history.replaceState(null,'','#knowledge');return;}navigate();});
window.addEventListener('beforeunload',event=>{if(state.dirty){event.preventDefault();event.returnValue='';}});
setInterval(()=>{if(!document.hidden && state.csrf && !state.edit && ['overview','activity','logbooks'].includes(state.page) && !state.busy && (state.page!=='logbooks'||!$('#content').contains(document.activeElement)))load({quiet:true});},20000);
await boot();

document.addEventListener('visibilitychange',()=>{document.documentElement.classList.toggle('motion-suspended',document.hidden);});

// A few pixels of depth for the distant scenery, with no continuous JS loop.
let frontierFrame=0,frontierX=0,frontierY=0;
const frontierMotion=matchMedia('(prefers-reduced-motion: reduce)');
document.addEventListener('pointermove',event=>{
  if(frontierMotion.matches||event.pointerType!=='mouse'||document.hidden)return;
  frontierX=(event.clientX/innerWidth-.5)*-12;
  frontierY=(event.clientY/innerHeight-.5)*-6;
  if(!frontierFrame)frontierFrame=requestAnimationFrame(()=>{
    frontierFrame=0;
    document.body.style.setProperty('--frontier-x',frontierX+'px');
    document.body.style.setProperty('--frontier-y',frontierY+'px');
  });
},{passive:true});
document.addEventListener('visibilitychange',()=>{
  document.body.classList.toggle('frontier-paused',document.hidden);
  if(document.hidden){cancelAnimationFrame(frontierFrame);frontierFrame=0;}
});

// Simple mode toggle
$('#simple-toggle')?.addEventListener('click',()=>{
  state.simple=!state.simple;
  localStorage.setItem('john.dashboard.simpleMode',state.simple?'1':'0');
  applySimpleMode();
  toast(state.simple?'Simple mode aktif.':'Mode penuh aktif.');
});

// Split View (desktop >= 1100px, read-only companion pane)
function closeSplit(){
  state.splitPage='';
  $('#workspace-panes')?.classList.remove('has-split');
  const pane=$('#split-pane');
  if(pane){pane.hidden=true;pane.innerHTML='';}
  $('#split-toggle')?.setAttribute('aria-pressed','false');
}

function renderSplitSummary(page,data){
  if(page==='todos')return (data||[]).slice(0,25).map(r=>`<div class="split-row"><strong>${e(r.task)}</strong><small>${r.done?'Selesai':'Aktif'} · ${fmt(r.deadline)}</small></div>`).join('')||'<p class="muted">Belum ada tugas.</p>';
  if(page==='agenda')return (data||[]).slice(0,25).map(r=>`<div class="split-row"><strong>${e(r.message)}</strong><small>${fmt(r.event_at||r.remind_at)}</small></div>`).join('')||'<p class="muted">Belum ada agenda.</p>';
  if(page==='knowledge'){
    const nodes=data?.nodes||[];
    return (nodes.slice(0,30).map(n=>`<button type="button" class="split-note-btn" data-split-note="${e(n.path)}"><strong>${e(n.title||n.path)}</strong><small>${e(n.folder||'')}</small></button>`).join(''))||'<p class="muted">Belum ada catatan.</p>';
  }
  if(page==='logbooks')return (data?.books||[]).slice(0,20).map(b=>`<div class="split-row"><strong>${e(b.name)}</strong><small>${e(b.entries)} entri · ${e(b.complete)} lengkap</small></div>`).join('')||'<p class="muted">Belum ada logbook.</p>';
  if(page==='activity')return (data?.runs||[]).slice(0,20).map(r=>`<div class="split-row"><strong>${e(r.prompt||'Turn')}</strong><small>${e(r.engine)} · ${fmt(r.started_at,true)}</small></div>`).join('')||'<p class="muted">Belum ada aktivitas.</p>';
  if(page==='overview')return `<div class="split-row"><strong>${e(data?.pending??0)} tugas aktif</strong><small>${e(data?.reminders??0)} pengingat menunggu</small></div><div class="split-row"><strong>${e(data?.knowledge??0)} catatan</strong><small>${e(data?.vault??0)} dokumen vault</small></div>`;
  if(Array.isArray(data))return data.slice(0,25).map(item=>`<div class="split-row"><strong>${e(item.name||item.key||item.filename||item.title||item.id)}</strong></div>`).join('')||'<p class="muted">Kosong.</p>';
  return '<p class="muted">Gunakan Buka penuh untuk melihat detail lengkap.</p>';
}

async function openSplit(page){
  if(window.innerWidth<1100){toast('Split view tersedia di layar lebar (>= 1100px).');return;}
  if(!(page in pages))return;
  const seq=++state.splitLoad;
  state.splitPage=page;
  const pane=$('#split-pane');
  $('#workspace-panes')?.classList.add('has-split');
  pane.hidden=false;
  $('#split-toggle')?.setAttribute('aria-pressed','true');
  pane.innerHTML=`<div class="split-head"><strong>${e(pages[page][0])}</strong><div class="split-actions"><button type="button" class="quiet" data-split-action="promote">Buka penuh</button><button type="button" class="quiet" data-split-action="close">Tutup</button></div></div><div class="split-body">${renderSkeleton('split')}</div>`;
  try{
    const data=page==='knowledge'?await api('memory/graph?include_superseded=0'):await api(page+'?scope='+encodeURIComponent(state.scope));
    if(seq!==state.splitLoad||state.splitPage!==page)return;
    pane.querySelector('.split-body').innerHTML=renderSplitSummary(page,data);
  }catch(err){
    if(seq!==state.splitLoad)return;
    pane.querySelector('.split-body').innerHTML=`<p class="error">${e(err.message)}</p>`;
  }
}

$('#navigation')?.addEventListener('contextmenu',event=>{
  const anchor=event.target.closest('a.nav-link[href^="#"]');
  if(!anchor||window.innerWidth<1100)return;
  event.preventDefault();
  openSplit(anchor.getAttribute('href').slice(1));
});

$('#split-toggle')?.addEventListener('click',()=>{
  if(state.splitPage)closeSplit();
  else openSplit(state.page==='knowledge'?'todos':'knowledge');
});

$('#split-pane')?.addEventListener('click',async event=>{
  const act=event.target.closest('[data-split-action]');
  if(act){
    if(act.dataset.splitAction==='close')closeSplit();
    if(act.dataset.splitAction==='promote'){const target=state.splitPage;closeSplit();if(target)location.hash='#'+target;}
    return;
  }
  const noteBtn=event.target.closest('[data-split-note]');
  if(noteBtn){
    const notePath=noteBtn.dataset.splitNote;
    const body=$('#split-pane .split-body');
    if(!body)return;
    body.innerHTML='<div class="loading">Membuka catatan…</div>';
    try{
      const note=await api('memory/note?path='+encodeURIComponent(notePath));
      body.innerHTML=`<button type="button" class="secondary" data-split-back="1">← Kembali</button><h3 class="section-spaced">${e(note.title||notePath)}</h3><pre>${e(note.content||'')}</pre>`;
    }catch(err){body.innerHTML=`<p class="error">${e(err.message)}</p>`;}
    return;
  }
  if(event.target.closest('[data-split-back]'))openSplit('knowledge');
});

// Command Palette (Ctrl+K / Cmd+K)
let cmdItems=[],cmdActive=0,cmdTimer=0;
function buildStaticCommands(query){
  const q=query.trim().toLowerCase();
  const visiblePages=Object.keys(pages).filter(k=>!state.simple||!CONFIG_PAGES.has(k));
  const pageItems=visiblePages.map(k=>({kind:'page',id:k,label:`Buka ${pages[k][0]}`,hint:pages[k][1]}));
  const quickItems=[
    {kind:'action',id:'new-todo',label:'+ Tugas baru',hint:'Tambah to-do baru'},
    {kind:'action',id:'new-agenda',label:'+ Agenda baru',hint:'Tambah jadwal atau pengingat'},
    {kind:'action',id:'refresh',label:'Perbarui data',hint:'Muat ulang halaman aktif'},
    {kind:'action',id:'toggle-simple',label:state.simple?'Matikan Simple Mode':'Aktifkan Simple Mode',hint:'Tampilkan/sembunyikan menu konfigurasi'},
    {kind:'action',id:'toggle-split',label:state.splitPage?'Tutup Split View':'Buka Split View',hint:'Panel pendamping di desktop'},
    {kind:'action',id:'backup-now',label:'Buat Backup Snapshot',hint:'Snapshot terverifikasi + .tar.gz'}
  ];
  return [...quickItems,...pageItems].filter(item=>!q||item.label.toLowerCase().includes(q)||item.hint.toLowerCase().includes(q));
}

function renderCommandList(items){
  cmdItems=items;
  cmdActive=Math.min(cmdActive,Math.max(0,items.length-1));
  const box=$('#cmd-results');
  if(!box)return;
  box.innerHTML=items.length?items.map((item,idx)=>`<button type="button" class="cmd-item ${idx===cmdActive?'active':''}" role="option" aria-selected="${idx===cmdActive}" data-cmd-idx="${idx}"><span>${e(item.label)}</span><small>${e(item.hint||'')}</small></button>`).join(''):'<p class="muted cmd-empty">Tidak ada perintah atau catatan yang cocok.</p>';
}

async function runCommandItem(item){
  if(!item)return;
  $('#cmd-palette')?.close();
  if(item.kind==='page'){location.hash='#'+item.id;return;}
  if(item.kind==='note'){location.hash='#knowledge';return;}
  if(item.id==='refresh'){load();return;}
  if(item.id==='toggle-simple'){$('#simple-toggle')?.click();return;}
  if(item.id==='toggle-split'){$('#split-toggle')?.click();return;}
  if(item.id==='new-todo'){location.hash='#todos';setTimeout(()=>{state.edit={};render();focusEditor();},120);return;}
  if(item.id==='new-agenda'){location.hash='#agenda';setTimeout(()=>{state.edit={};render();focusEditor();},120);return;}
  if(item.id==='backup-now'){const res=await api('backup',{method:'POST',body:{}}).catch(err=>{toast(err.message);return null;});if(res)toast(`Snapshot ${res.id} dibuat.`);}
}

function openCommandPalette(){
  const dialog=$('#cmd-palette');
  if(!dialog||!state.csrf)return;
  const input=$('#cmd-input');
  input.value='';
  cmdActive=0;
  renderCommandList(buildStaticCommands(''));
  dialog.showModal();
  input.focus();
}

$('#cmd-open')?.addEventListener('click',openCommandPalette);
document.addEventListener('keydown',event=>{
  if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){
    if(!state.csrf)return;
    event.preventDefault();
    const dialog=$('#cmd-palette');
    if(dialog?.open)dialog.close();else openCommandPalette();
  }
});

$('#cmd-input')?.addEventListener('input',event=>{
  const q=event.target.value;
  cmdActive=0;
  const base=buildStaticCommands(q);
  renderCommandList(base);
  clearTimeout(cmdTimer);
  if(q.trim().length<2)return;
  cmdTimer=setTimeout(async()=>{
    const res=await api('memory/search?q='+encodeURIComponent(q.trim())+'&limit=6').catch(()=>null);
    if($('#cmd-input')?.value!==q)return;
    const notes=(res?.matches||[]).map(m=>({kind:'note',id:m.path,label:`Catatan: ${m.title||m.path}`,hint:m.snippet||m.path}));
    renderCommandList([...base,...notes]);
  },180);
});

$('#cmd-input')?.addEventListener('keydown',event=>{
  if(event.key==='ArrowDown'){event.preventDefault();if(cmdItems.length){cmdActive=(cmdActive+1)%cmdItems.length;renderCommandList(cmdItems);}}
  else if(event.key==='ArrowUp'){event.preventDefault();if(cmdItems.length){cmdActive=(cmdActive-1+cmdItems.length)%cmdItems.length;renderCommandList(cmdItems);}}
  else if(event.key==='Enter'){event.preventDefault();runCommandItem(cmdItems[cmdActive]);}
});

$('#cmd-results')?.addEventListener('click',event=>{
  const btn=event.target.closest('[data-cmd-idx]');
  if(btn)runCommandItem(cmdItems[Number(btn.dataset.cmdIdx)]);
});

$('#cmd-palette')?.addEventListener('click',event=>{
  if(event.target===$('#cmd-palette'))$('#cmd-palette').close();
});

$('#navigation')?.addEventListener('click',event=>{
  const splitBtn=event.target.closest('[data-split-open]');
  if(splitBtn){event.preventDefault();openSplit(splitBtn.dataset.splitOpen);}
});

$('#content')?.addEventListener('click',async event=>{
  const row=event.target.closest('tbody tr[data-row-edit]');
  if(!row||event.target.closest('button,a,input,select,textarea,details,summary'))return;
  if(state.dirty && !(await confirmAction('Tinggalkan perubahan?','Ada perubahan yang belum disimpan.')))return;
  state.dirty=false;
  const item=currentRow(row.dataset.rowEdit);
  if(item){state.edit={...item};render();focusEditor();}
});

$('#toast')?.addEventListener('click',()=>{$('#toast').hidden=true;});

document.addEventListener('keydown',event=>{
  if(!state.csrf||document.querySelector('dialog[open]'))return;
  const tag=event.target?.tagName;
  const editing=tag==='INPUT'||tag==='TEXTAREA'||tag==='SELECT'||event.target?.isContentEditable;
  if(event.key==='/'&&!event.ctrlKey&&!event.metaKey&&!event.altKey&&!editing){
    const search=$('#search');
    if(search && !search.closest('[hidden]')){event.preventDefault();search.focus();search.select();}
  }else if(event.key==='Escape'&&!editing){
    if(state.edit&&!state.dirty){state.edit=null;render();}
    else if(state.splitPage){closeSplit();}
  }
});

// PWA static shell service worker
if('serviceWorker' in navigator){
  navigator.serviceWorker.register('/dashboard/sw.js',{scope:'/dashboard/'}).catch(()=>{});
}
