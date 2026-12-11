# customer-alert · 客户动态预警 Skill

监控客户公司动态（融资、产品发布、人事变动、战略合作等），自动识别重要信息、生成跟进话术、质检后推送飞书卡片。基于 PaperClip 公司化分工模型（Researcher → Analyst → Writer → Evaluator）+ Hook 插件化质检。

**v2.1.0 分发版**：兼容 Aily（豆包工作伙伴）与 Hermes 双环境，客户清单完全参数化。

---

## 快速开始（别的团队用）

### 1. 安装

把整个 `customer-alert/` 目录放到你的 Agent 技能目录（Aily 或 Hermes 均可）：

```
Aily:    ~/.aily/.../customer-alert/
Hermes:  ~/.hermes/skills/.../customer-alert/
```

### 2. 配置你的客户（最重要的一步）

打开 `config/customers.json`：

```json
{
  "customers": ["你的客户A", "你的客户B"],
  "brand_aliases": {
    "你的客户A": ["别名1", "BrandName", "brandname"]
  }
}
```

- `customers`：要监控的客户名单
- `brand_aliases`：每个客户的中英文品牌别名（URL 内容匹配验证用，务必补全，否则验证退化）
- `brand_blacklist`：品牌混淆防护（如你们有两家名字相近的客户/非客户品牌）
- `cities` / `venues` / `known_products`：去重用，一般不用动

> 配置文件缺失/损坏时自动回退内置默认（内置虚构示例客户），不会报错。

### 3. 验证安装

```bash
cd customer-alert/tests && python3 -m pytest -q
# 期望：106 passed, 9 skipped
```

### 4. 使用

- 手动触发：对 Agent 说「帮我看看客户有什么新动态」「客户动态预警」
- 定时任务：每天早上 8:00 自动执行（见下方「定时任务」）
- 心跳模式（近实时）：见 `HEARTBEAT.md`

---

## 环境适配（v2.1.0）

| 能力 | Aily（豆包工作伙伴） | Hermes |
|------|---------------------|--------|
| 历史文件路径 | `~/.aily/workspace/memory/work/` | `~/.hermes/customer-alert/memory/work/` |
| 自动探测 | ✅ 优先检测 `~/.aily` | ✅ 检测 `~/.hermes` |
| 显式指定 | `--history-path` / `config["history_path"]` | 同左 |
| 卡片发送 | `scripts/send_card.py`（lark-cli） | 同左 |

历史文件路径探测顺序：`--history-path` 显式指定 > `~/.aily` 存在 > `~/.hermes` 存在 > `~/customer-alert/memory/work/`（通用兜底）。

---

## 定时任务（每日早报）

Aily / Hermes 的定时任务每天早上 8:00 执行：

```
Step 1: Researcher 搜索客户动态（7天内，P0 信源：36氪/虎嗅/投中网/IT桔子/极客公园）
Step 2: Analyst 评估商机价值（高/中/低优先级 + 置信度标签）
Step 3: Writer 生成跟进话术（套用模板）
Step 4: evaluator.py 质检（评分 <80 禁止发送）
Step 5: format_card.py 生成卡片 → send_card.py 发送（硬门禁）
Step 6: lifecycle.py post --sent 写入历史（只写 clean_alerts）
```

---

## 核心脚本

| 脚本 | 作用 |
|------|------|
| `scripts/evaluator.py` | 五维度质检（50/25/15/10+去重10），<80 退出码 1 |
| `scripts/engine.py` | Hook 引擎（插件调度 + 评分汇总） |
| `scripts/format_card.py` | 生成飞书卡片 markdown（标准语法，双环境兼容） |
| `scripts/send_card.py` | 硬门禁发送（读 evaluator 评分，<80 物理阻止） |
| `scripts/lifecycle.py` | 发送后收尾：写历史（clean_alerts）+ token 统计 |

## 目录结构

```
customer-alert/
├── SKILL.md                  # 主文档（触发条件/流程/规则）
├── README.md                 # 本文件（分发说明）
├── HEARTBEAT.md              # 心跳模式（近实时监控）
├── config/
│   └── customers.json        # 🎯 客户清单配置（改这里）
├── hooks/
│   ├── base.py               # Hook 协议
│   ├── config_loader.py      # 配置加载（v2.1.0）
│   ├── paths.py              # 环境路径探测（v2.1.0）
│   ├── research/             # 搜索阶段：品牌黑名单、日期过滤
│   ├── evaluate/             # 质检阶段：去重、URL验证、信息准确性、质量检查
│   └── lifecycle/            # 收尾：历史写入、token统计、错误日志
├── scripts/                  # CLI 脚本
└── tests/                    # 106 个测试（pytest 全绿）
```

---

## 常见问题

**Q：换客户后 URL 验证总误报「张冠李戴」？**
A：`brand_aliases` 没配全。每个客户的中英文品牌名都要列上，URL 页面里能找到任意一个别名才算匹配通过。

**Q：历史记录在哪？能换位置吗？**
A：环境自动探测（见上表），或用 `--history-path` 显式指定。

**Q：测试里 9 个 skipped 是什么？**
A：v1.7.0 新旧实现对拍测试——备份已清理，测试自动跳过，属于预期行为。

**Q：分数 80-90 能发吗？**
A：SKILL.md 流程要求先优化再二次质检；`send_card.py` 会打印警告提示。物理拦截线是 <80。
