#encoding:utf-8
"""
趋势线策略参数优化程序 V3 - 单线程优化版
默认使用根目录 58820060m.csv（同花顺 60m 前复权导出，GBK）；亦可传入已整理 60m 表。

数据格式:
- 58820060m.csv: 第 1 行为说明、第 2 行为表头，列 日期,时间,开盘,最高,最低,收盘,成交量,…
- 其他: 含 time(或 datetime)、open,high,low,close、volume(或 vol)，如 15994960m.csv
"""
import time
import json
import os
import argparse
import numpy as np
import pandas as pd
from itertools import product

_BASE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CSV = os.path.join(_BASE, "58820060m.csv")


def _read_csv_autoline(path, skiprows=0):
    for enc in ("utf-8-sig", "gbk", "gb18030"):
        try:
            return pd.read_csv(path, skiprows=skiprows, encoding=enc)
        except UnicodeDecodeError:
            continue
    return pd.read_csv(path, skiprows=skiprows, encoding="gbk", errors="replace")


def _is_tonghuashun_title_line_file(text):
    """第 1 行多为「代码+名称+分钟线+前复权」等同花顺/通达信导出说明行。"""
    return "分钟线" in text or "前复权" in text


def _read_file_head(path, nbytes=4000):
    for enc in ("utf-8-sig", "gbk", "gb18030"):
        try:
            with open(path, "r", encoding=enc, errors="strict") as f:
                return f.read(nbytes)
        except (UnicodeDecodeError, UnicodeError):
            continue
    with open(path, "r", encoding="gbk", errors="replace") as f:
        return f.read(nbytes)


def _row_ts_from_date_intime(r, dcol, tcol):
    d = pd.to_datetime(r[dcol], errors="coerce")
    t = r[tcol]
    try:
        ts = str(int(float(t))).zfill(4)
    except (TypeError, ValueError):
        return pd.NaT
    h, mi = int(ts[:2]), int(ts[2:])
    if pd.isna(d):
        return pd.NaT
    return d.replace(hour=h, minute=mi, second=0, microsecond=0)


