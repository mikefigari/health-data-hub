"""Rewrite the "Road to" callout on the Notion Fitness page.

The numbers follow the latest Peloton ride in the DB (count + offset), plus the
ride pace over the last 30 days.
"""
from __future__ import annotations

import argparse
import logging
from datetime import date, timedelta

from notion_client import Client

from health_data_hub.config.settings import (
    NOTION_FITNESS_PAGE_ID,
    NOTION_TOKEN,
    PELOTON_RIDE_OFFSET,
)
from health_data_hub.integrations.notion.peloton_milestone import (
    NOTION_SDK_VERSION,
    _peloton_cond,
    milestone_progress,
)
from health_data_hub.utils.db_connect import get_connection

logger = logging.getLogger(__name__)

PACE_DAYS = 30
BAR_SEGMENTS = 20
CALLOUT_MARKER = "Road to "

_SEGMENT = r"\rule{9pt}{18pt}\kern{2pt}"
_FILLED_COLOR = "#F76707"
_EMPTY_COLOR = "#CED4DA"
# Block types the widget writes, and therefore the only ones it replaces.
_REPLACED_TYPES = ("paragraph", "equation")

_STATS_SQL = f"""
SELECT count(*), count(*) FILTER (WHERE workout_date > %s)
FROM notion_workouts_view
WHERE {_peloton_cond("")}
"""


# -------------------------------------------------------------------
# Text builders
# -------------------------------------------------------------------

def _text(content: str, **annotations: bool) -> dict:
    item: dict = {"type": "text", "text": {"content": content}}
    if annotations:
        item["annotations"] = annotations
    return item


def _paragraph(rich_text: list[dict]) -> dict:
    return {"object": "block", "type": "paragraph", "paragraph": {"rich_text": rich_text}}


def _rides(count: int) -> str:
    return "1 ride" if count == 1 else f"{count} rides"


def _bar_expression(filled: int) -> str:
    groups = ((_FILLED_COLOR, filled), (_EMPTY_COLOR, BAR_SEGMENTS - filled))
    return "".join(
        rf"\textcolor{{{color}}}{{{_SEGMENT * count}}}" for color, count in groups if count
    )


