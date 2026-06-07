# -*- coding: utf-8 -*-
"""
基于 build_xgb60m_opt_training_csv.py 生成的训练集，对 XGBoost159949策略_60m_优化版.py 搜参。

默认数据：stock_xgb_60m_opt_param_search.csv（含 trend_ok、y，RETURN_THRESHOLD=0 已固化在 y）。

搜索维度（与策略 43-47 行对应，不含 RETURN_THRESHOLD）：
  TRAIN_WINDOW_BARS、TRAIN_MIN_BARS、LONG_SIGNAL_MIN_PROBA、EXIT_SIGNAL_MAX_PROBA

标签与训练口径：RETURN_THRESHOLD 固定 0.0（与训练集一致）；走步时做多过滤优先用 CSV 的 trend_ok。

稀疏 walk-forward；支持 FAST_PROFILE 大幅加速。结果写入 JSON + 终端。

加速（设 FAST_PROFILE = True，默认开启）：
  - 小网格 PARAM_GRID_ULTRA（默认 16 组）
  - FAST_WALK_EVERY_N 加大走步间隔
  - 只用最近 SEARCH_RECENT_BARS 根 K（全样本可设 None）
  - 搜参阶段用 SEARCH_XGB_PARAMS（更少树）
  - joblib 并行评估各组合（pip install joblib）
  - 结束后对 Top-K 组用满配 XGB + 更密走步在全样本上复核（可关 REFINE_TOP_K=0）
"""
import inspect
import itertools
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

try:
    import xgboost as xgb
except ImportError:
    print("请先安装: pip install xgboost pandas numpy")
    sys.exit(1)

try:
    from joblib import Parallel, delayed

    HAS_JOBLIB = True
except ImportError:
    HAS_JOBLIB = False

_HERE = os.path.dirname(os.path.abspath(__file__))
FEATURES_CSV_SEARCH = os.path.join(_HERE, "stock_xgb_60m_opt_param_search.csv")
FEATURES_CSV_LEGACY = os.path.join(_HERE, "stock_xgb_60m_opt_features.csv")
META_JSON = os.path.join(_HERE, "stock_xgb_60m_opt_param_search_meta.json")
RAW_OHLCV_CSV = os.path.join(_HERE, "15994960m.csv")
OUTPUT_JSON = os.path.join(_HERE, "xgb_60m_opt_param_search_best.json")

# 与优化版 build_features 输出列一致（训练集 CSV 中的特征列）
OPT_FEATURE_COLS = [
    "ret1",
    "ret2",
    "ret3",
    "ret5",
    "ret8",
    "ret13",
    "ret21",
    "bias5",
    "bias10",
    "bias20",
    "bias30",
    "ma5_ma20",
    "ma10_ma30",
    "vol5",
    "vol10",
    "vol20",
    "vol_ratio",
    "body_pct",
    "range_pct",
    "upper_shadow",
    "lower_shadow",
    "close_to_high",
    "close_to_low",
    "breakout20",
    "breakdown20",
    "volume_ratio5",
    "volume_ratio20",
    "macd",
    "macd_signal",
    "macd_hist",
    "trend_strength",
    "rsi_like",
]

# 与训练集 / 策略一致，不参与网格
RETURN_THRESHOLD_FIXED = 0.0

XGB_PARAMS = {
    "max_depth": 4,
    "n_estimators": 120,
    "learning_rate": 0.05,
    "subsample": 0.85,
    "colsample_bytree": 0.85,
    "min_child_weight": 4,
    "reg_lambda": 1.5,
    "random_state": 42,
    "eval_metric": "logloss",
}

# 搜参阶段轻量模型（与满配排序通常接近，快很多）
SEARCH_XGB_PARAMS = {
    "max_depth": 3,
    "n_estimators": 40,
    "learning_rate": 0.1,
    "subsample": 0.85,
    "colsample_bytree": 0.85,
    "min_child_weight": 4,
    "reg_lambda": 1.5,
    "random_state": 42,
    "eval_metric": "logloss",
}

