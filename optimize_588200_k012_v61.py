# -*- coding: utf-8 -*-
"""
用 588200_小时线.csv 对 vwap58820060m v6.1 四参数做网格搜索。

对齐 version/vwap58820060m/20260724_v6.1_vwap58820060m71_OSS_全仓买卖_T+1_TRS写账本.py：
  - 短/长 VWAP（成交量加权收盘），ENTRY_SIGNAL_MODE=short_above_long
  - 收盘突破前 RANGE 根 HHV（含 HHV_BREAKOUT_REL_EPS=0.002）
  - TRS：本根先用收盘抬升止损，再用本根 low 判断
  - T+1：买入当日不可卖，次一交易日起允许止损卖
  - 卖出当根不再买
  - 一次性全仓买/卖，整手 100，成交价=当根收盘

用法：
  .\\Quantstrategy\\Scripts\\python.exe optimize_588200_k012_v61.py --quick
  .\\Quantstrategy\\Scripts\\python.exe optimize_588200_k012_v61.py
  .\\Quantstrategy\\Scripts\\python.exe optimize_588200_k012_v61.py --full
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
BARS_PER_YEAR = 252 * 4
HHV_BREAKOUT_REL_EPS = 0.002
VWAP_CMP_EPS = 1e-6
MIN_SESSIONS_AFTER_BUY = 1
QMT_SLOTS = ("1030", "1130", "1400", "1500")

V61_DEFAULT = {
    "SIGNAL_LENGTH": 9,
    "N_LONG": 2,
    "RANGE_LENGTH": 6,
    "TRS_BASE_POINTS": 60,
}

_COL_MAP_CN = {
    "日期": "date",
    "时间": "time",
    "开盘": "open",
    "最高": "high",
    "最低": "low",
    "收盘": "close",
    "成交量": "volume",
    "成交额": "amount",
}


def load_60m_csv(path: str) -> pd.DataFrame:
    try:
        raw = pd.read_csv(path, encoding="utf-8-sig")
    except (UnicodeDecodeError, UnicodeError):
        raw = pd.read_csv(path, encoding="gbk")
    if "time" not in raw.columns:
        raw = raw.rename(columns=_COL_MAP_CN)
    if "time" not in raw.columns:
        raise ValueError("CSV 需含 time 列（或 日期+时间）")
    df = raw.copy()
    if "date" in df.columns:
        t = df["time"].astype(str).str.strip()
        if not t.str.contains("/").any() and not t.str.contains("-").any():
            df["time"] = df["date"].astype(str).str.strip() + " " + t
    df["time"] = pd.to_datetime(df["time"])
    df = df.sort_values("time").reset_index(drop=True)
    for c in ("open", "high", "low", "close", "volume"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    hhmm = df["time"].dt.strftime("%H%M")
    keep = hhmm.isin(QMT_SLOTS)
    dropped = int((~keep).sum())
    df = df.loc[keep].reset_index(drop=True)
    if dropped:
        print("已剔除非 QMT 60m 时点 %d 根" % dropped)
    return df


def rolling_vwap(close: np.ndarray, vol: np.ndarray, period: int) -> np.ndarray:
    s_c = pd.Series(close, dtype=float)
    s_v = pd.Series(vol, dtype=float)
    num = (s_c * s_v).rolling(period, min_periods=period).sum()
    den = s_v.rolling(period, min_periods=period).sum()
    return (num / den.replace(0, np.nan)).to_numpy(dtype=np.float64)


def build_long_cond(close, high, short_v, long_v, range_length: int) -> np.ndarray:
    trend = (short_v >= long_v - VWAP_CMP_EPS) & np.isfinite(short_v) & np.isfinite(long_v)
    hhv_prev = pd.Series(high, dtype=float).shift(1).rolling(range_length, min_periods=range_length).max()
    thr = hhv_prev.to_numpy(dtype=np.float64) * (1.0 - HHV_BREAKOUT_REL_EPS)
    br = close > thr
    return (trend & br & np.isfinite(thr)).astype(bool)


def backtest_v61(close, low, long_cond, ymd_rank, trs_points: int):
    n = len(close)
    cash = float(INITIAL_CASH)
    pos = 0
    stop = np.nan
    buy_rank = -1
    sold_bar = -1
    n_trades = 0
    eq = np.empty(n, dtype=np.float64)
    ratio = 1.0 - float(trs_points) / 1000.0

    for i in range(n):
        px = float(close[i])
        lo = float(low[i])
        sold_this = False
        if pos > 0 and px > 0:
            anchor = px * ratio
            if stop != stop:
                stop = anchor
            elif anchor > stop:
                stop = anchor
            if lo <= stop and (ymd_rank[i] - buy_rank) >= MIN_SESSIONS_AFTER_BUY:
                cash += pos * px * (1.0 - FEE_RATE)
                pos = 0
                stop = np.nan
                buy_rank = -1
                sold_bar = i
                sold_this = True
                n_trades += 1
        if pos <= 0:
            stop = np.nan
        if (not sold_this) and sold_bar != i and pos <= 0 and bool(long_cond[i]) and px > 0:
            vol = int(cash * 0.999 / px / 100.0) * 100
            cost = vol * px * (1.0 + FEE_RATE)
            if vol >= 100 and cost <= cash + 1e-9:
                cash -= cost
                pos = vol
                buy_rank = int(ymd_rank[i])
                stop = px * ratio
                n_trades += 1
        eq[i] = cash + pos * px

    if pos > 0:
        cash += pos * float(close[-1]) * (1.0 - FEE_RATE)
        eq[-1] = cash
        n_trades += 1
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
    score = 100.0 * cagr - 55.0 * max_dd + 2.0 * sharpe - 0.02 * max(0, n_trades - 80)
    if n_trades < 8:
        score -= 12.0
    return {
        "final": float(final_cash),
        "ret": float(ret),
        "cagr": float(cagr),
        "max_dd": float(max_dd),
        "sharpe": float(sharpe),
        "n_trades": int(n_trades),
        "score": float(score),
    }


def buy_hold_stats(close: np.ndarray):
    px0 = float(close[0])
    vol = int(INITIAL_CASH * 0.999 / px0 / 100.0) * 100
    cash = INITIAL_CASH - vol * px0 * (1.0 + FEE_RATE)
    eq = cash + vol * close
    final = cash + vol * float(close[-1]) * (1.0 - FEE_RATE)
    eq[-1] = final
    return summarize(eq, 1, final)


def _slice_stats(eq, n_trades, final_cash, mask):
    if mask is None or not np.any(mask):
        return summarize(eq, n_trades, final_cash)
    eq_s = eq[mask]
    if len(eq_s) < 2:
        return summarize(eq, n_trades, final_cash)
    return summarize(eq_s, n_trades, float(eq_s[-1]))


def eval_one(close, low, long_cond, ymd_rank, trs, train_mask, valid_mask):
    eq, n_trades, final_cash = backtest_v61(close, low, long_cond, ymd_rank, trs)
    st_full = summarize(eq, n_trades, final_cash)
    st_tr = _slice_stats(eq, n_trades, final_cash, train_mask)
    st_va = _slice_stats(eq, n_trades, final_cash, valid_mask)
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
        "final_full": st_full["final"],
    }


def _grid(mode: str):
    if mode == "quick":
        return {
            "signal": [6, 9, 12, 15],
            "n_long": [2, 3, 5],
            "range": [4, 6, 8],
            "trs": [40, 60, 80],
        }
    if mode == "full":
        return {
            "signal": [5, 6, 8, 9, 10, 12, 15, 18, 22, 30],
            "n_long": [2, 3, 4, 5],
            "range": [2, 3, 4, 6, 8, 10],
            "trs": [20, 28, 40, 50, 60, 80, 100],
        }
    return {
        "signal": [5, 7, 9, 12, 15, 18, 22],
        "n_long": [2, 3, 4, 5],
        "range": [3, 5, 6, 8, 10],
        "trs": [30, 40, 50, 60, 80],
    }


def _print_row(i, r, tag=""):
    print(
        "%2d%s sig=%d n=%d rng=%d trs=%d | blend=%.2f full_cagr=%.2f%% full_dd=%.1f%% "
        "valid_cagr=%.2f%% valid_dd=%.1f%% trades=%d final=%.0f"
        % (
            i,
            tag,
            r["SIGNAL_LENGTH"],
            r["N_LONG"],
            r["RANGE_LENGTH"],
            r["TRS_BASE_POINTS"],
            r["score_blend"],
            100 * r["cagr_full"],
            100 * r["max_dd_full"],
            100 * r["cagr_valid"],
            100 * r["max_dd_valid"],
            r["n_trades_full"],
            r["final_full"],
        )
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="588200_小时线.csv")
    ap.add_argument("--code", default="588200")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--out-json", default="588200_k012_v61_optimize_result.json")
    ap.add_argument("--split-date", default="2025-10-01")
    args = ap.parse_args()

    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(os.path.dirname(os.path.abspath(__file__)), args.csv)
    df = load_60m_csv(csv_path)
    close = df["close"].to_numpy(dtype=np.float64)
    high = df["high"].to_numpy(dtype=np.float64)
    low = df["low"].to_numpy(dtype=np.float64)
    vol = df["volume"].to_numpy(dtype=np.float64)
    ymd = df["time"].dt.strftime("%Y%m%d").to_numpy()
    ymd_rank = pd.factorize(ymd)[0].astype(np.int32)

    split = pd.Timestamp(args.split_date)
    train_mask = (df["time"] < split).to_numpy()
    valid_mask = (df["time"] >= split).to_numpy()
    if not np.any(valid_mask):
        split = df["time"].iloc[int(len(df) * 0.7)]
        train_mask = (df["time"] < split).to_numpy()
        valid_mask = (df["time"] >= split).to_numpy()
        print("split-date 无样本外，改用 70%% 分位: %s" % split)

    mode = "quick" if args.quick else ("full" if args.full else "default")
    grid = _grid(mode)
    combos = list(itertools.product(grid["signal"], grid["n_long"], grid["range"], grid["trs"]))
    print(
        "bars=%d  %s ~ %s  split=%s  mode=%s  combos=%d  T+%d"
        % (
            len(df),
            df["time"].iloc[0],
            df["time"].iloc[-1],
            split,
            mode,
            len(combos),
            MIN_SESSIONS_AFTER_BUY,
        )
    )

    bh = buy_hold_stats(close)
    print(
        "买入持有: ret=%.2f%% cagr=%.2f%% dd=%.1f%% sharpe=%.2f final=%.0f"
        % (100 * bh["ret"], 100 * bh["cagr"], 100 * bh["max_dd"], bh["sharpe"], bh["final"])
    )

    rows = []
    vwap_cache = {}
    for sig, n_long, rng, trs in combos:
        long_p = sig * n_long
        if sig not in vwap_cache:
            vwap_cache[sig] = rolling_vwap(close, vol, sig)
        if long_p not in vwap_cache:
            vwap_cache[long_p] = rolling_vwap(close, vol, long_p)
        long_cond = build_long_cond(close, high, vwap_cache[sig], vwap_cache[long_p], rng)
        metrics = eval_one(close, low, long_cond, ymd_rank, trs, train_mask, valid_mask)
        rec = {
            "SIGNAL_LENGTH": int(sig),
            "N_LONG": int(n_long),
            "RANGE_LENGTH": int(rng),
            "TRS_BASE_POINTS": int(trs),
        }
        rec.update(metrics)
        rec["is_v61_default"] = rec["SIGNAL_LENGTH"] == V61_DEFAULT["SIGNAL_LENGTH"] and rec[
            "N_LONG"
        ] == V61_DEFAULT["N_LONG"] and rec["RANGE_LENGTH"] == V61_DEFAULT["RANGE_LENGTH"] and rec[
            "TRS_BASE_POINTS"
        ] == V61_DEFAULT["TRS_BASE_POINTS"]
        rows.append(rec)

    rows.sort(key=lambda r: (r["score_blend"], r["score_full"], r["cagr_full"]), reverse=True)
    default_row = None
    for r in rows:
        if r.get("is_v61_default"):
            default_row = r
            break
    if default_row is None:
        sig = V61_DEFAULT["SIGNAL_LENGTH"]
        n_long = V61_DEFAULT["N_LONG"]
        rng = V61_DEFAULT["RANGE_LENGTH"]
        trs = V61_DEFAULT["TRS_BASE_POINTS"]
        long_p = sig * n_long
        if sig not in vwap_cache:
            vwap_cache[sig] = rolling_vwap(close, vol, sig)
        if long_p not in vwap_cache:
            vwap_cache[long_p] = rolling_vwap(close, vol, long_p)
        long_cond = build_long_cond(close, high, vwap_cache[sig], vwap_cache[long_p], rng)
        metrics = eval_one(close, low, long_cond, ymd_rank, trs, train_mask, valid_mask)
        default_row = dict(V61_DEFAULT)
        default_row.update(metrics)
        default_row["is_v61_default"] = True

    print("\n--- v6.1 当前默认 ---")
    _print_row(0, default_row, tag="*")
    print("\n--- Top %d (score_blend = 0.45*train + 0.55*valid) ---" % args.top)
    for i, r in enumerate(rows[: args.top], 1):
        _print_row(i, r)

    best = rows[0]
    out = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "code": args.code,
        "csv": csv_path,
        "bars": int(len(df)),
        "range": [str(df["time"].iloc[0]), str(df["time"].iloc[-1])],
        "split_valid_from": str(split),
        "mode": mode,
        "align": "v6.1: raise-then-stop, T+1, same-bar-no-buy, short_above_long",
        "buy_hold": bh,
        "v61_default": default_row,
        "best": best,
        "top": rows[: args.top],
        "strategy_snippet": {
            "SIGNAL_LENGTH": int(best["SIGNAL_LENGTH"]),
            "N_LONG": int(best["N_LONG"]),
            "RANGE_LENGTH": int(best["RANGE_LENGTH"]),
            "TRS_BASE_POINTS": int(best["TRS_BASE_POINTS"]),
        },
        "note": "score=100*CAGR-55*MaxDD+2*Sharpe；blend 偏样本外。最优请回填 K012Params。",
    }
    out_path = args.out_json if os.path.isabs(args.out_json) else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), args.out_json
    )
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    print("\n========== 建议回填 K012Params ==========")
    print("SIGNAL_LENGTH = %d" % best["SIGNAL_LENGTH"])
    print("N_LONG = %d" % best["N_LONG"])
    print("RANGE_LENGTH = %d" % best["RANGE_LENGTH"])
    print("TRS_BASE_POINTS = %d" % best["TRS_BASE_POINTS"])
    print("已写入: %s" % out_path)


if __name__ == "__main__":
    main()
