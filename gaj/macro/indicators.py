"""指标字典 + 降级链 + 期次工具 (纯数据, 不联网)。

降级链语义:
  同一主题下, 指标按 tier 从细到粗排列 (3=市 / 2=省 / 1=全国)。
  `fetch` 逐级尝试, 取第一个有有效值的层级; 观测值上记 tier_used,
  看板必须显示"这期用的是哪一层"。

  个别主题在全国层有多个并列指标 (如失业率还有 31 大城市 / 分年龄组),
  它们不是降级候选, 而是独立序列。PRIMARY_LADDERS 只列真正同口径的
  市→省→全国链; GROUP_CHAINS 则包含该主题全部指标, 供批量采集遍历。
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass, field
from datetime import date

TIER_LABELS = {3: "市", 2: "省", 1: "全国"}

GROUPS = {
    "unemployment": "就业压力",
    "industry": "行业景气",
    "industry_jobs": "行业用工",
    "software": "软件业运行",
    "wage_trend": "行业工资",
    "salary": "岗位薪资",
}

FREQ_LABELS = {
    "monthly": "月",
    "quarterly": "季",
    "yearly": "年",
    "irregular": "不定期",
}

# 频率对应的"一个正常周期"天数, 用于新鲜度告警 (1.5 倍阈值)
FREQ_DAYS = {"monthly": 30, "quarterly": 91, "yearly": 365, "irregular": 90}

# 官方统计的发布滞后期: 月度数据通常在次月中下旬发布, 季度在季后 1—1.5 个月。
# 只按 1.5 倍周期判定会把"正常发布滞后"误判为陈旧/数据不足, 因此再放宽一个滞后期。
PUBLICATION_LAG_DAYS = {"monthly": 30, "quarterly": 45}


@dataclass(frozen=True)
class Indicator:
    id: str
    name: str
    group: str
    tier: int
    frequency: str
    unit: str
    source: dict = field(default_factory=dict)
    status: str = "active"  # active / unavailable
    note: str = ""
    short: str = ""  # 图表图例用的短名
    available_since: str = ""  # 该源可回溯的最早期次 (用于缺口/回填边界)
    available_until: str = ""  # 该源停止披露的最后一期 (用于缺口/回填边界)

    @property
    def tier_label(self) -> str:
        return TIER_LABELS.get(self.tier, "?")

    @property
    def frequency_label(self) -> str:
        return FREQ_LABELS.get(self.frequency, self.frequency)


INDICATORS: dict[str, Indicator] = {
    # ---------------- 就业压力 ----------------
    "unemp_wuxi": Indicator(
        id="unemp_wuxi",
        name="无锡城镇调查失业率",
        group="unemployment",
        tier=3,
        frequency="monthly",
        unit="%",
        source={"kind": "unavailable"},
        status="unavailable",
        note="江苏省调查总队以省为单位发布，各设区市尚未单独发布",
        short="无锡",
    ),
    "unemp_jiangsu": Indicator(
        id="unemp_jiangsu",
        name="江苏城镇调查失业率",
        group="unemployment",
        tier=2,
        frequency="monthly",
        unit="%",
        source={
            "kind": "manual",
            "note": "江苏统计局月度数据为 JS 查询平台（datajs.tj.jiangsu.gov.cn:30443），无稳定静态页，需手工补录",
        },
        note="数据平台为动态查询页，未提供稳定静态源",
        short="江苏",
    ),
    "unemp_national": Indicator(
        id="unemp_national",
        name="全国城镇调查失业率",
        group="unemployment",
        tier=1,
        frequency="monthly",
        unit="%",
        source={
            "kind": "http",
            "url": "https://www.stats.gov.cn/english/Statisticaldata/nsdp/201508/t20150831_1238096.html",
            "parser": "sdds_unemployment",
            "note": "NBS SDDS 月度时间序列（英文页），一页覆盖 2018-01 起全部月份",
        },
        note="2018-01 起为城镇调查失业率；2018 年以前仅有登记失业率，口径不同，未纳入",
        short="全国",
        available_since="2018-01",
    ),
    "unemp_31cities": Indicator(
        id="unemp_31cities",
        name="31 个大城市城镇调查失业率",
        group="unemployment",
        tier=1,
        frequency="monthly",
        unit="%",
        source={
            "kind": "http",
            "url": "https://www.stats.gov.cn/sj/zxfb/",
            "parser": "stats_unemployment",
            "note": "中文月度综合稿；静态列表可回溯到 2022-01",
        },
        short="31城",
        available_since="2022-01",
    ),
    "unemp_national_youth": Indicator(
        id="unemp_national_youth",
        name="16—24 岁劳动力失业率（不含在校生）",
        group="unemployment",
        tier=1,
        frequency="monthly",
        unit="%",
        source={
            "kind": "cdp",
            "url": "https://data.stats.gov.cn/easyquery.htm?cn=A01",
            "parser": "youth_unemployment",
            "note": "数据发布库有 WAF，需在已开的 Chrome 里手动通过验证后重跑",
        },
        note="数据发布库为 WAF 源，页面结构未冻结；取不到时用 python3 -m gaj.macro import 手工补录",
        short="16-24岁",
    ),
    # ---------------- 行业景气 ----------------
    "ict_wuxi": Indicator(
        id="ict_wuxi",
        name="无锡信息传输、软件和信息技术服务业增加值",
        group="industry",
        tier=3,
        frequency="quarterly",
        unit="%",
        source={"kind": "unavailable"},
        status="unavailable",
        note="市级不单独发布分行业季度增加值",
        short="无锡",
    ),
    "ict_jiangsu": Indicator(
        id="ict_jiangsu",
        name="江苏信息传输、软件和信息技术服务业增加值增速",
        group="industry",
        tier=2,
        frequency="quarterly",
        unit="%",
        source={
            "kind": "manual",
            "note": "江苏统计局季度分行业核算未提供稳定静态页，需手工补录",
        },
        note="需手工补录",
        short="江苏",
    ),
    "ict_national": Indicator(
        id="ict_national",
        name="全国信息传输、软件和信息技术服务业增加值增速",
        group="industry",
        tier=1,
        frequency="quarterly",
        unit="%",
        source={
            "kind": "http",
            "url": "https://www.stats.gov.cn/sj/zxfb/",
            "parser": "stats_gdp_ict",
            "note": "中文季度 GDP 核算稿；静态列表可回溯到 2022-01",
        },
        note="value 为当季同比增速；绝对额与累计同比见 extra；2021-Q4 为可回溯上限",
        short="全国",
        available_since="2021-Q4",
    ),
    # ---------------- 行业用工（统计局年鉴） ----------------
    "ict_employees_annual_national": Indicator(
        id="ict_employees_annual_national",
        name="信息传输、软件和信息技术服务业就业人员数（城镇非私营，年底）",
        group="industry_jobs",
        tier=1,
        frequency="yearly",
        unit="万人",
        source={
            "kind": "manual",
            "url": "https://www.stats.gov.cn/sj/ndsj/2025/html/C04-06.jpg",
            "note": "中国统计年鉴表 4-6（图片表格），已人工录入 2016-2024；每年随新年鉴补录",
        },
        note="城镇非私营单位年底数，不含私营/个体；与工信部软件业从业平均人数口径不同，不可直接比大小；年鉴表格为图片，需手工补录",
        short="IT 就业人数",
        available_since="2016",
    ),
    # ---------------- 软件业运行（工信部月报） ----------------
    "software_revenue_growth": Indicator(
        id="software_revenue_growth",
        name="软件业务收入累计同比增速",
        group="software",
        tier=1,
        frequency="monthly",
        unit="%",
        source={
            "kind": "http",
            "url": "https://www.miit.gov.cn/jgsj/yxj/xxfb/index.html",
            "parser": "miit_software",
            "bulk": True,
            "note": "工信部运行监测协调局软件业月报；年初至该月累计同比",
        },
        note="累计同比；1—2 月合并发布；2023 年起月报不再披露从业人数与工资",
        short="收入增速",
        available_since="2016-07",
    ),
    "software_profit_growth": Indicator(
        id="software_profit_growth",
        name="软件业利润总额累计同比增速",
        group="software",
        tier=1,
        frequency="monthly",
        unit="%",
        source={
            "kind": "http",
            "url": "https://www.miit.gov.cn/jgsj/yxj/xxfb/index.html",
            "parser": "miit_software",
            "bulk": True,
            "note": "工信部运行监测协调局软件业月报；利润总额累计同比",
        },
        note="累计同比；利润口径为全行业利润总额，含负增长",
        short="利润增速",
        available_since="2016-07",
    ),
    "software_employment_growth": Indicator(
        id="software_employment_growth",
        name="软件业从业平均人数累计同比增速",
        group="software",
        tier=1,
        frequency="monthly",
        unit="%",
        source={
            "kind": "http",
            "url": "https://www.miit.gov.cn/jgsj/yxj/xxfb/index.html",
            "parser": "miit_software",
            "bulk": True,
            "note": "工信部软件业月报；从业平均人数年初至该期累计同比",
        },
        note="软件业统计调查口径（含私营等各类软件企业），从业平均人数；2016-07 至 2021-12 月报披露，2022 年起停止",
        short="从业增速",
        available_since="2016-07",
        available_until="2021-12",
    ),
    # ---------------- 行业工资（统计局年度） ----------------
    "wage_ict_annual_national": Indicator(
        id="wage_ict_annual_national",
        name="信息传输、软件和信息技术服务业年平均工资",
        group="wage_trend",
        tier=1,
        frequency="yearly",
        unit="元/年",
        source={
            "kind": "http",
            "url": "https://www.stats.gov.cn/sj/zxfb/",
            "parser": "nbs_wage_annual",
            "bulk": True,
            "note": "统计局城镇非私营单位分行业门类年平均工资；逐年文章，可回溯 2016",
        },
        note="城镇非私营单位口径；2023 年起文章改为合并发布，仍同口径",
        short="IT 年平均工资",
        available_since="2016",
    ),
    "wage_all_annual_national": Indicator(
        id="wage_all_annual_national",
        name="全国城镇非私营单位年平均工资",
        group="wage_trend",
        tier=1,
        frequency="yearly",
        unit="元/年",
        source={
            "kind": "http",
            "url": "https://www.stats.gov.cn/sj/zxfb/",
            "parser": "nbs_wage_annual",
            "bulk": True,
            "note": "统计局城镇非私营单位年平均工资合计；用作 IT 工资的对照基线",
        },
        note="城镇非私营单位口径，与 IT 行业行同一张表，可直接比较",
        short="全国非私营",
        available_since="2016",
    ),
    "wage_ict_private_annual_national": Indicator(
        id="wage_ict_private_annual_national",
        name="信息传输、软件和信息技术服务业年平均工资（私营）",
        group="wage_trend",
        tier=1,
        frequency="yearly",
        unit="元/年",
        source={
            "kind": "manual",
            "url": "https://www.stats.gov.cn/sj/ndsj/2025/html/C04-13.jpg",
            "note": "年鉴表 4-13（图片）2016-2024 + 2025 年工资稿表 3；人工录入",
        },
        note="城镇私营单位口径，与左侧非私营线不可混算；互联网岗位更多落在这一口径",
        short="IT 私营",
        available_since="2016",
    ),
    "wage_all_private_annual_national": Indicator(
        id="wage_all_private_annual_national",
        name="全国城镇私营单位年平均工资",
        group="wage_trend",
        tier=1,
        frequency="yearly",
        unit="元/年",
        source={
            "kind": "manual",
            "url": "https://www.stats.gov.cn/sj/ndsj/2025/html/C04-13.jpg",
            "note": "年鉴表 4-13（图片）2016-2024 + 2025 年工资稿；人工录入",
        },
        note="城镇私营单位口径，用作私营 IT 工资的对照基线",
        short="全国私营",
        available_since="2016",
    ),
    # ---------------- 岗位薪资 ----------------
    "salary_wuxi_self": Indicator(
        id="salary_wuxi_self",
        name="无锡岗位薪资中位数（自采）",
        group="salary",
        tier=3,
        frequency="irregular",
        unit="K/月",
        source={"kind": "local", "note": "BOSS 直聘样本中位数，近 180 天，样本量见 extra"},
        note="自采中位数，与平台/官方平均数不可直接比较",
        short="自采中位数",
    ),
    "salary_wuxi_platform": Indicator(
        id="salary_wuxi_platform",
        name="无锡招聘薪酬（平台报告）",
        group="salary",
        tier=3,
        frequency="quarterly",
        unit="K/月",
        source={"kind": "manual", "note": "平台薪酬报告无稳定公开接口，需手工补录"},
        note="平均薪酬，口径与自采中位数不同，看板分色且不合并",
        short="平台均值",
    ),
    "salary_national_platform": Indicator(
        id="salary_national_platform",
        name="全国招聘薪酬（平台报告）",
        group="salary",
        tier=1,
        frequency="quarterly",
        unit="K/月",
        source={"kind": "manual", "note": "平台薪酬报告无稳定公开接口，需手工补录"},
        note="平均薪酬，口径与自采中位数不同，看板分色且不合并",
        short="全国均值",
    ),
}

# 同口径的细→粗链 (用于卡片与 tier_used 判定)
PRIMARY_LADDERS: dict[str, list[str]] = {
    "unemployment": ["unemp_wuxi", "unemp_jiangsu", "unemp_national"],
    "industry": ["ict_wuxi", "ict_jiangsu", "ict_national"],
    "industry_jobs": ["ict_employees_annual_national"],
    "software": [
        "software_revenue_growth",
        "software_profit_growth",
        "software_employment_growth",
    ],
    "wage_trend": [
        "wage_ict_annual_national",
        "wage_all_annual_national",
        "wage_ict_private_annual_national",
        "wage_all_private_annual_national",
    ],
    "salary": ["salary_wuxi_self", "salary_wuxi_platform", "salary_national_platform"],
}

# 主题全部指标, 按 tier 降序 (同 tier 内保持声明顺序)
GROUP_CHAINS: dict[str, list[str]] = {
    group: sorted(
        [ind.id for ind in INDICATORS.values() if ind.group == group],
        key=lambda i: -INDICATORS[i].tier,
    )
    for group in GROUPS
}


def get_indicator(indicator_id: str) -> Indicator | None:
    return INDICATORS.get(indicator_id)


def pick_primary(group: str, obs: dict[str, list[dict]]) -> tuple[str | None, dict | None]:
    """组内代表序列: 降级链上最新优先、同期取更细层级; 链上全无时退回组内最新。

    `obs` 为 {indicator_id: 观测值行(按期升序)}。卡片与 `status` 共用这一处逻辑,
    避免两套"最新值"判定各写一遍后漂移。
    """
    best_key = None
    best: tuple[str, dict] | None = None
    for indicator_id in PRIMARY_LADDERS.get(group, []):
        rows = obs.get(indicator_id) or []
        if not rows:
            continue
        indicator = INDICATORS.get(indicator_id)
        key = (period_sort_key(rows[-1]["period"]), indicator.tier if indicator else 0)
        if best_key is None or key > best_key:
            best_key, best = key, (indicator_id, rows[-1])
    if best:
        return best
    for indicator_id in GROUP_CHAINS.get(group, []):
        rows = obs.get(indicator_id) or []
        if rows:
            return indicator_id, rows[-1]
    return None, None


# ---------------------------------------------------------------- 期次

_PERIOD_MONTH = re.compile(r"^(\d{4})-(\d{1,2})$")
_PERIOD_QUARTER = re.compile(r"^(\d{4})-?Q([1-4])$", re.I)
_PERIOD_YEAR = re.compile(r"^(\d{4})$")
_PERIOD_CN_MONTH = re.compile(r"^(\d{4})年(\d{1,2})月$")
_PERIOD_CN_QUARTER = re.compile(r"^(\d{4})年([一二三四])季度$")
_CN_Q = {"一": 1, "二": 2, "三": 3, "四": 4}


def normalize_period(raw: str) -> str:
    """把常见写法归一成 YYYY-MM / YYYY-Qn / YYYY。

    存储层只接受规范格式; 这里额外容忍导入时手写的 "2026年10月"。
    无法识别时抛 ValueError (调用方逐行报错, 不整批失败)。
    """
    text = str(raw or "").strip()
    m = _PERIOD_MONTH.match(text)
    if m:
        month = int(m.group(2))
        if not 1 <= month <= 12:
            raise ValueError(f"月份越界: {raw}")
        return f"{m.group(1)}-{month:02d}"
    m = _PERIOD_QUARTER.match(text)
    if m:
        return f"{m.group(1)}-Q{m.group(2)}"
    m = _PERIOD_YEAR.match(text)
    if m:
        return m.group(1)
    m = _PERIOD_CN_MONTH.match(text)
    if m:
        month = int(m.group(2))
        if not 1 <= month <= 12:
            raise ValueError(f"月份越界: {raw}")
        return f"{m.group(1)}-{month:02d}"
    m = _PERIOD_CN_QUARTER.match(text)
    if m:
        return f"{m.group(1)}-Q{_CN_Q[m.group(2)]}"
    raise ValueError(f"无法识别的期次: {raw!r}")


def period_sort_key(period: str) -> tuple[int, int, int]:
    """期次排序键: (年, 月, 类型)。季度/年度折算到月末, 便于混合频率排序。"""
    p = normalize_period(period)
    if "-Q" in p:
        year, q = p.split("-Q")
        return int(year), int(q) * 3, 1
    m = _PERIOD_MONTH.match(p)
    if m:
        return int(m.group(1)), int(m.group(2)), 0
    return int(p), 12, 1


def period_end_date(period: str) -> date:
    p = normalize_period(period)
    if "-Q" in p:
        year, q = p.split("-Q")
        month = int(q) * 3
        return date(int(year), month, calendar.monthrange(int(year), month)[1])
    m = _PERIOD_MONTH.match(p)
    if m:
        year, month = int(m.group(1)), int(m.group(2))
        return date(year, month, calendar.monthrange(year, month)[1])
    return date(int(p), 12, 31)


def period_label(period: str) -> str:
    """展示层用中文期次 (存储层永远不用)。"""
    p = normalize_period(period)
    if "-Q" in p:
        year, q = p.split("-Q")
        return f"{year} Q{q}"
    if len(p) == 7:
        year, month = p.split("-")
        return f"{year}-{month}"
    return p


def add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, total % 12 + 1


def latest_period(frequency: str, today: date | None = None) -> str:
    """按频率给出"现在应该已经有数据"的最新期次。

    月度: 上个月; 季度: 上一个已结束季度; 年度: 上一年。
    """
    today = today or date.today()
    if frequency == "monthly":
        year, month = add_months(today.year, today.month, -1)
        return f"{year}-{month:02d}"
    if frequency == "quarterly":
        quarter = (today.month - 1) // 3  # 已结束的季度数
        if quarter == 0:
            return f"{today.year - 1}-Q4"
        return f"{today.year}-Q{quarter}"
    if frequency == "yearly":
        return str(today.year - 1)
    return f"{today.year}-{today.month:02d}"


def shift_period(period: str, steps: int) -> str:
    """在同一频率上前后移动 steps 个期次 (负数往前)。"""
    p = normalize_period(period)
    if "-Q" in p:
        year, q = p.split("-Q")
        total = int(year) * 4 + (int(q) - 1) + steps
        return f"{total // 4}-Q{total % 4 + 1}"
    m = _PERIOD_MONTH.match(p)
    if m:
        year, month = add_months(int(m.group(1)), int(m.group(2)), steps)
        return f"{year}-{month:02d}"
    return str(int(p) + steps)


def recent_periods(frequency: str, count: int, end: str | None = None) -> list[str]:
    """从 end (含) 往前取 count 个期次, 返回按时间升序。"""
    end = end or latest_period(frequency)
    if frequency == "quarterly":
        end = normalize_period(end)
        if "-Q" not in end:
            end = f"{end}-Q4"
    elif frequency == "monthly":
        end = normalize_period(end)
        if len(end) != 7:
            raise ValueError(f"月度期次不合法: {end}")
    else:
        end = normalize_period(end)
    return [shift_period(end, -i) for i in range(count - 1, -1, -1)]


def expected_periods(frequency: str, count: int, end: str | None = None) -> list[str]:
    """自动源"应该有的期次"。

    月度: 统计局 1—2 月合并发布, 没有单独的 1 月数据, 所以剔除 YYYY-01;
    这不计入缺口。其余频率同 recent_periods。
    """
    if frequency != "monthly":
        return recent_periods(frequency, count, end)
    periods = recent_periods(frequency, count + 2, end)
    return [p for p in periods if not p.endswith("-01")][-count:]


def stale_threshold_days(frequency: str) -> int:
    base = FREQ_DAYS.get(frequency, 90)
    return int(base * 1.5 + PUBLICATION_LAG_DAYS.get(frequency, 0))


def age_days(period: str, today: date | None = None) -> int:
    today = today or date.today()
    return max(0, (today - period_end_date(period)).days)
