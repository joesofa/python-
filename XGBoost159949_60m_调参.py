# -*- coding: utf-8 -*-
"""
离线调参：与 XGBoost159949策略_60m.py 中 build_features / get_labels / 训练方式一致。
用法：
1) 从 QMT 或行情源导出 159949 的 60m K 线 CSV，至少含 close，建议含 volume。
2) 修改下方 CSV_PATH 与 PARAM_GRID（或只跑一组 DEFAULT_PARAMS）。
3) 在策略目录执行: python XGBoost159949_60m_调参.py

目标指标为走步验证（expanding window，每根 bar 用当时可见历史重训）的准确率；
可改为看 F1 或自己接回测收益。注意：离线最优参数过拟合风险高，应用前做样本外检验。
"""
import itertools
import os
import sys

import numpy as np
import pandas as pd

try:
    import xgboost as xgb
except ImportError:
    print("请先安装: pip install xgboost pandas numpy")
    sys.exit(1)

# ---------- 与策略文件保持一致的 XGB 结构参数（一般单独用 optuna 调 tree 参数）----------
XGB_PARAMS = {
    "max_depth": 4,
    "n_estimators": 80,
    "learning_rate": 0.08,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "random_state": 42,
    "use_label_encoder": False,
    "eval_metric": "logloss",
}

# ---------- 用户修改 ----------
CSV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "159949_60m.csv")
# CSV 需有列：时间索引或 datetime 列 + close；可选 open,high,low,volume

# 网格（笛卡尔积，组合多时会较慢）
PARAM_GRID = {
    "lookback": [40, 60, 80],
    "train_min_bars": [30, 40, 60],
    "return_threshold": [0.0, 0.0005],
    "long_signal_min_proba": [0.15, 0.20, 0.25],
}

# 走步：从第几根 K 开始评测（需能训练 + 留出下一根算真实标签）
MIN_HISTORY = 200


def _read_ohlcv_csv(path):
    if not os.path.isfile(path):
        raise FileNotFoundError("找不到 CSV: %s（请先导出 60m 数据）" % path)
    df = pd.read_csv(path, encoding="utf-8-sig")
    # 常见：第一列时间
    if "datetime" in df.columns:
        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.set_index("datetime")
    elif "time" in df.columns:
        df["time"] = pd.to_datetime(df["time"])
        df = df.set_index("time")
    else:
        df = df.set_index(df.columns[0])
        df.index = pd.to_datetime(df.index)
    for c in ("open", "high", "low", "close"):
        if c not in df.columns:
            raise ValueError("CSV 缺少列: %s" % c)
    if "volume" not in df.columns:
        df["volume"] = 1.0
    return df.sort_index()


def build_features(df, lookback):
    if df is None or len(df) < lookback:
        return None
    df = df.copy()
    close = df["close"].astype(float)
    vol = df["volume"].astype(float).replace(0, np.nan)

    ret1 = close.pct_change(1)
    ret3 = close.pct_change(3)
    ret5 = close.pct_change(5)
    ret10 = close.pct_change(10)
    ret_long = close.pct_change(lookback)
    vol_10 = close.pct_change().rolling(10).std()
    vol_5 = close.pct_change().rolling(5).std()
    vol_ratio = vol_5 / (vol_10.replace(0, np.nan) + 1e-8)
    vol_ma5 = vol.rolling(5).mean().replace(0, np.nan)
    volume_ratio = vol / vol_ma5

    features = pd.DataFrame(index=df.index)
    features["ret1"] = ret1
    features["ret3"] = ret3
    features["ret5"] = ret5
    features["ret10"] = ret10
    features["ret20"] = ret_long
    features["vol_10"] = vol_10
    features["vol_ratio"] = vol_ratio
    features["volume_ratio"] = volume_ratio.fillna(1.0)
    features = features.dropna(how="all", axis=1).fillna(0)
    return features


def get_labels(close_series, threshold):
    fwd = close_series.shift(-1) / close_series - 1
    return (fwd > threshold).astype(float)  # float 便于 notna


