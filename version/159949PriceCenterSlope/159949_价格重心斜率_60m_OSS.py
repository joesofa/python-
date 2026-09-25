#encoding:gbk
'''
159949 创业板50ETF — 价格重心斜率量化策略（60m，回测/实盘一体）

【核心思想】
- 价格重心 Y = (High + Low) / 2，比收盘价更能反映 K 线真实重心
- 对 Y 做线性回归斜率：slope = Cov(X,Y)/Var(X)，X=[1..N]
- 快/慢两档斜率：金叉=下跌减速或上涨加速；死叉=上涨减速或下跌加速
- 通道：对重心做线性回归，上下轨 = 回归线 ± mult×残差标准差
- 多头开仓（159949 仅做多）：慢斜率>0（上升趋势）且收盘价突破通道上轨
- 加仓：持仓浮盈时，价格跌破日线 MA5 后重新站上 MA5，加仓原手数×ADDON_RATIO
- 自适应移动止损：初始=entry_open×INITIAL_STOP_PCT×K（K 从 K_MAX 随持仓 K 线数衰减至 K_MIN）
  多头止损线 = max(旧止损, 持仓以来最高价 - 动态止损宽度)，只升不降
- 平仓：触发自适应止损，或斜率死叉

【OSS 账本】实盘不读柜台 POSITION；持仓/_available_cash/止损状态以 OSS position.json 为准。
买入预算 = min(柜台可用, OSS._available_cash, 仓位剩余额度)。T+1：实盘卖出量不超过柜台 m_nCanUseVolume。

QMT 回测与实盘主图请均选「60 分钟」，与 BAR_PERIOD='60m' 一致；回测初始资金设 100000。
15:00 收盘 K 信号顺延至下一交易日 9:30 后执行（与 vwap 系策略一致）。
'''
import os
import json
import hmac
import hashlib
import base64
import datetime as _dt
import requests
import numpy as np
import pandas as pd
from datetime import datetime, time, timedelta

# =========== 账户与 OSS ===========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True

OSS_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
PROXY_ENABLED = False
PROXY_URL = 'http://127.0.0.1:8899'
OSS_OBJECT_PREFIX = '159949PriceCenterSlope60m/'
OSS_POSITION_META_KEYS = ('_available_cash',)

STRATEGY_NAME = '159949PriceCenterSlope60m'
ORDER_TIMEOUT = 60
LIVE_ENABLE_ORDER_RETRY = False

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]
BAR_PERIOD = '60m'
POSITION_CASH_PCT = 1.0

DEFER_CLOSE_BAR_END_HMS = 150000
LIVE_DEFER_EXEC_AFTER = time(9, 30)

LIVE_BUY_PRICE_MODE = 'OPP_BEST'
LIVE_BUY_LIMIT_PREMIUM = 0.003
LOG_SIGNAL = True
SCRIPT_VERSION = 'PCS-159949-60m-v1'

# =========== 策略参数 ===========
class SlopeParams(object):
    FAST_LEN = 10          # 快斜率回归窗口（60m 根）— CSV 全样本优化
    SLOW_LEN = 28          # 慢斜率回归窗口
    CHANNEL_LEN = 18       # 通道回归窗口
    CHANNEL_STD_MULT = 1.8 # 通道宽度 = mult × 残差标准差
    DAILY_MA5 = 5          # 加仓用日线 MA5
    INITIAL_STOP_PCT = 0.06  # 初始止损宽度占 entry_open 比例（6%）
    K_MAX = 1.0            # 持仓初期止损系数
    K_MIN = 0.25           # 持仓后期最小系数
    K_DECAY_BARS = 35      # K 从 K_MAX 线性衰减到 K_MIN 所需 60m 根数
    ADDON_VOLUME_RATIO = 0.0  # 优化期内加仓未提升收益，默认关闭
    MAX_ADDON_TIMES = 2    # 单次开仓周期内最多加仓次数
    SLOPE_EPS = 1e-8       # 斜率比较容差

DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

# =========== 全局 ===========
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
gvar.strategy_available_cash = float(ACCOUNT_MONEY)
gvar.use_oss_for_state = False
gvar._oss_position_deferred = False
gvar._oss_position_last_blob = None
gvar._oss_empty_reload_warned = False
gvar.canceling_order_id_list = []
gvar.last_bar_time = None
gvar.data_warned = False
gvar.ohlcv_fetch_diag = False
gvar.bar_time_warned = False
gvar._barpos_warned = False
gvar.last_order_reason = ''
gvar.pending_deferred = None
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
gvar.trade_state = {}

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11

ORDER_DIRECTION = {'BUY': 48, 'SELL': 49}
ORDER_STATUS = {
    'WAIT_REPORTING': 49, 'REPORTED': 50, 'REPORTED_CANCEL': 51,
    'PARTSUCC_CANCEL': 52, 'PART_CANCELED': 53, 'CANCELED': 54,
    'PART_SUCC': 55, 'SUCCEEDED': 56, 'JUNK': 57,
}

TRADE_STATE_KEYS = (
    'entry_open', 'hold_bars', 'high_since_entry', 'adaptive_stop',
    'base_volume', 'ma5_below', 'addon_count',
)


# ==================== OSS ====================

def _oss_sign_v1(method, object_key='', content_type='', content_md5=''):
    date_gmt = _dt.datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')
    resource = '/' + OSS_BUCKET_NAME + '/' + (object_key or '')
    sts = '\n'.join([method, content_md5, content_type, date_gmt, resource])
    sig = base64.b64encode(
        hmac.new(OSS_ACCESS_KEY_SECRET.encode('utf-8'), sts.encode('utf-8'), hashlib.sha1).digest()
    ).decode('utf-8')
    hdrs = {'Date': date_gmt, 'Authorization': 'OSS ' + OSS_ACCESS_KEY_ID + ':' + sig}
    if content_type:
        hdrs['Content-Type'] = content_type
    return hdrs


