#encoding:gbk
'''
015945 场外基金 — K012 风格日线回测（Tushare 取数，仅回测）

基于 vwap58820060m v6.1 逻辑精简：
- 短/长 VWAP + HHV 突破开多；空仓全仓买、止损全仓卖
- TRS 跟踪止损（收盘价锚价，TRS=60 即约 6%）
- T+1：买入当日不可卖，下一交易日起可卖

数据：Tushare fund_daily（无则回退 fund_nav）
QMT：回测主图选「日线」，标的 015945.OF；勿用于实盘。
Tushare：内嵌 HTTP DataApi（仅需 requests），不依赖本机 client.py 路径。
'''
import json
import os
import sys
import time as ttime
from datetime import datetime, timedelta
from functools import partial

import numpy as np
import pandas as pd
import requests

# ===========参数==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MONEY = 100000
STRATEGY_NAME = '015945K012daily'

TOKEN = '3664fe220cb675ae1661e7ad96c51e2592a0ef72c93d29da3d65b692'
# QMT 内置 tushare client.py；若不存在则回退内嵌 HTTP API
TUSHARE_CLIENT_PY = r'D:\迅投QMT实盘交易端_一创证券版\bin.x64\Lib\site-packages\tushare\pro\client.py'

SYMBOL = '015945.OF'
TS_CODE = '015945.OF'
CODE_LIST = [SYMBOL]

BAR_PERIOD = '1d'
FUND_MIN_LOT = 1
DATA_WARMUP_CALENDAR_DAYS = 400

POSITION_CASH_PCT = 1.0
MIN_TRADING_SESSIONS_AFTER_BUY = 1
LOG_SIGNAL = True

# QMT 回测面板未设起止日时留空；'-1' 时从主图 K 线推导
BACKTEST_START_YMD = ''
BACKTEST_END_YMD = ''


class K012Params(object):
    SIGNAL_LENGTH = 9
    N_LONG = 2
    RANGE_LENGTH = 6
    TRS_BASE_POINTS = 60


ENTRY_SIGNAL_MODE = 'short_above_long'
HHV_BREAKOUT_REL_EPS = 0.002
VWAP_CMP_EPS = 1e-6
USE_HHV_BREAKOUT = True
SCRIPT_VERSION = 'K012-015945-daily-tushare-v1.4'

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_FIXED = 11


class TushareDataApi(object):
    '''内嵌 Tushare Pro HTTP 客户端（与 tushare/pro/client.py 同源，QMT 无需安装 tushare）。'''

    def __init__(self, token, timeout=30):
        self._token = token
        self._timeout = timeout
        self._http_url = 'http://api.waditu.com/dataapi'

    def query(self, api_name, fields='', **kwargs):
        req_params = {
            'api_name': api_name,
            'token': self._token,
            'params': kwargs,
            'fields': fields,
        }
        url = self._http_url + '/' + api_name
        res = requests.post(url, json=req_params, timeout=self._timeout)
        result = json.loads(res.text)
        if result.get('code') != 0:
            raise Exception(result.get('msg', 'tushare error'))
        data = result.get('data') or {}
        columns = data.get('fields') or []
        items = data.get('items') or []
        return pd.DataFrame(items, columns=columns)

    def __getattr__(self, name):
        return partial(self.query, name)


def _candidate_tushare_client_paths():
    paths = []
    if TUSHARE_CLIENT_PY:
        paths.append(TUSHARE_CLIENT_PY)
    try:
        import importlib.util
        spec = importlib.util.find_spec('tushare.pro.client')
        if spec and spec.origin:
            paths.append(spec.origin)
    except Exception:
        pass
    exe = getattr(sys, 'executable', '') or ''
    if exe:
        base = os.path.dirname(exe)
        paths.append(os.path.join(base, 'Lib', 'site-packages', 'tushare', 'pro', 'client.py'))
    paths.append(r'D:\迅投QMT实盘交易端_一创证券版\bin.x64\Lib\site-packages\tushare\pro\client.py')
    paths.append(r'D:\pythonstrategy\Quantstrategy\Lib\site-packages\tushare\pro\client.py')
    seen = set()
    out = []
    for p in paths:
        p = os.path.normpath(str(p))
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _load_tushare_api():
    for client_py in _candidate_tushare_client_paths():
        if not client_py or not os.path.isfile(client_py):
            continue
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location('tushare.pro.client', client_py)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            log_info('[Tushare] 使用本地 client.py: %s' % client_py)
            return module.DataApi(token=TOKEN)
        except Exception as e:
            log_info('[Tushare] 加载 %s 失败: %s' % (client_py, e))
    log_info('[Tushare] 使用内嵌 HTTP DataApi（requests）')
    return TushareDataApi(token=TOKEN)


