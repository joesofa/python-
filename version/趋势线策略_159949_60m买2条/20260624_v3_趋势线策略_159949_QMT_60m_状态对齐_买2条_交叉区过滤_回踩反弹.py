#encoding:gbk
'''
趋势线理论策略(60分钟高频版) — 159949.SZ（创业板50ETF）
账号：162011872
支持回测和实盘

【60分钟高频版特点】
- 相比日线版，交易频率提高 3-5 倍，捕捉更多短线趋势机会
- 趋势线窗口更小，反应更灵敏
- 止损更紧，控制单笔回撤
- 适合日内及隔日短线交易

【趋势线理论核心】
1. 上升趋势线：连接两个或多个逐步抬高的显著低点（Swing Lows）；回踩/反弹类买入依赖该线
2. 下降趋势线：连接两个或多个逐步降低的显著高点（Swing Highs），价格跌破下降趋势线时清仓卖出
3. 趋势线突破：价格有效突破下降趋势线，作为趋势转多的辅助信号
4. 趋势线跌破：价格有效跌破上升趋势线，作为止损/清仓信号

【本策略信号规则】
- 买入信号1：放量突破下降趋势线（上一根收盘在下降线下方，本根放量且收盘至线上方）；若已存在有效上升线且价格距线 < UPTREND_MIN_DIST_PCT，跳过（趋势线交叉区过滤）。
- 买入信号2：放量站上上升趋势线（上一根收盘在上升线下方，本根放量且收盘至线上方）；趋势恢复重入，不受交叉区过滤约束。
- 买入信号3：回踩上升趋势线 + 收阳（收盘距上升线在 ±TRENDLINE_TOUCH_PCT 内且本根收阳）；不受交叉区过滤约束。
- 买入信号4：上升线附近反弹（前一根在上升线下方，本根收阳且距线更近，带宽 ±2×TRENDLINE_TOUCH_PCT）；不受交叉区过滤约束。
- 卖出：价格有效跌破上升趋势线（收盘价低于趋势线 > TRENDLINE_TOUCH_PCT%），或跟踪止损触发
- 趋势线有效期：需要至少 2 个有效触点才认为趋势线成立
- 周期：60分钟

（由 趋势线策略_159949_QMT_60m_状态对齐_买2条_交叉区过滤.py 另存，恢复回踩收阳及反弹类买入。）

【启动状态对齐（仅实盘 init）】
- 启动时读取 JSON 中的 target_volume（股数，会自动向下取整到 100 的整数倍），与当前账户可用持仓对比。
- 实盘少于目标则按差额下买委托（不超过资金与 ACCOUNT_MONEY 上限）；多于目标则卖出 min(差额, 可用持仓)。
- 文件路径：优先 TARGET_POSITION_FILE；若为空且未禁止本地 IO，则使用 STRATEGY_PATH/STRATEGY_NAME/target_position.json。
- 若 BROKER_FORBIDS_FILE_IO=True，必须将 TARGET_POSITION_FILE 设为可读绝对路径，否则跳过对齐。
- 示例 JSON：{"target_volume": 5000}

【60分钟参数说明】
- SWING_WINDOW=3: 较小的窗口捕捉更灵敏的短线高低点
- TRENDLINE_TOUCH_PCT=0.8:  tighter阈值，分钟级震荡幅度较小
- BREAKOUT_LOOKBACK: 趋势线拟合起始回看根数；过小则自动扩展摆动点窗口，并与 MIN_TOUCHES 按窗口内摆动点数量取 min，避免出现「无下降线、无买入」的假死
- TRS_STOP_PCT=3.0: 更紧的跟踪止损，控制单笔回撤
- BREAKOUT_VOL_RATIO=1.3: 稍低的放量要求，增加交易机会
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
# True=券商禁止本地文件 IO；状态对齐须配置 TARGET_POSITION_FILE 为可读绝对路径
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = '159949趋势线60m破降线'
ORDER_TIMEOUT = 10

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]
BAR_PERIOD = '60m'

# 趋势线参数（60分钟版 - 更灵敏）
SWING_WINDOW = 5            # 识别显著高低点的左右窗口（缩小，更灵敏）
TRENDLINE_TOUCH_PCT = 1 # 价格与趋势线距离阈值（%）（更紧，0.8%）
MIN_TOUCHES = 3          # 趋势线最少触点数
BREAKOUT_LOOKBACK = 40    # 拟合趋势线起始回看根数；窗口内不足 2 个摆动点时会自动向后扩展，避免小 LOOKBACK 无下降线/无信号
TRENDLINE_CONFIRM_BARS = 2  # 跌破/突破趋势线需连续 N 根 K 线确认（减少，更快响应）

# 止损参数（60分钟版 - 更紧）
TRS_STOP_PCT = 3.0        # 跟踪止损比例（%）（从5%降到3%）

# 突破时成交量确认（60分钟版 - 稍低要求）
BREAKOUT_VOL_RATIO = 1.3  # 突破时成交量需 >= 均量的倍数（从1.5降到1.3）
VOL_MA_PERIOD = 10        # 成交量均线周期（从20降到10）

# 趋势线交叉区过滤：买入时若已存在有效上升线且价格距线 < 此阈值，跳过（避免刚买入就触发跌破止损）
UPTREND_MIN_DIST_PCT = 1.5  # 收盘价距上升线至少 1.5%，否则视为信号冲突

# 日志：已不再逐根打印行情；仅开仓/平仓/成交回报等简短行（本开关保留兼容，当前未使用）
LOG_SIGNAL = False
POSITION_CASH_PCT = 1.0
# 回测：与「买2条._513」一致，ORDER_TYPE_MONEY；金额=回测账户可用×0.999×POSITION_CASH_PCT（复利满仓）。
# ACCOUNT_MODE=非 MONEY 时用 m_dBalance×ACCOUNT_RATIO；保证金比例非 0 仍压缩可用。

# ---------- 启动状态对齐（实盘 init 一次）----------
ENABLE_STATE_ALIGN = True
# 目标仓位 JSON。留空则：未禁止 IO 时使用 STRATEGY_PATH/STRATEGY_NAME/target_position.json；禁止 IO 时必须填绝对路径。
TARGET_POSITION_FILE = r''
ALIGN_LOG_TAG = '[状态对齐]'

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
gvar.last_order_reason = ''  # 供成交回报一行展示（开仓/平仓理由简写）

# passorder 常量
OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
ORDER_TYPE_MONEY = 1102  # 按金额（元）委托买入；回测用于避免股数单被柜台可用截断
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
        log_info('[趋势线60m高频版] 回测模式 标的=%s 资金=%s 窗口=%d 触及阈值=%.1f%% 止损=%.1f%% 放量=%.1fx'
                 % (SYMBOL, ACCOUNT_MONEY, SWING_WINDOW, TRENDLINE_TOUCH_PCT, TRS_STOP_PCT, BREAKOUT_VOL_RATIO))
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, '60m', '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[趋势线60m高频版] 实盘模式 标的=%s' % SYMBOL)
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        align_position_on_startup(ContextInfo)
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
    用摆动点拟合趋势线：取窗口内最后两个点定斜率/截距。
    若 lookback 窗口内不足 2 个摆动点，则逐步扩大回看直至够 2 点或超出历史（避免 BREAKOUT_LOOKBACK 较小时永远没有下降线）。
    成功返回 (slope, intercept, eff_lookback)；eff_lookback 供触点统计与 MIN_TOUCHES 判定使用。
    失败返回 None。
    '''
    if not indices:
        return None
    raw = sorted(set(indices))
    if lookback is not None:
        eff = max(1, int(lookback))
        flt = [i for i in raw if current_idx - eff <= i <= current_idx]
        while len(flt) < 2 and eff < current_idx:
            eff += max(12, max(1, int(lookback) // 3))
            flt = [i for i in raw if current_idx - eff <= i <= current_idx]
        if len(flt) < 2:
            return None
        work = flt
        eff_used = eff
    else:
        work = raw
        if len(work) < 2:
            return None
        eff_used = current_idx + 1

    pts = work[-2:]
    x0, x1 = pts[0], pts[1]
    y0, y1 = values[x0], values[x1]

    if x1 == x0:
        return None

    slope = (y1 - y0) / (x1 - x0)
    intercept = y0 - slope * x0
    return (slope, intercept, eff_used)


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
    up_line = None
    up_touches = 0
    up_dist = 0.0
    up_fit = fit_trendline(swing_low_idx, lows, current_idx, lookback=BREAKOUT_LOOKBACK)
    if up_fit is not None:
        slope, intercept, eff_up = up_fit
        if slope > 0:
            sw_low_in = [i for i in swing_low_idx if current_idx - eff_up <= i <= current_idx]
            up_touches, _ = count_touches(swing_low_idx, lows, slope, intercept, TRENDLINE_TOUCH_PCT, current_idx, eff_up)
            need_touch = min(MIN_TOUCHES, max(2, len(sw_low_in)))
            if up_touches >= need_touch:
                up_line = (slope, intercept)
                up_dist = price_distance_from_trendline_pct(slope, intercept, curr_close, current_idx)

    # 下降线（用高点拟合）
    down_line = None
    down_touches = 0
    down_dist = 0.0
    down_fit = fit_trendline(swing_high_idx, highs, current_idx, lookback=BREAKOUT_LOOKBACK)
    if down_fit is not None:
        slope, intercept, eff_dn = down_fit
        if slope < 0:
            sw_high_in = [i for i in swing_high_idx if current_idx - eff_dn <= i <= current_idx]
            down_touches, _ = count_touches(swing_high_idx, highs, slope, intercept, TRENDLINE_TOUCH_PCT, current_idx, eff_dn)
            need_touch = min(MIN_TOUCHES, max(2, len(sw_high_in)))
            if down_touches >= need_touch:
                down_line = (slope, intercept)
                down_dist = price_distance_from_trendline_pct(slope, intercept, curr_close, current_idx)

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
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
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
        account = None
        try:
            account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        except Exception:
            pass
        if account is None:
            log_info('回测买入跳过：无法读取账户资金')
            return
        available = float(getattr(account, 'm_dAvailable', 0) or 0)
        if ACCOUNT_MODE.upper() == 'MONEY':
            cash = 0.999 * available * float(POSITION_CASH_PCT)
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
        money_amt = max(100, int(round(cash)))
        if money_amt < 100 or cash <= 0:
            log_info('回测买入跳过：可用不足（约%.0f元）' % available)
            return
        prt, prx = _passorder_price_type_px(px_f)
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        log_info('回测买入 金额委托=%d元（可用×0.999×POSITION_CASH_PCT）参考收=%.4f' % (money_amt, px_f))
        passorder(OPTYPE_BUY, ORDER_TYPE_MONEY, ACCOUNT_ID, SYMBOL,
                  prt, prx, money_amt, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        reason = (getattr(gvar, 'last_order_reason', '') or '开仓').strip()
        est_vol = int(money_amt / px_f / 100) * 100
        log_info('成交回报 买入 金额单(约%d股@%.3f) | %s' % (est_vol, px_f, reason))
        return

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
        log_info('买入跳过：资金不足一手')
        return

    prt, prx = _passorder_price_type_px(px_f)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def _sell_all(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    gvar.last_order_reason = str(reason or '平仓')
    prt, prx = _passorder_price_type_px(ref_close_px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        px_log = float(ref_close_px) if ref_close_px is not None else 0.0
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (volume, px_log, gvar.last_order_reason))


def _resolve_target_position_path():
    p = (TARGET_POSITION_FILE or '').strip()
    if p:
        return p
    if BROKER_FORBIDS_FILE_IO:
        return ''
    folder = gvar.strategy_folder
    if not folder:
        folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    return os.path.join(folder, 'target_position.json')


def _parse_target_volume(data):
    if not isinstance(data, dict):
        return None
    if 'target_volume' in data:
        return int(data['target_volume'])
    for k in (SYMBOL, '159949.SZ', '159949'):
        if k not in data:
            continue
        sub = data[k]
        if isinstance(sub, dict):
            if 'target_volume' in sub:
                return int(sub['target_volume'])
            if 'volume' in sub:
                return int(sub['volume'])
        else:
            return int(sub)
    return None


def _get_last_close_for_align(ContextInfo):
    try:
        now_s = datetime.now().strftime('%Y%m%d%H%M%S')
        data = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=CODE_LIST, period=BAR_PERIOD,
            end_time=now_s, count=2, dividend_type='none',
            fill_data=True, subscribe=True,
        )
        df = _pick_stock_df(data)
        if df is None or len(df) < 1:
            return None
        df = _sort_df_time_asc(df)
        return float(df['close'].iloc[-1])
    except Exception as e:
        log_info('%s 取价失败: %s' % (ALIGN_LOG_TAG, e))
        return None


def _align_cash_available():
    if gvar.is_backtest:
        return 0.0
    try:
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        available = float(getattr(account, 'm_dAvailable', 0) or 0)
        if ACCOUNT_MODE.upper() == 'MONEY':
            return 0.999 * min(available, float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT))
        bal = float(getattr(account, 'm_dBalance', 0) or 0)
        return 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
    except Exception:
        return 0.0


def _try_buy_up_to(ContextInfo, px, want_shares):
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return
    if px_f <= 0 or want_shares < 100:
        return
    want_shares = int(want_shares // 100) * 100
    if want_shares < 100:
        return
    cash = _align_cash_available()
    if cash <= 0:
        log_info('%s 买入跳过：可用资金为0' % ALIGN_LOG_TAG)
        return
    max_vol = int(cash / px_f / 100) * 100
    volume = min(want_shares, max_vol)
    if volume < 100:
        log_info('%s 买入跳过：资金不足一手' % ALIGN_LOG_TAG)
        return
    gvar.last_order_reason = '启动仓位对齐买'
    prt, prx = _passorder_price_type_px(px_f)
    uoi = STRATEGY_NAME + '_align_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        log_info('成交回报 买入 %d股 @%.3f | %s' % (volume, px_f, gvar.last_order_reason))


def _try_sell_shares(ContextInfo, want_shares, ref_close_px=None):
    can = _position_volume()
    vol = min(int(want_shares), int(can))
    if vol < 1:
        return
    try:
        px_f = float(ref_close_px) if ref_close_px is not None else None
    except (TypeError, ValueError):
        px_f = None
    prt, prx = _passorder_price_type_px(px_f)
    uoi = STRATEGY_NAME + '_align_' + datetime.now().strftime('%Y%m%d%H%M%S')
    gvar.last_order_reason = '启动仓位对齐卖'
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        px_log = float(ref_close_px) if ref_close_px is not None else 0.0
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (vol, px_log, gvar.last_order_reason))


def align_position_on_startup(ContextInfo):
    if gvar.is_backtest or not ENABLE_STATE_ALIGN:
        return
    path = _resolve_target_position_path()
    if not path:
        log_info('%s 未配置 TARGET_POSITION_FILE（禁止 IO 时无默认路径），跳过' % ALIGN_LOG_TAG)
        return
    if not os.path.isfile(path):
        log_info('%s 无文件 %s，跳过' % (ALIGN_LOG_TAG, path))
        return
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        log_info('%s 读取失败: %s' % (ALIGN_LOG_TAG, e))
        return
    try:
        target_raw = _parse_target_volume(data)
    except Exception as e:
        log_info('%s 解析 target_volume 失败: %s' % (ALIGN_LOG_TAG, e))
        return
    if target_raw is None:
        log_info('%s JSON 中无有效 target_volume' % ALIGN_LOG_TAG)
        return
    target = max(0, int(target_raw))
    target = (target // 100) * 100
    actual = _position_volume()
    diff = target - actual
    if diff == 0:
        log_info('%s 已与目标股数一致' % ALIGN_LOG_TAG)
        return
    px = _get_last_close_for_align(ContextInfo)
    if px is None or px <= 0:
        log_info('%s 无法取价，跳过对齐' % ALIGN_LOG_TAG)
        return
    log_info('%s 对齐下单 目标与实盘差额=%d股' % (ALIGN_LOG_TAG, diff))
    if diff > 0:
        _try_buy_up_to(ContextInfo, px, diff)
    else:
        sell_need = min(actual, -diff)
        _try_sell_shares(ContextInfo, sell_need, px)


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

    # 成交量均线（使用10根而非20根）
    vol_ma = float(np.mean(volumes[-VOL_MA_PERIOD:])) if len(volumes) >= VOL_MA_PERIOD else curr_vol
    vol_surge = curr_vol >= vol_ma * BREAKOUT_VOL_RATIO
    is_bullish = curr_close > prev_close

    pos_vol = _position_volume()

    up_line = ta['uptrend']
    down_line = ta['downtrend']
    up_dist = ta['up_dist_pct']

    # 不再逐根打印收盘价/距线百分比等；仅在出现开仓/平仓/成交回报时输出

    # ---- 买入逻辑 ----
    if pos_vol <= 0:
        buy_signal = False
        buy_reason = ''

        # 信号1：放量突破下降趋势线
        if down_line is not None and price_above_trendline(down_line[0], down_line[1], curr_close, len(df) - 1) and vol_surge:
            # 确认之前在下
            prev_below = not price_above_trendline(down_line[0], down_line[1], prev_close, len(df) - 2)
            if prev_below:
                buy_signal = True
                buy_reason = '放量突破下降线'

        # 信号2：放量站上上升趋势线（趋势恢复重入）
        #   与"跌破上升线"卖出互为镜像：价格从上升线下方穿越回上方+放量→趋势恢复
        #   不受交叉区过滤约束（刚站上时距线近是合理的重入点）
        if not buy_signal and up_line is not None and vol_surge:
            curr_above_up = price_above_trendline(up_line[0], up_line[1], curr_close, len(df) - 1)
            prev_below_up = not price_above_trendline(up_line[0], up_line[1], prev_close, len(df) - 2)
            if curr_above_up and prev_below_up:
                buy_signal = True
                buy_reason = '放量站上上升线'

        # 信号3：回踩上升趋势线 + 收阳
        if not buy_signal and up_line is not None and is_bullish:
            if -TRENDLINE_TOUCH_PCT <= up_dist <= TRENDLINE_TOUCH_PCT:
                buy_signal = True
                buy_reason = '回踩上升线+收阳'

        # 信号4：上升线附近反弹（前一根在下方，本根收阳且距线更近）
        if not buy_signal and up_line is not None and is_bullish:
            if -TRENDLINE_TOUCH_PCT * 2 <= up_dist <= TRENDLINE_TOUCH_PCT:
                prev_dist = price_distance_from_trendline_pct(up_line[0], up_line[1], prev_close, len(df) - 2)
                if prev_dist < up_dist and prev_dist <= 0:
                    buy_signal = True
                    buy_reason = '上升线附近反弹'

        # 趋势线交叉区过滤：仅对"突破下降线"信号生效
        #   "站上上升线"信号天然不应被此过滤拦截（重入点距线近是正常的）
        if buy_signal and buy_reason == '放量突破下降线' and up_line is not None:
            if up_dist < UPTREND_MIN_DIST_PCT:
                buy_signal = False
                log_info('%s 买入过滤：距上升线仅%.2f%%<%.1f%%，趋势线交叉区' % (dt_str, up_dist, UPTREND_MIN_DIST_PCT))

        if buy_signal:
            log_info('%s 开仓 %s' % (dt_str, buy_reason))
            gvar.last_order_reason = buy_reason
            _try_buy(ContextInfo, curr_close)
            # 初始化跟踪止损
            if _position_volume() > 0:
                gvar.long_stop_trs = curr_close * (1.0 - TRS_STOP_PCT / 100.0)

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
        if up_line is not None and up_dist < -TRENDLINE_TOUCH_PCT:
            # 需确认：收盘价确实在趋势线下方
            sell_signal = True
            sell_reason = '跌破上升线'

        # 条件 2：跟踪止损触发
        if curr_low <= gvar.long_stop_trs:
            sell_signal = True
            sell_reason = '跟踪止损'

        if sell_signal:
            log_info('%s 平仓 %s' % (dt_str, sell_reason))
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
        vol = int(dealInfo.m_nVolume)
        px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
        update_strategy_position(code, d, vol)
        rs = (getattr(gvar, 'last_order_reason', '') or '').strip() or ('买' if d == 'BUY' else '卖')
        side = '买入' if d == 'BUY' else '卖出'
        log_info('成交回报 %s %d股 @%.3f | %s' % (side, vol, px, rs))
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
