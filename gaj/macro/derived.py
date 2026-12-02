"""派生比率层 —— 由已有观测值在渲染期计算, 绝不写入台账。

本模块是**信息技术服务业就业**场景的派生定义与通用计算函数;
`compute_derived` 本身与指标无关, 场景内容集中在 `DERIVED` / `DERIVED_FAMILIES`。

设计约束 (见 .trae/specs/macro-derived-and-judgment):

  - 派生不是采到的数, 只是对既有观测值的重新表达, 因此**只存在于内存**;
    写进 observations.jsonl 会污染口径档案与新鲜度判断。
  - 同期对齐: 只有两侧在同一 period 都有观测值时才出点; 单期缺失只丢该期,
    不插值、不带前值。
  - 任一侧整体无数据时返回空列表, 由渲染层显示"样本不足"。
  - 本模块不 import MacroStore、不读盘、不写盘, 便于单测。

比值类保留原始精度参与计算, 只在展示层格式化; 差值类的 extra 保留两侧原始值。
"""

from __future__ import annotations

from dataclasses import dataclass

from .indicators import period_sort_key

KIND_RATIO = "ratio"
KIND_DIFF = "diff"


@dataclass(frozen=True)
class DerivedIndicator:
    id: str
    name: str
    unit: str  # 倍 / 百分点
    family: str  # 图分组
    formula: str  # 人类可读公式
    inputs: tuple[str, str]  # 两个源指标 id: (左, 右)
    note: str  # 图注口径说明
    kind: str = KIND_RATIO
    decimals: int = 2  # 展示小数位
    suffix: str = ""  # 展示单位后缀 (倍 / pp)
    short: str = ""  # 图例短名
    solo: bool = False  # True = 单独成图, 不与同组其它序列同图


DERIVED: dict[str, DerivedIndicator] = {
    "d_wage_premium_ict": DerivedIndicator(
        id="d_wage_premium_ict",
        name="IT 行业工资溢价（非私营）",
        unit="倍",
        family="derived_wage_premium",
        formula="wage_ict_annual_national ÷ wage_all_annual_national",
        inputs=("wage_ict_annual_national", "wage_all_annual_national"),
        note="比值 >1 表示 IT 行业工资高于非私营全行业平均；两侧同为城镇非私营单位口径，可直接相除。",
        kind=KIND_RATIO,
        decimals=2,
        suffix="倍",
        short="IT ÷ 全国非私营",
    ),
    "d_wage_premium_ict_private": DerivedIndicator(
        id="d_wage_premium_ict_private",
        name="IT 行业工资溢价（私营）",
        unit="倍",
        family="derived_wage_premium",
        formula="wage_ict_private_annual_national ÷ wage_all_private_annual_national",
        inputs=("wage_ict_private_annual_national", "wage_all_private_annual_national"),
        note="比值 >1 表示 IT 私营工资高于全国私营平均；两侧同为城镇私营单位口径，不可与非私营线混算。",
        kind=KIND_RATIO,
        decimals=2,
        suffix="倍",
        short="IT 私营 ÷ 全国私营",
    ),
    "d_wage_private_vs_state_ict": DerivedIndicator(
        id="d_wage_private_vs_state_ict",
        name="IT 私营 ÷ IT 非私营",
        unit="倍",
        family="derived_wage_structure",
        formula="wage_ict_private_annual_national ÷ wage_ict_annual_national",
        inputs=("wage_ict_private_annual_national", "wage_ict_annual_national"),
        note="比值 >1 表示私营口径高于非私营口径；长期 <1 说明私营 IT 工资低于非私营，二者口径不同、不可混算。",
        kind=KIND_RATIO,
        decimals=2,
        suffix="倍",
        short="IT 私营 ÷ IT 非私营",
    ),
    "d_software_rev_profit_gap": DerivedIndicator(
        id="d_software_rev_profit_gap",
        name="软件业：收入增速 − 利润增速",
        unit="百分点",
        family="derived_gap",
        formula="software_revenue_growth − software_profit_growth",
        inputs=("software_revenue_growth", "software_profit_growth"),
        note="正值 = 收入增速快于利润增速（增收不增利），扩大通常先于招聘收缩。两个累计同比之差，单位：百分点。",
        kind=KIND_DIFF,
        decimals=1,
        suffix="pp",
        short="收入 − 利润",
    ),
    "d_software_profit_employment_gap": DerivedIndicator(
        id="d_software_profit_employment_gap",
        name="软件业：利润增速 − 从业增速",
        unit="百分点",
        family="derived_gap",
        formula="software_profit_growth − software_employment_growth",
        inputs=("software_profit_growth", "software_employment_growth"),
        note="止于 2021-12：工信部月报 2022 年起不再披露从业人数，无法延展。正值 = 利润增速快于从业增速。",
        kind=KIND_DIFF,
        decimals=1,
        suffix="pp",
        short="利润 − 从业",
        solo=True,  # 断头序列, 不与仍更新的收入−利润差同图
    ),
    "d_unemp_bigcity_spread": DerivedIndicator(
        id="d_unemp_bigcity_spread",
        name="31 城 − 全国失业率差",
        unit="百分点",
        family="derived_city_spread",
        formula="unemp_31cities − unemp_national",
        inputs=("unemp_31cities", "unemp_national"),
        note="正值 = 大城市就业压力高于全国；两个调查失业率之差，单位：百分点。",
        kind=KIND_DIFF,
        decimals=1,
        suffix="pp",
        short="31 城 − 全国",
    ),
}

# 图分组 (顺序即渲染顺序)
DERIVED_FAMILIES: dict[str, str] = {
    "derived_wage_premium": "行业工资溢价（倍数）",
    "derived_wage_structure": "私营 ÷ 非私营（工资结构）",
    "derived_gap": "软件业剪刀差（百分点）",
    "derived_city_spread": "大城市 − 全国失业率差（百分点）",
}


def compute_derived(obs: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """按同期交集计算全部派生序列。

    obs: {indicator_id: [观测值行, ...]} (行需含 period / value)

    返回: {derived_id: [{"period", "value", "extra": {left, right, left_period, right_period}}]}
    按 period_sort_key 升序; 任一侧整体无数据时返回 []。
    """
    result: dict[str, list[dict]] = {}
    for derived_id, spec in DERIVED.items():
        left_id, right_id = spec.inputs
        left_rows = {str(r["period"]): r for r in (obs.get(left_id) or [])}
        right_rows = {str(r["period"]): r for r in (obs.get(right_id) or [])}
        if not left_rows or not right_rows:
            result[derived_id] = []
            continue

        rows: list[dict] = []
        for period in sorted(set(left_rows) & set(right_rows), key=period_sort_key):
            try:
                left = float(left_rows[period]["value"])
                right = float(right_rows[period]["value"])
            except (KeyError, TypeError, ValueError):
                continue
            if spec.kind == KIND_RATIO:
                if abs(right) < 1e-12:
                    continue
                value = left / right
            else:
                value = left - right
            rows.append(
                {
                    "period": period,
                    "value": value,
                    "extra": {
                        "left": left,
                        "right": right,
                        "left_period": period,
                        "right_period": period,
                    },
                }
            )
        result[derived_id] = rows
    return result