def _oss_url(object_key=''):
    from urllib.parse import quote as _quote
    if PROXY_ENABLED:
        return PROXY_URL + '/' + _quote(object_key, safe='/') if object_key else PROXY_URL + '/'
    return OSS_ENDPOINT + '/' + _quote(object_key, safe='/') if object_key else OSS_ENDPOINT + '/'


def _oss_read_utf8_body(key):
    try:
        url = _oss_url(key)
        hdrs = _oss_sign_v1('GET', key)
        r = requests.get(url, headers=hdrs, timeout=15)
        if r.status_code == 404:
            return ''
        r.raise_for_status()
        return r.content.decode('utf-8', errors='replace')
    except Exception as e:
        if '404' in str(e):
            return ''
        raise


def _oss_put_utf8_body(key, text, content_type='application/octet-stream'):
    if isinstance(text, bytes):
        text = text.decode('utf-8', errors='replace')
    body = text.encode('utf-8')
    if 'charset' not in (content_type or ''):
        content_type = (content_type or 'application/octet-stream') + '; charset=utf-8'
    url = _oss_url(key)
    hdrs = _oss_sign_v1('PUT', key, content_type=content_type)
    r = requests.put(url, headers=hdrs, data=body, timeout=30)
    if r.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d' % (key, r.status_code))


def _oss_append_tradelog_line(fragment):
    key = OSS_OBJECT_PREFIX + 'tradelog.txt'
    old = _oss_read_utf8_body(key)
    new_line = '[%s] %s\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), fragment)
    _oss_put_utf8_body(key, old + new_line, 'text/plain')


def _init_oss_for_strategy():
    gvar.oss_key_position = OSS_OBJECT_PREFIX + 'position.json'
    gvar.oss_key_tradelog = OSS_OBJECT_PREFIX + 'tradelog.txt'
    gvar.use_oss_for_state = True
    gvar.strategy_available_cash = float(ACCOUNT_MONEY)
    log_info('[OSS] 状态读写已启用 prefix=%s' % OSS_OBJECT_PREFIX)


# ==================== 指标：线性回归斜率与通道 ====================

def _linreg_slope_series(y_arr, n):
    '''对序列 y 计算滚动线性回归斜率，X=[1..n]。'''
    y = np.asarray(y_arr, dtype=float)
    out = np.full(len(y), np.nan)
    if n < 2 or len(y) < n:
        return out
    x = np.arange(1, n + 1, dtype=float)
    xm = x.mean()
    var_x = float(((x - xm) ** 2).sum())
    if var_x <= 0:
        return out
    for i in range(n - 1, len(y)):
        w = y[i - n + 1:i + 1]
        if np.any(np.isnan(w)):
            continue
        ym = w.mean()
        cov = float(((x - xm) * (w - ym)).sum())
        out[i] = cov / var_x
    return out


def _linreg_channel_last(mid_arr, n, mult):
    '''
    对最近 n 个重心做线性回归，返回 (reg_value, upper, lower, slow_slope)。
    reg_value 为回归线在窗口末端的拟合值。
    '''
    y = np.asarray(mid_arr[-n:], dtype=float)
    if len(y) < n or np.any(np.isnan(y)):
        return None
    x = np.arange(1, n + 1, dtype=float)
    xm, ym = x.mean(), y.mean()
    var_x = float(((x - xm) ** 2).sum())
    if var_x <= 0:
        return None
    cov = float(((x - xm) * (y - ym)).sum())
    slope = cov / var_x
    intercept = ym - slope * xm
    reg_end = intercept + slope * n
    resid = y - (intercept + slope * x)
    std_r = float(np.std(resid))
    upper = reg_end + mult * std_r
    lower = reg_end - mult * std_r
    return reg_end, upper, lower, slope


def _cross_up(fast_s, slow_s):
    if len(fast_s) < 2 or len(slow_s) < 2:
        return False
    a, b = float(fast_s[-1]), float(slow_s[-1])
    ap, bp = float(fast_s[-2]), float(slow_s[-2])
    if any(np.isnan(v) for v in (a, b, ap, bp)):
        return False
    eps = SlopeParams.SLOPE_EPS
    return (a > b + eps) and (ap <= bp + eps)


def _cross_down(fast_s, slow_s):
    if len(fast_s) < 2 or len(slow_s) < 2:
        return False
    a, b = float(fast_s[-1]), float(slow_s[-1])
    ap, bp = float(fast_s[-2]), float(slow_s[-2])
    if any(np.isnan(v) for v in (a, b, ap, bp)):
        return False
    eps = SlopeParams.SLOPE_EPS
    return (a < b - eps) and (ap >= bp - eps)


