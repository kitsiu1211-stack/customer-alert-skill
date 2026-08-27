#!/usr/bin/env python3
"""
回归测试：新版（Hook 化）evaluator 输出必须与 v1.7.0 基线完全一致

基线由 tests/capture_baseline.py 用原始 evaluator 在受控条件下生成
（固定时钟 + 冻结历史 + 网络打桩）。本测试永久有效，不依赖 .bak 备份。

对比规则：分数精确一致；errors/warnings 内容一致（顺序无关）。
"""

import json

import pytest
from conftest import (
    BASELINE,
    FIXTURES,
    load_fixture,
    normalize_result,
    run_new_evaluator,
)

# (baseline_file, fixture_name, history_file, mode)
CASES = [
    ("case_dedup_0717_daily.expected.json", "case_dedup_0717", "history_dedup_0717.md", "daily"),
    ("case_fakelink_0716_daily.expected.json", "case_fakelink_0716", "history_empty.md", "daily"),
    ("case_real_0718_daily.expected.json", "case_real_0718", "history_empty.md", "daily"),
    ("case_clean_daily.expected.json", "case_clean", "history_empty.md", "daily"),
    ("case_oldnews_daily.expected.json", "case_oldnews", "history_empty.md", "daily"),
    ("case_brand_daily.expected.json", "case_brand", "history_empty.md", "daily"),
    ("case_heartbeat_daily.expected.json", "case_heartbeat", "history_empty.md", "daily"),
    ("case_heartbeat_heartbeat.expected.json", "case_heartbeat", "history_empty.md", "heartbeat"),
    ("case_mixed_daily.expected.json", "case_mixed", "history_dedup_0717.md", "daily"),
]


@pytest.mark.parametrize("baseline_file,fixture_name,history_file,mode", CASES,
                         ids=[c[0].replace(".expected.json", "") for c in CASES])
def test_regression_against_baseline(baseline_file, fixture_name, history_file, mode):
    with open(BASELINE / baseline_file, encoding="utf-8") as f:
        expected = json.load(f)

    data = load_fixture(fixture_name)
    actual = run_new_evaluator(data, FIXTURES / history_file, mode)

    assert normalize_result(actual) == normalize_result(expected)
