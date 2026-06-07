# -*- coding: utf-8 -*-
"""
159915 ETF ORB + VWAP strategy for QMT.

Parameters:
- Symbol: 159915.SZ
- Period: 5m
- Opening range: 09:30-10:00 (first 30 minutes)
- Per-trade stop loss: 0.5%
- Max intraday drawdown: 1.5%
- Style: low win rate, high payoff ratio (let profits run with trailing stop)
- Min trade unit: 1 lot = 100 shares
- Initial capital: 100000 (align QMT backtest cash; also used if account API returns 0 in backtest)
- REQUIRE_ABOVE_VWAP: False = long on close above ORH only; True = also require price vs intraday VWAP
- RESPECT_T_PLUS_ONE: same-day sells deferred to next session (A-share / ETF T+1)
"""

from datetime import datetime

# ===== QMT runtime built-ins fallback (for IDE static checks) =====
def _stub_get_trade_detail_data(*args, **kwargs):
    return []


def _stub_passorder(*args, **kwargs):
    return None


def _stub_timetag_to_datetime(timetag, fmt):
    return ""


def _stub_download_history_data(*args, **kwargs):
    return None


get_trade_detail_data = globals().get("get_trade_detail_data", _stub_get_trade_detail_data)
passorder = globals().get("passorder", _stub_passorder)
timetag_to_datetime = globals().get("timetag_to_datetime", _stub_timetag_to_datetime)
download_history_data = globals().get("download_history_data", _stub_download_history_data)

# ===== Constants =====
ACCOUNT_ID = "162011872"
ACCOUNT_TYPE = "STOCK"
SYMBOL = "159915.SZ"
PERIOD = "5m"
OPEN_RANGE_BAR_COUNT = 6  # 6 x 5m = 09:30-10:00

STOP_LOSS_PCT = 0.005           # 0.5%
BREAKEVEN_PROFIT_PCT = 0.008    # Move stop to breakeven after +0.8%
TRAIL_ATR_MULT = 2.0            # 2 x ATR(14)
DAY_MAX_DRAWDOWN = 0.015        # 1.5%
USE_VOLUME_FILTER = False       # Disabled by default to avoid too few signals

# If True: require close above intraday VWAP. If False: ORH breakout only (more signals; ETF VWAP often blocks marginal breaks).
REQUIRE_ABOVE_VWAP = False
# When REQUIRE_ABOVE_VWAP True: treat as pass if px >= vwap * (1 - eps) (float / feed noise).
VWAP_SOFT_EPS = 0.002

ORDER_BUY = 23
ORDER_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRICE_TYPE_LIMIT = 11
# Sell at opposite best; avoids backtest "price outside bar range" on fixed limit.
PRICE_TYPE_OPPOSITEBEST = 14

# SZ ETF 159915 follows A-share T+1: same-day buy cannot sell until next trade day.
RESPECT_T_PLUS_ONE = True

LOT_SIZE = 100
INITIAL_CAPITAL = 100000.0


def _round_to_lot(shares):
    if shares <= 0:
        return 0
    return int(shares / LOT_SIZE) * LOT_SIZE


class G(object):
    pass


g = G()


def _pick_stock_df(data, symbol=SYMBOL):
    if not data:
        return None
    if symbol in data:
        return data[symbol]
    sym_norm = str(symbol).upper().replace("XSHE", "SZ").replace("XSHG", "SH")
    for k, v in data.items():
        if k is None or v is None:
            continue
        ku = str(k).upper().replace("XSHE", "SZ").replace("XSHG", "SH")
        if ku == sym_norm:
            return v
    return None


def _sort_df_time_asc(df):
    if df is None or len(df) < 2:
        return df
    try:
        if df.index[0] > df.index[-1]:
            return df.iloc[::-1].copy()
    except Exception:
        pass
    return df


def _dividend_type():
    ctx = ContextInfoHolder.ctx
    if ctx is None:
        return "none"
    return getattr(ctx, "dividend_type", "none") or "none"