def _eta_text(to_go: int, rides_30d: int, today: date) -> str:
    if rides_30d <= 0:
        return "ETA —"
    days = -(-to_go * PACE_DAYS // rides_30d)
    eta = today + timedelta(days=days)
    text = f"ETA {eta:%b} {eta.day}"
    if days >= 365:
        text += f", {eta.year}"
    return text


def build_widget(n: int, rides_30d: int, today: date) -> tuple[list[dict], list[dict]]:
    """(title_rich_text, child_blocks) for ride number n."""
    nxt = -(-n // 100) * 100
    to_go = nxt - n
    percent = round(milestone_progress(n) * 100)

    title = [
        _text(f"LVL {nxt // 100} · Road to {nxt}", bold=True),
        _text(" — "),
        _text(f"{percent}%", code=True),
        _text(" · "),
        _text(f"{_rides(to_go)} to go", bold=True),
    ]

    equation = {
        "object": "block",
        "type": "equation",
        "equation": {"expression": _bar_expression(percent * BAR_SEGMENTS // 100)},
    }

    if to_go == 0:
        pace = [_text("\U0001F389 Milestone reached", bold=True)]
    else:
        pace = [
            _text("\U0001F5D3️ "),
            _text(_eta_text(to_go, rides_30d, today), bold=True),
        ]
    per_week = rides_30d / PACE_DAYS * 7
    pace.append(
        _text(f" · {_rides(rides_30d)} in the last {PACE_DAYS} days ({per_week:.1f} per week)")
    )

    checkpoint = (n // 10 + 1) * 10
    check = [
        _text(f"Ride {n} · next checkpoint "),
        _text(str(checkpoint), bold=True),
        _text(f" in {checkpoint - n}"),
    ]

    reached = " · ".join(f"\U0001F3C6 {m}" for m in range(100, n + 1, 100))
    if to_go == 0:
        trophies = [_text(reached)]
    else:
        lead = f"{reached} · " if reached else ""
        trophies = [_text(f"{lead}\U0001F512 "), _text(str(nxt), bold=True)]

    return title, [equation, _paragraph(pace), _paragraph(check), _paragraph(trophies)]


# -------------------------------------------------------------------
# DB
# -------------------------------------------------------------------

def fetch_widget_stats(today: date | None = None) -> tuple[int, int] | None:
    """(latest ride number, rides in the last 30 days), or None with no rides."""
    since = (today or date.today()) - timedelta(days=PACE_DAYS)
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(_STATS_SQL, (since,))
            row = cur.fetchone()
    finally:
        conn.close()
    if not row or not row[0]:
        return None
    return int(row[0]) + PELOTON_RIDE_OFFSET, int(row[1])


# -------------------------------------------------------------------
# Notion
# -------------------------------------------------------------------

def _list_children(notion, block_id: str) -> list[dict]:
    results: list[dict] = []
    kwargs: dict = {"block_id": block_id, "page_size": 100}
    while True:
        resp = notion.blocks.children.list(**kwargs)
        results.extend(resp.get("results", []))
        if not resp.get("has_more"):
            return results
        kwargs["start_cursor"] = resp["next_cursor"]


def _plain_text(rich_text: list[dict]) -> str:
    return "".join(
        item.get("plain_text") or (item.get("text") or {}).get("content", "")
        for item in rich_text
    )


def _block_text(block: dict) -> str:
    """A block's own rich text, without its children."""
    return _plain_text((block.get(block.get("type")) or {}).get("rich_text") or [])


def _find_callout(notion, block_id: str) -> tuple[dict, list[dict]] | None:
    """First matching (callout, direct children), searching through columns."""
    for block in _list_children(notion, block_id):
        btype = block.get("type")
        if btype == "callout":
            children = _list_children(notion, block["id"]) if block.get("has_children") else []
            if any(CALLOUT_MARKER in _block_text(b) for b in [block, *children]):
                return block, children
        elif btype in ("column_list", "column"):
            found = _find_callout(notion, block["id"])
            if found:
                return found
    return None


def update_widget(notion=None, page_id: str | None = None, dry_run: bool = False) -> bool:
    """Rewrite the callout. Returns False when nothing could be updated."""
    today = date.today()
    stats = fetch_widget_stats(today)
    if stats is None:
        logger.warning("[Peloton] No Peloton rides found; widget not updated")
        return False
    title, children = build_widget(*stats, today)

    if notion is None:
        notion = Client(auth=NOTION_TOKEN, notion_version=NOTION_SDK_VERSION)
    page_id = page_id or NOTION_FITNESS_PAGE_ID
    found = _find_callout(notion, page_id)
    if found is None:
        logger.warning(f"[Peloton] No '{CALLOUT_MARKER.strip()}' callout on page {page_id}")
        return False
    callout, old_children = found

    if dry_run:
        lines = [_plain_text(title)]
        lines += [_block_text(b) for b in children if b["type"] == "paragraph"]
        logger.info(f"[Peloton] DRY RUN callout {callout['id']}:\n" + "\n".join(lines))
        return True

    # Append first: if it fails, the old callout stays as it was.
    notion.blocks.children.append(block_id=callout["id"], children=children)
    notion.blocks.update(block_id=callout["id"], callout={"rich_text": title})
    for block in old_children:
        if block.get("type") in _REPLACED_TYPES:
            notion.blocks.delete(block_id=block["id"])
    logger.info(f"[Peloton] Widget updated: ride {stats[0]}")
    return True


if __name__ == "__main__":
    from health_data_hub.utils.logging_config import setup_logging

    setup_logging()
    parser = argparse.ArgumentParser(description="Update the Fitness page Peloton callout")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    update_widget(dry_run=args.dry_run)
