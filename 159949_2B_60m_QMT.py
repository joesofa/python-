#encoding:gbk
'''
159949 创业板50ETF — 维克多·斯波朗迪 2B 法则（假突破反转）60 分钟版，QMT 回测+实盘

形态要点（与《专业投机原理》/道氏 123 相关叙述一致的可程序化版本）：
- 顶部 2B：上升趋势参考下，前区摆动高 H1 = 近 SWING 根内（不含末 CONFIRM 根）的最高价；
  末 CONFIRM 根内出现 high > H1*(1+eps) 的假突破，且当前根收盘跌破 H1 → 视为反转空信号。
- 底部 2B：下降趋势参考下，前区摆动低 L1 = 同期最低价；末 CONFIRM 根内 low < L1*(1-eps)，
  且当前根收盘站上 L1 → 反转多信号。
- 「两次突破」须在末 CONFIRM 根内完成（默认 3 根 60m K），超时不在本根判信号。

默认 ETF 仅做多：底部 2B 买入；顶部 2B 仅平多（不开融券裸空）。若 ALLOW_OPEN_SHORT=True 且账户支持，顶部 2B 可开空（需自测柜台）。

回测：主图选「60 分钟」，与 BAR_PERIOD=60m 一致；限价用当根收盘价。
实盘：handlebar 不交易，on_timer 按最后一根 60m 索引去重执行。

资金：全仓进出。仅「策略运行期内第一次」开多时，买入资金上限 = min(可用, ACCOUNT_MONEY×POSITION_CASH_PCT)；
此后每次再开多均按当前可用资金全仓（不再按初始资金封顶）；卖出始终为可卖持仓全仓。
'''
import os
import json
import numpy as np
import pandas as pd
from datetime import datetime, timedelta

# =========== 参数 ==========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0
POSITION_CASH_PCT = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = '159949_2B_60m'

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]
BAR_PERIOD = '60m'
SCRIPT_VERSION = '2B-60m-v1'

# 2B 结构
SWING_LOOKBACK = 25   # H1/L1 取自 high/low 窗口 [ -SWING , -CONFIRM ) 的极值
CONFIRM_BARS = 3      # 假突破与反向收回须在此根数内完成（含当前收线根）
BREAKOUT_REL_EPS = 0.001  # 突破 H1 或跌破 L1 的相对幅度

# 趋势过滤（弱化震荡假信号）
TREND_MA_FAST = 5
TREND_MA_SLOW = 20
USE_TREND_FILTER = True

# 仅做多：顶部 2B 只平仓；False 且柜台支持时顶部 2B 可 passorder 卖开（多数 ETF 不可用）
LONG_ONLY_ETF = True
ALLOW_OPEN_SHORT = False

# 简单保护：开仓后按收盘价回撤超过此比例则市价类平多（可选）
USE_TRAILING_STOP_PCT = False
TRAILING_STOP_PCT = 0.04

LOG_SIGNAL = True

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11


class GlobalVariable(object):
    pass


gvar = GlobalVariable()
gvar.is_backtest = True
gvar.last_bar_time = None
gvar.quick_trade = 0
gvar.strategy_position = {}
gvar.strategy_folder = None
gvar.position_file = None
gvar.tradelog_file = None
gvar.canceling_order_id_list = []
gvar.entry_close = None  # 最近一次开多价（用于可选止损）
gvar.first_entry_done = False  # True 后不再用 ACCOUNT_MONEY 封顶，改全仓可用


