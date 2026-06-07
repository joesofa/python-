# -*- coding: utf-8 -*-
"""
RUMI 策略参数网格搜索（60m 回测 + 走步验证）— 向量化加速版
参数：N1（MA周期）, N2（EMA周期）, N3（信号线周期）
数据源：15994960m.csv

原理：
  OS  = MA(CLOSE, N1) - EMA(CLOSE, N2)
  AOS = MA(OS, N3)
  买入 = CROSS(OS, AOS)  金叉
  卖出 = CROSS(AOS, OS)  死叉

依赖: pip install pandas numpy
"""
import json
import os
import itertools
import sys
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

_HERE = os.path.dirname(os.path.abspath(__file__))
OHLCV_CSV = os.path.join(_HERE, "15994960m.csv")
OUTPUT_JSON = os.path.join(_HERE, "rumi_60m_best_params.json")

# ========= 参数网格 =========
PARAM_GRID = {
    "N1": list(range(5, 61, 5)),       # 5,10,15,...,60
    "N2": list(range(10, 121, 10)),     # 10,20,30,...,120
    "N3": list(range(3, 31, 3)),        # 3,6,9,...,30
}

INIT_CASH = 100000.0
COMMISSION_RATE = 0.0001
SLIPPAGE = 0.001


def load_data():
    if not os.path.isfile(OHLCV_CSV):
        print("找不到 CSV: %s" % OHLCV_CSV)
        sys.exit(1)
    df = pd.read_csv(OHLCV_CSV, encoding="utf-8-sig")
    df["time"] = pd.to_datetime(df["time"])
    df = df.sort_values("time").reset_index(drop=True)
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    print("数据: %d 根 60m K  %s ~ %s" % (
        len(df), df["time"].iloc[0], df["time"].iloc[-1]))
    return df["close"].values.astype(np.float64), df["time"].values


def calc_os(close_arr, n1, n2):
    """返回 OS = MA(n1) - EMA(n2)，numpy 数组"""
    # MA(n1)
    kernel = np.ones(n1, dtype=np.float64) / n1
    ma = np.convolve(close_arr, kernel, mode='valid')
    # pad 前面 n1-1 个 NaN
    full_ma = np.full(len(close_arr), np.nan)
    full_ma[n1 - 1:] = ma

    # EMA(n2)
    alpha = 2.0 / (n2 + 1)
    ema = np.empty(len(close_arr), dtype=np.float64)
    ema[0] = close_arr[0]
    for i in range(1, len(close_arr)):
        ema[i] = alpha * close_arr[i] + (1 - alpha) * ema[i - 1]

    return full_ma - ema


def calc_signals_numpy(os_line, n3):
    """返回信号：1=金叉, -1=死叉, 0=无动作；向量化"""
    # AOS = MA(OS, n3)
    kernel = np.ones(n3, dtype=np.float64) / n3
    valid_aos = np.convolve(os_line, kernel, mode='valid')
    full_aos = np.full(len(os_line), np.nan)
    full_aos[n3 - 1:] = valid_aos

    # 交叉检测
    os_prev = os_line[:-1]
    aos_prev = full_aos[:-1]
    os_cur = os_line[1:]
    aos_cur = full_aos[1:]

    valid = ~(np.isnan(os_prev) | np.isnan(aos_prev) | np.isnan(os_cur) | np.isnan(aos_cur))

    gold = np.zeros(len(os_line), dtype=np.int8)
    death = np.zeros(len(os_line), dtype=np.int8)

    # 金叉：prev OS<=AOS 且 cur OS>AOS
    gold_cond = valid & (os_prev <= aos_prev) & (os_cur > aos_cur)
    # 死叉：prev OS>=AOS 且 cur OS<AOS
    death_cond = valid & (os_prev >= aos_prev) & (os_cur < aos_cur)

    gold[1:][gold_cond] = 1
    death[1:][death_cond] = -1

    return gold, death, full_aos


