#!/usr/bin/env python3
"""
Token 用量统计插件（lifecycle 阶段 post-hook）

每次执行结束后记录 token 消耗估算到 memory/work/customer-alerts-token-usage.md。
复用 scripts/token_tracker.py 的估算模型（calculate_tokens / log_usage），
本插件只做参数适配，不重复实现估算逻辑。

输入（经 ctx.shared 传入）：
- searches: web_search 调用次数
- results: 处理的搜索结果条数
- alerts: 有效动态条数
- silent: 是否静默执行（无有效动态）
"""

import sys
from pathlib import Path

from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_WARN,
    STAGE_LIFECYCLE,
    TIMING_POST,
)

# scripts 目录加入 sys.path 以便复用 token_tracker 模块
_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))


class TokenTrackerHook(Hook):
    """执行结束后记录 token 用量（复用 scripts/token_tracker.py 估算模型）"""

    name = "token_tracker"
    stage = STAGE_LIFECYCLE
    timing = TIMING_POST
    priority = 20

    def run(self, ctx: Context) -> HookResult:
        try:
            import token_tracker
        except ImportError as e:
            return HookResult(passed=False, score=0, issues=[
                Issue(LEVEL_WARN, f"token_tracker 模块加载失败: {e}")
            ])

        searches = ctx.shared.get("searches", 0)
        results = ctx.shared.get("results", 0)
        alerts = ctx.shared.get("alerts_count", len(ctx.data.get("alerts", [])))
        silent = ctx.shared.get("silent", False)

        tokens = token_tracker.calculate_tokens(searches, results, alerts, silent)
        ctx.shared["token_usage"] = tokens
        return HookResult(passed=True, score=100)
