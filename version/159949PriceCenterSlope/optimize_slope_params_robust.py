# -*- coding: utf-8 -*-
"""159949 价格重心斜率 60m 策略：全样本、带样本外检验的稳健参数搜索。"""
from __future__ import annotations

import itertools
import json
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd


CSV_PATH = Path(r"D:\pythonstrategy\15994960m.csv")
OUT_DIR = Path(__file__).with_name("slope_optimization_output")

INITIAL_CASH = 100_000.0
CHANNEL_STD_MULT = 1.8
K_MAX = 1.0
MAX_ADDON_TIMES = 2
SLOPE_EPS = 1e-8
LOT_SIZE = 100

# 选择参数时采用单边 5bp 摩擦；同时另算零摩擦敏感性。
SELECT_COST_RATE = 0.0005

FAST_VALUES = [4, 6, 8, 10, 12, 14, 16, 18]
SLOW_VALUES = [20, 24, 28, 32, 36, 40, 48, 56]
CHANNEL_VALUES = [12, 15, 18, 21, 24, 28, 32, 36]

STOP_VALUES = [0.03, 0.04, 0.05, 0.06, 0.07, 0.08, 0.10]
K_MIN_VALUES = [0.15, 0.25, 0.35, 0.45, 0.55]
K_DECAY_VALUES = [15, 25, 35, 50, 70]
ADDON_VALUES = [0.0, 0.25, 0.50, 1.00]

TOP_SIGNAL_COUNT = 18


def load_data() -> pd.DataFrame:
    df = pd.read_csv(CSV_PATH)
    df["dt"] = pd.to_datetime(df["time"])
    df = df.sort_values("dt").drop_duplicates(["ts_code", "dt"]).reset_index(drop=True)
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="raise").astype(np.float64)
    df["mid"] = (df["high"] + df["low"]) * 0.5
    df["date"] = df["dt"].dt.normalize()
    df["is_close_bar"] = df["dt"].dt.strftime("%H:%M").eq("15:00")

    # 加仓只使用已完成交易日，避免把当日 15:00 收盘价泄漏给更早的小时线。
    daily_close = df.groupby("date", sort=True)["close"].last()
    prior_ma5 = daily_close.rolling(5, min_periods=5).mean().shift(1)
    df["ma5"] = df["date"].map(prior_ma5)
    return df


