# -*- coding: utf-8 -*-
"""
159949 日线 RSI 顶底背离参数网格搜索。

底背离买：相邻两波谷价创新低、RSI 抬高 → 买入
顶背离卖：相邻两波峰价创新高、RSI 走低 → 卖出
枢轴需 pivot_order 根 K 确认，信号落在确认日（无未来函数）。

用法：
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_divergence_daily.py
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_divergence_daily.py --quick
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
DAYS_PER_YEAR = 252


def load_daily_csv(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "date" not in df.columns:
        raise ValueError("CSV 需含 date 列")
    # CSV 中 date 为 YYYYMMDD 整数，须先转字符串再 parse
    df["date"] = pd.to_datetime(df["date"].astype(str), format="%Y%m%d")
    df = df.sort_values("date").reset_index(drop=True)
    for c in ("open", "high", "low", "close"):
        df[c] = df[c].astype(float)
    return df


def rsi_wilder(close: np.ndarray, period: int) -> np.ndarray:
    n = len(close)
    out = np.full(n, np.nan)
    if n <= period:
        return out
    delta = np.diff(close)
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)
    avg_g = float(np.mean(gain[:period]))
    avg_l = float(np.mean(loss[:period]))
    if avg_l < 1e-12:
        out[period] = 100.0
    else:
        out[period] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(period, n - 1):
        avg_g = (avg_g * (period - 1) + gain[i]) / period
        avg_l = (avg_l * (period - 1) + loss[i]) / period
        if avg_l < 1e-12:
            out[i + 1] = 100.0
        else:
            out[i + 1] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def find_confirmed_pivots(series: np.ndarray, order: int, mode: str):
    """返回 [(pivot_idx, confirm_idx), ...]。confirm_idx = pivot_idx + order。"""
    n = len(series)
    out = []
    for i in range(order, n - order):
        window = series[i - order : i + order + 1]
        if np.any(~np.isfinite(window)):
            continue
        center = series[i]
        if mode == "low":
            if center <= np.min(window) + 1e-12 and np.sum(window <= center + 1e-12) >= 1:
                # strict: center is unique min or tied min at center
                if center == np.min(window):
                    out.append((i, i + order))
        else:
            if center == np.max(window):
                out.append((i, i + order))
    return out


def build_signals(
    high: np.ndarray,
    low: np.ndarray,
    close: np.ndarray,
    rsi: np.ndarray,
    pivot_order: int,
    min_gap: int,
    rsi_bull_max: float | None,
    rsi_bear_min: float | None,
    min_price_pct: float,
):
    """波谷用 low、波峰用 high；RSI 取枢轴点数值；确认日发信号。"""
    n = len(close)
    buy = np.zeros(n, dtype=np.int8)
    sell = np.zeros(n, dtype=np.int8)

    lows = find_confirmed_pivots(low, pivot_order, "low")
    highs = find_confirmed_pivots(high, pivot_order, "high")

    for k in range(1, len(lows)):
        i1, _c1 = lows[k - 1]
        i2, c2 = lows[k]
        if i2 - i1 < min_gap or c2 >= n:
            continue
        p1, p2 = low[i1], low[i2]
        r1, r2 = rsi[i1], rsi[i2]
        if not (np.isfinite(r1) and np.isfinite(r2)):
            continue
        if p2 >= p1 * (1.0 - min_price_pct):
            continue
        if r2 <= r1:
            continue
        if rsi_bull_max is not None and r2 > rsi_bull_max:
            continue
        buy[c2] = 1

    for k in range(1, len(highs)):
        i1, _c1 = highs[k - 1]
        i2, c2 = highs[k]
        if i2 - i1 < min_gap or c2 >= n:
            continue
        p1, p2 = high[i1], high[i2]
        r1, r2 = rsi[i1], rsi[i2]
        if not (np.isfinite(r1) and np.isfinite(r2)):
            continue
        if p2 <= p1 * (1.0 + min_price_pct):
            continue
        if r2 >= r1:
            continue
        if rsi_bear_min is not None and r2 < rsi_bear_min:
            continue
        sell[c2] = 1

    return buy, sell


def backtest_v2(close: np.ndarray, buy: np.ndarray, sell: np.ndarray, cash0: float = INITIAL_CASH):
    n = len(close)
    cash = cash0
    pos = 0
    hold_bars = 0  # 持仓已过完整日线根数；买入当日=0，次日=1 可卖
    n_trades = 0
    eq = np.empty(n, dtype=np.float64)

    for i in range(n):
        px = float(close[i])
        if pos > 0:
            hold_bars += 1

        if pos > 0 and sell[i] == 1 and hold_bars >= 1:
            cash += pos * px * (1.0 - FEE_RATE)
            pos = 0
            hold_bars = 0
            n_trades += 1

        if pos == 0 and buy[i] == 1 and px > 0:
            vol = int(cash * 0.999 / px / 100) * 100
            if vol >= 100:
                cost = vol * px * (1.0 + FEE_RATE)
                if cost <= cash + 1e-9:
                    cash -= cost
                    pos = vol
                    hold_bars = 0
                    n_trades += 1

        eq[i] = cash + pos * px

    if pos > 0:
        cash += pos * close[-1] * (1.0 - FEE_RATE)
        pos = 0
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
    years = max(len(eq) / DAYS_PER_YEAR, 1e-9)
    cagr = (final_cash / INITIAL_CASH) ** (1.0 / years) - 1.0 if final_cash > 0 else -1.0
    peak = np.maximum.accumulate(eq)
    dd = (peak - eq) / np.maximum(peak, 1e-12)
    max_dd = float(np.max(dd))
    rets = np.diff(eq) / np.maximum(eq[:-1], 1e-12)
    sharpe = 0.0
    if len(rets) > 1 and np.std(rets) > 1e-12:
        sharpe = float(np.mean(rets) / np.std(rets) * np.sqrt(DAYS_PER_YEAR))
    # 稳健分：CAGR - 0.5*MDD + 轻微交易惩罚 + sharpe 加成
    score = 100.0 * cagr - 50.0 * max_dd + 2.0 * sharpe - 0.05 * max(0, n_trades - 40)
    if n_trades < 4:
        score -= 20.0
    return {
        "final": float(final_cash),
        "ret": float(ret),
        "cagr": float(cagr),
        "max_dd": float(max_dd),
        "sharpe": float(sharpe),
        "n_trades": int(n_trades),
        "score": float(score),
    }


def run_params(high, low, close, rsi_period, pivot_order, min_gap, rsi_bull_max, rsi_bear_min, min_price_pct):
    rsi = rsi_wilder(close, rsi_period)
    buy, sell = build_signals(
        high, low, close, rsi, pivot_order, min_gap, rsi_bull_max, rsi_bear_min, min_price_pct
    )
    eq, n_trades, final_cash = backtest_v2(close, buy, sell)
    return summarize(eq, n_trades, final_cash), int(buy.sum()), int(sell.sum())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="159949.csv")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--out-json", default="159949_divergence_daily_optimize_result.json")
    args = ap.parse_args()

    root = os.path.dirname(os.path.abspath(__file__))
    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(root, args.csv)
    df = load_daily_csv(csv_path)
    high_all = df["high"].to_numpy(dtype=np.float64)
    low_all = df["low"].to_numpy(dtype=np.float64)
    close_all = df["close"].to_numpy(dtype=np.float64)
    dates = df["date"]

    split_date = pd.Timestamp("2023-01-01")
    train_mask = (dates < split_date).to_numpy()
    valid_mask = (dates >= split_date).to_numpy()

    def slice_ohlc(mask):
        return high_all[mask], low_all[mask], close_all[mask]

    h_tr, l_tr, c_tr = slice_ohlc(train_mask)
    h_va, l_va, c_va = slice_ohlc(valid_mask)
    h_fu, l_fu, c_fu = high_all, low_all, close_all

    if args.quick:
        rsi_periods = [6, 10, 14]
        pivot_orders = [2, 3, 4]
        min_gaps = [5, 10]
        bull_maxs = [None, 40.0, 50.0]
        bear_mins = [None, 50.0, 60.0]
        price_pcts = [0.0, 0.01]
    else:
        rsi_periods = [6, 8, 10, 12, 14]
        pivot_orders = [2, 3, 4, 5]
        min_gaps = [5, 8, 10, 15]
        bull_maxs = [None, 35.0, 40.0, 45.0, 50.0]
        bear_mins = [None, 50.0, 55.0, 60.0, 65.0]
        price_pcts = [0.0, 0.005, 0.01, 0.02]

    grid = list(
        itertools.product(
            rsi_periods, pivot_orders, min_gaps, bull_maxs, bear_mins, price_pcts
        )
    )
    print("CSV=%s rows=%d train=%d valid=%d combos=%d" % (
        csv_path, len(df), int(train_mask.sum()), int(valid_mask.sum()), len(grid)
    ))

    rows = []
    for rsi_p, po, gap, bmax, bmin, ppct in grid:
        st, _nb, _ns = run_params(h_tr, l_tr, c_tr, rsi_p, po, gap, bmax, bmin, ppct)
        sv, _nbv, _nsv = run_params(h_va, l_va, c_va, rsi_p, po, gap, bmax, bmin, ppct)
        sf, nbf, nsf = run_params(h_fu, l_fu, c_fu, rsi_p, po, gap, bmax, bmin, ppct)
        combo_score = 0.55 * sv["score"] + 0.35 * st["score"] + 0.10 * sf["score"]
        combo_score -= 15.0 * abs(st["cagr"] - sv["cagr"])
        rows.append(
            {
                "rsi_period": rsi_p,
                "pivot_order": po,
                "min_pivot_gap": gap,
                "rsi_bull_max": bmax,
                "rsi_bear_min": bmin,
                "min_price_pct": ppct,
                "train": st,
                "valid": sv,
                "full": sf,
                "buy_signals_full": nbf,
                "sell_signals_full": nsf,
                "combo_score": combo_score,
            }
        )

    rows.sort(key=lambda x: x["combo_score"], reverse=True)
    top = rows[: args.top]
    best = top[0]

    print("\n===== TOP %d =====" % args.top)
    for i, r in enumerate(top, 1):
        print(
            "%2d score=%.2f RSI=%d order=%d gap=%d bull_max=%s bear_min=%s ppct=%.3f | "
            "train CAGR=%.2f%% MDD=%.1f%% n=%d | valid CAGR=%.2f%% MDD=%.1f%% n=%d | full CAGR=%.2f%%"
            % (
                i,
                r["combo_score"],
                r["rsi_period"],
                r["pivot_order"],
                r["min_pivot_gap"],
                r["rsi_bull_max"],
                r["rsi_bear_min"],
                r["min_price_pct"],
                100 * r["train"]["cagr"],
                100 * r["train"]["max_dd"],
                r["train"]["n_trades"],
                100 * r["valid"]["cagr"],
                100 * r["valid"]["max_dd"],
                r["valid"]["n_trades"],
                100 * r["full"]["cagr"],
            )
        )

    out = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "csv": csv_path,
        "split_date": "2023-01-01",
        "best": best,
        "top": top,
    }
    out_path = args.out_json if os.path.isabs(args.out_json) else os.path.join(root, args.out_json)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("\nWrote %s" % out_path)
    print(
        "BEST: RSI_PERIOD=%d PIVOT_ORDER=%d MIN_PIVOT_GAP=%d RSI_BULL_MAX=%s RSI_BEAR_MIN=%s MIN_PRICE_PCT=%s"
        % (
            best["rsi_period"],
            best["pivot_order"],
            best["min_pivot_gap"],
            best["rsi_bull_max"],
            best["rsi_bear_min"],
            best["min_price_pct"],
        )
    )


if __name__ == "__main__":
    main()
