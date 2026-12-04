# Plan: Today card shows a macro pie and a fiber note in place of the protein ring
Branch: orch/today-macro-pie
## Context
- Node 22 service `dashboard/` (express, pg, ECharts 5.6, no build step). Unit tests: `npm --prefix dashboard test`.
- `fiber_g` is already a column of the `nutrition_daily` view and `dashboard_ro` can SELECT it: no migration.
- No-touch: `health_data_hub/db/`, `.github/`, `.claude/`, `dashboard/dashboard.env.example`, live env files.
- Branched from PR #18 head (4eeae58). PR #18 must be merged into main before launch (D5).
- Parallel: no
- Post-merge live steps (planner): on `raspberry-pi-health-hub`, in `/home/mike/projects/health-data-hub`, check the branch is `main`, `git pull --ff-only`, `docker compose up -d --build` in `dashboard/`; verify the page returns 200, card 1 shows the pie and fiber note, and the PR #18 values show 600 / 4,200 / 0.55.
## Decisions
- D1: Slice basis -> share of macro calories only (protein 4, carbs 4, fat 9 kcal/g); three slices total 100%; no "Other" slice. (owner)
- D2: Text -> percentages on the slices; grams only on hover or tap; fiber grams as a small note under the pie. (owner)
- D3: Empty data -> nothing logged: plain grey circle and "Nothing logged yet". Fiber unknown on every item: "Fiber not recorded", never 0 g. Fiber partly known: show the sum of known values. (owner)
- D4: Calorie ring, card header number and "Protein X% of calories" caption, Protein card and KPI tiles stay unchanged; no fiber goal. (recommended option, owner did not change it)
- D5: PR #18 merges before this hotfix. (owner)
## Assumptions
- A1: Under the pie, a key names the three colors (Protein, Carbs, Fat) with no numbers; without it a slice is identified by color only.
- A2: A slice under 6% has no on-slice label; its percent and grams stay in the tooltip.
- A3: Logged calories with zero grams of all three macros: grey circle and "No macros logged".
- A4: With nothing logged the fiber note is not shown.
- A5: The pie's protein percent (of macro calories) can differ from the header's protein percent (of logged calories); the owner chose this in D1.
- A6: Protein-ring band code in `rings.mjs` has no other caller, so it is removed with its tests.
## Default policy
- If ambiguous, follow the pure option builder pattern in `dashboard/public/js/charts/rings.mjs` and log the choice in the task's Notes.
- Colors come from `tokens.protein`, `tokens.carbs`, `tokens.fat`, `tokens.track` (`dashboard/public/js/core.mjs:3`); add no hex values.
- Grams and percentages are whole numbers.
- Add no dependencies and no env vars.
- Report needs-decision only for: user-visible behavior not covered above, data loss, security, cost, or a spec test that looks wrong.
## Tasks
### T1: Send today's carbs, fat and fiber grams in the dashboard payload [model: sonnet] [risk: normal] [review: tests] [status: done] [deps: none]
**Outcome**: `/api/dashboard` `today_rings` carries `carbs_g`, `fat_g` and `fiber_g` for today, in live and demo mode.
**Files**: `dashboard/src/queries.mjs` (`NUTRITION_SQL`: add `fiber_g`), `dashboard/src/aggregate.mjs` (`today_rings` near :200; `evalDay` near :70 already reads `c`, `f` and `row`), `dashboard/src/demo.mjs` (nutrition rows near :45-75: add `fiber_g`, today's row included)
**Non-goals**: No new fields on `nutrition.days` or weeks; no UI change; no migration; keep `protein_pct` and `protein_g`.
**Acceptance tests**: `dashboard/test/unit/aggregate.test.mjs` (update the exact-object `today_rings` tests near :208-231): logged today gives whole-gram `carbs_g` and `fat_g`; `fiber_g` rounds to whole grams; `fiber_g` is null when the row's fiber is null; a recorded 0 stays 0; nothing logged gives `carbs_g` 0, `fat_g` 0, `fiber_g` null. `dashboard/test/unit/api.test.mjs`: the nutrition query names `fiber_g`. `dashboard/test/unit/demo.test.mjs`: demo `today_rings.fiber_g` is a number above 0.
**Done-when**: `npm --prefix dashboard test`
**Decision rule**: If `fiber_g` arrives as a string from pg, convert it with the existing `num()` helper in `aggregate.mjs`.
**Notes**:
- `today_rings.fiber_g` is null when nothing is logged or fiber is unrecorded; a recorded 0 stays 0.
- Demo fiber is 12 g today and carbs/10 on past days, so the random sequence is unchanged.
Metrics: attempts=1 fix=0 review=none blocked=none
### T2: Replace the protein ring with a macro pie and fiber note [model: sonnet] [risk: normal] [review: full] [status: done] [deps: T1]
**Outcome**: Card 1 shows the calorie ring beside a pie of protein, carbs and fat, with percentages on the slices, grams on hover or tap, a color key and a fiber note.
**Files**: `dashboard/public/js/charts/macros.mjs` (new; pure builders in the style of `charts/rings.mjs`, using `frame` and `isNum` from `charts/common.mjs`, tooltip styling from `axisTooltip` at `common.mjs:131` with `trigger: 'item'`), `dashboard/public/js/app.mjs` (`RINGS`, `BUILDERS['today:protein']`, `ringsBody`), `dashboard/public/js/charts/rings.mjs` (remove `isBand` and both band branches), `dashboard/public/css/app.css` (ring rules near :315-347 and :540), `dashboard/README.md` (:8 "calorie and protein rings")
**Non-goals**: No change to the calorie ring's output, `core.mjs` `cardStat`, KPI tiles, other cards, or `src/`.
**Acceptance tests**: `dashboard/test/unit/charts-macros.test.mjs` (new): slices are P*4, C*4, F*9 in that order with the three token colors; whole percentages total exactly 100 (largest remainder), including three equal calorie shares; a 0 g macro draws no slice; slices under 6% hide the label; the tooltip text gives the macro name and whole grams; nothing logged gives one `tokens.track` slice, no labels, no tooltip, text "Nothing logged yet"; logged with all macros 0 gives the same circle with "No macros logged"; fiber note is "Fiber 22 g" for 22, "Fiber 0 g" for 0, "Fiber not recorded" for null when logged, and absent when not logged; the text alternative for the chart lists each macro's percent and grams. `dashboard/test/unit/charts-nutrition.test.mjs`: delete the two protein band-ring tests near :512-545; the calorie ring test stays.
**Done-when**: `npm --prefix dashboard test`
**Decision rule**: If labels inside the slices need a text color, use `tokens.card`.
**Notes**:
- The 6% label cutoff uses the shown whole percent; when empty, the message replaces the color key.
- Added .dot--carbs/.dot--fat and top-aligned the figures.
Metrics: attempts=1 fix=0 review=PASS blocked=none
