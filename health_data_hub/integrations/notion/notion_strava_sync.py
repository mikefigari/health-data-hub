from __future__ import annotations

"""
Sync workout data from Postgres into a Notion database.

Sources:
- Postgres view: notion_workouts_view
Targets:
- Notion database: NOTION_WORKOUT_DB_ID
"""

import argparse
import logging
import mimetypes
import os
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import requests
from notion_client import Client
from psycopg2.extras import RealDictCursor

from health_data_hub.config.settings import (
    NOTION_POWERZONE_DATE_PROP,
    NOTION_POWERZONE_DB_ID,
    NOTION_TOKEN,
    NOTION_WORKOUT_DB_ID,
)
from health_data_hub.etl.transform.power_zone_graph import (
    generate_power_zone_graph,
    generate_weekly_zone_summary_graph,
)
from health_data_hub.integrations.notion.powerzone_week import (
    find_or_create_week_page,
    ride_local_date,
)
from health_data_hub.utils.db_connect import get_connection

logger = logging.getLogger(__name__)

# settings.py snapshots env at first import; re-read so a later-set env still works.
NOTION_TOKEN = NOTION_TOKEN or os.getenv("NOTION_TOKEN")
NOTION_WORKOUT_DB_ID = NOTION_WORKOUT_DB_ID or os.getenv("NOTION_WORKOUT_DB_ID")

if not NOTION_TOKEN or not NOTION_WORKOUT_DB_ID:
    raise RuntimeError("Missing Notion configuration in environment.")

DRY_RUN = os.getenv("NOTION_DRY_RUN", "0") == "1"
NOTION_SDK_VERSION = "2022-06-28"
NOTION_FILE_UPLOAD_VERSION = "2026-03-11"
NOTION_API_BASE = "https://api.notion.com/v1"
PELOTON_TEMPLATE_PAGE_ID = "260993b90201801e8a8cc4720b2234ef"
POWER_ZONE_GRAPH_CAPTION = "Power Zone Graph"
WEEKLY_ZONE_SUMMARY_CAPTION = "Weekly Zone Summary"
CYCLING_SPORT_TYPES = {
    "ride",
    "virtualride",
    "ebikeride",
    "handcycleride",
    "gravelride",
}


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------

def safe_round(value, digits: int = 0):
    if value is None:
        return None
    try:
        return round(float(value), digits)
    except Exception:
        return None



def seconds_to_minutes(seconds):
    if seconds is None:
        return None
    try:
        return round(seconds / 60)
    except Exception:
        return None



def determine_tag(row: dict) -> str:
    """
    Tag source device based on elevation.

    If elevation is zero, assume Peloton.
    If elevation is positive or missing, assume Garmin.
    """
    elevation = row.get("elevation_meters")

    if elevation is None:
        return "Garmin Edge 530"

    if elevation == 0:
        return "Peloton Bike"

    return "Garmin Edge 530"



def _is_cycling_workout(row: dict) -> bool:
    sport_type = (row.get("sport_type") or "").replace(" ", "").lower()
    return sport_type in CYCLING_SPORT_TYPES or sport_type.endswith("ride")



def _notion_headers(content_type: str = "application/json") -> dict:
    return {
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Notion-Version": NOTION_FILE_UPLOAD_VERSION,
        "Content-Type": content_type,
    }



def _upload_file_to_notion(file_path: Path) -> str:
    create_resp = requests.post(
        f"{NOTION_API_BASE}/file_uploads",
        headers=_notion_headers(),
        json={},
        timeout=30,
    )
    create_resp.raise_for_status()
    upload = create_resp.json()
    upload_id = upload["id"]

    with file_path.open("rb") as fh:
        send_resp = requests.post(
            f"{NOTION_API_BASE}/file_uploads/{upload_id}/send",
            headers={
                "Authorization": f"Bearer {NOTION_TOKEN}",
                "Notion-Version": NOTION_FILE_UPLOAD_VERSION,
            },
            files={"file": (file_path.name, fh, "image/png")},
            timeout=120,
        )
    send_resp.raise_for_status()
    return upload_id



def _upload_bytes_to_notion(data: bytes, filename: str, content_type: str) -> str:
    create_resp = requests.post(
        f"{NOTION_API_BASE}/file_uploads",
        headers=_notion_headers(),
        json={},
        timeout=30,
    )
    create_resp.raise_for_status()
    upload_id = create_resp.json()["id"]

    send_resp = requests.post(
        f"{NOTION_API_BASE}/file_uploads/{upload_id}/send",
        headers={
            "Authorization": f"Bearer {NOTION_TOKEN}",
            "Notion-Version": NOTION_FILE_UPLOAD_VERSION,
        },
        files={"file": (filename, data, content_type)},
        timeout=120,
    )
    send_resp.raise_for_status()
    return upload_id


