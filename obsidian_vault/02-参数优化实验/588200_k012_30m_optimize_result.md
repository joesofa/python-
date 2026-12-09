---
title: 588200_k012_30m_optimize_result
type: optimization-result
source_json: 588200_k012_30m_optimize_result.json
symbol: 588200.SH
etf: '[[588200.SH]]'
category: VWAP/K012
period: 30m
run_date: '2026-08-26'
tags:
- optimization
- strategy/VWAP-K012
- period/30m
strategy_family: '[[vwap58820030m]]'
bars: 5512
cagr_pct: 73.35
cagr_valid_pct: 525.45
max_dd_pct: 17.15
max_dd_valid_pct: 15.07
sharpe: 1.94
score_blend: 313.13
n_trades: 62
bh_cagr_pct: 55.03
bh_max_dd_pct: 37.95
---

# 588200_k012_30m_optimize_result

- **来源文件**：`588200_k012_30m_optimize_result.json`  
- **关联策略家族**：[[vwap58820030m]]  
- **标的 / 周期**：[[588200.SH|588200.SH 科创芯片ETF]] / `30m`  
- **样本区间**：`2023-10-09` ~ `2026-08-14`（验证集切分：`2025-10-13`，K 线数：`5512`）


> [!abstract] 优化口径与规则
> 30m v1 / 60m v7: raise-then-stop, T+2, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 73.35 | 55.03 |
| 验证集年化 CAGR (%) | 525.45 | — |
| 全样本最大回撤 MaxDD (%) | 17.15 | 37.95 |
| 验证集最大回撤 MaxDD (%) | 15.07 | — |
| 夏普比率 | 1.94 | — |
| 交易笔数 | 62 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `22` |
| `N_LONG` | `2` |
| `RANGE_LENGTH` | `10` |
| `TRS_BASE_POINTS` | `60` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
