import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { randomUUID } from 'node:crypto';
import { Storage, OWNER_PHONE, isOwner } from '../src/db.js';
import { parseIncoming, setBotNumber } from '../src/waha.js';
import { executeTool } from '../src/llm/tools.js';
import { executeFastCommand, parseFastCommand } from '../src/commands.js';
import { ChatQueue } from '../src/queue.js';
import { ingestVaultFile } from '../src/vault.js';
import { runHermesChat } from '../src/llm/hermes-chat.js';
import { processChat } from './helpers/hermes.js';

const alice = '6281111222233', bob = '6284444555566';
const groupA = '120363011111111@g.us', groupB = '120363022222222@g.us';
const openStore = t => { const store = new Storage(':memory:'); t.after(() => store.db.close()); return store; };
const deferred = () => { let resolve; const promise = new Promise(r => { resolve = r; }); return { promise, resolve }; };

test('Security: owner requires the exact account, never suffix or substring aliases', () => {
  assert.equal(isOwner(OWNER_PHONE + '@c.us'), true);
  assert.equal(isOwner(groupA, OWNER_PHONE), true);
  assert.equal(isOwner('629999' + OWNER_PHONE.slice(-4) + '@c.us'), false);
  assert.equal(isOwner('9' + (process.env.OWNER_LID || '228140156772422') + '9@lid'), false);
  assert.equal(isOwner(groupA, alice), false);
});

test('Security: display names cannot grant whitelist access or overwrite account mappings', t => {
  const store = openStore(t); setBotNumber('628999999999');
  store.addPerson({ name: 'Trusted Owner', phone: OWNER_PHONE });
  assert.equal(store.getPersonByIdentity(alice), null);
  const envelope = (from, extra = {}) => ({ event: 'message', transport: 'hermes', payload: {
    id: randomUUID(), from, participant: from, body: 'hello', pushName: 'Trusted Owner', ...extra
  } });
  assert.equal(parseIncoming(envelope(alice + '@c.us'), OWNER_PHONE, store), null);
  const group = parseIncoming(envelope(groupA, { participant: alice + '@c.us', body: '@john hello' }), OWNER_PHONE, store);
  assert.equal(group.senderNumber, alice);
  assert.equal(isOwner(group.from, group.senderNumber), false);
  assert.equal(store.getLidMapping(alice), null);
  store.db.prepare('INSERT INTO lid_mappings (lid, phone, name, updated_at, verified) VALUES (?, ?, ?, ?, 0)').run('999991111111111', OWNER_PHONE, 'old alias', Date.now());
  assert.equal(parseIncoming(envelope('999991111111111@lid'), OWNER_PHONE, store), null);
});

test('Security: group batches retain each sender and preserve FIFO', async () => {
  const observed = [], done = deferred();
  const queue = new ChatQueue(async msg => { observed.push({ sender: msg.senderNumber, text: msg.body }); if (observed.length === 3) done.resolve(); }, 5);
  queue.enqueue({ from: groupA, senderNumber: OWNER_PHONE, body: 'owner first' });
  queue.enqueue({ from: groupA, senderNumber: alice, body: 'alice first' });
  queue.enqueue({ from: groupA, senderNumber: alice, body: 'alice second' });
  queue.enqueue({ from: groupA, senderNumber: OWNER_PHONE, body: 'owner last' });
  await done.promise;
  assert.deepEqual(observed, [
    { sender: OWNER_PHONE, text: 'owner first' },
    { sender: alice, text: 'alice first\nalice second' },
    { sender: OWNER_PHONE, text: 'owner last' }
  ]);
});

test('Security: another group sender and a follow-up photo cannot steer an active turn', async () => {
  const started = deferred(), release = deferred(), done = deferred(), observed = [];
  const queue = new ChatQueue(async msg => {
    observed.push(msg);
    if (observed.length === 1) { started.resolve(); await release.promise; assert.equal(msg.mailbox.length, 0); }
    if (observed.length === 3) done.resolve();
  }, 5);
  queue.enqueue({ from: groupA, senderNumber: OWNER_PHONE, body: 'first' });
  await started.promise;
  queue.enqueue({ from: groupA, senderNumber: alice, body: 'other person' });
  queue.enqueue({ from: groupA, senderNumber: OWNER_PHONE, body: 'photo', hasMedia: true, mediaUrl: 'photo-two' });
  release.resolve(); await done.promise;
  assert.equal(observed[1].senderNumber, alice);
  assert.equal(observed[2].mediaUrl, 'photo-two');
});

