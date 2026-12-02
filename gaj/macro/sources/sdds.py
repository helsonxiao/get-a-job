"""官方长序列源：国家统计局 SDDS 月度时间序列（英文页）。

一个静态页覆盖 2018-01 至今的全部月份，正好补上中文月度稿列表
只能回溯到 2022-01 的缺口。页面只含全国城镇调查失业率，不含 31 城。

已核对：与中文月度稿重叠的 24 个期次数值完全一致。
"""

from __future__ import annotations

import html as html_lib
import re

from ..indicators import Indicator, normalize_period, period_sort_key
from . import FetchResult
from .http_fetch import FetchError, http_get

SDDS_MONTHLY_URL = (
    "https://www.stats.gov.cn/english/Statisticaldata/nsdp/"
    "201508/t20150831_1238096.html"
)

_MONTHS = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}
_TABLE_RE = re.compile(r"<table.*?</table>", re.S)
_TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S)


def parse_unemployment_series(html_text: str) -> dict[str, float]:
    """返回 {YYYY-MM: value}，覆盖页面上全部月份。"""
    series: dict[str, float] = {}
    for table in _TABLE_RE.findall(html_text):
        if "Unemployment Rate in Urban Areas" not in table:
            continue
        for raw in _TR_RE.findall(table):
            cells = [
                html_lib.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                for c in _CELL_RE.findall(raw)
            ]
            if len(cells) != 2:
                continue
            m = re.match(r"^([A-Z][a-z]{2})/(\d{2})$", cells[0])
            if not m:
                continue
            month_name, short_year = m.group(1), m.group(2)
            if month_name not in _MONTHS:
                continue
            try:
                value = float(cells[1])
            except ValueError:
                continue
            year = 2000 + int(short_year)
            series[f"{year}-{_MONTHS[month_name]:02d}"] = value
        break
    if not series:
        raise FetchError("parse_failed", "SDDS 页中未找到 Unemployment Rate in Urban Areas 表")
    return dict(sorted(series.items(), key=lambda kv: period_sort_key(kv[0])))


def fetch_indicator(
    store,
    indicator: Indicator,
    period: str | None,
    cache: dict | None = None,
) -> FetchResult:
    cache = cache if cache is not None else {}
    cache_key = f"sdds_html:{indicator.id}"
    raw_key = f"sdds_raw:{indicator.id}"
    try:
        if cache_key not in cache:
            cache[cache_key] = http_get(SDDS_MONTHLY_URL)
        html_text = cache[cache_key]
        if raw_key not in cache:
            cache[raw_key] = store.archive_snapshot(
                indicator.id, "sdds-monthly-2018", html_text, "html"
            )
        raw_path = cache[raw_key]
        series = parse_unemployment_series(html_text)
    except FetchError as exc:
        return FetchResult(
            indicator_id=indicator.id,
            period=period or "",
            code=exc.code,
            error=exc.message,
        )

    since = indicator.available_since
    if since:
        series = {
            p: v for p, v in series.items() if period_sort_key(p) >= period_sort_key(since)
        }

    if period:
        wanted = normalize_period(period)
        if wanted not in series:
            return FetchResult(
                indicator_id=indicator.id,
                period=wanted,
                code="not_found",
                error=f"SDDS 序列中没有 {wanted}（起点 {since or '未知'}）",
                raw_path=raw_path,
                source_url=SDDS_MONTHLY_URL,
            )
        periods = [wanted]
    else:
        periods = list(series.keys())

    rows = [
        {
            "indicator_id": indicator.id,
            "period": p,
            "value": series[p],
            "unit": indicator.unit,
            "tier_used": indicator.tier,
            "source_kind": "http",
            "source_url": SDDS_MONTHLY_URL,
            "raw_path": raw_path,
            "note": "NBS SDDS 月度时间序列（英文页）",
        }
        for p in periods
    ]
    return FetchResult(
        indicator_id=indicator.id,
        period=periods[-1] if periods else (period or ""),
        ok=True,
        rows=rows,
        raw_path=raw_path,
        source_url=SDDS_MONTHLY_URL,
    )
