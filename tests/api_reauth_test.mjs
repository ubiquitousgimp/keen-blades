// node tests/api_reauth_test.mjs — what api() does when the sign-in has ended: the app's own session (the
// server answers 401) or a Cloudflare Access login (the edge redirects, so the request never arrives).
import assert from 'node:assert/strict';

const store = () => { const m = new Map(); return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) }; };
const events = [];
let reloads = 0, online = true, active = null, sheetOpen = false, now = 1_000_000;
globalThis.window = { KEEN_V: 'test' };
globalThis.sessionStorage = store();
globalThis.location = { hash: '#/bracket', reload: () => { reloads++; } };
globalThis.document = { get activeElement() { return active; }, querySelector: (q) => (q === '[role=dialog]' && sheetOpen ? {} : null) };
Object.defineProperty(globalThis, 'navigator', { value: { get onLine() { return online; } }, configurable: true });
globalThis.dispatchEvent = (e) => { events.push(e.type); return true; };
globalThis.CustomEvent = class { constructor(type) { this.type = type; } };
Date.now = () => now;

// mode: 'signedout' = Access redirects everything; 'down' = nothing answers; '401' = the app's own gate says no; 'ok'.
let mode = 'ok'; const calls = [];
const json = (status, body, headers = {}) => ({ type: 'basic', status, ok: status < 300, headers: { get: (k) => ({ 'content-type': 'application/json', ...headers }[k.toLowerCase()] ?? null) }, json: async () => body });
globalThis.fetch = async (path, opts = {}) => {
  calls.push(`${opts.method || 'GET'} ${path}${opts.redirect === 'manual' ? ' (manual)' : ''}`);
  if (mode === 'down') throw new TypeError('Failed to fetch');
  if (mode === 'signedout') { if (opts.redirect === 'manual') return { type: 'opaqueredirect', status: 0, ok: false }; throw new TypeError('Failed to fetch'); }
  if (mode === '503') return json(503, { detail: 'Busy right now.' });
  if (mode === '401') return json(401, { detail: 'no identity: sign in at /login' });
  return json(200, { fine: true });
};
const { api, signIn, restoreRoute, checkSignIn } = await import('../web/js/api.js');
const fails = async (p, o) => { try { await api(p, o); } catch (e) { return e; } assert.fail('expected api() to throw'); };
const reset = () => { calls.length = 0; events.length = 0; reloads = 0; };

// 1. Signed in: nothing special.
assert.deepEqual(await api('/api/state'), { fine: true }); assert.equal(reloads, 0);

// 2. Signed out, reading, nothing half done: reload once so Cloudflare can sign the person back in.
reset(); mode = 'signedout';
let e = await fails('/api/state');
assert.equal(e.signedOut, true); assert.match(e.message, /^Your sign-in expired\.$/);
assert.equal(reloads, 1); assert.deepEqual(events, []);
assert.ok(calls.includes('HEAD /healthz (manual)'), 'probes with HEAD + redirect: manual');
assert.equal(JSON.parse(sessionStorage.getItem('keen.return.v1')).hash, '#/bracket', 'remembers the screen');

// 3. Still signed out seconds later: no reload loop, ask instead.
reset(); now += 5_000;
e = await fails('/api/state');
assert.equal(reloads, 0); assert.deepEqual(events, ['keen:signedout']);

// 4. Signed out with a sheet open (a shave being rated): never reload under it, ask instead.
reset(); now += 120_000; sheetOpen = true;
e = await fails('/api/seeding');
assert.equal(reloads, 0); assert.deepEqual(events, ['keen:signedout']);
sheetOpen = false;

// 5. Signed out while typing a note.
reset(); active = { tagName: 'TEXTAREA' };
await fails('/api/blades'); assert.equal(reloads, 0); assert.deepEqual(events, ['keen:signedout']);
active = null;

// 6. Signed out during a write: not retried, and the message says nothing was saved.
reset();
e = await fails('/api/shaves', { method: 'POST', body: { blade_id: 3 } });
assert.equal(reloads, 0); assert.deepEqual(events, ['keen:signedout']); assert.match(e.message, /sign-in expired\. Nothing was saved\./);

// 7. Tapping "Sign in" reloads even inside the one-minute guard.
reset(); signIn(); assert.equal(reloads, 1);

// 8. Server really unreachable: plain message, no reload, no prompt.
reset(); mode = 'down'; now += 120_000;
e = await fails('/api/state');
assert.equal(e.message, 'Couldn’t reach Keen.'); assert.equal(e.signedOut, undefined); assert.equal(reloads, 0); assert.deepEqual(events, []);
e = await fails('/api/shaves', { method: 'POST', body: {} }); assert.match(e.message, /Nothing was saved\.$/);

// 9. Offline: no probe at all.
reset(); online = false;
e = await fails('/api/state');
assert.equal(e.message, 'You’re offline.'); assert.equal(calls.length, 1);
online = true;

// 10. Keen's own 401 (password sign-in ended, or a token its gate rejects): same sign-in path. With the
// app's own sign-in, the reload is what lands the browser on /login.
reset(); mode = '401'; now += 120_000;
e = await fails('/api/state'); assert.equal(e.signedOut, true); assert.equal(reloads, 1);

// 11. A server error is shown as it is and never reloads the page.
reset(); mode = '503'; now += 120_000;
e = await fails('/api/state'); assert.equal(e.message, 'Busy right now.'); assert.equal(reloads, 0);
e = await fails('/api/shaves', { method: 'POST', body: {} }); assert.equal(reloads, 0); assert.match(e.message, /Nothing was saved\.$/);

// 12. Coming back to the app: one quiet check signs the person in before they touch anything.
reset(); mode = 'signedout'; now += 120_000;
await checkSignIn(); assert.equal(reloads, 1);
reset(); now += 30_000; await checkSignIn(); assert.equal(calls.length, 0, 'checks are spaced out');
reset(); mode = 'ok'; now += 3_600_000; await checkSignIn(); assert.equal(reloads, 0); assert.equal(calls.length, 1);

// 13. After the login round trip the app lands on "/", so go back to the remembered screen (once, if recent).
sessionStorage.setItem('keen.return.v1', JSON.stringify({ hash: '#/blade/12', t: now })); location.hash = '';
restoreRoute(); assert.equal(location.hash, '#/blade/12'); assert.equal(sessionStorage.getItem('keen.return.v1'), null);
sessionStorage.setItem('keen.return.v1', JSON.stringify({ hash: '#/history', t: now - 3_600_000 })); location.hash = '';
restoreRoute(); assert.equal(location.hash, '', 'a stale one is ignored');
sessionStorage.setItem('keen.return.v1', JSON.stringify({ hash: '#/history', t: now })); location.hash = '#/more';
restoreRoute(); assert.equal(location.hash, '#/more', 'never overrides a screen the URL already names');

console.log('api reauth: all checks passed');
