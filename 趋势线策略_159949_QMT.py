#encoding:gbk
'''
趋势线理论策略 — 159949.SZ（创业板50ETF）
账号：162011872
支持回测和实盘

【趋势线理论核心】
1. 上升趋势线：连接两个或多个逐步抬高的显著低点（Swing Lows），价格回踩趋势线获得支撑时买入
2. 下降趋势线：连接两个或多个逐步降低的显著高点（Swing Highs），价格跌破下降趋势线时清仓卖出
3. 趋势线突破：价格有效突破下降趋势线，作为趋势转多的辅助信号
4. 趋势线跌破：价格有效跌破上升趋势线，作为止损/清仓信号

【本策略信号规则】
- 买入：收盘距上升线在 BUY_NEAR_LINE_PCT 内且多头日（可含平盘），或放量突破下降线
- 卖出：收盘低于上升线超过 SELL_BREAK_LINE_PCT，或跟踪止损
- 触点统计用 PIVOT_TOUCH_PCT，与买卖带宽分离
- 周期：日线

【可调参数（偏提高交易次数）】
- SWING_WINDOW / BREAKOUT_LOOKBACK：拐点密度与趋势线回看长度
- PIVOT_TOUCH_PCT：触点统计容差；BUY_NEAR_LINE_PCT：回踩带宽；SELL_BREAK_LINE_PCT：跌破卖出阈值
- TRS_STOP_PCT、BREAKOUT_VOL_RATIO、VOL_MA_PERIOD、BUY_ALLOW_FLAT
'''
import os
import json
import numpy as np
from datetime import datetime, time, timedelta

# =========== 参数配置 ===========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = '159949趋势线'
ORDER_TIMEOUT = 10

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]
BAR_PERIOD = '1d'

# 趋势线参数（提高交易次数：更小窗口、更宽触点、略短回看）
SWING_WINDOW = 3          # 显著高低点窗口（原 5 → 3，拐点更密）
PIVOT_TOUCH_PCT = 2.0     # 统计「触点」时允许的偏离（%，略宽易满足 MIN_TOUCHES）
BUY_NEAR_LINE_PCT = 2.2   # 回踩/反弹：收盘距上升线的 ±% 带宽（原约 1%）
SELL_BREAK_LINE_PCT = 0.55  # 跌破上升线：收盘低于线超过该 % 即卖（单独设，避免与买同宽难平仓）
MIN_TOUCHES = 2           # 趋势线最少触点数
BREAKOUT_LOOKBACK = 24    # 回看 K 数（原 30 → 24，趋势线更跟近期）
TRENDLINE_CONFIRM_BARS = 3  # 预留：连续确认根数

# 止损参数（略紧 → 止损更常触发 → 空仓后可再出现买点）
TRS_STOP_PCT = 3.2        # 跟踪止损比例（%）

# 突破时成交量确认（放宽 → 突破买更常触发）
BREAKOUT_VOL_RATIO = 1.12  # 突破时成交量 >= 均量 × 该倍数
VOL_MA_PERIOD = 10         # 成交量均线周期（原硬编码 20 → 10，均量更低、易「放量」）

# 买入日判定：True 时 收盘>=昨收 即可（含平盘），不要求严格阳线
BUY_ALLOW_FLAT = True

# 日志
LOG_SIGNAL = True
POSITION_CASH_PCT = 1.0

# =========== 全局变量 ===========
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
gvar.long_stop_trs = None
gvar.data_warned = False

