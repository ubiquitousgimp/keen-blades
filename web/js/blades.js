import { html, useState, useEffect } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { get, patch } from '/js/api.js?v=__V__';
import { bladeName, when, fmtScore, shaveSummary, IRR_WORDS, isTall } from '/js/util.js?v=__V__';
import { useApp, Photo, Stepper } from '/js/parts.js?v=__V__';

function Tile({ b, onClick }) {
  return html`<button class=${'tile' + (b.remaining <= 0 ? ' out' : '')} onClick=${onClick}>
    <img class=${isTall(b) ? 'tall' : ''} src=${b.image} alt="" loading="lazy" decoding="async" />
    <div class="body"><div class="b">${b.brand}</div><div class="n">${b.name}</div>
      ${!b.tried ? html`<span class="chip new">Not tried</span>` : html`<span class=${'chip ' + (b.provisional ? 'prov' : 'score')}>${fmtScore(b)}</span>`}
      ${b.irritates ? html`<span class="chip irr">Irritates</span>` : b.watch ? html`<span class="chip watch">Watch</span>` : null}
      <span class="chip">${b.remaining} left</span>
    </div></button>`;
}

export function Blades() {
  const app = useApp();
  const [blades, setBlades] = useState(null);
  const [q, setQ] = useState('');
  const [view, setView] = useState('grid');
  useEffect(() => { get('/api/blades').then(setBlades).catch((e) => app.toast(e.message, true)); }, [app.state]);
  if (!blades) return html`<div class="spinner" role="status" aria-label="Loading"></div>`;
  const list = blades.filter((b) => (bladeName(b) + ' ' + b.origin).toLowerCase().includes(q.toLowerCase()));
  const ranked = list.filter((b) => b.tried).sort((a, b) => (a.irritates - b.irritates) || ((b.score ?? -1) - (a.score ?? -1)));
  const untried = list.filter((b) => !b.tried);
  return html`
    <div class="topbar"><h1>Blades</h1>
      <div class="seg" style="width:170px" role="group" aria-label="View"><button class=${view === 'grid' ? 'on' : ''} aria-pressed=${view === 'grid'} style="min-height:44px;font-size:14px" onClick=${() => setView('grid')}>Grid</button>
        <button class=${view === 'rank' ? 'on' : ''} aria-pressed=${view === 'rank'} style="min-height:44px;font-size:14px" onClick=${() => setView('rank')}>Ranked</button></div></div>
    <input type="search" aria-label="Search blades" placeholder="Search brand, name, origin" value=${q} onInput=${(e) => setQ(e.target.value)} />
    <div style="height:10px"></div>
    ${view === 'grid' ? html`<div class="grid">${list.sort((a, b) => bladeName(a).localeCompare(bladeName(b))).map((b) => html`<${Tile} b=${b} onClick=${() => app.nav('blade/' + b.id)} />`)}</div>`
    : html`
      <div class="list">${ranked.map((b, i) => html`<button class="item" onClick=${() => app.nav('blade/' + b.id)}>
        <span class="pos">${i + 1}</span><${Photo} blade=${b} cls="thumb" />
        <div class="main"><div class="t">${bladeName(b)}${b.pending_irritation ? html`<span class="pend" role="img" aria-label="skin check pending"></span>` : null}</div>
          <div class="s">${b.shaves} shave${b.shaves === 1 ? '' : 's'} · ${b.remaining} left${b.irritates ? ' · Irritates' : b.watch ? ' · Watch' : ''}</div></div>
        <div class="right"><div class="score-big">${fmtScore(b)}</div>${b.provisional ? html`<div class="tiny muted">skin pending</div>` : null}</div>
      </button>`)}
      ${untried.length ? html`<h2 class="muted" style="margin-top:14px;font-size:16px">Not tried yet</h2>${untried.map((b) => html`<button class="item" onClick=${() => app.nav('blade/' + b.id)}>
        <${Photo} blade=${b} cls="thumb" /><div class="main"><div class="t">${bladeName(b)}</div><div class="s">${b.remaining} left</div></div></button>`)}` : null}
      </div>`}`;
}

