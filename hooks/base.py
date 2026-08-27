#!/usr/bin/env python3
"""
Customer Alert Hook 协议（通用框架接口，B 标准）

所有阶段插件的统一协议。引擎只认识本协议，不认识任何业务规则；
未来其他 Skill 复用本框架时，只需实现 Hook 接口并放入 hooks/ 对应阶段目录。

插件协议：
- 类属性：name / stage(research|evaluate|lifecycle) / timing(pre|post|on_failure)
          / weight / dimension / enabled / priority
- run(ctx) -> HookResult(passed, score 0-100, issues, deductions, mutated_ctx)

Issue 级别语义：
- fatal    ：一票否决，总分封顶 79；进入输出 errors 列表（severity=critical）
- critical ：严重错误，进入 errors 列表，仅通过 deductions 影响总分（不触发封顶）
- warn     ：警告，进入 warnings 列表

deductions 语义（仅 evaluate 阶段有意义）：
- {维度名: 扣分}：从该维度满分中扣减，维度分 floor 为 0
- {"total": 扣分}：直接扣总分（用于一票否决维度的额外罚分）
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

LEVEL_FATAL = "fatal"
LEVEL_CRITICAL = "critical"
LEVEL_WARN = "warn"

STAGE_RESEARCH = "research"
STAGE_EVALUATE = "evaluate"
STAGE_LIFECYCLE = "lifecycle"

TIMING_PRE = "pre"
TIMING_POST = "post"
TIMING_ON_FAILURE = "on_failure"


@dataclass
class Issue:
    level: str            # LEVEL_FATAL | LEVEL_CRITICAL | LEVEL_WARN
    msg: str
    action: str = ""


@dataclass
class HookResult:
    passed: bool = True
    score: float = 100.0  # 插件自评分 0-100（信息性，供单测与展示）
    issues: List[Issue] = field(default_factory=list)
    deductions: Dict[str, int] = field(default_factory=dict)
    mutated_ctx: Optional["Context"] = None


@dataclass
class Context:
    data: Dict[str, Any]                       # 输入数据（alerts JSON）
    mode: str = "daily"                        # daily | heartbeat
    current_date: Optional[datetime] = None    # 当前时间（可注入，便于测试）
    config: Dict[str, Any] = field(default_factory=dict)   # 配置（history_path 等）
    shared: Dict[str, Any] = field(default_factory=dict)   # 跨插件共享状态


class Hook:
    """插件基类。子类必须设置类属性并实现 run()。"""

    name: str = "base"
    stage: str = STAGE_EVALUATE
    timing: str = TIMING_PRE
    weight: int = 0          # evaluate 阶段：本插件负责的维度满分（信息性）
    dimension: str = ""      # evaluate 阶段：扣分归属维度（信息性）
    enabled: bool = True
    priority: int = 100      # 同阶段内执行顺序，小者优先

    def run(self, ctx: Context) -> HookResult:
        raise NotImplementedError

    # 插件内便捷方法
    @staticmethod
    def fatal(msg: str, action: str = "") -> Issue:
        return Issue(LEVEL_FATAL, msg, action)

    @staticmethod
    def critical(msg: str, action: str = "") -> Issue:
        return Issue(LEVEL_CRITICAL, msg, action)

    @staticmethod
    def warn(msg: str) -> Issue:
        return Issue(LEVEL_WARN, msg)
