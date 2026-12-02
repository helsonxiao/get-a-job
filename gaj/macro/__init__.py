"""实验性纵向看板: 信息技术服务业就业的宏观时序台账 + 单文件看板。

它不是通用宏观经济引擎，只是 `get-a-job` 通用工作台之外、单独跑的**信息传输/软件和
信息技术服务业**场景，刻意不挂进 `gaj` 主命令 / Web 工作台 / `gaj agent`。

结构（通用引擎 ↔ 场景内容）:
  - 通用: store.py（jsonl 台账）、sources/（采集框架与路由）、render.py（零外链图表）、
    indicators.py 中的期次工具、derived.compute_derived / judgment.assess_sufficiency。
  - 场景: indicators.py 的指标字典、derived.py 的 6 条派生定义、judgment.py 的三行判读、
    scenario.py 的分组口径文案。
  - 渲染产物是零外链单文件 HTML, 断网可看。
  - 与 BOSS 微观采集完全解耦: 不写 SQLite, 不改既有数据结构。
"""

from .indicators import (  # noqa: F401
    GROUPS,
    GROUP_CHAINS,
    INDICATORS,
    PRIMARY_LADDERS,
    Indicator,
    TIER_LABELS,
    get_indicator,
)
from .store import MacroStore  # noqa: F401
