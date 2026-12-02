# 就业宏观看板：派生比率 + 当前判读 Spec

## Why

看板当前是「6 张平铺折线 + 顶部 6 个当前值卡片」，本质是**台账可视化**，不是**判读工具**。
定位写的是回答两个是非题（现在是不是跳槽的好时机 / 某个变化是本地性还是行业性），
但看板结构不按这两个问题组织，用户必须自己对着图心算。

两个具体缺陷：

1. **该算的比例没算。** 四条工资线、两条软件业增速线都摊在同一张图上，但真正有信息的是它们的**比值与差值**：
   IT 工资相对全行业的溢价倍数、私营相对非私营的结构变化、收入与利润增速的剪刀差。
   这些全靠肉眼比相对位置，容易看走眼，也无法跨期量化「溢价是涨是跌」。

2. **数据有但撑不住结论，看板不说。** 青年失业率长期未采到、软件业从业人数 2021-12 断更、
   江苏两条手工未录、无锡失业率官方不存在。看板把这些显示成「缺口/陈旧」，
   但不告诉用户「因此哪条结论不能下」。结果是可以看着满屏曲线得出一个其实没有依据的判断。

本轮只做**零新增采集**的两件事：把已有观测值算成派生比率；在顶部给出带「数据充分性」标注的三行判读。

## What Changes

- **新增派生比率层**：`gaj/macro/derived.py`，用已有观测值按同期对齐计算比值/差值，
  **纯渲染期计算，绝不写入 `observations.jsonl`**（派生不是采到的数，混进台账会污染口径档案与新鲜度判断）。

- **判读派生 4 张图、6 条线**（详见下）：
  行业工资溢价倍数 2 条 / 私营÷非私营 1 条 / 软件业剪刀差 2 条 / 大城市−全国失业率差 1 条。

- **新增「当前判读」区块**：`gaj/macro/judgment.py` + 看板顶部三行（供需 / 价格 / 本地），
  每行给结论、依据（具体数字与期次）、数据充分性徽标（充分 / 偏弱 / 不足）+ 原因。

- **本地一行在数据缺失时必须显式输出「数据不足」，禁止用全国或 31 城数据代理本地结论**（硬约束）。

- `_line_chart` 签名向后兼容扩展：支持自定义标题、单位后缀、口径变更标注集合，
  使派生图复用现有 SVG 绘制逻辑，不改现有 6 个分组的渲染结果。

- `python3 -m gaj.macro status` 输出新增 `derived` 与 `judgment` 两个字段（只增不改，供 agent 读取）。

- 文档 `docs/macro-board.md` 增加「派生比率」「当前判读」两节，并明示派生不入库。

- **不**改 `INDICATORS` / `GROUPS` / `PRIMARY_LADDERS` / `GROUP_CHAINS`、**不**改 `fetch` / `backfill` / `import` 任何采集路径、**不**改 `render_board` 现有的四区顺序（只在趋势与口径时间轴之间插入新区块）。

## Impact

- Affected specs: 就业宏观看板（`python3 -m gaj.macro`）；`obs-snapshot-diff` 不受影响。

- Affected code:

  - `gaj/macro/derived.py`（新增）— 派生指标定义 + 同期对齐计算。

  - `gaj/macro/judgment.py`（新增）— 三行判读规则 + 数据充分性评估。

  - `gaj/macro/render.py` — 新增派生图区块与判读区块；`_line_chart` 扩展可选参数；轴标签单位格式化。

  - `gaj/macro/cli.py` — `status` 输出新增 `derived` / `judgment` 字段。

  - `tests/test_macro_derived.py`（新增）、`tests/test_macro_judgment.py`（新增）、`tests/test_macro_render.py`（增补）。

  - 文档：`docs/macro-board.md`。

- **不改**：`gaj/macro/indicators.py`、`gaj/macro/store.py`、`gaj/macro/sources/`（采集全部不动）、
  `gaj/macro/seed.py`（不新增口径档案）、`data/macro/observations.jsonl` 结构。

## Out of Scope（明确不做，避免实现方自行发挥）

