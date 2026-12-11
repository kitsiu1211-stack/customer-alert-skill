#!/usr/bin/env python3
"""
信息准确性插件（evaluate 阶段，50 分，一票否决维度）

检查项（任一失败 → 维度 0 分，总分≤60 禁止发送）：
1. 日期验证（25 分）：复用 research/date_filter 的五重验证助手
   （pub_date 强制检查 + 过期检查 + 模糊时间词 + 2026 日期提取 + SEO 重发检测）；
   事件有效期：融资/IPO/收购 7 天，其他 14 天；心跳模式一律 ≤3 天
2. 品牌混淆检查（15 分）：澄光创新/顺风匣 ≠ 澄光电(Lumigear)，两者为独立公司
3. 金额/轮次准确性（10 分）：融资动态缺少金额信息 → 扣 5 分（warning）
"""

from typing import List

from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_FATAL,
    LEVEL_WARN,
    STAGE_EVALUATE,
    TIMING_PRE,
)
from hooks.config_loader import get as cfg_get
from hooks.research.date_filter import extract_event_date


class InfoAccuracyHook(Hook):
    """信息准确性质检插件：日期 + 品牌 + 金额"""

    name = "info_accuracy"
    stage = STAGE_EVALUATE
    timing = TIMING_PRE
    weight = 50
    dimension = "info_accuracy"
    priority = 10

    def run(self, ctx: Context) -> HookResult:
        issues: List[Issue] = []
        deduction = 0

        for item in ctx.data.get("alerts", []):
            # 1. 日期验证 (25分) - 一票否决
            event_date = extract_event_date(item, ctx.mode, ctx.current_date, issues)
            if event_date is None:
                # 日期验证失败（旧闻/缺pub_date/模糊时间词）
                # issues 已在 extract_event_date 中记录，这里直接扣分
                deduction += 50
            else:
                days_diff = (ctx.current_date - event_date).days

                # 根据事件类型判断有效期
                event_type = item.get("event_type", "")
                if "融资" in event_type or "IPO" in event_type or "收购" in event_type:
                    max_days = 7  # 融资/IPO/收购：7天
                else:
                    max_days = 14  # 其他：14天

                # 心跳模式：事件必须在3天内（配合48小时搜索窗口）
                if ctx.mode == "heartbeat":
                    max_days = min(max_days, 3)

                if days_diff > max_days:
                    issues.append(Issue(
                        LEVEL_FATAL,
                        f"【旧闻过滤失败】{item.get('company')} - {event_type}事件已发生{days_diff}天，超过{max_days}天有效期",
                        "直接丢弃",
                    ))
                    deduction += 50  # 一票否决

            # 2. 品牌混淆检查 (15分) - 一票否决
            # v2.1.0：从 config/customers.json 的 brand_blacklist 读取（澄光创新/顺风匣 ≠ 澄光电 等）
            company = item.get("company", "")
            content = item.get("content", "")

            for company_kw, banned_words in cfg_get("brand_blacklist").items():
                if company_kw in company and any(w in content for w in banned_words):
                    issues.append(Issue(
                        LEVEL_FATAL,
                        f"【品牌混淆】{company_kw} 与 {banned_words[0]} 为独立公司/品牌，严禁混淆",
                        "直接丢弃",
                    ))
                    deduction += 50
                    break

            # 3. 金额/轮次准确性 (10分)
            if "融资" in item.get("event_type", "") and not item.get("amount"):
                issues.append(Issue(LEVEL_WARN, f"{company}: 融资动态缺少金额信息"))
                deduction += 5

        deductions = {"info_accuracy": deduction} if deduction else {}
        return HookResult(
            passed=deduction == 0,
            score=max(0, 100 - deduction * 2),
            issues=issues,
            deductions=deductions,
        )
