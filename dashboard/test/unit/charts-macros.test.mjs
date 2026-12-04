// T2 spec: Today card macro pie and fiber note. Pure builders (no window/document at import).
//
// Exports pinned (charts/macros.mjs), d = data.today_rings
// ({calories, protein_g, carbs_g, fat_g, fiber_g, logged}):
//   macroOption(d, tokens, {reducedMotion}) -> ECharts option with one pie series
//   macroEmptyText(d) -> 'Nothing logged yet' | 'No macros logged' | null (there are slices to draw)
//   fiberNote(d)      -> 'Fiber 22 g' | 'Fiber not recorded' | null/'' (nothing logged)
//   macroAlt(d)       -> text alternative for the chart; each macro name is followed by its percent and grams
//
// Slices run protein, carbs, fat; values are kcal. The tooltip formatter is a function called with one
// item params object. Label text is read from a real server-side SVG render, so any formatter style works.
import test from 'node:test';
import assert from 'node:assert/strict';
import * as echarts from 'echarts';

import { TOKENS } from '../../public/js/core.mjs';
import { buildDashboard } from '../../src/aggregate.mjs';
import { demoInputs } from '../../src/demo.mjs';
import { macroOption, macroEmptyText, fiberNote, macroAlt } from '../../public/js/charts/macros.mjs';

const tk = TOKENS.light;
const day = (protein_g, carbs_g, fat_g, extra = {}) => ({
  calories: protein_g * 4 + carbs_g * 4 + fat_g * 9,
  protein_g,
  carbs_g,
  fat_g,
  fiber_g: 22,
  logged: true,
  ...extra,
});
// kcal 280 / 360 / 270 of 910: 30.77 / 39.56 / 29.67 %. Plain rounding totals 101.
const DAY = day(70, 90, 30);
const NOTHING = { calories: 0, protein_g: 0, carbs_g: 0, fat_g: 0, fiber_g: null, logged: false };
const NO_MACROS = { calories: 250, protein_g: 0, carbs_g: 0, fat_g: 0, fiber_g: null, logged: true };

const arr = (v) => (Array.isArray(v) ? v : v === undefined ? [] : [v]);
const pie = (opt) => {
  const s = arr(opt.series);
  assert.equal(s.length, 1, 'one series');
  assert.equal(s[0].type, 'pie');
  return s[0];
};
const val = (p) => (p !== null && typeof p === 'object' ? p.value : p);
const colorOf = (opt, i) => {
  const s = pie(opt);
  const palette = arr(s.color ?? opt.color);
  return String(s.data[i]?.itemStyle?.color ?? s.itemStyle?.color ?? palette[i % palette.length]).toLowerCase();
};
// Slices that take up part of the circle, in draw order.
const drawn = (opt) =>
  pie(opt)
    .data.map((item, i) => ({ item, i, value: Number(val(item)) || 0, color: colorOf(opt, i) }))
    .filter((s) => s.value > 0);

function texts(opt) {
  const chart = echarts.init(null, null, { renderer: 'svg', ssr: true, width: 180, height: 180 });
  try {
    chart.setOption({ ...opt, animation: false });
    return [...chart.renderToSVGString().matchAll(/<text\b[^>]*>([^<]*)<\/text>/g)].map((m) => m[1].trim()).filter(Boolean);
  } finally {
    chart.dispose();
  }
}
const pctTexts = (opt) => texts(opt).filter((t) => t.includes('%'));
const pctLabels = (opt) =>
  pctTexts(opt).map((t) => {
    assert.match(t, /^\d+%$/, `whole percent label: ${t}`);
    return Number(t.slice(0, -1));
  });
const sorted = (xs) => [...xs].sort((a, b) => a - b);
const sum = (xs) => xs.reduce((a, b) => a + b, 0);

function tooltipText(opt, slice) {
  const tip = { ...opt.tooltip, ...pie(opt).tooltip };
  assert.equal(tip.trigger, 'item');
  assert.ok(String(tip.triggerOn ?? 'mousemove|click').includes('click'), 'opens on tap');
  assert.equal(typeof tip.formatter, 'function');
  const total = sum(drawn(opt).map((s) => s.value));
  const html = tip.formatter({
    componentType: 'series',
    seriesType: 'pie',
    seriesIndex: 0,
    name: slice.item.name,
    data: slice.item,
    value: slice.value,
    dataIndex: slice.i,
    percent: (slice.value / total) * 100,
    color: slice.color,
    marker: '',
  });
  return String(html).replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
}

test('slices are protein*4, carbs*4, fat*9 kcal in that order, in the macro token colors', () => {
  for (const tokens of [TOKENS.light, TOKENS.dark]) {
    const s = drawn(macroOption(DAY, tokens));
    assert.deepEqual(s.map((x) => x.value), [280, 360, 270]);
    assert.deepEqual(s.map((x) => x.color), [tokens.protein, tokens.carbs, tokens.fat].map((c) => c.toLowerCase()));
  }
});

test('shares are of macro calories only, whatever the logged calories say', () => {
  const opt = macroOption({ ...DAY, calories: 2000 }, tk);
  assert.deepEqual(drawn(opt).map((x) => x.value), [280, 360, 270]);
  assert.deepEqual(sorted(pctLabels(opt)), [30, 31, 39]);
});

test('percent labels sit on the slices and show no grams', () => {
  const opt = macroOption(DAY, tk);
  assert.match(String(pie(opt).label?.position), /^(inside|inner)$/);
  const all = texts(opt);
  assert.deepEqual(sorted(pctLabels(opt)), [30, 31, 39]);
  assert.ok(!all.some((t) => /\d\s*g\b/.test(t)), `grams drawn on the chart: ${all}`);
});

