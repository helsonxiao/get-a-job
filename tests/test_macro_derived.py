from __future__ import annotations

from datetime import date

from gaj.macro.derived import DERIVED, DERIVED_FAMILIES, compute_derived
from gaj.macro.render import _derived_charts, _line_chart, render_board
from gaj.macro.store import MacroStore


def _series(indicator_id: str, pairs: list[tuple[str, float]]) -> dict:
    return {indicator_id: [{"period": p, "value": v} for p, v in pairs]}


def test_six_derived_indicators_four_families_and_units():
    assert len(DERIVED) == 6
    assert len(DERIVED_FAMILIES) == 4
    units = [spec.unit for spec in DERIVED.values()]
    assert units.count("倍") == 3
    assert units.count("百分点") == 3


def test_period_alignment_only_intersection():
    obs = {}
    obs.update(_series("wage_ict_annual_national", [("2016", 12.0), ("2017", 13.0), ("2018", 14.0)]))
    obs.update(_series("wage_all_annual_national", [("2016", 6.0), ("2018", 7.0)]))
    rows = compute_derived(obs)["d_wage_premium_ict"]
    assert [r["period"] for r in rows] == ["2016", "2018"]
    assert rows[0]["value"] == 12.0 / 6.0
    assert rows[1]["value"] == 14.0 / 7.0


def test_single_missing_period_only_drops_that_period():
    obs = {}
    obs.update(_series("wage_ict_annual_national", [("2021", 10.0), ("2022", 11.0), ("2023", 12.0)]))
    obs.update(_series("wage_all_annual_national", [("2021", 5.0), ("2022", 5.5)]))  # 缺 2023
    rows = compute_derived(obs)["d_wage_premium_ict"]
    assert [r["period"] for r in rows] == ["2021", "2022"]


def test_one_side_entirely_empty_returns_empty_list():
    obs = _series("wage_ict_annual_national", [("2025", 248752.0)])
    assert compute_derived(obs)["d_wage_premium_ict"] == []
    assert compute_derived({})["d_wage_premium_ict"] == []


def test_ratio_value_matches_real_scale():
    obs = {}
    obs.update(_series("wage_ict_annual_national", [("2025", 248752.0)]))
    obs.update(_series("wage_all_annual_national", [("2025", 129441.0)]))
    rows = compute_derived(obs)["d_wage_premium_ict"]
    assert round(rows[0]["value"], 2) == 1.92


def test_diff_value_matches_real_scale():
    obs = {}
    obs.update(_series("software_revenue_growth", [("2026-09", 8.4)]))
    obs.update(_series("software_profit_growth", [("2026-09", 1.6)]))
    rows = compute_derived(obs)["d_software_rev_profit_gap"]
    assert abs(rows[0]["value"] - 6.8) < 1e-9
    assert rows[0]["extra"]["left"] == 8.4 and rows[0]["extra"]["right"] == 1.6


def test_derived_values_are_not_persisted(tmp_path):
    store = MacroStore(tmp_path / "macro")
    store.upsert_observations(
        [
            {"indicator_id": "wage_ict_annual_national", "period": "2025", "value": 248752.0},
            {"indicator_id": "wage_all_annual_national", "period": "2025", "value": 129441.0},
            {"indicator_id": "software_revenue_growth", "period": "2026-09", "value": 8.4},
            {"indicator_id": "software_profit_growth", "period": "2026-09", "value": 1.6},
        ]
    )
    before = store.observations_path.read_bytes()
    render_board(store, today=date(2026, 11, 29))
    after = store.observations_path.read_bytes()
    assert before == after
    # 派生指标没有写进台账
    assert b"d_wage_premium_ict" not in after


def test_line_chart_two_tuple_and_meta_none_render_identically():
    rows = [
        {"period": "2024", "value": 10.0, "unit": "%", "tier_used": 1},
        {"period": "2025", "value": 11.0, "unit": "%", "tier_used": 1},
    ]
    two = _line_chart("wage_trend", [("wage_ict_annual_national", rows)], [])
    three = _line_chart("wage_trend", [("wage_ict_annual_national", rows, None)], [])
    assert two == three


def test_derived_charts_have_no_revision_lines_and_sample_insufficient():
    html = _derived_charts({})
    assert html.count("样本不足") >= 4  # 4 个图分组各有空状态
    assert "口径变更" not in html
    assert "止于 2021-12" in html


def test_derived_charts_legend_shows_latest_value():
    derived = {
        "d_wage_premium_ict": [
            {"period": "2024", "value": 1.90},
            {"period": "2025", "value": 1.92},
        ]
    }
    html = _derived_charts(derived)
    assert "最新 1.92倍（2025）" in html
