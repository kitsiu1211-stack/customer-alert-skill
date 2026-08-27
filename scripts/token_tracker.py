#!/usr/bin/env python3
"""
Token 用量监控脚本
作用：估算每次 customer-alert 执行的 token 消耗并记录到日志

估算模型（基于实际执行流程拆解）：
- 基础开销（读取文件、上下文加载）：~3,500 input + 700 output
- 每次 web_search 调用：~500 input + 300 output
- 每条搜索结果处理（日期验证、过滤）：~500 input + 200 output
- 每条有效动态（话术生成）：~1,000 input + 500 output
- evaluator.py 质检：~1,500 input + 300 output
- format_card.py 生成：~1,000 input + 800 output
"""

import json
import sys
import argparse
from datetime import datetime
from pathlib import Path

# Token 估算模型（单位：tokens）
TOKEN_MODEL = {
    "base_input": 3500,
    "base_output": 700,
    "per_search_input": 500,
    "per_search_output": 300,
    "per_result_input": 500,
    "per_result_output": 200,
    "per_alert_input": 1000,
    "per_alert_output": 500,
    "evaluator_input": 1500,
    "evaluator_output": 300,
    "format_card_input": 1000,
    "format_card_output": 800,
}


def calculate_tokens(searches: int, results: int, alerts: int, silent: bool = False) -> dict:
    """计算估算 token 用量"""
    base_input = TOKEN_MODEL["base_input"]
    base_output = TOKEN_MODEL["base_output"]

    search_input = searches * TOKEN_MODEL["per_search_input"]
    search_output = searches * TOKEN_MODEL["per_search_output"]

    result_input = results * TOKEN_MODEL["per_result_input"]
    result_output = results * TOKEN_MODEL["per_result_output"]

    if silent:
        # 静默：无有效动态，无 evaluator/format_card
        alert_input = 0
        alert_output = 0
        extra_input = 0
        extra_output = 0
    else:
        alert_input = alerts * TOKEN_MODEL["per_alert_input"]
        alert_output = alerts * TOKEN_MODEL["per_alert_output"]
        extra_input = TOKEN_MODEL["evaluator_input"] + TOKEN_MODEL["format_card_input"]
        extra_output = TOKEN_MODEL["evaluator_output"] + TOKEN_MODEL["format_card_output"]

    total_input = base_input + search_input + result_input + alert_input + extra_input
    total_output = base_output + search_output + result_output + alert_output + extra_output
    total = total_input + total_output

    return {
        "input_tokens": total_input,
        "output_tokens": total_output,
        "total_tokens": total,
        "breakdown": {
            "base": {"input": base_input, "output": base_output},
            "searches": {"count": searches, "input": search_input, "output": search_output},
            "results": {"count": results, "input": result_input, "output": result_output},
            "alerts": {"count": alerts, "input": alert_input, "output": alert_output},
            "extra": {"input": extra_input, "output": extra_output},
        }
    }


def log_usage(searches: int, results: int, alerts: int, silent: bool = False):
    """记录 token 用量到日志文件"""
    tokens = calculate_tokens(searches, results, alerts, silent)
    now = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    time_str = now.strftime("%H:%M:%S")

    log_dir = Path.home() / ".aily" / "workspace" / "memory" / "work"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "customer-alerts-token-usage.md"

    # 读取现有内容，判断是否需要新建日期标题
    existing = ""
    if log_file.exists():
        existing = log_file.read_text(encoding="utf-8")

    entry = f"| {time_str} | {searches} | {results} | {alerts} | {'是' if silent else '否'} | {tokens['total_tokens']:,} | {tokens['input_tokens']:,} | {tokens['output_tokens']:,} |\n"

    # 如果是新文件或新的一天，添加表头
    header_needed = False
    if not existing:
        header_needed = True
    elif f"## {date_str}" not in existing:
        header_needed = True

    with open(log_file, "a", encoding="utf-8") as f:
        if header_needed:
            f.write(f"\n## {date_str}\n\n")
            f.write("| 时间 | 搜索次数 | 处理结果 | 有效动态 | 静默 | 总Tokens | Input | Output |\n")
            f.write("|------|---------|---------|---------|------|---------|-------|--------|\n")
        f.write(entry)

    # 同时输出本次用量摘要
    print(f"\n{'='*50}")
    print(f"📊 Token 用量估算 — {time_str}")
    print(f"{'='*50}")
    print(f"搜索次数: {searches} | 处理结果: {results} | 有效动态: {alerts} | 静默: {'是' if silent else '否'}")
    print(f"总 Tokens: {tokens['total_tokens']:,} (Input: {tokens['input_tokens']:,} / Output: {tokens['output_tokens']:,})")
    print(f"{'='*50}")

    return tokens


def main():
    parser = argparse.ArgumentParser(description="Customer Alert Token Tracker")
    parser.add_argument("--searches", type=int, required=True, help="web_search 调用次数")
    parser.add_argument("--results", type=int, required=True, help="处理的搜索结果条数")
    parser.add_argument("--alerts", type=int, default=0, help="生成的有效动态条数")
    parser.add_argument("--silent", action="store_true", help="本次为静默执行（无有效动态）")
    args = parser.parse_args()

    tokens = log_usage(args.searches, args.results, args.alerts, args.silent)
    print(json.dumps(tokens, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
