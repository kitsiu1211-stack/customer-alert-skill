#!/usr/bin/env python3
"""
Hook 引擎：发现插件 → 按 stage+timing+priority 执行 → 汇总评分

引擎不认识任何业务规则：
- 评分维度及其满分由调用方通过 dimensions 配置注入
- fatal issue 一票否决：总分封顶 fatal_cap（默认 79）
- 插件可单独单测：直接实例化 Hook 子类调用 run(ctx)，无需引擎

CLI（附加能力，不改变 evaluator.py 的既有调用方式）：
    python3 scripts/engine.py --stage evaluate --input x.json --output y.json [--mode daily]
    python3 scripts/engine.py --stage research --input x.json --output y.json
    python3 scripts/engine.py --stage lifecycle --timing post --input x.json
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# 技能根目录与 scripts 目录加入 sys.path，保证 hooks / engine 可导入
_SKILL_DIR = Path(__file__).resolve().parent.parent
for _p in (str(_SKILL_DIR), str(_SKILL_DIR / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from hooks import discover_hooks
from hooks.base import (
    Context,
    Hook,
    HookResult,
    Issue,
    LEVEL_CRITICAL,
    LEVEL_FATAL,
    TIMING_PRE,
)


class HookEngine:
    """插件执行引擎：发现、调度、汇总"""

    def __init__(self, dimensions: Optional[Dict[str, int]] = None, fatal_cap: int = 79):
        self.dimensions = dimensions or {}
        self.fatal_cap = fatal_cap
        self.hooks = discover_hooks()

    def select(self, stage: str, timing: str) -> List[Hook]:
        """按 stage+timing 筛选插件，按 priority 升序排序"""
        selected = [
            h for h in self.hooks
            if h.stage == stage and h.timing == timing and h.enabled
        ]
        return sorted(selected, key=lambda h: h.priority)

    def run_stage(self, stage: str, timing: str, ctx: Context) -> Tuple[Context, List[Tuple[Hook, HookResult]]]:
        """执行某阶段某时机的所有插件，返回 (最终ctx, [(hook, result)])"""
        results: List[Tuple[Hook, HookResult]] = []
        for hook in self.select(stage, timing):
            result = hook.run(ctx)
            if result.mutated_ctx is not None:
                ctx = result.mutated_ctx
            results.append((hook, result))
        return ctx, results

    def aggregate(self, results: List[Tuple[Hook, HookResult]]):
        """
        汇总 evaluate 阶段结果 → (维度分, 总分, errors, warnings)

        规则：
        - 维度分 = max(0, 维度满分 - 该维度累计扣分)
        - 总分 = min(维度分之和, 100) - deductions["total"]（一票否决维度额外罚分）
        - 存在 fatal issue → 总分封顶 fatal_cap（一票否决）
        - fatal/critical issue → errors 列表（severity=critical，与 v1.7.0 输出一致）
        - warn issue → warnings 列表
        """
        deductions: Dict[str, int] = {}
        errors: List[Dict] = []
        warnings: List[str] = []
        has_fatal = False

        for _hook, res in results:
            for dim, pts in res.deductions.items():
                deductions[dim] = deductions.get(dim, 0) + pts
            for issue in res.issues:
                if issue.level in (LEVEL_FATAL, LEVEL_CRITICAL):
                    if issue.level == LEVEL_FATAL:
                        has_fatal = True
                    errors.append({
                        "severity": "critical",
                        "message": issue.msg,
                        "action": issue.action,
                    })
                else:
                    warnings.append(issue.msg)

        dim_scores: Dict[str, int] = {}
        for dim, max_score in self.dimensions.items():
            dim_scores[dim] = max(0, max_score - deductions.get(dim, 0))

        total = min(sum(dim_scores.values()), 100)
        total -= deductions.get("total", 0)
        if has_fatal:
            total = min(total, self.fatal_cap)

        return dim_scores, total, errors, warnings


def main():
    parser = argparse.ArgumentParser(description="Customer Alert Hook Engine")
    parser.add_argument("--stage", required=True, choices=["research", "evaluate", "lifecycle"])
    parser.add_argument("--timing", default="pre", choices=["pre", "post", "on_failure"])
    parser.add_argument("--input", required=True, help="输入 JSON（含 data，可选 shared/config）")
    parser.add_argument("--output", help="输出 JSON（执行结果摘要）")
    parser.add_argument("--mode", default="daily", choices=["daily", "heartbeat"])
    parser.add_argument("--history-path", help="覆盖历史记录文件路径")
    args = parser.parse_args()

    with open(args.input, encoding="utf-8") as f:
        payload = json.load(f)

    config = payload.get("config", {})
    if args.history_path:
        config["history_path"] = args.history_path
    ctx = Context(
        data=payload.get("data", payload),
        mode=args.mode,
        current_date=datetime.now(),
        config=config,
        shared=payload.get("shared", {}),
    )

    engine = HookEngine()
    ctx, results = engine.run_stage(args.stage, args.timing, ctx)

    summary = {
        "stage": args.stage,
        "timing": args.timing,
        "hooks_executed": [
            {
                "name": h.name,
                "passed": r.passed,
                "score": r.score,
                "issues": [{"level": i.level, "msg": i.msg, "action": i.action} for i in r.issues],
                "deductions": r.deductions,
            }
            for h, r in results
        ],
        "alerts_remaining": len(ctx.data.get("alerts", [])),
        "shared": {k: v for k, v in ctx.shared.items() if isinstance(v, (str, int, float, bool, list, dict))},
    }

    text = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
    print(text)


if __name__ == "__main__":
    main()
