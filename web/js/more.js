import { html, useState, useEffect } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { del, put, get } from '/js/api.js?v=__V__';
import { useApp, Confirm } from '/js/parts.js?v=__V__';

export function More() {
  const app = useApp();
  const st = app.state;
  const [me, setMe] = useState(null);
  const [email, setEmail] = useState('');
  useEffect(() => { get('/api/me').then(setMe).catch(() => setMe({ owners: [] })); }, []);
  async function resetCache() {
    try { const regs = await navigator.serviceWorker?.getRegistrations?.() || []; await Promise.all(regs.map((r) => r.unregister())); const keys = await caches.keys(); await Promise.all(keys.map((k) => caches.delete(k))); } catch (e) { /* ignore */ }
    location.reload();
  }
  async function abandon() { try { await del('/api/tournament'); await app.refresh(); app.toast('Bracket deleted'); } catch (e) { app.toast(e.message, true); } }
  async function setMode(mode) { try { await put('/api/settings', { mode }); await app.refresh(); } catch (e) { app.toast(e.message, true); } }
  // Signing out must also forget what this browser saved for offline use: the last state, the shave list.
  async function forget() { try { const keys = await caches.keys(); await Promise.all(keys.map((k) => caches.delete(k))); } catch (e) { /* ignore */ } }
  async function signOut(e) {
    e.preventDefault(); const form = e.target;
    await forget();
    form.submit();
  }
  async function addOwner() {
    const e = email.trim().toLowerCase();
    if (!e.includes('@')) { app.toast('That doesn’t look like an email address.', true); return; }
    try { await put('/api/settings', { owners: [...(me?.owners || []).filter((x) => x.includes('@')), e] }); setMe(await get('/api/me')); setEmail(''); app.toast('Login added'); }
    catch (err) { app.toast(err.message, true); }
  }
  const inProgress = st.tournament && !st.tournament.completed_at;
  const modeName = st.mode === 'direct' ? 'Straight to the bracket' : 'Sampler first';
  return html`<div class="topbar"><h1>More</h1></div>
    <div class="card"><h2 style="font-size:17px">Export</h2><p class="muted small">Everything, any time.</p>
      <div class="row"><a class="btn" href="/api/export.csv" download>Shaves CSV</a><a class="btn" href="/api/export.json" download>Full JSON</a></div></div>
    <div class="card"><h2 style="font-size:17px">How prompts work</h2>
      <p class="muted small">Skin checks appear ${st.config.irritation_delay_h} hours after a shave, on the next open. “Later” keeps them quiet for ${st.config.reprompt_gap_h} hours; the badge on Today always lists what is waiting.
      In the bracket, you pick each winner after the second blade’s skin check, or 12 hours after that shave.</p></div>
    <div class="card"><h2 style="font-size:17px">Mode: ${modeName}</h2>
      <p class="muted small">${st.mode === 'direct' ? 'Every blade enters the bracket, seeded by you.' : 'Try every blade once, slot each into a ranking, then a Sweet Sixteen.'}</p>
      ${!inProgress ? html`<button class="btn" onClick=${() => setMode(st.mode === 'direct' ? 'sampler' : 'direct')}>Switch to ${st.mode === 'direct' ? 'Sampler first' : 'Straight to the bracket'}</button>` : null}</div>
    ${me?.auth === 'password' ? html`<div class="card"><h2 style="font-size:17px">Signed in</h2>
      <p class="muted small">Signed in as ${(me.identity || '').replace(/@local$/, '')}. Logins are made and removed on the server with <code>scripts/manage_logins.py</code>.</p>
      <form method="post" action="/api/logout" onSubmit=${signOut}><button class="btn" type="submit">Sign out</button></form></div>` : null}
    ${me?.auth === 'access' ? html`<div class="card"><h2 style="font-size:17px">Logins</h2>
      <p class="muted small">Signed in as ${me?.identity || '…'}. These logins can use Keen: ${(me?.owners || []).join(', ') || '…'}. Add another address you sign in with:</p>
      <div class="row"><input type="email" aria-label="Email address" placeholder="name@example.com" value=${email} onInput=${(e) => setEmail(e.target.value)} /><button class="btn" style="width:auto" onClick=${addOwner}>Add</button></div></div>` : null}
    ${inProgress ? html`<div class="card"><h2 style="font-size:17px">Start over</h2><p class="muted small">Deletes the bracket and its results. Shaves are kept.</p>
      <${Confirm} danger text="Delete the whole bracket? Shaves are kept, results are lost." label="Delete bracket" onYes=${abandon}>Delete bracket<//></div>` : null}
    <div class="card flat"><p class="muted small">Keen build ${window.KEEN_V}</p><button class="btn ghost" onClick=${resetCache}>Reset app cache</button></div>`;
}
