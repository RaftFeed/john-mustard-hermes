import test from 'node:test';
import assert from 'node:assert/strict';
import { createMemoryGraph } from '../dashboard/memory-graph.js';

function fixture() {
  const callbacks = new Map(), listeners = new Map(), points = [];
  let sequence = 0;
  const context = new Proxy({}, { get(target, key) {
    if (key === 'arc') return (x, y, r) => { assert.ok([x, y, r].every(Number.isFinite)); points.push([x, y, r]); };
    if (key === 'measureText') return () => ({ width: 30 });
    return target[key] ?? (() => {});
  }});
  const canvas = {
    width: 800, height: 500, tabIndex: -1, classList: { toggle() {}, remove() {} },
    getContext: () => context, getBoundingClientRect: () => ({ width: 800, height: 500, left: 0, top: 0 }),
    setAttribute() {}, hasAttribute: () => false,
    addEventListener: (type, fn) => listeners.set(type, fn),
    removeEventListener: type => listeners.delete(type), setPointerCapture() {}, releasePointerCapture() {},
  };
  const prior = Object.fromEntries(['requestAnimationFrame', 'cancelAnimationFrame', 'ResizeObserver'].map(k => [k, globalThis[k]]));
  globalThis.requestAnimationFrame = callback => { callbacks.set(++sequence, callback); return sequence; };
  globalThis.cancelAnimationFrame = id => callbacks.delete(id);
  globalThis.ResizeObserver = class { observe() {} disconnect() {} };
  return { canvas, callbacks, listeners, points,
    drain() { let frames = 0; while (callbacks.size && frames < 650) { const [id, cb] = callbacks.entries().next().value; callbacks.delete(id); cb(); frames++; } return frames; },
    restore() { for (const [key, value] of Object.entries(prior)) { if (value === undefined) delete globalThis[key]; else globalThis[key] = value; } },
  };
}

test('graph settles, wakes on changes, and releases animation/listeners on destroy', () => {
  const f = fixture();
  try {
    const graph = createMemoryGraph(f.canvas);
    graph.setData({ nodes: Array.from({ length: 20 }, (_, i) => ({ id: String(i), title: 'Note ' + i, folder: 'facts' })), edges: [] });
    assert.ok(f.drain() < 650, 'idle graph must stop requesting frames');
    assert.equal(f.callbacks.size, 0);
    assert.ok(f.points.length);
    graph.zoomBy(1.2);
    assert.ok(f.callbacks.size > 0);
    graph.destroy();
    assert.equal(f.callbacks.size, 0);
    assert.equal(f.listeners.size, 0);
  } finally { f.restore(); }
});

test('reduced-motion graph stays static, handles malformed edges, and is keyboard reachable', () => {
  const f = fixture();
  try {
    const selected = [];
    const graph = createMemoryGraph(f.canvas, { reducedMotion: true, onSelect: id => selected.push(id) });
    graph.setData({ nodes: [{ id: 'a', title: 'Alpha', folder: 'people' }], edges: [{ source: 'a', target: 'missing' }] });
    assert.equal(f.callbacks.size, 0);
    assert.ok(f.canvas.tabIndex >= 0);
    const event = { clientX: 400, clientY: 250, pointerId: 1, button: 0, preventDefault() {} };
    f.listeners.get('pointerdown')(event);
    f.listeners.get('pointerup')(event);
    assert.deepEqual(selected, ['a']);
    graph.setSearchMatches(new Set(['a']));
    graph.setGroupByFolder(true);
    graph.fit();
    graph.reset();
    assert.equal(f.callbacks.size, 0);
    graph.destroy();
  } finally { f.restore(); }
});
