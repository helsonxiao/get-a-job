# Tasks

- [x] Task 1: 派生比率模块 `gaj/macro/derived.py`（新增）。
  - [x] 1.1 `DerivedIndicator` dataclass：`id` / `name` / `unit`（`倍` \| `百分点`）/ `family`（图分组）/ `formula`（人类可读公式）/ `inputs`（两个源指标 id）/ `note`（图注口径说明）。

  - [x] 1.2 `DERIVED: dict[str, DerivedIndicator]` 与 `DERIVED_FAMILIES: dict[str, str]`（4 个图分组：`derived_wage_premium` 行业工资溢价、`derived_wage_structure` 私营÷非私营、`derived_gap` 软件业剪刀差、`derived_city_spread` 大城市−全国），顺序即渲染顺序。

  - [x] 1.3 `compute_derived(obs: dict[str, list[dict]]) -> dict[str, list[dict]]`：按 `period` 取两侧交集逐期计算，返回 `{period, value, extra: {left, right, left_period, right_period}}`，按 `period_sort_key` 升序；任一侧整体无数据 → 返回 `[]`；单期缺失 → 只丢该期。**纯函数，不 import `MacroStore`、不写盘。**

  - [x] 1.4 数值口径：比率类不做四舍五入（保留原始精度参与计算）；差值类在 `extra` 保留原始两值，`value` 为差值本身。展示层才格式化。

  - [x] 1.5 图注常量：`d_software_profit_employment_gap` 必须带「止于 2021-12」说明；`d_software_rev_profit_gap` 必须带「正值 = 增收不增利」说明；工资比值类带「>1 表示高于对照基线」。

- [x] Task 2: 判读模块 `gaj/macro/judgment.py`（新增）。
  - [x] 2.1 `JudgmentRow` 结构：`key` / `label` / `verdict` / `verdict_level`（`good` \| `flat` \| `warn` \| `none`）/ `evidence: list[str]` / `sufficiency`（`ok` \| `weak` \| `insufficient`）/ `reasons: list[str]`。

  - [x] 2.2 `judge_supply_demand(obs)`：按 spec 四项阈值表判定（命中多项取第一条），`evidence` 写入实际数值与期次。

  - [x] 2.3 `judge_price(derived)`：`d_wage_premium_ict` 最新期 vs 往前 3 期，阈 ±0.05 倍；点数 < 5 时附「偏弱」原因。

  - [x] 2.4 `judge_local(obs)`：本期恒为「数据不足」+ 明确原因；**硬约束：不得回退到 31 城/全国数据代理**。函数内留 `LOCAL_INDICATOR_ID` 常量与「≥2 期后可判」的分支骨架，但本轮不注册该指标。

  - [x] 2.5 `assess_sufficiency(deps, obs, today)`：复用 `age_days()` / `stale_threshold_days()`；1 条缺失 → `weak`，≥2 条缺失或全部过期 → `insufficient`；年度序列的过期阈值按 `stale_threshold_days('yearly')` 计算，不另设魔数。

  - [x] 2.6 `build_judgment(obs, derived, today) -> list[JudgmentRow]`：固定返回 3 行，顺序＝供需 → 价格 → 本地。

- [x] Task 3: 渲染接线 `gaj/macro/render.py`。
  - [x] 3.1 `_line_chart` 扩展可选参数 `title` / `unit_suffix` / `axis_digits` / `revision_ids`，默认值保证现有 6 个分组输出**逐字节不变**（改完先跑现有渲染产物比对）。

  - [x] 3.2 新增 `_derived_charts(derived_obs, revisions) -> str`：遍历 4 个 family 各出一张图，series 按 `DERIVED_FAMILIES` 声明顺序，图例追加「最新 <值><单位>（<期次>）」（spec Requirement: 图例给出最新值）。

  - [x] 3.3 新增 `_judgment_block(rows) -> str`：三行结构，含结论徽标、依据、充分性徽标与原因；`verdict_level == 'none'` 时不输出结论词、只显示「数据不足」。

  - [x] 3.4 `render_board` 插入两处：`<h1>` 之后插判读、趋势之后插派生（标题「派生比率（由已有观测值计算，不入库）」）；现有卡片/趋势/口径时间轴/新鲜度区块不动。

  - [x] 3.5 内联样式补充 `.judgment` 系列（含 `@media (max-width: 760px)` 三行折叠为单列），仍零外链。

  - [x] 3.6 页脚追加一句：「判读基于固定阈值规则，非官方口径；数据不足时不输出结论。」

- [x] Task 4: `status` 输出扩展 `gaj/macro/cli.py`。
  - [x] 4.1 输出新增顶层 `derived`（每条：`id` / `latest{value, period}` / `points` / `unit` / `inputs`）。

  - [x] 4.2 输出新增顶层 `judgment`（3 行摘要）。

  - [x] 4.3 不改现有字段名与语义、不改退出码判定逻辑。

- [x] Task 5: 文档 `docs/macro-board.md`。
  - [x] 5.1 新增「派生比率」节：6 条指标公式表 + 4 图分组 + 明示「渲染期计算、不入 `observations.jsonl`、不进新鲜度统计」。

  - [x] 5.2 新增「当前判读」节：三条规则与阈值表、充分性判定规则、以及「本地数据不足时禁止代理」的硬约束说明。

  - [x] 5.3 在「已知不可得 / 实现取舍」补一条：本地岗位量因采集风控风险未接入，判读第三行恒为数据不足；采集频率与时段策略由用户另行决定，不在本仓自动提高。

- [x] Task 6: 测试与验证。
  - [x] 6.1 `tests/test_macro_derived.py`：同期对齐、单期缺失只丢该期、单侧全无返回空、比值与差值数值正确（含 `1.92` 量级与 `6.8pp` 量级用例）。

  - [x] 6.2 `tests/test_macro_derived.py`：**派生不落库** —— 渲染前后 `observations.jsonl` 内容逐字节一致。

  - [x] 6.3 `tests/test_macro_judgment.py`：供需四项阈值逐条覆盖（含「多项命中取第一条」）、价格 ±0.05 边界与样本 <5 期降级、本地恒 `insufficient` 且 `evidence` 不含 31 城/全国数字。

  - [x] 6.4 `tests/test_macro_judgment.py`：充分性三级（ok/weak/insufficient）各自的触发条件。

  - [x] 6.5 `tests/test_macro_render.py` 增补：看板含判读三行与派生区块；本地行渲染出「数据不足」；空台账下不报错、四张派生图显示「样本不足」。

  - [x] 6.6 回归：现有 6 个分组图表渲染产物不变（用固定夹具渲染后比对，可用快照字符串比对）。

  - [x] 6.7 `python3 -m pytest tests/ -q` 全绿（当前基线 94 passed）。

  - [x] 6.8 真机跑一次 `python3 -m gaj.macro render`，确认 `data/macro/board.html` 里：工资溢价倍数约 1.9、剪刀差约 6.8pp、大城市−全国差 2026-10 为 0.0pp、本地行显示「数据不足」。

# Task Dependencies

- \[Task 2] depends on \[Task 1]（判读的价格行依赖派生结果）

- \[Task 3] depends on \[Task 1], \[Task 2]

- \[Task 4] depends on \[Task 1], \[Task 2]

- \[Task 5] depends on \[Task 3]

- \[Task 6] depends on \[Task 3], \[Task 4]
