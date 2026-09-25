#encoding:gbk
'''
策略：159949 日线 MACD 顶底背离（QMT 回测实盘一体）
- 底背离买入：相邻两波谷（low）价创新低，MACD 抬高（默认 DIF 线）；枢轴确认后发信号
- 顶背离卖出：相邻两波峰（high）价创新高，MACD 走低；枢轴确认后发信号
- MACD_OSCILLATOR 可选 dif / dea / hist（默认 dif，与常见看盘软件一致）
- ETF 仅做多；T+1：买入当日不可卖
- v4 基于 v3 框架；159949.csv 上 DIF(12,26,9)+order3+gap4 约 7 买/11 卖（2020–2024）

风险提示：仅供学习参考，不构成投资建议。
'''
import os
import json
import numpy as np
import pandas as pd
from datetime import datetime, time, timedelta

# ===========参数设置==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0

# 日线信号：临近收盘执行（与当日 close 对齐）
STRATEGY_TRADETIME = '14:55:00'
ORDER_TIMEOUT = 60

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True

STRATEGY_NAME = '159949DailyMACDDivergence'
SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]

# ---------- v4：MACD 顶底背离（默认 12/26/9 DIF，order=3 gap=4）----------
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
# 背离比较用哪条 MACD 线：dif（默认）/ dea / hist
MACD_OSCILLATOR = 'dif'
PIVOT_ORDER = 3
MIN_PIVOT_GAP = 4
MIN_PRICE_PCT = 0.0

POSITION_CASH_PCT = 1.0
LOG_DAILY_SIGNAL = True
# 日线背离需较长历史；MACD 慢线+信号线需更多预热 K 线
HISTORY_LOOKBACK_BARS = 500
SCRIPT_VERSION = '159949-daily-macd-div-v4'

# ===========全局变量==================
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
gvar.trade_day = None
gvar.data_warn_logged = False
gvar.buy_date = None
gvar.bt_signal_date = None
gvar.bt_handlebar_banner_date = None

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

    if gvar.is_backtest:
        log_info(
            '[%s] 回测 MACD背离 fast=%d slow=%d sig=%d osc=%s order=%d gap=%d ppct=%.3f lookback=%d'
            % (
                SCRIPT_VERSION,
                MACD_FAST,
                MACD_SLOW,
                MACD_SIGNAL,
                MACD_OSCILLATOR,
                PIVOT_ORDER,
                MIN_PIVOT_GAP,
                MIN_PRICE_PCT,
                HISTORY_LOOKBACK_BARS,
            )
        )
        log_info(
            '[回测提示] 主图请选「日线 1d」；MACD DIF 背离 2020–2024 约 7 买/11 卖。'
            '从零仓回测时顶背离只记信号、不会卖出；需先有底背离买入，或回测起点含 2020 年。'
        )
        gvar.quick_trade = 0
        gvar.bt_signal_date = None
        gvar.bt_handlebar_banner_date = None
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[%s] 实盘模式 日线MACD顶底背离 %s' % (SCRIPT_VERSION, SYMBOL))
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)

        if datetime.now().strftime('%H:%M:%S') <= STRATEGY_TRADETIME:
            stg_run_time = gvar.stg_start_dt.strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME
            log_info('策略[%s]将在 [%s] 执行' % (STRATEGY_NAME, stg_run_time))
        else:
            if datetime.now().strftime('%H:%M:%S') < '15:00:00':
                stg_run_time = (datetime.now() + timedelta(seconds=3)).strftime('%Y-%m-%d %H:%M:%S')
                log_info('策略[%s]立即执行一次' % STRATEGY_NAME)
            else:
                stg_run_time = (gvar.stg_start_dt + timedelta(days=1)).strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME
                log_info('今日已收盘，策略[%s]将在 [%s] 执行' % (STRATEGY_NAME, stg_run_time))

        ContextInfo.run_time('execute_divergence_daily_trade', '1nDay', stg_run_time)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', stg_run_time)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', stg_run_time)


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


def _is_daily_period(period):
    p = str(period).lower()
    return p in ('1d', 'day', 'daily')


def _strategy_tradetime_hhmmss():
    parts = STRATEGY_TRADETIME.split(':')
    return int(parts[0]) * 10000 + int(parts[1]) * 100 + int(parts[2])


def _daily_bar_end_time(today):
    d = str(today)[:8]
    if not d.isdigit() or len(d) != 8:
        return str(today)
    return d + str(_strategy_tradetime_hhmmss()).zfill(6)