def _compute_indicators(df):
    mid = (df['high'].astype(float) + df['low'].astype(float)) / 2.0
    mid_vals = mid.values
    fast = _linreg_slope_series(mid_vals, SlopeParams.FAST_LEN)
    slow = _linreg_slope_series(mid_vals, SlopeParams.SLOW_LEN)
    ch = _linreg_channel_last(mid_vals, SlopeParams.CHANNEL_LEN, SlopeParams.CHANNEL_STD_MULT)
    if ch is None:
        return None
    _, upper, lower, ch_slope = ch
    close_px = float(df['close'].iloc[-1])
    low_px = float(df['low'].iloc[-1])
    high_px = float(df['high'].iloc[-1])
    open_px = float(df['open'].iloc[-1])
    fast_s = fast[~np.isnan(fast)]
    slow_s = slow[~np.isnan(slow)]
    if len(fast_s) < 2 or len(slow_s) < 2:
        return None
    golden = _cross_up(fast_s, slow_s)
    death = _cross_down(fast_s, slow_s)
    uptrend = float(slow_s[-1]) > SlopeParams.SLOPE_EPS
    long_break = close_px > upper
    return {
        'close': close_px,
        'low': low_px,
        'high': high_px,
        'open': open_px,
        'mid': float(mid.iloc[-1]),
        'fast_slope': float(fast_s[-1]),
        'slow_slope': float(slow_s[-1]),
        'upper': float(upper),
        'lower': float(lower),
        'golden': golden,
        'death': death,
        'uptrend': uptrend,
        'long_break': long_break,
    }


def _fetch_daily_ma5(ContextInfo, end_time_str):
    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['close'],
            stock_code=CODE_LIST,
            period='1d',
            end_time=end_time_str,
            count=max(SlopeParams.DAILY_MA5 + 5, 20),
            dividend_type=div_type,
            fill_data=True,
            subscribe=False,
        )
    except Exception:
        return None
    df = _pick_stock_df(data)
    if df is None or len(df) < SlopeParams.DAILY_MA5:
        return None
    df = _sort_df_time_asc(df)
    ma5 = df['close'].astype(float).rolling(SlopeParams.DAILY_MA5).mean().iloc[-1]
    if np.isnan(ma5):
        return None
    return float(ma5)


# ==================== 自适应止损 ====================

def _k_factor(hold_bars):
    hb = max(0, int(hold_bars or 0))
    decay = max(1, int(SlopeParams.K_DECAY_BARS))
    t = min(1.0, float(hb) / float(decay))
    return SlopeParams.K_MAX - t * (SlopeParams.K_MAX - SlopeParams.K_MIN)


def _calc_adaptive_stop(entry_open, high_since, hold_bars):
    eo = float(entry_open or 0)
    hs = float(high_since or 0)
    if eo <= 0 or hs <= 0:
        return None
    k = _k_factor(hold_bars)
    width = eo * float(SlopeParams.INITIAL_STOP_PCT) * k
    return hs - width


def _default_trade_state():
    return {
        'entry_open': 0.0,
        'hold_bars': 0,
        'high_since_entry': 0.0,
        'adaptive_stop': None,
        'base_volume': 0,
        'ma5_below': False,
        'addon_count': 0,
    }


def _restore_trade_state_from_ledger():
    st = _ledger_entry_for_symbol()
    ts = _default_trade_state()
    if isinstance(st, dict):
        for k in TRADE_STATE_KEYS:
            if k not in st:
                continue
            v = st.get(k)
            if k == 'ma5_below':
                ts[k] = bool(v)
            elif k in ('hold_bars', 'base_volume', 'addon_count'):
                ts[k] = int(v or 0)
            elif k == 'adaptive_stop':
                ts[k] = float(v) if v is not None else None
            else:
                try:
                    ts[k] = float(v or 0)
                except (TypeError, ValueError):
                    pass
    gvar.trade_state = ts


def _merge_trade_state_to_ledger_entry(entry):
    if not isinstance(entry, dict):
        entry = {}
    ts = getattr(gvar, 'trade_state', None) or {}
    for k in TRADE_STATE_KEYS:
        if k in ts:
            entry[k] = ts[k]
    return entry


def _clear_trade_state():
    gvar.trade_state = _default_trade_state()


def _on_new_entry(open_px, volume):
    ts = _default_trade_state()
    ts['entry_open'] = float(open_px)
    ts['high_since_entry'] = float(open_px)
    ts['hold_bars'] = 0
    ts['base_volume'] = int(volume)
    ts['addon_count'] = 0
    ts['ma5_below'] = False
    ts['adaptive_stop'] = _calc_adaptive_stop(open_px, open_px, 0)
    gvar.trade_state = ts
    _persist_trade_state_to_ledger()


def _update_adaptive_stop_on_bar(high_px, low_px):
    ts = getattr(gvar, 'trade_state', None) or _default_trade_state()
    if int(ts.get('base_volume', 0) or 0) <= 0 and _position_volume() <= 0:
        return None
    ts['hold_bars'] = int(ts.get('hold_bars', 0) or 0) + 1
    hs = max(float(ts.get('high_since_entry', 0) or 0), float(high_px))
    ts['high_since_entry'] = hs
    new_stop = _calc_adaptive_stop(ts.get('entry_open'), hs, ts['hold_bars'])
    prev = ts.get('adaptive_stop')
    if new_stop is not None:
        if prev is not None:
            ts['adaptive_stop'] = max(float(prev), float(new_stop))
        else:
            ts['adaptive_stop'] = float(new_stop)
    gvar.trade_state = ts
    _persist_trade_state_to_ledger()
    return ts.get('adaptive_stop')


def _persist_trade_state_to_ledger():
    key = _strategy_store_key()
    st = gvar.strategy_position.get(key)
    if not isinstance(st, dict):
        if _position_volume() <= 0:
            return
        st = {'volume': _position_volume(), 'buy_cost': 0.0}
    gvar.strategy_position[key] = _merge_trade_state_to_ledger_entry(st)


