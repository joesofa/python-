---
title: trend_finder_optimize_588200_result
type: optimization-result
source_json: trend_finder_optimize_588200_result.json
symbol: 588200.SH
etf: '[[588200.SH]]'
category: TrendFinder
period: 60m
run_date: '2026-06-25'
tags:
- optimization
- strategy/TrendFinder
- period/60m
strategy_family: '[[TrendFinder515880_ATR]]'
max_dd_pct: 11.91
sharpe: 2.13
n_trades: 87
---

# trend_finder_optimize_588200_result

- **来源文件**：`trend_finder_optimize_588200_result.json`  
- **关联策略家族**：[[TrendFinder515880_ATR]]  
- **标的 / 周期**：[[588200.SH|588200.SH 科创芯片ETF]] / `60m`  
- **样本区间**：`—` ~ `—`（验证集切分：`—`，K 线数：`—`）


> [!abstract] 优化口径与规则
> calmar


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | — | — |
| 验证集年化 CAGR (%) | — | — |
| 全样本最大回撤 MaxDD (%) | 11.91 | — |
| 验证集最大回撤 MaxDD (%) | — | — |
| 夏普比率 | 2.13 | — |
| 交易笔数 | 87 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `CHANNEL_PERIOD` | `12.0` |
| `ATR_PERIOD` | `12.0` |
| `ADX_PERIOD` | `12.0` |
| `ADX_STRONG` | `30.0` |
| `ADX_WEAK` | `20.0` |
| `ATR_MULT_BASE` | `3.0` |
| `ATR_MULT_STRONG_TREND` | `3.5` |
| `ATR_MULT_CHOPPY` | `1.9` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
