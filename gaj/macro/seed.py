"""口径变更档案的种子数据 (已确证的三条)。

原则:
  - `official_reason` / `technical_evidence` 只放可回溯的官方原文摘录或可核对事实;
  - 推断一律进 `speculation`, 留空写 "暂无", 不得把同期背景当原因。
"""

from __future__ import annotations

from .store import MacroStore

SEED_REVISIONS: list[dict] = [
    {
        "id": "rev-001",
        "effective_period": "2018-04",
        "indicator_ids": ["unemp_national", "unemp_31cities"],
        "definition_before": "以城镇登记失业率为主，按登记口径、按季/年发布",
        "definition_after": "按月发布全国城镇调查失业率与 31 个大城市城镇调查失业率",
        "official_reason": (
            "4月17日，国家统计局在一季度国民经济运行情况新闻发布会上发布了调查失业率。"
            "这是官方统计首次正式公开发布基于劳动力调查获得的失业率数据。"
        ),
        "technical_evidence": (
            "调查失业率基于劳动力抽样调查，按国际劳工组织标准定义失业人口；"
            "登记失业率依赖劳动者主动到公共就业服务机构登记。"
        ),
        "context_evidence": "2018 年 4 月 17 日一季度发布会首次发布，5 月 15 日随 4 月数据按月发布。",
        "has_bridge_data": True,
        "speculation": "暂无",
    },
    {
        "id": "rev-002",
        "effective_period": "2021",
        "indicator_ids": ["unemp_national", "unemp_jiangsu"],
        "definition_before": "宏观调控预期目标使用城镇登记失业率（2020 年及以前）",
        "definition_after": "宏观调控预期目标改用城镇调查失业率（2021 年起）",
        "official_reason": (
            "今年发展主要预期目标是：……城镇新增就业 1100 万人以上，"
            "城镇调查失业率 5.5% 左右。（2021 年政府工作报告）"
        ),
        "technical_evidence": "调查失业率覆盖城镇常住劳动力、按国际标准判定失业，国际可比性更好。",
        "context_evidence": "2020 年末全国城镇调查失业率 5.2%，城镇登记失业率 4.24%；两套指标并行公布多年。",
        "has_bridge_data": True,
        "speculation": "暂无",
    },
    {
        "id": "rev-003",
        "effective_period": "2024-01",
        "indicator_ids": ["unemp_national_youth"],
        "definition_before": "16—24 岁城镇调查失业率（含在校学生）",
        "definition_after": "发布不含在校学生的 16—24 岁、25—29 岁、30—59 岁劳动力失业率",
        "official_reason": (
            "2023 年各月平均，我国 16—24 岁城镇人口中，在校学生占比 6 成多，近 6200 万人；"
            "非在校学生占比 3 成多，约 3400 万人。"
        ),
        "technical_evidence": (
            "发布不包括在校学生的 16—24 岁劳动力失业率，更精准监测进入社会、"
            "真正需要工作的青年人的就业失业情况；同时增加测算发布 25—29 岁劳动力失业率。"
        ),
        "context_evidence": (
            "2023 年 6 月起分年龄组失业率暂停发布；2024 年 1 月 17 日公布调整方案，"
            "2024 年 1 月起按月在国家统计局数据发布库发布。"
        ),
        "has_bridge_data": False,
        "speculation": "暂无",
    },
]


def ensure_seed_revisions(store: MacroStore) -> int:
    """台账为空时写入三条种子; 返回本次新增条数 (幂等)。"""
    if store.load_revisions():
        return 0
    for rec in SEED_REVISIONS:
        store.append_revision(rec)
    return len(SEED_REVISIONS)
