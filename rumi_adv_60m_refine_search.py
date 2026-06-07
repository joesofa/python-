# -*- coding: utf-8 -*-
"""
RUMI Adv v2 精细参数搜索（不覆盖既有 rumi_adv_60m_best_params.json）。

基于 version/RUMI策略/20260519_v2_RUMI策略_QMT_进阶KRange_OSS.py 的原始逻辑：
OS=SMA/WMA, AOS 突破开多，AOS 跌破/KRange 跟踪止损平多。
"""
import itertools
import json
import multiprocessing as mp
import os
import time
import argparse
from datetime import datetime, timezone

import pandas as pd

import rumi_adv_60m_param_search as base


HERE = os.path.dirname(os.path.abspath(__file__))
OUTPUT_JSON = os.path.join(HERE, 'rumi_adv_60m_refine_best_params.json')

REFINE_GRID = {
    'LENGTH_S': [5, 10, 15],
    'LENGTH_L': [20, 30, 40, 60],
    'LENGTH_OS': [10, 15, 20, 25],
    'HI_AOS_PERIOD': [8, 10, 12, 15, 20],
    'LO_AOS_PERIOD': [20, 25, 30, 35],
    'ATR_INIT_MULT': [1.0, 1.5, 2.0, 2.5],
    'ATR_TRAIL_MULT': [2.0, 2.5, 3.0, 3.5],
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--jobs', type=int, default=1, help='并行进程数；受限环境建议用 1')
    args = ap.parse_args()
    jobs = max(1, int(args.jobs))
    df = base.load_ohlcv()
    keys = list(REFINE_GRID.keys())
    combos = list(itertools.product(*[REFINE_GRID[k] for k in keys]))
    total = len(combos)
    print('精细搜索组合数: %d  jobs=%d' % (total, jobs))
    t0 = time.time()

    tasks = [(keys, c) for c in combos]
    results = []
    if jobs <= 1:
        base._init_worker(df)
        for idx, task in enumerate(tasks, 1):
            r = base._eval_one(task)
            if r is not None:
                results.append(r)
            if idx % 1000 == 0 or idx == total:
                print('  %d/%d  %.0fs  有效=%d' % (idx, total, time.time() - t0, len(results)))
    else:
        ctx = mp.get_context('spawn')
        with ctx.Pool(jobs, initializer=base._init_worker, initargs=(df,)) as pool:
            for idx, r in enumerate(pool.imap_unordered(base._eval_one, tasks, chunksize=32), 1):
                if r is not None:
                    results.append(r)
                if idx % 1000 == 0 or idx == total:
                    print('  %d/%d  %.0fs  有效=%d' % (idx, total, time.time() - t0, len(results)))

    if not results:
        raise SystemExit('无有效结果')

    res = pd.DataFrame(results).sort_values('score', ascending=False)
    param_keys = [
        'LENGTH_S', 'LENGTH_L', 'LENGTH_OS', 'HI_AOS_PERIOD', 'LO_AOS_PERIOD',
        'ATR_INIT_MULT', 'ATR_TRAIL_MULT',
    ]
    metrics = ['ann_return', 'sharpe', 'max_dd', 'win_rate', 'trades', 'avg_hold_hours', 'end_value', 'score']
    cols = param_keys + metrics
    best = res.iloc[0]

    print('\n最优参数:')
    for k in param_keys:
        v = best[k]
        print('%s = %s' % (k, int(v) if k not in ('ATR_INIT_MULT', 'ATR_TRAIL_MULT') else float(v)))
    print('年化 %.2f%%  夏普 %.2f  回撤 %.2f%%  胜率 %.1f%%  交易 %d  期末 %.0f' % (
        best['ann_return'] * 100, best['sharpe'], best['max_dd'] * 100,
        best['win_rate'] * 100, int(best['trades']), best['end_value']))

    print('\nTop 20:')
    print(res.head(20)[cols].to_string(index=False))

    payload = {
        'generated_at_utc': datetime.now(timezone.utc).isoformat(),
        'source': base.OHLCV_CSV,
        'bars': len(df),
        'mode': 'refine',
        'total_combos': total,
        'valid_combos': len(results),
        'params_grid': REFINE_GRID,
        'best': res.head(1)[cols].to_dict(orient='records')[0],
        'top_20': res.head(20)[cols].to_dict(orient='records'),
    }
    with open(OUTPUT_JSON, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print('\n已写入: %s' % OUTPUT_JSON)
    print('总耗时: %.0f 秒' % (time.time() - t0))


if __name__ == '__main__':
    main()
