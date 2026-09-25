# -*- coding: utf-8 -*-
"""
基于 15994960m.csv 对 Dual Thrust V2 做网格搜索：
  DUAL_PERIOD（Range 窗口，单位：根 60m K）
  K1、K2（上下轨系数）
  可选：ATR_PERIOD、ATR_STOP_N、STRUCT_LOW_BARS、MA 快慢线、退出冷却

逻辑按 version/dual_thrust策略/20260726_v2_dual_thrust策略.py：
  Range = max(HH-LC, HC-LL)；日开盘价为当日首根 K 的 open；
  BuyLine = day_open + K1*Range.shift(1)，SellLine = day_open - K2*Range.shift(1)；
  close > BuyLine 且趋势过滤通过才做多；low < SellLine 先平仓；
  之后按 max(持仓期最高收盘 - ATR_STOP_N*Wilder ATR, 近 STRUCT_LOW_BARS 根最低价) 跟踪止损；
  成交价用当根收盘价；T+1：当日买入份额当日不可卖（跨自然日清零 bought_today）；
  卖出成交后开启 COOLDOWN_BARS_AFTER_EXIT 根冷却。

用法：
  python dual_thrust_optimize_159949.py
  python dual_thrust_optimize_159949.py --quick
  python dual_thrust_optimize_159949.py --csv 15994960m.csv --top 30
  python dual_thrust_optimize_159949.py --out-json my_result.json
  python dual_thrust_optimize_159949.py --atr-periods 14,18,22 --atr-stop-ns 3,4,5 --struct-low-bars 10,20

结果默认写入脚本同目录 dual_thrust_optimize_result.json（可用 --out-json 指定；--json-full 写入全部参数组合，文件较大）。

--quick：粗网格；默认固定 V2 风控参数，仅搜索 period/K，避免一上来过拟合风控参数。

--symmetric：只搜 K1=K2，组合数再除以约 K 的个数（适合上下轨同系数）。

Numba 加速（本脚本已写好，安装即可用）：
  1) pip install numba
  2) 运行后日志里应出现「Numba: on」；若为 off，说明当前 Python 未加载到 numba。
  3) 回测热点函数 _backtest_core 已用 @njit(cache=True) 编译；首次运行会对该函数做 LLVM 编译（可能数秒），
     之后同机同版本会读磁盘缓存，网格搜索里数千次调用都会走机器码。
  4) 若仍慢，瓶颈多在「参数组数 × summarize」或 pandas rolling，可再加 --quick / --symmetric 减组合数。
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
from datetime import datetime

import numpy as np
import pandas as pd

try:
    from numba import njit

    HAS_NUMBA = True
except Exception:
    HAS_NUMBA = False

    def njit(*args, **kwargs):
        def deco(fn):
            return fn

        return deco


INITIAL_CASH = 100_000.0
FEE_RATE = 0.00025
DAYS_PER_YEAR = 252
BARS_PER_YEAR = 5 * DAYS_PER_YEAR
DEFAULT_ATR_PERIOD = 18
DEFAULT_ATR_STOP_N = 5.0
DEFAULT_STRUCT_LOW_BARS = 20
DEFAULT_TREND_FAST = 10
DEFAULT_TREND_SLOW = 20
DEFAULT_COOLDOWN_BARS = 2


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
QMT_SLOTS = ("1030", "1130", "1400", "1500")


def load_ohlcv_csv(path: str) -> pd.DataFrame:
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except (UnicodeDecodeError, UnicodeError):
        df = pd.read_csv(path, encoding="gbk")
    if "time" not in df.columns:
        df = df.rename(columns=_COL_MAP_CN)
    if "time" not in df.columns:
        raise ValueError("CSV 需包含 time 列（或 日期+时间）")
    if "date" in df.columns:
        t = df["time"].astype(str).str.strip()
        if not t.str.contains("/").any() and not t.str.contains("-").any():
            df["time"] = df["date"].astype(str).str.strip() + " " + t
    df["time"] = pd.to_datetime(df["time"])
    df = df.sort_values("time").reset_index(drop=True)
    for c in ("open", "high", "low", "close"):
        if c not in df.columns:
            raise ValueError("CSV 需包含 open/high/low/close")
        df[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
    hhmm = df["time"].dt.strftime("%H%M")
    keep = hhmm.isin(QMT_SLOTS)
    dropped = int((~keep).sum())
    df = df.loc[keep].reset_index(drop=True)
    if dropped:
        print("已剔除非 QMT 60m 时点 %d 根" % dropped)
    return df


def precompute_range_arrays(df: pd.DataFrame, period: int):
    """每个 period 只算一次：rolling Range 与 day_open、交易日整数。"""
    high = df["high"].to_numpy(dtype=np.float64)
    low = df["low"].to_numpy(dtype=np.float64)
    close = df["close"].to_numpy(dtype=np.float64)
    n = len(df)
    HH = df["high"].rolling(period, min_periods=period).max().to_numpy()
    LC = df["close"].rolling(period, min_periods=period).min().to_numpy()
    HC = df["close"].rolling(period, min_periods=period).max().to_numpy()
    LL = df["low"].rolling(period, min_periods=period).min().to_numpy()
    rng = np.maximum(HH - LC, HC - LL)
    rng_prev = np.empty(n, dtype=np.float64)
    rng_prev[0] = np.nan
    if n > 1:
        rng_prev[1:] = rng[:-1]
    day_key = df["time"].dt.strftime("%Y%m%d")
    day_open = df.groupby(day_key, sort=False)["open"].transform("first").to_numpy(dtype=np.float64)
    day_i = df["time"].dt.strftime("%Y%m%d").astype(int).to_numpy()
    return day_i, high, low, close, day_open, rng_prev


def compute_atr_wilder_np(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int) -> np.ndarray:
    """Wilder ATR, matching the V2 strategy helper."""
    high = np.asarray(high, dtype=np.float64)
    low = np.asarray(low, dtype=np.float64)
    close = np.asarray(close, dtype=np.float64)
    n = len(close)
    tr = np.full(n, np.nan, dtype=np.float64)
    if n == 0:
        return tr
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    atr = np.full(n, np.nan, dtype=np.float64)
    if n < period:
        return atr
    atr[period - 1] = float(np.nanmean(tr[:period]))
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
    return atr


def _parse_number_grid(spec: str, cast):
    """Parse comma lists or start:stop:step ranges for CLI grid parameters."""
    raw = str(spec or "").strip()
    if not raw:
        return []
    values = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        bits = [x.strip() for x in part.split(":")]
        if len(bits) == 3:
            start, stop, step = map(float, bits)
            if step == 0:
                raise ValueError("网格步长不能为 0: %s" % part)
            x = start
            if step > 0:
                while x <= stop + 1e-12:
                    values.append(cast(x))
                    x += step
            else:
                while x >= stop - 1e-12:
                    values.append(cast(x))
                    x += step
        else:
            values.append(cast(float(part)))
    out = []
    seen = set()
    for v in values:
        key = round(float(v), 10)
        if key in seen:
            continue
        seen.add(key)
        out.append(v)
    return out


def _parse_int_grid(spec: str):
    return [int(round(x)) for x in _parse_number_grid(spec, lambda v: int(round(v)))]


def _parse_float_grid(spec: str):
    return [float(x) for x in _parse_number_grid(spec, float)]


@njit(cache=True)
def _backtest_core(
    day_i: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    bl: np.ndarray,
    sl: np.ndarray,
    atr: np.ndarray,
    cash0: float,
    fee: float,
    atr_stop_n: float,
    struct_low_bars: int,
    trend_fast: int,
    trend_slow: int,
    cooldown_bars: int,
):
    n = len(c)
    cash = cash0
    pos = 0
    bought_today = 0
    prev_day = -1
    n_trades = 0
    cooldown_left = 0
    highest_close = np.nan
    eq = np.empty(n, dtype=np.float64)

    for i in range(n):
        di = day_i[i]
        if prev_day >= 0 and di != prev_day:
            bought_today = 0
        prev_day = di

        hi = h[i]
        lo = l[i]
        ci = c[i]
        bline = bl[i]
        sline = sl[i]
        if np.isnan(bline) or np.isnan(sline):
            eq[i] = cash + pos * ci
            continue

        exited_this_bar = False
        sellable = pos - bought_today

        # V2 sell order: Dual Thrust lower band first, ATR trailing stop second.
        sig_sell = (pos > 0) and (lo < sline)
        if sig_sell and sellable >= 100:
            vol = (sellable // 100) * 100
            fee_c = vol * ci * fee
            cash = cash + vol * ci - fee_c
            pos = pos - vol
            n_trades += 1
            exited_this_bar = True
            if pos <= 0:
                highest_close = np.nan
                cooldown_left = max(cooldown_left, cooldown_bars)

        sellable = pos - bought_today
        if (not exited_this_bar) and pos > 0:
            if np.isnan(highest_close):
                highest_close = ci
            elif ci > highest_close:
                highest_close = ci

            atr_curr = atr[i]
            start = i - struct_low_bars
            if start < 0:
                start = 0
            struct_low = lo
            if i > start:
                struct_low = l[start]
                for j in range(start + 1, i):
                    if l[j] < struct_low:
                        struct_low = l[j]

            effective_stop = struct_low
            if not np.isnan(atr_curr):
                atr_line = highest_close - atr_stop_n * atr_curr
                if atr_line > effective_stop:
                    effective_stop = atr_line

            if lo <= effective_stop and sellable >= 100:
                vol = (sellable // 100) * 100
                fee_c = vol * ci * fee
                cash = cash + vol * ci - fee_c
                pos = pos - vol
                n_trades += 1
                exited_this_bar = True
                if pos <= 0:
                    highest_close = np.nan
                    cooldown_left = max(cooldown_left, cooldown_bars)

        cooldown_active = False
        if (not exited_this_bar) and pos <= 0 and cooldown_left > 0:
            cooldown_active = True
            cooldown_left -= 1

        sig_buy = (not exited_this_bar) and pos <= 0 and (ci > bline) and (not cooldown_active)
        if sig_buy:
            trend_ok = True
            need = trend_fast
            if trend_slow > need:
                need = trend_slow
            if trend_fast > 0 and trend_slow > 0:
                if i + 1 < need:
                    trend_ok = False
                else:
                    fast_sum = 0.0
                    for j in range(i - trend_fast + 1, i + 1):
                        fast_sum += c[j]
                    slow_sum = 0.0
                    for j in range(i - trend_slow + 1, i + 1):
                        slow_sum += c[j]
                    fast_ma = fast_sum / trend_fast
                    slow_ma = slow_sum / trend_slow
                    trend_ok = ci > fast_ma and fast_ma > slow_ma

            if trend_ok:
                max_sh = int(cash / ci / 100) * 100
                if max_sh >= 100:
                    cost = max_sh * ci
                    fee_c = cost * fee
                    if cash >= cost + fee_c:
                        cash = cash - cost - fee_c
                        pos = pos + max_sh
                        bought_today = bought_today + max_sh
                        highest_close = ci
                        cooldown_left = 0
                        n_trades += 1

        eq[i] = cash + pos * ci
    return eq, n_trades


def backtest_from_arrays(
    day_i: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    day_open: np.ndarray,
    rng_prev: np.ndarray,
    atr: np.ndarray,
    k1: float,
    k2: float,
    initial_cash: float,
    fee_rate: float,
    atr_stop_n: float,
    struct_low_bars: int,
    trend_fast: int,
    trend_slow: int,
    cooldown_bars: int,
):
    bl = day_open + k1 * rng_prev
    sl = day_open - k2 * rng_prev
    eq, n_trades = _backtest_core(
        day_i,
        h,
        l,
        c,
        bl,
        sl,
        atr,
        initial_cash,
        fee_rate,
        atr_stop_n,
        struct_low_bars,
        trend_fast,
        trend_slow,
        cooldown_bars,
    )
    return eq, n_trades, bl, sl


def _daily_last_equity(eq: np.ndarray, day_i: np.ndarray) -> np.ndarray:
    """按交易日取每根 K 序列的「当日最后一根」权益（纯 NumPy，避免每组 groupby）。"""
    eq = np.asarray(eq, dtype=np.float64)
    day_i = np.asarray(day_i, dtype=np.int64)
    n = len(eq)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    last_idx = np.r_[np.flatnonzero(np.diff(day_i) != 0), n - 1]
    return eq[last_idx]


def summarize(eq: np.ndarray, day_i: np.ndarray, n_trades: int) -> dict:
    eq = np.asarray(eq, dtype=np.float64)
    total_ret = eq[-1] / eq[0] - 1.0 if eq[0] > 0 else 0.0
    peak = np.maximum.accumulate(eq)
    dd = (peak - eq) / np.where(peak > 0, peak, 1.0)
    max_dd = float(dd.max()) if len(dd) else 0.0

    rets = np.diff(eq) / np.where(eq[:-1] > 0, eq[:-1], np.nan)
    rets = rets[np.isfinite(rets)]
    if len(rets) > 1 and rets.std() > 1e-12:
        sharpe_bar = float(rets.mean() / rets.std() * np.sqrt(BARS_PER_YEAR))
    else:
        sharpe_bar = 0.0

    daily_eq = _daily_last_equity(eq, day_i)
    if len(daily_eq) > 2:
        dr = np.diff(daily_eq) / np.where(daily_eq[:-1] > 0, daily_eq[:-1], np.nan)
        dr = dr[np.isfinite(dr)]
        if len(dr) > 1 and dr.std() > 1e-12:
            sharpe_daily = float(dr.mean() / dr.std() * np.sqrt(DAYS_PER_YEAR))
        else:
            sharpe_daily = 0.0
    else:
        sharpe_daily = 0.0

    return {
        "final_equity": float(eq[-1]),
        "total_return": float(total_ret),
        "max_drawdown": max_dd,
        "sharpe_bar": sharpe_bar,
        "sharpe_daily": sharpe_daily,
        "n_trades": int(n_trades),
        "n_bars": len(eq),
    }


def grid_search(
    df: pd.DataFrame,
    periods,
    k_pairs,
    atr_periods,
    atr_stop_ns,
    struct_low_bars_list,
    trend_fast_list,
    trend_slow_list,
    cooldown_bars_list,
    initial_cash: float,
    fee_rate: float,
    objective: str,
):
    rows = []
    for period in periods:
        day_i, h, l, c, day_open, rng_prev = precompute_range_arrays(df, period)
        atr_by_period = {int(ap): compute_atr_wilder_np(h, l, c, int(ap)) for ap in atr_periods}
        for atr_period in atr_periods:
            atr = atr_by_period[int(atr_period)]
            for struct_low_bars in struct_low_bars_list:
                for trend_fast in trend_fast_list:
                    for trend_slow in trend_slow_list:
                        if int(trend_fast) >= int(trend_slow):
                            continue
                        for cooldown_bars in cooldown_bars_list:
                            for atr_stop_n in atr_stop_ns:
                                for k1, k2 in k_pairs:
                                    eq, n_trades, _, _ = backtest_from_arrays(
                                        day_i,
                                        h,
                                        l,
                                        c,
                                        day_open,
                                        rng_prev,
                                        atr,
                                        k1,
                                        k2,
                                        initial_cash,
                                        fee_rate,
                                        float(atr_stop_n),
                                        int(struct_low_bars),
                                        int(trend_fast),
                                        int(trend_slow),
                                        int(cooldown_bars),
                                    )
                                    stats = summarize(eq, day_i, n_trades)
                                    stats["period"] = int(period)
                                    stats["k1"] = float(k1)
                                    stats["k2"] = float(k2)
                                    stats["atr_period"] = int(atr_period)
                                    stats["atr_stop_n"] = float(atr_stop_n)
                                    stats["struct_low_bars"] = int(struct_low_bars)
                                    stats["trend_fast"] = int(trend_fast)
                                    stats["trend_slow"] = int(trend_slow)
                                    stats["cooldown_bars"] = int(cooldown_bars)
                                    rows.append(stats)
    out = pd.DataFrame(rows)
    if objective == "sharpe_daily":
        key = "sharpe_daily"
    elif objective == "sharpe_bar":
        key = "sharpe_bar"
    elif objective == "return":
        key = "total_return"
    elif objective == "calmar":
        out["calmar"] = out["total_return"] / out["max_drawdown"].replace(0, np.nan)
        key = "calmar"
    else:
        key = "sharpe_daily"
    out = out.sort_values(key, ascending=False, na_position="last")
    return out


def main():
    ap = argparse.ArgumentParser(description="Dual Thrust 参数网格搜索 (159949 60m CSV)")
    ap.add_argument("--csv", default="15994960m.csv", help="OHLCV CSV 路径")
    ap.add_argument("--top", type=int, default=25, help="输出前 N 组")
    ap.add_argument("--cash", type=float, default=INITIAL_CASH, help="初始资金")
    ap.add_argument("--fee", type=float, default=FEE_RATE, help="单边费率")
    ap.add_argument(
        "--objective",
        choices=("sharpe_daily", "sharpe_bar", "return", "calmar"),
        default="sharpe_daily",
        help="排序目标",
    )
    ap.add_argument(
        "--period-min",
        type=int,
        default=5,
        help="与 period-max、period-step 共同决定 period 列表",
    )
    ap.add_argument("--period-max", type=int, default=20)
    ap.add_argument(
        "--period-step",
        type=int,
        default=1,
        help="period 步长，例如 2 表示 5,7,9,... 减少组合数",
    )
    ap.add_argument("--k-min", type=float, default=0.3)
    ap.add_argument("--k-max", type=float, default=1.0)
    ap.add_argument(
        "--k-step",
        type=float,
        default=0.1,
        help="K1/K2 步长",
    )
    ap.add_argument(
        "--quick",
        action="store_true",
        help="粗网格：period 5~15 步长 2，K 0.3~1.0 步长 0.2",
    )
    ap.add_argument("--atr-periods", default=str(DEFAULT_ATR_PERIOD), help="ATR_PERIOD 网格，如 14,18,22 或 10:30:2")
    ap.add_argument("--atr-stop-ns", default=str(DEFAULT_ATR_STOP_N), help="ATR_STOP_N 网格，如 3,4,5 或 2.5:5:0.5")
    ap.add_argument("--struct-low-bars", default=str(DEFAULT_STRUCT_LOW_BARS), help="STRUCT_LOW_BARS 网格，如 10,20,30")
    ap.add_argument("--trend-fast-list", default=str(DEFAULT_TREND_FAST), help="趋势过滤快线 MA 网格；需小于慢线")
    ap.add_argument("--trend-slow-list", default=str(DEFAULT_TREND_SLOW), help="趋势过滤慢线 MA 网格")
    ap.add_argument("--cooldown-bars-list", default=str(DEFAULT_COOLDOWN_BARS), help="卖出后的冷却 K 数网格，如 0,1,2")
    ap.add_argument(
        "--symmetric",
        action="store_true",
        help="只搜索 K1=K2（一对系数），组合数约为原来的 1/(K 网格长度)",
    )
    ap.add_argument(
        "--out-json",
        default="",
        metavar="PATH",
        help="将结果写入 JSON；默认脚本目录下 dual_thrust_optimize_result.json；传 none 跳过",
    )
    ap.add_argument(
        "--json-full",
        action="store_true",
        help="JSON 中额外包含全部参数组合 all_results（行数多、文件大）",
    )
    args = ap.parse_args()

    if args.quick:
        args.period_min = 5
        args.period_max = 15
        args.period_step = 2
        args.k_min = 0.3
        args.k_max = 1.0
        args.k_step = 0.2

    atr_periods = _parse_int_grid(args.atr_periods)
    atr_stop_ns = _parse_float_grid(args.atr_stop_ns)
    struct_low_bars_list = _parse_int_grid(args.struct_low_bars)
    trend_fast_list = _parse_int_grid(args.trend_fast_list)
    trend_slow_list = _parse_int_grid(args.trend_slow_list)
    cooldown_bars_list = _parse_int_grid(args.cooldown_bars_list)
    if not all([atr_periods, atr_stop_ns, struct_low_bars_list, trend_fast_list, trend_slow_list, cooldown_bars_list]):
        raise ValueError("V2 参数网格不能为空")

    base = os.path.dirname(os.path.abspath(__file__))
    path = args.csv if os.path.isabs(args.csv) else os.path.join(base, args.csv)
    if not os.path.isfile(path):
        print("找不到文件: %s" % path)
        sys.exit(1)

    df = load_ohlcv_csv(path)
    ps = max(1, int(args.period_step))
    periods = list(range(args.period_min, args.period_max + 1, ps))
    if periods and periods[-1] != args.period_max and args.period_max >= args.period_min:
        if args.period_max not in periods:
            periods.append(args.period_max)
    k_list = []
    x = args.k_min
    while x <= args.k_max + 1e-9:
        k_list.append(round(x, 4))
        x += args.k_step

    if args.symmetric:
        k_pairs = [(k, k) for k in k_list]
    else:
        k_pairs = list(itertools.product(k_list, k_list))

    n_grid = (
        len(periods)
        * len(k_pairs)
        * len(atr_periods)
        * len(atr_stop_ns)
        * len(struct_low_bars_list)
        * len(trend_fast_list)
        * len(trend_slow_list)
        * len(cooldown_bars_list)
    )
    print(
        "数据: %s | 行数=%d | 区间=%s ~ %s"
        % (path, len(df), df["time"].iloc[0], df["time"].iloc[-1])
    )
    print(
        "Numba: %s | period 列表=%s | K 网格=%s | ATR=%s×%s | 结构低=%s | MA=%s/%s | 冷却=%s | symmetric=%s | 共 %d 组 | 初始资金=%.0f | 费率=%.5f | 目标=%s"
        % (
            "on" if HAS_NUMBA else "off",
            periods,
            k_list,
            atr_periods,
            atr_stop_ns,
            struct_low_bars_list,
            trend_fast_list,
            trend_slow_list,
            cooldown_bars_list,
            args.symmetric,
            n_grid,
            args.cash,
            args.fee,
            args.objective,
        )
    )
    if HAS_NUMBA:
        print(
            "Numba 说明: 回测循环 _backtest_core 已 JIT；首次运行会编译数秒，之后使用磁盘缓存(cache)。"
        )

    result = grid_search(
        df,
        periods,
        k_pairs,
        atr_periods,
        atr_stop_ns,
        struct_low_bars_list,
        trend_fast_list,
        trend_slow_list,
        cooldown_bars_list,
        initial_cash=args.cash,
        fee_rate=args.fee,
        objective=args.objective,
    )

    cols = [
        "period",
        "k1",
        "k2",
        "atr_period",
        "atr_stop_n",
        "struct_low_bars",
        "trend_fast",
        "trend_slow",
        "cooldown_bars",
        "total_return",
        "max_drawdown",
        "sharpe_daily",
        "sharpe_bar",
        "final_equity",
        "n_trades",
    ]
    if "calmar" in result.columns:
        cols.insert(4, "calmar")
    print("\n=== Top %d ===" % args.top)
    pd.set_option("display.width", 220)
    pd.set_option("display.max_columns", 20)
    print(result[cols].head(args.top).to_string(index=False))

    best = result.iloc[0]
    print(
        "\n【样本内最优】period=%d, K1=%.4f, K2=%.4f, ATR=%d×%.2f, 结构低=%d, MA=%d/%d, 冷却=%d | 总收益=%.2f%% | 最大回撤=%.2f%% | 日Sharpe=%.4f | 交易次数=%d"
        % (
            int(best["period"]),
            float(best["k1"]),
            float(best["k2"]),
            int(best["atr_period"]),
            float(best["atr_stop_n"]),
            int(best["struct_low_bars"]),
            int(best["trend_fast"]),
            int(best["trend_slow"]),
            int(best["cooldown_bars"]),
            float(best["total_return"]) * 100,
            float(best["max_drawdown"]) * 100,
            float(best["sharpe_daily"]),
            int(best["n_trades"]),
        )
    )
    print(
        "\n提示：样本内最优易过拟合；建议用滚动/外推样本或缩小网格做稳健性检验。"
    )

    _write_result_json(
        args=args,
        csv_path=path,
        df=df,
        periods=periods,
        k_list=k_list,
        n_grid=n_grid,
        atr_periods=atr_periods,
        atr_stop_ns=atr_stop_ns,
        struct_low_bars_list=struct_low_bars_list,
        trend_fast_list=trend_fast_list,
        trend_slow_list=trend_slow_list,
        cooldown_bars_list=cooldown_bars_list,
        result=result,
        cols=cols,
        top_n=args.top,
        json_full=args.json_full,
        out_json_arg=args.out_json,
        base_dir=base,
    )


def _write_result_json(
    args,
    csv_path,
    df,
    periods,
    k_list,
    n_grid,
    atr_periods,
    atr_stop_ns,
    struct_low_bars_list,
    trend_fast_list,
    trend_slow_list,
    cooldown_bars_list,
    result,
    cols,
    top_n,
    json_full,
    out_json_arg,
    base_dir,
):
    out_arg = (out_json_arg or "").strip().lower()
    if out_arg in ("none", "no", "off", "false", "0", "-"):
        return
    if out_json_arg and out_arg not in ("none", "no", "off", "false", "0", "-"):
        out_path = out_json_arg
        if not os.path.isabs(out_path):
            out_path = os.path.join(base_dir, out_path)
    else:
        out_path = os.path.join(base_dir, "dual_thrust_optimize_result.json")

    top_df = result[cols].head(top_n)
    best_row = result.iloc[0]

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "meta": {
            "csv": os.path.abspath(csv_path),
            "n_bars": int(len(df)),
            "time_start": str(df["time"].iloc[0]),
            "time_end": str(df["time"].iloc[-1]),
            "objective": args.objective,
            "initial_cash": float(args.cash),
            "fee_rate": float(args.fee),
            "numba": bool(HAS_NUMBA),
            "n_grid": int(n_grid),
            "periods": [int(p) for p in periods],
            "k_grid": [float(k) for k in k_list],
            "atr_periods": [int(x) for x in atr_periods],
            "atr_stop_ns": [float(x) for x in atr_stop_ns],
            "struct_low_bars_list": [int(x) for x in struct_low_bars_list],
            "trend_fast_list": [int(x) for x in trend_fast_list],
            "trend_slow_list": [int(x) for x in trend_slow_list],
            "cooldown_bars_list": [int(x) for x in cooldown_bars_list],
            "symmetric": bool(args.symmetric),
            "quick": bool(args.quick),
            "period_min": int(args.period_min),
            "period_max": int(args.period_max),
            "period_step": int(args.period_step),
            "k_min": float(args.k_min),
            "k_max": float(args.k_max),
            "k_step": float(args.k_step),
            "atr_periods_arg": args.atr_periods,
            "atr_stop_ns_arg": args.atr_stop_ns,
            "struct_low_bars_arg": args.struct_low_bars,
            "trend_fast_list_arg": args.trend_fast_list,
            "trend_slow_list_arg": args.trend_slow_list,
            "cooldown_bars_list_arg": args.cooldown_bars_list,
            "top_n_printed": int(top_n),
        },
        "best": json.loads(
            pd.DataFrame([best_row[cols]]).to_json(orient="records", double_precision=12)
        )[0],
        "top": json.loads(top_df.to_json(orient="records", double_precision=12)),
    }
    if json_full:
        payload["all_results"] = json.loads(result[cols].to_json(orient="records", double_precision=12))
        payload["meta"]["n_all_results"] = int(len(result))

    try:
        dn = os.path.dirname(out_path)
        if dn:
            os.makedirs(dn, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print("\n结果已写入 JSON: %s" % os.path.abspath(out_path))
    except Exception as e:
        print("\n写入 JSON 失败: %s" % e)


if __name__ == "__main__":
    main()