class GlobalVariable(object):
    pass


gvar = GlobalVariable()
gvar.is_backtest = True
gvar.pro = None
gvar.fund_df = None
gvar.trading_dates = []
gvar.last_bar_time = None
gvar.long_stop_trs = None
gvar.position_buy_date = None
gvar.last_sell_bar_dt = None
gvar.last_order_reason = ''
gvar.data_warned = False
gvar._hold_block_log_date = None
gvar.quick_trade = 0


def log_info(message):
    print(message)


def _context_date_ymd(val, label='date'):
    """QMT ContextInfo.start/end 可能是 int、毫秒时间戳或 YYYYMMDD 字符串。"""
    if val is None:
        raise ValueError('回测%s为空' % label)
    if isinstance(val, (int, float)):
        n = int(val)
        if n >= 10 ** 12:
            return datetime.fromtimestamp(n / 1000.0).strftime('%Y%m%d')
        if n >= 10 ** 9:
            return datetime.fromtimestamp(float(n)).strftime('%Y%m%d')
        s = str(n)
        if len(s) >= 8 and s[:8].isdigit():
            return s[:8]
    s = str(val).strip()
    if not s:
        raise ValueError('回测%s为空' % label)
    digits = s.replace('-', '').replace('/', '').replace(' ', '').replace(':', '')
    if digits.isdigit():
        if len(digits) >= 13:
            return datetime.fromtimestamp(int(digits[:13]) / 1000.0).strftime('%Y%m%d')
        if len(digits) >= 10:
            return datetime.fromtimestamp(int(digits[:10])).strftime('%Y%m%d')
        if len(digits) >= 8:
            return digits[:8]
    try:
        return pd.to_datetime(val).strftime('%Y%m%d')
    except Exception as e:
        raise ValueError('无法解析回测%s=%r: %s' % (label, val, e))




def _is_unset_backtest_date(val):
    if val is None:
        return True
    s = str(val).strip()
    if s in ('', '-1', '0'):
        return True
    try:
        if int(float(s)) < 0:
            return True
    except (TypeError, ValueError):
        pass
    return False


def _timetag_to_ymd(timetag):
    return timetag_to_datetime(timetag, '%Y%m%d')


def _chart_bar_count(ContextInfo):
    for name in ('bar_count', 'bar_total', 'all_bar_num', 'kline_count'):
        try:
            bc = int(getattr(ContextInfo, name, 0) or 0)
            if bc > 0:
                return bc
        except Exception:
            pass
    last_i = 0
    for i in range(50000):
        try:
            ContextInfo.get_bar_timetag(i + 1)
            last_i = i + 1
        except Exception:
            break
    return last_i + 1 if last_i >= 0 else 0


def _backtest_range_ymd(ContextInfo):
    start_raw = getattr(ContextInfo, 'start', None)
    end_raw = getattr(ContextInfo, 'end', None)
    if BACKTEST_START_YMD and BACKTEST_END_YMD:
        return str(BACKTEST_START_YMD)[:8], str(BACKTEST_END_YMD)[:8]
    if (not _is_unset_backtest_date(start_raw)) and (not _is_unset_backtest_date(end_raw)):
        return _context_date_ymd(start_raw, 'start'), _context_date_ymd(end_raw, 'end')

    bc = _chart_bar_count(ContextInfo)
    start_d = end_d = None
    if bc > 0:
        try:
            start_d = _timetag_to_ymd(ContextInfo.get_bar_timetag(0))
            end_d = _timetag_to_ymd(ContextInfo.get_bar_timetag(bc - 1))
        except Exception:
            start_d = end_d = None
    if not start_d or not end_d:
        end_d = datetime.now().strftime('%Y%m%d')
        start_d = (datetime.now() - timedelta(days=365 * 5)).strftime('%Y%m%d')
        log_info('[init] 回测起止未设置(%r,%r)，使用默认区间 %s~%s' % (start_raw, end_raw, start_d, end_d))
    else:
        log_info('[init] 回测起止未设置(%r,%r)，从主图K线推导 %s~%s (bars=%d)' % (start_raw, end_raw, start_d, end_d, bc))
    return start_d, end_d