def train_predict_one_window(df_slice, lookback, train_min_bars, return_threshold, min_proba, xgb_params):
    """
    df_slice: 截止到当前 bar（含）的历史。
    返回 (pred 0/1, p_up) 对「下一根」的预测；数据不足返回 (None, None)。
    """
    if len(df_slice) < lookback + 10:
        return None, None
    features = build_features(df_slice, lookback)
    if features is None or len(features) < train_min_bars:
        return None, None
    close = df_slice["close"].astype(float)
    labels = get_labels(close, return_threshold)
    common_idx = features.index.intersection(labels.index)
    features_all = features.loc[common_idx]
    labels = labels.loc[common_idx]
    valid = labels.notna()
    features_train = features_all.loc[valid]
    labels_train = labels[valid].astype(int)
    if len(features_train) < train_min_bars or len(labels_train) < train_min_bars:
        return None, None

    pos_count = int((labels_train == 1).sum())
    neg_count = int((labels_train == 0).sum())
    spw = (neg_count / max(pos_count, 1)) if pos_count > 0 else 1.0
    spw = float(min(max(spw, 1.0), 20.0))
    params = dict(xgb_params)
    params["scale_pos_weight"] = spw
    model = xgb.XGBClassifier(**params)
    model.fit(features_train, labels_train, verbose=False)
    last_feat = features_all.iloc[-1:].values
    prob = model.predict_proba(last_feat)[0]
    cls_list = list(model.classes_)
    p_up = float(prob[cls_list.index(1)]) if 1 in cls_list else float(prob[-1])
    pred = 1 if p_up >= min_proba else 0
    return pred, p_up


def walk_forward_metrics(df, lookback, train_min_bars, return_threshold, min_proba, min_start_idx=None):
    """
    对每个 i（从 min_start_idx 到 len-2）：用 df.iloc[:i+1] 预测下一根涨跌，
    与真实标签（由 return_threshold 定义）比较。
    """
    close = df["close"].astype(float)
    if min_start_idx is None:
        min_start_idx = max(MIN_HISTORY, train_min_bars + lookback + 20)
    y_true = []
    y_pred = []
    for i in range(min_start_idx, len(df) - 1):
        sub = df.iloc[: i + 1]
        pred, _ = train_predict_one_window(
            sub, lookback, train_min_bars, return_threshold, min_proba, XGB_PARAMS
        )
        if pred is None:
            continue
        r_next = float(close.iloc[i + 1] / close.iloc[i] - 1.0)
        actual = 1 if r_next > return_threshold else 0
        y_true.append(actual)
        y_pred.append(pred)
    if len(y_true) < 20:
        return None
    y_true = np.array(y_true, dtype=int)
    y_pred = np.array(y_pred, dtype=int)
    acc = float((y_true == y_pred).mean())
    # 简单 F1（正类=涨）
    tp = int(((y_pred == 1) & (y_true == 1)).sum())
    fp = int(((y_pred == 1) & (y_true == 0)).sum())
    fn = int(((y_pred == 0) & (y_true == 1)).sum())
    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)
    f1 = 2 * prec * rec / max(prec + rec, 1e-12)
    return {"n": len(y_true), "accuracy": acc, "f1_up": f1, "precision_up": prec, "recall_up": rec}


def grid_search(df):
    keys = list(PARAM_GRID.keys())
    best = None
    rows = []
    for vals in itertools.product(*[PARAM_GRID[k] for k in keys]):
        cfg = dict(zip(keys, vals))
        m = walk_forward_metrics(
            df,
            cfg["lookback"],
            cfg["train_min_bars"],
            cfg["return_threshold"],
            cfg["long_signal_min_proba"],
        )
        if m is None:
            continue
        row = {**cfg, **m}
        rows.append(row)
        if best is None or m["accuracy"] > best["accuracy"]:
            best = {**cfg, **m}
    out = pd.DataFrame(rows)
    if out.empty:
        print("无有效结果：检查 CSV 长度与 MIN_HISTORY / 参数范围。")
        return
    out = out.sort_values("accuracy", ascending=False)
    print(out.to_string(index=False))
    print("\n--- 按准确率最优 ---")
    print(best)


def main():
    df = _read_ohlcv_csv(CSV_PATH)
    print(" bars=%d  range=%s ~ %s" % (len(df), df.index[0], df.index[-1]))
    grid_search(df)


if __name__ == "__main__":
    main()
