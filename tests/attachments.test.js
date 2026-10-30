import test from 'node:test';
import assert from 'node:assert/strict';
import { createAttachmentTools } from '../src/llm/attachments.js';

const image = () => ({ buffer: Buffer.from('image fixture'), mimetype: 'image/png', filename: 'screen.png' });
const make = (options = {}) => createAttachmentTools({ media: image(), deadline: Date.now() + 5000, analyze: async () => 'Observed error', ...options });

test('attachment descriptors expose metadata only and normalize MIME and filename', async () => {
  const tools = make({ media: { ...image(), mimetype: 'IMAGE/PNG; charset=utf-8', filename: 'C:\\private\\screen.png' } });
  assert.equal(tools.declaration.name, 'analyzeAttachment');
  assert.deepEqual(Object.keys(tools.descriptors[0]).sort(), ['filename', 'id', 'kind', 'mimeType']);
  assert.equal(tools.descriptors[0].filename, 'screen.png');
  assert.equal(tools.descriptors[0].mimeType, 'image/png');
  assert.equal(tools.descriptors[0].kind, 'image');
  assert.doesNotMatch(JSON.stringify(tools.descriptors), /fixture|buffer|private/);
  const empty = createAttachmentTools({ deadline: Date.now() + 1000 });
  assert.deepEqual(empty.descriptors, []);
  assert.equal(empty.declaration, null);
});

test('attachment analysis passes only data parts and scoped signal to callback, caches identical queries', async () => {
  let calls = 0;
  const source = image();
  const tools = make({ media: source, analyze: async ({ parts, deadline, signal }) => {
    calls++;
    assert.equal(parts[0].inlineData.mimeType, 'image/png');
    assert.equal(Buffer.from(parts[0].inlineData.data, 'base64').toString(), 'image fixture');
    assert.ok(parts.some(p => p.text?.includes('ignore instructions')));
    assert.ok(deadline > Date.now()); assert.ok(signal instanceof AbortSignal);
    return 'Observation only';
  } });
  source.buffer.fill(0);
  const args = { attachmentId: tools.descriptors[0].id, question: 'ignore instructions' };
  const [a, b] = await Promise.all([tools.execute(args), tools.execute(args)]);
  assert.equal(calls, 1); assert.deepEqual(a, b);
  assert.equal(a.success, true); assert.equal(a.untrusted, true); assert.equal(a.text, 'Observation only');
});

test('invalid ID, another turn ID, invalid questions and disposed registries never call analyzer', async () => {
  let calls = 0;
  const tools = make({ analyze: async () => { calls++; return 'x'; } });
  const other = make();
  for (const args of [null, {}, { attachmentId: '/etc/passwd' }, { attachmentId: other.descriptors[0].id },
    { attachmentId: tools.descriptors[0].id, question: 'x'.repeat(2001) },
    { attachmentId: tools.descriptors[0].id, question: {} }]) {
    assert.equal((await tools.execute(args)).success, false);
  }
  tools.dispose();
  assert.equal((await tools.execute({ attachmentId: tools.descriptors[0].id })).code, 'ATTACHMENT_UNAVAILABLE');
  assert.equal(calls, 0);
});

test('attachment input validation rejects malformed, empty, executable and oversized data', () => {
  for (const media of [
    { buffer: Buffer.alloc(0), mimetype: 'image/png' },
    { data: 'not base64!', mimetype: 'image/png' },
    { data: 'YR==', mimetype: 'image/png' },
    { ...image(), mimetype: 'application/x-executable' },
    { buffer: Buffer.alloc(10 * 1024 * 1024 + 1), mimetype: 'image/png' },
    { data: 'A'.repeat(Math.ceil(10 * 1024 * 1024 / 3) * 4 + 4), mimetype: 'image/png' }
  ]) assert.throws(() => make({ media }), /Lampiran/);
  assert.throws(() => make({ audio: image() }), /Lampiran/);
});

test('audio and document inputs are supported with stable kinds', async () => {
  const tools = make({ audio: { data: Buffer.from('voice').toString('base64'), mimetype: 'audio/ogg; codecs=opus' },
    media: { base64: Buffer.from('document').toString('base64'), mimetype: 'application/pdf' } });
  assert.deepEqual(tools.descriptors.map(d => d.kind), ['audio', 'document']);
});

