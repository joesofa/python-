# -*- coding: utf-8 -*-
"""
从 15994960m.csv 生成「XGBoost159949策略_60m_优化版」离线搜参用训练集。

与策略对齐：
  - build_features 全部列（与优化版一致）
  - y：下一根 K 收益 > RETURN_THRESHOLD；**RETURN_THRESHOLD 固定 0.0**（与策略一致，不参与搜参）
  - trend_ok：与 _apply_signal_filters 中趋势过滤一致（TREND_FILTER_ENABLED=True 时），
    用于搜 LONG_SIGNAL_MIN_PROBA 时复现「仅趋势允许才做多」

建议在优化版中搜参的项（本 CSV 不含这些列，由搜参脚本扫网格）：
  - TRAIN_MIN_BARS
  - TRAIN_WINDOW_BARS
  - LONG_SIGNAL_MIN_PROBA
  - EXIT_SIGNAL_MAX_PROBA

运行: python build_xgb60m_opt_training_csv.py

输出:
  - stock_xgb_60m_opt_param_search.csv（主文件）
  - stock_xgb_60m_opt_param_search_meta.json（特征列名、固定口径说明）
  - stock_xgb_60m_opt_features.csv（与主文件内容相同，兼容旧脚本引用）
"""
import json
import os

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
RAW_CSV = os.path.join(_HERE, "15994960m.csv")
OUT_PARAM_SEARCH = os.path.join(_HERE, "stock_xgb_60m_opt_param_search.csv")
OUT_LEGACY = os.path.join(_HERE, "stock_xgb_60m_opt_features.csv")
OUT_META = os.path.join(_HERE, "stock_xgb_60m_opt_param_search_meta.json")

DEFAULT_TS_CODE = "159949.SZ"

# ========= 与 XGBoost159949策略_60m_优化版.py 对齐 =========
LOOKBACK = 60
# 标签只用 RETURN_THRESHOLD；搜参时固定为 0，不扫该参数
RETURN_THRESHOLD = 0.0
TREND_FILTER_ENABLED = True
# 下列为策略当前默认，仅写入 meta 说明，不写入 CSV 列
TRAIN_MIN_BARS_DEFAULT = 120
TRAIN_WINDOW_BARS_DEFAULT = 500
LONG_SIGNAL_MIN_PROBA_DEFAULT = 0.56
EXIT_SIGNAL_MAX_PROBA_DEFAULT = 0.42

MIN_BARS_REQUIRED = LOOKBACK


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
    if "amount" not in df.columns:
        df["amount"] = np.nan
    if "ts_code" not in df.columns:
        df["ts_code"] = DEFAULT_TS_CODE
    return df


def _safe_div(a, b):
    return a / (b.replace(0, np.nan) + 1e-8)


def build_features_like_opt_strategy(df_ohlcv):
    if df_ohlcv is None or len(df_ohlcv) < MIN_BARS_REQUIRED:
        raise ValueError("数据不足，至少需要 %d 行（LOOKBACK）" % MIN_BARS_REQUIRED)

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


def trend_ok_series(close: pd.Series):
    """与优化版 _apply_signal_filters 中趋势条件一致。"""
    ma20 = close.rolling(20).mean()
    ma30 = close.rolling(30).mean()
    if not TREND_FILTER_ENABLED:
        return pd.Series(1, index=close.index, dtype=np.int64)
    ok = (close >= ma20) & (ma20 >= ma30 * 0.997) & ma20.notna() & ma30.notna()
    return ok.astype(np.int64)


def main():
    raw = read_raw_ohlcv(RAW_CSV)
    feat = build_features_like_opt_strategy(raw)

    out_cols = [c for c in ("ts_code", "date", "open", "high", "low", "close", "volume", "amount") if c in raw.columns]
    out = raw[out_cols].copy()
    for col in feat.columns:
        out[col] = feat[col].values

    close = raw["close"].astype(float)
    out["trend_ok"] = trend_ok_series(close).values
    out["future_close"] = close.shift(-1)
    out["fwd_ret"] = out["future_close"] / close - 1.0
    out["y"] = np.where(
        out["future_close"].notna(),
        (out["fwd_ret"] > RETURN_THRESHOLD).astype(int),
        np.nan,
    )

    out = out.dropna(subset=["future_close", "y"]).reset_index(drop=True)
    out["y"] = out["y"].astype(np.int64)

    feature_cols = list(feat.columns)
    meta = {
        "source_csv": os.path.basename(RAW_CSV),
        "strategy": "XGBoost159949策略_60m_优化版.py",
        "rows": int(len(out)),
        "return_threshold_for_y": RETURN_THRESHOLD,
        "note_y": "y=1 当且仅当 fwd_ret > return_threshold_for_y；搜参时勿改此口径除非重生成 CSV",
        "trend_filter_enabled": TREND_FILTER_ENABLED,
        "trend_ok_column": "trend_ok 与策略做多过滤一致；搜 LONG_SIGNAL_MIN_PROBA 时使用",
        "searchable_params_in_strategy": [
            "TRAIN_MIN_BARS",
            "TRAIN_WINDOW_BARS",
            "LONG_SIGNAL_MIN_PROBA",
            "EXIT_SIGNAL_MAX_PROBA",
        ],
        "strategy_defaults_reference": {
            "LOOKBACK": LOOKBACK,
            "TRAIN_MIN_BARS": TRAIN_MIN_BARS_DEFAULT,
            "TRAIN_WINDOW_BARS": TRAIN_WINDOW_BARS_DEFAULT,
            "LONG_SIGNAL_MIN_PROBA": LONG_SIGNAL_MIN_PROBA_DEFAULT,
            "EXIT_SIGNAL_MAX_PROBA": EXIT_SIGNAL_MAX_PROBA_DEFAULT,
        },
        "feature_columns_for_xgb": feature_cols,
        "label_column": "y",
    }

    out.to_csv(OUT_PARAM_SEARCH, index=False, encoding="utf-8-sig")
    out.to_csv(OUT_LEGACY, index=False, encoding="utf-8-sig")
    with open(OUT_META, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    print("已写入: %s" % OUT_PARAM_SEARCH)
    print("已写入(兼容): %s" % OUT_LEGACY)
    print("已写入: %s" % OUT_META)
    print("行数=%d  特征维=%d" % (len(out), len(feature_cols)))
    print("列含: OHLCV + %d 个特征 + trend_ok + future_close + fwd_ret + y" % len(feature_cols))


if __name__ == "__main__":
    main()
