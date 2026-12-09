---
title: 159622_k012_15m_v2_wide_optimize_result
type: optimization-result
source_json: 159622_k012_15m_v2_wide_optimize_result.json
symbol: 159622.SZ
etf: '[[159622.SZ]]'
category: VWAP/K012
period: 5m
run_date: '2026-09-09'
tags:
- optimization
- strategy/VWAP-K012
- period/5m
strategy_family: '[[159622vwap15m]]'
bars: 11024
cagr_pct: 39.81
cagr_valid_pct: 205.5
max_dd_pct: 21.74
max_dd_valid_pct: 12.02
sharpe: 1.56
score_blend: 117.01
n_trades: 404
bh_cagr_pct: 9.68
bh_max_dd_pct: 39.66
---

# 159622_k012_15m_v2_wide_optimize_result

- **来源文件**：`159622_k012_15m_v2_wide_optimize_result.json`  
- **关联策略家族**：[[159622vwap15m]]  
- **标的 / 周期**：[[159622.SZ|159622.SZ 创新药ETF]] / `5m`  
- **样本区间**：`2023-10-09` ~ `2026-08-14`（验证集切分：`2025-10-13`，K 线数：`11024`）


> [!abstract] 优化口径与规则
> 15m v2 / 60m v7.4: raise-then-stop, T+2, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 39.81 | 9.68 |
| 验证集年化 CAGR (%) | 205.5 | — |
| 全样本最大回撤 MaxDD (%) | 21.74 | 39.66 |
| 验证集最大回撤 MaxDD (%) | 12.02 | — |
| 夏普比率 | 1.56 | — |
| 交易笔数 | 404 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `15` |
| `N_LONG` | `2` |
| `RANGE_LENGTH` | `3` |
| `TRS_BASE_POINTS` | `12` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
