---
title: 159949_trendline_v25_buqi_optimize_result
type: optimization-result
source_json: 159949_trendline_v25_buqi_optimize_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: 趋势线突破
period: 60m
run_date: '2026-09-19'
tags:
- optimization
- strategy/趋势线突破
- period/60m
strategy_family: '[[趋势线策略_159949_60m买2条]]'
bars: 4556
cagr_pct: 33.18
cagr_valid_pct: 66.91
max_dd_pct: 21.62
max_dd_valid_pct: 10.92
sharpe: 1.62
score_blend: 27.94
n_trades: 278
bh_cagr_pct: 0.92
bh_max_dd_pct: 59.07
---

# 159949_trendline_v25_buqi_optimize_result

- **来源文件**：`159949_trendline_v25_buqi_optimize_result.json`  
- **关联策略家族**：[[趋势线策略_159949_60m买2条]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `60m`  
- **样本区间**：`2021-12-01` ~ `2026-08-26`（验证集切分：`2024-01-01`，K 线数：`4556`）


> [!abstract] 优化口径与规则
> trendline v2.5 peak-TRS + struct-stop, vol-window, min touches, N-bar confirm


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 33.18 | 0.92 |
| 验证集年化 CAGR (%) | 66.91 | — |
| 全样本最大回撤 MaxDD (%) | 21.62 | 59.07 |
| 验证集最大回撤 MaxDD (%) | 10.92 | — |
| 夏普比率 | 1.62 | — |
| 交易笔数 | 278 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `MIN_TOUCHES` | `2` |
| `TRENDLINE_CONFIRM_BARS` | `1` |
| `LOOKBACK_MIN` | `16` |
| `LOOKBACK_MAX` | `160` |
| `TRENDLINE_TOUCH_PCT` | `1.0` |
| `TRS_STOP_PCT` | `5.0` |
| `BREAKOUT_VOL_RATIO` | `1.2` |
| `ATR_PCT_REF` | `0.012` |
| `USE_STRUCT_STOP` | `True` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
