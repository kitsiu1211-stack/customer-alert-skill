#!/usr/bin/env python3
"""
跨批次去重插件（evaluate 阶段，一票否决维度，10 分）

读取 customer-alerts-history.md 已推送记录，对每条 alert 执行五层匹配：
- 层0  核心实体匹配（最可靠）：产品名/合作方/关键事件词，同公司交集≥2 即重复
- 层0.5 地点锚点匹配（渠道扩张/门店类专用）："城市+商圈"/"城市+事件词"组合锚点，
        同一事件在预告→开业阶段描述差异大但地点锚点不变，交集≥1 即重复
- 层1  去重标记匹配：子串匹配 + token 级重叠（去掉公司名 token 后≥2）
- 层2  内容相似度匹配（SequenceMatcher≥0.35），带城市冲突守卫：
        两条文本提及不同城市时跳过（防止"成都太古里"与"重庆万象城"句式相似误判）
- 层3  关键实体匹配（金额/引号词/动作词/地名/宗地号），交集≥2 即重复

去重周期：融资/收购/IPO/上市终身去重；其他动态 30 天去重。
发现重复 → 该维度 0 分 + fatal issue（总分封顶 79）+ 额外扣总分 10 分，
并标记 item["_is_duplicate"]=True 供输出 duplicates_filtered / clean_alerts。
"""

import os
import re
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher
from typing import Dict, List, Optional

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
from hooks.paths import default_history_path

# 历史文件路径：环境自适应（~/.aily → ~/.hermes → 通用目录），测试/运行时可用 config["history_path"] 覆盖
DEFAULT_HISTORY_PATH = default_history_path()

# 主要城市列表（供地点锚点提取和城市冲突守卫共用，可经 config/customers.json 覆盖）
CITIES = cfg_get("cities")

# 知名商圈/商场/渠道（地点锚点提取，可经配置覆盖）
VENUES = cfg_get("venues")

# 事件锚点词（渠道扩张/门店类，可经配置覆盖）
EVENT_WORDS = cfg_get("event_words")

# 公司品牌别名映射：中文公司名 → 英文品牌名集合
# 这些品牌名是公司自身的商标/品牌，同公司不同新闻必然共现，
# 不能作为去重实体（否则同公司任意两条新闻都会匹配）
# 2026-08-22 修复：COROS 未被排除导致 PACE 4 冰晶配色 vs APEX 4×SATISFY 联名误判重复
# v2.1.0：改从 config/customers.json 读取（company_brand_aliases）
COMPANY_BRAND_ALIASES = cfg_get("company_brand_aliases")


def load_pushed_alerts(history_path: str) -> List[Dict]:
    """
    从 customer-alerts-history.md 加载已推送的动态记录
    解析表格行，提取客户名、事件类型、核心内容、去重标记、日期
    """
    pushed = []
    if not os.path.exists(history_path):
        return pushed

    try:
        with open(history_path, 'r', encoding='utf-8') as f:
            content = f.read()
    except Exception:
        return pushed

    # 匹配表格行：| 客户 | 事件类型 | 核心内容 | 推送时间 | 去重标记 |
    # 也匹配旧格式（无去重标记列）
    lines = content.split('\n')
    current_date = ""
    for line in lines:
        line = line.strip()

        # 提取日期标题 ## 2026-06-30 ...
        date_match = re.match(r'^##\s*(\d{4}-\d{2}-\d{2})', line)
        if date_match:
            current_date = date_match.group(1)
            continue

        # 匹配表格数据行（跳过表头和分隔线）
        if line.startswith('|') and not line.startswith('|---') and not line.startswith('| 客户') and not line.startswith('|---'):
            cells = [c.strip() for c in line.split('|')]
            cells = [c for c in cells if c != '']  # 去掉首尾空cell
            if len(cells) >= 4:
                company = cells[0]
                event_type = cells[1]
                core_content = cells[2]
                push_time = cells[3] if len(cells) > 3 else current_date
                dedup_marker = cells[4] if len(cells) > 4 else ""

                if company and company != '无' and company != '客户':
                    pushed.append({
                        "company": company,
                        "event_type": event_type,
                        "content": core_content,
                        "push_date": current_date,
                        "dedup_marker": dedup_marker
                    })

    return pushed


