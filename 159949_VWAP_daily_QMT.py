#encoding:gbk
'''
策略：159949 日线 K012（QMT 回测实盘一体）
改编自文华 K012：双周期 VWAP 金叉/死叉 + ATR 移动止损（已去掉区间新高）
- 买入：仅短周期 VWAP 上穿长周期（金叉）；已取消「区间新高」条件
- 卖出：仅平多（ATR 止损 / 死叉平多）；无开空、无融券（LONG_ONLY_ETF）
- 日线成交量「手」换算为「股」参与 VWAP

格式参考：ETF效率动量轮动策略V4.py（账号、路径、passorder、持仓文件、撤单等）
风险提示：仅供学习参考，不构成投资建议。
'''
import os
import json
import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta

# ===========参数设置==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 10000
# 实盘 RATIO 模式时：1.0 表示用账户总资金的 100%（满仓）
ACCOUNT_RATIO = 1

# 实盘每日执行一次的时间（日线信号建议在临近收盘或收盘后）
STRATEGY_TRADETIME = '14:55:00'
ORDER_TIMEOUT = 60

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True

STRATEGY_NAME = '159949日线K012'

# 标的（创业板 50 ETF）
SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]

# ---------- K012 参数（对齐文华 PARAMS，日线可按需调大周期）----------
SIGNAL_LENGTH = 5       # 短期 VWAP 周期（文华默认 5）
N_LONG = 3              # 长期 = SIGNAL_LENGTH * N_LONG（文华默认 3 → 长期 15）
ATR_LENGTH = 14         # ATR 周期
ATR_MULTIPLIER = 1.5    # 止损距离 = ATR * 倍数

# ========== ETF 仅做多（不融券、不卖空）==========
# 本策略不包含：开空仓、sellshort、跌破 LLV 开空 等逻辑。
# 死叉仅用于「平掉多头」或观望，见 EXIT_ON_DEATH_CROSS。
LONG_ONLY_ETF = True
EXIT_ON_DEATH_CROSS = True  # 文华 K012 此处原为开空，ETF 改为仅平多

# QMT 日线成交量：'lot'=手
DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

USE_VOLUME_FILTER = False
VOL_LOOKBACK = 20
POSITION_CASH_PCT = 1.0
MAX_ENTRIES_PER_DAY = 1

LOG_DAILY_SIGNAL = True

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
gvar.entries_today = 0
# 持仓成本价（用于 ATR 止损，与文华 ENTERPRICE 一致；卖出后清空）
gvar.k012_entry_price = None

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14

ORDER_DIRECTION = {
    'BUY': 48,
    'SELL': 49,
}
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
            '回测 K012 仅做多(LONG_ONLY_ETF=%s) 短VWAP=%d 长VWAP=%d ATR=%d*%.2f DAILY_VOL=%s（买=金叉）'
            % (
                LONG_ONLY_ETF,
                SIGNAL_LENGTH,
                SIGNAL_LENGTH * N_LONG,
                ATR_LENGTH,
                ATR_MULTIPLIER,
                DAILY_VOL_UNIT,
            )
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('目前是实盘模式')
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

        ContextInfo.run_time('execute_k012_daily_trade', '1nDay', stg_run_time)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', stg_run_time)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', stg_run_time)


def _pick_stock_df(data, symbol=SYMBOL):
    """QMT 返回的 code 键可能是 159949.sz / XSHE 等，与 SYMBOL 大小写不一致时兼容取表"""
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
    """保证时间升序：最后一行为当前 end_time 对应那根 K"""
    if df is None or len(df) < 2:
        return df
    try:
        if df.index[0] > df.index[-1]:
            return df.iloc[::-1].copy()
    except Exception:
        pass
    return df


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    log_info('------------%s------------' % today)
    execute_k012_daily_trade(ContextInfo)


def _min_bars_k012():
    long_p = SIGNAL_LENGTH * N_LONG
    return max(long_p, ATR_LENGTH + 2) + 5


