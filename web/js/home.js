import { html, useState, useEffect, useRef } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { post, patch, put, get } from '/js/api.js?v=__V__';
import { bladeName, dayWord, when, ago, shaveSummary, IRR_WORDS, fmtScore, plural } from '/js/util.js?v=__V__';
import { useApp, Photo, Words, Overlay } from '/js/parts.js?v=__V__';
import { LogSheet } from '/js/log.js?v=__V__';

/** "How was your skin after Tuesday's shave with X?" One card per pending shave, newest first. */
export function IrritationCard({ shave, index, total, onDone }) {
  const app = useApp();
  const [busy, setBusy] = useState(false);
  async function pick(v) {
    setBusy(true);
    try {
      const res = await patch(`/api/shaves/${shave.id}`, { irritation: v });
      app.setState(res.state);
      app.toast(`Saved: ${IRR_WORDS[v][0]}`, false, { label: 'Undo', run: async () => { const r2 = await patch(`/api/shaves/${shave.id}`, { irritation: null }); app.setState(r2.state); } });
      onDone('rated');
    } catch (e) { app.toast(e.message, true); setBusy(false); }
  }
  function later() {
    app.dismissed.current.add('irr:' + shave.id);
    onDone('later');
    post(`/api/shaves/${shave.id}/dismiss`).then(() => app.refresh()).catch(() => {});
  }
  return html`<${Overlay} kicker=${`Skin check${total > 1 ? ` ${index + 1} of ${total}` : ''}`} title="Skin check" onClose=${later} closeLabel="Later">
    <div class="card hero">
      <${Photo} blade=${shave.blade} />
      <h2 tabindex="-1">How was your skin after ${dayWord(shave.shaved_at)} shave with <br/>${bladeName(shave.blade)}?</h2>
      <div class="muted small">${when(shave.shaved_at)}${shave.note ? ` · “${shave.note}”` : ''}</div>
    </div>
    <${Words} value=${null} onChange=${pick} disabled=${busy} />
    <div style="height:12px"></div>
    <button class="btn ghost" onClick=${later}>Ask me later</button>
  <//>`;
}

/** Drag or tap the just-tried blade into the running order. */
export function SlotInCard({ prompt, onDone }) {
  const app = useApp();
  const [order, setOrder] = useState(null);
  const listRef = useRef(null);
  const blade = prompt.blade;
  useEffect(() => {
    get('/api/seeding').then((s) => {
      const o = s.order.filter((b) => b.id !== blade.id);
      o.splice(Math.min(prompt.suggested_index, o.length), 0, { ...blade, _new: true });
      setOrder(o);
    }).catch((e) => app.toast(e.message, true));
  }, [blade.id]);
  useEffect(() => {
    if (!order || !listRef.current || listRef.current._sortable || !window.Sortable) return;
    listRef.current._sortable = window.Sortable.create(listRef.current, {
      animation: matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 150, handle: '.handle', delay: 120, delayOnTouchOnly: true, touchStartThreshold: 4,
      onEnd: (ev) => { if (ev.oldIndex !== ev.newIndex) setOrder((o) => { const n = o.slice(); const [m] = n.splice(ev.oldIndex, 1); n.splice(ev.newIndex, 0, m); return n; }); },
    });
  }, [order]);
  const move = (i, d) => setOrder((o) => { const n = o.slice(); const j = Math.max(0, Math.min(n.length - 1, i + d)); const [m] = n.splice(i, 1); n.splice(j, 0, m); return n; });
  async function save() {
    try { await put('/api/seeding', { order: order.map((b) => b.id) }); await app.refresh(); app.toast('Seeding saved'); onDone('saved'); }
    catch (e) { app.toast(e.message, true); }
  }
  const later = () => { app.dismissed.current.add('slot:' + blade.id); onDone('later'); };
  const idx = order ? order.findIndex((b) => b._new) : -1;
  return html`<${Overlay} kicker="Slot it in" title="Slot it in" onClose=${later} closeLabel="Later">
    <div class="card row" style="align-items:center">
      <${Photo} blade=${blade} cls="thumb lg" />
      <div><b>${bladeName(blade)}</b><div class="muted small">Where does it land so far? Drag it or use the arrows, then save.</div></div>
    </div>
    ${!order ? html`<div class="spinner" role="status" aria-label="Loading"></div>` : html`
      <div class="list" ref=${listRef}>${order.map((b, i) => html`
        <div class=${'item' + (b._new ? ' hl' : '')} key=${b.id} data-id=${b.id}>
          <span class="pos">${i + 1}</span>
          <${Photo} blade=${b} cls="thumb" />
          <div class="main"><div class="t">${bladeName(b)}</div><div class="s">score ${fmtScore(b)}</div></div>
          ${b._new ? html`<div class="row" style="flex:none;gap:4px">
              <button class="btn sq" aria-label="Move up" onClick=${() => move(i, -1)}>▲</button>
              <button class="btn sq" aria-label="Move down" onClick=${() => move(i, 1)}>▼</button></div>` : null}
          <span class="handle" aria-hidden="true">☰</span>
        </div>`)}</div>
      <div class="sheet-actions"><button class="btn primary" onClick=${save}>Save at #${idx + 1}</button></div>`}
  <//>`;
}

