from __future__ import annotations

from datetime import date

import pytest

from gaj.macro.derived import compute_derived
from gaj.macro.indicators import stale_threshold_days
from gaj.macro.judgment import (
    assess_sufficiency,
    build_judgment,
    judge_price,
    judge_supply_demand,
)

TODAY = date(2026, 12, 1)


def _software(rev: float, profit: float, period: str = "2026-11") -> dict:
    return {
        "software_revenue_growth": [{"period": period, "value": rev}],
        "software_profit_growth": [{"period": period, "value": profit}],
    }


def _wage_obs(years: list[str]) -> dict:
    return {
        "wage_ict_annual_national": [
            {"period": y, "value": 200000.0} for y in years
        ],
        "wage_all_annual_national": [
            {"period": y, "value": 100000.0} for y in years
        ],
    }


@pytest.mark.parametrize(
    "rev, profit, verdict, level",
    [
        (8.4, 5.1, "扩张", "good"),
        (-0.1, 1.0, "收缩", "warn"),
        (3.0, -1.0, "增收不增利（扩张转弱）", "warn"),
        (10.0, 2.0, "增收不增利（扩张转弱）", "warn"),  # 剪刀差 8
        (5.0, 3.0, "持平", "flat"),
        # 多项命中取第一条: 利润 < -5 先于 剪刀差 >= 8
        (8.5, -6.0, "收缩", "warn"),
    ],
)
def test_supply_demand_thresholds(rev, profit, verdict, level):
    row = judge_supply_demand(_software(rev, profit), TODAY)
    assert row.verdict == verdict
    assert row.verdict_level == level


def test_supply_demand_evidence_has_values_and_period():
    row = judge_supply_demand(_software(8.4, 1.6), TODAY)
    assert "收入 +8.4%" in row.evidence
    assert "利润 +1.6%" in row.evidence
    assert "2026-11" in row.evidence
    assert "剪刀差 6.8pp" in row.evidence


def test_supply_demand_missing_input_is_insufficient():
    row = judge_supply_demand(
        {"software_revenue_growth": [{"period": "2026-09", "value": 8.4}]}, TODAY
    )
    assert row.verdict == "数据不足"
    assert row.verdict_level == "none"
    assert row.sufficiency == "insufficient"


def test_stale_threshold_allows_official_publication_lag():
    assert stale_threshold_days("monthly") == 75  # 1.5×30 + 30
    assert stale_threshold_days("quarterly") == 181  # 1.5×91 + 45
    assert stale_threshold_days("yearly") == 547


def test_monthly_data_within_publication_lag_stays_fresh():
    # 2026-09 月末距 2026-12-01 约 62 天, 属官方正常发布滞后, 不应判为数据不足
    row = judge_supply_demand(_software(8.4, 1.6, period="2026-09"), TODAY)
    assert row.sufficiency == "ok"
    assert row.verdict != "数据不足"


def _derived_price(values: list[float], years: list[str]) -> dict:
    return {
        "d_wage_premium_ict": [
            {"period": y, "value": v} for y, v in zip(years, values)
        ]
    }


@pytest.mark.parametrize(
    "values, verdict",
    [
        ([1.0, 1.0, 1.0, 1.0, 1.05], "议价力上升"),
        ([1.0, 1.0, 1.0, 1.0, 0.95], "议价力下降"),
        ([1.0, 1.0, 1.0, 1.0, 1.04], "持平"),
    ],
)
def test_price_threshold_boundaries(values, verdict):
    years = ["2021", "2022", "2023", "2024", "2025"]
    obs = _wage_obs(years)
    derived = _derived_price(values, years)
    row = judge_price(obs, derived, TODAY)
    assert row.verdict == verdict
    assert row.sufficiency == "ok"


def test_price_short_series_downgrades_to_weak():
    years = ["2022", "2023", "2024", "2025"]
    obs = _wage_obs(years)
    derived = _derived_price([1.0, 1.0, 1.0, 1.1], years)
    row = judge_price(obs, derived, TODAY)
    assert row.sufficiency == "weak"
    assert any("不足 5 期" in reason for reason in row.reasons)


def test_price_missing_derived_is_insufficient():
    row = judge_price({}, {}, TODAY)
    assert row.verdict == "数据不足"
    assert row.sufficiency == "insufficient"


def test_local_row_always_insufficient_without_proxy():
    obs = {
        "unemp_31cities": [{"period": "2026-09", "value": 5.2}, {"period": "2026-10", "value": 5.1}],
        "unemp_national": [{"period": "2026-10", "value": 5.1}],
    }
    rows = build_judgment(obs, {}, TODAY)
    local = rows[2]
    assert [r.key for r in rows] == ["supply_demand", "price", "local"]
    assert local.verdict == "数据不足"
    assert local.verdict_level == "none"
    assert local.sufficiency == "insufficient"
    assert "本地岗位量尚未接入" in " ".join(local.reasons)
    # 硬约束: 不得拿 31 城/全国数字代理本地结论
    assert "5.1" not in local.evidence and "5.2" not in local.evidence
    assert "31" not in local.evidence


def test_sufficiency_ok_weak_insufficient():
    fresh = _software(8.4, 1.6)
    level, reasons = assess_sufficiency(
        ["software_revenue_growth", "software_profit_growth"], fresh, TODAY
    )
    assert level == "ok" and reasons == []

    level, reasons = assess_sufficiency(
        ["software_revenue_growth", "software_profit_growth"],
        {"software_revenue_growth": fresh["software_revenue_growth"]},
        TODAY,
    )
    assert level == "weak"
    assert any("无观测值" in r for r in reasons)

    level, _ = assess_sufficiency(
        ["software_revenue_growth", "software_profit_growth"], {}, TODAY
    )
    assert level == "insufficient"


def test_sufficiency_all_stale_is_insufficient():
    stale = {
        "software_revenue_growth": [{"period": "2010-01", "value": 8.4}],
        "software_profit_growth": [{"period": "2010-01", "value": 1.6}],
    }
    level, reasons = assess_sufficiency(
        ["software_revenue_growth", "software_profit_growth"], stale, TODAY
    )
    assert level == "insufficient"
    assert any("距今" in r for r in reasons)


def test_build_judgment_uses_derived_for_price_row():
    obs = _wage_obs(["2021", "2022", "2023", "2024", "2025"])
    derived = compute_derived(obs)
    rows = build_judgment(obs, derived, TODAY)
    assert len(rows) == 3
    assert rows[1].key == "price"
    assert "2.00 倍" in rows[1].evidence