def init(ContextInfo):
    try:
        ContextInfo.set_account(ACCOUNT_ID)
    except Exception:
        pass

    g.is_backtest = getattr(ContextInfo, "do_back_test", False)
    g.trading_disabled_today = False
    g.day = None
    g.day_start_equity = 0.0
    g.orh = None
    g.orl = None
    g.has_position = False
    g.entry_price = 0.0
    g.highest_since_entry = 0.0
    g.stop_price = 0.0
    g.last_bar_time = None
    g.or_logged_today = False
    g.bars_this_day = 0
    g.entry_date_str = None
    g.pending_t1_sell = False
    g._t1_defer_msg_date = None

    # In backtest mode, pre-download history data.
    if g.is_backtest:
        try:
            download_history_data(SYMBOL, "1d", "20200101", "")
            download_history_data(SYMBOL, PERIOD, "20200101", "")
        except Exception as e:
            log_info("download_history_data error: %s" % e)
        log_info("Strategy initialized: backtest mode")
    else:
        # Live mode: trigger every 10 seconds, process only new 5m bars.
        ContextInfo.run_time("on_timer", "10nSecond", "1990-01-01 09:30:00")
        log_info("Strategy initialized: live mode")


def handlebar(ContextInfo):
    # Backtest uses handlebar only; live trading does not.
    if not g.is_backtest:
        return
    _run_once_per_bar(ContextInfo)


def on_timer(ContextInfo):
    # Live timer callback; execute once per new 5m bar.
    if g.is_backtest:
        return
    _run_once_per_bar(ContextInfo)


def _run_once_per_bar(ContextInfo):
    dt_str, date_str, hhmmss = _get_now(ContextInfo)
    if not dt_str:
        return

    # De-dup: run only once per bar.
    if g.last_bar_time == dt_str:
        return
    g.last_bar_time = dt_str

    # Reset on a new trading day.
    if g.day != date_str:
        g.day = date_str
        g.trading_disabled_today = False
        g.orh = None
        g.orl = None
        g.day_start_equity = _get_equity()
        g.has_position, g.entry_price = _get_position_state()
        g.highest_since_entry = g.entry_price if g.has_position else 0.0
        g.stop_price = g.entry_price * (1.0 - STOP_LOSS_PCT) if g.has_position else 0.0
        g.or_logged_today = False
        g.bars_this_day = 0
        g._t1_defer_msg_date = None
        if not g.has_position:
            g.entry_date_str = None
            g.pending_t1_sell = False
        log_info("=== New trade day %s, start equity %.2f ===" % (date_str, g.day_start_equity))

    g.bars_this_day += 1

    # Intraday drawdown guard.
    _update_day_drawdown_control()

    # Trading session filter.
    if hhmmss < 93000 or hhmmss > 150000:
        return
    if 113000 < hhmmss < 130000:
        return

    # T+1: try deferred sell from prior-day stop / flat request.
    if g.pending_t1_sell and g.has_position:
        _sell_all(ContextInfo, "T+1 deferred flat", date_str, dt_str)

    # Opening range (09:30-10:00).
    _update_opening_range(date_str)

    # Force flat at 14:55, no overnight position.
    if hhmmss >= 145500:
        if g.has_position:
            sold = _sell_all(ContextInfo, "14:55 force close", date_str, dt_str)
            if not sold and g.pending_t1_sell:
                log_info("14:55: T+1 blocks same-day sell; holding overnight.")
        return

    # New entries only during 10:00-14:30.
    if 100000 <= hhmmss <= 143000:
        _manage_open_position(ContextInfo, date_str, dt_str)
        if not g.has_position and not g.trading_disabled_today:
            _try_open(ContextInfo, date_str, dt_str)
    else:
        # Still manage open-position stops outside entry window.
        _manage_open_position(ContextInfo, date_str, dt_str)


def _get_now(ContextInfo):
    try:
        if g.is_backtest:
            timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
            dt_str = timetag_to_datetime(timetag, "%Y%m%d%H%M%S")
            date_str = timetag_to_datetime(timetag, "%Y-%m-%d")
            hhmmss = int(timetag_to_datetime(timetag, "%H%M%S"))
        else:
            # In live mode, prefer bar timetag; fallback to system time on failure.
            try:
                timetag = ContextInfo.get_bar_timetag(getattr(ContextInfo, "barpos", 0))
                dt_str = timetag_to_datetime(timetag, "%Y%m%d%H%M%S")
                date_str = timetag_to_datetime(timetag, "%Y-%m-%d")
                hhmmss = int(timetag_to_datetime(timetag, "%H%M%S"))
            except Exception:
                now = datetime.now()
                dt_str = now.strftime("%Y%m%d%H%M%S")
                date_str = now.strftime("%Y-%m-%d")
                hhmmss = int(now.strftime("%H%M%S"))
        return dt_str, date_str, hhmmss
    except Exception:
        return None, None, 0


