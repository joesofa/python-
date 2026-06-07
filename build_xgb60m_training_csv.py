# -*- coding: utf-8 -*-
"""
从 15994960m.csv（或同结构 OHLCV）按 XGBoost159949策略_60m.py 的 build_features
生成与 stock_with_indicators.csv 类似的训练表：原始行情列 + 9 个 XGB 特征 + future_close + y。

默认 LOOKBACK / RETURN_THRESHOLD 与策略文件一致，改参数时请与实盘策略同步。

用法:
  python build_xgb60m_training_csv.py

输出默认: 同目录 stock_xgb_60m_features.csv
"""
import os

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
RAW_CSV = os.path.join(_HERE, "15994960m.csv")
OUT_CSV = os.path.join(_HERE, "stock_xgb_60m_features.csv")

# 与 XGBoost159949策略_60m.py 对齐
LOOKBACK = 60
RETURN_THRESHOLD = 0.0
DEFAULT_TS_CODE = "159949.SZ"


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
    for c in ("open", "high", "low", "close"):
        if c not in df.columns:
            raise ValueError("缺少列: %s" % c)
    if "volume" not in df.columns:
        df["volume"] = 1.0
    if "amount" not in df.columns:
        df["amount"] = np.nan
    if "ts_code" not in df.columns:
        df["ts_code"] = DEFAULT_TS_CODE
    return df


def build_features_like_strategy(df_ohlcv):
    """与策略 build_features 相同逻辑；df 需含 close、volume，按时间排序。"""
    df = df_ohlcv.copy()
    if len(df) < LOOKBACK:
        raise ValueError("数据长度 %d < LOOKBACK=%d" % (len(df), LOOKBACK))
    close = df["close"].astype(float)
    vol = df["volume"].astype(float).replace(0, np.nan)

    ret1 = close.pct_change(1)
    ret3 = close.pct_change(3)
    ret5 = close.pct_change(5)
    ret10 = close.pct_change(10)
    ret_long = close.pct_change(LOOKBACK)
    vol_10 = close.pct_change().rolling(10).std()
    vol_5 = close.pct_change().rolling(5).std()
    vol_ratio = vol_5 / (vol_10.replace(0, np.nan) + 1e-8)
    if vol.notna().any():
        vol_ma5 = vol.rolling(5).mean().replace(0, np.nan)
        volume_ratio = vol / vol_ma5
    else:
        volume_ratio = pd.Series(1.0, index=df.index)

    feat = pd.DataFrame(index=df.index)
    feat["ret1"] = ret1
    feat["ret3"] = ret3
    feat["ret5"] = ret5
    feat["ret10"] = ret10
    feat["ret20"] = ret_long
    feat["vol_10"] = vol_10
    feat["vol_ratio"] = vol_ratio
    feat["volume_ratio"] = volume_ratio.fillna(1.0)
    feat = feat.dropna(how="all", axis=1).fillna(0)
    return feat


def main():
    raw = read_raw_ohlcv(RAW_CSV)
    feat = build_features_like_strategy(raw)

    out = raw[
        [c for c in ("ts_code", "date", "open", "high", "low", "close", "volume", "amount") if c in raw.columns]
    ].copy()
    for c in feat.columns:
        out[c] = feat[c].values

    close = raw["close"].astype(float)
    out["future_close"] = close.shift(-1)
    fwd_ret = out["future_close"] / close - 1.0
    out["y"] = (fwd_ret > RETURN_THRESHOLD).astype(int)
    out.loc[out["future_close"].isna(), "y"] = np.nan

    out = out.dropna(subset=["future_close", "y"]).reset_index(drop=True)
    out["y"] = out["y"].astype(np.int64)

    out.to_csv(OUT_CSV, index=False, encoding="utf-8-sig")
    print("行数=%d 列=%s" % (len(out), list(out.columns)))
    print("已写入: %s" % OUT_CSV)
    print("LOOKBACK=%s RETURN_THRESHOLD=%s（请与策略一致）" % (LOOKBACK, RETURN_THRESHOLD))


if __name__ == "__main__":
    main()