def _fetch_daily_ohlcv(ContextInfo, today, div_type, count):
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close', 'volume', 'amount'],
            stock_code=CODE_LIST,
            period='1d',
            end_time=today,
            count=count,
            dividend_type=div_type,
            fill_data=True,
            subscribe=True,
        )
    except Exception as e:
        log_info('get_market_data_ex 异常: %s' % e)
        return None
    df = _pick_stock_df(data)
    if df is None:
        return None
    df = _sort_df_time_asc(df)
    return df


def _df_add_vol_shares(df):
    out = df.copy()
    mult = float(DAILY_VOL_SHARES_PER_LOT) if str(DAILY_VOL_UNIT).lower() in ('lot', 'hand', '手') else 1.0
    out['vol_shares'] = out['volume'].fillna(0).astype(float) * mult
    return out


def _rolling_vwap_close(df, period):
    """文华 VWAP(period): SUM(CLOSE*VOLUME)/SUM(VOLUME)"""
    v = df['vol_shares'].astype(float)
    pv = df['close'].astype(float) * v
    num = pv.rolling(window=period, min_periods=period).sum()
    den = v.rolling(window=period, min_periods=period).sum()
    s = num / den.replace(0, np.nan)
    return s


def _true_range_series(df):
    h = df['high'].astype(float)
    l = df['low'].astype(float)
    c = df['close'].astype(float)
    pc = c.shift(1)
    tr = pd.concat([(h - l).abs(), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    tr.iloc[0] = (h - l).iloc[0]
    return tr


def _atr_wilder_last(tr_series, length):
    """Wilder ATR，返回最后一根 K 的 ATR"""
    tr = tr_series.values.astype(float)
    n = len(tr)
    if n < length:
        return None
    atr = np.empty(n)
    atr[:] = np.nan
    atr[length - 1] = np.nanmean(tr[:length])
    for i in range(length, n):
        atr[i] = (atr[i - 1] * (length - 1) + tr[i]) / length
    val = atr[-1]
    if np.isnan(val) or val <= 0:
        return None
    return float(val)


def _golden_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = short_s.iloc[-1], long_s.iloc[-1]
    ap, bp = short_s.iloc[-2], long_s.iloc[-2]
    if np.isnan(a) or np.isnan(b) or np.isnan(ap) or np.isnan(bp):
        return False
    return (a > b) and (ap <= bp)


def _death_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = short_s.iloc[-1], long_s.iloc[-1]
    ap, bp = short_s.iloc[-2], long_s.iloc[-2]
    if np.isnan(a) or np.isnan(b) or np.isnan(ap) or np.isnan(bp):
        return False
    return (a < b) and (ap >= bp)


def _k012_long_stop(entry, close_px, low_px, atrv):
    """文华多单止损价（当日判断是否被 low 触发）"""
    k = ATR_MULTIPLIER
    stop0 = entry - k * atrv
    if close_px > entry + k * atrv:
        stop = max(stop0, close_px - k * atrv)
    else:
        stop = stop0
    return stop


def execute_k012_daily_trade(ContextInfo):
    try:
        today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    except Exception:
        today = datetime.now().strftime('%Y%m%d')

    div_type = getattr(ContextInfo, 'dividend_type', 'none')
    if div_type is None:
        div_type = 'none'

    if gvar.trade_day != today:
        gvar.trade_day = today
        gvar.data_warn_logged = False
        gvar.entries_today = 0
        log_info('=== 新交易日 %s K012 短/长VWAP %d/%d ===' % (today, SIGNAL_LENGTH, SIGNAL_LENGTH * N_LONG))

    need = _min_bars_k012()
    df0 = _fetch_daily_ohlcv(ContextInfo, today, div_type, need)
    if df0 is None or len(df0) < need:
        if not gvar.data_warn_logged:
            gvar.data_warn_logged = True
            log_info('K012数据不足 need>=%d got=%s（请提前回测起点）' % (need, len(df0) if df0 is not None else 0))
        return

    df = _df_add_vol_shares(df0)
    short_p = SIGNAL_LENGTH
    long_p = SIGNAL_LENGTH * N_LONG
    short_v = _rolling_vwap_close(df, short_p)
    long_v = _rolling_vwap_close(df, long_p)
    tr = _true_range_series(df)
    atrv = _atr_wilder_last(tr, ATR_LENGTH)

    close_px = float(df['close'].iloc[-1])
    low_px = float(df['low'].iloc[-1])

    gc = _golden_cross(short_v, long_v)
    dc = _death_cross(short_v, long_v)
    long_cond = gc
    # 文华 short_condition（死叉+跌破LLV开空）ETF 不做空，不实现

    if LOG_DAILY_SIGNAL:
        sv, lv = short_v.iloc[-1], long_v.iloc[-1]
        log_info(
            '[K012] c=%.4f sv=%.4f lv=%.4f 金叉=%s 死叉=%s ATR=%s 买入信号=%s'
            % (
                close_px,
                sv if not np.isnan(sv) else -1,
                lv if not np.isnan(lv) else -1,
                gc,
                dc,
                ('%.4f' % atrv) if atrv else 'None',
                long_cond,
            )
        )

    pos_vol = _position_volume()

    # 有持仓：恢复成本（若空则用收盘近似，避免止损为 0）
    if pos_vol > 0 and (gvar.k012_entry_price is None or gvar.k012_entry_price <= 0):
        gvar.k012_entry_price = close_px
        log_info('K012 补记入场价=%.4f（用于止损）' % gvar.k012_entry_price)

    if pos_vol > 0:
        if EXIT_ON_DEATH_CROSS and dc:
            _sell_all(ContextInfo, pos_vol, 'K012死叉平多')
            gvar.k012_entry_price = None
            pos_vol = 0
        elif atrv is not None and gvar.k012_entry_price is not None:
            stop_line = _k012_long_stop(gvar.k012_entry_price, close_px, low_px, atrv)
            if low_px <= stop_line:
                _sell_all(
                    ContextInfo,
                    pos_vol,
                    'K012 ATR止损 low=%.4f stop=%.4f ATR=%.4f' % (low_px, stop_line, atrv),
                )
                gvar.k012_entry_price = None
                pos_vol = 0

    pos_vol = _position_volume()
    if pos_vol <= 0:
        gvar.k012_entry_price = None

    if pos_vol <= 0 and gvar.entries_today < MAX_ENTRIES_PER_DAY and long_cond:
        if _volume_ok(ContextInfo, today, div_type):
            _try_buy_k012(ContextInfo, close_px)
            if gvar.entries_today > 0:
                gvar.k012_entry_price = close_px


def _volume_ok(ContextInfo, today, div_type):
    if not USE_VOLUME_FILTER:
        return True
    need = VOL_LOOKBACK + 1
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['volume'],
            stock_code=CODE_LIST,
            period='1d',
            end_time=today,
            count=need,
            dividend_type=div_type,
            fill_data=True,
            subscribe=True,
        )
        df = _pick_stock_df(data)
        if df is None or len(df) < need:
            return False
        df = _sort_df_time_asc(df)
        cur_v = float(df['volume'].iloc[-1])
        mean_v = float(df['volume'].iloc[:-1].mean())
        return cur_v > mean_v if mean_v > 0 else False
    except Exception:
        return False


def _position_volume():
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        for p in position_list or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper():
                v = int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
                return v
    except Exception:
        pass
    return 0


def _try_buy_k012(ContextInfo, px):
    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    if gvar.is_backtest:
        cash = 0.999 * float(getattr(account, 'm_dAvailable', 0) or 0) * POSITION_CASH_PCT
    else:
        if ACCOUNT_MODE.upper() == 'MONEY':
            cash = 0.999 * float(ACCOUNT_MONEY) * POSITION_CASH_PCT
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * POSITION_CASH_PCT

    if cash <= 0:
        return
    volume = int(cash / px / 100) * 100
    if volume < 100:
        log_info('买入跳过：可买不足100股 cash=%.2f px=%.4f' % (cash, px))
        return

    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_BUY,
        ORDER_TYPE_VOLUME,
        ACCOUNT_ID,
        SYMBOL,
        PRTYPE_OPPOSITEBEST,
        -1,
        volume,
        STRATEGY_NAME,
        gvar.quick_trade,
        uoi,
        ContextInfo,
    )
    gvar.entries_today += 1
    log_info('K012买入#%d: close=%.4f volume=%d' % (gvar.entries_today, px, volume))


