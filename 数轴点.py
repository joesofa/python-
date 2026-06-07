# -*- coding: utf-8 -*-
'''
枢轴点（Pivot）纯多头策略 — QMT 回测与实盘一体（日线）

逻辑来源：原脚本「前一日高/低/收 → PP/S1/S2/S3/R1/R2/R3；当日触及 S1/S2/S3 且收盘站上 PP 买入；
触及 R1/R2/R3 止盈，或跌破 S2/S3 止损卖出」。同一根 K 上卖出信号覆盖买入信号。

数据：请在本机 / 回测界面准备好标的日线（`BAR_PERIOD=1d`），**不包含** `download_history_data` 等自动下载。
回测：主图周期选「日线」，与 `BAR_PERIOD` 一致；`handlebar` 每根日 K 收盘执行一次。
实盘：`handlebar` 不交易，由 `on_timer_pivot_daily` 定时拉日线末根时间戳去重后执行（与 159949vwap60min_4.28 的 timer 模式一致）。

参数：`POSITION_RATIO` 为单次买入计划使用「当前可用资金」的比例（与原版「占总资金比例」口径对齐为账户可用比例）。
'''
import os
import json
import numpy as np
import pandas as pd
from datetime import datetime, time, timedelta

# =========== 参数 ==========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = 'ShuZhouPivot1d'
ORDER_TIMEOUT = 10

# 标的：QMT 代码带交易所后缀
SYMBOL = '588200.SH'
CODE_LIST = [SYMBOL]

BAR_PERIOD = '1d'

# 单次买入使用可用资金的比例（0~1）
POSITION_RATIO = 0.1
POSITION_CASH_PCT = 1.0

SCRIPT_VERSION = 'Pivot-1d-v1'
LOG_EACH_DAY_CLOSE = True

