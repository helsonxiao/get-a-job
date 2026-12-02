from __future__ import annotations

from datetime import date

from gaj.macro.render import render_board
from gaj.macro.seed import ensure_seed_revisions
from gaj.macro.store import MacroStore


def _seed(store: MacroStore) -> None:
    store.upsert_observations(
        [
            {
                "indicator_id": "unemp_jiangsu",
                "period": "2026-09",
                "value": 5.4,
                "source_kind": "manual",
                "tier_used": 2,
            },
            {
                "indicator_id": "unemp_national",
                "period": "2026-10",
                "value": 5.1,
                "source_kind": "http",
                "tier_used": 1,
            },
            {
                "indicator_id": "ict_national",
                "period": "2026-Q3",
                "value": 9.8,
                "source_kind": "http",
                "tier_used": 1,
                "extra": {"absolute": 17187, "absolute_unit": "亿元", "cumulative_yoy": 10.4},
            },
            {
                "indicator_id": "salary_wuxi_self",
                "period": "2026-11",
                "value": 24.0,
                "source_kind": "local",
                "tier_used": 3,
                "extra": {"sample_size": 649},
            },
        ]
    )
    ensure_seed_revisions(store)


def test_render_contains_core_sections_and_no_external_links(tmp_path):
    store = MacroStore(tmp_path / "macro")
    _seed(store)
    html = render_board(store, today=date(2026, 11, 29))
    assert "就业宏观看板" in html
    assert "就业压力" in html and "行业景气" in html and "岗位薪资" in html
    assert "2026-10" in html and "5.1" in html
    assert "绝对额 17187" in html
    assert "推断（非官方）" in html
    assert "数据新鲜度" in html
    assert "http://" not in html and "https://" not in html
    assert "自采薪资" in html and "不可直接比较" in html


def test_tiers_are_not_connected_by_a_line(tmp_path):
    store = MacroStore(tmp_path / "macro")
    store.upsert_observations(
        [
            {
                "indicator_id": "unemp_national",
                "period": "2026-09",
                "value": 5.3,
                "source_kind": "http",
                "tier_used": 2,
            },
            {
                "indicator_id": "unemp_national",
                "period": "2026-10",
                "value": 5.1,
                "source_kind": "http",
                "tier_used": 1,
            },
        ]
    )
    html = render_board(store, today=date(2026, 11, 29))
    assert "<polyline" not in html  # 两个点分属不同层级, 各自成段, 不连线
    assert html.count("<circle") >= 2


def test_empty_data_renders_with_empty_states(tmp_path):
    store = MacroStore(tmp_path / "macro")
    ensure_seed_revisions(store)
    html = render_board(store, today=date(2026, 11, 29))
    assert "暂无数据" in html
    assert "http://" not in html and "https://" not in html


def test_stale_indicator_is_marked(tmp_path):
    store = MacroStore(tmp_path / "macro")
    store.upsert_observations(
        [
            {
                "indicator_id": "unemp_national",
                "period": "2025-01",
                "value": 5.2,
                "source_kind": "http",
            }
        ]
    )
    html = render_board(store, today=date(2026, 11, 29))
    assert "陈旧" in html


def test_long_series_is_not_truncated(tmp_path):
    store = MacroStore(tmp_path / "macro")
    rows = [
        {
            "indicator_id": "unemp_national",
            "period": f"20{18 + i // 12}-{i % 12 + 1:02d}",
            "value": 5.0 + (i % 5) * 0.1,
            "source_kind": "http",
        }
        for i in range(30)
    ]
    store.upsert_observations(rows)
    html = render_board(store, today=date(2026, 11, 29))
    assert html.count("<circle") >= 30
    assert "2018-01" in html and "2020-06" in html


def test_failure_message_with_url_is_sanitized(tmp_path):
    store = MacroStore(tmp_path / "macro")
    store.append_fetch_log(
        "fetch_failed",
        indicator_id="unemp_national_youth",
        error="请打开 https://data.stats.gov.cn/easyquery.htm 处理",
    )
    html = render_board(store, today=date(2026, 11, 29))
    assert "http://" not in html and "https://" not in html
    assert "WebSocketBadStatusException" not in html
    assert "详见 data/macro/fetch_log.jsonl" in html


def test_board_has_judgment_and_derived_sections(tmp_path):
    store = MacroStore(tmp_path / "macro")
    rows = []
    for year in ("2021", "2022", "2023", "2024", "2025"):
        rows.append(
            {"indicator_id": "wage_ict_annual_national", "period": year, "value": 248752.0}
        )
        rows.append(
            {"indicator_id": "wage_all_annual_national", "period": year, "value": 129441.0}
        )
    rows.append({"indicator_id": "software_revenue_growth", "period": "2026-09", "value": 8.4})
    rows.append({"indicator_id": "software_profit_growth", "period": "2026-09", "value": 1.6})
    store.upsert_observations(rows)

    html = render_board(store, today=date(2026, 11, 29))

    assert "当前判读（固定阈值规则，非官方口径）" in html
    assert "派生比率（由已有观测值计算，不入库）" in html
    assert "数据不足" in html  # 本地行
    assert "最新 1.92倍（2025）" in html
    assert "剪刀差 6.8pp" in html
    assert "非官方口径；数据不足时不输出结论" in html
    assert "http://" not in html and "https://" not in html

    order = [
        html.index("当前判读"),
        html.index('<div class="cards">'),
        html.index("趋势（不同层级不连线"),
        html.index("派生比率"),
        html.index("口径变更时间轴"),
        html.index("数据新鲜度"),
    ]
    assert order == sorted(order)


def test_empty_ledger_derived_shows_sample_insufficient(tmp_path):
    store = MacroStore(tmp_path / "macro")
    html = render_board(store, today=date(2026, 11, 29))
    assert "样本不足" in html
    assert "数据不足" in html
    assert "http://" not in html and "https://" not in html
