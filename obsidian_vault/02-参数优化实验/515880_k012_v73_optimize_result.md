---
title: 515880_k012_v73_optimize_result
type: optimization-result
source_json: 515880_k012_v73_optimize_result.json
symbol: 515880.SH
etf: '[[515880.SH]]'
category: VWAP/K012
period: 60m
run_date: '2026-08-31'
tags:
- optimization
- strategy/VWAP-K012
- period/60m
strategy_family: '[[vwap51588060m]]'
bars: 3576
cagr_pct: 51.2
cagr_valid_pct: 296.68
max_dd_pct: 19.8
max_dd_valid_pct: 17.9
sharpe: 1.45
score_blend: 169.68
n_trades: 132
bh_cagr_pct: 42.34
bh_max_dd_pct: 42.35
---

# 515880_k012_v73_optimize_result

- **来源文件**：`515880_k012_v73_optimize_result.json`  
- **关联策略家族**：[[vwap51588060m]]  
- **标的 / 周期**：[[515880.SH|515880.SH 通信ETF]] / `60m`  
- **样本区间**：`2021-12-01` ~ `2026-08-26`（验证集切分：`2025-07-21`，K 线数：`3576`）


> [!abstract] 优化口径与规则
> 515880 60m v7.3: raise-then-stop, T+2, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 51.2 | 42.34 |
| 验证集年化 CAGR (%) | 296.68 | — |
| 全样本最大回撤 MaxDD (%) | 19.8 | 42.35 |
| 验证集最大回撤 MaxDD (%) | 17.9 | — |
| 夏普比率 | 1.45 | — |
| 交易笔数 | 132 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `8` |
| `N_LONG` | `2` |
| `RANGE_LENGTH` | `2` |
| `TRS_BASE_POINTS` | `45` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