def log_info(msg):
    print(msg)
    if (not gvar.is_backtest) and (not BROKER_FORBIDS_FILE_IO) and gvar.tradelog_file:
        try:
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write('[%s] %s\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg))
        except Exception:
            pass


def _pick_stock_df(data):
    if not data:
        return None
    if SYMBOL in data:
        return data[SYMBOL]
    sym_u = SYMBOL.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    for k, v in data.items():
        if k is None or v is None:
            continue
        ku = str(k).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if ku == sym_u:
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


def _fetch_ohlcv(ContextInfo, end_time_str, div_type, count):
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close', 'volume'],
            stock_code=CODE_LIST,
            period=BAR_PERIOD,
            end_time=end_time_str,
            count=count,
            dividend_type=div_type if div_type else 'none',
            fill_data=True,
            subscribe=True,
        )
    except Exception as e:
        log_info('get_market_data_ex: %s' % e)
        return None
    df = _pick_stock_df(data)
    return _sort_df_time_asc(df)


def _bar_end_time_str(ContextInfo):
    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    if not gvar.is_backtest:
        try:
            now_s = datetime.now().strftime('%Y%m%d%H%M%S')
            df_q = _fetch_ohlcv(ContextInfo, now_s, div_type, 8)
            if df_q is not None and len(df_q) >= 1:
                ix = df_q.index[-1]
                if hasattr(ix, 'strftime'):
                    return ix.strftime('%Y%m%d%H%M%S')
                s = str(ix).replace('-', '').replace(' ', '').replace(':', '')
                return s[:14] if len(s) >= 14 else None
        except Exception:
            pass
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _ma(arr, n):
    if len(arr) < n:
        return np.full(len(arr), np.nan)
    x = pd.Series(arr).rolling(n, min_periods=n).mean().values
    return x


def detect_2b(close, high, low):
    '''
    在已收线的 OHLC 序列末端判定本根是否形成 2B。
    返回 (side, ref_level, detail_str)
    side: 'long' | 'short' | None
    ref_level: H1 或 L1（用于日志/止损参考）
    '''
    n = len(close)
    need = SWING_LOOKBACK + CONFIRM_BARS + max(TREND_MA_SLOW, 5) + 2
    if n < need:
        return None, None, '数据不足'

    hi = np.asarray(high, dtype=float)
    lo = np.asarray(low, dtype=float)
    cl = np.asarray(close, dtype=float)

    # H1：不含最后 CONFIRM_BARS 根的前段最高价
    left = n - SWING_LOOKBACK
    mid = n - CONFIRM_BARS
    if left < 0 or mid <= left:
        return None, None, '窗口非法'
    h1 = float(np.max(hi[left:mid]))
    l1 = float(np.min(lo[left:mid]))

    seg_hi = hi[mid:n]
    seg_lo = lo[mid:n]
    c_last = float(cl[-1])

    uptrend = True
    downtrend = True
    if USE_TREND_FILTER:
        mf = _ma(cl, TREND_MA_FAST)
        ms = _ma(cl, TREND_MA_SLOW)
        if not (np.isfinite(mf[-1]) and np.isfinite(ms[-1])):
            uptrend = downtrend = False
        else:
            uptrend = bool(mf[-1] >= ms[-1] and cl[-1] >= ms[-1] * 0.999)
            downtrend = bool(mf[-1] <= ms[-1] and cl[-1] <= ms[-1] * 1.001)

    # 顶部 2B：先破高再收回 H1 以下
    pierce_high = float(np.max(seg_hi)) > h1 * (1.0 + BREAKOUT_REL_EPS)
    fail_high = c_last < h1
    first_hi_idx = None
    for j in range(mid, n):
        if hi[j] > h1 * (1.0 + BREAKOUT_REL_EPS):
            first_hi_idx = j
            break
    top_ok = (
        uptrend
        and pierce_high
        and fail_high
        and first_hi_idx is not None
        and (n - 1 - first_hi_idx) < CONFIRM_BARS
    )

    # 底部 2B：先破低再收回 L1 以上
    pierce_low = float(np.min(seg_lo)) < l1 * (1.0 - BREAKOUT_REL_EPS)
    fail_low = c_last > l1
    first_lo_idx = None
    for j in range(mid, n):
        if lo[j] < l1 * (1.0 - BREAKOUT_REL_EPS):
            first_lo_idx = j
            break
    bot_ok = (
        downtrend
        and pierce_low
        and fail_low
        and first_lo_idx is not None
        and (n - 1 - first_lo_idx) < CONFIRM_BARS
    )

    if top_ok and not bot_ok:
        return 'short', h1, 'Top2B H1=%.4f pierce max=%.4f close=%.4f' % (h1, float(np.max(seg_hi)), c_last)
    if bot_ok and not top_ok:
        return 'long', l1, 'Bot2B L1=%.4f pierce min=%.4f close=%.4f' % (l1, float(np.min(seg_lo)), c_last)
    if top_ok and bot_ok:
        # 罕见同时满足时，按离参考位距离取舍
        if (c_last - l1) / max(l1, 1e-6) < (h1 - c_last) / max(h1, 1e-6):
            return 'long', l1, 'Bot2B(优先) ' + str(l1)
        return 'short', h1, 'Top2B(优先) ' + str(h1)
    return None, None, '无2B'