def _should_run_daily_signal_backtest(today, hhmmss, is_daily_period):
    '''回测与实盘对齐：分钟主图在 STRATEGY_TRADETIME 后首次触发；日线主图每交易日一次'''
    if is_daily_period:
        if gvar.bt_signal_date == today:
            return False
        gvar.bt_signal_date = today
        return True
    tgt = _strategy_tradetime_hhmmss()
    if hhmmss < tgt:
        return False
    if gvar.bt_signal_date == today:
        return False
    gvar.bt_signal_date = today
    return True


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    period = getattr(ContextInfo, 'period', '1d')
    is_daily = _is_daily_period(period)
    barpos = getattr(ContextInfo, 'barpos', 0)
    timetag = ContextInfo.get_bar_timetag(barpos)
    today = timetag_to_datetime(timetag, '%Y%m%d')
    hhmmss_str = timetag_to_datetime(timetag, '%H%M%S')
    hhmmss = int(hhmmss_str) if hhmmss_str and hhmmss_str.isdigit() else 0

    if gvar.bt_handlebar_banner_date != today:
        gvar.bt_handlebar_banner_date = today
        gvar.data_warn_logged = False
        log_info('------------%s MACD背离日线 period=%s------------' % (today, period))

    if not _should_run_daily_signal_backtest(today, hhmmss, is_daily):
        return
    execute_divergence_daily_trade(ContextInfo)


def _min_bars():
    macd_warm = int(MACD_SLOW) + int(MACD_SIGNAL)
    pivot_warm = PIVOT_ORDER * 2 + MIN_PIVOT_GAP
    return max(macd_warm, pivot_warm) + 30


def _fetch_daily_ohlcv(ContextInfo, today, div_type, count):
    end_candidates = [_daily_bar_end_time(today), str(today)[:8], str(today)]
    subscribe = not gvar.is_backtest
    last_err = None
    for end_time in end_candidates:
        if not end_time:
            continue
        try:
            data = ContextInfo.get_market_data_ex(
                fields=['open', 'high', 'low', 'close', 'volume', 'amount'],
                stock_code=CODE_LIST,
                period='1d',
                end_time=end_time,
                count=count,
                dividend_type=div_type,
                fill_data=False,
                subscribe=subscribe,
            )
        except Exception as e:
            last_err = e
            continue
        df = _pick_stock_df(data)
        if df is None:
            if not gvar.data_warn_logged:
                gvar.data_warn_logged = True
                keys = list(data.keys()) if isinstance(data, dict) else []
                log_info('日线取数无匹配标的 keys=%s symbol=%s end=%s' % (keys, SYMBOL, end_time))
            continue
        df = _sort_df_time_asc(df)
        if len(df) >= _min_bars():
            return df
    if last_err is not None and not gvar.data_warn_logged:
        gvar.data_warn_logged = True
        log_info('get_market_data_ex 失败: %s' % last_err)
    return None


def _macd_lines(close_arr, fast, slow, signal):
    '''返回 (dif, dea, hist)，与常见看盘软件 MACD(12,26,9) 一致。'''
    close_s = pd.Series(close_arr.astype(float))
    ema_fast = close_s.ewm(span=int(fast), adjust=False).mean()
    ema_slow = close_s.ewm(span=int(slow), adjust=False).mean()
    dif = ema_fast - ema_slow
    dea = dif.ewm(span=int(signal), adjust=False).mean()
    hist = 2.0 * (dif - dea)
    return dif.to_numpy(), dea.to_numpy(), hist.to_numpy()


def _macd_oscillator_series(dif, dea, hist):
    osc = str(MACD_OSCILLATOR or 'dif').lower()
    if osc == 'hist':
        return hist
    if osc == 'dea':
        return dea
    return dif


def _macd_osc_label():
    return str(MACD_OSCILLATOR or 'dif').upper()


def _find_confirmed_pivots(series, order, mode):
    n = len(series)
    out = []
    for i in range(order, n - order):
        window = series[i - order:i + order + 1]
        if np.any(~np.isfinite(window)):
            continue
        center = series[i]
        if mode == 'low':
            if center == np.min(window):
                out.append((i, i + order))
        else:
            if center == np.max(window):
                out.append((i, i + order))
    return out


