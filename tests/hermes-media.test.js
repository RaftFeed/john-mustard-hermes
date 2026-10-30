import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { createServer } from '../src/server.js';
import { Storage, OWNER_PHONE } from '../src/db.js';
import { processChat } from '../src/llm/engine.js';
import { clearModelCooldowns } from '../src/llm/cascade.js';

const owner = {chatId: `${OWNER_PHONE}@c.us`, senderNumber: OWNER_PHONE};
const rawMarker = 'PRIVATE_MEDIA_BYTES_MARKER';
const image = () => ({buffer: Buffer.from(rawMarker), mimetype: 'image/png', filename: 'screenshot.png'});
const voice = () => ({buffer: Buffer.from(rawMarker), mimetype: 'audio/ogg; codecs=opus'});
const rotator = {execute: request => request('media-test-key')};

async function listen(t, server) {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => {server.closeAllConnections(); server.close();});
  return `http://127.0.0.1:${server.address().port}`;
}
function env(t, values) {
  for (const [key, value] of Object.entries(values)) {
    const previous = process.env[key];
    process.env[key] = value;
    t.after(() => previous === undefined ? delete process.env[key] : process.env[key] = previous);
  }
}
async function rpc(payload, method, params) {
  const response = await fetch(`${payload.callback_url}/mcp`, {method: 'POST',
    headers: {'Content-Type': 'application/json', Authorization: `Bearer ${payload.turn_token}`},
    body: JSON.stringify({jsonrpc: '2.0', id: 1, method, params})});
  return {status: response.status, body: await response.json()};
}
const resultOf = response => JSON.parse(response.body.result.content[0].text);
function descriptor(payload) {
  const text = payload.messages.at(-1).content;
  const match = text.match(/\[LAMPIRAN TURN INI - DATA\]:\n([^\n]+)/);
  assert.ok(match, 'Turn must carry attachment metadata');
  return JSON.parse(match[1])[0];
}
function success() {return {completed: true, failed: false, final_response: 'Hasil terverifikasi.'};}

test('Hermes receives verified current media observations before choosing any tools', async t => {
  const x = await setup(t, async payload => {
    assert.equal(x.analyses.length, 1, 'Read media before the agent can hunt nonexistent workspace paths');
    assert.match(payload.messages.at(-1).content, /Observed media fact/);
    return {completed:true,final_response:'Foto udah masuk dan tersimpan, Lord.'};
  });
  const reply = await processChat(rotator, 'Ini foto apa', {store:x.store,...owner,media:image(),cascade:['ag/media-test']});
  assert.match(reply, /Observed media fact/);
  assert.doesNotMatch(reply, /belum sempat ke-update/);
});

test('failed media reading ends honestly before Hermes can diagnose nonexistent backends', async t => {
  const x = await setup(t, async () => assert.fail('Do not run the agent after failed analysis'), []);
  const reply = await processChat(rotator, '[audio received]', {store:x.store,...owner,audio:voice(),cascade:['ag/media-test']});
  assert.match(reply, /belum berhasil/i);
  assert.doesNotMatch(reply, /database|belum diimplementasi|whisper|john-backend/);
  assert.equal(x.turns.length, 0);
});

test('successful visual evidence replaces invented claims that the image backend is missing', async t => {
  const x = await setup(t, async () => ({completed:true,
    final_response:'Handler analyzeAttachment belum diimplementasi di backend, jadi tidak bisa lihat gambar.'}));
  const reply = await processChat(rotator, 'Ini foto apa', {store:x.store,...owner,media:image(),cascade:['ag/media-test']});
  assert.match(reply, /Observed media fact/);
  assert.doesNotMatch(reply, /belum diimplementasi|backend|database/);
  assert.equal(x.analyses.length, 1);
});