_peloton_icon_cache: dict | None = None


def _peloton_template_icon() -> dict | None:
    """Fetch (once per process) the Peloton template page's icon.

    Returns {"icon": <notion icon>, "bytes": ..., "filename": ..., "content_type": ...}
    for a file icon (bytes downloaded), or {"icon": <icon>} for emoji/external.
    Returns None (not cached) when the template has no icon or a fetch fails.
    """
    global _peloton_icon_cache
    if _peloton_icon_cache is not None:
        return _peloton_icon_cache

    resp = requests.get(
        f"{NOTION_API_BASE}/pages/{PELOTON_TEMPLATE_PAGE_ID}",
        headers=_notion_headers(),
        timeout=30,
    )
    resp.raise_for_status()
    icon = resp.json().get("icon")
    if not icon:
        logger.warning("[Notion] Peloton template page has no icon")
        return None

    if icon.get("type") == "file":
        url = icon["file"]["url"]
        dl = requests.get(url, timeout=60)
        dl.raise_for_status()
        filename = Path(urlparse(url).path).name or "peloton-icon.png"
        content_type = mimetypes.guess_type(filename)[0] or "image/png"
        _peloton_icon_cache = {
            "icon": icon,
            "bytes": dl.content,
            "filename": filename,
            "content_type": content_type,
        }
    else:
        _peloton_icon_cache = {"icon": icon}
    return _peloton_icon_cache


def _apply_peloton_icon(page_id: str, current_icon: dict | None):
    """Set the Peloton template icon on a page whose icon is empty."""
    if current_icon:
        return
    template = _peloton_template_icon()
    if not template:
        return
    if "bytes" in template:
        upload_id = _upload_bytes_to_notion(
            template["bytes"], template["filename"], template["content_type"]
        )
        icon_payload = {"type": "file_upload", "file_upload": {"id": upload_id}}
    else:
        icon_payload = template["icon"]
    response = requests.patch(
        f"{NOTION_API_BASE}/pages/{page_id}",
        headers=_notion_headers(),
        json={"icon": icon_payload},
        timeout=30,
    )
    response.raise_for_status()


def _set_page_cover(page_id: str, file_upload_id: str):
    response = requests.patch(
        f"{NOTION_API_BASE}/pages/{page_id}",
        headers=_notion_headers(),
        json={
            "cover": {
                "type": "file_upload",
                "file_upload": {"id": file_upload_id},
            }
        },
        timeout=30,
    )
    response.raise_for_status()



