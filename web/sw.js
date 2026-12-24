// Keen service worker: precache the shell, network-first for shell + API, cache-behind for blade images.
const VERSION = 'keen-__V__';
const SHELL = [
  '/', '/styles.css?v=__V__', '/manifest.webmanifest?v=__V__',
  '/js/app.js?v=__V__', '/js/boot.js?v=__V__', '/js/api.js?v=__V__', '/js/util.js?v=__V__', '/js/home.js?v=__V__', '/js/log.js?v=__V__',
  '/js/blades.js?v=__V__', '/js/bracket.js?v=__V__', '/js/history.js?v=__V__', '/js/more.js?v=__V__', '/js/parts.js?v=__V__',
  '/vendor/htm-preact-standalone.module.js?v=__V__', '/vendor/sortable.min.js?v=__V__',
  '/icons/icon-192.png', '/icons/icon-512.png',
];
// Only the server's own answer for the address asked is ever saved. A response that was redirected is the
// sign-in page standing in for something else (the session ended), and must never be kept under that name.
const keepable = (r) => r.ok && r.type === 'basic' && !r.redirected;
// Signed out (a 401, or a page sent to the sign-in page): drop the saved private data.
// (A page load that is being redirected arrives here as an 'opaqueredirect': the app's own page never redirects
// while signed in.)
const signedOut = (r) => r.status === 401 || r.type === 'opaqueredirect' || (r.redirected && new URL(r.url).pathname === '/login');
const forgetPrivate = () => caches.delete('keen-api').catch(() => {});
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(VERSION).then((c) => Promise.all(SHELL.map((u) => fetch(u, { credentials: 'same-origin' }).then((r) => {
    if (!keepable(r)) throw new Error('not installable while signed out: ' + u);
    return c.put(u, r);
  })))).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  const KEEP = new Set([VERSION, 'keen-img', 'keen-api']);
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => !KEEP.has(k)).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
// Network first, but on a weak signal fall back to the saved copy after `ms` while the network keeps going
// (its answer still refreshes the cache for next time).
function raced(req, cacheName, ms) {
  // The page is saved under '/' alone: a link like /?x=1 must not leave a second copy that later lookups prefer.
  const key = cacheName === VERSION ? '/' : req;
  let out = false;
  const net = fetch(req).then((r) => {
    if (signedOut(r)) { out = true; return forgetPrivate().then(() => r); }
    if (keepable(r)) { const copy = r.clone(); caches.open(cacheName).then((c) => c.put(key, copy)).catch(() => {}); }
    return r;
  });
  // Once the server has said "signed out", the saved copy is no longer offered, however slow the answer was.
  const timer = new Promise((resolve) => setTimeout(() => resolve(out ? null : caches.match(req, { ignoreSearch: cacheName === VERSION })), ms));
  return Promise.race([net.catch(() => null), timer]).then((r) => r || net);
}
self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  // The sign-in page is never saved or served from here: it must always be the server's own answer.
  if (e.request.method !== 'GET' || url.origin !== location.origin || url.pathname === '/login') return;
  if (url.pathname === '/' || url.pathname === '/api/state') {
    e.respondWith(raced(e.request, url.pathname === '/' ? VERSION : 'keen-api', 4000).catch(() => caches.match(e.request, { ignoreSearch: true })));
    return;
  }
  if (url.pathname.startsWith('/api/')) {
    if (url.pathname.includes('/export')) return;
    e.respondWith(fetch(e.request).then((r) => {
      if (signedOut(r)) return forgetPrivate().then(() => r);
      if (keepable(r)) { const copy = r.clone(); caches.open('keen-api').then((c) => c.put(e.request, copy)).catch(() => {}); }
      return r;
    }).catch((err) => {
      // Only serve saved data when actually offline; a failed fetch while online is usually an expired
      // sign-in, and stale JSON would hide that from the page.
      if (navigator.onLine === false) return caches.match(e.request).then((hit) => hit || Promise.reject(err));
      throw err;
    }));
    return;
  }
  if (url.pathname.startsWith('/img/')) {
    e.respondWith(caches.match(e.request).then((hit) => hit || fetch(e.request).then((r) => {
      if (keepable(r)) { const copy = r.clone(); caches.open('keen-img').then((c) => c.put(e.request, copy)).catch(() => {}); }
      return r;
    })));
    return;
  }
  e.respondWith(fetch(e.request).then((r) => {
    if (keepable(r)) { const copy = r.clone(); caches.open(VERSION).then((c) => c.put(e.request, copy)).catch(() => {}); }
    return r;
  }).catch(() => caches.match(e.request, { ignoreSearch: true })));
});
