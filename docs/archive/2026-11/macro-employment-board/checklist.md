# Checklist

> **实施结果（2026-11-29，已完成并归档）**：下方清单除 4 处按实测偏差外全部落地，
> 验收证据见 `docs/macro-board.md`「实测基线」与 BOARD.md 2026-11-29 条目。
>
> **产品面最终决定**：不进入 `gaj` 主命令 / Web 工作台 / `gaj agent` 接口，
> 以实验性独立指令 `python3 -m gaj.macro` 单独运行；数据只落 `data/macro/`（已 gitignore）。
>
> 偏差（均为数据现实，不是未完成）：
> 1. tasks 4.3/4.4（无锡年度工资、调查队季度收支）不在冻结的 11 个指标内 → 未实现；
> 2. 江苏月度源实测为 JS 查询平台，`unemp_jiangsu`/`ict_jiangsu` 降级为手工录入；
> 3. `salary_wuxi_self` 新增 `source_kind=local`（spec 原枚举只有 http/cdp/manual）；
> 4. `ict_national` 单值取当季同比，绝对额 17187 亿存 `extra`。
>
> 另：统计局 1—2 月合并发布，月度缺口计算剔除 `YYYY-01`；12 月数据按次年 1 月年度综述识别。
> 测试 84 passed（57 既有 + 27 新增），解析器全部用离线冻结夹具。

## 结构与边界

- [ ] `gaj/macro/` 全部为新增文件；`gaj/store/`、`gaj/scraper/`、`boss_scraper/`、`gaj/web/` 零改动（`git diff --stat` 可验证）
- [ ] `gaj/cli.py`、`gaj/agent/cli.py` 仅新增 `macro` 子命令注册，未改动既有子命令行为
- [ ] 删除 `gaj/macro/` 与 `data/macro/` 后可完全回滚，不影响既有采集/打分/报告
- [ ] 未写入任何 SQLite 表；台账为 `data/macro/*.jsonl`
- [ ] 未引入新的第三方依赖（`requirements.txt` 无变更）

## 指标与降级链

- [ ] 三组共 11 个指标定义齐全，`unemp_wuxi` / `ict_wuxi` 标记 `unavailable` 并注明"市级不单独发布"（依据：江苏调查总队表述）
- [ ] `fetch --group unemployment` 时 `unemp_wuxi` **不发任何请求**（日志可见"skipped: unavailable"）
- [ ] 降级链按 tier 降序尝试，取第一个有效值；`fetch_log` 记录 `tier_used`
- [ ] 三级全失败时不抛异常、退出码 0（除外部不可达），看板仍可渲染

## 台账正确性

- [ ] 同键同值重采：行数不变、`first_fetched_at` 保持、`last_fetched_at` 更新
- [ ] 同键值变更：观测值更新 + `fetch_log` 出现 `value_changed`（含旧值/新值/时间）
- [ ] period 全部为 `YYYY-MM` / `YYYY-Qn` / `YYYY` 规范格式，无中文期次混入
- [ ] 每次抓取均落原始页存档，观测值 `raw_path` 可打开且内容与解析结果一致
- [ ] 写入为原子操作（中途 kill 不产生半截文件，重跑可恢复）

## 采集器

- [ ] 统计局月度综合稿解析正确：`unemp_national=5.2`（2026-10）、`unemp_31cities=5.2`
- [ ] 季度 GDP 表解析正确：`ict_national` 2026Q3 绝对额 17187 亿、同比 9.8%
- [ ] 江苏源请求带 `Referer: http://www.jiangsu.gov.cn/`，无 Referer 时不冒烟失败（明确报 403 而非静默空值）
- [ ] CDP 采集在 Chrome 未启动时给出 `python3 -m gaj setup-chrome` 提示，不抛栈
- [ ] WAF 拦截时输出"在已开 Chrome 中手动处理后重跑"的提示，**且不自动重试**
- [ ] 解析规则失效时报错含 `raw_path`，可离线复现与修规则

## 渲染

- [ ] `board.html` 单文件，断网打开完全正常；全文无 `http://` / `https://` 外链（测试断言）
- [ ] 四区齐备：当前值卡片 / 趋势图 / 口径时间轴 / 新鲜度表
- [ ] 当前值卡片显示"当前层级（市/省/全国）"，不让人误以为是同一口径
- [ ] 不同 tier 的数据点分段绘制，不连成一条误导性的线
- [ ] 口径变更点有竖虚线 + 编号，与时间轴对应
- [ ] `speculation` 与官方事实在视觉上明显区分（有"推断"标识）
- [ ] 空数据指标显示空态文案，渲染不报错
- [ ] 自采薪资（中位数）与平台/官方薪资（平均数）分色且显式标注口径，未合并

## CLI

- [ ] `python3 -m gaj macro fetch / render / status / import / revise list` 全部可用
- [ ] `python3 -m gaj agent macro status` 返回合法 JSON 信封，字段含 `ok`、`data`
- [ ] `gaj macro -h` 与各子命令 `-h` 说明完整（参数、单位、降级语义）
- [ ] 退出码符合约定：0 / 2 / 3 / 6 各能复现一次

## 历史回填与口径档案

- [ ] `unemp_national` ≥ 20 个期次、`ict_national` ≥ 8 个季度
- [ ] `gaj macro status` 列出数据缺口（如有），无缺口时明确显示"无缺口"
- [ ] `revisions.jsonl` 三条种子数据齐全，`official_reason` 为原文摘录而非转述
- [ ] `speculation` 字段未被用来存放同期背景（事实/推断未混淆）

## 测试与文档

- [ ] 新增 `tests/test_macro_{store,parse,indicators,render}.py` 全部通过
- [ ] 解析器测试使用**本地冻结 HTML 夹具**，不联网
- [ ] `python3 -m pytest tests/ -q` 全量绿（既有 57 项 + 新增）
- [ ] `AGENT.md` 新增场景小节，超时预算与实测一致（fetch < 90s）
- [ ] `docs/macro-board.md` 落地，含"已知不可得项"（无锡失业率、分年龄组需 CDP/手工）
- [ ] `BOARD.md`、`CHANGELOG.md` 已按惯例补条目
- [ ] spec 完成后由 `.trae/specs/` 归入 `docs/`（遵守 AGENT.md 文档红线）
