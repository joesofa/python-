---
title: ETF动量轮动5m
type: strategy-family
category: ETF动量轮动
symbol: MULTI_ETF
etf: '[[多标的ETF轮动池]]'
period: 5m
status: 实盘主力
snapshot_count: 50
latest_date: '2026-09-20'
latest_file: version/ETF动量轮动5m/20260920_v36.8_ETF动量轮动5m_下跌过滤+新鲜度门控+TRS3.5.py
strategy_name: ETFMomentumRotationStrategyV3
oss_enabled: true
oss_bucket: quantlily
oss_prefix: ETFMomentumRotationStrategyV3/
oss_prefix_conflict: true
append_tradelog: true
delayed_put: true
after_hours_49: false
t1_guard: false
experiment_count: 0
tags:
- strategy
- strategy/ETF动量轮动
- period/5m
---

# ETF动量轮动5m

- **策略类别**：ETF动量轮动  
- **交易标的**：[[多标的ETF轮动池|MULTI_ETF 多标的ETF轮动池]]  
- **K 线周期**：`5m`  
- **当前状态**：`实盘主力`  
- **最新快照**：`version/ETF动量轮动5m/20260920_v36.8_ETF动量轮动5m_下跌过滤+新鲜度门控+TRS3.5.py`（共 `50` 个历史快照）


> [!danger] 检测到 Aliyun OSS 前缀冲突（高危实盘风险）
> 当前策略前缀 `ETFMomentumRotationStrategyV3/` 与 **ETF轮动二阶 (工作版 version/ETF轮动二阶.py)** 重复！
> 若两个策略同时在 `quantlily` 桶运行实盘，将互相覆盖 `position.json` 导致账本错乱。
> 请立即按照 [[Aliyun OSS 账本与隔离规范]] 为其分配独立 `OSS_OBJECT_PREFIX` 与 `STRATEGY_NAME`。


## 实盘工程化特性检查


| 检查项 | 状态 | 说明 |
| --- | --- | --- |
| OSS HTTP V1 账本 | 已启用 | Bucket `quantlily` / Prefix `ETFMomentumRotationStrategyV3/` |
| AppendObject 日志 (`tradelog_a.txt`) | 已接入 | 避免 GET+PUT 历史全文触发非法 IP |
| 成交后延迟 PUT (`OSS_PUT_AFTER_DEAL_SEC`) | 已接入 | 防止委托成交与定时器叠加写 OSS |
| 15:00 盘后定价 (`prType=49`) | 未启用 | 收盘 K 线在 15:00~15:30 窗口即时执行 |
| T+1 / 买入日冻结保护 | 未检测到 | 避免实盘当日买入信号误触发卖出 |
| QMT `pandas/ast` 启动修复 | 未包含 | 规避一创 QMT 残缺 `ast` 模块崩溃 |

## 版本迭代记录（同步自 `策略版本记录.md`）


