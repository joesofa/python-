# -*- coding: utf-8 -*-
"""
优化版 XGBoost 60m 策略极速搜参脚本。

设计目标：
1. 明显快于 xgb_60m_opt_param_search.py
2. 先快速筛出一批可用参数，再决定是否用慢版精搜

提速手段：
1. 只使用最近 SEARCH_RECENT_BARS 根 K 线
2. WALK_EVERY_N 提高到 20
3. 搜参阶段使用轻量 XGBoost
4. 默认只搜索少量组合，优先搜阈值

用法：
  D:\\python策略\\Quantstrategy\\Scripts\\python.exe xgb_60m_opt_param_search_fast.py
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

_HERE = os.path.dirname(os.path.abspath(__file__))
FEATURES_CSV = os.path.join(_HERE, "stock_xgb_60m_opt_features.csv")
RAW_OHLCV_CSV = os.path.join(_HERE, "15994960m.csv")
OUTPUT_JSON = os.path.join(_HERE, "xgb_60m_opt_param_search_fast_best.json")

# 极速版：只看最近一段行情
SEARCH_RECENT_BARS = 1800
WALK_EVERY_N = 20
MIN_HISTORY_FLOOR = 180
TREND_FILTER_ENABLED = True
TOPN_TO_PRINT = 8

# 搜参阶段用轻量模型，先快筛
SEARCH_XGB_PARAMS = {
    "max_depth": 3,
    "n_estimators": 36,
    "learning_rate": 0.08,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "min_child_weight": 4,
    "reg_lambda": 1.0,
    "random_state": 42,
    "eval_metric": "logloss",
}

# 默认只搜 16 组，优先筛阈值
PARAM_GRID_FAST = {
    "train_window_bars": [500, 700],
    "train_min_bars": [120],
    "return_threshold": [0.0, 0.0005],
    "long_signal_min_proba": [0.56, 0.60],
    "exit_signal_max_proba": [0.42, 0.45],
}

DEFAULT_BASELINE = {
    "train_window_bars": 500,
    "train_min_bars": 120,
    "return_threshold": 0.0,
    "long_signal_min_proba": 0.56,
    "exit_signal_max_proba": 0.42,
}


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


def prepare_base_dataframe():
    if os.path.isfile(FEATURES_CSV):
        df = read_features_csv(FEATURES_CSV)
        source = {"mode": "features_csv", "path": os.path.abspath(FEATURES_CSV), "rows": len(df)}
    else:
        raw = read_raw_ohlcv(RAW_OHLCV_CSV)
        feat = build_features(raw)
        df = raw[[c for c in ("date", "open", "high", "low", "close", "volume") if c in raw.columns]].copy()
        for col in feat.columns:
            df[col] = feat[col].values
        source = {"mode": "raw_ohlcv", "path": os.path.abspath(RAW_OHLCV_CSV), "rows": len(df)}

    if len(df) > SEARCH_RECENT_BARS:
        df = df.iloc[-SEARCH_RECENT_BARS:].reset_index(drop=True)
        source["recent_bars_used"] = len(df)
    else:
        source["recent_bars_used"] = len(df)
    return df, source


def build_label_series(close_s, threshold):
    fwd = close_s.shift(-1) / close_s - 1.0
    return pd.Series(np.where(fwd.notna(), (fwd > threshold).astype(int), np.nan), index=close_s.index)


def apply_signal_filters(row, p_up, prev_signal, long_proba, exit_proba, trend_filter_enabled):
    trend_ok = True
    if trend_filter_enabled:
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


def evaluate_combo(df, params, xgb_kw):
    close_s = df["close"].astype(float)
    y_all = build_label_series(close_s, params["return_threshold"])
    feat_cols = [c for c in df.columns if c not in ("date", "ts_code", "future_close", "fwd_ret", "y")]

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

    for i in range(start, n - 1, WALK_EVERY_N):
        left = max(0, i + 1 - params["train_window_bars"])
        sub = df.iloc[left : i + 1]
        labels_sub = y_all.iloc[left : i + 1]
        features_all = sub[feat_cols]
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
        actual_y = 1 if actual_ret > params["return_threshold"] else 0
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
    sharpe_like = avg_ret / (std_ret + 1e-12) * np.sqrt(252.0 * 4.0 / max(WALK_EVERY_N, 1))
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


def main():
    df, source_meta = prepare_base_dataframe()
    df["ma20_raw"] = df["close"].astype(float).rolling(20).mean()
    df["ma30_raw"] = df["close"].astype(float).rolling(30).mean()

    keys = list(PARAM_GRID_FAST.keys())
    combos = list(itertools.product(*[PARAM_GRID_FAST[k] for k in keys]))
    xgb_kw = _xgb_fit_params(SEARCH_XGB_PARAMS)

    print("数据来源: %s" % source_meta["path"])
    print("rows=%d recent=%d WALK_EVERY_N=%d" % (len(df), source_meta["recent_bars_used"], WALK_EVERY_N))
    print("参数组合数=%d" % len(combos))
    print("SEARCH_XGB_PARAMS=%s" % SEARCH_XGB_PARAMS)
    print("默认基线参数=%s" % DEFAULT_BASELINE)

    rows = []
    for idx, vals in enumerate(combos, 1):
        params = dict(zip(keys, vals))
        metrics = evaluate_combo(df, params, xgb_kw)
        if metrics is None:
            continue
        row = dict(params)
        row.update(metrics)
        rows.append(row)
        print(
            "[%d/%d] window=%d train_min=%d ret_th=%.4f long=%.2f exit=%.2f score=%.4f ret=%.4f dd=%.4f"
            % (
                idx,
                len(combos),
                params["train_window_bars"],
                params["train_min_bars"],
                params["return_threshold"],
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

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": source_meta,
        "search_recent_bars": SEARCH_RECENT_BARS,
        "walk_every_n": WALK_EVERY_N,
        "trend_filter_enabled": TREND_FILTER_ENABLED,
        "search_xgb_params": _json_sanitize(SEARCH_XGB_PARAMS),
        "default_baseline": _json_sanitize(DEFAULT_BASELINE),
        "best": _json_sanitize(best),
        "top_n": _json_sanitize(out.head(TOPN_TO_PRINT).to_dict(orient="records")),
        "strategy_snippet": {
            "TRAIN_WINDOW_BARS": int(best["train_window_bars"]),
            "TRAIN_MIN_BARS": int(best["train_min_bars"]),
            "RETURN_THRESHOLD": float(best["return_threshold"]),
            "LONG_SIGNAL_MIN_PROBA": float(best["long_signal_min_proba"]),
            "EXIT_SIGNAL_MAX_PROBA": float(best["exit_signal_max_proba"]),
        },
        "note": "极速版只做快筛，建议把前几组结果再用慢版精搜复核。",
    }

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n========== 极速版最优参数 ==========")
    print(out.head(TOPN_TO_PRINT).to_string(index=False))
    print("\n建议优先回填：")
    print("TRAIN_WINDOW_BARS = %d" % int(best["train_window_bars"]))
    print("TRAIN_MIN_BARS = %d" % int(best["train_min_bars"]))
    print("RETURN_THRESHOLD = %s" % float(best["return_threshold"]))
    print("LONG_SIGNAL_MIN_PROBA = %s" % float(best["long_signal_min_proba"]))
    print("EXIT_SIGNAL_MAX_PROBA = %s" % float(best["exit_signal_max_proba"]))
    print("\n已写入 JSON: %s" % OUTPUT_JSON)


if __name__ == "__main__":
    main()
