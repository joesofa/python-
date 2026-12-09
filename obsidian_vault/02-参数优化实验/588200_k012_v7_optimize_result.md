---
title: 588200_k012_v7_optimize_result
type: optimization-result
source_json: 588200_k012_v7_optimize_result.json
symbol: 588200.SH
etf: '[[588200.SH]]'
category: VWAP/K012
period: 60m
run_date: '2026-08-26'
tags:
- optimization
- strategy/VWAP-K012
- period/60m
strategy_family: '[[vwap58820060m]]'
bars: 2756
cagr_pct: 36.8
cagr_valid_pct: 184.11
max_dd_pct: 12.61
max_dd_valid_pct: 6.91
sharpe: 1.77
score_blend: 113.72
n_trades: 108
bh_cagr_pct: 9.55
bh_max_dd_pct: 39.39
---

# 588200_k012_v7_optimize_result

- **来源文件**：`588200_k012_v7_optimize_result.json`  
- **关联策略家族**：[[vwap58820060m]]  
- **标的 / 周期**：[[588200.SH|588200.SH 科创芯片ETF]] / `60m`  
- **样本区间**：`2023-10-09` ~ `2026-08-14`（验证集切分：`2025-10-13`，K 线数：`2756`）


> [!abstract] 优化口径与规则
> v7: raise-then-stop, T+2, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 36.8 | 9.55 |
| 验证集年化 CAGR (%) | 184.11 | — |
| 全样本最大回撤 MaxDD (%) | 12.61 | 39.39 |
| 验证集最大回撤 MaxDD (%) | 6.91 | — |
| 夏普比率 | 1.77 | — |
| 交易笔数 | 108 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `10` |
| `N_LONG` | `5` |
| `RANGE_LENGTH` | `3` |
| `TRS_BASE_POINTS` | `28` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
