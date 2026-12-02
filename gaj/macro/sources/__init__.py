"""采集器注册表 + 降级链执行。

路由规则 (指标定义的 source.kind):
  http    静态页抓取 + 解析 (统计局月度综合稿 / 季度 GDP 核算表)
  cdp     CDP 打开 WAF 源 (数据发布库); 被拦不自动重试
  local   本地派生 (BOSS 自采岗位薪资中位数)
  manual  只接受 `python3 -m gaj.macro import` 补录, fetch 时跳过
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..indicators import (
    GROUPS,
    GROUP_CHAINS,
    PRIMARY_LADDERS,
    Indicator,
    get_indicator,
    latest_period,
    normalize_period,
    period_sort_key,
)
from ..store import MacroStore

# 视为"没有有效值"的采集结果码: 不计入失败, 只记跳过/降级
SKIP_CODES = {"unavailable", "manual_only", "not_published"}


@dataclass
class FetchResult:
    indicator_id: str
    period: str = ""
    ok: bool = False
    rows: list[dict] = field(default_factory=list)
    raw_path: str = ""
    error: str = ""
    code: str = ""
    note: str = ""
    source_url: str = ""

    def as_dict(self) -> dict:
        return {
            "indicator_id": self.indicator_id,
            "period": self.period,
            "ok": self.ok,
            "code": self.code,
            "error": self.error,
            "note": self.note,
            "raw_path": self.raw_path,
            "source_url": self.source_url,
            "rows": len(self.rows),
        }


def fetch_indicator(
    store: MacroStore,
    indicator: Indicator,
    period: str | None = None,
    cache: dict | None = None,
) -> FetchResult:
    kind = (indicator.source or {}).get("kind", "")
    parser = (indicator.source or {}).get("parser", "")
    # 一页/一批覆盖多期的源: 不指定 period 时整批导入, 不收敛到最新一期
    bulk = bool((indicator.source or {}).get("bulk"))
    if period is None and not (kind == "http" and (parser.startswith("sdds_") or bulk)):
        period = latest_period(indicator.frequency)
    if (
        indicator.available_since
        and period
        and period_sort_key(normalize_period(period))
        < period_sort_key(indicator.available_since)
    ):
        return FetchResult(
            indicator_id=indicator.id,
            period=period,
            code="not_published",
            error=f"该源最早只到 {indicator.available_since}",
        )
    if (
        indicator.available_until
        and period
        and period_sort_key(normalize_period(period))
        > period_sort_key(indicator.available_until)
    ):
        return FetchResult(
            indicator_id=indicator.id,
            period=period,
            code="not_published",
            error=f"该源已停止披露，最后一期 {indicator.available_until}",
        )

    if indicator.status == "unavailable":
        return FetchResult(
            indicator_id=indicator.id,
            period=period,
            code="unavailable",
            note=indicator.note or "该层级不发布",
        )

    if kind == "manual":
        return FetchResult(
            indicator_id=indicator.id,
            period=period,
            code="manual_only",
            note=indicator.source.get("note") or "需手工补录",
        )

    try:
        if kind == "http":
            if parser.startswith("sdds_"):
                from . import sdds

                return sdds.fetch_indicator(store, indicator, period, cache)
            if parser == "miit_software":
                from . import miit

                return miit.fetch_indicator(store, indicator, period, cache)
            if parser == "nbs_wage_annual":
                from . import nbs_wage

                return nbs_wage.fetch_indicator(store, indicator, period, cache)
            from . import http_fetch

            return http_fetch.fetch_indicator(store, indicator, period, cache)
        if kind == "cdp":
            from . import cdp_fetch

            return cdp_fetch.fetch_indicator(store, indicator, period, cache)
        if kind == "local":
            from . import local

            return local.fetch_indicator(store, indicator, period, cache)
    except Exception as exc:  # 单指标异常不拖垮整组
        return FetchResult(
            indicator_id=indicator.id,
            period=period,
            code="internal",
            error=f"{type(exc).__name__}: {exc}",
        )

    return FetchResult(
        indicator_id=indicator.id,
        period=period,
        code="internal",
        error=f"未知 source.kind: {kind!r}",
    )


def _persist(store: MacroStore, results: list[FetchResult]) -> dict:
    rows: list[dict] = []
    for res in results:
        if res.ok:
            rows.extend(res.rows)
    summary = {"written": 0, "added": 0, "updated": 0, "changed": []}
    if rows:
        summary = store.upsert_observations(rows)
        for change in summary["changed"]:
            store.append_fetch_log("value_changed", **change)
    return summary


def fetch_one(
    store: MacroStore, indicator_id: str, period: str | None = None
) -> dict:
    ind = get_indicator(indicator_id)
    if ind is None:
        raise ValueError(f"未知指标: {indicator_id}")
    store.ensure_dirs()
    result = fetch_indicator(store, ind, period)
    summary = _persist(store, [result])

    event = "fetch_ok" if result.ok else (
        "fetch_skipped" if result.code in SKIP_CODES else "fetch_failed"
    )
    for row in result.rows:
        store.append_fetch_log(
            event,
            indicator_id=ind.id,
            period=row.get("period"),
            tier_used=row.get("tier_used"),
            value=row.get("value"),
            source_kind=row.get("source_kind"),
            raw_path=result.raw_path or None,
        )
    if not result.ok:
        store.append_fetch_log(
            event,
            indicator_id=ind.id,
            period=result.period,
            code=result.code,
            error=result.error or result.note,
            raw_path=result.raw_path or None,
        )

    return {
        "group": ind.group,
        "indicator": ind.id,
        "tier_used": ind.tier if result.ok else None,
        "tier_indicator": ind.id if result.ok else None,
        **summary,
        "failed": [] if result.ok or result.code in SKIP_CODES else [
            {"indicator_id": ind.id, "code": result.code, "error": result.error}
        ],
        "skipped": [result.as_dict()] if result.code in SKIP_CODES else [],
        "results": [result.as_dict()],
    }


def fetch_group(store: MacroStore, group: str, period: str | None = None) -> dict:
    if group not in GROUPS:
        raise ValueError(f"未知主题: {group} (可选: {', '.join(GROUPS)})")
    store.ensure_dirs()
    cache: dict = {}
    results: list[FetchResult] = []

    for indicator_id in GROUP_CHAINS[group]:
        ind = get_indicator(indicator_id)
        if ind is None:
            continue
        res = fetch_indicator(store, ind, period, cache)
        results.append(res)

    summary = _persist(store, results)

    for res in results:
        event = "fetch_ok" if res.ok else (
            "fetch_skipped" if res.code in SKIP_CODES else "fetch_failed"
        )
        if res.ok:
            for row in res.rows:
                store.append_fetch_log(
                    event,
                    indicator_id=res.indicator_id,
                    period=row.get("period"),
                    tier_used=row.get("tier_used"),
                    value=row.get("value"),
                    source_kind=row.get("source_kind"),
                    raw_path=res.raw_path or None,
                )
        else:
            store.append_fetch_log(
                event,
                indicator_id=res.indicator_id,
                period=res.period,
                code=res.code,
                error=res.error or res.note,
                raw_path=res.raw_path or None,
            )

    by_id = {r.indicator_id: r for r in results}
    tier_used = None
    tier_indicator = None
    for indicator_id in PRIMARY_LADDERS[group]:
        res = by_id.get(indicator_id)
        if res is not None and res.ok:
            tier_indicator = indicator_id
            tier_used = get_indicator(indicator_id).tier
            break

    failed = [
        {"indicator_id": r.indicator_id, "code": r.code, "error": r.error}
        for r in results
        if not r.ok and r.code not in SKIP_CODES
    ]
    skipped = [r.as_dict() for r in results if r.code in SKIP_CODES]

    return {
        "group": group,
        "group_label": GROUPS[group],
        "tier_used": tier_used,
        "tier_indicator": tier_indicator,
        **summary,
        "failed": failed,
        "skipped": skipped,
        "results": [r.as_dict() for r in results],
    }
