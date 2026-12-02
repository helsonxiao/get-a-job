# Tasks

> 目标：在 `get-a-job/` 内新增 `gaj/macro/` 宏观就业数据台账与看板，不改动既有采集/打分/报告链路。
> 依赖顺序见文末。Task 1–2 完成后，Task 3/5/6 可并行。

- [ ] Task 1: 骨架与指标字典（`gaj/macro/indicators.py`、`__init__.py`）
  - [ ] 1.1 定义 `Indicator` 数据结构：`id`、`name`、`group`、`tier`(3市/2省/1全国)、`frequency`(monthly/quarterly/yearly/irregular)、`unit`、`source`(kind + url + parser 名)、`status`(active/unavailable)
  - [ ] 1.2 按 spec 指标表落三组共 11 个指标；`unemp_wuxi` / `ict_wuxi` 标记 `status="unavailable"` 并写明原因（市级不发布）
  - [ ] 1.3 定义 `GROUP_CHAINS`：主题 → 按 tier 降序的指标 id 列表，供 `fetch --group` 逐级尝试
  - [ ] 1.4 定义 period 归一化工具：`YYYY-MM` / `YYYY-Qn` / `YYYY`，含校验与排序键
  - 验收：`python3 -c "from gaj.macro import indicators; print(indicators.GROUP_CHAINS)"` 输出三组链；period 归一化单测通过

- [ ] Task 2: 台账存储层（`gaj/macro/store.py`）
  - [ ] 2.1 `MacroStore` 类，根目录 `config.DATA_ROOT / "macro"`（不在 `config.py` 加常量也可，但需一处定义）
  - [ ] 2.2 `upsert_observations(rows)`：按 `(indicator_id, period)` 合并，原子全量重写（tmp + fsync + replace，参照 `repo.write_json` L50-57）；值变化返回 `changed[]` 供上层记日志
  - [ ] 2.3 `load_observations(indicator_id=None)` / `latest(indicator_id)` / `periods(indicator_id)`
  - [ ] 2.4 `append_fetch_log(event, **kw)`、`append_revision(rec)`、`load_revisions()`
  - [ ] 2.5 `archive_raw(indicator_id, period, content, ext)` → 返回相对路径，文件名 `<period>-<ts>.<ext>`，已存在不覆盖
  - [ ] 2.6 目录自举：首次调用自动创建 `data/macro/{raw,manual}`
  - 验收：连续两次写入同键同值 → 行数不变、`first_fetched_at` 不变；写不同值 → 返回 changed 且旧值可查

- [ ] Task 3: 采集器框架 + 国家统计局 HTTP 采集器（`gaj/macro/sources/`）
  - [ ] 3.1 `sources/__init__.py`：`fetch_indicator(ind)` 按 `source.kind` 路由到 http/cdp/manual；统一返回 `FetchResult(ok, rows, raw_path, error)`
  - [ ] 3.2 `http_fetch.py`：`urllib.request` + UA 头，超时 20s，返回 `(text, final_url)`；不抛异常，失败返回 error 字符串
  - [ ] 3.3 解析器 `parse_unemployment_national(html)`：从月度综合稿正文提取 `全国城镇调查失业率`、`31个大城市城镇调查失业率`、`本地/外来户籍`；正则要容忍"为5.2%"与"为 5.2%"两种空格形态
  - [ ] 3.4 解析器 `parse_ict_value_added(html)`：从季度 GDP 核算结果表提取 `信息传输、软件和信息技术服务业` 行（绝对额 + 同比）；用 `html.parser` 按 `<tr><td>` 取，不依赖 class
  - [ ] 3.5 期次推断：从文章标题/正文取 `YYYY年M月份` 或 `YYYY年三季度`，转 period；取不到则报错而不是猜
  - [ ] 3.6 **文章定位器**：给定目标期次，从 `www.stats.gov.cn/sj/zxfb/index_N.html` 翻页找匹配稿（标题含"国民经济"+ 期次匹配），翻页上限默认 30 页可配；季度 GDP 稿标题含"国内生产总值初步核算结果"
  - 验收：对 2026-10 综合稿与 2026Q3 GDP 稿各跑一次，落库数值与 spec 记录值一致（5.2% / 17187 亿 / 9.8%）；原始页已存档

