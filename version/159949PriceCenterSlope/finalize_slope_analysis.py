# -*- coding: utf-8 -*-
"""生成最终推荐参数、逐年结果、旧参数对照与买入持有基准。"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

import optimize_slope_params_robust as opt


RECOMMENDED = {
    "FAST_LEN": 16,
    "SLOW_LEN": 36,
    "CHANNEL_LEN": 32,
    "INITIAL_STOP_PCT": 0.07,
    "K_MIN": 0.45,
    "K_DECAY_BARS": 70,
    "ADDON_VOLUME_RATIO": 0.0,
}

OLD = {
    "FAST_LEN": 10,
    "SLOW_LEN": 28,
    "CHANNEL_LEN": 18,
    "INITIAL_STOP_PCT": 0.06,
    "K_MIN": 0.25,
    "K_DECAY_BARS": 35,
    "ADDON_VOLUME_RATIO": 0.0,
}


def buy_hold(df: pd.DataFrame, start: str, end: str, cost: float) -> dict:
    part = df[(df["dt"] >= start) & (df["dt"] <= end)].copy()
    first = float(part["close"].iloc[0])
    shares = int((opt.INITIAL_CASH * 0.999) / (first * (1 + cost)) / 100) * 100
    cash = opt.INITIAL_CASH - shares * first * (1 + cost)
    equity = cash + shares * part["close"].to_numpy()
    total_return = float(equity[-1] / opt.INITIAL_CASH - 1)
    years = max(1, (part["dt"].iloc[-1] - part["dt"].iloc[0]).days) / 365.25
    cagr = float((equity[-1] / opt.INITIAL_CASH) ** (1 / years) - 1)
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / peak))
    daily = pd.Series(equity, index=part["date"]).groupby(level=0).last()
    ret = daily.pct_change().dropna()
    sharpe = float(ret.mean() / ret.std() * np.sqrt(252)) if ret.std() > 0 else 0.0
    return {
        "total_return": total_return,
        "cagr": cagr,
        "sharpe": sharpe,
        "max_dd": max_dd,
        "ending_equity": float(equity[-1]),
    }


def main() -> None:
    df = opt.load_data()
    mid = df["mid"].to_numpy()
    lengths = sorted({
        RECOMMENDED["FAST_LEN"], RECOMMENDED["SLOW_LEN"],
        OLD["FAST_LEN"], OLD["SLOW_LEN"],
    })
    channels = sorted({RECOMMENDED["CHANNEL_LEN"], OLD["CHANNEL_LEN"]})
    slopes = {n: opt.rolling_linreg(mid, n)[0] for n in lengths}
    uppers = {n: opt.rolling_channel_upper(mid, n, opt.CHANNEL_STD_MULT) for n in channels}

    periods = {
        "pre2025_selection": ("2020-01-02", "2024-12-31 23:59:59"),
        "holdout_2025_2026": ("2025-01-01", "2026-04-03 23:59:59"),
        "full_2020_2026": ("2020-01-02", "2026-04-03 23:59:59"),
    }
    comparison = {}
    for name, params in [("recommended", RECOMMENDED), ("old", OLD)]:
        comparison[name] = {}
        f, s, ch = params["FAST_LEN"], params["SLOW_LEN"], params["CHANNEL_LEN"]
        for label, window in periods.items():
            metric, curve = opt.backtest(
                df, slopes[f], slopes[s], uppers[ch], params,
                *window, opt.SELECT_COST_RATE, return_curve=True,
            )
            comparison[name][label] = opt.rounded_metrics(metric)
            curve.to_csv(
                opt.OUT_DIR / ("%s_%s_equity.csv" % (name, label)),
                index=False,
                encoding="utf-8-sig",
            )

    yearly = []
    for year in range(2020, 2027):
        end = "2026-04-03 23:59:59" if year == 2026 else "%d-12-31 23:59:59" % year
        metric, _ = opt.backtest(
            df,
            slopes[RECOMMENDED["FAST_LEN"]],
            slopes[RECOMMENDED["SLOW_LEN"]],
            uppers[RECOMMENDED["CHANNEL_LEN"]],
            RECOMMENDED,
            "%d-01-01" % year,
            end,
            opt.SELECT_COST_RATE,
        )
        yearly.append({"year": year, **opt.rounded_metrics(metric)})
    pd.DataFrame(yearly).to_csv(
        opt.OUT_DIR / "recommended_yearly_metrics.csv", index=False, encoding="utf-8-sig"
    )

    risk = pd.read_csv(opt.OUT_DIR / "risk_stage_results.csv")
    top = risk[risk["robust_score"] >= risk["robust_score"].max() - 1.0]
    plateau = {
        col: sorted(top[col].drop_duplicates().tolist())
        for col in [
            "FAST_LEN", "SLOW_LEN", "CHANNEL_LEN", "INITIAL_STOP_PCT",
            "K_MIN", "K_DECAY_BARS", "ADDON_VOLUME_RATIO",
        ]
    }
    summary = {
        "recommended": RECOMMENDED,
        "fixed": {
            "CHANNEL_STD_MULT": opt.CHANNEL_STD_MULT,
            "K_MAX": opt.K_MAX,
            "DAILY_MA5": 5,
            "MAX_ADDON_TIMES": opt.MAX_ADDON_TIMES,
        },
        "data": {
            "rows": len(df),
            "start": str(df["dt"].min()),
            "end": str(df["dt"].max()),
            "cost_rate_per_side": opt.SELECT_COST_RATE,
        },
        "selection": {
            "method": "2020-2024参数选择，2025-01-01至2026-04-03留作样本外检验",
            "plateau_within_one_score_point": plateau,
            "addon_conclusion": "近满仓结构下加仓贡献不足以稳定识别，最终关闭。",
        },
        "comparison": comparison,
        "buy_hold_full": opt.rounded_metrics(
            buy_hold(df, *periods["full_2020_2026"], opt.SELECT_COST_RATE)
        ),
        "yearly": yearly,
    }
    (opt.OUT_DIR / "final_recommendation.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