- **不接入本地岗位量指标**（`jobs_wuxi_snapshot` 之类），**不改任何爬虫/采集频率**。
  背景：BOSS 采集有风控风险，用户明确不提高采集频率，本轮不碰采集侧。
  「本地」这一行本期就输出「数据不足」，把口子留好即可。

- **已实测否定的回填路径（实现方不要重试）**：曾设想用 `jobs` 的 `first_seen` / `last_seen`
  重建「某日有多少岗在挂」的历史曲线（`count(first_seen ≤ T ≤ last_seen)`）。2026-12-01 实测不成立：
  无锡去重 790 岗、23 个采集日，但仅约 3 天是完整重采，其余为续采/中断/少量翻页，
  单日命中数在 1–248 之间波动；重建出的序列随采集行为剧烈跳动
  （144 → 264 → 20 → 1 → 23 → 92 → 174 → 4 → 164），画的是采集节奏而非市场。
  `gaj-reporter` 台账同样不可用（仅 2026-09-01 至 09-19 四天、每天一个城市，是横截面不是时序）。
  **结论：本地岗位量序列只能自首次按固定节奏采集之日起向后累积，无法回填。**

- 不新增任何需要联网的指标源（PMI、新增就业、失业保险金、CIER 均不在本轮）。

- 不做派生比率的历史回填、不导出派生序列文件、不做 Web 工作台接入。

## ADDED Requirements

### Requirement: 派生比率不落库

系统 SHALL 在渲染期由已有观测值计算派生比率，且派生值不得写入观测台账。

#### Scenario: 派生值只存在于渲染管线

- **WHEN** 执行 `python3 -m gaj.macro render`
- **THEN** 派生序列由 `store.load_observations()` 的返回值在内存中计算得出，`data/macro/observations.jsonl` 行数与渲染前**逐字节不变**。

#### Scenario: 派生值不参与采集状态判断

- **WHEN** 执行 `python3 -m gaj.macro status`
- **THEN** `derived` 与 `judgment` 作为**并列的新字段**输出，不计入 `groups` 的缺口、新鲜度、失败原因统计；`fetch_log` 不新增任何派生记录。

### Requirement: 同期对齐与缺期不补

系统 SHALL 仅在同一期次两侧输入都有观测值时计算派生值；任一侧缺失则该期次不出点，不插值、不带上前值。

#### Scenario: 两侧期次对齐

- **WHEN** 计算 `wage_ict_annual_national ÷ wage_all_annual_national`
- **THEN** 取两侧 `period` 的交集逐期相除，结果 `period` 与输入一致（年度 = `YYYY`），不产生新的期次格式。

#### Scenario: 缺一期只丢该期

- **WHEN** 某侧缺 `2024` 而两侧 `2016`–`2023`、`2025` 都有值
- **THEN** 只缺 `2024` 一个点，其余期次照常出点，不因单期缺失丢掉整条线。

#### Scenario: 一侧整体无数据

- **WHEN** 某派生指标的任一输入指标在台账中完全无观测
- **THEN** 该派生序列返回空列表，看板该图显示「样本不足」，不报错、不阻塞其它图。

### Requirement: 派生指标集合（6 条，分 4 图）

系统 SHALL 提供以下派生指标，单位与分组固定：

| 派生 ID | 公式 | 单位 | 图分组 | 覆盖期次 |
|---|---|---|---|---|
| `d_wage_premium_ict` | `wage_ict_annual_national ÷ wage_all_annual_national` | 倍 | `derived_wage_premium` | 2016–2025（年） |
| `d_wage_premium_ict_private` | `wage_ict_private_annual_national ÷ wage_all_private_annual_national` | 倍 | `derived_wage_premium` | 2016–2025（年） |
| `d_wage_private_vs_state_ict` | `wage_ict_private_annual_national ÷ wage_ict_annual_national` | 倍 | `derived_wage_structure` | 2016–2025（年） |
| `d_software_rev_profit_gap` | `software_revenue_growth − software_profit_growth` | 百分点 | `derived_gap` | 2016-07 起（月） |
| `d_software_profit_employment_gap` | `software_profit_growth − software_employment_growth` | 百分点 | `derived_gap` | **2016-07 – 2021-12（断头，见下）** |
| `d_unemp_bigcity_spread` | `unemp_31cities − unemp_national` | 百分点 | `derived_city_spread` | 2022-02 起（月） |

