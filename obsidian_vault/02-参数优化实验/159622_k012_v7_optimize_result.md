---
title: 159622_k012_v7_optimize_result
type: optimization-result
source_json: 159622_k012_v7_optimize_result.json
symbol: 159622.SZ
etf: '[[159622.SZ]]'
category: VWAP/K012
period: 60m
run_date: '2026-08-16'
tags:
- optimization
- strategy/VWAP-K012
- period/60m
strategy_family: '[[159622vwap60m]]'
bars: 2081
cagr_pct: 40.39
cagr_valid_pct: 209.44
max_dd_pct: 14.99
max_dd_valid_pct: 14.99
sharpe: 1.21
score_blend: 117.3
n_trades: 90
bh_cagr_pct: 12.84
bh_max_dd_pct: 39.39
---

# 159622_k012_v7_optimize_result

- **来源文件**：`159622_k012_v7_optimize_result.json`  
- **关联策略家族**：[[159622vwap60m]]  
- **标的 / 周期**：[[159622.SZ|159622.SZ 创新药ETF]] / `60m`  
- **样本区间**：`2023-10-09` ~ `2026-08-14`（验证集切分：`2025-04-16`，K 线数：`2081`）


> [!abstract] 优化口径与规则
> v7: raise-then-stop, T+2, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 40.39 | 12.84 |
| 验证集年化 CAGR (%) | 209.44 | — |
| 全样本最大回撤 MaxDD (%) | 14.99 | 39.39 |
| 验证集最大回撤 MaxDD (%) | 14.99 | — |
| 夏普比率 | 1.21 | — |
| 交易笔数 | 90 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `10` |
| `N_LONG` | `5` |
| `RANGE_LENGTH` | `3` |
| `TRS_BASE_POINTS` | `28` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
