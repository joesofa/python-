# -*- coding: utf-8 -*-
"""
对 LOOKBACK、TRAIN_MIN_BARS、LONG_SIGNAL_MIN_PROBA 做网格搜索（走步验证 + XGB）。

默认数据：stock_xgb_60m_features.csv（由 build_xgb60m_training_csv.py 生成）。
其中 ret1/ret3/ret5/ret10/vol_*/volume_ratio 直接用表内列；仅 ret20 随网格中的
lookback 由 close 重算 pct_change(lookback)，与策略一致。

若 FEATURES_CSV 不存在，回退读取 RAW_OHLCV_CSV 并从全量 OHLC 重算特征。

结果写入 JSON（见 OUTPUT_JSON），并打印终端。

加速手段（可组合）：
  1) 每种 lookback 只算一次全样本特征矩阵，走步时只做切片 + 训练（去掉重复 pandas 特征工程）
  2) WALK_EVERY_N > 1：每隔 N 根 K 评估一次，近似排序与全量走步通常相近，耗时约降为 1/N
  3) SEARCH_XGB_PARAMS：搜参阶段用更少树/更浅树，最后再对最优一组用 XGB_PARAMS 全量复核（可选）
  4) N_JOBS：多进程并行各参数组合（Windows 需脚本在 if __name__ == '__main__' 下运行）

依赖: pip install xgboost pandas numpy
可选: pip install joblib（无则并行回退为串行）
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
FEATURES_CSV = os.path.join(_HERE, "stock_xgb_60m_features.csv")
RAW_OHLCV_CSV = os.path.join(_HERE, "15994960m.csv")
OUTPUT_JSON = os.path.join(_HERE, "xgb_60m_lookback_train_proba_best.json")

# 与 build_xgb60m_training_csv 一致的 8 列（不含 ret20，ret20 按 lookback 现算）
STATIC_FEATURE_COLS = [
    "ret1",
    "ret3",
    "ret5",
    "ret10",
    "vol_10",
    "vol_ratio",
    "volume_ratio",
]

# 与策略一致：最终复核用
XGB_PARAMS = {
    "max_depth": 4,
    "n_estimators": 80,
    "learning_rate": 0.08,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "random_state": 42,
    "eval_metric": "logloss",
}

# 搜参阶段用轻量模型，显著加速；设为 None 则全程用 XGB_PARAMS
SEARCH_XGB_PARAMS = {
    "max_depth": 4,
    "n_estimators": 40,
    "learning_rate": 0.1,
    "subsample": 0.8,
    "colsample_bytree": 0.8,
    "random_state": 42,
    "eval_metric": "logloss",
}

# 每隔几根 K 评估一次；=1 为全量走步（最慢、最准）
WALK_EVERY_N = 5

# 并行进程数：1 串行；-1 用 joblib 默认（通常等于 CPU 核数）
N_JOBS = -1

# 找到最优后，是否用 XGB_PARAMS 再跑一遍全量走步（WALK_EVERY_N=1）复核
REFINE_BEST_WITH_FULL_XGB_AND_DENSE_WALK = True

QUICK_MODE = True

PARAM_GRID_QUICK = {
    "lookback": [50, 60, 70],
    "train_min_bars": [35, 40, 45],
    "long_signal_min_proba": [0.15, 0.18, 0.20, 0.22, 0.25],
}

PARAM_GRID_WIDE = {
    "lookback": [40, 50, 60, 80],
    "train_min_bars": [30, 40, 50, 60],
    "long_signal_min_proba": [0.12, 0.15, 0.18, 0.20, 0.22, 0.25, 0.30],
}

RETURN_THRESHOLD = 0.0
MIN_HISTORY_FLOOR = 180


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


def _read_ohlcv_csv(path):
    if not os.path.isfile(path):
        raise FileNotFoundError("找不到 CSV: %s" % path)
    df = pd.read_csv(path, encoding="utf-8-sig")
    if "datetime" in df.columns:
        df["datetime"] = pd.to_datetime(df["datetime"])
        df = df.set_index("datetime")
    elif "time" in df.columns:
        df["time"] = pd.to_datetime(df["time"])
        df = df.set_index("time")
    elif "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date")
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


def precompute_feat_y_close(df, lookback, return_threshold):
    """全样本特征矩阵 + 每根 K 的下一根涨跌标签（与 get_labels 一致）。"""
    feat_df = build_features(df, lookback)
    if feat_df is None:
        return None
    close = df["close"].astype(float).values
    n = len(close)
    fwd = np.empty(n, dtype=np.float64)
    fwd[:-1] = close[1:] / close[:-1] - 1.0
    fwd[-1] = np.nan
    y = np.where(np.isnan(fwd), np.nan, (fwd > return_threshold).astype(np.float64))
    Feat = feat_df.reindex(df.index).fillna(0).values.astype(np.float32, copy=False)
    return Feat, y, close


def read_features_training_csv(path):
    df = pd.read_csv(path, encoding="utf-8-sig")
    if "date" not in df.columns:
        raise ValueError("训练集需含 date 列: %s" % path)
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    for c in STATIC_FEATURE_COLS + ["close", "y"]:
        if c not in df.columns:
            raise ValueError("训练集缺少列 %s，现有: %s" % (c, list(df.columns)))
    return df


def precompute_from_features_csv(df, lookback, _return_threshold):
    """
    使用 stock_xgb_60m_features.csv：静态列与文件一致，ret20 按 lookback 从 close 重算；
    y 使用文件中的 y（与生成训练集时的 RETURN_THRESHOLD 应对齐）。
    """
    n = len(df)
    if n < lookback + 10:
        return None
    close_s = df["close"].astype(float)
    ret_long = close_s.pct_change(lookback).fillna(0.0).values.astype(np.float32).reshape(-1, 1)
    static = df[STATIC_FEATURE_COLS].values.astype(np.float32, copy=False)
    Feat_arr = np.hstack([static[:, 0:4], ret_long, static[:, 4:7]])
    close = close_s.values
    y_label = df["y"].values.astype(np.float64)
    return Feat_arr, y_label, close


def _json_sanitize(obj):
    if isinstance(obj, dict):
        return {str(k): _json_sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_sanitize(x) for x in obj]
    if isinstance(obj, (np.integer, np.int64, np.int32)):
        return int(obj)
    if isinstance(obj, (np.floating, np.float64, np.float32)):
        return float(obj)
    if isinstance(obj, pd.Series):
        return _json_sanitize(obj.to_dict())
    return obj


def walk_forward_fast(
    Feat_arr,
    y_label,
    close,
    train_min_bars,
    min_proba,
    xgb_kw,
    lookback,
    walk_every_n,
    return_threshold,
):
    """
    在 i 处：用 Feat[0:i]、y[0:i] 训练（与策略子串 [:i+1] 且末行无标签一致），
    用 Feat[i] 预测下一根涨跌。
    """
    n = len(close)
    min_start = max(MIN_HISTORY_FLOOR, train_min_bars + lookback + 20)
    y_true = []
    y_pred = []
    for i in range(min_start, n - 1, walk_every_n):
        if i < train_min_bars:
            continue
        X_tr = Feat_arr[0:i]
        y_tr = y_label[0:i]
        ok = np.isfinite(y_tr)
        X_tr = X_tr[ok]
        y_tr = y_tr[ok].astype(np.int32, copy=False)
        if len(y_tr) < train_min_bars:
            continue
        pos = int((y_tr == 1).sum())
        neg = int((y_tr == 0).sum())
        spw = float(min(max(neg / max(pos, 1), 1.0), 20.0))
        params = dict(xgb_kw)
        params["scale_pos_weight"] = spw
        clf = xgb.XGBClassifier(**params)
        clf.fit(X_tr, y_tr, verbose=False)
        prob = clf.predict_proba(Feat_arr[i : i + 1])[0]
        classes = list(clf.classes_)
        p_up = float(prob[classes.index(1)]) if 1 in classes else float(prob[-1])
        pred = 1 if p_up >= min_proba else 0
        actual = 1 if (close[i + 1] / close[i] - 1.0) > return_threshold else 0
        y_true.append(actual)
        y_pred.append(pred)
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
    return {"n": len(y_true), "accuracy": acc, "f1_up": f1}


def _eval_one_combo_packed(packed):
    """供 joblib / 多进程调用（单参数元组便于 pickle）。"""
    (
        lookback,
        train_min_bars,
        min_proba,
        Feat_arr,
        y_label,
        close,
        xgb_kw,
        walk_every_n,
        return_th,
    ) = packed
    return walk_forward_fast(
        Feat_arr,
        y_label,
        close,
        train_min_bars,
        min_proba,
        xgb_kw,
        lookback,
        walk_every_n,
        return_th,
    )


def main():
    search_kw = _xgb_fit_params(SEARCH_XGB_PARAMS if SEARCH_XGB_PARAMS else XGB_PARAMS)
    full_kw = _xgb_fit_params(XGB_PARAMS)

    if os.path.isfile(FEATURES_CSV):
        df_train = read_features_training_csv(FEATURES_CSV)
        print(
            "训练集: %s  rows=%d  %s ~ %s"
            % (
                FEATURES_CSV,
                len(df_train),
                df_train["date"].iloc[0],
                df_train["date"].iloc[-1],
            )
        )

        def _pre(lb):
            return precompute_from_features_csv(df_train, lb, RETURN_THRESHOLD)

        source_meta = {
            "mode": "features_csv",
            "path": os.path.abspath(FEATURES_CSV),
            "rows": len(df_train),
        }
    else:
        print("未找到 %s ，回退 OHLCV: %s" % (FEATURES_CSV, RAW_OHLCV_CSV))
        df_ohlc = _read_ohlcv_csv(RAW_OHLCV_CSV)

        def _pre(lb):
            return precompute_feat_y_close(df_ohlc, lb, RETURN_THRESHOLD)

        source_meta = {
            "mode": "raw_ohlcv",
            "path": os.path.abspath(RAW_OHLCV_CSV),
            "rows": len(df_ohlc),
        }
        print(
            "数据: %s  bars=%d  %s ~ %s"
            % (RAW_OHLCV_CSV, len(df_ohlc), df_ohlc.index[0], df_ohlc.index[-1])
        )
    print(
        "加速: WALK_EVERY_N=%d  搜参模型=%s  并行 N_JOBS=%s  joblib=%s"
        % (
            WALK_EVERY_N,
            "SEARCH_XGB_PARAMS" if SEARCH_XGB_PARAMS else "XGB_PARAMS",
            N_JOBS,
            HAS_JOBLIB,
        )
    )

    grid = PARAM_GRID_QUICK if QUICK_MODE else PARAM_GRID_WIDE
    ncomb = int(np.prod([len(v) for v in grid.values()]))
    print("QUICK_MODE=%s  组合数=%d" % (QUICK_MODE, ncomb))

    unique_lb = sorted(set(grid["lookback"]))
    print("预计算特征矩阵 lookback=%s ..." % unique_lb)
    cache = {}
    for lb in unique_lb:
        pre = _pre(lb)
        if pre is None:
            print("lookback=%s 特征失败，跳过" % lb)
            continue
        cache[lb] = pre

    combos = list(
        itertools.product(grid["lookback"], grid["train_min_bars"], grid["long_signal_min_proba"])
    )
    tasks = []
    for lookback, train_min_bars, min_proba in combos:
        if lookback not in cache:
            continue
        Feat_arr, y_label, close = cache[lookback]
        tasks.append(
            (
                lookback,
                train_min_bars,
                min_proba,
                Feat_arr,
                y_label,
                close,
                search_kw,
                WALK_EVERY_N,
                RETURN_THRESHOLD,
            )
        )

    print("开始评估 %d 组参数..." % len(tasks))
    if HAS_JOBLIB and N_JOBS != 1:
        metrics_list = Parallel(n_jobs=N_JOBS, backend="loky")(
            delayed(_eval_one_combo_packed)(t) for t in tasks
        )
    else:
        metrics_list = [_eval_one_combo_packed(t) for t in tasks]

    rows = []
    for (lookback, train_min_bars, min_proba, *_rest), m in zip(
        [t[:3] for t in tasks], metrics_list
    ):
        if m is None:
            continue
        rows.append(
            {
                "lookback": lookback,
                "train_min_bars": train_min_bars,
                "long_signal_min_proba": min_proba,
                **m,
            }
        )

    if not rows:
        print("无有效结果。")
        sys.exit(1)

    out = pd.DataFrame(rows).sort_values("accuracy", ascending=False)
    best = out.iloc[0].to_dict()
    refined_block = None
    print("\n========== 搜参阶段最优（稀疏走步 + 轻量XGB）==========")
    print(
        "LOOKBACK=%s TRAIN_MIN_BARS=%s LONG_SIGNAL_MIN_PROBA=%s  n=%d acc=%.6f f1=%.6f"
        % (
            int(best["lookback"]),
            int(best["train_min_bars"]),
            best["long_signal_min_proba"],
            int(best["n"]),
            best["accuracy"],
            best["f1_up"],
        )
    )

    if REFINE_BEST_WITH_FULL_XGB_AND_DENSE_WALK:
        lb = int(best["lookback"])
        tmin = int(best["train_min_bars"])
        p = float(best["long_signal_min_proba"])
        Feat_arr, y_label, close = cache[lb]
        print("\n复核：全量走步(WALK_EVERY_N=1) + 策略 XGB_PARAMS ...")
        refined = walk_forward_fast(
            Feat_arr,
            y_label,
            close,
            tmin,
            p,
            full_kw,
            lb,
            1,
            RETURN_THRESHOLD,
        )
        if refined:
            print(
                "复核结果 n=%d accuracy=%.6f f1_up=%.6f"
                % (refined["n"], refined["accuracy"], refined["f1_up"])
            )
            refined_block = dict(refined)
            refined_block["lookback"] = lb
            refined_block["train_min_bars"] = tmin
            refined_block["long_signal_min_proba"] = p
            best.update(refined)
            best["lookback"] = lb
            best["train_min_bars"] = tmin
            best["long_signal_min_proba"] = p

    print("\n========== 全部结果（按准确率降序，前 15 行）==========")
    print(out.head(15).to_string(index=False))

    print("\n========== 建议写入 XGBoost159949策略_60m.py ==========")
    print("LOOKBACK = %s" % int(best["lookback"]))
    print("TRAIN_MIN_BARS = %s" % int(best["train_min_bars"]))
    print("RETURN_THRESHOLD = %s" % RETURN_THRESHOLD)
    print("LONG_SIGNAL_MIN_PROBA = %s" % best["long_signal_min_proba"])

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": source_meta,
        "return_threshold": RETURN_THRESHOLD,
        "walk_every_n_search": WALK_EVERY_N,
        "refine_enabled": REFINE_BEST_WITH_FULL_XGB_AND_DENSE_WALK,
        "refine_result": _json_sanitize(refined_block) if refined_block else None,
        "best": _json_sanitize(best),
        "top_15": _json_sanitize(out.head(15).to_dict(orient="records")),
        "strategy_snippet": {
            "LOOKBACK": int(best["lookback"]),
            "TRAIN_MIN_BARS": int(best["train_min_bars"]),
            "RETURN_THRESHOLD": RETURN_THRESHOLD,
            "LONG_SIGNAL_MIN_PROBA": float(best["long_signal_min_proba"]),
        },
        "output_note": "若使用 features_csv，修改 LOOKBACK 后请用 build_xgb60m_training_csv.py 同步重生成训练集。",
    }
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("\n已写入 JSON: %s" % OUTPUT_JSON)


if __name__ == "__main__":
    main()