def _detect_divergence(high, low, close, osc):
    '''
    返回 (bull_div, bear_div, detail)。
    信号仅在第二枢轴确认日（confirm_idx == 最后一根）为 True，无未来函数。
    '''
    n = len(close)
    last = n - 1
    bull = False
    bear = False
    detail = ''
    osc_label = _macd_osc_label()

    lows = _find_confirmed_pivots(low, PIVOT_ORDER, 'low')
    highs = _find_confirmed_pivots(high, PIVOT_ORDER, 'high')

    for k in range(1, len(lows)):
        i1, _c1 = lows[k - 1]
        i2, c2 = lows[k]
        if c2 != last:
            continue
        if i2 - i1 < MIN_PIVOT_GAP:
            continue
        p1, p2 = low[i1], low[i2]
        o1, o2 = osc[i1], osc[i2]
        if not (np.isfinite(o1) and np.isfinite(o2)):
            continue
        if p2 >= p1 * (1.0 - MIN_PRICE_PCT):
            continue
        if o2 <= o1:
            continue
        bull = True
        detail = '底背离 low %.4f->%.4f MACD_%s %.4f->%.4f' % (p1, p2, osc_label, o1, o2)
        break

    for k in range(1, len(highs)):
        i1, _c1 = highs[k - 1]
        i2, c2 = highs[k]
        if c2 != last:
            continue
        if i2 - i1 < MIN_PIVOT_GAP:
            continue
        p1, p2 = high[i1], high[i2]
        o1, o2 = osc[i1], osc[i2]
        if not (np.isfinite(o1) and np.isfinite(o2)):
            continue
        if p2 <= p1 * (1.0 + MIN_PRICE_PCT):
            continue
        if o2 >= o1:
            continue
        bear = True
        detail = (detail + ' | ' if detail else '') + (
            '顶背离 high %.4f->%.4f MACD_%s %.4f->%.4f' % (p1, p2, osc_label, o1, o2)
        )
        break

    return bull, bear, detail


def _can_sell_today(today):
    bd = gvar.buy_date
    if not bd:
        return True
    return str(today)[:8] > str(bd)[:8]


def execute_divergence_daily_trade(ContextInfo):
    try:
        today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    except Exception:
        today = datetime.now().strftime('%Y%m%d')

    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'

    if gvar.trade_day != today:
        gvar.trade_day = today
        gvar.data_warn_logged = False
        log_info(
            '=== %s MACD背离日线 %d/%d/%d osc=%s ==='
            % (today, MACD_FAST, MACD_SLOW, MACD_SIGNAL, MACD_OSCILLATOR)
        )

    min_need = _min_bars()
    fetch_count = max(min_need, int(HISTORY_LOOKBACK_BARS))
    df0 = _fetch_daily_ohlcv(ContextInfo, today, div_type, fetch_count)
    if df0 is None or len(df0) < min_need:
        if not gvar.data_warn_logged:
            gvar.data_warn_logged = True
            log_info(
                '数据不足 min_need>=%d fetch=%d got=%s div=%s'
                % (min_need, fetch_count, len(df0) if df0 is not None else 0, div_type)
            )
        return

    high = df0['high'].astype(float).to_numpy()
    low = df0['low'].astype(float).to_numpy()
    close = df0['close'].astype(float).to_numpy()
    dif, dea, hist = _macd_lines(close, MACD_FAST, MACD_SLOW, MACD_SIGNAL)
    osc = _macd_oscillator_series(dif, dea, hist)
    close_px = float(close[-1])
    dif_last = float(dif[-1]) if np.isfinite(dif[-1]) else float('nan')
    dea_last = float(dea[-1]) if np.isfinite(dea[-1]) else float('nan')
    osc_last = float(osc[-1]) if np.isfinite(osc[-1]) else float('nan')

    bull, bear, detail = _detect_divergence(high, low, close, osc)

    if LOG_DAILY_SIGNAL:
        log_info(
            '[%s] c=%.4f DIF=%.4f DEA=%.4f %s=%.4f 底背离买=%s 顶背离卖=%s %s'
            % (
                SCRIPT_VERSION,
                close_px,
                dif_last,
                dea_last,
                _macd_osc_label(),
                osc_last,
                bull,
                bear,
                detail,
            )
        )

    pos_vol = _position_volume()

    if bear and pos_vol <= 0:
        log_info('[%s] 顶背离确认但空仓，跳过卖出（需先底背离买入）' % SCRIPT_VERSION)

    if pos_vol > 0 and bear:
        if _can_sell_today(today):
            _sell_all(ContextInfo, pos_vol, detail or '顶背离平多', close_px)
            gvar.buy_date = None
            pos_vol = 0
        else:
            log_info('[%s] 顶背离但 T+1 暂缓卖出 buy_date=%s' % (SCRIPT_VERSION, gvar.buy_date))

    pos_vol = _position_volume()
    if pos_vol <= 0 and bull:
        _try_buy(ContextInfo, close_px)
        if _position_volume() > 0:
            gvar.buy_date = str(today)[:8]


def _position_volume():
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        for p in position_list or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper():
                return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _passorder_px(ref_close_px):
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _try_buy(ContextInfo, px):
    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    available = float(getattr(account, 'm_dAvailable', 0) or 0)
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return
    if px_f <= 0:
        return

    if gvar.is_backtest:
        cash = 0.999 * available * float(POSITION_CASH_PCT)
    else:
        if ACCOUNT_MODE.upper() == 'MONEY':
            cash = 0.999 * min(available, float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT))
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)

    if cash <= 0:
        log_info('买入跳过：可用资金不足')
        return
    volume = int(cash / px_f / 100) * 100
    if volume < 100:
        log_info('买入跳过：不足一手')
        return

    prt, prx = _passorder_px(px_f)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, prt, prx, volume,
        STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo,
    )
    log_info('底背离买入 volume=%d @%.4f' % (volume, px_f))


