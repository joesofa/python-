---
title: ETF轮动二阶
type: strategy-family
category: ETF动量轮动
symbol: MULTI_ETF
etf: '[[多标的ETF轮动池]]'
period: 5m
status: 实盘候选
snapshot_count: 7
latest_date: '2026-08-12'
latest_file: version/ETF轮动二阶/20260812_v5.2_ETF轮动二阶_综合评分多方案对比.py
strategy_name: ETFSecondOrderRotation
oss_enabled: true
oss_bucket: quantlily
oss_prefix: ETFSecondOrderRotation/
oss_prefix_conflict: true
append_tradelog: false
delayed_put: false
after_hours_49: false
t1_guard: false
experiment_count: 0
tags:
- strategy
- strategy/ETF动量轮动
- period/5m
---

# ETF轮动二阶

- **策略类别**：ETF动量轮动  
- **交易标的**：[[多标的ETF轮动池|MULTI_ETF 多标的ETF轮动池]]  
- **K 线周期**：`5m`  
- **当前状态**：`实盘候选`  
- **最新快照**：`version/ETF轮动二阶/20260812_v5.2_ETF轮动二阶_综合评分多方案对比.py`（共 `7` 个历史快照）


> [!danger] 检测到 Aliyun OSS 前缀冲突（高危实盘风险）
> 当前策略前缀 `ETFMomentumRotationStrategyV3/` 与 **ETF动量轮动5m** 重复！
> 若两个策略同时在 `quantlily` 桶运行实盘，将互相覆盖 `position.json` 导致账本错乱。
> 请立即按照 [[Aliyun OSS 账本与隔离规范]] 为其分配独立 `OSS_OBJECT_PREFIX` 与 `STRATEGY_NAME`。


## 实盘工程化特性检查


| 检查项 | 状态 | 说明 |
| --- | --- | --- |
| OSS HTTP V1 账本 | 已启用 | Bucket `quantlily` / Prefix `ETFSecondOrderRotation/` |
| AppendObject 日志 (`tradelog_a.txt`) | 未接入 | 避免 GET+PUT 历史全文触发非法 IP |
| 成交后延迟 PUT (`OSS_PUT_AFTER_DEAL_SEC`) | 未接入 | 防止委托成交与定时器叠加写 OSS |
| 15:00 盘后定价 (`prType=49`) | 未启用 | 收盘 K 线在 15:00~15:30 窗口即时执行 |
| T+1 / 买入日冻结保护 | 未检测到 | 避免实盘当日买入信号误触发卖出 |
| QMT `pandas/ast` 启动修复 | 未包含 | 规避一创 QMT 残缺 `ast` 模块崩溃 |

## 版本迭代记录（同步自 `策略版本记录.md`）


| 日期 | 版本标签 | 快照文件 | 关键变更说明 |
| --- | --- | --- | --- |
| 2026-07-10 | ETF轮动二阶 v1 | `20260710_v1_ETF轮动二阶_原始xtquant版.py` | 原始 xtquant 独立脚本（斜率+加速度因子、无 QMT 回测/OSS）。 |
| 2026-07-10 | ETF轮动二阶 v6 | `20260710_v6_ETF轮动二阶_差分加速度_ATR标准化_TOP1.py` | 差分/回归一阶+二阶、ATR标准化；入场 Th1/Th2+可选双窗共振；Score=Slope+2.5*Acc 只持TOP1；连续Acc减半/清仓；流动性过滤与跨境EMA。 |

## 相关导航

- 返回 [[00-研究工作台]]
- 打开数据库：[[策略家族总览.base]] ｜ [[参数优化排行榜.base]]
- 查看可视化总图：[[策略架构与演进总图.canvas]] ｜ [[核心策略演进路线.canvas]]
