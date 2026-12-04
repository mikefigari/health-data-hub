// T3-spec. Contract pinned here:
//
// analyzeHealth.mjs exports WEEKLY_SYSTEM_PROMPT (string) and buildWeeklyUserMessage(ctx).
// Importing it needs no network/API key: the Anthropic client is built inside analyzeHealth(), not at import.
// (db.mjs creates its pg Pool lazily and the Notion client is built inside functions, so importing
//  buildWeeklyContext.mjs is also side-effect free.)
//
// buildWeeklyContext.mjs exports pure buildWeeklyContextFrom(rows, opts):
//   rows: [{ day:'YYYY-MM-DD', nutrition:{calories, goal_calories, logged_complete}, ... }]  (may span >7 days)
//   opts: { today:'YYYY-MM-DD', weighIns:[{day, weight_kg}], goals:{ target_weight_kg },
//           windowSummary?, plannedNextWeek?, notionRefs? }
//   returns ctx with at least:
//     mode:'weekly', date:today, weekStart, weekEnd   (prior Mon-Sun, LA)
//     nutritionWeek: weeklyDeficit() result computed over weekStart..weekEnd rows only,
//                    plus maintenance_method ('goal_calories' | 'scale_calibrated')
//     weightTrend:   weightTrend() result (latest_kg, kg_to_target, ...)
//     days, windowSummary, plannedNextWeek, notionRefs (as before)
//   ctx has no deficitAdherence / deficitAdherenceStr.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { join, dirname } from 'node:path';
import { WEEKLY_SYSTEM_PROMPT, buildWeeklyUserMessage } from '../../src/anthropic/analyzeHealth.mjs';
import { buildWeeklyContextFrom } from '../../src/utils/buildWeeklyContext.mjs';

const here = dirname(fileURLToPath(import.meta.url));
const addDays = (d, n) => { const t = new Date(d + 'T00:00:00Z'); t.setUTCDate(t.getUTCDate() + n); return t.toISOString().slice(0, 10); };

// Maintenance pinned to 2600 so the fixture deficits stay at 600 (production default is 2400).
process.env.MAINTENANCE_KCAL = '2600';
delete process.env.WEEKLY_LOSS_TARGET_KG;

// T1-spec (calorie recalibration 2026-12-03): the prompt states the configured rate, daily and
// weekly targets. Import a fresh copy with a controlled env so module-load reads see it.
let fresh = 0;
async function promptWith(env) {
  const keys = ['MAINTENANCE_KCAL', 'WEEKLY_LOSS_TARGET_KG'];
  const saved = Object.fromEntries(keys.map((k) => [k, process.env[k]]));
  for (const k of keys) {
    if (env[k] === undefined) delete process.env[k]; else process.env[k] = env[k];
  }
  try {
    const url = pathToFileURL(join(here, '..', '..', 'src', 'anthropic', 'analyzeHealth.mjs')).href + `?t1wp=${++fresh}`;
    const p = (await import(url)).WEEKLY_SYSTEM_PROMPT;
    return typeof p === 'function' ? p() : p;
  } finally {
    for (const k of keys) {
      if (saved[k] === undefined) delete process.env[k]; else process.env[k] = saved[k];
    }
  }
}
const has = (s, re) => assert.match(s, re);
const hasNot = (s, re) => assert.doesNotMatch(s, re);

// 2026-10-24 .. 2026-11-03; in-week (10-26..11-01) = 2000 kcal vs goal 2600 (deficit 600); outside = 5000 kcal.
const rows = Array.from({ length: 11 }, (_, i) => {
  const day = addDays('2026-10-24', i);
  const inWeek = day >= '2026-10-26' && day <= '2026-11-01';
  return { day, nutrition: { calories: inWeek ? 2000 : 5000, goal_calories: 2600, logged_complete: true } };
});
const weighIns = [
  { day: '2026-10-20', weight_kg: 104 }, { day: '2026-10-25', weight_kg: 103.4 },
  { day: '2026-10-30', weight_kg: 102.9 }, { day: '2026-11-01', weight_kg: 102.5 },
];
const opts = { today: '2026-11-02', weighIns, goals: { target_weight_kg: 90 } };

