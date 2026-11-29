"""Fitness page "Road to" callout: text builder, Notion rewrite and sync hook.

The Notion client, the DB stats and send_alert are faked; no network, no DB.
"""
import copy
import importlib
import logging
import sys
from datetime import date
from unittest.mock import MagicMock

import pytest

SYNC = "health_data_hub.integrations.notion.notion_strava_sync"
PM = "health_data_hub.integrations.notion.peloton_milestone"
PW = "health_data_hub.integrations.notion.peloton_widget"

TODAY = date(2026, 11, 25)
CAL = "\U0001F5D3️"
TROPHY = "\U0001F3C6"
LOCK = "\U0001F512"
PARTY = "\U0001F389"
SEG = r"\rule{9pt}{18pt}\kern{2pt}"
ORANGE = r"\textcolor{#F76707}{"
GREY = r"\textcolor{#CED4DA}{"


@pytest.fixture
def pw(monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "test-token")
    monkeypatch.setenv("NOTION_WORKOUT_DB_ID", "test-db")
    return importlib.import_module(PW)


# ---------------------------------------------------------------- helpers

def _content(item):
    text = item.get("text") or {}
    if "content" in text:
        return text["content"]
    return item.get("plain_text", "")


def _plain(rich):
    return "".join(_content(i) for i in rich)


def _runs(rich, flag):
    """Texts of maximal adjacent runs whose annotation `flag` is true."""
    runs, cur = [], None
    for item in rich:
        on = bool((item.get("annotations") or {}).get(flag))
        if on:
            cur = (cur or "") + _content(item)
        elif cur is not None:
            runs.append(cur)
            cur = None
    if cur is not None:
        runs.append(cur)
    return runs


def _bar(filled):
    out = ""
    if filled:
        out += ORANGE + SEG * filled + "}"
    if filled < 20:
        out += GREY + SEG * (20 - filled) + "}"
    return out


def _build(pw, n, rides=13, today=TODAY):
    title, children = pw.build_widget(n, rides, today)
    assert [b["type"] for b in children] == ["equation", "paragraph", "paragraph", "paragraph"]
    lines = [c["paragraph"]["rich_text"] for c in children[1:]]
    return title, children[0]["equation"]["expression"], lines


def _trophies(upto):
    return " · ".join(f"{TROPHY} {m}" for m in range(100, upto + 1, 100))


# ---------------------------------------------------------------- builder

def test_layout_for_ride_675(pw):
    title, expr, (pace, check, cups) = _build(pw, 675, 13)
    assert _plain(title) == "LVL 7 · Road to 700 — 75% · 25 rides to go"
    assert _runs(title, "bold") == ["LVL 7 · Road to 700", "25 rides to go"]
    assert _runs(title, "code") == ["75%"]
    assert expr == ORANGE + SEG * 15 + "}" + GREY + SEG * 5 + "}"
    assert _plain(pace) == f"{CAL} ETA Jan 22 · 13 rides in the last 30 days (3.0 per week)"
    assert _runs(pace, "bold") == ["ETA Jan 22"]
    assert _plain(check) == "Ride 675 · next checkpoint 680 in 5"
    assert _runs(check, "bold") == ["680"]
    assert _plain(cups) == _trophies(600) + f" · {LOCK} 700"
    assert _runs(cups, "bold") == ["700"]


def test_ride_677(pw):
    title, expr, _ = _build(pw, 677, 13)
    assert _plain(title) == "LVL 7 · Road to 700 — 77% · 23 rides to go"
    assert _runs(title, "code") == ["77%"]
    assert expr == _bar(15)


def test_ride_699_singular(pw):
    title, expr, (_, check, _) = _build(pw, 699, 13)
    assert _plain(title) == "LVL 7 · Road to 700 — 99% · 1 ride to go"
    assert _runs(title, "bold") == ["LVL 7 · Road to 700", "1 ride to go"]
    assert expr == _bar(19)
    assert _plain(check) == "Ride 699 · next checkpoint 700 in 1"


