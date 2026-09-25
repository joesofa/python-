# -*- coding: utf-8 -*-
"""Refine TRAIL/ER/RSI params (RUMI策略_QMT.py:64-70) on 15994960m.csv."""
import itertools
import json
import os
import time

import pandas as pd

import rumi_adv_60m_param_search as s

_HERE = os.path.dirname(os.path.abspath(__file__))
OUT_JSON = os.path.join(_HERE, 'rumi_adv_60m_trail_refine_result.json')

SIGNAL_SETS = [
    {
        'name': 'current',
        'LENGTH_S': 10, 'LENGTH_L': 20, 'LENGTH_OS': 15,
        'HI_AOS_PERIOD': 15, 'LO_AOS_PERIOD': 25,
        'ATR_INIT_MULT': 2.5, 'ATR_TRAIL_MULT': 3.5,
    },
    {
        'name': 'score_best',
        'LENGTH_S': 5, 'LENGTH_L': 20, 'LENGTH_OS': 15,
        'HI_AOS_PERIOD': 10, 'LO_AOS_PERIOD': 35,
        'ATR_INIT_MULT': 2.0, 'ATR_TRAIL_MULT': 3.0,
    },
    {
        'name': 'low_dd',
        'LENGTH_S': 20, 'LENGTH_L': 30, 'LENGTH_OS': 20,
        'HI_AOS_PERIOD': 25, 'LO_AOS_PERIOD': 20,
        'ATR_INIT_MULT': 2.5, 'ATR_TRAIL_MULT': 2.5,
    },
]

TRAIL_GRID = {
    'TRAIL_ER_SCALE': [2.0, 2.4, 2.8, 3.2],
    'TRAIL_DIST_FLOOR': [1.0, 1.3, 1.6],
    'ER_RSI_WEIGHT': [0.15, 0.25, 0.35],
    'ER_PERIOD': [8, 10, 14],
    'RSI_PERIOD': [10, 14],
    'RSI_OVERBOUGHT': [65.0, 70.0, 75.0],
    'RSI_OVERSOLD': [25.0, 30.0, 35.0],
}


def apply_trail(params):
    s.TRAIL_ER_SCALE = float(params['TRAIL_ER_SCALE'])
    s.TRAIL_DIST_FLOOR = float(params['TRAIL_DIST_FLOOR'])
    s.ER_RSI_WEIGHT = float(params['ER_RSI_WEIGHT'])
    s.ER_PERIOD = int(params['ER_PERIOD'])
    s.RSI_PERIOD = int(params['RSI_PERIOD'])
    s.RSI_OVERBOUGHT = float(params['RSI_OVERBOUGHT'])
    s.RSI_OVERSOLD = float(params['RSI_OVERSOLD'])


