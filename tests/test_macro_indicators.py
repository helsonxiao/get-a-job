from __future__ import annotations

from datetime import date

import pytest

from gaj.macro import indicators as I
from gaj.macro.sources import fetch_indicator
from gaj.macro.store import MacroStore


def test_indicator_count_and_groups():
    assert len(I.INDICATORS) == 19
    assert set(I.GROUPS) == {
        "unemployment",
        "industry",
        "industry_jobs",
        "software",
        "wage_trend",
        "salary",
    }
    assert I.INDICATORS["unemp_wuxi"].status == "unavailable"
    assert I.INDICATORS["ict_wuxi"].status == "unavailable"
    assert "各设区市" in I.INDICATORS["unemp_wuxi"].note


def test_chains_sorted_by_tier_desc():
    for group, chain in I.GROUP_CHAINS.items():
        tiers = [I.INDICATORS[i].tier for i in chain]
        assert tiers == sorted(tiers, reverse=True), group
        assert set(chain) == {i.id for i in I.INDICATORS.values() if i.group == group}
    assert I.PRIMARY_LADDERS["unemployment"] == [
        "unemp_wuxi",
        "unemp_jiangsu",
        "unemp_national",
    ]


def test_unavailable_indicator_does_not_fetch(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("unavailable 指标不应发请求")

    monkeypatch.setattr("gaj.macro.sources.http_fetch.http_get", boom)
    store = MacroStore(tmp_path / "macro")
    result = fetch_indicator(store, I.INDICATORS["unemp_wuxi"], "2026-10")
    assert result.ok is False
    assert result.code == "unavailable"


def test_manual_indicator_is_skipped(tmp_path):
    store = MacroStore(tmp_path / "macro")
    result = fetch_indicator(store, I.INDICATORS["unemp_jiangsu"], "2026-10")
    assert result.ok is False
    assert result.code == "manual_only"


def test_period_before_available_since_is_skipped(tmp_path):
    store = MacroStore(tmp_path / "macro")
    result = fetch_indicator(store, I.INDICATORS["unemp_national"], "2017-12")
    assert result.ok is False
    assert result.code == "not_published"


def test_period_normalization():
    assert I.normalize_period("2026-10") == "2026-10"
    assert I.normalize_period("2026-1") == "2026-01"
    assert I.normalize_period("2026Q3") == "2026-Q3"
    assert I.normalize_period("2026年三季度") == "2026-Q3"
    assert I.normalize_period("2026年10月") == "2026-10"
    assert I.normalize_period("2026") == "2026"
    with pytest.raises(ValueError):
        I.normalize_period("2026-13")
    with pytest.raises(ValueError):
        I.normalize_period("今年")


def test_period_sorting_and_recent():
    periods = ["2026-Q1", "2025-12", "2026-01", "2025-Q4"]
    ordered = sorted(periods, key=I.period_sort_key)
    assert ordered == ["2025-12", "2025-Q4", "2026-01", "2026-Q1"]
    assert I.recent_periods("monthly", 3, "2026-02") == ["2025-12", "2026-01", "2026-02"]
    assert I.recent_periods("quarterly", 4, "2026-Q1") == [
        "2025-Q2",
        "2025-Q3",
        "2025-Q4",
        "2026-Q1",
    ]


def test_latest_period_follows_frequency():
    today = date(2026, 11, 29)
    assert I.latest_period("monthly", today) == "2026-10"
    assert I.latest_period("quarterly", today) == "2026-Q3"
    assert I.latest_period("yearly", today) == "2025"


def test_expected_periods_excludes_january():
    periods = I.expected_periods("monthly", 12, "2026-10")
    assert len(periods) == 12
    assert not any(p.endswith("-01") for p in periods)
    assert "2026-02" in periods and "2025-12" in periods
