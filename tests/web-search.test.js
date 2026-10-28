import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { searchInternet, parseSearchPage } from '../src/web-search.js';
import { executeTool } from '../src/llm/tools.js';
import { processChat } from '../src/llm/engine.js';
import { clearModelCooldowns } from '../src/llm/cascade.js';
import { parseSkillFromMarkdown } from '../src/skills_sync.js';

const searchPage = '<html><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fnodejs.org%2Fen%2Fabout%2Fprevious-releases&amp;rut=test">Node &amp; JavaScript</a><a class="result__snippet">Official <b>release</b> information</a></html>';
const rotator = { execute: f => f('search-test-key') };

test('Google search uses the gateway native grounding endpoint and preserves evidence', async t => {
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.match(url, /\/v1\/search$/);
    assert.equal(options.headers.Authorization, 'Bearer search-test-key');
    assert.deepEqual(JSON.parse(options.body), { provider: 'antigravity', query: 'Node.js', max_results: 5 });
    return Response.json({ results: [{ title: 'Node', url: 'https://nodejs.org', snippet: 'Official releases' }], answer: { text: 'Grounded summary' } });
  });
  const result = await searchInternet('Node.js', { rotator });
  assert.equal(result.provider, 'google');
  assert.equal(result.results[0].content, 'Official releases');
  assert.equal(result.answer, 'Grounded summary');
});

test('Independent search never calls Gemini or requires credentials and safely parses HTML', async t => {
  let calls = 0;
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls++;
    const target = new URL(url);
    assert.equal(target.hostname, 'html.duckduckgo.com');
    assert.equal(target.searchParams.get('q'), 'Node.js & releases');
    assert.equal(options.headers.Authorization, undefined);
    return new Response(searchPage);
  });
  const result = (await executeTool('searchWeb', { query: 'Node.js & releases' }, { chatId: '100@g.us', searchEngine: 'web' })).toolResult;
  assert.equal(result.provider, 'web');
  assert.equal(result.results[0].title, 'Node & JavaScript');
  assert.equal(result.results[0].content, 'Official release information');
  assert.equal(calls, 1);
});

test('Google failure falls back to independent search without leaking upstream content', async t => {
  const urls = [];
  t.mock.method(globalThis, 'fetch', async url => {
    urls.push(String(url));
    return String(url).endsWith('/v1/search') ? new Response('secret upstream body', { status: 503 }) : new Response(searchPage);
  });
  const result = await searchInternet('Node.js', { rotator });
  assert.equal(result.provider, 'web');
  assert.equal(result.fallbackFrom, 'google');
  assert.equal(urls.length, 2);
  assert.doesNotMatch(JSON.stringify(result), /secret upstream/);
});

test('Empty search results cannot be promoted to a grounded answer', async t => {
  t.mock.method(globalThis, 'fetch', async () => Response.json({ results: [], answer: { text: 'Unverified model claim' } }));
  const result = await searchInternet('unknown', { rotator });
  assert.deepEqual(result.results, []);
  assert.equal(result.answer, '');
});

test('Search page rejects unsafe source links and distinguishes empty results from a bot wall', async t => {
  assert.deepEqual(parseSearchPage('<html><a class="result__a" href="http://127.0.0.1/private">private</a><a class="result__a" href="javascript:alert(1)">bad</a></html>' ), []);
  let blocked = false;
  t.mock.method(globalThis, 'fetch', async () => new Response(blocked ? '<html>captcha</html>' : '<html><div class="no-results">No results</div></html>' ));
  assert.deepEqual((await searchInternet('test', { engine: 'web' })).results, []);
  blocked = true;
  assert.equal((await searchInternet('test', { engine: 'web' })).code, 'SEARCH_UNAVAILABLE');
});

for (const [model, failFirst] of [['gemini-search-test', false], ['oc/search-test', false], ['oc/search-test', true]]) {
  test(`Search routing follows the model actually used: ${model}, fallback=${failFirst}`, async t => {
    clearModelCooldowns();
    const prior = process.env.CHAT_ENGINE;
    process.env.CHAT_ENGINE = 'legacy';
    t.after(() => prior === undefined ? delete process.env.CHAT_ENGINE : process.env.CHAT_ENGINE = prior);
    let modelCalls = 0, googleCalls = 0, independentCalls = 0;
    t.mock.method(globalThis, 'fetch', async (url, options) => {
      if (String(url).includes('gemini-unavailable')) return new Response('unavailable', { status: 503 });
      if (String(url).endsWith('/v1/search')) { googleCalls++; return Response.json({ results: [{ title: 'Node', url: 'https://nodejs.org', content: 'Official' }] }); }
      if (String(url).includes('duckduckgo.com/html/')) { independentCalls++; return new Response(searchPage); }
      modelCalls++;
      const call = { name: 'searchWeb', args: { query: 'Node.js' } };
      return Response.json(model.startsWith('oc/') ? { choices: [{ message: modelCalls === 1
        ? { role: 'assistant', tool_calls: [{ id: 's1', type: 'function', function: { name: call.name, arguments: JSON.stringify(call.args) } }] }
        : { role: 'assistant', content: 'Hasil: https://nodejs.org' } }] }
        : { candidates: [{ content: { role: 'model', parts: modelCalls === 1 ? [{ functionCall: call }] : [{ text: 'Hasil: https://nodejs.org' }] } }] });
    });
    const reply = await processChat(rotator, 'Cari informasi Node.js?', { chatId: '100@g.us', cascade: failFirst ? ['gemini-unavailable', model] : [model] });
    assert.match(reply, /nodejs.org/);
    assert.equal(googleCalls, model.startsWith('gemini') ? 1 : 0);
    assert.equal(independentCalls, model.startsWith('oc/') ? 1 : 0);
  });
}

test('Internet search skill can be discovered by the bot and provides only available tools', () => {
  const skill = parseSkillFromMarkdown(fs.readFileSync(new URL('../skills/internet-search/SKILL.md', import.meta.url), 'utf8'), 'internet-search');
  assert.equal(skill.name, 'internet-search');
  assert.ok(skill.description);
  assert.match(skill.prompt_template, /searchWeb/);
  assert.match(skill.prompt_template, /readUrl/);
});
