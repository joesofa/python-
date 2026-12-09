---
title: vwap日线
type: strategy-family
category: VWAP/K012
symbol: 159949.SZ
etf: '[[159949.SZ]]'
period: 1d
status: 实盘候选
snapshot_count: 2
latest_date: '2026-07-11'
latest_file: version/vwap日线/20260711_v2_vwap日线_QMT_OSS账本.py
strategy_name: VWAPDaily159949
oss_enabled: true
oss_bucket: quantlily
oss_prefix: VWAPDaily159949/
oss_prefix_conflict: false
append_tradelog: false
delayed_put: false
after_hours_49: false
t1_guard: false
experiment_count: 0
tags:
- strategy
- strategy/VWAP-K012
- period/1d
---

# vwap日线

- **策略类别**：VWAP/K012  
- **交易标的**：[[159949.SZ|159949.SZ 创业板50ETF]]  
- **K 线周期**：`1d`  
- **当前状态**：`实盘候选`  
- **最新快照**：`version/vwap日线/20260711_v2_vwap日线_QMT_OSS账本.py`（共 `2` 个历史快照）


> [!success] Aliyun OSS 独立账本已配置
> Bucket：`quantlily` ｜ Prefix：`VWAPDaily159949/` ｜ 策略备注：`VWAPDaily159949`。
> 遵循 [[Aliyun OSS 账本与隔离规范]] 与 [[QMT 实盘防坑手册]]。


## 实盘工程化特性检查


| 检查项 | 状态 | 说明 |
| --- | --- | --- |
| OSS HTTP V1 账本 | 已启用 | Bucket `quantlily` / Prefix `VWAPDaily159949/` |
| AppendObject 日志 (`tradelog_a.txt`) | 未接入 | 避免 GET+PUT 历史全文触发非法 IP |
| 成交后延迟 PUT (`OSS_PUT_AFTER_DEAL_SEC`) | 未接入 | 防止委托成交与定时器叠加写 OSS |
| 15:00 盘后定价 (`prType=49`) | 未启用 | 收盘 K 线在 15:00~15:30 窗口即时执行 |
| T+1 / 买入日冻结保护 | 未检测到 | 避免实盘当日买入信号误触发卖出 |
| QMT `pandas/ast` 启动修复 | 未包含 | 规避一创 QMT 残缺 `ast` 模块崩溃 |

## 版本迭代记录（同步自 `策略版本记录.md`）


| 日期 | 版本标签 | 快照文件 | 关键变更说明 |
| --- | --- | --- | --- |
| 2026-07-11 | vwap日线 v1 | `20260711_v1_vwap日线_聚宽原版.py` | 聚宽原版：159949 日线滚动 VWAP（N=15、ANTI_LOOKAHEAD）突破买/跌破卖。 |
| 2026-07-11 | vwap日线 v2 | `20260711_v2_vwap日线_QMT_OSS账本.py` | QMT 回测实盘一体 + OSS 账本（`VWAPDaily159949/`）；实盘 14:55~14:57 先卖后买；回测日线 handlebar + 5m 买价估算；无跟踪止损。 |

## 相关导航

- 返回 [[00-研究工作台]]
- 打开数据库：[[策略家族总览.base]] ｜ [[参数优化排行榜.base]]
- 查看可视化总图：[[策略架构与演进总图.canvas]] ｜ [[核心策略演进路线.canvas]]
