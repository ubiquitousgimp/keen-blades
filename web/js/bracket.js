import { html, useState, useEffect, useRef } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { get, put, post, patch } from '/js/api.js?v=__V__';
import { bladeName, fmtScore, when, plural } from '/js/util.js?v=__V__';
import { useApp, Photo, Confirm } from '/js/parts.js?v=__V__';

/** Seeding editor: drag the handle, or tap a row to select it and move it with the bar at the bottom. */
function Seeding() {
  const app = useApp();
  const st = app.state;
  const [data, setData] = useState(null);
  const [order, setOrder] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [sel, setSel] = useState(null);     // selected blade id
  const [target, setTarget] = useState('');
  const listRef = useRef(null);
  const load = () => get('/api/seeding').then((d) => { setData(d); setOrder(d.order); setDirty(false); }).catch((e) => app.toast(e.message, true));
  useEffect(() => { load(); }, []);
  useEffect(() => {
    if (!order || !listRef.current || listRef.current._sortable || !window.Sortable) return;
    listRef.current._sortable = window.Sortable.create(listRef.current, {
      animation: matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 150, handle: '.handle', delay: 120, delayOnTouchOnly: true, touchStartThreshold: 4,
      onEnd: (ev) => { if (ev.oldIndex === ev.newIndex) return; setOrder((o) => { const n = o.slice(); const [m] = n.splice(ev.oldIndex, 1); n.splice(ev.newIndex, 0, m); return n; }); setDirty(true); },
    });
  }, [order]);
  const moveTo = (id, to) => setOrder((o) => { const i = o.findIndex((b) => b.id === id); if (i < 0) return o; const n = o.slice(); const [m] = n.splice(i, 1); n.splice(Math.max(0, Math.min(n.length, to)), 0, m); setDirty(true); return n; });
  async function save() { try { await put('/api/seeding', { order: order.map((b) => b.id) }); await load(); await app.refresh(); app.toast('Seeding saved'); setSel(null); } catch (e) { app.toast(e.message, true); } }
  async function preset() { try { await post('/api/seeding/preset'); await load(); await app.refresh(); app.toast('Seeded from community rankings'); } catch (e) { app.toast(e.message, true); } }
  async function build(size) { try { await post('/api/tournament', { size }); await app.refresh(); app.toast('Bracket built'); } catch (e) { app.toast(e.message, true); } }
  if (!order) return html`<div class="spinner" role="status" aria-label="Loading"></div>`;
  const direct = st.mode === 'direct';
  const unseeded = data.unslotted;
  const total = st.progress.total;
  const canBuild = order.length >= 2 && unseeded.length === 0 && (direct ? order.length === total : st.phase === 'seeded');
  const selIdx = sel == null ? -1 : order.findIndex((b) => b.id === sel);
  const selBlade = selIdx >= 0 ? order[selIdx] : null;
  return html`
    <div class="topbar"><h1>Seeding</h1>${dirty ? html`<button class="btn primary" style="width:auto;min-height:44px;font-size:15px" onClick=${save}>Save order</button>` : null}</div>
    <p class="muted small">${direct ? 'Every blade enters in this order. Seeds 1–3 skip round one; #4 meets #29. Tap a row to move it, or drag the handle.'
      : 'Your running order from the sampler. Tap a row to move it, or drag the handle.'}</p>
    ${direct && !order.length ? html`<button class="btn primary" onClick=${preset}>Seed from community rankings</button><div style="height:10px"></div>` : null}
    <div class="list" ref=${listRef} role="list" aria-label="Seeding order">${order.map((b, i) => html`
      <div class=${'item' + (sel === b.id ? ' hl' : '')} key=${b.id} data-id=${b.id} role="listitem">
        <button class="rowbtn" aria-pressed=${sel === b.id} aria-label=${`#${i + 1} ${bladeName(b)}, tap to move`} onClick=${() => { setSel(sel === b.id ? null : b.id); setTarget(String(i + 1)); }}>
          <span class="pos">${i + 1}</span><${Photo} blade=${b} cls="thumb" />
          <div class="main"><div class="t">${bladeName(b)}</div><div class="s">${b.tried ? `score ${fmtScore(b)} · ` : ''}${plural(b.remaining, 'blade')}${b.origin ? ' · ' + b.origin : ''}</div></div>
        </button>
        <span class="handle" aria-hidden="true">☰</span>
      </div>`)}</div>
    ${unseeded.length ? html`<h2 class="muted" style="margin-top:14px;font-size:16px">Not seeded yet</h2>
      <div class="list">${unseeded.map((u) => html`<button class="item" onClick=${() => { setOrder((o) => { const n = o.filter((x) => x.id !== u.blade.id); n.splice(Math.min(u.suggested_index, n.length), 0, u.blade); return n; }); setDirty(true); }}>
        <${Photo} blade=${u.blade} cls="thumb" /><div class="main"><div class="t">${bladeName(u.blade)}</div><div class="s">tap to add at #${u.suggested_index + 1}</div></div></button>`)}</div>` : null}
    ${direct && order.length && order.length < total ? html`<p class="muted small" style="margin-top:10px">${plural(total - order.length, 'blade')} still unseeded. <button class="link" onClick=${preset}>Fill from community rankings</button></p>` : null}
    ${canBuild && !dirty ? html`<div class="card" style="margin-top:16px"><h2 style="font-size:17px">Build the bracket</h2>
      ${direct ? html`<p class="muted small">All ${order.length} blades, single elimination, 5 rounds. Seeds 1–3 skip the first round. Every 5-pack can go the distance.</p>
          <button class="btn primary" onClick=${() => build(32)}>Build the bracket</button>`
        : html`<p class="muted small"><b>Sweet Sixteen</b> (recommended): top 16 seeds, 4 rounds, so every 5-pack can finish. <b>Full 32</b>: everyone, 5 rounds; a 5-pack seeded 4th or lower that reaches the final needs one more blade than it has.</p>
          <button class="btn primary" onClick=${() => build(16)}>Build Sweet Sixteen</button><div style="height:8px"></div>
          <button class="btn" onClick=${() => build(32)}>Build full 32</button>`}
    </div>` : null}
    ${selBlade ? html`<div class="movebar" role="group" aria-label=${`Move ${bladeName(selBlade)}`}>
      <div class="small nm"><b>#${selIdx + 1}</b> ${bladeName(selBlade)}</div>
      <button class="btn sq" aria-label="Move up" onClick=${() => moveTo(sel, selIdx - 1)}>▲</button>
      <button class="btn sq" aria-label="Move down" onClick=${() => moveTo(sel, selIdx + 1)}>▼</button>
      <label class="small" style="display:flex;align-items:center;gap:4px">to #<input type="number" inputmode="numeric" min="1" max=${order.length} value=${target} style="width:64px;min-height:44px" aria-label="Move to position"
        onInput=${(e) => setTarget(e.target.value)} onKeyDown=${(e) => { if (e.key === 'Enter') moveTo(sel, Number(target) - 1); }} /></label>
      <button class="btn sq" aria-label="Move to that position" onClick=${() => moveTo(sel, Number(target) - 1)}>Go</button>
      <button class="btn ghost sq" aria-label="Done moving" onClick=${() => setSel(null)}>✓</button>
    </div>` : null}`;
}

