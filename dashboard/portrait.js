// John as live ASCII. The photo becomes a grid of brightness values once; each frame
// only picks glyphs from a small atlas, so no WebGL or library is needed.
const RAMP = ' .:-=+*ox%#@';
const CELL_W = 4, CELL_H = 7, TONES = 6;
// Head and collar of the 735x920 photo; the dark coat adds nothing at this size.
const CROP = { x: 95, y: 0, width: 600, height: 640 };
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
const coarse = matchMedia('(pointer: coarse)');
const GREETING = '🤠 MY NAME IS JOHN MUSTARDDD DEW DEW DEW 🥀';

let host, hint, canvas, context, atlas, grid, cols = 0, rows = 0, ratio = 1;
let frame = 0, last = 0, visible = false, nodAt = -Infinity, hintTimer = 0;
let targetX = 0, targetY = 0, leanX = 0, leanY = 0;

const photo = new Promise((resolve, reject) => {
  const image = new Image();
  image.onload = () => resolve(image);
  image.onerror = reject;
  image.src = '/dashboard/assets/john-marston.jpg';
});

function buildAtlas() {
  // One row per tone, one column per glyph.
  const ink = getComputedStyle(document.documentElement).getPropertyValue('--mustard').trim() || '#f0c419';
  atlas = document.createElement('canvas');
  atlas.width = RAMP.length * CELL_W * ratio;
  atlas.height = TONES * CELL_H * ratio;
  const draw = atlas.getContext('2d');
  draw.scale(ratio, ratio);
  draw.font = `700 ${CELL_H}px "JetBrains Mono", monospace`;
  draw.textAlign = 'center';
  draw.textBaseline = 'middle';
  draw.fillStyle = ink;
  for (let tone = 0; tone < TONES; tone++) {
    draw.globalAlpha = 0.4 + 0.6 * (tone / (TONES - 1));
    for (let glyph = 0; glyph < RAMP.length; glyph++) draw.fillText(RAMP[glyph], (glyph + 0.5) * CELL_W, (tone + 0.55) * CELL_H);
  }
}

function buildGrid(image) {
  const box = host.getBoundingClientRect();
  if (!box.width || !box.height) return false;
  ratio = Math.min(devicePixelRatio || 1, 2);
  cols = Math.floor(box.width / CELL_W);
  rows = Math.floor(box.height / CELL_H);
  canvas.width = cols * CELL_W * ratio;
  canvas.height = rows * CELL_H * ratio;
  const sample = document.createElement('canvas');
  sample.width = cols; sample.height = rows;
  const draw = sample.getContext('2d', { willReadFrequently: true });
  draw.imageSmoothingQuality = 'high';
  const scale = Math.min(box.width / CROP.width, box.height / CROP.height);
  const width = CROP.width * scale / CELL_W, height = CROP.height * scale / CELL_H;
  draw.drawImage(image, CROP.x, CROP.y, CROP.width, CROP.height, (cols - width) / 2, rows - height, width, height);
  const pixels = draw.getImageData(0, 0, cols, rows).data;
  grid = new Float32Array(cols * rows);
  for (let i = 0; i < grid.length; i++) {
    const light = (pixels[i * 4] * 0.2126 + pixels[i * 4 + 1] * 0.7152 + pixels[i * 4 + 2] * 0.0722) / 255;
    // Drop the near-black backdrop, then lift the shadows of the face.
    grid[i] = light < 0.045 ? 0 : Math.min(1, Math.pow((light - 0.03) * 1.75, 0.72));
  }
  buildAtlas();
  return true;
}

