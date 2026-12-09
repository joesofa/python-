---
title: 159622_xgb60m_v53_xlsx_optimize_result
type: optimization-result
source_json: 159622_xgb60m_v53_xlsx_optimize_result.json
symbol: 159622.SZ
etf: '[[159622.SZ]]'
category: XGBoost机器学习
period: 60m
run_date: '2026-08-22'
tags:
- optimization
- strategy/XGBoost机器学习
- period/60m
strategy_family: '[[XGBoost159622策略60m再预测覆盖]]'
bars: 2756
cagr_pct: 7.62
cagr_valid_pct: 27.72
max_dd_pct: 37.37
max_dd_valid_pct: 21.44
sharpe: 0.4
score_blend: 1.71
n_trades: 438
bh_cagr_pct: 9.55
bh_max_dd_pct: 39.39
---

# 159622_xgb60m_v53_xlsx_optimize_result

- **来源文件**：`159622_xgb60m_v53_xlsx_optimize_result.json`  
- **关联策略家族**：[[XGBoost159622策略60m再预测覆盖]]  
- **标的 / 周期**：[[159622.SZ|159622.SZ 创新药ETF]] / `60m`  
- **样本区间**：`2023-10-09` ~ `2026-08-14`（验证集切分：`2025-10-13`，K 线数：`2756`）


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 7.62 | 9.55 |
| 验证集年化 CAGR (%) | 27.72 | — |
| 全样本最大回撤 MaxDD (%) | 37.37 | 39.39 |
| 验证集最大回撤 MaxDD (%) | 21.44 | — |
| 夏普比率 | 0.4 | — |
| 交易笔数 | 438 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `lookback` | `60` |
| `label_min_return` | `0.0` |
| `train_min_bars` | `50` |
| `train_window` | `250` |
| `xgb_preset` | `v5` |
| `train_window_used` | `250` |
| `long_signal_min_proba` | `0.4` |
| `refined` | `True` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