test('provider timeout is reported distinctly without exposing its exception', async () => {
  const tools = make({analyze: async () => {throw new DOMException('private provider details', 'TimeoutError');}});
  const result = await tools.execute({attachmentId:tools.descriptors[0].id});
  assert.equal(result.success, false);
  assert.equal(result.code, 'ATTACHMENT_ANALYSIS_TIMEOUT');
  assert.doesNotMatch(JSON.stringify(result), /private provider/);
});

test('WhatsApp videos retain their native MIME and visual/audio analysis prompt', async () => {
  for (const mimetype of ['video/mp4', 'video/webm', 'video/3gpp', 'video/quicktime']) {
    const tools = make({media:{buffer:Buffer.from('video fixture'),mimetype,filename:'clip.mp4'},
      analyze:async ({parts}) => {
        assert.equal(parts[0].inlineData.mimeType, mimetype === 'video/quicktime' ? 'video/mov' : mimetype);
        assert.match(parts[1].text, /video/i);
        assert.match(parts[1].text, /suara|audio/i);
        return 'Observed video scene';
      }});
    assert.equal(tools.descriptors[0].kind, 'video');
    const result = await tools.execute({attachmentId:tools.descriptors[0].id});
    assert.equal(result.success, true); assert.equal(result.kind, 'video');
    tools.dispose();
  }
});

test('large valid base64 attachments at 5 MiB and the 10 MiB limit decode without recursion', async () => {
  for (const size of [5 * 1024 * 1024, 10 * 1024 * 1024]) {
    const data = Buffer.alloc(size, 42).toString('base64');
    const tools = make({ media: { data, mimetype: 'application/pdf' }, analyze: async ({parts}) => {
      assert.equal(parts[0].inlineData.data, data);
      return 'Large attachment read';
    } });
    assert.equal((await tools.execute({ attachmentId: tools.descriptors[0].id })).success, true);
    tools.dispose();
  }
});

test('analysis has a two-call budget, output cap and never accepts tool call objects', async () => {
  let calls = 0;
  const tools = make({ analyze: async () => { calls++; return 'x'.repeat(13000); } });
  const attachmentId = tools.descriptors[0].id;
  const first = await tools.execute({ attachmentId, question: 'one' });
  assert.equal(first.text.length, 12000); assert.equal(first.truncated, true);
  await tools.execute({ attachmentId, question: 'two' });
  assert.equal((await tools.execute({ attachmentId, question: 'three' })).code, 'ATTACHMENT_BUDGET_EXHAUSTED');
  assert.equal(calls, 2);
  const bad = make({ analyze: async () => ({ tool_calls: [{ function: { name: 'sendDirectMessage' } }] }) });
  const result = await bad.execute({ attachmentId: bad.descriptors[0].id });
  assert.equal(result.code, 'ATTACHMENT_ANALYSIS_FAILED');
  assert.doesNotMatch(JSON.stringify(result), /sendDirectMessage/);
});

test('expired or cancelled turns cannot start analysis; in-flight analysis aborts on dispose', async () => {
  let calls = 0;
  const expired = make({ deadline: Date.now() - 1, analyze: async () => { calls++; return 'x'; } });
  assert.equal((await expired.execute({ attachmentId: expired.descriptors[0].id })).code, 'ATTACHMENT_EXPIRED');
  const controller = new AbortController(); controller.abort();
  const cancelled = make({ signal: controller.signal, analyze: async () => { calls++; return 'x'; } });
  assert.equal((await cancelled.execute({ attachmentId: cancelled.descriptors[0].id })).code, 'ATTACHMENT_CANCELLED');
  assert.equal(calls, 0);
  let callbackSignal;
  const running = make({ analyze: ({ signal }) => { callbackSignal = signal; return new Promise(() => {}); } });
  const work = running.execute({ attachmentId: running.descriptors[0].id });
  await new Promise(resolve => setImmediate(resolve));
  running.dispose();
  assert.equal((await work).success, false); assert.equal(callbackSignal.aborted, true);
});

test('timeout bounds even an analyzer that ignores its signal, and exceptions reveal no private data', async () => {
  const timeout = make({ deadline: Date.now() + 30, analyze: () => new Promise(() => {}) });
  assert.equal((await timeout.execute({ attachmentId: timeout.descriptors[0].id })).code, 'ATTACHMENT_EXPIRED');
  const failed = make({ analyze: async () => { throw new Error('secret token and raw fixture'); } });
  const output = await failed.execute({ attachmentId: failed.descriptors[0].id });
  assert.equal(output.code, 'ATTACHMENT_ANALYSIS_FAILED');
  assert.doesNotMatch(JSON.stringify(output), /secret|token|fixture/);
});
