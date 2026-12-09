---
title: 159622_trendline_v27_optimize_result
type: optimization-result
source_json: 159622_trendline_v27_optimize_result.json
symbol: 159622.SZ
etf: '[[159622.SZ]]'
category: 趋势线突破
period: 60m
run_date: '2026-09-25'
tags:
- optimization
- strategy/趋势线突破
- period/60m
strategy_family: '[[趋势线策略_159622_60m买2条]]'
bars: 2860
cagr_pct: 27.51
cagr_valid_pct: 124.57
max_dd_pct: 12.75
max_dd_valid_pct: 12.64
sharpe: 1.42
score_blend: 79.38
n_trades: 90
bh_cagr_pct: 10.08
bh_max_dd_pct: 39.39
---

# 159622_trendline_v27_optimize_result

- **来源文件**：`159622_trendline_v27_optimize_result.json`  
- **关联策略家族**：[[趋势线策略_159622_60m买2条]]  
- **标的 / 周期**：[[159622.SZ|159622.SZ 创新药ETF]] / `60m`  
- **样本区间**：`2023-10-09` ~ `2026-09-21`（验证集切分：`2025-11-06`，K 线数：`2860`）


> [!abstract] 优化口径与规则
> trendline v2.5 peak-TRS + struct-stop, vol-window, min touches, N-bar confirm


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 27.51 | 10.08 |
| 验证集年化 CAGR (%) | 124.57 | — |
| 全样本最大回撤 MaxDD (%) | 12.75 | 39.39 |
| 验证集最大回撤 MaxDD (%) | 12.64 | — |
| 夏普比率 | 1.42 | — |
| 交易笔数 | 90 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `MIN_TOUCHES` | `3` |
| `TRENDLINE_CONFIRM_BARS` | `3` |
| `LOOKBACK_MIN` | `40` |
| `LOOKBACK_MAX` | `160` |
| `TRENDLINE_TOUCH_PCT` | `1.5` |
| `TRS_STOP_PCT` | `5.0` |
| `BREAKOUT_VOL_RATIO` | `1.2` |
| `ATR_PCT_REF` | `0.012` |
| `USE_STRUCT_STOP` | `True` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