# True：默认走「极速」配置；False：走下面 QUICK_MODE + PARAM_GRID_QUICK/WIDE + 全样本 + 满配 XGB
FAST_PROFILE = True
# 极速专用：网格小、走步大、可选只取尾部样本
PARAM_GRID_ULTRA = {
    "train_window_bars": [450, 600],
    "train_min_bars": [110, 130],
    "long_signal_min_proba": [0.54, 0.58],
    "exit_signal_max_proba": [0.40, 0.44],
}
FAST_WALK_EVERY_N = 12
SEARCH_RECENT_BARS = 1800
REFINE_TOP_K = 5
REFINE_WALK_EVERY_N = 5
REFINE_USE_FULL_DF = True
N_JOBS = -1

QUICK_MODE = True
WALK_EVERY_N = 5
MIN_HISTORY_FLOOR = 180
TREND_FILTER_ENABLED = True

PARAM_GRID_QUICK = {
    "train_window_bars": [400, 500, 700],
    "train_min_bars": [100, 120, 140],
    "long_signal_min_proba": [0.52, 0.56, 0.60],
    "exit_signal_max_proba": [0.38, 0.42, 0.46],
}

PARAM_GRID_WIDE = {
    "train_window_bars": [350, 500, 650, 800, 1000],
    "train_min_bars": [80, 100, 120, 150],
    "long_signal_min_proba": [0.50, 0.54, 0.56, 0.58, 0.62],
    "exit_signal_max_proba": [0.36, 0.40, 0.42, 0.45, 0.48],
}

RAW_COLS = ["open", "high", "low", "close", "volume"]


def _safe_div(a, b):
    return a / (b.replace(0, np.nan) + 1e-8)


def _xgb_fit_params(base_dict):
    kw = dict(base_dict)
    try:
        sig = inspect.signature(xgb.XGBClassifier.__init__)
        if "use_label_encoder" not in sig.parameters:
            kw.pop("use_label_encoder", None)
        else:
            kw.setdefault("use_label_encoder", False)
    except (TypeError, ValueError):
        kw.setdefault("use_label_encoder", False)
    return kw


def read_raw_ohlcv(path):
    df = pd.read_csv(path, encoding="utf-8-sig")
    if "time" in df.columns:
        df["date"] = pd.to_datetime(df["time"])
    elif "datetime" in df.columns:
        df["date"] = pd.to_datetime(df["datetime"])
    elif "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
    else:
        df["date"] = pd.to_datetime(df.iloc[:, 0])
    df = df.sort_values("date").reset_index(drop=True)
    for col in ("open", "high", "low", "close"):
        if col not in df.columns:
            raise ValueError("CSV 缺少列: %s" % col)
    if "volume" not in df.columns:
        df["volume"] = 1.0
    return df


