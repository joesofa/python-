# -*- coding: utf-8 -*-
"""
进阶 RUMI + KRange 参数网格搜索（159949 60m CSV）

与 RUMI策略_QMT.py 一致：
  OS=SMA/WMA, AOS=SMA(OS), 突破 hi_aos 开多, 跌破 lo_aos / KRange 止损平多

用法:
  .\\Quantstrategy\\Scripts\\python.exe rumi_adv_60m_param_search.py --quick
  .\\Quantstrategy\\Scripts\\python.exe rumi_adv_60m_param_search.py
"""
import argparse
import itertools
import json
import multiprocessing as mp
import os
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
OHLCV_CSV = os.path.join(_HERE, '15994960m.csv')
OUTPUT_JSON = os.path.join(_HERE, 'rumi_adv_60m_qmt_optimize_result.json')

INIT_CASH = 100000.0
COMMISSION_RATE = 0.0001
SLIPPAGE = 0.001

# 固定（与 QMT 默认一致；全量搜索时可扩展）
ATR_PERIOD = 14
ER_PERIOD = 10
RSI_PERIOD = 14
RSI_OVERBOUGHT = 70.0
RSI_OVERSOLD = 30.0
ER_RSI_WEIGHT = 0.25
TRAIL_ER_SCALE = 2.8
TRAIL_DIST_FLOOR = 1.3

QUICK_GRID = {
    'LENGTH_S': [5, 10, 15, 20],
    'LENGTH_L': [20, 30, 40, 50],
    'LENGTH_OS': [15, 25, 30],
    'HI_AOS_PERIOD': [15, 20],
    'LO_AOS_PERIOD': [25, 30],
    'ATR_INIT_MULT': [2.0, 2.5],
    'ATR_TRAIL_MULT': [3.0, 3.5],
}

FULL_GRID = {
    'LENGTH_S': [5, 10, 15, 20, 25],
    'LENGTH_L': [20, 30, 40, 50, 60],
    'LENGTH_OS': [15, 20, 25, 30],
    'HI_AOS_PERIOD': [10, 15, 20, 25],
    'LO_AOS_PERIOD': [20, 25, 30, 35],
    'ATR_INIT_MULT': [1.5, 2.0, 2.5],
    'ATR_TRAIL_MULT': [2.5, 3.0, 3.5],
}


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


def load_ohlcv(csv_path=None):
    path = csv_path or OHLCV_CSV
    if not os.path.isfile(path):
        print('找不到 CSV: %s' % path)
        sys.exit(1)
    try:
        df = pd.read_csv(path, encoding='utf-8-sig')
    except (UnicodeDecodeError, UnicodeError):
        df = pd.read_csv(path, encoding='gbk')
    if 'time' not in df.columns:
        df = df.rename(columns=_COL_MAP_CN)
    if 'time' not in df.columns:
        raise ValueError('CSV 需含 time 或 日期+时间')
    if 'date' in df.columns:
        t = df['time'].astype(str).str.strip()
        if not t.str.contains('/').any() and not t.str.contains('-').any():
            df['time'] = df['date'].astype(str).str.strip() + ' ' + t
    df['time'] = pd.to_datetime(df['time'])
    for c in ('open', 'high', 'low', 'close'):
        df[c] = pd.to_numeric(df[c], errors='coerce')
    df = df.dropna(subset=['close', 'high', 'low']).sort_values('time').reset_index(drop=True)
    hhmm = df['time'].dt.strftime('%H%M')
    keep = hhmm.isin(QMT_SLOTS)
    dropped = int((~keep).sum())
    df = df.loc[keep].reset_index(drop=True)
    if dropped:
        print('已剔除非 QMT 60m 时点 %d 根' % dropped)
    print('数据: %d 根 60m  %s ~ %s' % (len(df), df['time'].iloc[0], df['time'].iloc[-1]))
    return df