function SideFacts({ s }) {
  if (!s) return html`<div class="facts muted">not shaved yet</div>`;
  return html`<div class="facts">${when(s.shaved_at)}<br/>${shaveSummary(s)}${s.note ? html`<br/>“${s.note}”` : ''}</div>`;
}

/** Pick the winner of the current matchup. Always renders from the live state. */
export function DecisionCard({ onDone }) {
  const app = useApp();
  const decision = app.state.decision;
  const [pick, setPick] = useState(null);
  const [busy, setBusy] = useState(false);
  if (!decision) { onDone('gone'); return null; }
  const m = decision.matchup;
  const isFinal = app.state.tournament && m.round === app.state.tournament.rounds;
  async function confirm() {
    setBusy(true);
    try {
      await post(`/api/matchups/${m.id}/decide`, { winner_blade_id: pick });
      await app.refresh();
      const w = bladeName(pick === decision.a.id ? decision.a : decision.b);
      app.toast(isFinal ? `${w} is your champion!` : `${w} advances`);
      onDone('decided');
    } catch (e) { app.toast(e.message, true); setBusy(false); }
  }
  function later() {
    app.dismissed.current.add('decide:' + m.id);
    onDone('later');
    post(`/api/matchups/${m.id}/dismiss`).then(() => app.refresh()).catch(() => {});
  }
  const seeds = app.state.tournament?.seeds || {};
  const side = (b, s) => html`<button class=${'side' + (pick === b.id ? ' on' : '')} aria-pressed=${pick === b.id} onClick=${() => setPick(b.id)}>
    <div class="seed">#${seeds[b.id]} seed</div><img src=${b.image} alt="" loading="lazy" /><b>${bladeName(b)}</b><${SideFacts} s=${s} />
  </button>`;
  return html`<${Overlay} kicker=${m.label} title="Which shave was better?" onClose=${later} closeLabel="Later">
    <h2 tabindex="-1">Which shave was better?</h2>
    ${decision.short.length ? html`<p class="muted small">${decision.short.join(' and ')} ${decision.short.length > 1 ? 'are' : 'is'} out of blades. Decide from memory, or add blades under Blades and come back.</p>`
      : html`<p class="muted small">Skin counts. Tap the winner, then confirm.</p>`}
    <div class="vs">${side(decision.a, decision.a_shave)}${side(decision.b, decision.b_shave)}</div>
    <div class="sheet-actions">
      <button class="btn primary" disabled=${!pick || busy} onClick=${confirm}>${pick ? `${bladeName(pick === decision.a.id ? decision.a : decision.b)} wins` : 'Tap the winner'}</button>
      <button class="btn ghost" onClick=${later}>Decide later</button>
    </div>
  <//>`;
}