test('(a) prompt drops stale goal/TDEE and states the default targets (0.55 kg/week, 600, 4,200)', async () => {
  assert.equal(typeof WEEKLY_SYSTEM_PROMPT, 'string');
  const p = await promptWith({});
  assert.equal(typeof p, 'string');
  hasNot(p, /27\s?kg/i);
  hasNot(p, /2,?800/);
  has(p, /(?<![\d.])0\.55\s?kg/);
  has(p, /(?<![\d,.])600(?![\d,])/);
  has(p, /(?<![\d,.])4,200(?!\d)/);
  hasNot(p, /0\.65/);
  hasNot(p, /(?<![\d,.])720(?!\d)/);
  hasNot(p, /5,?040/);
});

test('(a2) WEEKLY_LOSS_TARGET_KG=0.75 drives the prompt: 0.75 kg/week, 825 / day, 5,775 / week', async () => {
  const p = await promptWith({ WEEKLY_LOSS_TARGET_KG: '0.75' });
  has(p, /(?<![\d.])0\.75\s?kg/);
  has(p, /(?<![\d,.])825(?![\d,])/);
  has(p, /(?<![\d,.])5,775(?!\d)/);
  hasNot(p, /(?<![\d.])0\.55(?!\d)/);
  hasNot(p, /(?<![\d,.])4,200(?!\d)/);
  hasNot(p, /0\.65/);
  hasNot(p, /(?<![\d,.])720(?!\d)/);
  hasNot(p, /5,?040/);
});

test('(b) Nutrition section judges the 7-day average and states coverage + method', () => {
  for (const h of ['## Week in numbers', '## Recovery and fatigue', '## Nutrition', '## Weight and w/kg trend', '## What the data is saying']) {
    assert.ok(WEEKLY_SYSTEM_PROMPT.includes(h), `missing heading ${h}`);
  }
  const start = WEEKLY_SYSTEM_PROMPT.indexOf('## Nutrition');
  const next = WEEKLY_SYSTEM_PROMPT.indexOf('## Weight and w/kg trend');
  assert.ok(start >= 0 && next > start);
  const section = WEEKLY_SYSTEM_PROMPT.slice(start, next);
  assert.match(section, /7-day average/i);
  assert.match(section, /not (?:individual|single)(?: days?)?|never (?:individual|single)/i);
  assert.match(section, /N of 7 days logged/);
  assert.match(section, /maintenance/i);
  assert.match(section, /method/i);
  assert.doesNotMatch(WEEKLY_SYSTEM_PROMPT, /DEFICIT_ADHERENCE/);
  assert.match(WEEKLY_SYSTEM_PROMPT, /NUTRITION_WEEK/);
  assert.match(WEEKLY_SYSTEM_PROMPT, /WEIGHT_TREND/);
});

test('(c) user message carries NUTRITION_WEEK and WEIGHT_TREND JSON, no DEFICIT_ADHERENCE', () => {
  const ctx = buildWeeklyContextFrom(rows, opts);
  const msg = buildWeeklyUserMessage(ctx);
  assert.ok(msg.includes('NUTRITION_WEEK:'));
  assert.ok(msg.includes('WEIGHT_TREND:'));
  assert.ok(!msg.includes('DEFICIT_ADHERENCE:'));
  assert.match(msg, /"avg_deficit":\s*600/);
  assert.match(msg, /"latest_kg":\s*102\.5/);
  assert.match(msg, /fixed_maintenance/); // maintenance method is surfaced
  assert.ok(msg.includes('PLANNED_NEXT_WEEK:'));
});

test('(d) buildWeeklyContext source no longer has the hardcoded TDEE', () => {
  const src = readFileSync(join(here, '..', '..', 'src', 'utils', 'buildWeeklyContext.mjs'), 'utf8');
  assert.ok(!src.includes('TDEE_BASELINE'));
  assert.ok(!src.includes('computeDeficitAdherence'));
});

test('(e) buildWeeklyContextFrom reviews the prior Mon-Sun only', () => {
  const ctx = buildWeeklyContextFrom(rows, opts);
  assert.equal(ctx.mode, 'weekly');
  assert.equal(ctx.weekStart, '2026-10-26');
  assert.equal(ctx.weekEnd, '2026-11-01');
  assert.equal(ctx.nutritionWeek.n_logged, 7);
  assert.equal(ctx.nutritionWeek.n_usable, 7);
  assert.equal(ctx.nutritionWeek.avg_deficit, 600);
  assert.equal(ctx.nutritionWeek.maintenance_method, 'fixed_maintenance');
  assert.equal(ctx.nutritionWeek.target_total, 4200);
  assert.equal(ctx.weightTrend.latest_kg, 102.5);
  assert.equal(ctx.weightTrend.kg_to_target, 12.5);
  assert.ok(!('deficitAdherence' in ctx) && !('deficitAdherenceStr' in ctx));
});
