#!/usr/bin/env python3
"""
基线捕获脚本（一次性）：用 v1.7.0 原始 evaluator 在受控条件下生成回归基线。

受控条件（保证基线永久可复现）：
- 固定时钟：2026-07-18 12:00:00
- 每个 fixture 使用独立的冻结历史文件（tests/fixtures/history_*.md）
- 网络打桩：fake urlopen，graphiconline 返回含 Blackview 的 HTML，其余返回通用 HTML

用法：python3 tests/capture_baseline.py
输出：tests/baseline/<case>[_<mode>].expected.json
"""

import importlib.machinery
import importlib.util
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
FIXTURES = TESTS_DIR / "fixtures"
BASELINE = TESTS_DIR / "baseline"
ORIGINAL_EVALUATOR = SKILL_DIR / "scripts" / "evaluator_v1.7.0.py.bak"

FIXED_NOW = datetime(2026, 7, 18, 12, 0, 0)

# (fixture_name, history_file, mode)
CASES = [
    ("case_dedup_0717", "history_dedup_0717.md", "daily"),
    ("case_fakelink_0716", "history_empty.md", "daily"),
    ("case_real_0718", "history_empty.md", "daily"),
    ("case_clean", "history_empty.md", "daily"),
    ("case_oldnews", "history_empty.md", "daily"),
    ("case_brand", "history_empty.md", "daily"),
    ("case_heartbeat", "history_empty.md", "daily"),
    ("case_heartbeat", "history_empty.md", "heartbeat"),
    ("case_mixed", "history_dedup_0717.md", "daily"),
]


class FakeResponse:
    def __init__(self, status=200, html=""):
        self.status = status
        self._html = html

    def read(self):
        return self._html.encode("utf-8")


def make_fake_urlopen():
    html_map = {
        "graphiconline.com": "<html><body>Blackview opens first official brand store in Ghana</body></html>",
    }

    def fake_urlopen(req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        for pat, html in html_map.items():
            if pat in url:
                return FakeResponse(200, html)
        return FakeResponse(200, "<html><body>generic news page</body></html>")

    return fake_urlopen


def load_original_evaluator():
    """从 .bak 备份加载 v1.7.0 原始 evaluator 模块"""
    loader = importlib.machinery.SourceFileLoader("evaluator_v170", str(ORIGINAL_EVALUATOR))
    spec = importlib.util.spec_from_loader("evaluator_v170", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def run_original(module, input_data, history_path, mode):
    """以受控条件运行原始 evaluator，返回结果 dict"""
    ev = module.CustomerAlertEvaluator.__new__(module.CustomerAlertEvaluator)
    ev.mode = mode
    ev.current_date = FIXED_NOW
    ev.errors, ev.warnings, ev.score = [], [], 0
    ev.history_path = str(history_path)
    ev.pushed_alerts = ev._load_pushed_alerts()
    return ev.evaluate(input_data)


def main():
    if not ORIGINAL_EVALUATOR.exists():
        print(f"ERROR: 备份不存在: {ORIGINAL_EVALUATOR}")
        sys.exit(1)

    module = load_original_evaluator()
    urllib.request.urlopen = make_fake_urlopen()  # 网络打桩

    BASELINE.mkdir(exist_ok=True)
    manifest = {}

    for fixture_name, history_file, mode in CASES:
        with open(FIXTURES / f"{fixture_name}.json", encoding="utf-8") as f:
            data = json.load(f)

        result = run_original(module, data, FIXTURES / history_file, mode)

        out_name = f"{fixture_name}_{mode}.expected.json"
        with open(BASELINE / out_name, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)

        manifest[out_name] = {
            "fixture": fixture_name,
            "history": history_file,
            "mode": mode,
            "total_score": result["total_score"],
            "errors": len(result["errors"]),
            "warnings": len(result["warnings"]),
        }
        print(f"✓ {out_name}: total={result['total_score']} "
              f"errors={len(result['errors'])} warnings={len(result['warnings'])} "
              f"dedup={result['dimension_scores'].get('dedup_check')}")

    with open(BASELINE / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"\n基线捕获完成 → {BASELINE}")


if __name__ == "__main__":
    main()
