#!/usr/bin/env python3
"""
推送历史写入插件（lifecycle 阶段 post-hook）

推送成功后，把本次实际推送的动态追加写入 memory/work/customer-alerts-history.md，
供 evaluate 阶段 dedup 插件做跨批次去重。

红线（来自 HEARTBEAT Step 8）：
- 只有真正推送成功（卡片已发送）的动态才写入历史记录
- 评分没过/被静默跳过/未发卡片 → 严禁写入（否则后续心跳误判"已推送"，新闻永久丢失）
- 因此本插件仅在 ctx.shared["sent"] 为 True 时执行写入

写入格式（与历史文件既有格式一致）：
    ## {日期} 客户动态推送记录（{来源标签}）
    | 客户 | 事件类型 | 核心内容 | 推送时间 | 去重标记 |
"""

import os
from datetime import datetime
from typing import List

from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_WARN,
    STAGE_LIFECYCLE,
    TIMING_POST,
)
from hooks.paths import default_history_path

# 历史文件路径：环境自适应（v2.1.0），测试/运行时可用 config["history_path"] 覆盖
DEFAULT_HISTORY_PATH = default_history_path()


def format_history_entry(alerts: List[dict], now: datetime, source_label: str) -> str:
    """生成历史记录 markdown 片段"""
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%Y-%m-%d %H:%M")
    lines = [
        f"\n## {date_str} 客户动态推送记录（{source_label}）\n",
        "| 客户 | 事件类型 | 核心内容 | 推送时间 | 去重标记 |",
        "|------|---------|---------|---------|---------|",
    ]
    for item in alerts:
        company = item.get("company", "")
        event_type = item.get("event_type", "")
        # 核心内容取 summary 或 content 首句，压缩为一行
        core = item.get("summary") or item.get("content", "")
        core = core.replace("\n", " ").replace("|", "，").strip()
        marker = item.get("dedup_marker") or item.get("dedup_key") or f"{company}-{event_type}"
        lines.append(f"| {company} | {event_type} | {core} | {time_str} | {marker} |")
    return "\n".join(lines) + "\n"


class HistoryWriterHook(Hook):
    """推送成功后写历史记录（仅 ctx.shared['sent'] 为 True 时执行）"""

    name = "history_writer"
    stage = STAGE_LIFECYCLE
    timing = TIMING_POST
    priority = 10

    def run(self, ctx: Context) -> HookResult:
        if not ctx.shared.get("sent"):
            return HookResult(passed=True, score=100, issues=[
                Issue(LEVEL_WARN, "未实际推送，跳过历史记录写入")
            ])

        history_path = ctx.config.get("history_path") or DEFAULT_HISTORY_PATH
        alerts = ctx.data.get("alerts", [])
        if not alerts:
            return HookResult(passed=True, score=100)

        now = ctx.current_date or datetime.now()
        source_label = ctx.shared.get("source_label", "customer-alert")
        entry = format_history_entry(alerts, now, source_label)

        os.makedirs(os.path.dirname(history_path), exist_ok=True)
        if not os.path.exists(history_path):
            with open(history_path, "w", encoding="utf-8") as f:
                f.write("# Customer Alerts History\n")

        # 统一插入到文件顶部（紧跟 # 标题），保持"最新在前"约定。
        # 历史教训（2026-07-18）：手工写记录时有的会话插顶部、有的追加底部，
        # 位置不一致导致排查困难；脚本化后必须只有一个写入位置。
        with open(history_path, "r", encoding="utf-8") as f:
            existing = f.read()
        lines = existing.split("\n", 1)
        if lines and lines[0].startswith("#"):
            new_content = lines[0] + "\n" + entry + (lines[1] if len(lines) > 1 else "")
        else:
            new_content = "# Customer Alerts History\n" + entry + existing
        with open(history_path, "w", encoding="utf-8") as f:
            f.write(new_content)

        ctx.shared["history_written"] = len(alerts)
        return HookResult(passed=True, score=100)
