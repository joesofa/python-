# -*- coding: utf-8 -*-
"""
588200 60m XGB 搜参：特征/标签/训练口径与
version/XGBoost159949策略60m再预测覆盖/20260603_v1_..._OSS.py 一致。

数据：58820060m.csv
用法：
  .\\Quantstrategy\\Scripts\\python.exe xgb588200_60m_param_search.py
  .\\Quantstrategy\\Scripts\\python.exe xgb588200_60m_param_search.py --quick
"""
import argparse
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
CSV_PATH = os.path.join(_HERE, "58820060m.csv")
OUTPUT_JSON = os.path.join(_HERE, "xgb588200_60m_param_search_best.json")
OUTPUT_CSV = os.path.join(_HERE, "xgb588200_60m_param_search.csv")

WALK_EVERY_N = 10
MIN_HISTORY_FLOOR = 180
FEE_RATE = 0.0003  # 单边近似

# 与 OSS 策略默认一致
DEFAULT_XGB_PARAMS = {
    "max_depth": 6,
    "n_estimators": 50,
    "learning_rate": 0.08,
    "subsample": 0.7,
    "colsample_bytree": 0.8,
    "random_state": 42,
    "eval_metric": "logloss",
}

PARAM_GRID_SIGNAL = {
    "lookback": [40, 60, 80],
    "train_min_bars": [30, 40, 60],
    "return_threshold": [0.0, 0.0003, 0.0005],
    "long_signal_min_proba": [0.15, 0.18, 0.20, 0.22, 0.25],
}

PARAM_GRID_XGB = {
    "max_depth": [4, 5, 6, 7],
    "n_estimators": [40, 50, 70, 100],
    "subsample": [0.6, 0.7, 0.8],
    "colsample_bytree": [0.7, 0.8, 0.9],
}

QUICK_SIGNAL = {
    "lookback": [50, 60, 70],
    "train_min_bars": [35, 40, 50],
    "return_threshold": [0.0, 0.0005],
    "long_signal_min_proba": [0.18, 0.20, 0.22],
}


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


def read_588200_csv(path):
    if not os.path.isfile(path):
        raise FileNotFoundError("找不到 CSV: %s" % path)
    last_err = None
    df = None
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            df = pd.read_csv(path, encoding=enc, skiprows=1)
            break
        except UnicodeDecodeError as e:
            last_err = e
    if df is None:
        raise last_err
    date_col = None
    for c in ("Date", "date", "datetime", "time"):
        if c in df.columns:
            date_col = c
            break
    if date_col is None:
        date_col = df.columns[0]
    df = df.rename(columns={date_col: "datetime"})
    df["datetime"] = pd.to_datetime(df["datetime"])
    df = df.set_index("datetime").sort_index()
    for c in ("open", "high", "low", "close"):
        if c not in df.columns:
            raise ValueError("CSV 缺少列: %s" % c)
    if "volume" not in df.columns:
        df["volume"] = 1.0
    return df


def build_features(df, lookback):
    if df is None or len(df) < lookback:
        return None
    close = df["close"].astype(float)
    vol = df["volume"].astype(float).replace(0, np.nan)

    ret1 = close.pct_change(1)
    ret3 = close.pct_change(3)
    ret5 = close.pct_change(5)
    ret10 = close.pct_change(10)
    ret20 = close.pct_change(lookback)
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
    features["ret20"] = ret20
    features["vol_10"] = vol_10
    features["vol_ratio"] = vol_ratio
    features["volume_ratio"] = volume_ratio.fillna(1.0)
    return features.dropna(how="all", axis=1).fillna(0)


def get_labels(close_series, threshold):
    fwd = close_series.shift(-1) / close_series - 1
    return (fwd > threshold).astype(float)


def train_predict_one_window(df_slice, lookback, train_min_bars, return_threshold, min_proba, xgb_params):
    lookback = int(lookback)
    train_min_bars = int(train_min_bars)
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
    if len(features_train) < train_min_bars:
        return None, None

    pos_count = int((labels_train == 1).sum())
    neg_count = int((labels_train == 0).sum())
    spw = (neg_count / max(pos_count, 1)) if pos_count > 0 else 1.0
    spw = float(min(max(spw, 1.0), 20.0))
    params = _xgb_fit_params(dict(xgb_params))
    params["scale_pos_weight"] = spw
    model = xgb.XGBClassifier(**params)
    model.fit(features_train, labels_train, verbose=False)
    last_feat = features_all.iloc[-1:].values
    prob = model.predict_proba(last_feat)[0]
    cls_list = list(model.classes_)
    p_up = float(prob[cls_list.index(1)]) if 1 in cls_list else float(prob[-1])
    pred = 1 if p_up >= min_proba else 0
    return pred, p_up


