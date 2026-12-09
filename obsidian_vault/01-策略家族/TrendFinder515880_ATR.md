---
title: TrendFinder515880_ATR
type: strategy-family
category: TrendFinder
symbol: 515880.SH
etf: '[[515880.SH]]'
period: 60m
status: 研究归档
snapshot_count: 1
latest_date: '2026-02-11'
latest_file: version/TrendFinder515880_ATR/20260211_v1_TrendFinderTiger_ATR_改前backtrader.py
strategy_name: TrendFinder515880_ATR
oss_enabled: false
oss_bucket: ''
oss_prefix: ''
oss_prefix_conflict: false
append_tradelog: false
delayed_put: false
after_hours_49: false
t1_guard: false
experiment_count: 1
tags:
- strategy
- strategy/TrendFinder
- period/60m
best_max_dd_pct: 11.91
---

# TrendFinder515880_ATR

- **策略类别**：TrendFinder  
- **交易标的**：[[515880.SH|515880.SH 通信ETF]]  
- **K 线周期**：`60m`  
- **当前状态**：`研究归档`  
- **最新快照**：`version/TrendFinder515880_ATR/20260211_v1_TrendFinderTiger_ATR_改前backtrader.py`（共 `1` 个历史快照）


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

## 关联参数优化实验


| 实验档案 | 运行日期 | 全样本 CAGR (%) | 全样本 MaxDD (%) | 夏普 | 交易笔数 |
| --- | --- | ---: | ---: | ---: | ---: |
| [[trend_finder_optimize_588200_result\|trend_finder_optimize_588200_result]] | 2026-06-25 | — | 11.91 | 2.13 | 87 |

## 版本迭代记录（同步自 `策略版本记录.md`）


| 日期 | 版本标签 | 快照文件 | 关键变更说明 |
| --- | --- | --- | --- |
| 2026-02-11 | TrendFinder515880_ATR | `20260211_v1_TrendFinderTiger_ATR_改前backtrader.py` | 改前 Backtrader 版快照；工作版改为 QMT 60m 一体策略（对标 `vwap51588060m.py`：定时器、`passorder`、OSS/持仓、`deal_callback`），标的 `515880.SH`，通道 N=20、Wilder ATR(14)×2.5。 |

## 相关导航

- 返回 [[00-研究工作台]]
- 打开数据库：[[策略家族总览.base]] ｜ [[参数优化排行榜.base]]
- 查看可视化总图：[[策略架构与演进总图.canvas]] ｜ [[核心策略演进路线.canvas]]
