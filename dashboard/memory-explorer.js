import { createMemoryGraph, renderSafeMarkdown } from './memory-graph.js';

const FOLDERS = ['people', 'facts', 'preferences', 'group_notes', 'vault', 'world', 'learned', 'episodes', 'chats', 'personal_chats', 'tools'];
const EDITABLE_FOLDERS = ['facts', 'people', 'world', 'learned', 'preferences', 'episodes'];
const element = (tag, className = '', text = '') => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
};
const control = (text, onClick, className = 'secondary') => {
  const button = element('button', className, text);
  button.type = 'button';
  button.addEventListener('click', onClick);
  return button;
};
const blank = (title, description) => {
  const node = element('div', 'empty memory-empty');
  node.append(element('h2', '', title), element('p', '', description));
  return node;
};

export function createMemoryExplorer(container, { api, confirm, toast, onDirty = () => {} }) {
  let destroyed = false, graphData = null, selected = '', note = null;
  let folder = '', query = '', matches = null, includeInactive = false;
  let editing = false, draft = '', dirty = false, saving = false, confirming = false;
  let navOpen = (globalThis.innerWidth ?? 1440) >= 1440, layoutMode = 'split', fittedOnce = false;
  let graphRequest = 0, searchRequest = 0, noteRequest = 0, searchTimer, activeDialog;
  let renderedGraph, renderedFolder, renderedInactive;
  const shell = element('section', 'memory-shell');
  shell.setAttribute('aria-label', 'Graf Memori');
  const status = element('p', 'memory-status muted');
  status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
  const unavailable = element('div', 'memory-unavailable'); unavailable.hidden = true;
  const paneSwitch = element('div', 'memory-pane-switch');
  paneSwitch.setAttribute('role', 'group'); paneSwitch.setAttribute('aria-label', 'Pilih panel memori');
  const grid = element('div', 'memory-grid'); grid.dataset.pane = 'graph';
  const applyLayout = () => {
    grid.dataset.layout = layoutMode;
    grid.dataset.nav = navOpen ? 'open' : 'closed';
  };
  applyLayout();
  const nav = element('section', 'memory-nav memory-pane');
  nav.setAttribute('aria-label', 'Daftar memori');
  const graphPane = element('section', 'memory-graph-pane memory-pane');
  graphPane.setAttribute('aria-label', 'Hubungan catatan');
  const reader = element('section', 'memory-reader memory-pane');
  reader.setAttribute('aria-label', 'Isi catatan');
  const choosePane = value => {
    grid.dataset.pane = value;
    for (const button of paneSwitch.children) button.setAttribute('aria-pressed', String(button.dataset.pane === value));
  };
  for (const [value, label] of [['list', 'Daftar'], ['graph', 'Graf'], ['note', 'Catatan']]) {
    const button = control(label, () => choosePane(value)); button.dataset.pane = value;
    paneSwitch.append(button);
  }
  choosePane('graph');

  const navHead = element('div', 'memory-nav-head');
  navHead.append(element('h2', '', 'Catatan memori'), control('+ Catatan', openCreateDialog, 'primary memory-new-btn'));
  nav.append(navHead);
  const searchLabel = element('label', 'memory-search-label', 'Telusuri memori');
  const searchInput = element('input', 'memory-search-input');
  searchInput.type = 'search'; searchInput.placeholder = 'Cari judul atau isi catatan…';
  searchInput.autocomplete = 'off'; searchInput.maxLength = 500;
  searchLabel.append(searchInput); nav.append(searchLabel);
  const filters = element('div', 'memory-folders');
  filters.setAttribute('role', 'group'); filters.setAttribute('aria-label', 'Filter folder memori');
  for (const value of ['', ...FOLDERS]) {
    const button = control(value || 'Semua', () => {
      folder = value;
      updateView();
      if (query) scheduleSearch(0);
    }, 'memory-folder');
    button.dataset.folder = value; filters.append(button);
  }
  nav.append(filters);
  const inactiveLabel = element('label', 'check-label memory-inactive');
  const inactive = element('input'); inactive.type = 'checkbox';
  inactiveLabel.append(inactive, document.createTextNode('Tampilkan yang tidak aktif'));
  inactive.addEventListener('change', () => {
    includeInactive = inactive.checked;
    ++searchRequest; clearTimeout(searchTimer); matches = null;
    updateView(); refreshGraph();
  });
  nav.append(inactiveLabel);
  const health = element('p', 'memory-health muted');
  const list = element('div', 'memory-note-list'); list.setAttribute('aria-label', 'Pilih catatan memori');
  nav.append(health, list);

  const toolbar = element('div', 'memory-toolbar');
  const navToggle = control('Daftar', () => { navOpen = !navOpen; applyLayout(); updateLayoutButtons(); });
  navToggle.className = 'secondary memory-nav-toggle';
  const modeGroup = element('div', 'memory-mode-group');
  modeGroup.setAttribute('role', 'group'); modeGroup.setAttribute('aria-label', 'Tata letak graf memori');
  const modeButtons = [];
  for (const [mode, label] of [['split', 'Split'], ['graph', 'Fokus Graf'], ['reader', 'Fokus Baca']]) {
    const btn = control(label, () => {
      layoutMode = mode; applyLayout(); updateLayoutButtons();
    }, 'secondary');
    btn.dataset.mode = mode;
    modeGroup.append(btn); modeButtons.push(btn);
  }
  const updateLayoutButtons = () => {
    navToggle.setAttribute('aria-pressed', String(navOpen));
    for (const btn of modeButtons) btn.setAttribute('aria-pressed', String(btn.dataset.mode === layoutMode));
  };
  updateLayoutButtons();
  const quickCreate = control('+ Catatan', openCreateDialog, 'secondary memory-quick-new');
  const groupingLabel = element('label', 'check-label');
  const grouping = element('input'); grouping.type = 'checkbox';
  groupingLabel.append(grouping, document.createTextNode('Group folder'));
  const zoomControls = element('div', 'memory-zoom');
  for (const [label, title, fn] of [
    ['+', 'Perbesar graf', () => graph.zoomBy(1.2)],
    ['−', 'Perkecil graf', () => graph.zoomBy(1 / 1.2)],
    ['Fit', 'Sesuaikan tampilan graf', () => graph.fit()],
    ['Reset', 'Atur ulang posisi graf', () => graph.reset()],
  ]) {
    const button = control(label, fn); button.setAttribute('aria-label', title); zoomControls.append(button);
  }
  const syncButton = control('Sinkronkan', syncSources);
  syncButton.title = 'Sinkronkan kontak, catatan owner/grup, dan vault ke Graf Memori';
  const reindexButton = control('Reindex', reindex);
  reindexButton.title = 'Bangun ulang indeks pencarian dari catatan Markdown';
  toolbar.append(navToggle, modeGroup, quickCreate, groupingLabel, zoomControls, syncButton, reindexButton);
  const canvasWrap = element('div', 'memory-canvas-wrap');
  const canvas = element('canvas', 'memory-canvas'); canvas.tabIndex = 0;
  canvas.setAttribute('aria-label', 'Graf hubungan memori. Daftar catatan menyediakan pilihan yang sama.');
  const tooltip = element('p', 'memory-tooltip'); tooltip.hidden = true;
  const graphEmpty = element('p', 'memory-graph-empty', 'Belum ada catatan dalam tampilan ini.'); graphEmpty.hidden = true;
  canvasWrap.append(canvas, graphEmpty, tooltip);
  const legend = element('div', 'memory-legend');
  for (const [kind, label] of [['active', 'Aktif'], ['inactive', 'Tidak aktif'], ['selected', 'Dipilih']]) {
    const item = element('span', 'memory-key'); item.append(element('i', `memory-key-dot ${kind}`), document.createTextNode(label));
    legend.append(item);
  }
  graphPane.append(toolbar, canvasWrap, legend,
    element('p', 'memory-help muted', 'Pilih titik untuk membaca. Geser ruang kosong untuk menjelajah; gulir untuk zoom.'));
  grid.append(nav, graphPane, reader); shell.append(status, unavailable, paneSwitch, grid); container.replaceChildren(shell);
  const graph = createMemoryGraph(canvas, {
    onSelect: async path => {
      if (layoutMode === 'graph') { layoutMode = 'split'; applyLayout(); updateLayoutButtons(); }
      await openNote(path);
      if (!destroyed) graph.setSelected(selected);
    },
    onHover: node => {
      tooltip.hidden = !node;
      tooltip.textContent = node ? `${node.title || node.id} · ${node.folder} · ${node.status}` : '';
    },
  });
  grouping.addEventListener('change', () => graph.setGroupByFolder(grouping.checked));
  searchInput.addEventListener('input', () => setSearch(searchInput.value));
  renderReader(); refreshGraph();

  function markDirty(value) { dirty = value; onDirty(value); }
  function report(message, error = false) {
    status.textContent = message; status.classList.toggle('error', error);
  }
  async function canLeave() {
    if (saving) { report('Tunggu sampai penyimpanan catatan selesai.'); return false; }
    if (!dirty) return true;
    if (confirming) return false;
    confirming = true;
    try { return await confirm('Tinggalkan perubahan?', 'Ada perubahan catatan yang belum disimpan. Pilih Batal untuk melanjutkan mengedit.'); }
    finally { confirming = false; }
  }
  function setSearch(value) {
    query = String(value || '').trim();
    if (searchInput.value !== String(value || '')) searchInput.value = String(value || '');
    ++searchRequest; clearTimeout(searchTimer);
    if (!query) { matches = null; updateView(); return; }
    scheduleSearch(220);
  }
  function scheduleSearch(delay) {
    ++searchRequest; clearTimeout(searchTimer);
    searchTimer = setTimeout(search, delay);
  }
  async function search() {
    const request = ++searchRequest, currentQuery = query;
    if (!currentQuery || destroyed) return;
    report('Mencari catatan…');
    try {
      const params = new URLSearchParams({ q: currentQuery, limit: '20', include_superseded: includeInactive ? '1' : '0' });
      if (folder) params.set('folders', folder);
      const result = await api('memory/search?' + params);
      if (destroyed || request !== searchRequest || currentQuery !== query) return;
      matches = Array.isArray(result) ? result : result.matches || [];
      updateView(); report(`${matches.length} hasil pencarian${matches.length === 20 ? ' teratas' : ''}.`);
    } catch (error) {
      if (!destroyed && request === searchRequest) {
        matches = []; updateView(); report(error.message || 'Pencarian belum berhasil. Coba lagi.', true);
      }
    }
  }
  async function refreshGraph() {
    const request = ++graphRequest;
    report('Memuat graf memori…');
    try {
      const data = await api('memory/graph?include_superseded=' + (includeInactive ? '1' : '0'));
      if (destroyed || request !== graphRequest) return;
      graphData = data; grid.hidden = false; paneSwitch.hidden = false; unavailable.hidden = true;
      updateView();
      if (!fittedOnce) {
        fittedOnce = true;
        setTimeout(() => { if (!destroyed) graph.fit(); }, 260);
      }
      const shown = data.nodes?.length || 0, total = data.total_docs ?? shown;
      report(shown < total ? `Menampilkan ${shown} dari ${total} catatan. Gunakan pencarian untuk catatan lainnya.` : `${shown} catatan dan ${data.edges?.length || 0} hubungan.`);
      if (query) scheduleSearch(0);
    } catch (error) {
      if (destroyed || request !== graphRequest) return;
      if (!graphData) {
        grid.hidden = true; paneSwitch.hidden = true; unavailable.hidden = false;
        const isNativeUnavailable = error.status === 404 || error.status === 503;
        const card = blank(isNativeUnavailable ? 'Graf Memori hanya aktif di mode native' : 'Graf Memori belum bisa dimuat',
          isNativeUnavailable ? 'Buka dashboard yang terhubung ke Hermes native untuk menjelajahi catatan.' : 'Periksa koneksi, lalu coba muat kembali.');
        card.append(control('Coba lagi', refreshGraph)); unavailable.replaceChildren(card);
      }
      report(error.message || 'Graf memori belum bisa dimuat.', true);
    }
  }
  function updateView() {
    if (!graphData || destroyed) return;
    const visible = row => (!folder || row.folder === folder) && (includeInactive || (row.status || 'active') === 'active');
    const nodes = (graphData.nodes || []).filter(visible);
    const ids = new Set(nodes.map(node => node.id));
    if (renderedGraph !== graphData || renderedFolder !== folder || renderedInactive !== includeInactive) {
      graph.setData({ nodes, edges: (graphData.edges || []).filter(edge => ids.has(edge.source) && ids.has(edge.target)) });
      renderedGraph = graphData; renderedFolder = folder; renderedInactive = includeInactive;
    }
    graph.setSelected(selected); graph.setSearchMatches(new Set((matches || []).map(row => row.path || row.id)));
    graphEmpty.hidden = nodes.length !== 0;
    const counts = graphData.folders || {};
    const totalCount = Object.values(counts).reduce((sum, val) => sum + Number(val || 0), 0);
    for (const button of filters.children) {
      const f = button.dataset.folder;
      const n = f ? Number(counts[f] || 0) : totalCount;
      button.textContent = `${f || 'Semua'} (${n})`;
      button.setAttribute('aria-pressed', String(f === folder));
    }
    const lint = graphData.lint || {};
    const warnings = [];
    if (lint.broken_links_count) warnings.push(`${lint.broken_links_count} tautan rusak`);
    if (lint.duplicate_stems_count) warnings.push(`${lint.duplicate_stems_count} nama duplikat`);
    if (lint.oversized_count) warnings.push(`${lint.oversized_count} catatan panjang`);
    health.textContent = warnings.length ? warnings.join(' · ') : 'Tidak ada peringatan memori.';
    const rows = matches === null ? nodes : matches.filter(visible);
    list.replaceChildren();
    if (!rows.length) { list.append(blank(query ? 'Tidak ada hasil yang cocok' : 'Belum ada catatan', query ? 'Coba istilah lain atau pilih semua folder.' : 'Catatan tersimpan akan muncul di sini.')); return; }
    for (const row of rows) {
      const path = row.path || row.id;
      const button = control('', () => openNote(path), 'memory-note-item');
      button.setAttribute('aria-pressed', String(path === selected));
      button.append(element('strong', '', row.title || path), element('small', '', `${row.folder} · ${row.status || 'active'}`));
      if (row.snippet) button.append(element('span', 'memory-note-snippet', row.snippet));
      button.title = path; list.append(button);
    }
  }
  async function openNote(path, { force = false } = {}) {
    if (destroyed || (!force && path === selected)) return;
    if (!await canLeave() || destroyed) return;
    const request = ++noteRequest;
    selected = path; note = null; editing = false; markDirty(false); updateView();
    reader.replaceChildren(element('p', 'memory-reader-loading muted', 'Membaca catatan…'));
    choosePane('note');
    try {
      const result = await api('memory/note?path=' + encodeURIComponent(path));
      if (destroyed || request !== noteRequest) return;
      note = result; draft = result.content || ''; renderReader();
    } catch (error) {
      if (!destroyed && request === noteRequest) {
        const card = blank('Catatan belum bisa dibaca', error.message || 'Pilih catatan lain atau coba lagi.');
        card.append(control('Coba lagi', () => openNote(path, { force: true }))); reader.replaceChildren(card);
      }
    }
  }
  function renderReader() {
    reader.replaceChildren();
    if (!note) { reader.append(blank('Pilih catatan', 'Gunakan daftar atau pilih titik pada graf untuk membaca isi dan hubungan catatan.')); return; }
    const heading = element('div', 'memory-reader-heading');
    heading.append(element('h2', '', note.title || note.path));
    const badge = element('span', 'pill gray memory-note-status', note.status || 'active'); heading.append(badge);
    const path = element('p', 'memory-note-path muted', note.path || selected);
    const updated = element('p', 'memory-note-updated muted', `${note.folder || ''}${note.updated_at ? ` · Diperbarui ${note.updated_at}` : ' · Waktu pembaruan belum dicatat.'}`);
    reader.append(heading, path, updated);
    const actions = element('div', 'memory-note-actions');
    if (note.editable && !editing) actions.append(control('Edit', () => { editing = true; draft = note.content || ''; renderReader(); reader.querySelector('textarea')?.focus(); }));
    if (note.editable && !editing && note.status === 'active') actions.append(control('Tandai superseded', supersede));
    if (note.editable && !editing && note.status !== 'active') actions.append(control('Aktifkan lagi', restore));
    if (note.editable && !editing) actions.append(control('Hapus', removeNote, 'quiet memory-delete-btn'));
    if (!editing) actions.append(control('Muat ulang', () => openNote(selected, { force: true }), 'quiet'));
    if (note.editable && !editing && layoutMode !== 'reader') {
      const expand = control('Lebarkan', () => { layoutMode = 'reader'; applyLayout(); updateLayoutButtons(); }, 'quiet');
      actions.append(expand);
    }
    reader.append(actions);
    if (note.truncated) reader.append(element('p', 'callout', 'Isi ditampilkan sebagai cuplikan. Catatan ini hanya dapat dibaca di dashboard agar isi lengkapnya tetap aman.'));
    if (editing) renderEditor();
    else {
      const body = element('article', 'memory-markdown');
      renderSafeMarkdown(body, note.content || '', note.outgoing_links || [], path => openNote(path)); reader.append(body);
    }
    const backlinks = element('section', 'memory-backlinks');
    backlinks.append(element('h3', '', `Backlinks (${note.backlinks_total ?? note.backlinks?.length ?? 0})`));
    if (note.backlinks_truncated) backlinks.append(element('p', 'muted', 'Sebagian backlink ditampilkan agar panel tetap ringan.'));
    if (!note.backlinks?.length) backlinks.append(element('p', 'muted', 'Belum ada catatan lain yang menaut ke sini.'));
    for (const link of note.backlinks || []) {
      const button = control('', () => openNote(link.path), 'memory-backlink');
      button.append(element('strong', '', link.title || link.path), element('small', '', link.path));
      if (link.snippet) button.append(element('span', '', link.snippet));
      backlinks.append(button);
    }
    reader.append(backlinks);
  }
  function renderEditor() {
    const editor = element('textarea', 'code-editor memory-editor'); editor.value = draft;
    editor.setAttribute('aria-label', 'Isi Markdown catatan'); editor.spellcheck = false; editor.disabled = saving;
    const count = element('p', 'memory-editor-count muted');
    const error = element('p', 'error memory-editor-error'); error.setAttribute('role', 'alert');
    const actions = element('div', 'button-row memory-editor-actions');
    const save = control(saving ? 'Menyimpan…' : 'Simpan', submit, 'primary');
    const cancel = control('Batalkan', async () => { if (await canLeave()) { editing = false; markDirty(false); renderReader(); } });
    const reload = control('Muat versi terbaru', () => openNote(selected, { force: true })); reload.hidden = true;
    actions.append(save, cancel, reload); reader.append(editor, count, error, actions);
    const update = () => {
      const bytes = new TextEncoder().encode(draft).length;
      count.textContent = `${bytes.toLocaleString('id-ID')} / 50.000 byte`;
      save.disabled = saving || !dirty || bytes > 50000;
      if (bytes > 50000) error.textContent = 'Isi melebihi batas 50.000 byte. Kurangi teks sebelum menyimpan.';
      else if (error.textContent.startsWith('Isi melebihi')) error.textContent = '';
    };
    editor.addEventListener('input', () => { draft = editor.value; markDirty(draft !== note.content); update(); });
    update();
    async function submit() {
      if (saving || !dirty) return;
      saving = true; editor.disabled = true; cancel.disabled = true; save.textContent = 'Menyimpan…'; error.textContent = ''; update();
      try {
        const result = await api('memory/note', { method: 'PUT', body: { path: note.path || selected, content: draft, revision: note.revision } });
        if (destroyed) return;
        note = result; draft = result.content || ''; editing = false; markDirty(false); renderReader();
        toast('Catatan tersimpan.'); void refreshGraph();
      } catch (problem) {
        if (destroyed) return;
        error.textContent = problem.status === 409
          ? 'Catatan berubah di tempat lain. Perubahanmu tetap di editor. Salin bila perlu, lalu muat versi terbaru untuk membandingkan.'
          : problem.message || 'Penyimpanan belum terkonfirmasi. Perubahanmu tetap di editor.';
        reload.hidden = problem.status !== 409;
      } finally {
        saving = false;
        if (!destroyed && editor.isConnected) { editor.disabled = false; cancel.disabled = false; save.textContent = 'Simpan'; update(); }
      }
    }
  }
  async function supersede() {
    if (!note?.editable || destroyed || activeDialog) return;
    const path = note.path || selected;
    const replacement = await supersedeDialog(note);
    if (replacement === null || destroyed) return;
    try {
      await api('memory/supersede', { method: 'POST', body: { path, superseded_by: replacement } });
      if (destroyed) return;
      toast('Catatan ditandai superseded.'); await refreshGraph(); await openNote(path, { force: true });
    } catch (error) { if (!destroyed) report(error.message || 'Status catatan belum berhasil diubah.', true); }
  }
  function supersedeDialog(current) {
    const dialog = element('dialog', 'memory-confirm'); activeDialog = dialog;
    const form = element('form'); form.method = 'dialog';
    const title = element('h2', '', 'Tandai sebagai superseded?'); title.id = 'memory-supersede-title';
    dialog.setAttribute('aria-labelledby', title.id);
    form.append(title, element('p', '', `“${current.title || current.path}” akan disembunyikan dari ingatan aktif. Isi catatan tetap tersimpan.`));
    const label = element('label', 'field', 'Catatan pengganti (opsional)');
    const input = element('input'); input.placeholder = 'facts/catatan-baru.md'; input.maxLength = 500; label.append(input); form.append(label);
    const buttons = element('div', 'button-row');
    for (const [value, text, className] of [['cancel', 'Batal', 'secondary'], ['confirm', 'Tandai superseded', 'primary']]) {
      const button = element('button', className, text); button.value = value; buttons.append(button);
    }
    form.append(buttons); dialog.append(form); shell.append(dialog); dialog.showModal(); input.focus();
    return new Promise(resolve => dialog.addEventListener('close', () => {
      const value = dialog.returnValue === 'confirm' ? input.value.trim() : null;
      dialog.remove(); activeDialog = null; resolve(value);
    }, { once: true }));
  }
  async function restore() {
    if (!note?.editable || destroyed) return;
    const path = note.path || selected;
    try {
      await api('memory/restore', { method: 'POST', body: { path } });
      if (destroyed) return;
      toast('Catatan diaktifkan kembali.'); await refreshGraph(); await openNote(path, { force: true });
    } catch (error) { if (!destroyed) report(error.message || 'Status catatan belum berhasil dipulihkan.', true); }
  }
  async function removeNote() {
    if (!note?.editable || destroyed || confirming) return;
    const path = note.path || selected;
    confirming = true;
    let approved = false;
    try {
      approved = await confirm('Hapus catatan memori?', `Berkas “${note.title || path}” (${path}) akan dihapus permanen dari knowledge.`);
    } finally { confirming = false; }
    if (!approved || destroyed) return;
    try {
      await api('memory/delete', { method: 'POST', body: { path, revision: note.revision } });
      if (destroyed) return;
      selected = ''; note = null; editing = false; markDirty(false);
      renderReader(); toast('Catatan dihapus.'); await refreshGraph();
    } catch (error) { if (!destroyed) report(error.message || 'Catatan belum berhasil dihapus.', true); }
  }
  async function openCreateDialog() {
    if (destroyed || activeDialog) return;
    if (!await canLeave() || destroyed) return;
    const dialog = element('dialog', 'memory-confirm memory-create-dialog'); activeDialog = dialog;
    const form = element('form'); form.method = 'dialog';
    const title = element('h2', '', 'Buat catatan memori baru'); title.id = 'memory-create-title';
    dialog.setAttribute('aria-labelledby', title.id);
    const folderLabel = element('label', 'field', 'Folder');
    const folderSelect = element('select');
    for (const item of EDITABLE_FOLDERS) {
      const opt = element('option', '', item); opt.value = item;
      if (item === (EDITABLE_FOLDERS.includes(folder) ? folder : 'facts')) opt.selected = true;
      folderSelect.append(opt);
    }
    folderLabel.append(folderSelect);
    const titleLabel = element('label', 'field', 'Judul catatan');
    const titleInput = element('input'); titleInput.placeholder = 'Misal: Jadwal Lab RPL'; titleInput.maxLength = 120; titleInput.required = true;
    titleLabel.append(titleInput);
    const slugLabel = element('label', 'field', 'Nama berkas (.md)');
    const slugInput = element('input'); slugInput.placeholder = 'jadwal-lab-rpl'; slugInput.maxLength = 80; slugInput.required = true;
    slugLabel.append(slugInput);
    let slugEdited = false;
    slugInput.addEventListener('input', () => { slugEdited = Boolean(slugInput.value.trim()); });
    titleInput.addEventListener('input', () => {
      if (!slugEdited) slugInput.value = titleInput.value.toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^[-_]+|[-_]+$/g, '').slice(0, 80);
    });
    const bodyLabel = element('label', 'field', 'Isi Markdown (opsional)');
    const bodyInput = element('textarea', 'code-editor'); bodyInput.rows = 6;
    bodyInput.placeholder = '# Judul\n\nIsi catatan dan [[tautan]]...';
    bodyLabel.append(bodyInput);
    const errBox = element('p', 'error'); errBox.setAttribute('role', 'alert');
    const buttons = element('div', 'button-row');
    const cancelBtn = control('Batal', () => dialog.close('cancel'), 'secondary');
    const submitBtn = element('button', 'primary', 'Buat catatan'); submitBtn.type = 'submit';
    buttons.append(cancelBtn, submitBtn);
    form.append(title, folderLabel, titleLabel, slugLabel, bodyLabel, errBox, buttons);
    dialog.append(form); shell.append(dialog); dialog.showModal(); titleInput.focus();
    form.addEventListener('submit', async event => {
      event.preventDefault();
      errBox.textContent = '';
      submitBtn.disabled = true;
      try {
        const created = await api('memory/create', {
          method: 'POST',
          body: {
            folder: folderSelect.value,
            slug: slugInput.value.trim(),
            title: titleInput.value.trim(),
            content: bodyInput.value,
          },
        });
        dialog.close('created');
        if (destroyed) return;
        toast('Catatan baru dibuat.');
        await refreshGraph();
        await openNote(created.path, { force: true });
        if (!destroyed) graph.setSelected(selected);
      } catch (problem) {
        errBox.textContent = problem.status === 409
          ? 'Catatan dengan folder & nama tersebut sudah ada.'
          : problem.message || 'Gagal membuat catatan.';
      } finally {
        submitBtn.disabled = false;
      }
    });
    dialog.addEventListener('close', () => { dialog.remove(); activeDialog = null; }, { once: true });
  }
  async function syncSources() {
    if (syncButton.disabled || destroyed) return;
    syncButton.disabled = true; syncButton.textContent = 'Menyinkronkan…';
    try {
      const res = await api('memory/sync', { method: 'POST', body: {} });
      if (!destroyed) {
        await refreshGraph();
        const total = (res.synced_contacts || 0) + (res.synced_owner_notes || 0) + (res.synced_group_notes || 0) + (res.synced_vault || 0);
        toast(total > 0 ? `Sinkronisasi selesai (${total} item diperbarui).` : 'Semua sumber memori sudah sinkron.');
      }
    } catch (error) { if (!destroyed) report(error.message || 'Sinkronisasi belum berhasil.', true); }
    finally { if (!destroyed) { syncButton.disabled = false; syncButton.textContent = 'Sinkronkan'; } }
  }
  async function reindex() {
    if (reindexButton.disabled || destroyed) return;
    reindexButton.disabled = true; reindexButton.textContent = 'Mengindeks…';
    try {
      await api('memory/reindex', { method: 'POST', body: {} });
      if (!destroyed) { await refreshGraph(); toast('Indeks memori diperbarui.'); }
    } catch (error) { if (!destroyed) report(error.message || 'Indeks belum berhasil diperbarui.', true); }
    finally { if (!destroyed) { reindexButton.disabled = false; reindexButton.textContent = 'Reindex'; } }
  }
  return {
    setSearch,
    isDirty: () => dirty,
    open: async path => { choosePane('note'); await openNote(path); if (!destroyed) graph.setSelected(selected); },
    async refresh({ discard = false } = {}) {
      if (saving) { onDirty(dirty); report('Tunggu sampai penyimpanan catatan selesai.'); return; }
      if (discard) { editing = false; markDirty(false); }
      await refreshGraph();
      if (selected && !editing && !destroyed) await openNote(selected, { force: true });
    },
    destroy() {
      destroyed = true; ++graphRequest; ++searchRequest; ++noteRequest; clearTimeout(searchTimer);
      activeDialog?.close('cancel'); graph.destroy(); markDirty(false); container.replaceChildren();
    },
  };
}
