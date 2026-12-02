"""统计局静态页采集: 列表翻页定位文章 + 正则/HTMLParser 解析。

实测要点 (2026-11-29):
  - 列表页 `sj/zxfb/` 与其 `index_N.html` 均可访问, 标题在 `<a title='...'>`,
    日期在紧随其后的 `<span>` 内;
  - 月度综合稿标题不固定 (可能是 "10月份国民经济…" / "前三季度经济运行…"),
    所以先按发布月和标题特征筛候选, 再用正文里的 "N月份，全国城镇调查失业率"
    核对期次, 不猜;
  - 季度 GDP 核算结果稿标题含 "国内生产总值" + "初步核算结果"。
"""

from __future__ import annotations

import html as html_lib
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date
from urllib.parse import urljoin

from ..indicators import Indicator, normalize_period
from . import FetchResult

STATS_BASE = "https://www.stats.gov.cn/sj/zxfb/"
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
TIMEOUT = 20


class FetchError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ListItem:
    title: str
    url: str
    published: date | None


# ---------------------------------------------------------------- 网络


def http_get(
    url: str,
    referer: str | None = None,
    timeout: int = TIMEOUT,
    cookie: str | None = None,
    _retry: bool = True,
) -> str:
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    if referer:
        headers["Referer"] = referer
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, "ignore")
    except urllib.error.HTTPError as exc:
        # 统计局 WAF: 302 回自身并下发 wzws_cid, 带上该 Cookie 再请求一次
        if _retry and exc.code in (301, 302, 303, 307, 308):
            location = urljoin(url, exc.headers.get("Location") or url)
            set_cookie = exc.headers.get("Set-Cookie") or ""
            next_cookie = set_cookie.split(";", 1)[0].strip() or cookie
            if next_cookie:
                return http_get(
                    location,
                    referer=referer,
                    timeout=timeout,
                    cookie=next_cookie,
                    _retry=False,
                )
        raise FetchError("unreachable", f"HTTP {exc.code}: {url}")
    except Exception as exc:  # 超时 / DNS / 连接被重置
        raise FetchError("unreachable", f"{type(exc).__name__}: {exc} ({url})")


# ---------------------------------------------------------------- 列表页

_ITEM_RE = re.compile(
    r"<li>\s*<a[^>]+href=\"([^\"]+)\"[^>]*title=(['\"])(.*?)\2[^>]*>.*?</a>.*?<span>\s*([\d-]+)\s*</span>",
    re.S,
)


def parse_list_page(html_text: str) -> list[ListItem]:
    items: list[ListItem] = []
    for m in _ITEM_RE.finditer(html_text):
        href, title, date_text = m.group(1), m.group(3), m.group(4)
        try:
            published = date.fromisoformat(date_text)
        except ValueError:
            published = None
        items.append(
            ListItem(title=html_lib.unescape(title).strip(), url=urljoin(STATS_BASE, href), published=published)
        )
    return items


def iter_index_items(cache: dict, max_pages: int = 12) -> list[ListItem]:
    """按页顺序返回列表项 (新→旧)。页内容缓存在 cache 里, 同一次 fetch 只抓一次。"""
    items: list[ListItem] = []
    for page in range(max_pages):
        url = STATS_BASE if page == 0 else f"{STATS_BASE}index_{page}.html"
        if url not in cache:
            try:
                cache[url] = http_get(url)
            except FetchError:
                break  # 翻到底: 更早的 index_N.html 返回 404
        parsed = parse_list_page(cache[url])
        if not parsed:
            break
        items.extend(parsed)
    return items


# ---------------------------------------------------------------- 期次推断


def infer_monthly_period(title: str, published: date | None) -> str | None:
    m = re.search(r"(20\d{2})年\s*(\d{1,2})月份", title)
    if m:
        return normalize_period(f"{m.group(1)}-{int(m.group(2)):02d}")
    m = re.search(r"(\d{1,2})月份", title)
    if m and published:
        month = int(m.group(1))
        year = published.year if month <= published.month else published.year - 1
        if 1 <= month <= 12:
            return f"{year}-{month:02d}"
    if published:
        if "上半年" in title:
            return f"{published.year}-06"
        if "前三季度" in title:
            return f"{published.year}-09"
        if "一季度" in title:
            return f"{published.year}-03"
        if "全年" in title:
            return f"{published.year - 1}-12"
        # 12 月数据随年度综述在次年 1 月发布, 标题常作
        # "2024年经济运行…" / "2025年经济发展…", 没有"12月份"字样
        m = re.match(r"(20\d{2})年", title)
        if m and published.month in (1, 2):
            year = int(m.group(1))
            if published.year == year + 1 and (
                "经济运行" in title or "经济发展" in title or "国民经济" in title
            ):
                return f"{year}-12"
    return None