def _refresh_adaptive_stop_after_load(ContextInfo):
    if _position_volume() <= 0:
        _clear_trade_state()
        return
    _restore_trade_state_from_ledger()
    ts = gvar.trade_state
    if float(ts.get('entry_open', 0) or 0) <= 0:
        try:
            px = float(_last_price(ContextInfo))
        except Exception:
            px = 0.0
        if px > 0:
            ts['entry_open'] = px
            ts['high_since_entry'] = max(float(ts.get('high_since_entry', 0) or 0), px)
    stop = _calc_adaptive_stop(ts.get('entry_open'), ts.get('high_since_entry'), ts.get('hold_bars', 0))
    if stop is not None:
        prev = ts.get('adaptive_stop')
        ts['adaptive_stop'] = max(float(prev), float(stop)) if prev is not None else float(stop)
    gvar.trade_state = ts
    _persist_trade_state_to_ledger()


def _last_price(ContextInfo):
    if gvar.is_backtest:
        return 0.0
    try:
        tick = ContextInfo.get_full_tick([SYMBOL])
        return float(tick[SYMBOL]['lastPrice']) if tick and SYMBOL in tick else 0.0
    except Exception:
        return 0.0


# ==================== init / 行情 ====================

def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.pending_deferred = None
    _clear_trade_state()

    if gvar.is_backtest:
        log_info(
            '[%s] 回测 159949 价格重心斜率 60m 资金=%.0f FAST=%d SLOW=%d CH=%d'
            % (SCRIPT_VERSION, ACCOUNT_MONEY, SlopeParams.FAST_LEN, SlopeParams.SLOW_LEN, SlopeParams.CHANNEL_LEN)
        )
        log_info('[%s] 请确认 QMT 回测主图周期为「60 分钟」' % SCRIPT_VERSION)
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[%s] 实盘 159949 价格重心斜率 60m（OSS 账本：不读柜台持仓）' % SCRIPT_VERSION)
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        _refresh_adaptive_stop_after_load(ContextInfo)
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_slope_60m', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', rt)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_slope(ContextInfo)


def on_timer_slope_60m(ContextInfo):
    if gvar.is_backtest:
        return
    _try_execute_deferred_live(ContextInfo)
    _run_once_slope(ContextInfo)
    flush_deferred_oss_position(ContextInfo)


def _min_bars():
    return max(SlopeParams.SLOW_LEN, SlopeParams.CHANNEL_LEN, SlopeParams.FAST_LEN) + 10


def _pick_stock_df(data, symbol=SYMBOL):
    if not data:
        return None
    if symbol in data:
        return data[symbol]
    s = str(symbol).strip()
    if '.' in s:
        sa, sb = s.upper().rsplit('.', 1)
        sym_norm = _norm_symbol_for_position(sa, sb)
    else:
        sym_norm = s.upper()
    for k, v in data.items():
        if k is None or v is None:
            continue
        ks = str(k).strip()
        if '.' in ks:
            ka, kb = ks.upper().rsplit('.', 1)
            ku = _norm_symbol_for_position(ka, kb)
        else:
            ku = ks.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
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
        if data and isinstance(data, dict) and not gvar.ohlcv_fetch_diag:
            gvar.ohlcv_fetch_diag = True
            log_info('get_market_data_ex 无匹配品种 keys=%s' % list(data.keys())[:8])
        return None
    return _sort_df_time_asc(df)


