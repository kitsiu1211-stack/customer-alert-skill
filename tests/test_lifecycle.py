#!/usr/bin/env python3
"""
lifecycle 插件单测：history_writer / token_tracker / error_logger
"""

import pytest
from conftest import FIXED_NOW

from hooks.base import Context
from hooks.lifecycle.error_logger import ErrorLoggerHook
from hooks.lifecycle.history_writer import HistoryWriterHook, format_history_entry
from hooks.lifecycle.token_tracker import TokenTrackerHook


def make_ctx(alerts=None, shared=None, config=None):
    return Context(
        data={"alerts": alerts or []},
        mode="daily",
        current_date=FIXED_NOW,
        config=config or {},
        shared=shared or {},
    )


class TestHistoryWriter:
    def test_not_sent_skips_write(self, tmp_path):
        """未实际推送 → 不写历史（HEARTBEAT Step 8 红线）"""
        history = tmp_path / "history.md"
        ctx = make_ctx(
            alerts=[{"company": "拓竹科技", "event_type": "产品发布", "content": "新品"}],
            shared={"sent": False},
            config={"history_path": str(history)},
        )
        result = HistoryWriterHook().run(ctx)
        assert result.passed is True
        assert not history.exists(), "未推送严禁写历史记录"

    def test_sent_writes_history(self, tmp_path):
        history = tmp_path / "history.md"
        ctx = make_ctx(
            alerts=[{
                "company": "拓竹科技",
                "event_type": "渠道扩张",
                "content": "重庆首店开业",
                "summary": "重庆首店开业",
                "dedup_marker": "拓竹科技-重庆首店-渠道扩张",
            }],
            shared={"sent": True, "source_label": "定时任务 08:05 早报"},
            config={"history_path": str(history)},
        )
        result = HistoryWriterHook().run(ctx)
        assert result.passed is True
        content = history.read_text(encoding="utf-8")
        assert "# Customer Alerts History" in content
        assert "## 2026-07-18 客户动态推送记录（定时任务 08:05 早报）" in content
        assert "| 拓竹科技 | 渠道扩张 | 重庆首店开业 | 2026-07-18 12:00 | 拓竹科技-重庆首店-渠道扩张 |" in content
        assert ctx.shared["history_written"] == 1

    def test_format_entry_escapes_pipe(self):
        """内容中的 | 必须转义，防止破坏表格"""
        entry = format_history_entry(
            [{"company": "A", "event_type": "B", "content": "x|y", "summary": ""}],
            FIXED_NOW,
            "test",
        )
        assert "x，y" in entry


class TestTokenTracker:
    def test_calculates_tokens(self):
        ctx = make_ctx(shared={"searches": 15, "results": 45, "alerts_count": 2, "silent": False})
        result = TokenTrackerHook().run(ctx)
        assert result.passed is True
        usage = ctx.shared["token_usage"]
        assert usage["total_tokens"] > 0
        assert usage["breakdown"]["searches"]["count"] == 15

    def test_silent_run_cheaper(self):
        ctx1 = make_ctx(shared={"searches": 10, "results": 30, "alerts_count": 0, "silent": True})
        ctx2 = make_ctx(shared={"searches": 10, "results": 30, "alerts_count": 2, "silent": False})
        TokenTrackerHook().run(ctx1)
        TokenTrackerHook().run(ctx2)
        assert ctx1.shared["token_usage"]["total_tokens"] < ctx2.shared["token_usage"]["total_tokens"]


class TestErrorLogger:
    def test_writes_errors(self, tmp_path):
        errors_file = tmp_path / "errors.md"
        ctx = make_ctx(
            shared={
                "errors": ["【品牌混淆】信诚创新 ≠ 倍思", "【旧闻过滤失败】拓竹科技"],
                "failure_reason": "质检打回（总分 57）",
            },
            config={"errors_path": str(errors_file)},
        )
        result = ErrorLoggerHook().run(ctx)
        assert result.passed is True
        content = errors_file.read_text(encoding="utf-8")
        assert "# Customer Alerts Errors" in content
        assert "质检打回（总分 57）" in content
        assert "【品牌混淆】信诚创新 ≠ 倍思" in content
        assert ctx.shared["errors_logged"] == 2



class TestHistoryWriterPosition:
    """
    写入位置规范（2026-07-18 起）：新记录统一插入文件顶部（# 标题之后），
    保持"最新在前"。背景：手工写记录时不同会话有的插顶部、有的追加底部，
    位置漂移导致排查困难；脚本化后只有一个写入位置。
    """

    def test_new_entry_inserted_at_top(self, tmp_path):
        history = tmp_path / "history.md"
        history.write_text(
            "# Customer Alerts History\n\n"
            "## 2026-07-17 客户动态推送记录（Heartbeat 20:52）\n\n"
            "| 客户 | 事件类型 | 核心内容 | 推送时间 | 去重标记 |\n"
            "|------|---------|---------|---------|---------|\n"
            "| 拓竹科技 | 渠道扩张 | 重庆首店开业 | 2026-07-17 20:52 | 拓竹-重庆-渠道 |\n",
            encoding="utf-8",
        )
        ctx = make_ctx(
            alerts=[{"company": "千分一智能", "event_type": "IPO终止",
                     "summary": "撤回创业板IPO申请", "dedup_marker": "千分一-创业板撤回-IPO终止"}],
            shared={"sent": True, "source_label": "Heartbeat 22:06"},
            config={"history_path": str(history)},
        )
        result = HistoryWriterHook().run(ctx)
        assert result.passed

        content = history.read_text(encoding="utf-8")
        idx_new = content.index("千分一智能")
        idx_old = content.index("拓竹科技")
        assert idx_new < idx_old, "新记录必须插入在旧记录之前（最新在前）"
        assert content.startswith("# Customer Alerts History"), "文件标题必须保留在首行"

    def test_creates_file_if_missing(self, tmp_path):
        history = tmp_path / "subdir" / "history.md"
        ctx = make_ctx(
            alerts=[{"company": "测试科技", "event_type": "融资", "summary": "A轮1亿"}],
            shared={"sent": True},
            config={"history_path": str(history)},
        )
        assert HistoryWriterHook().run(ctx).passed
        assert history.exists()
        assert "测试科技" in history.read_text(encoding="utf-8")