def test_milestone_700(pw):
    title, expr, (pace, check, cups) = _build(pw, 700, 13)
    assert _plain(title) == "LVL 7 · Road to 700 — 100% · 0 rides to go"
    assert _runs(title, "code") == ["100%"]
    assert expr == ORANGE + SEG * 20 + "}"
    assert _plain(pace) == f"{PARTY} Milestone reached · 13 rides in the last 30 days (3.0 per week)"
    assert _runs(pace, "bold")[0] == f"{PARTY} Milestone reached"
    assert "ETA" not in _plain(pace)
    assert _plain(check) == "Ride 700 · next checkpoint 710 in 10"
    assert _plain(cups) == _trophies(700)
    assert LOCK not in _plain(cups)


def test_ride_701_starts_next_level(pw):
    title, expr, (pace, check, cups) = _build(pw, 701, 13)
    assert _plain(title) == "LVL 8 · Road to 800 — 1% · 99 rides to go"
    assert _runs(title, "bold") == ["LVL 8 · Road to 800", "99 rides to go"]
    assert _runs(title, "code") == ["1%"]
    assert expr == GREY + SEG * 20 + "}"
    assert _plain(pace).startswith(f"{CAL} ETA ")
    assert _plain(check) == "Ride 701 · next checkpoint 710 in 9"
    assert _plain(cups) == _trophies(700) + f" · {LOCK} 800"
    assert _runs(cups, "bold") == ["800"]


@pytest.mark.parametrize(
    "n,text,bold",
    [
        (675, "Ride 675 · next checkpoint 680 in 5", "680"),
        (680, "Ride 680 · next checkpoint 690 in 10", "690"),
        (695, "Ride 695 · next checkpoint 700 in 5", "700"),
    ],
)
def test_checkpoint(pw, n, text, bold):
    _, _, (_, check, _) = _build(pw, n, 13)
    assert _plain(check) == text
    assert _runs(check, "bold") == [bold]


def test_zero_rides_in_30_days(pw):
    _, _, (pace, _, _) = _build(pw, 675, 0)
    assert _plain(pace) == f"{CAL} ETA — · 0 rides in the last 30 days (0.0 per week)"


def test_one_ride_in_30_days(pw):
    _, _, (pace, _, _) = _build(pw, 675, 1)
    # 25 to go * 30 / 1 = 750 days -> 2028-12-14, more than a year away.
    assert _plain(pace) == f"{CAL} ETA Dec 14, 2028 · 1 ride in the last 30 days (0.2 per week)"
    assert _runs(pace, "bold") == ["ETA Dec 14, 2028"]


@pytest.mark.parametrize(
    "n,rides,eta",
    [
        (727, 6, "ETA Nov 25, 2027"),  # 73 * 30 / 6 = 365 days -> year shown
        (703, 8, "ETA Nov 24"),  # ceil(97 * 30 / 8) = 364 days -> no year
    ],
)
def test_eta_year_suffix(pw, n, rides, eta):
    _, _, (pace, _, _) = _build(pw, n, rides)
    assert _plain(pace).startswith(f"{CAL} {eta} · ")
    assert _runs(pace, "bold") == [eta]


# ---------------------------------------------------------------- fake Notion

def _rt(text):
    return [{"type": "text", "text": {"content": text}, "plain_text": text, "annotations": {}}]


def _blk(bid, btype, text=None, has_children=False, **extra):
    body = dict(extra)
    if text is not None:
        body["rich_text"] = _rt(text)
    return {"object": "block", "id": bid, "type": btype, "has_children": has_children, btype: body}


def _callout(bid, text, has_children=True):
    return _blk(
        bid, "callout", text, has_children,
        icon={"type": "emoji", "emoji": "\U0001F6B4"}, color="blue_bg",
    )


def _old_children():
    return [
        {"object": "block", "id": "old-eq", "type": "equation", "has_children": False,
         "equation": {"expression": _bar(14)}},
        _blk("old-p1", "paragraph", f"{CAL} ETA Jan 25 · 13 rides in the last 30 days (3.0 per week)"),
        _blk("old-p2", "paragraph", "Ride 674 · next checkpoint 680 in 6"),
        _blk("old-p3", "paragraph", "🏆 100 · 🔒 700"),
        _blk("keep-div", "divider"),
    ]


