---
title: 159949_trendline_volwin_optimize_result
type: optimization-result
source_json: 159949_trendline_volwin_optimize_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: 趋势线突破
period: 60m
run_date: '2026-09-09'
tags:
- optimization
- strategy/趋势线突破
- period/60m
strategy_family: '[[趋势线策略_159949_60m买2条]]'
bars: 3620
cagr_pct: 27.24
cagr_valid_pct: 123.23
max_dd_pct: 35.21
max_dd_valid_pct: 11.94
sharpe: 1.13
score_blend: 63.58
n_trades: 236
bh_cagr_pct: 1.16
bh_max_dd_pct: 59.07
---

# 159949_trendline_volwin_optimize_result

- **来源文件**：`159949_trendline_volwin_optimize_result.json`  
- **关联策略家族**：[[趋势线策略_159949_60m买2条]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `60m`  
- **样本区间**：`2021-12-01` ~ `2026-08-26`（验证集切分：`2025-07-16`，K 线数：`3620`）


> [!abstract] 优化口径与规则
> trendline v2 vol-window, min touches, N-bar confirm, ATR lookback


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 27.24 | 1.16 |
| 验证集年化 CAGR (%) | 123.23 | — |
| 全样本最大回撤 MaxDD (%) | 35.21 | 59.07 |
| 验证集最大回撤 MaxDD (%) | 11.94 | — |
| 夏普比率 | 1.13 | — |
| 交易笔数 | 236 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `MIN_TOUCHES` | `2` |
| `TRENDLINE_CONFIRM_BARS` | `1` |
| `LOOKBACK_MIN` | `24` |
| `LOOKBACK_MAX` | `160` |
| `TRENDLINE_TOUCH_PCT` | `1.0` |
| `TRS_STOP_PCT` | `5.0` |
| `BREAKOUT_VOL_RATIO` | `1.2` |
| `ATR_PCT_REF` | `0.012` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