def rolling_linreg(y: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    """返回滚动斜率与窗口末端回归值。"""
    length = len(y)
    slope_out = np.full(length, np.nan)
    end_out = np.full(length, np.nan)
    if n < 2 or length < n:
        return slope_out, end_out
    x = np.arange(1, n + 1, dtype=np.float64)
    sum_x = x.sum()
    sum_x2 = np.square(x).sum()
    den = n * sum_x2 - sum_x * sum_x
    sum_y = np.convolve(y, np.ones(n), mode="valid")
    sum_xy = np.convolve(y, x[::-1], mode="valid")
    slope = (n * sum_xy - sum_x * sum_y) / den
    intercept = (sum_y - slope * sum_x) / n
    slope_out[n - 1 :] = slope
    end_out[n - 1 :] = intercept + slope * n
    return slope_out, end_out


def rolling_channel_upper(y: np.ndarray, n: int, mult: float) -> np.ndarray:
    slope, reg_end = rolling_linreg(y, n)
    out = np.full(len(y), np.nan)
    if len(y) < n:
        return out
    x = np.arange(1, n + 1, dtype=np.float64)
    sum_x = x.sum()
    sum_y = np.convolve(y, np.ones(n), mode="valid")
    sum_y2 = np.convolve(np.square(y), np.ones(n), mode="valid")
    sum_xy = np.convolve(y, x[::-1], mode="valid")
    slope_v = slope[n - 1 :]
    intercept = (sum_y - slope_v * sum_x) / n
    sse = sum_y2 - intercept * sum_y - slope_v * sum_xy
    std = np.sqrt(np.maximum(sse / n, 0.0))
    out[n - 1 :] = reg_end[n - 1 :] + mult * std
    return out


def metric_score(m: dict) -> float:
    trade_penalty = max(0, 8 - int(m["trades"])) * 1.5
    return (
        100.0 * float(m["cagr"])
        + 5.0 * float(m["sharpe"])
        - 120.0 * float(m["max_dd"])
        - trade_penalty
    )


def robust_score(train: dict, valid: dict) -> float:
    divergence = abs(float(train["cagr"]) - float(valid["cagr"]))
    negative_penalty = 25.0 if valid["total_return"] < 0 else 0.0
    return (
        0.55 * metric_score(train)
        + 0.45 * metric_score(valid)
        - 20.0 * divergence
        - negative_penalty
    )


def _metrics(
    equity: np.ndarray,
    dates: np.ndarray,
    pnls: list[float],
    exposure_bars: int,
    addon_count: int,
    start_cash: float,
) -> dict:
    if len(equity) == 0:
        raise ValueError("empty equity")
    total_return = float(equity[-1] / start_cash - 1.0)
    elapsed_days = max(1, int((pd.Timestamp(dates[-1]) - pd.Timestamp(dates[0])).days))
    years = elapsed_days / 365.25
    cagr = float((equity[-1] / start_cash) ** (1.0 / years) - 1.0) if equity[-1] > 0 else -1.0
    peak = np.maximum.accumulate(equity)
    max_dd = float(np.max((peak - equity) / np.maximum(peak, 1e-12)))

    daily = pd.Series(equity, index=pd.to_datetime(dates)).groupby(level=0).last()
    daily_ret = daily.pct_change().dropna()
    std = float(daily_ret.std(ddof=1)) if len(daily_ret) > 1 else 0.0
    sharpe = float(daily_ret.mean() / std * math.sqrt(252.0)) if std > 0 else 0.0
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    profit_factor = float(sum(wins) / abs(sum(losses))) if losses else (float("inf") if wins else 0.0)
    return {
        "total_return": total_return,
        "cagr": cagr,
        "sharpe": sharpe,
        "max_dd": max_dd,
        "trades": len(pnls),
        "win_rate": float(len(wins) / len(pnls)) if pnls else 0.0,
        "profit_factor": profit_factor,
        "exposure": float(exposure_bars / len(equity)),
        "addons": int(addon_count),
        "ending_equity": float(equity[-1]),
    }


def backtest(
    df: pd.DataFrame,
    fast: np.ndarray,
    slow: np.ndarray,
    upper: np.ndarray,
    params: dict,
    start: str,
    end: str,
    cost_rate: float,
    return_curve: bool = False,
) -> tuple[dict, pd.DataFrame | None]:
    dt = df["dt"].to_numpy()
    mask = (dt >= np.datetime64(start)) & (dt <= np.datetime64(end))
    idx = np.flatnonzero(mask)
    if not len(idx):
        raise ValueError("No rows in %s ~ %s" % (start, end))
    start_i, end_i = int(idx[0]), int(idx[-1])

    open_ = df["open"].to_numpy()
    high = df["high"].to_numpy()
    low = df["low"].to_numpy()
    close = df["close"].to_numpy()
    ma5 = df["ma5"].to_numpy()
    dates = df["date"].to_numpy()
    close_bar = df["is_close_bar"].to_numpy()

    fast_prev = np.roll(fast, 1)
    slow_prev = np.roll(slow, 1)
    fast_prev[0] = slow_prev[0] = np.nan
    death = (fast < slow - SLOPE_EPS) & (fast_prev >= slow_prev - SLOPE_EPS)

    cash = INITIAL_CASH
    shares = 0
    position_cost = 0.0
    entry_open = 0.0
    high_since = 0.0
    hold_bars = 0
    adaptive_stop = np.nan
    base_shares = 0
    addons = 0
    total_addons = 0
    ma5_below = False
    pending = ""
    pending_volume = 0
    pending_signal_date = None
    pnls: list[float] = []
    exposure_bars = 0
    curve_values: list[float] = []
    curve_dates: list[pd.Timestamp] = []

    def buy(px: float, target: int = 0) -> int:
        nonlocal cash, shares, position_cost
        affordable = int((cash * 0.999) / (px * (1.0 + cost_rate)) / LOT_SIZE) * LOT_SIZE
        volume = affordable if target <= 0 else min(affordable, int(target / LOT_SIZE) * LOT_SIZE)
        if volume < LOT_SIZE:
            return 0
        spend = volume * px * (1.0 + cost_rate)
        cash -= spend
        shares += volume
        position_cost += spend
        return volume

    def sell_all(px: float) -> None:
        nonlocal cash, shares, position_cost
        if shares < LOT_SIZE:
            return
        proceeds = shares * px * (1.0 - cost_rate)
        pnls.append(proceeds - position_cost)
        cash += proceeds
        shares = 0
        position_cost = 0.0

    for i in range(start_i, end_i + 1):
        current_date = dates[i]

        # 15:00 信号在下一交易日第一根 K 的开盘执行。
        if pending and pending_signal_date is not None and current_date > pending_signal_date:
            if pending == "buy":
                was_flat = shares == 0
                bought = buy(open_[i], pending_volume)
                if bought and was_flat:
                    entry_open = high_since = float(open_[i])
                    hold_bars = 0
                    adaptive_stop = high_since - entry_open * params["INITIAL_STOP_PCT"] * K_MAX
                    base_shares = bought
                    addons = 0
                    ma5_below = False
                elif bought:
                    addons += 1
                    total_addons += 1
                    ma5_below = False
            elif pending == "sell" and shares > 0:
                sell_all(open_[i])
                entry_open = high_since = 0.0
                hold_bars = 0
                adaptive_stop = np.nan
                base_shares = addons = 0
                ma5_below = False
            pending = ""
            pending_volume = 0
            pending_signal_date = None

        if shares > 0:
            exposure_bars += 1
            hold_bars += 1
            high_since = max(high_since, float(high[i]))
            t = min(1.0, hold_bars / max(1, params["K_DECAY_BARS"]))
            k = K_MAX - t * (K_MAX - params["K_MIN"])
            new_stop = high_since - entry_open * params["INITIAL_STOP_PCT"] * k
            adaptive_stop = new_stop if np.isnan(adaptive_stop) else max(adaptive_stop, new_stop)

            exit_signal = bool(low[i] <= adaptive_stop or death[i])
            if exit_signal:
                if close_bar[i]:
                    pending = "sell"
                    pending_volume = shares
                    pending_signal_date = current_date
                else:
                    sell_all(close[i])
                    entry_open = high_since = 0.0
                    hold_bars = 0
                    adaptive_stop = np.nan
                    base_shares = addons = 0
                    ma5_below = False
            elif (
                params["ADDON_VOLUME_RATIO"] > 0
                and base_shares >= LOT_SIZE
                and addons < MAX_ADDON_TIMES
                and not np.isnan(ma5[i])
            ):
                avg_cost = position_cost / shares if shares else 0.0
                if close[i] < ma5[i]:
                    ma5_below = True
                elif ma5_below and close[i] > ma5[i] and close[i] > avg_cost > 0:
                    target = int(base_shares * params["ADDON_VOLUME_RATIO"] / LOT_SIZE) * LOT_SIZE
                    if close_bar[i]:
                        pending = "buy"
                        pending_volume = target
                        pending_signal_date = current_date
                    else:
                        added = buy(close[i], target)
                        if added:
                            addons += 1
                            total_addons += 1
                            ma5_below = False
        elif (
            not np.isnan(slow[i])
            and not np.isnan(upper[i])
            and slow[i] > SLOPE_EPS
            and close[i] > upper[i]
        ):
            if close_bar[i]:
                pending = "buy"
                pending_volume = 0
                pending_signal_date = current_date
            else:
                bought = buy(close[i])
                if bought:
                    # 与策略 _on_new_entry(ind['open'], bought) 保持一致。
                    entry_open = high_since = float(open_[i])
                    hold_bars = 0
                    adaptive_stop = high_since - entry_open * params["INITIAL_STOP_PCT"] * K_MAX
                    base_shares = bought
                    addons = 0
                    ma5_below = False

        equity = cash + shares * close[i]
        curve_dates.append(pd.Timestamp(dt[i]))
        curve_values.append(float(equity))

    equity_arr = np.asarray(curve_values, dtype=np.float64)
    metric = _metrics(
        equity_arr,
        np.asarray([d.normalize() for d in curve_dates], dtype="datetime64[ns]"),
        pnls,
        exposure_bars,
        total_addons,
        INITIAL_CASH,
    )
    curve = None
    if return_curve:
        curve = pd.DataFrame({"dt": curve_dates, "equity": curve_values})
    return metric, curve


def rounded_metrics(m: dict) -> dict:
    out = {}
    for key, value in m.items():
        if isinstance(value, float):
            out[key] = None if not np.isfinite(value) else round(value, 6)
        else:
            out[key] = value
    return out


def main() -> None:
    started = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    df = load_data()
    mid = df["mid"].to_numpy()

    slope_cache = {n: rolling_linreg(mid, n)[0] for n in sorted(set(FAST_VALUES + SLOW_VALUES))}
    channel_cache = {
        n: rolling_channel_upper(mid, n, CHANNEL_STD_MULT) for n in CHANNEL_VALUES
    }

    train_window = ("2020-01-02", "2023-12-31 23:59:59")
    valid_window = ("2024-01-01", "2024-12-31 23:59:59")
    test_window = ("2025-01-01", "2026-04-03 23:59:59")
    full_window = ("2020-01-02", "2026-04-03 23:59:59")

    default_risk = {
        "INITIAL_STOP_PCT": 0.06,
        "K_MIN": 0.25,
        "K_DECAY_BARS": 35,
        "ADDON_VOLUME_RATIO": 0.0,
    }

    signal_rows = []
    signal_combos = [
        (f, s, ch)
        for f, s, ch in itertools.product(FAST_VALUES, SLOW_VALUES, CHANNEL_VALUES)
        if f < s
    ]
    for f, s, ch in signal_combos:
        params = {
            "FAST_LEN": f,
            "SLOW_LEN": s,
            "CHANNEL_LEN": ch,
            **default_risk,
        }
        train, _ = backtest(
            df, slope_cache[f], slope_cache[s], channel_cache[ch], params,
            *train_window, SELECT_COST_RATE,
        )
        valid, _ = backtest(
            df, slope_cache[f], slope_cache[s], channel_cache[ch], params,
            *valid_window, SELECT_COST_RATE,
        )
        signal_rows.append({**params, "robust_score": robust_score(train, valid)})
    signal_df = pd.DataFrame(signal_rows).sort_values("robust_score", ascending=False)
    signal_df.to_csv(OUT_DIR / "signal_stage_results.csv", index=False, encoding="utf-8-sig")

    risk_rows = []
    top_signals = signal_df.head(TOP_SIGNAL_COUNT)
    risk_grid = list(itertools.product(STOP_VALUES, K_MIN_VALUES, K_DECAY_VALUES, ADDON_VALUES))
    for _, sig in top_signals.iterrows():
        f, s, ch = int(sig.FAST_LEN), int(sig.SLOW_LEN), int(sig.CHANNEL_LEN)
        for stop, k_min, decay, addon in risk_grid:
            params = {
                "FAST_LEN": f,
                "SLOW_LEN": s,
                "CHANNEL_LEN": ch,
                "INITIAL_STOP_PCT": stop,
                "K_MIN": k_min,
                "K_DECAY_BARS": decay,
                "ADDON_VOLUME_RATIO": addon,
            }
            train, _ = backtest(
                df, slope_cache[f], slope_cache[s], channel_cache[ch], params,
                *train_window, SELECT_COST_RATE,
            )
            valid, _ = backtest(
                df, slope_cache[f], slope_cache[s], channel_cache[ch], params,
                *valid_window, SELECT_COST_RATE,
            )
            risk_rows.append({
                **params,
                "robust_score": robust_score(train, valid),
                "train_return": train["total_return"],
                "train_cagr": train["cagr"],
                "train_sharpe": train["sharpe"],
                "train_max_dd": train["max_dd"],
                "train_trades": train["trades"],
                "valid_return": valid["total_return"],
                "valid_cagr": valid["cagr"],
                "valid_sharpe": valid["sharpe"],
                "valid_max_dd": valid["max_dd"],
                "valid_trades": valid["trades"],
                "addons": train["addons"] + valid["addons"],
            })

    risk_df = pd.DataFrame(risk_rows).sort_values("robust_score", ascending=False)
    risk_df.to_csv(OUT_DIR / "risk_stage_results.csv", index=False, encoding="utf-8-sig")

    # 多个 ADDON 值可能完全等价；在分数相同区域优先 0，减少无效复杂度。
    choice = risk_df.sort_values(
        ["robust_score", "ADDON_VOLUME_RATIO", "valid_max_dd"],
        ascending=[False, True, True],
    ).iloc[0]
    best = {
        "FAST_LEN": int(choice.FAST_LEN),
        "SLOW_LEN": int(choice.SLOW_LEN),
        "CHANNEL_LEN": int(choice.CHANNEL_LEN),
        "INITIAL_STOP_PCT": float(choice.INITIAL_STOP_PCT),
        "K_MIN": float(choice.K_MIN),
        "K_DECAY_BARS": int(choice.K_DECAY_BARS),
        "ADDON_VOLUME_RATIO": float(choice.ADDON_VOLUME_RATIO),
    }
    f, s, ch = best["FAST_LEN"], best["SLOW_LEN"], best["CHANNEL_LEN"]

    metrics = {}
    for name, window in [
        ("train_2020_2023", train_window),
        ("validation_2024", valid_window),
        ("holdout_2025_2026", test_window),
        ("full_2020_2026", full_window),
    ]:
        m, curve = backtest(
            df, slope_cache[f], slope_cache[s], channel_cache[ch], best,
            *window, SELECT_COST_RATE, return_curve=True,
        )
        metrics[name] = rounded_metrics(m)
        curve.to_csv(OUT_DIR / ("%s_equity.csv" % name), index=False, encoding="utf-8-sig")

    zero_cost, _ = backtest(
        df, slope_cache[f], slope_cache[s], channel_cache[ch], best,
        *full_window, 0.0,
    )
    high_cost, _ = backtest(
        df, slope_cache[f], slope_cache[s], channel_cache[ch], best,
        *full_window, 0.001,
    )

    # 邻域稳定性：围绕入选参数保留最接近的候选，用于判断是否为孤立尖峰。
    neighborhood = risk_df[
        (risk_df["FAST_LEN"].sub(f).abs() <= 4)
        & (risk_df["SLOW_LEN"].sub(s).abs() <= 8)
        & (risk_df["CHANNEL_LEN"].sub(ch).abs() <= 6)
        & (risk_df["INITIAL_STOP_PCT"].sub(best["INITIAL_STOP_PCT"]).abs() <= 0.02)
        & (risk_df["K_MIN"].sub(best["K_MIN"]).abs() <= 0.10)
        & (risk_df["K_DECAY_BARS"].sub(best["K_DECAY_BARS"]).abs() <= 20)
    ].copy()
    neighborhood.head(100).to_csv(
        OUT_DIR / "best_neighborhood.csv", index=False, encoding="utf-8-sig"
    )

    summary = {
        "source": str(CSV_PATH),
        "data_rows": int(len(df)),
        "data_period": [str(df["dt"].min()), str(df["dt"].max())],
        "selection_cost_rate_per_side": SELECT_COST_RATE,
        "fixed_parameters": {
            "CHANNEL_STD_MULT": CHANNEL_STD_MULT,
            "K_MAX": K_MAX,
            "DAILY_MA5": 5,
            "MAX_ADDON_TIMES": MAX_ADDON_TIMES,
        },
        "search_counts": {
            "signal_combinations": len(signal_combos),
            "top_signals_risk_refined": TOP_SIGNAL_COUNT,
            "risk_combinations_per_signal": len(risk_grid),
            "risk_evaluations": len(risk_rows),
        },
        "recommended": best,
        "metrics": metrics,
        "friction_sensitivity_full_sample": {
            "zero_cost": rounded_metrics(zero_cost),
            "5bp_per_side": metrics["full_2020_2026"],
            "10bp_per_side": rounded_metrics(high_cost),
        },
        "addon_identification": {
            "selected_addon_events": int(metrics["full_2020_2026"]["addons"]),
            "note": "策略初始仓位接近满仓；若无实际加仓成交，ADDON_VOLUME_RATIO 无法由该回测识别，建议设 0。",
        },
        "runtime_seconds": round(time.time() - started, 2),
    }
    (OUT_DIR / "optimization_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