OLD_IDS = {"old-eq", "old-p1", "old-p2", "old-p3"}
OLD_TITLE = "LVL 7 · Road to 700 — 74% · 26 rides to go"
WRITE_OPS = ("append", "update", "delete")


class _Children:
    def __init__(self, fake):
        self.fake = fake

    def list(self, block_id=None, **kw):
        return self.fake._list(block_id, kw)

    def append(self, block_id=None, **kw):
        return self.fake._append(block_id, kw)


class _Blocks:
    def __init__(self, fake):
        self.fake = fake
        self.children = _Children(fake)

    def update(self, block_id=None, **kw):
        return self.fake._update(block_id, kw)

    def delete(self, block_id=None, **kw):
        return self.fake._delete(block_id, kw)

    def retrieve(self, block_id=None, **kw):
        self.fake.calls.append(("retrieve", block_id, kw))
        return self.fake._find(block_id)


class FakeNotion:
    """Minimal notion_client.Client: blocks.children.list/append, update, delete."""

    def __init__(self, tree, page_size=100, fail_append=False):
        self.tree = tree
        self.page_size = page_size
        self.fail_append = fail_append
        self.calls = []
        self._new = 0
        self.blocks = _Blocks(self)

    def _find(self, bid):
        for kids in self.tree.values():
            for b in kids:
                if b["id"] == bid:
                    return b
        raise KeyError(bid)

    def _list(self, bid, kw):
        self.calls.append(("list", bid, kw))
        kids = self.tree.get(bid, [])
        start = int(kw.get("start_cursor") or 0)
        end = start + self.page_size
        more = end < len(kids)
        return {
            "object": "list",
            "results": copy.deepcopy(kids[start:end]),
            "has_more": more,
            "next_cursor": str(end) if more else None,
        }

    def _append(self, bid, kw):
        self.calls.append(("append", bid, kw))
        if self.fail_append:
            raise RuntimeError("append failed")
        made = []
        for child in kw["children"]:
            self._new += 1
            b = copy.deepcopy(child)
            b.update({"object": "block", "id": f"new-{self._new}", "has_children": False})
            made.append(b)
        self.tree.setdefault(bid, []).extend(made)
        return {"object": "list", "results": copy.deepcopy(made)}

    def _update(self, bid, kw):
        self.calls.append(("update", bid, kw))
        block = self._find(bid)
        for key, val in kw.items():
            if isinstance(val, dict) and isinstance(block.get(key), dict):
                block[key].update(val)
        return copy.deepcopy(block)

    def _delete(self, bid, kw):
        self.calls.append(("delete", bid, kw))
        for kids in self.tree.values():
            for b in list(kids):
                if b["id"] == bid:
                    kids.remove(b)
                    return {"id": bid, "archived": True}
        raise KeyError(bid)

    def writes(self):
        return [c for c in self.calls if c[0] in WRITE_OPS]


def _top_level_tree():
    return {
        "page": [
            _blk("intro", "paragraph", "Fitness overview"),
            _callout("other-callout", "Notes for this week", has_children=False),
            _callout("road", OLD_TITLE),
            _blk("outro", "paragraph", "Road to recovery is a heading, not a callout"),
        ],
        "road": _old_children(),
    }


def _column_tree():
    return {
        "page": [
            _blk("intro", "paragraph", "Fitness overview"),
            _callout("other-callout", "Notes for this week", has_children=False),
            _blk("cols", "column_list", has_children=True),
        ],
        "cols": [
            _blk("col-a", "column", has_children=True),
            _blk("col-b", "column", has_children=True),
        ],
        "col-a": [_blk("left", "paragraph", "Left column")],
        "col-b": [_callout("road", "")],
        "road": [_blk("old-title", "paragraph", OLD_TITLE)] + _old_children(),
    }


@pytest.fixture
def stats(monkeypatch, pw):
    monkeypatch.setattr(pw, "fetch_widget_stats", lambda *a, **k: (675, 13))


def _expected(pw):
    return pw.build_widget(675, 13, date.today())


# ---------------------------------------------------------------- update_widget

