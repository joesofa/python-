# -*- coding: utf-8 -*-
"""
159949 创业板50ETF — K012 风格 60分钟（聚宽）

由 159949_K012_60m_QMT.py 转换：
- 短/长 VWAP：5 / 15 根 60m K，SUM(close*volume)/SUM(volume)
- 开仓：金叉 + 收盘 > 前 RANGE_LENGTH 根 60m 最高价（不含当前 K）
- 平仓：TRS 百分比跟踪止损（TRS/1000，50→约 5% 锚价，文华模式2）
- 仅做多

回测请选择「分钟」频率；策略在 60m K 线最后一根的时间戳变化时执行一次（避免同一根 K 内重复下单）。
标的：159949.XSHE
"""

import numpy as np

# ===== 参数（与 QMT 版对齐）=====
SYMBOL = "159949.XSHE"

SIGNAL_LENGTH = 5
N_LONG = 3
RANGE_LENGTH = 10
TRS_BASE_POINTS = 50

FREQ = "60m"
POSITION_CASH_PCT = 0.98
MIN_COUNT = 200

LOG_SIGNAL = True

ENTRY_SIGNAL_MODE = 'short_above_long'
HHV_BREAKOUT_REL_EPS = 0.002
VWAP_CMP_EPS = 1e-6


def initialize(context):
    g.symbol = SYMBOL
    g.last_60m_ts = None
    g.long_stop_trs = None
    g.data_warned = False

    set_benchmark("000300.XSHG")
    set_option("use_real_price", True)
    log.set_level("order", "error")
    log.info(
        "K012 60m 聚宽版 标的=%s 短/长VWAP=%d/%d TRS千分=%d"
        % (SYMBOL, SIGNAL_LENGTH, SIGNAL_LENGTH * N_LONG, TRS_BASE_POINTS)
    )


def handle_data(context, data):
    need = max(SIGNAL_LENGTH * N_LONG, RANGE_LENGTH + 1) + 15
    df = get_price(
        g.symbol,
        end_date=context.current_dt,
        frequency=FREQ,
        fields=["open", "high", "low", "close", "volume"],
        count=max(need, MIN_COUNT),
        panel=False,
        fill_paused=True,
    )
    if df is None or len(df) < need:
        if not g.data_warned:
            g.data_warned = True
            log.info("60m 数据不足 need=%d got=%s" % (need, len(df) if df is not None else 0))
        return

    df = df.sort_index()
    bar_ts = df.index[-1]
    if g.last_60m_ts == bar_ts:
        return
    g.last_60m_ts = bar_ts

    df = _df_vol_shares_jq(df)
    short_v = _rolling_vwap_close(df, SIGNAL_LENGTH)
    long_v = _rolling_vwap_close(df, SIGNAL_LENGTH * N_LONG)

    close_px = float(df["close"].iloc[-1])
    low_px = float(df["low"].iloc[-1])
    high_prev = float(df["high"].iloc[-(RANGE_LENGTH + 1) : -1].max())

    gc = _golden_cross(short_v, long_v)
    dc = _death_cross(short_v, long_v)
    trend_ok = _entry_trend_ok(short_v, long_v)
    thr_hhv = high_prev * (1.0 - HHV_BREAKOUT_REL_EPS)
    breakout_ok = close_px > thr_hhv
    long_cond = trend_ok and breakout_ok

    if LOG_SIGNAL:
        sv, lv = short_v.iloc[-1], long_v.iloc[-1]
        log.info(
            "[K012-60mJQ] %s c=%.4f sv=%.4f lv=%.4f 严格金叉=%s 趋势(%s)=%s 突破=%s 开仓=%s"
            % (
                bar_ts,
                close_px,
                sv,
                lv,
                gc,
                ENTRY_SIGNAL_MODE,
                trend_ok,
                breakout_ok,
                long_cond,
            )
        )

    pos_amt = _position_amount(context)

    if pos_amt > 0:
        anchor = _trs_stop_anchor(close_px)
        if g.long_stop_trs is None:
            g.long_stop_trs = anchor
        else:
            g.long_stop_trs = max(g.long_stop_trs, anchor)
        if low_px <= g.long_stop_trs:
            order_target(g.symbol, 0)
            log.info(
                "TRS止损平仓 low=%.4f stop=%.4f" % (low_px, g.long_stop_trs)
            )
            g.long_stop_trs = None

    pos_amt = _position_amount(context)
    if pos_amt <= 0:
        g.long_stop_trs = None

    if pos_amt <= 0 and long_cond:
        cash = float(context.portfolio.available_cash) * POSITION_CASH_PCT
        if cash > 0 and close_px > 0:
            vol = int(cash / close_px / 100) * 100
            if vol >= 100:
                order(g.symbol, vol)
                log.info("K012开多 vol=%d close=%.4f" % (vol, close_px))
        if _position_amount(context) > 0:
            g.long_stop_trs = _trs_stop_anchor(close_px)


def _df_vol_shares_jq(df):
    """聚宽 ETF 成交量一般为股，直接作 VWAP 权重。"""
    out = df.copy()
    out["vol_shares"] = out["volume"].fillna(0).astype(float)
    return out


def _rolling_vwap_close(df, period):
    v = df["vol_shares"].astype(float)
    pv = df["close"].astype(float) * v
    num = pv.rolling(window=period, min_periods=period).sum()
    den = v.rolling(window=period, min_periods=period).sum()
    return num / den.replace(0, float("nan"))


def _golden_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    ap, bp = float(short_s.iloc[-2]), float(long_s.iloc[-2])
    if np.isnan([a, b, ap, bp]).any():
        return False
    return (a > b + VWAP_CMP_EPS) and (ap <= bp + VWAP_CMP_EPS)


def _death_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    ap, bp = float(short_s.iloc[-2]), float(long_s.iloc[-2])
    if np.isnan([a, b, ap, bp]).any():
        return False
    return (a < b - VWAP_CMP_EPS) and (ap >= bp - VWAP_CMP_EPS)


def _short_vwap_above_long(short_s, long_s):
    if len(short_s) < 1 or len(long_s) < 1:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    if np.isnan([a, b]).any():
        return False
    return a >= b - VWAP_CMP_EPS


def _entry_trend_ok(short_v, long_v):
    if str(ENTRY_SIGNAL_MODE).lower() in ('short_above_long', 'above', 'trend'):
        return _short_vwap_above_long(short_v, long_v)
    return _golden_cross(short_v, long_v)


def _trs_stop_anchor(close_px):
    return float(close_px) * (1.0 - TRS_BASE_POINTS / 1000.0)


def _position_amount(context):
    pos = context.portfolio.positions
    if g.symbol not in pos:
        return 0
    p = pos[g.symbol]
    for name in ("closeable_amount", "total_amount", "amount"):
        v = getattr(p, name, None)
        if v is not None and int(v) > 0:
            return int(v)
    return 0