def _get_equity():
    try:
        acc = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, "ACCOUNT")
        if acc:
            v = float(getattr(acc[0], "m_dBalance", 0.0) or getattr(acc[0], "m_dAvailable", 0.0))
            if v > 0:
                return v
    except Exception:
        pass
    if getattr(g, "is_backtest", False) and INITIAL_CAPITAL > 0:
        return float(INITIAL_CAPITAL)
    return 0.0


def _get_position_state():
    try:
        pos_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, "POSITION")
        for p in pos_list or []:
            code = getattr(p, "m_strInstrumentID", "") + "." + getattr(p, "m_strExchangeID", "")
            code = code.replace("XSHE", "SZ").replace("XSHG", "SH")
            if code == SYMBOL:
                vol = int(getattr(p, "m_nCanUseVolume", 0) or getattr(p, "m_nVolume", 0) or 0)
                if vol > 0:
                    cost = float(getattr(p, "m_dOpenPrice", 0.0) or getattr(p, "m_dCostPrice", 0.0) or 0.0)
                    return True, cost
        return False, 0.0
    except Exception:
        return False, 0.0


def _update_day_drawdown_control():
    if g.day_start_equity <= 0:
        return
    eq = _get_equity()
    if eq <= 0:
        return
    dd = (g.day_start_equity - eq) / g.day_start_equity
    if dd >= DAY_MAX_DRAWDOWN:
        g.trading_disabled_today = True
        log_info("Intraday drawdown limit hit: %.2f%%, stop opening positions today" % (dd * 100.0))


def _update_opening_range(date_str):
    # Fetch 5m bars from 09:30-10:00 to compute ORH/ORL.
    try:
        end_time = date_str.replace("-", "") + "100000"
        data = ContextInfoHolder.ctx.get_market_data_ex(
            fields=["high", "low"],
            stock_code=[SYMBOL],
            period=PERIOD,
            end_time=end_time,
            count=OPEN_RANGE_BAR_COUNT,
            dividend_type=_dividend_type(),
            fill_data=True,
            subscribe=True,
        )
        df = _pick_stock_df(data)
        if df is None or not hasattr(df, "columns"):
            return
        df = _sort_df_time_asc(df)
        if len(df) < OPEN_RANGE_BAR_COUNT:
            return
        tail = df["high"].iloc[-OPEN_RANGE_BAR_COUNT:]
        tail_l = df["low"].iloc[-OPEN_RANGE_BAR_COUNT:]
        g.orh = float(tail.max())
        g.orl = float(tail_l.min())
        if not g.or_logged_today:
            g.or_logged_today = True
            log_info("Opening range ready ORH=%.3f ORL=%.3f" % (g.orh, g.orl))
    except Exception:
        return


def _get_last_price(dt_str):
    if g.is_backtest:
        try:
            data = ContextInfoHolder.ctx.get_market_data_ex(
                fields=["close"],
                stock_code=[SYMBOL],
                period=PERIOD,
                end_time=dt_str,
                count=1,
                dividend_type=_dividend_type(),
                fill_data=True,
                subscribe=True,
            )
            df = _pick_stock_df(data)
            if df is not None and hasattr(df, "columns") and len(df) > 0:
                return float(df["close"].iloc[-1])
        except Exception:
            return None
        return None
    try:
        tick = ContextInfoHolder.ctx.get_full_tick([SYMBOL]) or {}
        t = tick.get(SYMBOL) or {}
        p = t.get("lastPrice") if hasattr(t, "get") else getattr(t, "lastPrice", None)
        if p and p > 0:
            return float(p)
    except Exception:
        return None
    return None


def _get_vwap(date_str, dt_str):
    # VWAP = sum(amount)/sum(volume); fallback if amount is zero (common on ETF feeds).
    try:
        start_time = date_str.replace("-", "") + "093000"
        data = ContextInfoHolder.ctx.get_market_data_ex(
            fields=["amount", "volume", "high", "low", "close"],
            stock_code=[SYMBOL],
            period=PERIOD,
            start_time=start_time,
            end_time=dt_str,
            count=-1,
            dividend_type=_dividend_type(),
            fill_data=True,
            subscribe=True,
        )
        df = _pick_stock_df(data)
        if df is None or len(df) == 0:
            return None
        vol = df["volume"].fillna(0).astype(float)
        v = float(vol.sum())
        if v <= 0:
            return None
        a = float(df["amount"].fillna(0).astype(float).sum())
        if a > 0:
            return a / v
        h = df["high"].astype(float)
        l = df["low"].astype(float)
        c = df["close"].astype(float)
        typ = (h + l + c) / 3.0
        num = float((typ * vol).sum())
        if num <= 0:
            return None
        return num / v
    except Exception:
        return None