def test_finds_callout_at_top_level(pw, stats):
    notion = FakeNotion(_top_level_tree())
    pw.update_widget(notion=notion, page_id="page")
    targets = {c[1] for c in notion.writes() if c[0] in ("append", "update")}
    assert targets == {"road"}
    title, children = _expected(pw)
    road = notion._find("road")
    assert road["callout"]["rich_text"] == title
    assert road["callout"]["icon"] == {"type": "emoji", "emoji": "\U0001F6B4"}
    assert road["callout"]["color"] == "blue_bg"
    kids = notion.tree["road"]
    assert [k["id"] for k in kids][0] == "keep-div"
    assert [{"type": k["type"], k["type"]: k[k["type"]]} for k in kids[1:]] == [
        {"type": c["type"], c["type"]: c[c["type"]]} for c in children
    ]
    assert {b["id"] for b in notion.tree["page"]} == {"intro", "other-callout", "road", "outro"}


def test_finds_callout_inside_columns(pw, stats):
    notion = FakeNotion(_column_tree())
    pw.update_widget(notion=notion, page_id="page")
    targets = {c[1] for c in notion.writes() if c[0] in ("append", "update")}
    assert targets == {"road"}
    deleted = {c[1] for c in notion.writes() if c[0] == "delete"}
    assert deleted == OLD_IDS | {"old-title"}
    assert notion._find("road")["callout"]["rich_text"] == _expected(pw)[0]
    assert [b["id"] for b in notion.tree["col-a"]] == ["left"]


def test_no_matching_callout_changes_nothing_and_warns(pw, stats, caplog):
    tree = {
        "page": [
            _blk("intro", "paragraph", "Road to 700 in a plain paragraph"),
            _callout("other-callout", "Notes for this week"),
        ],
        "other-callout": [_blk("x", "paragraph", "nothing here")],
    }
    before = copy.deepcopy(tree)
    notion = FakeNotion(tree)
    with caplog.at_level(logging.DEBUG):
        pw.update_widget(notion=notion, page_id="page")
    assert notion.writes() == []
    assert notion.tree == before
    assert any(r.levelno >= logging.WARNING for r in caplog.records)


def test_write_order_append_then_title_then_delete(pw, stats):
    notion = FakeNotion(_top_level_tree())
    pw.update_widget(notion=notion, page_id="page")
    writes = notion.writes()
    ops = [w[0] for w in writes]
    assert ops[:2] == ["append", "update"]
    assert set(ops[2:]) == {"delete"}
    title, children = _expected(pw)
    append, update = writes[0], writes[1]
    assert append[1] == "road"
    assert append[2]["children"] == children
    assert update[1] == "road"
    assert update[2]["callout"]["rich_text"] == title


def test_only_old_paragraph_and_equation_children_deleted(pw, stats):
    notion = FakeNotion(_top_level_tree())
    pw.update_widget(notion=notion, page_id="page")
    deleted = [w[1] for w in notion.writes() if w[0] == "delete"]
    assert sorted(deleted) == sorted(OLD_IDS)
    remaining = {b["id"] for b in notion.tree["road"]}
    assert "keep-div" in remaining
    assert not remaining & OLD_IDS


def test_append_failure_leaves_callout_unchanged(pw, stats):
    tree = _top_level_tree()
    before = copy.deepcopy(tree)
    notion = FakeNotion(tree, fail_append=True)
    try:
        pw.update_widget(notion=notion, page_id="page")
    except Exception:
        pass
    assert [w[0] for w in notion.writes()] == ["append"]
    assert notion.tree == before
    assert _plain(notion._find("road")["callout"]["rich_text"]) == OLD_TITLE


def test_dry_run_writes_nothing(pw, stats):
    tree = _top_level_tree()
    before = copy.deepcopy(tree)
    notion = FakeNotion(tree)
    pw.update_widget(notion=notion, page_id="page", dry_run=True)
    assert notion.writes() == []
    assert notion.tree == before


