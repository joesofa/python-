#encoding:gbk
'''
159949.SZ 60m 二阶 OLS 抛物线趋势策略（QMT 回测实盘一体）
账号：162011872

【核心】滚动窗口对 close 做 y = b0 + b1*t + b2*t^2 拟合（numpy OLS，不依赖 statsmodels）。
- b1：一阶斜率（趋势方向）
- b2：二阶曲率（加速/减速）
- quad_trend：当前 bar 拟合抛物线值
- quad_resid：close - quad_trend
- quad_resid_std：窗口内残差标准化（(resid-mean)/std）

【信号 1】趋势方向 + 曲率（抓加速）
- 做多：b1>0 且 b2>0，且 quad_resid<0（回踩抛物线、负向偏离）
- 平多/不做多：b1<0 且 b2<0（下跌加速）

【信号 2】拐点预判（曲率反转）
- 上涨末期止盈：b1>0 且 前根 b2>0、本根 b2<=0（上涨减速）
- 下跌末期做多：b1<0 且 前根 b2<0、本根 b2>=0（下跌减速）

【信号 3】均值回归（相对抛物线）
- quad_resid_std < -1.8 做多
- quad_resid_std >  1.8 平多（ETF 仅做多，不做空）

【风控】跟踪止损 TRS_STOP_PCT；启动状态对齐同 v3。

基于 v3 框架改写，移除摆动点趋势线拟合。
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
STRATEGY_NAME = '159949QuadOLS60m'
ORDER_TIMEOUT = 10

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]
BAR_PERIOD = '60m'
SCRIPT_VERSION = '159949-quad-ols-60m-v4.1'

# 二阶 OLS 抛物线参数
QUAD_OLS_WINDOW = 40          # 15994960m opt
QUAD_RESID_STD_LONG = -1.5    # 15994960m opt
QUAD_RESID_STD_SHORT = 2.5    # 15994960m opt
QUAD_PULLBACK_RESID_MAX = -0.005  # 15994960m opt

# 止损
TRS_STOP_PCT = 5.0             # 15994960m opt

LOG_SIGNAL = True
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
        log_info(
            '[%s] 回测 二阶OLS window=%d resid_std=%.1f/%.1f 止损=%.1f%% 标的=%s'
            % (
                SCRIPT_VERSION,
                QUAD_OLS_WINDOW,
                QUAD_RESID_STD_LONG,
                QUAD_RESID_STD_SHORT,
                TRS_STOP_PCT,
                SYMBOL,
            )
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, '60m', '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[%s] 实盘模式 二阶OLS 60m 标的=%s' % (SCRIPT_VERSION, SYMBOL))
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        align_position_on_startup(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_quad_ols', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


# ==================== 二阶 OLS 抛物线核心 ====================

def _fit_quad_ols_at_end(closes, end_idx, window):
    '''
    对 closes[end_idx-window+1 : end_idx+1] 做 y = b0 + b1*t + b2*t^2 OLS。
    返回 dict 或 None。
    '''
    start = int(end_idx) - int(window) + 1
    if start < 0:
        return None
    y = closes[start:end_idx + 1].astype(float)
    n = len(y)
    if n < int(window):
        return None
    t = np.arange(n, dtype=float)
    t2 = t * t
    x_mat = np.column_stack([np.ones(n), t, t2])
    try:
        beta, _, _, _ = np.linalg.lstsq(x_mat, y, rcond=None)
    except Exception:
        return None
    if beta is None or len(beta) < 3:
        return None
    b0, b1, b2 = float(beta[0]), float(beta[1]), float(beta[2])
    fitted = x_mat @ beta
    quad_trend = float(fitted[-1])
    quad_resid = float(y[-1] - quad_trend)
    resid = y - fitted
    resid_mean = float(np.mean(resid))
    resid_std = float(np.std(resid, ddof=1)) if n > 1 else 0.0
    if resid_std > 1e-12:
        quad_resid_std = (quad_resid - resid_mean) / resid_std
    else:
        quad_resid_std = 0.0
    return {
        'b0': b0,
        'b1': b1,
        'b2': b2,
        'quad_trend': quad_trend,
        'quad_resid': quad_resid,
        'quad_resid_std': float(quad_resid_std),
    }


def analyze_quad_ols(df):
    '''当前 bar 与上一 bar 的二阶 OLS 快照。'''
    closes = df['close'].values.astype(float)
    n = len(closes)
    w = int(QUAD_OLS_WINDOW)
    if n < w + 1:
        return None
    cur_idx = n - 1
    prev_idx = n - 2
    cur = _fit_quad_ols_at_end(closes, cur_idx, w)
    prev = _fit_quad_ols_at_end(closes, prev_idx, w)
    if cur is None or prev is None:
        return None
    return {'cur': cur, 'prev': prev, 'close': float(closes[-1])}


def _sig1_long(cur):
    return (
        cur['b1'] > 0
        and cur['b2'] > 0
        and cur['quad_resid'] < float(QUAD_PULLBACK_RESID_MAX)
    )


def _sig1_bear(cur):
    return cur['b1'] < 0 and cur['b2'] < 0


def _sig2_top(cur, prev):
    return cur['b1'] > 0 and prev['b2'] > 0 and cur['b2'] <= 0


def _sig2_bottom(cur, prev):
    return cur['b1'] < 0 and prev['b2'] < 0 and cur['b2'] >= 0


def _sig3_long(cur):
    return cur['quad_resid_std'] < float(QUAD_RESID_STD_LONG)


def _sig3_exit(cur):
    return cur['quad_resid_std'] > float(QUAD_RESID_STD_SHORT)


def _format_quad_snapshot(tag, snap):
    c = snap['cur']
    return (
        '%s b1=%.6f b2=%.6f trend=%.4f resid=%.4f resid_std=%.2f close=%.4f'
        % (tag, c['b1'], c['b2'], c['quad_trend'], c['quad_resid'], c['quad_resid_std'], snap['close'])
    )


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


def _run_quad_ols_strategy(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return

    need = int(QUAD_OLS_WINDOW) + 5
    df = _fetch_ohlcv(ContextInfo, dt_str, max(need, 100))
    if df is None or len(df) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            got = len(df) if df is not None else 0
            log_info('数据不足: need=%d got=%d' % (need, got))
        return

    gvar.last_bar_time = dt_str

    qa = analyze_quad_ols(df)
    if qa is None:
        return

    cur = qa['cur']
    prev = qa['prev']
    curr_close = qa['close']
    curr_low = float(df['low'].values.astype(float)[-1])

    if LOG_SIGNAL:
        log_info('%s %s' % (dt_str, _format_quad_snapshot(SCRIPT_VERSION, qa)))

    pos_vol = _position_volume()

    # ---- 买入（仅做多 ETF）----
    if pos_vol <= 0:
        buy_signal = False
        buy_reason = ''

        if _sig3_long(cur):
            buy_signal = True
            buy_reason = 'Sig3残差均值回归做多'
        elif _sig2_bottom(cur, prev):
            buy_signal = True
            buy_reason = 'Sig2曲率由负转正(下跌减速)'
        elif _sig1_long(cur):
            buy_signal = True
            buy_reason = 'Sig1上涨加速回踩抛物线'

        if buy_signal:
            log_info('%s 开仓 %s' % (dt_str, buy_reason))
            gvar.last_order_reason = buy_reason
            _try_buy(ContextInfo, curr_close)
            if _position_volume() > 0:
                gvar.long_stop_trs = curr_close * (1.0 - TRS_STOP_PCT / 100.0)

    # ---- 持仓管理 ----
    if pos_vol > 0:
        new_anchor = curr_close * (1.0 - TRS_STOP_PCT / 100.0)
        if gvar.long_stop_trs is None:
            gvar.long_stop_trs = new_anchor
        else:
            gvar.long_stop_trs = max(gvar.long_stop_trs, new_anchor)

        sell_signal = False
        sell_reason = ''

        if _sig2_top(cur, prev):
            sell_signal = True
            sell_reason = 'Sig2曲率由正转负(上涨减速止盈)'
        elif _sig3_exit(cur):
            sell_signal = True
            sell_reason = 'Sig3残差过热平多'
        elif _sig1_bear(cur):
            sell_signal = True
            sell_reason = 'Sig1下跌加速平多'

        if not sell_signal and curr_low <= gvar.long_stop_trs:
            sell_signal = True
            sell_reason = '跟踪止损'

        if sell_signal:
            log_info('%s 平仓 %s' % (dt_str, sell_reason))
            _sell_all(ContextInfo, pos_vol, sell_reason, curr_close)
            gvar.long_stop_trs = None

    if _position_volume() <= 0:
        gvar.long_stop_trs = None


# ==================== 入口 ====================

def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_quad_ols_strategy(ContextInfo)


def on_timer_quad_ols(ContextInfo):
    if gvar.is_backtest:
        return
    _run_quad_ols_strategy(ContextInfo)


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
