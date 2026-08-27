#!/usr/bin/env python3
"""
Customer Alert Evaluator v2.0 — 薄壳（Hook 化重构）

CLI 与 v1.7.0 完全一致：
    python3 scripts/evaluator.py --input x.json --output y.json [--mode daily|heartbeat]

实际质检逻辑由 hooks/evaluate/ 插件执行（dedup / url_validator / info_accuracy /
quality_checks），本文件只负责：解析 CLI → 构建 Context → 调引擎跑 evaluate 阶段
→ 按 v1.7.0 格式汇总输出（评分规则、阈值、退出码原样保留）。
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

# 技能根目录与 scripts 目录加入 sys.path，保证 hooks / engine 可导入
_SKILL_DIR = Path(__file__).resolve().parent.parent
for _p in (str(_SKILL_DIR), str(_SKILL_DIR / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine import HookEngine
from hooks.base import Context

# 五维度满分配置（与 v1.7.0 一致：50+25+15+10+10，展示基线 100 分）
DIMENSIONS = {
    "info_accuracy": 50,
    "completeness": 25,
    "script_quality": 15,
    "format_compliance": 10,
    "dedup_check": 10,
}


def get_conclusion(total_score: int) -> str:
    """获取质检结论"""
    if total_score >= 90:
        return "✅ 通过"
    elif total_score >= 80:
        return "⚠️ 警告"
    else:
        return "❌ 打回（禁止发送）"


def get_action(total_score: int) -> str:
    """获取处理动作"""
    if total_score >= 90:
        return "进入发送流程"
    elif total_score >= 80:
        return "根据警告项优化 → 再次质检 → 通过后发送"
    else:
        return "严重问题需人工复核，禁止自动发送"


def evaluate(data: dict, mode: str = "daily", config: dict = None, current_date: datetime = None) -> dict:
    """执行五维度质检（含跨批次去重），返回与 v1.7.0 完全一致的报告结构

    current_date: 可注入的当前时间（测试用）；CLI 调用时不传，取 datetime.now()
    """
    ctx = Context(
        data=data,
        mode=mode,
        current_date=current_date or datetime.now(),
        config=config or {},
    )
    engine = HookEngine(dimensions=DIMENSIONS, fatal_cap=79)
    ctx, results = engine.run_stage("evaluate", "pre", ctx)
    dim_scores, total_score, errors, warnings = engine.aggregate(results)

    return {
        "total_score": total_score,
        "dimension_scores": dim_scores,
        "errors": errors,
        "warnings": warnings,
        "duplicates_filtered": [d for d in data.get("alerts", []) if d.get("_is_duplicate")],
        "clean_alerts": [a for a in data.get("alerts", []) if not a.get("_is_duplicate")],
        "conclusion": get_conclusion(total_score),
        "action": get_action(total_score),
    }


def main():
    parser = argparse.ArgumentParser(description='Customer Alert Evaluator')
    parser.add_argument('--input', required=True, help='Input alerts JSON path')
    parser.add_argument('--output', required=True, help='Output report JSON path')
    parser.add_argument('--mode', default='daily', choices=['daily', 'heartbeat'],
                        help='daily=定时任务(7天), heartbeat=心跳(48小时)')
    args = parser.parse_args()

    input_file = args.input
    output_file = args.output

    try:
        with open(input_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        print(f"Error reading input file: {e}")
        sys.exit(1)

    result = evaluate(data, mode=args.mode)

    # 输出质检报告
    print("=" * 50)
    print("Evaluator 质检报告")
    print("=" * 50)
    print(f"总分：{result['total_score']}/100")
    print(f"\n维度得分：")
    print(f"  • 信息准确性：{result['dimension_scores']['info_accuracy']}/50")
    print(f"  • 完整性：{result['dimension_scores']['completeness']}/25")
    print(f"  • 话术质量：{result['dimension_scores']['script_quality']}/15")
    print(f"  • 格式合规：{result['dimension_scores']['format_compliance']}/10")
    print(f"  • 跨批次去重：{result['dimension_scores'].get('dedup_check', 'N/A')}/10 (一票否决)")

    if result.get('duplicates_filtered'):
        print(f"\n🔁 已过滤重复动态：{len(result['duplicates_filtered'])}条")

    if result['errors']:
        print(f"\n❌ 严重错误：")
        for error in result['errors']:
            print(f"  [{error['severity']}] {error['message']}")
            print(f"    → {error['action']}")

    if result['warnings']:
        print(f"\n⚠️ 警告：")
        for warning in result['warnings']:
            print(f"  • {warning}")

    print(f"\n结论：{result['conclusion']}")
    print(f"处理动作：{result['action']}")
    print("=" * 50)

    # 保存详细报告
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    # 如果总分<80，返回非零退出码阻止发送
    if result['total_score'] < 80:
        sys.exit(1)


if __name__ == "__main__":
    main()
