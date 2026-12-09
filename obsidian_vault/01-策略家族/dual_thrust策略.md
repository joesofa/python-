---
title: dual_thrust策略
type: strategy-family
category: DualThrust
symbol: 159949.SZ
etf: '[[159949.SZ]]'
period: 60m
status: 研究归档
snapshot_count: 3
latest_date: '2026-08-28'
latest_file: version/dual_thrust策略/20260828_v3_dual_thrust策略_15994960m网格最优.py
strategy_name: DualThrust159949_60m
oss_enabled: false
oss_bucket: ''
oss_prefix: ''
oss_prefix_conflict: false
append_tradelog: false
delayed_put: false
after_hours_49: false
t1_guard: true
experiment_count: 3
tags:
- strategy
- strategy/DualThrust
- period/60m
best_cagr_pct: 23.67
best_max_dd_pct: 12.48
---

# dual_thrust策略

- **策略类别**：DualThrust  
- **交易标的**：[[159949.SZ|159949.SZ 创业板50ETF]]  
- **K 线周期**：`60m`  
- **当前状态**：`研究归档`  
- **最新快照**：`version/dual_thrust策略/20260828_v3_dual_thrust策略_15994960m网格最优.py`（共 `3` 个历史快照）


> [!info] 本地/回测研究策略
> 最新快照尚未接入 Aliyun OSS HTTP 账本；上线实盘前请参照 [[Aliyun OSS 账本与隔离规范]] 补齐独立前缀与延迟写入。


## 实盘工程化特性检查


| 检查项 | 状态 | 说明 |
| --- | --- | --- |
| OSS HTTP V1 账本 | 未启用 | Bucket `—` / Prefix `—` |
| AppendObject 日志 (`tradelog_a.txt`) | 未接入 | 避免 GET+PUT 历史全文触发非法 IP |
| 成交后延迟 PUT (`OSS_PUT_AFTER_DEAL_SEC`) | 未接入 | 防止委托成交与定时器叠加写 OSS |
| 15:00 盘后定价 (`prType=49`) | 未启用 | 收盘 K 线在 15:00~15:30 窗口即时执行 |
| T+1 / 买入日冻结保护 | 已接入 | 避免实盘当日买入信号误触发卖出 |
| QMT `pandas/ast` 启动修复 | 未包含 | 规避一创 QMT 残缺 `ast` 模块崩溃 |

## 关联参数优化实验


| 实验档案 | 运行日期 | 全样本 CAGR (%) | 全样本 MaxDD (%) | 夏普 | 交易笔数 |
| --- | --- | ---: | ---: | ---: | ---: |
| [[dual_thrust_v2_optimize_result\|dual_thrust_v2_optimize_result]] | 2026-08-28 | 23.67 | 15.62 | 1.46 | 140 |
| [[dual_thrust_optimize_result\|dual_thrust_optimize_result]] | 2026-07-26 | 20.99 | 23.24 | 1.27 | 214 |
| [[dual_thrust_v2_optimize_risk_result\|dual_thrust_v2_optimize_risk_result]] | 2026-07-26 | 20.94 | 12.48 | 1.28 | 230 |

## 版本迭代记录（同步自 `策略版本记录.md`）


| 日期 | 版本标签 | 快照文件 | 关键变更说明 |
| --- | --- | --- | --- |
| 2026-04-25 | dual thrust策略 | `20260425_v1_dual_thrust策略_当前版.py` | 当前优化版快照：成交回调识别、策略状态保存/恢复、ATR 止损状态重建、同 K 平仓后不再买回。 |
| 2026-07-26 | dual thrust策略 v2 | `20260726_v2_dual_thrust策略.py` | 趋势过滤 MA10/20、退出冷却 2 根。2026-08-28 已原地写入网格参数（同 v3）：`period=18, K1=K2=0.3, ATR=18×5, 结构低=25`。 |
| 2026-08-28 | dual thrust策略 v3 | `20260828_v3_dual_thrust策略_15994960m网格最优.py` | `15994960m.csv` 网格（Sharpe）：`DUAL_PERIOD=18, K1=K2=0.3, STRUCT_LOW_BARS=25`；ATR 仍 18×5。全样本约 CAGR 23.7%、回撤 15.6%。 |

## 相关导航

- 返回 [[00-研究工作台]]
- 打开数据库：[[策略家族总览.base]] ｜ [[参数优化排行榜.base]]
- 查看可视化总图：[[策略架构与演进总图.canvas]] ｜ [[核心策略演进路线.canvas]]
