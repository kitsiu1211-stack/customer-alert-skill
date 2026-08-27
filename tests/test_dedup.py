#!/usr/bin/env python3
"""
dedup 插件单测（含 v1.7.0 的 5/5 去重测试套件）

5/5 套件：
1. 预告vs开业跨阶段重复 → 拦截（地点锚点匹配，7/17 拓竹案例）
2. 内容高度相似的同一事件 → 拦截
3. 不同城市同类事件 → 放行（城市冲突守卫：成都太古里 vs 重庆万象城）
4. 同城市不同事件 → 放行
5. 无地点信息事件 → 放行
"""

from datetime import datetime

import pytest
from conftest import FIXED_NOW

from hooks.base import Context, LEVEL_FATAL, LEVEL_WARN
from hooks.evaluate.dedup import (
    DedupHook,
    check_duplicate,
    extract_location_anchors,
    load_pushed_alerts,
)

NOW = FIXED_NOW


def make_alert(company="拓竹科技", event_type="渠道扩张", content="", title="", marker=""):
    return {
        "company": company,
        "event_type": event_type,
        "content": content,
        "title": title,
        "dedup_marker": marker,
    }


def make_history(company="拓竹科技", event_type="渠道扩张", content="", push_date="2026-07-06", marker=""):
    return [{
        "company": company,
        "event_type": event_type,
        "content": content,
        "push_date": push_date,
        "dedup_marker": marker,
    }]


def run_hook(alerts, history):
    ctx = Context(
        data={"alerts": alerts},
        mode="daily",
        current_date=NOW,
        config={"history_path": "/nonexistent"},  # 不走文件，直接测 check_duplicate
    )
    hook = DedupHook()
    # 直接测 run() 时通过 monkeypatch 注入历史；这里用临时文件更真实
    return hook, ctx, history


# ---------- 5/5 去重测试套件 ----------

class TestDedup5of5:
    def test_1_cross_stage_duplicate_blocked(self):
        """预告(7/6)vs开业(7/17)：同一事件不同阶段，地点锚点交集≥1 → 重复"""
        alert = make_alert(
            content="2026年7月17日，拓竹科技重庆首家线下体验店在万象城开业，展示X2D/P2S/A1C/H2D等多款3D打印机",
            title="拓竹科技重庆首家线下体验店在万象城开业",
        )
        history = make_history(
            content="重庆首店落地万象城中区LG层，预计7月中旬亮相",
            push_date="2026-07-06",
            marker="拓竹科技-重庆首店-万象城-渠道扩张-7-6",
        )
        dup = check_duplicate(alert, history, NOW)
        assert dup is not None, "预告vs开业应被地点锚点（重庆+万象城）判定为重复"

    def test_2_identical_event_blocked(self):
        """内容高度相似的同一事件 → 重复"""
        alert = make_alert(
            content="拓竹科技入驻超60家苹果授权店，成为首个消费级3D打印品牌",
        )
        history = make_history(
            content="拓竹科技入驻全国超60家苹果授权店，成为苹果授权店体系首个消费级3D打印品牌",
            push_date="2026-07-10",
        )
        dup = check_duplicate(alert, history, NOW)
        assert dup is not None

    def test_3_different_cities_passed(self):
        """不同城市同类事件：成都太古里 vs 重庆万象城 → 城市冲突守卫放行"""
        alert = make_alert(
            content="拓竹科技成都首店落地太古里，预计8月亮相",
        )
        history = make_history(
            content="重庆首店落地万象城中区LG层，预计7月中旬亮相",
            push_date="2026-07-06",
        )
        dup = check_duplicate(alert, history, NOW)
        assert dup is None, "不同城市不应误判为重复（城市冲突守卫）"

    def test_4_same_city_different_event_passed(self):
        """同城市不同事件：重庆首店 vs 重庆工厂拿地 → 放行"""
        alert = make_alert(
            content="拓竹科技在重庆两江新区竞得制造中心用地",
        )
        history = make_history(
            content="重庆首店落地万象城中区LG层，预计7月中旬亮相",
            push_date="2026-07-06",
        )
        dup = check_duplicate(alert, history, NOW)
        assert dup is None

    def test_5_no_location_event_passed(self):
        """无地点信息事件：融资动态 vs 门店开业 → 放行"""
        alert = make_alert(
            company="拓竹科技",
            event_type="融资",
            content="拓竹科技完成新一轮融资，估值进一步提升",
        )
        history = make_history(
            content="重庆首店落地万象城中区LG层，预计7月中旬亮相",
            push_date="2026-07-06",
        )
        dup = check_duplicate(alert, history, NOW)
        assert dup is None