| 日期 | 版本标签 | 快照文件 | 关键变更说明 |
| --- | --- | --- | --- |
| 2026-07-12 | ETF动量轮动5m v33 | `20260712_v33_ETF动量轮动5m_OSS账本_重启按昨高重算止损.py` | 基于 v25：实盘 **15min** 按 5m 收盘抬升 trs_stop，**仅创新高时**写 OSS position.json；restart 直接读 OSS 不重算；止损破线检查仍 **5min**、连续 2 根 5m 收盘破线。 |
| 2026-07-13 | ETF动量轮动5m v34 | `20260713_v34_ETF动量轮动5m_OSS账本_止损30min新高写OSS.py` | 基于 v25：实盘 **30min** 按 5m 收盘抬升 trs_stop，**仅创新高时**写 OSS position.json；止损破线检查仍 **5min**；init 仍 max(OSS, 现价×(1-pct)) 重算。 |
| 2026-07-14 | ETF动量轮动5m v35 | `20260714_v35_ETF动量轮动5m_OSS账本_动量下降得分换仓_止损30min新高写OSS.py` | 基于 v30：动量下降退出按 score 名次换仓不变；新增 **30min** trs_stop 抬价写 OSS（仅新高 PUT）；止损破线仍 **5min**；init 重算同 v34。 |
| 2026-07-14 | ETF动量轮动5m v36 | `20260714_v36_ETF动量轮动5m_OSS账本_止损30min新高写OSS_tick抬价.py` | 修复 v35 抬价仅用 5m 收盘易漏新高：改 **max(tick,5m收盘)** 抬价；30min/OSS 诊断日志；PUT 失败延迟重试；**init 重算 trs_stop 后写 OSS**（修复收盘重启只写 tradelog 不写 position.json）。 |
| 2026-08-02 | ETF动量轮动5m v36.1 | `20260802_v36.1_ETF动量轮动5m_OSS账本_等柜台资金覆盖再买_tick抬价.py` | 基于 v36：轮动卖单了结后**轮询柜台 m_dAvailable 直至≥账本预算**（0.999×(OSS现金+预估卖出)）再下买单；超时跳过本轮买入，避免卖出款未到账仅用 1.4 万零碎资金买满（同 v31）。 |
| 2026-08-04 | ETF动量轮动5m v36.2 | `20260804_v36.2_ETF动量轮动5m_OSS账本_等柜台资金覆盖再买_tick抬价.py` | 修复轮动 OSS **双写 position.json**：finally 过早清空 `_rotation_ledger_sold/bought`，2s 定时器跳过账本对齐检查先写入旧持仓；改用 `_rotation_oss_pending` 直至 deal_callback 对齐后只 PUT 一次。 |
| 2026-08-14 | ETF动量轮动5m v36.4 | `20260814_v36.4_ETF动量轮动5m_OSS账本_成交后10秒再写OSS.py` | 买卖委托了结后**不再 5s 轮询等待 deal_callback**；成交完成后延迟 **10s** 再写 OSS `position.json`，避免轮动线程立刻 PUT 与 2s 定时器叠加触发一创非法 IP。`deal_callback` 仍只更新内存。 |
| 2026-08-28 | ETF动量轮动5m v36.5 | `20260828_v36.5_ETF动量轮动5m_OSS账本_日线日历越界修复.py` | 修复 09:35 当日日 K 未入库时 `get_previous_nth_trading_date` 越界、轮动无列表；算分失败不再标记 `_rotation_done_date`；实盘取日历用本机日期。 |
| 2026-09-13 | ETF动量轮动5m v36.6 | `20260913_v36.6_ETF动量轮动5m_OSS账本_成交后延迟1分钟写OSS.py` | 成交后延迟 **60 秒** 再 PUT OSS 账本（`OSS_PUT_AFTER_DEAL_SEC=60`，轮动 `LIVE_ROTATION_OSS_FLUSH_DELAY_SEC=60`）；止损成交同样延迟；PUT 间隔未到则跳过而非 sleep。日线日历修复同 v36.5。 |
| 2026-09-15 | ETF动量轮动5m v36.7 | `20260915_v36.7_ETF动量轮动5m_OSS账本_tradelog长期追加同一文件.py` | tradelog 长期追加同一个 **`tradelog_a.txt`**，禁止 GET 历史全文；旧 `tradelog.txt` 不能再 Append。`position.json` 仍 GET+PUT，成交后延迟 60 秒同 v36.6。 |
| 2026-09-27 | ETF动量轮动5m v36.11 | `20260927_v36.11_ETF动量轮动5m_换仓得分滞后.py` | 排名换仓滞后：持仓得分仍为正且未触发动量下降/过热/震荡空仓时，新标的 score 须比持仓至少高 `ROTATION_SWITCH_SCORE_GAP=1.0` 才换；否则继续持有。空仓开仓不看差距。新鲜度门控与 3.5% 跟踪止损同 v36.10。v36.10 未覆盖。 |
| 2026-10-05 | ETF动量轮动5m v36.12 | `20261005_v36.12_ETF动量轮动5m_震荡持仓保护+波动率仓位.py` | 沪深300震荡过滤只暂停新开仓，不主动清仓；新仓按候选池中位数/标的20日波动率缩放，最低25%、最高100%，缺失波动率则跳过买入；排名换仓保留 v36.7 即时切换，不加入固定分差门槛。 |
| 2026-08-13 | ETF动量轮动5m v36.3 | `20260813_v36.3_ETF动量轮动5m_OSS账本_动量横截面标准化.py` | 基于 v36.2：对当日有效 `momentum` 做横截面 Z-score，`score = momentum_z × 效率系数`；原始动量（%）仍用于超阈过滤与 `momentum_delta` 退出。开关 `MOMENTUM_CROSS_SECTION_ZSCORE`。 |
| 2026-07-20 | ETF动量轮动5m v37 | `20260720_v37_ETF动量轮动5m_OSS账本_动量下降score前5扫描换仓_止损30min_tick抬价(实盘).py` | 基于 v36：持仓动量下降退出后从 **score 榜第1~前5** 依次扫描，第一个未超阈/非止损已卖/非刚退出即选入（替代 v30 只试第1或第2）；其余止损/OSS/tick 抬价同 v36。 |
| 2026-06-07 | ETF动量轮动5m 初始提交 | `20260607_v0_ETF动量轮动5m_OSS账本_20260607初始提交版.py` | **2026-06-07** 仓库初始快照另存；2222 行；对方最优价卖出、ORDER_TIMEOUT=60；无 v18–v21 及 7/6 卖单改动。 |

## 相关导航

- 返回 [[00-研究工作台]]
- 打开数据库：[[策略家族总览.base]] ｜ [[参数优化排行榜.base]]
- 查看可视化总图：[[策略架构与演进总图.canvas]] ｜ [[核心策略演进路线.canvas]]
