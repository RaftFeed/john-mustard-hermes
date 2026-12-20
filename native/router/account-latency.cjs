'use strict';
const { AsyncLocalStorage } = require('node:async_hooks');
const context = new AsyncLocalStorage();
const FIELD = 'johnSlowAccountUntil';
const TIMEOUT_MS = 45000;
const COOLDOWN_MS = 3 * 60 * 60 * 1000;
const enabled = x => x.modelInfo?.provider === 'antigravity' &&
  ['gemini-3.8-flash-low', 'gemini-3.8-flash-high', 'gemini-4-hydrogen-medium', 'gemini-helium-medium'].includes(x.modelInfo?.model);
const eligible = (account, now = Date.now()) => !(Date.parse(account[FIELD]) > now);

// Recognize provider content, reasoning, tools or terminal output; never pings,
// HTTP headers, role-only chunks, usage-only packets or signature-only parts.
function meaningful(text, sse) {
  const packets = sse ? text.split(/\r?\n\r?\n/).slice(0, -1).map(frame =>
    frame.split(/\r?\n/).filter(l => l.startsWith('data:')).map(l => l.slice(5).trim()).join('\n')) : [text];
  for (const packet of packets) {
    if (packet === '[DONE]') return true;
    let value;
    try { value = JSON.parse(packet); } catch { continue; }
    value = value.response || value;
    if (value.error) return true;
    if (value.candidates?.some(c => c.finishReason || c.content?.parts?.some(p =>
      (typeof p.text === 'string' && p.text.length) || p.functionCall || p.inlineData?.data))) return true;
  }
  return false;
}

async function execute(executor, args) {
  const state = context.getStore();
  if (!state) return executor.execute(args);
  const controller = new AbortController();
  state.controller = controller;
  const signal = AbortSignal.any([controller.signal, args.signal, state.signal].filter(Boolean));
  let timer, reader;
  const failure = new Promise((_, reject) => {
    const cancel = () => reject(Object.assign(new Error('Request cancelled'), { name: 'AbortError' }));
    state.cancel = cancel;
    signal.addEventListener('abort', cancel, { once: true });
    if (signal.aborted) cancel();
    timer = setTimeout(() => {
      if (state.signal?.aborted || args.signal?.aborted) return cancel();
      state.timedOut = true;
      reject(new Error('JOHN_ACCOUNT_FIRST_RESPONSE_TIMEOUT'));
      controller.abort();
      reader?.cancel().catch(() => {});
    }, Math.max(0, state.deadline - Date.now()));
  });
  try {
    const result = await Promise.race([executor.execute({ ...args, signal }), failure]);
    if (!result.response.ok || !result.response.body) return result;
    reader = result.response.body.getReader();
    const chunks = [], decoder = new TextDecoder();
    let text = '', size = 0;
    const sse = (result.response.headers.get('content-type') || '').includes('text/event-stream');
    let pending = '', terminal = !sse;
    const observe = value => {
      if (!sse) return;
      pending += value;
      const frames = pending.split(/\r?\n\r?\n/);
      pending = frames.pop();
      for (const frame of frames) {
        const data = frame.split(/\r?\n/).filter(l => l.startsWith('data:')).map(l => l.slice(5).trim()).join('\n');
        if (data === '[DONE]') { terminal = true; continue; }
        let packet;
        try { packet = JSON.parse(data); } catch { continue; }
        packet = packet.response || packet;
        if (packet.error) state.partialFailure = true;
        if (packet.candidates?.some(c => c.finishReason)) terminal = true;
      }
      if (pending.length > 1024 * 1024) throw new Error('JOHN_ACCOUNT_FRAME_LIMIT');
    };
    while (true) {
      const item = await Promise.race([reader.read(), failure]);
      if (item.done) throw new Error('JOHN_ACCOUNT_EMPTY_RESPONSE');
      chunks.push(item.value);
      size += item.value.byteLength;
      const decoded = decoder.decode(item.value, { stream: true });
      text += decoded;
      observe(decoded);
      if (meaningful(text, sse)) break;
      // Bound precommit buffering. Fail closed rather than expose/retry unknown data.
      if (size > 1024 * 1024) throw new Error('JOHN_ACCOUNT_PREFLIGHT_LIMIT');
    }
    const body = new ReadableStream({
      async pull(out) {
        if (chunks.length) return out.enqueue(chunks.shift());
        try {
          const item = await reader.read();
          if (item.done) {
            if (!terminal) state.partialFailure = true;
            out.close();
          } else {
            observe(decoder.decode(item.value, { stream: true }));
            if (state.partialFailure) throw new Error('JOHN_ACCOUNT_PARTIAL_PROVIDER_ERROR');
            out.enqueue(item.value);
          }
        } catch (error) { state.partialFailure = true; out.error(error); }
      },
      cancel(reason) { controller.abort(); return reader.cancel(reason); }
    });
    return { ...result, response: new Response(body, { status: result.response.status, headers: result.response.headers }) };
  } catch (error) {
    controller.abort();
    reader?.cancel().catch(() => {});
    throw error;
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', state.cancel);
  }
}

async function run(core, args, signal, store, options = {}) {
  if (!enabled(args)) return core(args);
  const state = { signal, deadline: Date.now() + (options.timeoutMs ?? TIMEOUT_MS) };
  const result = await context.run(state, () => core(args));
  if (signal?.aborted) return { success: false, status: 499,
    response: new Response('Request cancelled', { status: 499 }), johnCancelled: true };
  if (state.timedOut) {
    // Dedicated account field is merged by existing transactional connection store.
    // Native success/quota/auth lock cleanup never touches this field.
    await store.updateProviderConnection(args.connectionId,
      { [FIELD]: new Date(Date.now() + COOLDOWN_MS).toISOString() });
    return { success: false, status: 504, error: 'Account first response timed out', johnSlow: true };
  }
  if (result.success && result.response?.body && args.body.stream !== false) {
    const reader = result.response.body.getReader();
    result.response = new Response(new ReadableStream({
      async pull(out) {
        try {
          const item = await reader.read();
          if (!item.done) return out.enqueue(item.value);
          if (state.partialFailure) out.enqueue(new TextEncoder().encode(
            'data: {"error":{"code":"john_partial_upstream_failure","message":"Upstream failed after partial output; not retried"}}\n\ndata: [DONE]\n\n'));
          out.close();
        } catch (error) {
          out.enqueue(new TextEncoder().encode(
            'data: {"error":{"code":"john_partial_upstream_failure","message":"Upstream failed after partial output; not retried"}}\n\ndata: [DONE]\n\n'));
          out.close();
        }
      },
      cancel(reason) { state.controller?.abort(); return reader.cancel(reason); }
    }), { status: result.response.status, headers: result.response.headers });
  }
  return result;
}
module.exports = { run, execute, eligible, meaningful, FIELD, TIMEOUT_MS, COOLDOWN_MS };
