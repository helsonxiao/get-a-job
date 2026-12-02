"""宏观台账存储层 —— jsonl 是真相源。

目录:
    data/macro/
      observations.jsonl     观测值 (按 indicator_id + period 唯一)
      revisions.jsonl        口径变更档案 (append-only)
      fetch_log.jsonl        采集日志 (append-only)
      manual/                手工补录源文件
      manual/imported/       导入时留存的原始副本
      raw/<indicator>/<period>-<ts>.<ext>  原始页面存档 (不可变)
      board.html             渲染产物

写入约定:
  - observations 全量原子重写 (tmp + fsync + replace), 中途 Ctrl+C 不会半截;
  - raw 存档一次写定, 同名不覆盖 (撞秒加后缀);
  - fetch_log / revisions 只追加。
"""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .. import config as cfg
from ..logging_setup import get_logger
from .indicators import get_indicator, normalize_period, period_sort_key

log = get_logger("macro.store")

OBSERVATION_FIELDS = (
    "indicator_id",
    "period",
    "value",
    "unit",
    "tier_used",
    "source_kind",
    "source_url",
    "raw_path",
    "first_fetched_at",
    "last_fetched_at",
    "is_preliminary",
    "revision_note",
    "note",
    "extra",
)


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    log.warning(f"跳过损坏的 jsonl 行: {path}")
                    continue
                if isinstance(obj, dict):
                    rows.append(obj)
    except OSError as exc:
        log.warning(f"读取 {path} 失败: {exc}")
    return rows


def _write_jsonl(path: Path, rows: Iterable[dict]) -> None:
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    _atomic_write_text(path, body)


def _append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _same_value(a: Any, b: Any) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return a == b