#### Scenario: 比值类按倍展示

- **WHEN** 渲染工资类派生
- **THEN** 值保留原始精度参与计算、展示时保留 2 位小数并加「倍」后缀；图注写明「比值 >1 表示该群体高于对照基线」。

#### Scenario: 差值类按百分点展示

- **WHEN** 渲染剪刀差与城市差
- **THEN** 展示保留 1 位小数并加「pp」后缀；图注写明「两个同比增速之差，单位：百分点」。

#### Scenario: 断头序列必须显式标注

- **WHEN** 渲染 `d_software_profit_employment_gap`（因 `software_employment_growth` 自 2022 起停止披露）
- **THEN** 该图图注必须写明「止于 2021-12：工信部月报 2022 年起不再披露从业人数，无法延展」，且**不得**把它与仍更新的序列画在同一张图内造成「看起来还在更新」的误解。

#### Scenario: 剪刀差正负含义写明

- **WHEN** 渲染 `d_software_rev_profit_gap`
- **THEN** 图注写明「正值 = 收入增速快于利润增速（增收不增利），扩大通常先于招聘收缩」。

### Requirement: 派生图渲染

系统 SHALL 在看板「趋势」区之后、「口径变更时间轴」之前插入「派生比率」区块，含 4 张图。

#### Scenario: 区块位置与标题

- **WHEN** 渲染看板
- **THEN** 页面顺序为：当前判读 → 当前值卡片 → 趋势 → **派生比率（由已有观测值计算，不入库）** → 口径变更时间轴 → 数据新鲜度。

#### Scenario: 复用同一套 SVG 绘制

- **WHEN** 绘制派生图
- **THEN** 复用 `_line_chart` 的坐标/网格/图例逻辑，不另写一套 SVG 生成器；派生图内**不画口径变更竖线**（派生比值的断点已由输入侧标注，重复标注会误导）。

#### Scenario: 图例给出最新值

- **WHEN** 派生图有数据
- **THEN** 图例每一项追加「最新 <值><单位>（<期次>）」，让读者不必对齐横轴去猜当前水平。

### Requirement: 当前判读三行

系统 SHALL 在标题下方、卡片区上方输出三行判读，每行含：维度、结论、依据、数据充分性。

#### Scenario: 行结构

- **WHEN** 渲染判读区块
- **THEN** 每行渲染为「维度名 + 结论徽标 + 依据文字（含具体数值与期次）+ 充分性徽标（充分/偏弱/不足）+ 原因」五部分，缺一不可。

#### Scenario: 供需判读规则（固定阈值，UI 标注非官方口径）

- **WHEN** 取 `software_revenue_growth`、`software_profit_growth` 各自最新一期同期的值
- **THEN** 按下表判定，且多项命中时按从上到下取第一条：

  | 条件 | 结论 |
  |---|---|
  | 收入增速 ≥ 8 且 利润增速 ≥ 5 | 扩张 |
  | 收入增速 < 0 或 利润增速 < −5 | 收缩 |
  | 收入增速 > 0 且 利润增速 < 0，或 `d_software_rev_profit_gap` ≥ 8 | 增收不增利（扩张转弱） |
  | 其余 | 持平 |

- **AND** 依据文字写出参与判断的实际数值与期次（例：`收入 +8.4%、利润 +1.6%（2026-09），剪刀差 6.8pp`）。

#### Scenario: 价格判读规则

- **WHEN** 取 `d_wage_premium_ict`（行业工资溢价倍数）
- **THEN** 最新期与往前 3 期（年度序列即 3 年前）比较：差 ≥ +0.05 → 「议价力上升」；≤ −0.05 → 「议价力下降」；其余 → 「持平」。

- **AND** 样本不足 5 期时结论照出但充分性降为「偏弱」，原因写「年度序列不足 5 期，趋势不稳」。

