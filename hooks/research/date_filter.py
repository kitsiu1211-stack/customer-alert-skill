#!/usr/bin/env python3
"""
日期过滤插件（research 阶段 pre-hook）+ 共享日期验证助手

本模块同时提供：
1. 共享助手 extract_event_date()：五重日期验证的核心实现，供
   research 阶段（预过滤）和 evaluate 阶段（info_accuracy 插件评分）复用，
   保证两个阶段日期判断逻辑完全一致。
2. DateFilterHook：搜索阶段预过滤，把通不过日期验证的原始条目直接从
   ctx.data["alerts"] 中移除（mutated_ctx），避免旧闻进入后续分析。

五重日期验证（任一不通过即丢弃）：
- 第0步  强制检查网页发布时间 pub_date：缺失/格式错误 → 丢弃
- 第0步  pub_date 过期：心跳模式>48小时(2天) / 定时任务模式>7天 → 丢弃（SEO重发）
- 第1层  模糊时间词黑名单："近日"/"日前"/"前不久"/"最近"/"几周前"/"几个月前"/"去年底"/"去年" → 丢弃
- 第2层  提取完整日期：只接受 2026 年明确日期（年月日齐全），提取不到 → 丢弃
- 第3层  SEO重发陷阱：事件日期与网页发布日期差距>30天 → 丢弃
"""

import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_FATAL,
    STAGE_RESEARCH,
    TIMING_PRE,
)

# 模糊时间词黑名单（发现即丢弃）
FUZZY_TIME_KEYWORDS = ["近日", "日前", "前不久", "最近", "几周前", "几个月前", "去年底", "去年"]


def extract_event_date(item: Dict, mode: str, current_date: datetime, issues: List[Issue]) -> Optional[datetime]:
    """
    从内容中提取实际日期，并检测SEO重发陷阱（五重验证）

    验证失败时向 issues 追加 fatal issue 并返回 None；成功返回事件日期。
    """
    content = item.get("content", "") + " " + item.get("title", "")

    # ===== 第0步：强制检查网页发布时间 =====
    pub_date_str = item.get("pub_date")
    if not pub_date_str:
        issues.append(Issue(
            LEVEL_FATAL,
            "缺少网页发布时间(pub_date)，无法验证时效性",
            "直接丢弃",
        ))
        return None

    try:
        pub_date = datetime.strptime(pub_date_str, "%Y-%m-%d")
    except Exception:
        issues.append(Issue(
            LEVEL_FATAL,
            f"网页发布时间格式错误: {pub_date_str}",
            "直接丢弃",
        ))
        return None

    # 检查网页发布时间本身是否过期
    # 心跳模式：pub_date必须在48小时内（<=2天），确保昨晚发的新闻今天能推
    # 定时任务模式：pub_date必须在7天内
    pub_age_days = (current_date - pub_date).days
    max_pub_age = 2 if mode == "heartbeat" else 7
    mode_label = "48小时" if mode == "heartbeat" else "7天"
    if pub_age_days > max_pub_age:
        issues.append(Issue(
            LEVEL_FATAL,
            f"网页发布于{pub_age_days}天前({pub_date_str})，超过{mode_label}有效期（{mode}模式）",
            "直接丢弃",
        ))
        return None

    # ===== 第一层：模糊时间词黑名单（发现即丢弃）=====
    for keyword in FUZZY_TIME_KEYWORDS:
        if keyword in content:
            issues.append(Issue(
                LEVEL_FATAL,
                f"【模糊时间词】发现'{keyword}'，无法确定事件实际时间",
                "直接丢弃",
            ))
            return None  # 直接丢弃，不再标记为旧闻

    # ===== 第二层：提取完整日期 =====
    # 优先匹配完整日期格式：2024年12月10日、2025-02-15、2026.5.20
    patterns = [
        r'(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})[日]?',  # 2024年12月10日 或 2024-12-10
        r'(\d{4})\.(\d{1,2})\.(\d{1,2})',  # 2024.12.10
    ]

    event_date = None
    for pattern in patterns:
        for match in re.finditer(pattern, content):
            year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
            # 只接受2026年的日期
            if year == 2026:
                try:
                    event_date = datetime(year, month, day)
                    break  # 找到一个就退出
                except Exception:
                    continue
        if event_date:
            break

    if not event_date:
        issues.append(Issue(
            LEVEL_FATAL,
            "无法提取事件实际发生时间（无2026年明确日期）",
            "直接丢弃",
        ))
        return None

    # ===== 第三层：SEO重发陷阱检测 =====
    # 如果事件日期与网页发布日期差距>30天，可能是旧闻重发
    gap_days = (pub_date - event_date).days
    if gap_days > 30:
        issues.append(Issue(
            LEVEL_FATAL,
            f"【SEO重发陷阱】网页发布({pub_date_str})比事件({event_date.strftime('%Y-%m-%d')})晚{gap_days}天",
            "直接丢弃",
        ))
        return None

    return event_date


class DateFilterHook(Hook):
    """搜索阶段日期预过滤：通不过五重验证的条目直接从 alerts 中移除"""

    name = "date_filter"
    stage = STAGE_RESEARCH
    timing = TIMING_PRE
    priority = 20

    def run(self, ctx: Context) -> HookResult:
        issues: List[Issue] = []
        kept, dropped = [], []

        for item in ctx.data.get("alerts", []):
            item_issues: List[Issue] = []
            event_date = extract_event_date(item, ctx.mode, ctx.current_date, item_issues)
            if event_date is None:
                dropped.append(item)
                issues.extend(item_issues)
            else:
                kept.append(item)

        if dropped:
            new_data = dict(ctx.data)
            new_data["alerts"] = kept
            ctx = Context(
                data=new_data,
                mode=ctx.mode,
                current_date=ctx.current_date,
                config=ctx.config,
                shared=ctx.shared,
            )

        return HookResult(
            passed=not dropped,
            score=100 if not dropped else max(0, 100 - 20 * len(dropped)),
            issues=issues,
            mutated_ctx=ctx if dropped else None,
        )
