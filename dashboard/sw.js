// Network first: a deploy must reach the owner on the next load. The cache is only for offline use.
const CACHE_NAME = 'john-shell-v2';
const STATIC_ASSETS = [
  '/dashboard/style.css',
  '/dashboard/app.js',
  '/dashboard/view-model.js',
  '/dashboard/portrait.js',
  '/dashboard/assets/ChineseRocks.ttf',
  '/dashboard/assets/JetBrainsMono-Regular.ttf',
  '/dashboard/assets/john-mustard-source.png'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(cache => cache.addAll(STATIC_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(key => key !== CACHE_NAME).map(key => caches.delete(key)))
    )
  );
  self.clients.claim();
});

self.addEventListener('fetch', event => {
  const { request } = event;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/dashboard/api/')) return;
  if (request.mode === 'navigate' || (request.headers.get('accept') || '').includes('text/html')) return;
  if (!STATIC_ASSETS.includes(url.pathname)) return;

  event.respondWith((async () => {
    try {
      const response = await fetch(request);
      if (response.ok) {
        const copy = response.clone();
        event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.put(request, copy)));
      }
      return response;
    } catch (error) {
      const cached = await caches.match(request);
      if (cached) return cached;
      throw error;
    }
  })());
});