def init(ContextInfo):
    if not TOKEN or TOKEN == '请填入自己Tushare的token':
        raise ValueError('请先填入 Tushare 有效 TOKEN')
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.is_backtest = ContextInfo.do_back_test
    if not gvar.is_backtest:
        raise ValueError('本策略仅支持 QMT 回测，请勿挂载实盘')
    gvar.pro = _load_tushare_api()
    gvar.quick_trade = 0
    gvar.last_bar_time = None
    gvar.long_stop_trs = None
    gvar.position_buy_date = None
    try:
        start_d, end_d = _backtest_range_ymd(ContextInfo)
    except ValueError as e:
        log_info('[init] ContextInfo.start=%r ContextInfo.end=%r' % (ContextInfo.start, ContextInfo.end))
        raise
    start_dt = datetime.strptime(start_d, '%Y%m%d')
    buf_start = (start_dt - timedelta(days=DATA_WARMUP_CALENDAR_DAYS)).strftime('%Y%m%d')
    log_info('[%s] 从 Tushare 加载 %s 日线 %s ~ %s …' % (SCRIPT_VERSION, TS_CODE, buf_start, end_d))
    gvar.fund_df = _load_fund_ohlcv_tushare(TS_CODE, buf_start, end_d)
    if gvar.fund_df is None or len(gvar.fund_df) < 30:
        raise ValueError('Tushare 基金日线不足，请检查 TS_CODE=%s 与 TOKEN 权限' % TS_CODE)
    gvar.trading_dates = list(gvar.fund_df.index.astype(str))
    log_info(
        '[%s] 回测 %s 日线 K012 | 资金=%s | 样本=%d 根 | TRS=%d‰ | 主图=日线'
        % (SCRIPT_VERSION, TS_CODE, ACCOUNT_MONEY, len(gvar.fund_df), K012Params.TRS_BASE_POINTS)
    )


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_k012(ContextInfo)


def _load_fund_ohlcv_tushare(ts_code, start_date, end_date, retry_count=5, pause_seconds=2):
    pro = gvar.pro
    if pro is None:
        return None
    for attempt in range(retry_count):
        try:
            raw = pro.fund_daily(ts_code=ts_code, start_date=start_date, end_date=end_date)
            if raw is not None and len(raw) > 0:
                df = raw.sort_values('trade_date').copy()
                df['trade_date'] = df['trade_date'].astype(str)
                df = df.set_index('trade_date')
                for col in ('open', 'high', 'low', 'close', 'vol', 'amount'):
                    if col not in df.columns:
                        df[col] = np.nan
                df = df.rename(columns={'vol': 'volume'})
                df = df[['open', 'high', 'low', 'close', 'volume', 'amount']].astype(float)
                log_info('[Tushare] fund_daily 共 %d 行' % len(df))
                return df
        except Exception as e:
            log_info('fund_daily 重试 %d/%d: %s' % (attempt + 1, retry_count, e))
            ttime.sleep(pause_seconds)
    for attempt in range(retry_count):
        try:
            raw = pro.fund_nav(ts_code=ts_code, start_date=start_date, end_date=end_date)
            if raw is not None and len(raw) > 0:
                df = raw.sort_values('nav_date').copy()
                df['trade_date'] = df['nav_date'].astype(str)
                df = df.set_index('trade_date')
                nav = df['unit_nav'].astype(float)
                out = pd.DataFrame({
                    'open': nav,
                    'high': nav,
                    'low': nav,
                    'close': nav,
                    'volume': 0.0,
                    'amount': 0.0,
                })
                log_info('[Tushare] fund_nav 回退共 %d 行（volume=0，VWAP 退化为收盘均值）' % len(out))
                return out
        except Exception as e:
            log_info('fund_nav 重试 %d/%d: %s' % (attempt + 1, retry_count, e))
            ttime.sleep(pause_seconds)
    return None


def _bar_end_time_str(ContextInfo):
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _trade_date_key_from_dt_str(dt_str):
    if not dt_str:
        return None
    s = str(dt_str).replace('-', '').replace(' ', '').replace(':', '')
    return s[:8] if len(s) >= 8 else None


def _min_bars():
    long_p = K012Params.SIGNAL_LENGTH * K012Params.N_LONG
    return max(long_p, K012Params.RANGE_LENGTH + 1) + 15


def _fetch_ohlcv(end_time_str, count):
    df = gvar.fund_df
    if df is None or len(df) == 0:
        return None
    end_d = _trade_date_key_from_dt_str(end_time_str)
    if not end_d:
        return None
    sub = df[df.index <= end_d]
    if len(sub) < 1:
        return None
    return sub.tail(max(count, 1)).copy()


def _df_add_vol_shares(df):
    out = df.copy()
    v = out['volume'].fillna(0).astype(float)
    if v.sum() <= 0:
        out['vol_shares'] = 1.0
    else:
        out['vol_shares'] = v
    return out