# passorder 常量
OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11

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
    gvar.is_backtest = getattr(ContextInfo, 'do_back_test', False)
    gvar.last_bar_time = None
    gvar.long_stop_trs = None
    gvar.data_warned = False

    if gvar.is_backtest:
        log_info(
            '[趋势线策略] 回测 标的=%s 资金=%s SWING=%d 触点%%=%.1f 买带宽%%=%.1f 卖跌破%%=%.1f 止损%%=%.1f 放量x=%.2f volMa=%d 平盘买=%s'
            % (
                SYMBOL,
                ACCOUNT_MONEY,
                SWING_WINDOW,
                PIVOT_TOUCH_PCT,
                BUY_NEAR_LINE_PCT,
                SELL_BREAK_LINE_PCT,
                TRS_STOP_PCT,
                BREAKOUT_VOL_RATIO,
                VOL_MA_PERIOD,
                BUY_ALLOW_FLAT,
            )
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[趋势线策略] 实盘模式 标的=%s' % SYMBOL)
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_trendline', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


# ==================== 趋势线核心算法 ====================

def find_swing_lows(lows, window):
    '''寻找显著低点：该点低点比前后 window 根 K 的低点都低'''
    n = len(lows)
    indices = []
    for i in range(window, n - window):
        is_low = True
        for j in range(i - window, i + window + 1):
            if j == i:
                continue
            if lows[j] <= lows[i]:
                is_low = False
                break
        if is_low:
            indices.append(i)
    return indices


def find_swing_highs(highs, window):
    '''寻找显著高点：该点高点比前后 window 根 K 的高点都高'''
    n = len(highs)
    indices = []
    for i in range(window, n - window):
        is_high = True
        for j in range(i - window, i + window + 1):
            if j == i:
                continue
            if highs[j] >= highs[i]:
                is_high = False
                break
        if is_high:
            indices.append(i)
    return indices


def fit_trendline(indices, values, current_idx, lookback=None):
    '''
    用最近的 2+ 个点拟合趋势线（最小二乘线性回归）。
    返回 (slope, intercept) 使得 trendline_value = slope * idx + intercept
    如果点数不足 2 个，返回 None。
    '''
    if lookback and indices:
        indices = [i for i in indices if i >= current_idx - lookback]

    if len(indices) < 2:
        return None

    # 取最近的 2 个点（趋势线由最新两个点定义，多余点用于验证）
    pts = indices[-2:]
    x0, x1 = pts[0], pts[1]
    y0, y1 = values[x0], values[x1]

    if x1 == x0:
        return None

    slope = (y1 - y0) / (x1 - x0)
    intercept = y0 - slope * x0
    return (slope, intercept)


def trendline_value_at(slope, intercept, idx):
    '''计算趋势线在指定索引处的值'''
    return slope * idx + intercept


def count_touches(indices, values, slope, intercept, touch_pct, current_idx, lookback=None):
    '''统计趋势线被触及的次数（价格在 touch_pct% 范围内）'''
    if lookback is None:
        lookback = len(values)

    touch_count = 0
    touched_indices = []
    for i in indices:
        if i < current_idx - lookback or i > current_idx:
            continue
        tv = trendline_value_at(slope, intercept, i)
        if tv <= 0:
            continue
        dist_pct = abs(values[i] - tv) / tv * 100.0
        if dist_pct <= touch_pct:
            touch_count += 1
            touched_indices.append(i)
    return touch_count, touched_indices


def price_above_trendline(slope, intercept, price, idx):
    '''价格是否在趋势线之上'''
    tv = trendline_value_at(slope, intercept, idx)
    return price > tv


def price_distance_from_trendline_pct(slope, intercept, price, idx):
    '''价格偏离趋势线的百分比（正值=在上方，负值=在下方）'''
    tv = trendline_value_at(slope, intercept, idx)
    if tv <= 0:
        return 0.0
    return (price - tv) / tv * 100.0


def analyze_trendlines(df):
    '''
    分析当前趋势线状态。
    返回 dict:
      - uptrend: (slope, intercept) 或 None
      - downtrend: (slope, intercept) 或 None
      - up_touches: 上升线触点数
      - down_touches: 下降线触点数
      - up_dist_pct: 当前价与上升线的距离（%）
      - down_dist_pct: 当前价与下降线的距离（%）
    '''
    n = len(df)
    if n < SWING_WINDOW * 2 + 5:
        return None

    lows = df['low'].values.astype(float)
    highs = df['high'].values.astype(float)
    closes = df['close'].values.astype(float)

    # 找显著高低点
    swing_low_idx = find_swing_lows(lows, SWING_WINDOW)
    swing_high_idx = find_swing_highs(highs, SWING_WINDOW)

    current_idx = n - 1
    curr_close = closes[-1]

    # 上升线（用低点拟合）
    up_line = fit_trendline(swing_low_idx, lows, current_idx, lookback=BREAKOUT_LOOKBACK)
    up_touches = 0
    up_dist = 0.0
    if up_line is not None:
        slope, intercept = up_line
        # 上升趋势线要求斜率 > 0
        if slope > 0:
            up_touches, _ = count_touches(swing_low_idx, lows, slope, intercept, PIVOT_TOUCH_PCT, current_idx, BREAKOUT_LOOKBACK)
            if up_touches < MIN_TOUCHES:
                up_line = None
            else:
                up_dist = price_distance_from_trendline_pct(slope, intercept, curr_close, current_idx)
        else:
            up_line = None

    # 下降线（用高点拟合）
    down_line = fit_trendline(swing_high_idx, highs, current_idx, lookback=BREAKOUT_LOOKBACK)
    down_touches = 0
    down_dist = 0.0
    if down_line is not None:
        slope, intercept = down_line
        # 下降趋势线要求斜率 < 0
        if slope < 0:
            down_touches, _ = count_touches(swing_high_idx, highs, slope, intercept, PIVOT_TOUCH_PCT, current_idx, BREAKOUT_LOOKBACK)
            if down_touches < MIN_TOUCHES:
                down_line = None
            else:
                down_dist = price_distance_from_trendline_pct(slope, intercept, curr_close, current_idx)
        else:
            down_line = None

    return {
        'uptrend': up_line,
        'downtrend': down_line,
        'up_touches': up_touches,
        'down_touches': down_touches,
        'up_dist_pct': up_dist,
        'down_dist_pct': down_dist,
        'swing_lows': swing_low_idx,
        'swing_highs': swing_high_idx,
    }


# ==================== 交易逻辑 ====================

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
            return str(ix)[:14]
        except Exception:
            return None


def _bar_end_time_str(ContextInfo):
    if not gvar.is_backtest:
        try:
            now_s = datetime.now().strftime('%Y%m%d%H%M%S')
            data = ContextInfo.get_market_data_ex(
                fields=['close'], stock_code=CODE_LIST, period=BAR_PERIOD,
                end_time=now_s, count=3, dividend_type='none',
                fill_data=True, subscribe=True,
            )
            df = _pick_stock_df(data)
            if df is not None and len(df) >= 1:
                return _bar_index_to_dt_str(df.index[-1])
        except Exception as e:
            if not gvar.data_warned:
                gvar.data_warned = True
                log_info('实盘取最后一根K时间失败，回退 barpos: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d')
    except Exception:
        return None


def _fetch_ohlcv(ContextInfo, end_time_str, count):
    div_type = 'none' if not gvar.is_backtest else 'back'
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close', 'volume'],
            stock_code=CODE_LIST,
            period=BAR_PERIOD,
            end_time=end_time_str,
            count=count,
            dividend_type=div_type,
            fill_data=True,
            subscribe=not gvar.is_backtest,
        )
    except Exception as e:
        log_info('get_market_data_ex: %s' % e)
        return None
    df = _pick_stock_df(data)
    if df is None:
        return None
    return _sort_df_time_asc(df)


