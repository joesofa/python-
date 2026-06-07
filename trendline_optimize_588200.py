# -*- coding: utf-8 -*-
"""
趋势线策略参数网格搜索，支持 30m/60m 等分钟 CSV。
逻辑对齐 `20260506_v1_趋势线策略_159949_QMT_60m_状态对齐_买2条_改前固定名义回测买._513.py`：
  买：放量突破下降趋势线（上一根在下、本根在上且 vol>=均量×BREAKOUT_VOL_RATIO）
  卖：跌破上升线（dist < -TRENDLINE_TOUCH_PCT）或 TRS 跟踪止损

优化参数（策略 64-68 行）：
  SWING_WINDOW, TRENDLINE_TOUCH_PCT, MIN_TOUCHES, BREAKOUT_LOOKBACK, TRENDLINE_CONFIRM_BARS
  注：TRENDLINE_CONFIRM_BARS 在原策略中仅影响最少 K 线根数（非信号确认）。

固定：TRS_STOP_PCT=10, BREAKOUT_VOL_RATIO=0.8, VOL_MA_PERIOD=10

用法：
  .\\Quantstrategy\\Scripts\\python.exe trendline_optimize_588200.py --csv 15994930m.csv --period 30m --quick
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
TRS_STOP_PCT = 10.0
BREAKOUT_VOL_RATIO = 0.8
VOL_MA_PERIOD = 10
DAYS_PER_YEAR = 252
BARS_PER_YEAR = 4 * DAYS_PER_YEAR


def _read_csv_autoline(path: str, skiprows: int) -> pd.DataFrame:
    last_err = None
    for enc in ('utf-8-sig', 'utf-8', 'gbk', 'gb18030'):
        try:
            return pd.read_csv(path, skiprows=skiprows, encoding=enc)
        except UnicodeDecodeError as e:
            last_err = e
    raise last_err or ValueError('无法读取 CSV')


def _time_from_date_intime(df: pd.DataFrame, dcol: str, tcol: str) -> pd.Series:
    dates = pd.to_datetime(df[dcol], errors='coerce')

    def norm_time(v):
        try:
            s = str(int(float(v))).zfill(4)
        except (TypeError, ValueError):
            return ''
        return '%s:%s:00' % (s[:2], s[2:])

    times = df[tcol].map(norm_time)
    return pd.to_datetime(dates.dt.strftime('%Y-%m-%d') + ' ' + times, errors='coerce')


def _normalize_ohlcv(df: pd.DataFrame, path: str) -> pd.DataFrame:
    df = df.copy()
    df.columns = [str(c).strip().lstrip('\ufeff') for c in df.columns]
    lower = {str(c).strip().lower(): c for c in df.columns}

    rename = {}
    cn_map = {
        '开盘': 'open',
        '最高': 'high',
        '最低': 'low',
        '收盘': 'close',
        '成交量': 'volume',
        '成交额': 'amount',
    }
    for c, target in cn_map.items():
        if c in df.columns:
            rename[c] = target
    if 'trade_time' in lower:
        rename[lower['trade_time']] = 'time'
    if 'datetime' in lower:
        rename[lower['datetime']] = 'time'
    if 'date' in lower and 'time' not in lower:
        rename[lower['date']] = 'time'
    if 'vol' in lower and 'volume' not in lower:
        rename[lower['vol']] = 'volume'
    df = df.rename(columns=rename)
    lower = {str(c).strip().lower(): c for c in df.columns}

    if '日期' in df.columns and '时间' in df.columns:
        df['time'] = _time_from_date_intime(df, '日期', '时间')
    elif 'date' in lower and 'time' in lower and lower['date'] != lower['time']:
        sample = df[lower['time']].dropna().astype(str).head(20)
        if len(sample) and sample.str.match(r'^\d{1,4}(\.0)?$').all():
            df['time'] = _time_from_date_intime(df, lower['date'], lower['time'])
        else:
            df['time'] = pd.to_datetime(df['time'], errors='coerce')
    elif 'time' in df.columns:
        df['time'] = pd.to_datetime(df['time'], errors='coerce')
    else:
        raise ValueError('缺少 time/datetime/trade_time/Date 或 日期+时间列: %s' % path)

    for c in ('open', 'high', 'low', 'close', 'volume'):
        if c not in df.columns:
            raise ValueError('缺少列 %s: %s' % (c, path))
        df[c] = pd.to_numeric(df[c], errors='coerce')

    df = df.dropna(subset=['time', 'open', 'high', 'low', 'close', 'volume'])
    if df.empty:
        raise ValueError('无有效 OHLCV 行: %s' % path)
    return df.sort_values('time').reset_index(drop=True)


def load_ohlcv_csv(path: str) -> pd.DataFrame:
    last_err = None
    for skiprows in (0, 1):
        try:
            return _normalize_ohlcv(_read_csv_autoline(path, skiprows), path)
        except Exception as e:
            last_err = e
    raise last_err or ValueError('无法识别 CSV: %s' % path)


def infer_bars_per_year(df: pd.DataFrame) -> int:
    counts = df.groupby(df['time'].dt.strftime('%Y%m%d')).size()
    if counts.empty:
        return BARS_PER_YEAR
    bars_per_day = max(1, int(round(float(counts.median()))))
    return bars_per_day * DAYS_PER_YEAR


def find_swing_lows_causal(lows, window, end_i):
    end_i = int(end_i)
    w = int(window)
    indices = []
    last = end_i - w
    if last < w:
        return indices
    for i in range(w, last + 1):
        v = lows[i]
        ok = True
        for j in range(i - w, min(end_i, i + w) + 1):
            if j == i:
                continue
            if lows[j] <= v:
                ok = False
                break
        if ok:
            indices.append(i)
    return indices


def find_swing_highs_causal(highs, window, end_i):
    end_i = int(end_i)
    w = int(window)
    indices = []
    last = end_i - w
    if last < w:
        return indices
    for i in range(w, last + 1):
        v = highs[i]
        ok = True
        for j in range(i - w, min(end_i, i + w) + 1):
            if j == i:
                continue
            if highs[j] >= v:
                ok = False
                break
        if ok:
            indices.append(i)
    return indices


def fit_trendline(indices, values, current_idx, lookback):
    if not indices:
        return None
    raw = sorted(set(indices))
    eff = max(1, int(lookback))
    flt = [i for i in raw if current_idx - eff <= i <= current_idx]
    while len(flt) < 2 and eff < current_idx:
        eff += max(12, max(1, int(lookback) // 3))
        flt = [i for i in raw if current_idx - eff <= i <= current_idx]
    if len(flt) < 2:
        return None
    pts = flt[-2:]
    x0, x1 = pts[0], pts[1]
    y0, y1 = values[x0], values[x1]
    if x1 == x0:
        return None
    slope = (y1 - y0) / (x1 - x0)
    intercept = y0 - slope * x0
    return slope, intercept, eff


def count_touches(indices, values, slope, intercept, touch_pct, current_idx, lookback):
    touch_count = 0
    for i in indices:
        if i < current_idx - lookback or i > current_idx:
            continue
        tv = slope * i + intercept
        if tv <= 0:
            continue
        if abs(values[i] - tv) / tv * 100.0 <= touch_pct:
            touch_count += 1
    return touch_count


def precompute_swings(lows, highs, window):
    n = len(lows)
    sw_low = []
    sw_high = []
    for i in range(n):
        sw_low.append(find_swing_lows_causal(lows, window, i))
        sw_high.append(find_swing_highs_causal(highs, window, i))
    return sw_low, sw_high


def analyze_at_bar_precomputed(lows, highs, closes, i, p, sw_low, sw_high):
    if i < p['SWING_WINDOW'] * 2 + 5:
        return None
    swing_low = sw_low[i]
    swing_high = sw_high[i]
    touch = p['TRENDLINE_TOUCH_PCT']
    min_touch = p['MIN_TOUCHES']
    lookback = p['BREAKOUT_LOOKBACK']

    up_line = None
    up_dist = 0.0
    up_fit = fit_trendline(swing_low, lows, i, lookback)
    if up_fit is not None:
        slope, intercept, eff_up = up_fit
        if slope > 0:
            sw_in = [j for j in swing_low if i - eff_up <= j <= i]
            touches = count_touches(swing_low, lows, slope, intercept, touch, i, eff_up)
            need = min(min_touch, max(2, len(sw_in)))
            if touches >= need:
                up_line = (slope, intercept)
                tv = slope * i + intercept
                up_dist = (closes[i] - tv) / tv * 100.0 if tv > 0 else 0.0

    down_line = None
    down_fit = fit_trendline(swing_high, highs, i, lookback)
    if down_fit is not None:
        slope, intercept, eff_dn = down_fit
        if slope < 0:
            sw_in = [j for j in swing_high if i - eff_dn <= j <= i]
            touches = count_touches(swing_high, highs, slope, intercept, touch, i, eff_dn)
            need = min(min_touch, max(2, len(sw_in)))
            if touches >= need:
                down_line = (slope, intercept)

    return up_line, up_dist, down_line


def analyze_at_bar(lows, highs, closes, i, p):
    return analyze_at_bar_precomputed(
        lows, highs, closes, i, p,
        None, None,
    )


def _min_need(p):
    return p['BREAKOUT_LOOKBACK'] + p['SWING_WINDOW'] * 2 + p['TRENDLINE_CONFIRM_BARS'] + 10


def backtest_python(lows, highs, closes, volumes, p, cash0, fee, sw_low=None, sw_high=None):
    n = len(closes)
    need = _min_need(p)
    touch = float(p['TRENDLINE_TOUCH_PCT'])
    trs_pct = TRS_STOP_PCT / 100.0

    vol_ma = np.full(n, np.nan)
    for i in range(n):
        if i >= VOL_MA_PERIOD - 1:
            vol_ma[i] = np.mean(volumes[i - VOL_MA_PERIOD + 1 : i + 1])

    cash = cash0
    pos = 0
    trs = None
    eq = np.empty(n, dtype=np.float64)
    n_trades = 0

    for i in range(n):
        if i < need:
            eq[i] = cash + pos * closes[i]
            continue

        if sw_low is not None:
            ta = analyze_at_bar_precomputed(lows, highs, closes, i, p, sw_low, sw_high)
        else:
            ta = analyze_at_bar(lows, highs, closes, i, p)
        if ta is None:
            eq[i] = cash + pos * closes[i]
            continue

        up_line, up_dist, down_line = ta
        cc = closes[i]
        pc = closes[i - 1]
        cl = lows[i]
        vol_surge = volumes[i] >= vol_ma[i] * BREAKOUT_VOL_RATIO if np.isfinite(vol_ma[i]) else True

        if pos <= 0:
            trs = None
            if down_line is not None and vol_surge:
                sl, ic = down_line
                tv = sl * i + ic
                tv_p = sl * (i - 1) + ic
                if cc > tv and pc <= tv_p:
                    max_sh = int(cash / cc / 100.0) * 100
                    if max_sh >= 100:
                        cost = max_sh * cc
                        fee_c = cost * fee
                        if cash >= cost + fee_c:
                            cash -= cost + fee_c
                            pos = max_sh
                            trs = cc * (1.0 - trs_pct)
                            n_trades += 1
        else:
            new_anchor = cc * (1.0 - trs_pct)
            if trs is None:
                trs = new_anchor
            else:
                trs = max(trs, new_anchor)

            sell = False
            if up_line is not None and up_dist < -touch:
                sell = True
            if trs is not None and cl <= trs:
                sell = True

            if sell:
                fee_c = pos * cc * fee
                cash += pos * cc - fee_c
                pos = 0
                trs = None
                n_trades += 1

        eq[i] = cash + pos * closes[i]

    return eq, n_trades


def _daily_last_equity(eq, day_i):
    n = len(eq)
    if n == 0:
        return np.empty(0)
    last_idx = np.r_[np.flatnonzero(np.diff(day_i) != 0), n - 1]
    return eq[last_idx]


def summarize(eq, day_i, n_trades, bars_per_year):
    total_ret = eq[-1] / eq[0] - 1.0 if eq[0] > 0 else 0.0
    peak = np.maximum.accumulate(eq)
    dd = (peak - eq) / np.where(peak > 0, peak, 1.0)
    max_dd = float(dd.max()) if len(dd) else 0.0
    rets = np.diff(eq) / np.where(eq[:-1] > 0, eq[:-1], np.nan)
    rets = rets[np.isfinite(rets)]
    sharpe_bar = float(rets.mean() / rets.std() * np.sqrt(bars_per_year)) if len(rets) > 1 and rets.std() > 1e-12 else 0.0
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
    }


def build_grid(period: str, quick: bool):
    period = str(period or '').lower()
    is_30m = period in ('30m', '30min', '30分钟')
    if quick and is_30m:
        swings = [8, 10, 12, 15]
        touches = [0.6, 0.8, 1.0, 1.2]
        min_t = [2, 3]
        lookbacks = [40, 60, 80]
        confirms = [1, 2]
    elif is_30m:
        swings = [5, 8, 10, 12, 15, 20, 24]
        touches = [0.5, 0.8, 1.0, 1.2, 1.5]
        min_t = [2, 3, 4]
        lookbacks = [30, 40, 50, 60, 80, 100, 120]
        confirms = [1, 2, 3]
    elif quick:
        swings = [5, 8, 10, 12]
        touches = [0.6, 0.8, 1.0, 1.2]
        min_t = [2, 3]
        lookbacks = [20, 30, 40]
        confirms = [1, 2]
    else:
        swings = [3, 5, 8, 10, 12, 15]
        touches = [0.5, 0.8, 1.0, 1.2, 1.5]
        min_t = [2, 3, 4]
        lookbacks = [15, 20, 30, 40, 50, 60]
        confirms = [1, 2, 3]
    combos = []
    for sw, tp, mt, lb, cf in itertools.product(swings, touches, min_t, lookbacks, confirms):
        combos.append({
            'SWING_WINDOW': sw,
            'TRENDLINE_TOUCH_PCT': tp,
            'MIN_TOUCHES': mt,
            'BREAKOUT_LOOKBACK': lb,
            'TRENDLINE_CONFIRM_BARS': cf,
        })
    return combos


def main():
    ap = argparse.ArgumentParser(description='趋势线分钟级参数网格搜索')
    ap.add_argument('--csv', default='58820060m.csv')
    ap.add_argument('--period', default='60m', help='数据周期标签，如 30m/60m；用于选择默认网格和输出文件名')
    ap.add_argument('--quick', action='store_true')
    ap.add_argument('--top', type=int, default=20)
    ap.add_argument('--cash', type=float, default=INITIAL_CASH)
    ap.add_argument('--objective', default='calmar', choices=('calmar', 'sharpe_daily', 'return', 'sharpe_bar'))
    ap.add_argument('--min-trades', type=int, default=1, help='进入排名的最少成交次数；默认 1')
    ap.add_argument('--out-json', default='')
    args = ap.parse_args()

    csv_path = args.csv if os.path.isabs(args.csv) else os.path.join(os.path.dirname(os.path.abspath(__file__)), args.csv)
    if not os.path.isfile(csv_path):
        print('找不到:', csv_path, file=sys.stderr)
        sys.exit(1)

    df = load_ohlcv_csv(csv_path)
    lows = df['low'].to_numpy(dtype=np.float64)
    highs = df['high'].to_numpy(dtype=np.float64)
    closes = df['close'].to_numpy(dtype=np.float64)
    volumes = df['volume'].to_numpy(dtype=np.float64)
    day_i = df['time'].dt.strftime('%Y%m%d').astype(int).to_numpy()
    bars_per_year = infer_bars_per_year(df)

    print('数据: %s period=%s bars=%d %s ~ %s' % (os.path.basename(csv_path), args.period, len(df), df['time'].iloc[0], df['time'].iloc[-1]))
    print('年化根数: %d' % bars_per_year)
    combos = build_grid(args.period, args.quick)
    print('组合数: %d' % len(combos))

    baseline = {
        'SWING_WINDOW': 10,
        'TRENDLINE_TOUCH_PCT': 1.0,
        'MIN_TOUCHES': 2,
        'BREAKOUT_LOOKBACK': 30,
        'TRENDLINE_CONFIRM_BARS': 1,
    }

    swing_cache = {}
    rows = []
    for idx, p in enumerate(combos):
        sw = p['SWING_WINDOW']
        if sw not in swing_cache:
            print('  预计算摆动点 SWING_WINDOW=%d ...' % sw)
            swing_cache[sw] = precompute_swings(lows, highs, sw)
        sw_low, sw_high = swing_cache[sw]
        eq, nt = backtest_python(lows, highs, closes, volumes, p, args.cash, FEE_RATE, sw_low, sw_high)
        st = summarize(eq, day_i, nt, bars_per_year)
        st.update(p)
        rows.append(st)
        if (idx + 1) % 100 == 0:
            print('  进度 %d/%d' % (idx + 1, len(combos)))

    all_out = pd.DataFrame(rows)
    out = all_out[all_out['n_trades'] >= max(1, args.min_trades)].copy()
    if out.empty:
        print('警告: 没有满足 min-trades=%d 的组合，改用全部组合排名。' % args.min_trades)
        out = all_out.copy()
    out = out.sort_values(args.objective, ascending=False, na_position='last')
    sw0 = swing_cache.get(baseline['SWING_WINDOW']) or precompute_swings(lows, highs, baseline['SWING_WINDOW'])
    base_eq, base_nt = backtest_python(lows, highs, closes, volumes, baseline, args.cash, FEE_RATE, sw0[0], sw0[1])
    base_st = summarize(base_eq, day_i, base_nt, bars_per_year)
    base_st.update(baseline)

    param_cols = list(baseline.keys())
    stat_cols = ['total_return', 'max_drawdown', 'sharpe_daily', 'calmar', 'n_trades', 'final_equity']

    print('\n=== 默认参数（策略 64-68 行）===')
    for k in param_cols + stat_cols:
        v = base_st[k]
        print('  %s: %s' % (k, ('%.4f' % v) if isinstance(v, float) else v))

    print('\n=== Top %d by %s ===' % (args.top, args.objective))
    for rank, row in enumerate(out.head(args.top).itertuples(index=False), 1):
        d = row._asdict()
        print(
            '#%d ret=%.1f%% dd=%.1f%% calmar=%.2f trades=%d | SW=%d touch=%.1f minT=%d LB=%d cf=%d'
            % (
                rank, d['total_return'] * 100, d['max_drawdown'] * 100, d['calmar'], d['n_trades'],
                d['SWING_WINDOW'], d['TRENDLINE_TOUCH_PCT'], d['MIN_TOUCHES'],
                d['BREAKOUT_LOOKBACK'], d['TRENDLINE_CONFIRM_BARS'],
            )
        )

    default_name = 'trendline_optimize_%s_%s_result.json' % (
        os.path.splitext(os.path.basename(csv_path))[0],
        str(args.period).replace('分钟', 'm'),
    )
    out_path = args.out_json.strip() or os.path.join(os.path.dirname(os.path.abspath(__file__)), default_name)
    if out_path.lower() != 'none':
        best = out.iloc[0].to_dict()
        payload = {
            'generated_at': datetime.now().isoformat(timespec='seconds'),
            'csv': csv_path,
            'period': args.period,
            'data_range': [str(df['time'].iloc[0]), str(df['time'].iloc[-1])],
            'bars_per_year': int(bars_per_year),
            'objective': args.objective,
            'min_trades': int(args.min_trades),
            'fixed': {'TRS_STOP_PCT': TRS_STOP_PCT, 'BREAKOUT_VOL_RATIO': BREAKOUT_VOL_RATIO, 'VOL_MA_PERIOD': VOL_MA_PERIOD},
            'baseline_params': baseline,
            'baseline_stats': {k: base_st[k] for k in stat_cols},
            'best_params': {k: best[k] for k in param_cols},
            'best_stats': {k: best[k] for k in stat_cols},
            'top': out.head(args.top).to_dict(orient='records'),
        }
        with open(out_path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        print('\n已写入:', out_path)


if __name__ == '__main__':
    main()
