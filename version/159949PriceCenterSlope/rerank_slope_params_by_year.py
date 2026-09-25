# -*- coding: utf-8 -*-
"""对首轮候选逐年重排，降低单一年份行情造成的参数过拟合。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

import optimize_slope_params_robust as opt


TOP_N_FIRST_STAGE = 1000
YEARS = [2020, 2021, 2022, 2023, 2024]


def annual_score(metrics: list[dict], aggregate: dict) -> float:
    yearly = np.array([
        100.0 * m["total_return"] + 5.0 * m["sharpe"] - 100.0 * m["max_dd"]
        for m in metrics
    ])
    returns = np.array([m["total_return"] for m in metrics])
    return (
        0.45 * opt.metric_score(aggregate)
        + float(np.median(yearly))
        + 0.25 * float(np.min(yearly))
        - 20.0 * float(np.std(returns))
    )


def main() -> None:
    out_dir = opt.OUT_DIR
    risk = pd.read_csv(out_dir / "risk_stage_results.csv")
    # 加仓影响极小且受近满仓约束；稳定性筛选统一关闭加仓。
    risk = risk[risk["ADDON_VOLUME_RATIO"].eq(0.0)].head(TOP_N_FIRST_STAGE).copy()
    parameter_cols = [
        "FAST_LEN", "SLOW_LEN", "CHANNEL_LEN", "INITIAL_STOP_PCT",
        "K_MIN", "K_DECAY_BARS", "ADDON_VOLUME_RATIO",
    ]

    old = {
        "FAST_LEN": 10,
        "SLOW_LEN": 28,
        "CHANNEL_LEN": 18,
        "INITIAL_STOP_PCT": 0.06,
        "K_MIN": 0.25,
        "K_DECAY_BARS": 35,
        "ADDON_VOLUME_RATIO": 0.0,
    }
    risk = pd.concat([risk[parameter_cols], pd.DataFrame([old])], ignore_index=True)
    risk = risk.drop_duplicates(parameter_cols).reset_index(drop=True)

    df = opt.load_data()
    mid = df["mid"].to_numpy()
    lengths = sorted(set(risk["FAST_LEN"].astype(int)) | set(risk["SLOW_LEN"].astype(int)))
    channels = sorted(set(risk["CHANNEL_LEN"].astype(int)))
    slopes = {n: opt.rolling_linreg(mid, n)[0] for n in lengths}
    uppers = {n: opt.rolling_channel_upper(mid, n, opt.CHANNEL_STD_MULT) for n in channels}

    rows = []
    for _, row in risk.iterrows():
        p = {
            "FAST_LEN": int(row.FAST_LEN),
            "SLOW_LEN": int(row.SLOW_LEN),
            "CHANNEL_LEN": int(row.CHANNEL_LEN),
            "INITIAL_STOP_PCT": float(row.INITIAL_STOP_PCT),
            "K_MIN": float(row.K_MIN),
            "K_DECAY_BARS": int(row.K_DECAY_BARS),
            "ADDON_VOLUME_RATIO": 0.0,
        }
        yearly = []
        flat = dict(p)
        for year in YEARS:
            m, _ = opt.backtest(
                df,
                slopes[p["FAST_LEN"]],
                slopes[p["SLOW_LEN"]],
                uppers[p["CHANNEL_LEN"]],
                p,
                "%d-01-01" % year,
                "%d-12-31 23:59:59" % year,
                opt.SELECT_COST_RATE,
            )
            yearly.append(m)
            flat["return_%d" % year] = m["total_return"]
            flat["sharpe_%d" % year] = m["sharpe"]
            flat["max_dd_%d" % year] = m["max_dd"]

        aggregate, _ = opt.backtest(
            df,
            slopes[p["FAST_LEN"]],
            slopes[p["SLOW_LEN"]],
            uppers[p["CHANNEL_LEN"]],
            p,
            "2020-01-02",
            "2024-12-31 23:59:59",
            opt.SELECT_COST_RATE,
        )
        flat["annual_robust_score"] = annual_score(yearly, aggregate)
        flat["pre2025_return"] = aggregate["total_return"]
        flat["pre2025_cagr"] = aggregate["cagr"]
        flat["pre2025_sharpe"] = aggregate["sharpe"]
        flat["pre2025_max_dd"] = aggregate["max_dd"]
        rows.append(flat)

    result = pd.DataFrame(rows).sort_values("annual_robust_score", ascending=False)
    result.to_csv(out_dir / "annual_stability_ranking.csv", index=False, encoding="utf-8-sig")

    best = result.iloc[0]
    recommended = {
        "FAST_LEN": int(best.FAST_LEN),
        "SLOW_LEN": int(best.SLOW_LEN),
        "CHANNEL_LEN": int(best.CHANNEL_LEN),
        "INITIAL_STOP_PCT": float(best.INITIAL_STOP_PCT),
        "K_MIN": float(best.K_MIN),
        "K_DECAY_BARS": int(best.K_DECAY_BARS),
        "ADDON_VOLUME_RATIO": 0.0,
    }
    comparison = {}
    for name, p in [("recommended", recommended), ("old_10_28_18", old)]:
        f, s, ch = p["FAST_LEN"], p["SLOW_LEN"], p["CHANNEL_LEN"]
        comparison[name] = {}
        for label, start, end in [
            ("pre2025", "2020-01-02", "2024-12-31 23:59:59"),
            ("holdout", "2025-01-01", "2026-04-03 23:59:59"),
            ("full", "2020-01-02", "2026-04-03 23:59:59"),
        ]:
            m, curve = opt.backtest(
                df, slopes[f], slopes[s], uppers[ch], p,
                start, end, opt.SELECT_COST_RATE, return_curve=(name == "recommended"),
            )
            comparison[name][label] = opt.rounded_metrics(m)
            if curve is not None:
                curve.to_csv(
                    out_dir / ("final_%s_equity.csv" % label),
                    index=False,
                    encoding="utf-8-sig",
                )

    summary = {
        "selection_rule": "2020-2024逐年稳定性；2025-2026未参与选择",
        "candidate_count": int(len(result)),
        "recommended": recommended,
        "comparison": comparison,
        "top10": result.head(10)[
            parameter_cols
            + ["annual_robust_score", "pre2025_cagr", "pre2025_sharpe", "pre2025_max_dd"]
        ].to_dict(orient="records"),
    }
    (out_dir / "annual_stability_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
