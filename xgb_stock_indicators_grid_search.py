# -*- coding: utf-8 -*-
"""
用 stock_xgb_60m_features.csv（build_xgb60m_training_csv.py 生成）对 XGBoost 树参数做网格搜索，
特征列与 XGBoost159949策略_60m.py 的 build_features 一致（9 维）；标签 y：下一根涨跌 0/1。

交叉验证：TimeSeriesSplit（按行顺序，须先按时间排序）。
输出：终端 + JSON（xgb_stock_xgb60m_features_best.json）。

若默认 CSV 不存在，可回退 stock_with_indicators.csv（此时会改用该文件里的技术指标列，需文件存在）。

依赖: pip install xgboost pandas scikit-learn
"""
import inspect
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit
import xgboost as xgb

_HERE = os.path.dirname(os.path.abspath(__file__))
# 与策略 60m XGB 特征一致
CSV_PATH_XGB = os.path.join(_HERE, "stock_xgb_60m_features.csv")
# 旧版指标表（可选回退）
CSV_PATH_INDICATORS = os.path.join(_HERE, "stock_with_indicators.csv")
OUTPUT_JSON = os.path.join(_HERE, "xgb_stock_xgb60m_features_best.json")

# XGBoost159949策略_60m.py build_features 的 9 列
FEATURE_COLS_XGB = [
    "ret1",
    "ret3",
    "ret5",
    "ret10",
    "ret20",
    "vol_10",
    "vol_ratio",
    "volume_ratio",
]

FEATURE_COLS_INDICATORS = [
    "open",
    "high",
    "low",
    "close",
    "volume",
    "MA5",
    "MA10",
    "MA20",
    "ATR",
    "MACD_DIF",
    "MACD_DEA",
    "MACD_BAR",
]

PARAM_GRID = {
    "max_depth": [3, 4, 5, 6],
    "n_estimators": [50, 80, 120],
    "learning_rate": [0.05, 0.08, 0.1],
    "subsample": [0.7, 0.8, 0.9],
    "colsample_bytree": [0.7, 0.8, 0.9],
}

N_SPLITS = 5
SCORING = "roc_auc"
RANDOM_SEARCH = False
N_ITER = 48


def _xgb_fixed_kwargs():
    kw = {
        "random_state": 42,
        "eval_metric": "logloss",
    }
    try:
        sig = inspect.signature(xgb.XGBClassifier.__init__)
        if "use_label_encoder" in sig.parameters:
            kw["use_label_encoder"] = False
    except (TypeError, ValueError):
        pass
    return kw


def load_xy(path, feature_cols, sort_date_col=None):
    df = pd.read_csv(path, encoding="utf-8-sig")
    miss = [c for c in feature_cols + ["y"] if c not in df.columns]
    if miss:
        raise SystemExit("CSV 缺少列: %s，现有: %s" % (miss, list(df.columns)))
    if sort_date_col and sort_date_col in df.columns:
        df[sort_date_col] = pd.to_datetime(df[sort_date_col])
        df = df.sort_values(sort_date_col)
    df = df.dropna(subset=feature_cols + ["y"]).reset_index(drop=True)
    X = df[feature_cols].values.astype(np.float64)
    y = df["y"].astype(int).values
    return X, y, len(df)


def scale_pos_weight(y):
    pos = int((y == 1).sum())
    neg = int((y == 0).sum())
    spw = (neg / max(pos, 1)) if pos > 0 else 1.0
    return float(min(max(spw, 1.0), 20.0))


