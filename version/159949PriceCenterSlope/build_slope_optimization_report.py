# -*- coding: utf-8 -*-
"""把最终参数优化结果生成便携 HTML 报告与 Seaborn PNG 图。"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import seaborn as sns


BASE = Path(__file__).with_name("slope_optimization_output")
SUMMARY_PATH = BASE / "final_recommendation.json"
REPORT_PATH = BASE / "parameter_optimization_report.html"
EQUITY_PNG = BASE / "equity_comparison.png"
YEARLY_PNG = BASE / "yearly_returns.png"

TOKENS = {
    "surface": "#FCFCFD",
    "panel": "#FFFFFF",
    "ink": "#1F2430",
    "muted": "#6F768A",
    "grid": "#E6E8F0",
    "axis": "#D7DBE7",
    "blue": "#5477C4",
    "blue_light": "#A3BEFA",
    "orange": "#CC6F47",
    "olive": "#71B436",
}


def chart_theme() -> None:
    sns.set_theme(
        style="whitegrid",
        rc={
            "figure.facecolor": TOKENS["surface"],
            "axes.facecolor": TOKENS["panel"],
            "axes.edgecolor": TOKENS["axis"],
            "axes.labelcolor": TOKENS["ink"],
            "grid.color": TOKENS["grid"],
            "grid.linewidth": 0.8,
            "font.family": "sans-serif",
            "font.sans-serif": ["Microsoft YaHei", "SimHei", "Segoe UI", "DejaVu Sans"],
        },
    )


def add_header(fig, ax, title: str, subtitle: str) -> None:
    ax.set_title("")
    fig.subplots_adjust(top=0.82, left=0.10, right=0.97, bottom=0.14)
    left = ax.get_position().x0
    fig.text(left, 0.96, title, ha="left", va="top", fontsize=15, fontweight="semibold", color=TOKENS["ink"])
    fig.text(left, 0.91, subtitle, ha="left", va="top", fontsize=9.5, color=TOKENS["muted"])
    sns.despine(ax=ax)


def build_equity_chart(summary: dict) -> None:
    rec = pd.read_csv(BASE / "recommended_full_2020_2026_equity.csv", parse_dates=["dt"])
    old = pd.read_csv(BASE / "old_full_2020_2026_equity.csv", parse_dates=["dt"])
    raw = pd.read_csv(Path(r"D:\pythonstrategy\15994960m.csv"))
    raw["dt"] = pd.to_datetime(raw["time"])
    raw = raw.sort_values("dt")
    first = float(raw["close"].iloc[0])
    cost = float(summary["data"]["cost_rate_per_side"])
    shares = int((100_000 * 0.999) / (first * (1 + cost)) / 100) * 100
    cash = 100_000 - shares * first * (1 + cost)
    buy_hold = pd.DataFrame({"dt": raw["dt"], "equity": cash + shares * raw["close"]})

    plot = pd.concat([
        rec.assign(series="推荐参数"),
        old.assign(series="旧参数"),
        buy_hold.assign(series="买入持有"),
    ], ignore_index=True)
    plot["net_value"] = plot["equity"] / 100_000
    palette = {"推荐参数": TOKENS["blue"], "旧参数": TOKENS["orange"], "买入持有": "#7A828F"}

    fig, ax = plt.subplots(figsize=(11.5, 5.6))
    sns.lineplot(
        data=plot, x="dt", y="net_value", hue="series",
        hue_order=["推荐参数", "旧参数", "买入持有"],
        palette=palette, linewidth=1.15, ax=ax,
    )
    ax.set_xlabel("")
    ax.set_ylabel("净值（初始 = 1.00）")
    ax.legend(title="", frameon=False, loc="upper left", ncol=3)
    add_header(
        fig, ax,
        "全样本净值对比",
        "2020年1月2日至2026年4月3日；策略按单边5bp交易摩擦，买入持有使用同一初始资金",
    )
    fig.savefig(EQUITY_PNG, dpi=180, bbox_inches="tight")
    plt.close(fig)


def build_yearly_chart(summary: dict) -> None:
    yearly = pd.DataFrame(summary["yearly"])
    yearly["return_pct"] = yearly["total_return"] * 100
    colors = [TOKENS["blue_light"] if v >= 0 else "#FFBDA1" for v in yearly["return_pct"]]
    edges = [TOKENS["blue"] if v >= 0 else TOKENS["orange"] for v in yearly["return_pct"]]

    fig, ax = plt.subplots(figsize=(10.5, 5.2))
    bars = ax.bar(yearly["year"].astype(str), yearly["return_pct"], color=colors, edgecolor=edges, linewidth=1.0)
    ax.axhline(0, color=TOKENS["ink"], linewidth=0.9)
    ax.set_xlabel("")
    ax.set_ylabel("年度收益率")
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    for bar, value in zip(bars, yearly["return_pct"]):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            value + (1.4 if value >= 0 else -1.8),
            f"{value:+.1f}%",
            ha="center",
            va="bottom" if value >= 0 else "top",
            fontsize=8.5,
            color=TOKENS["ink"],
        )
    add_header(
        fig, ax,
        "推荐参数逐年收益",
        "每个自然年独立以10万元空仓开始；2026年仅统计至4月3日，不能与完整年度直接比较",
    )
    fig.savefig(YEARLY_PNG, dpi=180, bbox_inches="tight")
    plt.close(fig)


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def build_html(summary: dict) -> None:
    rec = summary["recommended"]
    full = summary["comparison"]["recommended"]["full_2020_2026"]
    hold = summary["comparison"]["recommended"]["holdout_2025_2026"]
    old = summary["comparison"]["old"]["full_2020_2026"]
    bh = summary["buy_hold_full"]

    rows = "".join(
        f"<tr><td>{label}</td><td>{value}</td></tr>"
        for label, value in [
            ("FAST_LEN", rec["FAST_LEN"]),
            ("SLOW_LEN", rec["SLOW_LEN"]),
            ("CHANNEL_LEN", rec["CHANNEL_LEN"]),
            ("INITIAL_STOP_PCT", f'{rec["INITIAL_STOP_PCT"]:.2f}'),
            ("K_MIN", f'{rec["K_MIN"]:.2f}'),
            ("K_DECAY_BARS", rec["K_DECAY_BARS"]),
            ("ADDON_VOLUME_RATIO", f'{rec["ADDON_VOLUME_RATIO"]:.2f}'),
        ]
    )
    html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>159949 价格重心斜率策略参数优化</title>
<style>
:root {{ --ink:#1F2430; --muted:#6F768A; --line:#E6E8F0; --blue:#5477C4; --paper:#FFFFFF; --bg:#F6F7FA; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.65 "Microsoft YaHei","Segoe UI",sans-serif; }}
main {{ max-width:1040px; margin:32px auto; padding:42px 56px; background:var(--paper); box-shadow:0 8px 30px rgba(31,36,48,.08); }}
h1 {{ margin:0 0 22px; font-size:30px; line-height:1.25; }}
h2 {{ margin:36px 0 14px; padding-top:8px; border-top:1px solid var(--line); font-size:21px; }}
h3 {{ margin:22px 0 8px; font-size:17px; }}
.summary {{ border-left:4px solid var(--blue); padding:2px 0 2px 18px; }}
.summary li {{ margin:8px 0; }}
.metrics {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin:18px 0; }}
.metric {{ border:1px solid var(--line); border-radius:10px; padding:14px; }}
.metric b {{ display:block; font-size:22px; }}
.metric span {{ color:var(--muted); font-size:12px; }}
table {{ width:100%; border-collapse:collapse; margin:12px 0; }}
th,td {{ padding:10px 12px; border-bottom:1px solid var(--line); text-align:right; }}
th:first-child,td:first-child {{ text-align:left; }}
img {{ width:100%; height:auto; margin:12px 0 6px; border:1px solid var(--line); }}
.note {{ color:var(--muted); font-size:13px; }}
code {{ background:#F1F3F7; padding:2px 5px; border-radius:4px; }}
@media(max-width:720px) {{ main {{ margin:0; padding:24px 18px; }} .metrics {{ grid-template-columns:repeat(2,1fr); }} }}
</style>
</head>
<body><main>
<h1>159949 价格重心斜率策略参数优化</h1>
<section data-contract-section="executive-summary">
<h2>Executive Summary</h2>
<ul class="summary">
<li><b>建议参数为 16 / 36 / 32，止损参数为 0.07 / 0.45 / 70，加仓关闭。</b> 该组合由2020—2024年选择，2025年1月1日至2026年4月3日未参与选择。</li>
<li><b>全样本收益 {pct(full["total_return"])}，最大回撤 {pct(full["max_dd"])}。</b> 在单边5bp摩擦下，年化收益 {pct(full["cagr"])}、Sharpe {full["sharpe"]:.2f}，优于旧参数的 {pct(old["total_return"])} 总收益。</li>
<li><b>样本外为正但优势不强。</b> 2025年至2026年4月3日收益 {pct(hold["total_return"])}，Sharpe {hold["sharpe"]:.2f}；其中2026年截至4月3日表现较弱，说明策略仍有明显行情依赖。</li>
<li><b>ADDON_VOLUME_RATIO 建议设为 0。</b> 初始仓位接近满仓，历史回测中加仓贡献无法稳定识别，保留该逻辑只会增加复杂度。</li>
</ul>
</section>

<section data-contract-section="recommended-parameters">
<h2>推荐参数</h2>
<table><thead><tr><th>参数</th><th>建议值</th></tr></thead><tbody>{rows}</tbody></table>
<p class="note">固定参数：CHANNEL_STD_MULT=1.8、K_MAX=1.0、DAILY_MA5=5、MAX_ADDON_TIMES=2。</p>
</section>

<section data-contract-section="key-findings">
<h2>长期收益提升，但主要贡献集中在少数趋势年份</h2>
<div class="metrics">
<div class="metric"><b>{pct(full["total_return"])}</b><span>推荐参数全样本总收益</span></div>
<div class="metric"><b>{pct(full["max_dd"])}</b><span>推荐参数最大回撤</span></div>
<div class="metric"><b>{pct(bh["total_return"])}</b><span>买入持有总收益</span></div>
<div class="metric"><b>{pct(bh["max_dd"])}</b><span>买入持有最大回撤</span></div>
</div>
<p>推荐参数的总收益略高于买入持有，但真正显著的改进来自风险控制：最大回撤从买入持有的 {pct(bh["max_dd"])} 降至 {pct(full["max_dd"])}。相对旧参数，信号窗口更慢、通道更长，减少了震荡期的频繁进出。</p>
<img src="{EQUITY_PNG.name}" alt="全样本净值对比">
<p class="note">净值图使用相同10万元初始资金；策略曲线计入单边5bp摩擦。</p>

<h2>逐年结果显示明显的行情依赖</h2>
<p>2020年、2024年和2025年贡献了大部分利润；2021年、2023年以及2026年截至4月3日为负。换句话说，这是一套低暴露、抓趋势的策略，不是每年稳定获利的“均匀机器”。</p>
<img src="{YEARLY_PNG.name}" alt="推荐参数逐年收益">
<p class="note">逐年柱状图为每年独立空仓起算，便于比较不同市场阶段，不等同于连续复利曲线。</p>
</section>

<section data-contract-section="next-steps">
<h2>建议的落地方式</h2>
<ol>
<li>先把策略参数更新为本报告推荐值，在 QMT 60分钟回测中复核成交时点、手续费和15:00顺延。</li>
<li>实盘前重点复核2026年亏损交易，确认是否需要增加震荡过滤，而不是继续微调止损小数位。</li>
<li>保持 <code>ADDON_VOLUME_RATIO=0.0</code>；若确实要研究加仓，应先把初始仓位降到例如70%—80%，否则参数没有可识别空间。</li>
</ol>
</section>

<section data-contract-section="further-questions">
<h2>仍需回答的问题</h2>
<p>最值得继续研究的是：2026年弱势来自趋势反转频繁、突破信号质量下降，还是ETF波动结构变化。这个问题比在当前网格内继续寻找更“漂亮”的 K_MIN 更可能提升实盘结果。</p>
</section>

<section data-contract-section="caveats">
<h2>假设与限制</h2>
<ul>
<li>数据共7,570根60分钟K线，覆盖2020年1月2日至2026年4月3日；2026年不是完整年度。</li>
<li>按单边5bp交易摩擦选择参数；未单独模拟盘口冲击、停牌、申赎或实盘委托未成交。</li>
<li>回测按策略代码的15:00信号顺延规则，并按当前K线最低价触发止损、收盘/次日开盘成交；小时线无法还原K线内部先后顺序。</li>
<li>参数搜索仍可能过拟合。样本外仅小幅为正，因此建议把该组参数视为当前最合理候选，而非未来收益保证。</li>
</ul>
</section>
</main></body></html>"""
    REPORT_PATH.write_text(html, encoding="utf-8")


def main() -> None:
    summary = json.loads(SUMMARY_PATH.read_text(encoding="utf-8"))
    chart_theme()
    build_equity_chart(summary)
    build_yearly_chart(summary)
    build_html(summary)
    print(REPORT_PATH)


if __name__ == "__main__":
    main()