def build_features(df_ohlcv):
    x = df_ohlcv.copy()
    open_ = x["open"].astype(float)
    high = x["high"].astype(float)
    low = x["low"].astype(float)
    close = x["close"].astype(float)
    volume = x["volume"].astype(float).replace(0, np.nan)
    ret = close.pct_change()
    rng = (high - low).replace(0, np.nan)

    ma5 = close.rolling(5).mean()
    ma10 = close.rolling(10).mean()
    ma20 = close.rolling(20).mean()
    ma30 = close.rolling(30).mean()
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    macd_signal = macd.ewm(span=9, adjust=False).mean()

    feat = pd.DataFrame(index=x.index)
    feat["ret1"] = close.pct_change(1)
    feat["ret2"] = close.pct_change(2)
    feat["ret3"] = close.pct_change(3)
    feat["ret5"] = close.pct_change(5)
    feat["ret8"] = close.pct_change(8)
    feat["ret13"] = close.pct_change(13)
    feat["ret21"] = close.pct_change(21)
    feat["bias5"] = _safe_div(close - ma5, ma5)
    feat["bias10"] = _safe_div(close - ma10, ma10)
    feat["bias20"] = _safe_div(close - ma20, ma20)
    feat["bias30"] = _safe_div(close - ma30, ma30)
    feat["ma5_ma20"] = _safe_div(ma5 - ma20, ma20)
    feat["ma10_ma30"] = _safe_div(ma10 - ma30, ma30)
    feat["vol5"] = ret.rolling(5).std()
    feat["vol10"] = ret.rolling(10).std()
    feat["vol20"] = ret.rolling(20).std()
    feat["vol_ratio"] = _safe_div(feat["vol5"], feat["vol20"])
    feat["body_pct"] = _safe_div(close - open_, open_)
    feat["range_pct"] = _safe_div(high - low, close)
    feat["upper_shadow"] = _safe_div(high - np.maximum(open_, close), rng)
    feat["lower_shadow"] = _safe_div(np.minimum(open_, close) - low, rng)
    feat["close_to_high"] = _safe_div(high - close, rng)
    feat["close_to_low"] = _safe_div(close - low, rng)
    feat["breakout20"] = _safe_div(close - high.rolling(20).max().shift(1), close)
    feat["breakdown20"] = _safe_div(close - low.rolling(20).min().shift(1), close)
    feat["volume_ratio5"] = _safe_div(volume, volume.rolling(5).mean())
    feat["volume_ratio20"] = _safe_div(volume, volume.rolling(20).mean())
    feat["macd"] = macd
    feat["macd_signal"] = macd_signal
    feat["macd_hist"] = macd - macd_signal
    feat["trend_strength"] = close.rolling(10).mean().pct_change(5)
    feat["rsi_like"] = 100.0 - 100.0 / (
        1.0
        + _safe_div(
            ret.clip(lower=0).rolling(14).mean(),
            (-ret.clip(upper=0)).rolling(14).mean(),
        )
    )
    feat = feat.replace([np.inf, -np.inf], np.nan).dropna(how="all", axis=1).fillna(0.0)
    return feat


def read_features_csv(path):
    df = pd.read_csv(path, encoding="utf-8-sig")
    if "date" not in df.columns:
        raise ValueError("训练集缺少 date 列: %s" % path)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    return df


def _load_feature_columns():
    if os.path.isfile(META_JSON):
        try:
            with open(META_JSON, "r", encoding="utf-8") as f:
                meta = json.load(f)
            cols = meta.get("feature_columns_for_xgb")
            if cols and isinstance(cols, list):
                return cols
        except Exception:
            pass
    return list(OPT_FEATURE_COLS)


def prepare_base_dataframe():
    if os.path.isfile(FEATURES_CSV_SEARCH):
        path = FEATURES_CSV_SEARCH
        df = read_features_csv(path)
        source = {"mode": "param_search_csv", "path": os.path.abspath(path), "rows": len(df)}
        return df, source
    if os.path.isfile(FEATURES_CSV_LEGACY):
        path = FEATURES_CSV_LEGACY
        df = read_features_csv(path)
        source = {"mode": "features_csv_legacy", "path": os.path.abspath(path), "rows": len(df)}
        return df, source

    raw = read_raw_ohlcv(RAW_OHLCV_CSV)
    feat = build_features(raw)
    df = raw[[c for c in ("date", "open", "high", "low", "close", "volume") if c in raw.columns]].copy()
    for col in feat.columns:
        df[col] = feat[col].values
    source = {"mode": "raw_ohlcv", "path": os.path.abspath(RAW_OHLCV_CSV), "rows": len(df)}
    return df, source


def build_label_series(close_s, threshold):
    fwd = close_s.shift(-1) / close_s - 1.0
    return pd.Series(np.where(fwd.notna(), (fwd > threshold).astype(int), np.nan), index=close_s.index)


def apply_signal_filters(row, p_up, prev_signal, long_proba, exit_proba, trend_filter_enabled):
    trend_ok = True
    if trend_filter_enabled:
        if "trend_ok" in row.index and pd.notna(row["trend_ok"]):
            trend_ok = bool(int(row["trend_ok"]))
        else:
            ma20 = row.get("ma20_raw", np.nan)
            ma30 = row.get("ma30_raw", np.nan)
            last_close = row["close"]
            trend_ok = np.isfinite(ma20) and np.isfinite(ma30) and (last_close >= ma20) and (ma20 >= ma30 * 0.997)

    if p_up >= long_proba and trend_ok:
        return 1
    if p_up <= exit_proba:
        return 0
    return int(prev_signal)


