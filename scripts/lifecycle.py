#!/usr/bin/env python3
"""
生命周期钩子 CLI（发送后收尾的硬脚本步骤）

为什么存在（2026-07-18 千分一重复推送事件）：
    历史记录写入曾长期是 HEARTBEAT.md 里的纯文字步骤（无脚本命令），
    会话发送卡片后靠"自觉"手写 markdown，19:13 会话推送千分一后漏写，
    22:05 会话查不到记录 → 同一新闻当天推送两次。
    教训与 MEMORY.md 一致：Prompt 是软约束，Script 是硬约束。
    同文件 Step 7 的 token_tracker.py 有脚本命令，每次都被执行——证明有效。

用法（发送卡片成功后立即执行）：
    python3 skills/customer-alert/scripts/lifecycle.py post \
        --input /tmp/heartbeat_alerts.json \
        --sent --source-label "Heartbeat 19:13"

参数：
    post                固定子命令（执行 lifecycle/post 钩子：history_writer + token_tracker）
    --input             alerts JSON（Writer 输出 或 evaluator 输出均可）
    --sent              声明卡片已实际发送（未传此 flag 时 history_writer 跳过写入，防假阳性）
    --source-label      来源标签，如 "Heartbeat 19:13" / "定时任务 08:05 早报"
    --history-path      覆盖历史文件路径（测试用）
    --all               强制写入全部 alerts（默认自动优先 clean_alerts）

v2.1.0 修复：默认只写入 evaluator 判定合规的 clean_alerts（实际推送的动态），
避免被过滤的重复/不合格条目污染历史记录（否则下次去重会误杀同事件真新闻）。
--input 传 evaluator 输出（含 clean_alerts 字段）时自动只写 clean_alerts；
传 Writer 原始输出（仅 alerts）时全部写入。

退出码：0 = 钩子全部通过；1 = 有钩子失败。
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

_SKILL_DIR = Path(__file__).resolve().parent.parent
for _p in (str(_SKILL_DIR), str(_SKILL_DIR / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from scripts.engine import HookEngine  # noqa: E402
from hooks.base import Context  # noqa: E402


def select_alerts(payload, force_all: bool) -> list:
    """选择写入历史的 alerts：优先 clean_alerts（实际推送的），否则 alerts（全量）。

    v2.1.0：evaluator 输出结构含 clean_alerts（过滤重复/不合格后的合规动态）。
    默认只写 clean_alerts，防止被过滤的条目污染历史 → 未来同事件被 dedup 误杀。
    """
    if isinstance(payload, list):
        return payload
    if not force_all and payload.get("clean_alerts") is not None:
        return payload["clean_alerts"]
    return payload.get("alerts", [])


def main():
    parser = argparse.ArgumentParser(description="Customer Alert 生命周期钩子")
    parser.add_argument("action", choices=["post"], help="post = 发送后收尾")
    parser.add_argument("--input", required=True, help="alerts JSON 文件路径")
    parser.add_argument("--sent", action="store_true", help="声明卡片已实际发送")
    parser.add_argument("--source-label", default="customer-alert", help="来源标签")
    parser.add_argument("--history-path", help="覆盖历史记录文件路径")
    parser.add_argument("--mode", default="heartbeat", choices=["daily", "heartbeat"])
    parser.add_argument("--all", action="store_true", help="强制写入全部 alerts（默认优先 clean_alerts）")
    args = parser.parse_args()

    with open(args.input, encoding="utf-8") as f:
        payload = json.load(f)

    # v2.1.0：默认只写 clean_alerts（实际推送的），避免被过滤条目污染历史
    alerts = select_alerts(payload, force_all=args.all)

    config = {}
    if args.history_path:
        config["history_path"] = args.history_path

    ctx = Context(
        data={"alerts": alerts},
        mode=args.mode,
        current_date=datetime.now(),
        config=config,
        shared={
            "sent": args.sent,
            "source_label": args.source_label,
            "alerts_count": len(alerts),
        },
    )

    engine = HookEngine()
    ctx, results = engine.run_stage("lifecycle", "post", ctx)

    failed = [(h.name, r) for h, r in results if not r.passed]
    summary = {
        "hooks_executed": [
            {
                "name": h.name,
                "passed": r.passed,
                "issues": [{"level": i.level, "msg": i.msg} for i in r.issues],
            }
            for h, r in results
        ],
        "history_written": ctx.shared.get("history_written", 0),
        "sent": args.sent,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
