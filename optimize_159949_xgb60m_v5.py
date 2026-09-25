# -*- coding: utf-8 -*-
"""
用 60m CSV / 同花顺小时线 xlsx 对 XGBoost 60m v5/v5.3（再预测覆盖 + 一次性买卖）做离线搜参。

对齐 version/XGBoost159949策略60m再预测覆盖/20260815_v5_..._特征标签增强.py：
  - 特征：多周期收益 / 波动分位 / 均线偏离 / K 线位置 / 缺口 / 量能 / 60m 时段
  - 标签：下一根收益 > LABEL_MIN_RETURN 为 1；当前根不进训练集
  - 滚动训练窗口 count = max(TRAIN_MIN_BARS + LOOKBACK + 5, TRAIN_WINDOW)
  - 再预测覆盖：计划卖(0) 且本根 pred=1 → 本根执行买/不卖
  - 仓位：空仓才一次性全仓买；有仓一次性卖可用（T+1）；每日最多卖一次；卖出当日不再买（对齐 v5.4）
  - 剔除 CSV 里的 09:30 开盘快照，只保留 QMT 60m：10:30/11:30/14:00/15:00

用法：
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_xgb60m_v5.py --quick
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_xgb60m_v5.py
  .\\Quantstrategy\\Scripts\\python.exe optimize_159949_xgb60m_v5.py --full --jobs 4

结果写入 159949_xgb60m_v5_optimize_result.json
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

try:
    import xgboost as xgb
except ImportError:
    raise SystemExit("请先安装 xgboost: .\\Quantstrategy\\Scripts\\python.exe -m pip install xgboost")

try:
    from joblib import Parallel, delayed

    HAS_JOBLIB = True
except ImportError:
    HAS_JOBLIB = False

INITIAL_CASH = 100_000.0
FEE_RATE = 0.00025
BUY_CASH_RESERVE_YUAN = 5.0
BARS_PER_YEAR = 252 * 4
QMT_SLOTS = ("1030", "1130", "1400", "1500")

XGB_PRESETS = {
    "v5": {
        "max_depth": 4,
        "n_estimators": 60,
        "learning_rate": 0.08,
        "min_child_weight": 3,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
    },
    "shallow": {
        "max_depth": 3,
        "n_estimators": 40,
        "learning_rate": 0.10,
        "min_child_weight": 5,
        "subsample": 0.8,
        "colsample_bytree": 0.8,
    },
    "deep": {
        "max_depth": 5,
        "n_estimators": 80,
        "learning_rate": 0.05,
        "min_child_weight": 2,
        "subsample": 0.85,
        "colsample_bytree": 0.8,
    },
}

V5_DEFAULT = {
    "lookback": 60,
    "train_min_bars": 50,
    "train_window": 150,
    "label_min_return": 0.0008,
    "long_signal_min_proba": 0.45,
    "xgb_preset": "v5",
}


# 列名映射：英文(15994960m) 与 同花顺中文(15962260m) 两种 CSV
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


def _looks_like_xlsx(path: str) -> bool:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xls"):
        return True
    try:
        with open(path, "rb") as f:
            return f.read(4).startswith(b"PK")
    except OSError:
        return False


def load_60m_csv(path: str) -> pd.DataFrame:
    if _looks_like_xlsx(path):
        raw = pd.read_excel(path)
    else:
        try:
            raw = pd.read_csv(path, encoding="utf-8-sig")
        except (UnicodeDecodeError, UnicodeError):
            raw = pd.read_csv(path, encoding="gbk")
    if "time" not in raw.columns:
        raw = raw.rename(columns=_COL_MAP_CN)
    if "time" not in raw.columns:
        raise ValueError("CSV 需含 time 列（或 日期+时间 列）")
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
        print("已剔除非 QMT 60m 时点 %d 根（多为 09:30）" % dropped)
    return df


def _rolling_pct_rank(series: pd.Series, window: int) -> pd.Series:
    vals = np.asarray(series, dtype=float)
    n = len(vals)
    out = np.full(n, np.nan, dtype=float)
    w = int(window) if window else 60
    if w < 2:
        w = 2
    for i in range(n):
        last = vals[i]
        if last != last:
            continue
        start = i - w + 1
        if start < 0:
            start = 0
        chunk = vals[start : i + 1]
        valid = chunk[~np.isnan(chunk)]
        if valid.size < 2:
            continue
        out[i] = np.sum(valid <= last) / float(valid.size)
    return pd.Series(out, index=series.index)


def build_features_v5(df: pd.DataFrame, lookback: int) -> pd.DataFrame:
    close = df["close"].astype(float)
    high = df["high"].astype(float) if "high" in df.columns else close
    low = df["low"].astype(float) if "low" in df.columns else close
    opn = df["open"].astype(float) if "open" in df.columns else close
    if "volume" in df.columns:
        vol = df["volume"].astype(float).replace(0, np.nan)
    else:
        vol = pd.Series(np.nan, index=df.index)

    ret1 = close.pct_change(1)
    vol_10 = ret1.rolling(10).std()
    vol_5 = ret1.rolling(5).std()
    vol_20 = ret1.rolling(20).std()
    ma5 = close.rolling(5).mean()
    ma20 = close.rolling(20).mean()
    hl = (high - low).replace(0, np.nan)
    hhv20 = high.rolling(20).max()
    llv20 = low.rolling(20).min()
    rng20 = (hhv20 - llv20).replace(0, np.nan)
    hhmm = df["time"].dt.strftime("%H%M")

    if vol.notna().any():
        volume_ratio = vol / vol.rolling(5).mean().replace(0, np.nan)
        volume_ratio20 = vol / vol.rolling(20).mean().replace(0, np.nan)
    else:
        volume_ratio = pd.Series(1.0, index=df.index)
        volume_ratio20 = pd.Series(1.0, index=df.index)

    features = pd.DataFrame(
        {
            "ret1": ret1,
            "ret3": close.pct_change(3),
            "ret5": close.pct_change(5),
            "ret10": close.pct_change(10),
            "ret20": close.pct_change(20),
            "ret_lb": close.pct_change(int(lookback)),
            "ret1_z": ret1 / (vol_10.replace(0, np.nan) + 1e-12),
            "vol_10": vol_10,
            "vol_20": vol_20,
            "vol_ratio": vol_5 / (vol_10.replace(0, np.nan) + 1e-12),
            "vol_pct": _rolling_pct_rank(vol_10, int(lookback)),
            "ma5_dev": close / ma5.replace(0, np.nan) - 1.0,
            "ma20_dev": close / ma20.replace(0, np.nan) - 1.0,
            "ma_cross": ma5 / ma20.replace(0, np.nan) - 1.0,
            "bar_ret": close / opn.replace(0, np.nan) - 1.0,
            "bar_range": (high - low) / close.replace(0, np.nan),
            "close_loc": (close - low) / hl,
            "gap": opn / close.shift(1).replace(0, np.nan) - 1.0,
            "hhv_pos20": (close - llv20) / rng20,
            "volume_ratio": volume_ratio,
            "volume_ratio20": volume_ratio20,
            "slot_1030": (hhmm == "1030").astype(float),
            "slot_1130": (hhmm == "1130").astype(float),
            "slot_1400": (hhmm == "1400").astype(float),
            "slot_1500": (hhmm == "1500").astype(float),
        },
        index=df.index,
    )
    features = features.replace([np.inf, -np.inf], np.nan)
    features = features.dropna(how="all", axis=1).fillna(0)
    return features


def get_labels(close: pd.Series, threshold: float) -> pd.Series:
    close = close.astype(float)
    fwd = close.shift(-1) / close.replace(0, np.nan) - 1.0
    lab = pd.Series(np.nan, index=close.index, dtype=float)
    ok = fwd.notna()
    lab.loc[ok] = (fwd.loc[ok] > float(threshold)).astype(float)
    return lab


def walk_forward_p_up(
    X: np.ndarray,
    y: np.ndarray,
    train_window: int,
    train_min: int,
    xgb_preset: dict,
    walk_every: int = 1,
) -> np.ndarray:
    n = len(X)
    p_up = np.full(n, np.nan, dtype=np.float64)
    last_p = np.nan
    n_est = int(xgb_preset["n_estimators"])
    xgb_params = {
        "max_depth": int(xgb_preset["max_depth"]),
        "eta": float(xgb_preset["learning_rate"]),
        "subsample": float(xgb_preset["subsample"]),
        "colsample_bytree": float(xgb_preset["colsample_bytree"]),
        "min_child_weight": float(xgb_preset["min_child_weight"]),
        "objective": "binary:logistic",
        "eval_metric": "logloss",
        "nthread": 1,
        "verbosity": 0,
    }
    step = max(1, int(walk_every))
    for i in range(n):
        if step > 1 and (i % step) != 0 and last_p == last_p:
            p_up[i] = last_p
            continue
        win_start = max(0, i - int(train_window) + 1)
        y_win = y[win_start:i]
        valid = np.isfinite(y_win)
        if int(valid.sum()) < int(train_min):
            continue
        X_tr = X[win_start:i][valid]
        y_tr = y_win[valid].astype(np.int32)
        if y_tr.min() == y_tr.max():
            last_p = 1.0 if int(y_tr[0]) == 1 else 0.0
            p_up[i] = last_p
            continue
        pos_count = int((y_tr == 1).sum())
        neg_count = int((y_tr == 0).sum())
        spw = (neg_count / max(pos_count, 1)) if pos_count > 0 else 1.0
        spw = float(min(max(spw, 1.0), 20.0))
        params = dict(xgb_params)
        params["scale_pos_weight"] = spw
        dtrain = xgb.DMatrix(X_tr, label=y_tr)
        dpred = xgb.DMatrix(X[i : i + 1])
        booster = xgb.train(params, dtrain, num_boost_round=n_est, verbose_eval=False)
        last_p = float(booster.predict(dpred)[0])
        p_up[i] = last_p
    return p_up


def in_sample_p_up(X: np.ndarray, y: np.ndarray, xgb_preset: dict, train_min: int) -> np.ndarray:
    '''整段模型预测概率（同一段训练+预测），仅供快速预筛，非真实 walk-forward。'''
    n = len(X)
    valid = np.isfinite(y)
    if int(valid.sum()) < int(train_min) * 2:
        return np.full(n, np.nan, dtype=np.float64)
    X_tr = X[valid]
    y_tr = y[valid].astype(np.int32)
    params = {
        "max_depth": int(xgb_preset["max_depth"]),
        "eta": float(xgb_preset["learning_rate"]),
        "subsample": float(xgb_preset["subsample"]),
        "colsample_bytree": float(xgb_preset["colsample_bytree"]),
        "min_child_weight": float(xgb_preset["min_child_weight"]),
        "objective": "binary:logistic",
        "eval_metric": "logloss",
        "nthread": 1,
        "verbosity": 0,
    }
    pos_count = int((y_tr == 1).sum())
    neg_count = int((y_tr == 0).sum())
    spw = (neg_count / max(pos_count, 1)) if pos_count > 0 else 1.0
    params["scale_pos_weight"] = float(min(max(spw, 1.0), 20.0))
    dtrain = xgb.QuantileDMatrix(X_tr, label=y_tr)
    booster = xgb.train(params, dtrain, num_boost_round=int(xgb_preset["n_estimators"]), verbose_eval=False)
    return booster.predict(xgb.DMatrix(X)).astype(np.float64)


def backtest_v5(p_up: np.ndarray, close: np.ndarray, ymd: np.ndarray, min_proba: float):
    n = len(close)
    cash = float(INITIAL_CASH)
    pos = 0
    bought_ymd = -1
    sell_done_ymd = -1
    scheduled = 0
    n_trades = 0
    n_override = 0
    eq = np.empty(n, dtype=np.float64)

    for i in range(n):
        px = float(close[i])
        day = int(ymd[i])
        if p_up[i] == p_up[i]:
            pred = 1 if float(p_up[i]) >= float(min_proba) else 0
        else:
            pred = 0
        if scheduled == 0 and pred == 1:
            effective = 1
            n_override += 1
        else:
            effective = scheduled

        avail = pos if (bought_ymd < 0 or day > bought_ymd) else 0
        if pos > 0 and effective == 0:
            if sell_done_ymd != day:
                sell_vol = (avail // 100) * 100
                if sell_vol >= 100 and px > 0:
                    cash += sell_vol * px * (1.0 - FEE_RATE)
                    pos -= sell_vol
                    n_trades += 1
                    sell_done_ymd = day
                    if pos <= 0:
                        pos = 0
                        bought_ymd = -1
        elif effective == 1 and pos < 100 and px > 0:
            if sell_done_ymd == day:
                pass
            else:
                budget = max(0.0, cash - BUY_CASH_RESERVE_YUAN)
                vol = int(budget / px / 100.0) * 100
                cost = vol * px * (1.0 + FEE_RATE)
                if vol >= 100 and cost <= cash + 1e-9:
                    cash -= cost
                    pos += vol
                    bought_ymd = day
                    n_trades += 1

        scheduled = pred
        eq[i] = cash + pos * px

    if pos > 0:
        cash += pos * float(close[-1]) * (1.0 - FEE_RATE)
        eq[-1] = cash
        n_trades += 1
    return eq, n_trades, cash, n_override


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
    score = 100.0 * cagr - 55.0 * max_dd + 2.0 * sharpe - 0.02 * max(0, n_trades - 200)
    if n_trades < 20:
        score -= 15.0
    if n_trades > 900:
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


def buy_hold_stats(close: np.ndarray):
    px0 = float(close[0])
    if px0 <= 0:
        return summarize(np.array([INITIAL_CASH, INITIAL_CASH]), 0, INITIAL_CASH)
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


def eval_from_p_up(p_up, close, ymd, min_proba, train_mask, valid_mask):
    eq, n_trades, final_cash, n_override = backtest_v5(p_up, close, ymd, min_proba)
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
        "n_override": int(n_override),
        "final_full": st_full["final"],
    }


def run_expensive(X, y, close, ymd, train_mask, valid_mask, spec, walk_every, probas):
    train_window = max(int(spec["train_window"]), int(spec["train_min_bars"]) + int(spec["lookback"]) + 5)
    p_up = walk_forward_p_up(
        X,
        y,
        train_window,
        int(spec["train_min_bars"]),
        XGB_PRESETS[spec["xgb_preset"]],
        walk_every=walk_every,
    )
    rows = []
    for proba in probas:
        row = dict(spec)
        row["train_window_used"] = int(train_window)
        row["long_signal_min_proba"] = float(proba)
        row.update(eval_from_p_up(p_up, close, ymd, float(proba), train_mask, valid_mask))
        rows.append(row)
    return rows, p_up


def _grid(mode: str):
    if mode == "quick":
        return {
            "lookbacks": [60],
            "labels": [0.0, 0.0008],
            "train_mins": [50],
            "train_windows": [150],
            "presets": ["v5", "shallow"],
            "probas": [0.40, 0.45, 0.50, 0.55],
            "walk_every": 8,
            "refine_top": 3,
            "refine_walk_every": 1,
        }
    if mode == "full":
        return {
            "lookbacks": [40, 60, 80],
            "labels": [0.0, 0.0005, 0.0008, 0.0012],
            "train_mins": [50],
            "train_windows": [150, 250, 400],
            "presets": ["v5", "shallow", "deep"],
            "probas": [0.38, 0.42, 0.45, 0.50, 0.55],
            "walk_every": 8,
            "refine_top": 6,
            "refine_walk_every": 2,
        }
    return {
        "lookbacks": [40, 60, 80],
        "labels": [0.0, 0.0008, 0.0012],
        "train_mins": [50],
        "train_windows": [150, 250],
        "presets": ["v5", "shallow"],
        "probas": [0.40, 0.45, 0.50, 0.55],
        "walk_every": 8,
        "refine_top": 4,
        "refine_walk_every": 1,
    }


def _expensive_specs(cfg):
    specs = []
    for lb, lab, tmin, tw, preset in itertools.product(
        cfg["lookbacks"],
        cfg["labels"],
        cfg["train_mins"],
        cfg["train_windows"],
        cfg["presets"],
    ):
        specs.append(
            {
                "lookback": int(lb),
                "label_min_return": float(lab),
                "train_min_bars": int(tmin),
                "train_window": int(tw),
                "xgb_preset": str(preset),
            }
        )
    return specs


def _print_row(i, r, tag=""):
    print(
        "%2d%s lb=%d lab=%.4f win=%d preset=%-7s p=%.2f | "
        "blend=%.2f full_cagr=%.2f%% full_dd=%.1f%% valid_cagr=%.2f%% valid_dd=%.1f%% "
        "trades=%d final=%.0f ovr=%d"
        % (
            i,
            tag,
            r["lookback"],
            r["label_min_return"],
            r.get("train_window_used", r["train_window"]),
            r["xgb_preset"],
            r["long_signal_min_proba"],
            r["score_blend"],
            100 * r["cagr_full"],
            100 * r["max_dd_full"],
            100 * r["cagr_valid"],
            100 * r["max_dd_valid"],
            r["n_trades_full"],
            r["final_full"],
            r.get("n_override", 0),
        )
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="15994960m.csv", help="60m CSV 或同花顺小时线 xlsx")
    ap.add_argument("--code", default="159949", help="标的代码（写入 JSON 说明，不影响计算）")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--jobs", type=int, default=1)
    ap.add_argument("--split-date", default="2023-01-01", help="训练/验证分界；数据晚于该日期时用 --auto-split 按比例")
    ap.add_argument("--auto-split", type=float, default=0.0, help="按比例划分验证段起点（如 0.7=前70%%训练），>0 时覆盖 --split-date")
    ap.add_argument("--no-refine", action="store_true")
    ap.add_argument("--no-prescreen", action="store_true")
    ap.add_argument("--prescreen-keep", type=int, default=8, help="预筛保留的昂贵组合数")
    ap.add_argument("--probas", default="", help="覆盖阈值网格，如 0.4,0.45,0.5")
    ap.add_argument("--out-json", default="", help="默认按 code 生成 <code>_xgb60m_v5_optimize_result.json")
    args = ap.parse_args()
    if not args.out_json:
        args.out_json = "%s_xgb60m_v5_optimize_result.json" % str(args.code).split(".")[0]

    mode = "full" if args.full else ("quick" if args.quick else "default")
    cfg = _grid(mode)
    if args.probas:
        cfg["probas"] = [float(x) for x in args.probas.split(",") if x.strip()]
    root = os.path.dirname(os.path.abspath(__file__))
    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(root, args.csv)
    df = load_60m_csv(csv_path)
    close = df["close"].to_numpy(dtype=np.float64)
    ymd = df["time"].dt.strftime("%Y%m%d").astype(int).to_numpy()
    times = df["time"]
    split_date = pd.Timestamp(args.split_date)
    if float(args.auto_split) > 0:
        n = len(df)
        cut = int(n * float(args.auto_split))
        cut = max(1, min(cut, n - 1))
        split_date = times.iloc[cut]
    train_mask = (times < split_date).to_numpy()
    valid_mask = (times >= split_date).to_numpy()

    print(
        "CSV: %s  code=%s  bars=%d  %s ~ %s  mode=%s"
        % (csv_path, args.code, len(df), times.iloc[0], times.iloc[-1], mode)
    )
    print("验证段起点: %s  train=%d  valid=%d" % (split_date, int(train_mask.sum()), int(valid_mask.sum())))
    bh = buy_hold_stats(close)
    print(
        "买入持有: cagr=%.2f%% max_dd=%.1f%% final=%.0f"
        % (100 * bh["cagr"], 100 * bh["max_dd"], bh["final"])
    )

    feat_cache = {}
    label_cache = {}
    for lb in cfg["lookbacks"]:
        t0 = time.time()
        feat_cache[lb] = build_features_v5(df, lb).to_numpy(dtype=np.float32)
        print("特征 lookback=%d  cols=%d  %.1fs" % (lb, feat_cache[lb].shape[1], time.time() - t0))
    for lab in cfg["labels"]:
        label_cache[lab] = get_labels(df["close"], lab).to_numpy(dtype=np.float64)

    specs = _expensive_specs(cfg)
    print(
        "昂贵组合 %d × 阈值 %d = %d 组回测；walk_every=%d"
        % (len(specs), len(cfg["probas"]), len(specs) * len(cfg["probas"]), cfg["walk_every"])
    )

    # 快速预筛：整段模型预测概率（非 walk-forward）+ 中部阈值粗排，只留 Top-N 昂贵组合
    if not args.no_prescreen and len(specs) > args.prescreen_keep:
        t_ps = time.time()
        mid_p = cfg["probas"][len(cfg["probas"]) // 2]
        ps_rows = []
        for spec in specs:
            X = feat_cache[spec["lookback"]]
            y = label_cache[spec["label_min_return"]]
            p_is = in_sample_p_up(X, y, XGB_PRESETS[spec["xgb_preset"]], int(spec["train_min_bars"]))
            row = dict(spec)
            row.update(eval_from_p_up(p_is, close, ymd, mid_p, train_mask, valid_mask))
            ps_rows.append(row)
        ps_rows.sort(key=lambda x: x["score_blend"], reverse=True)
        keep = args.prescreen_keep
        must_keep = [
            (60, 0.0008, 50, 150, "v5"),
            (60, 0.0, 50, 150, "v5"),
        ]
        kept = ps_rows[:keep]
        for base_key in must_keep:
            if not any(
                (r["lookback"], r["label_min_return"], r["train_min_bars"], r["train_window"], r["xgb_preset"]) == base_key
                for r in kept
            ):
                for r in ps_rows:
                    if (r["lookback"], r["label_min_return"], r["train_min_bars"], r["train_window"], r["xgb_preset"]) == base_key:
                        kept.append(r)
                        break
        specs = [
            {
                "lookback": r["lookback"],
                "label_min_return": r["label_min_return"],
                "train_min_bars": r["train_min_bars"],
                "train_window": r["train_window"],
                "xgb_preset": r["xgb_preset"],
            }
            for r in kept
        ]
        print(
            "预筛 %.1fs：%d → %d 个昂贵组合"
            % (time.time() - t_ps, len(ps_rows), len(specs))
        )

    def _one(spec):
        X = feat_cache[spec["lookback"]]
        y = label_cache[spec["label_min_return"]]
        return run_expensive(
            X, y, close, ymd, train_mask, valid_mask, spec, cfg["walk_every"], cfg["probas"]
        )[0]

    t_search = time.time()
    results = []
    n_jobs = int(args.jobs)
    if n_jobs != 1 and HAS_JOBLIB:
        chunks = Parallel(n_jobs=n_jobs, backend="loky")(delayed(_one)(s) for s in specs)
        for rows in chunks:
            results.extend(rows)
    else:
        for idx, spec in enumerate(specs, 1):
            t1 = time.time()
            rows = _one(spec)
            results.extend(rows)
            print(
                "  [%d/%d] lb=%d lab=%.4f win=%d preset=%s  %.1fs"
                % (
                    idx,
                    len(specs),
                    spec["lookback"],
                    spec["label_min_return"],
                    spec["train_window"],
                    spec["xgb_preset"],
                    time.time() - t1,
                )
            )
    print("初筛完成 %.1f min" % ((time.time() - t_search) / 60.0))

    # 基准：当前 v5 默认
    base_spec = {
        "lookback": V5_DEFAULT["lookback"],
        "label_min_return": V5_DEFAULT["label_min_return"],
        "train_min_bars": V5_DEFAULT["train_min_bars"],
        "train_window": V5_DEFAULT["train_window"],
        "xgb_preset": V5_DEFAULT["xgb_preset"],
    }
    if base_spec["lookback"] not in feat_cache:
        feat_cache[base_spec["lookback"]] = build_features_v5(df, base_spec["lookback"]).to_numpy(dtype=np.float32)
    if base_spec["label_min_return"] not in label_cache:
        label_cache[base_spec["label_min_return"]] = get_labels(
            df["close"], base_spec["label_min_return"]
        ).to_numpy(dtype=np.float64)
    print("计算 v5 默认基准（walk_every=%d）…" % cfg["walk_every"])
    base_rows, _ = run_expensive(
        feat_cache[base_spec["lookback"]],
        label_cache[base_spec["label_min_return"]],
        close,
        ymd,
        train_mask,
        valid_mask,
        base_spec,
        cfg["walk_every"],
        [V5_DEFAULT["long_signal_min_proba"]],
    )
    baseline = base_rows[0]
    baseline["is_v5_default"] = True

    results.sort(key=lambda x: x["score_blend"], reverse=True)
    top_screen = results[: max(args.top, cfg["refine_top"])]

    refined = []
    if not args.no_refine and cfg["refine_top"] > 0:
        uniq = []
        seen = set()
        for r in results:
            key = (
                r["lookback"],
                r["label_min_return"],
                r["train_min_bars"],
                r["train_window"],
                r["xgb_preset"],
            )
            if key in seen:
                continue
            seen.add(key)
            uniq.append(r)
            if len(uniq) >= cfg["refine_top"]:
                break
        print("精炼 Top-%d 昂贵组合（每根重训 walk_every=%d）…" % (len(uniq), cfg["refine_walk_every"]))

        def _refine_one(r):
            spec = {
                "lookback": r["lookback"],
                "label_min_return": r["label_min_return"],
                "train_min_bars": r["train_min_bars"],
                "train_window": r["train_window"],
                "xgb_preset": r["xgb_preset"],
            }
            rows, _ = run_expensive(
                feat_cache[spec["lookback"]],
                label_cache[spec["label_min_return"]],
                close,
                ymd,
                train_mask,
                valid_mask,
                spec,
                cfg["refine_walk_every"],
                cfg["probas"],
            )
            for row in rows:
                row["refined"] = True
            return rows

        t_ref = time.time()
        if n_jobs != 1 and HAS_JOBLIB:
            chunks = Parallel(n_jobs=n_jobs, backend="loky")(delayed(_refine_one)(r) for r in uniq)
            for rows in chunks:
                refined.extend(rows)
        else:
            for idx, r in enumerate(uniq, 1):
                t1 = time.time()
                refined.extend(_refine_one(r))
                print("  refine %d/%d  %.1fs" % (idx, len(uniq), time.time() - t1))
        print("精炼完成 %.1f min" % ((time.time() - t_ref) / 60.0))
        refined.sort(key=lambda x: x["score_blend"], reverse=True)

    ranked = refined if refined else results
    ranked.sort(key=lambda x: x["score_blend"], reverse=True)
    top = ranked[: args.top]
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
        "walk_every_search": cfg["walk_every"],
        "prescreen": (not args.no_prescreen),
        "prescreen_note": "预筛用整段模型概率（非 walk-forward），仅粗排；Top 组合仍按 walk-forward 复核",
        "buy_hold": bh,
        "v5_default": baseline,
        "best": best,
        "top": top,
        "sell_day_no_buy": True,
        "n_candidates": len(results),
        "n_refined": len(refined),
        "xgb_presets": XGB_PRESETS,
        "suggested_v5_constants": None,
    }
    if best:
        preset = XGB_PRESETS[best["xgb_preset"]]
        payload["suggested_v5_constants"] = {
            "LOOKBACK": best["lookback"],
            "TRAIN_MIN_BARS": best["train_min_bars"],
            "LABEL_MIN_RETURN": best["label_min_return"],
            "LONG_SIGNAL_MIN_PROBA": best["long_signal_min_proba"],
            "XGB_PARAMS": {
                "max_depth": preset["max_depth"],
                "n_estimators": preset["n_estimators"],
                "learning_rate": preset["learning_rate"],
                "subsample": preset["subsample"],
                "colsample_bytree": preset["colsample_bytree"],
                "min_child_weight": preset["min_child_weight"],
                "random_state": 42,
                "use_label_encoder": False,
                "eval_metric": "logloss",
            },
            "note": "QMT 每次取数 count=max(TRAIN_MIN_BARS+LOOKBACK+5, %d)"
            % best.get("train_window_used", best["train_window"]),
        }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n=== v5 默认基准 ===")
    _print_row(0, baseline, tag="*")
    print("\n=== TOP %d (by score_blend%s) ===" % (len(top), " refined" if refined else ""))
    for i, r in enumerate(top[:10], 1):
        _print_row(i, r)
    print("已写入 %s" % out_path)
    if best:
        print("\n建议写入 v5 的常数：")
        print(json.dumps(payload["suggested_v5_constants"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
