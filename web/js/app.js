import { html, render, useState, useEffect, useRef, useCallback } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { get, put, post, signIn, checkSignIn, restoreRoute, SIGNED_OUT_MSG } from '/js/api.js?v=__V__';
import { App } from '/js/parts.js?v=__V__';
import { Home } from '/js/home.js?v=__V__';
import { Blades, BladeDetail } from '/js/blades.js?v=__V__';
import { BracketTab } from '/js/bracket.js?v=__V__';
import { History } from '/js/history.js?v=__V__';
import { More } from '/js/more.js?v=__V__';
import { ShaveEditor } from '/js/log.js?v=__V__';

const TABS = [['home', 'Today', '🪒'], ['blades', 'Blades', '▦'], ['bracket', 'Bracket', '🏆'], ['history', 'History', '☰'], ['more', 'More', '⋯']];
const TITLES = { home: 'Today', blades: 'Blades', blade: 'Blade', bracket: 'Bracket', history: 'History', more: 'More' };
const route = () => (location.hash.replace(/^#\/?/, '') || 'home');

function Onboarding({ onPick }) {
  return html`<main class="screen">
    <div class="brand" style="margin-bottom:10px">Keen</div>
    <h1>Find your blade.</h1>
    <p class="muted">29 varieties, 240 blades, one razor. Two ways to run it; you can switch until the bracket is built.</p>
    <button class="card" style="width:100%;text-align:left" onClick=${() => onPick('direct')}>
      <b style="font-size:17px">Straight to the bracket <span class="chip score">Recommended</span></b>
      <p class="muted small" style="margin-top:6px">All 29 blades, seeded from community rankings (reorder them first). Single elimination: two shaves per matchup, you pick the winner. Every 5-pack lasts the distance. 56 shaves.</p></button>
    <button class="card" style="width:100%;text-align:left" onClick=${() => onPick('sampler')}>
      <b style="font-size:17px">Sampler first</b>
      <p class="muted small" style="margin-top:6px">Shave every blade once and rate it, rank them yourself, then run a Sweet Sixteen of your top 16. 59 shaves (29 + 30). The bottom 13 get just one shave.</p></button>
  </main>`;
}

function Main() {
  const [state, setState] = useState(null);
  const [r, setR] = useState(route());
  const [toast, setToast] = useState(null);
  const [editing, setEditing] = useState(null);
  const onVisit = useRef(null);
  const dismissed = useRef(new Set());
  const toastTimer = useRef(null);
  const refresh = useCallback(async () => { try { setState(await get('/api/state')); } catch (e) { showToast(e.message, true); } }, []);
  function showToast(msg, err, action) {
    // Callers toast the error they caught; a signed-out one must keep its "Sign in" button.
    if (err && !action && String(msg).startsWith(SIGNED_OUT_MSG)) action = { label: 'Sign in', run: signIn };
    clearTimeout(toastTimer.current);
    setToast({ msg, err, action });
    if (!err) toastTimer.current = setTimeout(() => setToast(null), action ? 5000 : 3000);
  }
  useEffect(() => {
    refresh();
    const onHash = () => { setR(route()); window.scrollTo(0, 0); };
    window.addEventListener('hashchange', onHash);
    let last = Date.now();
    const onVis = () => {
      if (document.visibilityState !== 'visible') return;
      checkSignIn();  // sign-in expired while the app sat in the background? Sign in before anything fails.
      if (Date.now() - last > 5000) { last = Date.now(); refresh().then(() => onVisit.current && onVisit.current()); }
    };
    // Where a reload could lose something, api.js asks instead of reloading: show the button.
    const onSignedOut = () => showToast(SIGNED_OUT_MSG, true, { label: 'Sign in', run: signIn });
    window.addEventListener('keen:signedout', onSignedOut);
    checkSignIn();
    document.addEventListener('visibilitychange', onVis);
    window.addEventListener('online', refresh);
    return () => { window.removeEventListener('hashchange', onHash); document.removeEventListener('visibilitychange', onVis); window.removeEventListener('online', refresh); window.removeEventListener('keen:signedout', onSignedOut); };
  }, []);
  const nav = (to) => { location.hash = '#/' + to; };
  const openShave = async (id) => { try { setEditing(await get(`/api/shaves/${id}`)); } catch (e) { showToast(e.message, true); } };
  const ctx = { state, setState, refresh, toast: showToast, nav, openShave, onVisit, dismissed };
  const tab = r.split('/')[0];
  useEffect(() => { document.title = (TITLES[tab] ? TITLES[tab] + ' · ' : '') + 'Keen'; }, [tab]);
  if (!state) return html`<${App.Provider} value=${ctx}><div class="spinner" role="status" aria-label="Loading"></div><//>`;
  if (!state.mode) return html`<${App.Provider} value=${ctx}><${Onboarding} onPick=${async (mode) => {
    try { await put('/api/settings', { mode }); if (mode === 'direct') await post('/api/seeding/preset'); await refresh(); if (mode === 'direct') nav('bracket'); }
    catch (e) { showToast(e.message, true); } }} /><//>`;
  let page;
  if (tab === 'blade') page = html`<${BladeDetail} id=${r.split('/')[1]} />`;
  else if (tab === 'blades') page = html`<${Blades} />`;
  else if (tab === 'bracket') page = html`<${BracketTab} />`;
  else if (tab === 'history') page = html`<${History} />`;
  else if (tab === 'more') page = html`<${More} />`;
  else page = html`<${Home} />`;
  const badge = state.irritation_prompts.length + state.slot_prompts.length + (state.decision && state.decision.prompt ? 1 : 0);
  return html`<${App.Provider} value=${ctx}>
    <main class="screen">${page}</main>
    ${editing ? html`<${ShaveEditor} key=${editing.id} shave=${editing} onClose=${() => setEditing(null)} />` : null}
    <nav class="tabs" aria-label="Sections">${TABS.map(([k, label, ico]) => { const on = tab === k || (k === 'blades' && tab === 'blade');
      return html`<button class=${on ? 'on' : ''} aria-current=${on ? 'page' : undefined} onClick=${() => nav(k)}>
      <span class="ico" aria-hidden="true">${ico}</span>${label}${k === 'home' && badge ? html`<span class="dot" aria-label=${`${badge} waiting`}>${badge}</span>` : null}</button>`; })}</nav>
    <div class=${'toast' + (toast ? (toast.err ? ' err' : '') : ' hidden')} role=${toast && toast.err ? 'alert' : 'status'} aria-live="polite">
      ${toast ? html`${toast.msg}${toast.action ? html` <button class="link" onClick=${async () => { try { await toast.action.run(); setToast(null); } catch (e) { showToast(e.message, true); } }}>${toast.action.label}</button>` : null}
      ${toast.err ? html` <button class="link" aria-label="Dismiss" onClick=${() => setToast(null)}>✕</button>` : null}` : null}
    </div>
  <//>`;
}

restoreRoute();
render(html`<${Main} />`, document.getElementById('app'));
