---
title: 159949_xgb60m_v5413_buqi_optimize_result
type: optimization-result
source_json: 159949_xgb60m_v5413_buqi_optimize_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: XGBoost机器学习
period: 60m
run_date: '2026-09-19'
tags:
- optimization
- strategy/XGBoost机器学习
- period/60m
strategy_family: '[[XGBoost159949策略60m再预测覆盖]]'
bars: 4556
cagr_pct: 0.98
cagr_valid_pct: 1.76
max_dd_pct: 43.62
max_dd_valid_pct: 28.55
sharpe: 0.16
score_blend: -39.44
n_trades: 792
bh_cagr_pct: 0.92
bh_max_dd_pct: 59.07
---

# 159949_xgb60m_v5413_buqi_optimize_result

- **来源文件**：`159949_xgb60m_v5413_buqi_optimize_result.json`  
- **关联策略家族**：[[XGBoost159949策略60m再预测覆盖]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `60m`  
- **样本区间**：`2021-12-01` ~ `2026-08-26`（验证集切分：`2024-01-01`，K 线数：`4556`）


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 0.98 | 0.92 |
| 验证集年化 CAGR (%) | 1.76 | — |
| 全样本最大回撤 MaxDD (%) | 43.62 | 59.07 |
| 验证集最大回撤 MaxDD (%) | 28.55 | — |
| 夏普比率 | 0.16 | — |
| 交易笔数 | 792 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `lookback` | `60` |
| `label_min_return` | `0.0` |
| `train_min_bars` | `50` |
| `train_window` | `400` |
| `xgb_preset` | `deep` |
| `train_window_used` | `400` |
| `long_signal_min_proba` | `0.45` |
| `refined` | `True` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
