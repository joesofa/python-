---
title: 512710_k012_v74_optimize_result
type: optimization-result
source_json: 512710_k012_v74_optimize_result.json
symbol: 512710.SH
etf: '[[512710.SH]]'
category: VWAP/K012
period: 60m
run_date: '2026-09-10'
tags:
- optimization
- strategy/VWAP-K012
- period/60m
strategy_family: '[[vwap51271060m]]'
bars: 3620
cagr_pct: 10.88
cagr_valid_pct: 41.08
max_dd_pct: 20.0
max_dd_valid_pct: 20.0
sharpe: 0.61
score_blend: 17.35
n_trades: 54
bh_cagr_pct: -11.87
bh_max_dd_pct: 58.32
---

# 512710_k012_v74_optimize_result

- **来源文件**：`512710_k012_v74_optimize_result.json`  
- **关联策略家族**：[[vwap51271060m]]  
- **标的 / 周期**：[[512710.SH|512710.SH 军工龙头ETF]] / `60m`  
- **样本区间**：`2021-12-01` ~ `2026-09-10`（验证集切分：`2025-07-31`，K 线数：`3620`）


> [!abstract] 优化口径与规则
> 512710 60m v7.4: raise-then-stop, T+2, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 10.88 | -11.87 |
| 验证集年化 CAGR (%) | 41.08 | — |
| 全样本最大回撤 MaxDD (%) | 20.0 | 58.32 |
| 验证集最大回撤 MaxDD (%) | 20.0 | — |
| 夏普比率 | 0.61 | — |
| 交易笔数 | 54 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `10` |
| `N_LONG` | `5` |
| `RANGE_LENGTH` | `5` |
| `TRS_BASE_POINTS` | `60` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
