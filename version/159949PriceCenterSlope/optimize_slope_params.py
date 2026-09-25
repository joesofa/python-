# -*- coding: utf-8 -*-
"""159949 60m 价格重心斜率 — 快速参数搜索（约 60 组 × 近 3 年数据）。"""
import json
import itertools
import time
from pathlib import Path

import numpy as np
import pandas as pd

CSV_PATH = Path(r'd:\pythonstrategy\15994960m.csv')
INITIAL_CASH = 100_000.0
SLOPE_EPS = 1e-8
MAX_ADDON_TIMES = 2
DAILY_MA5 = 5
K_MAX = 1.0
# 仅用近 N 根 60m K 加速；设为 None 用全样本
LAST_N_BARS = 3000

# 精简网格（FAST < SLOW 约 108 组）
GRID = dict(
    FAST_LEN=[6, 10, 14],
    SLOW_LEN=[20, 28, 36],
    CHANNEL_LEN=[18, 24, 30],
    CHANNEL_STD_MULT=[1.5, 1.8, 2.2],
    INITIAL_STOP_PCT=[0.04, 0.05, 0.06],
    K_MIN=[0.25, 0.35],
    K_DECAY_BARS=[20, 35],
    ADDON_VOLUME_RATIO=[0.0, 0.5],
)


def rolling_slope(s: pd.Series, n: int) -> np.ndarray:
    x = np.arange(1, n + 1, dtype=np.float64)
    xm = x.mean()
    vx = ((x - xm) ** 2).sum()

    def _sl(y):
        y = np.asarray(y, dtype=np.float64)
        ym = y.mean()
        return float(((x - xm) * (y - ym)).sum() / vx)

    return s.rolling(n, min_periods=n).apply(_sl, raw=True).to_numpy()


def rolling_channel_upper(s: pd.Series, n: int, mult: float) -> np.ndarray:
    x = np.arange(1, n + 1, dtype=np.float64)
    xm = x.mean()
    vx = ((x - xm) ** 2).sum()

    def _up(y):
        y = np.asarray(y, dtype=np.float64)
        ym = y.mean()
        cov = ((x - xm) * (y - ym)).sum()
        slope = cov / vx
        intercept = ym - slope * xm
        reg_end = intercept + slope * n
        resid = y - (intercept + slope * x)
        return float(reg_end + mult * np.std(resid))

    return s.rolling(n, min_periods=n).apply(_up, raw=True).to_numpy()


def load_data():
    df = pd.read_csv(CSV_PATH)
    df['dt'] = pd.to_datetime(df['time'])
    df = df.sort_values('dt').reset_index(drop=True)
    if LAST_N_BARS:
        df = df.iloc[-LAST_N_BARS:].reset_index(drop=True)
    for c in ('open', 'high', 'low', 'close'):
        df[c] = df[c].astype(np.float64)
    df['mid'] = (df['high'] + df['low']) * 0.5
    df['date'] = df['dt'].dt.date
    dclose = df.groupby('date', sort=False)['close'].last()
    df['ma5'] = df['date'].map(dclose.rolling(DAILY_MA5).mean().to_dict())
    return df


def backtest(df, fast, slow, upper, death, p):
    close = df['close'].to_numpy()
    low = df['low'].to_numpy()
    high = df['high'].to_numpy()
    open_ = df['open'].to_numpy()
    ma5 = df['ma5'].to_numpy()
    dates = df['date'].to_numpy()
    n = len(df)
    w = max(p['SLOW_LEN'], p['CHANNEL_LEN'], p['FAST_LEN']) + 2

    cash, shares, buy_cost = INITIAL_CASH, 0, 0.0
    bought_today, prev_d = 0, None
    entry_open = high_since = 0.0
    hold_bars, adaptive_stop = 0, np.nan
    base_shares, addon_count, ma5_below = 0, 0, False
    eq = np.empty(n)
    pnls = []

    for i in range(n):
        d = dates[i]
        if prev_d != d:
            prev_d, bought_today = d, 0
        c, lo, hi, op = close[i], low[i], high[i], open_[i]
        eq[i] = cash + shares * c
        if i < w or np.isnan(fast[i]) or np.isnan(upper[i]):
            continue

        if shares > 0:
            hold_bars += 1
            high_since = max(high_since, hi)
            t = min(1.0, hold_bars / p['K_DECAY_BARS'])
            k = K_MAX - t * (K_MAX - p['K_MIN'])
            ns = high_since - entry_open * p['INITIAL_STOP_PCT'] * k
            adaptive_stop = ns if np.isnan(adaptive_stop) else max(adaptive_stop, ns)
            if lo <= adaptive_stop or death[i]:
                sell = int((shares - bought_today) / 100) * 100
                if sell >= 100:
                    avg = buy_cost / shares
                    pnls.append((c - avg) * sell)
                    cash += sell * c
                    buy_cost -= avg * sell
                    shares -= sell
                    if shares <= 0:
                        shares = buy_cost = 0.0
                        entry_open = high_since = 0.0
                        hold_bars = adaptive_stop = np.nan
                        base_shares = addon_count = 0
                        ma5_below = False
                continue
            ar = p['ADDON_VOLUME_RATIO']
            m5 = ma5[i]
            if ar > 0 and base_shares >= 100 and addon_count < MAX_ADDON_TIMES and not np.isnan(m5):
                avg = buy_cost / shares
                if c < m5:
                    ma5_below = True
                elif ma5_below and c > m5 and c > avg > 0:
                    add = int(base_shares * ar / 100) * 100
                    if add >= 100 and add * c <= cash:
                        cash -= add * c
                        buy_cost += add * c
                        shares += add
                        bought_today += add
                        addon_count += 1
                        ma5_below = False
            continue

        if slow[i] > SLOPE_EPS and c > upper[i]:
            vol = int(cash * 0.999 / c / 100) * 100
            if vol >= 100:
                cash -= vol * c
                buy_cost = vol * c
                shares = vol
                bought_today = vol
                entry_open, high_since = op, hi
                hold_bars = 0
                adaptive_stop = high_since - entry_open * p['INITIAL_STOP_PCT'] * K_MAX
                base_shares, addon_count, ma5_below = vol, 0, False

    ret = eq[-1] / INITIAL_CASH - 1
    peak = np.maximum.accumulate(eq)
    mdd = float(-((eq - peak) / peak).min())
    deq = pd.Series(eq).groupby(pd.Series(dates)).last()
    dr = deq.pct_change().dropna()
    sharpe = float(dr.mean() / dr.std() * np.sqrt(252)) if dr.std() > 0 else 0.0
    tr = len(pnls)
    win = float(np.mean([x > 0 for x in pnls])) if pnls else 0.0
    score = ret * 100 + sharpe * 2 - mdd * 80 - max(0, 6 - tr) * 0.03
    return dict(total_return=ret, sharpe=sharpe, max_dd=mdd, trades=tr, win_rate=win, score=score)


