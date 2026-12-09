---
title: rumi_adv_60m_qmt_optimize_result
type: optimization-result
source_json: rumi_adv_60m_qmt_optimize_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: RUMI趋势
period: 60m
run_date: '2026-08-30'
tags:
- optimization
- strategy/RUMI趋势
- period/60m
strategy_family: '[[RUMI策略]]'
bars: 3620
cagr_pct: 19.24
max_dd_pct: 39.51
sharpe: 0.76
score_blend: 0.333
n_trades: 73
---

# rumi_adv_60m_qmt_optimize_result

- **来源文件**：`rumi_adv_60m_qmt_optimize_result.json`  
- **关联策略家族**：[[RUMI策略]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `60m`  
- **样本区间**：`—` ~ `—`（验证集切分：`—`，K 线数：`3620`）


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 19.24 | — |
| 验证集年化 CAGR (%) | — | — |
| 全样本最大回撤 MaxDD (%) | 39.51 | — |
| 验证集最大回撤 MaxDD (%) | — | — |
| 夏普比率 | 0.76 | — |
| 交易笔数 | 73 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `LENGTH_S` | `5` |
| `LENGTH_L` | `20` |
| `LENGTH_OS` | `15` |
| `HI_AOS_PERIOD` | `10` |
| `LO_AOS_PERIOD` | `35` |
| `ATR_INIT_MULT` | `2.0` |
| `ATR_TRAIL_MULT` | `3.0` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