def _rolling_vwap_close(df, period):
    v = df['vol_shares'].astype(float)
    pv = df['close'].astype(float) * v
    num = pv.rolling(window=period, min_periods=period).sum()
    den = v.rolling(window=period, min_periods=period).sum()
    out = num / den.replace(0, np.nan)
    if out.isna().all():
        return df['close'].rolling(window=period, min_periods=period).mean()
    return out.fillna(df['close'].rolling(window=period, min_periods=period).mean())


def _golden_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    ap, bp = float(short_s.iloc[-2]), float(long_s.iloc[-2])
    if np.isnan(a) or np.isnan(b) or np.isnan(ap) or np.isnan(bp):
        return False
    return (a > b + VWAP_CMP_EPS) and (ap <= bp + VWAP_CMP_EPS)


def _short_vwap_above_long(short_s, long_s):
    if len(short_s) < 1 or len(long_s) < 1:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    if np.isnan(a) or np.isnan(b):
        return False
    return a >= b - VWAP_CMP_EPS


def _entry_trend_ok(short_v, long_v):
    if str(ENTRY_SIGNAL_MODE).lower() in ('short_above_long', 'above', 'trend'):
        return _short_vwap_above_long(short_v, long_v)
    return _golden_cross(short_v, long_v)


def _k012_open_reason_short(gc, trend_ok, breakout_ok):
    bits = []
    if str(ENTRY_SIGNAL_MODE).lower() in ('short_above_long', 'above', 'trend'):
        if trend_ok:
            bits.append('短VWAP≥长VWAP')
    else:
        if gc:
            bits.append('金叉')
        elif trend_ok:
            bits.append('趋势')
    if breakout_ok:
        bits.append('突破前高')
    return '+'.join(bits) if bits else '开多'


def trs_stop_long_anchor(close_px):
    return float(close_px) * (1.0 - K012Params.TRS_BASE_POINTS / 1000.0)


def _raise_long_stop_trs(anchor):
    try:
        a = float(anchor)
    except (TypeError, ValueError):
        return
    prev = gvar.long_stop_trs
    if prev is not None:
        a = max(float(prev), a)
    gvar.long_stop_trs = round(a, 4)


def _clear_long_stop_trs():
    gvar.long_stop_trs = None


def _trading_sessions_after_buy(buy_d, cur_d):
    if not buy_d or not cur_d:
        return 0
    buy_d = str(buy_d)[:8]
    cur_d = str(cur_d)[:8]
    if cur_d <= buy_d:
        return 0
    cnt = 0
    for d in gvar.trading_dates:
        if buy_d < d <= cur_d:
            cnt += 1
    return cnt


def _sell_min_hold_ok(dt_str):
    buy_d = gvar.position_buy_date
    if not buy_d:
        return True
    cur = _trade_date_key_from_dt_str(dt_str)
    if not cur:
        return True
    try:
        need = max(1, int(MIN_TRADING_SESSIONS_AFTER_BUY))
    except (TypeError, ValueError):
        need = 1
    return _trading_sessions_after_buy(buy_d, cur) >= need


def _mark_sell_bar(dt_str):
    if dt_str:
        gvar.last_sell_bar_dt = str(dt_str)


def _buy_blocked_after_sell_same_bar(dt_str):
    ls = getattr(gvar, 'last_sell_bar_dt', None)
    return bool(ls and dt_str and str(ls) == str(dt_str))


def _position_row_code(p):
    c = getattr(p, 'm_strInstrumentID', '') or ''
    ex = getattr(p, 'm_strExchangeID', '') or ''
    s = (str(c) + '.' + str(ex)).upper()
    return s.replace('XSHE', 'SZ').replace('XSHG', 'SH')


def _find_position_row():
    try:
        sym_u = SYMBOL.upper()
        for p in get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []:
            if _position_row_code(p) == sym_u:
                return p
    except Exception:
        pass
    return None


def _position_volume():
    p = _find_position_row()
    if not p:
        return 0
    return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)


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
    cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
    if cash <= 0:
        log_info('[%s] 买入跳过：可用资金不足' % SCRIPT_VERSION)
        return
    volume = int(cash / px_f / FUND_MIN_LOT) * FUND_MIN_LOT
    if volume < FUND_MIN_LOT:
        log_info('[%s] 买入跳过：资金不足最小申购单位' % SCRIPT_VERSION)
        return
    prx = round(px_f, 4)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
        PRTYPE_FIXED, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo,
    )
    rs = (gvar.last_order_reason or '开多').strip()
    log_info('成交回报 买入 %d份 @%.4f | %s' % (volume, px_f, rs))