def _bar_index_to_dt_str(ix):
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
            df_q = _fetch_ohlcv(ContextInfo, now_s, div_type, 48)
            if df_q is not None and len(df_q) >= 1:
                return _bar_index_to_dt_str(df_q.index[-1])
        except Exception as e:
            if not gvar.bar_time_warned:
                gvar.bar_time_warned = True
                log_info('实盘取末根 K 异常: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        out = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
        if (not gvar.is_backtest) and (not gvar._barpos_warned):
            gvar._barpos_warned = True
            log_info('[WARN] 实盘 K 时间来自 barpos，请确认主图为 60 分钟')
        return out
    except Exception:
        return None


# ==================== 主逻辑 ====================

def _run_once_slope(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return

    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    need = _min_bars()
    df = _fetch_ohlcv(ContextInfo, dt_str, div_type, max(need, 120))
    if df is None or len(df) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            log_info('数据不足 need=%d got=%s' % (need, len(df) if df is not None else 0))
        return
    gvar.last_bar_time = dt_str

    _maybe_execute_deferred_at_new_bar(ContextInfo, dt_str, df)
    ind = _compute_indicators(df)
    if ind is None:
        return

    close_px = ind['close']
    low_px = ind['low']
    high_px = ind['high']
    ma5 = _fetch_daily_ma5(ContextInfo, dt_str)

    if LOG_SIGNAL and (not gvar.is_backtest):
        log_info(
            '[%s] %s 收=%.3f 快斜=%.5f 慢斜=%.5f 上轨=%.3f 突破=%s 金叉=%s 死叉=%s'
            % (
                SCRIPT_VERSION, dt_str, close_px, ind['fast_slope'], ind['slow_slope'],
                ind['upper'], ind['long_break'], ind['golden'], ind['death'],
            )
        )

    pos_vol = _position_volume()

    # ----- 持仓：止损 / 死叉 / 加仓 -----
    if pos_vol > 0:
        stop_px = _update_adaptive_stop_on_bar(high_px, low_px)
        ts = getattr(gvar, 'trade_state', {}) or {}

        if stop_px is not None and low_px <= float(stop_px):
            gvar.last_order_reason = '自适应止损'
            _try_exit(ContextInfo, close_px, dt_str)
            return

        if ind['death']:
            gvar.last_order_reason = '斜率死叉'
            _try_exit(ContextInfo, close_px, dt_str)
            return

        # 加仓：浮盈 + 跌破 MA5 后重新站上
        if ma5 is not None and float(ts.get('base_volume', 0) or 0) > 0:
            avg_cost = _avg_cost()
            profitable = avg_cost > 0 and close_px > avg_cost
            addon_count = int(ts.get('addon_count', 0) or 0)
            if close_px < ma5:
                ts['ma5_below'] = True
                gvar.trade_state = ts
                _persist_trade_state_to_ledger()
            elif ts.get('ma5_below') and close_px > ma5 and profitable:
                if addon_count < SlopeParams.MAX_ADDON_TIMES:
                    base = int(ts.get('base_volume', 0) or 0)
                    add_vol = int(base * float(SlopeParams.ADDON_VOLUME_RATIO) / 100) * 100
                    if add_vol >= 100:
                        gvar.last_order_reason = 'MA5回踩加仓'
                        log_info('%s %s' % (dt_str, gvar.last_order_reason))
                        if _is_session_close_bar(dt_str):
                            _defer_close_bar_order('buy', gvar.last_order_reason, dt_str, close_px, add_vol)
                        else:
                            bought = _try_buy_shares(ContextInfo, close_px, add_vol)
                            if bought >= 100:
                                ts['addon_count'] = addon_count + 1
                                ts['ma5_below'] = False
                                gvar.trade_state = ts
                                _persist_trade_state_to_ledger()
        return

    # ----- 空仓：开仓 -----
    _clear_trade_state()
    long_cond = ind['uptrend'] and ind['long_break']
    if not long_cond:
        return

    reason_bits = ['上升趋势', '突破上轨']
    if ind['golden']:
        reason_bits.append('斜率金叉')
    gvar.last_order_reason = '+'.join(reason_bits)
    log_info('%s 开仓 %s' % (dt_str, gvar.last_order_reason))

    if _is_session_close_bar(dt_str):
        _defer_close_bar_order('buy', gvar.last_order_reason, dt_str, close_px, 0)
    else:
        bought = _try_buy_shares(ContextInfo, close_px, None)
        # 回测 passorder 同步成交；实盘由 deal_callback 初始化 trade_state
        if gvar.is_backtest and bought >= 100:
            _on_new_entry(ind['open'], bought)


def _avg_cost():
    st = _ledger_entry_for_symbol()
    if not st:
        return 0.0
    vol = int(st.get('volume', 0) or 0)
    cost = float(st.get('buy_cost', 0) or 0)
    if vol <= 0 or cost <= 0:
        return 0.0
    return cost / float(vol)


def _try_exit(ContextInfo, close_px, dt_str):
    sell_vol = _sellable_volume()
    if sell_vol < 100:
        log_info('[%s] 平仓跳过：可卖不足一手（T+1 或账本为0）' % SCRIPT_VERSION)
        return
    if not gvar.is_backtest:
        cap = _live_max_sell_shares_for_initial_cap(close_px)
        sell_vol = min(sell_vol, cap)
        sell_vol = int(sell_vol / 100) * 100
    if sell_vol < 100:
        return
    log_info('%s 平仓 %s %d股' % (dt_str, gvar.last_order_reason, sell_vol))
    if _is_session_close_bar(dt_str):
        _defer_close_bar_order('sell', gvar.last_order_reason, dt_str, close_px, sell_vol)
    else:
        _sell_shares(ContextInfo, sell_vol, gvar.last_order_reason, close_px)
        _clear_trade_state()


# ==================== 顺延 15:00 ====================

def _bar_dt_parts(dt_str):
    s = str(dt_str or '').strip()
    if len(s) < 8:
        return '', 0
    d = s[:8]
    hms = int(s[8:14]) if len(s) >= 14 and s[8:14].isdigit() else 0
    return d, hms


def _is_session_close_bar(dt_str):
    _, hms = _bar_dt_parts(dt_str)
    return hms >= int(DEFER_CLOSE_BAR_END_HMS)


def _defer_close_bar_order(action, reason, signal_bar, close_px, volume=0):
    gvar.pending_deferred = {
        'action': str(action),
        'reason': str(reason or '').strip(),
        'signal_bar': str(signal_bar),
        'signal_close': float(close_px),
        'volume': int(volume or 0),
        'executed': False,
    }
    log_info(
        '[%s] %s 信号 K=%s ≥15:00，顺延至下一交易日 %s 后执行'
        % (SCRIPT_VERSION, '买入' if action == 'buy' else '卖出', signal_bar, LIVE_DEFER_EXEC_AFTER.strftime('%H:%M'))
    )


def _execute_pending_deferred(ContextInfo, exec_px, exec_dt_str):
    pending = getattr(gvar, 'pending_deferred', None)
    if not pending or pending.get('executed'):
        return
    action = pending.get('action')
    reason = pending.get('reason') or ('开多' if action == 'buy' else '平仓')
    gvar.last_order_reason = reason
    px_f = float(exec_px or 0)
    if px_f <= 0:
        return
    if action == 'buy':
        vol_req = int(pending.get('volume') or 0)
        if vol_req >= 100:
            bought = _try_buy_shares(ContextInfo, px_f, vol_req)
        else:
            if _position_volume() > 0:
                pending['executed'] = True
                return
            bought = _try_buy_shares(ContextInfo, px_f, None)
        if gvar.is_backtest and bought >= 100:
            _on_new_entry(px_f, bought)
    elif action == 'sell':
        sell_vol = int(pending.get('volume') or 0)
        if sell_vol >= 100:
            _sell_shares(ContextInfo, sell_vol, reason, px_f)
            _clear_trade_state()
    pending['executed'] = True
    log_info('[%s] 顺延委托已执行 %s @%.3f exec=%s' % (SCRIPT_VERSION, action, px_f, exec_dt_str))


def _maybe_execute_deferred_at_new_bar(ContextInfo, dt_str, df):
    pending = getattr(gvar, 'pending_deferred', None)
    if not pending or pending.get('executed'):
        return
    sig_bar = pending.get('signal_bar') or ''
    if not _is_session_close_bar(sig_bar):
        return
    sig_date, _ = _bar_dt_parts(sig_bar)
    cur_date, _ = _bar_dt_parts(dt_str)
    if not sig_date or not cur_date or cur_date <= sig_date:
        return
    try:
        open_px = float(df['open'].iloc[-1])
    except (TypeError, ValueError, IndexError):
        return
    if open_px <= 0:
        return
    exec_time = '%s%02d%02d%02d' % (cur_date[:8], LIVE_DEFER_EXEC_AFTER.hour, LIVE_DEFER_EXEC_AFTER.minute, LIVE_DEFER_EXEC_AFTER.second)
    _execute_pending_deferred(ContextInfo, open_px, exec_time)


def _try_execute_deferred_live(ContextInfo):
    pending = getattr(gvar, 'pending_deferred', None)
    if not pending or pending.get('executed'):
        return
    if not is_trading_time():
        return
    now = datetime.now()
    if now.time() < LIVE_DEFER_EXEC_AFTER:
        return
    sig_date, _ = _bar_dt_parts(pending.get('signal_bar', ''))
    if not sig_date or now.strftime('%Y%m%d') <= sig_date:
        return
    px = _last_price(ContextInfo)
    if px <= 0:
        return
    _execute_pending_deferred(ContextInfo, px, now.strftime('%Y%m%d%H%M%S'))


# ==================== 下单 ====================

def _passorder_price_type_px(ref_close_px):
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _live_buy_passorder_px(signal_close):
    try:
        sc = float(signal_close)
    except (TypeError, ValueError):
        return PRTYPE_OPPOSITEBEST, -1, 0.0
    if sc <= 0:
        return PRTYPE_OPPOSITEBEST, -1, sc
    mode = str(LIVE_BUY_PRICE_MODE).strip().upper()
    if mode == 'LIMIT_REF':
        lim = round(sc * (1.0 + max(0.0, float(LIVE_BUY_LIMIT_PREMIUM))), 3)
        return PRTYPE_FIXED, lim, lim
    return PRTYPE_OPPOSITEBEST, -1, sc


def _try_buy_shares(ContextInfo, px, target_shares):
    '''target_shares=None 表示按预算尽量买满；否则买指定股数（整手）。返回实际委托股数。'''
    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    available = float(getattr(account, 'm_dAvailable', 0) or 0)
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return 0
    if px_f <= 0:
        return 0

    cap_total = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
    pos_mv = _position_market_value(px_f)
    room = max(0.0, cap_total - pos_mv) if cap_total > 0 else float('inf')
    if pos_mv <= 0.01 and cap_total > 0:
        room = cap_total

    if gvar.is_backtest:
        cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
    elif ACCOUNT_MODE.upper() == 'MONEY':
        if getattr(gvar, 'use_oss_for_state', False):
            oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)))
            cash = 0.999 * min(available, oss_cash, room) if cap_total > 0 else 0.999 * min(available, oss_cash)
        else:
            cash = 0.999 * min(available, room) if cap_total > 0 else 0.999 * available
    else:
        bal = float(getattr(account, 'm_dBalance', 0) or 0)
        cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
        if cap_total > 0:
            cash = min(cash, room)

    if target_shares is not None:
        want = int(target_shares / 100) * 100
        need_cash = want * px_f
        cash = min(cash, need_cash)
    if cash <= 0:
        log_info('[%s] 买入跳过：资金不足' % SCRIPT_VERSION)
        return 0

    if gvar.is_backtest:
        prt, prx = _passorder_price_type_px(px_f)
        px_for_vol = px_f
    else:
        prt, prx, px_for_vol = _live_buy_passorder_px(px_f)
    if px_for_vol <= 0:
        return 0
    volume = int(cash / px_for_vol / 100) * 100
    if target_shares is not None:
        volume = min(volume, int(target_shares / 100) * 100)
    if volume < 100:
        return 0

    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        log_info('成交回报 买入 %d股 @%.3f | %s' % (volume, px_f, gvar.last_order_reason))
    return volume


