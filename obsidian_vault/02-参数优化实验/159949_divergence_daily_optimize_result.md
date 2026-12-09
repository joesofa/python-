---
title: 159949_divergence_daily_optimize_result
type: optimization-result
source_json: 159949_divergence_daily_optimize_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: 指标背离
period: 1d
run_date: '2026-07-17'
tags:
- optimization
- strategy/指标背离
- period/1d
strategy_family: '[[159949日线RSI背离]]'
cagr_pct: 12.92
cagr_valid_pct: 12.43
max_dd_pct: 26.99
max_dd_valid_pct: 26.99
sharpe: 0.66
score_blend: -6.82
n_trades: 5
---

# 159949_divergence_daily_optimize_result

- **来源文件**：`159949_divergence_daily_optimize_result.json`  
- **关联策略家族**：[[159949日线RSI背离]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `1d`  
- **样本区间**：`—` ~ `—`（验证集切分：`2023-01-01`，K 线数：`—`）


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 12.92 | — |
| 验证集年化 CAGR (%) | 12.43 | — |
| 全样本最大回撤 MaxDD (%) | 26.99 | — |
| 验证集最大回撤 MaxDD (%) | 26.99 | — |
| 夏普比率 | 0.66 | — |
| 交易笔数 | 5 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `rsi_period` | `10` |
| `pivot_order` | `2` |
| `min_pivot_gap` | `8` |
| `rsi_bull_max` | `40.0` |
| `rsi_bear_min` | `None` |
| `min_price_pct` | `0.005` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