function paint(time = 0) {
  if (!grid) return;
  const nod = Math.max(0, 1 - (time - nodAt) / 1100);
  const breath = Math.sin(time / 1300) * 0.35;
  const cx = cols / 2, cy = rows * 0.42;
  context.clearRect(0, 0, canvas.width, canvas.height);
  for (let y = 0; y < rows; y++) {
    for (let x = 0; x < cols; x++) {
      // Bright cells sit closer to the viewer, so they lean further.
      const depth = grid[y * cols + x];
      let sx = x - leanX * (0.4 + depth), sy = y - leanY * (0.4 + depth) - breath * (1 - y / rows);
      if (nod) {
        const distance = Math.hypot(x - cx, (y - cy) * 1.8);
        sy += Math.sin(distance * 0.32 - (1 - nod) * 16) * nod * 1.6;
      }
      const gx = Math.round(sx), gy = Math.round(sy);
      if (gx < 0 || gy < 0 || gx >= cols || gy >= rows) continue;
      const value = grid[gy * cols + gx];
      const glyph = Math.min(RAMP.length - 1, Math.floor(value * RAMP.length));
      if (!glyph) continue;
      const tone = Math.min(TONES - 1, Math.floor(value * TONES));
      context.drawImage(atlas, glyph * CELL_W * ratio, tone * CELL_H * ratio, CELL_W * ratio, CELL_H * ratio,
        x * CELL_W * ratio, y * CELL_H * ratio, CELL_W * ratio, CELL_H * ratio);
    }
  }
}

const canMove = () => Boolean(host?.isConnected && grid && visible && !document.hidden && !reduced.matches);

function tick(now) {
  frame = 0;
  if (!canMove()) return;
  const step = coarse.matches ? 80 : 50;
  if (now - last >= step) {
    const blend = 1 - Math.exp(-Math.min(now - last, 100) / 140);
    last = now;
    leanX += (targetX + Math.sin(now / 1900) * 0.6 - leanX) * blend;
    leanY += (targetY - leanY) * blend;
    paint(now);
  }
  frame = requestAnimationFrame(tick);
}

function sync() {
  cancelAnimationFrame(frame);
  frame = 0;
  if (canMove()) frame = requestAnimationFrame(tick);
  else if (host && grid && !document.hidden) { leanX = leanY = 0; nodAt = -Infinity; paint(); }
}

const seen = new IntersectionObserver(entries => { visible = entries.at(-1).isIntersecting; sync(); });
const sized = new ResizeObserver(() => { rebuild(); });

async function rebuild() {
  const target = host;
  try {
    const image = await photo;
    await document.fonts.load('700 7px "JetBrains Mono"').catch(() => {});
    if (host !== target || !host || !buildGrid(image)) return;
    host.dataset.loaded = 'true';
    paint();
    sync();
  } catch { if (host) host.dataset.fallback = 'true'; }
}

function lean(event) {
  const box = host.getBoundingClientRect();
  targetX = ((event.clientX - box.left) / box.width - 0.5) * 5;
  targetY = ((event.clientY - box.top) / box.height - 0.5) * 3;
}
function settle() { targetX = targetY = 0; }

function greet() {
  if (!hint) return;
  nodAt = performance.now();
  clearTimeout(hintTimer);
  hint.parentElement.querySelector('.dialogue-live').textContent = GREETING;
  if (reduced.matches) { hint.textContent = GREETING; return; }
  const letters = Array.from(GREETING);
  let index = 0;
  const write = () => {
    if (!hint) return;
    hint.textContent = letters.slice(0, ++index).join('');
    if (index < letters.length) hintTimer = setTimeout(write, 32);
  };
  write();
}

export function mountPortrait(target) {
  unmountPortrait();
  host = target;
  canvas = document.createElement('canvas');
  canvas.setAttribute('aria-hidden', 'true');
  context = canvas.getContext('2d');
  host.append(canvas);
  hint = host.parentElement.querySelector('.portrait-hint');
  sized.observe(host);
  seen.observe(host);
  host.addEventListener('pointermove', lean);
  host.addEventListener('pointerleave', settle);
  host.addEventListener('click', greet);
}

export function unmountPortrait() {
  cancelAnimationFrame(frame);
  frame = 0;
  clearTimeout(hintTimer);
  settle();
  if (!host) return;
  sized.unobserve(host);
  seen.unobserve(host);
  host.removeEventListener('pointermove', lean);
  host.removeEventListener('pointerleave', settle);
  host.removeEventListener('click', greet);
  canvas.remove();
  host = hint = canvas = context = grid = null;
  visible = false;
}

reduced.addEventListener('change', sync);
document.addEventListener('visibilitychange', sync);