def _sell_all(ContextInfo, volume, reason, ref_close_px):
    if volume < FUND_MIN_LOT:
        return
    gvar.last_order_reason = str(reason or '平仓').strip()
    ts = gvar.last_bar_time or '-'
    log_info('%s 平仓 %s' % (ts, gvar.last_order_reason))
    try:
        prx = round(float(ref_close_px), 4)
    except (TypeError, ValueError):
        prx = 0.0
    if prx <= 0:
        log_info('[%s] 卖出跳过：收盘价无效' % SCRIPT_VERSION)
        return
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
        PRTYPE_FIXED, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo,
    )
    log_info('成交回报 卖出 %d份 @%.4f | %s' % (volume, prx, gvar.last_order_reason))


def _run_once_k012(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return
    need = _min_bars()
    df0 = _fetch_ohlcv(dt_str, max(need, 200))
    if df0 is None or len(df0) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            got = len(df0) if df0 is not None else 0
            log_info('K012 数据不足 need=%d got=%s code=%s' % (need, got, TS_CODE))
        return
    gvar.last_bar_time = dt_str

    df = _df_add_vol_shares(df0)
    short_p = K012Params.SIGNAL_LENGTH
    long_p = K012Params.SIGNAL_LENGTH * K012Params.N_LONG
    short_v = _rolling_vwap_close(df, short_p)
    long_v = _rolling_vwap_close(df, long_p)

    close_px = float(df['close'].iloc[-1])
    low_px = float(df['low'].iloc[-1])
    high_prev = float(df['high'].iloc[-(K012Params.RANGE_LENGTH + 1): -1].max())

    gc = _golden_cross(short_v, long_v)
    trend_ok = _entry_trend_ok(short_v, long_v)
    thr_hhv = high_prev * (1.0 - HHV_BREAKOUT_REL_EPS)
    breakout_ok = close_px > thr_hhv if USE_HHV_BREAKOUT else True
    long_cond = trend_ok and breakout_ok

    if LOG_SIGNAL:
        log_info(
            '[%s] %s 日收盘 开多=%s | 短≥长=%s 突破=%s 收=%.4f'
            % (SCRIPT_VERSION, dt_str[:8], long_cond, trend_ok, breakout_ok, close_px)
        )

    pos_vol = _position_volume()

    if pos_vol > 0:
        _raise_long_stop_trs(trs_stop_long_anchor(close_px))
        if low_px <= gvar.long_stop_trs:
            gvar.last_order_reason = '跟踪止损'
            if _sell_min_hold_ok(dt_str):
                sell_vol = int(pos_vol / FUND_MIN_LOT) * FUND_MIN_LOT
                if sell_vol >= FUND_MIN_LOT:
                    _sell_all(ContextInfo, sell_vol, gvar.last_order_reason, close_px)
                    _mark_sell_bar(dt_str)
                    _clear_long_stop_trs()
                    gvar.position_buy_date = None
                    return
            else:
                cur_d = _trade_date_key_from_dt_str(dt_str) or '-'
                if gvar._hold_block_log_date != cur_d:
                    gvar._hold_block_log_date = cur_d
                    buy_d = gvar.position_buy_date or '-'
                    sess = _trading_sessions_after_buy(buy_d, cur_d)
                    need_sess = max(1, int(MIN_TRADING_SESSIONS_AFTER_BUY))
                    log_info(
                        '[%s] 跟踪止损暂缓：买入日%s 当前%s 已过%d个交易日(须%d,T+1不可卖)'
                        % (SCRIPT_VERSION, buy_d, cur_d, sess, need_sess)
                    )

    pos_vol = _position_volume()
    if pos_vol <= 0:
        _clear_long_stop_trs()

    if long_cond and pos_vol <= 0:
        if _buy_blocked_after_sell_same_bar(dt_str):
            log_info('[%s] %s 卖出当根不买，跳过开仓' % (SCRIPT_VERSION, dt_str[:8]))
        else:
            open_reason = _k012_open_reason_short(gc, trend_ok, breakout_ok)
            log_info('%s 开仓 %s' % (dt_str[:8], open_reason))
            gvar.last_order_reason = open_reason
            _try_buy(ContextInfo, close_px)
            if _position_volume() > 0:
                gvar.position_buy_date = _trade_date_key_from_dt_str(dt_str)
                _raise_long_stop_trs(trs_stop_long_anchor(close_px))
            else:
                log_info('[%s] 买入未成交或持仓仍为0' % SCRIPT_VERSION)
