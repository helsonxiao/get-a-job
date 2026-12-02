# Checklist

- [x] 派生比率为渲染期计算，`data/macro/observations.jsonl` 渲染前后逐字节不变（Task 1/6.2）。

- [x] 派生值不进 `groups` 缺口统计、不进新鲜度表、不写 `fetch_log`（Task 1/4）。

- [x] 6 条派生指标全部落地，单位正确：3 条「倍」、3 条「百分点」（Task 1.2）。

- [x] 同期对齐生效：任一侧缺该期则不出点，不插值、不带前值（Task 1.3）。

- [x] 单侧整体无数据时返回空、显示「样本不足」、不报错不阻塞（Task 1.3/6.5）。

- [x] `d_software_profit_employment_gap` 图注明确写「止于 2021-12」且不与仍更新序列同图（Task 1.5）。

- [x] `d_software_rev_profit_gap` 图注写明「正值 = 增收不增利」（Task 1.5）。

- [x] 派生 4 张图复用 `_line_chart`，未另写 SVG 生成器；派生图内不画口径变更竖线（Task 3.1/3.2）。

- [x] 图例含「最新 <值><单位>（<期次>）」（Task 3.2）。

- [x] 判读固定 3 行、顺序为 供需 → 价格 → 本地（Task 2.6）。

- [x] 供需判读按四项阈值表执行，多项命中取第一条，依据含实际数值与期次（Task 2.2）。

- [x] 价格判读 ±0.05 倍阈值生效；样本 <5 期时充分性降为「偏弱」并给原因（Task 2.3）。

- [x] **本地行恒为「数据不足」，且未用 31 城/全国数据代理结论**（核心约束，Task 2.4/6.3）。

- [x] 充分性三级（ok/weak/insufficient）由 `age_days` + `stale_threshold_days` 驱动，无硬编码天数（Task 2.5）。

- [x] 充分性「不足」时结论位不输出结论词，页脚含「非官方口径 / 数据不足不输出结论」说明（Task 3.3/3.6）。

- [x] 看板区序为：判读 → 卡片 → 趋势 → 派生比率 → 口径变更 → 新鲜度（Task 3.4）。

- [x] `_line_chart` 扩展后现有 6 个分组图渲染产物不变（回归，Task 3.1/6.6）。

- [x] `status` 新增 `derived` / `judgment` 顶层字段，现有字段与退出码不变（Task 4）。

- [x] `docs/macro-board.md` 已补「派生比率」「当前判读」「本地未接入」三处（Task 5）。

- [x] 采集侧零改动：`indicators.py` / `store.py` / `sources/` / `seed.py` 均未修改（Out of Scope 遵守）。

- [x] `python3 -m pytest tests/ -q` 全绿（Task 6.7）。

- [x] 真机 `board.html` 抽检：溢价约 1.9 倍、剪刀差约 6.8pp、城市差 2026-10 约 0.0pp（Task 6.8）。
