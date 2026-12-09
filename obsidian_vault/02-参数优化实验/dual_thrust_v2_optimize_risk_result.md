---
title: dual_thrust_v2_optimize_risk_result
type: optimization-result
source_json: dual_thrust_v2_optimize_risk_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: DualThrust
period: 60m
run_date: '2026-07-26'
tags:
- optimization
- strategy/DualThrust
- period/60m
strategy_family: '[[dual_thrust策略]]'
bars: 7570
cagr_pct: 20.94
max_dd_pct: 12.48
sharpe: 1.28
n_trades: 230
---

# dual_thrust_v2_optimize_risk_result

- **来源文件**：`dual_thrust_v2_optimize_risk_result.json`  
- **关联策略家族**：[[dual_thrust策略]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `60m`  
- **样本区间**：`2020-01-02` ~ `2026-04-03`（验证集切分：`—`，K 线数：`7570`）


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 20.94 | — |
| 验证集年化 CAGR (%) | — | — |
| 全样本最大回撤 MaxDD (%) | 12.48 | — |
| 验证集最大回撤 MaxDD (%) | — | — |
| 夏普比率 | 1.28 | — |
| 交易笔数 | 230 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `period` | `16.0` |
| `k1` | `0.4` |
| `k2` | `0.3` |
| `atr_period` | `14.0` |
| `atr_stop_n` | `5.0` |
| `struct_low_bars` | `20.0` |
| `trend_fast` | `10.0` |
| `trend_slow` | `20.0` |
| `cooldown_bars` | `0.0` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
