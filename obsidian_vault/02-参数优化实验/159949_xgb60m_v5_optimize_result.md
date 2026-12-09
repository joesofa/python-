---
title: 159949_xgb60m_v5_optimize_result
type: optimization-result
source_json: 159949_xgb60m_v5_optimize_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: XGBoost机器学习
period: 60m
run_date: '2026-08-15'
tags:
- optimization
- strategy/XGBoost机器学习
- period/60m
strategy_family: '[[XGBoost159949策略60m再预测覆盖]]'
bars: 6056
cagr_pct: 9.6
cagr_valid_pct: 19.31
max_dd_pct: 61.73
max_dd_valid_pct: 48.03
sharpe: 0.48
score_blend: -37.25
n_trades: 1142
bh_cagr_pct: 14.09
bh_max_dd_pct: 59.77
---

# 159949_xgb60m_v5_optimize_result

- **来源文件**：`159949_xgb60m_v5_optimize_result.json`  
- **关联策略家族**：[[XGBoost159949策略60m再预测覆盖]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `60m`  
- **样本区间**：`2020-01-02` ~ `2026-04-03`（验证集切分：`2023-01-01`，K 线数：`6056`）


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 9.6 | 14.09 |
| 验证集年化 CAGR (%) | 19.31 | — |
| 全样本最大回撤 MaxDD (%) | 61.73 | 59.77 |
| 验证集最大回撤 MaxDD (%) | 48.03 | — |
| 夏普比率 | 0.48 | — |
| 交易笔数 | 1142 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `lookback` | `80` |
| `label_min_return` | `0.0008` |
| `train_min_bars` | `50` |
| `train_window` | `150` |
| `xgb_preset` | `v5` |
| `train_window_used` | `150` |
| `long_signal_min_proba` | `0.45` |
| `refined` | `True` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
