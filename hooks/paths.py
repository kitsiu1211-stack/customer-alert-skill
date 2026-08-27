#!/usr/bin/env python3
"""
环境自适应的默认路径（v2.1.0 新增）

原实现把历史文件路径硬编码为 ~/.aily/workspace/memory/work/（Aily 环境专用），
导致 Hermes 等其他环境下 history 永远读不到 → 跨批次去重静默失效。

新逻辑按环境探测：
1. ctx.config["history_path"] 显式指定 → 优先（测试/手动覆盖）
2. ~/.aily/ 存在 → Aily（豆包工作伙伴）路径
3. ~/.hermes/ 存在 → Hermes 路径
4. 兜底 → ~/customer-alert/memory/work/（通用目录，自动创建）
"""

import os
from typing import Optional

HISTORY_FILENAME = "customer-alerts-history.md"
ERRORS_FILENAME = "customer-alerts-errors.md"
TOKEN_FILENAME = "customer-alerts-token-usage.md"


def default_work_dir() -> str:
    """探测当前环境的工作目录"""
    home = os.path.expanduser("~")
    if os.path.exists(os.path.join(home, ".aily")):
        return os.path.join(home, ".aily", "workspace", "memory", "work")
    if os.path.exists(os.path.join(home, ".hermes")):
        return os.path.join(home, ".hermes", "customer-alert", "memory", "work")
    return os.path.join(home, "customer-alert", "memory", "work")


def default_history_path(explicit: Optional[str] = None) -> str:
    """历史记录文件路径：显式 > 环境探测"""
    if explicit:
        return explicit
    return os.path.join(default_work_dir(), HISTORY_FILENAME)


def default_errors_path(explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    return os.path.join(default_work_dir(), ERRORS_FILENAME)


def default_token_path(explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    return os.path.join(default_work_dir(), TOKEN_FILENAME)