def _load_tonghuashun_skip1(path):
    """跳过第 1 行说明。支持 中文(日期+时间) 或 英文(Date+time)。time 为 930/1030 四位."""
    df = _read_csv_autoline(path, skiprows=1)
    if "日期" in df.columns and "成交量" in df.columns:
        df = df.rename(
            columns={
                "开盘": "open",
                "最高": "high",
                "最低": "low",
                "收盘": "close",
                "成交量": "vol",
            }
        )
        dcol, tcol = "日期", "时间"
    elif "Date" in df.columns and "time" in df.columns and "volume" in df.columns:
        df = df.rename(columns={"volume": "vol"})
        dcol, tcol = "Date", "time"
    else:
        low = {str(c).strip().lower(): c for c in df.columns}
        if "date" in low and "time" in low and "volume" in low:
            df = df.rename(
                columns={
                    low["date"]: "Date",
                    low["time"]: "time",
                    low["open"]: "open",
                    low["high"]: "high",
                    low["low"]: "low",
                    low["close"]: "close",
                    low["volume"]: "vol",
                }
            )
            dcol, tcol = "Date", "time"
        else:
            raise ValueError("无法识别同花顺/导出格式: 需 日期+时间+成交量 或 Date+time+volume")
    for c in ("open", "high", "low", "close", "vol"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["time"] = df.apply(lambda r: _row_ts_from_date_intime(r, dcol, tcol), axis=1)
    return df


def _load_flat_60m(path):
    df = _read_csv_autoline(path, skiprows=0)
    if "datetime" in df.columns:
        df = df.rename(columns={"datetime": "time"})
    if "volume" in df.columns:
        df = df.rename(columns={"volume": "vol"})
    if "time" not in df.columns or "vol" not in df.columns:
        raise ValueError("csv 需含 time(或 datetime) 与 volume(或 vol): %s" % path)
    df["time"] = pd.to_datetime(df["time"], errors="coerce")
    for c in ("open", "high", "low", "close", "vol"):
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def load_ohlcv_60m(csv_path):
    """
    读入 60m OHLCV，统一为列 time, open, high, low, close, vol。
    """
    csv_path = os.path.abspath(csv_path)
    head = _read_file_head(csv_path)
    if _is_tonghuashun_title_line_file(head):
        df = _load_tonghuashun_skip1(csv_path)
    else:
        df = _load_flat_60m(csv_path)
    need = ("time", "open", "high", "low", "close", "vol")
    for c in need:
        if c not in df.columns:
            raise ValueError("缺少列 %s: %s" % (c, csv_path))
    df = df.dropna(subset=["time"]).sort_values("time").reset_index(drop=True)
    return df

def find_swing_points_fast(values, window, start_idx, end_idx, n_total):
    """用 numpy 加速查找 swing 点"""
    n = end_idx - start_idx
    if n <= 0:
        return []
    result = []
    for k in range(n):
        i = start_idx + k
        lo = max(0, i - window)
        hi = min(n_total, i + window + 1)
        v = values[i]
        if window == 2:
            if v < values[lo:i].min() and v < values[i+1:hi].min():
                result.append(i)
        elif window == 3:
            if v < values[lo:i].min() and v < values[i+1:hi].min():
                result.append(i)
        elif window == 5:
            if v < values[lo:i].min() and v < values[i+1:hi].min():
                result.append(i)
        else:
            if v < values[lo:i].min() and v < values[i+1:hi].min():
                result.append(i)
    return result

def backtest(params, lows, highs, closes, volumes, n_total):
    SWING_WINDOW, TRENDLINE_TOUCH_PCT, MIN_TOUCHES, BREAKOUT_LOOKBACK, TRENDLINE_CONFIRM_BARS, TRS_STOP_PCT, BREAKOUT_VOL_RATIO, VOL_MA_PERIOD = params

    need = BREAKOUT_LOOKBACK + SWING_WINDOW * 2 + TRENDLINE_CONFIRM_BARS + 10
    if n_total < need + 30:
        return None

    vm = int(VOL_MA_PERIOD)
    vol_ma = np.zeros(n_total)
    for i in range(vm, n_total):
        vol_ma[i] = float(volumes[i - vm : i].mean())
    for i in range(min(vm, n_total)):
        vol_ma[i] = float(volumes[: i + 1].mean()) if i > 0 else float(volumes[0])

    cash = 100000.0
    position = 0
    entry_price = 0.0
    long_stop_trs = None
    trades = []
    max_equity = cash
    max_drawdown = 0.0

    tp = TRENDLINE_TOUCH_PCT
    tp2 = TRENDLINE_TOUCH_PCT * 2
    stop_factor = 1.0 - TRS_STOP_PCT / 100.0

    for bar_idx in range(need, n_total):
        curr_close = closes[bar_idx]
        curr_low = lows[bar_idx]
        prev_close = closes[bar_idx-1]
        curr_vol = volumes[bar_idx]
        vol_surge = curr_vol >= vol_ma[bar_idx] * BREAKOUT_VOL_RATIO
        is_bullish = curr_close > prev_close

        # 找swing点
        search_start = max(SWING_WINDOW, bar_idx - BREAKOUT_LOOKBACK - SWING_WINDOW)
        search_end = min(bar_idx - SWING_WINDOW, n_total)

        swing_low_list = find_swing_points_fast(lows, SWING_WINDOW, search_start, search_end, n_total)
        swing_high_list = find_swing_points_fast(highs, SWING_WINDOW, search_start, search_end, n_total)

        # 上升线
        up_line = None
        up_dist = 0.0
        if len(swing_low_list) >= 2:
            recent = [i for i in swing_low_list if i >= bar_idx - BREAKOUT_LOOKBACK]
            if len(recent) >= 2:
                x0, x1 = recent[-2], recent[-1]
                y0, y1 = lows[x0], lows[x1]
                dx = x1 - x0
                if dx != 0:
                    slope = (y1 - y0) / dx
                    if slope > 0:
                        intercept = y0 - slope * x0
                        # 用 numpy 加速触点计算
                        recent_arr = np.array(recent)
                        tv_arr = slope * recent_arr + intercept
                        valid = tv_arr > 0
                        dist_arr = np.abs(lows[recent_arr] - tv_arr) / tv_arr * 100.0
                        tc = int(np.sum((dist_arr <= tp) & valid))
                        if tc >= MIN_TOUCHES:
                            up_line = (slope, intercept)
                            tv_curr = slope * bar_idx + intercept
                            if tv_curr > 0:
                                up_dist = (curr_close - tv_curr) / tv_curr * 100.0

        # 下降线
        down_line = None
        down_dist = 0.0
        if len(swing_high_list) >= 2:
            recent = [i for i in swing_high_list if i >= bar_idx - BREAKOUT_LOOKBACK]
            if len(recent) >= 2:
                x0, x1 = recent[-2], recent[-1]
                y0, y1 = highs[x0], highs[x1]
                dx = x1 - x0
                if dx != 0:
                    slope = (y1 - y0) / dx
                    if slope < 0:
                        intercept = y0 - slope * x0
                        recent_arr = np.array(recent)
                        tv_arr = slope * recent_arr + intercept
                        valid = tv_arr > 0
                        dist_arr = np.abs(highs[recent_arr] - tv_arr) / tv_arr * 100.0
                        tc = int(np.sum((dist_arr <= tp) & valid))
                        if tc >= MIN_TOUCHES:
                            down_line = (slope, intercept)
                            tv_curr = slope * bar_idx + intercept
                            if tv_curr > 0:
                                down_dist = (curr_close - tv_curr) / tv_curr * 100.0

        # 上升线
        up_line = None
        up_dist = 0.0
        up_touches = 0
        if len(swing_low_list) >= 2:
            recent = [i for i in swing_low_list if i >= bar_idx - BREAKOUT_LOOKBACK]
            if len(recent) >= 2:
                x0, x1 = recent[-2], recent[-1]
                y0, y1 = lows[x0], lows[x1]
                if x1 != x0:
                    slope = (y1 - y0) / (x1 - x0)
                    if slope > 0:
                        intercept = y0 - slope * x0
                        tc = 0
                        for si in recent:
                            tv = slope * si + intercept
                            if tv > 0:
                                dist = abs(lows[si] - tv) / tv * 100.0
                                if dist <= TRENDLINE_TOUCH_PCT:
                                    tc += 1
                        if tc >= MIN_TOUCHES:
                            up_line = (slope, intercept)
                            tv_curr = slope * bar_idx + intercept
                            if tv_curr > 0:
                                up_dist = (curr_close - tv_curr) / tv_curr * 100.0
                            up_touches = tc

        # 下降线
        down_line = None
        down_dist = 0.0
        down_touches = 0
        if len(swing_high_list) >= 2:
            recent = [i for i in swing_high_list if i >= bar_idx - BREAKOUT_LOOKBACK]
            if len(recent) >= 2:
                x0, x1 = recent[-2], recent[-1]
                y0, y1 = highs[x0], highs[x1]
                if x1 != x0:
                    slope = (y1 - y0) / (x1 - x0)
                    if slope < 0:
                        intercept = y0 - slope * x0
                        tc = 0
                        for si in recent:
                            tv = slope * si + intercept
                            if tv > 0:
                                dist = abs(highs[si] - tv) / tv * 100.0
                                if dist <= TRENDLINE_TOUCH_PCT:
                                    tc += 1
                        if tc >= MIN_TOUCHES:
                            down_line = (slope, intercept)
                            tv_curr = slope * bar_idx + intercept
                            if tv_curr > 0:
                                down_dist = (curr_close - tv_curr) / tv_curr * 100.0
                            down_touches = tc

        # 买入
        if position <= 0:
            buy = False
            if up_line is not None and -tp <= up_dist <= tp and is_bullish:
                buy = True
            if down_line is not None and vol_surge:
                tv_c = down_line[0] * bar_idx + down_line[1]
                tv_p = down_line[0] * (bar_idx-1) + down_line[1]
                if curr_close > tv_c and prev_close <= tv_p:
                    buy = True
            if up_line is not None and is_bullish and -tp2 <= up_dist <= tp:
                tv_p = up_line[0] * (bar_idx-1) + up_line[1]
                if tv_p > 0:
                    pd_prev = (prev_close - tv_p) / tv_p * 100.0
                    if pd_prev < up_dist and pd_prev <= 0:
                        buy = True
            if buy:
                shares = int(cash / curr_close / 100) * 100
                if shares >= 100:
                    cash -= shares * curr_close
                    position = shares
                    entry_price = curr_close
                    long_stop_trs = curr_close * stop_factor

        # 持仓
        if position > 0:
            new_anchor = curr_close * stop_factor
            long_stop_trs = max(long_stop_trs, new_anchor) if long_stop_trs else new_anchor

            sell = False
            if up_line is not None and up_dist < -tp:
                sell = True
            if curr_low <= long_stop_trs:
                sell = True
            if sell:
                cash += position * curr_close
                trades.append((curr_close - entry_price) / entry_price * 100.0)
                position = 0
                long_stop_trs = None

        equity = cash + position * curr_close if position > 0 else cash
        if equity > max_equity:
            max_equity = equity
        dd = (max_equity - equity) / max_equity * 100.0 if max_equity > 0 else 0
        if dd > max_drawdown:
            max_drawdown = dd

    n_trades = len(trades)
    if n_trades == 0:
        return None

    win_rate = sum(1 for t in trades if t > 0) / n_trades * 100.0
    total_return = (equity - 100000.0) / 100000.0 * 100.0
    if n_trades > 1:
        ra = np.array(trades)
        sharpe = np.mean(ra) / np.std(ra) * np.sqrt(252) if np.std(ra) > 0 else 0
    else:
        sharpe = 0

    return (round(total_return, 2), n_trades, round(win_rate, 2), round(max_drawdown, 2), round(sharpe, 4), round(equity, 2))


def main():
    ap = argparse.ArgumentParser(description="趋势线策略参数网格优化")
    ap.add_argument(
        "--csv",
        default=DEFAULT_CSV,
        help="60m 数据。默认: 58820060m.csv（同花顺导出）；可换 15994960m.csv 等含 time+volume 的表",
    )
    ap.add_argument(
        "--out-json",
        default="",
        help="最佳参数 JSON 输出路径；默认在 csv 同目录 趋势线策略_最佳参数_来自_<basename>.json",
    )
    args = ap.parse_args()

    print("=" * 80)
    print("趋势线策略参数优化 V3")
    print("=" * 80)

    csv_path = os.path.abspath(args.csv)
    if args.out_json:
        json_path = os.path.abspath(args.out_json)
    else:
        base = os.path.splitext(os.path.basename(csv_path))[0]
        json_path = os.path.join(os.path.dirname(csv_path), "趋势线策略_最佳参数_来自_%s.json" % base)
    print(f"\n加载数据: {csv_path}")
    t0 = time.time()
    df = load_ohlcv_60m(csv_path)
    print(f"加载耗时: {time.time()-t0:.1f}秒")
    print(f"数据行数: {len(df)}")
    print(f"时间范围: {df['time'].min()} 至 {df['time'].max()}")
    print(f"价格范围: {df['close'].min():.4f} - {df['close'].max():.4f}")

    lows = df['low'].values.astype(np.float64)
    highs = df['high'].values.astype(np.float64)
    closes = df['close'].values.astype(np.float64)
    volumes = df['vol'].values.astype(np.float64)
    n_total = len(df)

    # 参数网格 - 精简版，约 972 组合
    param_grid = {
        'SWING_WINDOW': [2, 3, 5],
        'TRENDLINE_TOUCH_PCT': [0.6, 1.0, 1.5],
        'MIN_TOUCHES': [2, 3],
        'BREAKOUT_LOOKBACK': [30, 50, 70],
        'TRENDLINE_CONFIRM_BARS': [1, 3],
        'TRS_STOP_PCT': [2.5, 3.5, 5.0],
        'BREAKOUT_VOL_RATIO': [1.3, 1.5, 2.0],
        'VOL_MA_PERIOD': [10, 20],
    }

    keys = list(param_grid.keys())
    values = list(param_grid.values())
    all_combos = list(product(*values))
    total = len(all_combos)

    print(f"\n参数组合: {total}")
    print(f"=" * 80)

    results = []
    completed = 0
    t_start = time.time()

    for combo in all_combos:
        result = backtest(combo, lows, highs, closes, volumes, n_total)
        completed += 1
        if result:
            results.append((result, combo))

        if completed % 50 == 0 or completed == total:
            elapsed = time.time() - t_start
            speed = completed / elapsed
            eta = (total - completed) / speed if speed > 0 else 0
            print(f"[{completed}/{total}] {completed/total*100:.1f}% | 有效:{len(results)} | 速度:{speed:.2f}/s | 剩余:{eta/60:.1f}min | 已用:{elapsed/60:.1f}min")

    elapsed = time.time() - t_start
    print(f"\n{'='*80}")
    print(f"优化完成! 耗时:{elapsed/60:.1f}分钟 有效:{len(results)}/{total}")
    print(f"{'='*80}")

    if not results:
        print("无有效结果")
        return

    # 评分
    scored = []
    for r, p in results:
        total_ret, n_trades, win_rate, max_dd, sharpe, final_eq = r
        score = total_ret * 0.3 + win_rate * 0.2 + sharpe * 10 - max_dd * 0.2
        scored.append((score, r, p))

    scored.sort(key=lambda x: x[0], reverse=True)

    # TOP 20 综合评分
    print(f"\n{'='*130}")
    print(f"TOP 20 综合评分")
    print(f"{'='*130}")
    print(f"{'排名':>4} | {'收益%':>8} | {'交易':>4} | {'胜率%':>6} | {'回撤%':>6} | {'夏普':>7} | {'评分':>7} | "
          f"{'SW':>3} | {'TP':>4} | {'MT':>3} | {'LB':>3} | {'CB':>3} | {'SP':>4} | {'VR':>4} | {'VM':>3}")
    print("-" * 130)

    for i, (score, r, p) in enumerate(scored[:20]):
        print(f"{i+1:>4} | {r[0]:>8.2f} | {r[1]:>4} | {r[2]:>6.2f} | {r[3]:>6.2f} | {r[4]:>7.4f} | {score:>7.2f} | "
              f"{p[0]:>3} | {p[1]:>4.1f} | {p[2]:>3} | {p[3]:>3} | {p[4]:>3} | {p[5]:>4.1f} | {p[6]:>4.1f} | {p[7]:>3}")

    # TOP 10 收益率
    by_ret = sorted(scored, key=lambda x: x[1][0], reverse=True)
    print(f"\n{'='*130}")
    print("TOP 10 收益率")
    print(f"{'='*130}")
    for i, (score, r, p) in enumerate(by_ret[:10]):
        print(f"{i+1:>4} | 收益:{r[0]:>+8.2f}% | 交易:{r[1]:>4} | 胜率:{r[2]:>6.2f}% | 回撤:{r[3]:>6.2f}% | 夏普:{r[4]:>7.4f} | "
              f"SW={p[0]} TP={p[1]}% MT={p[2]} LB={p[3]} CB={p[4]} SP={p[5]}% VR={p[6]} VM={p[7]}")

    # 保存CSV
    import csv
    out_path = os.path.join(os.path.dirname(csv_path), "参数优化结果_来自_%s.csv" % os.path.splitext(os.path.basename(csv_path))[0])
    csv_keys = ['total_return', 'total_trades', 'win_rate', 'max_drawdown', 'sharpe', 'final_equity', 'score',
                'SWING_WINDOW', 'TRENDLINE_TOUCH_PCT', 'MIN_TOUCHES', 'BREAKOUT_LOOKBACK',
                'TRENDLINE_CONFIRM_BARS', 'TRS_STOP_PCT', 'BREAKOUT_VOL_RATIO', 'VOL_MA_PERIOD']
    with open(out_path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=csv_keys)
        w.writeheader()
        for score, r, p in scored:
            w.writerow({
                'total_return': r[0], 'total_trades': r[1], 'win_rate': r[2],
                'max_drawdown': r[3], 'sharpe': r[4], 'final_equity': r[5], 'score': score,
                'SWING_WINDOW': p[0], 'TRENDLINE_TOUCH_PCT': p[1], 'MIN_TOUCHES': p[2],
                'BREAKOUT_LOOKBACK': p[3], 'TRENDLINE_CONFIRM_BARS': p[4],
                'TRS_STOP_PCT': p[5], 'BREAKOUT_VOL_RATIO': p[6], 'VOL_MA_PERIOD': p[7],
            })
    print(f"\n结果已保存: {out_path}")

    # 最佳参数
    best_score, best_r, best_p = scored[0]
    print(f"\n{'='*80}")
    print("【最佳参数 - 综合评分最高】")
    print(f"{'='*80}")
    print(f"  SWING_WINDOW          = {best_p[0]}")
    print(f"  TRENDLINE_TOUCH_PCT   = {best_p[1]}")
    print(f"  MIN_TOUCHES           = {best_p[2]}")
    print(f"  BREAKOUT_LOOKBACK     = {best_p[3]}")
    print(f"  TRENDLINE_CONFIRM_BARS = {best_p[4]}")
    print(f"  TRS_STOP_PCT          = {best_p[5]}")
    print(f"  BREAKOUT_VOL_RATIO    = {best_p[6]}")
    print(f"  VOL_MA_PERIOD         = {best_p[7]}")
    print(f"\n  总收益率: {best_r[0]:.2f}%")
    print(f"  交易次数: {best_r[1]}")
    print(f"  胜率:     {best_r[2]:.2f}%")
    print(f"  最大回撤: {best_r[3]:.2f}%")
    print(f"  夏普比率: {best_r[4]:.4f}")

    payload = {
        "data_csv": csv_path,
        "time_range": {"start": str(df["time"].min()), "end": str(df["time"].max())},
        "n_bars": int(n_total),
        "scoring": "score = total_return*0.3 + win_rate*0.2 + sharpe*10 - max_dd*0.2",
        "best_score": float(best_score),
        "metrics": {
            "total_return_pct": best_r[0],
            "total_trades": int(best_r[1]),
            "win_rate_pct": best_r[2],
            "max_drawdown_pct": best_r[3],
            "sharpe": best_r[4],
            "final_equity": best_r[5],
        },
        "params_for_趋势线策略_159949_QMT_60m_状态对齐": {
            "SWING_WINDOW": int(best_p[0]),
            "TRENDLINE_TOUCH_PCT": float(best_p[1]),
            "MIN_TOUCHES": int(best_p[2]),
            "BREAKOUT_LOOKBACK": int(best_p[3]),
            "TRENDLINE_CONFIRM_BARS": int(best_p[4]),
            "TRS_STOP_PCT": float(best_p[5]),
            "BREAKOUT_VOL_RATIO": float(best_p[6]),
            "VOL_MA_PERIOD": int(best_p[7]),
        },
    }
    with open(json_path, "w", encoding="utf-8") as jf:
        json.dump(payload, jf, ensure_ascii=False, indent=2)
    print(f"\n最佳参数 JSON: {json_path}")

    print("\n优化完成!")

if __name__ == '__main__':
    main()
