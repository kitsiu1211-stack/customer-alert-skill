#!/usr/bin/env python3
"""
url_validator 插件单测（含 7/16 假链接拦截案例）

三层验证：可访问性 → 通用页面 → 内容匹配
"""

import pytest
from conftest import FIXED_NOW

from hooks.base import Context, LEVEL_CRITICAL, LEVEL_WARN
from hooks.evaluate.url_validator import (
    UrlValidatorHook,
    is_generic_url,
    verify_url_accessible,
    verify_url_content_match,
)


def make_ctx(alerts):
    return Context(
        data={"alerts": alerts},
        mode="daily",
        current_date=FIXED_NOW,
        config={},
    )


def make_alert(company="拓竹科技", url=None):
    alert = {
        "company": company,
        "event_type": "产品发布",
        "content": "2026年7月16日，拓竹科技发布新品",
        "title": "拓竹科技发布新品",
    }
    if url is not None:
        alert["source_url"] = url
    return alert


class TestGenericUrl:
    """7/16 假链接拦截案例：通用/聚合页面 URL 直接判定不匹配"""

    @pytest.mark.parametrize("url", [
        "http://news.163.com/special/ffad/",   # 7/16 实际案例：网易专题页
        "http://news.163.com/special",
        "https://example.com/channel/tech",
        "https://example.com/topic/3dprint",
        "https://example.com/list.html",
        "https://example.com/index.html",
        "https://example.com/2026-07/",
        "https://example.com/news/",
    ])
    def test_generic_patterns_detected(self, url):
        assert is_generic_url(url) is True

    @pytest.mark.parametrize("url", [
        "https://36kr.com/p/123456789",
        "https://graphiconline.com/business/business-news/blackview-opens-store.html",
        "http://m.toutiao.com/group/7662718190253769226/",
    ])
    def test_article_urls_pass(self, url):
        assert is_generic_url(url) is False

    def test_generic_url_produces_two_critical_one_deduction(self):
        """通用页面 URL：产生【URL为通用页面】+【URL张冠李戴】两个 critical，但只扣一次 10 分"""
        ctx = make_ctx([make_alert(url="http://news.163.com/special/ffad/")])
        result = UrlValidatorHook().run(ctx)

        assert result.deductions == {"completeness": 10}
        criticals = [i for i in result.issues if i.level == LEVEL_CRITICAL]
        msgs = [i.msg for i in criticals]
        assert any("【URL为通用页面】" in m for m in msgs)
        assert any("【URL张冠李戴】" in m for m in msgs)


class TestMissingAndInvalidUrl:
    def test_missing_url(self):
        ctx = make_ctx([make_alert(url=None)])
        result = UrlValidatorHook().run(ctx)
        assert result.deductions == {"completeness": 10}
        assert any("缺少原文链接" in i.msg for i in result.issues)

    def test_invalid_url_format(self):
        ctx = make_ctx([make_alert(url="ftp://example.com/news")])
        result = UrlValidatorHook().run(ctx)
        assert result.deductions == {"completeness": 10}
        assert any("URL格式无效" in i.msg for i in result.issues)


class TestAccessibility:
    def test_js_whitelist_domain_passes_without_network(self):
        """JS 渲染白名单域名直接放行可访问性"""
        assert verify_url_accessible("http://m.toutiao.com/group/123/") is True
        assert verify_url_accessible("https://weibo.com/u/123") is True

    def test_normal_url_accessible_with_stub(self):
        """打桩网络下普通 URL 返回 200 → 可访问"""
        assert verify_url_accessible("https://36kr.com/p/123") is True


class TestContentMatch:
    def test_js_whitelist_skips_content_match(self):
        issues = []
        assert verify_url_content_match(
            "http://m.toutiao.com/group/123/", "拓竹科技", "拓竹科技发布新品", issues
        ) is True
        assert issues == []

    def test_alias_match_passes(self):
        """打桩 graphiconline 返回含 Blackview 的 HTML → 多科电子别名匹配通过"""
        issues = []
        assert verify_url_content_match(
            "https://graphiconline.com/business/blackview.html", "多科电子", "多科电子开店", issues
        ) is True

    def test_no_alias_match_fails(self):
        """打桩默认 HTML 不含公司别名 → 不匹配

        注意：不能用 36kr.com 做用例——2026-08-27 起 36kr 因火山引擎 WAF 反爬
        加入 JS_RENDER_CONTENT_DOMAINS 白名单（跳过内容匹配），直接放行。
        改用非白名单域名 example.com，走完整内容匹配路径。
        """
        issues = []
        assert verify_url_content_match(
            "https://example.com/news/123", "拓竹科技", "拓竹科技发布新品", issues
        ) is False


class TestHookIntegration:
    def test_clean_alert_no_deduction(self):
        """toutiao URL（JS 白名单）→ 无扣分无 issue"""
        ctx = make_ctx([make_alert(url="http://m.toutiao.com/group/123/")])
        result = UrlValidatorHook().run(ctx)
        assert result.passed is True
        assert result.deductions == {}
        assert result.issues == []

    def test_multiple_alerts_accumulate_deductions(self):
        """两条 alert 各有 URL 问题 → 扣分累加"""
        ctx = make_ctx([
            make_alert(company="拓竹科技", url=None),
            make_alert(company="唯迹科技", url="http://news.163.com/special/ffad/"),
        ])
        result = UrlValidatorHook().run(ctx)
        assert result.deductions == {"completeness": 20}