def _sell_all(ContextInfo, volume, reason):
    if volume < 100:
        return
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_SELL,
        ORDER_TYPE_VOLUME,
        ACCOUNT_ID,
        SYMBOL,
        PRTYPE_OPPOSITEBEST,
        -1,
        volume,
        STRATEGY_NAME,
        gvar.quick_trade,
        uoi,
        ContextInfo,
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
                gvar.strategy_position = json.load(f)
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
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(gvar.strategy_position, f)
        log_info('保存策略持仓: %s' % gvar.strategy_position)
    except Exception as e:
        log_info('保存策略持仓失败: %s' % e)


def verify_and_update_position():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        gvar.strategy_position = {}
        for p in position_list or []:
            code = p.m_strInstrumentID + '.' + p.m_strExchangeID
            if code in CODE_LIST and p.m_nVolume > 0:
                gvar.strategy_position[code] = {'volume': p.m_nVolume}
        log_info('禁止文件IO：已从柜台同步持仓 %s' % gvar.strategy_position)
        return

    log_info('校验策略持仓...')
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: p.m_nVolume for p in position_list}

    del_code_list = []
    for code, pos_info in list(gvar.strategy_position.items()):
        if code not in position_dict:
            del_code_list.append(code)
            continue
        if pos_info['volume'] > position_dict[code]:
            gvar.strategy_position[code]['volume'] = position_dict[code]

    for code in del_code_list:
        del gvar.strategy_position[code]

    for code, vol in position_dict.items():
        if code in CODE_LIST and code not in gvar.strategy_position and vol > 0:
            gvar.strategy_position[code] = {'volume': vol}

    save_strategy_position()
    log_info('校验后策略持仓: %s' % gvar.strategy_position)


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    log_info('检查历史订单...')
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
            log_info('撤销历史订单: %s' % order.m_strOrderSysID)