# ---------- 去重周期 ----------

class TestDedupWindow:
    def test_funding_lifetime_dedup(self):
        """融资事件终身去重：60天前推送的融资仍判重复"""
        alert = make_alert(
            company="快造科技",
            event_type="融资",
            content="快造科技完成C轮10亿元融资，投资方为大族激光",
        )
        history = make_history(
            company="快造科技",
            event_type="融资",
            content="快造科技完成C轮10亿元融资",
            push_date="2026-05-10",
        )
        dup = check_duplicate(alert, history, NOW)
        assert dup is not None, "融资事件终身去重"

    def test_other_event_30d_expiry(self):
        """非融资事件30天去重：31天前的记录不再判重"""
        alert = make_alert(
            content="拓竹科技重庆首家线下体验店在万象城开业",
        )
        history = make_history(
            content="重庆首店落地万象城中区LG层，预计7月中旬亮相",
            push_date="2026-06-15",  # 33天前
        )
        dup = check_duplicate(alert, history, NOW)
        assert dup is None, "超过30天去重周期应放行"

    def test_different_company_skipped(self):
        """不同公司相同内容 → 不判重"""
        alert = make_alert(company="唯迹科技", content="重庆首店落地万象城")
        history = make_history(company="拓竹科技", content="重庆首店落地万象城")
        assert check_duplicate(alert, history, NOW) is None


# ---------- 地点锚点提取 ----------

class TestLocationAnchors:
    def test_city_venue_anchor(self):
        anchors = extract_location_anchors("重庆首店落地万象城中区LG层")
        assert "重庆+万象城" in anchors
        # 2026-07-31 决策：城市+事件词锚点（首店/落地等）已彻底移除——
        # 新闻常提多个城市（"此前已在深圳、上海布局"），非事件城市会生成假锚点误判。
        # 只保留"城市+具体商圈"这类特异锚点。
        assert "重庆+首店" not in anchors
        assert "重庆+落地" not in anchors

    def test_no_anchor_without_city(self):
        assert extract_location_anchors("完成数亿元B轮融资") == set()


# ---------- 历史文件解析 ----------

class TestHistoryParsing:
    def test_parse_table_rows(self, tmp_path):
        history_file = tmp_path / "history.md"
        history_file.write_text(
            "# Customer Alerts History\n\n"
            "## 2026-07-06 客户动态推送记录\n\n"
            "| 客户 | 事件类型 | 核心内容 | 推送时间 | 去重标记 |\n"
            "|------|---------|---------|---------|---------|\n"
            "| 拓竹科技 | 渠道扩张 | 重庆首店落地万象城 | 2026-07-06 | 拓竹科技-重庆首店-7-6 |\n",
            encoding="utf-8",
        )
        pushed = load_pushed_alerts(str(history_file))
        assert len(pushed) == 1
        assert pushed[0]["company"] == "拓竹科技"
        assert pushed[0]["push_date"] == "2026-07-06"
        assert pushed[0]["dedup_marker"] == "拓竹科技-重庆首店-7-6"

    def test_missing_file_returns_empty(self):
        assert load_pushed_alerts("/nonexistent/path.md") == []


# ---------- Hook 集成 ----------