/** Any-blade picker (grid), used for "Used a different blade". */
export function BladePicker({ onPick, onClose }) {
  const app = useApp();
  const [blades, setBlades] = useState(null);
  const [q, setQ] = useState('');
  useEffect(() => { get('/api/blades').then(setBlades).catch((e) => app.toast(e.message, true)); }, []);
  const list = (blades || []).filter((b) => bladeName(b).toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => (a.tried - b.tried) || bladeName(a).localeCompare(bladeName(b)));
  return html`<${Overlay} title="Which blade?" onClose=${onClose}>
    <input type="search" aria-label="Search blades" placeholder="Search" value=${q} onInput=${(e) => setQ(e.target.value)} />
    <div style="height:10px"></div>
    ${!blades ? html`<div class="spinner" role="status" aria-label="Loading"></div>` : html`<div class="grid">${list.map((b) => html`
      <button class=${'tile' + (b.remaining <= 0 ? ' out' : '')} disabled=${b.remaining <= 0} onClick=${() => onPick(b)}>
        <img src=${b.image} alt="" loading="lazy" /><div class="body"><div class="b">${b.brand}</div><div class="n">${b.name}</div>
        ${!b.tried ? html`<span class="chip new">Not tried</span>` : html`<span class="chip">${b.remaining} left</span>`}</div></button>`)}</div>`}
  <//>`;
}