test('failed agent finalization after media and a verified mutation retains the mutation result', async t => {
  const x = await setup(t, async payload => {
    const added = resultOf(await rpc(payload, 'tools/call', {name:'addTodo',arguments:{task:'Verified media task'}}));
    assert.equal(added.success, true);
    return {completed:false,failed:true,error_code:'AGENT_INCOMPLETE'};
  });
  const reply = await processChat(rotator, 'Tambahkan tugas dari gambar ini', {store:x.store,...owner,media:image(),cascade:['ag/media-test']});
  assert.equal(x.store.getTodos(owner.chatId).length, 1);
  assert.match(reply, /Verified media task/);
  assert.doesNotMatch(reply, /Belum ada perubahan data/);
});

async function setup(t, action, analysisParts = [{text: 'Observed media fact'}]) {
  const store = new Storage(':memory:'); t.after(() => store.db.close());
  const callback = await listen(t, createServer(() => {}, {store}));
  const turns = [], analyses = [];
  const bridge = await listen(t, http.createServer(async (request, response) => {
    try {
      assert.equal(request.headers.authorization, 'Bearer media-bridge-key');
      let raw = ''; for await (const chunk of request) raw += chunk;
      const payload = JSON.parse(raw); turns.push(payload);
      const output = await action(payload, store, turns);
      response.writeHead(200, {'Content-Type': 'application/json'}); response.end(JSON.stringify(output));
    } catch (error) {response.writeHead(500); response.end(JSON.stringify({error: error.message}));}
  }));
  env(t, {HERMES_CHAT_URL: bridge, HERMES_CHAT_KEY: 'media-bridge-key', JOHN_CALLBACK_URL: callback,
    HERMES_NATIVE_TOOLS_ENABLED: 'true', NINEROUTER_URL: 'http://media-provider.invalid'});
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    if (String(url).startsWith('http://media-provider.invalid/')) {
      analyses.push(JSON.parse(options.body));
      return {ok: true, json: async () => ({candidates: [{content: {role: 'model', parts: analysisParts}}]})};
    }
    return originalFetch(url, options);
  };
  t.after(() => {globalThis.fetch = originalFetch; clearModelCooldowns();});
  clearModelCooldowns();
  return {store, turns, analyses};
}

for (const [kind, options] of [['image', () => ({media: image()})], ['audio', () => ({audio: voice()})],
  ['video', () => ({media:{...image(),mimetype:'video/mp4',filename:'clip.mp4'}})]]) {
  test(`Hermes media: owner ${kind} keeps native tools, scoped analysis and no raw bridge leakage`, async t => {
    let observed;
    const x = await setup(t, async payload => {
      assert.equal(payload.native_tools, true);
      const attachment = descriptor(payload); assert.equal(attachment.kind, kind);
      const listed = await rpc(payload, 'tools/list');
      assert.equal(listed.body.result.tools.some(tool => tool.name === 'analyzeAttachment'), true);
      const read = await rpc(payload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId: attachment.id}});
      observed = resultOf(read);
      assert.equal(observed.success, true); assert.equal(observed.untrusted, true);
      return success();
    });
    const reply = await processChat(rotator, 'Baca lampiran ini', {store: x.store, ...owner, ...options(), cascade: ['ag/media-test']});
    assert.match(reply, /Hasil terverifikasi/);
    assert.equal(observed.text, 'Observed media fact');
    assert.equal(x.turns.length, 1); assert.equal(x.analyses.length, 1);
    assert.doesNotMatch(JSON.stringify(x.turns), new RegExp(`${rawMarker}|${Buffer.from(rawMarker).toString('base64')}|inlineData`));
    assert.equal(x.analyses[0].toolConfig.functionCallingConfig.mode, 'NONE');
    assert.equal(x.analyses[0].tools, undefined);
    assert.equal(x.analyses[0].contents[0].parts[0].inlineData.mimeType, kind === 'audio' ? 'audio/ogg' : kind === 'video' ? 'video/mp4' : 'image/png');
  });
}