test('whole percentages total exactly 100 by largest remainder', () => {
  // 45.5 / 34.8 / 19.7 %: plain rounding totals 101.
  assert.deepEqual(sorted(pctLabels(macroOption(day(4095, 3132, 788), tk))), [20, 35, 45]);
  // 33.5 / 33.5 / 33 %.
  assert.deepEqual(sorted(pctLabels(macroOption(day(603, 603, 264), tk))), [33, 33, 34]);
});

test('three equal calorie shares read 34 / 33 / 33', () => {
  const opt = macroOption(day(9, 9, 4), tk);
  assert.deepEqual(drawn(opt).map((x) => x.value), [36, 36, 36]);
  assert.deepEqual(sorted(pctLabels(opt)), [33, 33, 34]);
});

test('a 0 g macro draws no slice and no label', () => {
  const opt = macroOption(day(100, 0, 40), tk);
  const s = drawn(opt);
  assert.deepEqual(s.map((x) => x.value), [400, 360]);
  assert.deepEqual(s.map((x) => x.color), [tk.protein, tk.fat].map((c) => c.toLowerCase()));
  assert.ok(!pie(opt).minAngle, 'no minimum angle that would give 0 g a slice');
  assert.deepEqual(sorted(pctLabels(opt)), [47, 53]);
});

test('a slice under 6% has no on-slice label but keeps its tooltip', () => {
  // fat 36 of 836 kcal = 4.3 %.
  const opt = macroOption(day(100, 100, 4), tk);
  const s = drawn(opt);
  assert.equal(s.length, 3);
  assert.deepEqual(pctLabels(opt), [48, 48]);
  assert.match(tooltipText(opt, s[2]), /Fat.*\b4 g\b/);
});

test('a slice of exactly 6% keeps its label', () => {
  assert.deepEqual(sorted(pctLabels(macroOption(day(705, 705, 40), tk))), [6, 47, 47]);
});

test('tooltip gives the macro name and whole grams', () => {
  const opt = macroOption(day(70.4, 89.6, 30.2), tk);
  const s = drawn(opt);
  [['Protein', 70], ['Carbs', 90], ['Fat', 30]].forEach(([name, grams], i) => {
    const text = tooltipText(opt, s[i]);
    assert.ok(text.includes(name), `${name}: ${text}`);
    assert.match(text, new RegExp(`(^|[^\\d.])${grams} g\\b`), text);
  });
});

test('reducedMotion disables animation; macros to draw means no empty text', () => {
  assert.equal(macroOption(DAY, tk, { reducedMotion: true }).animation, false);
  assert.equal(macroOption(DAY, tk).animation, true);
  assert.equal(macroEmptyText(DAY), null);
});

for (const [name, d, message] of [
  ['nothing logged', NOTHING, 'Nothing logged yet'],
  ['logged with all macros 0', NO_MACROS, 'No macros logged'],
]) {
  test(`${name}: one track-colored circle, no labels, no tooltip, "${message}"`, () => {
    for (const tokens of [TOKENS.light, TOKENS.dark]) {
      const opt = macroOption(d, tokens);
      const s = drawn(opt);
      assert.equal(s.length, 1);
      assert.equal(pie(opt).data.length, 1);
      assert.equal(s[0].color, tokens.track.toLowerCase());
      assert.deepEqual(pctTexts(opt), []);
      const s0 = pie(opt);
      const off = !(opt.tooltip || s0.tooltip) || opt.tooltip?.show === false || s0.tooltip?.show === false || s0.silent === true;
      assert.ok(off, 'no tooltip');
    }
    assert.equal(macroEmptyText(d), message);
    assert.ok(macroAlt(d).includes(message), macroAlt(d));
  });
}

test('fiber note: grams, a recorded 0, unrecorded, and absent when nothing is logged', () => {
  assert.equal(fiberNote(DAY), 'Fiber 22 g');
  assert.equal(fiberNote({ ...DAY, fiber_g: 0 }), 'Fiber 0 g');
  assert.equal(fiberNote({ ...DAY, fiber_g: null }), 'Fiber not recorded');
  assert.equal(fiberNote(NO_MACROS), 'Fiber not recorded');
  assert.ok(!fiberNote(NOTHING), `absent: ${fiberNote(NOTHING)}`);
});

function assertAlt(d, expected) {
  const alt = macroAlt(d);
  const at = expected.map(([name]) => alt.indexOf(name));
  assert.ok(at.every((p) => p >= 0), `names every macro: ${alt}`);
  assert.deepEqual(sorted(at), at, `protein, carbs, fat order: ${alt}`);
  expected.forEach(([name, pct, grams], i) => {
    const part = alt.slice(at[i], at[i + 1]);
    assert.match(part, new RegExp(`(^|[^\\d.])${pct}%`), `${name} percent: ${alt}`);
    assert.match(part, new RegExp(`(^|[^\\d.])${grams} g\\b`), `${name} grams: ${alt}`);
  });
}

test('text alternative lists each macro percent and grams', () => {
  assertAlt(DAY, [['Protein', 31, 70], ['Carbs', 39, 90], ['Fat', 30, 30]]);
  // The unlabeled small slice is still listed.
  assertAlt(day(100, 100, 4), [['Protein', 48, 100], ['Carbs', 48, 100], ['Fat', 4, 4]]);
});

test('works on the dashboard payload (demo today)', () => {
  const t = buildDashboard({ ...demoInputs('2026-10-26'), rangeDays: 30 }).today_rings;
  assert.deepEqual(drawn(macroOption(t, tk)).map((x) => x.value), [280, 360, 270]);
  assert.equal(fiberNote(t), 'Fiber 12 g');
});