- [ ] Task 4: 江苏 / 无锡源（`http_fetch.py` 内扩展）
  - [ ] 4.1 江苏统计局请求必须带 `Referer: http://www.jiangsu.gov.cn/`（实测无 Referer 403、有则 200）；封装 `_get_jiangsu()`
  - [ ] 4.2 江苏省城镇调查失业率解析器（先探测实际页面结构，publish/解读稿均可能是载体；找不到稳定源时**降级为 manual**，不要写脆弱正则）
  - [ ] 4.3 无锡统计局：年度《城镇单位就业人员年平均工资》解析（年度频率，一年一个点）
  - [ ] 4.4 无锡调查队：季度《城乡居民收支情况表》解析
  - [ ] 4.5 任一地方源解析失败时，指标置 `stale` 而不抛出，写 `fetch_log`
  - 验收：无锡年度工资与季度收支各成功落一条；江苏源若不稳定，`status` 显示"需手工补录"且不报错

- [ ] Task 5: CDP 采集器（`cdp_fetch.py`，针对 WAF 源）
  - [ ] 5.1 `fetch_via_cdp(url, extract_js)`：`ensure_chrome_running()` → `create_session()` → 新标签打开 → 轮询 `document.readyState` 与正文长度至稳定（上限 20s）→ 取 `document.documentElement.outerHTML`
  - [ ] 5.2 WAF 判定：正文含 `403 Forbidden` / `Access Denied` / `UrlACL` / 挑战页特征 → 返回 `error="waf_blocked"` 并附带**可操作提示**（在已开的 Chrome 里手动通过后重跑本指标）
  - [ ] 5.3 **不自动重试**（spec 决策 9）；标签页用完关闭，不占用用户当前活动标签
  - [ ] 5.4 目标指标：`unemp_national_youth`（分年龄组，数据发布库）；解析器待实测，取不到就明确报"需手工"
  - 验收：Chrome 未开 CDP 时给出 `python3 -m gaj setup-chrome` 提示；WAF 拦截时不重试、不崩溃

- [ ] Task 6: 手工录入（`sources/manual.py` + `gaj macro import`）
  - [ ] 6.1 支持 JSON 数组与 CSV（表头 `indicator_id,period,value,note`）
  - [ ] 6.2 落库时 `source_kind="manual"`，`raw_path` 指向导入文件副本（存 `data/macro/manual/imported/`）
  - [ ] 6.3 非法行（期次格式错、指标不存在）逐行报错并跳过，不整批失败
  - 验收：导入 3 行（含 1 行错误期次）→ 2 行入库、1 行报错、命令退出码 0 且输出明细

- [ ] Task 7: 看板渲染（`gaj/macro/render.py`）
  - [ ] 7.1 单文件 HTML：内联 `<style>` + 内联 SVG，**零外链**（不引 CDN/字体/图片）
  - [ ] 7.2 当前值卡片区：每主题取链上"最细且最新"的指标，显示值 / 期次 / **层级徽标（市/省/全国）** / 最后更新日
  - [ ] 7.3 折线图：手写 SVG `polyline`，自适应 X（期次序号）与 Y（含上下留白）；点数 <2 时画点不画线
  - [ ] 7.4 不同 tier 的点**不连成一条线**：按 tier 分段绘制，段间留缺口并各自标注
  - [ ] 7.5 口径变更竖虚线：落在时间窗内的 `revisions` 画虚线 + 编号，鼠标悬停/下方列表对应（纯 CSS `title` 即可，不引 JS 框架）
  - [ ] 7.6 口径时间轴区：六字段展示，`speculation` 用明显不同的样式（如浅底 + "推断"标签）
  - [ ] 7.7 新鲜度表：最后成功期 + 距今天数，超 `1.5 × 频率` 标黄（月度 >45 天、季度 >135 天、年度 >540 天）
  - [ ] 7.8 空态与容错：无数据指标显示"未更新，最后成功期 X"，绝不抛异常
  - 验收：断网打开 `board.html` 全部正常；构造"上期有省级、本期只有全国"的数据，图上两段分离且各自标注层级

- [ ] Task 8: CLI 挂载（`gaj/macro/cli.py` + 两处注册）
  - [ ] 8.1 `gaj/macro/cli.py`：`run(argv)` 分发 fetch / render / status / import / revise
  - [ ] 8.2 `gaj/cli.py`：注册 `macro` 子命令（人类交互，中文输出、表格对齐、失败给下一步建议）
  - [ ] 8.3 `gaj/agent/cli.py`：注册 `macro` 子命令（信封 `{"ok": bool, "data"/"error": ...}`，与既有 `_ok`/`_err` 一致），加 `_HANDLERS`
  - [ ] 8.4 `fetch` 输出：每个指标一行（成功/跳过原因/降级层级），末尾汇总 `written`、`changed`、`failed`
  - [ ] 8.5 退出码约定与仓库一致：0 成功（含部分指标陈旧）、2 外部不可达、3 解析失败、6 写盘/渲染失败
  - 验收：`python3 -m gaj macro fetch --group ict`、`... render`、`python3 -m gaj agent macro status` 三条命令均正常；`-h` 有完整说明

