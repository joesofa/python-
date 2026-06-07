# -*- coding: utf-8 -*-
"""
基于 58820060m.csv 对 Trend Finder Tiger + 自适应 ATR 止损参数网格搜索。
逻辑对齐 `自适应ATR止损的trend Finder tiger策略.py`：
  - 通道：前一根已收盘 K 的 HH/LL（rolling shift(1)）
  - 空仓：收盘价突破上轨 → 买入（当根收盘）
  - 持仓：trend_max 跟踪最高价；止损 = trend_max - ATR×自适应倍数（ADX 映射）
  - 平仓：收盘跌破下轨 或 最低价跌破 ATR 止损线

优化参数（TrendFinderParams 72-81 行附近）：
  CHANNEL_PERIOD, ATR_PERIOD, ADX_PERIOD,
  ADX_STRONG, ADX_WEAK,
  ATR_MULT_BASE, ATR_MULT_STRONG_TREND, ATR_MULT_CHOPPY

用法：
  .\\Quantstrategy\\Scripts\\python.exe trend_finder_optimize_588200.py --quick
  .\\Quantstrategy\\Scripts\\python.exe trend_finder_optimize_588200.py --csv 58820060m.csv --top 30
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
BARS_PER_YEAR = 4 * DAYS_PER_YEAR  # 60m 约 4 根/日


def load_588200_csv(path: str) -> pd.DataFrame:
    """读取 58820060m.csv（首行标题、第二行表头 Date,open,...）。"""
    last_err = None
    df = None
    for enc in ('utf-8', 'gbk', 'utf-8-sig'):
        try:
            df = pd.read_csv(path, skiprows=1, encoding=enc)
            break
        except UnicodeDecodeError as e:
            last_err = e
    if df is None:
        raise last_err or ValueError('无法读取 CSV')
    time_col = 'Date' if 'Date' in df.columns else 'time'
    if time_col not in df.columns:
        raise ValueError('CSV 需含 Date 或 time 列')
    df = df.rename(columns={time_col: 'time'})
    df['time'] = pd.to_datetime(df['time'])
    df = df.sort_values('time').reset_index(drop=True)
    for c in ('open', 'high', 'low', 'close'):
        if c not in df.columns:
            raise ValueError('CSV 需含 open/high/low/close')
        df[c] = pd.to_numeric(df[c], errors='coerce')
    df = df.dropna(subset=['open', 'high', 'low', 'close'])
    return df


def _wilder_atr_np(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int) -> np.ndarray:
    n = len(c)
    pc = np.empty(n, dtype=np.float64)
    pc[0] = c[0]
    pc[1:] = c[:-1]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    atr = np.full(n, np.nan, dtype=np.float64)
    if n < period:
        return atr
    atr[period - 1] = float(np.mean(tr[:period]))
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / float(period)
    return atr


def _wilder_smooth_np(arr: np.ndarray, period: int) -> np.ndarray:
    n = len(arr)
    sm = np.full(n, np.nan, dtype=np.float64)
    if n < period:
        return sm
    sm[period - 1] = float(np.mean(arr[:period]))
    for i in range(period, n):
        sm[i] = (sm[i - 1] * (period - 1) + arr[i]) / float(period)
    return sm


def _adx_np_full(h, l, c, period):
    n = len(h)
    plus_dm = np.zeros(n, dtype=np.float64)
    minus_dm = np.zeros(n, dtype=np.float64)
    for i in range(1, n):
        up_move = h[i] - h[i - 1]
        down_move = l[i - 1] - l[i]
        if up_move > down_move and up_move > 0:
            plus_dm[i] = up_move
        if down_move > up_move and down_move > 0:
            minus_dm[i] = down_move

    atr_v = _wilder_atr_np(h, l, c, period)
    sm_plus = _wilder_smooth_np(plus_dm, period)
    sm_minus = _wilder_smooth_np(minus_dm, period)

    plus_di = np.full(n, np.nan, dtype=np.float64)
    minus_di = np.full(n, np.nan, dtype=np.float64)
    m = np.isfinite(atr_v) & (atr_v > 1e-12)
    plus_di[m] = 100.0 * sm_plus[m] / atr_v[m]
    minus_di[m] = 100.0 * sm_minus[m] / atr_v[m]

    dx = np.full(n, np.nan, dtype=np.float64)
    s = plus_di + minus_di
    m2 = np.isfinite(s) & (np.abs(s) > 1e-12)
    dx[m2] = 100.0 * np.abs(plus_di[m2] - minus_di[m2]) / s[m2]

    adx = np.full(n, np.nan, dtype=np.float64)
    start = 2 * period - 2
    if start >= n:
        return adx
    seg = dx[period - 1 : 2 * period - 1]
    if not np.any(np.isfinite(seg)):
        return adx
    first = float(np.nanmean(seg))
    if not np.isfinite(first):
        return adx
    adx[start] = first
    for i in range(start + 1, n):
        if np.isfinite(dx[i]):
            adx[i] = (adx[i - 1] * (period - 1) + dx[i]) / float(period)
        else:
            adx[i] = adx[i - 1]
    return adx


def precompute_channel_ref(h: np.ndarray, l: np.ndarray, channel_period: int):
    n = len(h)
    hh = np.full(n, np.nan, dtype=np.float64)
    ll = np.full(n, np.nan, dtype=np.float64)
    cp = int(channel_period)
    for i in range(cp, n):
        hh[i] = float(np.max(h[i - cp : i]))
        ll[i] = float(np.min(l[i - cp : i]))
    return hh, ll


@njit(cache=True, fastmath=True)
def _adaptive_mult(adx_v, adx_strong, adx_weak, m_base, m_hi, m_lo):
    if not np.isfinite(adx_v) or adx_v <= 0:
        return m_base
    if adx_v >= adx_strong:
        return m_hi
    if adx_v <= adx_weak:
        return m_lo
    span = adx_strong - adx_weak
    if span < 1e-9:
        span = 1e-9
    t = (adx_v - adx_weak) / span
    return m_lo + t * (m_hi - m_lo)


@njit(cache=True, fastmath=True)
def _backtest_trend_finder(
    h, l, c, hh_ref, ll_ref, atr, adx,
    adx_strong, adx_weak, m_base, m_hi, m_lo,
    cash0, fee, start_i,
):
    n = len(c)
    cash = cash0
    pos = 0
    trend_max = 0.0
    has_tmax = False
    n_trades = 0
    eq = np.empty(n, dtype=np.float64)
    for i in range(n):
        ci = c[i]
        if i < start_i:
            eq[i] = cash + pos * ci
            continue
        prev_h = hh_ref[i]
        prev_l = ll_ref[i]
        atr_v = atr[i]
        if np.isnan(prev_h) or np.isnan(prev_l) or np.isnan(atr_v):
            eq[i] = cash + pos * ci
            continue

        mult = _adaptive_mult(adx[i], adx_strong, adx_weak, m_base, m_hi, m_lo)
        stop_dist = atr_v * mult

        if pos >= 100:
            if not has_tmax:
                trend_max = h[i]
                has_tmax = True
            elif h[i] > trend_max:
                trend_max = h[i]
            stop_price = trend_max - stop_dist
            if c[i] < prev_l or l[i] < stop_price:
                fee_c = pos * ci * fee
                cash = cash + pos * ci - fee_c
                pos = 0
                has_tmax = False
                n_trades += 1

        if pos < 100 and ci > prev_h:
            max_sh = int(cash / ci / 100.0) * 100
            if max_sh >= 100:
                cost = max_sh * ci
                fee_c = cost * fee
                if cash >= cost + fee_c:
                    cash = cash - cost - fee_c
                    pos = max_sh
                    trend_max = ci
                    has_tmax = True
                    n_trades += 1

        eq[i] = cash + pos * ci
    return eq, n_trades


def _min_bars(channel_period, adx_period):
    return int(channel_period) + 2 * int(adx_period) + 25


def _daily_last_equity(eq, day_i):
    eq = np.asarray(eq, dtype=np.float64)
    day_i = np.asarray(day_i, dtype=np.int64)
    n = len(eq)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    last_idx = np.r_[np.flatnonzero(np.diff(day_i) != 0), n - 1]
    return eq[last_idx]


def summarize(eq, day_i, n_trades):
    eq = np.asarray(eq, dtype=np.float64)
    total_ret = eq[-1] / eq[0] - 1.0 if eq[0] > 0 else 0.0
    peak = np.maximum.accumulate(eq)
    dd = (peak - eq) / np.where(peak > 0, peak, 1.0)
    max_dd = float(dd.max()) if len(dd) else 0.0

    rets = np.diff(eq) / np.where(eq[:-1] > 0, eq[:-1], np.nan)
    rets = rets[np.isfinite(rets)]
    sharpe_bar = float(rets.mean() / rets.std() * np.sqrt(BARS_PER_YEAR)) if len(rets) > 1 and rets.std() > 1e-12 else 0.0

    daily_eq = _daily_last_equity(eq, day_i)
    if len(daily_eq) > 2:
        dr = np.diff(daily_eq) / np.where(daily_eq[:-1] > 0, daily_eq[:-1], np.nan)
        dr = dr[np.isfinite(dr)]
        sharpe_daily = float(dr.mean() / dr.std() * np.sqrt(DAYS_PER_YEAR)) if len(dr) > 1 and dr.std() > 1e-12 else 0.0
    else:
        sharpe_daily = 0.0

    calmar = total_ret / max_dd if max_dd > 1e-9 else 0.0
    return {
        'final_equity': float(eq[-1]),
        'total_return': float(total_ret),
        'max_drawdown': max_dd,
        'sharpe_bar': sharpe_bar,
        'sharpe_daily': sharpe_daily,
        'calmar': float(calmar),
        'n_trades': int(n_trades),
        'n_bars': len(eq),
    }


def run_one(h, l, c, day_i, hh, ll, atr, adx, params, cash, fee):
    cp, ap, adx_p = params['CHANNEL_PERIOD'], params['ATR_PERIOD'], params['ADX_PERIOD']
    start_i = _min_bars(cp, adx_p)
    eq, n_tr = _backtest_trend_finder(
        h, l, c, hh, ll, atr, adx,
        params['ADX_STRONG'], params['ADX_WEAK'],
        params['ATR_MULT_BASE'], params['ATR_MULT_STRONG_TREND'], params['ATR_MULT_CHOPPY'],
        cash, fee, start_i,
    )
    stats = summarize(eq, day_i, n_tr)
    stats.update(params)
    return stats


def build_grid(quick: bool):
    if quick:
        channels = [15, 20, 25]
        periods = [10, 14, 20]
        adx_strong_list = [23.0, 25.0, 28.0]
        adx_weak_list = [18.0, 20.0]
        m_base_list = [2.0, 2.5, 3.0]
        m_hi_list = [3.0, 3.25]
        m_lo_list = [1.5, 1.65, 2.0]
    else:
        channels = [12, 16, 20, 24, 28]
        periods = [10, 12, 14, 18, 20]
        adx_strong_list = [22.0, 25.0, 28.0, 30.0]
        adx_weak_list = [15.0, 18.0, 20.0, 22.0]
        m_base_list = [2.0, 2.25, 2.5, 2.75, 3.0]
        m_hi_list = [2.75, 3.0, 3.25, 3.5]
        m_lo_list = [1.4, 1.65, 1.9, 2.1]

    combos = []
    for cp, per, s_hi, s_lo, mb, mh, ml in itertools.product(
        channels, periods, adx_strong_list, adx_weak_list,
        m_base_list, m_hi_list, m_lo_list,
    ):
        if s_lo >= s_hi:
            continue
        if ml >= mh:
            continue
        combos.append({
            'CHANNEL_PERIOD': cp,
            'ATR_PERIOD': per,
            'ADX_PERIOD': per,
            'ADX_STRONG': s_hi,
            'ADX_WEAK': s_lo,
            'ATR_MULT_BASE': mb,
            'ATR_MULT_STRONG_TREND': mh,
            'ATR_MULT_CHOPPY': ml,
        })
    return combos


def main():
    ap = argparse.ArgumentParser(description='Trend Finder ATR-ADX 参数网格 (588200 60m)')
    ap.add_argument('--csv', default='58820060m.csv')
    ap.add_argument('--quick', action='store_true')
    ap.add_argument('--top', type=int, default=25)
    ap.add_argument('--cash', type=float, default=INITIAL_CASH)
    ap.add_argument('--fee', type=float, default=FEE_RATE)
    ap.add_argument(
        '--objective',
        choices=('sharpe_daily', 'sharpe_bar', 'return', 'calmar'),
        default='calmar',
    )
    ap.add_argument('--out-json', default='', help='默认 trend_finder_optimize_588200_result.json')
    args = ap.parse_args()

    csv_path = args.csv
    if not os.path.isabs(csv_path):
        csv_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), csv_path)
    if not os.path.isfile(csv_path):
        print('找不到 CSV:', csv_path, file=sys.stderr)
        sys.exit(1)

    df = load_588200_csv(csv_path)
    h = df['high'].to_numpy(dtype=np.float64)
    l = df['low'].to_numpy(dtype=np.float64)
    c = df['close'].to_numpy(dtype=np.float64)
    day_i = df['time'].dt.strftime('%Y%m%d').astype(int).to_numpy()

    print('数据: %s  bars=%d  %s ~ %s' % (
        os.path.basename(csv_path), len(df),
        df['time'].iloc[0], df['time'].iloc[-1],
    ))
    print('Numba: %s' % ('on' if HAS_NUMBA else 'off'))

    combos = build_grid(args.quick)
    print('参数组合数: %d (%s)' % (len(combos), 'quick' if args.quick else 'full'))

    # 指标缓存
    channel_cache = {}
    atr_cache = {}
    adx_cache = {}

    rows = []
    for i, p in enumerate(combos):
        cp = p['CHANNEL_PERIOD']
        per = p['ATR_PERIOD']
        if cp not in channel_cache:
            channel_cache[cp] = precompute_channel_ref(h, l, cp)
        if per not in atr_cache:
            atr_cache[per] = _wilder_atr_np(h, l, c, per)
        if per not in adx_cache:
            adx_cache[per] = _adx_np_full(h, l, c, per)
        hh, ll = channel_cache[cp]
        atr = atr_cache[per]
        adx = adx_cache[per]
        rows.append(run_one(h, l, c, day_i, hh, ll, atr, adx, p, args.cash, args.fee))
        if (i + 1) % 200 == 0:
            print('  进度 %d / %d' % (i + 1, len(combos)))

    out = pd.DataFrame(rows)
    key = args.objective
    out = out.sort_values(key, ascending=False, na_position='last')

    baseline = {
        'CHANNEL_PERIOD': 20, 'ATR_PERIOD': 14, 'ADX_PERIOD': 14,
        'ADX_STRONG': 25.0, 'ADX_WEAK': 20.0,
        'ATR_MULT_BASE': 2.5, 'ATR_MULT_STRONG_TREND': 3.25, 'ATR_MULT_CHOPPY': 1.65,
    }
    cp, per = baseline['CHANNEL_PERIOD'], baseline['ATR_PERIOD']
    if cp not in channel_cache:
        channel_cache[cp] = precompute_channel_ref(h, l, cp)
    if per not in atr_cache:
        atr_cache[per] = _wilder_atr_np(h, l, c, per)
    if per not in adx_cache:
        adx_cache[per] = _adx_np_full(h, l, c, per)
    base_stats = run_one(h, l, c, day_i, *channel_cache[cp], atr_cache[per], adx_cache[per], baseline, args.cash, args.fee)

    param_cols = [
        'CHANNEL_PERIOD', 'ATR_PERIOD', 'ADX_PERIOD',
        'ADX_STRONG', 'ADX_WEAK',
        'ATR_MULT_BASE', 'ATR_MULT_STRONG_TREND', 'ATR_MULT_CHOPPY',
    ]
    stat_cols = ['total_return', 'max_drawdown', 'sharpe_daily', 'sharpe_bar', 'calmar', 'n_trades', 'final_equity']

    print('\n=== 当前策略默认参数（588200 60m 回测）===')
    for k in param_cols + stat_cols:
        v = base_stats.get(k)
        if isinstance(v, float):
            print('  %s: %.4f' % (k, v))
        else:
            print('  %s: %s' % (k, v))

    print('\n=== Top %d by %s ===' % (args.top, key))
    top = out.head(args.top)
    for rank, row in enumerate(top.itertuples(index=False), 1):
        d = row._asdict() if hasattr(row, '_asdict') else dict(zip(top.columns, row))
        print(
            '#%d ret=%.2f%% dd=%.2f%% calmar=%.3f sharpe_d=%.3f trades=%d | '
            'CH=%d ATR/ADX=%d ADX=%.0f/%.0f mult=%.2f/%.2f/%.2f'
            % (
                rank,
                d['total_return'] * 100,
                d['max_drawdown'] * 100,
                d['calmar'],
                d['sharpe_daily'],
                d['n_trades'],
                d['CHANNEL_PERIOD'],
                d['ATR_PERIOD'],
                d['ADX_STRONG'],
                d['ADX_WEAK'],
                d['ATR_MULT_BASE'],
                d['ATR_MULT_STRONG_TREND'],
                d['ATR_MULT_CHOPPY'],
            )
        )

    best = out.iloc[0].to_dict()
    out_path = args.out_json.strip() or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        'trend_finder_optimize_588200_result.json',
    )
    if out_path.lower() != 'none':
        payload = {
            'generated_at': datetime.now().isoformat(timespec='seconds'),
            'csv': csv_path,
            'objective': key,
            'quick': args.quick,
            'baseline_params': baseline,
            'baseline_stats': {k: base_stats[k] for k in stat_cols},
            'best_params': {k: best[k] for k in param_cols},
            'best_stats': {k: best[k] for k in stat_cols},
            'top': out.head(args.top).to_dict(orient='records'),
        }
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print('\n已写入:', out_path)


if __name__ == '__main__':
    main()
