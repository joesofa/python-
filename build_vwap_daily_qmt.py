# -*- coding: utf-8 -*-
"""
Generate QMT strategy vwap日线.py from:
- OSS/ledger/order infrastructure: version/ETF轮动二阶.py (selected line ranges)
- VWAP logic: version/vwap日线/20260711_v1_vwap日线_聚宽原版.py
"""
from __future__ import print_function

import os
import py_compile
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_ETF = os.path.join(ROOT, 'version', 'ETF轮动二阶.py')
OUT_PATH = os.path.join(ROOT, 'vwap日线.py')


def read_source_lines(path):
    with open(path, 'r', encoding='gbk', errors='replace') as f:
        return f.readlines()


def extract_lines(lines, start, end):
    """1-based inclusive line slice."""
    return ''.join(lines[start - 1:end])


HEADER = r'''#encoding:gbk
# 策略：159949 日线滚动 VWAP 突破/跌破（回测实盘一体 + OSS 账本）
# 逻辑：收盘价突破 VWAP 买入；持仓中跌破 VWAP 全部卖出
# VWAP = sum(amount)/sum(volume*100)；ANTI_LOOKAHEAD 时 VWAP 不含当日 K
# 实盘窗口 STRATEGY_TRADETIME~END（默认 14:55~14:57）；先卖后买；无跟踪止损
# OSS账本：deal_callback 更新内存；主线程 flush position.json；PUT 间隔>=2.5s
import os
import json
import math
import hmac
import hashlib
import base64
import datetime as _dt

import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta

# ===========参数设置==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1
STRATEGY_TRADETIME = '14:55:00'
STRATEGY_TRADETIME_END = '14:57:00'
ORDER_TIMEOUT = 60
ORDER_TIMEOUT_SELL = 10
LIVE_SELL_PRICE_DISCOUNT = 0.998
LIVE_SELL_PRICE_TICK = 0.001
BACKTEST_ROTATION_BUY_CASH_FACTOR = 0.999
BACKTEST_POST_SELL_SLEEP_SEC = 0
BACKTEST_BUY_PRICE_PAD = 1.002
BACKTEST_BUY_LOT_TRIM = 2
BACKTEST_BUY_YUAN_RESERVE = 100.0
BACKTEST_BUY_PRICE_TICK = 0.001
LIVE_ROTATION_POST_SELL_MAX_WAIT_SEC = 10.0
LIVE_ROTATION_POST_SELL_POLL_SEC = 0.5
LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC = 0.5
LIVE_ROTATION_POST_BUY_MAX_WAIT_SEC = 30.0
LIVE_ROTATION_POST_BUY_POLL_SEC = 0.5
LIVE_ROTATION_POST_BUY_INITIAL_SLEEP_SEC = 0.3
_LOCAL_STRATEGY_ROOT = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users'
BROKER_FORBIDS_FILE_IO = True

OSS_STRATEGY_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_HTTP_PROXY_ENABLED = False
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'
OSS_HTTP_TIMEOUT_SEC = 12
OSS_PUT_MIN_INTERVAL_SEC = 2.5
LIVE_ROTATION_POST_DEAL_LEDGER_WAIT_SEC = 5.0
OSS_OBJECT_PREFIX = 'VWAPDaily159949/'
STRATEGY_NAME = 'VWAPDaily159949'

# ---------- VWAP 策略参数 ----------
SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]
VWAP_N = 15
ANTI_LOOKAHEAD = True
USE_VOLUME_FILTER = False
VOL_LOOKBACK = 20
BREAKOUT_EPS = 0.0005
BREAKOUT_USE_GE = True
BREAKDOWN_EPS = 0.0005
POSITION_CASH_PCT = 0.98
MAX_ENTRIES_PER_DAY = 5
DAILY_VOL_SHARES_PER_LOT = 100

STRATEGY_TRS_STOP_PCT = None
TRS_STOP_PCT_BY_CODE = {}
STARTUP_DOWNLOAD_RECENT_ENABLED = True
STARTUP_DOWNLOAD_LOOKBACK_DAYS = 60
STARTUP_DOWNLOAD_PERIODS = ('1d',)

OSS_POSITION_META_KEYS = ('_available_cash', '_rotation_done_date')

# ===========全局变量==================
class GlobalVariable(object):
    pass

gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.strategy_folder = None
gvar.position_file = None
gvar.tradelog_file = None
gvar.quick_trade = 0
gvar.strategy_position = {}
gvar.trs_stop_by_code = {}
gvar.bt_rotation_date = None
gvar.live_rotation_date = None
gvar.rotation_done_date = None
gvar.bt_handlebar_banner_date = None
gvar.canceling_order_id_list = []
gvar.strategy_available_cash = float(ACCOUNT_MONEY)
gvar.vwap_fail_logged = False
gvar.entries_today = None
gvar.use_oss_for_state = False
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []
gvar._oss_position_deferred = False
gvar._oss_empty_reload_warned = False
gvar._oss_position_last_blob = None
gvar._oss_last_put_mono = 0.0
gvar._rotation_ledger_sold = set()
gvar._rotation_ledger_bought = set()

if BROKER_FORBIDS_FILE_IO:
    gvar.strategy_folder = None
    gvar.position_file = None
    gvar.tradelog_file = None


'''

