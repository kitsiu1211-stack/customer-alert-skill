#!/usr/bin/env python3
"""
Customer Alert Format Card - 强制飞书卡片格式化
作用：将 alerts 数据转为飞书卡片 markdown，Agent 必须读取输出并通过 im_message 发送
禁止：Agent 不得跳过此脚本直接发送纯文本
"""

import json
import sys
from datetime import datetime
from pathlib import Path

# 技能根目录加入 sys.path（hooks 包可导入）
_SKILL_DIR = Path(__file__).resolve().parent.parent
for _p in (str(_SKILL_DIR), str(_SKILL_DIR / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# v2.1.0：监控客户数从 config/customers.json 读取（客户清单参数化）
from hooks.config_loader import get as cfg_get

CUSTOMER_COUNT = len(cfg_get("customers"))

def format_card(input_path: str, output_path: str, title: str = None, show_overview: bool = True):
    with open(input_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    # 兼容 alerts.json（alerts）与 evaluator 输出（clean_alerts）两种来源
    alerts = data.get('alerts') or data.get('clean_alerts') or []
    today = datetime.now().strftime('%Y-%m-%d')

    def _field(item, *keys, default=''):
        for k in keys:
            if item.get(k):
                return item[k]
        return default
    
    high_priority = [a for a in alerts if a.get('priority') == 'high']
    medium_priority = [a for a in alerts if a.get('priority') == 'medium']
    
    # 统计
    total = len(alerts)
    high_count = len(high_priority)
    funding = sum(1 for a in alerts if '融资' in a.get('event_type', ''))
    product = sum(1 for a in alerts if '产品' in a.get('event_type', ''))
    partnership = sum(1 for a in alerts if '合作' in a.get('event_type', ''))
    
    # 标题：支持自定义，默认保持日报标题
    card_title = title if title else f"#### 📰 客户资讯早报 · {today}"
    
    lines = []
    lines.append(card_title)
    lines.append("<br>")
    lines.append("")

    # 今日重点
    if high_priority:
        lines.append(f"**🔥 重点动态** <font color=grey>({high_count}条高优)</font>")
        lines.append("")
        for item in high_priority[:3]:
            source_tag = _field(item, 'confidence_tag', default='📰媒体')
            if source_tag and '官方' in source_tag:
                source_tag = '✅官方'
            elif not source_tag or '传闻' in source_tag:
                source_tag = '⚠️传闻'
            else:
                source_tag = '📰媒体'
            summary = _field(item, 'summary', 'content', 'title', default='')
            url = _field(item, 'url', 'source_url', default='#')
            # v2.1.0：<text_tag> 与带引号的 <font> 是 Aily 方言，飞书标准卡片不认——改用加粗+文本
            lines.append(f"**🎯 高优** **{source_tag}** **{item.get('company', '')}** {summary} | <a href='{url}'>查看原文</a>")
            lines.append("<br>")
        lines.append("")
    
    # 数据概览（Heartbeat 模式可关闭）
    # 2026-08-27 修复：优先读取输入 JSON 的 statistics 块（重复过滤/旧闻过滤等由上游统计），
    # 无 statistics 时回退到本函数的实时计算值
    stats = data.get('statistics', {}) if isinstance(data, dict) else {}
    if show_overview:
        lines.append("**📊 数据概览**")
        lines.append("")
        lines.append("| 维度 | 数值 |")
        lines.append("|------|------|")
        lines.append(f"| 监控客户 | {stats.get('监控客户', CUSTOMER_COUNT)}家 |")
        lines.append(f"| 新动态 | {stats.get('新动态', total)}条 |")
        lines.append(f"| 重复过滤 | {stats.get('重复过滤', 0)}条 |")
        if stats.get('旧闻过滤') is not None:
            lines.append(f"| 旧闻过滤 | {stats['旧闻过滤']}条 |")
        lines.append(f"| 融资/收购 | {stats.get('融资/收购', funding)}条 |")
        lines.append(f"| 战略合作 | {stats.get('战略合作', partnership)}条 |")
        lines.append(f"| 产品发布 | {stats.get('产品发布', product)}条 |")
        lines.append("")
        lines.append("---")
        lines.append("<br>")
        lines.append("")
    
    # 动态详情
    if alerts:
        lines.append("**📋 动态详情**")
        lines.append("<br>")
        lines.append("")
        
        for item in alerts:
            company = item.get('company', '')
            priority = item.get('priority', '')
            confidence_tag = _field(item, 'confidence_tag', default='📰媒体')
            if confidence_tag and '官方' in confidence_tag:
                source_tag = '✅官方'
            elif confidence_tag and '传闻' in confidence_tag:
                source_tag = '⚠️传闻'
            else:
                source_tag = '📰媒体'
            summary = _field(item, 'summary', 'content', 'title', default='')
            url = _field(item, 'url', 'source_url', default='#')
            script = _field(item, 'script', 'follow_up_script', default='')
            details = item.get('details', [])
            
            priority_tag = ""
            if priority == 'high':
                priority_tag = " **🎯 高优**"
            elif priority == 'medium':
                priority_tag = " **📈 关注**"

            # v2.1.0：<text_tag>/带引号 <font> 是 Aily 方言，改标准飞书语法（加粗 + 无引号 font）
            lines.append(f"**{company}**{priority_tag} **{source_tag}**")
            lines.append("")
            lines.append(f"<font color=grey>{summary}</font>")
            lines.append("")
            
            for d in details:
                lines.append(f"• {d}")
            lines.append("")
            lines.append(f"<a href='{url}'>查看原文 →</a>")
            lines.append("<br><br>")
            
            if script:
                lines.append("> 💬 **跟进话术**")
                lines.append("> ")
                lines.append(f"> {script}")
                lines.append("")
            
            lines.append("---")
            lines.append("<br>")
            lines.append("")
    
    # 行动建议
    lines.append("**💡 行动建议**")
    lines.append("")
    for i, item in enumerate((high_priority + medium_priority)[:5], 1):
        suggestion = _field(item, 'action_suggestion', 'title', default='建议跟进')
        lines.append(f"{i}. **{item.get('company', '')}**：{suggestion}")
    lines.append("")
    lines.append("---")
    lines.append("<br>")
    lines.append("")
    
    # 质检报告：兼容 evaluator 输出的 total_score 字段
    score = data.get('evaluator_score') or data.get('total_score') or 0
    pass_count = data.get('pass_count', len(alerts))
    # 修复：分数超过100显示100，分数<80显示❌
    display_score = min(score, 100)
    status_icon = "✅" if display_score >= 80 else "❌"
    lines.append(f"<font color=grey>📌 质检报告：话术通过率 {pass_count}/{total} | 原文已附 | 置信度已分级 | 总分 {display_score}/100 {status_icon}</font>")
    
    content = "\n".join(lines)
    
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(content)
    
    print(f"✅ 飞书卡片已生成：{output_path}")
    print(f"📊 共 {total} 条动态，{high_count} 条高优")

if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Customer Alert Card Formatter')
    parser.add_argument('--input', required=True, help='Input alerts JSON path')
    parser.add_argument('--output', required=True, help='Output card markdown path')
    parser.add_argument('--title', default=None, help='Custom card title')
    parser.add_argument('--no-overview', action='store_true', help='Skip data overview section')
    args = parser.parse_args()
    
    format_card(args.input, args.output, title=args.title, show_overview=not args.no_overview)
