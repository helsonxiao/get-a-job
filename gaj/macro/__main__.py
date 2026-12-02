"""实验性独立入口: python3 -m gaj.macro <fetch|render|status|import|revise|backfill>

刻意不挂进 `gaj` 主命令与 `gaj agent` 工作台 —— 先作为本地实验指令单独跑，
数据只落在 data/macro/（data/ 已 gitignore，不影响其它用户）。
"""

from .cli import run

if __name__ == "__main__":
    raise SystemExit(run())