def infer_gdp_period(title: str) -> str | None:
    m = re.search(r"(20\d{2})年", title)
    if not m:
        return None
    year = int(m.group(1))
    for label, quarter in (("一季度", 1), ("二季度", 2), ("三季度", 3), ("四季度", 4)):
        if label in title:
            return f"{year}-Q{quarter}"
    if "上半年" in title:
        return f"{year}-Q2"
    if "前三季度" in title:
        return f"{year}-Q3"
    if "全年" in title:
        return f"{year}-Q4"
    return None


def period_from_article(text: str, published: date | None) -> str | None:
    m = re.search(r"(20\d{2})年\s*(\d{1,2})月份[，,、\s]*全国城镇调查失业率", text)
    if m:
        return normalize_period(f"{m.group(1)}-{int(m.group(2)):02d}")
    m = re.search(r"(\d{1,2})月份[，,、\s]*全国城镇调查失业率", text)
    if m and published:
        month = int(m.group(1))
        year = published.year if month <= published.month else published.year - 1
        return f"{year}-{month:02d}"
    return None


def _is_monthly_title(title: str) -> bool:
    if "国内生产总值" in title:
        return False
    return "国民经济" in title or "经济运行" in title or "经济发展" in title


# ---------------------------------------------------------------- 解析


def html_to_text(html_text: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", html_text, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_lib.unescape(text)
    return re.sub(r"[\s\u3000]+", " ", text)


def parse_unemployment_values(html_text: str) -> dict[str, float]:
    """从月度综合稿提取全国与 31 大城市失业率。取不到某项就跳过该项。"""
    text = html_to_text(html_text)
    out: dict[str, float] = {}
    m = re.search(r"全国城镇调查失业率为?\s*([0-9]+(?:\.[0-9]+)?)\s*%", text)
    if m:
        out["unemp_national"] = float(m.group(1))
    m = re.search(r"31\s*个大城市城镇调查失业率为?\s*([0-9]+(?:\.[0-9]+)?)\s*%", text)
    if m:
        out["unemp_31cities"] = float(m.group(1))
    return out


_TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELL_RE = re.compile(r"<t[dh][^>]*>(.*?)</t[dh]>", re.S)


def _table_rows(html_text: str) -> list[list[str]]:
    rows = []
    for raw in _TR_RE.findall(html_text):
        cells = [
            html_lib.unescape(re.sub(r"<[^>]+>", "", c)).strip()
            for c in _CELL_RE.findall(raw)
        ]
        if cells:
            rows.append(cells)
    return rows


def parse_gdp_ict(html_text: str) -> dict:
    """从季度 GDP 核算表提取信息传输、软件和信息技术服务业。

    表头实测为: 三季度 | 前三季度 | 三季度 | 前三季度
    行: 行业 | 当季绝对额(亿元) | 累计绝对额(亿元) | 当季同比(%) | 累计同比(%)
    """
    for cells in _table_rows(html_text):
        if not cells or "信息传输" not in cells[0]:
            continue
        name = cells[0]
        if len(cells) >= 5:
            quarter_abs, cumulative_abs = cells[1], cells[2]
            quarter_yoy, cumulative_yoy = cells[3], cells[4]
        elif len(cells) == 3:
            quarter_abs, cumulative_abs = cells[1], ""
            quarter_yoy, cumulative_yoy = cells[2], ""
        else:
            continue
        try:
            return {
                "ict_national": {
                    "value": float(quarter_yoy),
                    "extra": {
                        "absolute": float(quarter_abs),
                        "absolute_unit": "亿元",
                        "cumulative_absolute": float(cumulative_abs) if cumulative_abs else None,
                        "cumulative_yoy": float(cumulative_yoy) if cumulative_yoy else None,
                        "row_label": name,
                    },
                }
            }
        except ValueError:
            raise FetchError(
                "parse_failed", f"GDP 行业行无法解析为数字: {cells}"
            )
    raise FetchError("parse_failed", "季度 GDP 表中未找到「信息传输、软件和信息技术服务业」行")


# ---------------------------------------------------------------- 文章定位


def _fetch_article(item: ListItem, cache: dict) -> str:
    if item.url not in cache:
        cache[item.url] = http_get(item.url)
    return cache[item.url]


def find_monthly_article(period: str | None, cache: dict, max_pages: int = 70) -> tuple[str, ListItem, str]:
    items = iter_index_items(cache, max_pages=max_pages)
    candidates = [it for it in items if _is_monthly_title(it.title)]
    if not candidates:
        raise FetchError("not_found", "统计局发布列表中未找到月度国民经济运行稿")

    if period:
        wanted = normalize_period(period)
        narrowed = [
            it for it in candidates if infer_monthly_period(it.title, it.published) == wanted
        ]
        candidates = narrowed or candidates[:6]

    tried: list[str] = []
    for item in candidates[:6]:
        text = _fetch_article(item, cache)
        resolved = period_from_article(html_to_text(text), item.published)
        if resolved is None:
            resolved = infer_monthly_period(item.title, item.published)
        if resolved is None:
            continue
        if period and resolved != normalize_period(period):
            tried.append(f"{item.title}→{resolved}")
            continue
        return text, item, resolved

    detail = f"；已尝试: {', '.join(tried)}" if tried else ""
    raise FetchError(
        "not_found",
        f"未定位到期次 {period or '(最新)'} 的月度综合稿{detail}",
    )


def find_gdp_article(period: str | None, cache: dict, max_pages: int = 70) -> tuple[str, ListItem, str]:
    items = iter_index_items(cache, max_pages=max_pages)
    candidates = [
        it
        for it in items
        if "国内生产总值" in it.title and "初步核算" in it.title
    ]
    if not candidates:
        raise FetchError("not_found", "统计局发布列表中未找到季度 GDP 初步核算结果稿")

    if period:
        wanted = normalize_period(period)
        for item in candidates:
            if infer_gdp_period(item.title) == wanted:
                text = _fetch_article(item, cache)
                return text, item, wanted

    item = candidates[0]
    resolved = infer_gdp_period(item.title)
    if resolved is None:
        raise FetchError("parse_failed", f"无法从标题推断季度: {item.title}")
    if period and resolved != normalize_period(period):
        raise FetchError("not_found", f"未定位到期次 {period} 的 GDP 核算稿")
    text = _fetch_article(item, cache)
    return text, item, resolved


def find_article(parser: str, period: str | None, cache: dict) -> tuple[str, ListItem, str]:
    if parser == "stats_unemployment":
        return find_monthly_article(period, cache)
    if parser == "stats_gdp_ict":
        return find_gdp_article(period, cache)
    raise FetchError("internal", f"未知解析器: {parser}")


# ---------------------------------------------------------------- 入口


def fetch_indicator(
    store,
    indicator: Indicator,
    period: str | None,
    cache: dict | None = None,
) -> FetchResult:
    cache = cache if cache is not None else {}
    parser = (indicator.source or {}).get("parser", "")
    raw_path = ""
    try:
        html_text, item, resolved = find_article(parser, period, cache)
        raw_path = store.archive_raw(indicator.id, resolved, html_text, "html")
    except FetchError as exc:
        return FetchResult(
            indicator_id=indicator.id,
            period=period or "",
            code=exc.code,
            error=exc.message,
        )

    try:
        if parser == "stats_unemployment":
            values = parse_unemployment_values(html_text)
            if indicator.id not in values:
                raise FetchError(
                    "parse_failed",
                    f"正文中未找到该指标（{indicator.name}）",
                )
            rows = [
                {
                    "indicator_id": indicator.id,
                    "period": resolved,
                    "value": values[indicator.id],
                    "unit": indicator.unit,
                    "tier_used": indicator.tier,
                    "source_kind": "http",
                    "source_url": item.url,
                    "raw_path": raw_path,
                }
            ]
        else:
            parsed = parse_gdp_ict(html_text)
            if indicator.id not in parsed:
                raise FetchError("parse_failed", f"表中未找到指标 {indicator.id}")
            payload = parsed[indicator.id]
            rows = [
                {
                    "indicator_id": indicator.id,
                    "period": resolved,
                    "value": payload["value"],
                    "unit": indicator.unit,
                    "tier_used": indicator.tier,
                    "source_kind": "http",
                    "source_url": item.url,
                    "raw_path": raw_path,
                    "is_preliminary": True,
                    "extra": payload.get("extra") or {},
                }
            ]
    except FetchError as exc:
        return FetchResult(
            indicator_id=indicator.id,
            period=resolved,
            code=exc.code,
            error=f"{exc.message}（原始页已存档: {raw_path}）",
            raw_path=raw_path,
            source_url=item.url,
        )

    return FetchResult(
        indicator_id=indicator.id,
        period=resolved,
        ok=True,
        rows=rows,
        raw_path=raw_path,
        source_url=item.url,
    )