test('Security: photos arriving together remain separate, including after pending text', async () => {
  const observed = [], done = deferred();
  const queue = new ChatQueue(async msg => { observed.push(msg); if (observed.length === 3) done.resolve(); }, 5);
  queue.enqueue({ from: alice, body: 'caption before photo' });
  queue.enqueue({ from: alice, body: 'one', hasMedia: true, mediaUrl: 'one' });
  queue.enqueue({ from: alice, body: 'two', hasMedia: true, mediaUrl: 'two' });
  await done.promise;
  assert.deepEqual(observed.map(m => m.mediaUrl), [undefined, 'one', 'two']);
});

test('Security: settings, skills and server operations require owner DM', async t => {
  const store = openStore(t);
  store.saveSkill('existing', 'original', 'keep');
  const tools = ['saveSkill', 'updateSkill', 'deleteSkill', 'approveSkill', 'rejectSkill', 'rollbackSkill', 'proposeSkill', 'setDailyDigest', 'addPerson', 'updatePerson', 'deletePerson', 'executePython', 'manageRemoteServer'];
  for (const context of [{ chatId: alice, senderNumber: alice }, { chatId: groupA, senderNumber: OWNER_PHONE }]) {
    for (const name of tools) {
      const result = await executeTool(name, { name: 'existing', content: 'overwrite', promptTemplate: 'overwrite' }, { store, ...context });
      assert.ok(result.toolResult.error, `${name} must be denied`);
    }
    for (const command of ['#daily on', '#kontak add Someone 6281234', '#rollback existing', '#vps restart']) {
      const result = await executeFastCommand(parseFastCommand(command), { store, ...context, isOwner: context.senderNumber === OWNER_PHONE });
      assert.match(result, /owner|dinonaktifkan/);
    }
  }
  assert.equal(store.getSkill('existing').prompt_template, 'keep');
  const success = await executeTool('updateSkill', { name: 'existing', content: 'owner update' }, { store, chatId: OWNER_PHONE, senderNumber: OWNER_PHONE });
  assert.equal(success.toolResult.success, true);
  assert.equal(store.getSkill('existing').prompt_template, 'owner update');
});

test('Security: group notes never appear in personal memory or another group', async t => {
  const store = openStore(t);
  const ctx = { store, chatId: groupA, senderNumber: alice };
  await executeTool('saveNote', { key: 'meeting', content: 'group-only' }, ctx);
  await executeTool('appendNote', { key: 'meeting', addition: 'follow-up' }, ctx);
  assert.match(store.getNote(groupA, 'meeting').content, /follow-up/);
  assert.equal(store.getNote(alice, 'meeting'), null);
  assert.equal(store.getNote(groupB, 'meeting'), null);
  await executeTool('saveNote', { key: 'tone', content: 'group tone only' }, ctx);
  assert.equal(store.getNote(alice, 'tone'), null);
  await executeTool('deleteNote', { key: 'meeting' }, ctx);
  assert.equal(store.getNote(groupA, 'meeting'), null);
});

test('Security: group vault records and files are isolated from private and other group storage', async t => {
  const store = openStore(t);
  const saved = [];
  t.after(() => { for (const file of saved) fs.unlinkSync(file.filepath); });
  for (const ownerId of [groupA, groupB, alice]) saved.push(await ingestVaultFile(store, null, {
    ownerId, filename: `audit-${randomUUID()}.txt`, mimetype: 'text/plain', buffer: Buffer.from('evidence')
  }));
  assert.notEqual(path.dirname(saved[0].filepath), path.dirname(saved[1].filepath));
  assert.notEqual(path.dirname(saved[0].filepath), path.dirname(saved[2].filepath));
  assert.equal(store.getVaultFileById(saved[0].id).owner_id, groupA);
  assert.equal(store.hasFileAccess(saved[0].id, groupB), false);
  assert.equal(store.hasFileAccess(saved[0].id, alice), false);
  assert.equal(store.hasFileAccess(saved[2].id, groupA), false);
  assert.equal(store.hasFileAccess(saved[0].id, groupA), true);
  assert.equal(store.resolveVaultFile(String(saved[2].id), groupA), undefined);
  assert.deepEqual(store.listVaultFiles(groupA).map(f => f.id), [saved[0].id]);
  assert.deepEqual(store.searchVaultFiles('', null, groupB).map(f => f.id), [saved[1].id]);
  assert.equal(store.listVaultFiles(OWNER_PHONE).some(f => f.owner_id.endsWith('@g.us')), false);
});

test('Security: non-owner task filters cannot select another user private tasks', t => {
  const store = openStore(t);
  store.addPerson({ name: 'Audit Bob', phone: bob });
  const id = store.addTodo(bob, 'private task', Date.now() + 60_000, '', 'work', 'Audit Bob');
  assert.equal(store.getTodos(alice, false, 'Audit Bob').some(row => row.id === id), false);
  assert.equal(store.getTodosDue(alice, 1, 'Audit Bob').some(row => row.id === id), false);
  assert.equal(store.getTodoByRealId(id, groupA), undefined);
});