TRS_STUB = r'''
def _trs_stop_pct_for_code(code):
    return None


'''

STARTUP_DL = r'''
def _startup_download_recent_history():
    if getattr(gvar, 'is_backtest', True):
        return
    if not STARTUP_DOWNLOAD_RECENT_ENABLED:
        return
    try:
        n = max(1, int(STARTUP_DOWNLOAD_LOOKBACK_DAYS))
    except (TypeError, ValueError):
        n = 60
    periods = tuple(STARTUP_DOWNLOAD_PERIODS) if STARTUP_DOWNLOAD_PERIODS else ('1d',)
    try:
        start = (datetime.now().date() - timedelta(days=n)).strftime('%Y%m%d')
    except Exception:
        start = datetime.now().strftime('%Y%m%d')
    codes = list(CODE_LIST)
    total = len(codes) * len(periods)
    ok = 0
    failed = []
    log_info('[行情预下载] VWAP日线 start=%s periods=%s codes=%d' % (start, ','.join(periods), len(codes)))
    for code in codes:
        for period in periods:
            try:
                download_history_data(code, period, start, '')
                ok += 1
            except Exception as e:
                failed.append((code, period, str(e)))
    log_info('[行情预下载] 完成：成功 %d / %d' % (ok, total))
    for code, period, err in failed[:10]:
        log_info('[行情预下载] 失败 %s %s : %s' % (code, period, err))


'''

INIT_HANDLEBAR = r'''
def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test

    if gvar.is_backtest:
        log_info('目前是回测模式（VWAP日线 请选日线主图）')
        gvar.quick_trade = 0
        gvar.bt_rotation_date = None
        gvar.bt_handlebar_banner_date = None
        gvar.live_rotation_date = None
        gvar.rotation_done_date = None
        gvar.vwap_fail_logged = False
        gvar.entries_today = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        gvar.quick_trade = 1
        gvar.live_rotation_date = None
        gvar.rotation_done_date = None
        gvar.vwap_fail_logged = False
        gvar.entries_today = 0
        _startup_download_recent_history()
        init_strategy_files()
        log_info('目前是实盘模式（OSS 账本仓位：不读柜台持仓）')
        load_strategy_position()
        _refresh_trs_stop_after_load(ContextInfo)
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        trade_run_time = _resolve_live_rotation_run_time()
        monitor_run_time = _resolve_live_monitor_run_time()
        _oss_flush_tradelog_batch()
        ContextInfo.run_time('execute_vwap_daily_trade', '1nDay', trade_run_time)
        ContextInfo.run_time('handle_pending_orders', '5nSecond', monitor_run_time)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', monitor_run_time)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', monitor_run_time)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    period = getattr(ContextInfo, 'period', '1d')
    if not _is_daily_period(period):
        return
    barpos = getattr(ContextInfo, 'barpos', 0)
    timetag = ContextInfo.get_bar_timetag(barpos)
    today = timetag_to_datetime(timetag, '%Y%m%d')
    hhmmss_str = timetag_to_datetime(timetag, '%H%M%S')
    hhmmss = int(hhmmss_str) if hhmmss_str and hhmmss_str.isdigit() else 0

    if gvar.bt_handlebar_banner_date != today:
        gvar.bt_handlebar_banner_date = today
        gvar.vwap_fail_logged = False
        gvar.entries_today = 0
        log_info('------------%s VWAP日线------------' % today)

    if _should_run_rotation_backtest(today, hhmmss, True):
        execute_vwap_daily_trade(ContextInfo)


'''