def _iter_page_children(page_id: str):
    next_cursor = None
    while True:
        params = {"page_size": 100}
        if next_cursor:
            params["start_cursor"] = next_cursor

        response = requests.get(
            f"{NOTION_API_BASE}/blocks/{page_id}/children",
            headers=_notion_headers(),
            params=params,
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json()

        for block in payload.get("results", []):
            yield block

        if not payload.get("has_more"):
            break
        next_cursor = payload.get("next_cursor")


def _find_power_zone_graph_block_id(page_id: str) -> str | None:
    for block in _iter_page_children(page_id):
        if block.get("type") != "image":
            continue

        caption = block.get("image", {}).get("caption", [])
        caption_text = "".join(part.get("plain_text", "") for part in caption).strip()
        if caption_text == POWER_ZONE_GRAPH_CAPTION:
            return block.get("id")
    return None


def _upsert_power_zone_graph_block(page_id: str, file_upload_id: str):
    existing_block_id = _find_power_zone_graph_block_id(page_id)

    if existing_block_id:
        delete_response = requests.delete(
            f"{NOTION_API_BASE}/blocks/{existing_block_id}",
            headers=_notion_headers(),
            timeout=30,
        )
        delete_response.raise_for_status()

    response = requests.patch(
        f"{NOTION_API_BASE}/blocks/{page_id}/children",
        headers=_notion_headers(),
        json={
            "children": [
                {
                    "object": "block",
                    "type": "image",
                    "image": {
                        "type": "file_upload",
                        "file_upload": {"id": file_upload_id},
                        "caption": [
                            {
                                "type": "text",
                                "text": {"content": POWER_ZONE_GRAPH_CAPTION},
                            }
                        ],
                    },
                }
            ]
        },
        timeout=30,
    )
    response.raise_for_status()


def _sync_power_zone_cover(page_id: str, workout_id: int):
    graph = generate_power_zone_graph(workout_id)
    if graph is None:
        logger.info(f"[Notion] No power-zone graph available for workout {workout_id}; skipping cover upload.")
        return

    file_upload_id = _upload_file_to_notion(Path(graph["output_path"]))
    _upsert_power_zone_graph_block(page_id, file_upload_id)
    logger.info(f"[Notion] Attached power-zone graph to workout {workout_id}")


# -------------------------------------------------------------------
# Database fetch helpers
# -------------------------------------------------------------------

def fetch_workouts_since(since_date: date):
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT *
                FROM notion_workouts_view
                WHERE workout_date >= %s
                ORDER BY workout_date ASC
                """,
                (since_date,),
            )
            return cur.fetchall()
    finally:
        conn.close()



def fetch_summary_row(workout_id: int):
    """
    Return a single summary row from notion_workouts_view for the given workout id.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT *
                FROM notion_workouts_view
                WHERE workout_id = %s
                """,
                (workout_id,),
            )
            return cur.fetchone()
    finally:
        conn.close()


# -------------------------------------------------------------------
# Notion property mapping
# -------------------------------------------------------------------

def build_properties(row: dict) -> dict:
    name = row.get("name") or "Untitled workout"
    tag_value = determine_tag(row)

    return {
        "Name": {"title": [{"text": {"content": name}}]},
        "Workout ID": {"number": row.get("workout_id")},
        "Avg Cadence": {"number": row.get("avg_cadence")},
        "Avg Heart Rate": {"number": row.get("avg_heart_rate")},
        "Avg Speed": {"number": safe_round(row.get("avg_speed_mph"), 1)},
        "Max Speed": {"number": safe_round(row.get("max_speed_mph"), 1)},
        "Avg Watts": {"number": row.get("avg_watts")},
        "Max Watts": {"number": row.get("max_watts")},
        "Normalized Power": {"number": row.get("normalized_power")},
        "TSS": {"number": safe_round(row.get("tss"), 0)},
        "Distance": {"number": row.get("distance_miles")},
        "Elevation": {"number": row.get("elevation_meters")},
        "Duration": {"number": seconds_to_minutes(row.get("duration_seconds"))},
        "Kj": {"number": safe_round(row.get("kj"), 0)},
        "Workout Date": {"date": {"start": str(row.get("workout_date"))}},
        "Tags": {"multi_select": [{"name": tag_value}]},
    }


# -------------------------------------------------------------------
# Notion upsert logic
# -------------------------------------------------------------------

def _find_page_id(notion: Client, database_id: str, workout_id: int):
    """
    Look up an existing Notion page by Workout ID property using a
    database filter. More reliable than notion.search() which does
    full-text matching and can return wrong results.
    """
    response = notion.request(
        path=f"databases/{database_id}/query",
        method="POST",
        body={
            "filter": {
                "property": "Workout ID",
                "number": {"equals": workout_id},
            }
        },
    )
    results = response.get("results", [])
    return results[0] if results else None



def _link_powerzone_week(notion: Client, page_id: str, row: dict, existing: dict | None) -> None:
    """Set PowerZone [DB] to the week covering the ride's LA date, only when empty."""
    if existing:
        relation = ((existing.get("properties") or {}).get("PowerZone [DB]") or {}).get("relation")
        if relation:
            return
    fallback = row.get("workout_date")
    ride_date = ride_local_date(row["workout_id"], fallback)
    pz_id = find_or_create_week_page(ride_date)
    if not pz_id:
        return
    notion.pages.update(
        page_id=page_id,
        properties={"PowerZone [DB]": {"relation": [{"id": pz_id}]}},
    )
    logger.info(f"[Notion] Linked workout {row['workout_id']} to PowerZone page {pz_id}")


def upsert_workout(notion: Client, database_id: str, row: dict):
    workout_id = row["workout_id"]
    name = row.get("name") or "Untitled workout"

    if DRY_RUN:
        logger.info(f"[DRY RUN] Would sync workout {workout_id}: {name}")
        return None

    existing = _find_page_id(notion, database_id, workout_id)
    page_id = existing["id"] if existing else None
    current_icon = existing.get("icon") if existing else None
    props = build_properties(row)

    if page_id:
        notion.pages.update(page_id=page_id, properties=props)
        logger.info(f"Updated workout {workout_id}: {name}")
    else:
        created = notion.pages.create(
            parent={"database_id": database_id},
            properties=props,
        )
        page_id = created["id"]
        logger.info(f"Created workout {workout_id}: {name}")

    if page_id and determine_tag(row) == "Peloton Bike":
        try:
            _apply_peloton_icon(page_id, current_icon)
        except Exception as exc:
            logger.warning(f"[Notion] Peloton icon failed for workout {workout_id}: {exc}")

    if page_id and determine_tag(row) == "Peloton Bike" and _is_cycling_workout(row):
        try:
            from health_data_hub.integrations.notion import peloton_milestone as pm

            ride_no = pm.peloton_ride_number(workout_id)
            if ride_no is not None:
                pm.set_notion_ride_number(notion, page_id, ride_no)
        except Exception as exc:
            logger.warning(f"[Notion] Peloton ride number failed for workout {workout_id}: {exc}")

    if page_id and _is_cycling_workout(row) and NOTION_POWERZONE_DB_ID:
        try:
            _link_powerzone_week(notion, page_id, row, existing)
        except Exception as exc:
            logger.warning(f"[Notion] PowerZone link failed for workout {workout_id}: {exc}")

    # if page_id and _is_cycling_workout(row):
    #     try:
    #         _sync_power_zone_cover(page_id, workout_id)
    #     except Exception as exc:
    #         print(f"[Notion] Power-zone graph upload failed for workout {workout_id}: {exc}")

    return page_id


# -------------------------------------------------------------------
# Bulk sync by date
# -------------------------------------------------------------------

def sync_to_notion(since: date | None = None):
    if since is None:
        since = date.today()

    rows = fetch_workouts_since(since)
    logger.info(f"Found {len(rows)} workouts on or after {since}.")

    if not rows:
        logger.info("No workouts to sync.")
        return

    notion = Client(auth=NOTION_TOKEN, notion_version=NOTION_SDK_VERSION)

    for row in rows:
        upsert_workout(notion, NOTION_WORKOUT_DB_ID, row)

    logger.info("Sync complete.")


# -------------------------------------------------------------------
# Sync newest workout (legacy, still available)
# -------------------------------------------------------------------

def sync_single_newest():
    """
    Sync only the newest workout in notion_workouts_view.
    This remains for manual use, but the poller should call sync_specific_workout instead.
    """
    conn = get_connection()
    try:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT *
                FROM notion_workouts_view
                ORDER BY workout_date DESC
                LIMIT 1
                """
            )
            row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        logger.info("[Notion] No workouts found to sync.")
        return

    notion = Client(auth=NOTION_TOKEN, notion_version=NOTION_SDK_VERSION)
    upsert_workout(notion, NOTION_WORKOUT_DB_ID, row)
    logger.info(f"[Notion] Synced newest workout: {row.get('name')}")


# -------------------------------------------------------------------
# Sync specific workout id (used by poll_strava)
# -------------------------------------------------------------------

def sync_specific_workout(workout_id: int):
    """
    Sync exactly one workout, identified by its workout_id.
    Intended for use by poll_strava after inserting and summarizing a new workout.
    """
    row = fetch_summary_row(workout_id)

    if not row:
        raise ValueError(f"No summary row found for workout_id {workout_id}")

    notion = Client(auth=NOTION_TOKEN, notion_version=NOTION_SDK_VERSION)
    upsert_workout(notion, NOTION_WORKOUT_DB_ID, row)
    logger.info(f"[Notion] Synced specific workout: {row.get('name')} (ID {workout_id})")

    if determine_tag(row) == "Peloton Bike" and _is_cycling_workout(row):
        try:
            from health_data_hub.integrations.notion import peloton_milestone as pm

            ride_no = pm.peloton_ride_number(workout_id)
            if ride_no is not None:
                pm.notify_milestone(ride_no)
        except Exception as exc:
            logger.warning(f"[Notion] Peloton milestone email failed for workout {workout_id}: {exc}")

        try:
            from health_data_hub.integrations.notion import peloton_widget as pw

            pw.update_widget(notion=notion)
        except Exception as exc:
            logger.warning(f"[Notion] Peloton widget update failed for workout {workout_id}: {exc}")


# -------------------------------------------------------------------
# Weekly zone summary → PowerZone training block page
# -------------------------------------------------------------------

def _fetch_powerzone_page_id_for_week(week_start: date) -> str | None:
    """
    Query NOTION_POWERZONE_DB_ID for a page whose date range covers week_start.
    Falls back to the most recently edited page if the date filter finds nothing.
    """
    if not NOTION_POWERZONE_DB_ID:
        logger.info("[Notion] NOTION_POWERZONE_DB_ID not set — skipping PowerZone page lookup.")
        return None

    date_prop = NOTION_POWERZONE_DATE_PROP

    def _query(body: dict) -> list:
        resp = requests.post(
            f"{NOTION_API_BASE}/databases/{NOTION_POWERZONE_DB_ID}/query",
            headers={
                "Authorization": f"Bearer {NOTION_TOKEN}",
                "Notion-Version": NOTION_SDK_VERSION,
                "Content-Type": "application/json",
            },
            json=body,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json().get("results", [])

    # Find page whose week starts on week_start (Monday).
    # Both conditions check the start date of the range property, so together they
    # require start_date == week_start exactly.
    try:
        results = _query({
            "filter": {
                "and": [
                    {"property": date_prop, "date": {"on_or_before": str(week_start)}},
                    {"property": date_prop, "date": {"on_or_after":  str(week_start)}},
                ]
            },
            "sorts": [{"property": date_prop, "direction": "descending"}],
            "page_size": 1,
        })
        if results:
            return results[0]["id"]
    except Exception as exc:
        logger.warning(f"[Notion] Could not fetch PowerZone page: {exc}")

    return None


def _find_weekly_zone_summary_block_id(page_id: str) -> str | None:
    for block in _iter_page_children(page_id):
        if block.get("type") != "image":
            continue
        caption = block.get("image", {}).get("caption", [])
        caption_text = "".join(p.get("plain_text", "") for p in caption).strip()
        if caption_text == WEEKLY_ZONE_SUMMARY_CAPTION:
            return block.get("id")
    return None


def _upsert_weekly_zone_summary_block(page_id: str, file_upload_id: str):
    existing = _find_weekly_zone_summary_block_id(page_id)
    if existing:
        requests.delete(
            f"{NOTION_API_BASE}/blocks/{existing}",
            headers=_notion_headers(),
            timeout=30,
        ).raise_for_status()

    requests.patch(
        f"{NOTION_API_BASE}/blocks/{page_id}/children",
        headers=_notion_headers(),
        json={
            "children": [
                {
                    "object": "block",
                    "type": "image",
                    "image": {
                        "type": "file_upload",
                        "file_upload": {"id": file_upload_id},
                        "caption": [
                            {"type": "text", "text": {"content": WEEKLY_ZONE_SUMMARY_CAPTION}}
                        ],
                    },
                }
            ]
        },
        timeout=30,
    ).raise_for_status()


def sync_weekly_zone_summary(week_start: date | None = None):
    """
    Generate the weekly combined zone distribution chart for Mon–Sun and attach
    it to the PowerZone training block page in Notion.

    week_start defaults to the most recently completed Monday.
    """
    if week_start is None:
        today = date.today()
        week_start = today - timedelta(days=today.weekday())
        # If we're running on Sunday (weekday=6), current week is fine;
        # if Monday (0), we want the week that just ended (previous Mon).
        if today.weekday() == 0:
            week_start -= timedelta(weeks=1)

    if DRY_RUN:
        logger.info(f"[DRY RUN] Would generate weekly zone summary for week of {week_start}.")
        return

    graph = generate_weekly_zone_summary_graph(week_start)
    if graph is None:
        logger.info(f"[Notion] No cycling data found for week of {week_start}; skipping weekly zone summary.")
        return

    powerzone_page_id = _fetch_powerzone_page_id_for_week(week_start)
    if not powerzone_page_id:
        logger.info(f"[Notion] No PowerZone page found for week of {week_start}; skipping upload.")
        return

    file_upload_id = _upload_file_to_notion(Path(graph["output_path"]))
    _upsert_weekly_zone_summary_block(powerzone_page_id, file_upload_id)
    logger.info(
        f"[Notion] Attached weekly zone summary for {graph['week_start']}–{graph['week_end']} "
        f"({graph['workout_count']} rides) to PowerZone page."
    )


# -------------------------------------------------------------------
# Main entry for manual runs
# -------------------------------------------------------------------

if __name__ == "__main__":
    from health_data_hub.utils.logging_config import setup_logging

    setup_logging()
    parser = argparse.ArgumentParser(description="Sync workouts to Notion")
    parser.add_argument(
        "--since",
        type=date.fromisoformat,
        default=date.today(),
        help="Sync workouts on or after this date (YYYY-MM-DD); default today",
    )
    args = parser.parse_args()
    sync_to_notion(args.since)
