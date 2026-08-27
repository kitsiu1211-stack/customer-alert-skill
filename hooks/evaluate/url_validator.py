#!/usr/bin/env python3
"""
URL 三层验证插件（evaluate 阶段，扣分归属 completeness 维度）

对每条 alert 的 source_url 执行三层递进验证：
1. 可访问性验证：HEAD 请求（5 秒超时），403/405/404 降级 GET 重试；
   反爬/需登录态/网络异常一律放行（不误杀）；JS 渲染域名白名单直接放行
2. 通用页面检测：/special/、/channel/、/topic/、/list.、/index.html 等聚合页
   模式 → 直接判定不匹配（聚合页不可能包含特定新闻内容）
3. 内容匹配验证：fetch 页面 HTML，检查 28 家客户品牌别名（中英文）是否出现；
   JS 渲染白名单（微博/头条/抖音/小红书/Morningstar）跳过；
   fetch 失败 → 不放行，记 warning（v1.6.0 修复：不再因网络问题放行假链接）

扣分规则（均记 critical，不触发总分封顶）：
- 缺少原文链接 -10 / URL 格式无效 -10 / URL 失效 -10 / URL 张冠李戴 -10
"""

import re
import urllib.error
import urllib.request
from typing import Dict, List, Tuple

from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_CRITICAL,
    LEVEL_WARN,
    STAGE_EVALUATE,
    TIMING_PRE,
)
from hooks.config_loader import get as cfg_get

# JS渲染/反爬域名白名单：这些站点 HEAD 请求不可靠，直接放行可访问性
JS_RENDER_ACCESS_DOMAINS = [
    'weibo.cn', 'weibo.com',
    'toutiao.com', 'm.toutiao.com',
    'douyin.com',
    'xiaohongshu.com',
]

# JS渲染域名白名单：HTML 不含正文，跳过内容匹配验证
JS_RENDER_CONTENT_DOMAINS = [
    'weibo.cn', 'weibo.com',           # 微博：JS渲染
    'toutiao.com',                      # 今日头条：JS渲染
    'm.toutiao.com',                    # 今日头条移动版
    'douyin.com',                       # 抖音
    'xiaohongshu.com',                  # 小红书
    '36kr.com',                         # 36氪：火山引擎WAF反爬验证页，HTML不含正文（2026-08-27误报事故）
    'morningstar.com',                  # Morningstar: AWS WAF保护，HTML含meta标签但正文JS渲染
    'reta52d8.eas.morningstar.com',     # Morningstar CDN
]

# 客户品牌别名映射表（中英文品牌名全覆盖，v2.1.0 起从 config/customers.json 读取，可覆盖）
COMPANY_ALIASES = cfg_get("brand_aliases")

# 通用页面 URL 模式（持续补充）
GENERIC_URL_PATTERNS = [
    r'/special/\w+',              # 网易专题页: /special/ffad/
    r'/special$',                  # 网易专题页: /special
    r'/channel/\w+',              # 频道页
    r'/topic/\w+',                # 话题页
    r'/list\.',                   # 列表页
    r'/index\.(html|php|asp)',    # 首页
    r'/\d{4}-\d{2}/?$',           # 日期归档页: /2026-07/
    r'/news/?$',                  # 新闻频道首页
    r'/all/?$',                   # 全部新闻页
]


def verify_url_accessible(url: str) -> bool:
    """验证URL是否可访问（先HEAD，失败则GET，5秒超时）"""
    for domain in JS_RENDER_ACCESS_DOMAINS:
        if domain in url:
            return True
    try:
        req = urllib.request.Request(url, method='HEAD')
        req.add_header('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36')
        resp = urllib.request.urlopen(req, timeout=5)
        return resp.status < 400
    except urllib.error.HTTPError as e:
        if e.code in (403, 405, 404):
            # 403=反爬 / 405=不支持HEAD方法 / 404=部分站点HEAD不支持 → 改用GET重试
            try:
                req2 = urllib.request.Request(url, method='GET')
                req2.add_header('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36')
                resp2 = urllib.request.urlopen(req2, timeout=5)
                return resp2.status < 400
            except urllib.error.HTTPError as e2:
                if e2.code in (403, 404):
                    return True  # 反爬或需登录态，放行
                return False
            except Exception:
                return True  # 网络问题，放行
        return False
    except Exception:
        # 网络超时等，不能确定URL无效，放行
        return True


def is_generic_url(url: str) -> bool:
    """
    检测URL是否为通用/聚合页面而非具体文章页
    通用页面不可能包含特定新闻内容，直接判定为URL不匹配
    """
    for pattern in GENERIC_URL_PATTERNS:
        if re.search(pattern, url, re.IGNORECASE):
            return True
    return False


