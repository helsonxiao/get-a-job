from __future__ import annotations

import json
from pathlib import Path

from gaj.macro.seed import ensure_seed_revisions
from gaj.macro.sources import manual
from gaj.macro.store import MacroStore


def _row(**kwargs) -> dict:
    base = {
        "indicator_id": "unemp_national",
        "period": "2026-10",
        "value": 5.1,
        "source_kind": "http",
        "source_url": "u",
        "raw_path": "raw/x.html",
    }
    base.update(kwargs)
    return base


def test_upsert_idempotent(tmp_path):
    store = MacroStore(tmp_path / "macro")
    first = store.upsert_observations([_row()])
    assert first["added"] == 1
    saved = store.latest("unemp_national")
    assert saved["first_fetched_at"] == saved["last_fetched_at"]

    second = store.upsert_observations([_row()])
    assert second["added"] == 0
    assert second["updated"] == 1
    assert second["changed"] == []
    rows = store.load_observations("unemp_national")
    assert len(rows) == 1
    assert rows[0]["first_fetched_at"] == saved["first_fetched_at"]


def test_value_change_is_logged(tmp_path):
    store = MacroStore(tmp_path / "macro")
    store.upsert_observations([_row()])
    result = store.upsert_observations([_row(value=5.2, revision_note="最终核实")])
    assert len(result["changed"]) == 1
    change = result["changed"][0]
    assert change["old"] == 5.1
    assert change["new"] == 5.2
    saved = store.latest("unemp_national")
    assert saved["value"] == 5.2
    assert saved["revision_note"] == "最终核实"


def test_atomic_write_leaves_no_tmp(tmp_path):
    store = MacroStore(tmp_path / "macro")
    store.upsert_observations([_row()])
    assert not list((tmp_path / "macro").glob("*.tmp"))


def test_archive_raw_never_overwrites(tmp_path):
    store = MacroStore(tmp_path / "macro")
    first = store.archive_raw("unemp_national", "2026-10", "a", "html")
    second = store.archive_raw("unemp_national", "2026-10", "b", "html")
    assert first != second
    assert store.abs_path(first).read_text(encoding="utf-8") == "a"
    assert store.abs_path(second).read_text(encoding="utf-8") == "b"


def test_seed_revisions_idempotent(tmp_path):
    store = MacroStore(tmp_path / "macro")
    assert ensure_seed_revisions(store) == 3
    assert ensure_seed_revisions(store) == 0
    revisions = store.load_revisions()
    assert [r["effective_period"] for r in revisions] == ["2018-04", "2021", "2024-01"]
    assert revisions[2]["speculation"] == "暂无"


def test_manual_import_skips_bad_rows(tmp_path):
    store = MacroStore(tmp_path / "macro")
    source = tmp_path / "manual.json"
    source.write_text(
        json.dumps(
            [
                {"indicator_id": "unemp_jiangsu", "period": "2026-09", "value": 5.4},
                {"indicator_id": "unemp_jiangsu", "period": "2026年10月", "value": 5.3, "note": "补录"},
                {"indicator_id": "unemp_jiangsu", "period": "2026-13", "value": 5.2},
                {"indicator_id": "not_exists", "period": "2026-10", "value": 1},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    result = manual.import_file(store, source)
    assert result["imported"] == 2
    assert len(result["errors"]) == 2
    rows = store.load_observations("unemp_jiangsu")
    assert [r["period"] for r in rows] == ["2026-09", "2026-10"]
    assert all(r["source_kind"] == "manual" for r in rows)
    assert all(r["raw_path"] for r in rows)


def test_observations_are_jsonl(tmp_path):
    store = MacroStore(tmp_path / "macro")
    store.upsert_observations([_row()])
    lines = (tmp_path / "macro" / "observations.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["indicator_id"] == "unemp_national"
    assert not list(Path(tmp_path / "macro").glob("*.db"))
