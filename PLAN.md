# Plan: recalibrated calorie defaults everywhere (maintenance 2400, 600 kcal/day deficit)
Branch: orch/calorie-defaults
## Context
- Node 22 services `notion-reporter/` and `dashboard/`; unit tests: `npm --prefix <dir> test` (`node --test`).
- Live values already applied on the Pi on 2026-12-03: `nutrition_goals` row (base 1800, effective 2026-12-03), `MAINTENANCE_KCAL=2400` and `PLAN_KG_PER_WEEK=0.5455` in dashboard.env, `MAINTENANCE_KCAL=2400` and `WEEKLY_LOSS_TARGET_KG=0.5455` in notion-reporter/.env.
- Still old: code defaults (2620 / 0.6545) and hardcoded 720 / 5,040 / 0.65 text in the report prompts.
- No-touch: `health_data_hub/db/` (seed rows are history), `.github/`, `.claude/`, live env files.
- `dashboard/dashboard.env.example` is a protected path, so the merge gate will hold the PR for the owner.
- Parallel: no
- Post-merge live steps (planner): on `raspberry-pi-health-hub`, in `/home/mike/projects/health-data-hub`, check the branch is `main`, `git pull --ff-only`, then `docker compose up -d --build` in `dashboard/`; verify the dashboard page returns 200 and the weekly prompt shows 600 / 4,200 / 0.55. Cron runs notion-reporter from the checkout, so it needs no restart.
## Decisions
- D1: New values -> maintenance 2400 kcal, planned loss 0.5455 kg/week (600 kcal/day, 4,200 kcal/week). Goal base 1800 lives only in `nutrition_goals`. (owner, 2026-12-03)
## Assumptions
- A1: Migration and schema seed rows (2620) stay: they record history, and the live goals table is already updated.
- A2: Demo data in `dashboard/src/demo.mjs`, roadmap pace caps and integration-test fixtures stay: none of them feed live numbers.
- A3: Prompt text reads the numbers from `nutritionWeek.mjs` functions, so a later env change needs no prompt edit.
## Default policy
- If ambiguous, follow the `${maintenanceKcal()}` interpolation at `notion-reporter/src/anthropic/analyzeHealth.mjs:186` and log the choice in the task's Notes.
- Show the weekly rate with 2 decimals (0.55) and kcal totals with a thousands separator (4,200).
- Add no new env vars and no new dependencies.
- Report needs-decision only for: user-visible behavior not covered above, data loss, security, cost, or a spec test that looks wrong.
## Tasks
### T1: Use the recalibrated calorie values in code defaults and report prompts [model: sonnet] [risk: high] [review: full] [status: done] [deps: none]
**Outcome**: With no env overrides, both services use maintenance 2400 and 0.5455 kg/week, and the weekly report prompt states the configured rate, daily target and weekly target.
**Files**: `notion-reporter/src/utils/nutritionWeek.mjs` (defaults at :10 and :18; update the date in the comment at :14), `notion-reporter/src/anthropic/analyzeHealth.mjs` (`WEEKLY_SYSTEM_PROMPT` hardcodes 0.65, 720 and 5,040; use `lossRateKgPerWeek()` and `weeklyTargetKcal()`; the commented-out daily prompt also holds 720, 0.65 and 2,620: leave it), `dashboard/src/config.mjs` (:2-3), `dashboard/dashboard.env.example` (:13-14), `dashboard/README.md` (:51-52)
**Non-goals**: No change to migrations, schema, `demo.mjs`, roadmap paces, or the formula for any figure.
**Acceptance tests**: `notion-reporter/test/unit/weekly_prompt.test.mjs`, `notion-reporter/test/unit/constants.test.mjs`, `notion-reporter/test/unit/nutritionWeek.test.mjs`, `dashboard/test/unit/constants.test.mjs`, `dashboard/test/unit/app.test.mjs`: defaults are 2400 and 0.5455; default weekly target is 4200 and daily 600; the weekly prompt contains 0.55, 600 and 4,200 and none of 0.65, 720, 5,040; with `WEEKLY_LOSS_TARGET_KG=0.75` the prompt shows 0.75, 825 and 5,775; the single-source literal test covers 2400 and 0.5455. Update older assertions that pin the old defaults; tests that pass 2620 as explicit input stay.
**Done-when**: `npm --prefix notion-reporter test && npm --prefix dashboard test`
**Decision rule**: If 2400 appears as an unrelated literal under `dashboard/src` or `dashboard/public/js`, narrow the single-source test to exclude that exact line and record it in Notes.
**Notes**: Weekly prompt shows rate to 2 decimals and daily = round(weeklyTargetKcal()/7); commented daily prompt untouched.
Updated default-pinned assertions in non-spec dashboard/test/unit/aggregate.test.mjs.
Lesson (logged): when a task changes a default value, rewrite the comment that explains where it came from, not just its date | config defaults with source comments
Metrics: attempts=2 fix=1 review=FIX blocked=none
