#!/usr/bin/env python3
"""
research 阶段插件单测：brand_blacklist + date_filter
"""

import pytest
from conftest import FIXED_NOW

from hooks.base import Context, LEVEL_FATAL
from hooks.research.brand_blacklist import BrandBlacklistHook, check_brand_confusion
from hooks.research.date_filter import DateFilterHook


def make_alert(company="星澜智造", content="", title="", pub_date="2026-07-17"):
    return {
        "company": company,
        "event_type": "产品发布",
        "content": content,
        "title": title,
        "pub_date": pub_date,
    }


def make_ctx(alerts, mode="daily"):
    return Context(data={"alerts": alerts}, mode=mode, current_date=FIXED_NOW, config={})


class TestBrandBlacklist:
    def test_lumigear_filtered(self):
        alerts = [
            make_alert(company="澄光创新", content="2026年7月17日，澄光电Lumigear发布新款充电器"),
            make_alert(company="星澜智造", content="2026年7月17日，星澜智造发布新品"),
        ]
        ctx, result_ctx = make_ctx(alerts), None
        result = BrandBlacklistHook().run(ctx)

        assert result.passed is False
        assert result.mutated_ctx is not None
        remaining = result.mutated_ctx.data["alerts"]
        assert len(remaining) == 1
        assert remaining[0]["company"] == "星澜智造"
        assert any(i.level == LEVEL_FATAL and "【品牌混淆】" in i.msg for i in result.issues)

    def test_clean_alerts_untouched(self):
        alerts = [make_alert(content="2026年7月17日，星澜智造发布新品")]
        result = BrandBlacklistHook().run(make_ctx(alerts))
        assert result.passed is True
        assert result.mutated_ctx is None

    def test_check_brand_confusion_helper(self):
        hit, kw = check_brand_confusion(make_alert(company="顺风匣", content="澄光电新品"))
        assert hit is True and kw == "顺风匣"
        hit, _ = check_brand_confusion(make_alert(company="摩衡士", content="对标澄光电"))
        assert hit is False


class TestDateFilter:
    def test_old_news_filtered(self):
        alerts = [
            make_alert(content="2026年7月1日，星澜智造发布旧品", pub_date="2026-07-01"),
            make_alert(content="2026年7月17日，星澜智造发布新品", pub_date="2026-07-17"),
        ]
        result = DateFilterHook().run(make_ctx(alerts))

        assert result.passed is False
        remaining = result.mutated_ctx.data["alerts"]
        assert len(remaining) == 1
        assert "新品" in remaining[0]["content"]

    def test_fuzzy_word_filtered(self):
        alerts = [make_alert(content="星澜智造近日发布新品", pub_date="2026-07-17")]
        result = DateFilterHook().run(make_ctx(alerts))
        assert result.passed is False
        assert result.mutated_ctx.data["alerts"] == []

    def test_all_fresh_untouched(self):
        alerts = [make_alert(content="2026年7月17日，星澜智造发布新品", pub_date="2026-07-17")]
        result = DateFilterHook().run(make_ctx(alerts))
        assert result.passed is True
        assert result.mutated_ctx is None

    def test_heartbeat_mode_stricter(self):
        """心跳模式：pub_date 3 天前被过滤；daily 模式放行"""
        alerts = [make_alert(content="2026年7月15日，星澜智造发布新品", pub_date="2026-07-15")]
        result_hb = DateFilterHook().run(make_ctx(alerts, mode="heartbeat"))
        assert result_hb.passed is False
        result_daily = DateFilterHook().run(make_ctx(alerts, mode="daily"))
        assert result_daily.passed is True