def extract_location_anchors(text: str) -> set:
    """
    提取地点锚点：城市+商圈/事件组合
    用于渠道扩张、门店开业等地点相关事件的去重
    同一事件在"预告"和"正式开业"阶段描述差异大，但地点锚点不变
    返回格式：{"城市+商圈", "城市+事件词"}
    """
    anchors = set()

    # 知名商圈/商场/渠道（v2.1.0 起从 config/customers.json 读取，可覆盖）
    venues = VENUES

    # 事件锚点词（渠道扩张/门店类，v2.1.0 起从配置读取）
    event_words = EVENT_WORDS

    found_cities = [c for c in CITIES if c in text]
    found_venues = [v for v in venues if v in text]
    found_events = [e for e in event_words if e in text]

    # 城市+商圈组合锚点（最精确，如"重庆+万象城"）
    for city in found_cities:
        for venue in found_venues:
            anchors.add(f"{city}+{venue}")

    # 注意：不使用"城市+事件词"组合锚点。
    # 2026-07-31 修复：原逻辑用事件词（首店/旗舰店/门店等）做城市组合，
    # 但新闻内容常提及多个城市（如"此前已在深圳、上海布局"），导致非事件城市
    # 也生成假锚点（如"深圳+首店"），与历史记录中其他城市的首店事件误匹配。
    # 商圈锚点（城市+具体商场）足够特异，城市+事件词锚点弊大于利，彻底移除。

    return anchors


def extract_core_entities(text: str, company: str = "") -> set:
    """
    从文本中提取核心实体：产品名、品牌名、合作方公司名
    这些实体比动作词更稳定，同一事件的不同描述通常会共享这些实体
    """
    entities = set()

    # 构建公司名排除集：公司中文名+英文名+常见别名都不应作为去重实体
    # 因为同一公司的两篇不同新闻必然共享公司名，这会导致误判
    company_excludes = set()
    if company:
        company_excludes.add(company.lower())
        # 提取公司名中的英文部分（如 "机智连接(PLAUD)" → "plaud"）
        en_parts = re.findall(r'[A-Za-z][A-Za-z0-9]{2,}', company)
        for part in en_parts:
            company_excludes.add(part.lower())

    # 排除公司品牌别名（COROS=高驰运动, PLAUD=机智连接 等）
    # 这些是公司自身商标，同公司不同新闻必然共现，不能作为去重实体
    for alias_company, aliases in COMPANY_BRAND_ALIASES.items():
        if alias_company in company or company in alias_company:
            company_excludes.update(aliases)

    # 通用排除词
    common_excludes = {'the', 'and', 'for', 'with', 'from', 'this', 'that', 'http', 'https', 'www', 'com', 'cn',
                      'ai', 'pro', 'note', 'max', 'air', 'team', 'red', 'dot', 'server', 'ces', 'arr',
                      'buy', 'best', 'mcp', 'app', 'api', 'usb', 'new', 'get', 'set', 'top', 'via',
                      # 通用硬件/技术缩写（2026-08-22 修复：gps/gnss/amoled 等在同公司不同产品
                      # 新闻中必然共现，仅凭它们匹配会导致 PACE 4 冰晶配色 vs APEX 4×SATISFY 误判）
                      'gps', 'gnss', 'amoled', 'oled', 'lcd', 'led', 'nfc', 'ble', 'rtk', 'vrm',
                      'pwm', 'soc', 'mcu', 'pcb', 'ems', 'oem', 'odm', 'fpc', 'pcba', 'wifi',
                      'bluetooth', 'mesh', 'iot', 'dc', 'ac', 'pd', 'qc', 'type'}

    # 提取英文产品名/品牌名（2个以上连续字母）
    en_brands = re.findall(r'[A-Za-z][A-Za-z0-9]{2,}', text)
    for brand in en_brands:
        brand_lower = brand.lower()
        if brand_lower not in common_excludes and brand_lower not in company_excludes:
            entities.add(brand_lower)

    # 提取已知产品/品牌中文名（v2.1.0 起从 config/customers.json 读取）
    known_products = cfg_get("known_products")
    for product in known_products:
        if product.lower() in text.lower() and product.lower() not in company_excludes:
            entities.add(product.lower())

    # 提取合作方/关联公司名（中文2-4字+科技/有限等后缀）
    partner_companies = re.findall(r'([\u4e00-\u9fa5]{2,4}(?:科技|有限|集团|电器|实业|智能|创新|网络))', text)
    entities.update(c.lower() for c in partner_companies)

    # 提取"X+Y"合作模式中的X和Y
    partnership = re.findall(r'([\u4e00-\u9fa5]{2,4})[×x与和]([\u4e00-\u9fa5]{2,4})', text)
    for p in partnership:
        entities.add(p[0].lower())
        entities.add(p[1].lower())

    return entities