def _norm_symbol(code, ex):
    exu = str(ex).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    return ('%s.%s' % (code, exu)).upper()


def _position_volume():
    try:
        sym_u = SYMBOL.upper()
        for p in get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []:
            c = getattr(p, 'm_strInstrumentID', '') or ''
            ex = getattr(p, 'm_strExchangeID', '') or ''
            if _norm_symbol(c, ex) == sym_u:
                return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _passorder_price_type_px(ref_close_px):
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _try_buy(ContextInfo, px, dt_str):
    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    available = float(getattr(account, 'm_dAvailable', 0) or 0)
    px_f = float(px)
    if px_f <= 0:
        return
    if ACCOUNT_MODE.upper() == 'MONEY':
        if not getattr(gvar, 'first_entry_done', False):
            cap0 = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
            cash = 0.999 * min(available, cap0)
        else:
            cash = 0.999 * available
    else:
        bal = float(getattr(account, 'm_dBalance', 0) or 0)
        base = 0.999 * bal * min(abs(float(ACCOUNT_RATIO)), 1.0) * float(POSITION_CASH_PCT)
        if not getattr(gvar, 'first_entry_done', False):
            cap0 = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
            cash = min(base, cap0)
        else:
            cash = base
    vol = int(cash / px_f / 100) * 100
    if vol < 100:
        log_info('[%s] 买入跳过：资金不足一手' % SCRIPT_VERSION)
        return
    prt, prx = _passorder_price_type_px(px_f)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    log_info(
        '[%s] %s 2B做多 全仓买入 vol=%d px=%.4f 首次封顶=%s'
        % (SCRIPT_VERSION, dt_str, vol, px_f, '否' if gvar.first_entry_done else '是(ACCOUNT_MONEY)')
    )
    gvar.entry_close = px_f
    gvar.first_entry_done = True


