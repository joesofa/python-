---
title: Aliyun OSS 账本与隔离规范
type: runbook
oss_bucket: quantlily
updated: '2026-12-09'
conflict_count: 2
tags:
- live-ops
- oss
- audit
---

# Aliyun OSS 账本与隔离规范

> [!important] 统一 Bucket 铁律（来自仓库 `AGENTS.md`）
> 所有实盘策略 `OSS_BUCKET_NAME` 一律固定为 ==`quantlily`==，Endpoint 为 `https://quantlily.oss-cn-shanghai.aliyuncs.com`。
> 策略之间**严格通过不同的 `OSS_OBJECT_PREFIX` 与 `STRATEGY_NAME` 隔离账本**，严禁换桶或共用前缀。


> [!danger] 本次自动审计发现 OSS 前缀冲突
> - 前缀 `159622K01230m/` 被多个策略共用：**159622vwap30m**、**vwap58820030m**
> - 前缀 `ETFMomentumRotationStrategyV3/` 被多个策略共用：**ETF动量轮动5m**、**ETF轮动二阶 (工作版 version/ETF轮动二阶.py)**
> 请在上线实盘前为冲突策略分配独立前缀，避免 `position.json` 互相覆盖！


## HTTP + V1 签名标准（无 `oss2` 依赖）

QMT 精简 Python 环境常缺少 `oss2` 或限制本地 FileIO，实盘策略统一采用 `requests` + 经典 V1 HMAC-SHA1 签名：


| 要素 | 规范 |
| --- | --- |
| Endpoint | `https://quantlily.oss-cn-shanghai.aliyuncs.com` |
| Object URL | `endpoint + '/' + urllib.parse.quote(object_key, safe='/')` |
| Canonical Resource | `/quantlily/<object_key>` |
| 持仓账本 | `<OSS_OBJECT_PREFIX>position.json`（含 `_available_cash`、`buy_date`、`trs_stop`） |
| 交易日志 | `<OSS_OBJECT_PREFIX>tradelog_a.txt`（推荐 `AppendObject` 只追加，禁止 GET 全文再 PUT） |
| 密钥管理 | 读取 `OSS_ACCESS_KEY_ID` / `OSS_ACCESS_KEY_SECRET` 环境变量，严禁明文入库 |

## 当前全部已配置 OSS 前缀清单


| 策略家族 | 标的 | OSS 前缀 | 冲突状态 | 日志模式 |
| --- | --- | --- | --- | --- |
| [[159622vwap15m\|159622vwap15m]] | [[159622.SZ\|159622.SZ]] | `159622K01215m/` | [独立] | PUT (`tradelog.txt`) |
| [[159622vwap30m\|159622vwap30m]] | [[159622.SZ\|159622.SZ]] | `159622K01230m/` | [冲突] | AppendObject (`tradelog_a.txt`) |
| [[vwap58820030m\|vwap58820030m]] | [[588200.SH\|588200.SH]] | `159622K01230m/` | [冲突] | PUT (`tradelog.txt`) |
| [[159622vwap60m\|159622vwap60m]] | [[159622.SZ\|159622.SZ]] | `159622K01260m/` | [独立] | AppendObject (`tradelog_a.txt`) |
| [[趋势线策略_159622_60m买2条\|趋势线策略_159622_60m买2条]] | [[159622.SZ\|159622.SZ]] | `159622Trendline60m/` | [独立] | AppendObject (`tradelog_a.txt`) |
| [[159949日内枢轴马丁\|159949日内枢轴马丁]] | [[159949.SZ\|159949.SZ]] | `159949PivotZone2L/` | [独立] | PUT (`tradelog.txt`) |
| [[趋势线策略_159949_60m买2条\|趋势线策略_159949_60m买2条]] | [[159949.SZ\|159949.SZ]] | `159949Trendline60m/` | [独立] | AppendObject (`tradelog_a.txt`) |
| [[vwap51271060m\|vwap51271060m]] | [[512710.SH\|512710.SH]] | `512710K01260m/` | [独立] | PUT (`tradelog.txt`) |
| [[vwap51312060m\|vwap51312060m]] | [[513120.SH\|513120.SH]] | `513120K01260m/` | [独立] | PUT (`tradelog.txt`) |
| [[vwap51588060m\|vwap51588060m]] | [[515880.SH\|515880.SH]] | `515880K01260m/` | [独立] | PUT (`tradelog.txt`) |
| [[ETF动量轮动5m\|ETF动量轮动5m]] | [[多标的ETF轮动池\|MULTI_ETF]] | `ETFMomentumRotationStrategyV3/` | [冲突] | AppendObject (`tradelog_a.txt`) |
| [[ETF轮动二阶\|ETF轮动二阶]] | [[多标的ETF轮动池\|MULTI_ETF]] | `ETFSecondOrderRotation/`（工作版：`ETFMomentumRotationStrategyV3/`） | [冲突] | PUT (`tradelog.txt`) |
| [[RUMI策略\|RUMI策略]] | [[159949.SZ\|159949.SZ]] | `RUMIAdv159949/` | [独立] | PUT (`tradelog.txt`) |
| [[vwap日线\|vwap日线]] | [[159949.SZ\|159949.SZ]] | `VWAPDaily159949/` | [独立] | PUT (`tradelog.txt`) |
| [[XGBoost159622策略60m再预测覆盖\|XGBoost159622策略60m再预测覆盖]] | [[159622.SZ\|159622.SZ]] | `XGBoost15962260mRepredict/` | [独立] | PUT (`tradelog.txt`) |
| [[XGBoost159949策略30m再预测覆盖\|XGBoost159949策略30m再预测覆盖]] | [[159949.SZ\|159949.SZ]] | `XGBoost15994930mRepredict/` | [独立] | PUT (`tradelog.txt`) |
| [[XGBoost159949策略60m再预测覆盖\|XGBoost159949策略60m再预测覆盖]] | [[159949.SZ\|159949.SZ]] | `XGBoost15994960mRepredict/` | [独立] | AppendObject (`tradelog_a.txt`) |
| [[vwap58820060m\|vwap58820060m]] | [[588200.SH\|588200.SH]] | `vwap58817060m/`（工作版：`588200K01260m/`） | [独立] | PUT (`tradelog.txt`) |

## 关联文档

- [[QMT 实盘防坑手册]]
- [[策略家族总览.base#OSS 账本与冲突审计]]
- [[00-研究工作台]]