VWAP_LOGIC = r'''
def _daily_bar_end_time(ContextInfo, today):
    d = str(today)[:8]
    if not d.isdigit() or len(d) != 8:
        return ''
    hhmmss = _strategy_tradetime_hhmmss()
    return str(d) + str(int(hhmmss)).zfill(6)


def _rolling_vwap_daily(ContextInfo, today):
    need = VWAP_N + 1 if ANTI_LOOKAHEAD else VWAP_N
    end_time = _daily_bar_end_time(ContextInfo, today)
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['amount', 'volume'],
            stock_code=[SYMBOL],
            period='1d',
            end_time=end_time,
            count=need,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
    except Exception as e:
        if not gvar.vwap_fail_logged:
            gvar.vwap_fail_logged = True
            log_info('VWAP取数失败: %s' % e)
        return None
    df = data.get(SYMBOL) if data else None
    if df is None or len(df) < need:
        if not gvar.vwap_fail_logged:
            gvar.vwap_fail_logged = True
            n = 0 if df is None else len(df)
            log_info('VWAP未就绪 need=%d got=%d anti=%s' % (need, n, ANTI_LOOKAHEAD))
        return None
    if ANTI_LOOKAHEAD:
        hist = df.iloc[:-1].tail(VWAP_N)
    else:
        hist = df.tail(VWAP_N)
    vol_shares = hist['volume'].fillna(0).astype(float) * float(DAILY_VOL_SHARES_PER_LOT)
    total_vol = float(vol_shares.sum())
    if total_vol <= 0:
        return None
    total_amt = float(hist['amount'].fillna(0).sum())
    return total_amt / total_vol


def _backtest_daily_close(ContextInfo, today):
    end_time = _daily_bar_end_time(ContextInfo, today)
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['close'],
            stock_code=[SYMBOL],
            period='1d',
            end_time=end_time,
            count=1,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
        df = data.get(SYMBOL) if data else None
        if df is not None and len(df) >= 1:
            c = float(df['close'].iloc[-1])
            if c > 0:
                return c
    except Exception:
        pass
    try:
        barpos = getattr(ContextInfo, 'barpos', 0)
        timetag = ContextInfo.get_bar_timetag(barpos)
        data2 = ContextInfo.get_market_data_ex(
            fields=['close'],
            stock_code=[SYMBOL],
            period='1d',
            end_time=timetag,
            count=1,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
        df2 = data2.get(SYMBOL) if data2 else None
        if df2 is not None and len(df2) >= 1:
            c = float(df2['close'].iloc[-1])
            if c > 0:
                return c
    except Exception:
        pass
    return None


def _live_trade_price(ContextInfo):
    px = _live_tick_last_price(ContextInfo, SYMBOL)
    if px is not None and px > 0:
        return float(px)
    today = datetime.now().strftime('%Y%m%d')
    return _backtest_daily_close(ContextInfo, today)


def _volume_ok(ContextInfo, today):
    if not USE_VOLUME_FILTER:
        return True
    need = VOL_LOOKBACK + 1
    end_time = _daily_bar_end_time(ContextInfo, today)
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['volume'],
            stock_code=[SYMBOL],
            period='1d',
            end_time=end_time,
            count=need,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
        df = data.get(SYMBOL) if data else None
        if df is None or len(df) < need:
            return False
        cur_v = float(df['volume'].iloc[-1]) * float(DAILY_VOL_SHARES_PER_LOT)
        mean_v = float(df['volume'].iloc[:-1].mean()) * float(DAILY_VOL_SHARES_PER_LOT)
        return cur_v > mean_v if mean_v > 0 else False
    except Exception:
        return False


def _breakout_above_vwap(px, vw):
    thr = vw * (1.0 - BREAKOUT_EPS)
    return px >= thr if BREAKOUT_USE_GE else px > thr


def _breakdown_below_vwap(px, vw):
    thr = vw * (1.0 + BREAKDOWN_EPS)
    return px < thr


def _position_dict_for_trade(ContextInfo):
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        return {
            p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume}
            for p in (position_list or [])
        }
    if getattr(gvar, 'use_oss_for_state', False):
        return _ledger_position_dict()
    return _ledger_position_dict()


def _trade_price_for_order(ContextInfo):
    if gvar.is_backtest:
        rot_end = _rotation_backtest_price_end_time(ContextInfo)
        price_dict = ContextInfo.get_market_data_ex(
            fields=['open', 'close'],
            stock_code=CODE_LIST,
            period='5m',
            end_time=rot_end,
            count=1,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
        px = _backtest_rotation_buy_price(price_dict, SYMBOL)
        if px is None:
            px = _backtest_bar_close(price_dict, SYMBOL)
        return px
    tick = ContextInfo.get_full_tick(CODE_LIST)
    if tick and SYMBOL in tick and tick[SYMBOL]:
        try:
            return float(tick[SYMBOL]['lastPrice'])
        except (TypeError, ValueError):
            pass
    return _live_tick_last_price(ContextInfo, SYMBOL)


def execute_vwap_daily_trade(ContextInfo):
    if not gvar.is_backtest:
        today, hhmmss = _live_now_yymmdd_hhmmss()
        if not _in_rotation_order_window(hhmmss):
            log_info('[VWAP] 当前不在下单窗口 %s-%s，跳过' % (STRATEGY_TRADETIME, STRATEGY_TRADETIME_END))
            return
        if getattr(gvar, 'live_rotation_date', None) == today:
            log_info('[VWAP] 本进程今日已执行，跳过')
            return
    reload_strategy_position_from_oss()
    if not gvar.is_backtest:
        done = getattr(gvar, 'rotation_done_date', None)
        if done and str(done)[:8] == today:
            log_info('[VWAP] OSS 记录今日(%s)已交易，跳过' % today)
            gvar.live_rotation_date = today
            return
    _batch = _oss_live_tradelog_batch_begin()
    try:
        _execute_vwap_daily_trade_core(ContextInfo)
    finally:
        if not gvar.is_backtest:
            today, _ = _live_now_yymmdd_hhmmss()
            gvar.live_rotation_date = today
            _mark_rotation_done_today(today)
            if getattr(gvar, 'use_oss_for_state', False):
                _live_wait_for_rotation_ledger_sync(
                    getattr(gvar, '_rotation_ledger_sold', None),
                    getattr(gvar, '_rotation_ledger_bought', None),
                )
        flush_deferred_oss_position(ContextInfo, log_pending_defer=True)
        if not gvar.is_backtest:
            gvar._rotation_ledger_sold = set()
            gvar._rotation_ledger_bought = set()
        _oss_live_tradelog_batch_end(_batch)


def _execute_vwap_daily_trade_core(ContextInfo):
    barpos = getattr(ContextInfo, 'barpos', 0)
    timetag = ContextInfo.get_bar_timetag(barpos)
    today = timetag_to_datetime(timetag, '%Y%m%d')
    if not today:
        today = datetime.now().strftime('%Y%m%d')

    vw = _rolling_vwap_daily(ContextInfo, today)
    if vw is None:
        return

    if gvar.is_backtest:
        px = _backtest_daily_close(ContextInfo, today)
    else:
        px = _live_trade_price(ContextInfo)
    if px is None or px <= 0:
        log_info('[VWAP] 无有效价格，跳过')
        return

    log_info('[VWAP] close=%.3f vwap=%.3f n=%d anti=%s' % (px, vw, VWAP_N, ANTI_LOOKAHEAD))

    position_dict = _position_dict_for_trade(ContextInfo)
    hold_vol = int(position_dict.get(SYMBOL, {}).get('volume', 0) or 0)
    has_pos = hold_vol >= 100

    sold_codes_for_wait = set()
    bought_codes_for_wait = set()
    sell_proceeds_est = 0.0
    sold_this_round = False

    order_px = _trade_price_for_order(ContextInfo)
    if order_px is None or order_px <= 0:
        order_px = px

    if has_pos and _breakdown_below_vwap(px, vw):
        log_info('SELL [%s] %d @ %.3f 跌破VWAP thr=%.3f%s' % (
            SYMBOL, hold_vol, order_px, vw * (1.0 + BREAKDOWN_EPS),
            ' ledger' if (not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False)) else '',
        ))
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        _passorder_sell_live(ContextInfo, SYMBOL, hold_vol, uoi, ref_price=order_px)
        sold_this_round = True
        try:
            sell_proceeds_est = float(hold_vol) * float(order_px)
        except (TypeError, ValueError):
            sell_proceeds_est = 0.0
        if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
            sold_codes_for_wait.add(SYMBOL)

    if sold_this_round:
        if gvar.is_backtest:
            sec = float(BACKTEST_POST_SELL_SLEEP_SEC)
            if sec > 0:
                ttime.sleep(sec)
        else:
            _live_wait_after_rotation_sells(sold_codes_for_wait)
        has_pos = False
        hold_vol = 0

    if has_pos:
        return

    if not _breakout_above_vwap(px, vw):
        return
    if not _volume_ok(ContextInfo, today):
        log_info('[VWAP] 量能过滤未通过，跳过买入')
        return
    if int(getattr(gvar, 'entries_today', 0) or 0) >= int(MAX_ENTRIES_PER_DAY):
        log_info('[VWAP] 今日买入次数已达上限 %d' % MAX_ENTRIES_PER_DAY)
        return

    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    if gvar.is_backtest:
        try:
            base_avail = float(account.m_dAvailable)
        except (TypeError, ValueError):
            base_avail = 0.0
        cash = BACKTEST_ROTATION_BUY_CASH_FACTOR * base_avail * float(POSITION_CASH_PCT)
    else:
        if getattr(gvar, 'use_oss_for_state', False):
            oss_cash, proceeds, broker_avail, ledger_budget, live_budget = _oss_rotation_buy_budget(
                account, sell_proceeds_est
            )
            cash = float(POSITION_CASH_PCT) * max(0.0, live_budget)
            log_info(
                'OSS buy: cash=%.2f + sellEst=%.2f = ledger%.2f; broker=%.2f -> %.2f'
                % (oss_cash, proceeds, ledger_budget, broker_avail, cash)
            )
        elif ACCOUNT_MODE.upper() == 'MONEY':
            try:
                avail = float(getattr(account, 'm_dAvailable', 0) or 0)
            except (TypeError, ValueError):
                avail = 0.0
            cap_nominal = float(ACCOUNT_MONEY)
            budget = cap_nominal if avail + 1e-6 >= cap_nominal else max(0.0, avail)
            cash = float(POSITION_CASH_PCT) * budget
        else:
            cash = float(POSITION_CASH_PCT) * account.m_dBalance * min(abs(ACCOUNT_RATIO), 1.0)

    if gvar.is_backtest:
        buy_px = order_px
        if buy_px is None or buy_px <= 0:
            buy_px = px
        try:
            px_eff = float(buy_px)
        except (TypeError, ValueError):
            px_eff = 0.0
        if px_eff > 0:
            tick = float(BACKTEST_BUY_PRICE_TICK) if BACKTEST_BUY_PRICE_TICK > 0 else 0.001
            px_raw = px_eff * float(BACKTEST_BUY_PRICE_PAD)
            px_eff = math.ceil(px_raw / tick - 1e-12) * tick
            cash_for_vol = max(0.0, float(cash) - float(BACKTEST_BUY_YUAN_RESERVE))
            volume = int(cash_for_vol / px_eff / 100) * 100
            trim = int(BACKTEST_BUY_LOT_TRIM) * 100
            if trim > 0 and volume >= trim + 100:
                volume -= trim
            while volume >= 100 and (volume * px_eff) > cash_for_vol + 1e-6:
                volume -= 100
        else:
            volume = 0
    else:
        try:
            buy_px = float(order_px or px)
        except (TypeError, ValueError):
            buy_px = 0.0
        volume = int(cash / buy_px / 100) * 100 if buy_px > 0 else 0

    if volume < 100:
        log_info('[VWAP] 可买股数不足100，跳过买入 cash=%.2f' % cash)
        return

    if gvar.is_backtest and buy_px > 0:
        pr_buy, px_buy = PRTYPE_FIXED, round(buy_px, 3)
        way = 'bt-fixed %.3f' % px_buy
    else:
        pr_buy, px_buy = PRTYPE_OPPOSITEBEST, -1
        way = 'opposite-best'
    buy_note = ''
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        buy_note = ' ledger-full'
    log_info('BUY [%s] %d @ %.3f %s%s' % (SYMBOL, volume, buy_px, way, buy_note))
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
        pr_buy, px_buy, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo,
    )
    gvar.entries_today = int(getattr(gvar, 'entries_today', 0) or 0) + 1
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        bought_codes_for_wait.add(SYMBOL)

    if not gvar.is_backtest and bought_codes_for_wait:
        _live_wait_after_rotation_buys(bought_codes_for_wait)

    if not gvar.is_backtest:
        gvar._rotation_ledger_sold = set(sold_codes_for_wait)
        gvar._rotation_ledger_bought = set(bought_codes_for_wait)


'''


