export const IRR_WORDS = [
  ['None', 'no redness or burn'], ['Slight', 'faint redness, gone within hours'], ['Noticeable', 'visible redness or sting, gone by tomorrow'],
  ['Bad', 'burn or bumps into the next day'], ['Severe', 'raw skin, bumps or weepers'],
];
export const ENDS = { sharpness: ['Tugs and pulls', 'Cuts effortlessly'], smoothness: ['Harsh, scrapy', 'Glides'], closeness: ['Stubble left', 'Baby smooth'] };
export const PHASE = { sampler: 'Sampler', bracket: 'Bracket', free: '' };
export const bladeName = (b) => b ? `${b.brand} ${b.name}` : '—';
export const isTall = (b) => b && (b.slug === 'feather-black' || b.slug === 'derby-extra');
export const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
export function when(iso) {
  if (!iso) return '';
  const d = new Date(iso), now = new Date();
  const y = new Date(now); y.setDate(now.getDate() - 1);
  const t = d.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
  if (d.toDateString() === now.toDateString()) return `Today ${t}`;
  if (d.toDateString() === y.toDateString()) return `Yesterday ${t}`;
  return d.toLocaleDateString([], { weekday: 'short', month: 'short', day: 'numeric' }) + ' ' + t;
}
/** "How was your skin after ___ shave with X?" */
export function dayWord(iso) {
  const d = new Date(iso), now = new Date();
  if (d.toDateString() === now.toDateString()) return d.getHours() < 12 ? "this morning's" : "today's";
  const y = new Date(now); y.setDate(now.getDate() - 1);
  if (d.toDateString() === y.toDateString()) return "yesterday's";
  if ((now - d) / 36e5 < 6 * 24) return d.toLocaleDateString([], { weekday: 'long' }) + "'s";
  return 'the ' + d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}
export function ago(iso) {
  const h = (Date.now() - new Date(iso)) / 36e5;
  if (h < 1) return `${Math.max(1, Math.round(h * 60))} min ago`;
  if (h < 36) return `${Math.round(h)} hours ago`;
  return `${Math.round(h / 24)} days ago`;
}
export function toLocalInput(iso) {
  const d = iso ? new Date(iso) : new Date();
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}
export const fromLocalInput = (s) => s ? new Date(s).toISOString() : null;
export const fmtScore = (b) => b.score == null ? '—' : (b.provisional ? '~' : '') + Math.round(b.score);
export function shaveSummary(s) {
  if (!s) return '';
  const bits = [];
  if (s.closeness) bits.push(`close ${s.closeness}`, `smooth ${s.smoothness}`, `sharp ${s.sharpness}`);
  if (s.passes) bits.push(plural(s.passes, 'pass').replace('passs', 'passes'));
  if (s.nicks) bits.push(plural(s.nicks, 'nick'));
  bits.push(s.irritation == null ? 'skin: pending' : `skin: ${IRR_WORDS[s.irritation][0].toLowerCase()}`);
  return bits.join(' · ');
}
