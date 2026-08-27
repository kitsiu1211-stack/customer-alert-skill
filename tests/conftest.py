#!/usr/bin/env python3
"""
pytest 共享设施：受控运行新旧 evaluator 的助手 + 网络打桩 + 固定时钟

受控条件（与 tests/capture_baseline.py 一致，保证基线可复现）：
- 固定时钟 FIXED_NOW = 2026-07-18 12:00:00
- 每个用例使用独立的冻结历史文件（fixtures/history_*.md）
- 网络打桩 fake_urlopen：graphiconline 返回含 Blackview 的 HTML，其余返回通用 HTML
"""

import importlib.machinery
import importlib.util
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = TESTS_DIR.parent
FIXTURES = TESTS_DIR / "fixtures"
BASELINE = TESTS_DIR / "baseline"
ORIGINAL_EVALUATOR = SKILL_DIR / "scripts" / "evaluator_v1.7.0.py.bak"
NEW_EVALUATOR = SKILL_DIR / "scripts" / "evaluator.py"

FIXED_NOW = datetime(2026, 7, 18, 12, 0, 0)

# 技能根目录加入 sys.path（hooks 包可导入）
for _p in (str(SKILL_DIR), str(SKILL_DIR / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


# ---------- 网络打桩 ----------

class FakeResponse:
    def __init__(self, status=200, html="", charset=None):
        self.status = status
        self._html = html
        self.headers = FakeHeaders(charset)

    def read(self):
        return self._html.encode("utf-8")


class FakeHeaders:
    """模拟 email.message.Message 的 get_content_charset，兼容 url_validator 的 charset 解码（2026-08-27 新增）"""

    def __init__(self, charset=None):
        self._charset = charset

    def get_content_charset(self):
        return self._charset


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


@pytest.fixture(autouse=True)
def stub_network(monkeypatch):
    """所有测试默认打桩网络，保证确定性"""
    monkeypatch.setattr(urllib.request, "urlopen", make_fake_urlopen())


# ---------- 模块加载 ----------

def load_module_from_path(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def load_fixture(name: str) -> dict:
    with open(FIXTURES / f"{name}.json", encoding="utf-8") as f:
        return json.load(f)


# ---------- 受控运行 ----------

def run_new_evaluator(data: dict, history_path: Path, mode: str) -> dict:
    """以受控条件运行新版（Hook 化）evaluator"""
    module = load_module_from_path("evaluator_new", NEW_EVALUATOR)
    return module.evaluate(
        data,
        mode=mode,
        config={"history_path": str(history_path)},
        current_date=FIXED_NOW,
    )


def run_original_evaluator(data: dict, history_path: Path, mode: str) -> dict:
    """以受控条件运行 v1.7.0 原始 evaluator（.bak 备份）"""
    module = load_module_from_path("evaluator_v170", ORIGINAL_EVALUATOR)
    ev = module.CustomerAlertEvaluator.__new__(module.CustomerAlertEvaluator)
    ev.mode = mode
    ev.current_date = FIXED_NOW
    ev.errors, ev.warnings, ev.score = [], [], 0
    ev.history_path = str(history_path)
    ev.pushed_alerts = ev._load_pushed_alerts()
    return ev.evaluate(data)


# ---------- 结果对比 ----------

def normalize_result(result: dict) -> dict:
    """归一化质检结果用于对比：分数精确对比，errors/warnings 排序后对比（顺序无关）"""
    return {
        "total_score": result["total_score"],
        "dimension_scores": result["dimension_scores"],
        "errors": sorted(
            [(e["severity"], e["message"], e["action"]) for e in result["errors"]]
        ),
        "warnings": sorted(result["warnings"]),
        "duplicates_filtered": sorted(
            [a.get("company", "") for a in result.get("duplicates_filtered", [])]
        ),
        "clean_alerts": sorted(
            [a.get("company", "") for a in result.get("clean_alerts", [])]
        ),
        "conclusion": result["conclusion"],
        "action": result["action"],
    }
