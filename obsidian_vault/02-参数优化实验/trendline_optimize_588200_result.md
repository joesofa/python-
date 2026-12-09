---
title: trendline_optimize_588200_result
type: optimization-result
source_json: trendline_optimize_588200_result.json
symbol: 588200.SH
etf: '[[588200.SH]]'
category: 趋势线突破
period: 60m
run_date: '2026-05-31'
tags:
- optimization
- strategy/趋势线突破
- period/60m
strategy_family: '[[趋势线策略_159949_60m买2条]]'
cagr_pct: 51.02
max_dd_pct: 15.53
sharpe: 1.62
n_trades: 60
---

# trendline_optimize_588200_result

- **来源文件**：`trendline_optimize_588200_result.json`  
- **关联策略家族**：[[趋势线策略_159949_60m买2条]]  
- **标的 / 周期**：[[588200.SH|588200.SH 科创芯片ETF]] / `60m`  
- **样本区间**：`2023-10-09` ~ `2026-04-24`（验证集切分：`—`，K 线数：`—`）


> [!abstract] 优化口径与规则
> calmar


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 51.02 | — |
| 验证集年化 CAGR (%) | — | — |
| 全样本最大回撤 MaxDD (%) | 15.53 | — |
| 验证集最大回撤 MaxDD (%) | — | — |
| 夏普比率 | 1.62 | — |
| 交易笔数 | 60 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SWING_WINDOW` | `5.0` |
| `TRENDLINE_TOUCH_PCT` | `0.8` |
| `MIN_TOUCHES` | `2.0` |
| `BREAKOUT_LOOKBACK` | `50.0` |
| `TRENDLINE_CONFIRM_BARS` | `1.0` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