def calc_drawdown(equity_curve):
    if len(equity_curve) == 0:
        return 0.0
    peak = np.maximum.accumulate(equity_curve)
    dd = equity_curve / np.where(peak == 0, 1.0, peak) - 1.0
    return float(dd.min())


def evaluate_combo(df, params, xgb_kw, feat_cols, ret_th_fixed, walk_every_n):
    close_s = df["close"].astype(float)
    y_all = build_label_series(close_s, ret_th_fixed)
    use_cols = [c for c in feat_cols if c in df.columns]
    if len(use_cols) < 10:
        return None

    n = len(df)
    start = max(
        MIN_HISTORY_FLOOR,
        params["train_window_bars"],
        params["train_min_bars"] + 30,
    )
    if start >= n - 1:
        return None

    prev_signal = 0
    y_true = []
    y_pred = []
    bar_returns = []
    trade_count = 0
    we = max(int(walk_every_n), 1)

    for i in range(start, n - 1, we):
        left = max(0, i + 1 - params["train_window_bars"])
        sub = df.iloc[left : i + 1].copy()
        labels_sub = y_all.iloc[left : i + 1]
        features_all = sub[use_cols]
        train_mask = labels_sub.notna()
        features_train = features_all.loc[train_mask]
        labels_train = labels_sub.loc[train_mask].astype(int)

        if len(features_train) < params["train_min_bars"]:
            continue

        x_fit = features_train.iloc[:-1]
        y_fit = labels_train.iloc[:-1]
        if len(y_fit) < params["train_min_bars"] or y_fit.nunique() < 2:
            continue

        pos_count = int((y_fit == 1).sum())
        neg_count = int((y_fit == 0).sum())
        spw = (neg_count / max(pos_count, 1)) if pos_count > 0 else 1.0
        spw = float(min(max(spw, 0.5), 10.0))
        fit_kw = dict(xgb_kw)
        fit_kw["scale_pos_weight"] = spw

        clf = xgb.XGBClassifier(**fit_kw)
        clf.fit(x_fit.values, y_fit.values, verbose=False)

        last_feat = features_all.iloc[-1:].values
        prob = clf.predict_proba(last_feat)[0]
        cls_list = list(clf.classes_)
        p_up = float(prob[cls_list.index(1)]) if 1 in cls_list else float(prob[-1])
        signal = apply_signal_filters(
            sub.iloc[-1],
            p_up,
            prev_signal,
            params["long_signal_min_proba"],
            params["exit_signal_max_proba"],
            TREND_FILTER_ENABLED,
        )

        if signal != prev_signal:
            trade_count += 1
        prev_signal = signal

        actual_ret = float(close_s.iloc[i + 1] / close_s.iloc[i] - 1.0)
        actual_y = 1 if actual_ret > ret_th_fixed else 0
        y_true.append(actual_y)
        y_pred.append(signal)
        bar_returns.append(signal * actual_ret)

    if len(y_true) < 20:
        return None

    y_true = np.array(y_true, dtype=int)
    y_pred = np.array(y_pred, dtype=int)
    bar_returns = np.array(bar_returns, dtype=float)
    equity = np.cumprod(1.0 + bar_returns)

    tp = int(((y_pred == 1) & (y_true == 1)).sum())
    fp = int(((y_pred == 1) & (y_true == 0)).sum())
    fn = int(((y_pred == 0) & (y_true == 1)).sum())
    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)
    f1 = 2 * prec * rec / max(prec + rec, 1e-12)
    acc = float((y_true == y_pred).mean())

    total_return = float(equity[-1] - 1.0)
    max_dd = abs(calc_drawdown(equity))
    avg_ret = float(bar_returns.mean())
    std_ret = float(bar_returns.std())
    sharpe_like = avg_ret / (std_ret + 1e-12) * np.sqrt(252.0 * 4.0 / max(we, 1))
    hold_ratio = float(y_pred.mean())
    score = total_return - 0.8 * max_dd + 0.05 * sharpe_like

    return {
        "n": int(len(y_true)),
        "accuracy": acc,
        "f1_up": float(f1),
        "precision_up": float(prec),
        "recall_up": float(rec),
        "trade_count": int(trade_count),
        "hold_ratio": hold_ratio,
        "total_return": total_return,
        "max_drawdown": max_dd,
        "sharpe_like": float(sharpe_like),
        "score": float(score),
    }


