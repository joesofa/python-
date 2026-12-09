---
{{ title | yaml_property:"title" }}
type: optimization-result
{{ code | yaml_property:"symbol" }}
{{ generated_at | yaml_property:"run_date" }}
{{ bars | yaml_property:"bars" }}
tags:
  - optimization
  - knap-generated
---

# {{ title | trim }}

{% if rules %}
> [!abstract] 回测口径
> {{ rules }}
{% endif %}

## 核心指标

| 指标 | 全样本最优 | 买入持有基准 |
| --- | ---: | ---: |
| CAGR | {{ best.cagr_full }} | {{ buy_hold.cagr }} |
| MaxDD | {{ best.max_dd_full }} | {{ buy_hold.max_dd }} |
| Sharpe | {{ best.sharpe_full }} | {{ buy_hold.sharpe }} |
| 交易笔数 | {{ best.n_trades_full }} | {{ buy_hold.n_trades }} |

## 返回索引

- [[参数优化排行榜.base]] ｜ [[00-研究工作台]]
