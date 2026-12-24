import { html, useState, useMemo } from '/vendor/htm-preact-standalone.module.js?v=__V__';
import { post, patch, del, uuid } from '/js/api.js?v=__V__';
import { bladeName, toLocalInput, fromLocalInput, when, PHASE } from '/js/util.js?v=__V__';
import { useApp, Photo, Scale, Seg, Stepper, Words, Confirm, Overlay } from '/js/parts.js?v=__V__';

const at = (daysAgo, hour) => { const d = new Date(); d.setDate(d.getDate() - daysAgo); d.setHours(hour, 0, 0, 0); return d; };
const QUICK = [['This morning', () => at(0, 7)], ['Last night', () => at(1, 21)], ['Yesterday morning', () => at(1, 7)]];

function Ratings({ r, set }) {
  return html`
    <${Scale} label="Sharpness" k="sharpness" value=${r.sharpness} onChange=${(v) => set({ sharpness: v })} />
    <${Scale} label="Smoothness" k="smoothness" value=${r.smoothness} onChange=${(v) => set({ smoothness: v })} />
    <${Scale} label="Closeness" k="closeness" value=${r.closeness} onChange=${(v) => set({ closeness: v })} />
    <${Seg} label="Passes" options=${[1, 2, 3]} value=${r.passes} onChange=${(v) => set({ passes: v })} />
    <${Stepper} label="Nicks" value=${r.nicks} onChange=${(v) => set({ nicks: v })} />`;
}

/** Log a new shave. `required` = sampler phase (ratings mandatory); otherwise one tap + optional ratings. */
export function LogSheet({ blade, required, why, vs, onClose }) {
  const app = useApp();
  const clientId = useMemo(() => uuid(), []);  // one id per open sheet: a double tap or retry can't log twice
  const [r, setR] = useState({ sharpness: null, smoothness: null, closeness: null, passes: 2, nicks: 0, note: '', shaved_at: '' });
  const [showRatings, setShowRatings] = useState(required);
  const [busy, setBusy] = useState(false);
  const set = (p) => setR((x) => ({ ...x, ...p }));
  const complete = r.sharpness && r.smoothness && r.closeness;
  const canSave = required ? complete : true;
  async function save() {
    setBusy(true);
    try {
      const body = { blade_id: blade.id, passes: r.passes, nicks: r.nicks, note: r.note, client_id: clientId };
      if (complete) Object.assign(body, { sharpness: r.sharpness, smoothness: r.smoothness, closeness: r.closeness });
      if (r.shaved_at) body.shaved_at = fromLocalInput(r.shaved_at);
      const res = await post('/api/shaves', body);
      app.setState(res.state);
      app.toast(res.duplicate ? 'Already logged' : `Logged ${bladeName(blade)}`);
      onClose(true);
    } catch (e) { app.toast(e.message, true); setBusy(false); }
  }
  return html`<${Overlay} title="Log a shave" onClose=${() => onClose(false)}>
    <div class="card hero">
      <${Photo} blade=${blade} />
      <div class="name">${bladeName(blade)}</div>
      ${why && html`<div class="why">${why}${vs ? html`<br/>${vs}` : null}</div>`}
    </div>
    ${showRatings ? html`<${Ratings} r=${r} set=${set} />`
      : html`<button class="btn" onClick=${() => setShowRatings(true)}>Add ratings (optional)</button>`}
    <details><summary>Note</summary><textarea aria-label="Note" placeholder="Anything worth remembering…" value=${r.note} onInput=${(e) => set({ note: e.target.value })}></textarea></details>
    <details><summary>Shaved earlier?${r.shaved_at ? html` <span class="muted">· ${when(fromLocalInput(r.shaved_at))}</span>` : ''}</summary>
      <div class="chips">${QUICK.map(([label, fn]) => html`<button type="button" class=${'chip big' + (r.shaved_at === toLocalInput(fn()) ? ' on' : '')} onClick=${() => set({ shaved_at: toLocalInput(fn()) })}>${label}</button>`)}
        <button type="button" class=${'chip big' + (!r.shaved_at ? ' on' : '')} onClick=${() => set({ shaved_at: '' })}>Just now</button></div>
      <input type="datetime-local" aria-label="When you shaved" value=${r.shaved_at || toLocalInput()} onInput=${(e) => set({ shaved_at: e.target.value })} /></details>
    ${required && !complete ? html`<p class="muted small" style="margin-top:10px">Rate sharpness, smoothness and closeness to save.</p>` : null}
    <div class="sheet-actions">
      <button class="btn primary" disabled=${!canSave || busy} onClick=${save}>${busy ? 'Saving…' : 'Save shave'}</button>
    </div>
  <//>`;
}

/** Edit or delete an existing shave. Only changed fields are sent. */
export function ShaveEditor({ shave, onClose }) {
  const app = useApp();
  const init = { sharpness: shave.sharpness, smoothness: shave.smoothness, closeness: shave.closeness, passes: shave.passes,
    nicks: shave.nicks || 0, note: shave.note || '', irritation: shave.irritation, shaved_at: toLocalInput(shave.shaved_at) };
  const [r, setR] = useState(init);
  const [busy, setBusy] = useState(false);
  const set = (p) => setR((x) => ({ ...x, ...p }));
  async function save() {
    setBusy(true);
    try {
      const body = {};
      for (const k of Object.keys(init)) if (r[k] !== init[k]) body[k] = k === 'shaved_at' ? fromLocalInput(r[k]) : r[k];
      if (!Object.keys(body).length) { onClose(false); return; }
      const res = await patch(`/api/shaves/${shave.id}`, body);
      app.setState(res.state); app.toast('Saved'); onClose(true);
    } catch (e) { app.toast(e.message, true); setBusy(false); }
  }
  async function remove() {
    try { const res = await del(`/api/shaves/${shave.id}`); app.setState(res.state); app.toast('Shave deleted'); onClose(true); }
    catch (e) { app.toast(e.message, true); }
  }
  return html`<${Overlay} title="Edit shave" onClose=${() => onClose(false)}>
    <div class="card row" style="align-items:center">
      <${Photo} blade=${shave.blade} cls="thumb lg" />
      <div><b>${bladeName(shave.blade)}</b><div class="muted small">${when(shave.shaved_at)}${PHASE[shave.phase] ? ` · ${PHASE[shave.phase]}` : ''}</div></div>
    </div>
    <div class="scale"><div class="lab"><b>Skin afterwards</b></div><${Words} value=${r.irritation} onChange=${(v) => set({ irritation: v })} /></div>
    <${Ratings} r=${r} set=${set} />
    <label class="field">Note<textarea value=${r.note} onInput=${(e) => set({ note: e.target.value })}></textarea></label>
    <label class="field">When<input type="datetime-local" value=${r.shaved_at} onInput=${(e) => set({ shaved_at: e.target.value })} /></label>
    <div class="sheet-actions">
      <button class="btn primary" disabled=${busy} onClick=${save}>Save changes</button>
      <div style="height:8px"></div>
      <${Confirm} danger text="Delete this shave? The blade count goes back up by one." label="Delete" onYes=${remove}>Delete shave<//>
    </div>
  <//>`;
}