def _passorder_price_type_px(ref_close_px):
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _position_volume():
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        sym_u = SYMBOL.upper()
        for p in position_list or []:
            c = getattr(p, 'm_strInstrumentID', '') or ''
            ex = getattr(p, 'm_strExchangeID', '') or ''
            code_u = ('%s.%s' % (c, ex)).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            if code_u == sym_u:
                return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _try_buy(ContextInfo, px):
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return
    if px_f <= 0:
        return

    if gvar.is_backtest:
        try:
            account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
            available = float(getattr(account, 'm_dAvailable', 0) or 0)
        except Exception:
            available = float(ACCOUNT_MONEY)
        cash = 0.999 * available * float(POSITION_CASH_PCT)
    else:
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        available = float(getattr(account, 'm_dAvailable', 0) or 0)
        if ACCOUNT_MODE.upper() == 'MONEY':
            cash = 0.999 * min(available, float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT))
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)

    if cash <= 0:
        return
    volume = int(cash / px_f / 100) * 100
    if volume < 100:
        log_info('买入跳过：资金不足 100 股，cash=%.2f px=%.4f' % (cash, px_f))
        return

    prt, prx = _passorder_price_type_px(px_f)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    log_info('趋势线买入: 价=%.4f 量=%d' % (px_f, volume))