class MacroStore:
    """台账读写。root 可注入, 便于测试用临时目录。"""

    def __init__(self, root: Path | str | None = None):
        self.root = Path(root) if root is not None else (cfg.DATA_ROOT / "macro")
        self.raw_dir = self.root / "raw"
        self.manual_dir = self.root / "manual"
        self.imported_dir = self.manual_dir / "imported"
        self.observations_path = self.root / "observations.jsonl"
        self.revisions_path = self.root / "revisions.jsonl"
        self.fetch_log_path = self.root / "fetch_log.jsonl"
        self.board_path = self.root / "board.html"
        self._obs_cache: list[dict] | None = None

    # ------------------------------------------------------------ 目录

    def ensure_dirs(self) -> None:
        for d in (self.root, self.raw_dir, self.manual_dir, self.imported_dir):
            d.mkdir(parents=True, exist_ok=True)

    def rel(self, path: Path) -> str:
        try:
            return str(path.relative_to(self.root))
        except ValueError:
            return str(path)

    def abs_path(self, rel_path: str) -> Path:
        p = Path(rel_path)
        return p if p.is_absolute() else self.root / p

    # ------------------------------------------------------------ 观测值

    def load_observations(self, indicator_id: str | None = None) -> list[dict]:
        if self._obs_cache is None:
            self._obs_cache = _read_jsonl(self.observations_path)
        rows = self._obs_cache
        if indicator_id:
            rows = [r for r in rows if r.get("indicator_id") == indicator_id]
        return sorted(rows, key=lambda r: period_sort_key(r.get("period", "1970")))

    def latest(self, indicator_id: str) -> dict | None:
        rows = self.load_observations(indicator_id)
        return rows[-1] if rows else None

    def periods(self, indicator_id: str) -> list[str]:
        return [r["period"] for r in self.load_observations(indicator_id)]

    def upsert_observations(self, rows: Iterable[dict]) -> dict:
        """按 (indicator_id, period) 合并, 返回 {written, added, updated, changed[]}。"""
        existing = {
            (r.get("indicator_id"), r.get("period")): dict(r)
            for r in self.load_observations()
        }
        now = _now_iso()
        added = 0
        updated = 0
        changed: list[dict] = []
        incoming = list(rows)

        for raw in incoming:
            indicator_id = str(raw.get("indicator_id") or "").strip()
            ind = get_indicator(indicator_id)
            if ind is None:
                raise ValueError(f"未知指标: {indicator_id!r}")
            period = normalize_period(str(raw.get("period") or ""))
            value = raw.get("value")
            if value is None or value == "":
                raise ValueError(f"{indicator_id} {period}: 缺少 value")
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"{indicator_id} {period}: value 不是数字: {value!r}")

            key = (indicator_id, period)
            old = existing.get(key)
            if old is None:
                record = {
                    "indicator_id": indicator_id,
                    "period": period,
                    "value": value,
                    "unit": raw.get("unit") or ind.unit,
                    "tier_used": raw.get("tier_used") or ind.tier,
                    "source_kind": raw.get("source_kind") or ind.source.get("kind", ""),
                    "source_url": raw.get("source_url") or "",
                    "raw_path": raw.get("raw_path") or "",
                    "first_fetched_at": raw.get("first_fetched_at") or now,
                    "last_fetched_at": now,
                    "is_preliminary": bool(raw.get("is_preliminary", False)),
                    "revision_note": raw.get("revision_note") or "",
                    "note": raw.get("note") or "",
                    "extra": raw.get("extra") or {},
                }
                existing[key] = record
                added += 1
                updated += 1
                continue

            same = _same_value(old.get("value"), value)
            if not same:
                changed.append(
                    {
                        "indicator_id": indicator_id,
                        "period": period,
                        "old": old.get("value"),
                        "new": value,
                        "at": now,
                    }
                )
                old["revision_note"] = raw.get("revision_note") or old.get("revision_note", "")
            old["value"] = value
            old["unit"] = raw.get("unit") or old.get("unit") or ind.unit
            old["tier_used"] = raw.get("tier_used") or old.get("tier_used") or ind.tier
            old["source_kind"] = raw.get("source_kind") or old.get("source_kind", "")
            if raw.get("source_url"):
                old["source_url"] = raw["source_url"]
            if raw.get("raw_path"):
                old["raw_path"] = raw["raw_path"]
            if raw.get("is_preliminary") is not None:
                old["is_preliminary"] = bool(raw.get("is_preliminary"))
            if raw.get("note"):
                old["note"] = raw["note"]
            if raw.get("extra"):
                merged = dict(old.get("extra") or {})
                merged.update(raw["extra"])
                old["extra"] = merged
            old["last_fetched_at"] = now
            updated += 1

        merged_rows = sorted(
            existing.values(),
            key=lambda r: (r["indicator_id"], period_sort_key(r["period"])),
        )
        _write_jsonl(
            self.observations_path,
            ({k: r.get(k) for k in OBSERVATION_FIELDS} for r in merged_rows),
        )
        self._obs_cache = merged_rows
        return {
            "written": len(incoming),
            "added": added,
            "updated": updated,
            "changed": changed,
        }

    # ------------------------------------------------------------ 采集日志

    def append_fetch_log(self, event: str, **fields: Any) -> None:
        row = {"ts": _now_iso(), "event": event}
        row.update({k: v for k, v in fields.items() if v is not None})
        _append_jsonl(self.fetch_log_path, row)

    def read_fetch_log(self, limit: int = 50) -> list[dict]:
        rows = _read_jsonl(self.fetch_log_path)
        return rows[-limit:]

    def last_failure(self, indicator_id: str) -> dict | None:
        for row in reversed(self.read_fetch_log(limit=500)):
            if row.get("indicator_id") == indicator_id and row.get("event") in (
                "fetch_failed",
                "parse_failed",
                "waf_blocked",
            ):
                return row
        return None

    # ------------------------------------------------------------ 口径档案

    def append_revision(self, rec: dict) -> dict:
        rows = self.load_revisions()
        item = dict(rec)
        if not item.get("id"):
            item["id"] = f"rev-{len(rows) + 1:03d}"
        item.setdefault("created_at", _now_iso())
        item["speculation"] = item.get("speculation") or "暂无"
        _append_jsonl(self.revisions_path, item)
        return item

    def load_revisions(self) -> list[dict]:
        rows = _read_jsonl(self.revisions_path)
        return sorted(rows, key=lambda r: period_sort_key(str(r.get("effective_period") or "1970")))

    # ------------------------------------------------------------ 原始页存档

    def archive_raw(
        self, indicator_id: str, period: str, content: str | bytes, ext: str = "html"
    ) -> str:
        ext = (ext or "html").lstrip(".")
        period = normalize_period(period) if period else "latest"
        stamp = time.strftime("%Y%m%dT%H%M%S")
        folder = self.raw_dir / indicator_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{period}-{stamp}.{ext}"
        seq = 1
        while path.exists():
            path = folder / f"{period}-{stamp}-{seq}.{ext}"
            seq += 1
        data = content.encode("utf-8") if isinstance(content, str) else content
        _atomic_write_bytes(path, data)
        return self.rel(path)

    def archive_snapshot(
        self, indicator_id: str, name: str, content: str | bytes, ext: str = "html"
    ) -> str:
        """一页覆盖多期的数据源（如 SDDS 时间序列），按名字存一份快照。"""
        ext = (ext or "html").lstrip(".")
        stamp = time.strftime("%Y%m%dT%H%M%S")
        folder = self.raw_dir / indicator_id
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}-{stamp}.{ext}"
        seq = 1
        while path.exists():
            path = folder / f"{name}-{stamp}-{seq}.{ext}"
            seq += 1
        data = content.encode("utf-8") if isinstance(content, str) else content
        _atomic_write_bytes(path, data)
        return self.rel(path)

    def copy_manual_source(self, src: Path) -> str:
        self.ensure_dirs()
        stamp = time.strftime("%Y%m%dT%H%M%S")
        dest = self.imported_dir / f"{src.stem}-{stamp}{src.suffix or '.json'}"
        shutil.copyfile(src, dest)
        return self.rel(dest)

    # ------------------------------------------------------------ 渲染产物

    def write_board(self, html: str) -> Path:
        _atomic_write_text(self.board_path, html)
        return self.board_path
