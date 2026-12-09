---
title: trendline_optimize_15994930m_partial_result
type: optimization-result
source_json: trendline_optimize_15994930m_partial_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: 趋势线突破
period: 30m
run_date: '2026-06-06'
tags:
- optimization
- strategy/趋势线突破
- period/30m
strategy_family: '[[趋势线策略_159949_60m买2条]]'
cagr_pct: 20.83
max_dd_pct: 4.18
sharpe: 1.89
n_trades: 2
---

# trendline_optimize_15994930m_partial_result

- **来源文件**：`trendline_optimize_15994930m_partial_result.json`  
- **关联策略家族**：[[趋势线策略_159949_60m买2条]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `30m`  
- **样本区间**：`2020-01-02` ~ `2020-04-29`（验证集切分：`—`，K 线数：`—`）


> [!abstract] 优化口径与规则
> calmar


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 20.83 | — |
| 验证集年化 CAGR (%) | — | — |
| 全样本最大回撤 MaxDD (%) | 4.18 | — |
| 验证集最大回撤 MaxDD (%) | — | — |
| 夏普比率 | 1.89 | — |
| 交易笔数 | 2 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SWING_WINDOW` | `15.0` |
| `TRENDLINE_TOUCH_PCT` | `0.5` |
| `MIN_TOUCHES` | `4.0` |
| `BREAKOUT_LOOKBACK` | `120.0` |
| `TRENDLINE_CONFIRM_BARS` | `2.0` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