def test_paginated_children_list_is_followed(pw, stats):
    tree = _top_level_tree()
    tree["page"] = [
        _blk("p1", "paragraph", "one"),
        _blk("p2", "paragraph", "two"),
        _blk("p3", "paragraph", "three"),
    ] + tree["page"]
    notion = FakeNotion(tree, page_size=2)
    pw.update_widget(notion=notion, page_id="page")
    targets = {c[1] for c in notion.writes() if c[0] in ("append", "update")}
    assert targets == {"road"}
    deleted = {w[1] for w in notion.writes() if w[0] == "delete"}
    assert deleted == OLD_IDS
    cursors = [c[2].get("start_cursor") for c in notion.calls if c[0] == "list" and c[1] == "page"]
    assert any(cursors)


# ---------------------------------------------------------------- sync hook

PELOTON_ROW = {
    "workout_id": 925,
    "name": "5 min Cool Down Ride with Jess King",
    "elevation_meters": 0,
    "sport_type": "VirtualRide",
    "workout_date": date(2026, 11, 24),
}
GARMIN_ROW = {**PELOTON_ROW, "workout_id": 222, "name": "Outdoor", "elevation_meters": 350}


@pytest.fixture
def sync(monkeypatch):
    monkeypatch.setenv("NOTION_TOKEN", "test-token")
    monkeypatch.setenv("NOTION_WORKOUT_DB_ID", "test-db")
    monkeypatch.setenv("NOTION_DRY_RUN", "0")
    sys.modules.pop(SYNC, None)
    mod = importlib.import_module(SYNC)
    monkeypatch.setattr(mod, "NOTION_POWERZONE_DB_ID", None)
    monkeypatch.setattr(mod, "_apply_peloton_icon", lambda *a, **k: None)
    yield mod
    sys.modules.pop(SYNC, None)


def _sync_notion():
    notion = MagicMock()
    notion.request.return_value = {"results": []}
    notion.pages.create.return_value = {"id": "new-page"}
    notion.pages.update.return_value = {"id": "p"}
    return notion


def _wire(monkeypatch, sync, pw, row, widget):
    pm = importlib.import_module(PM)
    alert = MagicMock()
    monkeypatch.setattr("health_data_hub.utils.alert.send_alert", alert)
    for m in (pm, sync):
        monkeypatch.setattr(m, "send_alert", alert, raising=False)
    for name, value in (
        ("peloton_ride_number", MagicMock(return_value=699)),
        ("set_notion_ride_number", MagicMock()),
    ):
        monkeypatch.setattr(pm, name, value, raising=False)
        monkeypatch.setattr(sync, name, value, raising=False)
    monkeypatch.setattr(pw, "update_widget", widget)
    monkeypatch.setattr(sync, "update_widget", widget, raising=False)
    notion = _sync_notion()
    monkeypatch.setattr(sync, "Client", lambda *a, **k: notion)
    monkeypatch.setattr(sync, "fetch_summary_row", lambda wid: dict(row, workout_id=wid))
    return alert, notion


def test_peloton_ride_updates_widget_once(monkeypatch, sync, pw):
    widget = MagicMock()
    _wire(monkeypatch, sync, pw, PELOTON_ROW, widget)
    sync.sync_specific_workout(925)
    assert widget.call_count == 1


def test_non_peloton_ride_does_not_update_widget(monkeypatch, sync, pw):
    widget = MagicMock()
    _wire(monkeypatch, sync, pw, GARMIN_ROW, widget)
    sync.sync_specific_workout(222)
    widget.assert_not_called()


def test_widget_failure_is_logged_and_sync_and_email_still_happen(monkeypatch, sync, pw, caplog):
    widget = MagicMock(side_effect=RuntimeError("notion down"))
    alert, notion = _wire(monkeypatch, sync, pw, PELOTON_ROW, widget)
    with caplog.at_level(logging.DEBUG):
        sync.sync_specific_workout(925)
    assert widget.call_count == 1
    assert notion.pages.create.call_count == 1
    assert alert.call_count == 1
    call = alert.call_args
    subject = call.args[0] if call.args else call.kwargs["subject"]
    assert subject == "Peloton: 1 ride to 700 (ride 699)"
    assert any(r.levelno >= logging.WARNING for r in caplog.records)
