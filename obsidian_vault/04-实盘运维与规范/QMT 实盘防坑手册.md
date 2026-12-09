---
title: QMT 实盘防坑手册
type: runbook
updated: '2026-12-09'
tags:
- live-ops
- qmt
- checklist
---

# QMT 实盘防坑手册

本手册提炼自 `策略版本记录.md` 中数十次实盘故障排查与版本演进（覆盖 [[ETF动量轮动5m]]、[[XGBoost159949策略60m再预测覆盖]]、[[159622vwap30m]]、[[159622vwap60m]]、[[趋势线策略_159622_60m买2条]]）。


## 1. 防一创「非法 IP」停策略（最高频实盘坑）

> [!warning] 核心触发原因
> 在 `deal_callback`、整点训练定时器或 2s flush 中高频连续执行 OSS `GET + PUT`（尤其是拉取整份 `tradelog.txt` 再上传），会触发券商风控判为「非法 IP」直接停掉策略。

- `deal_callback` **只更新内存账本**，绝不直连网络 PUT；统一交给主线程 2s flush 定时器。
- 成交后延迟写入：`OSS_PUT_AFTER_DEAL_SEC = 60`（未到点直接跳过，禁止在回调内 `sleep`）。
- 同一轮 flush 只写 `position.json` 或 `tradelog`，PUT 最小间隔 ≥ 2.5~3.0s。
- 日志改用 `AppendObject` 长期追加单一 `tradelog_a.txt`，**彻底禁止 GET 历史全文**。


## 2. T+1 / T+2 仓位与重启一致性

- 实盘只读 OSS 账本仓位（避免与手工仓或其他策略混仓），但买入预算取 `min(柜台可用, OSS._available_cash) × POSITION_CASH_PCT × 0.999`。
- 账本必须持久化 `buy_date` 与 `trs_stop`：买入当日跳过跟踪止损与破线卖（A 股 ETF T+1），重启后 `trs_stop = max(OSS, 最新锚价)`。
- XGBoost 60m 重启时保留 `last_trained` 标记：已训本根不再重训补单；早盘不把昨日 15:00 的 `last_trained` 清空。


## 3. 15:00 收盘 K 线与盘口扫单

- 15:00 收盘信号走当日 **15:00~15:30 盘后定价**（`passorder` `prType=49` / `PRTP_AFTER_FIX_PRICE`），右边界需包含 `15:30:59.999999`，过窗口自动作废不隔夜补单。
- 盘中限价扫单优先覆盖 3~5 档盘口并控制滑点上限（如 `LIVE_SWEEP_MAX_PCT=0.3%`），超时撤单重挂前须先重算可卖量与 T+1 冻结状态。


## 4. QMT 运行环境兼容修复

- **残缺 `ast` 崩溃**：一创 QMT 执行策略时可能注入残缺 `ast` 导致 `import pandas` 报 `module 'ast' has no attribute 'mod'`，须在导入前从标准库 `Lib/ast.py` 强制重载完整 `ast`。
- **旧版 pandas 兼容**：避免 `Rolling.rank` 等高版本方法，改用窗口手工分位计算。
- **规避 `lxml` 崩溃**：引用 Tushare 时用 `importlib.util.spec_from_file_location` 加载 `DataApi`。


## 5. 本次 `策略版本记录.md` 同步健康检查

- 重复记录行数：`1` 条（第 61 行：`2026-09-16 | XGBoost159949 60m再预测 v5.5.2 | version/XGBoost159949策略60m再预测覆盖/20260916_v5.5.2_XGBoost159949策略60m再预测覆盖_OSS_无覆盖硬止损_卖出只看OSS账本仓位.py`）
- `version/` 中尚未登记至 `策略版本记录.md` 的最新快照：`7` 个


  - `version/159622vwap30m/20260923_v2.1_159622vwap30m_T2会话计数盘中补计.py`
  - `version/159622vwap60m/20260919_v7.6_159622vwap60m_深跌反弹通道提前入场.py`
  - `version/159949日内枢轴马丁/20260922_v12_159949_枢轴区间二层_OSS_v16_T1.py`
  - `version/ETF动量轮动5m/20260920_v36.8_ETF动量轮动5m_下跌过滤+新鲜度门控+TRS3.5.py`
  - `version/ETF轮动二阶/20260812_v5.2_ETF轮动二阶_综合评分多方案对比.py`
  - `version/XGBoost159949策略60m再预测覆盖/20260924_v5.4.15_XGBoost159949策略60m再预测覆盖_OSS_卖出T2买回.py`
  - `version/趋势线策略_159622_60m买2条/20261008_v2.5_趋势线策略_159622_QMT_60m_S11_OSS账本_撤单同根补单.py`

## 关联导航

- [[Aliyun OSS 账本与隔离规范]]
- [[核心策略演进路线.canvas]]
- [[00-研究工作台]]
