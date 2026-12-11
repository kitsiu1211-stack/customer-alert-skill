#!/usr/bin/env python3
"""
info_accuracy 插件单测：日期五重验证 + 品牌混淆 + 金额检查
"""

import pytest
from conftest import FIXED_NOW

from hooks.base import Context, LEVEL_FATAL, LEVEL_WARN
from hooks.evaluate.info_accuracy import InfoAccuracyHook
from hooks.research.date_filter import extract_event_date


def make_alert(company="星澜智造", event_type="产品发布", content="", title="",
               pub_date="2026-07-17", amount=None):
    alert = {
        "company": company,
        "event_type": event_type,
        "content": content,
        "title": title,
        "pub_date": pub_date,
    }
    if amount:
        alert["amount"] = amount
    return alert


def run_hook(alerts, mode="daily"):
    ctx = Context(data={"alerts": alerts}, mode=mode, current_date=FIXED_NOW, config={})
    return InfoAccuracyHook().run(ctx)


class TestPubDateValidation:
    def test_missing_pub_date_fatal(self):
        result = run_hook([make_alert(pub_date=None)])
        assert result.deductions == {"info_accuracy": 50}
        assert any("缺少网页发布时间" in i.msg for i in result.issues if i.level == LEVEL_FATAL)

    def test_bad_pub_date_format(self):
        result = run_hook([make_alert(pub_date="07/17/2026")])
        assert result.deductions == {"info_accuracy": 50}
        assert any("网页发布时间格式错误" in i.msg for i in result.issues)

    def test_pub_date_expired_daily(self):
        """daily 模式：pub_date 8 天前 → 过期"""
        alert = make_alert(pub_date="2026-07-10", content="2026年7月10日，星澜智造发布新品")
        result = run_hook([alert], mode="daily")
        assert result.deductions == {"info_accuracy": 50}
        assert any("超过7天有效期" in i.msg for i in result.issues)

    def test_pub_date_expired_heartbeat(self):
        """heartbeat 模式：pub_date 3 天前 → 超过 48 小时"""
        alert = make_alert(pub_date="2026-07-15", content="2026年7月15日，星澜智造发布新品")
        result = run_hook([alert], mode="heartbeat")
        assert result.deductions == {"info_accuracy": 50}
        assert any("超过48小时有效期" in i.msg for i in result.issues)

    def test_pub_date_within_heartbeat_window(self):
        """heartbeat 模式：pub_date 1 天前 → 通过"""
        alert = make_alert(pub_date="2026-07-17", content="2026年7月17日，星澜智造发布新品")
        result = run_hook([alert], mode="heartbeat")
        assert result.deductions == {}


class TestFuzzyTimeWords:
    @pytest.mark.parametrize("word", ["近日", "日前", "前不久", "最近", "几周前", "几个月前", "去年底", "去年"])
    def test_fuzzy_word_rejected(self, word):
        alert = make_alert(content=f"星澜智造{word}发布新品", pub_date="2026-07-17")
        result = run_hook([alert])
        assert result.deductions == {"info_accuracy": 50}
        assert any(f"【模糊时间词】发现'{word}'" in i.msg for i in result.issues)


class TestEventDateExtraction:
    def test_2025_date_rejected(self):
        """只接受 2026 年日期：2025 年日期 → 提取失败"""
        alert = make_alert(content="2025年7月17日，星澜智造完成融资", pub_date="2026-07-17")
        result = run_hook([alert])
        assert result.deductions == {"info_accuracy": 50}
        assert any("无2026年明确日期" in i.msg for i in result.issues)

    def test_seo_republish_trap(self):
        """SEO 重发：事件日期比 pub_date 早 40 天 → 丢弃"""
        alert = make_alert(content="2026年6月7日，星澜智造发布新品", pub_date="2026-07-17")
        result = run_hook([alert])
        assert result.deductions == {"info_accuracy": 50}
        assert any("【SEO重发陷阱】" in i.msg for i in result.issues)

    def test_old_event_beyond_validity(self):
        """事件 10 天前（非融资类，14 天内有效）→ 通过"""
        alert = make_alert(content="2026年7月8日，星澜智造发布新品", pub_date="2026-07-12")
        result = run_hook([alert])
        assert result.deductions == {}

    def test_funding_event_7d_limit(self):
        """融资事件 7 天有效期：8 天前 → 拦截"""
        alert = make_alert(
            event_type="融资",
            content="2026年7月10日，星澜智造完成C轮融资",
            pub_date="2026-07-11",
            amount="10亿元",
        )
        result = run_hook([alert])
        assert result.deductions == {"info_accuracy": 50}
        assert any("【旧闻过滤失败】" in i.msg for i in result.issues)

    def test_heartbeat_event_3d_limit(self):
        """心跳模式事件 3 天有效期：4 天前 → 拦截"""
        alert = make_alert(content="2026年7月14日，星澜智造发布新品", pub_date="2026-07-17")
        result = run_hook([alert], mode="heartbeat")
        assert result.deductions == {"info_accuracy": 50}
        assert any("超过3天有效期" in i.msg for i in result.issues)


class TestBrandConfusion:
    def test_guangxin_lumigear_rejected(self):
        alert = make_alert(
            company="澄光创新",
            content="2026年7月17日，澄光电Lumigear发布新款充电器",
        )
        result = run_hook([alert])
        assert result.deductions == {"info_accuracy": 50}
        assert any("【品牌混淆】" in i.msg for i in result.issues if i.level == LEVEL_FATAL)

    def test_other_company_lumigear_passed(self):
        """非澄光创新/顺风匣的公司提到澄光电 → 不触发"""
        alert = make_alert(
            company="摩衡士",
            content="2026年7月17日，摩衡士发布新款充电器，对标澄光电",
        )
        result = run_hook([alert])
        assert result.deductions == {}


class TestAmountCheck:
    def test_funding_without_amount_warns(self):
        alert = make_alert(
            event_type="融资",
            content="2026年7月17日，星澜智造完成新一轮融资",
            pub_date="2026-07-17",
        )
        result = run_hook([alert])
        assert result.deductions == {"info_accuracy": 5}
        assert any("缺少金额信息" in i.msg for i in result.issues if i.level == LEVEL_WARN)

    def test_funding_with_amount_passes(self):
        alert = make_alert(
            event_type="融资",
            content="2026年7月17日，星澜智造完成C轮融资",
            pub_date="2026-07-17",
            amount="10亿元",
        )
        result = run_hook([alert])
        assert result.deductions == {}


class TestSharedHelper:
    def test_extract_event_date_returns_datetime(self):
        issues = []
        alert = make_alert(content="2026年7月17日，星澜智造发布新品", pub_date="2026-07-17")
        event_date = extract_event_date(alert, "daily", FIXED_NOW, issues)
        assert event_date is not None
        assert event_date.day == 17
        assert issues == []
