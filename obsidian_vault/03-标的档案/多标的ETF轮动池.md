---
title: MULTI_ETF 多标的ETF轮动池
type: etf-profile
symbol: MULTI_ETF
market: CN
aliases:
- 多标的轮动池
- ETF轮动池
- MULTI_ETF
strategy_count: 5
experiment_count: 0
tags:
- etf
- market/CN
---

# MULTI_ETF 多标的ETF轮动池

> [!info] 标的定位
> 涵盖宽基、成长、行业与跨境 ETF 候选池，用于 ETF 效率动量轮动 5m、二阶斜率轮动与本地 T40 轮动。

## 动态策略家族视图（内嵌 Obsidian Base）

```base
filters:
  and:
    - 'type == "strategy-family"'
    - 'symbol == this.symbol'
properties:
  note.category:
    displayName: "策略类别"
  note.period:
    displayName: "周期"
  note.status:
    displayName: "状态"
  note.oss_prefix:
    displayName: "OSS 前缀"
  note.snapshot_count:
    displayName: "快照数"
views:
  - type: table
    name: "关联策略家族"
    sort:
      - property: snapshot_count
        direction: DESC
    order:
      - file.name
      - category
      - period
      - status
      - oss_prefix
      - snapshot_count
```

## 静态索引（便于反向链接与图谱浏览）

- 策略家族：[[ETF动量轮动5m]]（`5m` / `实盘主力`）
- 策略家族：[[ETF轮动二阶]]（`5m` / `实盘候选`）
- 策略家族：[[动量轮动本地T40]]（`60m` / `研究归档`）
- 策略家族：[[数轴点]]（`60m` / `研究归档`）
- 策略家族：[[菜场大妈选股策略行业冥灯版V2]]（`60m` / `研究归档`）

- 返回 [[00-研究工作台]]