def _sell_shares(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    gvar.last_order_reason = str(reason or '平仓').strip()
    prt, prx = _passorder_price_type_px(ref_close_px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        px_log = float(ref_close_px) if ref_close_px is not None else 0.0
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (volume, px_log, gvar.last_order_reason))


def _live_max_sell_shares_for_initial_cap(px):
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return 0
    if px_f <= 0:
        return 0
    budget = 0.999 * float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
    return int(budget / px_f / 100) * 100


def _sellable_volume():
    vol = _position_volume()
    if gvar.is_backtest:
        p = _find_position_row()
        if p:
            can_use = int(getattr(p, 'm_nCanUseVolume', 0) or 0)
            if can_use >= 0:
                return min(vol, can_use) if can_use > 0 else vol
        return vol
    p = _find_position_row()
    if p:
        can_use = int(getattr(p, 'm_nCanUseVolume', 0) or 0)
        return min(vol, can_use)
    return vol


# ==================== 持仓 / OSS 账本 ====================

def _norm_exchange(ex):
    exu = str(ex).upper().strip()
    if exu in ('XSHE', 'SZ', 'SZSE', 'SZE'):
        return 'SZ'
    if exu in ('XSHG', 'SH', 'SSE', 'SHH'):
        return 'SH'
    return exu.replace('XSHE', 'SZ').replace('XSHG', 'SH')


def _norm_symbol_for_position(code, ex):
    return ('%s.%s' % (str(code).strip(), _norm_exchange(ex))).upper()


def _position_row_code(p):
    return _norm_symbol_for_position(
        getattr(p, 'm_strInstrumentID', '') or '',
        getattr(p, 'm_strExchangeID', '') or '',
    )


def _find_position_row():
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        for p in position_list or []:
            if _position_row_code(p) == SYMBOL.upper():
                return p
    except Exception:
        pass
    return None


def _strategy_store_key():
    return SYMBOL


def _reserved_position_key(code):
    c = str(code).strip()
    return c.startswith('_') or c in OSS_POSITION_META_KEYS


def _ledger_entry_for_symbol():
    key = _strategy_store_key()
    st = gvar.strategy_position.get(key)
    if isinstance(st, dict):
        return st
    for kk, vv in (gvar.strategy_position or {}).items():
        if _reserved_position_key(kk) or not isinstance(vv, dict):
            continue
        if str(kk).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH') == SYMBOL.upper():
            return vv
    return None


def _position_volume():
    if gvar.is_backtest:
        p = _find_position_row()
        if not p:
            return 0
        return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
    if getattr(gvar, 'use_oss_for_state', False):
        st = _ledger_entry_for_symbol()
        return int(st.get('volume', 0) or 0) if st else 0
    p = _find_position_row()
    if not p:
        return 0
    return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)


