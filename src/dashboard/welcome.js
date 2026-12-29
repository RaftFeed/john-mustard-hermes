import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

// The Cloudflare tunnel opens exactly these names (docs/PUBLIC_DASHBOARD.md), so a new
// font keeps the old URL. A renamed route would be blocked in production only.
const publicFiles = new Map([
  ['/', ['welcome.html', 'text/html; charset=utf-8']],
  ['/welcome/style.css', ['welcome.css', 'text/css; charset=utf-8']],
  ['/welcome/JohnNarrow.ttf', ['assets/ChineseRocks.ttf', 'font/ttf']],
  ['/welcome/DMSans.ttf', ['assets/JetBrainsMono-Regular.ttf', 'font/ttf']],
  ['/welcome/icon.png', ['assets/john-mustard-source.png', 'image/png']],
]);
// Deliberately separate from dashboard routes: no sessions, APIs or user data here.
export function serveWelcome(req, res, url) {
  const file = publicFiles.get(url.pathname);
  if (!file || !['GET', 'HEAD'].includes(req.method)) return false;
  res.writeHead(200, {
    'Content-Type': file[1], 'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Content-Security-Policy': "default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
  });
  res.end(req.method === 'HEAD' ? undefined : fs.readFileSync(fileURLToPath(new URL('../../dashboard/' + file[0], import.meta.url))));
  return true;
}