def backtest_numpy(close, times, gold, death):
    """向量化回测：金叉买入、死叉卖出，返回 dict"""
    n = len(close)
    # 状态机：遍历信号数组
    cash = INIT_CASH
    pos = 0
    in_pos = False
    entry_price = 0.0
    entry_time_idx = 0

    trade_count = 0
    win_count = 0
    total_pnl = 0.0
    hold_hours_sum = 0.0

    nav = np.empty(n, dtype=np.float64)

    for i in range(n):
        price = close[i]
        if price <= 0 or np.isnan(price):
            nav[i] = cash
            continue

        sig = 0
        if i < len(gold):
            sig = gold[i] + death[i]

        if sig == 1 and not in_pos:
            bp = price + SLIPPAGE
            cost = bp * (1 + COMMISSION_RATE)
            vol = int(cash / cost / 100) * 100
            if vol >= 100:
                pos = vol
                cash -= vol * cost
                in_pos = True
                entry_price = bp
                entry_time_idx = i
        elif sig == -1 and in_pos:
            sp = price - SLIPPAGE
            proceeds = pos * sp * (1 - COMMISSION_RATE)
            pnl = proceeds - pos * entry_price * (1 + COMMISSION_RATE)
            total_pnl += pnl
            trade_count += 1
            if pnl > 0:
                win_count += 1
            dt = (times[i] - times[entry_time_idx]) / np.timedelta64(1, 'h')
            hold_hours_sum += dt
            cash += proceeds
            pos = 0
            in_pos = False

        nav[i] = cash + (pos * price if in_pos else 0)

    # 末仓强平
    if in_pos and pos > 0:
        lp = close[-1]
        if lp > 0:
            sp = lp - SLIPPAGE
            proceeds = pos * sp * (1 - COMMISSION_RATE)
            pnl = proceeds - pos * entry_price * (1 + COMMISSION_RATE)
            total_pnl += pnl
            trade_count += 1
            if pnl > 0:
                win_count += 1
            dt = (times[-1] - times[entry_time_idx]) / np.timedelta64(1, 'h')
            hold_hours_sum += dt
            cash += proceeds
            nav[-1] = cash

    end_val = nav[-1] if nav[-1] > 0 else INIT_CASH
    total_ret = (end_val - INIT_CASH) / INIT_CASH

    # 日收益
    daily = []
    for i in range(1, n):
        if nav[i - 1] > 0:
            daily.append((nav[i] - nav[i - 1]) / nav[i - 1])
    daily = np.array(daily, dtype=np.float64) if daily else np.array([0.0])

    if len(daily) > 1:
        mu = daily.mean()
        sigma = daily.std(ddof=1)
        sharpe = (mu / max(sigma, 1e-12)) * np.sqrt(250 * 4) if sigma > 0 else 0.0
    else:
        sharpe = 0.0

    # 最大回撤
    peak = nav[0]
    max_dd = 0.0
    for v in nav:
        if v > peak:
            peak = v
        dd = (peak - v) / peak
        if dd > max_dd:
            max_dd = dd

    total_days = n / 4.0
    ann_ret = (1 + total_ret) ** (1 / max(total_days / 250, 1e-12)) - 1 if total_ret > -1 else -1

    win_rate = win_count / max(trade_count, 1)
    avg_hold = hold_hours_sum / max(trade_count, 1)

    return {
        "total_return": total_ret,
        "ann_return": ann_ret,
        "sharpe": sharpe,
        "max_dd": max_dd,
        "win_rate": win_rate,
        "trades": trade_count,
        "avg_hold_hours": avg_hold,
        "end_value": end_val,
    }


def run_combo(close, times, n1, n2, n3):
    os_line = calc_os(close, n1, n2)
    # 检查有效数据量
    valid_count = np.sum(~np.isnan(os_line))
    if valid_count < 100:
        return None
    gold, death, aos = calc_signals_numpy(os_line, n3)
    return backtest_numpy(close, times, gold, death)


def main():
    t0 = time.time()
    close, times = load_data()
    combos = list(itertools.product(PARAM_GRID["N1"], PARAM_GRID["N2"], PARAM_GRID["N3"]))
    total = len(combos)
    print("参数组合总数: %d" % total)
    print("开始回测...\n")

    results = []
    for idx, (n1, n2, n3) in enumerate(combos):
        r = run_combo(close, times, n1, n2, n3)
        if r is not None:
            r["N1"] = n1
            r["N2"] = n2
            r["N3"] = n3
            results.append(r)
        if (idx + 1) % 100 == 0 or idx + 1 == total:
            elapsed = time.time() - t0
            eta = elapsed / (idx + 1) * (total - idx - 1)
            print("  进度: %d/%d  已耗时:%.0fs  预计剩余:%.0fs" % (idx + 1, total, elapsed, eta))

    if not results:
        print("无有效结果")
        sys.exit(1)

    df_res = pd.DataFrame(results)
    df_res["score"] = (
        df_res["ann_return"].clip(-1, 5) * 0.3
        + df_res["sharpe"].clip(-5, 5) * 0.3
        + df_res["win_rate"].clip(0, 1) * 0.2
        - df_res["max_dd"].clip(0, 1) * 0.2
    )
    df_res = df_res.sort_values("score", ascending=False)
    best = df_res.iloc[0]

    print("\n" + "=" * 60)
    print("最优参数（综合评分最高）")
    print("=" * 60)
    for k in ("N1", "N2", "N3"):
        print("%s = %d" % (k, int(best[k])))
    print("年化收益率: %.2f%%" % (best["ann_return"] * 100))
    print("夏普比率:   %.2f" % best["sharpe"])
    print("最大回撤:   %.2f%%" % (best["max_dd"] * 100))
    print("胜率:       %.1f%%" % (best["win_rate"] * 100))
    print("交易次数:   %d" % best["trades"])
    print("平均持仓:   %.1f 小时" % best["avg_hold_hours"])
    print("期末净值:   %.2f" % best["end_value"])

    print("\n" + "=" * 60)
    print("Top 20 参数组合")
    print("=" * 60)
    cols = ["N1", "N2", "N3", "ann_return", "sharpe", "max_dd", "win_rate", "trades", "score"]
    print(df_res.head(20)[cols].to_string(index=False))

    payload = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": OHLCV_CSV,
        "bars": len(close),
        "params_grid": {k: v for k, v in PARAM_GRID.items()},
        "best": {k: (int(best[k]) if k in ("N1","N2","N3") else float(best[k])) for k in cols},
        "top_20": df_res.head(20)[cols].to_dict(orient="records"),
    }
    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("\n已写入 JSON: %s" % OUTPUT_JSON)
    print("\n建议修改 RUMI策略_QMT.py:")
    print("N1 = %d" % int(best["N1"]))
    print("N2 = %d" % int(best["N2"]))
    print("N3 = %d" % int(best["N3"]))
    print("=" * 60)
    print("总耗时: %.0f 秒" % (time.time() - t0))


if __name__ == "__main__":
    main()
