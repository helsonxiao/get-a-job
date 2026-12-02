"""统计局分行业年平均工资（年度）。

来源是每年 5 月左右发布的《城镇单位就业人员年平均工资情况》系列稿。
2023 年起改为一篇合并发布（表 2 非私营、表 3 私营）；2022 年及以前非私营、
私营分开发布，本模块只取非私营稿（与合并稿表 2 同口径）。

取两行：信息传输、软件和信息技术服务业；合计（作对照基线）。
"""

from __future__ import annotations

import re

from ..indicators import Indicator, normalize_period
from . import FetchResult
from .http_fetch import FetchError, _table_rows, html_to_text, http_get

WAGE_ARTICLES = {
    "2016": "https://www.stats.gov.cn/sj/zxfb/202302/t20230203_1899525.html",
    "2017": "https://www.stats.gov.cn/sj/zxfb/202302/t20230203_1899943.html",
    "2018": "https://www.stats.gov.cn/sj/zxfb/202302/t20230203_1900311.html",
    "2019": "https://www.stats.gov.cn/sj/zxfb/202302/t20230203_1900727.html",
    "2020": "https://www.stats.gov.cn/sj/zxfb/202302/t20230203_1901108.html",
    "2021": "https://www.stats.gov.cn/sj/zxfb/202302/t20230203_1901472.html",
    "2022": "https://www.stats.gov.cn/sj/zxfb/202305/t20230509_1939290.html",
    "2023": "https://www.stats.gov.cn/sj/zxfb/202405/t20240520_1950434.html",
    "2024": "https://www.stats.gov.cn/sj/zxfb/202505/t20250516_1959826.html",
    "2025": "https://www.stats.gov.cn/sj/zxfb/202605/t20260515_1963707.html",
}

_TABLE_RE = re.compile(r"<table.*?</table>", re.S | re.I)
_CHALLENGE_MARKERS = ("Please enable JavaScript", "wzws_cid")


def _is_challenge(html_text: str) -> bool:
    head = html_text[:6000]
    return any(marker in head for marker in _CHALLENGE_MARKERS)


def _get_html(url: str, cache: dict) -> str:
    """优先纯 HTTP；遇到 WAF 挑战页时回落到已运行的 Chrome（CDP）。"""
    key = f"nbs_wage:html:{url}"
    if key in cache:
        return cache[key]
    try:
        html_text = http_get(url)
        if not _is_challenge(html_text):
            cache[key] = html_text
            return html_text
    except FetchError:
        pass
    from .cdp_fetch import fetch_page

    html_text, _text, error = fetch_page(url, timeout=20)
    if error:
        code = "waf_blocked" if error == "waf_blocked" else "unreachable"
        raise FetchError(
            code,
            "统计局页面被 WAF 拦截，且 CDP 补采失败（先跑 python3 -m gaj setup-chrome）："
            f"{error}",
        )
    cache[key] = html_text
    return html_text


def _to_number(cell: str) -> int | None:
    text = (cell or "").replace(",", "").replace("，", "").strip()
    try:
        value = float(text)
    except ValueError:
        return None
    if value < 1000 or value > 10_000_000:
        return None
    return int(round(value))


def _current_column(rows: list[list[str]], article_year: str) -> int:
    """表头列顺序不固定: 2016-2018 稿是「上年 | 本年」，2019 起是「本年 | 上年」。"""
    for cells in rows:
        label = re.sub(r"\s+", "", cells[0] or "")
        if not label.startswith("行业"):
            continue
        for index, cell in enumerate(cells):
            if re.sub(r"\s+", "", cell or "") == f"{article_year}年":
                return index
        break
    return 1


def parse_wage_article(html_text: str, year: str = "") -> dict[str, int | None]:
    """返回 {"ict": 信息传输行业年平均工资, "all": 合计年平均工资}。"""
    result: dict[str, int | None] = {"ict": None, "all": None}
    article_year = year or _article_year(html_text, "")
    for match in _TABLE_RE.finditer(html_text):
        table = match.group(0)
        context = html_text[max(0, match.start() - 300) : match.start()]
        if "私营" in context and "非私营" not in context:
            continue  # 2023 年起的表 3（私营单位），不要
        rows = _table_rows(table)
        column = _current_column(rows, article_year)
        for cells in rows:
            if not cells or len(cells) <= column:
                continue
            label = re.sub(r"\s+", "", cells[0])
            if "信息传输" in label and result["ict"] is None:
                result["ict"] = _to_number(cells[column])
            elif label in ("合计", "全部", "总计", "全国总计") and result["all"] is None:
                result["all"] = _to_number(cells[column])
        if result["ict"] is not None:
            break
    return result


def _article_year(html_text: str, fallback: str) -> str:
    m = re.search(r"(20\d{2})年", html_to_text(html_text[:3000]))
    return m.group(1) if m else fallback


def fetch_indicator(
    store,
    indicator: Indicator,
    period: str | None,
    cache: dict | None = None,
) -> FetchResult:
    cache = cache if cache is not None else {}
    since = indicator.available_since
    years = sorted(WAGE_ARTICLES)
    if since:
        years = [y for y in years if y >= since]

    if period:
        wanted = normalize_period(period)
        if since and wanted < since:
            return FetchResult(
                indicator_id=indicator.id,
                period=wanted,
                code="not_published",
                error=f"该源最早只到 {since}",
            )
        if wanted not in WAGE_ARTICLES:
            return FetchResult(
                indicator_id=indicator.id,
                period=wanted,
                code="not_found",
                error=f"年平均工资稿未配置 {wanted} 年",
            )
        targets = [wanted]
    else:
        targets = years

    key = "ict" if indicator.id == "wage_ict_annual_national" else "all"
    rows = []
    raw_path = ""
    source_url = ""
    for year in targets:
        source_url = WAGE_ARTICLES[year]
        try:
            html_text = _get_html(source_url, cache)
        except FetchError as exc:
            if period:
                return FetchResult(
                    indicator_id=indicator.id,
                    period=year,
                    code=exc.code,
                    error=exc.message,
                )
            continue
        raw_key = f"nbs_wage:raw:{year}"
        if raw_key not in cache:
            cache[raw_key] = store.archive_snapshot(
                "nbs_wage", f"annual-{year}", html_text, "html"
            )
        raw_path = cache[raw_key]
        article_year = _article_year(html_text, year)
        parsed = parse_wage_article(html_text, article_year)
        value = parsed.get(key)
        if value is None:
            if period:
                return FetchResult(
                    indicator_id=indicator.id,
                    period=year,
                    code="parse_failed",
                    error=f"表中未找到 {indicator.name}（原始页已存档: {raw_path}）",
                    raw_path=raw_path,
                    source_url=source_url,
                )
            continue
        rows.append(
            {
                "indicator_id": indicator.id,
                "period": article_year,
                "value": value,
                "unit": indicator.unit,
                "tier_used": indicator.tier,
                "source_kind": "http",
                "source_url": source_url,
                "raw_path": raw_path,
                "note": "城镇非私营单位分行业门类年平均工资",
            }
        )

    if not rows:
        return FetchResult(
            indicator_id=indicator.id,
            period=period or "",
            code="parse_failed",
            error="没有可解析的年平均工资稿",
            raw_path=raw_path,
            source_url=source_url,
        )
    return FetchResult(
        indicator_id=indicator.id,
        period=rows[-1]["period"],
        ok=True,
        rows=rows,
        raw_path=raw_path,
        source_url=source_url,
    )