#### Scenario: 本地判读——数据不足时禁止代理

- **WHEN** 台账中不存在本地岗位量序列（本期恒为此情形）
- **THEN** 该行结论固定为「数据不足」，原因写明「本地岗位量尚未接入；无锡失业率官方不单独发布」，充分性标「不足」。

- **AND** **不得**用 `unemp_31cities`、`unemp_national` 或 `d_unemp_bigcity_spread` 的走势替代本地结论，也不得据此输出「跑赢/跑输大盘」。

#### Scenario: 本地序列到位后的判定（预留，不在本轮触发）

- **WHEN** 台账中存在本地岗位量序列且不少于 2 期
- **THEN** 岗位数环比上升且同期 31 城失业率未上升 → 「跑赢大盘」；岗位数环比下降且失业率上升 → 「跑输大盘」；其余 → 「持平」。

### Requirement: 数据充分性评估

系统 SHALL 对每行判读评估其依赖序列的时效性，并在不充分时降级而非隐藏。

#### Scenario: 过期判定复用现有阈值

- **WHEN** 某行依赖的序列最新期次距今天数超过该频率的 `stale_threshold_days()`（1.5 倍周期 + 官方发布滞后：月度 75 天 / 季度 181 天 / 年度 547 天）
- **THEN** 该行充分性降为「偏弱」，原因写明「<指标名> 最新期为 <期次>，距今 <N> 个月」。

#### Scenario: 依赖缺失

- **WHEN** 某行依赖的序列有 1 条完全无数据
- **THEN** 充分性为「偏弱」；有 ≥2 条无数据或全部过期 → 「不足」。

#### Scenario: 不足不隐藏结论也不假装有结论

- **WHEN** 充分性为「不足」
- **THEN** 该行不输出具体结论词，结论位显示「数据不足」，并附页脚说明「判读基于固定阈值规则，非官方口径；数据不足时不输出结论」。

## MODIFIED Requirements

### Requirement: `_line_chart` 支持自定义标题与单位

`render.py:_line_chart(group, series, revisions)` 需扩展为向后兼容的可选关键字参数，供派生图复用。

- 新增可选参数：`title: str | None = None`（覆盖 aria-label 与图表无障碍名，默认仍取 `GROUPS[group]`）、
  `unit_suffix: str = ""`（拼在轴标签与图例数值后）、`revision_ids: set[str] | None = None`
  （参与口径变更竖线匹配的指标集合，默认仍按 `INDICATORS[*].group == group` 计算；派生图传空集）。

- 轴标签格式化：单位不同的小数位需可配置（倍=2 位、pp=1 位、其余沿用现有 `_fmt_axis` 行为），
  不得改变现有 6 个分组图的轴标签输出。

- 现有调用点（`render_board` 内 6 个分组的循环、`_cards`）行为与输出保持不变。

### Requirement: `status` 输出扩展

`python3 -m gaj.macro status` 的 JSON 输出新增两个顶层字段，现有字段不改名、不改语义。

- `derived`：每条派生指标的 `id`、`latest`（值 + 期次）、`points`（点数）、`unit`、`inputs`。
- `judgment`：三行判读的 `key`、`verdict`、`sufficiency`、`evidence`、`reasons`。

- 两者均不影响退出码判定（退出码仍由现有采集失败/新鲜度逻辑决定）。

### Requirement: 看板区块顺序

`render_board` 的页面结构调整为六区（原四区 + 判读前置 + 派生插入），HTML 结构与样式随之内联补充。

- 新增 `.judgment` / `.judgment-row` / `.verdict` / `.verdict.warn` / `.verdict.muted` / `.suff` / `.suff.weak` / `.suff.bad` 样式，
  全部内联在现有 `<style>` 中，**仍然零外链、断网可看**。

- 判读区配色遵循看板现有语义色（绿 `#2f6f4f` / 琥珀 `#8a5f18` / 灰 `#8b928c`），不使用涨红跌绿约定（此处描述的是就业市场状态，非金融行情）。

## REMOVED Requirements

无。
