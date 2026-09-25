#encoding:GBK
'''
Dual Thrust（双重推力）— 159949 创业板50ETF，60 分钟 K 线，回测 + 实盘一体

原理简述：
  Range = Max(HH - LC, HC - LL)，HH/HC/LC/LL 为过去 N 根 60m K 的滚动统计；
  上轨 BuyLine = 当日开盘价 + K1×Range（Range 用上一根已走完 K 结束时的值，避免偷价）；
  下轨 SellLine = 当日开盘价 - K2×Range。
  买入：本根最高价突破上轨且空仓时做多；卖出：本根最低价跌破下轨且持仓时平仓。
  跟踪止损（与「趋势线…状态对齐_ATR」一致）：有效止损 = max(持仓期最高收盘?N×Wilder ATR, 近 M 根最低价)；
  本根最低价触及有效止损则平仓；**卖出顺序：先判 Dual Thrust 跌破下轨，再判 ATR 止损**。
  标的仅做多、不做空。

T+1：卖出股数取柜台 m_nCanUseVolume（与可卖 T+1 一致）；实盘另用 live_strategy_shares 仅减策略仓，
     与 XGBoost159949 实盘版一致，避免误卖手工加仓。

回测：请在 QMT 中将主图周期设为「60 分钟」，与 BAR_PERIOD='60m' 一致；初始资金建议设 100000。
回测限价：当根 K 收盘价（与 K012 参考一致），避免报表成交时间异常。

实盘：handlebar 不交易，由定时器按 60m 新 K 推进；下单细节参考 XGBoost159949策略_60m(4.8实盘).py
（LIVE_AGGRESSIVE_LIMIT、五档限价等）。

不使用 matplotlib；本地不强制依赖 pandas/numpy 以外的库（QMT 内置 pandas/numpy）。
'''
import os
import json
import numpy as np
import pandas as pd
from datetime import datetime, time, timedelta

# =========== 账户与参数 ==========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\一创证券版\python'
BROKER_FORBIDS_FILE_IO = False
ALLOW_RESTORE_STRATEGY_SHARES_FROM_POSITION = False
STRATEGY_NAME = 'DualThrust159949_60m'
ORDER_TIMEOUT = 60

# Dual Thrust：N 根 60m 计算 Range（2026-08-28 15994960m 网格：period=18, 结构低=25）
DUAL_PERIOD = 18
K1 = 0.3
K2 = 0.3
# 跟踪止损：ATR（Wilder）+ 近 N 根最低价辅助轨（与趋势线_159949_QMT_60m_状态对齐_ATR 一致）
ATR_PERIOD = 18
ATR_STOP_N = 5
STRUCT_LOW_BARS = 25

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]

BAR_PERIOD = '60m'
DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100
POSITION_CASH_PCT = 1.0
TREND_FILTER_MA_FAST = 10
TREND_FILTER_MA_SLOW = 20
COOLDOWN_BARS_AFTER_EXIT = 2

# 实盘：限价贴近盘口（与 XGBoost 实盘版一致）
LIVE_AGGRESSIVE_LIMIT = True
LIVE_LIMIT_EXTRA_TICKS = 2
LIVE_LIMIT_TICK_SIZE = 0.001

SCRIPT_VERSION = 'DualThrust-159949-60m-v3.1-grid-opt'


class GlobalVariable(object):
    pass


gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.strategy_folder = ''
gvar.position_file = None
gvar.tradelog_file = None
gvar.quick_trade = 0
gvar.strategy_position = {}
gvar.canceling_order_id_list = []
gvar.last_bar_time = None
gvar.data_warned = False
gvar.ohlcv_fetch_diag = False
gvar.bar_time_warned = False
gvar._warned_barpos_ts = False
gvar.last_order_reason = ''
gvar.live_strategy_shares = 0
gvar.long_stop_trs = None
gvar.highest_close_since_entry = None
gvar.cooldown_bars_left = 0

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11
ORDER_DIRECTION = {'BUY': 48, 'SELL': 49}
ORDER_STATUS = {
    'WAIT_REPORTING': 49,
    'REPORTED': 50,
    'REPORTED_CANCEL': 51,
    'PARTSUCC_CANCEL': 52,
    'PART_CANCELED': 53,
    'CANCELED': 54,
    'PART_SUCC': 55,
    'SUCCEEDED': 56,
    'JUNK': 57,
}


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.ohlcv_fetch_diag = False
    gvar.bar_time_warned = False
    gvar._warned_barpos_ts = False
    gvar.live_strategy_shares = 0
    gvar.long_stop_trs = None
    gvar.highest_close_since_entry = None
    gvar.cooldown_bars_left = 0

    if gvar.is_backtest:
        log_info(
            '[%s] 回测 Dual Thrust 159949 资金=%s N=%d K1=%.2f K2=%.2f ATR=%d×%.1f 结构低=%d根 BAR_PERIOD=%s 回测限价=收盘价'
            % (
                SCRIPT_VERSION,
                ACCOUNT_MONEY,
                DUAL_PERIOD,
                K1,
                K2,
                ATR_PERIOD,
                ATR_STOP_N,
                STRUCT_LOW_BARS,
                BAR_PERIOD,
            )
        )
        log_info(
            '[%s] 请确认：QMT 回测主图周期为「60 分钟」，与 BAR_PERIOD=%s 一致。'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info(
            '[%s] 实盘 Dual Thrust 159949 仅做多 T+1 跟踪止损 ATR=%d×%.1f 结构低=%d根'
            % (SCRIPT_VERSION, ATR_PERIOD, ATR_STOP_N, STRUCT_LOW_BARS)
        )
        log_info(
            '[%s] 图表周期请选「60 分钟」，与 BAR_PERIOD=%s 一致。'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        restore_live_strategy_shares_on_init()
        restore_stop_state_from_history(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_dual_thrust', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


def _pick_stock_df(data, symbol=SYMBOL):
    if not data:
        return None
    if symbol in data:
        return data[symbol]
    sym_norm = str(symbol).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    for k, v in data.items():
        if k is None or v is None:
            continue
        ku = str(k).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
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


def _df_add_vol_shares(df):
    out = df.copy()
    mult = float(DAILY_VOL_SHARES_PER_LOT) if str(DAILY_VOL_UNIT).lower() in ('lot', 'hand', '手') else 1.0
    out['vol_shares'] = out['volume'].fillna(0).astype(float) * mult
    return out


def _bar_index_to_dt_str(ix):
    if ix is None:
        return None
    try:
        return timetag_to_datetime(ix, '%Y%m%d%H%M%S')
    except Exception:
        try:
            return pd.Timestamp(ix).strftime('%Y%m%d%H%M%S')
        except Exception:
            s = str(ix).replace('-', '').replace(' ', '').replace(':', '')
            return s[:14] if len(s) >= 14 else None


def _bar_end_time_str(ContextInfo):
    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    if not gvar.is_backtest:
        try:
            now_s = datetime.now().strftime('%Y%m%d%H%M%S')
            df_q = _fetch_ohlcv(ContextInfo, now_s, div_type, 48)
            if df_q is not None and len(df_q) >= 1:
                return _bar_index_to_dt_str(df_q.index[-1])
        except Exception as e:
            if not gvar.bar_time_warned:
                gvar.bar_time_warned = True
                log_info('实盘 _bar_end_time_str 异常，将尝试 barpos: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        out = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
        if (not gvar.is_backtest) and (not getattr(gvar, '_warned_barpos_ts', False)):
            gvar._warned_barpos_ts = True
            log_info(
                '[%s] 实盘：K 线时间戳来自 barpos。若主图为 120 分钟，请改为 60 分钟。'
                % SCRIPT_VERSION
            )
        return out
    except Exception:
        return None


def _fetch_ohlcv(ContextInfo, end_time_str, div_type, count):
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close', 'volume', 'amount'],
            stock_code=CODE_LIST,
            period=BAR_PERIOD,
            end_time=end_time_str,
            count=count,
            dividend_type=div_type,
            fill_data=True,
            subscribe=True,
        )
    except Exception as e:
        log_info('get_market_data_ex: %s' % e)
        return None
    df = _pick_stock_df(data)
    if df is None:
        if data and isinstance(data, dict) and not gvar.ohlcv_fetch_diag:
            gvar.ohlcv_fetch_diag = True
            log_info('get_market_data_ex 无匹配品种 keys=%s 期望=%s' % (list(data.keys())[:8], SYMBOL))
        return None
    return _sort_df_time_asc(df)


def _dual_thrust_lines(df, period, k1, k2):
    '''
    返回与 df 等长的 buy_line, sell_line（首段无效为 nan）。
    使用当日第一根 K 的 open 为「日开盘价」；Range 用 shift(1) 避免偷价。
    '''
    d = df.copy()
    for c in ('open', 'high', 'low', 'close'):
        d[c] = d[c].astype(float)
    d['HH'] = d['high'].rolling(window=period, min_periods=period).max()
    d['LC'] = d['close'].rolling(window=period, min_periods=period).min()
    d['HC'] = d['close'].rolling(window=period, min_periods=period).max()
    d['LL'] = d['low'].rolling(window=period, min_periods=period).min()
    d['Range'] = np.maximum(d['HH'] - d['LC'], d['HC'] - d['LL'])
    try:
        d['_day'] = pd.to_datetime(d.index).strftime('%Y%m%d')
    except Exception:
        d['_day'] = np.arange(len(d), dtype=int)
    d['day_open'] = d.groupby('_day')['open'].transform('first')
    rng_prev = d['Range'].shift(1)
    d['buy_line'] = d['day_open'] + k1 * rng_prev
    d['sell_line'] = d['day_open'] - k2 * rng_prev
    return d['buy_line'], d['sell_line']


def _min_bars():
    return max(DUAL_PERIOD + 5, ATR_PERIOD + STRUCT_LOW_BARS + 15, TREND_FILTER_MA_SLOW + 5, 50)


def compute_atr_wilder(highs, lows, closes, period):
    '''
    Wilder ATR（与常见软件一致）：首段 ATR 为前 period 根 TR 均值，之后递推。
    返回与 closes 等长的 ndarray，前 period-1 位为 nan。
    '''
    high = np.asarray(highs, dtype=float)
    low = np.asarray(lows, dtype=float)
    close = np.asarray(closes, dtype=float)
    n = len(close)
    tr = np.full(n, np.nan)
    tr[0] = high[0] - low[0]
    for i in range(1, n):
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    atr = np.full(n, np.nan)
    if n < period:
        return atr
    atr[period - 1] = float(np.nanmean(tr[0:period]))
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
    return atr


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_dual_thrust(ContextInfo)


def on_timer_dual_thrust(ContextInfo):
    if gvar.is_backtest:
        return
    _run_once_dual_thrust(ContextInfo)


def _norm_symbol_for_position(code, ex):
    exu = str(ex).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    return ('%s.%s' % (code, exu)).upper()


def _strategy_store_key():
    return SYMBOL


def _position_cost_from_api(p):
    for attr in ('m_dPositionCost', 'm_dOpenCost', 'm_dInstrumentValue', 'm_dCost'):
        v = getattr(p, attr, None)
        if v is None:
            continue
        try:
            f = float(v)
            if f > 0:
                return f
        except (TypeError, ValueError):
            pass
    return 0.0


def _live_max_sell_shares_for_initial_cap(px):
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return 0
    if px_f <= 0:
        return 0
    cap_total = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
    if ACCOUNT_MODE.upper() == 'MONEY':
        budget = 0.999 * cap_total
    else:
        try:
            account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            budget = 0.999 * bal * min(abs(float(ACCOUNT_RATIO)), 1.0) * float(POSITION_CASH_PCT)
        except Exception:
            budget = 0.999 * cap_total
    return int(budget / px_f / 100) * 100


def _get_strategy_buy_cost():
    k = _strategy_store_key()
    d = gvar.strategy_position.get(k)
    if not d and gvar.strategy_position:
        for kk, vv in gvar.strategy_position.items():
            ku = str(kk).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            if ku == SYMBOL.upper():
                d = vv
                break
    if not d or not isinstance(d, dict):
        return 0.0
    return float(d.get('buy_cost', 0) or 0)


def _position_volume_total():
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        sym_u = SYMBOL.upper()
        for p in position_list or []:
            c = getattr(p, 'm_strInstrumentID', '') or ''
            ex = getattr(p, 'm_strExchangeID', '') or ''
            if _norm_symbol_for_position(c, ex) == sym_u:
                return int(getattr(p, 'm_nVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _position_volume_can_use():
    '''T+1：可卖数量'''
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        sym_u = SYMBOL.upper()
        for p in position_list or []:
            c = getattr(p, 'm_strInstrumentID', '') or ''
            ex = getattr(p, 'm_strExchangeID', '') or ''
            if _norm_symbol_for_position(c, ex) == sym_u:
                return int(getattr(p, 'm_nCanUseVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _live_initial_cash_budget():
    if ACCOUNT_MODE.upper() == 'MONEY':
        return 0.999 * float(ACCOUNT_MONEY)
    return 0.999 * float(ACCOUNT_MONEY) * min(abs(float(ACCOUNT_RATIO)), 1.0)


def _live_max_strategy_shares_for_budget(price):
    p = float(price)
    if p <= 0:
        return 0
    return int(_live_initial_cash_budget() / p / 100.0) * 100


def _live_passorder_prtype_price(ContextInfo, is_buy):
    if not LIVE_AGGRESSIVE_LIMIT:
        return PRTYPE_OPPOSITEBEST, -1
    try:
        pd = ContextInfo.get_full_tick([SYMBOL])
        tick = pd.get(SYMBOL) if pd else None
        if not isinstance(tick, dict):
            return PRTYPE_OPPOSITEBEST, -1
        arr = tick.get('askPrice') if is_buy else tick.get('bidPrice')
        p0 = None
        if arr is not None and len(arr) > 0:
            try:
                v = float(arr[0])
                if v > 0:
                    p0 = v
            except (TypeError, ValueError):
                pass
        if p0 is None:
            try:
                v = float(tick.get('lastPrice') or 0)
                if v > 0:
                    p0 = v
            except (TypeError, ValueError):
                pass
        if p0 is None or p0 <= 0:
            return PRTYPE_OPPOSITEBEST, -1
        try:
            nt = int(LIVE_LIMIT_EXTRA_TICKS)
        except (TypeError, ValueError):
            nt = 0
        tsz = float(LIVE_LIMIT_TICK_SIZE)
        if tsz <= 0:
            tsz = 0.001
        off = nt * tsz
        if is_buy:
            px = round(p0 + off, 3)
        else:
            px = round(max(p0 - off, tsz), 3)
        try:
            det = ContextInfo.get_instrumentdetail(SYMBOL)
            if det and isinstance(det, dict):
                if is_buy:
                    up = det.get('UpStopPrice')
                    if up is not None:
                        upf = float(up)
                        if upf > 0 and px > upf:
                            px = round(upf, 3)
                else:
                    dn = det.get('DownStopPrice')
                    if dn is not None:
                        dnf = float(dn)
                        if dnf > 0 and px < dnf:
                            px = round(dnf, 3)
        except Exception:
            pass
        return PRTYPE_FIXED, px
    except Exception:
        return PRTYPE_OPPOSITEBEST, -1


def _passorder_price_type_px(ref_close_px):
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    if not gvar.is_backtest:
        return PRTYPE_OPPOSITEBEST, -1
    return PRTYPE_OPPOSITEBEST, -1


def _vol_sell_strategy_dual_thrust(close_px, reason_tag):
    """
    回测：按总持仓整手卖出；实盘：可卖×策略记录×初始资金上限 取小。
    reason_tag：日志前缀（如「跟踪止损」「DualThrust跌破下轨」）。
    """
    pos_total = _position_volume_total()
    pos_can = _position_volume_can_use()
    if pos_total <= 0:
        return 0
    if gvar.is_backtest:
        return int(pos_total / 100) * 100
    cap = _live_max_sell_shares_for_initial_cap(close_px)
    strat = int(getattr(gvar, 'live_strategy_shares', 0) or 0)
    if strat <= 0:
        log_info(
            '[%s] %s 卖出跳过：无策略记录股数（避免误卖手工仓）可卖=%d'
            % (SCRIPT_VERSION, reason_tag, pos_can)
        )
        return 0
    sell_vol = min(pos_can, strat, cap, pos_total)
    sell_vol = int(sell_vol / 100) * 100
    if sell_vol < 100:
        log_info(
            '[%s] %s 卖出跳过：可卖=%d 策略记录=%d T+1或额度不足'
            % (SCRIPT_VERSION, reason_tag, pos_can, strat)
        )
        return 0
    return sell_vol


def _clear_stop_state():
    gvar.long_stop_trs = None
    gvar.highest_close_since_entry = None


def _persist_live_state():
    save_live_strategy_shares()


def _start_entry_cooldown():
    bars = max(0, int(COOLDOWN_BARS_AFTER_EXIT))
    if bars <= 0:
        return
    cur = max(0, int(getattr(gvar, 'cooldown_bars_left', 0) or 0))
    gvar.cooldown_bars_left = max(cur, bars)


def _trend_filter_status(closes):
    arr = np.asarray(closes, dtype=float)
    fast_n = max(1, int(TREND_FILTER_MA_FAST))
    slow_n = max(1, int(TREND_FILTER_MA_SLOW))
    need = max(fast_n, slow_n)
    if len(arr) < need:
        return False, float('nan'), float('nan')
    close_px = float(arr[-1])
    fast_ma = float(np.nanmean(arr[-fast_n:]))
    slow_ma = float(np.nanmean(arr[-slow_n:]))
    if not (np.isfinite(close_px) and np.isfinite(fast_ma) and np.isfinite(slow_ma)):
        return False, fast_ma, slow_ma
    return close_px > fast_ma > slow_ma, fast_ma, slow_ma


def _run_once_dual_thrust(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return

    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    need = _min_bars()
    df0 = _fetch_ohlcv(ContextInfo, dt_str, div_type, max(need, 200))
    if df0 is None or len(df0) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            got = len(df0) if df0 is not None else 0
            log_info('Dual Thrust 数据不足 need=%d got=%s BAR_PERIOD=%s' % (need, got, BAR_PERIOD))
        return
    gvar.last_bar_time = dt_str

    df = _df_add_vol_shares(df0)
    buy_line, sell_line = _dual_thrust_lines(df, DUAL_PERIOD, K1, K2)

    high_px = float(df['high'].iloc[-1])
    low_px = float(df['low'].iloc[-1])
    close_px = float(df['close'].iloc[-1])
    bl = buy_line.iloc[-1]
    sl = sell_line.iloc[-1]
    if np.isnan(bl) or np.isnan(sl):
        return

    pos_total = _position_volume_total()
    sig_buy = close_px > bl
    sig_sell = low_px < sl
    exited_this_bar = False

    closes = df['close'].values.astype(float)
    lows = df['low'].values.astype(float)
    highs = df['high'].values.astype(float)
    trend_ok, trend_ma_fast, trend_ma_slow = _trend_filter_status(closes)

    # 1) Dual Thrust 跌破下轨（优先于 ATR 跟踪止损）
    if pos_total > 0 and sig_sell:
        gvar.last_order_reason = 'DualThrust跌破下轨'
        sell_vol = _vol_sell_strategy_dual_thrust(close_px, 'DualThrust跌破下轨')
        if sell_vol >= 100:
            _sell(ContextInfo, sell_vol, gvar.last_order_reason, close_px)
            exited_this_bar = True
            if gvar.is_backtest:
                _clear_stop_state()

    # 2) 空仓则清空止损状态
    pos_total = _position_volume_total()
    if pos_total <= 0:
        _clear_stop_state()
        _persist_live_state()

    # 3) 跟踪止损（ATR + 结构低点；跌破下轨未触发或仍有仓时执行）
    pos_total = _position_volume_total()
    if (not exited_this_bar) and pos_total > 0:
        if getattr(gvar, 'highest_close_since_entry', None) is None:
            gvar.highest_close_since_entry = float(close_px)
        else:
            gvar.highest_close_since_entry = max(gvar.highest_close_since_entry, float(close_px))

        atr_series = compute_atr_wilder(highs, lows, closes, ATR_PERIOD)
        atr_curr = float(atr_series[-1]) if len(atr_series) > 0 else float('nan')
        hist_lows = lows[:-1] if len(lows) > 1 else lows
        nb = min(STRUCT_LOW_BARS, len(hist_lows))
        struct_low = float(np.min(hist_lows[-nb:])) if nb >= 1 else float(low_px)

        atr_line = None
        if gvar.highest_close_since_entry is not None and atr_curr == atr_curr:
            atr_line = float(gvar.highest_close_since_entry) - ATR_STOP_N * atr_curr

        if atr_line is None:
            effective_stop = struct_low
        else:
            effective_stop = max(atr_line, struct_low)

        gvar.long_stop_trs = effective_stop
        _persist_live_state()

        if low_px <= effective_stop:
            gvar.last_order_reason = '跟踪止损(ATR)'
            sell_vol = _vol_sell_strategy_dual_thrust(close_px, '跟踪止损(ATR)')
            if sell_vol >= 100:
                _sell(ContextInfo, sell_vol, gvar.last_order_reason, close_px)
                exited_this_bar = True
                if gvar.is_backtest:
                    _clear_stop_state()

    # 4) 空仓则清空止损状态
    pos_total = _position_volume_total()
    if pos_total <= 0:
        _clear_stop_state()
        _persist_live_state()

    # 5) 突破上轨买入；成交后初始化持仓最高收盘（供下根 ATR 止损）
    pos_total = _position_volume_total()
    cooldown_active = False
    cooldown_left = max(0, int(getattr(gvar, 'cooldown_bars_left', 0) or 0))
    if (not exited_this_bar) and pos_total <= 0 and cooldown_left > 0:
        cooldown_active = True
        if sig_buy:
            log_info('[%s] buy skipped: entry cooldown %d bars left' % (SCRIPT_VERSION, cooldown_left))
        gvar.cooldown_bars_left = max(0, cooldown_left - 1)
        _persist_live_state()

    if (not exited_this_bar) and pos_total <= 0 and sig_buy and (not cooldown_active):
        if not trend_ok:
            log_info(
                '[%s] buy skipped: trend filter failed close=%.3f MA%d=%.3f MA%d=%.3f'
                % (SCRIPT_VERSION, close_px, TREND_FILTER_MA_FAST, trend_ma_fast, TREND_FILTER_MA_SLOW, trend_ma_slow)
            )
            return
        gvar.last_order_reason = 'DualThrust突破上轨'
        _try_buy(ContextInfo, close_px)
        if _position_volume_total() > 0:
            gvar.highest_close_since_entry = float(close_px)
            gvar.cooldown_bars_left = 0
            _persist_live_state()


def _try_buy(ContextInfo, px):
    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    available = float(getattr(account, 'm_dAvailable', 0) or 0)
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        log_info('[%s] 买入跳过：价格无效' % SCRIPT_VERSION)
        return
    if px_f <= 0:
        return

    if gvar.is_backtest:
        cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
    else:
        cap_total = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
        used_cost = _get_strategy_buy_cost()
        if cap_total > 0 and used_cost >= cap_total - 0.01:
            log_info('[%s] 买入跳过：已达成本上限' % SCRIPT_VERSION)
            return
        room = max(0.0, cap_total - used_cost) if cap_total > 0 else float('inf')
        if ACCOUNT_MODE.upper() == 'MONEY':
            cash = 0.999 * min(available, room) if cap_total > 0 else 0.999 * available
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            base = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
            cash = min(base, room) if cap_total > 0 else base
        cap_sh = _live_max_strategy_shares_for_budget(px_f)
        cur_rec = int(getattr(gvar, 'live_strategy_shares', 0) or 0)
        if cap_sh >= 100 and cur_rec >= cap_sh:
            log_info('[%s] 买入跳过：策略记录已达预算上限' % SCRIPT_VERSION)
            return

    if cash <= 0:
        log_info('[%s] 买入跳过：可用不足' % SCRIPT_VERSION)
        return
    volume = int(cash / px_f / 100) * 100
    if not gvar.is_backtest:
        cap_sh = _live_max_strategy_shares_for_budget(px_f)
        cur_rec = int(getattr(gvar, 'live_strategy_shares', 0) or 0)
        room = max(0, cap_sh - cur_rec)
        volume = min(volume, int(room / 100) * 100)
    if volume < 100:
        log_info('[%s] 买入跳过：不足一手' % SCRIPT_VERSION)
        return

    if gvar.is_backtest:
        prt, prx = _passorder_price_type_px(px_f)
    else:
        prt, prx = _live_passorder_prtype_price(ContextInfo, True)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_BUY,
        ORDER_TYPE_VOLUME,
        ACCOUNT_ID,
        SYMBOL,
        prt,
        prx,
        volume,
        STRATEGY_NAME,
        gvar.quick_trade,
        uoi,
        ContextInfo,
    )
    rs = (getattr(gvar, 'last_order_reason', '') or '突破上轨').strip()
    if gvar.is_backtest:
        log_info('成交回报 买入 %d股 @%.3f | %s' % (volume, px_f, rs))


def _sell(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    gvar.last_order_reason = str(reason or '平仓').strip()
    ts = getattr(gvar, 'last_bar_time', None) or '-'
    log_info('%s 平仓 %s' % (ts, gvar.last_order_reason))
    if gvar.is_backtest:
        prt, prx = _passorder_price_type_px(ref_close_px)
    else:
        prt, prx = _live_passorder_prtype_price(ContextInfo, False)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_SELL,
        ORDER_TYPE_VOLUME,
        ACCOUNT_ID,
        SYMBOL,
        prt,
        prx,
        volume,
        STRATEGY_NAME,
        gvar.quick_trade,
        uoi,
        ContextInfo,
    )
    if gvar.is_backtest:
        _start_entry_cooldown()
        px_log = float(ref_close_px) if ref_close_px is not None else 0.0
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (volume, px_log, gvar.last_order_reason))


def _live_strategy_state_path():
    try:
        base = os.path.dirname(os.path.abspath(__file__))
    except Exception:
        base = STRATEGY_PATH if os.path.isdir(STRATEGY_PATH) else os.getcwd()
    return os.path.join(base, STRATEGY_NAME + '_live_strategy_shares.json')


def restore_live_strategy_shares_on_init():
    if gvar.is_backtest:
        return
    if not BROKER_FORBIDS_FILE_IO:
        p = _live_strategy_state_path()
        if os.path.isfile(p):
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    d = json.load(f)
                gvar.live_strategy_shares = max(0, int(int(d.get('live_strategy_shares', 0) or 0) / 100) * 100)
                h = d.get('highest_close_since_entry', None)
                s = d.get('long_stop_trs', None)
                cb = d.get('cooldown_bars_left', 0)
                gvar.highest_close_since_entry = float(h) if h is not None else None
                gvar.long_stop_trs = float(s) if s is not None else None
                gvar.cooldown_bars_left = max(0, int(cb or 0))
                log_info(
                    '实盘初始化：恢复策略记录股数=%d 最高收盘=%s 止损线=%s'
                    % (gvar.live_strategy_shares, gvar.highest_close_since_entry, gvar.long_stop_trs)
                )
                return
            except Exception:
                pass
    if not ALLOW_RESTORE_STRATEGY_SHARES_FROM_POSITION:
        gvar.live_strategy_shares = 0
        log_info('实盘初始化：无策略持仓存档，不按柜台持仓回填，避免误卖手工仓')
        return
    try:
        for p in get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper():
                v = int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
                gvar.live_strategy_shares = int(v / 100) * 100
                log_info('实盘初始化：按持仓回填策略记录=%d（禁止文件IO或无存档）' % gvar.live_strategy_shares)
                return
    except Exception:
        pass
    gvar.live_strategy_shares = 0


def save_live_strategy_shares():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO:
        return
    try:
        p = _live_strategy_state_path()
        dn = os.path.dirname(p)
        if dn:
            os.makedirs(dn, exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(
                {
                    'live_strategy_shares': int(gvar.live_strategy_shares),
                    'highest_close_since_entry': gvar.highest_close_since_entry,
                    'long_stop_trs': gvar.long_stop_trs,
                    'cooldown_bars_left': int(getattr(gvar, 'cooldown_bars_left', 0) or 0),
                },
                f,
                ensure_ascii=False,
            )
    except Exception as e:
        print('save_live_strategy_shares: %s' % e)


def restore_stop_state_from_history(ContextInfo):
    if gvar.is_backtest:
        return
    if _position_volume_total() <= 0:
        _clear_stop_state()
        save_live_strategy_shares()
        return
    if getattr(gvar, 'highest_close_since_entry', None) is not None:
        return
    try:
        dt_str = _bar_end_time_str(ContextInfo) or datetime.now().strftime('%Y%m%d%H%M%S')
        div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
        df0 = _fetch_ohlcv(ContextInfo, dt_str, div_type, max(_min_bars(), 200))
        if df0 is None or len(df0) < ATR_PERIOD + 2:
            return
        df = _df_add_vol_shares(df0)
        closes = df['close'].values.astype(float)
        highs = df['high'].values.astype(float)
        lows = df['low'].values.astype(float)
        lookback = min(len(closes), max(ATR_PERIOD + STRUCT_LOW_BARS, 60))
        gvar.highest_close_since_entry = float(np.max(closes[-lookback:]))
        atr_series = compute_atr_wilder(highs, lows, closes, ATR_PERIOD)
        atr_curr = float(atr_series[-1]) if len(atr_series) > 0 else float('nan')
        hist_lows = lows[:-1] if len(lows) > 1 else lows
        nb = min(STRUCT_LOW_BARS, len(hist_lows))
        struct_low = float(np.min(hist_lows[-nb:])) if nb >= 1 else float(lows[-1])
        if atr_curr == atr_curr:
            gvar.long_stop_trs = max(gvar.highest_close_since_entry - ATR_STOP_N * atr_curr, struct_low)
        else:
            gvar.long_stop_trs = struct_low
        save_live_strategy_shares()
        log_info(
            '实盘初始化：按最近%d根K重建止损状态 最高收盘=%.3f 止损线=%.3f'
            % (lookback, gvar.highest_close_since_entry, gvar.long_stop_trs)
        )
    except Exception as e:
        log_info('restore_stop_state_from_history: %s' % e)


def log_info(message):
    print(message)
    if (not gvar.is_backtest) and (not BROKER_FORBIDS_FILE_IO) and (gvar.tradelog_file is not None):
        try:
            ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write('[%s] %s\n' % (ts, message))
        except Exception as e:
            print('写日志失败: %s' % e)


def init_strategy_files():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        log_info('禁止文件IO，不写本地持仓/日志')
        return
    gvar.strategy_folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    try:
        if not os.path.exists(gvar.strategy_folder):
            os.makedirs(gvar.strategy_folder)
    except Exception as e:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        log_info('文件IO初始化失败，降级为仅打印日志: %s' % e)
        return
    gvar.position_file = os.path.join(gvar.strategy_folder, 'position.json')
    gvar.tradelog_file = os.path.join(gvar.strategy_folder, 'tradelog.txt')


def load_strategy_position():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        gvar.strategy_position = {}
        return
    if os.path.exists(gvar.position_file):
        try:
            with open(gvar.position_file, 'r', encoding='utf-8') as f:
                gvar.strategy_position = json.load(f)
            for _k, v in list((gvar.strategy_position or {}).items()):
                if isinstance(v, dict) and 'buy_cost' not in v:
                    v['buy_cost'] = 0.0
        except Exception:
            gvar.strategy_position = {}
    else:
        gvar.strategy_position = {}


def save_strategy_position():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        return
    try:
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(gvar.strategy_position, f)
    except Exception:
        pass


def verify_and_update_position():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        gvar.strategy_position = {}
        for p in position_list or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper() and p.m_nVolume > 0:
                gvar.strategy_position[_strategy_store_key()] = {
                    'volume': int(p.m_nVolume),
                    'buy_cost': float(_position_cost_from_api(p)),
                }
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {}
    for p in position_list or []:
        ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        code = '%s.%s' % (p.m_strInstrumentID, ex)
        position_dict[code] = p.m_nVolume
    for code, vol in position_dict.items():
        if code.upper() != SYMBOL.upper() or vol <= 0:
            continue
        key = _strategy_store_key()
        if code not in gvar.strategy_position and key not in gvar.strategy_position:
            for p in position_list or []:
                ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
                pc = '%s.%s' % (p.m_strInstrumentID, ex)
                if pc.upper() == SYMBOL.upper():
                    gvar.strategy_position[key] = {
                        'volume': int(vol),
                        'buy_cost': float(_position_cost_from_api(p)),
                    }
                    break
    sym_vol = 0
    for c, v in position_dict.items():
        if c.upper() == SYMBOL.upper():
            sym_vol = int(v)
            break
    for ck in list((gvar.strategy_position or {}).keys()):
        ku = str(ck).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if ku != SYMBOL.upper():
            continue
        st = gvar.strategy_position.get(ck)
        if not isinstance(st, dict):
            continue
        v_old = int(st.get('volume', 0) or 0)
        c_old = float(st.get('buy_cost', 0) or 0)
        if sym_vol <= 0:
            del gvar.strategy_position[ck]
        elif sym_vol < v_old:
            st['volume'] = sym_vol
            if v_old > 0 and c_old > 0:
                st['buy_cost'] = c_old * (float(sym_vol) / float(v_old))
            else:
                st['buy_cost'] = 0.0
            gvar.strategy_position[ck] = st
        elif sym_vol != v_old:
            st['volume'] = sym_vol
            gvar.strategy_position[ck] = st
    save_strategy_position()


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    for order in order_list:
        ot = order.m_strInsertDate + order.m_strInsertTime
        if ot >= stg:
            continue
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)


def is_trading_time():
    now_time = datetime.now().time()
    return (time(9, 30) <= now_time < time(11, 30)) or (time(13, 0) <= now_time < time(15, 0))


def handle_pending_orders(ContextInfo):
    if gvar.is_backtest or not is_trading_time():
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    now_ts = datetime.now().strftime('%H%M%S')
    for order in order_list:
        ot = order.m_strInsertDate + order.m_strInsertTime
        if ot < stg or order.m_strOrderSysID in gvar.canceling_order_id_list:
            continue
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            interval = datetime.strptime(now_ts, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
            if interval.total_seconds() > ORDER_TIMEOUT:
                gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or not gvar.canceling_order_id_list:
        return
    if not is_trading_time():
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    for order in order_list:
        oid = order.m_strOrderSysID
        if oid not in gvar.canceling_order_id_list:
            continue
        if order.m_nOrderStatus not in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
            continue
        gvar.canceling_order_id_list.remove(oid)
        rem = order.m_nVolumeTotalOriginal - order.m_nVolumeTraded
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        if order.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
            rem = int(rem / 100) * 100
            if rem >= 100:
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, PRTYPE_OPPOSITEBEST, -1, rem, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            rem = int(rem / 100) * 100
            if rem >= 100:
                try:
                    pd = ContextInfo.get_full_tick([SYMBOL])
                    lp = float(pd[SYMBOL]['lastPrice']) if pd and SYMBOL in pd else 0.0
                except Exception:
                    lp = 0.0
                cap = _live_max_sell_shares_for_initial_cap(lp) if lp > 0 else rem
                pos = _position_volume_can_use()
                rem = int(min(rem, pos, cap) / 100) * 100
                if rem >= 100:
                    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, PRTYPE_OPPOSITEBEST, -1, rem, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    remark = str(getattr(dealInfo, 'm_strRemark', '') or '').strip()
    if remark != STRATEGY_NAME and not remark.startswith(STRATEGY_NAME + '_'):
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    if dealInfo.m_strTradeDate + dealInfo.m_strTradeTime < stg:
        return
    try:
        code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        d = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
        px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
        vol = int(dealInfo.m_nVolume)
        if d == 'BUY' and px <= 0:
            log_info('[%s] 成交回报 买入价无效，仍按股数记账' % SCRIPT_VERSION)
        update_strategy_position(code, d, vol, px)
        if d == 'BUY':
            gvar.live_strategy_shares = int(getattr(gvar, 'live_strategy_shares', 0) or 0) + vol
            gvar.cooldown_bars_left = 0
            if getattr(gvar, 'highest_close_since_entry', None) is None and px > 0:
                gvar.highest_close_since_entry = px
        else:
            prev = int(getattr(gvar, 'live_strategy_shares', 0) or 0)
            gvar.live_strategy_shares = max(0, prev - min(vol, prev))
            if gvar.live_strategy_shares <= 0:
                _clear_stop_state()
                _start_entry_cooldown()
        save_live_strategy_shares()
        rs = (getattr(gvar, 'last_order_reason', '') or '').strip() or ('买' if d == 'BUY' else '卖')
        side = '买入' if d == 'BUY' else '卖出'
        log_info('成交回报 %s %d股 @%.3f | %s' % (side, vol, px, rs))
    except Exception:
        pass


def update_strategy_position(code, direction, volume, trade_price=None):
    norm = str(code).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    if norm != SYMBOL.upper():
        return
    key = _strategy_store_key()
    if key not in gvar.strategy_position:
        for kk in list(gvar.strategy_position.keys()):
            ku = str(kk).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            if ku == SYMBOL.upper():
                key = kk
                break
    if key not in gvar.strategy_position:
        gvar.strategy_position[key] = {'volume': 0, 'buy_cost': 0.0}
    st = gvar.strategy_position[key]
    if not isinstance(st, dict):
        st = {'volume': int(st) if st else 0, 'buy_cost': 0.0}
    v = int(st.get('volume', 0) or 0)
    c = float(st.get('buy_cost', 0) or 0)
    vol = int(volume)
    if direction.upper() == 'BUY':
        tp = float(trade_price or 0)
        if tp <= 0:
            tp = 0.0
        st['volume'] = v + vol
        st['buy_cost'] = c + vol * tp
    else:
        sold = min(vol, v) if v > 0 else vol
        if v > 0 and c > 0 and sold > 0:
            avg = c / float(v)
            st['buy_cost'] = max(0.0, c - sold * avg)
        elif sold > 0:
            st['buy_cost'] = 0.0
        st['volume'] = v - sold
    if st['volume'] <= 0:
        del gvar.strategy_position[key]
    else:
        gvar.strategy_position[key] = st
    save_strategy_position()