# (start, end) 1-based inclusive from version/ETF轮动二阶.py
EXTRACT_RANGES = [
    (204, 205),
    (208, 651),
    (654, 663),
    (1123, 1387),
    (1716, 1851),
    (1870, 1890),
    (1920, 2030),
    (2033, 2100),
    (2191, 2673),
]


def build_output():
    lines = read_source_lines(SRC_ETF)
    parts = [HEADER]
    for start, end in EXTRACT_RANGES:
        parts.append(extract_lines(lines, start, end))
    parts.extend([
        TRS_STUB,
        STARTUP_DL,
        INIT_HANDLEBAR,
        VWAP_LOGIC,
    ])
    return ''.join(parts)


def main():
    if not os.path.isfile(SRC_ETF):
        print('ERROR: missing source', SRC_ETF, file=sys.stderr)
        return 1
    content = build_output()
    with open(OUT_PATH, 'w', encoding='gbk', errors='replace') as f:
        f.write(content)
    line_count = content.count('\n') + (0 if content.endswith('\n') else 1)
    print('Wrote %s (%d lines)' % (OUT_PATH, line_count))
    try:
        py_compile.compile(OUT_PATH, doraise=True)
        print('py_compile: OK')
    except py_compile.PyCompileError as e:
        print('py_compile: FAILED', e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
