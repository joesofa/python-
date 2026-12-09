---
title: RUMI策略
type: strategy-family
category: RUMI趋势
symbol: 159949.SZ
etf: '[[159949.SZ]]'
period: 60m
status: 实盘候选
snapshot_count: 4
latest_date: '2026-08-30'
latest_file: version/RUMI策略/20260830_v2.5_RUMI策略_QMT_15994960m综合分最高.py
strategy_name: RUMIAdv159949
oss_enabled: true
oss_bucket: quantlily
oss_prefix: RUMIAdv159949/
oss_prefix_conflict: false
append_tradelog: false
delayed_put: false
after_hours_49: false
t1_guard: false
experiment_count: 4
tags:
- strategy
- strategy/RUMI趋势
- period/60m
best_cagr_pct: 19.24
best_max_dd_pct: 21.51
---

# RUMI策略

- **策略类别**：RUMI趋势  
- **交易标的**：[[159949.SZ|159949.SZ 创业板50ETF]]  
- **K 线周期**：`60m`  
- **当前状态**：`实盘候选`  
- **最新快照**：`version/RUMI策略/20260830_v2.5_RUMI策略_QMT_15994960m综合分最高.py`（共 `4` 个历史快照）


> [!success] Aliyun OSS 独立账本已配置
> Bucket：`quantlily` ｜ Prefix：`RUMIAdv159949/` ｜ 策略备注：`RUMIAdv159949`。
> 遵循 [[Aliyun OSS 账本与隔离规范]] 与 [[QMT 实盘防坑手册]]。


## 实盘工程化特性检查


| 检查项 | 状态 | 说明 |
| --- | --- | --- |
| OSS HTTP V1 账本 | 已启用 | Bucket `quantlily` / Prefix `RUMIAdv159949/` |
| AppendObject 日志 (`tradelog_a.txt`) | 未接入 | 避免 GET+PUT 历史全文触发非法 IP |
| 成交后延迟 PUT (`OSS_PUT_AFTER_DEAL_SEC`) | 未接入 | 防止委托成交与定时器叠加写 OSS |
| 15:00 盘后定价 (`prType=49`) | 未启用 | 收盘 K 线在 15:00~15:30 窗口即时执行 |
| T+1 / 买入日冻结保护 | 未检测到 | 避免实盘当日买入信号误触发卖出 |
| QMT `pandas/ast` 启动修复 | 未包含 | 规避一创 QMT 残缺 `ast` 模块崩溃 |

## 关联参数优化实验


| 实验档案 | 运行日期 | 全样本 CAGR (%) | 全样本 MaxDD (%) | 夏普 | 交易笔数 |
| --- | --- | ---: | ---: | ---: | ---: |
| [[rumi_adv_60m_qmt_optimize_result\|rumi_adv_60m_qmt_optimize_result]] | 2026-08-30 | 19.24 | 39.51 | 0.76 | 73 |
| [[rumi_adv_60m_refine_best_params\|rumi_adv_60m_refine_best_params]] | 2026-06-06 | 15.75 | 21.51 | 0.85 | 158 |
| [[rumi_60m_best_params\|rumi_60m_best_params]] | 2026-04-11 | 14.00 | 30.50 | 0.76 | 81 |
| [[rumi_adv_60m_best_params\|rumi_adv_60m_best_params]] | 2026-06-05 | 11.05 | 23.64 | 0.71 | 155 |

## 版本迭代记录（同步自 `策略版本记录.md`）


| 日期 | 版本标签 | 快照文件 | 关键变更说明 |
| --- | --- | --- | --- |
| 2026-05-19 | RUMI 进阶 v2 | `20260519_v2_RUMI策略_QMT_进阶KRange_OSS.py` | 进阶 RUMI：OS=SMA/WMA 比值、AOS 突破/跌破通道进场；KRange ATR+ER+RSI 只上移跟踪止损；OSS 账本（RUMIAdv159949/）。 |
| 2026-08-30 | RUMI 进阶 v2.4 | `20260830_v2.4_RUMI策略_QMT_写参前_10_20_15.py` | 写入网格参数前快照：`S/L/OS=10/20/15`，`HI/LO=15/25`，ATR `2.5/3.5`。 |
| 2026-08-30 | RUMI 进阶 v2.5 | `20260830_v2.5_RUMI策略_QMT_15994960m综合分最高.py` | `15994960m.csv` 13248 组综合分最高：`S/L/OS=5/20/15`，`HI/LO=10/35`，ATR `2.0/3.0`。全样本约 CAGR 19.2%、回撤 39.5%。止损 ER/RSI（64–70 行）未改。工作版 `RUMI策略_QMT.py`。 |

## 相关导航

- 返回 [[00-研究工作台]]
- 打开数据库：[[策略家族总览.base]] ｜ [[参数优化排行榜.base]]
- 查看可视化总图：[[策略架构与演进总图.canvas]] ｜ [[核心策略演进路线.canvas]]
