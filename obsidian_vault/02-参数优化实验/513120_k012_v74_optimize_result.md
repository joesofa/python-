---
title: 513120_k012_v74_optimize_result
type: optimization-result
source_json: 513120_k012_v74_optimize_result.json
symbol: 513120.SH
etf: '[[513120.SH]]'
category: VWAP/K012
period: 60m
run_date: '2026-09-03'
tags:
- optimization
- strategy/VWAP-K012
- period/60m
strategy_family: '[[vwap51312060m]]'
bars: 3012
cagr_pct: 44.59
cagr_valid_pct: 241.66
max_dd_pct: 18.34
max_dd_valid_pct: 9.41
sharpe: 1.85
score_blend: 143.31
n_trades: 216
bh_cagr_pct: 11.44
bh_max_dd_pct: 41.06
---

# 513120_k012_v74_optimize_result

- **来源文件**：`513120_k012_v74_optimize_result.json`  
- **关联策略家族**：[[vwap51312060m]]  
- **标的 / 周期**：[[513120.SH|513120.SH 港股创新药ETF]] / `60m`  
- **样本区间**：`2022-07-12` ~ `2026-09-03`（验证集切分：`2025-09-26`，K 线数：`3012`）


> [!abstract] 优化口径与规则
> 513120 60m v7.4: raise-then-stop, T+2, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 44.59 | 11.44 |
| 验证集年化 CAGR (%) | 241.66 | — |
| 全样本最大回撤 MaxDD (%) | 18.34 | 41.06 |
| 验证集最大回撤 MaxDD (%) | 9.41 | — |
| 夏普比率 | 1.85 | — |
| 交易笔数 | 216 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `8` |
| `N_LONG` | `2` |
| `RANGE_LENGTH` | `3` |
| `TRS_BASE_POINTS` | `18` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
