#!/usr/bin/env python3
"""
quality_checks 插件单测：完整性（非URL）+ 话术质量 + 格式合规
"""

import pytest
from conftest import FIXED_NOW

from hooks.base import Context
from hooks.evaluate.quality_checks import QualityChecksHook


def make_data(alerts=None, highlights=None, statistics=None):
    data = {"alerts": alerts or []}
    if highlights is not None:
        data["highlights"] = highlights
    if statistics is not None:
        data["statistics"] = statistics
    return data


def make_alert(company="星澜智造", script=None, confidence_tag="📰媒体",
               priority="medium", priority_icon=None):
    alert = {
        "company": company,
        "confidence_tag": confidence_tag,
        "priority": priority,
        "follow_up_script": script or ("看到星澜智造的新动态，产品节奏一直很稳，线下渠道也越铺越广。"
                                       "新品研发、生产和上市的跨部门协同可以试试飞书，方便找个时间交流一下？"),
    }
    if priority_icon:
        alert["priority_icon"] = priority_icon
    return alert


def run_hook(data):
    ctx = Context(data=data, mode="daily", current_date=FIXED_NOW, config={})
    return QualityChecksHook().run(ctx)


class TestCompleteness:
    def test_missing_confidence_tag(self):
        result = run_hook(make_data(alerts=[make_alert(confidence_tag=None)],
                                    highlights=["x"], statistics={"a": 1}))
        assert result.deductions == {"completeness": 5}
        assert any("缺少置信度标签" in i.msg for i in result.issues)

    def test_missing_statistics(self):
        result = run_hook(make_data(alerts=[make_alert()], highlights=["x"]))
        assert result.deductions == {"completeness": 3}
        assert any("缺少动态分布统计" in i.msg for i in result.issues)


class TestScriptQuality:
    @pytest.mark.parametrize("word", ["保证", "一定", "必定", "肯定能", "绝对"])
    def test_forbidden_words(self, word):
        script = f"看到新动态，我们{word}能帮到你们，方便交流下？这句话凑够五十字以上用来通过长度检查。"
        result = run_hook(make_data(alerts=[make_alert(script=script)],
                                    highlights=["x"], statistics={"a": 1}))
        assert result.deductions.get("script_quality", 0) >= 5
        assert any(f"绝对化承诺'{word}'" in i.msg for i in result.issues)

    def test_script_too_short(self):
        result = run_hook(make_data(alerts=[make_alert(script="太短")],
                                    highlights=["x"], statistics={"a": 1}))
        assert result.deductions.get("script_quality", 0) >= 3
        assert any("不在50-200字范围内" in i.msg for i in result.issues)

    def test_script_too_long(self):
        result = run_hook(make_data(alerts=[make_alert(script="长" * 201)],
                                    highlights=["x"], statistics={"a": 1}))
        assert result.deductions.get("script_quality", 0) >= 3


class TestFormatCompliance:
    def test_missing_highlights(self):
        result = run_hook(make_data(alerts=[make_alert()], statistics={"a": 1}))
        assert result.deductions.get("format_compliance", 0) >= 2
        assert any("缺少亮点速览" in i.msg for i in result.issues)

    def test_high_priority_without_icon(self):
        result = run_hook(make_data(alerts=[make_alert(priority="high")],
                                    highlights=["x"], statistics={"a": 1}))
        assert result.deductions.get("format_compliance", 0) >= 1
        assert any("高优先级缺少🎯标记" in i.msg for i in result.issues)


class TestAllClean:
    def test_no_deductions(self):
        result = run_hook(make_data(
            alerts=[make_alert(priority="high", priority_icon="🎯")],
            highlights=["x"],
            statistics={"a": 1},
        ))
        assert result.deductions == {}
        assert result.passed is True
