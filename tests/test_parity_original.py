#!/usr/bin/env python3
"""
新旧实现对拍测试（一次性验证门槛）：v1.7.0 原始 evaluator vs Hook 化 evaluator

在完全相同的受控条件（固定时钟 + 冻结历史 + 网络打桩）下，
逐一对比两个实现的输出，必须完全一致。

注意：本测试依赖 scripts/evaluator_v1.7.0.py.bak 备份；
验证通过并清理备份后，本测试自动跳过（回归保障由 test_regression.py 接管）。
"""

import pytest
from conftest import (
    FIXTURES,
    ORIGINAL_EVALUATOR,
    load_fixture,
    normalize_result,
    run_new_evaluator,
    run_original_evaluator,
)

pytestmark = pytest.mark.skipif(
    not ORIGINAL_EVALUATOR.exists(),
    reason="v1.7.0 备份已清理，对拍测试完成使命",
)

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


@pytest.mark.parametrize("fixture_name,history_file,mode", CASES,
                         ids=[f"{c[0]}_{c[2]}" for c in CASES])
def test_parity_original_vs_new(fixture_name, history_file, mode):
    data = load_fixture(fixture_name)
    history = FIXTURES / history_file

    expected = run_original_evaluator(data, history, mode)
    actual = run_new_evaluator(data, history, mode)

    assert normalize_result(actual) == normalize_result(expected)