def extract_keywords(text: str) -> set:
    """从文本中提取关键词（金额、产品名、专有名词）"""
    keywords = set()

    # 提取金额
    amounts = re.findall(r'[\d.]+亿[元万]?', text)
    keywords.update(amounts)

    # 提取产品名/专有名词（引号内内容）
    quoted = re.findall(r'[""""]([^"""]{2,20})[""""]', text)
    keywords.update(quoted)

    # 提取特定模式：X亿元竞得、入驻X、发布X
    actions = re.findall(r'(竞得|入驻|发布|获评|设立|完成|获批|入选|推出|启动|签署|战略合作|开设|开源|上线|联名|合作|众筹|捐赠|发起|获授|推出|破亿|突破)', text)
    keywords.update(actions)

    # 提取地名+宗地号等特定标识
    locations = re.findall(r'([\u4e00-\u9fa5]{2,6}(?:区|县|市|镇))', text)
    keywords.update(locations)

    # 提取宗地编号
    plot_nums = re.findall(r'[A-Z]\d{3}-\d{4}', text)
    keywords.update(plot_nums)

    return keywords


# 泛动作词表（与 extract_keywords 中 actions 正则一致）：
# 这些词在同公司不同事件中必然高频共现，层3匹配时不能仅凭它们判定同一事件
GENERIC_ACTION_WORDS = {
    '竞得', '入驻', '发布', '获评', '设立', '完成', '获批', '入选', '推出',
    '启动', '签署', '战略合作', '开设', '开源', '上线', '联名', '合作',
    '众筹', '捐赠', '发起', '获授', '破亿', '突破',
}


def normalize_company(name: str) -> str:
    """
    归一化公司名用于跨格式匹配：
    - NFKC：全角括号/空格/字符 → 半角（机智连接（PLAUD） → 机智连接(PLAUD)）
    - 去掉括号及其中内容（机智连接(PLAUD) → 机智连接）
    - 小写化、去空白

    历史教训（2026-07-18 PLAUD 重复推送）：历史记录写作"机智连接(PLAUD)"（半角），
    当日 alert 写作"机智连接（PLAUD）"（全角），精确相等判断直接短路全部五层匹配，
    导致同一 Best Buy 事件 7/17、7/18 连推两次。
    """
    if not name:
        return ""
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r'\([^)]*\)', '', name)  # NFKC 后全角括号已转为半角
    return name.strip().lower()


