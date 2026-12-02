"""单文件 HTML 看板 —— 内联样式 + 内联 SVG, 零外链。

四区:
  1. 当前值卡片 (含"本期用的层级"徽标)
  2. 主题趋势图 (不同 tier 分段, 不连成误导线)
  3. 口径变更时间轴 (事实与 speculation 分区)
  4. 数据新鲜度表 (超过 1.5 倍频率标黄)
"""

from __future__ import annotations

import html
import re
from datetime import date

from .indicators import (
    FREQ_LABELS,
    GROUPS,
    GROUP_CHAINS,
    INDICATORS,
    TIER_LABELS,
    age_days,
    get_indicator,
    period_label,
    period_sort_key,
    pick_primary,
    stale_threshold_days,
)
from .derived import DERIVED, DERIVED_FAMILIES, compute_derived
from .judgment import JudgmentRow, build_judgment
from .scenario import GROUP_NOTES, SCENARIO_NAME
from .store import MacroStore

MAX_POINTS = 240
PALETTE = ("#2f6f4f", "#3b6ea5", "#b07d2b", "#8a5a9e", "#a34a4a", "#4b7f8c")

TIER_CLASS = {3: "tier-city", 2: "tier-prov", 1: "tier-nation"}

FAILURE_TEXT = {
    "waf_blocked": "WAF 拦截，需在已开的 Chrome 手动验证后重跑",
    "chrome_not_ready": "Chrome 调试端口未就绪（先跑 setup-chrome）",
    "parse_failed": "页面已存档，但规则未匹配上",
    "unreachable": "网络不可达",
    "cdp_failed": "CDP 连接不可用",
    "not_found": "未找到对应期次的文章",
    "no_data": "本地样本不足",
    "internal": "程序内部错误",
}


def _failure_reason(code: str | None) -> str:
    if code and code in FAILURE_TEXT:
        return FAILURE_TEXT[code]
    return "采集失败，详见 data/macro/fetch_log.jsonl"


_URL_RE = re.compile(r"https?://\S+")


def _esc(value) -> str:
    """转义并抹掉 URL —— 看板必须零外链, 失败信息里也可能带地址。"""
    text = _URL_RE.sub("（链接已省略）", str(value))
    return html.escape(text, quote=True)


def _fmt(value) -> str:
    number = float(value)
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:.1f}"


def _fmt_axis(value) -> str:
    """坐标轴数字：上万按"万"压缩，千位取整，避免长数字被左边距裁掉。"""
    number = float(value)
    if abs(number) >= 10000:
        return f"{number / 10000:.1f}万"
    if abs(number) >= 1000:
        return f"{number:,.0f}"
    return _fmt(number)


def _tier_badge(tier: int | None) -> str:
    if not tier:
        return '<span class="badge tier-none">—</span>'
    return f'<span class="badge {TIER_CLASS.get(tier, "tier-none")}">{TIER_LABELS.get(tier, "?")}</span>'


def _latest_observation(rows: list[dict]) -> dict | None:
    return rows[-1] if rows else None


# ---------------------------------------------------------------- 图表


def _fmt_point(value, meta: dict | None) -> str:
    """点值展示: 派生序列按各自小数位, 其余沿用 _fmt。"""
    if meta and meta.get("decimals") is not None:
        return f"{float(value):.{int(meta['decimals'])}f}"
    return _fmt(value)