def walk_forward_eval(df, cfg, xgb_params, walk_every_n=WALK_EVERY_N):
    lookback = int(cfg["lookback"])
    train_min_bars = int(cfg["train_min_bars"])
    return_threshold = cfg["return_threshold"]
    min_proba = cfg["long_signal_min_proba"]

    close = df["close"].astype(float).values
    n = len(df)
    min_start = max(MIN_HISTORY_FLOOR, train_min_bars + lookback + 20)

    y_true = []
    y_pred = []
    strat_rets = []
    bench_rets = []

    for i in range(min_start, n - 1, walk_every_n):
        sub = df.iloc[: i + 1]
        pred, _ = train_predict_one_window(
            sub, lookback, train_min_bars, return_threshold, min_proba, xgb_params
        )
        if pred is None:
            continue
        r_next = float(close[i + 1] / close[i] - 1.0)
        actual = 1 if r_next > return_threshold else 0
        y_true.append(actual)
        y_pred.append(pred)
        bench_rets.append(r_next)
        if pred == 1:
            strat_rets.append(r_next - 2 * FEE_RATE)
        else:
            strat_rets.append(0.0)

    if len(y_true) < 20:
        return None

    y_true = np.array(y_true, dtype=int)
    y_pred = np.array(y_pred, dtype=int)
    acc = float((y_true == y_pred).mean())
    tp = int(((y_pred == 1) & (y_true == 1)).sum())
    fp = int(((y_pred == 1) & (y_true == 0)).sum())
    fn = int(((y_pred == 0) & (y_true == 1)).sum())
    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)
    f1 = 2 * prec * rec / max(prec + rec, 1e-12)

    sr = np.array(strat_rets, dtype=float)
    br = np.array(bench_rets, dtype=float)
    cum_strat = float(np.prod(1.0 + sr) - 1.0)
    cum_bench = float(np.prod(1.0 + br) - 1.0)
    long_ratio = float((y_pred == 1).mean())
    sharpe = float(sr.mean() / (sr.std() + 1e-12) * np.sqrt(252 * 4))

    return {
        "n_steps": len(y_true),
        "accuracy": acc,
        "f1_up": f1,
        "precision_up": prec,
        "recall_up": rec,
        "cum_return": cum_strat,
        "buy_hold_return": cum_bench,
        "excess_return": cum_strat - cum_bench,
        "long_ratio": long_ratio,
        "sharpe_approx": sharpe,
    }


def _eval_one(cfg, xgb_params, df, walk_every_n=WALK_EVERY_N):
    m = walk_forward_eval(df, cfg, xgb_params, walk_every_n=walk_every_n)
    if m is None:
        return None
    row = {**cfg, **m}
    for k, v in xgb_params.items():
        if k in ("random_state", "eval_metric", "use_label_encoder"):
            continue
        row["xgb_" + k] = v
    return row


def grid_search(df, signal_grid, xgb_params, label="signal", walk_every_n=WALK_EVERY_N):
    keys = list(signal_grid.keys())
    combos = [dict(zip(keys, vals)) for vals in itertools.product(*[signal_grid[k] for k in keys])]
    print("[%s] 组合数=%d  walk_every=%d  joblib=%s" % (label, len(combos), walk_every_n, HAS_JOBLIB))

    if HAS_JOBLIB and len(combos) > 1:
        rows = Parallel(n_jobs=-1, prefer="threads")(
            delayed(_eval_one)(cfg, xgb_params, df, walk_every_n) for cfg in combos
        )
    else:
        rows = [_eval_one(cfg, xgb_params, df, walk_every_n) for cfg in combos]

    rows = [r for r in rows if r is not None]
    if not rows:
        return None, pd.DataFrame()
    out = pd.DataFrame(rows).sort_values(["cum_return", "sharpe_approx"], ascending=False)
    best = out.iloc[0].to_dict()
    print("\n--- %s TOP 8 (按 cum_return) ---" % label)
    cols = [
        "lookback", "train_min_bars", "return_threshold", "long_signal_min_proba",
        "cum_return", "buy_hold_return", "excess_return", "accuracy", "long_ratio", "sharpe_approx", "n_steps",
    ]
    print(out[[c for c in cols if c in out.columns]].head(8).to_string(index=False))
    return best, out