def is_trading_time():
    now_time = datetime.now().time()
    morning_start = time(9, 30)
    morning_end = time(11, 30)
    afternoon_start = time(13, 0)
    afternoon_end = time(15, 0)
    return (morning_start <= now_time < morning_end) or (afternoon_start <= now_time < afternoon_end)


def handle_pending_orders(ContextInfo):
    if gvar.is_backtest:
        return
    if not is_trading_time():
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    now_time_str = datetime.now().strftime('%H%M%S')
    for order in order_list:
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str < stg_time_str:
            continue
        if order.m_strOrderSysID in gvar.canceling_order_id_list:
            continue
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            interval = datetime.strptime(now_time_str, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
            if interval.total_seconds() > ORDER_TIMEOUT:
                gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
                log_info('超时撤单: %s' % order.m_strOrderSysID)


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or (not gvar.canceling_order_id_list):
        return
    if not is_trading_time():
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
        remaining_volume = order.m_nVolumeTotalOriginal - order.m_nVolumeTraded
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        if order.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
            remaining_volume = int(remaining_volume / 100) * 100
            if remaining_volume >= 100:
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            remaining_volume = int(remaining_volume / 100) * 100
            if remaining_volume >= 100:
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
    except Exception as e:
        log_info('deal_callback 异常: %s' % e)


def update_strategy_position(code, direction, volume):
    if gvar.is_backtest:
        return
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    old_volume = gvar.strategy_position[code]['volume']
    if direction.upper() == 'BUY':
        gvar.strategy_position[code]['volume'] += volume
    else:
        gvar.strategy_position[code]['volume'] -= volume
    new_volume = gvar.strategy_position[code]['volume']
    log_info('更新持仓: %s %s 原%d 新%d' % (code, direction, old_volume, new_volume))
    if new_volume <= 0:
        del gvar.strategy_position[code]
    save_strategy_position()