def _position_market_value(px):
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return 0.0
    if px_f <= 0:
        return 0.0
    if getattr(gvar, 'use_oss_for_state', False) and not gvar.is_backtest:
        st = _ledger_entry_for_symbol()
        if st:
            vol = int(st.get('volume', 0) or 0)
            if vol > 0:
                return float(vol) * px_f
        return 0.0
    st = _ledger_entry_for_symbol()
    if st:
        vol = int(st.get('volume', 0) or 0)
        if vol > 0:
            return float(vol) * px_f
    p = _find_position_row()
    if p is not None:
        vol = int(getattr(p, 'm_nVolume', 0) or getattr(p, 'm_nCanUseVolume', 0) or 0)
        if vol > 0:
            return float(vol) * px_f
    return 0.0


def _seed_ledger_cash_from_account_money():
    gvar.strategy_position = {}
    gvar.strategy_available_cash = float(ACCOUNT_MONEY)


def _collect_strategy_position_dict():
    to_save = {}
    for code, pos_info in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(pos_info, dict):
            continue
        entry = {'volume': int(pos_info.get('volume', 0) or 0)}
        bc = pos_info.get('buy_cost')
        if bc is not None:
            try:
                entry['buy_cost'] = round(float(bc), 2)
            except (TypeError, ValueError):
                pass
        for k in TRADE_STATE_KEYS:
            if k in pos_info:
                entry[k] = pos_info[k]
        to_save[code] = entry
    if getattr(gvar, 'use_oss_for_state', False):
        to_save['_available_cash'] = round(float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)), 2)
    return to_save


