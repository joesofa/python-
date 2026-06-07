# encoding:gbk
'''
515880 医药 ETF — Trend Finder Tiger + 自适应 ATR 跟踪止损（QMT 回测/实盘一体）

原 Backtrader 逻辑迁移：
- 通道周期 N：前一根已收盘 K 上的 Highest(high,N) / Lowest(low,N) 作为上下轨参考；
- 空仓：本根收盘价突破上一根对应上轨 → 买入；
- 持仓：移动跟踪止损——记录持仓以来最高价 trend_max，止损价 = trend_max - ATR×倍数（倍数随 ADX 自适应）。
- 14 周期 ATR 衡量波动；14 周期 ADX 衡量趋势强度：ADX>强阈值 放宽倍数让利奔跑；ADX<弱阈值 收紧倍数保护本金；
  中间区间线性插值。收盘跌破上一根通道下轨 或 最低价跌破上述 ATR 止损线 → 卖出。

数据周期：与 `BAR_PERIOD` 一致（默认 60 分钟），回测/实盘主图请均选「60 分钟」。
回测：限价 = 当根收盘价；实盘：对手价。无持仓时 `trend_max_price` 仅内存维护（重启后首根有仓时用当日最高价初始化）。

实盘：handlebar 不交易，由定时器 `on_timer_trend_finder_60m` 驱动（与 vwap51588060m 相同模式）。

OSS（可选）：环境变量 `OSS_STATE_ENABLED=1` 且配置 `OSS_ACCESS_KEY_*` 等，与 vwap51588060m 同源 HTTP V1 签名；默认 prefix `trendfinder51588060m/`。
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

# =========== 参数 ==========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True

OSS_ACCESS_KEY_ID = (
    os.environ.get('OSS_ACCESS_KEY_ID', '')
    or os.environ.get('ALIYUN_ACCESS_KEY_ID', '')
    or ''
).strip()
OSS_ACCESS_KEY_SECRET = (
    os.environ.get('OSS_ACCESS_KEY_SECRET', '')
    or os.environ.get('ALIYUN_ACCESS_KEY_SECRET', '')
    or ''
).strip()
OSS_STATE_ENABLED = os.environ.get('OSS_STATE_ENABLED', '').strip().lower() in ('1', 'true', 'yes')
if OSS_STATE_ENABLED and not (OSS_ACCESS_KEY_ID and OSS_ACCESS_KEY_SECRET):
    OSS_STATE_ENABLED = False
OSS_BUCKET_NAME = os.environ.get('OSS_BUCKET_NAME', 'quantstategy-fwh').strip()
OSS_ENDPOINT = (
    os.environ.get('OSS_ENDPOINT', '').strip()
    or ('https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com')
)
PROXY_ENABLED = os.environ.get('PROXY_ENABLED', '').strip().lower() in ('1', 'true', 'yes')
PROXY_URL = (os.environ.get('PROXY_URL', 'http://127.0.0.1:8899').strip() or 'http://127.0.0.1:8899')
OSS_OBJECT_PREFIX = os.environ.get('OSS_OBJECT_PREFIX', 'trendfinder51588060m/').strip()
if OSS_OBJECT_PREFIX and not OSS_OBJECT_PREFIX.endswith('/'):
    OSS_OBJECT_PREFIX += '/'

STRATEGY_NAME = '515880TrendFinderATR'
ORDER_TIMEOUT = 10

SYMBOL = '588200.SH'
CODE_LIST = [SYMBOL]


class TrendFinderParams(object):
    CHANNEL_PERIOD = 20
    ATR_PERIOD = 14
    ADX_PERIOD = 14
    # ADX 阈值：> ADX_STRONG 视为强趋势；< ADX_WEAK 视为震荡
    ADX_STRONG = 25.0
    ADX_WEAK = 20.0
    # ATR 止损倍数：强趋势放宽、震荡收紧；ADX 在弱~强之间线性插值；ADX 无效时用 ATR_MULT_BASE
    ATR_MULT_BASE = 2.5
    ATR_MULT_STRONG_TREND = 3.25
    ATR_MULT_CHOPPY = 1.65
    # 兼容旧名：未参与 ADX 映射时等价于 ATR_MULT_BASE
    ATR_MULT = ATR_MULT_BASE


BAR_PERIOD = '60m'

DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

POSITION_CASH_PCT = 1.0
LOG_EACH_BAR_CLOSE = True

SCRIPT_VERSION = 'TrendFinder-ATR-ADX-60m-v2'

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
gvar._trendfinder_warned_barpos_ts = False
gvar.trend_max_price = None
gvar.last_order_reason = ''
gvar.oss_key_position = None
gvar.oss_key_tradelog = None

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
        print('[OSS-REQ] GET %s' % url)
        hdrs = _oss_sign_v1('GET', key)
        r = requests.get(url, headers=hdrs, timeout=15)
        print('[OSS-RSP] GET %s status=%d' % (url, r.status_code))
        if r.status_code == 404:
            return ''
        r.raise_for_status()
        return r.content.decode('utf-8', errors='replace')
    except Exception as e:
        print('[OSS-ERR] GET %s -> %s' % (_oss_url(key), e))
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
    print('[OSS-REQ] PUT %s' % url)
    hdrs = _oss_sign_v1('PUT', key, content_type=content_type)
    r = requests.put(url, headers=hdrs, data=body, timeout=30)
    print('[OSS-RSP] PUT %s status=%d' % (url, r.status_code))
    if r.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d' % (key, r.status_code))
    return True


def _oss_append_tradelog_line(fragment):
    key = getattr(gvar, 'oss_key_tradelog', None) or (OSS_OBJECT_PREFIX + 'tradelog.txt')
    old = _oss_read_utf8_body(key)
    if isinstance(fragment, bytes):
        fragment = fragment.decode('utf-8', errors='replace')
    new_line = '[%s] %s\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), fragment)
    _oss_put_utf8_body(key, old + new_line, 'text/plain')


def _init_oss_for_strategy():
    import socket
    from urllib.parse import urlparse as _urlparse
    proxy_str = PROXY_URL if PROXY_ENABLED else OSS_ENDPOINT
    proxy_host = '127.0.0.1'
    proxy_port = 8899
    try:
        parsed = _urlparse(proxy_str)
        proxy_host = parsed.hostname or '127.0.0.1'
        if PROXY_ENABLED:
            proxy_port = parsed.port or 8899
        else:
            if parsed.port is not None:
                proxy_port = int(parsed.port)
            elif (parsed.scheme or '').lower() == 'https':
                proxy_port = 443
            else:
                proxy_port = 80
        if PROXY_ENABLED and proxy_host not in ('127.0.0.1', 'localhost'):
            print(
                '[OSS-警告] 代理主机为 %s，一创 QMT 常拦截非公网 IP；请改为 127.0.0.1 且在本机启动 oss_proxy。'
                % proxy_host
            )
        s = socket.socket()
        s.settimeout(5)
        s.connect((proxy_host, proxy_port))
        s.close()
        print('[OSS-诊断] socket连接 %s:%d 成功' % (proxy_host, proxy_port))
    except Exception as e:
        print('[OSS-诊断] socket连接 %s:%d 失败: %s' % (proxy_host, proxy_port, e))
    gvar.oss_key_position = OSS_OBJECT_PREFIX + 'position.json'
    gvar.oss_key_tradelog = OSS_OBJECT_PREFIX + 'tradelog.txt'
    print('[OSS] 状态读写已启用 prefix=%s' % OSS_OBJECT_PREFIX)


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.trend_max_price = None
    gvar.ohlcv_fetch_diag = False
    gvar.bar_time_warned = False
    gvar._trendfinder_warned_barpos_ts = False

    if gvar.is_backtest:
        log_info(
            '[%s] 回测 TrendFinder+自适应ATR | N=%d ATR=%d ADX=%d | ADX>%.0f 倍数=%.2f ADX<%.0f 倍数=%.2f 中间线性 | SYMBOL=%s BAR_PERIOD=%s 资金=%s'
            % (
                SCRIPT_VERSION,
                TrendFinderParams.CHANNEL_PERIOD,
                TrendFinderParams.ATR_PERIOD,
                TrendFinderParams.ADX_PERIOD,
                TrendFinderParams.ADX_STRONG,
                TrendFinderParams.ATR_MULT_STRONG_TREND,
                TrendFinderParams.ADX_WEAK,
                TrendFinderParams.ATR_MULT_CHOPPY,
                SYMBOL,
                BAR_PERIOD,
                ACCOUNT_MONEY,
            )
        )
        log_info(
            '[%s] 请确认：QMT 回测主图周期为「60 分钟」，与 BAR_PERIOD=%s 一致。'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[%s] 实盘 TrendFinder+ATR | %s' % (SCRIPT_VERSION, SYMBOL))
        log_info(
            '[%s] 请确认：图表周期为「60 分钟」，与 BAR_PERIOD=%s 一致。'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_trend_finder_60m', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


def _wilder_atr_series(df, period):
    h = df['high'].astype(float).values
    l = df['low'].astype(float).values
    c = df['close'].astype(float).values
    n = len(c)
    pc = np.empty(n, dtype=float)
    pc[0] = c[0]
    pc[1:] = c[:-1]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    atr = np.full(n, np.nan, dtype=float)
    if n < period:
        return pd.Series(atr, index=df.index)
    atr[period - 1] = float(np.mean(tr[:period]))
    for i in range(period, n):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / float(period)
    return pd.Series(atr, index=df.index)


def _wilder_smooth_same_as_atr(arr, period):
    """与 _wilder_atr_series 相同：首值=前 period 根简单均值，其后 Wilder 递推。"""
    n = len(arr)
    sm = np.full(n, np.nan, dtype=float)
    if n < period:
        return sm
    sm[period - 1] = float(np.mean(arr[:period]))
    for i in range(period, n):
        sm[i] = (sm[i - 1] * (period - 1) + arr[i]) / float(period)
    return sm


def _adx_series(df, period):
    """
    Wilder 风格 ADX（周期与 ATR 一致便于同源平滑）。
    返回与 df 对齐的 Series，前段为 NaN 直至指标稳定。
    """
    h = df['high'].astype(float).values
    l = df['low'].astype(float).values
    n = len(h)
    plus_dm = np.zeros(n, dtype=float)
    minus_dm = np.zeros(n, dtype=float)
    for i in range(1, n):
        up_move = h[i] - h[i - 1]
        down_move = l[i - 1] - l[i]
        if up_move > down_move and up_move > 0:
            plus_dm[i] = up_move
        if down_move > up_move and down_move > 0:
            minus_dm[i] = down_move

    atr_line = _wilder_atr_series(df, period)
    atr_v = atr_line.values
    sm_plus = _wilder_smooth_same_as_atr(plus_dm, period)
    sm_minus = _wilder_smooth_same_as_atr(minus_dm, period)

    plus_di = np.full(n, np.nan, dtype=float)
    minus_di = np.full(n, np.nan, dtype=float)
    m = np.isfinite(atr_v) & (atr_v > 1e-12)
    plus_di[m] = 100.0 * sm_plus[m] / atr_v[m]
    minus_di[m] = 100.0 * sm_minus[m] / atr_v[m]

    dx = np.full(n, np.nan, dtype=float)
    s = plus_di + minus_di
    m2 = np.isfinite(s) & (np.abs(s) > 1e-12)
    dx[m2] = 100.0 * np.abs(plus_di[m2] - minus_di[m2]) / s[m2]

    adx = np.full(n, np.nan, dtype=float)
    start = 2 * period - 2
    if start >= n:
        return pd.Series(adx, index=df.index)
    seg = dx[period - 1 : 2 * period - 1]
    if not np.any(np.isfinite(seg)):
        return pd.Series(adx, index=df.index)
    _first = float(np.nanmean(seg))
    if not (_first == _first):
        return pd.Series(adx, index=df.index)
    adx[start] = _first
    for i in range(start + 1, n):
        if np.isfinite(dx[i]):
            adx[i] = (adx[i - 1] * (period - 1) + dx[i]) / float(period)
        else:
            adx[i] = adx[i - 1]
    return pd.Series(adx, index=df.index)


def _adaptive_atr_mult_from_adx(adx_v):
    """ADX>强阈值 → 放宽倍数；ADX<弱阈值 → 收紧倍数；中间线性插值；无效则用 ATR_MULT_BASE。"""
    p = TrendFinderParams
    base = float(p.ATR_MULT_BASE)
    if adx_v is None or not (adx_v == adx_v) or adx_v <= 0:
        return base
    adx_f = float(adx_v)
    s_hi = float(p.ADX_STRONG)
    s_lo = float(p.ADX_WEAK)
    m_hi = float(p.ATR_MULT_STRONG_TREND)
    m_lo = float(p.ATR_MULT_CHOPPY)
    if adx_f >= s_hi:
        return m_hi
    if adx_f <= s_lo:
        return m_lo
    span = max(1e-9, s_hi - s_lo)
    t = (adx_f - s_lo) / span
    return m_lo + t * (m_hi - m_lo)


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
            df_q = _fetch_ohlcv(ContextInfo, now_s, div_type, 48)
            if df_q is not None and len(df_q) >= 1:
                return _bar_index_to_dt_str(df_q.index[-1])
        except Exception as e:
            if not gvar.bar_time_warned:
                gvar.bar_time_warned = True
                log_info('实盘 _bar_end_time_str 取行情末根异常，将尝试 barpos: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        out = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
        if (not gvar.is_backtest) and (not getattr(gvar, '_trendfinder_warned_barpos_ts', False)):
            gvar._trendfinder_warned_barpos_ts = True
            log_info(
                '[%s] 实盘：K 线时间戳来自 barpos。若主图周期与 BAR_PERIOD=%s 不一致，请改为一致并确保 %s 行情可订阅。'
                % (SCRIPT_VERSION, BAR_PERIOD, SYMBOL)
            )
        return out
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
    ap = TrendFinderParams.ADX_PERIOD
    return TrendFinderParams.CHANNEL_PERIOD + 2 * ap + 25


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
            log_info('get_market_data_ex 有返回但无匹配品种：keys=%s 期望=%s' % (list(data.keys())[:8], SYMBOL))
        return None
    return _sort_df_time_asc(df)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_trend_finder(ContextInfo)


def on_timer_trend_finder_60m(ContextInfo):
    if gvar.is_backtest:
        return
    _run_once_trend_finder(ContextInfo)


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


def _run_once_trend_finder(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return

    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    need = _min_bars()
    df0 = _fetch_ohlcv(ContextInfo, dt_str, div_type, max(need, 200))
    if df0 is None or len(df0) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            got = len(df0) if df0 is not None else 0
            log_info('TrendFinder 数据不足 need=%d got=%s BAR_PERIOD=%s code=%s' % (need, got, BAR_PERIOD, CODE_LIST))
            log_info('排障：①主图/回测须与 BAR_PERIOD 一致。②补充 515880 历史 K 线。③代码与 SYMBOL 一致。')
        return

    cp = TrendFinderParams.CHANNEL_PERIOD
    ap = TrendFinderParams.ATR_PERIOD
    adx_p = TrendFinderParams.ADX_PERIOD
    atr_s = _wilder_atr_series(df0, ap)
    adx_s = _adx_series(df0, adx_p)
    hh = df0['high'].rolling(cp, min_periods=cp).max().shift(1)
    ll = df0['low'].rolling(cp, min_periods=cp).min().shift(1)

    if pd.isna(hh.iloc[-1]) or pd.isna(ll.iloc[-1]) or pd.isna(atr_s.iloc[-1]):
        if not gvar.data_warned:
            gvar.data_warned = True
            log_info('[%s] 通道或 ATR 仍为 NaN，请增加历史根数。' % SCRIPT_VERSION)
        return

    gvar.last_bar_time = dt_str

    close_px = float(df0['close'].iloc[-1])
    low_px = float(df0['low'].iloc[-1])
    high_px = float(df0['high'].iloc[-1])
    prev_highest = float(hh.iloc[-1])
    prev_lowest = float(ll.iloc[-1])
    atr_now = float(atr_s.iloc[-1])
    adx_last = adx_s.iloc[-1]
    adx_f = float(adx_last) if pd.notna(adx_last) else float('nan')
    mult_eff = _adaptive_atr_mult_from_adx(adx_f if adx_f == adx_f else None)
    stop_distance = atr_now * mult_eff

    pos_vol = _position_volume()

    if LOG_EACH_BAR_CLOSE:
        mx = gvar.trend_max_price if gvar.trend_max_price is not None else float('nan')
        adx_str = '%.2f' % adx_f if adx_f == adx_f else 'nan'
        log_info(
            '[%s] %s 收=%.3f 上轨_ref=%.3f 下轨_ref=%.3f ATR=%.4f ADX=%s 止损倍数=%.3f 止损距=%.4f 持仓=%d trend_max=%s'
            % (
                SCRIPT_VERSION,
                dt_str,
                close_px,
                prev_highest,
                prev_lowest,
                atr_now,
                adx_str,
                mult_eff,
                stop_distance,
                pos_vol,
                mx,
            )
        )

    if pos_vol >= 100:
        if gvar.trend_max_price is None:
            gvar.trend_max_price = high_px
        else:
            gvar.trend_max_price = max(float(gvar.trend_max_price), high_px)
        stop_price = float(gvar.trend_max_price) - stop_distance
        exit_ch = close_px < prev_lowest
        exit_atr = low_px < stop_price
        if exit_ch or exit_atr:
            gvar.last_order_reason = '跌破通道下轨' if exit_ch else 'ATR自适应移动止损'
            if gvar.is_backtest:
                sell_vol = pos_vol
            else:
                cap = _live_max_sell_shares_for_initial_cap(close_px)
                if cap < 100:
                    log_info('[%s] 平仓：初始资金对应可卖不足一手，跳过' % SCRIPT_VERSION)
                    sell_vol = 0
                else:
                    sell_vol = min(pos_vol, cap)
                    sell_vol = int(sell_vol / 100) * 100
                    if sell_vol < 100:
                        sell_vol = 0
                    elif sell_vol < pos_vol:
                        log_info(
                            '[%s] 实盘按资金上限卖出 %d 股（持仓 %d）'
                            % (SCRIPT_VERSION, sell_vol, pos_vol)
                        )
            if sell_vol >= 100:
                _sell_all(ContextInfo, sell_vol, gvar.last_order_reason, close_px)

    pos_vol = _position_volume()
    if pos_vol < 100:
        gvar.trend_max_price = None

    if pos_vol < 100 and close_px > prev_highest:
        gvar.last_order_reason = '突破通道上轨'
        log_info('%s 开仓 %s' % (dt_str, gvar.last_order_reason))
        _try_buy(ContextInfo, close_px)
        if gvar.is_backtest and _position_volume() < 100:
            log_info('[%s] 买入后持仓仍为 0（回测可能未撮合）' % SCRIPT_VERSION)
        elif _position_volume() >= 100 and gvar.trend_max_price is None:
            gvar.trend_max_price = close_px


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

    if gvar.is_backtest:
        cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
    else:
        cap_total = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
        used_cost = _get_strategy_buy_cost()
        if cap_total > 0 and used_cost >= cap_total - 0.01:
            log_info('[%s] 买入跳过：已达成本上限' % SCRIPT_VERSION)
            return
        room = max(0.0, cap_total - used_cost) if cap_total > 0 else float('inf')
        if ACCOUNT_MODE.upper() == 'MONEY':
            if cap_total > 0:
                cash = 0.999 * min(available, room)
            else:
                cash = 0.999 * available
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            base = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
            if cap_total > 0:
                cash = min(base, room)
            else:
                cash = base
    if cash <= 0:
        log_info('[%s] 买入跳过：可用资金不足' % SCRIPT_VERSION)
        return
    volume = int(cash / px_f / 100) * 100
    if volume < 100:
        log_info('[%s] 买入跳过：不足一手或已达成本上限' % SCRIPT_VERSION)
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
    rs = (getattr(gvar, 'last_order_reason', '') or '开多').strip()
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
    if gvar.is_backtest:
        return
    if OSS_STATE_ENABLED and hasattr(gvar, 'oss_key_tradelog') and gvar.oss_key_tradelog:
        try:
            _oss_append_tradelog_line(str(message))
        except Exception:
            pass
        return
    if (not BROKER_FORBIDS_FILE_IO) and (gvar.tradelog_file is not None):
        try:
            ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write('[%s] %s\n' % (ts, message))
        except Exception as e:
            print('写日志失败: %s' % e)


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
        log_info('禁止文件IO，不写本地持仓/日志')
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
    if OSS_STATE_ENABLED and hasattr(gvar, 'oss_key_position') and gvar.oss_key_position:
        try:
            text = _oss_read_utf8_body(gvar.oss_key_position)
            if text:
                gvar.strategy_position = json.loads(text)
                for _k, v in list((gvar.strategy_position or {}).items()):
                    if isinstance(v, dict) and 'buy_cost' not in v:
                        v['buy_cost'] = 0.0
                return
            gvar.strategy_position = {}
            return
        except Exception as e:
            print('[OSS] load_strategy_position 读取失败: %s，回退本地' % e)
    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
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
    if gvar.is_backtest:
        return
    if OSS_STATE_ENABLED and hasattr(gvar, 'oss_key_position') and gvar.oss_key_position:
        try:
            _oss_put_utf8_body(
                gvar.oss_key_position,
                json.dumps(gvar.strategy_position, ensure_ascii=False),
                'application/json',
            )
            return
        except Exception as e:
            print('[OSS] save_strategy_position PUT 失败: %s' % e)
    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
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
        save_strategy_position()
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
                    tick_map = ContextInfo.get_full_tick([SYMBOL])
                    lp = float(tick_map[SYMBOL]['lastPrice']) if tick_map and SYMBOL in tick_map else 0.0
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