def refine_xgb(df, base_cfg, top_n_xgb=48, walk_every_n=WALK_EVERY_N):
    keys = list(PARAM_GRID_XGB.keys())
    combos = []
    for vals in itertools.product(*[PARAM_GRID_XGB[k] for k in keys]):
        p = dict(DEFAULT_XGB_PARAMS)
        p.update(dict(zip(keys, vals)))
        combos.append(p)
    if len(combos) > top_n_xgb:
        rng = np.random.default_rng(42)
        idx = rng.choice(len(combos), size=top_n_xgb, replace=False)
        combos = [combos[i] for i in sorted(idx)]

    print("\n[xgb] 在信号最优上试 %d 组 XGB 参数" % len(combos))
    if HAS_JOBLIB and len(combos) > 1:
        rows = Parallel(n_jobs=-1, prefer="threads")(
            delayed(_eval_one)(base_cfg, xp, df, walk_every_n) for xp in combos
        )
    else:
        rows = []
        for xp in combos:
            r = _eval_one(base_cfg, xp, df, walk_every_n)
            if r:
                rows.append(r)
    rows = [r for r in rows if r]
    if not rows:
        return None, pd.DataFrame()
    out = pd.DataFrame(rows).sort_values(["cum_return", "sharpe_approx"], ascending=False)
    best = out.iloc[0].to_dict()
    print("\n--- XGB TOP 8 ---")
    cols = [
        "xgb_max_depth", "xgb_n_estimators", "xgb_subsample", "xgb_colsample_bytree",
        "cum_return", "excess_return", "accuracy", "sharpe_approx",
    ]
    print(out[[c for c in cols if c in out.columns]].head(8).to_string(index=False))
    return best, out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="缩小信号网格，跳过 XGB 二阶段")
    parser.add_argument("--walk-every", type=int, default=WALK_EVERY_N)
    args = parser.parse_args()
    walk_every_n = max(1, args.walk_every)

    df = read_588200_csv(CSV_PATH)
    print("588200 60m  bars=%d  %s ~ %s" % (len(df), df.index[0], df.index[-1]))

    signal_grid = QUICK_SIGNAL if args.quick else PARAM_GRID_SIGNAL
    best_sig, df_sig = grid_search(df, signal_grid, DEFAULT_XGB_PARAMS, label="signal", walk_every_n=walk_every_n)

    best_final = best_sig
    df_xgb = pd.DataFrame()
    if best_sig and not args.quick:
        base_cfg = {k: int(best_sig[k]) if k in ("lookback", "train_min_bars") else float(best_sig[k]) if k == "return_threshold" else best_sig[k]
                    for k in PARAM_GRID_SIGNAL.keys()}
        best_xgb, df_xgb = refine_xgb(df, base_cfg, walk_every_n=walk_every_n)
        if best_xgb:
            best_final = best_xgb

    if best_final is None:
        print("无有效结果")
        sys.exit(1)

    xgb_out = {k: best_final.get("xgb_" + k, DEFAULT_XGB_PARAMS.get(k)) for k in PARAM_GRID_XGB.keys()}
    xgb_out["learning_rate"] = DEFAULT_XGB_PARAMS["learning_rate"]
    xgb_out["random_state"] = 42
    xgb_out["eval_metric"] = "logloss"

    result = {
        "symbol": "588200",
        "csv": os.path.abspath(CSV_PATH),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "walk_every_n": walk_every_n,
        "fee_rate_per_side": FEE_RATE,
        "best": {
            "LOOKBACK": int(best_final["lookback"]),
            "TRAIN_MIN_BARS": int(best_final["train_min_bars"]),
            "RETURN_THRESHOLD": float(best_final["return_threshold"]),
            "LONG_SIGNAL_MIN_PROBA": float(best_final["long_signal_min_proba"]),
            "XGB_PARAMS": xgb_out,
        },
        "metrics": {k: best_final[k] for k in (
            "n_steps", "accuracy", "f1_up", "cum_return", "buy_hold_return",
            "excess_return", "long_ratio", "sharpe_approx",
        ) if k in best_final},
    }

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    parts = [df_sig]
    if not df_xgb.empty:
        parts.append(df_xgb)
    pd.concat(parts, ignore_index=True).to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")

    print("\n========== 推荐写入策略 ========")
    b = result["best"]
    print("LOOKBACK = %d" % b["LOOKBACK"])
    print("TRAIN_MIN_BARS = %d" % b["TRAIN_MIN_BARS"])
    print("RETURN_THRESHOLD = %s" % b["RETURN_THRESHOLD"])
    print("LONG_SIGNAL_MIN_PROBA = %.2f" % b["LONG_SIGNAL_MIN_PROBA"])
    print("XGB_PARAMS = %s" % json.dumps(b["XGB_PARAMS"], ensure_ascii=False))
    print("累计收益=%.2f%%  买入持有=%.2f%%  超额=%.2f%%  准确率=%.3f" % (
        100 * result["metrics"]["cum_return"],
        100 * result["metrics"]["buy_hold_return"],
        100 * result["metrics"]["excess_return"],
        result["metrics"]["accuracy"],
    ))
    print("已写入: %s" % OUTPUT_JSON)
    print("         %s" % OUTPUT_CSV)


if __name__ == "__main__":
    main()
