// JSON client. Failures are never silent, and an expired sign-in fixes itself: the app's own session
// (a 401 from the server) or a Cloudflare Access login (signedOut / wantSignIn below).
const V = window.KEEN_V || 'dev';
const num = (k) => { try { return Number(sessionStorage.getItem(k)) || 0; } catch { return 0; } };
const put_ = (k, v) => { try { sessionStorage.setItem(k, String(v)); } catch { /* private mode */ } };
const REAUTH_KEY = 'keen.reauth.v1', RETURN_KEY = 'keen.return.v1';
let lastReauth = num(REAUTH_KEY), lastCheck = 0;
export const SIGNED_OUT_MSG = 'Your sign-in expired.';

// A reload must never throw away something half done: typing, or any open sheet (a shave being rated,
// a seeding order being dragged, a winner being picked).
const busy = () => {
  const a = document.activeElement;
  return (!!a && (a.tagName === 'INPUT' || a.tagName === 'TEXTAREA' || a.isContentEditable)) || !!document.querySelector?.('[role=dialog]');
};

// --- Cloudflare Access login expired (KEEN_AUTH=access) ----------------------------------------------
// Access answers a signed-out request at the edge with a 302 to its login page. A background fetch cannot
// follow that (cross-origin, no CORS), so it throws exactly like a dead network, and the request never
// reaches Keen, so Keen's own 401 never happens. An app left open past the session length would fail
// quietly until force-quit. This probe tells the two apart: HEAD skips the service worker (it only
// handles GETs) and redirect: 'manual' turns the redirect into an 'opaqueredirect' response. With the
// app's own sign-in the server answers 401 itself and this probe just says "no".
async function signedOut() {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), 8000);
  try { return (await fetch('/healthz', { method: 'HEAD', redirect: 'manual', cache: 'no-store', signal: ctl.signal })).type === 'opaqueredirect'; }
  catch { return false; }
  finally { clearTimeout(timer); }
}

// A full navigation is what gets the person signed in again: Cloudflare usually does it without asking
// anything, and the app's own sign-in sends the browser to /login. The login round trip can drop the #/screen part of the address, so remember it for restoreRoute().
export function signIn() {
  lastReauth = Date.now();
  put_(REAUTH_KEY, lastReauth);
  put_(RETURN_KEY, JSON.stringify({ hash: location.hash, t: lastReauth }));
  location.reload();
}

// Reload by itself only when nothing can be lost: a read, nothing half done, and not twice in a minute
// (a login that fails must not loop). Otherwise the app shows a "Sign in" button (app.js listens).
function wantSignIn(method) {
  if (method === 'GET' && !busy() && Date.now() - lastReauth > 60000) signIn();
  else dispatchEvent(new CustomEvent('keen:signedout'));
}

// Called once at start-up: back to the screen the person was on before signIn(), if the address lost it.
export function restoreRoute() {
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(RETURN_KEY) || 'null'); sessionStorage.removeItem(RETURN_KEY); } catch { /* ignore */ }
  if (saved?.hash && Date.now() - saved.t < 600000 && (!location.hash || location.hash === '#/')) location.hash = saved.hash;
}

// Called at start-up and whenever the app comes back to the foreground. Keen needs this more than most:
// its service worker answers /api/state from the saved copy when the network fails, so an expired login
// would otherwise look like a working app until the first write.
export async function checkSignIn() {
  if (navigator.onLine === false || Date.now() - lastCheck < 60000) return;
  lastCheck = Date.now();
  if (await signedOut()) wantSignIn('GET');
}

export async function api(path, opts = {}) {
  const method = opts.method || (opts.body ? 'POST' : 'GET');
  const saved = method === 'GET' ? '' : ' Nothing was saved.';
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), opts.timeout || 30000);
  try {
    let r;
    try {
      r = await fetch(path, {
        method, headers: opts.body ? { 'Content-Type': 'application/json' } : {},
        body: opts.body ? JSON.stringify(opts.body) : undefined,
        signal: ctrl.signal, credentials: 'same-origin',
      });
    } catch (e) {
      if (e.name === 'AbortError') throw new Error('Timed out. Check your connection.' + saved);
      if (navigator.onLine === false) throw new Error('You’re offline.' + saved);
      if (await signedOut()) { wantSignIn(method); const err = new Error(SIGNED_OUT_MSG + saved); err.signedOut = true; throw err; }
      throw new Error('Couldn’t reach Keen.' + saved);
    }
    // Keen's own gate said no (no session, or a token it rejects), or a login page came back where JSON was expected.
    const ct = r.headers.get('content-type') || '';
    if (r.status === 401 || (r.ok && !ct.includes('json') && r.status !== 204)) {
      wantSignIn(method); const err = new Error(SIGNED_OUT_MSG + saved); err.signedOut = true; throw err;
    }
    if (!r.ok) {
      let msg = 'Something went wrong.';
      try { const d = (await r.json()).detail; if (typeof d === 'string') msg = d; } catch { /* keep generic */ }
      throw new Error(msg + (r.status === 503 ? saved : ''));
    }
    return r.status === 204 ? null : r.json();
  } finally { clearTimeout(timer); }
}
export const get = (p) => api(p);
export const post = (p, body = {}) => api(p, { method: 'POST', body });
export const patch = (p, body) => api(p, { method: 'PATCH', body });
export const put = (p, body) => api(p, { method: 'PUT', body });
export const del = (p) => api(p, { method: 'DELETE' });
export const uuid = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now() + '-' + Math.random().toString(16).slice(2));
