# Plan: self-updating "Road to 700" callout on the Notion Fitness page
Branch: orch/peloton-widget
## Context
- Stack: Python 3 package `health_data_hub/`, Postgres via `health_data_hub.utils.db_connect.get_connection`, Notion via `notion_client.Client` (`notion_version="2022-06-28"`). Tests: `venv/Scripts/python -m pytest -q` (no live DB or network; fake the cursor and client as in `tests/test_peloton_milestone.py`). Lint: `venv/Scripts/python -m ruff check .`.
- New rides arrive through `sync_specific_workout` (`health_data_hub/integrations/notion/notion_strava_sync.py:566`); its Peloton branch is at `:579-588`.
- Ride number, offset and Peloton SQL condition: `health_data_hub/integrations/notion/peloton_milestone.py` (`_peloton_cond`, `_LAST_RIDES_SQL`, `peloton_ride_number`, `milestone_progress`, CLI at the bottom).
- Today's callout on the Fitness page (page id `cdad6aa791ff4c3cb60bb1717d36b873`), ride 675 on 2026-11-25: a callout with a bicyclist icon and color blue_bg holding, in order: title `LVL 7 · Road to 700` (bold) + ` — ` + `75%` (code) + ` · ` + `25 rides to go` (bold); a block equation bar; `🗓️ ETA Jan 22 · 13 rides in the last 30 days (3.0 per week)` with `ETA Jan 22` bold; `Ride 675 · next checkpoint 680 in 5` with `680` bold; `🏆 100 · 🏆 200 · 🏆 300 · 🏆 400 · 🏆 500 · 🏆 600 · 🔒 700` with `700` bold.
- Bar equation at 75%: `\textcolor{#F76707}{` + 15 x `\rule{9pt}{18pt}\kern{2pt}` + `}\textcolor{#CED4DA}{` + 5 x the same segment + `}`.
- No-touch: `health_data_hub/db/`, migrations, `.github/`, `.claude/`, env files, `dashboard/`.
- Parallel: no
- Post-merge live steps (planner, with the owner's OK): `ssh raspberry-pi-health-hub`, `git pull --ff-only` in `/home/mike/projects/health-data-hub`, `sudo systemctl restart health-data-hub`, then `set -a; . /home/mike/.config/health-data-hub/prod.env; set +a; .venv/bin/python -m health_data_hub.integrations.notion.peloton_widget`. If Notion returns object_not_found, the owner connects the integration to the Fitness page and the command is run again.
## Decisions
- D1: When it updates -> after each new Peloton ride in `sync_specific_workout`, plus a manual CLI (`--dry-run` supported). No daily schedule.
- D2: Numbers -> ride number n = latest Peloton ride (count + offset), not the synced workout, so an out-of-order sync cannot move the widget backwards. next = ceil(n/100)*100; level = next // 100; rides to go = next - n; percent = round(milestone_progress(n)*100); filled segments = percent // 5 of 20 (an empty color group is omitted).
- D3: Pace -> count = Peloton rides with `workout_date > today - 30 days` (today = `date.today()` on the host); per week = count/30*7 with 1 decimal; ETA = today + ceil(rides_to_go*30/count) days, shown as `Jan 22` (add `, YYYY` only when 365 days or more away).
- D4: Checkpoint -> the next multiple of 10 strictly above n (675 -> 680 in 5; 680 -> 690 in 10).
- D5: Trophies -> `🏆 m` for every multiple of 100 reached (m <= n), then `🔒 next` with next bold when n < next.
- D6: Edge text -> on n % 100 == 0 the title shows that milestone, 100%, `0 rides to go`, all 20 segments filled, line 3 starts with a bold `🎉 Milestone reached` in place of the ETA, and no lock entry. With 0 rides in 30 days (and not on a milestone) line 3 starts `🗓️ ETA —`. Use `1 ride` (singular) for a count of 1, in both `to go` and `in the last 30 days`.
- D7: Finding the callout -> among the page's top-level blocks and blocks inside column_list/column, the first callout whose own text or direct children text contains `Road to `. Page id from env `NOTION_FITNESS_PAGE_ID`, default `cdad6aa791ff4c3cb60bb1717d36b873`. No callout found -> log a warning and change nothing; never create a callout.
- D8: Write order -> append the new equation and three paragraphs to the callout first, then set its rich_text to the title, then delete only the old direct children of type paragraph or equation. Icon, color and other child block types stay. A failed append leaves the old callout unchanged.
- D9: Failure -> a widget error logs a warning and never breaks the workout sync or the milestone email.
## Assumptions
- A1: The callout body is machine-managed; hand-typed paragraphs inside it are replaced. Safe: it holds only the generated widget today.
- A2: Between rides the ETA and 30-day count stay as of the last ride; the owner asked for an update after each ride.
## Default policy
- If ambiguous, follow the existing pattern in `health_data_hub/integrations/notion/peloton_milestone.py` and log the choice in the task's Notes.
- Pure text builders take plain values (n, count, today) and return Notion block dicts; DB and Notion calls stay in separate functions.
- Log through `logging.getLogger(__name__)`; the CLI `__main__` calls `setup_logging()`.
- Close every DB connection in `finally`. No new dependencies.
- Tests that call `sync_specific_workout` fake the widget update, so no test reaches a real database or Notion.
- Report needs-decision only for: user-visible behavior not covered above, data loss, security, cost, or a spec test that looks wrong.
## Tasks
### T1: Rewrite the Fitness page callout after each Peloton ride [model: sonnet] [risk: high] [review: full] [status: done] [deps: none]
**Outcome**: After a new Peloton ride syncs, the "Road to" callout on the Fitness page shows the current ride number, bar, percent, rides to go, ETA, 30-day pace, checkpoint and trophies in the current layout.
**Files**: `health_data_hub/integrations/notion/peloton_widget.py` (new: `build_widget(n, rides_30d, today)` returning `(title_rich_text, child_blocks)`, `fetch_widget_stats()` returning `(n, rides_30d)` or None, `update_widget(notion=None, page_id=None, dry_run=False)`, CLI), `health_data_hub/config/settings.py` (add `NOTION_FITNESS_PAGE_ID` beside `:85`), `health_data_hub/integrations/notion/notion_strava_sync.py` (call `update_widget` in the Peloton branch `:579-588` in its own try/except), `tests/test_peloton_widget.py` (new), `tests/test_peloton_milestone.py` (fake the widget in the `sync_specific_workout` tests at `:310-320`)
**Non-goals**: no change to ride counting, the offset, the email, the database properties, `upsert_workout` or bulk `sync_to_notion`; no scheduler job; no callout creation.
**Acceptance tests**: `tests/test_peloton_widget.py`: for n=675, rides=13, today=2026-11-25 the plain text of the title and three lines equals the layout in Context (ETA `Jan 22`, `3.0 per week`), with the stated bold and code annotations, and the equation has 15 orange and 5 grey segments; n=677 gives 77%, 23 to go, 15 segments; n=699 gives `1 ride to go`; n=700 and n=701 follow D6 and D2; checkpoint cases 675, 680, 695; rides=0 and rides=1 text; ETA year suffix. With a fake client: finds the callout at top level and inside columns; no match changes nothing and warns; calls run in D8 order; only old paragraph and equation children are deleted; append failure leaves rich_text and old children untouched; dry_run writes nothing; paginated `blocks.children.list` is followed. Sync: a Peloton ride calls `update_widget` once, a non-Peloton ride does not, and an exception from it is logged while the sync and email still happen.
**Done-when**: `venv/Scripts/python -m pytest -q tests/test_peloton_widget.py tests/test_peloton_milestone.py tests/test_milestone_progress.py tests/test_notion_peloton_icon.py && venv/Scripts/python -m ruff check .`
**Decision rule**: if the Notion block shape is unclear, use the 2022-06-28 block API shapes (`callout.rich_text`, `equation.expression`, `paragraph.rich_text`); never delete a block that is not a direct child of the matched callout.
**Notes**:
- Sync passes its client to update_widget (own try, after email); it returns False on no rides/no callout.
- Zero-pace "ETA —" and "Milestone reached" are bold; --dry-run reads DB and Notion, writes nothing.
Metrics: attempts=1 fix=0 review=PASS blocked=none
