# -*- coding: utf-8 -*-
"""
159949 ChiNext 50 ETF - WenHua K012 style, QMT 30m, backtest + live.

Fork from 159949_K012_60m_QMT_v2.py; same params as 60m v2.

T+1 (A-share ETF): same-day buy cannot sell (m_nCanUseVolume=0); TRS exit defers
  via pending_t1_sell until next session. After sell fills, cash is free -> can buy same day.

Backtest: use 30m chart. Limit price = bar close (v2 style).
Live: on_timer 10s, run once per new 30m bar close.

STRATEGY_NAME differs from 60m v2 to avoid order/position folder mix-ups.

Source is ASCII-only (no raw multibyte chars) so QMT loaders that mis-detect encoding still compile.
"""
import os
import json
import numpy as np
import pandas as pd
from datetime import datetime, time, timedelta

# =========== params ==========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1.0

# Default QMT path (Chinese folder via escapes = ASCII source)
STRATEGY_PATH = "D:\\\u8fc5\u6295QMT\u5b9e\u76d8\u4ea4\u6613\u7aef\\python"
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = '159949K01230mV2'
ORDER_TIMEOUT = 60

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]

# K012 params (same as WenHua)
SIGNAL_LENGTH = 5
N_LONG = 3
RANGE_LENGTH = 10
TRS_BASE_POINTS = 50

BAR_PERIOD = '30m'

RESPECT_T_PLUS_ONE = True

DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

POSITION_CASH_PCT = 1.0
LOG_SIGNAL = True

# Entry: 'cross' strict golden cross; 'short_above_long' short VWAP >= long on this bar
ENTRY_SIGNAL_MODE = 'short_above_long'

HHV_BREAKOUT_REL_EPS = 0.002
VWAP_CMP_EPS = 1e-6
USE_HHV_BREAKOUT = True

SCRIPT_VERSION = 'K012-30m-v2file'

