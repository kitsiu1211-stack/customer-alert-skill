#!/usr/bin/env python3
"""
分析客户动态重要性并生成跟进建议
包含严格的时间戳校验，过滤旧闻

⚠️ LEGACY（v2.1.0 标注）：本脚本是 v1.x 时代的独立实现，v2.0 起已被
hooks/research/date_filter.py + hooks/evaluate/info_accuracy.py 取代。
两套日期/时效逻辑行为不一致（v1 缺少部分模糊时间词、日期模式要求动词跟随等），
Agent 请勿再调用本脚本做预过滤——以 hooks/ 插件为准。
保留仅作历史参考。
"""
import json
import sys
import re
from datetime import datetime, timedelta

# 重要性评分规则
IMPORTANCE_RULES = {
    "high": {
        "keywords": ["融资", "B轮", "C轮", "D轮", "IPO", "上市", "并购", "战略合作", "CEO", "CTO", "高管", "创始人"],
        "min_amount": 100000000,  # 1亿
        "score": 10
    },
    "medium": {
        "keywords": ["产品发布", "新品", "A轮", "天使轮", "获奖", "展会", "扩张", "出海"],
        "score": 5
    },
    "low": {
        "keywords": ["招聘", "办公", "日常", "活动"],
        "score": 1
    }
}

# 时效性规则（单位：天）- 与SKILL.md保持一致
FRESHNESS_RULES = {
    "融资": 7,        # 融资/收购/IPO 仅7天有效期
    "收购": 7,
    "IPO": 7,
    "上市": 7,
    "产品发布": 14,
    "战略合作": 14,
    "人事变动": 14,
    "业绩": 14,
    "default": 7      # 默认7天，更严格
}

# 模糊时间词 - 高风险，直接丢弃
VAGUE_TIME_KEYWORDS = [
    "近日", "日前", "前不久", " recently", " recently ",
    "去年", "前年", "去年底", "前年底",
    "几个月前", "几周前", "几天前",
    "于日前", "于近日"
]

def extract_event_date(text, title="", pub_date=None):
    """
    从文本中提取事件实际发生时间
    返回 datetime 对象或 None
    
    参数:
        text: 文章内容
        title: 标题
        pub_date: 网页发布时间（YYYY-MM-DD格式），必须传入
    """
    combined_text = title + " " + text
    
    # 第0步：检测模糊时间词 - 发现即返回None，禁止推断
    vague_time_keywords = ["近日", "日前", "前不久", "最近", "几周前", "几个月前"]
    for keyword in vague_time_keywords:
        if keyword in combined_text:
            # 模糊时间词 = 无法确定事件实际时间，直接丢弃
            return None
    
    # 匹配模式："于2026年5月完成"、"2026年10月"、"2026年4月14日"等
    # 注意：只接受2026年的日期（当前年份）
    patterns = [
        r"于?(2026)年(\d{1,2})月(?:份)?(?:\d{1,2}[日号])?(?:完成|宣布|发布|获得)",
        r"(2026)年(\d{1,2})月(?:份)?(?:完成|获得|发布|宣布)",
        r"(2026)[\.\-\/](\d{1,2})(?:[\.\-/](\d{1,2}))?",
    ]
    
    event_date = None
    for pattern in patterns:
        matches = re.findall(pattern, combined_text)
        for match in matches:
            try:
                year = int(match[0])
                month = int(match[1])
                day = int(match[2]) if len(match) > 2 and match[2] else 1
                
                # 只接受2026年的日期（当前年份）
                if year == 2026 and 1 <= month <= 12 and 1 <= day <= 31:
                    event_date = datetime(year, month, day)
                    break
            except (ValueError, IndexError):
                continue
        if event_date:
            break
    
    # 第4步：SEO重发陷阱检测 - 网页发布时间 vs 事件时间
    if pub_date and event_date:
        try:
            pub_date_obj = datetime.strptime(pub_date, "%Y-%m-%d")
            gap_days = (pub_date_obj - event_date).days
            # 如果网页发布比事件晚30天以上，可能是旧闻重发
            if gap_days > 30:
                # SEO重发陷阱 - 内容日期与发布日期差距过大
                return None
        except:
            pass
    
    return event_date

def contains_vague_time(text, title=""):
    """
    检测是否包含模糊时间词
    返回 (bool, matched_keyword)
    """
    combined_text = title + " " + text
    for keyword in VAGUE_TIME_KEYWORDS:
        if keyword in combined_text:
            return True, keyword
    return False, None