function Team({ b, seed, win, lose }) {
  if (!b) return html`<div class="team"><span class="muted small">— bye —</span></div>`;
  return html`<div class=${'team' + (win ? ' win' : '') + (lose ? ' lose' : '')}><img src=${b.image} alt="" loading="lazy" decoding="async" /><span class="nm"><span class="sd">${seed}</span>${b.brand} <span class="muted">${b.name}</span>${win ? html`<span class="sr-only"> (winner)</span>` : null}</span></div>`;
}

function Bracket() {
  const app = useApp();
  const t = app.state.tournament;
  const [blades, setBlades] = useState(null);
  const [renaming, setRenaming] = useState(null);
  const [undoing, setUndoing] = useState(null);
  useEffect(() => { get('/api/blades').then((l) => setBlades(Object.fromEntries(l.map((b) => [b.id, b])))).catch((e) => app.toast(e.message, true)); }, [app.state]);
  if (!blades) return html`<div class="spinner" role="status" aria-label="Loading"></div>`;
  const champion = t.champion_blade_id ? blades[t.champion_blade_id] : null;
  const rounds = [];
  for (let r = 1; r <= t.rounds; r++) rounds.push(t.matchups.filter((m) => m.round === r));
  async function undo(m) { try { await post(`/api/matchups/${m.id}/undo`); await app.refresh(); app.toast('Result undone'); } catch (e) { app.toast(e.message, true); } setUndoing(null); }
  async function rename(idx, name) { try { await patch(`/api/regions/${idx}`, { name }); await app.refresh(); setRenaming(null); } catch (e) { app.toast(e.message, true); } }
  const regionName = (i) => t.regions[i]?.name || `Region ${i + 1}`;
  return html`
    <div class="topbar"><h1>Bracket</h1><span class="muted small">${t.decided} of ${t.total} decided</span></div>
    ${champion ? html`<div class="card champ"><div class="kicker">Champion</div><${Photo} blade=${champion} /><div class="name">${bladeName(champion)}</div><div class="muted small">${when(t.completed_at)}</div></div>` : null}
    ${rounds.map((ms, ri) => {
      const r = ri + 1;
      const groups = [];
      ms.forEach((m) => { const key = m.region == null ? null : m.region; const g = groups.find((x) => x.region === key); if (g) g.ms.push(m); else groups.push({ region: key, ms: [m] }); });
      return html`<div class="rhead"><h2 style="font-size:17px">${ms[0].round_name}</h2></div>
        ${groups.map((g) => html`
          ${g.region != null ? html`<div class="spread" style="margin:6px 0 4px">
            ${renaming === `${r}-${g.region}` ? html`<input type="text" maxlength="24" aria-label="Region name" value=${regionName(g.region)} onKeyDown=${(e) => { if (e.key === 'Enter') rename(g.region, e.target.value); }} onBlur=${(e) => rename(g.region, e.target.value)} autofocus />`
              : html`<button class="region" aria-label=${`Rename region ${regionName(g.region)}`} onClick=${() => setRenaming(`${r}-${g.region}`)}>${regionName(g.region)} ✎</button>`}</div>` : null}
          ${g.ms.map((m) => {
            const a = blades[m.a_blade_id], b = blades[m.b_blade_id];
            const cur = m.id === t.current_matchup_id;
            const w = m.winner_blade_id;
            return html`<div class=${'matchup' + (cur ? ' cur' : '')}>
              <div class="teams">
                <${Team} b=${a} seed=${t.seeds[m.a_blade_id]} win=${w && w === m.a_blade_id} lose=${w && w !== m.a_blade_id} />
                <${Team} b=${b} seed=${t.seeds[m.b_blade_id]} win=${w && w === m.b_blade_id} lose=${w && w !== m.b_blade_id} />
              </div>
              <div class="mid">${m.note === 'bye' ? 'bye' : w ? (undoing === m.id
                  ? html`<button class="btn danger sq" onClick=${() => undo(m)}>Undo</button><button class="btn ghost sq" aria-label="Keep result" onClick=${() => setUndoing(null)}>✕</button>`
                  : html`<button class="sq" aria-label="Undo this result" onClick=${() => setUndoing(m.id)}>↶</button>`)
                : cur ? html`<b style="color:var(--accent)">now</b>` : 'vs'}</div>
            </div>`;
          })}`)}`;
    })}
    <p class="muted tiny" style="margin-top:12px">Tap ↶ to undo a result until the winner shaves in the next round. Tap a region name to rename it.</p>`;
}

export function BracketTab() {
  const st = useApp().state;
  if (st.tournament) return html`<${Bracket} />`;
  return html`<${Seeding} />`;
}
