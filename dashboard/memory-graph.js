// Local canvas only: no dependencies, remote assets, or HTML from note content.
export function createMemoryGraph(canvas, options = {}) {
  const ctx = canvas.getContext('2d');
  const reduced = options.reducedMotion ?? globalThis.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
  let nodes = [], edges = [], selected = '', hovered = '', matches = new Set(), grouped = false;
  let width = 800, height = 500, scale = 1, panX = 0, panY = 0, frame = 0, ticks = 0, heat = 1;
  let drag = null, destroyed = false;
  const handlers = [];
  const hash = value => { let h = 2166136261; for (const c of value) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return h >>> 0; };
  const on = (name, callback, config) => { canvas.addEventListener(name, callback, config); handlers.push([name, callback, config]); };
  canvas.tabIndex = Math.max(0, canvas.tabIndex ?? -1);
  if (!canvas.hasAttribute('aria-label')) canvas.setAttribute('aria-label', 'Graf memori. Pilih catatan dari daftar; tombol panah menggeser, plus/minus memperbesar, 0 mengatur ulang.');
  canvas.setAttribute('role', 'img');

  function homes() {
    const folders = [...new Set(nodes.map(n => n.folder))].sort();
    for (const node of nodes) {
      const angle = folders.indexOf(node.folder) / Math.max(1, folders.length) * Math.PI * 2;
      node.homeX = grouped && folders.length > 1 ? Math.cos(angle) * 150 : 0;
      node.homeY = grouped && folders.length > 1 ? Math.sin(angle) * 150 : 0;
    }
  }
  function step() {
    const force = nodes.map(() => [0, 0]);
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const dx = nodes[i].x - nodes[j].x || 0.1, dy = nodes[i].y - nodes[j].y || 0.1;
        const distance = Math.max(20, Math.hypot(dx, dy)), strength = 110 / (distance * distance);
        const fx = dx / distance * strength, fy = dy / distance * strength;
        force[i][0] += fx; force[i][1] += fy; force[j][0] -= fx; force[j][1] -= fy;
      }
    }
    for (const edge of edges) {
      const a = nodes[edge.a], b = nodes[edge.b], dx = b.x - a.x, dy = b.y - a.y;
      const distance = Math.max(1, Math.hypot(dx, dy)), pull = (distance - 75) * 0.003;
      force[edge.a][0] += dx / distance * pull; force[edge.a][1] += dy / distance * pull;
      force[edge.b][0] -= dx / distance * pull; force[edge.b][1] -= dy / distance * pull;
    }
    let speed = 0;
    nodes.forEach((node, i) => {
      if (drag?.node === node) return;
      node.vx = (node.vx + (force[i][0] + (node.homeX - node.x) * 0.002) * heat) * 0.85;
      node.vy = (node.vy + (force[i][1] + (node.homeY - node.y) * 0.002) * heat) * 0.85;
      node.x += node.vx; node.y += node.vy;
      speed = Math.max(speed, Math.hypot(node.vx, node.vy));
    });
    heat *= 0.97;
    return speed;
  }
  function neighborhood() {
    const focus = hovered || selected;
    const ids = new Set(focus ? [focus] : []);
    for (const edge of edges) {
      if (edge.source === focus) ids.add(edge.target);
      if (edge.target === focus) ids.add(edge.source);
    }
    return ids;
  }
  function draw() {
    if (!ctx || destroyed) return;
    const dpr = Math.min(2, globalThis.devicePixelRatio || 1);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = '#0a0a0a'; ctx.fillRect(0, 0, width, height);
    ctx.save(); ctx.translate(width / 2 + panX, height / 2 + panY); ctx.scale(scale, scale);
    const near = neighborhood(), focus = hovered || selected;
    if (grouped) {
      for (const folder of [...new Set(nodes.map(n => n.folder))]) {
        const group = nodes.filter(n => n.folder === folder);
        if (!group.length) continue;
        const x = group[0].homeX, y = group[0].homeY;
        const radius = Math.min(230, Math.max(70, ...group.map(n => Math.hypot(n.x - x, n.y - y) + 18)));
        ctx.beginPath(); ctx.setLineDash([3, 6]); ctx.strokeStyle = '#242424'; ctx.lineWidth = 1 / scale;
        ctx.arc(x, y, radius, 0, Math.PI * 2); ctx.stroke(); ctx.setLineDash([]);
        ctx.font = `${11 / scale}px "JetBrains Mono", monospace`; ctx.fillStyle = '#8a8a8a';
        ctx.textAlign = 'center';
        ctx.fillText(folder, x, y - radius - 8 / scale);
        ctx.textAlign = 'left';
      }
    }
    for (const edge of edges) {
      const a = nodes[edge.a], b = nodes[edge.b], highlighted = focus && (edge.source === focus || edge.target === focus);
      const explicit = edge.kind === 'wikilink' || edge.kind === 'supersedes';
      ctx.globalAlpha = focus && !highlighted ? 0.18 : 1;
      ctx.strokeStyle = highlighted ? (explicit ? '#f0c419' : '#b8961a') : (explicit ? '#6e6e6e' : '#323232');
      ctx.lineWidth = (highlighted ? (explicit ? 1.5 : 1.2) : (explicit ? 1.0 : 0.75)) / scale;
      ctx.setLineDash(edge.kind === 'supersedes' ? [5, 4] : edge.kind === 'topic' ? [2, 3] : []);
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
    ctx.setLineDash([]);
    for (const node of nodes) {
      const active = node.id === selected || node.id === hovered, inactive = node.status !== 'active';
      const radius = active ? 6 : 3.5 + Math.min(3, Math.sqrt(node.degree || 0) / 2);
      ctx.globalAlpha = focus && !near.has(node.id) && !matches.has(node.id) ? 0.25 : 1;
      ctx.fillStyle = active ? '#f0c419' : inactive ? '#666' : '#d4d4d4';
      ctx.strokeStyle = active ? '#000' : '#080808'; ctx.lineWidth = 1.5 / scale;
      ctx.setLineDash(inactive ? [2, 2] : []);
      ctx.beginPath(); ctx.arc(node.x, node.y, radius, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); ctx.setLineDash([]);
      if (matches.has(node.id)) {
        ctx.strokeStyle = '#f0c419'; ctx.lineWidth = 1 / scale;
        for (const gap of [3, 6]) { ctx.beginPath(); ctx.arc(node.x, node.y, radius + gap / scale, 0, Math.PI * 2); ctx.stroke(); }
      }
      if ((nodes.length <= 80 && scale > 0.85) || scale > 1.4 || active || matches.has(node.id) || (node.degree || 0) >= 4) {
        ctx.font = `${11 / scale}px "JetBrains Mono", monospace`; ctx.fillStyle = active ? '#fff' : '#a6a6a6';
        ctx.fillText(String(node.title || node.id).slice(0, 42), node.x + radius + 5 / scale, node.y + 3 / scale);
      }
    }
    ctx.globalAlpha = 1; ctx.restore();
  }
  function animate() {
    frame = 0;
    if (destroyed || !nodes.length) return;
    const speed = step(); ticks++; draw();
    if (ticks < 480 && (ticks < 12 || speed >= 0.05) && !reduced) frame = requestAnimationFrame(animate);
  }
  function wake(simulate = true) {
    if (destroyed) return;
    if (reduced) {
      if (simulate) { heat = 1; for (let i = 0; i < 120; i++) step(); }
      draw(); return;
    }
    if (simulate) { ticks = 0; heat = 1; if (frame) cancelAnimationFrame(frame); frame = 0; }
    if (!frame) frame = requestAnimationFrame(simulate ? animate : () => { frame = 0; draw(); });
  }
  function resize() {
    const rect = canvas.getBoundingClientRect(), dpr = Math.min(2, globalThis.devicePixelRatio || 1);
    width = Math.max(1, rect.width || 800); height = Math.max(1, rect.height || 500);
    canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr); draw();
  }
  function world(event) {
    const box = canvas.getBoundingClientRect();
    return [(event.clientX - box.left - width / 2 - panX) / scale, (event.clientY - box.top - height / 2 - panY) / scale];
  }
  function hit(event) {
    const [x, y] = world(event);
    return [...nodes].reverse().find(n => Math.hypot(n.x - x, n.y - y) < 12 / scale);
  }
  function hover(node) {
    const next = node?.id || '';
    if (next === hovered) return;
    hovered = next; canvas.classList.toggle('is-over-node', Boolean(node)); options.onHover?.(node || null); draw();
  }
  on('pointerdown', event => {
    if (event.button !== 0) return;
    drag = { node: hit(event), x: event.clientX, y: event.clientY, panX, panY, moved: false };
    canvas.setPointerCapture?.(event.pointerId); canvas.classList.toggle('is-dragging', true);
  });
  on('pointermove', event => {
    if (!drag) { hover(hit(event)); return; }
    drag.moved ||= Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 4;
    if (drag.node) { [drag.node.x, drag.node.y] = world(event); drag.node.vx = drag.node.vy = 0; }
    else { panX = drag.panX + event.clientX - drag.x; panY = drag.panY + event.clientY - drag.y; }
    draw();
  });
  const release = event => {
    if (!drag) return;
    const clicked = !drag.moved && drag.node;
    if (clicked) { selected = clicked.id; options.onSelect?.(selected); }
    drag = null; canvas.classList.toggle('is-dragging', false); canvas.releasePointerCapture?.(event.pointerId); wake(!reduced);
  };
  on('pointerup', release); on('pointercancel', () => { drag = null; canvas.classList.toggle('is-dragging', false); draw(); });
  on('pointerleave', () => { if (!drag) hover(null); });
  function zoomBy(factor, event) {
    const old = scale; scale = Math.max(0.25, Math.min(4, scale * factor));
    if (event) {
      const rect = canvas.getBoundingClientRect(), x = event.clientX - rect.left - width / 2, y = event.clientY - rect.top - height / 2;
      panX = x - (x - panX) * scale / old; panY = y - (y - panY) * scale / old;
    }
    wake(false);
  }
  on('wheel', event => { event.preventDefault(); zoomBy(event.deltaY < 0 ? 1.12 : 1 / 1.12, event); }, { passive: false });
  function reset() { scale = 1; panX = panY = 0; resize(); wake(false); }
  function fit() {
    if (!nodes.length) return reset();
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const node of nodes) {
      if (node.x < minX) minX = node.x;
      if (node.x > maxX) maxX = node.x;
      if (node.y < minY) minY = node.y;
      if (node.y > maxY) maxY = node.y;
    }
    const spanX = Math.max(80, maxX - minX + 120), spanY = Math.max(80, maxY - minY + 120);
    scale = Math.max(0.35, Math.min(2.2, Math.min(width / spanX, height / spanY) * 0.88));
    panX = -((minX + maxX) / 2) * scale;
    panY = -((minY + maxY) / 2) * scale;
    wake(false);
  }
  on('keydown', event => {
    if (['+', '=', '-', '0', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) event.preventDefault();
    if (event.key === '+' || event.key === '=') zoomBy(1.2);
    if (event.key === '-') zoomBy(1 / 1.2);
    if (event.key === '0') reset();
    if (event.key === 'ArrowLeft') panX += 30;
    if (event.key === 'ArrowRight') panX -= 30;
    if (event.key === 'ArrowUp') panY += 30;
    if (event.key === 'ArrowDown') panY -= 30;
    draw();
  });
  const observer = globalThis.ResizeObserver ? new ResizeObserver(resize) : null;
  observer?.observe(canvas); resize();
  return {
    setData(data) {
      const previous = new Map(nodes.map(n => [n.id, n])), ids = new Set();
      nodes = (Array.isArray(data?.nodes) ? data.nodes : []).filter(n => typeof n?.id === 'string' && n.id && !ids.has(n.id) && ids.add(n.id)).slice(0, 400).map((raw, i, all) => {
        const angle = hash(raw.id + raw.folder) / 4294967296 * Math.PI * 2, radius = all.length === 1 ? 0 : 35 + Math.sqrt(i) * 13;
        const old = previous.get(raw.id);
        return { ...raw, status: raw.status || 'active', x: old?.x ?? Math.cos(angle) * radius, y: old?.y ?? Math.sin(angle) * radius, vx: 0, vy: 0 };
      });
      const index = new Map(nodes.map((n, i) => [n.id, i]));
      edges = (Array.isArray(data?.edges) ? data.edges : []).filter(e => index.has(e?.source) && index.has(e?.target) && e.source !== e.target).slice(0, 12000).map(e => ({ ...e, a: index.get(e.source), b: index.get(e.target) }));
      if (!index.has(selected)) selected = '';
      hover(null); homes(); wake();
    },
    setSelected(id) { selected = nodes.some(n => n.id === id) ? id : ''; draw(); },
    setSearchMatches(ids) { matches = ids instanceof Set ? ids : new Set(); draw(); },
    setGroupByFolder(value) { grouped = Boolean(value); homes(); wake(); },
    zoomBy, reset, fit,
    destroy() { destroyed = true; if (frame) cancelAnimationFrame(frame); frame = 0; observer?.disconnect(); for (const args of handlers) canvas.removeEventListener(...args); handlers.length = 0; },
  };
}