def main():
    t0 = time.time()
    df = s.load_ohlcv()
    keys = list(TRAIL_GRID.keys())
    combos = list(itertools.product(*[TRAIL_GRID[k] for k in keys]))
    print('trail combos=%d  signal_sets=%d  total=%d' % (
        len(combos), len(SIGNAL_SETS), len(combos) * len(SIGNAL_SETS)))

    ind_cache = {}
    results = []
    default_rows = []
    for sig in SIGNAL_SETS:
        sk = (sig['LENGTH_S'], sig['LENGTH_L'], sig['LENGTH_OS'], sig['HI_AOS_PERIOD'], sig['LO_AOS_PERIOD'])
        for idx, combo in enumerate(combos, 1):
            trail = dict(zip(keys, combo))
            apply_trail(trail)
            ik = sk + (s.ER_PERIOD, s.RSI_PERIOD)
            if ik not in ind_cache:
                ind_cache[ik] = s.build_indicators(
                    df, sig['LENGTH_S'], sig['LENGTH_L'], sig['LENGTH_OS'],
                    sig['HI_AOS_PERIOD'], sig['LO_AOS_PERIOD'])
            r = s.backtest_adv(df, ind_cache[ik], sig['ATR_INIT_MULT'], sig['ATR_TRAIL_MULT'])
            if r is None:
                continue
            row = dict(r)
            row.update(sig)
            row.update(trail)
            row['score'] = s.score_row(row)
            results.append(row)
            is_default = (
                trail['TRAIL_ER_SCALE'] == 2.8
                and trail['TRAIL_DIST_FLOOR'] == 1.3
                and trail['ER_RSI_WEIGHT'] == 0.25
                and trail['ER_PERIOD'] == 10
                and trail['RSI_PERIOD'] == 14
                and trail['RSI_OVERBOUGHT'] == 70.0
                and trail['RSI_OVERSOLD'] == 30.0
            )
            if is_default:
                default_rows.append(row)
        print('  done %s  elapsed=%.0fs  valid=%d' % (sig['name'], time.time() - t0, len(results)))

    show = [
        'name', 'TRAIL_ER_SCALE', 'TRAIL_DIST_FLOOR', 'ER_RSI_WEIGHT',
        'ER_PERIOD', 'RSI_PERIOD', 'RSI_OVERBOUGHT', 'RSI_OVERSOLD',
        'ann_return', 'sharpe', 'max_dd', 'win_rate', 'trades', 'score',
    ]
    df_res = pd.DataFrame(results).sort_values('score', ascending=False)

    print('\ncurrent 64-70 defaults on each signal set:')
    for row in default_rows:
        print(
            '  %s | scale=%.1f floor=%.1f w=%.2f er=%d rsi=%d ob/os=%.0f/%.0f | '
            'ann=%.2f%% dd=%.2f%% sharpe=%.2f trades=%d score=%.3f'
            % (
                row['name'], row['TRAIL_ER_SCALE'], row['TRAIL_DIST_FLOOR'],
                row['ER_RSI_WEIGHT'], row['ER_PERIOD'], row['RSI_PERIOD'],
                row['RSI_OVERBOUGHT'], row['RSI_OVERSOLD'],
                100 * row['ann_return'], 100 * row['max_dd'], row['sharpe'],
                row['trades'], row['score'],
            )
        )

    print('\nbest trail per signal set:')
    for name in [x['name'] for x in SIGNAL_SETS]:
        sub = df_res[df_res['name'] == name]
        if sub.empty:
            continue
        best = sub.iloc[0]
        base = next(x for x in default_rows if x['name'] == name)
        print(
            '  %s best | scale=%.1f floor=%.1f w=%.2f er=%d rsi=%d ob/os=%.0f/%.0f | '
            'ann=%.2f%% dd=%.2f%% (default ann=%.2f%% dd=%.2f%%)'
            % (
                name, best['TRAIL_ER_SCALE'], best['TRAIL_DIST_FLOOR'],
                best['ER_RSI_WEIGHT'], best['ER_PERIOD'], best['RSI_PERIOD'],
                best['RSI_OVERBOUGHT'], best['RSI_OVERSOLD'],
                100 * best['ann_return'], 100 * best['max_dd'],
                100 * base['ann_return'], 100 * base['max_dd'],
            )
        )
        print(sub.head(5)[show].to_string(index=False))
        print()

    unique_metrics = df_res.groupby('name')[['ann_return', 'max_dd', 'trades']].nunique()
    print('distinct (ann/dd/trades) per signal set:\n', unique_metrics)

    payload = {
        'source': s.OHLCV_CSV,
        'bars': len(df),
        'grid': TRAIL_GRID,
        'signal_sets': SIGNAL_SETS,
        'defaults': default_rows,
        'best_per_set': {
            name: df_res[df_res['name'] == name].iloc[0][show].to_dict()
            for name in [x['name'] for x in SIGNAL_SETS]
            if not df_res[df_res['name'] == name].empty
        },
        'top_20': df_res.head(20)[show].to_dict(orient='records'),
    }
    with open(OUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, default=float)
    print('wrote', OUT_JSON, 'elapsed=%.0fs' % (time.time() - t0))


if __name__ == '__main__':
    main()
