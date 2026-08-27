# HEARTBEAT 模式（近实时监控）

心跳模式用于**近实时**捕捉客户重大动态（如盘中突发融资、重大人事变动），与定时任务（每日早报）互补。

## 与定时任务的区别

| 维度 | 定时任务（daily） | 心跳模式（heartbeat） |
|------|-------------------|----------------------|
| 触发 | 每天早上 8:00 | 按需/近实时 |
| 搜索窗口 | 7 天 | 48 小时（`last_48h`） |
| 日期有效期 | 融资/IPO/收购 7 天，其他 14 天 | 一律 ≤3 天 |
| pub_date 要求 | 7 天内 | 48 小时内 |
| 输出 | 完整日报卡片 | 精简卡片（可关数据概览） |

## 执行流程

与 daily 完全一致，仅两处不同：

```bash
# 1. 搜索窗口用 48 小时
web_search(query, date_range="last_48h")

# 2. evaluator 加 --mode heartbeat
python3 scripts/evaluator.py --input <writer_output.json> --output eval_result.json --mode heartbeat
```

`send_card.py` / `format_card.py` / `lifecycle.py` 无需改动（lifecycle 的 `--mode` 默认 heartbeat）。

## 心跳注意事项

- 心跳模式日期门槛更严（48h/3 天），**宁漏报不误报**——拿不准的事件直接丢弃
- 搜索结果缓存：心跳模式**禁用**搜索缓存（同一客户 7 天内不重复搜索的规则不适用于心跳，否则永远搜不到新动态）
- 心跳推送也受「单日推送 5 条上限」约束，超限需人工确认
- 心跳发送成功后同样必须执行 `lifecycle.py post --sent` 写入历史（防跨批次重复）

## 触发建议

- 你关注的客户有重大资本动作（融资/IPO）时
- 重点客户高管变动当天
- 其他团队有「盯盘」需求的场景
