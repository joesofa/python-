---
title: 588200_k012_v61_optimize_result
type: optimization-result
source_json: 588200_k012_v61_optimize_result.json
symbol: 588200.SH
etf: '[[588200.SH]]'
category: VWAP/K012
period: 60m
run_date: '2026-08-27'
tags:
- optimization
- strategy/VWAP-K012
- period/60m
strategy_family: '[[vwap58820060m]]'
bars: 2756
cagr_pct: 80.79
cagr_valid_pct: 604.36
max_dd_pct: 21.34
max_dd_valid_pct: 13.28
sharpe: 1.87
score_blend: 352.81
n_trades: 88
bh_cagr_pct: 54.74
bh_max_dd_pct: 37.96
---

# 588200_k012_v61_optimize_result

- **来源文件**：`588200_k012_v61_optimize_result.json`  
- **关联策略家族**：[[vwap58820060m]]  
- **标的 / 周期**：[[588200.SH|588200.SH 科创芯片ETF]] / `60m`  
- **样本区间**：`2023-10-09` ~ `2026-08-14`（验证集切分：`2025-10-01`，K 线数：`2756`）


> [!abstract] 优化口径与规则
> v6.1: raise-then-stop, T+1, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 80.79 | 54.74 |
| 验证集年化 CAGR (%) | 604.36 | — |
| 全样本最大回撤 MaxDD (%) | 21.34 | 37.96 |
| 验证集最大回撤 MaxDD (%) | 13.28 | — |
| 夏普比率 | 1.87 | — |
| 交易笔数 | 88 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `5` |
| `N_LONG` | `2` |
| `RANGE_LENGTH` | `3` |
| `TRS_BASE_POINTS` | `60` |
| `is_v61_default` | `False` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
