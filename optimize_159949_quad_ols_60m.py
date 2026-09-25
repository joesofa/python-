# -*- coding: utf-8 -*-
"""
159949 60m 二阶 OLS 抛物线策略参数网格搜索（对齐 v4 逻辑）。

用法：
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_quad_ols_60m.py
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_quad_ols_60m.py --quick
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_quad_ols_60m.py --low-dd
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_quad_ols_60m.py --low-dd --max-dd-full 0.35 --max-dd-valid 0.28
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
from datetime import datetime

import numpy as np
import pandas as pd

INITIAL_CASH = 100_000.0
FEE_RATE = 0.00025
BARS_PER_YEAR = 252 * 4  # 60m：约 4 根/交易日


def load_60m_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "time" not in df.columns:
        raise ValueError("CSV 需含 time 列")
    df["time"] = pd.to_datetime(df["time"])
    df = df.sort_values("time").reset_index(drop=True)
    for c in ("open", "high", "low", "close", "volume"):
        if c in df.columns:
            df[c] = df[c].astype(float)
    return df


def precompute_quad_series(closes: np.ndarray, window: int):
    """对固定 window 预计算每根 bar 的 OLS 系数与残差指标。"""
    n = len(closes)
    b1 = np.full(n, np.nan)
    b2 = np.full(n, np.nan)
    quad_resid = np.full(n, np.nan)
    quad_resid_std = np.full(n, np.nan)

    w = int(window)
    for end_idx in range(w - 1, n):
        start = end_idx - w + 1
        y = closes[start : end_idx + 1].astype(float)
        t = np.arange(len(y), dtype=float)
        x_mat = np.column_stack([np.ones(len(y)), t, t * t])
        try:
            beta, _, _, _ = np.linalg.lstsq(x_mat, y, rcond=None)
        except Exception:
            continue
        if beta is None or len(beta) < 3:
            continue
        fitted = x_mat @ beta
        resid = y - fitted
        qr = float(y[-1] - fitted[-1])
        rs = float(np.std(resid, ddof=1)) if len(y) > 1 else 0.0
        qrs = (qr - float(np.mean(resid))) / rs if rs > 1e-12 else 0.0
        b1[end_idx] = float(beta[1])
        b2[end_idx] = float(beta[2])
        quad_resid[end_idx] = qr
        quad_resid_std[end_idx] = qrs

    return {"b1": b1, "b2": b2, "quad_resid": quad_resid, "quad_resid_std": quad_resid_std}


def backtest_quad_ols(
    close: np.ndarray,
    low: np.ndarray,
    series: dict,
    resid_std_long: float,
    resid_std_short: float,
    pullback_resid_max: float,
    trs_stop_pct: float,
    cash0: float = INITIAL_CASH,
):
    """复刻 v4：Sig3>Sig2>Sig1 买入；持仓 Sig2/Sig3/Sig1/跟踪止损 卖出。"""
    n = len(close)
    b1 = series["b1"]
    b2 = series["b2"]
    quad_resid = series["quad_resid"]
    quad_resid_std = series["quad_resid_std"]

    cash = cash0
    pos = 0
    long_stop = None
    n_trades = 0
    eq = np.empty(n, dtype=np.float64)

    for i in range(1, n):
        px = float(close[i])
        lo = float(low[i])
        cur_b1 = b1[i]
        cur_b2 = b2[i]
        prev_b2 = b2[i - 1]
        cur_resid = quad_resid[i]
        cur_rstd = quad_resid_std[i]

        if not np.isfinite(cur_b1) or not np.isfinite(cur_b2):
            eq[i] = cash + pos * px
            continue
        if not np.isfinite(prev_b2):
            eq[i] = cash + pos * px
            continue

        if pos > 0:
            anchor = px * (1.0 - trs_stop_pct / 100.0)
            long_stop = anchor if long_stop is None else max(long_stop, anchor)

            sell = False
            if cur_b1 > 0 and prev_b2 > 0 and cur_b2 <= 0:
                sell = True
            elif np.isfinite(cur_rstd) and cur_rstd > resid_std_short:
                sell = True
            elif cur_b1 < 0 and cur_b2 < 0:
                sell = True
            elif long_stop is not None and lo <= long_stop:
                sell = True

            if sell and px > 0:
                cash += pos * px * (1.0 - FEE_RATE)
                pos = 0
                long_stop = None
                n_trades += 1

        if pos == 0 and px > 0 and np.isfinite(cur_resid) and np.isfinite(cur_rstd):
            buy = False
            if cur_rstd < resid_std_long:
                buy = True
            elif cur_b1 < 0 and prev_b2 < 0 and cur_b2 >= 0:
                buy = True
            elif cur_b1 > 0 and cur_b2 > 0 and cur_resid < pullback_resid_max:
                buy = True

            if buy:
                vol = int(cash * 0.999 / px / 100) * 100
                if vol >= 100:
                    cost = vol * px * (1.0 + FEE_RATE)
                    if cost <= cash + 1e-9:
                        cash -= cost
                        pos = vol
                        long_stop = px * (1.0 - trs_stop_pct / 100.0)
                        n_trades += 1

        eq[i] = cash + pos * px

    if pos > 0:
        cash += pos * float(close[-1]) * (1.0 - FEE_RATE)
        eq[-1] = cash

    return eq, n_trades, cash


def summarize(eq: np.ndarray, n_trades: int, final_cash: float):
    if len(eq) < 2 or eq[0] <= 0:
        return {
            "final": float(final_cash),
            "ret": -1.0,
            "cagr": -1.0,
            "max_dd": 1.0,
            "sharpe": -99.0,
            "n_trades": 0,
            "score": -999.0,
        }
    ret = final_cash / INITIAL_CASH - 1.0
    years = max(len(eq) / BARS_PER_YEAR, 1e-9)
    cagr = (final_cash / INITIAL_CASH) ** (1.0 / years) - 1.0 if final_cash > 0 else -1.0
    peak = np.maximum.accumulate(eq)
    dd = (peak - eq) / np.maximum(peak, 1e-12)
    max_dd = float(np.max(dd))
    rets = np.diff(eq) / np.maximum(eq[:-1], 1e-12)
    sharpe = 0.0
    if len(rets) > 1 and np.std(rets) > 1e-12:
        sharpe = float(np.mean(rets) / np.std(rets) * np.sqrt(BARS_PER_YEAR))
    score = 100.0 * cagr - 50.0 * max_dd + 2.0 * sharpe - 0.02 * max(0, n_trades - 200)
    if n_trades < 20:
        score -= 15.0
    if n_trades > 800:
        score -= 10.0
    return {
        "final": float(final_cash),
        "ret": float(ret),
        "cagr": float(cagr),
        "max_dd": float(max_dd),
        "sharpe": float(sharpe),
        "n_trades": int(n_trades),
        "score": float(score),
    }


def score_low_dd(st_full, st_tr, st_va, n_trades: int):
    '''低回撤模式：加权回撤 + 验证段 CAGR，惩罚过度交易。'''
    max_dd_blend = (
        0.35 * st_full["max_dd"] + 0.45 * st_va["max_dd"] + 0.20 * st_tr["max_dd"]
    )
    cagr_blend = 0.40 * st_tr["cagr"] + 0.60 * st_va["cagr"]
    sharpe_blend = 0.45 * st_tr["sharpe"] + 0.55 * st_va["sharpe"]
    s = 90.0 * cagr_blend - 110.0 * max_dd_blend + 1.5 * sharpe_blend
    s -= 0.015 * max(0, n_trades - 350)
    if n_trades < 30:
        s -= 25.0
    if cagr_blend <= 0:
        s -= 30.0
    return float(s), float(max_dd_blend)


def passes_low_dd_filter(st_full, st_va, n_trades, max_dd_full, max_dd_valid, min_cagr_valid, min_trades):
    if st_full["max_dd"] > max_dd_full:
        return False
    if st_va["max_dd"] > max_dd_valid:
        return False
    if st_va["cagr"] < min_cagr_valid:
        return False
    if n_trades < min_trades:
        return False
    return True


def run_one(close, low, series, params):
    eq, n_trades, final_cash = backtest_quad_ols(
        close,
        low,
        series,
        params["resid_std_long"],
        params["resid_std_short"],
        params["pullback_resid_max"],
        params["trs_stop_pct"],
    )
    stats = summarize(eq, n_trades, final_cash)
    return stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="15994960m.csv")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--out-json", default="159949_quad_ols_60m_optimize_result.json")
    ap.add_argument(
        "--low-dd",
        action="store_true",
        help="低回撤约束搜参：过滤 max_dd 并改用 score_low_dd 排序",
    )
    ap.add_argument("--max-dd-full", type=float, default=0.30, help="全样本最大回撤上限")
    ap.add_argument("--max-dd-valid", type=float, default=0.25, help="验证段最大回撤上限")
    ap.add_argument("--min-cagr-valid", type=float, default=0.0, help="验证段 CAGR 下限")
    ap.add_argument("--min-trades", type=int, default=40, help="最少完整交易轮次")
    args = ap.parse_args()

    if args.low_dd and args.out_json == "159949_quad_ols_60m_optimize_result.json":
        args.out_json = "159949_quad_ols_60m_optimize_low_dd_result.json"

    root = os.path.dirname(os.path.abspath(__file__))
    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(root, args.csv)
    df = load_60m_csv(csv_path)
    close_all = df["close"].to_numpy(dtype=np.float64)
    low_all = df["low"].to_numpy(dtype=np.float64)
    times = df["time"]

    split_date = pd.Timestamp("2023-01-01")
    train_mask = (times < split_date).to_numpy()
    valid_mask = (times >= split_date).to_numpy()

    if args.quick:
        windows = [40, 60, 80]
        resid_longs = [-2.0, -1.8, -1.5]
        resid_shorts = [1.5, 1.8, 2.0]
        pullbacks = [0.0, -0.002]
        trs_stops = [2.5, 3.0, 4.0]
    else:
        windows = [30, 40, 50, 60, 70, 80, 100]
        resid_longs = [-2.5, -2.2, -2.0, -1.8, -1.5, -1.2]
        resid_shorts = [1.2, 1.5, 1.8, 2.0, 2.2, 2.5]
        pullbacks = [0.0, -0.001, -0.002, -0.005]
        trs_stops = [2.0, 2.5, 3.0, 3.5, 4.0, 5.0]

    print("CSV: %s  bars=%d  %s ~ %s" % (csv_path, len(df), times.iloc[0], times.iloc[-1]))
    print("预计算各 window OLS 序列…")
    series_cache = {}
    for w in windows:
        series_cache[w] = precompute_quad_series(close_all, w)
        ok = np.isfinite(series_cache[w]["b1"]).sum()
        print("  window=%d  valid_bars=%d" % (w, ok))

    combos = []
    for w, rl, rs, pb, trs in itertools.product(
        windows, resid_longs, resid_shorts, pullbacks, trs_stops
    ):
        if rs <= abs(rl):
            continue
        combos.append(
            {
                "window": int(w),
                "resid_std_long": float(rl),
                "resid_std_short": float(rs),
                "pullback_resid_max": float(pb),
                "trs_stop_pct": float(trs),
            }
        )

    print("网格组合数: %d" % len(combos))
    results = []
    for idx, p in enumerate(combos, 1):
        series = series_cache[p["window"]]
        st_full = run_one(close_all, low_all, series, p)
        st_tr = run_one(close_all[train_mask], low_all[train_mask], _slice_series(series, train_mask), p)
        st_va = run_one(close_all[valid_mask], low_all[valid_mask], _slice_series(series, valid_mask), p)
        row = dict(p)
        row.update(
            {
                "score_full": st_full["score"],
                "score_train": st_tr["score"],
                "score_valid": st_va["score"],
                "cagr_full": st_full["cagr"],
                "cagr_valid": st_va["cagr"],
                "max_dd_full": st_full["max_dd"],
                "max_dd_valid": st_va["max_dd"],
                "sharpe_full": st_full["sharpe"],
                "n_trades_full": st_full["n_trades"],
                "final_full": st_full["final"],
            }
        )
        # 稳健分：训练+验证各半，略惩罚验证回撤劣于训练
        row["score_blend"] = 0.45 * st_tr["score"] + 0.55 * st_va["score"]
        if st_va["max_dd"] > st_tr["max_dd"] + 0.08:
            row["score_blend"] -= 5.0
        s_low, dd_blend = score_low_dd(st_full, st_tr, st_va, st_full["n_trades"])
        row["score_low_dd"] = s_low
        row["max_dd_blend"] = dd_blend
        row["passes_low_dd"] = passes_low_dd_filter(
            st_full,
            st_va,
            st_full["n_trades"],
            args.max_dd_full,
            args.max_dd_valid,
            args.min_cagr_valid,
            args.min_trades,
        )
        results.append(row)
        if idx % 200 == 0:
            print("  进度 %d/%d" % (idx, len(combos)))

    if args.low_dd:
        filtered = [r for r in results if r["passes_low_dd"]]
        relax_note = ""
        if not filtered:
            relax_note = "（无满足硬约束组合，放宽验证回撤至 +5pp）"
            filtered = [
                r
                for r in results
                if r["max_dd_full"] <= args.max_dd_full + 0.05
                and r["max_dd_valid"] <= args.max_dd_valid + 0.05
                and r["cagr_valid"] >= args.min_cagr_valid
                and r["n_trades_full"] >= max(20, args.min_trades - 10)
            ]
        filtered.sort(key=lambda x: (x["score_low_dd"], x["cagr_valid"]), reverse=True)
        top = filtered[: args.top]
        sort_key = "score_low_dd"
    else:
        results.sort(key=lambda x: x["score_blend"], reverse=True)
        top = results[: args.top]
        sort_key = "score_blend"
        relax_note = ""

    out_path = args.out_json if os.path.isabs(args.out_json) else os.path.join(root, args.out_json)
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "csv": csv_path,
        "bars": len(df),
        "split_valid_from": "2023-01-01",
        "quick": bool(args.quick),
        "mode": "low_dd" if args.low_dd else "blend",
        "constraints": {
            "max_dd_full": args.max_dd_full,
            "max_dd_valid": args.max_dd_valid,
            "min_cagr_valid": args.min_cagr_valid,
            "min_trades": args.min_trades,
            "relax_note": relax_note,
        },
        "best": top[0] if top else None,
        "top": top,
        "n_candidates": len(results),
        "n_passed_filter": sum(1 for r in results if r.get("passes_low_dd")),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    title = "TOP %d (by %s)%s" % (min(len(top), args.top), sort_key, relax_note)
    print("\n=== %s ===" % title)
    for i, r in enumerate(top[:10], 1):
        print(
            "%2d w=%d long=%.1f short=%.1f pb=%.3f trs=%.1f | "
            "low_dd=%.2f full_cagr=%.2f%% full_dd=%.1f%% valid_cagr=%.2f%% valid_dd=%.1f%% trades=%d final=%.0f"
            % (
                i,
                r["window"],
                r["resid_std_long"],
                r["resid_std_short"],
                r["pullback_resid_max"],
                r["trs_stop_pct"],
                r.get("score_low_dd", r["score_blend"]),
                100 * r["cagr_full"],
                100 * r["max_dd_full"],
                100 * r["cagr_valid"],
                100 * r["max_dd_valid"],
                r["n_trades_full"],
                r["final_full"],
            )
        )
    print("已写入 %s" % out_path)


def _slice_series(series: dict, mask: np.ndarray) -> dict:
    return {k: v[mask] for k, v in series.items()}


if __name__ == "__main__":
    main()
