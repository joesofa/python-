# -*- coding: utf-8 -*-
"""
根据 15994960m.csv 对 159949_K012_60mQMT(4.8).py 中 K012Params 四参数做网格搜索：
  SIGNAL_LENGTH, N_LONG, RANGE_LENGTH, TRS_BASE_POINTS

逻辑对齐脚本回测分支：ENTRY_SIGNAL_MODE=short_above_long、USE_HHV_BREAKOUT、
HHV_BREAKOUT_REL_EPS、成交量按「手×100」转股数、限价=当根收盘价、
TRS 锚价随收盘抬升、止损触发用当根最低价与收盘平仓。

用法:
  python k012_60m_param_search_csv.py                    # 默认 fast 小网格
  python k012_60m_param_search_csv.py --preset medium
  python k012_60m_param_search_csv.py --preset full    # 原大范围（较慢）
"""
from __future__ import annotations

import argparse
import itertools
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

# 与策略脚本一致（若改策略请同步）
ENTRY_SIGNAL_MODE = 'short_above_long'
HHV_BREAKOUT_REL_EPS = 0.002
USE_HHV_BREAKOUT = True
VWAP_CMP_EPS = 1e-6
DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100
DEFAULT_INITIAL_CASH = 100_000.0
POSITION_CASH_PCT = 1.0


def load_60m_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, encoding='utf-8-sig')
    if 'time' not in df.columns:
        raise ValueError('CSV 需含 time 列')
    for c in ('open', 'high', 'low', 'close', 'volume'):
        if c not in df.columns:
            raise ValueError('CSV 需含列: open,high,low,close,volume')
    df['time'] = pd.to_datetime(df['time'], format='mixed', dayfirst=False)
    df = df.sort_values('time').reset_index(drop=True)
    mult = float(DAILY_VOL_SHARES_PER_LOT) if str(DAILY_VOL_UNIT).lower() in ('lot', 'hand', '手') else 1.0
    df['vol_shares'] = df['volume'].fillna(0).astype(float) * mult
    return df


def rolling_vwap_close_series(close: np.ndarray, vol: np.ndarray, period: int) -> np.ndarray:
    s_close = pd.Series(close, dtype=float)
    s_vol = pd.Series(vol, dtype=float)
    num = (s_close * s_vol).rolling(period, min_periods=period).sum()
    den = s_vol.rolling(period, min_periods=period).sum()
    out = (num / den.replace(0, np.nan)).values.astype(float)
    return out


def trs_anchor(close_px: float, trs_points: int) -> float:
    return float(close_px) * (1.0 - trs_points / 1000.0)


@dataclass
class BacktestResult:
    total_return: float
    max_drawdown: float
    sharpe_ann: float
    calmar: float
    final_equity: float
    n_bars_traded: int
    n_sell_events: int


