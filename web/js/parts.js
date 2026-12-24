import { html, createContext, useContext, useState, useEffect, useRef } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { ENDS, IRR_WORDS, isTall } from '/js/util.js?v=__V__';

export const App = createContext(null);
export const useApp = () => useContext(App);

export function Photo({ blade, cls = 'photo' }) {
  if (!blade) return null;
  return html`<img class=${cls + (isTall(blade) ? ' tall' : '')} src=${blade.image} alt="" loading="lazy" decoding="async" />`;
}

/** Full-screen sheet with dialog semantics: labelled, Escape closes, focus lands on the title. */
// One history entry per open sheet, so the phone's back button closes the sheet instead of leaving the app.
// A single global listener keeps the bookkeeping right no matter when a sheet mounts or unmounts: a sheet closed
// by its own button pops its entry with history.back(), and that popstate is swallowed (pendingBacks), while a real
// back press closes the topmost open sheet.
const openSheets = [];
let pendingBacks = 0;
window.__keenSheets = () => ({ pending: pendingBacks, open: openSheets.length, len: history.length, state: history.state });
window.addEventListener('popstate', () => {
  if (pendingBacks > 0) { pendingBacks -= 1; return; }
  const top = openSheets[openSheets.length - 1];
  if (top) { top.popped = true; top.close && top.close(); }
});

export function Overlay({ title, kicker, onClose, closeLabel = 'Close', children }) {
  const ref = useRef(null);
  const entry = useRef(null);
  if (entry.current) entry.current.close = onClose;  // always call the latest handler
  useEffect(() => {
    const prev = document.activeElement;
    const onKey = (e) => { if (e.key === 'Escape' && onClose) onClose(); };
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    ref.current?.querySelector('h1, h2')?.focus();
    const me = entry.current = { close: onClose, popped: false };
    openSheets.push(me);
    history.pushState({ keenOverlay: true }, '');
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = ''; prev?.focus?.();
      openSheets.splice(openSheets.indexOf(me), 1);
      if (!me.popped) { pendingBacks += 1; history.back(); }
    };
  }, []);
  return html`<div class="overlay" role="dialog" aria-modal="true" aria-label=${title} ref=${ref}><div class="screen">
    <div class="topbar">${kicker ? html`<div class="brand">${kicker}</div>` : html`<h1 tabindex="-1">${title}</h1>`}
      ${onClose ? html`<button class="btn ghost" style="width:auto" aria-label=${closeLabel} onClick=${onClose}>${closeLabel === 'Close' ? '✕' : closeLabel}</button>` : null}</div>
    ${children}
  </div></div>`;
}

export function Scale({ label, k, value, onChange }) {
  const [lo, hi] = ENDS[k] || ['', ''];
  const name = (n) => n === 1 ? `1, ${lo}` : n === 5 ? `5, ${hi}` : String(n);
  return html`<div class="scale" role="group" aria-label=${label}>
    <div class="lab"><b>${label}</b><span>${value ? `${value} / 5` : 'tap one'}</span></div>
    <div class="opts">${[1, 2, 3, 4, 5].map((n) => html`<button type="button" class=${value === n ? 'on' : ''} aria-pressed=${value === n} aria-label=${name(n)} onClick=${() => onChange(n)}>${n}</button>`)}</div>
    <div class="ends" aria-hidden="true"><span>${lo}</span><span>${hi}</span></div>
  </div>`;
}

export function Seg({ label, options, value, onChange }) {
  return html`<div class="scale" role="group" aria-label=${label}>
    <div class="lab"><b>${label}</b></div>
    <div class="seg">${options.map((o) => html`<button type="button" class=${value === o ? 'on' : ''} aria-pressed=${value === o} onClick=${() => onChange(o)}>${o}</button>`)}</div>
  </div>`;
}

export function Stepper({ label, value, onChange, min = 0 }) {
  return html`<div class="scale" role="group" aria-label=${label}>
    <div class="lab"><b>${label}</b></div>
    <div class="stepper">
      <button type="button" aria-label=${`Fewer ${label.toLowerCase()}`} onClick=${() => onChange(Math.max(min, value - 1))}>−</button>
      <div class="val" aria-live="polite">${value}</div>
      <button type="button" aria-label=${`More ${label.toLowerCase()}`} onClick=${() => onChange(value + 1)}>+</button>
    </div>
  </div>`;
}

export function Words({ value, onChange, disabled }) {
  return html`<div class="words" role="group" aria-label="Skin afterwards">${IRR_WORDS.map(([w, d], i) => html`
    <button type="button" class=${value === i ? 'on' : ''} aria-pressed=${value === i} disabled=${disabled} onClick=${() => onChange(i)}><b>${w}</b><span>${d}</span></button>`)}</div>`;
}

export function Confirm({ text, label = 'Confirm', danger, onYes, children }) {
  const [arm, setArm] = useState(false);
  const cancel = useRef(null);
  useEffect(() => { if (arm) cancel.current?.focus(); }, [arm]);
  if (!arm) return html`<button class=${'btn ' + (danger ? 'danger' : '')} onClick=${() => setArm(true)}>${children || label}</button>`;
  return html`<div class="card flat"><p>${text}</p><div class="row">
    <button class="btn ghost" ref=${cancel} onClick=${() => setArm(false)}>Cancel</button>
    <button class=${'btn ' + (danger ? 'danger' : 'primary')} onClick=${() => { setArm(false); onYes(); }}>${label}</button></div></div>`;
}