# =========== 全局 ==========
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
gvar.last_order_reason = ''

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
    gvar.data_warned = False
    gvar.ohlcv_fetch_diag = False
    gvar.bar_time_warned = False

    if gvar.is_backtest:
        log_info(
            '[%s] 回测 枢轴点日线 | SYMBOL=%s BAR_PERIOD=%s POSITION_RATIO=%.2f 回测限价=收盘价'
            % (SCRIPT_VERSION, SYMBOL, BAR_PERIOD, POSITION_RATIO)
        )
        log_info('[%s] 请确认：回测主图周期为「日线」，与 BAR_PERIOD=1d 一致。' % SCRIPT_VERSION)
        gvar.quick_trade = 0
    else:
        log_info('[%s] 实盘 枢轴点日线 | SYMBOL=%s' % (SCRIPT_VERSION, SYMBOL))
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_pivot_daily', '10nSecond', rt)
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
            df_q = _fetch_ohlcv(ContextInfo, now_s, div_type, 8)
            if df_q is not None and len(df_q) >= 1:
                return _bar_index_to_dt_str(df_q.index[-1])
        except Exception as e:
            if not gvar.bar_time_warned:
                gvar.bar_time_warned = True
                log_info('实盘 _bar_end_time_str 取行情末根异常，将尝试 barpos: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _passorder_price_type_px(ref_close_px):
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _min_bars():
    return 40


def _fetch_ohlcv(ContextInfo, end_time_str, div_type, count):
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close', 'volume'],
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
            log_info('get_market_data_ex 有返回但无匹配品种：keys=%s 期望=%s' % (list(data.keys())[:8], SYMBOL))
        return None
    return _sort_df_time_asc(df)


def calculate_pivot_points(df):
    df = df.copy()
    df['prev_high'] = df['high'].shift(1)
    df['prev_low'] = df['low'].shift(1)
    df['prev_close'] = df['close'].shift(1)
    df['PP'] = (df['prev_high'] + df['prev_low'] + df['prev_close']) / 3.0
    df['S1'] = 2 * df['PP'] - df['prev_high']
    df['S2'] = df['PP'] - (df['prev_high'] - df['prev_low'])
    df['R1'] = 2 * df['PP'] - df['prev_low']
    df['R2'] = df['PP'] + (df['prev_high'] - df['prev_low'])
    rng = df['prev_high'] - df['prev_low']
    df['S3'] = df['PP'] - 2 * rng
    df['R3'] = df['PP'] + 2 * rng
    return df.dropna().reset_index(drop=True)


def generate_long_signals(df):
    df = df.copy()
    df['signal'] = 0
    df['touch_S1'] = df['low'] <= df['S1']
    df['touch_S2'] = df['low'] <= df['S2']
    df['touch_S3'] = df['low'] <= df['S3']
    df['above_PP'] = df['close'] > df['PP']
    df.loc[(df['touch_S1'] | df['touch_S2'] | df['touch_S3']) & df['above_PP'], 'signal'] = 1
    df['hit_R1'] = df['high'] >= df['R1']
    df['hit_R2'] = df['high'] >= df['R2']
    df['hit_R3'] = df['high'] >= df['R3']
    df['break_S2'] = df['low'] <= df['S2']
    df['break_S3'] = df['low'] <= df['S3']
    df.loc[(df['hit_R1'] | df['hit_R2'] | df['hit_R3'] | df['break_S2'] | df['break_S3']), 'signal'] = 2
    return df


def _last_signal_and_close(df_raw):
    if df_raw is None or len(df_raw) < 3:
        return None, None, None
    dfp = calculate_pivot_points(df_raw)
    if dfp is None or len(dfp) < 1:
        return None, None, None
    dff = generate_long_signals(dfp)
    last = dff.iloc[-1]
    return int(last.get('signal', 0) or 0), float(last['close']), dff


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_pivot(ContextInfo)


def on_timer_pivot_daily(ContextInfo):
    if gvar.is_backtest:
        return
    _run_once_pivot(ContextInfo)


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


def _position_volume():
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        sym_u = SYMBOL.upper()
        for p in position_list or []:
            c = getattr(p, 'm_strInstrumentID', '') or ''
            ex = getattr(p, 'm_strExchangeID', '') or ''
            if _norm_symbol_for_position(c, ex) == sym_u:
                return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _run_once_pivot(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return

    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    need = _min_bars()
    df0 = _fetch_ohlcv(ContextInfo, dt_str, div_type, max(need, 120))
    if df0 is None or len(df0) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            got = len(df0) if df0 is not None else 0
            log_info('枢轴点数据不足 need=%d got=%s BAR_PERIOD=%s code=%s' % (need, got, BAR_PERIOD, CODE_LIST))
            log_info('排障：①主图/回测周期须为「日线」与 BAR_PERIOD=1d 一致。②数据管理器补充日线历史。③代码与 SYMBOL 一致。')
        return

    sig, close_px, dff = _last_signal_and_close(df0)
    if sig is None:
        return
    gvar.last_bar_time = dt_str

    last = dff.iloc[-1]
    pp = float(last.get('PP', 0) or 0)
    s1 = float(last.get('S1', 0) or 0)
    s2 = float(last.get('S2', 0) or 0)
    s3 = float(last.get('S3', 0) or 0)
    r1 = float(last.get('R1', 0) or 0)
    r2 = float(last.get('R2', 0) or 0)
    r3 = float(last.get('R3', 0) or 0)

    if LOG_EACH_DAY_CLOSE:
        log_info(
            '[%s] %s 日线收盘 signal=%d close=%.3f PP=%.3f S1=%.3f S2=%.3f S3=%.3f R1=%.3f R2=%.3f R3=%.3f'
            % (SCRIPT_VERSION, dt_str, sig, close_px, pp, s1, s2, s3, r1, r2, r3)
        )

    pos_vol = _position_volume()

    if sig == 2 and pos_vol >= 100:
        gvar.last_order_reason = '枢轴点止盈/止损'
        if gvar.is_backtest:
            sell_vol = pos_vol
        else:
            cap = _live_max_sell_shares_for_initial_cap(close_px)
            sell_vol = min(pos_vol, cap) if cap >= 100 else pos_vol
            sell_vol = int(sell_vol / 100) * 100
            if sell_vol < 100:
                log_info('[%s] 卖出：可卖不足一手，跳过' % SCRIPT_VERSION)
                sell_vol = 0
            elif sell_vol < pos_vol:
                log_info('[%s] 实盘按资金预算卖出 %d 股（持仓 %d）' % (SCRIPT_VERSION, sell_vol, pos_vol))
        if sell_vol >= 100:
            _sell_all(ContextInfo, sell_vol, gvar.last_order_reason, close_px)
        return

    if sig == 1 and pos_vol < 100:
        gvar.last_order_reason = '枢轴点支撑反弹'
        _try_buy(ContextInfo, close_px)
        if gvar.is_backtest and _position_volume() < 100:
            log_info('[%s] 买入后持仓仍为 0（回测可能未撮合）' % SCRIPT_VERSION)


def _try_buy(ContextInfo, px):
    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    available = float(getattr(account, 'm_dAvailable', 0) or 0)
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        log_info('[%s] 买入跳过：价格无效' % SCRIPT_VERSION)
        return
    if px_f <= 0:
        log_info('[%s] 买入跳过：价格无效' % SCRIPT_VERSION)
        return

    ratio = max(0.0, min(1.0, float(POSITION_RATIO)))
    if gvar.is_backtest:
        cash = 0.999 * float(available) * float(POSITION_CASH_PCT) * ratio
    else:
        cap_total = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
        used_cost = _get_strategy_buy_cost()
        if cap_total > 0 and used_cost >= cap_total - 0.01:
            log_info('[%s] 买入跳过：已达成本上限' % SCRIPT_VERSION)
            return
        room = max(0.0, cap_total - used_cost) if cap_total > 0 else float('inf')
        if ACCOUNT_MODE.upper() == 'MONEY':
            base = 0.999 * min(available, room) if cap_total > 0 else 0.999 * available
            cash = base * ratio
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            b0 = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
            cash = min(b0, room) * ratio if cap_total > 0 else b0 * ratio

    if cash <= 0:
        log_info('[%s] 买入跳过：可用资金不足' % SCRIPT_VERSION)
        return
    volume = int(cash / px_f / 100) * 100
    if volume < 100:
        log_info('[%s] 买入跳过：不足一手' % SCRIPT_VERSION)
        return
    prt, prx = _passorder_price_type_px(px_f)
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
    rs = (getattr(gvar, 'last_order_reason', '') or '买入').strip()
    if gvar.is_backtest:
        log_info('成交回报 买入 %d股 @%.3f | %s' % (volume, px_f, rs))


def _sell_all(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    gvar.last_order_reason = str(reason or '平仓').strip()
    ts = getattr(gvar, 'last_bar_time', None) or '-'
    log_info('%s 平仓 %s' % (ts, gvar.last_order_reason))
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
    if gvar.is_backtest:
        px_log = float(ref_close_px) if ref_close_px is not None else 0.0
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (volume, px_log, gvar.last_order_reason))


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
            json.dump(gvar.strategy_position, f, ensure_ascii=False)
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
                    pd_tick = ContextInfo.get_full_tick([SYMBOL])
                    lp = float(pd_tick[SYMBOL]['lastPrice']) if pd_tick and SYMBOL in pd_tick else 0.0
                except Exception:
                    lp = 0.0
                cap = _live_max_sell_shares_for_initial_cap(lp) if lp > 0 else rem
                pos = _position_volume()
                rem = int(min(rem, pos, cap) / 100) * 100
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
        px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
        vol = int(dealInfo.m_nVolume)
        if d == 'BUY' and px <= 0:
            log_info('[%s] 成交回报 买入价无效，仍按股数记账' % SCRIPT_VERSION)
        update_strategy_position(code, d, vol, px)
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
