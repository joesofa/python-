---
title: 159622_k012_30m_optimize_result
type: optimization-result
source_json: 159622_k012_30m_optimize_result.json
symbol: 159622.SZ
etf: '[[159622.SZ]]'
category: VWAP/K012
period: 30m
run_date: '2026-08-26'
tags:
- optimization
- strategy/VWAP-K012
- period/30m
strategy_family: '[[159622vwap30m]]'
bars: 5512
cagr_pct: 34.39
cagr_valid_pct: 167.77
max_dd_pct: 10.8
max_dd_valid_pct: 7.63
sharpe: 1.76
score_blend: 105.96
n_trades: 192
bh_cagr_pct: 9.47
bh_max_dd_pct: 39.55
---

# 159622_k012_30m_optimize_result

- **来源文件**：`159622_k012_30m_optimize_result.json`  
- **关联策略家族**：[[159622vwap30m]]  
- **标的 / 周期**：[[159622.SZ|159622.SZ 创新药ETF]] / `30m`  
- **样本区间**：`2023-10-09` ~ `2026-08-14`（验证集切分：`2025-10-13`，K 线数：`5512`）


> [!abstract] 优化口径与规则
> 30m v1 / 60m v7: raise-then-stop, T+2, same-bar-no-buy, short_above_long


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 34.39 | 9.47 |
| 验证集年化 CAGR (%) | 167.77 | — |
| 全样本最大回撤 MaxDD (%) | 10.8 | 39.55 |
| 验证集最大回撤 MaxDD (%) | 7.63 | — |
| 夏普比率 | 1.76 | — |
| 交易笔数 | 192 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `SIGNAL_LENGTH` | `50` |
| `N_LONG` | `5` |
| `RANGE_LENGTH` | `5` |
| `TRS_BASE_POINTS` | `12` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