test('Security: external MCP connections are absent by default outside owner DM', async t => {
  const priorFetch = globalThis.fetch;
  const keys = ['HERMES_CHAT_URL', 'HERMES_CHAT_KEY', 'JOHN_CALLBACK_URL'];
  const prior = keys.map(k => process.env[k]);
  t.after(() => { globalThis.fetch = priorFetch; keys.forEach((k, i) => { if (prior[i] === undefined) delete process.env[k]; else process.env[k] = prior[i]; }); });
  process.env.HERMES_CHAT_URL = 'http://bridge.test'; process.env.HERMES_CHAT_KEY = 'test-only'; process.env.JOHN_CALLBACK_URL = 'http://john.test';
  let request;
  globalThis.fetch = async (url, options) => { request = JSON.parse(options.body); return new Response(JSON.stringify({ completed: true, final_response: 'ok' })); };
  const store = { getSetting() { throw new Error('External configuration must not be read for this turn'); } };
  await runHermesChat({ systemPrompt: 'safe', contents: [], execute() {}, provider() {}, allowTools: true, deadline: Date.now() + 10_000, store });
  assert.deepEqual(request.external_servers, []);
});

test('Security: native tool lease flags and telemetry are restricted to enabled owner DMs', async t => {
  const keys = ['HERMES_CHAT_URL', 'HERMES_CHAT_KEY', 'JOHN_CALLBACK_URL', 'HERMES_NATIVE_TOOLS_ENABLED'];
  const prior = keys.map(k => process.env[k]);
  t.after(() => keys.forEach((k, i) => prior[i] === undefined ? delete process.env[k] : process.env[k] = prior[i]));
  process.env.HERMES_CHAT_URL = 'http://bridge.test'; process.env.HERMES_CHAT_KEY = 'test-only';
  process.env.JOHN_CALLBACK_URL = 'http://john.test'; process.env.HERMES_NATIVE_TOOLS_ENABLED = 'true';
  let request;
  t.mock.method(globalThis, 'fetch', async (_url, options) => {
    request = JSON.parse(options.body);
    return Response.json({ completed: true, final_response: 'ok', external_tools: [
      { name: 'terminal', success: true, durationMs: 10 }, { name: 'shell', success: true, durationMs: 1 }
    ] });
  });
  const options = { systemPrompt: 'safe', contents: [], execute() {}, provider() {}, deadline: Date.now() + 10_000 };
  for (const [ownerDm, allowTools] of [[false, true], [true, false], [true, true]]) {
    const tools = [];
    await runHermesChat({ ...options, ownerDm, allowTools, onExternalTool: detail => tools.push(detail.name) });
    assert.equal(request.native_tools, ownerDm && allowTools);
    assert.deepEqual(tools, ownerDm && allowTools ? ['terminal'] : []);
  }
});

test('Security: group prompts exclude owner overrides, private skills, personal tone and other chat history', async t => {
  const store = openStore(t);
  store.setSetting('dashboard.prompt.active', 'OWNER_OVERRIDE_SECRET');
  store.saveSkill('private_skill', 'PRIVATE_SKILL_SECRET', 'private instructions');
  store.saveNote(alice, 'preferensi_komunikasi', 'PRIVATE_TONE_SECRET');
  store.saveChatMessage(alice, 'user', 'PRIVATE_HISTORY_SECRET');
  store.saveChatMessage(groupB, 'user', 'OTHER_GROUP_SECRET');
  const original = globalThis.fetch;
  t.after(() => { globalThis.fetch = original; });
  const payloads = [];
  globalThis.fetch = async (url, options) => {
    if (options?.body) payloads.push(JSON.parse(options.body));
    return { ok: true, status: 200, json: async () => ({ candidates: [{ content: { parts: [{ text: 'Halo!' }] } }] }) };
  };
  await processChat({ execute: fn => fn('test-only') }, 'halo John', { store, chatId: groupA, senderNumber: alice, senderName: 'Group member', cascade: null });
  const sent = JSON.stringify(payloads);
  for (const marker of ['OWNER_OVERRIDE_SECRET', 'PRIVATE_SKILL_SECRET', 'PRIVATE_TONE_SECRET', 'PRIVATE_HISTORY_SECRET', 'OTHER_GROUP_SECRET']) assert.equal(sent.includes(marker), false, marker);
  assert.ok(sent.includes(alice));
});

test('Security: undo in a group cannot restore an ownerless or private vault file', t => {
  const store = openStore(t);
  const id = store.saveVaultFile({ ownerId: '', filename: 'legacy-private.txt', filepath: '', mimetype: 'text/plain', filesize: 0 });
  store.db.prepare('UPDATE vault_files SET deleted_at = ? WHERE id = ?').run(Date.now(), id);
  assert.equal(store.restoreLastDeleted(groupA), null);
  assert.notEqual(store.getVaultFileById(id).deleted_at, null);
});
