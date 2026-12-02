"""CDP 采集: 针对 WAF 拦截的源 (国家统计局数据发布库)。

原则 (spec 决策 9):
  - 被拦时**不自动重试**, 打印可操作提示, 让用户在已开的 Chrome 里手动过验证;
  - 用完关闭自己开的标签页, 不占用用户当前活动标签;
  - Chrome 未就绪时给 `python3 -m gaj setup-chrome` 提示, 不抛栈。
"""

from __future__ import annotations

import re
import time

from ..indicators import Indicator
from . import FetchResult

WAF_MARKERS = (
    "403 forbidden",
    "access denied",
    "urlacl",
    "安全验证",
    "人机验证",
    "请完成验证",
)

MANUAL_HINT = (
    "请在已打开的 Chrome 里手动通过验证（或直接打开该页），"
    "然后重跑：python3 -m gaj.macro fetch --indicator {indicator_id}"
)


def is_waf_blocked(html_text: str) -> bool:
    lowered = (html_text or "").lower()
    return any(marker in lowered for marker in WAF_MARKERS)


def _wait_page(session, sid, timeout: int = 20) -> tuple[str, str]:
    deadline = time.time() + timeout
    last_len = -1
    stable = 0
    while time.time() < deadline:
        state = session.eval_js("document.readyState", sid)
        text_len = session.eval_js(
            "(document.body && document.body.innerText || '').length", sid
        ) or 0
        if state == "complete" and text_len == last_len and text_len > 0:
            stable += 1
        else:
            stable = 0
        last_len = text_len
        if stable >= 3:
            break
        time.sleep(1)
    html_text = session.eval_js("document.documentElement.outerHTML", sid) or ""
    body_text = session.eval_js("document.body.innerText", sid) or ""
    return html_text, body_text


def fetch_page(url: str, timeout: int = 20) -> tuple[str, str, str]:
    """返回 (html, text, error)。error 为 chrome_not_ready / cdp_failed / waf_blocked。"""
    try:
        from ...browser.cdp import create_session, ensure_chrome_running
    except Exception as exc:  # 依赖缺失
        return "", "", f"cdp_unavailable: {exc}"

    if not ensure_chrome_running():
        return "", "", "chrome_not_ready"

    session = None
    target_id = None
    try:
        session = create_session()
        target_id, sid = session.create_target("about:blank", background=True)
        session.navigate(url, sid, wait_sec=2)
        html_text, body_text = _wait_page(session, sid, timeout=timeout)
        if is_waf_blocked(html_text) or is_waf_blocked(body_text):
            return html_text, body_text, "waf_blocked"
        return html_text, body_text, ""
    except Exception as exc:
        message = f"cdp_failed: {type(exc).__name__}: {exc}"
        if "remote-allow-origins" in message or "403 Forbidden" in message:
            message = (
                "cdp_failed: Chrome 拒绝 CDP 连接，请用 `python3 -m gaj setup-chrome` "
                "重启调试 Chrome（需 --remote-allow-origins），再重跑本指标"
            )
        return "", "", message
    finally:
        if session is not None:
            if target_id:
                try:
                    session.close_target(target_id)
                except Exception:
                    pass
            try:
                session.close()
            except Exception:
                pass


def parse_youth_unemployment(text: str) -> float | None:
    """数据发布库的 DOM 结构未冻结, 只做两种宽松匹配; 取不到就返回 None。"""
    patterns = (
        r"16\s*[—\-–~至]\s*24\s*岁[^。]{0,60}?失业率[^0-9]{0,12}([0-9]+(?:\.[0-9]+)?)",
        r"16\s*[—\-–~至]\s*24\s*岁劳动力失业率\s*([0-9]+(?:\.[0-9]+)?)",
        r"失业率[^。]{0,40}?16\s*[—\-–~至]\s*24\s*岁[^0-9]{0,12}([0-9]+(?:\.[0-9]+)?)",
    )
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                continue
    return None


def fetch_indicator(store, indicator: Indicator, period: str | None, cache: dict | None = None) -> FetchResult:
    url = (indicator.source or {}).get("url", "")
    if not url:
        return FetchResult(
            indicator_id=indicator.id,
            period=period or "",
            code="internal",
            error="指标未配置 CDP URL",
        )
    html_text, body_text, error = fetch_page(url)
    resolved = period or "latest"

    if html_text:
        raw_path = store.archive_raw(indicator.id, resolved, html_text, "html")
    else:
        raw_path = ""

    if error == "chrome_not_ready":
        return FetchResult(
            indicator_id=indicator.id,
            period=resolved,
            code="chrome_not_ready",
            error="Chrome CDP 未运行，请先执行: python3 -m gaj setup-chrome",
        )
    if error == "waf_blocked":
        return FetchResult(
            indicator_id=indicator.id,
            period=resolved,
            code="waf_blocked",
            error=MANUAL_HINT.format(indicator_id=indicator.id),
            raw_path=raw_path,
            source_url=url,
        )
    if error:
        return FetchResult(
            indicator_id=indicator.id,
            period=resolved,
            code="cdp_failed",
            error=error,
            raw_path=raw_path,
            source_url=url,
        )

    value = parse_youth_unemployment(body_text) if body_text else None
    if value is None:
        return FetchResult(
            indicator_id=indicator.id,
            period=resolved,
            code="parse_failed",
            error=(
                "CDP 页面已取到，但未识别出 16—24 岁失业率；该源页面结构未冻结，"
                f"建议用 python3 -m gaj.macro import 手工补录（原始页: {raw_path}）"
            ),
            raw_path=raw_path,
            source_url=url,
        )

    return FetchResult(
        indicator_id=indicator.id,
        period=resolved,
        ok=True,
        raw_path=raw_path,
        source_url=url,
        rows=[
            {
                "indicator_id": indicator.id,
                "period": resolved,
                "value": value,
                "unit": indicator.unit,
                "tier_used": indicator.tier,
                "source_kind": "cdp",
                "source_url": url,
                "raw_path": raw_path,
                "note": "来自数据发布库（CDP），页面结构未冻结",
            }
        ],
    )