def _get_volume_filter(dt_str):
    # Current volume > mean volume of previous 12 bars.
    try:
        data = ContextInfoHolder.ctx.get_market_data_ex(
            fields=["volume"],
            stock_code=[SYMBOL],
            period=PERIOD,
            end_time=dt_str,
            count=13,
            dividend_type=_dividend_type(),
            fill_data=True,
            subscribe=True,
        )
        df = _pick_stock_df(data)
        if df is None or len(df) < 13:
            return False
        cur_v = float(df["volume"].iloc[-1])
        mean_v = float(df["volume"].iloc[-13:-1].mean())
        return cur_v > mean_v if mean_v > 0 else False
    except Exception:
        return False


def _get_atr14(dt_str):
    try:
        data = ContextInfoHolder.ctx.get_market_data_ex(
            fields=["high", "low", "close"],
            stock_code=[SYMBOL],
            period=PERIOD,
            end_time=dt_str,
            count=30,
            dividend_type=_dividend_type(),
            fill_data=True,
            subscribe=True,
        )
        df = _pick_stock_df(data)
        if df is None or len(df) < 15:
            return None
        highs = df["high"].tolist()
        lows = df["low"].tolist()
        closes = df["close"].tolist()
        tr_list = []
        for i in range(1, len(df)):
            tr = max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1]),
            )
            tr_list.append(float(tr))
        if len(tr_list) < 14:
            return None
        return sum(tr_list[-14:]) / 14.0
    except Exception:
        return None


def _try_open(ContextInfo, date_str, dt_str):
    if g.orh is None:
        return
    # No breakout entry on the same 6 bars that define the opening range.
    if g.bars_this_day <= OPEN_RANGE_BAR_COUNT:
        return
    px = _get_last_price(dt_str)
    if not px or px <= 0:
        return

    # ORH breakout; optional VWAP confirm.
    vwap = _get_vwap(date_str, dt_str)
    vol_ok = _get_volume_filter(dt_str) if USE_VOLUME_FILTER else True
    if not vol_ok:
        return
    if px <= g.orh:
        return
    if REQUIRE_ABOVE_VWAP:
        if vwap is None or vwap <= 0:
            return
        if px < vwap * (1.0 - VWAP_SOFT_EPS):
            return

    cash = _get_available_cash()
    if cash <= 0:
        return

    # Risk-based sizing: per-trade risk = account equity * 0.6%.
    eq = _get_equity()
    risk_cash = eq * 0.006 if eq > 0 else cash * 0.006
    per_share_risk = px * STOP_LOSS_PCT
    if per_share_risk <= 0:
        return
    vol_by_risk = _round_to_lot(risk_cash / per_share_risk)
    vol_by_cash = _round_to_lot(cash * 0.98 / px)
    volume = min(vol_by_risk, vol_by_cash)
    if volume < LOT_SIZE:
        return

    buy_price = round(px * 1.001, 3)
    passorder(ORDER_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, PRICE_TYPE_LIMIT, buy_price, volume, "ORB159915", 2, "", ContextInfo)
    g.has_position = True
    g.entry_date_str = date_str
    g.pending_t1_sell = False
    g.entry_price = px
    g.highest_since_entry = px
    g.stop_price = px * (1.0 - STOP_LOSS_PCT)
    vw_s = ("%.3f" % vwap) if vwap is not None else "n/a"
    log_info("Open position: price=%.3f vol=%d ORH=%.3f VWAP=%s" % (px, volume, g.orh, vw_s))


