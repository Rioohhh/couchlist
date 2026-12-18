// Minimale service worker: maakt installeren als app mogelijk. API-verkeer wordt nooit gecachet.
const SHELL = 'tracker-shell-v2';
self.addEventListener('install', e => { self.skipWaiting(); });
self.addEventListener('activate', e => { e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  if (u.pathname === '/' || u.pathname === '/app' || u.pathname.startsWith('/static/')) {
    e.respondWith(fetch(e.request).then(r => {
      const c = r.clone(); caches.open(SHELL).then(ch => ch.put(e.request, c)); return r;
    }).catch(() => caches.match(e.request)));
  }
});
