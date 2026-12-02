"""本地派生指标: BOSS 自采岗位薪资中位数。

只读 `data/jobs/` 下的 job.json, 不写索引、不改任何既有数据结构。
口径: 无锡岗位、近 180 天首次采集、salary.mid_10k 的样本中位数。
与平台/官方"平均薪酬"不可直接比较, 看板必须分色标注。
"""

from __future__ import annotations

import json
import statistics
from datetime import date, datetime, timedelta

from ... import config as cfg
from ..indicators import Indicator, latest_period
from . import FetchResult

WINDOW_DAYS = 180
MIN_SAMPLE = 10


def _parse_day(value: str) -> date | None:
    text = str(value or "")[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def collect_samples(today: date | None = None, window_days: int = WINDOW_DAYS) -> list[dict]:
    today = today or date.today()
    cutoff = today - timedelta(days=window_days)
    samples: list[dict] = []
    if not cfg.JOBS_DIR.exists():
        return samples
    for path in sorted(cfg.JOBS_DIR.glob("*/job.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if "无锡" not in str(data.get("city") or ""):
            continue
        first_seen = _parse_day(data.get("first_seen") or "")
        if first_seen is None or first_seen < cutoff:
            continue
        salary = data.get("salary") or {}
        mid = salary.get("mid_10k")
        if not isinstance(mid, (int, float)) or mid <= 0:
            continue
        samples.append(
            {
                "job_id": data.get("job_id") or path.parent.name,
                "mid_10k": float(mid),
                "first_seen": first_seen.isoformat(),
            }
        )
    return samples


def fetch_indicator(store, indicator: Indicator, period: str | None, cache: dict | None = None) -> FetchResult:
    period = period or latest_period("irregular")
    samples = collect_samples()
    if len(samples) < MIN_SAMPLE:
        return FetchResult(
            indicator_id=indicator.id,
            period=period,
            code="no_data",
            error=f"本地样本不足（{len(samples)} < {MIN_SAMPLE}），先跑 BOSS 采集",
        )
    values = [s["mid_10k"] for s in samples]
    median = round(statistics.median(values), 1)
    archive = {
        "metric": "median(salary.mid_10k)",
        "window_days": WINDOW_DAYS,
        "sample_size": len(samples),
        "computed_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "samples": samples,
    }
    raw_path = store.archive_raw(
        indicator.id,
        period,
        json.dumps(archive, ensure_ascii=False, indent=2),
        "json",
    )
    return FetchResult(
        indicator_id=indicator.id,
        period=period,
        ok=True,
        raw_path=raw_path,
        rows=[
            {
                "indicator_id": indicator.id,
                "period": period,
                "value": median,
                "unit": indicator.unit,
                "tier_used": indicator.tier,
                "source_kind": "local",
                "source_url": "",
                "raw_path": raw_path,
                "note": f"近 {WINDOW_DAYS} 天样本 {len(samples)} 条，中位数",
                "extra": {
                    "sample_size": len(samples),
                    "window_days": WINDOW_DAYS,
                    "statistic": "median",
                },
            }
        ],
    )
