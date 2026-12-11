#!/usr/bin/env python3
"""
Customer Alert Send Card — 硬门禁发送脚本（v2.1 新增）

根因（2026-08-05 事故）：evaluator.py 已在评分<80时 exit(1)，但 Agent 在
心跳会话中绕过 evaluator 直接调用 lark-cli im +messages-send，导致 0/100 ❌
的卡片仍被推送（示例客户的同一新闻在 16:00 与 17:59 被重复推送）。

本脚本是**硬约束**：读取 evaluator 输出 JSON 的 total_score，<80 物理阻止发送。
SKILL.md 强制要求：发送卡片必须经本脚本，禁止 Agent 直接调 lark-cli im。

用法：
    python3 scripts/send_card.py \\
        --eval-json eval_result.json \\
        --card-json card.json \\
        --user-id <open_id>          # 单聊发送
        # 或 --chat-id <chat_id>     # 群聊发送
        [--as bot]                   # 身份（默认 bot）

退出码：
    0  发送成功
    1  被门禁拦截（评分<80 / 缺少 evaluator 报告 / 无可发送 alert）
    2  lark-cli 调用失败
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path

THRESHOLD = 80  # 评分阈值，<80 禁止发送（与 SKILL.md / evaluator.py 一致）


def blocked(reason: str) -> int:
    """打印拦截信息并退出 1"""
    print(f"⛔ SEND BLOCKED: {reason}", file=sys.stderr)
    print("卡片未发送。请根据 evaluator 报告修正后重新质检。", file=sys.stderr)
    return 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Customer Alert 硬门禁发送脚本")
    ap.add_argument("--eval-json", required=True, help="evaluator.py 输出的 JSON 路径")
    ap.add_argument("--card-json", required=True, help="卡片文件路径（JSON 或 format_card.py 输出的 Markdown 均可）")
    ap.add_argument("--user-id", help="接收者 open_id（单聊）")
    ap.add_argument("--chat-id", help="目标群 chat_id（群聊）")
    ap.add_argument("--as", dest="as_identity", default="bot", help="身份（bot/user，默认 bot）")
    args = ap.parse_args()

    if not args.user_id and not args.chat_id:
        return blocked("必须指定 --user-id 或 --chat-id")

    # 1. 读取 evaluator 报告
    eval_path = Path(args.eval_json)
    if not eval_path.exists():
        return blocked(f"evaluator 报告不存在: {eval_path}（禁止跳过质检直接发送）")

    try:
        with open(eval_path, "r", encoding="utf-8") as f:
            eval_result = json.load(f)
    except Exception as e:
        return blocked(f"evaluator 报告解析失败: {e}")

    # 2. 检查评分
    total_score = eval_result.get("total_score", 0)
    clean_alerts = eval_result.get("clean_alerts", [])
    duplicates = eval_result.get("duplicates_filtered", [])
    conclusion = eval_result.get("conclusion", "")

    print(f"📊 质检评分: {total_score}/100  结论: {conclusion}", file=sys.stderr)
    if duplicates:
        print(f"🔁 已过滤重复: {len(duplicates)} 条", file=sys.stderr)

    if total_score < THRESHOLD:
        reasons = [f"评分 {total_score} < {THRESHOLD}"]
        if duplicates:
            reasons.append(f"含 {len(duplicates)} 条重复动态")
        if not clean_alerts:
            reasons.append("clean_alerts 为空（无合规动态可发送）")
        return blocked("；".join(reasons))

    # v2.1.0：80-90 警告段位提示（SKILL.md 要求 80-90 先优化再质检，此处不物理拦截，
    # 但明确提示 Agent 有警告项需按流程处理）
    if 80 <= total_score < 90:
        print(f"⚠️ 评分 {total_score} 处于警告段位（80-90）：存在警告项，"
              f"请确认已按 SKILL.md 流程优化并二次质检", file=sys.stderr)

    if not clean_alerts:
        return blocked("clean_alerts 为空，无可发送动态")

    # 3. 读取卡片内容（同时支持 JSON 和 Markdown）
    card_path = Path(args.card_json)
    if not card_path.exists():
        return blocked(f"卡片文件不存在: {card_path}")

    raw_content = card_path.read_text(encoding="utf-8")

    # 尝试解析为 JSON：成功 = 已是卡片 JSON，直接用；失败 = markdown，包裹成卡片 JSON
    try:
        json.loads(raw_content)
        card_json_str = raw_content  # 已是合法 JSON
    except json.JSONDecodeError:
        # format_card.py 输出的是 markdown，需要包裹成 interactive card JSON
        card_json_str = json.dumps({
            "config": {"wide_screen_mode": True, "enable_forward": True},
            "elements": [
                {"tag": "markdown", "content": raw_content}
            ]
        }, ensure_ascii=False)
        print(f"📝 检测到 Markdown 输入，已自动包裹为 interactive card JSON", file=sys.stderr)

    # 4. 调用 lark-cli 发送
    cmd = ["lark-cli", "im", "+messages-send", "--msg-type", "interactive"]
    if args.user_id:
        cmd += ["--user-id", args.user_id]
    if args.chat_id:
        cmd += ["--chat-id", args.chat_id]
    cmd += ["--content", card_json_str]
    cmd += ["--as", args.as_identity]

    print(f"📤 发送卡片 → {'user ' + args.user_id if args.user_id else 'chat ' + args.chat_id}", file=sys.stderr)
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        print("❌ lark-cli 超时", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"❌ lark-cli 调用异常: {e}", file=sys.stderr)
        return 2

    if result.returncode != 0:
        print(f"❌ lark-cli 失败 (exit={result.returncode}): {result.stderr.strip()}", file=sys.stderr)
        return 2

    print(f"✅ 发送成功", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
