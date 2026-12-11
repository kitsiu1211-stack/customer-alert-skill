#!/usr/bin/env python3
"""
engine 单测：插件发现、执行顺序、评分汇总规则
"""

import pytest
from conftest import FIXED_NOW

from engine import HookEngine
from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_CRITICAL,
    LEVEL_FATAL,
    LEVEL_WARN,
)

DIMENSIONS = {
    "info_accuracy": 50,
    "completeness": 25,
    "script_quality": 15,
    "format_compliance": 10,
    "dedup_check": 10,
}


def make_ctx(alerts=None):
    return Context(data={"alerts": alerts or []}, mode="daily", current_date=FIXED_NOW, config={})


class TestDiscovery:
    def test_discovers_all_plugins(self):
        engine = HookEngine(dimensions=DIMENSIONS)
        names = {h.name for h in engine.hooks}
        assert names == {
            "brand_blacklist", "date_filter",
            "dedup", "url_validator", "info_accuracy", "quality_checks",
            "history_writer", "token_tracker", "error_logger",
        }

    def test_select_by_stage_and_timing(self):
        engine = HookEngine(dimensions=DIMENSIONS)
        evaluate_hooks = engine.select("evaluate", "pre")
        assert [h.name for h in evaluate_hooks] == [
            "info_accuracy", "url_validator", "quality_checks", "dedup"
        ]
        research_hooks = engine.select("research", "pre")
        assert [h.name for h in research_hooks] == ["brand_blacklist", "date_filter"]
        lifecycle_post = engine.select("lifecycle", "post")
        assert [h.name for h in lifecycle_post] == ["history_writer", "token_tracker"]
        lifecycle_fail = engine.select("lifecycle", "on_failure")
        assert [h.name for h in lifecycle_fail] == ["error_logger"]


class FakeHook(Hook):
    """测试用假插件"""

    def __init__(self, name, deductions=None, issues=None):
        self.name = name
        self._deductions = deductions or {}
        self._issues = issues or []

    def run(self, ctx):
        return HookResult(
            passed=not self._issues,
            issues=self._issues,
            deductions=self._deductions,
        )


class TestAggregation:
    def aggregate(self, hook_results):
        engine = HookEngine(dimensions=DIMENSIONS)
        results = [(h, h.run(make_ctx())) for h in hook_results]
        return engine.aggregate(results)

    def test_perfect_score(self):
        dims, total, errors, warnings = self.aggregate([FakeHook("h1")])
        assert total == 100
        assert dims == DIMENSIONS

    def test_dimension_deduction_with_floor(self):
        """维度扣分下限为 0（扣 60 也只到 0）"""
        dims, total, _, _ = self.aggregate([
            FakeHook("h1", deductions={"info_accuracy": 60})
        ])
        assert dims["info_accuracy"] == 0
        assert total == 60  # 0+25+15+10+10

    def test_fatal_caps_at_79(self):
        """fatal issue → 总分封顶 79"""
        dims, total, errors, _ = self.aggregate([
            FakeHook("h1", issues=[Issue(LEVEL_FATAL, "严重问题", "直接丢弃")])
        ])
        assert total == 79
        assert errors == [{"severity": "critical", "message": "严重问题", "action": "直接丢弃"}]

    def test_critical_does_not_cap(self):
        """critical issue 只扣分不封顶（v1.7.0 行为：URL 问题不一票否决总分）"""
        dims, total, errors, _ = self.aggregate([
            FakeHook("h1",
                     deductions={"completeness": 20},
                     issues=[Issue(LEVEL_CRITICAL, "URL 问题", "打回")])
        ])
        # 维度分之和 90（dedup_check 的 10 分 bonus 会抵消部分扣分），不封顶 79
        assert total == 90
        assert len(errors) == 1

    def test_total_deduction_plus_fatal(self):
        """dedup 否决公式：min(S,100) - 10 再封顶 79（与 v1.7.0 一致）"""
        # 场景1：其他维度满分 → 100-10=90 → 封顶 79
        _, total, _, _ = self.aggregate([
            FakeHook("h1",
                     deductions={"dedup_check": 10, "total": 10},
                     issues=[Issue(LEVEL_FATAL, "重复", "丢弃")])
        ])
        assert total == 79
        # 场景2：completeness 也扣 15 → S=85 → 85-10=75（低于 79 不再封顶）
        _, total2, _, _ = self.aggregate([
            FakeHook("h1",
                     deductions={"dedup_check": 10, "total": 10},
                     issues=[Issue(LEVEL_FATAL, "重复", "丢弃")]),
            FakeHook("h2", deductions={"completeness": 15}),
        ])
        assert total2 == 75

    def test_warnings_collected(self):
        _, _, errors, warnings = self.aggregate([
            FakeHook("h1", issues=[Issue(LEVEL_WARN, "小问题")])
        ])
        assert errors == []
        assert warnings == ["小问题"]


class TestRunStage:
    def test_mutated_ctx_chains(self):
        """mutated_ctx 在插件间传递（research 过滤后 alerts 减少）"""
        engine = HookEngine(dimensions=DIMENSIONS)
        ctx = make_ctx(alerts=[
            {"company": "澄光创新", "content": "澄光电新品", "title": "", "pub_date": "2026-07-17"},
            {"company": "星澜智造", "content": "2026年7月17日新品", "title": "", "pub_date": "2026-07-17"},
        ])
        ctx, results = engine.run_stage("research", "pre", ctx)
        assert len(ctx.data["alerts"]) == 1
        assert ctx.data["alerts"][0]["company"] == "星澜智造"
