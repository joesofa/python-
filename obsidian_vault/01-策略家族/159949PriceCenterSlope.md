---
title: 159949PriceCenterSlope
type: strategy-family
category: 斜率趋势
symbol: 159949.SZ
etf: '[[159949.SZ]]'
period: 60m
status: 研究归档
snapshot_count: 6
latest_date: '2026-09-01'
latest_file: version/159949PriceCenterSlope/rerank_slope_params_by_year.py
strategy_name: 159949PriceCenterSlope
oss_enabled: false
oss_bucket: ''
oss_prefix: ''
oss_prefix_conflict: false
append_tradelog: false
delayed_put: false
after_hours_49: false
t1_guard: false
experiment_count: 0
tags:
- strategy
- strategy/斜率趋势
- period/60m
---

# 159949PriceCenterSlope

- **策略类别**：斜率趋势  
- **交易标的**：[[159949.SZ|159949.SZ 创业板50ETF]]  
- **K 线周期**：`60m`  
- **当前状态**：`研究归档`  
- **最新快照**：`version/159949PriceCenterSlope/rerank_slope_params_by_year.py`（共 `6` 个历史快照）


> [!info] 本地/回测研究策略
> 最新快照尚未接入 Aliyun OSS HTTP 账本；上线实盘前请参照 [[Aliyun OSS 账本与隔离规范]] 补齐独立前缀与延迟写入。


## 实盘工程化特性检查


| 检查项 | 状态 | 说明 |
| --- | --- | --- |
| OSS HTTP V1 账本 | 未启用 | Bucket `—` / Prefix `—` |
| AppendObject 日志 (`tradelog_a.txt`) | 未接入 | 避免 GET+PUT 历史全文触发非法 IP |
| 成交后延迟 PUT (`OSS_PUT_AFTER_DEAL_SEC`) | 未接入 | 防止委托成交与定时器叠加写 OSS |
| 15:00 盘后定价 (`prType=49`) | 未启用 | 收盘 K 线在 15:00~15:30 窗口即时执行 |
| T+1 / 买入日冻结保护 | 未检测到 | 避免实盘当日买入信号误触发卖出 |
| QMT `pandas/ast` 启动修复 | 未包含 | 规避一创 QMT 残缺 `ast` 模块崩溃 |

## 相关导航

- 返回 [[00-研究工作台]]
- 打开数据库：[[策略家族总览.base]] ｜ [[参数优化排行榜.base]]
- 查看可视化总图：[[策略架构与演进总图.canvas]] ｜ [[核心策略演进路线.canvas]]