def check_freshness(news_item, news_pub_date=None):
    """
    检查动态时效性
    返回 (is_fresh: bool, event_date: datetime, max_age_days: int, reject_reason: str)
    
    关键规则：
    1. 必须传入网页发布时间 (news_pub_date)，否则直接丢弃
    2. 网页发布时间距今天>7天 → 直接丢弃（SEO重发）
    3. 内容含模糊时间词 → 直接丢弃
    4. 事件日期与网页发布日期差距>30天 → 直接丢弃（旧闻重发）
    """
    title = news_item.get("title", "")
    text = news_item.get("summary", "")
    
    # === 第0步：强制要求网页发布时间 ===
    if not news_pub_date:
        return False, None, 0, "缺少网页发布时间(pub_date)，无法验证时效性"
    
    try:
        pub_date = datetime.strptime(news_pub_date, "%Y-%m-%d")
    except:
        return False, None, 0, "网页发布时间格式错误"
    
    # === 第1步：检查网页发布时间本身是否过期 ===
    now = datetime.now()
    pub_age_days = (now - pub_date).days
    if pub_age_days > 7:
        return False, None, 0, f"网页发布于{pub_age_days}天前({news_pub_date})，超过7天有效期"
    
    # === 第2步：检测模糊时间词（高风险）===
    has_vague, vague_keyword = contains_vague_time(text, title)
    if has_vague:
        return False, None, 0, f"包含模糊时间词'{vague_keyword}'，无法确定事件实际时间"
    
    # === 第3步：检测旧年份（2025年或更早）===
    old_year_pattern = r"(202[0-5])年"
    old_year_matches = re.findall(old_year_pattern, title + " " + text)
    if old_year_matches:
        return False, None, 0, f"包含旧年份{old_year_matches[0]}年，事件已过期"
    
    # === 第4步：判断事件类型 ===
    event_type = "default"
    if "融资" in title or "融资" in text:
        event_type = "融资"
    elif "收购" in title or "并购" in text:
        event_type = "收购"
    elif "IPO" in title or "上市" in title:
        event_type = "IPO"
    elif "产品" in title or "发布" in title or "新品" in title:
        event_type = "产品发布"
    elif "合作" in title or "战略" in title:
        event_type = "战略合作"
    elif "人事" in title or "CEO" in title or "高管" in title:
        event_type = "人事变动"
    elif "业绩" in title or "财报" in title or "营收" in title:
        event_type = "业绩"
    
    max_age_days = FRESHNESS_RULES.get(event_type, FRESHNESS_RULES["default"])
    
    # === 第5步：提取事件实际发生时间（传入网页发布时间用于交叉验证）===
    event_date = extract_event_date(text, title, news_pub_date)
    
    if event_date is None:
        # 无法确定事件时间 → 默认丢弃（宁可漏报，不误报旧闻）
        return False, None, max_age_days, "无法提取事件实际发生时间（含模糊时间词或无2026年明确日期）"
    
    # === 第6步：计算事件与当前日期的天数差 ===
    age_days = (now - event_date).days
    
    is_fresh = age_days <= max_age_days
    
    if not is_fresh:
        return False, event_date, max_age_days, f"事件已发生{age_days}天，超过有效期{max_age_days}天"
    
    # === 第7步：交叉验证 - 事件时间 vs 网页发布时间 ===
    gap_days = (pub_date - event_date).days
    if gap_days > 30:
        return False, event_date, max_age_days, f"网页发布({news_pub_date})比事件({event_date.strftime('%Y-%m-%d')})晚{gap_days}天，疑似旧闻重发"
    
    return True, event_date, max_age_days, "通过"

def analyze_importance(news_item):
    """分析单条动态的重要性"""
    text = news_item.get("title", "") + " " + news_item.get("summary", "")
    text = text.lower()
    
    # 检查高优先级关键词
    for keyword in IMPORTANCE_RULES["high"]["keywords"]:
        if keyword in text:
            return "high", IMPORTANCE_RULES["high"]["score"]
    
    # 检查中优先级关键词
    for keyword in IMPORTANCE_RULES["medium"]["keywords"]:
        if keyword in text:
            return "medium", IMPORTANCE_RULES["medium"]["score"]
    
    # 默认低优先级
    return "low", IMPORTANCE_RULES["low"]["score"]

def generate_follow_up_suggestion(customer_name, news_item, importance):
    """生成跟进建议"""
    title = news_item.get("title", "")
    
    suggestions = {
        "high": [
            f"立即跟进：{customer_name}发生重大变动，建议24小时内联系",
            "准备贺信/祝贺话术，建立情感连接",
            "了解具体细节，寻找合作切入点"
        ],
        "medium": [
            f"本周跟进：{customer_name}有新动态，建议本周内联系",
            "关注后续发展，适时切入话题"
        ],
        "low": [
            f"记录备查：{customer_name}有常规动态，可纳入下次沟通话题"
        ]
    }
    
    return suggestions.get(importance, suggestions["low"])

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python analyze_customer_news.py '<json_string>'")
        sys.exit(1)
    
    try:
        news_data = json.loads(sys.argv[1])
        results = []
        filtered_out = []  # 记录被过滤的旧闻
        
        for item in news_data:
            # 提取新闻发布日期（如有）
            news_pub_date = item.get("pub_date")  # 格式: "2026-05-29"
            
            # 第一步：时效性检查（更严格）
            is_fresh, event_date, max_age, reject_reason = check_freshness(item, news_pub_date)
            
            if not is_fresh:
                # 记录被过滤的原因
                filter_reason = {
                    "customer": item.get("customer"),
                    "title": item.get("title"),
                    "reason": reject_reason,
                    "event_date": event_date.strftime("%Y-%m-%d") if event_date else "未知",
                    "max_allowed_days": max_age if max_age else "N/A",
                    "actual_age_days": (datetime.now() - event_date).days if event_date else "N/A"
                }
                filtered_out.append(filter_reason)
                continue  # 跳过旧闻
            
            # 第二步：重要性分析
            importance, score = analyze_importance(item)
            suggestions = generate_follow_up_suggestion(
                item.get("customer", "未知客户"),
                item,
                importance
            )
            
            result_item = {
                "customer": item.get("customer"),
                "title": item.get("title"),
                "importance": importance,
                "score": score,
                "suggestions": suggestions,
                "event_date": event_date.strftime("%Y-%m-%d") if event_date else None,
                "timestamp": datetime.now().isoformat()
            }
            results.append(result_item)
        
        # 按重要性排序
        results.sort(key=lambda x: x["score"], reverse=True)
        
        # 输出结果，包含过滤统计
        output = {
            "valid_news": results,
            "filtered_out": filtered_out,
            "stats": {
                "total_input": len(news_data),
                "valid_count": len(results),
                "filtered_count": len(filtered_out),
                "filter_rate": f"{len(filtered_out)/len(news_data)*100:.1f}%" if news_data else "0%"
            }
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
        
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
