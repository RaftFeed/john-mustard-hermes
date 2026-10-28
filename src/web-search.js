import { isSafeUrlSync } from './llm/guards.js';

const MAX_RESULTS = 5;
const cleanResults = rows => (Array.isArray(rows) ? rows : []).filter(r => typeof r.url === 'string' && isSafeUrlSync(r.url))
  .slice(0, MAX_RESULTS).map(r => ({ title: String(r.title || '').slice(0, 300), url: r.url,
    content: String(r.content || r.snippet || '').slice(0, 2000) }));

function xmlText(value = '') {
  return value.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, '$1').replace(/<[^>]*>/g, '')
    .replace(/&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-f]+);/gi, (match, entity) => {
      const named = { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'" };
      if (named[entity]) return named[entity];
      const number = entity.startsWith('#x') ? parseInt(entity.slice(2), 16) : Number(entity.slice(1));
      return Number.isInteger(number) && number > 0 && number <= 0x10ffff ? String.fromCodePoint(number) : match;
    }).trim();
}

export function parseSearchFeed(xml) {
  return cleanResults([...xml.matchAll(/<item\b[^>]*>([\s\S]*?)<\/item>/gi)].map(([, item]) => {
    const tag = name => xmlText(new RegExp(`<${name}\\b[^>]*>([\\s\\S]*?)<\\/${name}>`, 'i').exec(item)?.[1]);
    return { title: tag('title'), url: tag('link'), content: tag('description') };
  }));
}

export async function searchInternet(query, { rotator, engine = 'google', deadline = Date.now() + 25_000 } = {}) {
  query = String(query || '').trim().slice(0, 1000);
  if (!query) return { error: 'Kata kunci pencarian wajib diisi.', code: 'SEARCH_QUERY' };
  const signal = () => AbortSignal.timeout(Math.max(1, Math.min(20_000, deadline - Date.now())));
  let fallbackFrom;
  if (engine !== 'web') {
    try {
      if (!rotator) throw new Error('Gateway unavailable');
      // This gateway endpoint invokes Gemini's built-in Google Search, not a separate search subscription.
      const data = await rotator.execute(async key => {
        const response = await fetch(`${(process.env.NINEROUTER_URL || 'http://localhost:20128').replace(/\/+$/, '')}/v1/search`, {
          method: 'POST', redirect: 'error', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${key}` },
          body: JSON.stringify({ provider: 'antigravity', query, max_results: MAX_RESULTS }), signal: signal()
        });
        if (!response.ok) {
          await response.body?.cancel();
          throw Object.assign(new Error('Google Search unavailable'), { status: response.status });
        }
        return response.json();
      });
      if (!Array.isArray(data.results) || data.errors?.length) throw new Error('Invalid search response');
      const results = cleanResults(data.results);
      // An answer without source results is not evidence that a search succeeded.
      return { query, provider: 'google', results, answer: results.length ? String(data.answer?.text || '').slice(0, 6000) : '' };
    } catch {
      fallbackFrom = 'google';
    }
  }
  try {
    if (Date.now() >= deadline) throw new Error('Search deadline exceeded');
    const response = await fetch(`https://www.bing.com/search?format=rss&q=${encodeURIComponent(query)}`, {
      redirect: 'error', signal: signal(), headers: { Accept: 'application/rss+xml, application/xml, text/xml' }
    });
    if (!response.ok) throw new Error('Web search unavailable');
    const xml = await response.text();
    if (!/<rss\b/i.test(xml) || xml.length > 2_000_000) throw new Error('Invalid search feed');
    return { query, provider: 'web', ...(fallbackFrom ? { fallbackFrom } : {}), results: parseSearchFeed(xml) };
  } catch {
    return { error: 'Pencarian internet gagal. Belum ada hasil yang bisa diverifikasi.', code: 'SEARCH_UNAVAILABLE', retryable: false };
  }
}