export function Home() {
  const app = useApp();
  const st = app.state;
  const [queue, setQueue] = useState(null);   // prompt cards to walk through this visit
  const [log, setLog] = useState(null);       // {blade, required, why, vs}
  const [picker, setPicker] = useState(false);
  const [forceIrr, setForceIrr] = useState(null); // pending shaves opened from the badge

  // Build the prompt queue once per visit; cards dismissed this visit stay dismissed even if state is stale.
  useEffect(() => {
    if (!st || queue !== null) return;
    const seen = app.dismissed.current;
    const q = [];
    st.irritation_prompts.forEach((s) => { if (!seen.has('irr:' + s.id)) q.push({ kind: 'irr', shave: s }); });
    st.slot_prompts.forEach((p) => { if (!seen.has('slot:' + p.blade.id)) q.push({ kind: 'slot', prompt: p }); });
    if (st.decision && st.decision.prompt && !seen.has('decide:' + st.decision.matchup.id)) q.push({ kind: 'decide' });
    setQueue(q);
  }, [st, queue]);
  useEffect(() => { app.onVisit.current = () => { app.dismissed.current.clear(); setQueue(null); }; }, []);

  if (!st) return html`<div class="spinner" role="status" aria-label="Loading"></div>`;
  const today = st.today;
  const t = st.tournament;

  if (forceIrr && forceIrr.length) {
    const s = forceIrr[0];
    return html`<${IrritationCard} key=${'f' + s.id} shave=${s} index=${0} total=${forceIrr.length} onDone=${() => setForceIrr(forceIrr.slice(1))} />`;
  }
  if (queue && queue.length) {
    const item = queue[0];
    const next = () => setQueue(queue.slice(1));
    if (item.kind === 'irr') {
      const total = queue.filter((x) => x.kind === 'irr').length;
      return html`<${IrritationCard} key=${item.shave.id} shave=${item.shave} index=${0} total=${total} onDone=${next} />`;
    }
    if (item.kind === 'slot') return html`<${SlotInCard} key=${item.prompt.blade.id} prompt=${item.prompt} onDone=${next} />`;
    if (item.kind === 'decide') return html`<${DecisionCard} key="decide" onDone=${next} />`;
  }
  if (log) return html`<${LogSheet} blade=${log.blade} required=${log.required} why=${log.why} vs=${log.vs} onClose=${(saved) => { setLog(null); if (saved) setQueue(null); }} />`;
  if (picker) return html`<${BladePicker} onClose=${() => setPicker(false)} onPick=${(b) => { setPicker(false);
    const sampler = st.phase === 'sampler' && !b.tried;
    setLog({ blade: b, required: sampler, why: sampler ? 'Sampler (out of order)' : 'Off-script shave' }); }} />`;

  const pendingList = async () => {
    const all = await get('/api/shaves?limit=1000').catch((e) => { app.toast(e.message, true); return []; });
    setForceIrr(all.filter((s) => s.irritation == null));
  };
  const openSlots = () => setQueue(st.slot_prompts.map((p) => ({ kind: 'slot', prompt: p })));
  const due = st.irritation_prompts.length;
  const direct = st.mode === 'direct';

  return html`
    <div class="topbar"><div class="brand">Keen</div>
      ${st.pending_irritation ? html`<button class=${'chip ' + (due ? 'watch' : '')} style="margin:0" onClick=${pendingList}>${due ? '● ' : ''}${plural(st.pending_irritation, 'skin check')} ${due ? 'waiting' : 'pending'}</button>` : null}
    </div>
    ${today && today.blade ? html`<div class="card hero">
        <div class="kicker">${today.kind === 'done' ? 'Champion' : 'Next blade'}</div>
        <${Photo} blade=${today.blade} />
        <h1 class="name">${bladeName(today.blade)}</h1>
        <div class="why">${today.why}${today.vs ? html`<br/>${today.vs}` : null}</div>
        ${today.short && today.short.length ? html`<p class="muted small">${today.short.join(' and ')} ${today.short.length > 1 ? 'are' : 'is'} out of blades. Add more under Blades, or decide from memory.</p>` : null}
      </div>
      <div class="sheet-actions">
        <button class="btn primary" onClick=${() => setLog({ blade: today.blade, required: today.kind === 'sampler', why: today.why, vs: today.vs })}>I shaved with this</button>
        <button class="btn ghost" onClick=${() => setPicker(true)}>Used a different blade</button>
      </div>`
      : today && today.kind === 'decision' ? html`<div class="card hero">
        <div class="kicker">Decision time</div>
        <h1 style="font-size:22px">${today.why}</h1>
        <div class="why">${today.vs}</div>
      </div>
      <div class="sheet-actions">
        <button class="btn primary" onClick=${() => setQueue([{ kind: 'decide' }])}>Pick the winner</button>
        <button class="btn ghost" onClick=${() => setPicker(true)}>Use a different blade</button>
      </div>`
      : today && today.kind === 'seeded' ? html`<div class="card hero">
        <div class="kicker">${direct ? 'Ready to build' : 'Sampler complete'}</div>
        <h1 style="font-size:22px">${today.why}</h1>
        ${!direct ? html`<p class="muted">Check the seeding, then build the bracket.</p>` : null}
      </div>
      <div class="sheet-actions">
        ${st.slot_prompts.length ? html`<button class="btn primary" onClick=${openSlots}>Slot in ${plural(st.slot_prompts.length, 'blade')}</button>`
          : html`<button class="btn primary" onClick=${() => app.nav('bracket')}>Go to the bracket</button>`}
        <button class="btn ghost" onClick=${() => setPicker(true)}>Use a different blade</button>
      </div>` : null}

    ${st.slot_prompts.length && today && today.kind !== 'seeded' ? html`<button class="card flat spread" style="width:100%;text-align:left" onClick=${openSlots}>
      <span>${plural(st.slot_prompts.length, 'blade')} not slotted into the seeding yet</span><span class="muted" aria-hidden="true">›</span></button>` : null}

    <div class="card flat">
      ${st.phase === 'sampler' ? html`<div class="spread"><b>Sampler</b><span class="muted">${st.progress.tried} of ${st.progress.total} tried</span></div>`
      : st.phase === 'bracket' && t ? html`<div class="spread"><b>Bracket</b><span class="muted">${t.decided} of ${t.total} matchups decided</span></div>`
      : st.phase === 'done' ? html`<div class="spread"><b>Done</b><span class="muted">${plural(st.progress.shaves, 'shave')} in all</span></div>`
      : html`<div class="spread"><b>Seeding</b><span class="muted">${plural(st.seeding.length, 'blade')} seeded</span></div>`}
    </div>

    ${st.last_shave ? html`<h2 class="muted" style="margin-top:14px;font-size:16px">Last shave</h2>
      <button class="item" onClick=${() => app.openShave(st.last_shave.id)}>
        <${Photo} blade=${st.last_shave.blade} cls="thumb" />
        <div class="main"><div class="t">${bladeName(st.last_shave.blade)}${st.last_shave.irritation == null ? html`<span class="pend" role="img" aria-label="skin check pending"></span>` : null}</div>
          <div class="s">${when(st.last_shave.shaved_at)} · ${ago(st.last_shave.shaved_at)}</div></div>
        <span class="muted" aria-hidden="true">›</span>
      </button>` : null}
  `;
}
