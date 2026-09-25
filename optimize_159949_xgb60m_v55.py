# -*- coding: utf-8 -*-
"""
v5.5 离线搜参：标签固定 0（不搜 LABEL_MIN_RETURN / LABEL_MIN_RETURN_LIVE），
无再预测覆盖、卖出当日不买、买入价 HARD_STOP_PCT=8%。
复用 optimize_159949_xgb60m_v5.py 的特征与 walk-forward。
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import time
from datetime import datetime

import numpy as np
import pandas as pd

import optimize_159949_xgb60m_v5 as v5

HARD_STOP_PCT = 8.0
LABEL_FIXED = 0.0
V55_DEFAULT = {
    "lookback": 60,
    "train_min_bars": 50,
    "train_window": 150,
    "label_min_return": LABEL_FIXED,
    "long_signal_min_proba": 0.45,
    "xgb_preset": "v5",
}


def backtest_v55(p_up, close, low, ymd, min_proba, hard_stop_pct=HARD_STOP_PCT):
    n = len(close)
    cash = float(v5.INITIAL_CASH)
    pos = 0
    bought_ymd = -1
    sell_done_ymd = -1
    scheduled = 0
    n_trades = 0
    n_stop = 0
    entry_px = 0.0
    eq = np.empty(n, dtype=np.float64)
    stop_mult = 1.0 - float(hard_stop_pct) / 100.0

    for i in range(n):
        px = float(close[i])
        lo = float(low[i]) if low[i] == low[i] else px
        day = int(ymd[i])
        if p_up[i] == p_up[i]:
            pred = 1 if float(p_up[i]) >= float(min_proba) else 0
        else:
            pred = 0
        effective = scheduled

        avail = pos if (bought_ymd < 0 or day > bought_ymd) else 0
        hard_hit = pos > 0 and entry_px > 0 and lo <= entry_px * stop_mult + 1e-12
        want_sell = pos > 0 and (effective == 0 or hard_hit)
        if want_sell:
            if sell_done_ymd != day:
                sell_vol = (avail // 100) * 100
                if sell_vol >= 100 and px > 0:
                    cash += sell_vol * px * (1.0 - v5.FEE_RATE)
                    pos -= sell_vol
                    n_trades += 1
                    sell_done_ymd = day
                    if hard_hit:
                        n_stop += 1
                    if pos <= 0:
                        pos = 0
                        bought_ymd = -1
                        entry_px = 0.0
        elif effective == 1 and pos < 100 and px > 0:
            if sell_done_ymd == day:
                pass
            else:
                budget = max(0.0, cash - v5.BUY_CASH_RESERVE_YUAN)
                vol = int(budget / px / 100.0) * 100
                cost = vol * px * (1.0 + v5.FEE_RATE)
                if vol >= 100 and cost <= cash + 1e-9:
                    cash -= cost
                    pos += vol
                    bought_ymd = day
                    entry_px = px
                    n_trades += 1

        scheduled = pred
        eq[i] = cash + pos * px

    if pos > 0:
        cash += pos * float(close[-1]) * (1.0 - v5.FEE_RATE)
        eq[-1] = cash
        n_trades += 1
    return eq, n_trades, cash, n_stop


def eval_from_p_up(p_up, close, low, ymd, min_proba, train_mask, valid_mask):
    eq, n_trades, final_cash, n_stop = backtest_v55(p_up, close, low, ymd, min_proba)
    st_full = v5.summarize(eq, n_trades, final_cash)
    st_tr = v5._slice_stats(eq, n_trades, final_cash, train_mask)
    st_va = v5._slice_stats(eq, n_trades, final_cash, valid_mask)
    blend = 0.45 * st_tr["score"] + 0.55 * st_va["score"]
    if st_va["max_dd"] > st_tr["max_dd"] + 0.08:
        blend -= 5.0
    return {
        "score_full": st_full["score"],
        "score_train": st_tr["score"],
        "score_valid": st_va["score"],
        "score_blend": float(blend),
        "cagr_full": st_full["cagr"],
        "cagr_valid": st_va["cagr"],
        "max_dd_full": st_full["max_dd"],
        "max_dd_valid": st_va["max_dd"],
        "sharpe_full": st_full["sharpe"],
        "n_trades_full": st_full["n_trades"],
        "n_stop": int(n_stop),
        "n_override": 0,
        "final_full": st_full["final"],
    }


def run_expensive(X, y, close, low, ymd, train_mask, valid_mask, spec, walk_every, probas):
    train_window = max(int(spec["train_window"]), int(spec["train_min_bars"]) + int(spec["lookback"]) + 5)
    p_up = v5.walk_forward_p_up(
        X,
        y,
        train_window,
        int(spec["train_min_bars"]),
        v5.XGB_PRESETS[spec["xgb_preset"]],
        walk_every=walk_every,
    )
    rows = []
    for proba in probas:
        row = dict(spec)
        row["train_window_used"] = int(train_window)
        row["long_signal_min_proba"] = float(proba)
        row["hard_stop_pct"] = HARD_STOP_PCT
        row.update(eval_from_p_up(p_up, close, low, ymd, float(proba), train_mask, valid_mask))
        rows.append(row)
    return rows


def _print_row(i, r, tag=""):
    print(
        "%2d%s lb=%d win=%d preset=%-7s p=%.2f | "
        "blend=%.2f full_cagr=%.2f%% full_dd=%.1f%% valid_cagr=%.2f%% valid_dd=%.1f%% "
        "trades=%d stop=%d final=%.0f"
        % (
            i,
            tag,
            r["lookback"],
            r.get("train_window_used", r["train_window"]),
            r["xgb_preset"],
            r["long_signal_min_proba"],
            r["score_blend"],
            100 * r["cagr_full"],
            100 * r["max_dd_full"],
            100 * r["cagr_valid"],
            100 * r["max_dd_valid"],
            r["n_trades_full"],
            r.get("n_stop", 0),
            r["final_full"],
        )
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="15994960m.csv")
    ap.add_argument("--code", default="159949")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--split-date", default="2024-01-01")
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()
    if not args.out_json:
        args.out_json = "%s_xgb60m_v55_optimize_result.json" % str(args.code).split(".")[0]

    if args.quick:
        lookbacks = [60]
        windows = [150]
        presets = ["v5"]
        probas = [0.40, 0.45, 0.50]
        walk_every = 8
        refine_top = 1
    else:
        lookbacks = [40, 60, 80]
        windows = [150, 250]
        presets = ["v5", "shallow"]
        probas = [0.40, 0.45, 0.50, 0.55]
        walk_every = 8
        refine_top = 4

    root = os.path.dirname(os.path.abspath(__file__))
    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(root, args.csv)
    df = v5.load_60m_csv(csv_path)
    close = df["close"].to_numpy(dtype=np.float64)
    low = df["low"].to_numpy(dtype=np.float64) if "low" in df.columns else close.copy()
    ymd = df["time"].dt.strftime("%Y%m%d").astype(int).to_numpy()
    times = df["time"]
    split_date = pd.Timestamp(args.split_date)
    train_mask = (times < split_date).to_numpy()
    valid_mask = (times >= split_date).to_numpy()

    print(
        "v5.5 搜参 CSV=%s bars=%d %s ~ %s  label=0 stop=%.1f%% 无覆盖 卖出当日不买"
        % (csv_path, len(df), times.iloc[0], times.iloc[-1], HARD_STOP_PCT)
    )
    print("验证段起点: %s  train=%d  valid=%d" % (split_date, int(train_mask.sum()), int(valid_mask.sum())))
    bh = v5.buy_hold_stats(close)
    print("买入持有: cagr=%.2f%% max_dd=%.1f%%" % (100 * bh["cagr"], 100 * bh["max_dd"]))

    y = v5.get_labels(df["close"], LABEL_FIXED).to_numpy(dtype=np.float64)
    feat_cache = {}
    for lb in lookbacks:
        t0 = time.time()
        feat_cache[lb] = v5.build_features_v5(df, lb).to_numpy(dtype=np.float32)
        print("特征 lookback=%d  %.1fs" % (lb, time.time() - t0))

    specs = [
        {
            "lookback": int(lb),
            "label_min_return": LABEL_FIXED,
            "train_min_bars": 50,
            "train_window": int(tw),
            "xgb_preset": str(preset),
        }
        for lb, tw, preset in itertools.product(lookbacks, windows, presets)
    ]
    print("昂贵组合 %d × 阈值 %d = %d  walk_every=%d" % (len(specs), len(probas), len(specs) * len(probas), walk_every))

    def _one(spec):
        return run_expensive(
            feat_cache[spec["lookback"]],
            y,
            close,
            low,
            ymd,
            train_mask,
            valid_mask,
            spec,
            walk_every,
            probas,
        )

    results = []
    t_search = time.time()
    n_jobs = int(args.jobs)
    if n_jobs != 1 and v5.HAS_JOBLIB:
        chunks = v5.Parallel(n_jobs=n_jobs, backend="loky")(v5.delayed(_one)(s) for s in specs)
        for rows in chunks:
            results.extend(rows)
    else:
        for idx, spec in enumerate(specs, 1):
            t1 = time.time()
            results.extend(_one(spec))
            print(
                "  [%d/%d] lb=%d win=%d preset=%s  %.1fs"
                % (idx, len(specs), spec["lookback"], spec["train_window"], spec["xgb_preset"], time.time() - t1)
            )
    print("初筛完成 %.1f min" % ((time.time() - t_search) / 60.0))

    base_spec = dict(V55_DEFAULT)
    print("计算 v5.5 当前默认…")
    base_rows = run_expensive(
        feat_cache[base_spec["lookback"]],
        y,
        close,
        low,
        ymd,
        train_mask,
        valid_mask,
        base_spec,
        walk_every,
        [V55_DEFAULT["long_signal_min_proba"]],
    )
    baseline = base_rows[0]
    baseline["is_v55_default"] = True

    results.sort(key=lambda x: x["score_blend"], reverse=True)
    refined = []
    uniq = []
    seen = set()
    for r in results:
        key = (r["lookback"], r["train_window"], r["xgb_preset"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(r)
        if len(uniq) >= refine_top:
            break
    print("精炼 Top-%d（walk_every=1）…" % len(uniq))
    for idx, r in enumerate(uniq, 1):
        spec = {
            "lookback": r["lookback"],
            "label_min_return": LABEL_FIXED,
            "train_min_bars": 50,
            "train_window": r["train_window"],
            "xgb_preset": r["xgb_preset"],
        }
        t1 = time.time()
        rows = run_expensive(
            feat_cache[spec["lookback"]],
            y,
            close,
            low,
            ymd,
            train_mask,
            valid_mask,
            spec,
            1,
            probas,
        )
        for row in rows:
            row["refined"] = True
        refined.extend(rows)
        print("  refine %d/%d  %.1fs" % (idx, len(uniq), time.time() - t1))
    refined.sort(key=lambda x: x["score_blend"], reverse=True)
    top = refined[:12]
    best = top[0] if top else None

    out_path = args.out_json if os.path.isabs(args.out_json) else os.path.join(root, args.out_json)
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "code": str(args.code),
        "csv": csv_path,
        "rules": "v5.5: label=0, no override, sell-day-no-buy, hard_stop=8%",
        "bars": len(df),
        "range": [str(times.iloc[0]), str(times.iloc[-1])],
        "split_valid_from": str(split_date),
        "buy_hold": bh,
        "v55_default": baseline,
        "v53_search_best_was": {
            "lookback": 60,
            "label_min_return": 0.0008,
            "train_window": 250,
            "long_signal_min_proba": 0.50,
            "note": "v5.3 网格最优；本次标签固定 0，规则不同",
        },
        "best": best,
        "top": top,
        "n_candidates": len(results),
        "label_min_return_fixed": LABEL_FIXED,
        "hard_stop_pct": HARD_STOP_PCT,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n=== v5.5 当前默认 ===")
    _print_row(0, baseline, tag="*")
    print("\n=== TOP ===")
    for i, r in enumerate(top, 1):
        _print_row(i, r)
    print("已写入 %s" % out_path)
    if best:
        same_as_v53 = (
            int(best["lookback"]) == 60
            and int(best["train_window"]) == 250
            and abs(float(best["long_signal_min_proba"]) - 0.50) < 1e-9
            and best["xgb_preset"] == "v5"
        )
        print("与 v5.3 网格最优(60/250/p=0.50/v5)是否相同:", same_as_v53)


if __name__ == "__main__":
    main()
