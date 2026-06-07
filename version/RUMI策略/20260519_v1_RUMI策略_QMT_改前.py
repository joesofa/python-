#encoding:gbk
'''
策略：RUMI 随机动量振荡指标（回测 + 实盘一体）
原理：
  OS  = MA(CLOSE, N1) - EMA(CLOSE, N2)   （动量振荡线）
  AOS = MA(OS, N3)                         （OS 的信号线）
  买入 = OS 上穿 AOS（金叉）
  卖出 = OS 下穿 AOS（死叉）
说明：
  - 回测：用 handlebar 逐根 K 线驱动，信号出在 CROSS 当根收盘
  - 实盘：按定时器轮询最新 K 线，检测到交叉后下单
  - 参数 N1/N2/N3 可按标的和周期调整
'''

# QMT runtime built-ins
get_trade_detail_data = globals().get('get_trade_detail_data', lambda *a, **k: [])
passorder = globals().get('passorder', lambda *a, **k: None)
timetag_to_datetime = globals().get('timetag_to_datetime', lambda *a, **k: '')
download_history_data = globals().get('download_history_data', lambda *a, **k: None)

import os
import json
import time
from datetime import datetime, timedelta

# =========== 参数设置 ============
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MONEY = 50000
ORDER_TIMEOUT = 30
STRATEGY_PATH = r'D:\迅投QMT实盘交易端_一创证券版\python'
BROKER_FORBIDS_FILE_IO = False
STRATEGY_NAME = 'RUMI策略QMT'
STOCK_CODE = '159949.SZ'

# RUMI 参数（默认日线；若用 60m/30m 可适当缩小）
N1 = 10   # OS 中 MA 周期
N2 = 21   # OS 中 EMA 周期
N3 = 10   # AOS = MA(OS, N3) 信号线周期

# K 线周期：'1d' / '60m' / '30m' / '15m' / '5m'
BAR_PERIOD = '1d'

# 下载历史数据起点（须 <= 回测起始日）
DOWNLOAD_START = '20230101'

# =========== 全局变量 ============
class GlobalVariable(object):
    pass
gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.quick_trade = 0
gvar.strategy_position = {}
gvar.canceling_order_id_list = []
gvar.live_data_last_index = None
gvar.last_signal = 0      # 1=多, 0=空
gvar.live_strategy_shares = 0
gvar.live_sell_done_ymd = None
gvar.last_work_date = None

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
ORDER_DIRECTION = {'BUY': 48, 'SELL': 49}
ORDER_STATUS = {
    'WAIT_REPORTING': 49, 'REPORTED': 50, 'REPORTED_CANCEL': 51,
    'PARTSUCC_CANCEL': 52, 'PART_CANCELED': 53, 'CANCELED': 54,
    'PART_SUCC': 55, 'SUCCEEDED': 56, 'JUNK': 57
}


def _norm_code(code):
    if not code:
        return ''
    return code.replace('XSHE', 'SZ').replace('XSHG', 'SH')


def _strategy_state_path():
    try:
        base = os.path.dirname(os.path.abspath(__file__))
    except Exception:
        base = STRATEGY_PATH if os.path.isdir(STRATEGY_PATH) else os.getcwd()
    return os.path.join(base, STRATEGY_NAME + '_state.json')


def _load_state():
    p = _strategy_state_path()
    if not os.path.isfile(p):
        return None, None
    try:
        with open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
        shares = int(d.get('live_strategy_shares', 0) or 0)
        sell_ymd = d.get('live_sell_done_ymd')
        sell_ymd = str(sell_ymd) if sell_ymd else None
        if sell_ymd and len(sell_ymd) != 8:
            sell_ymd = None
        return shares, sell_ymd
    except Exception:
        return None, None