def _sell_all(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    prt, prx = _passorder_price_type_px(ref_close_px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    log_info('趋势线卖出: 原因=%s 量=%d' % (reason, volume))


def _run_trendline_strategy(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return

    # 需要足够 K 线数据
    need = BREAKOUT_LOOKBACK + SWING_WINDOW * 2 + TRENDLINE_CONFIRM_BARS + 10
    df = _fetch_ohlcv(ContextInfo, dt_str, max(need, 100))
    if df is None or len(df) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            got = len(df) if df is not None else 0
            log_info('数据不足: need=%d got=%d' % (need, got))
        return

    gvar.last_bar_time = dt_str

    # 分析趋势线
    ta = analyze_trendlines(df)
    if ta is None:
        return

    closes = df['close'].values.astype(float)
    lows = df['low'].values.astype(float)
    volumes = df['vol'].values if 'vol' in df.columns else df['volume'].values.astype(float)

    curr_close = closes[-1]
    curr_low = lows[-1]
    prev_close = closes[-2]
    curr_vol = float(volumes[-1])

    # 成交量均线
    vma_n = min(VOL_MA_PERIOD, len(volumes))
    vol_ma = float(np.mean(volumes[-vma_n:])) if vma_n >= 1 else curr_vol
    vol_surge = curr_vol >= vol_ma * BREAKOUT_VOL_RATIO

    # 多头日：严格阳 或 允许平盘（收盘>=昨收）
    if BUY_ALLOW_FLAT:
        is_bullish = curr_close >= prev_close
    else:
        is_bullish = curr_close > prev_close

    pos_vol = _position_volume()

    up_line = ta['uptrend']
    down_line = ta['downtrend']
    up_dist = ta['up_dist_pct']
    down_dist = ta['down_dist_pct']
    up_touches = ta['up_touches']
    down_touches = ta['down_touches']

    if LOG_SIGNAL:
        line_info = 'up_line=%s(触碰%d次 距线%.2f%%) down_line=%s(触碰%d次 距线%.2f%%)' % (
            'YES' if up_line else 'NO', up_touches, up_dist,
            'YES' if down_line else 'NO', down_touches, down_dist,
        )
        log_info('[%s] C=%.4f L=%.4f 阳线=%s 放量=%s %s' % (dt_str, curr_close, curr_low, is_bullish, vol_surge, line_info))

    # ---- 买入逻辑 ----
    if pos_vol <= 0:
        buy_signal = False
        buy_reason = ''

        # 条件 1：回踩上升趋势线 + 收阳
        # 价格离上升线很近（在阈值内），且收阳
        if up_line is not None and up_dist <= BUY_NEAR_LINE_PCT and up_dist >= -BUY_NEAR_LINE_PCT and is_bullish:
            buy_signal = True
            buy_reason = '回踩上升线多头日(距线%.2f%%)' % up_dist

        # 条件 2：放量突破下降趋势线
        if down_line is not None and price_above_trendline(down_line[0], down_line[1], curr_close, len(df) - 1) and vol_surge:
            # 确认之前在下
            prev_below = not price_above_trendline(down_line[0], down_line[1], prev_close, len(df) - 2)
            if prev_below:
                buy_signal = True
                buy_reason = '放量突破下降线(vol_ratio=%.1f)' % (curr_vol / vol_ma if vol_ma > 0 else 0)

        # 条件 3：价格从上升线附近反弹（前一根在下方，当前在上方且在阈值附近）
        if up_line is not None and is_bullish and -BUY_NEAR_LINE_PCT * 2 <= up_dist <= BUY_NEAR_LINE_PCT:
            prev_dist = price_distance_from_trendline_pct(up_line[0], up_line[1], prev_close, len(df) - 2)
            if prev_dist < up_dist and prev_dist <= 0:
                buy_signal = True
                buy_reason = '从上升线反弹(前距%.2f%% 现距%.2f%%)' % (prev_dist, up_dist)

        if buy_signal:
            log_info('>>> 买入信号: %s' % buy_reason)
            _try_buy(ContextInfo, curr_close)
            # 初始化跟踪止损
            if _position_volume() > 0:
                gvar.long_stop_trs = curr_close * (1.0 - TRS_STOP_PCT / 100.0)
                log_info('初始化跟踪止损=%.4f (跌幅%.1f%%)' % (gvar.long_stop_trs, TRS_STOP_PCT))

    # ---- 持仓管理 ----
    if pos_vol > 0:
        # 跟踪止损
        new_anchor = curr_close * (1.0 - TRS_STOP_PCT / 100.0)
        if gvar.long_stop_trs is None:
            gvar.long_stop_trs = new_anchor
        else:
            gvar.long_stop_trs = max(gvar.long_stop_trs, new_anchor)

        sell_signal = False
        sell_reason = ''

        # 条件 1：有效跌破上升趋势线
        if up_line is not None and up_dist < -SELL_BREAK_LINE_PCT:
            sell_signal = True
            sell_reason = '跌破上升线(距线%.2f%%)' % up_dist

        # 条件 2：跟踪止损触发
        if curr_low <= gvar.long_stop_trs:
            sell_signal = True
            sell_reason = '跟踪止损(L=%.4f stop=%.4f)' % (curr_low, gvar.long_stop_trs)

        if sell_signal:
            log_info('>>> 卖出信号: %s' % sell_reason)
            _sell_all(ContextInfo, pos_vol, sell_reason, curr_close)
            gvar.long_stop_trs = None

    # 清仓后重置止损
    if _position_volume() <= 0:
        gvar.long_stop_trs = None


# ==================== 入口 ====================

def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_trendline_strategy(ContextInfo)


def on_timer_trendline(ContextInfo):
    if gvar.is_backtest:
        return
    _run_trendline_strategy(ContextInfo)


# ==================== 辅助功能 ====================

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
                gvar.strategy_position[SYMBOL] = {'volume': int(p.m_nVolume)}
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {}
    for p in position_list or []:
        ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        code = '%s.%s' % (p.m_strInstrumentID, ex)
        position_dict[code] = p.m_nVolume
    sym_vol = 0
    for c, v in position_dict.items():
        if c.upper() == SYMBOL.upper():
            sym_vol = int(v)
            break
    for ck in list((gvar.strategy_position or {}).keys()):
        ku = str(ck).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if ku != SYMBOL.upper():
            continue
        v_old = int(gvar.strategy_position.get(ck, {}).get('volume', 0) or 0)
        if sym_vol <= 0:
            del gvar.strategy_position[ck]
        elif sym_vol != v_old:
            gvar.strategy_position[ck]['volume'] = sym_vol
    save_strategy_position()


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER')
    if not order_list:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    for order in order_list:
        try:
            ot = order.m_strInsertDate + order.m_strInsertTime
            if ot >= stg:
                continue
            if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
                log_info('撤销历史委托: %s' % order.m_strOrderSysID)
        except Exception:
            pass


def is_trading_time():
    now_time = datetime.now().time()
    return (time(9, 30) <= now_time < time(11, 30)) or (time(13, 0) <= now_time < time(15, 0))


def handle_pending_orders(ContextInfo):
    if gvar.is_backtest or not is_trading_time():
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER')
    if not order_list:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    now_ts = datetime.now().strftime('%H%M%S')
    for order in order_list:
        try:
            ot = order.m_strInsertDate + order.m_strInsertTime
            if ot < stg or order.m_strOrderSysID in gvar.canceling_order_id_list:
                continue
            if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
                interval = datetime.strptime(now_ts, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
                if interval.total_seconds() > ORDER_TIMEOUT:
                    gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                    cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
        except Exception:
            pass


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or not gvar.canceling_order_id_list:
        return
    if not is_trading_time():
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER')
    if not order_list:
        return
    for order in order_list:
        try:
            oid = order.m_strOrderSysID
            if oid not in gvar.canceling_order_id_list:
                continue
            if order.m_nOrderStatus in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
                gvar.canceling_order_id_list.remove(oid)
        except Exception:
            pass


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    try:
        if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
            return
        stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
        if dealInfo.m_strTradeDate + dealInfo.m_strTradeTime < stg:
            return
        code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        d = 'BUY' if dealInfo.m_nOffsetFlag == 48 else 'SELL'
        update_strategy_position(code, d, dealInfo.m_nVolume)
    except Exception:
        pass


def update_strategy_position(code, direction, volume):
    norm = str(code).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    if norm != SYMBOL.upper():
        return
    key = SYMBOL
    if key not in gvar.strategy_position:
        gvar.strategy_position[key] = {'volume': 0}
    st = gvar.strategy_position[key]
    v = int(st.get('volume', 0) or 0)
    vol = int(volume)
    if direction.upper() == 'BUY':
        st['volume'] = v + vol
    else:
        st['volume'] = max(0, v - vol)
    if st['volume'] <= 0:
        del gvar.strategy_position[key]
    else:
        gvar.strategy_position[key] = st
    save_strategy_position()