def run_backtest(
    close: np.ndarray,
    low: np.ndarray,
    high: np.ndarray,
    short_v: np.ndarray,
    long_v: np.ndarray,
    long_cond: np.ndarray,
    trs_points: int,
    initial_cash: float,
) -> BacktestResult:
    n = len(close)
    cash = initial_cash * POSITION_CASH_PCT
    shares = 0
    stop: float | None = None
    equity_hist: list[float] = []
    n_buys = 0
    n_sells = 0

    for i in range(n):
        c = float(close[i])
        lo = float(low[i])

        pos = shares
        if pos > 0:
            anchor = trs_anchor(c, trs_points)
            if stop is None:
                stop = anchor
            else:
                stop = max(stop, anchor)
            if lo <= stop:
                cash += pos * c
                n_sells += 1
                shares = 0
                stop = None
                pos = 0

        if shares <= 0:
            stop = None

        if long_cond[i]:
            avail = cash
            px = c
            use = 0.999 * float(avail) * float(POSITION_CASH_PCT)
            if use > 0 and px > 0:
                vol = int(use / px / 100) * 100
                if vol >= 100:
                    cash -= vol * px
                    shares += vol
                    n_buys += 1
                    na = trs_anchor(px, trs_points)
                    if stop is None:
                        stop = na
                    else:
                        stop = max(stop, na)

        equity = cash + shares * c
        equity_hist.append(equity)

    eq = np.array(equity_hist, dtype=float)
    final_equity = float(eq[-1]) if len(eq) else initial_cash
    total_return = (final_equity - initial_cash) / initial_cash if initial_cash > 0 else 0.0

    peak = np.maximum.accumulate(eq)
    dd = (eq - peak) / np.where(peak > 0, peak, np.nan)
    max_drawdown = float(np.nanmin(dd)) if len(dd) else 0.0

    rets = np.diff(np.log(np.clip(eq, 1e-9, None)))
    rets = rets[np.isfinite(rets)]
    if len(rets) > 2 and np.std(rets) > 1e-12:
        bars_per_year = 252 * 4
        sharpe_ann = float(np.mean(rets) / np.std(rets) * np.sqrt(bars_per_year))
    else:
        sharpe_ann = 0.0

    calmar = total_return / abs(max_drawdown) if max_drawdown < -1e-9 else (total_return if total_return > 0 else 0.0)

    return BacktestResult(
        total_return=total_return,
        max_drawdown=max_drawdown,
        sharpe_ann=sharpe_ann,
        calmar=calmar,
        final_equity=final_equity,
        n_bars_traded=n_buys,
        n_sell_events=n_sells,
    )


def build_long_cond_vec(
    close: np.ndarray,
    high: np.ndarray,
    short_v: np.ndarray,
    long_v: np.ndarray,
    range_length: int,
) -> np.ndarray:
    """与脚本 slice iloc[-(R+1):-1] 一致：前 R 根（不含当根）的最高价。"""
    trend = (short_v >= long_v - VWAP_CMP_EPS) & np.isfinite(short_v) & np.isfinite(long_v)
    if str(ENTRY_SIGNAL_MODE).lower() not in ('short_above_long', 'above', 'trend'):
        # 严格金叉：向量化两两比较
        s0, s1 = short_v[:-1], short_v[1:]
        l0, l1 = long_v[:-1], long_v[1:]
        gc = (s1 > l1 + VWAP_CMP_EPS) & (s0 <= l0 + VWAP_CMP_EPS)
        gc = np.concatenate([[False], gc])
        trend = gc & np.isfinite(short_v) & np.isfinite(long_v)
    hhv_prev = (
        pd.Series(high, dtype=float).shift(1).rolling(range_length, min_periods=range_length).max().values
    )
    thr = hhv_prev * (1.0 - HHV_BREAKOUT_REL_EPS)
    if USE_HHV_BREAKOUT:
        br = close > thr
    else:
        br = np.ones(len(close), dtype=bool)
    long_cond = trend & br & np.isfinite(hhv_prev)
    return long_cond.astype(bool)


def min_bars(signal_length: int, n_long: int, range_length: int) -> int:
    long_p = signal_length * n_long
    return max(long_p, range_length + 1) + 15


def grid_search(
    df: pd.DataFrame,
    signal_lengths,
    n_longs,
    range_lengths,
    trs_list,
    metric: str,
    top_k: int,
    initial_cash: float,
):
    close = df['close'].astype(float).values
    low = df['low'].astype(float).values
    high = df['high'].astype(float).values
    vol = df['vol_shares'].astype(float).values
    n = len(df)

    rows = []
    for sig, nl, rng in itertools.product(signal_lengths, n_longs, range_lengths):
        need = min_bars(sig, nl, rng)
        if need >= n:
            continue
        short_v = rolling_vwap_close_series(close, vol, sig)
        long_v = rolling_vwap_close_series(close, vol, sig * nl)
        long_cond = build_long_cond_vec(close, high, short_v, long_v, rng)
        long_cond[:need] = False
        for trs in trs_list:
            r = run_backtest(close, low, high, short_v, long_v, long_cond, trs, initial_cash)
            rows.append(
                {
                    'SIGNAL_LENGTH': sig,
                    'N_LONG': nl,
                    'RANGE_LENGTH': rng,
                    'TRS_BASE_POINTS': trs,
                    'total_return': r.total_return,
                    'max_drawdown': r.max_drawdown,
                    'sharpe_ann': r.sharpe_ann,
                    'calmar': r.calmar,
                    'final_equity': r.final_equity,
                    'n_buys': r.n_bars_traded,
                    'n_sells': r.n_sell_events,
                }
            )

    if not rows:
        print('无有效参数组合（数据长度不足）', file=sys.stderr)
        return pd.DataFrame()

    out = pd.DataFrame(rows)
    metric_col = {'return': 'total_return', 'sharpe': 'sharpe_ann', 'calmar': 'calmar'}.get(metric, 'total_return')
    out = out.sort_values(metric_col, ascending=False).head(top_k)
    return out