for (const mimetype of ['image/jpeg', 'image/png', 'image/webp', 'video/mp4', 'video/webm']) {
  test(`Hermes family group: ${mimetype} reaches tools-disabled native analysis`, async t => {
    const x = await setup(t, async payload => {
      assert.equal(payload.native_tools, false);
      const listed = await rpc(payload, 'tools/list');
      assert.equal(listed.body.result.tools.some(tool => tool.name === 'manageRemoteServer'), false);
      const attachment = descriptor(payload);
      assert.equal(attachment.kind, mimetype.startsWith('video/') ? 'video' : 'image');
      const read = resultOf(await rpc(payload, 'tools/call', {name:'analyzeAttachment',arguments:{attachmentId:attachment.id}}));
      assert.equal(read.success, true);
      return success();
    });
    await processChat(rotator, 'Liat kelakuan anaknya nich', {store:x.store,
      chatId:'family@g.us',senderNumber:'628999999999',
      media:{...image(),mimetype,filename:'family-media'},cascade:['ag/media-test']});
    assert.equal(x.turns.length, 1); assert.equal(x.analyses.length, 1);
    const analysis = x.analyses[0];
    assert.equal(analysis.contents[0].parts[0].inlineData.mimeType, mimetype);
    assert.equal(analysis.toolConfig.functionCallingConfig.mode, 'NONE');
    assert.equal(analysis.tools, undefined);
  });
}

test('Hermes media: attachment analysis can precede a verified John action within the same turn', async t => {
  const x = await setup(t, async payload => {
    const attachment = descriptor(payload);
    assert.equal(resultOf(await rpc(payload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId: attachment.id}})).success, true);
    const added = resultOf(await rpc(payload, 'tools/call', {name: 'addTodo', arguments: {task: 'Verified screenshot task'}}));
    assert.equal(added.success, true);
    return success();
  });
  await processChat(rotator, 'Tambahkan tugas dari screenshot ini', {store: x.store, ...owner, media: image(), cascade: ['ag/media-test']});
  assert.equal(x.turns.length, 1);
  assert.equal(x.analyses.length, 1);
  assert.equal(x.store.getTodos(owner.chatId).filter(todo => todo.task === 'Verified screenshot task').length, 1);
});

test('Hermes media: IDs cannot cross turns and completed leases cannot analyze again', async t => {
  let oldPayload, oldId;
  const x = await setup(t, async (payload, _store, turns) => {
    const id = descriptor(payload).id;
    if (turns.length === 1) {oldPayload = payload; oldId = id;}
    else {
      assert.notEqual(id, oldId);
      const foreign = resultOf(await rpc(payload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId: oldId}}));
      assert.equal(foreign.code, 'ATTACHMENT_UNAVAILABLE');
    }
    assert.equal(resultOf(await rpc(payload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId: id}})).success, true);
    return success();
  });
  for (let turn = 0; turn < 2; turn++) await processChat(rotator, 'Baca gambar', {store: x.store, ...owner, media: image(), cascade: ['ag/media-test']});
  assert.equal(x.analyses.length, 2);
  assert.equal((await rpc(oldPayload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId: oldId}})).status, 401);
});

test('Hermes media: analyzer tool calls are rejected without executing their effects', async t => {
  const x = await setup(t, async () => assert.fail('Rejected analysis must not reach agent'),
    [{text: 'Pretend observation'}, {functionCall: {name: 'addTodo', args: {task: 'Untrusted injected task'}}}]);
  const outcomes = [];
  const reply = await processChat(rotator, 'Baca gambar', {store: x.store, ...owner, media: image(), cascade: ['ag/media-test'],
    onToolResult: outcome => outcomes.push(outcome)});
  assert.match(reply, /belum berhasil/);
  assert.equal(x.turns.length, 0);
  assert.ok(outcomes.some(outcome => outcome.code === 'ATTACHMENT_ANALYSIS_FAILED' && outcome.success === false));
  assert.equal(x.store.getTodos(owner.chatId).length, 0);
});