def same_company(a: str, b: str) -> bool:
    """归一化后相等，或互相包含（应对 '拓竹' vs '拓竹科技' 类写法漂移）"""
    na, nb = normalize_company(a), normalize_company(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    shorter, longer = (na, nb) if len(na) <= len(nb) else (nb, na)
    return len(shorter) >= 2 and shorter in longer


def check_duplicate(alert: Dict, pushed_alerts: List[Dict], current_date: datetime) -> Optional[Dict]:
    """
    检查单条alert是否与已推送记录重复（五层匹配策略，见模块 docstring）

    去重周期：
    - 融资/收购/IPO：终身去重
    - 其他动态：30天去重

    注意：is_funding 检查同时覆盖当前 alert 和历史记录的 event_type，
    以及两者内容中的融资关键词。防止同一融资事件因 event_type 分类不同
    （如"融资" vs "里程碑"）而绕过终身去重（2026-08-06 事故修复）。
    """
    company = alert.get("company", "")
    content = alert.get("content", "") + " " + alert.get("title", "")
    event_type = alert.get("event_type", "")
    # 融资关键词：同时检查 event_type 和内容文本
    FUNDING_KEYWORDS = ["融资", "收购", "IPO", "上市", "领投", "跟投", "轮融资", "A轮", "B轮", "C轮", "D轮", "天使轮", "种子轮", "Pre-IPO"]
    is_funding = any(kw in event_type for kw in FUNDING_KEYWORDS) or any(kw in content for kw in FUNDING_KEYWORDS)

    for historical in pushed_alerts:
        # 不同公司，跳过（归一化比较：全角/半角括号、括号备注、大小写不敏感）
        if not same_company(historical["company"], company):
            continue

        # 检查去重周期：当前 alert 或历史记录任一是融资类 → 终身去重
        hist_event_type = historical.get("event_type", "")
        hist_content = historical.get("content", "")
        hist_is_funding = any(kw in hist_event_type for kw in FUNDING_KEYWORDS) or any(kw in hist_content for kw in FUNDING_KEYWORDS)
        if not (is_funding or hist_is_funding) and historical.get("push_date"):
            try:
                push_date = datetime.strptime(historical["push_date"], "%Y-%m-%d")
                days_since_pushed = (current_date - push_date).days
                if days_since_pushed > 30:
                    continue  # 超过去重周期，不视为重复
            except:
                pass  # 日期解析失败，继续检查

        hist_content = historical.get("content", "")

        # 层0：核心实体匹配（最可靠）
        # 传入公司名以排除公司名本身（同一公司不同事件必然共享公司名）
        alert_entities = extract_core_entities(content, company)
        hist_entities = extract_core_entities(hist_content, company)
        if alert_entities and hist_entities:
            overlap = alert_entities & hist_entities
            # 同公司+核心实体交集≥2 → 极大概率是同一事件
            if len(overlap) >= 2:
                # 城市冲突守卫（2026-08-15 修复）：产品型号（X2D/P2S/H2D 等）在同公司
                # 不同门店开业新闻中必然共现，仅凭型号交集会把"广州首店"误判为"重庆首店"
                # 的重复。与层2一致：两条文本提及不同城市且无交集时，跳过层0匹配。
                alert_cities_l0 = {c for c in CITIES if c in content}
                hist_cities_l0 = {c for c in CITIES if c in hist_content}
                if alert_cities_l0 and hist_cities_l0 and not (alert_cities_l0 & hist_cities_l0):
                    pass  # 不同城市，不视为重复，继续下一层
                else:
                    return historical

        # 层0.5：地点锚点匹配（渠道扩张/门店类事件专用）
        # 同一事件在不同阶段（预告→开业）描述差异大，但地点锚点不变
        alert_loc_anchors = extract_location_anchors(content)
        hist_loc_anchors = extract_location_anchors(hist_content)
        if alert_loc_anchors and hist_loc_anchors:
            loc_overlap = alert_loc_anchors & hist_loc_anchors
            # 组合锚点本身已很具体（城市+商圈），交集≥1即重复
            if loc_overlap:
                return historical

        # 层1：去重标记匹配（改进：提取标记中的关键token比较）
        # 优先使用 alert 自带的 dedup_marker（更具体），避免 company+event_type 过于宽泛导致误判
        alert_marker = alert.get("dedup_marker") or f"{company}-{event_type}"
        hist_marker = historical.get("dedup_marker", "")
        if hist_marker:
            # 直接子串匹配（保留原有逻辑）
            if hist_marker in alert_marker or alert_marker in hist_marker:
                return historical
            # token级匹配：将标记拆分为token，比较重叠度
            alert_tokens = set(re.split(r'[-+]', alert_marker.lower()))
            hist_tokens = set(re.split(r'[-+]', hist_marker.lower()))
            token_overlap = alert_tokens & hist_tokens
            # 去掉公司名token后，如果还有≥2个token重叠，视为重复
            token_overlap -= {company.lower()}
            if len(token_overlap) >= 2:
                return historical

        # 层2：内容相似度匹配（SequenceMatcher，降低阈值至0.35）
        # 城市冲突守卫：如果两条文本提及不同城市，是不同事件，跳过相似度匹配
        # （防止"成都首店落地太古里"和"重庆首店落地万象城"因句式相似被误判）
        alert_cities = {c for c in CITIES if c in content}
        hist_cities = {c for c in CITIES if c in hist_content}
        if alert_cities and hist_cities and not (alert_cities & hist_cities):
            pass  # 不同城市，不视为重复
        else:
            similarity = SequenceMatcher(None, content.lower(), hist_content.lower()).ratio()
            if similarity >= 0.35:
                return historical

        # 层3：关键实体匹配（扩展动作词）
        # 防误判（2026-07-21 修复）：交集≥2 时要求至少 1 个非泛动作词。
        # 事故：拓竹×meland 亲子乐园合作被 7-9 影石 MakerWorld 记录拦截，
        # 交集仅为 {"联名","合作"} 两个泛动作词——此类词在同公司不同事件中必然高频共现，
        # 仅靠它们命中会阻塞该客户 30 天内所有合作类新闻。
        alert_keywords = extract_keywords(content)
        hist_keywords = extract_keywords(hist_content)
        if alert_keywords and hist_keywords:
            overlap = alert_keywords & hist_keywords
            specific_overlap = overlap - GENERIC_ACTION_WORDS
            if len(overlap) >= 2 and specific_overlap:
                return historical

    return None


class DedupHook(Hook):
    """跨批次去重质检插件：发现重复 → 维度 0 分 + fatal（总分封顶 79）+ 总分额外扣 10"""

    name = "dedup"
    stage = STAGE_EVALUATE
    timing = TIMING_PRE
    weight = 10
    dimension = "dedup_check"
    priority = 40

    def run(self, ctx: Context) -> HookResult:
        history_path = ctx.config.get("history_path") or DEFAULT_HISTORY_PATH
        pushed_alerts = load_pushed_alerts(history_path)

        issues: List[Issue] = []
        duplicates_found = 0

        for item in ctx.data.get("alerts", []):
            dup = check_duplicate(item, pushed_alerts, ctx.current_date)
            if dup:
                duplicates_found += 1
                item["_is_duplicate"] = True
                issues.append(Issue(
                    LEVEL_FATAL,
                    f"【跨批次重复】{item.get('company')} - 与{dup.get('push_date','')}已推送记录重复：{dup.get('content','')[:50]}...",
                    "直接丢弃该条动态",
                ))

        deductions = {}
        if duplicates_found > 0:
            # 维度 0 分 + 总分额外扣 10（与 v1.7.0 公式 min(total-10, 79) 一致）
            deductions = {"dedup_check": 10, "total": 10}
            issues.append(Issue(LEVEL_WARN, f"发现{duplicates_found}条重复动态，已标记丢弃"))

        return HookResult(
            passed=duplicates_found == 0,
            score=0 if duplicates_found else 100,
            issues=issues,
            deductions=deductions,
        )
