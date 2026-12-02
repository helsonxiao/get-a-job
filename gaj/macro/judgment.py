"""当前判读 —— 三条固定规则 + 数据充分性评估。

本模块是**信息技术服务业就业**场景的判读规则（供需看软件业、价格看 IT 工资溢价、
本地看本地岗位量）；三行固定顺序: 供需 → 价格 → 本地。`assess_sufficiency` 与指标无关，
可被其它场景复用。

硬约束:
  - 本地岗位量未接入时, 该行恒为"数据不足", 不得用 31 城或全国失业率代理本地结论。
  - 充分性为"不足"时不输出具体结论词, 只显示"数据不足"。

阈值全部是固定规则, 非官方口径; 看板页脚需声明这一点。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from .derived import DERIVED
from .indicators import age_days, get_indicator, period_label, stale_threshold_days

# 本地岗位量指标 id (本轮不注册; 留好分支骨架)
LOCAL_INDICATOR_ID = "jobs_wuxi_snapshot"

# 供需判读阈值 (收入/利润累计同比, 单位 %)
SUPPLY_EXPAND_REV = 8.0
SUPPLY_EXPAND_PROFIT = 5.0
SUPPLY_CONTRACT_PROFIT = -5.0
SUPPLY_GAP_WARN = 8.0

# 价格判读阈值 (工资溢价倍数变化)
PRICE_DELTA = 0.05
PRICE_MIN_POINTS = 5


@dataclass
class JudgmentRow:
    key: str
    label: str
    verdict: str
    verdict_level: str  # good / flat / warn / none
    evidence: str = ""
    sufficiency: str = "ok"  # ok / weak / insufficient
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "verdict": self.verdict,
            "sufficiency": self.sufficiency,
            "evidence": self.evidence,
            "reasons": list(self.reasons),
        }


def _latest(obs: dict[str, list[dict]], indicator_id: str) -> dict | None:
    rows = obs.get(indicator_id) or []
    return rows[-1] if rows else None


def _num(row: dict) -> float:
    return float(row["value"])


def _signed(value: float) -> str:
    return f"{value:+.1f}"


def assess_sufficiency(
    deps: list[str], obs: dict[str, list[dict]], today: date
) -> tuple[str, list[str]]:
    """评估一行判读依赖序列的时效性, 返回 (level, reasons)。

    复用 age_days / stale_threshold_days, 不另设魔数。
    """
    if not deps:
        return "insufficient", ["无可评估的依赖序列"]

    missing: list[str] = []
    stale: list[tuple[str, str, int]] = []
    for indicator_id in deps:
        indicator = get_indicator(indicator_id)
        name = indicator.name if indicator else indicator_id
        row = _latest(obs, indicator_id)
        if row is None:
            missing.append(name)
            continue
        frequency = indicator.frequency if indicator else "monthly"
        days = age_days(row["period"], today)
        if days > stale_threshold_days(frequency):
            stale.append((name, row["period"], days))

    reasons: list[str] = []
    for name in missing:
        reasons.append(f"{name} 无观测值")
    for name, period, days in stale:
        reasons.append(f"{name} 最新期为 {period_label(period)}，距今 {days // 30} 个月")

    if len(missing) >= 2 or (not missing and stale and len(stale) == len(deps)):
        level = "insufficient"
    elif missing or stale:
        level = "weak"
    else:
        level = "ok"
    return level, reasons


def judge_supply_demand(obs: dict[str, list[dict]], today: date) -> JudgmentRow:
    deps = ["software_revenue_growth", "software_profit_growth"]
    level, reasons = assess_sufficiency(deps, obs, today)

    rev = _latest(obs, "software_revenue_growth")
    profit = _latest(obs, "software_profit_growth")
    if rev is None or profit is None:
        return JudgmentRow(
            key="supply_demand",
            label="供需",
            verdict="数据不足",
            verdict_level="none",
            evidence="",
            sufficiency="insufficient",
            reasons=reasons or ["软件业收入/利润增速缺失"],
        )

    rev_value, profit_value = _num(rev), _num(profit)
    gap = rev_value - profit_value
    if rev["period"] == profit["period"]:
        period_text = f"（{period_label(rev['period'])}）"
    else:
        period_text = (
            f"（收入 {period_label(rev['period'])} / 利润 {period_label(profit['period'])}）"
        )
    evidence = (
        f"收入 {_signed(rev_value)}%、利润 {_signed(profit_value)}%"
        f"{period_text}，剪刀差 {gap:.1f}pp"
    )

    if rev_value >= SUPPLY_EXPAND_REV and profit_value >= SUPPLY_EXPAND_PROFIT:
        verdict, verdict_level = "扩张", "good"
    elif rev_value < 0 or profit_value < SUPPLY_CONTRACT_PROFIT:
        verdict, verdict_level = "收缩", "warn"
    elif (rev_value > 0 and profit_value < 0) or gap >= SUPPLY_GAP_WARN:
        verdict, verdict_level = "增收不增利（扩张转弱）", "warn"
    else:
        verdict, verdict_level = "持平", "flat"

    if level == "insufficient":
        return JudgmentRow(
            key="supply_demand",
            label="供需",
            verdict="数据不足",
            verdict_level="none",
            evidence=evidence,
            sufficiency=level,
            reasons=reasons,
        )
    return JudgmentRow(
        key="supply_demand",
        label="供需",
        verdict=verdict,
        verdict_level=verdict_level,
        evidence=evidence,
        sufficiency=level,
        reasons=reasons,
    )


def judge_price(
    obs: dict[str, list[dict]], derived: dict[str, list[dict]], today: date
) -> JudgmentRow:
    spec = DERIVED["d_wage_premium_ict"]
    level, reasons = assess_sufficiency(list(spec.inputs), obs, today)

    rows = derived.get(spec.id) or []
    if not rows:
        return JudgmentRow(
            key="price",
            label="价格",
            verdict="数据不足",
            verdict_level="none",
            evidence="",
            sufficiency="insufficient",
            reasons=reasons or [f"{spec.name} 无法计算"],
        )

    if len(rows) < PRICE_MIN_POINTS:
        reasons.append(f"年度序列不足 {PRICE_MIN_POINTS} 期，趋势不稳")
        if level == "ok":
            level = "weak"

    latest = rows[-1]
    base = rows[-4] if len(rows) >= 4 else rows[0]
    delta = float(latest["value"]) - float(base["value"])
    if delta >= PRICE_DELTA:
        verdict, verdict_level = "议价力上升", "good"
    elif delta <= -PRICE_DELTA:
        verdict, verdict_level = "议价力下降", "warn"
    else:
        verdict, verdict_level = "持平", "flat"

    evidence = (
        f"{period_label(latest['period'])} 年 IT ÷ 全国非私营 = "
        f"{float(latest['value']):.2f} 倍，较 {period_label(base['period'])} 年 "
        f"变化 {delta:+.2f} 倍"
    )

    if level == "insufficient":
        return JudgmentRow(
            key="price",
            label="价格",
            verdict="数据不足",
            verdict_level="none",
            evidence=evidence,
            sufficiency=level,
            reasons=reasons,
        )
    return JudgmentRow(
        key="price",
        label="价格",
        verdict=verdict,
        verdict_level=verdict_level,
        evidence=evidence,
        sufficiency=level,
        reasons=reasons,
    )


def judge_local(obs: dict[str, list[dict]]) -> JudgmentRow:
    rows = obs.get(LOCAL_INDICATOR_ID) or []

    # 数据不足: 本期恒走此分支。禁止用 31 城/全国数据代理本地结论。
    if len(rows) < 2:
        return JudgmentRow(
            key="local",
            label="本地",
            verdict="数据不足",
            verdict_level="none",
            evidence="",
            sufficiency="insufficient",
            reasons=["本地岗位量尚未接入；无锡失业率官方不单独发布"],
        )

    # 预留分支: 本地序列到位且不少于 2 期后才触发 (本轮不注册该指标)。
    change = float(rows[-1]["value"]) - float(rows[-2]["value"])
    city_rows = obs.get("unemp_31cities") or []
    city_up = bool(
        len(city_rows) >= 2
        and float(city_rows[-1]["value"]) > float(city_rows[-2]["value"])
    )
    if change > 0 and not city_up:
        verdict, verdict_level = "跑赢大盘", "good"
    elif change < 0 and city_up:
        verdict, verdict_level = "跑输大盘", "warn"
    else:
        verdict, verdict_level = "持平", "flat"
    evidence = (
        f"本地岗位量 {period_label(rows[-1]['period'])} 环比 {change:+.0f}，"
        f"同期 31 城失业率{'上升' if city_up else '未上升'}"
    )
    return JudgmentRow(
        key="local",
        label="本地",
        verdict=verdict,
        verdict_level=verdict_level,
        evidence=evidence,
        sufficiency="weak",
        reasons=["本地序列期数较少，趋势判断仅供参考"],
    )


def build_judgment(
    obs: dict[str, list[dict]],
    derived: dict[str, list[dict]],
    today: date | None = None,
) -> list[JudgmentRow]:
    """固定 3 行: 供需 → 价格 → 本地。"""
    today = today or date.today()
    return [
        judge_supply_demand(obs, today),
        judge_price(obs, derived, today),
        judge_local(obs),
    ]
