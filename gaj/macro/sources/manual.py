"""手工录入 —— 一等公民。

月度数据一年才 12 个点, 人工录入成本远低于维护脆弱解析器。
支持 JSON 数组与 CSV (indicator_id,period,value,note)。
非法行逐行报错并跳过, 不整批失败。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from ..indicators import get_indicator, normalize_period
from ..store import MacroStore


class RowError(ValueError):
    pass


def read_rows(path: Path) -> list[dict]:
    suffix = path.suffix.lower()
    if suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RowError(f"读取 JSON 失败: {exc}")
        if isinstance(data, dict):
            data = data.get("rows") or [data]
        if not isinstance(data, list):
            raise RowError("JSON 顶层必须是数组或 {rows: [...]}")
        return [r for r in data if isinstance(r, dict)]
    if suffix in (".csv", ".tsv"):
        delimiter = "\t" if suffix == ".tsv" else ","
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            return [dict(r) for r in csv.DictReader(f, delimiter=delimiter)]
    raise RowError(f"不支持的格式: {path.suffix}（用 .json / .csv / .tsv）")


def validate_rows(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    valid: list[dict] = []
    errors: list[dict] = []
    for index, raw in enumerate(rows, start=1):
        indicator_id = str(raw.get("indicator_id") or "").strip()
        try:
            ind = get_indicator(indicator_id)
            if ind is None:
                raise RowError(f"未知指标: {indicator_id!r}")
            period = normalize_period(str(raw.get("period") or ""))
            value_text = raw.get("value")
            if value_text is None or str(value_text).strip() == "":
                raise RowError("缺少 value")
            try:
                value = float(str(value_text).strip())
            except ValueError:
                raise RowError(f"value 不是数字: {value_text!r}")
            valid.append(
                {
                    "indicator_id": indicator_id,
                    "period": period,
                    "value": value,
                    "unit": raw.get("unit") or ind.unit,
                    "tier_used": ind.tier,
                    "note": str(raw.get("note") or "").strip(),
                }
            )
        except ValueError as exc:
            errors.append({"line": index, "error": str(exc), "row": raw})
    return valid, errors


def import_file(store: MacroStore, path: Path) -> dict:
    store.ensure_dirs()
    try:
        raw_rows = read_rows(path)
    except RowError as exc:
        return {"ok": False, "imported": 0, "errors": [{"line": 0, "error": str(exc)}], "raw_path": ""}

    valid, errors = validate_rows(raw_rows)
    raw_path = store.copy_manual_source(path)
    observations = [
        {
            **row,
            "source_kind": "manual",
            "source_url": "",
            "raw_path": raw_path,
        }
        for row in valid
    ]
    summary = store.upsert_observations(observations) if observations else {
        "written": 0,
        "added": 0,
        "updated": 0,
        "changed": [],
    }
    for change in summary["changed"]:
        store.append_fetch_log("value_changed", **change, source_kind="manual")
    store.append_fetch_log(
        "import_ok",
        file=path.name,
        raw_path=raw_path,
        imported=len(observations),
        errors=len(errors),
    )
    return {
        "ok": not errors,
        "imported": len(observations),
        "added": summary["added"],
        "updated": summary["updated"],
        "errors": errors,
        "raw_path": raw_path,
    }
