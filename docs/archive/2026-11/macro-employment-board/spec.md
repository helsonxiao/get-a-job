# 就业宏观数据看板 Spec

## Why

get-a-job 目前只有微观视角：BOSS 口径采集产出的是**单期岗位快照**（某一天的岗位数、薪资分布），能回答"这一期无锡前/后端岗位长什么样"，但回答不了两个更实际的问题：

1. 现在是不是跳槽/求职的好时机（大盘在回暖还是继续冷）
2. 某个薪资或岗位数变化，是本地性的还是行业性的

缺的是一条时间轴。本 spec 落一套**只给自己看**的就业宏观数据台账 + 单文件看板：

- 手工触发的 `gaj macro fetch` 从公开渠道拉取官方统计口径数据（失业率、行业增加值、招聘薪酬）
- 沉淀为带来源可回溯的时序台账（观测值 + 原始页面存档 + 口径变更档案）
- 渲染成单文件 HTML 看板，和既有 BOSS 自采数据交叉对照

**边界（2026-11-29 用户明确）**：

1. **只给自己看**，不做对外内容，不需要叙事排版与匿名化
2. 指标先定三组（就业压力 / 行业景气 / 岗位薪资），不铺开
3. 数据分层：**有无锡的放无锡，没有放江苏，再没有放全国** —— 由降级链自动选择，不是写死
4. **代码、存储、渲染全部在 get-a-job 仓内**，不经 gaj-reporter
5. WAF 拦截的源走浏览器自动化（复用仓内已有 CDP）

## 已确认的关键事实（实测，2026-11-29）

### 数据可得性

| 源 | 地址 | 实测 | 结论 |
|---|---|---|---|
| 统计局·最新发布列表 | `www.stats.gov.cn/sj/zxfb/` | 200，可翻页（`index_1.html`…`index_30.html` 均 200） | 历史稿可回溯 |
| 统计局·月度综合稿 | `…/sj/zxfb/YYYYMM/t…html` | 200，553KB | 正文含失业率自然语言表述 |
| 统计局·季度 GDP 核算 | `…/sj/zxfb/YYYYMM/t…html` | 200，**表格** | 含"信息传输、软件和信息技术服务业"行 |
| 统计局·数据发布库 | `data.stats.gov.cn` | **403**（WAF UrlACL，带 Referer/Cookie 无效，`index.htm` 404） | 只能走 CDP |
| 江苏统计局 | `tj.jiangsu.gov.cn` | 403 → **带 Referer 200** | WAF 只校验来源头 |
| 无锡统计局 | `tj.wuxi.gov.cn` | 200 | 有年度平均工资 |
| 无锡调查队 | `dcd.wuxi.gov.cn` | 200 | 有季度居民收支、CPI |
| 无锡市级失业率 | — | **不存在** | 江苏调查总队原话："以省为单位进行，各设区市尚未单独发布" |

### 可解析的文本形态（已抓取验证）

月度综合稿正文（2026-10 稿命中 20 处"失业率"）：

```
9月份，全国城镇调查失业率为5.2%，比上月下降0.1个百分点。
本地户籍劳动力调查失业率为5.2%；外来户籍劳动力调查失业率为5.1%（…外来农业户籍…5.0%）。
31个大城市城镇调查失业率为5.2%，比上月下降0.1个百分点。
全国企业就业人员周平均工作时间为48.3小时。
```

季度 GDP 核算表（2026Q3 实测）：

```
信息传输、软件和信息技术服务业 | 17187 | 58522 | 9.8 | 10.4
```

**分年龄组失业率（16–24 / 25–29 / 30–59）不在综合稿里**，单独发布，落在数据发布库（403）→ 走 CDP 或手工录入。

### 仓内可复用资产

- `gaj/browser/cdp.py`：`ensure_chrome_running()` / `create_session()`，复用 `boss_scraper.cdp_session.CDPSession`；Chrome CDP 端口 9222（`python3 -m gaj setup-chrome`）
- `gaj/store/repo.py`：`write_json` 已是原子写（tmp + fsync + replace，L50-57），`read_json` 容错返回 default
- `gaj/config.py`：**路径集中定义**，`DATA_ROOT` 可被 `GAJ_DATA_ROOT` 覆盖；设计原则是"文件是真相源，SQLite 只是派生索引"
- `gaj/agent/cli.py`：信封输出 `_ok`/`_err` + `_HANDLERS` + argparse 子命令模式
- `data/` 已被 `.gitignore` 忽略

### 约束红线（来自 AGENT.md）

