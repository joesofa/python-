---
title: dual_thrust_v2_optimize_result
type: optimization-result
source_json: dual_thrust_v2_optimize_result.json
symbol: 159949.SZ
etf: '[[159949.SZ]]'
category: DualThrust
period: 60m
run_date: '2026-08-28'
tags:
- optimization
- strategy/DualThrust
- period/60m
strategy_family: '[[dual_thrust策略]]'
bars: 3620
cagr_pct: 23.67
max_dd_pct: 15.62
sharpe: 1.46
n_trades: 140
---

# dual_thrust_v2_optimize_result

- **来源文件**：`dual_thrust_v2_optimize_result.json`  
- **关联策略家族**：[[dual_thrust策略]]  
- **标的 / 周期**：[[159949.SZ|159949.SZ 创业板50ETF]] / `60m`  
- **样本区间**：`2021-12-01` ~ `2026-08-26`（验证集切分：`—`，K 线数：`3620`）


## 绩效总览


| 指标 | 最优参数表现 | 买入持有基准 |
| --- | ---: | ---: |
| 全样本年化 CAGR (%) | 23.67 | — |
| 验证集年化 CAGR (%) | — | — |
| 全样本最大回撤 MaxDD (%) | 15.62 | — |
| 验证集最大回撤 MaxDD (%) | — | — |
| 夏普比率 | 1.46 | — |
| 交易笔数 | 140 | 1 |

## 最优参数组合


| 参数名 | 最优值 |
| --- | --- |
| `period` | `18.0` |
| `k1` | `0.3` |
| `k2` | `0.3` |
| `atr_period` | `22.0` |
| `atr_stop_n` | `6.0` |
| `struct_low_bars` | `25.0` |
| `trend_fast` | `10.0` |
| `trend_slow` | `20.0` |
| `cooldown_bars` | `2.0` |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
