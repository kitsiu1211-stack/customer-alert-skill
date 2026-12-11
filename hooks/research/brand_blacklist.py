#!/usr/bin/env python3
"""
品牌混淆黑名单插件（research 阶段 pre-hook）

在搜索阶段前置拦截品牌映射错误，防止错误动态进入后续分析：
- 规则来自 config/customers.json 的 brand_blacklist：客户名与黑名单品牌是两家独立公司
- 命中黑名单的条目直接从 ctx.data["alerts"] 中移除（mutated_ctx）+ fatal issue

与 evaluate 阶段 info_accuracy 插件的品牌检查是同一规则的两道防线：
research 阶段尽早丢弃，evaluate 阶段兜底评分拦截。
"""

from typing import Dict, List, Tuple

from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_FATAL,
    STAGE_RESEARCH,
    TIMING_PRE,
)
from hooks.config_loader import get as cfg_get

# 品牌混淆黑名单：{客户名关键词: [禁止出现的品牌词]}
# v2.1.0 起从 config/customers.json 读取（brand_blacklist），可覆盖
BRAND_BLACKLIST = cfg_get("brand_blacklist")


def check_brand_confusion(item: Dict) -> Tuple[bool, str]:
    """检查单条 alert 是否命中品牌混淆黑名单，返回 (是否命中, 命中的客户名)"""
    company = item.get("company", "")
    content = item.get("content", "") + " " + item.get("title", "")
    for company_kw, banned_words in BRAND_BLACKLIST.items():
        if company_kw in company:
            for word in banned_words:
                if word in content:
                    return True, company_kw
    return False, ""


class BrandBlacklistHook(Hook):
    """搜索阶段品牌混淆前置拦截"""

    name = "brand_blacklist"
    stage = STAGE_RESEARCH
    timing = TIMING_PRE
    priority = 10

    def run(self, ctx: Context) -> HookResult:
        issues: List[Issue] = []
        kept, dropped = [], []

        for item in ctx.data.get("alerts", []):
            hit, company_kw = check_brand_confusion(item)
            if hit:
                dropped.append(item)
                content = item.get("content", "") + " " + item.get("title", "")
                banned = BRAND_BLACKLIST.get(company_kw, [])
                matched = next((word for word in banned if word in content), "黑名单品牌")
                issues.append(Issue(
                    LEVEL_FATAL,
                    f"【品牌混淆】{company_kw} ≠ {matched}，两者为独立公司",
                    "直接丢弃",
                ))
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
            score=100 if not dropped else 0,
            issues=issues,
            mutated_ctx=ctx if dropped else None,
        )
