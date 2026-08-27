#!/usr/bin/env python3
"""
插件自动发现注册

扫描 hooks/research、hooks/evaluate、hooks/lifecycle 三个阶段目录，
导入所有 Hook 子类并实例化注册。新增插件只需把文件放进对应目录，无需改任何注册代码。
"""

import importlib
import pkgutil
from pathlib import Path
from typing import List

from hooks.base import Hook

_STAGE_PACKAGES = ("research", "evaluate", "lifecycle")


def discover_hooks() -> List[Hook]:
    """发现所有已启用插件，返回实例列表（未排序，排序由引擎按 priority 执行）"""
    found: List[Hook] = []
    pkg_root = Path(__file__).resolve().parent
    for stage_pkg in _STAGE_PACKAGES:
        stage_dir = pkg_root / stage_pkg
        if not stage_dir.is_dir():
            continue
        for mod_info in pkgutil.iter_modules([str(stage_dir)]):
            if mod_info.name.startswith("_"):
                continue
            module = importlib.import_module(f"hooks.{stage_pkg}.{mod_info.name}")
            for attr_name in dir(module):
                obj = getattr(module, attr_name)
                if (
                    isinstance(obj, type)
                    and issubclass(obj, Hook)
                    and obj is not Hook
                    and obj.__module__ == module.__name__
                    and obj.enabled
                ):
                    found.append(obj())
    return found