- 工程文档唯一家在 `docs/`；`.trae/specs/` 只放在制 spec，完成后归档
- `data/` 存量数据结构的**不兼容改动**才需冷备 + 自动迁移 + CHANGELOG；本次**纯新增目录**，不碰存量，不触发该红线
- 采集不得并发多开（`data/crawl.lock` 互斥）；macro 采集量极小且只读公开页，不复用该锁，但**不得与 BOSS 采集同时抢同一个 Chrome 标签页**

## What Changes

### 新增（全部在 `get-a-job/`）

```
gaj/macro/
  __init__.py
  indicators.py    # 指标字典 + 降级链定义（纯数据）
  store.py         # 观测值 / 口径档案读写（jsonl + 原始页存档）
  sources/
    __init__.py    # 采集器注册表 + 按 tier 路由
    http_fetch.py  # 静态页抓取 + 正则/HTMLParser 解析
    cdp_fetch.py   # CDP 会话抓取（过 WAF）
    manual.py      # 手工录入（JSON/CSV 导入）
  render.py        # 单文件 HTML 看板（内联 SVG，零 CDN）
  cli.py           # gaj macro 子命令实现
data/macro/                       # 运行时数据（gitignore）
  indicators.json                 # 指标字典派生快照（可选，方便人读）
  observations.jsonl              # 观测值台账
  revisions.jsonl                 # 口径变更档案
  fetch_log.jsonl                 # 采集日志（成功/失败/降级）
  manual/*.json                   # 手工补录源
  raw/<indicator>/<period>-<ts>.* # 原始页面存档（不可变）
  board.html                      # 渲染产物
tests/test_macro_*.py             # 新增测试
```

### 修改

- `gaj/cli.py`：注册 `macro` 子命令（fetch / render / status / import / revise）
- `gaj/agent/cli.py`：注册 `macro` 信封版（供智能体调用）
- `AGENT.md`：补"宏观数据看板"场景与超时预算
- `BOARD.md` / `CHANGELOG.md`：按仓库惯例补条目

### 不动

- `gaj/store/`（index.db schema）、`gaj/scraper/`、`boss_scraper/`、`gaj/web/` 全部不改
- 不引入 SQLite 表；台账用 jsonl（一年几十行，无需索引）

## 关键语义决策（评审重点）

1. **降级链是数据不是代码。** `indicators.py` 用纯数据结构描述"主题 → tier 列表（细→粗）"。`fetch` 逐级尝试，第一个成功的写入并在观测值上记 `tier_used`。看板顶部必须显示"本期该主题用的是哪一层"，否则过半年分不清图上的线是江苏还是全国。

2. **口径档案是一等实体，不是备注字段。** `revisions.jsonl` 独立存储，看板有独立时间轴。六字段固定：变更前定义 / 变更后定义 / 官方理由（原文）/ 技术旁证 / 同期背景 / 有无新旧衔接数据。**猜测必须单独标 `speculation` 字段**，与事实分离——否则三个月后自己都分不清哪句是官方原话。

3. **自采薪资与官方/平台薪资不可混成一条线。** `C1_salary_wuxi_self` 是 BOSS 样本**中位数**，`C2/C3` 是平台报告**平均薪酬**。看板必须分色 + 显式标注口径，禁止合并成单一序列。

4. **同一观测值可被修正。** 季度 GDP 有"初步核算 → 最终核实"两轮。观测值键为 `(indicator_id, period)`，重采覆盖更新，但保留 `first_fetched_at` / `last_fetched_at` / `is_preliminary` / `revision_note`。值发生变化时，在 `fetch_log` 记一条 `value_changed`，不静默覆盖。

5. **周期格式统一。** 月度 `YYYY-MM`，季度 `YYYY-Q1..Q4`，年度 `YYYY`。禁止混用 `2026年10月` 之类自然语言期次（它是展示层的事）。

6. **原始页面必须存档，且不可变。** 每次抓取落 `raw/<indicator>/<period>-<ts>.<ext>`，观测值记 `raw_path`。任何数字都能翻回原文核对——这是数据可信度的地基，也是口径争议时的唯一仲裁材料。

7. **采集失败不阻塞。** 单源失败只写 `fetch_log`，看板该指标显示"未更新，最后成功期 X"，整体照常渲染。绝不因为一个源挂了就不出看板。

8. **手工录入是一等公民。** 月度数据一年才 12 个点，人工录入成本远低于维护脆弱解析器。`gaj macro import` 必须好用，且手工数据与自动数据在台账里无差别（仅 `source_kind=manual` 标记）。

9. **CDP 采集遇 WAF 不自动重试。** CDP 打开页面后若判定仍被拦截（页面含 "403"/"Access Denied"/挑战页特征），打印明确提示让用户在**已开的 Chrome 里手动处理**后重跑该指标，不进入重试循环（避免激怒 WAF、也避免卡住）。