def _json_sanitize(obj):
    if isinstance(obj, dict):
        return {str(k): _json_sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_sanitize(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    return obj


def _run_single_combo(args):
    """joblib 子进程入口（单参数便于 pickle）。"""
    df_sub, params, xgb_kw, feat_cols, ret_th, walk_n = args
    m = evaluate_combo(df_sub, params, xgb_kw, feat_cols, ret_th, walk_n)
    return params, m


def main():
    df_full, source_meta = prepare_base_dataframe()
    feat_cols = _load_feature_columns()
    if "trend_ok" not in df_full.columns:
        df_full["ma20_raw"] = df_full["close"].astype(float).rolling(20).mean()
        df_full["ma30_raw"] = df_full["close"].astype(float).rolling(30).mean()

    if FAST_PROFILE:
        grid = PARAM_GRID_ULTRA
        walk_n = FAST_WALK_EVERY_N
        xgb_search_kw = _xgb_fit_params(SEARCH_XGB_PARAMS)
        if SEARCH_RECENT_BARS and len(df_full) > SEARCH_RECENT_BARS:
            df_work = df_full.iloc[-int(SEARCH_RECENT_BARS) :].copy().reset_index(drop=True)
            recent_note = "最近%d根" % SEARCH_RECENT_BARS
        else:
            df_work = df_full
            recent_note = "全样本"
        profile_note = "FAST_PROFILE"
    else:
        grid = PARAM_GRID_QUICK if QUICK_MODE else PARAM_GRID_WIDE
        walk_n = WALK_EVERY_N
        xgb_search_kw = _xgb_fit_params(XGB_PARAMS)
        df_work = df_full
        recent_note = "全样本"
        profile_note = "FULL_QUICK" if QUICK_MODE else "FULL_WIDE"

    keys = list(grid.keys())
    combos = list(itertools.product(*[grid[k] for k in keys]))
    param_dicts = [dict(zip(keys, vals)) for vals in combos]

    print("数据来源: %s" % source_meta["path"])
    print(
        "FAST_PROFILE=%s  profile=%s  rows_work=%d/%d  walk_every_n=%d  RETURN_THRESHOLD=%s  特征维=%d"
        % (
            FAST_PROFILE,
            profile_note,
            len(df_work),
            len(df_full),
            walk_n,
            RETURN_THRESHOLD_FIXED,
            len(feat_cols),
        )
    )
    print("样本说明: %s  joblib=%s  N_JOBS=%s" % (recent_note, HAS_JOBLIB, N_JOBS))
    print("搜参 XGB: %s" % ("SEARCH_XGB_PARAMS(轻量)" if FAST_PROFILE else "XGB_PARAMS(满配)"))
    print("参数组合数=%d" % len(param_dicts))

    tasks = [
        (df_work, p, xgb_search_kw, feat_cols, RETURN_THRESHOLD_FIXED, walk_n) for p in param_dicts
    ]
    if HAS_JOBLIB and N_JOBS != 1:
        results = Parallel(n_jobs=N_JOBS, backend="loky")(delayed(_run_single_combo)(t) for t in tasks)
    else:
        results = [_run_single_combo(t) for t in tasks]

    rows = []
    for params, metrics in results:
        if metrics is None:
            continue
        row = dict(params)
        row.update(metrics)
        rows.append(row)
        print(
            "done window=%d train_min=%d long=%.2f exit=%.2f score=%.4f ret=%.4f dd=%.4f"
            % (
                params["train_window_bars"],
                params["train_min_bars"],
                params["long_signal_min_proba"],
                params["exit_signal_max_proba"],
                metrics["score"],
                metrics["total_return"],
                metrics["max_drawdown"],
            )
        )

    if not rows:
        print("无有效结果，请检查数据长度和参数范围。")
        sys.exit(1)

    out = pd.DataFrame(rows).sort_values(
        ["score", "total_return", "sharpe_like", "accuracy"],
        ascending=[False, False, False, False],
    )
    best = out.iloc[0].to_dict()
    refine_rows = []

    if FAST_PROFILE and REFINE_TOP_K > 0:
        df_ref = df_full if REFINE_USE_FULL_DF else df_work
        xgb_full = _xgb_fit_params(XGB_PARAMS)
        seen = set()
        print(
            "\n--- 复核 Top-%d（满配 XGB，walk=%d，%s）---"
            % (REFINE_TOP_K, REFINE_WALK_EVERY_N, "全样本" if REFINE_USE_FULL_DF else "同窗口")
        )
        for _, r in out.iterrows():
            key = (
                int(r["train_window_bars"]),
                int(r["train_min_bars"]),
                float(r["long_signal_min_proba"]),
                float(r["exit_signal_max_proba"]),
            )
            if key in seen:
                continue
            seen.add(key)
            rp = {
                "train_window_bars": key[0],
                "train_min_bars": key[1],
                "long_signal_min_proba": key[2],
                "exit_signal_max_proba": key[3],
            }
            m = evaluate_combo(df_ref, rp, xgb_full, feat_cols, RETURN_THRESHOLD_FIXED, REFINE_WALK_EVERY_N)
            if m:
                rr = dict(rp)
                rr.update(m)
                rr["phase"] = "refine_full_xgb"
                refine_rows.append(rr)
                print(
                    "refine window=%d train_min=%d long=%.2f exit=%.2f score=%.4f"
                    % (key[0], key[1], key[2], key[3], m["score"])
                )
            if len(refine_rows) >= REFINE_TOP_K:
                break
        if refine_rows:
            ref_df = pd.DataFrame(refine_rows).sort_values("score", ascending=False)
            best = ref_df.iloc[0].to_dict()
            print("\n复核后最优 score=%.6f" % best["score"])

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": source_meta,
        "fast_profile": FAST_PROFILE,
        "quick_mode": QUICK_MODE,
        "walk_every_n_used": walk_n,
        "search_recent_bars": SEARCH_RECENT_BARS if FAST_PROFILE else None,
        "refine_top_k": REFINE_TOP_K if FAST_PROFILE else 0,
        "refine_rows": _json_sanitize(refine_rows) if refine_rows else [],
        "trend_filter_enabled": TREND_FILTER_ENABLED,
        "xgb_params_full": _json_sanitize(XGB_PARAMS),
        "search_xgb_params": _json_sanitize(SEARCH_XGB_PARAMS),
        "best": _json_sanitize(best),
        "top_20": _json_sanitize(out.head(20).to_dict(orient="records")),
        "return_threshold_fixed": RETURN_THRESHOLD_FIXED,
        "feature_columns_used": feat_cols,
        "strategy_snippet": {
            "TRAIN_WINDOW_BARS": int(best["train_window_bars"]),
            "TRAIN_MIN_BARS": int(best["train_min_bars"]),
            "RETURN_THRESHOLD": RETURN_THRESHOLD_FIXED,
            "LONG_SIGNAL_MIN_PROBA": float(best["long_signal_min_proba"]),
            "EXIT_SIGNAL_MAX_PROBA": float(best["exit_signal_max_proba"]),
        },
        "note": "FAST_PROFILE 时先轻量快搜再复核；设 FAST_PROFILE=False 可全网格慢搜。RETURN_THRESHOLD 固定 0。",
    }

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n========== 最优参数 ==========")
    print(out.head(10).to_string(index=False))
    print("\n建议回填到优化版策略：")
    print("TRAIN_WINDOW_BARS = %d" % int(best["train_window_bars"]))
    print("TRAIN_MIN_BARS = %d" % int(best["train_min_bars"]))
    print("RETURN_THRESHOLD = %s  # 固定，与训练集一致" % RETURN_THRESHOLD_FIXED)
    print("LONG_SIGNAL_MIN_PROBA = %s" % float(best["long_signal_min_proba"]))
    print("EXIT_SIGNAL_MAX_PROBA = %s" % float(best["exit_signal_max_proba"]))
    print("\n已写入 JSON: %s" % OUTPUT_JSON)


if __name__ == "__main__":
    main()
