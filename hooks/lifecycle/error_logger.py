#!/usr/bin/env python3
"""
错误日志插件（lifecycle 阶段 on_failure hook）

质检打回或执行失败时，把错误详情追加写入 memory/work/customer-alerts-errors.md，
用于人工复核和双周复盘的 AI 错误专项分析。

触发场景：
- Evaluator 总分 <80 打回（尤其同一动态重写 3 次仍不合格 → 标记"需人工调整"）
- 执行过程异常（搜索失败、脚本错误等）

错误来源：ctx.shared["errors"]（字符串列表）或 ctx.shared["failure_reason"]。
"""

import os
from datetime import datetime
from typing import List

from hooks.base import (
    Context,
    Hook,
    HookResult,
    STAGE_LIFECYCLE,
    TIMING_ON_FAILURE,
)

DEFAULT_ERRORS_PATH = os.path.expanduser("~/.aily/workspace/memory/work/customer-alerts-errors.md")


def format_error_entry(errors: List[str], reason: str, now: datetime, mode: str) -> str:
    """生成错误记录 markdown 片段"""
    ts = now.strftime("%Y-%m-%d %H:%M:%S")
    lines = [f"\n## {ts} [{mode}] {reason}\n"]
    for err in errors:
        lines.append(f"- {err}")
    return "\n".join(lines) + "\n"


class ErrorLoggerHook(Hook):
    """失败时写错误日志到 customer-alerts-errors.md"""

    name = "error_logger"
    stage = STAGE_LIFECYCLE
    timing = TIMING_ON_FAILURE
    priority = 10

    def run(self, ctx: Context) -> HookResult:
        errors = ctx.shared.get("errors", [])
        reason = ctx.shared.get("failure_reason", "执行失败")
        if not errors and not reason:
            return HookResult(passed=True, score=100)

        errors_path = ctx.config.get("errors_path") or DEFAULT_ERRORS_PATH
        now = ctx.current_date or datetime.now()
        entry = format_error_entry(errors, reason, now, ctx.mode)

        os.makedirs(os.path.dirname(errors_path), exist_ok=True)
        if not os.path.exists(errors_path):
            with open(errors_path, "w", encoding="utf-8") as f:
                f.write("# Customer Alerts Errors\n")
        with open(errors_path, "a", encoding="utf-8") as f:
            f.write(entry)

        ctx.shared["errors_logged"] = len(errors)
        return HookResult(passed=True, score=100)