- [ ] Task 9: 历史回填（一次性，可拆多次跑）
  - [ ] 9.1 脚本化回溯**近 24 个月**（2024-11 起）的月度失业率与季度 GDP 分行业；用 Task 3.6 的文章定位器翻列表页
  - [ ] 9.2 每次运行限制请求数（如 12 个页面）避免长时间联网；失败的下次补
  - [ ] 9.3 更早期（<2024）不强求：写明"可用 `gaj macro import` 手工补"，不要为补齐历史写更多脆弱解析
  - [ ] 9.4 回填完成后 `gaj macro status` 应显示月度指标无缺口（如有缺口列出期次）
  - 验收：`observations.jsonl` 中 `unemp_national` ≥ 20 个期次、`ict_national` ≥ 8 个季度

- [ ] Task 10: 口径档案种子数据（`revisions` 初始化）
  - [ ] 10.1 写入三条已确证变更（2018-04 / 2021 / 2023-08→2024-01），`official_reason` 用**原文摘录**，不得改写转述
  - [ ] 10.2 第三条补 `technical_evidence`：2023 年 16–24 岁城镇人口中在校生占比六成多（统计局口径调整说明）；新增 25–29 岁组
  - [ ] 10.3 `speculation` 字段留空或写"暂无"，**不得把同期背景当原因**
  - [ ] 10.4 提供 `gaj macro revise add` 交互式模板（六字段逐项提示），方便以后补
  - 验收：`gaj macro revise list` 输出三条；看板时间轴显示且 `speculation` 与事实视觉可分

- [ ] Task 11: 测试（`tests/test_macro_*.py`，不联网）
  - [ ] 11.1 `test_macro_store.py`：upsert 幂等、值变更留痕、原子写、raw 存档不覆盖
  - [ ] 11.2 `test_macro_parse.py`：用**冻结的 HTML 夹具**测两个解析器（把已抓的 2026-10 综合稿、2026Q3 GDP 稿裁剪后存 `tests/fixtures/macro/`）
  - [ ] 11.3 `test_macro_indicators.py`：降级链顺序、period 归一化与排序、unavailable 指标不发请求
  - [ ] 11.4 `test_macro_render.py`：渲染产物含关键文本、无 `http://`/`https://` 外链、空数据不抛异常
  - [ ] 11.5 全量 `python3 -m pytest tests/ -q` 保持全绿（既有 57 项 + 新增）
  - 验收：pytest 全绿；渲染快照测试能抓住"引入外链"这类回归

- [ ] Task 12: 文档与台账（按仓库红线）
  - [ ] 12.1 `AGENT.md`：新增"宏观就业数据看板"场景小节（三条命令 + WAF 手动处理说明 + 超时预算：fetch 单次 < 90s）
  - [ ] 12.2 `docs/macro-board.md`：设计说明（指标来源表、降级链语义、口径档案六字段、已知不可得项）
  - [ ] 12.3 `BOARD.md` + `CHANGELOG.md`：按既有惯例补条目
  - [ ] 12.4 spec 完成后按红线从 `.trae/specs/` 归入 `docs/`（本 spec 与 tasks/checklist）
  - 验收：文档链接可点、AGENT.md 的超时表与实际行为一致

# Task Dependencies

- Task 1 → Task 2 → Task 3（解析器依赖存储与路由）
- Task 2 → Task 5 / Task 6（CDP 与手工录入都写同一台账，可与 Task 3 并行）
- Task 3 / Task 4 / Task 5 / Task 6 → Task 7（渲染依赖可读数据）
- Task 7 → Task 8（CLI 调渲染）
- Task 3 → Task 9（回填复用文章定位器）
- Task 2 → Task 10（档案写入依赖存储）
- Task 7 / Task 8 → Task 11（测试覆盖真实接口形态）
- Task 8 → Task 12（文档描述最终命令）

# 范围外（明确不做）

- 不做定时任务：月度/季度数据配 cron 无意义，手工 `fetch` 即可
- 不做 web 页面路由（`gaj/web/routes/macro.py`）：单文件 HTML 足够，需要时另开 spec
- 不做对外内容/小红书素材：用户明确无此需求
- 不引入 SQLite 表、不引入 pandas/akshare/图表库
- 不改动 `data/` 任何既有数据结构，不触发数据兼容红线的迁移/冷备流程