export function renderSafeMarkdown(container, markdownText, outgoingLinks = [], onOpenLink = () => {}) {
  const doc = container.ownerDocument || document;
  container.replaceChildren();
  const inline = (parent, text) => {
    const pattern = /\[\[([^\]\n]+)\]\]|https?:\/\/[^\s<>]+|`([^`\n]+)`|\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|_([^_\n]+)_/g;
    let start = 0;
    for (const match of text.matchAll(pattern)) {
      parent.append(doc.createTextNode(text.slice(start, match.index)));
      const token = match[0]; let node;
      if (match[1] !== undefined) {
        const [target, alias] = match[1].split('|', 2), label = alias || target;
        const link = outgoingLinks.find(item => item.target?.toLowerCase() === target.trim().toLowerCase())
          || outgoingLinks.find(item => item.label === label);
        node = doc.createElement('button'); node.type = 'button'; node.textContent = label;
        node.className = link?.exists ? 'memory-wikilink' : 'memory-wikilink is-broken';
        node.disabled = !link?.exists; node.title = link?.exists ? 'Buka catatan' : 'Link belum ada';
        if (link?.exists && link.target_path) node.addEventListener('click', () => onOpenLink(link.target_path));
      } else if (/^https?:\/\//i.test(token)) {
        const url = token.replace(/[.,;!?]+$/, ''), punctuation = token.slice(url.length);
        node = doc.createElement('a'); node.textContent = url;
        try { const parsed = new URL(url); if (['http:', 'https:'].includes(parsed.protocol)) node.href = parsed.href; } catch { /* Invalid URL remains text. */ }
        node.target = '_blank'; node.rel = 'noopener noreferrer'; parent.append(node);
        parent.append(doc.createTextNode(punctuation)); start = match.index + token.length; continue;
      } else {
        node = doc.createElement(match[2] !== undefined ? 'code' : match[5] !== undefined ? 'em' : 'strong');
        node.textContent = match[2] ?? match[3] ?? match[4] ?? match[5];
      }
      parent.append(node); start = match.index + token.length;
    }
    parent.append(doc.createTextNode(text.slice(start)));
  };
  let fence = null, code = [], list = null, paragraph = [];
  const flush = () => { if (paragraph.length) { const p = doc.createElement('p'); inline(p, paragraph.join('\n')); container.append(p); paragraph = []; } };
  const flushCode = () => { const pre = doc.createElement('pre'), element = doc.createElement('code'); element.textContent = code.join('\n'); pre.append(element); container.append(pre); code = []; };
  for (const line of String(markdownText || '').split(/\r?\n/)) {
    const marker = line.match(/^\s*(`{3,}|~{3,})(.*)$/);
    if (fence) {
      if (marker && marker[1][0] === fence.char && marker[1].length >= fence.length && !marker[2].trim()) { flushCode(); fence = null; }
      else code.push(line);
      continue;
    }
    if (marker) { flush(); list = null; fence = { char: marker[1][0], length: marker[1].length }; continue; }
    const heading = line.match(/^(#{1,3})\s+(.+)$/), bullet = line.match(/^\s*[-*]\s+(.+)$/);
    if (heading) { flush(); list = null; const h = doc.createElement('h' + (heading[1].length + 2)); inline(h, heading[2]); container.append(h); }
    else if (bullet) { flush(); if (!list) { list = doc.createElement('ul'); container.append(list); } const item = doc.createElement('li'); inline(item, bullet[1]); list.append(item); }
    else if (!line.trim()) { flush(); list = null; }
    else { list = null; paragraph.push(line); }
  }
  if (fence) flushCode(); flush();
}