def _sell_all(ContextInfo, vol, reason, ref_px):
    if vol < 100:
        return
    prt, prx = _passorder_price_type_px(ref_px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    log_info('[%s] 卖出 vol=%d 原因=%s' % (SCRIPT_VERSION, vol, reason))
    gvar.entry_close = None


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.entry_close = None
    gvar.first_entry_done = False
    gvar.strategy_position = {}
    if gvar.is_backtest:
        log_info('[%s] 回测 159949 2B 60m LONG_ONLY=%s' % (SCRIPT_VERSION, LONG_ONLY_ETF))
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[%s] 实盘 159949 2B 60m' % SCRIPT_VERSION)
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_2b_60m', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


def init_strategy_files():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        return
    gvar.strategy_folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    os.makedirs(gvar.strategy_folder, exist_ok=True)
    gvar.position_file = os.path.join(gvar.strategy_folder, 'position.json')
    gvar.tradelog_file = os.path.join(gvar.strategy_folder, 'tradelog.txt')


def load_strategy_position():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO or not gvar.position_file:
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
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO or not gvar.position_file:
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
            code = p.m_strInstrumentID + '.' + p.m_strExchangeID
            if code == SYMBOL and p.m_nVolume > 0:
                gvar.strategy_position[SYMBOL] = {'volume': int(p.m_nVolume), 'buy_cost': 0.0}
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    for p in position_list or []:
        code = p.m_strInstrumentID + '.' + p.m_strExchangeID
        if code == SYMBOL and p.m_nVolume > 0:
            gvar.strategy_position[SYMBOL] = {'volume': int(p.m_nVolume), 'buy_cost': 0.0}
    save_strategy_position()


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    stg = (datetime.now() - timedelta(seconds=10)).strftime('%Y%m%d%H%M%S')
    for order in order_list:
        t = order.m_strInsertDate + order.m_strInsertTime
        if t >= stg:
            continue
        if order.m_nOrderStatus in [49, 50, 55]:
            try:
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
            except Exception:
                pass


def handle_pending_orders(ContextInfo):
    pass


def handle_canceling_orders(ContextInfo):
    pass


def _run_once_2b(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return

    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    need = SWING_LOOKBACK + CONFIRM_BARS + TREND_MA_SLOW + 30
    df = _fetch_ohlcv(ContextInfo, dt_str, div_type, max(need, 200))
    if df is None or len(df) < need:
        log_info('[%s] 数据不足 need=%d got=%s' % (SCRIPT_VERSION, need, len(df) if df is not None else 0))
        return
    gvar.last_bar_time = dt_str

    cl = df['close'].values
    hi = df['high'].values
    lo = df['low'].values
    close_px = float(cl[-1])

    side, ref, detail = detect_2b(cl, hi, lo)
    if LOG_SIGNAL:
        log_info('[%s] %s close=%.4f 2B=%s ref=%s %s' % (SCRIPT_VERSION, dt_str, close_px, side or '-', ref if ref else '-', detail))

    pos = _position_volume()

    if USE_TRAILING_STOP_PCT and pos >= 100 and gvar.entry_close and gvar.entry_close > 0:
        if close_px <= gvar.entry_close * (1.0 - TRAILING_STOP_PCT):
            _sell_all(ContextInfo, pos, '回撤止损%.1f%%' % (TRAILING_STOP_PCT * 100), close_px)
            pos = 0

    if side == 'long':
        if pos < 100:
            _try_buy(ContextInfo, close_px, dt_str)
    elif side == 'short':
        if pos >= 100:
            _sell_all(ContextInfo, pos, 'Top2B平多', close_px)
        elif ALLOW_OPEN_SHORT and (not LONG_ONLY_ETF):
            log_info('[%s] 卖开信号：请确认账户支持融券后再启用' % SCRIPT_VERSION)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_2b(ContextInfo)


def on_timer_2b_60m(ContextInfo):
    if gvar.is_backtest:
        return
    _run_once_2b(ContextInfo)


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return
    code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
    if code != SYMBOL:
        return
    direction = dealInfo.m_nOffsetFlag == 48
    vol = int(dealInfo.m_nVolume)
    px = float(dealInfo.m_dPrice or 0)
    if BROKER_FORBIDS_FILE_IO:
        verify_and_update_position()
    else:
        if code not in gvar.strategy_position:
            gvar.strategy_position[code] = {'volume': 0, 'buy_cost': 0.0}
        st = gvar.strategy_position[code]
        if direction:
            st['volume'] = int(st.get('volume', 0)) + vol
            st['buy_cost'] = float(st.get('buy_cost', 0)) + px * vol
        else:
            v0 = int(st.get('volume', 0))
            sold = min(v0, vol)
            c0 = float(st.get('buy_cost', 0))
            if v0 > 0 and c0 > 0:
                st['buy_cost'] = c0 * (v0 - sold) / float(v0)
            st['volume'] = v0 - sold
            if st['volume'] <= 0:
                del gvar.strategy_position[code]
        save_strategy_position()
    log_info('成交 %s %s @%.4f x%d' % (code, '买' if direction else '卖', px, vol))