class TestDedupHook:
    def test_duplicate_produces_fatal_and_total_deduction(self, tmp_path):
        history_file = tmp_path / "history.md"
        history_file.write_text(
            "# Customer Alerts History\n\n"
            "## 2026-07-06 客户动态推送记录\n\n"
            "| 客户 | 事件类型 | 核心内容 | 推送时间 | 去重标记 |\n"
            "|------|---------|---------|---------|---------|\n"
            "| 拓竹科技 | 渠道扩张 | 重庆首店落地万象城中区LG层，预计7月中旬亮相 | 2026-07-06 | 拓竹科技-重庆首店-万象城-渠道扩张-7-6 |\n",
            encoding="utf-8",
        )
        alert = make_alert(
            content="2026年7月17日，拓竹科技重庆首家线下体验店在万象城开业",
        )
        ctx = Context(
            data={"alerts": [alert]},
            mode="daily",
            current_date=NOW,
            config={"history_path": str(history_file)},
        )
        result = DedupHook().run(ctx)

        assert result.passed is False
        assert result.deductions == {"dedup_check": 10, "total": 10}
        assert alert["_is_duplicate"] is True
        fatal_issues = [i for i in result.issues if i.level == LEVEL_FATAL]
        warn_issues = [i for i in result.issues if i.level == LEVEL_WARN]
        assert len(fatal_issues) == 1
        assert "【跨批次重复】拓竹科技" in fatal_issues[0].msg
        assert len(warn_issues) == 1
        assert "发现1条重复动态" in warn_issues[0].msg

    def test_no_duplicate_passes(self, tmp_path):
        history_file = tmp_path / "history.md"
        history_file.write_text("# Customer Alerts History\n", encoding="utf-8")
        alert = make_alert(content="拓竹科技发布新品")
        ctx = Context(
            data={"alerts": [alert]},
            mode="daily",
            current_date=NOW,
            config={"history_path": str(history_file)},
        )
        result = DedupHook().run(ctx)
        assert result.passed is True
        assert result.deductions == {}
        assert "_is_duplicate" not in alert



# ---------- 公司名归一化（2026-07-18 PLAUD 重复推送事故回归） ----------

class TestCompanyNameNormalization:
    """
    事故背景：7/17 历史记录写作"机智连接(PLAUD)"（半角括号），
    7/18 alert 写作"机智连接（PLAUD）"（全角括号），
    旧实现 company 精确相等判断短路全部五层匹配 → 同一 Best Buy 事件连推两天。
    """

    def test_fullwidth_paren_matches_halfwidth(self):
        """全角括号 alert vs 半角括号历史记录 → 判重拦截"""
        alert = make_alert(
            company="机智连接（PLAUD）",
            event_type="渠道扩张",
            content="PLAUD与Best Buy达成战略合作，全线产品进驻Best Buy全美门店，软件ARR突破1亿美元",
        )
        history = make_history(
            company="机智连接(PLAUD)",
            event_type="渠道扩张",
            content="与Best Buy达成战略合作，首次进入美国线下零售渠道，配备四英尺沉浸式展示区",
            push_date="2026-07-17",
            marker="机智连接-BestBuy-渠道扩张",
        )
        dup = check_duplicate(alert, history, NOW)
        assert dup is not None, "全角/半角括号差异不得导致去重失效"

    def test_paren_suffix_stripped(self):
        """带括号备注 vs 不带括号备注 → 视为同一公司"""
        alert = make_alert(
            company="机智连接",
            event_type="渠道扩张",
            content="PLAUD与Best Buy达成战略合作进驻美国线下零售，软件ARR突破1亿美元",
        )
        history = make_history(
            company="机智连接(PLAUD)",
            event_type="渠道扩张",
            content="与Best Buy达成战略合作，首次进入美国线下零售渠道",
            push_date="2026-07-17",
        )
        assert check_duplicate(alert, history, NOW) is not None

    def test_different_company_still_skipped(self):
        """归一化不得误伤：不同公司相同事件仍放行"""
        alert = make_alert(
            company="拓竹科技",
            event_type="渠道扩张",
            content="拓竹科技重庆万象城首店开业，设AI拍照建模区",
        )
        history = make_history(
            company="唯迹科技",
            event_type="渠道扩张",
            content="唯迹科技重庆万象城首店开业",
            push_date="2026-07-17",
        )
        assert check_duplicate(alert, history, NOW) is None