def _position_json_blob(to_save):
    return json.dumps(to_save, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _position_blob_from_oss_raw(raw):
    to_save = {}
    if not isinstance(raw, dict):
        return _position_json_blob({})
    cash_meta = raw.get('_available_cash')
    if cash_meta is not None:
        try:
            to_save['_available_cash'] = round(float(cash_meta), 2)
        except (TypeError, ValueError):
            pass
    for code, info in raw.items():
        if _reserved_position_key(code) or not isinstance(info, dict):
            continue
        entry = {'volume': int(info.get('volume', 0) or 0)}
        bc = info.get('buy_cost')
        if bc is not None:
            try:
                entry['buy_cost'] = round(float(bc), 2)
            except (TypeError, ValueError):
                pass
        for k in TRADE_STATE_KEYS:
            if k in info:
                entry[k] = info[k]
        to_save[code] = entry
    return _position_json_blob(to_save)


def _oss_put_position_if_changed(to_save):
    blob = _position_json_blob(to_save)
    if blob == getattr(gvar, '_oss_position_last_blob', None):
        return False
    _oss_put_utf8_body(gvar.oss_key_position, blob, 'application/json; charset=utf-8')
    gvar._oss_position_last_blob = blob
    return True


def flush_deferred_oss_position(ContextInfo):
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if not getattr(gvar, '_oss_position_deferred', False):
        return
    try:
        to_save = _collect_strategy_position_dict()
        if _oss_put_position_if_changed(to_save):
            gvar._oss_position_deferred = False
            log_info('[OSS] 已写入 position.json cash=%.2f' % float(getattr(gvar, 'strategy_available_cash', 0)))
        else:
            gvar._oss_position_deferred = False
    except Exception as e:
        log_info('[OSS] 延迟写入失败: %s' % e)


def log_info(message):
    print(message)
    if gvar.is_backtest:
        return
    if OSS_STATE_ENABLED and getattr(gvar, 'oss_key_tradelog', None):
        try:
            _oss_append_tradelog_line(str(message))
        except Exception:
            pass


def init_strategy_files():
    if gvar.is_backtest:
        return
    if OSS_STATE_ENABLED:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        _init_oss_for_strategy()
        return
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        return
    gvar.strategy_folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    if not os.path.exists(gvar.strategy_folder):
        os.makedirs(gvar.strategy_folder)
    gvar.position_file = os.path.join(gvar.strategy_folder, 'position.json')
    gvar.tradelog_file = os.path.join(gvar.strategy_folder, 'tradelog.txt')


def load_strategy_position(quiet=False):
    if gvar.is_backtest:
        gvar.strategy_position = {}
        return
    if getattr(gvar, 'use_oss_for_state', False):
        try:
            raw_text = _oss_read_utf8_body(gvar.oss_key_position).strip()
            if not raw_text:
                if gvar.strategy_position or getattr(gvar, '_oss_position_deferred', False):
                    return
                log_info('[OSS] 尚无 position.json，按 ACCOUNT_MONEY=%.0f 初始化' % float(ACCOUNT_MONEY))
                _seed_ledger_cash_from_account_money()
                try:
                    save_strategy_position()
                except Exception as e:
                    log_info('[OSS] 创建初始 position.json 失败: %s' % e)
                return
            raw = json.loads(raw_text)
            new_blob = _position_blob_from_oss_raw(raw)
            old_blob = getattr(gvar, '_oss_position_last_blob', None)
            if quiet and old_blob is not None and new_blob == old_blob:
                return
            gvar.strategy_position = {}
            cash_meta = raw.get('_available_cash')
            if cash_meta is not None:
                gvar.strategy_available_cash = max(0.0, float(cash_meta))
            else:
                gvar.strategy_available_cash = float(ACCOUNT_MONEY)
            for code, info in raw.items():
                if _reserved_position_key(code) or not isinstance(info, dict):
                    continue
                entry = {'volume': int(info.get('volume', 0) or 0)}
                bc = info.get('buy_cost')
                if bc is not None:
                    try:
                        entry['buy_cost'] = float(bc)
                    except (TypeError, ValueError):
                        entry['buy_cost'] = 0.0
                for k in TRADE_STATE_KEYS:
                    if k in info:
                        entry[k] = info[k]
                gvar.strategy_position[code] = entry
            gvar._oss_position_last_blob = new_blob
            log_info('[OSS] 加载持仓成功 _available_cash=%.2f pos=%s' % (
                gvar.strategy_available_cash,
                {k: v for k, v in gvar.strategy_position.items() if not _reserved_position_key(k)},
            ))
        except Exception as e:
            log_info('[OSS] 加载失败: %s' % e)
            gvar.strategy_position = {}
            gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        _restore_trade_state_from_ledger()
        return
    gvar.strategy_position = {}


def save_strategy_position(defer_oss=False):
    if gvar.is_backtest:
        return
    _persist_trade_state_to_ledger()
    if getattr(gvar, 'use_oss_for_state', False):
        if defer_oss:
            gvar._oss_position_deferred = True
            return
        gvar._oss_position_deferred = False
        try:
            to_save = _collect_strategy_position_dict()
            if _oss_put_position_if_changed(to_save):
                log_info('[OSS] 已写入 position.json')
        except Exception as e:
            log_info('[OSS] PUT 失败: %s' % e)


def verify_and_update_position():
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('[OSS] 跳过柜台持仓校验；仅以 OSS position.json 为准')
        return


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
    if gvar.is_backtest or not is_trading_time() or not LIVE_ENABLE_ORDER_RETRY:
        return


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or not LIVE_ENABLE_ORDER_RETRY:
        return


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    if dealInfo.m_strTradeDate + dealInfo.m_strTradeTime < stg:
        return
    try:
        code = _norm_symbol_for_position(dealInfo.m_strInstrumentID, dealInfo.m_strExchangeID)
        d = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
        px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
        vol = int(dealInfo.m_nVolume)
        update_strategy_position(code, d, vol, px)
        side = '买入' if d == 'BUY' else '卖出'
        rs = (getattr(gvar, 'last_order_reason', '') or side).strip()
        log_info('成交回报 %s %d股 @%.3f | %s' % (side, vol, px, rs))
    except Exception:
        pass


def update_strategy_position(code, direction, volume, trade_price=None):
    s = str(code).strip()
    if '.' in s:
        a, b = s.rsplit('.', 1)
        norm = _norm_symbol_for_position(a, b)
    else:
        norm = str(s).upper()
    if norm != SYMBOL.upper():
        return
    key = _strategy_store_key()
    if key not in gvar.strategy_position:
        gvar.strategy_position[key] = {'volume': 0, 'buy_cost': 0.0}
    st = gvar.strategy_position[key]
    v = int(st.get('volume', 0) or 0)
    c = float(st.get('buy_cost', 0) or 0)
    vol = int(volume)
    was_flat = v <= 0
    if direction.upper() == 'BUY':
        tp = float(trade_price or 0)
        st['volume'] = v + vol
        st['buy_cost'] = c + vol * tp if tp > 0 else c
    else:
        sold = min(vol, v) if v > 0 else vol
        if v > 0 and c > 0 and sold > 0:
            st['buy_cost'] = max(0.0, c - sold * (c / float(v)))
        st['volume'] = v - sold
        if st['volume'] <= 0:
            _clear_trade_state()
    if st['volume'] <= 0:
        del gvar.strategy_position[key]
    else:
        gvar.strategy_position[key] = _merge_trade_state_to_ledger_entry(st)
        if direction.upper() == 'BUY' and was_flat and int((gvar.trade_state or {}).get('base_volume', 0) or 0) <= 0:
            entry_px = float(trade_price or 0)
            if entry_px <= 0:
                entry_px = float(st.get('buy_cost', 0) or 0) / float(st['volume']) if st['volume'] else 0.0
            if entry_px > 0:
                _on_new_entry(entry_px, int(st['volume']))
    if getattr(gvar, 'use_oss_for_state', False):
        tp = float(trade_price or 0)
        sold = min(vol, v) if direction.upper() != 'BUY' and v > 0 else vol
        if direction.upper() == 'BUY' and tp > 0:
            gvar.strategy_available_cash = max(0.0, float(gvar.strategy_available_cash) - vol * tp)
        elif direction.upper() != 'BUY' and tp >= 0:
            gvar.strategy_available_cash = float(gvar.strategy_available_cash) + float(sold) * tp
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))
