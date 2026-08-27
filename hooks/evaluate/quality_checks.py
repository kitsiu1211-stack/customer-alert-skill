#!/usr/bin/env python3
"""
质量检查插件（evaluate 阶段）：完整性 + 话术质量 + 格式合规三个冷点合并

三个子检查各为独立子函数，扣分分别归属三个维度：

1. 完整性（completeness，非 URL 部分）：
   - 置信度标签缺失 → 每条扣 5 分（warning）
   - 缺少动态分布统计 → 扣 3 分（warning）
   （URL 相关检查归 url_validator 插件）

2. 话术质量（script_quality，15 分）：
   - 含绝对化承诺词（保证/一定/必定/肯定能/绝对）→ 每条扣 5 分（warning，每条只扣一次）
   - 话术长度不在 50-200 字 → 每条扣 3 分（warning）

3. 格式合规（format_compliance，10 分）：
   - 缺少亮点速览 highlights → 扣 2 分（warning）
   - 高优先级缺少 🎯 标记 → 每条扣 1 分（warning）
"""

from typing import Dict, List, Tuple

from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_WARN,
    STAGE_EVALUATE,
    TIMING_PRE,
)

# 绝对化承诺违禁词
FORBIDDEN_WORDS = ["保证", "一定", "必定", "肯定能", "绝对"]


def check_completeness(data: Dict, issues: List[Issue]) -> int:
    """完整性检查（非 URL 部分），返回扣分"""
    deduction = 0
    for item in data.get("alerts", []):
        # 置信度标签 (10分)
        if not item.get("confidence_tag"):
            issues.append(Issue(LEVEL_WARN, f"{item.get('company')}: 缺少置信度标签"))
            deduction += 5

    # 动态分布统计 (5分)
    if not data.get("statistics"):
        issues.append(Issue(LEVEL_WARN, "缺少动态分布统计"))
        deduction += 3
    return deduction


def check_script_quality(data: Dict, issues: List[Issue]) -> int:
    """话术质量检查，返回扣分"""
    deduction = 0
    for item in data.get("alerts", []):
        script = item.get("follow_up_script", "")

        # 1. 无过度承诺 (10分)
        for word in FORBIDDEN_WORDS:
            if word in script:
                issues.append(Issue(LEVEL_WARN, f"{item.get('company')}: 话术包含绝对化承诺'{word}'"))
                deduction += 5
                break

        # 2. 长度合规 (5分)
        script_length = len(script)
        if script_length < 50 or script_length > 200:
            issues.append(Issue(LEVEL_WARN, f"{item.get('company')}: 话术长度{script_length}字，不在50-200字范围内"))
            deduction += 3
    return deduction


def check_format_compliance(data: Dict, issues: List[Issue]) -> int:
    """格式合规检查，返回扣分"""
    deduction = 0

    # 1. 卡片结构完整 (3分)
    if not data.get("highlights"):
        issues.append(Issue(LEVEL_WARN, "缺少亮点速览"))
        deduction += 2

    # 2. 优先级标记正确 (2分)
    for item in data.get("alerts", []):
        if item.get("priority") == "high" and not item.get("priority_icon"):
            issues.append(Issue(LEVEL_WARN, f"{item.get('company')}: 高优先级缺少🎯标记"))
            deduction += 1
    return deduction


class QualityChecksHook(Hook):
    """质量检查插件：完整性（非URL）+ 话术质量 + 格式合规"""

    name = "quality_checks"
    stage = STAGE_EVALUATE
    timing = TIMING_PRE
    weight = 50  # completeness(非URL部分) + script_quality(15) + format_compliance(10)
    dimension = "script_quality,format_compliance,completeness"
    priority = 30

    def run(self, ctx: Context) -> HookResult:
        issues: List[Issue] = []
        deductions: Dict[str, int] = {}

        comp_ded = check_completeness(ctx.data, issues)
        if comp_ded:
            deductions["completeness"] = comp_ded

        script_ded = check_script_quality(ctx.data, issues)
        if script_ded:
            deductions["script_quality"] = script_ded

        format_ded = check_format_compliance(ctx.data, issues)
        if format_ded:
            deductions["format_compliance"] = format_ded

        total_ded = sum(deductions.values())
        return HookResult(
            passed=total_ded == 0,
            score=max(0, 100 - total_ded * 2),
            issues=issues,
            deductions=deductions,
        )