# =========== globals ==========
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
gvar.long_stop_trs = None
gvar.pending_t1_sell = False
gvar.t1_defer_log_dt = None

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
# PRTYPE_FIXED: limit at bar close in backtest (avoids odd fill timestamps with opp-best)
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
    gvar.long_stop_trs = None
    gvar.pending_t1_sell = False
    gvar.t1_defer_log_dt = None

    if gvar.is_backtest:
        log_info(
            '[%s] BT 159949 30m v2 money=%s mode=%s HHV=%s eps=%.4f TRS_pt=%d period=%s T+1=%s limit=close'
            % (
                SCRIPT_VERSION,
                ACCOUNT_MONEY,
                ENTRY_SIGNAL_MODE,
                USE_HHV_BREAKOUT,
                HHV_BREAKOUT_REL_EPS,
                TRS_BASE_POINTS,
                BAR_PERIOD,
                RESPECT_T_PLUS_ONE,
            )
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[%s] LIVE 30m K012 long-only from 60m v2 STRATEGY=%s' % (SCRIPT_VERSION, STRATEGY_NAME))
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_k012_30m_v2', '10nSecond', rt)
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
    mult = float(DAILY_VOL_SHARES_PER_LOT) if str(DAILY_VOL_UNIT).lower() in ('lot', 'hand', '\u624b') else 1.0
    out['vol_shares'] = out['volume'].fillna(0).astype(float) * mult
    return out


def _rolling_vwap_close(df, period):
    v = df['vol_shares'].astype(float)
    pv = df['close'].astype(float) * v
    num = pv.rolling(window=period, min_periods=period).sum()
    den = v.rolling(window=period, min_periods=period).sum()
    return num / den.replace(0, np.nan)


def _golden_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    ap, bp = float(short_s.iloc[-2]), float(long_s.iloc[-2])
    if np.isnan(a) or np.isnan(b) or np.isnan(ap) or np.isnan(bp):
        return False
    return (a > b + VWAP_CMP_EPS) and (ap <= bp + VWAP_CMP_EPS)


def _short_vwap_above_long(short_s, long_s):
    """Short VWAP >= long VWAP on this bar (allows near-equal)."""
    if len(short_s) < 1 or len(long_s) < 1:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    if np.isnan(a) or np.isnan(b):
        return False
    return a >= b - VWAP_CMP_EPS


def _entry_trend_ok(short_v, long_v):
    if str(ENTRY_SIGNAL_MODE).lower() in ('short_above_long', 'above', 'trend'):
        return _short_vwap_above_long(short_v, long_v)
    return _golden_cross(short_v, long_v)


def _death_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    ap, bp = float(short_s.iloc[-2]), float(long_s.iloc[-2])
    if np.isnan(a) or np.isnan(b) or np.isnan(ap) or np.isnan(bp):
        return False
    return (a < b - VWAP_CMP_EPS) and (ap >= bp - VWAP_CMP_EPS)


def trs_stop_long_anchor(close_px):
    """WenHua TRS mode2: TRS/1000 as drawdown ratio (e.g. 50 -> ~5%)."""
    return float(close_px) * (1.0 - TRS_BASE_POINTS / 1000.0)


def _bar_end_time_str(ContextInfo):
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _passorder_price_type_px(ref_close_px):
    """Backtest: limit at bar close. Live: opposite-best -1."""
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _min_bars():
    long_p = SIGNAL_LENGTH * N_LONG
    return max(long_p, RANGE_LENGTH + 1) + 15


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
        return None
    return _sort_df_time_asc(df)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_k012(ContextInfo)


def on_timer_k012_30m_v2(ContextInfo):
    if gvar.is_backtest:
        return
    _run_once_k012(ContextInfo)


def _run_once_k012(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return
    gvar.last_bar_time = dt_str

    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    need = _min_bars()
    df0 = _fetch_ohlcv(ContextInfo, dt_str, div_type, max(need, 200))
    if df0 is None or len(df0) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            log_info('K012 30m v2 data short need=%d got=%s' % (need, len(df0) if df0 is not None else 0))
        return

    df = _df_add_vol_shares(df0)
    short_p = SIGNAL_LENGTH
    long_p = SIGNAL_LENGTH * N_LONG
    short_v = _rolling_vwap_close(df, short_p)
    long_v = _rolling_vwap_close(df, long_p)

    close_px = float(df['close'].iloc[-1])
    low_px = float(df['low'].iloc[-1])
    high_prev = float(df['high'].iloc[-(RANGE_LENGTH + 1) : -1].max())

    gc = _golden_cross(short_v, long_v)
    dc = _death_cross(short_v, long_v)
    trend_ok = _entry_trend_ok(short_v, long_v)
    thr_hhv = high_prev * (1.0 - HHV_BREAKOUT_REL_EPS)
    if USE_HHV_BREAKOUT:
        breakout_ok = close_px > thr_hhv
    else:
        breakout_ok = True
    long_cond = trend_ok and breakout_ok

    if not RESPECT_T_PLUS_ONE:
        gvar.pending_t1_sell = False

    if gvar.pending_t1_sell:
        can_d = _position_can_sell_volume() if RESPECT_T_PLUS_ONE else _position_total_volume()
        tot_d = _position_total_volume()
        if tot_d < 100:
            gvar.pending_t1_sell = False
        elif can_d >= 100:
            v0 = int(can_d / 100) * 100
            _sell_all(ContextInfo, v0, 'T+1 deferred TRS flat', close_px)
            gvar.pending_t1_sell = False
            gvar.long_stop_trs = None

    if LOG_SIGNAL:
        sv, lv = short_v.iloc[-1], long_v.iloc[-1]
        log_info(
            '[30mK012v2][%s] %s c=%.4f sv=%.4f lv=%.4f gc=%s dc=%s mode=%s trend=%s HHV_prev=%.4f brk=%s long=%s'
            % (
                SCRIPT_VERSION,
                dt_str,
                close_px,
                sv if not np.isnan(sv) else -1,
                lv if not np.isnan(lv) else -1,
                gc,
                dc,
                ENTRY_SIGNAL_MODE,
                trend_ok,
                high_prev,
                breakout_ok,
                long_cond,
            )
        )

    tot_vol = _position_total_volume()
    can_sell = _position_can_sell_volume()

    if tot_vol > 0:
        anchor = trs_stop_long_anchor(close_px)
        if gvar.long_stop_trs is None:
            gvar.long_stop_trs = anchor
        else:
            gvar.long_stop_trs = max(gvar.long_stop_trs, anchor)
        if low_px <= gvar.long_stop_trs:
            sell_raw = can_sell if RESPECT_T_PLUS_ONE else tot_vol
            if sell_raw >= 100:
                v1 = int(sell_raw / 100) * 100
                _sell_all(
                    ContextInfo,
                    v1,
                    'TRS stop low=%.4f stop=%.4f' % (low_px, gvar.long_stop_trs),
                    close_px,
                )
                gvar.long_stop_trs = None
                gvar.pending_t1_sell = False
            elif tot_vol >= 100 and RESPECT_T_PLUS_ONE:
                gvar.pending_t1_sell = True
                if gvar.t1_defer_log_dt != dt_str:
                    gvar.t1_defer_log_dt = dt_str
                    log_info(
                        '[%s] T+1: TRS hit but can_sell=0, defer flat. total=%d'
                        % (SCRIPT_VERSION, tot_vol)
                    )

    tot_vol = _position_total_volume()
    if tot_vol <= 0:
        gvar.long_stop_trs = None
        gvar.pending_t1_sell = False

    if tot_vol <= 0 and long_cond:
        log_info('[%s] long signal -> buy dt=%s' % (SCRIPT_VERSION, dt_str))
        _try_buy(ContextInfo, close_px)
        if _position_total_volume() > 0:
            gvar.long_stop_trs = trs_stop_long_anchor(close_px)
        else:
            log_info('[%s] buy done but pos still 0 (cash/min100/init money)' % SCRIPT_VERSION)


def _position_total_volume():
    """Total position volume (m_nVolume); includes same-day buy not yet sellable."""
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        for p in position_list or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper():
                return int(getattr(p, 'm_nVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _position_can_sell_volume():
    """Sellable volume (m_nCanUseVolume); T+1 blocks same-day sell of new buy."""
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        for p in position_list or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper():
                return int(getattr(p, 'm_nCanUseVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _try_buy(ContextInfo, px):
    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    if gvar.is_backtest:
        cash = 0.999 * float(getattr(account, 'm_dAvailable', 0) or 0) * POSITION_CASH_PCT
    else:
        if ACCOUNT_MODE.upper() == 'MONEY':
            cash = 0.999 * float(ACCOUNT_MONEY) * POSITION_CASH_PCT
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * POSITION_CASH_PCT
    log_info(
        '[%s] _try_buy avail_cash=%.2f use_cash=%.2f px=%.4f'
        % (SCRIPT_VERSION, float(getattr(account, 'm_dAvailable', 0) or 0), cash, px)
    )
    if cash <= 0:
        log_info('[%s] _try_buy skip cash<=0' % SCRIPT_VERSION)
        return
    volume = int(cash / px / 100) * 100
    if volume < 100:
        log_info(
            '[%s] buy skip vol<100 cash=%.2f px=%.4f max_sh=%d'
            % (SCRIPT_VERSION, cash, px, int(cash / px))
        )
        return
    prt, prx = _passorder_price_type_px(px)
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
    log_info('K012 open long px=%.4f vol=%d prType=%s limit=%s' % (px, volume, prt, prx))


def _sell_all(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    prt, prx = _passorder_price_type_px(ref_close_px)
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
    log_info('close: %s vol=%d prType=%s limit=%s' % (reason, volume, prt, prx))


def log_info(message):
    print(message)
    if (not gvar.is_backtest) and (not BROKER_FORBIDS_FILE_IO) and (gvar.tradelog_file is not None):
        try:
            ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write('[%s] %s\n' % (ts, message))
        except Exception as e:
            print('log write err: %s' % e)


def init_strategy_files():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        log_info('file IO disabled, no local position/log')
        return
    gvar.strategy_folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    if not os.path.exists(gvar.strategy_folder):
        os.makedirs(gvar.strategy_folder)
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
                gvar.strategy_position[code] = {'volume': p.m_nVolume}
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {}
    for p in position_list or []:
        ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        code = '%s.%s' % (p.m_strInstrumentID, ex)
        position_dict[code] = p.m_nVolume
    for code, vol in position_dict.items():
        if code.upper() == SYMBOL.upper() and vol > 0 and code not in gvar.strategy_position:
            gvar.strategy_position[code] = {'volume': vol}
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
                passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, PRTYPE_OPPOSITEBEST, -1, rem, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    if dealInfo.m_strTradeDate + dealInfo.m_strTradeTime < stg:
        return
    try:
        code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        d = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
        update_strategy_position(code, d, dealInfo.m_nVolume)
    except Exception:
        pass


def update_strategy_position(code, direction, volume):
    if code.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH') != SYMBOL.upper():
        return
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    if direction.upper() == 'BUY':
        gvar.strategy_position[code]['volume'] += volume
    else:
        gvar.strategy_position[code]['volume'] -= volume
    if gvar.strategy_position[code]['volume'] <= 0:
        del gvar.strategy_position[code]
    save_strategy_position()
