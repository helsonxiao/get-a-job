"""工信部软件业月报采集。

列表页由 JS 从 CMS 接口分页加载, 换页参数是 `paramJson={"pageNo":N,"pageSize":24}`;
文章本身是静态 HTML, 正文形如:
    "前三季度，我国软件业务收入118031亿元，同比增长8.4%。
     软件业利润总额13300亿元，同比增长1.6%。"

只取两条一致披露的指标: 软件业务收入累计同比、利润总额累计同比。
2023 年起的月报不再披露从业人数和工资总额, 因此不纳入本组, 避免造出断头序列。
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse

from ..indicators import Indicator, normalize_period, period_sort_key
from . import FetchResult
from .http_fetch import FetchError, http_get, html_to_text

LIST_API = "https://www.miit.gov.cn/api-gateway/jpaas-publish-server/front/page/build/unit"
ARTICLE_BASE = "https://www.miit.gov.cn"
PAGE_SIZE = 24
MAX_PAGES = 60
LIST_PARAMS = {
    "parseType": "buildstatic",
    "webId": "8d828e408d90447786ddbe128d495e9e",
    "tplSetId": "209741b2109044b5b7695700b2bec37e",
    "pageType": "column",
    "tagId": "当前栏目_list",
    "editType": "null",
    "pageId": "c96dad92df964231a1167198e15b61c5",
}

_ITEM_RE = re.compile(
    r'<a class="fl" href="([^"]+)"[^>]*title="([^"]*)"[^>]*>.*?</a>\s*'
    r'<span class="fr">([\d-]+)</span>',
    re.S,
)


def infer_period(title: str) -> str | None:
    """从标题推断累计期次; 无法识别返回 None。"""
    m = re.search(r"(20\d{2})年", title)
    if not m:
        return None
    year = m.group(1)
    if "前三季度" in title:
        return f"{year}-09"
    if "上半年" in title:
        return f"{year}-06"
    if "一季度" in title:
        return f"{year}-03"
    m = re.search(r"1\s*[-—–]\s*(\d{1,2})\s*月", title)
    if m:
        month = int(m.group(1))
        if 1 <= month <= 12:
            return f"{year}-{month:02d}"
    # "2017年软件业经济运行情况" 这类年度稿
    return f"{year}-12"


def _growth(segment: str) -> float | None:
    m = re.search(r"(增长|下降)\s*([0-9]+(?:\.[0-9]+)?)\s*%", segment)
    if not m:
        return None
    value = float(m.group(2))
    return -value if m.group(1) == "下降" else value


def _growth_for(text: str, keyword: str) -> float | None:
    """取包含关键词的句子里第一个带百分比的增长/下降。

    不能只看关键词后 160 字: 导语里常先出现"利润总额增势平稳"这类没有数字的表述。
    """
    for sentence in re.split(r"[。；;]", text):
        if keyword in sentence:
            value = _growth(sentence)
            if value is not None:
                return value
    return None


def _employment(text: str) -> tuple[float | None, float | None]:
    """返回 (从业平均人数 万人, 累计同比 %); 2022 年起月报不再披露。"""
    for sentence in re.split(r"[。；;]", text):
        if "从业平均人数" not in sentence and "从业人员平均人数" not in sentence:
            continue
        match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*万人", sentence)
        people = float(match.group(1)) if match else None
        return people, _growth(sentence)
    return None, None


def parse_report(html_text: str) -> dict[str, float | None]:
    """返回累计同比增速与从业人数; 缺失项为 None。"""
    text = html_to_text(html_text)
    employees, employment_growth = _employment(text)
    return {
        "software_revenue_growth": _growth_for(text, "软件业务收入"),
        "software_profit_growth": _growth_for(text, "利润总额"),
        "software_employment_growth": employment_growth,
        "software_employees_wan": employees,
    }


def _list_page(page: int, cache: dict) -> list[dict]:
    key = f"miit:list:{page}"
    if key in cache:
        return cache[key]
    params = dict(LIST_PARAMS)
    params["paramJson"] = json.dumps({"pageNo": page, "pageSize": PAGE_SIZE})
    url = LIST_API + "?" + urllib.parse.urlencode(params)
    try:
        payload = json.loads(http_get(url))
    except ValueError as exc:
        raise FetchError("parse_failed", f"工信部列表接口返回非 JSON: {exc}")
    body = (payload.get("data") or {}).get("html") or ""
    items = []
    for href, title, published in _ITEM_RE.findall(body):
        period = infer_period(title)
        if period is None:
            continue
        items.append(
            {
                "url": ARTICLE_BASE + href,
                "title": title,
                "published": published,
                "period": period,
            }
        )
    cache[key] = items
    return items


def _is_software_title(title: str) -> bool:
    return "软件业" in title or "软件和信息技术服务业" in title


def _title_score(title: str) -> int:
    """同一期次可能有多篇稿; 优先取带完整增速表述的。"""
    if "运行情况" in title:
        return 3
    if "统计公报" in title or "运行良好" in title or "开局良好" in title:
        return 2
    return 1


def list_reports(cache: dict, since: str = "") -> list[dict]:
    """按时间升序返回软件业相关稿件 (同一期次可能多篇)。"""
    reports: list[dict] = []
    seen: set[str] = set()
    stop_before = (since or "")[:4]
    for page in range(1, MAX_PAGES + 1):
        try:
            items = _list_page(page, cache)
        except FetchError:
            if reports:
                break
            raise
        if not items:
            break
        for item in items:
            if not _is_software_title(item["title"]):
                continue
            if item["url"] in seen:
                continue
            seen.add(item["url"])
            item["score"] = _title_score(item["title"])
            reports.append(item)
        oldest = min(item["published"] for item in items)
        if stop_before and oldest < f"{stop_before}-01-01":
            break
    return sorted(reports, key=lambda item: (period_sort_key(item["period"]), -item["score"]))


def _article(url: str, cache: dict) -> str:
    key = f"miit:article:{url}"
    if key not in cache:
        cache[key] = http_get(url)
        time.sleep(0.1)
    return cache[key]


def _parsed(url: str, html: str, cache: dict) -> dict:
    key = f"miit:parsed:{url}"
    if key not in cache:
        cache[key] = parse_report(html)
    return cache[key]


def fetch_indicator(
    store,
    indicator: Indicator,
    period: str | None,
    cache: dict | None = None,
) -> FetchResult:
    cache = cache if cache is not None else {}
    since = indicator.available_since
    try:
        reports = list_reports(cache, since)
    except FetchError as exc:
        return FetchResult(
            indicator_id=indicator.id,
            period=period or "",
            code=exc.code,
            error=exc.message,
        )

    if since:
        since_key = period_sort_key(since)
        reports = [r for r in reports if period_sort_key(r["period"]) >= since_key]

    by_period: dict[str, list[dict]] = {}
    for report in reports:
        by_period.setdefault(report["period"], []).append(report)
    for items in by_period.values():
        items.sort(key=lambda item: -item.get("score", 1))

    if period:
        wanted = normalize_period(period)
        if since and period_sort_key(wanted) < period_sort_key(since):
            return FetchResult(
                indicator_id=indicator.id,
                period=wanted,
                code="not_published",
                error=f"该源最早只到 {since}",
            )
        if wanted not in by_period:
            return FetchResult(
                indicator_id=indicator.id,
                period=wanted,
                code="not_found",
                error=f"工信部列表中没找到 {wanted} 的软件业稿",
            )
        targets = [wanted]
    else:
        targets = sorted(by_period, key=period_sort_key)

    rows = []
    raw_path = ""
    source_url = ""
    last_code = "not_found"
    last_error = "没有可解析的软件业稿件"
    for target in targets:
        found = None
        for report in by_period[target][:3]:
            try:
                html = _article(report["url"], cache)
            except FetchError as exc:
                last_code, last_error = exc.code, exc.message
                continue
            raw_key = f"miit:raw:{report['period']}"
            if raw_key not in cache:
                cache[raw_key] = store.archive_snapshot(
                    "miit_software", f"report-{report['period']}", html, "html"
                )
            raw_path = cache[raw_key]
            source_url = report["url"]
            parsed = _parsed(report["url"], html, cache)
            value = parsed.get(indicator.id)
            if value is None:
                last_code = "parse_failed"
                last_error = f"正文未识别出 {indicator.name}（原始页已存档: {raw_path}）"
                continue
            found = value
            extra = {}
            if (
                indicator.id == "software_employment_growth"
                and parsed.get("software_employees_wan") is not None
            ):
                extra["employees_wan"] = parsed["software_employees_wan"]
            break
        if found is None:
            if period:
                return FetchResult(
                    indicator_id=indicator.id,
                    period=target,
                    code=last_code,
                    error=last_error,
                    raw_path=raw_path,
                    source_url=source_url,
                )
            continue
        rows.append(
            {
                "indicator_id": indicator.id,
                "period": target,
                "value": found,
                "unit": indicator.unit,
                "tier_used": indicator.tier,
                "source_kind": "http",
                "source_url": source_url,
                "raw_path": raw_path,
                "note": "工信部软件业月报/年度稿（年初至该期累计同比）",
                "extra": extra,
            }
        )

    if not rows:
        return FetchResult(
            indicator_id=indicator.id,
            period=period or "",
            code="not_found",
            error="没有可解析的软件业月报",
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