def _line_chart(
    group: str,
    series: list[tuple],
    revisions: list[dict],
    *,
    title: str | None = None,
    unit_suffix: str = "",
    axis_digits: int | None = None,
    revision_ids: set[str] | None = None,
    show_latest: bool = False,
) -> str:
    """折线图。series 每项为 (key, rows) 或 (key, rows, meta)。

    meta 可选, 用于派生序列: {name, short, unit, decimals}。
    默认参数保证现有 6 个分组图的输出逐字节不变。
    """
    normalized: list[tuple[str, list[dict], dict | None]] = []
    for item in series:
        key, rows = item[0], item[1]
        meta = item[2] if len(item) > 2 else None
        if rows:
            normalized.append((key, rows[-MAX_POINTS:], meta))
    series = normalized
    if not series:
        return '<div class="empty">暂无数据（跑一次 python3 -m gaj.macro fetch 或 import 后重渲染）</div>'

    periods = sorted(
        {row["period"] for _, rows, _ in series for row in rows},
        key=period_sort_key,
    )
    periods = periods[-MAX_POINTS:]
    x_index = {p: i for i, p in enumerate(periods)}
    values = [float(row["value"]) for _, rows, _ in series for row in rows]
    low = min(values)
    high = max(values)
    if abs(high - low) < 1e-9:
        low, high = low * 0.9, high * 1.1 + 0.1
    else:
        pad = (high - low) * 0.18
        low, high = low - pad, high + pad

    width, height = 780, 250
    left, right, top, bottom = 48, 18, 28, 34
    plot_w = width - left - right
    plot_h = height - top - bottom
    count = max(1, len(periods) - 1)

    def x_of(period: str) -> float:
        return left + plot_w * x_index[period] / count

    def y_of(value: float) -> float:
        return top + plot_h * (1 - (float(value) - low) / (high - low))

    chart_title = title if title is not None else GROUPS[group]

    def _axis_label(value: float) -> str:
        if axis_digits is not None:
            return f"{value:.{int(axis_digits)}f}{unit_suffix}"
        return _fmt_axis(value) + unit_suffix

    parts = [
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{_esc(chart_title)}趋势图">',
        '<g class="grid">',
    ]
    for step in range(5):
        value = low + (high - low) * step / 4
        y = y_of(value)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" />'
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{_axis_label(value)}</text>'
        )
    parts.append("</g>")

    # 口径变更竖线 (只画影响本组指标的变更, 且落在时间窗内)
    if revision_ids is None:
        group_ids = {i.id for i in INDICATORS.values() if i.group == group}
    else:
        group_ids = set(revision_ids)
    revision_labels = []
    for revision in revisions:
        if not (set(revision.get("indicator_ids") or []) & group_ids):
            continue
        try:
            key = period_sort_key(str(revision.get("effective_period") or ""))
        except ValueError:
            continue
        if key < period_sort_key(periods[0]) or key > period_sort_key(periods[-1]):
            continue
        match = next((p for p in periods if period_sort_key(p) >= key), None)
        if match is None:
            continue
        x = x_of(match)
        revision_labels.append(period_label(str(revision.get("effective_period"))))
        parts.append(
            f'<line class="revision" x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{height - bottom}" />'
            f'<text class="rev-num" x="{x + 3:.1f}" y="{top + 10}">口径变更</text>'
        )

    for index, (key, rows, meta) in enumerate(series):
        color = PALETTE[index % len(PALETTE)]
        indicator = get_indicator(key)
        display_name = (
            (meta or {}).get("name") or (indicator.name if indicator else key)
        )
        point_unit = (meta or {}).get("unit") or ""
        points = [(x_of(row["period"]), y_of(row["value"]), row) for row in rows if row["period"] in x_index]
        # 按 tier 分段; 同一段内才连线
        segment: list[tuple[float, float, dict]] = []
        segments: list[list[tuple[float, float, dict]]] = []
        last_tier = None
        for point in points:
            tier = point[2].get("tier_used")
            if last_tier is not None and tier != last_tier:
                segments.append(segment)
                segment = []
            segment.append(point)
            last_tier = tier
        if segment:
            segments.append(segment)

        for seg in segments:
            if len(seg) >= 2:
                coords = " ".join(f"{x:.1f},{y:.1f}" for x, y, _ in seg)
                parts.append(
                    f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{coords}" />'
                )
            for x, y, row in seg:
                tip = (
                    f"{display_name} "
                    f"{period_label(row['period'])}: "
                    f"{_fmt_point(row['value'], meta)}{point_unit or row.get('unit') or ''}"
                )
                if row.get("tier_used") is not None:
                    tip += f"（{TIER_LABELS.get(row.get('tier_used'), '?')}）"
                parts.append(
                    f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="{color}">'
                    f"<title>{_esc(tip)}</title></circle>"
                )

    # X 轴标签 (最多 8 个; 末尾标签过近时替换掉前一个, 避免重叠)
    tick_every = max(1, len(periods) // 8)
    tick_indices = list(range(0, len(periods), tick_every))
    last_index = len(periods) - 1
    if tick_indices[-1] != last_index:
        if last_index - tick_indices[-1] < max(2, tick_every // 2):
            tick_indices[-1] = last_index
        else:
            tick_indices.append(last_index)
    for i in tick_indices:
        period = periods[i]
        anchor = "start" if i == 0 else ("end" if i == last_index else "middle")
        parts.append(
            f'<text class="x-label" x="{x_of(period):.1f}" y="{height - 12}" '
            f'text-anchor="{anchor}">{_esc(period_label(period))}</text>'
        )
    parts.append("</svg>")

    legend = ['<div class="legend">']
    for index, (key, rows, meta) in enumerate(series):
        indicator = get_indicator(key)
        color = PALETTE[index % len(PALETTE)]
        if meta is not None:
            label = _esc(meta.get("short") or meta.get("name") or key)
            badge = ""
            latest = ""
            if show_latest and rows:
                last = rows[-1]
                latest = (
                    f'<span class="legend-latest">最新 '
                    f'{_fmt_point(last["value"], meta)}{_esc(meta.get("unit") or "")}'
                    f'（{_esc(period_label(last["period"]))}）</span>'
                )
        else:
            label = _esc(indicator.short or indicator.name) if indicator else _esc(key)
            badge = _tier_badge(indicator.tier if indicator else None)
            latest = ""
        legend.append(
            f'<span class="legend-item"><i style="background:{color}"></i>'
            f"{label}{badge}{latest}</span>"
        )
    legend.append("</div>")

    hint = ""
    if sum(len(rows) for _, rows, _ in series) <= 1:
        hint = '<div class="hint">仅 1 期数据，暂无法成线；继续采集或 import 后自动连线。</div>'
    if revision_labels:
        hint += (
            '<div class="hint warn">红虚线为口径变更（'
            + "、".join(revision_labels)
            + "），跨线比较需谨慎，详见下方时间轴。</div>"
        )
    return "".join(parts) + "".join(legend) + hint


def _derived_charts(derived_obs: dict[str, list[dict]]) -> str:
    """按 family 出图; 断头序列 (solo) 单独一图, 避免"看起来还在更新"。"""
    blocks: list[str] = []

    def render_card(card_title: str, specs: list) -> str:
        series = [
            (
                spec.id,
                derived_obs.get(spec.id) or [],
                {
                    "name": spec.name,
                    "short": spec.short,
                    "unit": spec.suffix,
                    "decimals": spec.decimals,
                },
            )
            for spec in specs
        ]
        has_data = any(rows for _, rows, _ in series)
        if not has_data:
            chart = (
                '<div class="empty">样本不足：两侧输入指标尚无同期观测值</div>'
            )
        else:
            chart = _line_chart(
                specs[0].family,
                series,
                [],
                title=card_title,
                unit_suffix=specs[0].suffix,
                axis_digits=specs[0].decimals,
                revision_ids=set(),
                show_latest=True,
            )
        note = " ".join(spec.note for spec in specs)
        return (
            f'<div class="chart"><h3>{_esc(card_title)}</h3>{chart}'
            f'<p class="chart-note">{_esc(note)}</p></div>'
        )

    for family, label in DERIVED_FAMILIES.items():
        specs = [spec for spec in DERIVED.values() if spec.family == family]
        shared = [spec for spec in specs if not spec.solo]
        if shared:
            blocks.append(render_card(label, shared))
        for spec in specs:
            if spec.solo:
                blocks.append(render_card(f"{label}：{spec.short}", [spec]))
    return "".join(blocks)


_VERDICT_CLASS = {
    "good": "verdict",
    "flat": "verdict muted",
    "warn": "verdict warn",
    "none": "verdict muted",
}
_SUFF_TEXT = {"ok": "充分", "weak": "偏弱", "insufficient": "不足"}
_SUFF_CLASS = {"ok": "suff", "weak": "suff weak", "insufficient": "suff bad"}


def _judgment_block(rows: list[JudgmentRow]) -> str:
    items = []
    for row in rows:
        evidence = row.evidence
        reasons = "；".join(row.reasons)
        items.append(
            '<div class="judgment-row">'
            f'<span class="judge-dim">{_esc(row.label)}</span>'
            f'<span class="{_VERDICT_CLASS.get(row.verdict_level, "verdict muted")}">'
            f"{_esc(row.verdict)}</span>"
            f'<span class="judge-ev">{_esc(evidence)}</span>'
            f'<span class="{_SUFF_CLASS.get(row.sufficiency, "suff")}">'
            f"{_esc(_SUFF_TEXT.get(row.sufficiency, row.sufficiency))}</span>"
            f'<span class="judge-reason">{_esc(reasons)}</span>'
            "</div>"
        )
    return '<div class="judgment">' + "".join(items) + "</div>"


# ---------------------------------------------------------------- 区块


def _cards(obs: dict[str, list[dict]]) -> str:
    blocks = []
    for group, label in GROUPS.items():
        indicator_id, row = pick_primary(group, obs)
        if indicator_id is None or row is None:
            blocks.append(
                f'<article class="card"><h3>{_esc(label)}</h3>'
                '<div class="empty">暂无数据</div>'
                '<p class="card-note">跑一次 python3 -m gaj.macro fetch，或 import 手工补录</p></article>'
            )
            continue
        indicator = get_indicator(indicator_id)
        extra = row.get("extra") or {}
        extra_html = ""
        if extra.get("absolute"):
            extra_html = (
                f'<span class="card-extra">绝对额 {_fmt(extra["absolute"])}'
                f'{_esc(extra.get("absolute_unit") or "")}'
                f'（累计同比 {_fmt(extra["cumulative_yoy"])}%）</span>'
                if extra.get("cumulative_yoy") is not None
                else f'<span class="card-extra">绝对额 {_fmt(extra["absolute"])}{_esc(extra.get("absolute_unit") or "")}</span>'
            )
        elif extra.get("sample_size"):
            extra_html = f'<span class="card-extra">样本 {extra["sample_size"]} 条</span>'
        blocks.append(
            f'<article class="card">'
            f"<h3>{_esc(label)}</h3>"
            f'<div class="card-value">{_fmt(row["value"])}<small>{_esc(row.get("unit") or "")}</small></div>'
            f'<div class="card-meta">{_esc(period_label(row["period"]))} · {_tier_badge(row.get("tier_used"))}'
            f'<span class="card-ind">{_esc(indicator.name if indicator else indicator_id)}</span></div>'
            f"{extra_html}"
            f'<p class="card-note">{_esc((indicator.note if indicator else "") or "口径见趋势图图例")}</p>'
            f'<div class="card-foot">更新于 {_esc(str(row.get("last_fetched_at") or "")[:10])}</div>'
            f"</article>"
        )
    return "".join(blocks)


def _revisions(revisions: list[dict]) -> str:
    if not revisions:
        return '<div class="empty">暂无口径变更记录</div>'
    blocks = []
    for index, rev in enumerate(revisions, start=1):
        bridge = "有" if rev.get("has_bridge_data") else "无"
        blocks.append(
            '<article class="rev-card">'
            f'<header><span class="rev-index">{index}</span>'
            f'<strong>{_esc(period_label(str(rev.get("effective_period") or "")) if rev.get("effective_period") else "—")}</strong>'
            f'<span class="rev-ids">{_esc("、".join(rev.get("indicator_ids") or []))}</span></header>'
            '<dl>'
            f'<dt>变更前</dt><dd>{_esc(rev.get("definition_before") or "—")}</dd>'
            f'<dt>变更后</dt><dd>{_esc(rev.get("definition_after") or "—")}</dd>'
            f'<dt>官方理由（原文）</dt><dd>{_esc(rev.get("official_reason") or "—")}</dd>'
            f'<dt>技术旁证</dt><dd>{_esc(rev.get("technical_evidence") or "—")}</dd>'
            f'<dt>同期背景</dt><dd>{_esc(rev.get("context_evidence") or "—")}</dd>'
            f'<dt>新旧衔接数据</dt><dd>{bridge}</dd>'
            "</dl>"
            '<div class="speculation"><span class="spec-tag">推断（非官方）</span>'
            f'{_esc(rev.get("speculation") or "暂无")}</div>'
            "</article>"
        )
    return "".join(blocks)


def _freshness(obs: dict[str, list[dict]], store: MacroStore, today: date) -> str:
    rows = []
    for indicator in INDICATORS.values():
        indicator_obs = obs.get(indicator.id) or []
        last = _latest_observation(indicator_obs)
        if indicator.status == "unavailable":
            status, css = "不可得", "muted"
            last_period, age = "—", "—"
        elif not last:
            status = "手工" if indicator.source.get("kind") == "manual" else "无数据"
            css = "muted" if status == "手工" else "warn"
            last_period, age = "—", "—"
        else:
            days = age_days(last["period"], today)
            last_period = period_label(last["period"])
            age = f"{days} 天"
            if days > stale_threshold_days(indicator.frequency):
                status, css = "陈旧", "warn"
            else:
                status, css = "正常", "ok"
        failure = store.last_failure(indicator.id) if not last else None
        note = indicator.note or ""
        if failure and not last:
            note = _failure_reason(failure.get("code"))
        rows.append(
            "<tr>"
            f'<td><strong>{_esc(indicator.name)}</strong><br><span class="mono">{_esc(indicator.id)}</span></td>'
            f"<td>{_esc(GROUPS[indicator.group])}</td>"
            f"<td>{_esc(FREQ_LABELS.get(indicator.frequency, indicator.frequency))}</td>"
            f"<td>{_tier_badge(indicator.tier)}</td>"
            f"<td>{_esc(last_period)}</td>"
            f"<td>{_esc(age)}</td>"
            f'<td><span class="status {css}">{_esc(status)}</span></td>'
            f'<td class="note">{_esc(note)}</td>'
            "</tr>"
        )
    return (
        '<table class="fresh"><thead><tr><th>指标</th><th>主题</th><th>频率</th>'
        "<th>层级</th><th>最后成功期</th><th>距今天数</th><th>状态</th><th>说明</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


# ---------------------------------------------------------------- 入口


def render_board(store: MacroStore, today: date | None = None) -> str:
    today = today or date.today()
    all_obs = store.load_observations()
    obs: dict[str, list[dict]] = {}
    for row in all_obs:
        obs.setdefault(row["indicator_id"], []).append(row)
    for rows in obs.values():
        rows.sort(key=lambda r: period_sort_key(r["period"]))

    revisions = store.load_revisions()
    derived_obs = compute_derived(obs)
    judgment_html = _judgment_block(build_judgment(obs, derived_obs, today))
    derived_html = _derived_charts(derived_obs)
    cards = _cards(obs)
    charts = []
    for group, label in GROUPS.items():
        series = [(indicator_id, obs.get(indicator_id) or []) for indicator_id in GROUP_CHAINS[group]]
        charts.append(
            f'<section class="chart"><h3>{_esc(label)}</h3>'
            f'{_line_chart(group, series, revisions)}'
            f'<p class="chart-note">{_esc(GROUP_NOTES.get(group, ""))}</p></section>'
        )

    generated = today.isoformat()
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>就业宏观看板</title>
<style>
:root {{ color-scheme: light; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; padding: 24px 20px 48px; background: #f5f6f5; color: #1f2421;
  font: 14px/1.55 -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif; }}
.wrap {{ max-width: 1040px; margin: 0 auto; }}
h1 {{ font-size: 22px; margin: 0 0 4px; letter-spacing: .5px; }}
h2 {{ font-size: 15px; margin: 30px 0 10px; padding-bottom: 6px; border-bottom: 1px solid #d9dcd8; }}
h3 {{ font-size: 14px; margin: 0 0 10px; }}
.sub {{ color: #6b736d; font-size: 12px; }}
.cards {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 18px; }}
.card {{ background: #fff; border: 1px solid #e0e3df; border-radius: 10px; padding: 14px 16px; }}
.card-value {{ font-size: 30px; font-weight: 650; line-height: 1.1; margin: 4px 0 6px; }}
.card-value small {{ font-size: 13px; color: #6b736d; margin-left: 4px; font-weight: 400; }}
.card-meta {{ display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 12px; color: #454b47; }}
.card-ind {{ color: #6b736d; }}
.card-extra {{ display: block; font-size: 12px; color: #454b47; margin-top: 5px; }}
.card-note {{ font-size: 12px; color: #6b736d; margin: 8px 0 0; }}
.card-foot {{ font-size: 11px; color: #9aa29c; margin-top: 6px; }}
.badge {{ display: inline-block; font-size: 11px; line-height: 1.5; padding: 0 6px; border-radius: 9px;
  border: 1px solid transparent; }}
.tier-city {{ background: #e7f2ec; color: #2f6f4f; border-color: #c8e0d3; }}
.tier-prov {{ background: #fbf1e0; color: #8a5f18; border-color: #eed9b4; }}
.tier-nation {{ background: #e9f0f9; color: #2f5d8c; border-color: #cbdcf0; }}
.tier-none {{ background: #f0f1f0; color: #8b928c; border-color: #e0e3df; }}
.chart {{ background: #fff; border: 1px solid #e0e3df; border-radius: 10px; padding: 14px 16px 10px; margin-bottom: 12px; }}
.chart svg {{ width: 100%; height: auto; display: block; }}
.chart .grid line {{ stroke: #eef0ed; stroke-width: 1; }}
.chart .grid text, .x-label {{ fill: #8b928c; font-size: 10px; }}
.chart .revision {{ stroke: #a34a4a; stroke-width: 1.2; stroke-dasharray: 4 3; }}
.chart .rev-num {{ fill: #a34a4a; font-size: 9px; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 12px; margin-top: 4px; font-size: 12px; color: #454b47; }}
.legend-item {{ display: inline-flex; align-items: center; gap: 5px; }}
.legend-item i {{ width: 16px; height: 3px; border-radius: 2px; display: inline-block; }}
.hint {{ color: #8b928c; font-size: 11.5px; margin-top: 4px; }}
.hint.warn {{ color: #a34a4a; }}
.chart-note {{ color: #8b928c; font-size: 11.5px; margin: 7px 0 0; }}
.rev-card {{ background: #fff; border: 1px solid #e0e3df; border-left: 3px solid #3b6ea5; border-radius: 8px;
  padding: 12px 15px; margin-bottom: 10px; }}
.rev-card header {{ display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }}
.rev-index {{ background: #e9f0f9; color: #2f5d8c; border-radius: 4px; font-size: 11px; padding: 1px 6px; }}
.rev-ids {{ color: #8b928c; font-size: 11px; }}
.rev-card dl {{ display: grid; grid-template-columns: 106px 1fr; gap: 3px 10px; margin: 0; font-size: 12.5px; }}
.rev-card dt {{ color: #8b928c; }}
.rev-card dd {{ margin: 0; }}
.speculation {{ margin-top: 8px; background: #fdf6e8; border: 1px dashed #e3c88f; border-radius: 6px;
  padding: 6px 9px; font-size: 12.5px; color: #6b5528; }}
.spec-tag {{ display: inline-block; background: #f0d9a8; color: #6b4d13; font-size: 10.5px;
  border-radius: 3px; padding: 0 5px; margin-right: 6px; }}
.fresh {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e0e3df; border-radius: 8px;
  overflow: hidden; font-size: 12.5px; }}
.fresh th, .fresh td {{ text-align: left; padding: 7px 9px; border-bottom: 1px solid #eef0ed; vertical-align: top; }}
.fresh th {{ background: #f0f2ef; color: #565d57; font-weight: 600; }}
.fresh tr:last-child td {{ border-bottom: none; }}
.fresh .note {{ color: #8b928c; max-width: 320px; }}
.status {{ display: inline-block; border-radius: 9px; padding: 0 7px; font-size: 11px; }}
.status.ok {{ background: #e7f2ec; color: #2f6f4f; }}
.status.warn {{ background: #fdf0d5; color: #8a5f18; }}
.status.muted {{ background: #f0f1f0; color: #8b928c; }}
.judgment {{ display: grid; gap: 8px; margin: 6px 0 0; }}
.judgment-row {{ display: grid; grid-template-columns: 48px 132px 1fr auto; gap: 4px 10px; align-items: baseline;
  background: #fff; border: 1px solid #e0e3df; border-radius: 8px; padding: 9px 12px; font-size: 12.5px; }}
.judge-dim {{ font-weight: 650; color: #1f2421; }}
.verdict {{ display: inline-block; justify-self: start; border-radius: 9px; padding: 0 8px; font-size: 12px;
  font-weight: 600; background: #e7f2ec; color: #2f6f4f; border: 1px solid #c8e0d3; }}
.verdict.warn {{ background: #fbf1e0; color: #8a5f18; border-color: #eed9b4; }}
.verdict.muted {{ background: #f0f1f0; color: #8b928c; border-color: #e0e3df; }}
.judge-ev {{ color: #454b47; }}
.suff {{ display: inline-block; justify-self: end; border-radius: 9px; padding: 0 7px; font-size: 11px;
  background: #e7f2ec; color: #2f6f4f; }}
.suff.weak {{ background: #fbf1e0; color: #8a5f18; }}
.suff.bad {{ background: #f0f1f0; color: #8b928c; }}
.judge-reason {{ grid-column: 2 / -1; color: #8b928c; font-size: 11.5px; }}
.legend-latest {{ color: #8b928c; font-size: 11px; }}
.mono {{ color: #9aa29c; font-size: 10.5px; }}
.empty {{ color: #8b928c; font-size: 12px; padding: 12px 0; }}
footer {{ margin-top: 26px; color: #8b928c; font-size: 11.5px; border-top: 1px solid #e0e3df; padding-top: 10px; }}
@media (max-width: 760px) {{ .cards {{ grid-template-columns: 1fr; }}
  .judgment-row {{ grid-template-columns: 1fr auto; }}
  .judge-dim {{ grid-column: 1; }}
  .verdict {{ grid-column: 2; justify-self: end; }}
  .judge-ev {{ grid-column: 1 / -1; }}
  .suff {{ grid-column: 1; justify-self: start; }}
  .judge-reason {{ grid-column: 1 / -1; }} }}
</style>
</head>
<body>
<div class="wrap">
  <h1>就业宏观看板</h1>
  <div class="sub">生成于 {_esc(generated)} · {_esc(SCENARIO_NAME)}口径（实验性） · 数据在 data/macro/ · 单文件离线可看</div>

  <h2>当前判读（固定阈值规则，非官方口径）</h2>
  {judgment_html}

  <div class="cards">{cards}</div>

  <h2>趋势（不同层级不连线；红虚线为口径变更）</h2>
  {''.join(charts)}

  <h2>派生比率（由已有观测值计算，不入库）</h2>
  {derived_html}

  <h2>口径变更时间轴</h2>
  {_revisions(revisions)}

  <h2>数据新鲜度</h2>
  {_freshness(obs, store, today)}

  <footer>自采薪资为 BOSS 样本人群中位数，平台/官方报告为平均薪酬，二者口径不同，分色展示、不可直接比较。<br>判读基于固定阈值规则，非官方口径；数据不足时不输出结论。派生比率由已有观测值在渲染期计算，不写入台账。</footer>
</div>
</body>
</html>
"""