10. **不新增第三方依赖。** HTTP 走标准库 `urllib.request`；HTML 解析用 `html.parser`；渲染手写 SVG 字符串。CDP 复用已有 `requests`（`cdp.py` 已依赖），不额外引入。

## Impact

- **Affected specs**：无（首篇 macro 相关 spec）
- **Affected code**：全部为**新增**文件，外加 `gaj/cli.py` / `gaj/agent/cli.py` 各加一段子命令注册
- **数据兼容**：`data/macro/` 为全新目录，不读写任何既有数据 → **不触发** AGENT.md 数据兼容红线（无迁移、无冷备）
- **既有功能**：采集、打分、报告 bundle、web 图鉴均不受影响
- **可回滚**：删除 `gaj/macro/` + `data/macro/` 即完全回滚

## ADDED Requirements

### Requirement: 指标降级链

系统 SHALL 在 `gaj/macro/indicators.py` 以纯数据结构定义三类主题（就业压力 / 行业景气 / 岗位薪资），每个主题包含按**细 → 粗**排序的指标候选列表，每项含 `id`、`name`、`tier`（3=市/2=省/1=全国）、`frequency`、`source`、`unit`、`status`（`active` / `unavailable`）。

初始指标集：

| 主题 | 指标 id | tier | 频率 | 源 | 状态 |
|---|---|---|---|---|---|
| 就业压力 | `unemp_wuxi` | 3 | 月 | — | **unavailable**（市级不发布） |
| 就业压力 | `unemp_jiangsu` | 2 | 月 | 江苏统计局 | active |
| 就业压力 | `unemp_national` | 1 | 月 | 统计局月度综合稿 | active |
| 就业压力 | `unemp_national_youth` | 1 | 月 | 分年龄组发布（CDP/手工） | active |
| 就业压力 | `unemp_31cities` | 1 | 月 | 统计局月度综合稿 | active |
| 行业景气 | `ict_wuxi` | 3 | 季 | — | unavailable |
| 行业景气 | `ict_jiangsu` | 2 | 季 | 江苏统计局 | active |
| 行业景气 | `ict_national` | 1 | 季 | 季度 GDP 核算结果 | active |
| 岗位薪资 | `salary_wuxi_self` | 3 | 不定期 | 本地 `data/jobs` 自采 | active |
| 岗位薪资 | `salary_wuxi_platform` | 3 | 季 | 平台薪酬报告 | active |
| 岗位薪资 | `salary_national_platform` | 1 | 季 | 平台薪酬报告 | active |

`fetch --group <主题>` SHALL 按 tier 从高到低逐个尝试，取第一个返回有效值的指标落库，并在 `fetch_log` 记 `tier_used`。全部失败时记 `tier_used=null` 且不报错退出。

#### Scenario: 无锡缺数据自动退到省
- **WHEN** 执行 `gaj macro fetch --group unemployment`
- **THEN** `unemp_wuxi` 被跳过（status=unavailable，不发请求），尝试 `unemp_jiangsu`，成功则落库并记 `tier_used=2`；若省级也失败则落 `unemp_national` 并记 `tier_used=1`

#### Scenario: 全组不可用时看板仍渲染
- **WHEN** 三组指标当期全部采集失败
- **THEN** `gaj macro render` 仍成功产出 `board.html`，对应图区显示"未更新，最后成功期 YYYY-MM"，退出码 0

### Requirement: 观测值台账

系统 SHALL 以 `(indicator_id, period)` 为唯一键维护 `data/macro/observations.jsonl`，每行字段：

```
indicator_id, period, value, unit, tier_used,
source_kind (http|cdp|manual), source_url, raw_path,
first_fetched_at, last_fetched_at, is_preliminary, revision_note
```

写入 SHALL 为**原子全量重写**（复用 `repo.write_json` 同款 tmp+fsync+replace 思路，或按 `(id,period)` 合并后整体重写）。同键重采时：值相同则只更新 `last_fetched_at`；值不同则更新值并在 `fetch_log` 追加 `value_changed` 记录（含旧值）。

#### Scenario: 同键重采幂等
- **WHEN** 同一期同一指标连续采集两次且值未变
- **THEN** `observations.jsonl` 行数不变，`first_fetched_at` 不变，`last_fetched_at` 更新

#### Scenario: 值被修正时留痕
- **WHEN** 季度 GDP 由"初步核算"更新为"最终核实"，值发生变化
- **THEN** 观测值被更新且 `is_preliminary=false`，`fetch_log` 出现一条 `value_changed`，含旧值、新值、时间

### Requirement: 口径变更档案