def _sell_all(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    prt, prx = _passorder_px(ref_close_px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, prt, prx, volume,
        STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo,
    )
    log_info('卖出: %s volume=%d' % (reason, volume))


def log_info(message):
    print(message)
    if (not gvar.is_backtest) and (not BROKER_FORBIDS_FILE_IO) and (gvar.tradelog_file is not None):
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write('[%s] %s\n' % (timestamp, message))
        except Exception as e:
            print('写入日志失败: %s' % e)


def init_strategy_files():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        log_info('券商禁止文件IO，已关闭本地日志与持仓文件')
        return
    gvar.strategy_folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    if not os.path.exists(gvar.strategy_folder):
        os.makedirs(gvar.strategy_folder)
    gvar.position_file = os.path.join(gvar.strategy_folder, 'position.json')
    gvar.tradelog_file = os.path.join(gvar.strategy_folder, 'tradelog.txt')


def load_strategy_position():
    if gvar.is_backtest:
        gvar.strategy_position = {}
        return
    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        gvar.strategy_position = {}
        return
    if os.path.exists(gvar.position_file):
        try:
            with open(gvar.position_file, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            gvar.strategy_position = raw if isinstance(raw, dict) else {}
            bd = gvar.strategy_position.get('_buy_date')
            if bd:
                gvar.buy_date = str(bd)[:8]
            log_info('加载策略持仓: %s' % gvar.strategy_position)
        except Exception as e:
            log_info('加载策略持仓失败: %s' % e)
            gvar.strategy_position = {}
    else:
        gvar.strategy_position = {}


def save_strategy_position():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        return
    try:
        to_save = dict(gvar.strategy_position)
        if gvar.buy_date:
            to_save['_buy_date'] = gvar.buy_date
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(to_save, f)
        log_info('保存策略持仓: %s' % to_save)
    except Exception as e:
        log_info('保存策略持仓失败: %s' % e)


def verify_and_update_position():
    if gvar.is_backtest:
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    gvar.strategy_position = {}
    for p in position_list or []:
        code = p.m_strInstrumentID + '.' + p.m_strExchangeID
        if code in CODE_LIST and p.m_nVolume > 0:
            gvar.strategy_position[code] = {'volume': p.m_nVolume}
    log_info('柜台同步持仓 %s' % gvar.strategy_position)
    if not BROKER_FORBIDS_FILE_IO:
        save_strategy_position()


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    for order in order_list:
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str >= stg_time_str:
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
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    now_time_str = datetime.now().strftime('%H%M%S')
    for order in order_list:
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str < stg_time_str or order.m_strOrderSysID in gvar.canceling_order_id_list:
            continue
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            interval = datetime.strptime(now_time_str, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
            if interval.total_seconds() > ORDER_TIMEOUT:
                gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or (not gvar.canceling_order_id_list) or (not is_trading_time()):
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    for order in order_list:
        order_id = order.m_strOrderSysID
        if order_id not in gvar.canceling_order_id_list:
            continue
        if order.m_nOrderStatus not in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
            continue
        gvar.canceling_order_id_list.remove(order_id)
        remaining_volume = int((order.m_nVolumeTotalOriginal - order.m_nVolumeTraded) / 100) * 100
        if remaining_volume < 100:
            continue
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        if order.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
            passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    deal_time_str = dealInfo.m_strTradeDate + dealInfo.m_strTradeTime
    if deal_time_str < stg_time_str:
        return
    try:
        code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        direction = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
        log_info('成交回报: %s %s 量%d 价%.3f' % (code, direction, dealInfo.m_nVolume, dealInfo.m_dPrice))
        update_strategy_position(code, direction, dealInfo.m_nVolume)
        if direction == 'BUY':
            gvar.buy_date = str(dealInfo.m_strTradeDate)[:8]
        elif _position_volume() <= 0:
            gvar.buy_date = None
        save_strategy_position()
    except Exception as e:
        log_info('deal_callback 异常: %s' % e)


def update_strategy_position(code, direction, volume):
    if gvar.is_backtest:
        return
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    if direction.upper() == 'BUY':
        gvar.strategy_position[code]['volume'] += volume
    else:
        gvar.strategy_position[code]['volume'] -= volume
    if gvar.strategy_position[code]['volume'] <= 0:
        del gvar.strategy_position[code]
