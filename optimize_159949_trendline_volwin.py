# -*- coding: utf-8 -*-
"""
用 60m CSV 对趋势线 v2.5（波动窗 + 峰值跟踪止损 + 结构止损）做网格搜索。
MANUAL_LINE 为人工开关，不进网格；默认 None＝与 v2.4 自动拟合一致。

对齐 version/趋势线策略_159949_60m买2条/20260918_v2.5_..._S11_人工线MANUAL_LINE.py：
  - ATR% 定回看种子，触点不够再加长至 MIN_TOUCHES
  - 摆动窗随 ATR 在 3~12 之间
  - 升破/跌破连续 CONFIRM 根收盘确认
  - 买：放量上穿 / 已在下降线上方放量 / 突破后补买；买入当根不卖
  - 卖：跟踪止损（锚点＝截至上一根的持仓期最高价）或跌破上升线或结构低点
  - 一次性整手 100，成交价=当根收盘；含费单边万 2.5

用法：
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_trendline_volwin.py --quick
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_trendline_volwin.py --full --csv 15994960m_补齐.csv --jobs 4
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
QMT_SLOTS = ("1030", "1130", "1400", "1500")

ATR_PERIOD = 14
LOOKBACK_STEP = 8
SWING_WINDOW_MIN = 3
SWING_WINDOW_MAX = 12
SWING_ATR_SCALE = 400.0
VOL_MA_PERIOD = 10
CATCHUP_BARS = 8
ALLOW_ALREADY_ABOVE = True

V25_DEFAULT = {
    "MIN_TOUCHES": 2,
    "TRENDLINE_CONFIRM_BARS": 1,
    "LOOKBACK_MIN": 24,
    "LOOKBACK_MAX": 160,
    "TRENDLINE_TOUCH_PCT": 1.0,
    "TRS_STOP_PCT": 5.0,
    "BREAKOUT_VOL_RATIO": 1.2,
    "ATR_PCT_REF": 0.012,
    "USE_STRUCT_STOP": True,
}
V2_DEFAULT = V25_DEFAULT

try:
    from joblib import Parallel, delayed
    HAS_JOBLIB = True
except ImportError:
    HAS_JOBLIB = False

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


def precompute_atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int) -> np.ndarray:
    n = len(close)
    tr = np.empty(n, dtype=np.float64)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    atr = np.full(n, np.nan, dtype=np.float64)
    if n <= period:
        return atr
    csum = np.cumsum(tr)
    for i in range(period, n):
        atr[i] = (csum[i] - csum[i - period]) / float(period)
    return atr


def find_swing_lows(lows: np.ndarray, window: int) -> np.ndarray:
    n = len(lows)
    out = []
    for i in range(window, n - window):
        ok = True
        left = i - window
        right = i + window
        vi = lows[i]
        for j in range(left, right + 1):
            if j == i:
                continue
            if lows[j] <= vi:
                ok = False
                break
        if ok:
            out.append(i)
    return np.asarray(out, dtype=np.int32)


def find_swing_highs(highs: np.ndarray, window: int) -> np.ndarray:
    n = len(highs)
    out = []
    for i in range(window, n - window):
        ok = True
        left = i - window
        right = i + window
        vi = highs[i]
        for j in range(left, right + 1):
            if j == i:
                continue
            if highs[j] >= vi:
                ok = False
                break
        if ok:
            out.append(i)
    return np.asarray(out, dtype=np.int32)


def _fit_expand(swings, values, i, seed, min_touches, touch_pct, slope_sign, lbmax, swing_w):
    if swings is None or len(swings) == 0:
        return None
    need = max(2, int(min_touches))
    confirmed_hi = i - int(swing_w)
    if confirmed_hi < 0:
        return None
    hard = min(int(lbmax), max(1, i))
    eff = max(1, min(hard, int(seed or 1)))
    step = max(1, int(LOOKBACK_STEP))
    while True:
        lo = i - eff
        flt = swings[(swings >= lo) & (swings <= confirmed_hi)]
        if len(flt) >= need:
            x0 = int(flt[0])
            x1 = int(flt[-1])
            if x1 != x0:
                y0 = float(values[x0])
                y1 = float(values[x1])
                slope = (y1 - y0) / float(x1 - x0)
                intercept = y0 - slope * x0
                ok_dir = (slope_sign > 0 and slope > 0) or (slope_sign < 0 and slope < 0)
                if ok_dir:
                    touches = 0
                    for s in flt:
                        tv = slope * float(s) + intercept
                        if tv > 0:
                            dist = abs(float(values[s]) - tv) / tv * 100.0
                            if dist <= touch_pct:
                                touches += 1
                    if touches >= need:
                        return slope, intercept, touches
        if eff >= hard:
            break
        nxt = min(hard, eff + step)
        if nxt <= eff:
            break
        eff = nxt
    return None


def _all_side(slope, intercept, closes, i, n_bars, above):
    need = max(1, int(n_bars))
    if i + 1 < need:
        return False
    for k in range(need):
        j = i - k
        tv = slope * float(j) + intercept
        if above:
            if closes[j] <= tv:
                return False
        else:
            if closes[j] > tv:
                return False
    return True


def _cross_up_on(slope, intercept, closes, j):
    if j < 1:
        return False
    tv = slope * float(j) + intercept
    ptv = slope * float(j - 1) + intercept
    return (closes[j] > tv) and (closes[j - 1] <= ptv)


def _recent_cross(slope, intercept, closes, i, catchup):
    look = min(max(0, int(catchup)), i)
    for back in range(0, look + 1):
        j = i - back
        if _cross_up_on(slope, intercept, closes, j):
            return j
    return -1


def _vol_surge(vol, i, period, ratio):
    start = max(0, i - period + 1)
    ma = float(np.mean(vol[start : i + 1]))
    if ma <= 0:
        return float(vol[i]) > 0
    return float(vol[i]) >= ma * ratio


def backtest_v2(
    close, high, low, vol, atr,
    swing_lows_by_w, swing_highs_by_w,
    min_touches, confirm, lbmin, lbmax, touch_pct, trs_pct, vol_ratio, atr_ref,
    use_struct=True,
):
    '''v2.5 卖出：峰值跟踪止损（截至上一根）+ 跌破上升线 + 可选结构止损；买入当根不卖。'''
    n = len(close)
    cash = float(INITIAL_CASH)
    pos = 0
    stop = np.nan
    peak = np.nan
    struct = np.nan
    bars_held = 0
    n_trades = 0
    eq = np.empty(n, dtype=np.float64)
    warmup = int(lbmax) + SWING_WINDOW_MAX * 2 + ATR_PERIOD + int(confirm) + 5
    ratio_stop = 1.0 - float(trs_pct) / 100.0
    ref = max(1e-8, float(atr_ref))
    use_struct = bool(use_struct)

    for i in range(n):
        px = float(close[i])
        lo = float(low[i])
        hi = float(high[i])
        if i < warmup or not np.isfinite(atr[i]) or px <= 0:
            eq[i] = cash + pos * (px if px > 0 else 0.0)
            continue

        atr_pct = float(atr[i]) / px
        seed = int(round(float(lbmin) * (atr_pct / ref)))
        seed = max(int(lbmin), min(int(lbmax), seed))
        swing_w = int(round(atr_pct * SWING_ATR_SCALE))
        swing_w = max(SWING_WINDOW_MIN, min(SWING_WINDOW_MAX, swing_w))
        sl = swing_lows_by_w[swing_w]
        sh = swing_highs_by_w[swing_w]

        up = _fit_expand(sl, low, i, seed, min_touches, touch_pct, 1, lbmax, swing_w)
        dn = _fit_expand(sh, high, i, seed, min_touches, touch_pct, -1, lbmax, swing_w)

        bought_now = False
        if pos <= 0 and dn is not None and px > 0:
            ds, di, _ = dn
            tv = ds * float(i) + di
            above = px > tv
            if above and _all_side(ds, di, close, i, confirm, True):
                vol_surge = _vol_surge(vol, i, VOL_MA_PERIOD, vol_ratio)
                prev_below = True
                if i >= 1:
                    ptv = ds * float(i - 1) + di
                    prev_below = close[i - 1] <= ptv
                brk_j = _recent_cross(ds, di, close, i, CATCHUP_BARS)
                brk_vol = False
                if brk_j >= 0:
                    brk_vol = _vol_surge(vol, brk_j, VOL_MA_PERIOD, vol_ratio)
                buy = False
                if prev_below and vol_surge:
                    buy = True
                elif ALLOW_ALREADY_ABOVE and vol_surge:
                    buy = True
                elif brk_j >= 0 and (vol_surge or brk_vol):
                    buy = True
                if buy:
                    shares = int(cash * 0.999 / px / 100.0) * 100
                    cost = shares * px * (1.0 + FEE_RATE)
                    if shares >= 100 and cost <= cash + 1e-9:
                        cash -= cost
                        pos = shares
                        peak = hi
                        stop = px * ratio_stop
                        struct = np.nan
                        bars_held = 0
                        bought_now = True
                        n_trades += 1

        if pos > 0 and px > 0 and (not bought_now):
            bars_held += 1
            entry_i = i - bars_held
            if peak != peak:
                peak = px
            anchor = float(peak) * ratio_stop
            if stop != stop:
                stop = anchor
            else:
                stop = max(stop, anchor)
            if use_struct and entry_i >= 0:
                if struct != struct:
                    struct = float(np.min(low[entry_i : i + 1]))
                confirmed_hi = i - int(swing_w)
                after = sl[(sl > entry_i) & (sl <= confirmed_hi)]
                if len(after):
                    struct = max(float(struct), float(low[int(after.max())]))
            sell = False
            if stop == stop and lo <= stop:
                sell = True
            elif up is not None:
                us, ui, _ = up
                tv = us * float(i) + ui
                up_dist = ((px - tv) / tv * 100.0) if tv > 0 else 0.0
                if up_dist < -float(touch_pct) and _all_side(us, ui, close, i, confirm, False):
                    sell = True
            if (not sell) and use_struct and struct == struct and px < struct:
                sell = True
            if sell:
                cash += pos * px * (1.0 - FEE_RATE)
                pos = 0
                stop = np.nan
                peak = np.nan
                struct = np.nan
                bars_held = 0
                n_trades += 1
            else:
                peak = max(float(peak), hi)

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


def eval_one(eq, n_trades, final_cash, train_mask, valid_mask):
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
            "min_touches": [2, 3],
            "confirm": [1, 2],
            "lbmin": [24],
            "lbmax": [160],
            "touch": [1.0],
            "trs": [5.0, 8.0],
            "vol": [1.2],
            "atr_ref": [0.012],
        }
    return {
        "min_touches": [2, 3],
        "confirm": [1, 2, 3],
        "lbmin": [16, 24, 40],
        "lbmax": [80, 160],
        "touch": [0.6, 1.0, 1.5],
        "trs": [5.0, 8.0, 12.0],
        "vol": [0.6, 0.8, 1.2],
        "atr_ref": [0.012],
    }


def _print_row(i, r, tag=""):
    print(
        "%2d%s touchN=%d conf=%d lb=%d-%d pct=%.1f trs=%.1f vol=%.1f | "
        "blend=%.2f full_cagr=%.2f%% full_dd=%.1f%% valid_cagr=%.2f%% trades=%d final=%.0f"
        % (
            i,
            tag,
            r["MIN_TOUCHES"],
            r["TRENDLINE_CONFIRM_BARS"],
            r["LOOKBACK_MIN"],
            r["LOOKBACK_MAX"],
            r["TRENDLINE_TOUCH_PCT"],
            r["TRS_STOP_PCT"],
            r["BREAKOUT_VOL_RATIO"],
            r["score_blend"],
            100 * r["cagr_full"],
            100 * r["max_dd_full"],
            100 * r["cagr_valid"],
            r["n_trades_full"],
            r["final_full"],
        )
    )


def _run_combo(arrs, params, train_mask, valid_mask):
    close, high, low, vol, atr, slw, shw = arrs
    eq, n_trades, final_cash = backtest_v2(
        close, high, low, vol, atr, slw, shw,
        params["MIN_TOUCHES"],
        params["TRENDLINE_CONFIRM_BARS"],
        params["LOOKBACK_MIN"],
        params["LOOKBACK_MAX"],
        params["TRENDLINE_TOUCH_PCT"],
        params["TRS_STOP_PCT"],
        params["BREAKOUT_VOL_RATIO"],
        params["ATR_PCT_REF"],
        use_struct=bool(params.get("USE_STRUCT_STOP", True)),
    )
    row = dict(params)
    row.update(eval_one(eq, n_trades, final_cash, train_mask, valid_mask))
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="15994960m.csv")
    ap.add_argument("--code", default="159949")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--out-json", default="159949_trendline_volwin_optimize_result.json")
    ap.add_argument("--auto-split", type=float, default=0.7)
    ap.add_argument("--split-date", default="", help="验证段起点，如 2024-01-01；空则用 --auto-split")
    args = ap.parse_args()

    mode = "full" if args.full or (not args.quick) else "quick"
    if args.quick:
        mode = "quick"
    cfg = _grid(mode)
    root = os.path.dirname(os.path.abspath(__file__))
    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(root, args.csv)
    df = load_60m_csv(csv_path)
    close = df["close"].to_numpy(dtype=np.float64)
    high = df["high"].to_numpy(dtype=np.float64)
    low = df["low"].to_numpy(dtype=np.float64)
    vol = df["volume"].to_numpy(dtype=np.float64)
    times = df["time"]
    atr = precompute_atr(high, low, close, ATR_PERIOD)

    swing_lows_by_w = {}
    swing_highs_by_w = {}
    for w in range(SWING_WINDOW_MIN, SWING_WINDOW_MAX + 1):
        swing_lows_by_w[w] = find_swing_lows(low, w)
        swing_highs_by_w[w] = find_swing_highs(high, w)

    cut = int(len(df) * float(args.auto_split))
    cut = max(1, min(cut, len(df) - 1))
    split_date = times.iloc[cut]
    if str(args.split_date).strip():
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

    combos = list(
        itertools.product(
            cfg["min_touches"],
            cfg["confirm"],
            cfg["lbmin"],
            cfg["lbmax"],
            cfg["touch"],
            cfg["trs"],
            cfg["vol"],
            cfg["atr_ref"],
        )
    )
    print("网格组合数: %d  jobs=%d" % (len(combos), int(args.jobs)))
    arrs = (close, high, low, vol, atr, swing_lows_by_w, swing_highs_by_w)

    param_list = []
    for mt, cf, lmn, lmx, tp, trs, vr, ar in combos:
        param_list.append(
            {
                "MIN_TOUCHES": int(mt),
                "TRENDLINE_CONFIRM_BARS": int(cf),
                "LOOKBACK_MIN": int(lmn),
                "LOOKBACK_MAX": int(lmx),
                "TRENDLINE_TOUCH_PCT": float(tp),
                "TRS_STOP_PCT": float(trs),
                "BREAKOUT_VOL_RATIO": float(vr),
                "ATR_PCT_REF": float(ar),
                "USE_STRUCT_STOP": True,
            }
        )

    n_jobs = int(args.jobs)
    if n_jobs != 1 and HAS_JOBLIB:
        results = Parallel(n_jobs=n_jobs, backend="loky")(
            delayed(_run_combo)(arrs, p, train_mask, valid_mask) for p in param_list
        )
    else:
        results = []
        for idx, params in enumerate(param_list, 1):
            results.append(_run_combo(arrs, params, train_mask, valid_mask))
            if idx % 50 == 0 or idx == len(param_list):
                print("  进度 %d/%d" % (idx, len(param_list)))

    baseline = _run_combo(arrs, dict(V2_DEFAULT), train_mask, valid_mask)
    baseline["is_v2_default"] = True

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
        "align": "trendline v2.5 peak-TRS + struct-stop, vol-window, min touches, N-bar confirm",
        "use_struct_stop": True,
        "buy_hold": bh,
        "v2_default": baseline,
        "best": best,
        "top": top,
        "n_candidates": len(results),
        "suggested_params": None,
        "fixed": {
            "ATR_PERIOD": ATR_PERIOD,
            "LOOKBACK_STEP": LOOKBACK_STEP,
            "SWING_WINDOW_MIN": SWING_WINDOW_MIN,
            "SWING_WINDOW_MAX": SWING_WINDOW_MAX,
            "SWING_ATR_SCALE": SWING_ATR_SCALE,
            "VOL_MA_PERIOD": VOL_MA_PERIOD,
            "BREAKOUT_CATCHUP_BARS": CATCHUP_BARS,
        },
    }
    if best:
        payload["suggested_params"] = {
            "MIN_TOUCHES": best["MIN_TOUCHES"],
            "TRENDLINE_CONFIRM_BARS": best["TRENDLINE_CONFIRM_BARS"],
            "LOOKBACK_MIN": best["LOOKBACK_MIN"],
            "LOOKBACK_MAX": best["LOOKBACK_MAX"],
            "TRENDLINE_TOUCH_PCT": best["TRENDLINE_TOUCH_PCT"],
            "TRS_STOP_PCT": best["TRS_STOP_PCT"],
            "BREAKOUT_VOL_RATIO": best["BREAKOUT_VOL_RATIO"],
            "ATR_PCT_REF": best["ATR_PCT_REF"],
            "USE_STRUCT_STOP": bool(best.get("USE_STRUCT_STOP", True)),
        }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n=== v2 默认基准 ===")
    _print_row(0, baseline, tag="*")
    print("\n=== TOP %d (by score_blend) ===" % len(top))
    for i, r in enumerate(top[:10], 1):
        _print_row(i, r)
    print("已写入 %s" % out_path)
    if best:
        print("\n建议写入：")
        print(json.dumps(payload["suggested_params"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