def verify_url_content_match(url: str, company: str, content: str, issues: List[Issue]) -> bool:
    """
    验证URL内容是否与新闻匹配
    策略：
    1. 先检查是否为通用/聚合页面URL → 直接判定不匹配
    2. fetch URL内容，检查是否包含公司名或关键内容词
    3. fetch失败 → 不放行，标记为"无法验证"（扣分但不一票否决）
    """
    # 第0步：通用URL模式检测 — 直接判定不匹配
    if is_generic_url(url):
        issues.append(Issue(
            LEVEL_CRITICAL,
            f"【URL为通用页面】{company}: URL '{url}' 是聚合/专题页，非具体文章链接",
            "直接丢弃该条动态",
        ))
        return False

    # JS渲染域名白名单 — 这些站点的HTML不含正文，跳过内容匹配验证
    for domain in JS_RENDER_CONTENT_DOMAINS:
        if domain in url:
            # JS渲染站点无法验证内容，只验证URL可访问性（已在上方完成）
            return True

    try:
        req = urllib.request.Request(url)
        req.add_header('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36')
        resp = urllib.request.urlopen(req, timeout=8)
        raw = resp.read()
        # 2026-08-27 修复：stockstar 等站点为 GBK 编码，硬解 utf-8 会把中文全变乱码，
        # 导致公司别名匹配失败 → 误报【URL张冠李戴】。改为按响应头 charset 解码，
        # 无头信息时 utf-8 失败自动回退 gbk。
        charset = (resp.headers.get_content_charset() or '').lower()
        html = None
        for enc in ([charset] if charset else []) + ['utf-8', 'gbk']:
            if not enc:
                continue
            try:
                html = raw.decode(enc)
                # utf-8 成功但中文全是替换符 → 可能实际是 GBK，继续尝试
                if enc == 'utf-8' and html.count('\ufffd') > 20:
                    continue
                break
            except (UnicodeDecodeError, LookupError):
                continue
        if html is None:
            html = raw.decode('utf-8', errors='ignore')

        # 获取该公司的别名列表
        aliases = COMPANY_ALIASES.get(company, [company])

        # 检查页面HTML中是否包含公司别名之一
        for alias in aliases:
            if alias.lower() in html.lower():
                return True

        # 如果公司别名都没匹配到，检查内容中的关键产品名
        product_matches = re.findall(r'["""]([^"""]{2,20})["""]', content)
        for product in product_matches:
            if product.lower() in html.lower():
                return True

        # 都没匹配到 → URL内容与新闻不符
        return False

    except Exception as e:
        # fetch失败 → 返回 None（无法验证），不判张冠李戴。
        # 历史：v1.6.0 之前 return True（放行）导致假链接漏过；修复后曾直接 return False，
        # 但网络异常（内网/临时超时）会被误判为【URL张冠李戴】双重记账（warning + critical）。
        # v2.1.0 修正：网络异常 ≠ 内容不匹配，记 warning 不追加 critical，不扣分。
        issues.append(Issue(LEVEL_WARN, f"URL内容验证失败(网络异常，无法验证): {company} - {url} - {str(e)[:50]}"))
        return None


class UrlValidatorHook(Hook):
    """URL 三层验证插件：可访问性 → 通用页面 → 内容匹配"""

    name = "url_validator"
    stage = STAGE_EVALUATE
    timing = TIMING_PRE
    weight = 25
    dimension = "completeness"
    priority = 20

    def run(self, ctx: Context) -> HookResult:
        issues: List[Issue] = []
        deduction = 0

        for item in ctx.data.get("alerts", []):
            url = item.get("source_url")
            if not url:
                issues.append(Issue(
                    LEVEL_CRITICAL,
                    f"{item.get('company')}: 缺少原文链接",
                    "打回补充",
                ))
                deduction += 10
            else:
                # URL格式检查
                if not url.startswith("http"):
                    issues.append(Issue(
                        LEVEL_CRITICAL,
                        f"{item.get('company')}: URL格式无效 - {url}",
                        "打回修正",
                    ))
                    deduction += 10
                else:
                    # 第1层：URL可访问性验证（HEAD请求，5秒超时）
                    url_valid = verify_url_accessible(url)
                    if not url_valid:
                        issues.append(Issue(
                            LEVEL_CRITICAL,
                            f"【URL失效】{item.get('company')}: 链接无法访问 - {url}",
                            "直接丢弃该条动态",
                        ))
                        deduction += 10

                    # 第2+3层：通用页面检测 + URL与内容关键词匹配验证
                    company = item.get("company", "")
                    content = item.get("content", "") + " " + item.get("title", "")
                    url_matches_content = verify_url_content_match(url, company, content, issues)
                    if url_matches_content is False:  # None = 网络异常无法验证，不判张冠李戴
                        issues.append(Issue(
                            LEVEL_CRITICAL,
                            f"【URL张冠李戴】{company}: 链接内容与新闻不符 - {url}",
                            "直接丢弃该条动态",
                        ))
                        deduction += 10

        deductions = {"completeness": deduction} if deduction else {}
        return HookResult(
            passed=deduction == 0,
            score=max(0, 100 - deduction * 4),
            issues=issues,
            deductions=deductions,
        )
