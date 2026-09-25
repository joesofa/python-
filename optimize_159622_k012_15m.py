# -*- coding: utf-8 -*-
"""
用 15962215m.csv 对 159622 VWAP/K012 15m v2 四参数做网格搜索。

对齐 version/159622vwap15m/20260909_v2_159622vwap15m_TRS写OSS账本_成交后延迟写OSS.py（交易逻辑同 60m v7.4 / 15m v1）：
  - 短/长 VWAP（成交量加权收盘），ENTRY_SIGNAL_MODE=short_above_long
  - 收盘突破前 RANGE 根 HHV（含 HHV_BREAKOUT_REL_EPS）
  - TRS：本根先用收盘抬升止损，再用本根 low 判断（v7，非 v7.1）
  - T+2：买入后满 2 个交易日才允许止损卖
  - 卖出当根不再买
  - 一次性全仓买/卖，整手 100，成交价=当根收盘

用法：
  .\\Quantstrategy\\Scripts\\python.exe optimize_159622_k012_15m.py --quick
  .\\Quantstrategy\\Scripts\\python.exe optimize_159622_k012_15m.py
  .\\Quantstrategy\\Scripts\\python.exe optimize_159622_k012_15m.py --full
  .\\Quantstrategy\\Scripts\\python.exe optimize_159622_k012_15m.py --wide
  .\\Quantstrategy\\Scripts\\python.exe optimize_159622_k012_15m.py --long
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
BARS_PER_YEAR = 252 * 16
HHV_BREAKOUT_REL_EPS = 0.002
VWAP_CMP_EPS = 1e-6
MIN_SESSIONS_AFTER_BUY = 2
QMT_SLOTS = ("0945", "1000", "1015", "1030", "1045", "1100", "1115", "1130", "1315", "1330", "1345", "1400", "1415", "1430", "1445", "1500")

V7_DEFAULT = {
    "SIGNAL_LENGTH": 22,
    "N_LONG": 5,
    "RANGE_LENGTH": 3,
    "TRS_BASE_POINTS": 28,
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


def load_15m_csv(path: str) -> pd.DataFrame:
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
        print("已剔除非 QMT 15m 时点 %d 根" % dropped)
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


def backtest_v7(close, low, long_cond, ymd_rank, trs_points: int):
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
    eq, n_trades, final_cash = backtest_v7(close, low, long_cond, ymd_rank, trs)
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
            "signal": [15, 22, 30],
            "n_long": [3, 5],
            "range": [2, 3, 5],
            "trs": [20, 28, 40],
        }
    if mode == "long":
        # 向更长一侧扩：短VWAP>50、N_LONG>6、HHV>15（不往更短缩）
        return {
            "signal": [8, 10, 15, 20, 22, 30, 40, 50, 60, 80, 100, 120],
            "n_long": [2, 3, 4, 5, 6, 8, 10, 12],
            "range": [2, 3, 5, 8, 10, 15, 20, 25, 30, 40],
            "trs": [10, 12, 18, 22, 28, 35, 45, 60],
        }
    if mode == "wide":
        # 相对 --full 向短周期/更紧止损扩边：上次 15m 最优贴在 N_LONG=2、TRS=12 下限
        return {
            "signal": [5, 6, 8, 10, 12, 15, 18, 20, 22, 30, 40, 50],
            "n_long": [1, 2, 3, 4, 5, 6],
            "range": [1, 2, 3, 5, 8, 10, 12, 15],
            "trs": [5, 6, 8, 10, 12, 15, 18, 22, 28, 35, 45, 60],
        }
    if mode == "full":
        return {
            "signal": [8, 10, 15, 20, 22, 30, 40, 50],
            "n_long": [2, 3, 4, 5],
            "range": [2, 3, 5, 8, 10],
            "trs": [12, 18, 22, 28, 35, 45, 60],
        }
    return {
        "signal": [10, 15, 22, 30, 40],
        "n_long": [2, 3, 5],
        "range": [2, 3, 5, 8],
        "trs": [15, 20, 28, 35, 50],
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
    ap.add_argument("--csv", default="15962215m.csv")
    ap.add_argument("--code", default="159622", help="标的代码（写入 JSON 说明）")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--wide", action="store_true", help="扩大网格：更短VWAP、N_LONG=1、更紧TRS")
    ap.add_argument("--long", action="store_true", help="扩大网格：更长短VWAP、更大N_LONG、更大HHV")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--out-json", default="159622_k012_15m_v2_optimize_result.json")
    ap.add_argument("--split-date", default="2025-01-01")
    ap.add_argument("--auto-split", type=float, default=0.7, help=">0 时按比例切验证段，覆盖 --split-date")
    args = ap.parse_args()

    if args.long:
        mode = "long"
    elif args.wide:
        mode = "wide"
    elif args.full:
        mode = "full"
    elif args.quick:
        mode = "quick"
    else:
        mode = "default"
    cfg = _grid(mode)
    root = os.path.dirname(os.path.abspath(__file__))
    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(root, args.csv)
    df = load_15m_csv(csv_path)
    close = df["close"].to_numpy(dtype=np.float64)
    low = df["low"].to_numpy(dtype=np.float64)
    high = df["high"].to_numpy(dtype=np.float64)
    vol = df["volume"].to_numpy(dtype=np.float64)
    ymd = df["time"].dt.strftime("%Y%m%d")
    uniq = sorted(ymd.unique())
    rank_map = {d: i for i, d in enumerate(uniq)}
    ymd_rank = ymd.map(rank_map).to_numpy(dtype=np.int32)
    times = df["time"]
    if float(args.auto_split) > 0:
        cut = int(len(df) * float(args.auto_split))
        cut = max(1, min(cut, len(df) - 1))
        split_date = times.iloc[cut]
    else:
        split_date = pd.Timestamp(args.split_date)
    train_mask = (times < split_date).to_numpy()
    valid_mask = (times >= split_date).to_numpy()

    print(
        "CSV: %s  bars=%d  %s ~ %s  mode=%s"
        % (csv_path, len(df), times.iloc[0], times.iloc[-1], mode)
    )
    print("验证段起点: %s  train=%d  valid=%d" % (split_date, int(train_mask.sum()), int(valid_mask.sum())))
    bh = buy_hold_stats(close)
    print("买入持有: cagr=%.2f%% max_dd=%.1f%% final=%.0f" % (100 * bh["cagr"], 100 * bh["max_dd"], bh["final"]))

    combos = list(itertools.product(cfg["signal"], cfg["n_long"], cfg["range"], cfg["trs"]))
    print("网格组合数: %d" % len(combos))

    vwap_cache = {}
    results = []
    for idx, (sig, nl, rng, trs) in enumerate(combos, 1):
        need = max(sig * nl, rng + 1) + 15
        if need >= len(df):
            continue
        key_s = sig
        key_l = sig * nl
        if key_s not in vwap_cache:
            vwap_cache[key_s] = rolling_vwap(close, vol, key_s)
        if key_l not in vwap_cache:
            vwap_cache[key_l] = rolling_vwap(close, vol, key_l)
        long_cond = build_long_cond(close, high, vwap_cache[key_s], vwap_cache[key_l], rng)
        long_cond[:need] = False
        row = {
            "SIGNAL_LENGTH": int(sig),
            "N_LONG": int(nl),
            "RANGE_LENGTH": int(rng),
            "TRS_BASE_POINTS": int(trs),
        }
        row.update(eval_one(close, low, long_cond, ymd_rank, int(trs), train_mask, valid_mask))
        results.append(row)
        if idx % 100 == 0:
            print("  进度 %d/%d" % (idx, len(combos)))

    # v7 默认基准
    ds, dn, dr, dt = (
        V7_DEFAULT["SIGNAL_LENGTH"],
        V7_DEFAULT["N_LONG"],
        V7_DEFAULT["RANGE_LENGTH"],
        V7_DEFAULT["TRS_BASE_POINTS"],
    )
    need = max(ds * dn, dr + 1) + 15
    if ds not in vwap_cache:
        vwap_cache[ds] = rolling_vwap(close, vol, ds)
    if ds * dn not in vwap_cache:
        vwap_cache[ds * dn] = rolling_vwap(close, vol, ds * dn)
    lc = build_long_cond(close, high, vwap_cache[ds], vwap_cache[ds * dn], dr)
    lc[:need] = False
    baseline = dict(V7_DEFAULT)
    baseline.update(eval_one(close, low, lc, ymd_rank, dt, train_mask, valid_mask))
    baseline["is_v7_default"] = True

    results.sort(key=lambda x: x["score_blend"], reverse=True)
    top = results[: args.top]
    best = top[0] if top else None
    out_path = args.out_json if os.path.isabs(args.out_json) else os.path.join(root, args.out_json)
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "code": str(args.code),
        "csv": csv_path,
        "bars": len(df),
        "range": [str(times.iloc[0]), str(times.iloc[-1])],
        "split_valid_from": str(split_date),
        "mode": mode,
        "align": "15m v2 / 60m v7.4: raise-then-stop, T+2, same-bar-no-buy, short_above_long",
        "buy_hold": bh,
        "v7_default": baseline,
        "best": best,
        "top": top,
        "n_candidates": len(results),
        "suggested_k012_params": None,
    }
    if best:
        payload["suggested_k012_params"] = {
            "SIGNAL_LENGTH": best["SIGNAL_LENGTH"],
            "N_LONG": best["N_LONG"],
            "RANGE_LENGTH": best["RANGE_LENGTH"],
            "TRS_BASE_POINTS": best["TRS_BASE_POINTS"],
        }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n=== v7 默认基准 (22,5,3,28) ===")
    _print_row(0, baseline, tag="*")
    print("\n=== TOP %d (by score_blend) ===" % len(top))
    for i, r in enumerate(top[:10], 1):
        _print_row(i, r)
    print("已写入 %s" % out_path)
    if best:
        print("\n建议写入 K012Params：")
        print(json.dumps(payload["suggested_k012_params"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
