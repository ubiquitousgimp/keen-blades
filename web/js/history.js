import { html, useState, useEffect } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { get } from '/js/api.js?v=__V__';
import { bladeName, when, shaveSummary, plural, PHASE } from '/js/util.js?v=__V__';
import { useApp, Photo } from '/js/parts.js?v=__V__';

export function History() {
  const app = useApp();
  const [shaves, setShaves] = useState(null);
  useEffect(() => { get('/api/shaves?limit=500').then(setShaves).catch((e) => app.toast(e.message, true)); }, [app.state]);
  if (!shaves) return html`<div class="spinner" role="status" aria-label="Loading"></div>`;
  return html`<div class="topbar"><h1>History</h1><span class="muted small">${plural(shaves.length, 'shave')}</span></div>
    ${!shaves.length ? html`<p class="muted">No shaves yet.</p>` : null}
    <div class="list">${shaves.map((s) => html`<button class="item" onClick=${() => app.openShave(s.id)}>
      <${Photo} blade=${s.blade} cls="thumb" />
      <div class="main"><div class="t">${bladeName(s.blade)}${s.irritation == null ? html`<span class="pend" role="img" aria-label="skin check pending"></span>` : null}</div>
        <div class="s">${when(s.shaved_at)}${PHASE[s.phase] ? ` · ${PHASE[s.phase]}` : ''}</div><div class="s tiny">${shaveSummary(s)}</div></div>
      <div class="right"><div class="score-big">${s.score ? (s.score.provisional ? '~' : '') + Math.round(s.score.score) : ''}</div></div>
    </button>`)}</div>`;
}