def wma_series(close, period):
    p = int(period)
    arr = close.astype(float).values
    out = np.full(len(arr), np.nan, dtype=float)
    if p <= 0:
        return pd.Series(out, index=close.index)
    w = np.arange(1, p + 1, dtype=float)
    ws = w.sum()
    for i in range(p - 1, len(arr)):
        out[i] = np.dot(arr[i - p + 1:i + 1], w) / ws
    return pd.Series(out, index=close.index)


def calc_atr(high, low, close, period):
    prev = close.shift(1)
    tr = pd.concat([
        (high - low).abs(),
        (high - prev).abs(),
        (low - prev).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(int(period)).mean()


def calc_er(close, period):
    p = int(period)
    change = (close - close.shift(p)).abs()
    vol = close.diff().abs().rolling(p).sum()
    return change / vol.replace(0, np.nan)


def calc_rsi(close, period):
    p = int(period)
    d = close.diff()
    gain = d.clip(lower=0).rolling(p).mean()
    loss = (-d.clip(upper=0)).rolling(p).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100.0 - 100.0 / (1.0 + rs)


def rsi_adjust_er(er, rsi):
    if er is None or np.isnan(er):
        er = 0.5
    er = float(np.clip(er, 0.0, 1.0))
    rsi = 50.0 if rsi is None or np.isnan(rsi) else float(rsi)
    w = ER_RSI_WEIGHT
    if rsi >= RSI_OVERBOUGHT:
        er *= max(0.0, 1.0 - w * (rsi - RSI_OVERBOUGHT) / (100.0 - RSI_OVERBOUGHT))
    elif rsi <= RSI_OVERSOLD:
        er *= min(1.0, 1.0 + w * (RSI_OVERSOLD - rsi) / RSI_OVERSOLD)
    return float(np.clip(er, 0.0, 1.0))


def build_base_indicators(df, length_s, length_l, length_os):
    '''缓存 OS/AOS/ATR/ER/RSI（与 hi/lo 窗口无关）。'''
    close = df['close']
    high = df['high']
    low = df['low']
    sma = close.rolling(int(length_s)).mean()
    wma = wma_series(close, length_l)
    os_line = sma / wma.replace(0, np.nan)
    aos = os_line.rolling(int(length_os)).mean()
    return {
        'aos': aos,
        'atr': calc_atr(high, low, close, ATR_PERIOD).values,
        'er': calc_er(close, ER_PERIOD).values,
        'rsi': calc_rsi(close, RSI_PERIOD).values,
    }


def build_indicators(df, length_s, length_l, length_os, hi_p, lo_p, base=None):
    if base is None:
        base = build_base_indicators(df, length_s, length_l, length_os)
    aos = base['aos']
    hi = aos.rolling(int(hi_p)).max().shift(1).values
    lo = aos.rolling(int(lo_p)).min().shift(1).values
    return {
        'aos': aos.values,
        'hi': hi,
        'lo': lo,
        'atr': base['atr'],
        'er': base['er'],
        'rsi': base['rsi'],
    }


def warmup_bars(length_l, length_os, hi_p, lo_p):
    return int(length_l + length_os + max(hi_p, lo_p) + max(ATR_PERIOD, ER_PERIOD, RSI_PERIOD) + 10)


def backtest_adv(df, ind, atr_init_mult, atr_trail_mult):
    close = df['close'].values.astype(float)
    low = df['low'].values.astype(float)
    times = df['time'].values
    aos, hi, lo = ind['aos'], ind['hi'], ind['lo']
    atr, er, rsi = ind['atr'], ind['er'], ind['rsi']
    n = len(close)

    cash = INIT_CASH
    pos = 0
    entry_px = 0.0
    entry_i = 0
    trail_stop = None
    entry_bar_low = None
    trades = 0
    wins = 0
    hold_h = 0.0
    nav = np.full(n, INIT_CASH, dtype=float)

    for i in range(1, n):
        px = close[i]
        if px <= 0 or np.isnan(px):
            nav[i] = cash + (pos * close[i - 1] if pos else 0)
            continue

        if pos > 0:
            a_val = atr[i]
            if not np.isnan(a_val) and a_val > 0:
                adj = rsi_adjust_er(er[i], rsi[i])
                er_factor = max(float(TRAIL_DIST_FLOOR), float(TRAIL_ER_SCALE) - adj)
                dist = float(atr_trail_mult) * float(a_val) * er_factor
                cand = float(close[i]) - dist
                if trail_stop is None:
                    base = entry_bar_low if entry_bar_low else float(low[i])
                    trail_stop = base - float(atr_init_mult) * float(a_val)
                else:
                    trail_stop = max(float(trail_stop), cand)
                if float(low[i]) <= float(trail_stop):
                    sp = px - SLIPPAGE
                    proceeds = pos * sp * (1 - COMMISSION_RATE)
                    pnl = proceeds - pos * entry_px * (1 + COMMISSION_RATE)
                    trades += 1
                    wins += int(pnl > 0)
                    hold_h += (times[i] - times[entry_i]) / np.timedelta64(1, 'h')
                    cash += proceeds
                    pos = 0
                    trail_stop = None
                    entry_bar_low = None
                    nav[i] = cash
                    continue

            if not any(np.isnan(x) for x in (aos[i - 1], aos[i], lo[i - 1], lo[i])):
                if aos[i - 1] >= lo[i - 1] and aos[i] < lo[i]:
                    sp = px - SLIPPAGE
                    proceeds = pos * sp * (1 - COMMISSION_RATE)
                    pnl = proceeds - pos * entry_px * (1 + COMMISSION_RATE)
                    trades += 1
                    wins += int(pnl > 0)
                    hold_h += (times[i] - times[entry_i]) / np.timedelta64(1, 'h')
                    cash += proceeds
                    pos = 0
                    trail_stop = None
                    entry_bar_low = None
                    nav[i] = cash
                    continue

        if pos == 0:
            if any(np.isnan(x) for x in (aos[i - 1], aos[i], hi[i - 1], hi[i], atr[i])):
                nav[i] = cash
                continue
            a_val = atr[i]
            if a_val <= 0 or np.isnan(a_val):
                nav[i] = cash
                continue
            cross = (aos[i - 1] <= hi[i - 1] and aos[i] > hi[i]) or (
                aos[i] > hi[i] and aos[i - 1] <= hi[i - 1] + 1e-9)
            if cross:
                bp = px + SLIPPAGE
                cost = bp * (1 + COMMISSION_RATE)
                vol = int(cash / cost / 100) * 100
                if vol >= 100:
                    pos = vol
                    cash -= vol * cost
                    entry_px = bp
                    entry_i = i
                    entry_bar_low = float(low[i])
                    trail_stop = entry_bar_low - float(atr_init_mult) * float(a_val)

        nav[i] = cash + pos * px

    if pos > 0 and close[-1] > 0:
        sp = close[-1] - SLIPPAGE
        proceeds = pos * sp * (1 - COMMISSION_RATE)
        pnl = proceeds - pos * entry_px * (1 + COMMISSION_RATE)
        trades += 1
        wins += int(pnl > 0)
        hold_h += (times[-1] - times[entry_i]) / np.timedelta64(1, 'h')
        cash += proceeds
        nav[-1] = cash

    end_val = float(nav[-1])
    total_ret = (end_val - INIT_CASH) / INIT_CASH
    rets = []
    for j in range(1, n):
        if nav[j - 1] > 0:
            rets.append((nav[j] - nav[j - 1]) / nav[j - 1])
    rets = np.array(rets, dtype=float) if rets else np.array([0.0])
    sharpe = (rets.mean() / max(rets.std(ddof=1), 1e-12)) * np.sqrt(250 * 4) if len(rets) > 1 else 0.0
    peak = nav[0]
    max_dd = 0.0
    for v in nav:
        if v > peak:
            peak = v
        max_dd = max(max_dd, (peak - v) / peak)
    ann_ret = (1 + total_ret) ** (250 / max(n / 4.0, 1)) - 1 if total_ret > -1 else -1.0
    if trades < 5:
        return None
    return {
        'ann_return': ann_ret,
        'sharpe': sharpe,
        'max_dd': max_dd,
        'win_rate': wins / max(trades, 1),
        'trades': trades,
        'avg_hold_hours': hold_h / max(trades, 1),
        'end_value': end_val,
    }


def score_row(r):
    return (
        np.clip(r['ann_return'], -1, 5) * 0.35
        + np.clip(r['sharpe'], -5, 5) * 0.35
        + np.clip(r['win_rate'], 0, 1) * 0.15
        - np.clip(r['max_dd'], 0, 1) * 0.15
    )


_G_DF = None
_G_BASE_CACHE = {}


def _init_worker(df_dict):
    global _G_DF, _G_BASE_CACHE
    _G_DF = df_dict
    _G_BASE_CACHE = {}


def _eval_one(args):
    keys, combo = args
    params = dict(zip(keys, combo))
    if int(params['LENGTH_S']) >= int(params['LENGTH_L']):
        return None
    bk = (params['LENGTH_S'], params['LENGTH_L'], params['LENGTH_OS'])
    if bk not in _G_BASE_CACHE:
        _G_BASE_CACHE[bk] = build_base_indicators(
            _G_DF, params['LENGTH_S'], params['LENGTH_L'], params['LENGTH_OS'])
    ind = build_indicators(
        _G_DF, params['LENGTH_S'], params['LENGTH_L'], params['LENGTH_OS'],
        params['HI_AOS_PERIOD'], params['LO_AOS_PERIOD'], base=_G_BASE_CACHE[bk])
    r = backtest_adv(_G_DF, ind, params['ATR_INIT_MULT'], params['ATR_TRAIL_MULT'])
    if r is None:
        return None
    r.update(params)
    r['score'] = score_row(r)
    return r


CURRENT_DEFAULT = {
    'LENGTH_S': 10,
    'LENGTH_L': 20,
    'LENGTH_OS': 15,
    'HI_AOS_PERIOD': 15,
    'LO_AOS_PERIOD': 25,
    'ATR_INIT_MULT': 2.5,
    'ATR_TRAIL_MULT': 3.5,
}


def eval_named(df, params):
    ind = build_indicators(
        df, params['LENGTH_S'], params['LENGTH_L'], params['LENGTH_OS'],
        params['HI_AOS_PERIOD'], params['LO_AOS_PERIOD'])
    r = backtest_adv(df, ind, params['ATR_INIT_MULT'], params['ATR_TRAIL_MULT'])
    if r is None:
        return None
    r.update(params)
    r['score'] = score_row(r)
    return r


def main():
    global OHLCV_CSV, OUTPUT_JSON
    ap = argparse.ArgumentParser()
    ap.add_argument('--quick', action='store_true', help='粗网格快速搜索')
    ap.add_argument('--jobs', type=int, default=max(1, (mp.cpu_count() or 4) - 1), help='并行进程数')
    ap.add_argument('--csv', default='', help='OHLCV CSV，默认脚本目录 15994960m.csv')
    ap.add_argument('--out-json', default='', help='结果 JSON 路径')
    args = ap.parse_args()
    if args.csv:
        OHLCV_CSV = args.csv if os.path.isabs(args.csv) else os.path.join(_HERE, args.csv)
    if args.out_json:
        OUTPUT_JSON = args.out_json if os.path.isabs(args.out_json) else os.path.join(_HERE, args.out_json)
    grid = QUICK_GRID if args.quick else FULL_GRID

    t0 = time.time()
    df = load_ohlcv(OHLCV_CSV)
    keys = list(grid.keys())
    combos = [
        c for c in itertools.product(*[grid[k] for k in keys])
        if int(c[keys.index('LENGTH_S')]) < int(c[keys.index('LENGTH_L')])
    ]
    total = len(combos)
    print('组合数: %d (%s)  jobs=%d  止损对齐 QMT TRAIL_ER_SCALE=%.1f FLOOR=%.1f ER_W=%.2f' % (
        total, 'quick' if args.quick else 'full', args.jobs, TRAIL_ER_SCALE, TRAIL_DIST_FLOOR, ER_RSI_WEIGHT))
    cur = eval_named(df, CURRENT_DEFAULT)
    if cur:
        print(
            '当前默认 10/20/15/15/25 ATR=2.5/3.5 | 年化=%.2f%% 回撤=%.2f%% 夏普=%.2f 交易=%d 终值=%.0f'
            % (100 * cur['ann_return'], 100 * cur['max_dd'], cur['sharpe'], cur['trades'], cur['end_value'])
        )

    tasks = [(keys, c) for c in combos]
    results = []
    if args.jobs <= 1:
        _init_worker(df)
        for idx, task in enumerate(tasks):
            r = _eval_one(task)
            if r is not None:
                results.append(r)
            if (idx + 1) % 500 == 0 or idx + 1 == total:
                print('  %d/%d  %.0fs  有效=%d' % (idx + 1, total, time.time() - t0, len(results)))
    else:
        ctx = mp.get_context('spawn')
        with ctx.Pool(args.jobs, initializer=_init_worker, initargs=(df,)) as pool:
            for idx, r in enumerate(pool.imap_unordered(_eval_one, tasks, chunksize=32), 1):
                if r is not None:
                    results.append(r)
                if idx % 1000 == 0 or idx == total:
                    print('  %d/%d  %.0fs  有效=%d' % (idx, total, time.time() - t0, len(results)))

    if not results:
        print('无有效结果（交易次数过少）')
        sys.exit(1)

    df_res = pd.DataFrame(results).sort_values('score', ascending=False)
    best = df_res.iloc[0]
    param_keys = [
        'LENGTH_S', 'LENGTH_L', 'LENGTH_OS', 'HI_AOS_PERIOD', 'LO_AOS_PERIOD',
        'ATR_INIT_MULT', 'ATR_TRAIL_MULT',
    ]

    print('\n' + '=' * 60)
    print('最优参数')
    print('=' * 60)
    for k in param_keys:
        v = best[k]
        print('%s = %s' % (k, int(v) if k not in ('ATR_INIT_MULT', 'ATR_TRAIL_MULT') else float(v)))
    print('年化: %.2f%%  夏普: %.2f  回撤: %.2f%%  胜率: %.1f%%  交易: %d' % (
        best['ann_return'] * 100, best['sharpe'], best['max_dd'] * 100,
        best['win_rate'] * 100, int(best['trades'])))

    show = param_keys + ['ann_return', 'sharpe', 'max_dd', 'win_rate', 'trades', 'score']
    print('\nTop 20:')
    print(df_res.head(20)[show].to_string(index=False))

    payload = {
        'generated_at_utc': datetime.now(timezone.utc).isoformat(),
        'source': OHLCV_CSV,
        'bars': len(df),
        'mode': 'quick' if args.quick else 'full',
        'total_combos': total,
        'valid_combos': len(results),
        'params_grid': grid,
        'trail_fixed': {
            'ER_RSI_WEIGHT': ER_RSI_WEIGHT,
            'TRAIL_ER_SCALE': TRAIL_ER_SCALE,
            'TRAIL_DIST_FLOOR': TRAIL_DIST_FLOOR,
        },
        'current_default': ({
            k: (float(cur[k]) if k in ('ATR_INIT_MULT', 'ATR_TRAIL_MULT', 'ann_return', 'sharpe', 'max_dd', 'win_rate', 'score', 'end_value') else int(cur[k]))
            for k in show
        } if cur else None),
        'best': {k: (float(best[k]) if k in ('ATR_INIT_MULT', 'ATR_TRAIL_MULT', 'ann_return', 'sharpe', 'max_dd', 'win_rate', 'score', 'end_value', 'avg_hold_hours') else int(best[k])) for k in show},
        'top_20': df_res.head(20)[show].to_dict(orient='records'),
    }
    with open(OUTPUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print('\n已写入: %s' % OUTPUT_JSON)
    print('总耗时: %.0f 秒' % (time.time() - t0))


if __name__ == '__main__':
    main()
