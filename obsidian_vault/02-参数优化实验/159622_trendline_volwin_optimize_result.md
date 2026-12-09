---
title: 159622_trendline_volwin_optimize_result
type: optimization-result
source_json: 159622_trendline_volwin_optimize_result.json
symbol: 159622.SZ
etf: '[[159622.SZ]]'
category: 趋势线突破
period: 60m
run_date: '2026-09-11'
tags:
- optimization
- strategy/趋势线突破
- period/60m
strategy_family: '[[趋势线策略_159622_60m买2条]]'
bars: 2756
cagr_pct: 21.34
cagr_valid_pct: 90.5
max_dd_pct: 21.27
max_dd_valid_pct: 20.6
sharpe: 1.06
score_blend: 51.7
n_trades: 68
bh_cagr_pct: 9.55
bh_max_dd_pct: 39.39
---

# 159622_trendline_volwin_optimize_result

- **来源文件**：`159622_trendline_volwin_optimize_result.json`  
- **关联策略家族**：[[趋势线策略_159622_60m买2条]]  
- **标的 / 周期**：[[159622.SZ|159622.SZ 创新药ETF]] / `60m`  
- **样本区间**：`2023-10-09` ~ `2026-08-14`（验证集切分：`2025-10-13`，K 线数：`2756`）


> [!abstract] 优化口径与规则
> trendline v2 vol-window, min touches, N-bar confirm, ATR lookback


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 21.34 | 9.55 |
| 验证集年化 CAGR (%) | 90.5 | — |
| 全样本最大回撤 MaxDD (%) | 21.27 | 39.39 |
| 验证集最大回撤 MaxDD (%) | 20.6 | — |
| 夏普比率 | 1.06 | — |
| 交易笔数 | 68 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `MIN_TOUCHES` | `3` |
| `TRENDLINE_CONFIRM_BARS` | `3` |
| `LOOKBACK_MIN` | `40` |
| `LOOKBACK_MAX` | `160` |
| `TRENDLINE_TOUCH_PCT` | `1.0` |
| `TRS_STOP_PCT` | `5.0` |
| `BREAKOUT_VOL_RATIO` | `1.2` |
| `ATR_PCT_REF` | `0.012` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