def grid_from_preset(name: str):
    """
    fast（默认）：72 组，明显快于原网格
    medium：240 组
    full：2156 组（与最初脚本粒度相同，最慢）
    """
    n = (name or 'fast').lower()
    if n == 'full':
        return (
            list(range(4, 11)),
            [2, 3, 4, 5],
            list(range(5, 16)),
            list(range(30, 61, 5)),
        )
    if n == 'medium':
        return (
            [5, 6, 7, 8],
            [2, 3, 4],
            [6, 8, 10, 12, 14],
            [30, 40, 50, 60],
        )
    # fast：围绕常见缺省 6,2,8,40 收窄
    return (
        [5, 6, 7, 8],
        [2, 3],
        [7, 9, 11],
        [35, 40, 45],
    )


def main():
    ap = argparse.ArgumentParser(description='K012 60m 四参数 CSV 网格搜索')
    ap.add_argument('--csv', type=Path, default=Path(__file__).resolve().parent / '15994960m.csv')
    ap.add_argument('--metric', choices=('return', 'sharpe', 'calmar'), default='calmar')
    ap.add_argument('--top', type=int, default=30)
    ap.add_argument('--out', type=Path, default=None, help='结果 CSV 路径')
    ap.add_argument('--cash', type=float, default=DEFAULT_INITIAL_CASH, help='初始资金（与 QMT 回测一致）')
    ap.add_argument(
        '--preset',
        choices=('fast', 'medium', 'full'),
        default='fast',
        help='fast=小网格(默认) medium=中等 full=原大范围',
    )
    args = ap.parse_args()
    initial_cash = float(args.cash)

    if not args.csv.is_file():
        print('找不到 CSV:', args.csv, file=sys.stderr)
        sys.exit(1)

    df = load_60m_csv(args.csv)
    print('载入 %d 根K线 %s ~ %s' % (len(df), df['time'].iloc[0], df['time'].iloc[-1]))

    signal_lengths, n_longs, range_lengths, trs_list = grid_from_preset(args.preset)
    ncombo = len(signal_lengths) * len(n_longs) * len(range_lengths) * len(trs_list)

    print(
        '预设=%s | SIGNAL_LENGTH %s, N_LONG %s, RANGE_LENGTH %s, TRS %s → 组合数 %d'
        % (args.preset, signal_lengths, n_longs, range_lengths, trs_list, ncombo)
    )

    res = grid_search(
        df, signal_lengths, n_longs, range_lengths, trs_list, args.metric, args.top, initial_cash
    )
    pd.set_option('display.width', 200)
    pd.set_option('display.max_columns', 12)
    print('\n按 %s 排序 Top %d:\n' % (args.metric, args.top))
    print(res.to_string(index=False))

    if args.out:
        res.to_csv(args.out, index=False, encoding='utf-8-sig')
        print('\n已写入', args.out)

    best = res.iloc[0] if len(res) else None
    if best is not None:
        print(
            '\n建议写入 K012Params:\n'
            '    SIGNAL_LENGTH = %d\n'
            '    N_LONG = %d\n'
            '    RANGE_LENGTH = %d\n'
            '    TRS_BASE_POINTS = %d'
            % (best['SIGNAL_LENGTH'], best['N_LONG'], best['RANGE_LENGTH'], best['TRS_BASE_POINTS'])
        )


if __name__ == '__main__':
    main()