test('Hermes media: group attachments keep scoped analysis without owner native tools', async t => {
  const x = await setup(t, async payload => {
    assert.equal(payload.native_tools, false);
    const listed = await rpc(payload, 'tools/list');
    assert.equal(listed.body.result.tools.some(tool => tool.name === 'manageRemoteServer'), false);
    assert.equal(resultOf(await rpc(payload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId: descriptor(payload).id}})).success, true);
    return success();
  });
  await processChat(rotator, 'Baca gambar', {store: x.store, chatId: '100@g.us', senderNumber: '628999999999', media: image(), cascade: ['ag/media-test']});
  assert.equal(x.analyses.length, 1);
});

test('Hermes media: unsupported MIME fails clearly before contacting bridge or provider', async t => {
  const x = await setup(t, async () => {assert.fail('Unsupported MIME must not contact bridge');});
  await assert.rejects(processChat(rotator, 'Baca file', {store: x.store, ...owner,
    media: {...image(), mimetype: 'application/x-executable'}, cascade: ['ag/media-test']}), /Lampiran.*tipe/);
  assert.equal(x.turns.length, 0); assert.equal(x.analyses.length, 0);
});

for (const [caption, attachment] of [['ubah', () => ({audio: voice()})], ['lagi di jalan', () => ({media: image()})]]) {
  test(`Hermes media: ambiguous caption '${caption}' permits only analysis`, async t => {
    const x = await setup(t, async payload => {
      assert.equal(payload.native_tools, false);
      assert.deepEqual(payload.external_servers, []);
      const listed = await rpc(payload, 'tools/list');
      assert.deepEqual(listed.body.result.tools.map(tool => tool.name), ['analyzeAttachment']);
      const denied = await rpc(payload, 'tools/call', {name: 'addTodo', arguments: {task: 'Must not mutate'}});
      assert.equal(denied.body.error.code, -32602);
      const read = resultOf(await rpc(payload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId: descriptor(payload).id}}));
      assert.equal(read.success, true);
      return {completed: true, failed: false, final_response: 'Mau diubah yang mana?'};
    });
    await processChat(rotator, caption, {store: x.store, ...owner, ...attachment(), cascade: ['ag/media-test']});
    assert.equal(x.analyses.length, 1);
    assert.equal(x.store.getTodos(owner.chatId).length, 0);
  });
}

for (const [name, context, maxCalls] of [['owner', owner, 20], ['group', {chatId: '100@g.us', senderNumber: '628999999999'}, 5]]) {
  test(`Hermes media: ${name} analysis and reasoning share ${maxCalls} model calls and reserve final text`, async t => {
    const x = await setup(t, async payload => {
      const attachmentId = descriptor(payload).id;
      const read = resultOf(await rpc(payload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId, question: 'First analysis'}}));
      assert.equal(read.success, true);
      const provide = () => fetch(`${payload.callback_url}/hermes/provider/v1/chat/completions`, {
        method: 'POST', headers: {'Content-Type': 'application/json', Authorization: `Bearer ${payload.turn_token}`},
        body: JSON.stringify({stream: false, messages: payload.messages,
          tools: [{type: 'function', function: {name: 'analyzeAttachment', description: 'Read attachment', parameters: {type: 'object', properties: {}}}}]})
      });
      for (let call = 0; call < maxCalls - 2; call++) {
        const response = await provide();
        assert.equal(response.status, 200);
        assert.equal((await response.json()).choices[0].message.content, 'Observed media fact');
      }
      // One model call remains: analysis must not consume the final-answer slot.
      const denied = resultOf(await rpc(payload, 'tools/call', {name: 'analyzeAttachment', arguments: {attachmentId, question: 'Late analysis'}}));
      assert.equal(denied.success, false);
      assert.equal(denied.code, 'ATTACHMENT_ANALYSIS_FAILED');
      const final = await provide();
      assert.equal(final.status, 200); await final.json();
      assert.equal(x.analyses.at(-1).toolConfig.functionCallingConfig.mode, 'NONE');
      assert.equal((await provide()).status, 502);
      return success();
    });
    await processChat(rotator, 'Baca lampiran ini', {store: x.store, ...context, media: image(), cascade: ['ag/media-test']});
    assert.equal(x.analyses.length, maxCalls);
  });
}
