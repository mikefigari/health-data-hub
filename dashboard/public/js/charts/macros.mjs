// Today macros: pie of protein, carbs and fat as shares of macro calories. Pure builders.
// d = data.today_rings. Percentages sit on the slices; grams show on hover or tap.
import { fmtInt } from '../core.mjs';
import { axisTooltip, frame, isNum, tipRow } from './common.mjs';

export const MACROS = Object.freeze([
  { key: 'protein', name: 'Protein', field: 'protein_g', kcalPerGram: 4 },
  { key: 'carbs', name: 'Carbs', field: 'carbs_g', kcalPerGram: 4 },
  { key: 'fat', name: 'Fat', field: 'fat_g', kcalPerGram: 9 },
]);
// A slice whose shown percent is below this has no on-slice label (tooltip only).
const MIN_LABEL_PCT = 6;
const RADIUS = '90%';

// Whole percentages that total exactly 100 (largest remainder; ties go to the earlier slice).
function wholePercents(values) {
  const total = values.reduce((a, b) => a + b, 0);
  if (!(total > 0)) return values.map(() => 0);
  const exact = values.map((v) => (v * 100) / total);
  const out = exact.map(Math.floor);
  const spare = 100 - out.reduce((a, b) => a + b, 0);
  exact
    .map((v, i) => ({ i, rest: v - out[i] }))
    .sort((a, b) => b.rest - a.rest || a.i - b.i)
    .slice(0, spare)
    .forEach(({ i }) => out[i]++);
  return out;
}

function shares(d) {
  const rows = MACROS.map((m) => {
    const grams = d?.logged && isNum(d[m.field]) ? Math.max(0, d[m.field]) : 0;
    return { ...m, grams, kcal: grams * m.kcalPerGram };
  });
  const pcts = wholePercents(rows.map((r) => r.kcal));
  return rows.map((r, i) => ({ ...r, pct: pcts[i] }));
}

// Why there are no slices to draw, or null when there are.
export function macroEmptyText(d) {
  if (!d?.logged) return 'Nothing logged yet';
  return shares(d).some((r) => r.kcal > 0) ? null : 'No macros logged';
}

// Fiber line under the pie, or null when nothing is logged. Unrecorded fiber is never shown as 0.
export function fiberNote(d) {
  if (!d?.logged) return null;
  return isNum(d.fiber_g) ? `Fiber ${fmtInt(d.fiber_g)} g` : 'Fiber not recorded';
}

// Text alternative for the chart.
export function macroAlt(d) {
  const empty = macroEmptyText(d);
  if (empty) return `Macros: ${empty}`;
  const parts = shares(d).map((r) => `${r.name} ${r.pct}% (${fmtInt(r.grams)} g)`);
  return `Share of macro calories: ${parts.join(', ')}`;
}

const pie = (extra) => ({ type: 'pie', radius: RADIUS, center: ['50%', '50%'], labelLine: { show: false }, ...extra });

export function macroOption(d, tokens, opts = {}) {
  if (macroEmptyText(d)) {
    // Plain grey circle: nothing to read, so no labels, tooltip or hover.
    const circle = pie({ silent: true, label: { show: false }, data: [{ value: 1, itemStyle: { color: tokens.track } }] });
    return { ...frame(tokens, opts), tooltip: { show: false }, series: [circle] };
  }
  const data = shares(d)
    .filter((r) => r.kcal > 0)
    .map((r) => ({
      name: r.name,
      value: r.kcal,
      grams: r.grams,
      pct: r.pct,
      itemStyle: { color: tokens[r.key] },
      label: { show: r.pct >= MIN_LABEL_PCT },
    }));
  const { axisPointer, ...tooltip } = axisTooltip(tokens, (p) =>
    tipRow(p.marker, p.data.name, `${p.data.pct}% · ${fmtInt(p.data.grams)} g`)
  );
  const label = { position: 'inside', color: tokens.card, fontSize: 12, fontWeight: 700, formatter: (p) => `${p.data.pct}%` };
  return { ...frame(tokens, opts), tooltip: { ...tooltip, trigger: 'item' }, series: [pie({ label, data })] };
}