系统 SHALL 维护 `data/macro/revisions.jsonl`，每条记录一次统计口径变更，字段固定六项 + 一个隔离字段：

```
id, effective_period, indicator_ids,
definition_before, definition_after, official_reason,
technical_evidence, context_evidence, has_bridge_data,
speculation   # 非官方推断，独立字段，渲染时显著区分
```

内置初始三条（已确证，实现时直接落种子数据）：

1. `2018-04` 首次按月公开发布全国 + 31 城城镇调查失业率
2. `2021` 城镇**登记**失业率 → 城镇**调查**失业率 作主要预期目标
3. `2023-08 停 → 2024-01 重启` 分年龄组改为"不含在校生"，新增 25–29 岁组

CLI `gaj macro revise add|list` SHALL 支持追加与列出。

#### Scenario: 口径变更在看板上可见
- **WHEN** 渲染看板且 `revisions.jsonl` 中某条 `effective_period` 落在图的时间范围内
- **THEN** 该期次位置出现竖向虚线标记，时间轴区展示六项内容，`speculation` 与事实在视觉上明确区分

### Requirement: 采集器三级路由

系统 SHALL 提供三类采集器，由指标定义中的 `source.kind` 决定路由：

- `http`：`urllib.request` 抓静态页 + `html.parser` / 正则解析（统计局综合稿、季度 GDP 表、无锡调查队）
- `cdp`：经 `gaj/browser/cdp.py` 的 `ensure_chrome_running()` + `create_session()` 打开页面，等渲染后取 DOM/文本（数据发布库等 WAF 源）；被拦时**不自动重试**，打印手动处理提示并返回非致命错误
- `manual`：读 `data/macro/manual/<indicator>.json`

所有采集器 SHALL 把原始响应落 `data/macro/raw/<indicator>/<period|latest>-<ts>.<ext>` 后再解析，且解析失败不得删除已落原始文件。

#### Scenario: WAF 源被拦时给出可操作提示
- **WHEN** CDP 采集数据发布库，页面仍返回 403/挑战页
- **THEN** 命令输出提示"请在已开的 Chrome 中手动通过验证后重试 `gaj macro fetch --indicator <id>`"，退出码非 0 但不影响其它指标已写入的数据

#### Scenario: 解析规则失效可回溯
- **WHEN** 统计局改版导致正则不匹配
- **THEN** 报错信息包含已存档的 `raw_path`，人工可据此更新解析规则并重跑，不需要重新联网抓取

### Requirement: 看板渲染

`gaj macro render` SHALL 产出单文件 `data/macro/board.html`，无外部依赖（不引 CDN、不联网即可打开），包含四区：

1. **当前值卡片**：三主题各显示当期值、期次、**当前使用的层级（市/省/全国）**、最后更新日
2. **趋势图**：三张内联 SVG 折线图，横轴期次、纵轴指标；口径变更点画竖虚线并编号，与时间轴对应
3. **口径变更时间轴**：按 `revisions.jsonl` 渲染，事实与 `speculation` 分区展示
4. **数据新鲜度表**：每指标最后成功期 + 距今天数，超过该频率 1.5 倍标黄（如月度 >45 天）

渲染 SHALL 容忍缺失数据：某指标无数据时该图区显示空态文案而非报错。

#### Scenario: 离线可用
- **WHEN** 断网状态下打开 `board.html`
- **THEN** 全部图表、样式、文字正常显示（无外链请求）

#### Scenario: 层级标注不混淆
- **WHEN** 某期省级失业率可用、下一期只剩全国数据
- **THEN** 图上两期分别标注 tier 2 / tier 1，不把不同层级的点连成一条无提示的线

### Requirement: CLI 接口

顶层 `gaj macro` SHALL 提供：

| 子命令 | 作用 |
|---|---|
| `fetch [--group G] [--indicator ID] [--period P]` | 采集，按降级链落库 |
| `render [-o PATH]` | 渲染看板（默认 `data/macro/board.html`） |
| `status` | 各指标最后成功期、新鲜度、最近采集失败原因 |
| `import <file>` | 手工录入 JSON/CSV（`indicator_id, period, value[, note]`） |
| `revise list` / `revise add` | 口径档案查看与追加 |

`gaj agent macro <同上>` SHALL 以信封格式（`_ok` / `_err`）输出，供智能体调用；`fetch` 因数据量极小（单源 1–2 个请求）不需要 `--background`。

#### Scenario: 智能体可判断采集结果
- **WHEN** 智能体执行 `gaj agent macro fetch --group unemployment`
- **THEN** 返回信封含 `groups[].tier_used`、`written`（新增/更新条数）、`failed[]`，退出码 0
