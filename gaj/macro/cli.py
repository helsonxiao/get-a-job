"""实验性独立指令 —— 就业宏观数据台账与看板的命令行入口。

刻意不挂进 `gaj` 主命令与 `gaj agent` 工作台，单独运行:
    python3 -m gaj.macro <fetch|render|status|import|revise|backfill>

数据只写 data/macro/（data/ 已 gitignore），不影响其它用户。
run_json() 保留给将来的实验脚本复用，不属于 agent 公开契约。

退出码: 0 成功(含部分指标陈旧/跳过) / 2 外部不可达 / 3 解析失败 / 6 写盘或渲染失败
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from .indicators import (
    GROUPS,
    GROUP_CHAINS,
    INDICATORS,
    age_days,
    expected_periods,
    get_indicator,
    normalize_period,
    period_label,
    period_sort_key,
    pick_primary,
    recent_periods,
    stale_threshold_days,
)
from .seed import ensure_seed_revisions
from .store import MacroStore
from . import render as board_render
from .derived import DERIVED, compute_derived
from .judgment import build_judgment
from .sources import fetch_group, fetch_one, fetch_indicator

EXIT_OK = 0
EXIT_UNREACHABLE = 2
EXIT_PARSE = 3
EXIT_WRITE = 6


# ---------------------------------------------------------------- 参数


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m gaj.macro",
        description="就业宏观数据台账与单文件看板（只读公开统计口径）",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    p = sub.add_parser("fetch", help="采集，按 tier 降级链落库")
    p.add_argument("--group", choices=list(GROUPS), help="只采集一个主题")
    p.add_argument("--indicator", help="只采集一个指标 id")
    p.add_argument("--period", help="指定期次（YYYY-MM / YYYY-Qn / YYYY）")

    p = sub.add_parser("backfill", help="按最近 N 期回填历史（复用文章定位器）")
    p.add_argument("--months", type=int, default=24, help="回填期数（月度=月，季度=季，默认 24）")
    p.add_argument("--max-articles", type=int, default=12,
                   help="本次最多处理多少期，避免长联网（默认 12；0=不限）")
    p.add_argument("--since", help="最早回填到哪一期（如 2018-01 / 2022-Q1）")
    p.add_argument("--group", choices=["unemployment", "industry"], help="只回填一个主题")

    p = sub.add_parser("render", help="渲染单文件看板")
    p.add_argument("-o", "--out", help="输出路径（默认 data/macro/board.html）")

    sub.add_parser("status", help="各指标最后成功期、新鲜度、缺口与最近失败原因")

    p = sub.add_parser("import", help="手工录入 JSON / CSV")
    p.add_argument("file", help="文件路径（indicator_id, period, value[, note]）")

    p_rev = sub.add_parser("revise", help="口径变更档案：list / add")
    rev_sub = p_rev.add_subparsers(dest="revise_action", required=True)
    rev_sub.add_parser("list", help="列出口径变更档案")
    p_add = rev_sub.add_parser("add", help="追加一条口径变更（六字段 + speculation）")
    p_add.add_argument("--interactive", action="store_true", help="缺字段时逐项提示输入")
    p_add.add_argument("--period", help="生效期次，如 2024-01")
    p_add.add_argument("--indicators", help="受影响指标 id，逗号分隔")
    p_add.add_argument("--before", default="", help="变更前定义")
    p_add.add_argument("--after", default="", help="变更后定义")
    p_add.add_argument("--official-reason", default="", help="官方理由原文摘录")
    p_add.add_argument("--technical", default="", help="技术旁证")
    p_add.add_argument("--context", default="", help="同期背景")
    p_add.add_argument("--bridge", action="store_true", help="有新旧衔接数据")
    p_add.add_argument("--speculation", default="暂无", help="非官方推断（与事实隔离）")

    return parser


# ---------------------------------------------------------------- 执行


def _fetch(args, store: MacroStore) -> tuple[int, dict]:
    if args.indicator and args.group:
        return EXIT_OK, {
            "ok": False,
            "action": "fetch",
            "error": {"code": "usage", "message": "--indicator 与 --group 只能二选一"},
        }

    if args.indicator:
        if get_indicator(args.indicator) is None:
            return EXIT_OK, {
                "ok": False,
                "action": "fetch",
                "error": {"code": "usage", "message": f"未知指标: {args.indicator}"},
            }
        try:
            result = fetch_one(store, args.indicator, args.period)
        except ValueError as exc:
            return EXIT_OK, {
                "ok": False,
                "action": "fetch",
                "error": {"code": "usage", "message": str(exc)},
            }
        groups = [
            {
                "group": result["group"],
                "group_label": GROUPS[result["group"]],
                "tier_used": result["tier_used"],
                "tier_indicator": result["tier_indicator"],
                "written": result["written"],
                "added": result["added"],
                "updated": result["updated"],
                "changed": result["changed"],
                "failed": result["failed"],
                "skipped": result["skipped"],
                "results": result["results"],
            }
        ]
    else:
        group_keys = [args.group] if args.group else list(GROUPS)
        groups = [fetch_group(store, key, args.period) for key in group_keys]

    failed_codes = {
        f.get("code") for g in groups for f in (g.get("failed") or [])
    }
    tier_used_any = any(g.get("tier_used") for g in groups)
    if failed_codes & {"parse_failed"}:
        code = EXIT_PARSE
    elif failed_codes & {"unreachable", "waf_blocked", "chrome_not_ready"} and not tier_used_any:
        code = EXIT_UNREACHABLE
    else:
        code = EXIT_OK

    return code, {
        "ok": True,
        "exit_code": code,
        "action": "fetch",
        "groups": groups,
        "written": sum(g.get("written", 0) for g in groups),
        "added": sum(g.get("added", 0) for g in groups),
        "updated": sum(g.get("updated", 0) for g in groups),
        "changed": sum(len(g.get("changed") or []) for g in groups),
    }


def _backfill(args, store: MacroStore) -> tuple[int, dict]:
    groups = [args.group] if args.group else ["unemployment", "industry"]
    cache: dict = {}
    summary = []
    for group in groups:
        indicators = [
            get_indicator(i)
            for i in GROUP_CHAINS[group]
            if (get_indicator(i).source or {}).get("kind") == "http"
        ]
        if not indicators:
            continue
        frequency = indicators[0].frequency
        expected = expected_periods(frequency, args.months)
        if args.since:
            since_key = period_sort_key(normalize_period(args.since))
            expected = [p for p in expected if period_sort_key(p) >= since_key]
        missing = []
        for p in expected:
            for ind in indicators:
                if ind.available_since and period_sort_key(p) < period_sort_key(ind.available_since):
                    continue
                if ind.available_until and period_sort_key(p) > period_sort_key(ind.available_until):
                    continue
                if p not in set(store.periods(ind.id)):
                    missing.append(p)
                    break
        selected = list(reversed(missing))
        if args.max_articles and args.max_articles > 0:
            selected = selected[: args.max_articles]
        group_written = 0
        failures = []
        for period in selected:
            for ind in indicators:
                if ind.available_since and period_sort_key(period) < period_sort_key(ind.available_since):
                    continue
                if ind.available_until and period_sort_key(period) > period_sort_key(ind.available_until):
                    continue
                result = fetch_indicator(store, ind, period, cache)
                if not result.ok:
                    if result.code not in ("unavailable", "manual_only", "not_published"):
                        failures.append(
                            {"period": period, "indicator_id": ind.id, "code": result.code, "error": result.error}
                        )
                        store.append_fetch_log(
                            "fetch_failed",
                            indicator_id=ind.id,
                            period=period,
                            code=result.code,
                            error=result.error,
                            raw_path=result.raw_path or None,
                            backfill=True,
                        )
                    continue
                upsert = store.upsert_observations(result.rows)
                group_written += upsert["written"]
                for change in upsert["changed"]:
                    store.append_fetch_log("value_changed", **change)
                store.append_fetch_log(
                    "fetch_ok",
                    indicator_id=ind.id,
                    period=result.period,
                    tier_used=ind.tier,
                    raw_path=result.raw_path or None,
                    backfill=True,
                )
        summary.append(
            {
                "group": group,
                "group_label": GROUPS[group],
                "missing": len(missing),
                "since": args.since or None,
                "attempted_periods": selected,
                "written": group_written,
                "failed": failures,
            }
        )

    failed_codes = {f["code"] for g in summary for f in g["failed"]}
    if "parse_failed" in failed_codes:
        code = EXIT_PARSE
    elif "unreachable" in failed_codes and not any(g["written"] for g in summary):
        code = EXIT_UNREACHABLE
    else:
        code = EXIT_OK
    return code, {"ok": True, "exit_code": code, "action": "backfill", "groups": summary}


def _render(args, store: MacroStore) -> tuple[int, dict]:
    try:
        html_text = board_render.render_board(store)
        if args.out:
            out = Path(args.out).expanduser()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(html_text, encoding="utf-8")
        else:
            out = store.write_board(html_text)
    except Exception as exc:
        return EXIT_WRITE, {
            "ok": False,
            "action": "render",
            "error": {"code": "render_failed", "message": f"{type(exc).__name__}: {exc}"},
        }
    return EXIT_OK, {
        "ok": True,
        "action": "render",
        "path": str(out),
        "bytes": len(html_text.encode("utf-8")),
    }


def _status(args, store: MacroStore) -> tuple[int, dict]:
    obs: dict[str, list[dict]] = {}
    for row in store.load_observations():
        obs.setdefault(row["indicator_id"], []).append(row)

    groups = []
    for group, label in GROUPS.items():
        picked_id, picked_row = pick_primary(group, obs)
        indicator = get_indicator(picked_id) if picked_id else None
        groups.append(
            {
                "group": group,
                "group_label": label,
                "tier_used": picked_row.get("tier_used") if picked_row else None,
                "tier_indicator": picked_id,
                "indicator": indicator.name if indicator else None,
                "period": picked_row.get("period") if picked_row else None,
                "value": picked_row.get("value") if picked_row else None,
                "unit": picked_row.get("unit") if picked_row else None,
            }
        )

    indicators_out = []
    gaps: dict[str, list[str]] = {}
    for indicator in INDICATORS.values():
        rows = store.load_observations(indicator.id)
        last = rows[-1] if rows else None
        days = age_days(last["period"]) if last else None
        stale = bool(days is not None and days > stale_threshold_days(indicator.frequency))
        failure = store.last_failure(indicator.id)
        indicators_out.append(
            {
                "indicator_id": indicator.id,
                "name": indicator.name,
                "group": indicator.group,
                "tier": indicator.tier,
                "frequency": indicator.frequency,
                "status": indicator.status,
                "last_period": last["period"] if last else None,
                "last_value": last["value"] if last else None,
                "age_days": days,
                "stale": stale,
                "last_failure": (
                    {"code": failure.get("code"), "error": failure.get("error")}
                    if failure
                    else None
                ),
            }
        )
        if (indicator.source or {}).get("kind") == "http":
            # 长视图：月度看 10 年、季度看 10 年，且不早于该源的可回溯起点
            if indicator.frequency == "monthly":
                parser = (indicator.source or {}).get("parser", "")
                if parser.startswith("sdds_"):
                    expected = recent_periods("monthly", 120)
                else:
                    expected = expected_periods("monthly", 120)
            else:
                expected = expected_periods(indicator.frequency, 40)
            if indicator.available_since:
                since_key = period_sort_key(indicator.available_since)
                expected = [p for p in expected if period_sort_key(p) >= since_key]
            if indicator.available_until:
                until_key = period_sort_key(indicator.available_until)
                expected = [p for p in expected if period_sort_key(p) <= until_key]
            have = set(store.periods(indicator.id))
            missing = [p for p in expected if p not in have]
            gaps[indicator.id] = missing

    derived = compute_derived(obs)
    derived_out = []
    for derived_id, spec in DERIVED.items():
        rows = derived.get(derived_id) or []
        latest = rows[-1] if rows else None
        derived_out.append(
            {
                "id": derived_id,
                "latest": (
                    {"value": latest["value"], "period": latest["period"]}
                    if latest
                    else None
                ),
                "points": len(rows),
                "unit": spec.unit,
                "inputs": list(spec.inputs),
            }
        )
    judgment_out = [
        row.as_dict() for row in build_judgment(obs, derived, date.today())
    ]

    return EXIT_OK, {
        "ok": True,
        "action": "status",
        "groups": groups,
        "indicators": indicators_out,
        "gaps": gaps,
        "derived": derived_out,
        "judgment": judgment_out,
        "revisions": len(store.load_revisions()),
        "board_exists": store.board_path.exists(),
        "board_path": str(store.board_path),
    }


def _import(args, store: MacroStore) -> tuple[int, dict]:
    from .sources import manual

    path = Path(args.file).expanduser()
    if not path.is_file():
        return EXIT_OK, {
            "ok": False,
            "action": "import",
            "error": {"code": "usage", "message": f"文件不存在: {path}"},
        }
    result = manual.import_file(store, path)
    return EXIT_OK, {"action": "import", **result, "ok": True}


def _revise(args, store: MacroStore) -> tuple[int, dict]:
    if args.revise_action == "list":
        return EXIT_OK, {
            "ok": True,
            "action": "revise_list",
            "revisions": store.load_revisions(),
        }

    values = {
        "period": args.period,
        "indicators": args.indicators,
        "before": args.before,
        "after": args.after,
        "official_reason": args.official_reason,
        "technical": args.technical,
        "context": args.context,
        "speculation": args.speculation,
    }
    if args.interactive:
        prompts = {
            "period": "生效期次（如 2024-01）",
            "indicators": "受影响指标 id（逗号分隔）",
            "before": "变更前定义",
            "after": "变更后定义",
            "official_reason": "官方理由原文摘录",
            "technical": "技术旁证",
            "context": "同期背景",
            "speculation": "非官方推断（没有就留空）",
        }
        for key, question in prompts.items():
            if not values.get(key):
                try:
                    values[key] = input(f"{question}: ").strip()
                except EOFError:
                    values[key] = ""

    missing = [
        key
        for key in ("period", "indicators", "before", "after", "official_reason")
        if not values.get(key)
    ]
    if missing:
        return EXIT_OK, {
            "ok": False,
            "action": "revise_add",
            "error": {
                "code": "usage",
                "message": "缺少字段: " + ", ".join(missing) + "（可加 --interactive 逐项输入）",
            },
        }
    try:
        period = normalize_period(str(values["period"]))
    except ValueError as exc:
        return EXIT_OK, {
            "ok": False,
            "action": "revise_add",
            "error": {"code": "usage", "message": str(exc)},
        }

    record = {
        "effective_period": period,
        "indicator_ids": [x.strip() for x in str(values["indicators"]).split(",") if x.strip()],
        "definition_before": values["before"],
        "definition_after": values["after"],
        "official_reason": values["official_reason"],
        "technical_evidence": values["technical"],
        "context_evidence": values["context"],
        "has_bridge_data": bool(args.bridge),
        "speculation": values.get("speculation") or "暂无",
    }
    saved = store.append_revision(record)
    return EXIT_OK, {"ok": True, "action": "revise_add", "revision": saved}


def execute(argv: list[str]) -> tuple[int, dict]:
    parser = _build_parser()
    args = parser.parse_args(argv)
    store = MacroStore()
    ensure_seed_revisions(store)
    if args.action == "fetch":
        return _fetch(args, store)
    if args.action == "backfill":
        return _backfill(args, store)
    if args.action == "render":
        return _render(args, store)
    if args.action == "status":
        return _status(args, store)
    if args.action == "import":
        return _import(args, store)
    if args.action == "revise":
        return _revise(args, store)
    return EXIT_OK, {"ok": False, "error": {"code": "usage", "message": f"未知动作: {args.action}"}}


# ---------------------------------------------------------------- 输出


def _print_human(code: int, data: dict) -> None:
    action = data.get("action")
    error = data.get("error") or {}
    if error:
        print(f"✗ {error.get('message')}", file=sys.stderr)
        return

    if action == "fetch":
        for group in data.get("groups") or []:
            tier = group.get("tier_used")
            tier_text = f"层级 {tier}" if tier else "无可用层级"
            print(f"\n[{group.get('group_label')}] {tier_text}")
            for result in group.get("results") or []:
                indicator = get_indicator(result.get("indicator_id"))
                name = indicator.name if indicator else result.get("indicator_id")
                if result.get("ok"):
                    print(
                        f"  ✓ {name} {period_label(result.get('period') or '')}"
                        f" 写入 {result.get('rows')} 条"
                    )
                elif result.get("code") in ("unavailable", "manual_only"):
                    print(f"  - {name} 跳过: {result.get('note') or result.get('code')}")
                else:
                    print(f"  ✗ {name} {result.get('code')}: {result.get('error')}")
        print(
            f"\n汇总: 写入 {data.get('written', 0)} 条"
            f"（新增 {data.get('added', 0)} / 更新 {data.get('updated', 0)}），"
            f"值变更 {data.get('changed', 0)} 条"
        )
    elif action == "backfill":
        for group in data.get("groups") or []:
            print(
                f"[{group.get('group_label')}] 缺口 {group.get('missing')} 期，"
                f"本次处理 {len(group.get('attempted_periods') or [])} 期，"
                f"写入 {group.get('written')} 条，失败 {len(group.get('failed') or [])}"
            )
            for item in group.get("failed") or []:
                print(f"  ✗ {item.get('period')} {item.get('indicator_id')} {item.get('code')}: {item.get('error')}")
    elif action == "render":
        print(f"✓ 看板已生成: {data.get('path')} ({data.get('bytes')} bytes)")
    elif action == "status":
        print("== 当前值 ==")
        for group in data.get("groups") or []:
            if group.get("period"):
                print(
                    f"[{group.get('group_label')}] {group.get('indicator')} "
                    f"{period_label(group.get('period'))} = {group.get('value')}{group.get('unit') or ''}"
                    f"（层级 {group.get('tier_used')}）"
                )
            else:
                print(f"[{group.get('group_label')}] 暂无数据")
        print("\n== 缺口（自动源；尽量回看 10 年，受各源可回溯起点限制） ==")
        gaps = {k: v for k, v in (data.get("gaps") or {}).items() if v}
        if not gaps:
            print("无缺口")
        else:
            for indicator_id, periods in gaps.items():
                if len(periods) <= 6:
                    print(f"  {indicator_id}: {', '.join(periods)}")
                else:
                    print(
                        f"  {indicator_id}: {len(periods)} 期缺口"
                        f"（{periods[0]} … {periods[-1]}）"
                    )
        print(f"\n口径档案 {data.get('revisions', 0)} 条；看板: {data.get('board_path')}")
        print("\n== 派生比率（渲染期计算，不入库） ==")
        for item in data.get("derived") or []:
            latest = item.get("latest")
            if latest:
                print(
                    f"  {item.get('id')}: {latest.get('value'):.2f}{item.get('unit') or ''}"
                    f"（{period_label(str(latest.get('period')))}，{item.get('points')} 期）"
                )
            else:
                print(f"  {item.get('id')}: 样本不足")
        print("\n== 当前判读 ==")
        suff_text = {"ok": "充分", "weak": "偏弱", "insufficient": "不足"}
        for row in data.get("judgment") or []:
            print(
                f"  [{row.get('label')}] {row.get('verdict')}"
                f"（充分性 {suff_text.get(row.get('sufficiency'), row.get('sufficiency'))}） "
                f"{row.get('evidence') or ''}"
            )
    elif action == "import":
        print(f"✓ 导入 {data.get('imported', 0)} 条（新增 {data.get('added', 0)} / 更新 {data.get('updated', 0)}）")
        for item in data.get("errors") or []:
            print(f"  ✗ 第 {item.get('line')} 行: {item.get('error')}")
    elif action == "revise_list":
        revisions = data.get("revisions") or []
        if not revisions:
            print("暂无口径变更记录")
        for rev in revisions:
            print(
                f"[{rev.get('effective_period')}] {rev.get('definition_before')}"
                f" → {rev.get('definition_after')}"
            )
            print(f"  官方理由: {rev.get('official_reason')}")
            print(f"  推断: {rev.get('speculation') or '暂无'}")
    elif action == "revise_add":
        print(f"✓ 已追加口径档案: {data.get('revision', {}).get('id')}")


def run(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        code, data = execute(argv)
    except SystemExit as exc:
        try:
            return int(exc.code or 0)
        except (TypeError, ValueError):
            return EXIT_OK
    _print_human(code, data)
    return code


def run_json(argv: list[str] | None = None) -> dict:
    """给实验脚本复用: 返回 {ok, data?, error?}, 不打印。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        code, data = execute(argv)
    except SystemExit as exc:
        return {
            "ok": False,
            "error": {"code": "usage", "message": "参数错误，详见 python3 -m gaj.macro -h"},
            "exit_code": int(exc.code or 2),
        }
    payload = {"ok": bool(data.get("ok", True)), "data": data, "exit_code": code}
    if not payload["ok"] and not (data.get("error") or {}).get("message"):
        code_names = {EXIT_UNREACHABLE: "unreachable", EXIT_PARSE: "parse_failed", EXIT_WRITE: "write_failed"}
        payload["error"] = {
            "code": code_names.get(code, "macro_failed"),
            "message": "采集/解析/写盘失败，详见 data 明细",
        }
    return payload


if __name__ == "__main__":
    sys.exit(run())