export function BladeDetail({ id }) {
  const app = useApp();
  const [b, setB] = useState(null);
  const [edit, setEdit] = useState(null);
  const load = () => get(`/api/blades/${id}`).then(setB).catch((e) => app.toast(e.message, true));
  useEffect(() => { load(); }, [id, app.state]);
  if (!b) return html`<div class="spinner" role="status" aria-label="Loading"></div>`;
  async function save() {
    try { setB(await patch(`/api/blades/${id}`, edit)); setEdit(null); app.toast('Saved'); await app.refresh(); } catch (e) { app.toast(e.message, true); }
  }
  const avg = b.avg || {};
  return html`
    <div class="topbar"><button class="btn ghost" style="width:auto" aria-label="Back" onClick=${() => history.back()}>‹ Back</button></div>
    <div class="card hero">
      <${Photo} blade=${b} />
      <h1 class="name">${bladeName(b)}</h1>
      <div class="muted small">${[b.origin, b.wcs_item ? `WCS #${b.wcs_item}` : '', `${b.pack_size} per pack`].filter(Boolean).join(' · ')}</div>
      <div style="margin-top:8px">
        ${b.tried ? html`<span class=${'chip ' + (b.provisional ? 'prov' : 'score')}>score ${fmtScore(b)}</span>` : html`<span class="chip new">Not tried</span>`}
        ${b.irritates ? html`<span class="chip irr">Irritates</span>` : b.watch ? html`<span class="chip watch">Watch</span>` : null}
        ${b.seed_position ? html`<span class="chip">seeded #${b.seed_position}</span>` : null}
      </div>
    </div>
    <div class="stats">
      <div><b>${b.remaining}</b><span>of ${b.blades_owned} left</span></div>
      <div><b>${b.shaves}</b><span>shaves</span></div>
      <div><b>${b.avg_irritation == null ? '—' : IRR_WORDS[Math.round(b.avg_irritation)][0]}</b><span>skin</span></div>
      <div><b>${avg.closeness ?? '—'}</b><span>closeness</span></div>
      <div><b>${avg.smoothness ?? '—'}</b><span>smoothness</span></div>
      <div><b>${avg.sharpness ?? '—'}</b><span>sharpness</span></div>
      <div><b>${avg.passes ?? '—'}</b><span>avg passes</span></div>
      <div><b>${b.nicks_total}</b><span>total nicks</span></div>
      <div><b>${b.cost_per_blade != null ? '$' + Number(b.cost_per_blade).toFixed(2) : '—'}</b><span>per blade</span></div>
    </div>
    ${edit ? html`<div class="card" style="margin-top:12px">
        <${Stepper} label="Blades owned" value=${edit.blades_owned} onChange=${(v) => setEdit({ ...edit, blades_owned: v })} />
        <label class="field">Cost per blade ($)<input type="number" step="0.01" min="0" max="100" inputmode="decimal" value=${edit.cost_per_blade ?? ''} onInput=${(e) => setEdit({ ...edit, cost_per_blade: e.target.value })} /></label>
        <label class="field">Origin<input type="text" maxlength="40" value=${edit.origin} onInput=${(e) => setEdit({ ...edit, origin: e.target.value })} /></label>
        <label class="field">Notes<textarea maxlength="2000" value=${edit.notes} onInput=${(e) => setEdit({ ...edit, notes: e.target.value })}></textarea></label>
        <div class="row" style="margin-top:10px"><button class="btn ghost" onClick=${() => setEdit(null)}>Cancel</button><button class="btn primary" style="min-height:48px;font-size:16px" onClick=${save}>Save</button></div>
      </div>`
      : html`<div style="margin-top:12px">${b.notes ? html`<p class="muted">${b.notes}</p>` : null}
        <button class="btn" onClick=${() => setEdit({ blades_owned: b.blades_owned, cost_per_blade: b.cost_per_blade, origin: b.origin, notes: b.notes })}>Edit inventory & notes</button></div>`}
    ${b.shave_list.length ? html`<h2 class="muted" style="margin-top:16px;font-size:16px">Shaves</h2><div class="list">${b.shave_list.map((s) => html`
      <button class="item" onClick=${() => app.openShave(s.id)}>
        <div class="main"><div class="t">${when(s.shaved_at)}${s.irritation == null ? html`<span class="pend" role="img" aria-label="skin check pending"></span>` : null}</div><div class="s">${shaveSummary(s)}</div></div>
        <div class="right"><div class="score-big">${s.score ? (s.score.provisional ? '~' : '') + Math.round(s.score.score) : '—'}</div></div>
      </button>`)}</div>` : null}`;
}