def _manage_open_position(ContextInfo, date_str, dt_str):
    if not g.has_position:
        g.has_position, entry_from_pos = _get_position_state()
        if g.has_position and g.entry_price <= 0:
            g.entry_price = entry_from_pos
            g.highest_since_entry = g.entry_price
            g.stop_price = g.entry_price * (1.0 - STOP_LOSS_PCT)
        return

    px = _get_last_price(dt_str)
    if not px or px <= 0:
        return

    g.highest_since_entry = max(g.highest_since_entry, px)

    # Hard stop first.
    hard_stop = g.entry_price * (1.0 - STOP_LOSS_PCT)
    new_stop = max(g.stop_price, hard_stop)

    # After +0.8% profit, stop should be at least breakeven.
    if g.entry_price > 0 and (px / g.entry_price - 1.0) >= BREAKEVEN_PROFIT_PCT:
        new_stop = max(new_stop, g.entry_price)

    # ATR trailing stop.
    atr = _get_atr14(dt_str)
    if atr is not None and atr > 0:
        trail_stop = g.highest_since_entry - TRAIL_ATR_MULT * atr
        new_stop = max(new_stop, trail_stop)

    g.stop_price = new_stop

    if px <= g.stop_price:
        _sell_all(
            ContextInfo,
            "Stop/trailing stop triggered %.3f<=%.3f" % (px, g.stop_price),
            date_str,
            dt_str,
        )


def _position_volumes_for_symbol():
    try:
        pos_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, "POSITION")
        for p in pos_list or []:
            code = getattr(p, "m_strInstrumentID", "") + "." + getattr(p, "m_strExchangeID", "")
            code = code.replace("XSHE", "SZ").replace("XSHG", "SH")
            if code != SYMBOL:
                continue
            can_use = int(getattr(p, "m_nCanUseVolume", 0) or 0)
            total = int(getattr(p, "m_nVolume", 0) or 0)
            if total <= 0:
                total = can_use
            return can_use, total
    except Exception:
        pass
    return 0, 0


def _clear_local_position_state():
    g.has_position = False
    g.entry_price = 0.0
    g.highest_since_entry = 0.0
    g.stop_price = 0.0
    g.entry_date_str = None
    g.pending_t1_sell = False


def _sell_all(ContextInfo, reason, date_str, dt_str=None):
    """
    Return True if sell order sent or position already flat.
    Return False if T+1 blocked (can_use=0) and deferred to next day.
    """
    can_use, total_vol = _position_volumes_for_symbol()
    if total_vol < LOT_SIZE and not g.has_position:
        return True
    if total_vol < LOT_SIZE:
        _clear_local_position_state()
        return True

    if can_use < LOT_SIZE:
        if (
            RESPECT_T_PLUS_ONE
            and g.entry_date_str
            and date_str == g.entry_date_str
            and total_vol >= LOT_SIZE
        ):
            g.pending_t1_sell = True
            if getattr(g, "_t1_defer_msg_date", None) != date_str:
                g._t1_defer_msg_date = date_str
                log_info(
                    "T+1: cannot sell same day (can_use=0), defer to next session. reason=%s total_vol=%d"
                    % (reason, total_vol)
                )
            return False
        log_info("Skip sell: can_use=%d total=%d reason=%s" % (can_use, total_vol, reason))
        return False

    vol = _round_to_lot(can_use)
    if vol < LOT_SIZE:
        return False

    passorder(
        ORDER_SELL,
        ORDER_TYPE_VOLUME,
        ACCOUNT_ID,
        SYMBOL,
        PRICE_TYPE_OPPOSITEBEST,
        -1,
        vol,
        "ORB159915",
        2,
        "",
        ContextInfo,
    )
    log_info("Close position: vol=%d reason=%s" % (vol, reason))
    _clear_local_position_state()
    return True


def _get_available_cash():
    try:
        acc = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, "ACCOUNT")
        if acc:
            v = float(
                getattr(acc[0], "m_dAvailable", 0.0)
                or getattr(acc[0], "m_dBalance", 0.0)
                or 0.0
            )
            if v > 0:
                return v
    except Exception:
        pass
    if getattr(g, "is_backtest", False) and INITIAL_CAPITAL > 0:
        return float(INITIAL_CAPITAL)
    return 0.0


def log_info(msg):
    print(msg)
    try:
        if "xtquant" in __import__("sys").modules:
            from xtquant import xtdata

            xtdata.output(msg)
    except Exception:
        pass


class ContextInfoHolder(object):
    # Holder for accessing ContextInfo inside helper functions.
    ctx = None


def _bind_ctx(func):
    # Decorator: save ContextInfo in entry functions for internal helpers.
    def wrapper(ContextInfo, *args, **kwargs):
        ContextInfoHolder.ctx = ContextInfo
        return func(ContextInfo, *args, **kwargs)

    return wrapper


init = _bind_ctx(init)
handlebar = _bind_ctx(handlebar)
on_timer = _bind_ctx(on_timer)

