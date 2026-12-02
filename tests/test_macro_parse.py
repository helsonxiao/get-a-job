from __future__ import annotations

from datetime import date
from pathlib import Path

from gaj.macro.sources import http_fetch as H
from gaj.macro.sources import miit, nbs_wage
from gaj.macro.sources.sdds import parse_unemployment_series

FIXTURES = Path(__file__).parent / "fixtures" / "macro"


def test_parse_sdds_long_series():
    series = parse_unemployment_series(
        (FIXTURES / "sdds_unemployment.html").read_text(encoding="utf-8")
    )
    assert len(series) == 106
    assert series["2018-01"] == 5.0
    assert series["2020-02"] == 6.2
    assert series["2026-10"] == 5.1


def _monthly() -> str:
    return (FIXTURES / "monthly_2026_10.html").read_text(encoding="utf-8")


def _gdp() -> str:
    return (FIXTURES / "gdp_2026_q3.html").read_text(encoding="utf-8")


def test_parse_unemployment_values():
    values = H.parse_unemployment_values(_monthly())
    assert values == {"unemp_national": 5.1, "unemp_31cities": 5.1}


def test_parse_article_period_from_body():
    text = H.html_to_text(_monthly())
    assert H.period_from_article(text, date(2026, 11, 16)) == "2026-10"


def test_parse_article_period_requires_publish_year():
    text = H.html_to_text(_monthly())
    assert H.period_from_article(text, None) is None


def test_parse_gdp_ict():
    parsed = H.parse_gdp_ict(_gdp())
    item = parsed["ict_national"]
    assert item["value"] == 9.8
    assert item["extra"]["absolute"] == 17187.0
    assert item["extra"]["cumulative_yoy"] == 10.4


def test_parse_list_page_accepts_double_quoted_title():
    html = (
        '<ul><li><a href="/sj/zxfb/t.html" title="10月份国民经济运行">x</a>'
        "<span>2026-11-16</span></li></ul>"
    )
    items = H.parse_list_page(html)
    assert len(items) == 1
    assert items[0].title == "10月份国民经济运行"
    assert items[0].url.endswith("/sj/zxfb/t.html")
    assert items[0].published == date(2026, 11, 16)


def test_http_get_retries_waf_cookie_once(monkeypatch):
    """统计局 WAF: 302 回自身并下发 wzws_cid, 带 Cookie 重试一次后应拿到正文。"""
    import io
    import urllib.error

    calls = []

    class _Resp:
        headers = type("_H", (), {"get_content_charset": lambda self: "utf-8"})()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"<html>ok</html>"

    def fake_urlopen(req, timeout=None):
        calls.append(req)
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                req.full_url,
                302,
                "Found",
                {"Set-Cookie": "wzws_cid=abc123; Path=/; HttpOnly", "Location": req.full_url},
                io.BytesIO(b""),
            )
        return _Resp()

    monkeypatch.setattr(H.urllib.request, "urlopen", fake_urlopen)
    assert H.http_get("https://example.test/a") == "<html>ok</html>"
    assert len(calls) == 2
    assert calls[1].get_header("Cookie") == "wzws_cid=abc123"


def test_infer_monthly_period_from_titles():
    assert H.infer_monthly_period("10月份国民经济运行总体平稳、向新向优", date(2026, 11, 16)) == "2026-10"
    assert H.infer_monthly_period(
        "前三季度经济运行总体平稳 高质量发展取得新成效", date(2026, 10, 19)
    ) == "2026-09"
    assert H.infer_monthly_period("上半年国民经济运行总体平稳", date(2026, 7, 15)) == "2026-06"
    assert H.infer_monthly_period("2025年全年国民经济运行情况", date(2026, 1, 17)) == "2025-12"


def test_infer_gdp_period_from_titles():
    assert H.infer_gdp_period("2026年三季度国内生产总值初步核算结果") == "2026-Q3"
    assert H.infer_gdp_period("2026年二季度和上半年国内生产总值初步核算结果") == "2026-Q2"
    assert H.infer_gdp_period("没有年份的稿子") is None


def test_parse_list_page():
    html = """
    <ul><li><a class="fl" href="./202611/t20261116_1965844.html"
      title='10月份国民经济运行总体平稳、向新向优'>x</a><span>2026-11-16</span></li></ul>
    """
    items = H.parse_list_page(html)
    assert len(items) == 1
    assert items[0].title.startswith("10月份")
    assert items[0].published == date(2026, 11, 16)
    assert items[0].url.endswith("202611/t20261116_1965844.html")


def test_infer_miit_period_from_titles():
    assert miit.infer_period("2026年前三季度软件业运行情况") == "2026-09"
    assert miit.infer_period("2024年1—11月份软件业运行情况") == "2024-11"
    assert miit.infer_period("2016年1-11月软件业经济运行情况") == "2016-11"
    assert miit.infer_period("2017年软件业经济运行情况") == "2017-12"
    assert miit.infer_period("没有年份的稿子") is None


def test_parse_miit_report_skips_lead_paragraph():
    html = (FIXTURES / "miit_software_2026_09.html").read_text(encoding="utf-8")
    parsed = miit.parse_report(html)
    assert parsed["software_revenue_growth"] == 8.4
    assert parsed["software_profit_growth"] == 1.6
    assert parsed["software_employment_growth"] == 7.4
    assert parsed["software_employees_wan"] == 809


def test_parse_miit_report_negative_growth():
    html = "<p>1—9月，软件业务收入1000亿元，同比下降2.5%。利润总额100亿元，同比下降3.2%。</p>"
    parsed = miit.parse_report(html)
    assert parsed["software_revenue_growth"] == -2.5
    assert parsed["software_profit_growth"] == -3.2


def test_parse_nbs_wage_prefers_non_private_table():
    html = (FIXTURES / "nbs_wage_2025.html").read_text(encoding="utf-8")
    parsed = nbs_wage.parse_wage_article(html)
    assert parsed["ict"] == 248752
    assert parsed["all"] == 129441


def test_parse_nbs_wage_uses_current_year_column():
    """2016-2018 稿的表头是「上年 | 本年」，不能默认取第一列。"""
    html = (FIXTURES / "nbs_wage_2016.html").read_text(encoding="utf-8")
    parsed = nbs_wage.parse_wage_article(html)
    assert parsed["ict"] == 122478
    assert parsed["all"] == 67569