def _json_sanitize(obj):
    if isinstance(obj, dict):
        return {str(k): _json_sanitize(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_json_sanitize(x) for x in obj]
    if isinstance(obj, (np.integer, np.int64, np.int32)):
        return int(obj)
    if isinstance(obj, (np.floating, np.float64, np.float32)):
        return float(obj)
    return obj


def main():
    if os.path.isfile(CSV_PATH_XGB):
        csv_used = CSV_PATH_XGB
        feature_cols = FEATURE_COLS_XGB
        sort_key = "date"
        source_note = "stock_xgb_60m_features.csv（策略 9 维特征）"
    elif os.path.isfile(CSV_PATH_INDICATORS):
        csv_used = CSV_PATH_INDICATORS
        feature_cols = FEATURE_COLS_INDICATORS
        sort_key = "date" if "date" in pd.read_csv(CSV_PATH_INDICATORS, nrows=0).columns else None
        source_note = "stock_with_indicators.csv（技术指标，回退）"
        print("提示: 未找到 %s ，已回退 %s" % (CSV_PATH_XGB, CSV_PATH_INDICATORS))
    else:
        print("找不到: %s 或 %s" % (CSV_PATH_XGB, CSV_PATH_INDICATORS))
        sys.exit(1)

    X, y, n_rows = load_xy(csv_used, feature_cols, sort_date_col=sort_key)
    spw = scale_pos_weight(y)
    fixed = _xgb_fixed_kwargs()
    base = xgb.XGBClassifier(scale_pos_weight=spw, **fixed)

    cv = TimeSeriesSplit(n_splits=N_SPLITS)

    n_combos = int(np.prod([len(v) for v in PARAM_GRID.values()]))
    print("数据源: %s" % source_note)
    print("文件: %s" % os.path.abspath(csv_used))
    print("特征(%d): %s" % (len(feature_cols), feature_cols))
    print("样本数=%d 正类=%d 负类=%d scale_pos_weight=%.4f" % (n_rows, (y == 1).sum(), (y == 0).sum(), spw))
    print("TimeSeriesSplit(n_splits=%d) 评分=%s 参数组合数≈%d" % (N_SPLITS, SCORING, n_combos))

    if RANDOM_SEARCH:
        from sklearn.model_selection import RandomizedSearchCV

        search = RandomizedSearchCV(
            estimator=base,
            param_distributions=PARAM_GRID,
            n_iter=N_ITER,
            scoring=SCORING,
            cv=cv,
            n_jobs=-1,
            verbose=1,
            random_state=42,
        )
    else:
        search = GridSearchCV(
            estimator=base,
            param_grid=PARAM_GRID,
            scoring=SCORING,
            n_jobs=-1,
            verbose=1,
            cv=cv,
        )

    search.fit(X, y)

    best = dict(search.best_params_)
    print("\n========== 最优参数 (CV %s=%.6f) ==========" % (SCORING, search.best_score_))
    for k in sorted(best.keys()):
        print("  %s: %s" % (k, best[k]))

    strategy_snippet = {
        "max_depth": int(best["max_depth"]),
        "n_estimators": int(best["n_estimators"]),
        "learning_rate": float(best["learning_rate"]),
        "subsample": float(best["subsample"]),
        "colsample_bytree": float(best["colsample_bytree"]),
        "random_state": 42,
        "use_label_encoder": False,
        "eval_metric": "logloss",
    }
    print("\n========== 粘贴到 XGBoost159949策略_60m.py 的 XGB_PARAMS ==========")
    print("XGB_PARAMS = {")
    print("    'max_depth': %s," % strategy_snippet["max_depth"])
    print("    'n_estimators': %s," % strategy_snippet["n_estimators"])
    print("    'learning_rate': %s," % strategy_snippet["learning_rate"])
    print("    'subsample': %s," % strategy_snippet["subsample"])
    print("    'colsample_bytree': %s," % strategy_snippet["colsample_bytree"])
    print("    'random_state': 42,")
    print("    'use_label_encoder': False,  # 若 xgboost 报错可删除此行")
    print("    'eval_metric': 'logloss',")
    print("}")
    print("# 实盘训练时策略仍会按样本计算 scale_pos_weight，无需写进 XGB_PARAMS")

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "csv_path": os.path.abspath(csv_used),
        "source_note": source_note,
        "feature_columns": feature_cols,
        "n_samples": int(n_rows),
        "n_splits": N_SPLITS,
        "scoring": SCORING,
        "best_params": _json_sanitize(best),
        "best_cv_score": float(search.best_score_),
        "strategy_XGB_PARAMS": _json_sanitize(strategy_snippet),
    }
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("\n已写入: %s" % OUTPUT_JSON)


if __name__ == "__main__":
    main()