def _save_state():
    if gvar.is_backtest:
        return
    try:
        p = _strategy_state_path()
        dn = os.path.dirname(p)
        if dn:
            os.makedirs(dn, exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump({
                'live_strategy_shares': int(gvar.live_strategy_shares),
                'live_sell_done_ymd': gvar.live_sell_done_ymd,
            }, f, ensure_ascii=False)
    except Exception as e:
        log_info('保存状态失败: %s' % e)


def _counter_position_shares():
    try:
        for p in get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == STOCK_CODE.upper():
                v = int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
                return int(v / 100) * 100
    except Exception:
        pass
    return 0


def _get_price(ContextInfo, code, endtime_str=None):
    """获取价格：回测用 K 线 close，实盘用 tick lastPrice"""
    if gvar.is_backtest and endtime_str:
        try:
            div_type = getattr(ContextInfo, 'dividend_type', 'back') or 'back'
            data = ContextInfo.get_market_data_ex(
                fields=['close'], stock_code=[code], period=BAR_PERIOD,
                end_time=endtime_str, count=1, dividend_type=div_type,
                fill_data=True, subscribe=False,
            )
            df = data.get(code)
            if df is not None and len(df) > 0 and 'close' in df.columns:
                p = float(df['close'].iloc[-1])
                if p > 0:
                    return p
        except Exception:
            pass
        return None
    try:
        tick_df = ContextInfo.get_full_tick([code])
        t = (tick_df or {}).get(code) or {}
        p = t.get('lastPrice') if hasattr(t, 'get') else getattr(t, 'lastPrice', None)
        return float(p) if p and p > 0 else None
    except Exception:
        return None


def calc_rumi(close_series, n1=N1, n2=N2, n3=N3):
    """
    计算 RUMI 指标，返回 (OS, AOS) 两个 pandas.Series。
    OS  = MA(close, n1) - EMA(close, n2)
    AOS = MA(OS, n3)
    """
    ma_n1 = close_series.rolling(n1).mean()
    ema_n2 = close_series.ewm(span=n2, adjust=False).mean()
    os_line = ma_n1 - ema_n2
    aos_line = os_line.rolling(n3).mean()
    return os_line, aos_line


def _has_cross(os_prev, aos_prev, os_cur, aos_cur):
    """
    CROSS(A, B): 上一根 A<=B 且当前 A>B → 上穿（金叉）
    CROSS(B, A): 上一根 B<=A 且当前 B>A → 下穿（死叉）
    返回: (gold_cross, death_cross)
    """
    if os_prev is None or aos_prev is None or os_cur is None or aos_cur is None:
        return False, False
    gold = (os_prev <= aos_prev) and (os_cur > aos_cur)
    death = (aos_prev <= os_prev) and (aos_cur > os_cur)
    return gold, death


def execute_rumi_order(ContextInfo, signal, price):
    """
    根据信号执行买卖。signal=1 做多/开仓，signal=0 做空/清仓。
    回测用模拟撮合逻辑；实盘走 QMT passorder。
    """
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    else:
        position_dict = gvar.strategy_position

    target = STOCK_CODE.upper()
    hold_vol = 0
    for k, v in (position_dict or {}).items():
        if k.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH') == target:
            hold_vol = int(v.get('volume', 0) or 0)

    if price is None or price <= 0:
        return

    if signal == 0 and hold_vol > 0:
        # 卖出清仓
        if not gvar.is_backtest:
            ymd = datetime.now().strftime('%Y%m%d')
            if gvar.live_sell_done_ymd == ymd:
                log_info('本交易日已执行过卖出，跳过')
                return
            if gvar.live_strategy_shares <= 0:
                log_info('无策略记录仓，跳过卖出（可能为手工仓位）')
                return
            sell_vol = min(hold_vol, gvar.live_strategy_shares)
            sell_vol = int(sell_vol / 100) * 100
            if sell_vol < 100:
                return
        else:
            sell_vol = hold_vol

        if sell_vol >= 100:
            log_info('RUMI 死叉 卖出 [%s] %d 份，参考价: %.3f' % (STOCK_CODE, sell_vol, price))
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                      PRTYPE_OPPOSITEBEST, -1, sell_vol, STRATEGY_NAME, gvar.quick_trade,
                      STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S'), ContextInfo)
            gvar.last_signal = 0
            if not gvar.is_backtest:
                gvar.live_sell_done_ymd = datetime.now().strftime('%Y%m%d')
                gvar.live_strategy_shares = max(0, gvar.live_strategy_shares - sell_vol)
                _save_state()

    elif signal == 1 and hold_vol == 0:
        # 买入开仓
        if gvar.is_backtest:
            try:
                account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
                cash = 0.999 * float(account.m_dAvailable)
            except Exception:
                cash = 0.999 * ACCOUNT_MONEY
            volume = int(cash / price / 100) * 100
        else:
            cap = int(0.999 * float(ACCOUNT_MONEY) / price / 100) * 100
            cur_rec = int(gvar.live_strategy_shares or 0)
            if cur_rec >= 100:
                log_info('已有策略仓（记录=%d股），金叉不再加仓' % cur_rec)
                return
            volume = min(cap, int(0.999 * float(ACCOUNT_MONEY) / price / 100) * 100)
            if cap < 100:
                log_info('资金预算按当前价不足一手，跳过买入')
                return
            volume = min(volume, cap)

        if volume >= 100:
            log_info('RUMI 金叉 买入 [%s] %d 份，参考价: %.3f' % (STOCK_CODE, volume, price))
            passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                      PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade,
                      STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S'), ContextInfo)
            gvar.last_signal = 1
            if not gvar.is_backtest:
                gvar.live_strategy_shares = cur_rec + volume
                _save_state()
    else:
        log_info('持仓=%d, 信号=%s，无需操作' % (hold_vol, signal))


def bar_end_time_str(ContextInfo):
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = getattr(ContextInfo, 'do_back_test', False)
    gvar.quick_trade = 0 if gvar.is_backtest else 1

    if gvar.is_backtest:
        log_info('RUMI 策略 — 回测模式（周期=%s N1=%d N2=%d N3=%d）' % (BAR_PERIOD, N1, N2, N3))
    else:
        log_info('RUMI 策略 — 实盘模式（周期=%s N1=%d N2=%d N3=%d）' % (BAR_PERIOD, N1, N2, N3))
        init_strategy_files()
        load_strategy_position()
        handle_history_orders(ContextInfo)
        saved_shares, sell_ymd = _load_state()
        gvar.live_strategy_shares = saved_shares if saved_shares else 0
        gvar.live_sell_done_ymd = sell_ymd
        if saved_shares:
            pos = _counter_position_shares()
            if pos <= 0:
                gvar.live_strategy_shares = 0
            else:
                gvar.live_strategy_shares = min(saved_shares, pos)
            log_info('恢复策略记录: 存档=%d 柜台=%d 采用=%d' % (saved_shares, pos, gvar.live_strategy_shares))
        _save_state()

        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_rumi_live', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    bar_ts = bar_end_time_str(ContextInfo)
    if not bar_ts:
        return
    log_info('------------ %s ------------' % bar_ts)
    execute_rumi_trade(ContextInfo)


def execute_rumi_trade(ContextInfo):
    """回测专用：逐 K 线计算 RUMI 并下单"""
    bar_ts = bar_end_time_str(ContextInfo)
    if not bar_ts:
        return

    try:
        div_type = getattr(ContextInfo, 'dividend_type', 'back') or 'back'
        count = max(N1, N2, N3) + 20
        data = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close', 'volume'],
            stock_code=[STOCK_CODE], period=BAR_PERIOD, end_time=bar_ts,
            count=count, dividend_type=div_type, fill_data=False, subscribe=False,
        )
        df = data.get(STOCK_CODE)
        if df is None or len(df) < max(N1, N2, N3) + 5:
            return

        close = df['close'].astype(float)
        os_line, aos_line = calc_rumi(close, N1, N2, N3)

        if len(os_line) < 2:
            return

        os_prev = os_line.iloc[-2]
        aos_prev = aos_line.iloc[-2]
        os_cur = os_line.iloc[-1]
        aos_cur = aos_line.iloc[-1]

        gold, death = _has_cross(os_prev, aos_prev, os_cur, aos_cur)

        price = _get_price(ContextInfo, STOCK_CODE, bar_ts)

        if gold:
            log_info('OS=%.4f AOS=%.4f 金叉 → 信号=买入' % (os_cur, aos_cur))
            execute_rumi_order(ContextInfo, 1, price)
        elif death:
            log_info('OS=%.4f AOS=%.4f 死叉 → 信号=卖出' % (os_cur, aos_cur))
            execute_rumi_order(ContextInfo, 0, price)
        else:
            log_info('OS=%.4f AOS=%.4f 无交叉，持仓=%d' % (os_cur, aos_cur,
                next((int(v.get('volume', 0)) for k, v in (gvar.strategy_position or {}).items()
                      if k.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH') == STOCK_CODE.upper()), 0)))
    except Exception as e:
        log_info('execute_rumi_trade 异常: %s' % e)


def on_timer_rumi_live(ContextInfo):
    """实盘：轮询最新 K 线，检测交叉后下单"""
    if gvar.is_backtest:
        return
    try:
        now_s = datetime.now().strftime('%Y%m%d%H%M%S')
        div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
        count = max(N1, N2, N3) + 5
        data = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=[STOCK_CODE], period=BAR_PERIOD,
            end_time=now_s, count=count, dividend_type=div_type,
            fill_data=True, subscribe=True,
        )
        df = data.get(STOCK_CODE)
        if df is None or len(df) < max(N1, N2, N3) + 3:
            return

        ix = df.index[-1]
        if hasattr(ix, 'strftime'):
            cur_ix = ix.strftime('%Y%m%d%H%M%S')
        else:
            cur_ix = str(ix)[:14]

        if gvar.live_data_last_index == cur_ix:
            return
        gvar.live_data_last_index = cur_ix

        close = df['close'].astype(float)
        os_line, aos_line = calc_rumi(close, N1, N2, N3)

        if len(os_line) < 2:
            return

        os_prev = os_line.iloc[-2]
        aos_prev = aos_line.iloc[-2]
        os_cur = os_line.iloc[-1]
        aos_cur = aos_line.iloc[-1]

        gold, death = _has_cross(os_prev, aos_prev, os_cur, aos_cur)

        price = _get_price(ContextInfo, STOCK_CODE, now_s)

        if gold:
            log_info('实盘 金叉 OS=%.4f AOS=%.4f → 买入' % (os_cur, aos_cur))
            execute_rumi_order(ContextInfo, 1, price)
        elif death:
            log_info('实盘 死叉 OS=%.4f AOS=%.4f → 卖出' % (os_cur, aos_cur))
            execute_rumi_order(ContextInfo, 0, price)
    except Exception as e:
        log_info('on_timer_rumi_live 异常: %s' % e)


def init_strategy_files():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_position = {}
        return
    path = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    if not os.path.exists(path):
        os.makedirs(path)
    gvar.position_file = os.path.join(path, 'position.json')
    gvar.tradelog_file = os.path.join(path, 'tradelog.txt')


def load_strategy_position():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO:
        gvar.strategy_position = {}
        return
    if hasattr(gvar, 'position_file') and gvar.position_file and os.path.exists(gvar.position_file):
        try:
            with open(gvar.position_file, 'r', encoding='utf-8') as f:
                gvar.strategy_position = json.load(f)
        except Exception:
            gvar.strategy_position = {}
    else:
        gvar.strategy_position = {}


def save_strategy_position():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO:
        return
    try:
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(gvar.strategy_position, f)
    except Exception:
        pass


def verify_and_update_position():
    if gvar.is_backtest:
        return
    try:
        pl = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []
        pdict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: p.m_nVolume for p in pl}
        for code in list(gvar.strategy_position.keys()):
            if code in pdict:
                gvar.strategy_position[code]['volume'] = pdict[code]
            else:
                del gvar.strategy_position[code]
        if STOCK_CODE in pdict and pdict[STOCK_CODE] > 0 and STOCK_CODE not in gvar.strategy_position:
            gvar.strategy_position[STOCK_CODE] = {'volume': pdict[STOCK_CODE]}
        save_strategy_position()
    except Exception:
        pass


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
        if not order_list:
            return
        stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
        for order in order_list:
            if order.m_strInsertDate + order.m_strInsertTime >= stg_time_str:
                continue
            if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
                gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
    except Exception:
        pass


def handle_pending_orders(ContextInfo):
    if gvar.is_backtest or not is_trading_time():
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
        if not order_list:
            return
        stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
        now_str = datetime.now().strftime('%H%M%S')
        for order in order_list:
            if order.m_strInsertDate + order.m_strInsertTime < stg_time_str:
                continue
            if order.m_strOrderSysID in gvar.canceling_order_id_list:
                continue
            if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
                interval = datetime.strptime(now_str, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
                if interval.total_seconds() > ORDER_TIMEOUT:
                    gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                    cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
    except Exception:
        pass


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or not gvar.canceling_order_id_list or not is_trading_time():
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
        if not order_list:
            return
        for order in order_list:
            if order.m_strOrderSysID not in gvar.canceling_order_id_list:
                continue
            if order.m_nOrderStatus not in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
                continue
            gvar.canceling_order_id_list.remove(order.m_strOrderSysID)
            rem = order.m_nVolumeTotalOriginal - order.m_nVolumeTraded
            if order.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
                rem = int(rem / 100) * 100
                if rem >= 100:
                    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                              PRTYPE_OPPOSITEBEST, -1, rem, STRATEGY_NAME, gvar.quick_trade,
                              STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S'), ContextInfo)
            else:
                rem = int(rem / 100) * 100
                if rem >= 100:
                    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                              PRTYPE_OPPOSITEBEST, -1, rem, STRATEGY_NAME, gvar.quick_trade,
                              STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S'), ContextInfo)
    except Exception:
        pass


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    if (dealInfo.m_strTradeDate + dealInfo.m_strTradeTime) < stg_time_str:
        return
    code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
    if code != STOCK_CODE:
        return
    direction = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    if direction == 'BUY':
        gvar.strategy_position[code]['volume'] += dealInfo.m_nVolume
    else:
        gvar.strategy_position[code]['volume'] -= dealInfo.m_nVolume
    if gvar.strategy_position[code]['volume'] <= 0:
        del gvar.strategy_position[code]
    save_strategy_position()


def is_trading_time():
    now = datetime.now().time()
    return (time(9, 30) <= now < time(11, 30)) or (time(13, 0) <= now < time(15, 0))


def log_info(message):
    print(message)
    if (not gvar.is_backtest) and (not BROKER_FORBIDS_FILE_IO) and hasattr(gvar, 'tradelog_file') and gvar.tradelog_file:
        try:
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write('[%s] %s\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), message))
        except Exception:
            pass