def main():
    t0 = time.time()
    df = load_data()
    mid = df['mid']
    print('bars=%d  %s ~ %s' % (len(df), df['dt'].iloc[0].date(), df['dt'].iloc[-1].date()), flush=True)

    combos = []
    for vals in itertools.product(*GRID.values()):
        p = dict(zip(GRID.keys(), vals))
        if p['FAST_LEN'] < p['SLOW_LEN']:
            combos.append(p)
    print('combos=%d' % len(combos), flush=True)

    # 指标缓存：按 (FAST,SLOW,CH,mult)
    ind_cache = {}
    results = []
    for i, p in enumerate(combos):
        ik = (p['FAST_LEN'], p['SLOW_LEN'], p['CHANNEL_LEN'], p['CHANNEL_STD_MULT'])
        if ik not in ind_cache:
            f = rolling_slope(mid, p['FAST_LEN'])
            s = rolling_slope(mid, p['SLOW_LEN'])
            u = rolling_channel_upper(mid, p['CHANNEL_LEN'], p['CHANNEL_STD_MULT'])
            fp, sp = np.roll(f, 1), np.roll(s, 1)
            fp[0], sp[0] = np.nan, np.nan
            death = (f < s - SLOPE_EPS) & (fp >= sp - SLOPE_EPS)
            ind_cache[ik] = (f, s, u, death)
        f, s, u, death = ind_cache[ik]
        m = backtest(df, f, s, u, death, p)
        results.append((p, m))
        if (i + 1) % 20 == 0:
            print('  %d/%d' % (i + 1, len(combos)), flush=True)

    results.sort(key=lambda x: x[1]['score'], reverse=True)
    print('\n=== TOP 8 ===', flush=True)
    for k, (p, m) in enumerate(results[:8], 1):
        print(
            '#%d score=%.2f ret=%.1f%% sh=%.2f mdd=%.1f%% tr=%d | F=%d S=%d CH=%d m=%.1f stop=%.0f%% Kmin=%.2f dec=%d add=%.1f'
            % (
                k, m['score'], m['total_return'] * 100, m['sharpe'], m['max_dd'] * 100, m['trades'],
                p['FAST_LEN'], p['SLOW_LEN'], p['CHANNEL_LEN'], p['CHANNEL_STD_MULT'],
                p['INITIAL_STOP_PCT'] * 100, p['K_MIN'], p['K_DECAY_BARS'], p['ADDON_VOLUME_RATIO'],
            ),
            flush=True,
        )

    bp, bm = results[0]
    out = {
        'data_bars': len(df),
        'period': [str(df['dt'].iloc[0]), str(df['dt'].iloc[-1])],
        'note': '近 %s 根 60m 精简网格；全样本需自行复验' % (LAST_N_BARS or 'all'),
        'recommended_SlopeParams': {
            'FAST_LEN': bp['FAST_LEN'],
            'SLOW_LEN': bp['SLOW_LEN'],
            'CHANNEL_LEN': bp['CHANNEL_LEN'],
            'CHANNEL_STD_MULT': bp['CHANNEL_STD_MULT'],
            'DAILY_MA5': DAILY_MA5,
            'INITIAL_STOP_PCT': bp['INITIAL_STOP_PCT'],
            'K_MAX': K_MAX,
            'K_MIN': bp['K_MIN'],
            'K_DECAY_BARS': bp['K_DECAY_BARS'],
            'ADDON_VOLUME_RATIO': bp['ADDON_VOLUME_RATIO'],
        },
        'metrics': {k: (round(v * 100, 2) if k in ('total_return', 'max_dd', 'win_rate') else round(v, 3) if isinstance(v, float) else v)
                    for k, v in bm.items()},
    }
    out_path = Path(__file__).with_name('optimize_slope_params_result.json')
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    print('\n%s  (%.1fs)' % (out_path, time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
