#encoding:gbk
'''
策略：进阶版 RUMI + KRange 自适应跟踪止损（QMT 回测 + 实盘 + OSS 账本）

趋势（RUMI 进阶）：
  OS  = SMA(CLOSE, LengthS) / WMA(CLOSE, LengthL)
  AOS = SMA(OS, LengthOS)
  多头进场：AOS 上穿近 HI_AOS_PERIOD 日 AOS 高点（CrossOver(AOS, hi_aos)）
  空头信号：AOS 下穿近 LO_AOS_PERIOD 日 AOS 低点（CrossUnder(AOS, lo_aos)）→ 仅作平多

离场（KRange 自适应）：
  初始止损：进场 K 最低价 - ATR × ATR_INIT_MULT
  跟踪止损：只上移不下移；距离 = ATR × ATR_TRAIL_MULT × (2 - ER_adj)
  ER（效率比率）衡量趋势质量；RSI 超买收紧 ER、超卖放宽 ER
  最低价触及移动止损线即平仓

实盘：OSS position.json（_available_cash、持仓、_trail_stop）；不读柜台 POSITION 决策
环境变量：OSS_ACCESS_KEY_ID、OSS_ACCESS_KEY_SECRET（或 ALIYUN_*）
标的默认 159949.SZ；主图周期与 BAR_PERIOD 一致（默认 60m）
'''

get_trade_detail_data = globals().get('get_trade_detail_data', lambda *a, **k: [])
passorder = globals().get('passorder', lambda *a, **k: None)
cancel = globals().get('cancel', lambda *a, **k: None)
timetag_to_datetime = globals().get('timetag_to_datetime', lambda *a, **k: '')
download_history_data = globals().get('download_history_data', lambda *a, **k: None)

import os
import json
import hmac
import hashlib
import base64
import datetime as _dt
import time as ttime
import requests
import numpy as np
import pandas as pd
from datetime import datetime, time, timedelta

# =========== 账户与标的 ===========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0
ORDER_TIMEOUT = 60
STRATEGY_PATH = r'D:\迅投QMT实盘交易端_一创证券版\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = 'RUMIAdv159949'
STOCK_CODE = '159949.SZ'
SCRIPT_VERSION = 'RUMIAdv159949-v2.4'

# RUMI 进阶参数（rumi_adv_60m_param_search.py 全网格 14400 组 @ 15994960m.csv）
LENGTH_S = 10          # 快线 SMA
LENGTH_L = 20          # 慢线 WMA
LENGTH_OS = 15         # AOS 平滑
HI_AOS_PERIOD = 15     # AOS 突破高点窗口
LO_AOS_PERIOD = 25     # AOS 跌破低点窗口

# KRange / ATR / ER / RSI（止损偏宽：减少震荡洗出）
ATR_PERIOD = 14
ATR_INIT_MULT = 2.5       # 初始止损 = 进场K低 - ATR×此值（越大越宽）
ATR_TRAIL_MULT = 3.5       # 跟踪止损距离基数（越大越宽）
TRAIL_ER_SCALE = 2.8       # 跟踪距离 = ATR_TRAIL×ATR×max(TRAIL_DIST_FLOOR, TRAIL_ER_SCALE-ER_adj)
TRAIL_DIST_FLOOR = 1.3     # 跟踪距离下限系数，避免强趋势时止损贴太近
ER_PERIOD = 10
RSI_PERIOD = 14
RSI_OVERBOUGHT = 70.0
RSI_OVERSOLD = 30.0
ER_RSI_WEIGHT = 0.25       # 降低 RSI 对 ER 的收紧力度

BAR_PERIOD = '60m'
DOWNLOAD_START = '20230101'

# OSS
OSS_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = os.environ.get('OSS_ACCESS_KEY_ID') or os.environ.get('ALIYUN_ACCESS_KEY_ID') or ''
OSS_ACCESS_KEY_SECRET = os.environ.get('OSS_ACCESS_KEY_SECRET') or os.environ.get('ALIYUN_ACCESS_KEY_SECRET') or ''
OSS_BUCKET_NAME = os.environ.get('OSS_BUCKET_NAME', 'quantstategy-fwh')
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_OBJECT_PREFIX = 'RUMIAdv159949/'
PROXY_ENABLED = False
PROXY_URL = 'http://127.0.0.1:8899'
OSS_POSITION_META_KEYS = (
    '_available_cash', '_trail_stop', '_entry_bar_low', 'live_last_bar_index',
)

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
ORDER_DIRECTION = {'BUY': 48, 'SELL': 49}
ORDER_STATUS = {
    'WAIT_REPORTING': 49, 'REPORTED': 50, 'REPORTED_CANCEL': 51,
    'PARTSUCC_CANCEL': 52, 'PART_CANCELED': 53, 'CANCELED': 54,
    'PART_SUCC': 55, 'SUCCEEDED': 56, 'JUNK': 57,
}


class GlobalVariable(object):
    pass


gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.quick_trade = 0
gvar.strategy_position = {}
gvar.strategy_available_cash = float(ACCOUNT_MONEY)
gvar.use_oss_for_state = False
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
gvar._oss_position_last_blob = None
gvar._oss_position_deferred = False
gvar.canceling_order_id_list = []
gvar.live_data_last_index = None
gvar.trail_stop = None
gvar.entry_bar_low = None
gvar.live_sell_done_ymd = None


def _norm_code(code):
    return str(code).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')


def _reserved_position_key(code):
    c = str(code).strip()
    return c.startswith('_') or c in OSS_POSITION_META_KEYS


def log_info(msg):
    print(msg)
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    try:
        _oss_append_tradelog_line(msg)
    except Exception as e:
        print('[OSS] tradelog 失败: %s' % e)


# ---------- OSS HTTP ----------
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
        return (PROXY_URL + '/' + _quote(object_key, safe='/')) if object_key else PROXY_URL + '/'
    return (OSS_ENDPOINT + '/' + _quote(object_key, safe='/')) if object_key else OSS_ENDPOINT + '/'


def _oss_read_utf8_body(key):
    hdrs = _oss_sign_v1('GET', key)
    r = requests.get(_oss_url(key), headers=hdrs, timeout=15)
    if r.status_code == 404:
        return ''
    r.raise_for_status()
    return r.content.decode('utf-8', errors='replace')


def _oss_put_utf8_body(key, text, content_type='application/octet-stream'):
    if isinstance(text, bytes):
        text = text.decode('utf-8', errors='replace')
    body = text.encode('utf-8')
    if 'charset' not in (content_type or ''):
        content_type = (content_type or 'application/octet-stream') + '; charset=utf-8'
    hdrs = _oss_sign_v1('PUT', key, content_type=content_type)
    r = requests.put(_oss_url(key), headers=hdrs, data=body, timeout=30)
    if r.status_code not in (200, 204):
        raise RuntimeError('OSS PUT status=%d key=%s' % (r.status_code, key))


def _oss_append_tradelog_line(fragment):
    key = gvar.oss_key_tradelog
    old = _oss_read_utf8_body(key)
    _oss_put_utf8_body(key, old + '[%s] %s\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), fragment), 'text/plain')


def _init_oss_for_strategy():
    if not OSS_STATE_ENABLED or not OSS_ACCESS_KEY_ID or not OSS_ACCESS_KEY_SECRET:
        log_info('[OSS] 未配置密钥，实盘仅用内存账本')
        gvar.use_oss_for_state = False
        return
    gvar.oss_key_position = OSS_OBJECT_PREFIX + 'position.json'
    gvar.oss_key_tradelog = OSS_OBJECT_PREFIX + 'tradelog.txt'
    gvar.use_oss_for_state = True
    log_info('[OSS] 账本 prefix=%s version=%s' % (OSS_OBJECT_PREFIX, SCRIPT_VERSION))


def _ledger_hold_volume():
    target = _norm_code(STOCK_CODE)
    for k, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(k) or not isinstance(ent, dict):
            continue
        if _norm_code(k) == target:
            return int(ent.get('volume', 0) or 0)
    return 0


def _collect_strategy_position_dict():
    to_save = {}
    for code, pos in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(pos, dict):
            continue
        entry = {'volume': int(pos.get('volume', 0) or 0)}
        if pos.get('avg_cost'):
            entry['avg_cost'] = round(float(pos['avg_cost']), 4)
        to_save[code] = entry
    if getattr(gvar, 'use_oss_for_state', False) or not gvar.is_backtest:
        to_save['_available_cash'] = round(float(gvar.strategy_available_cash), 2)
        ts = getattr(gvar, 'trail_stop', None)
        if ts is not None and float(ts) > 0:
            to_save['_trail_stop'] = round(float(ts), 4)
        ebl = getattr(gvar, 'entry_bar_low', None)
        if ebl is not None and float(ebl) > 0:
            to_save['_entry_bar_low'] = round(float(ebl), 4)
        if gvar.live_data_last_index:
            to_save['live_last_bar_index'] = str(gvar.live_data_last_index)
    return to_save


def _position_json_blob(to_save):
    return json.dumps(to_save, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _oss_put_position_if_changed(to_save):
    blob = _position_json_blob(to_save)
    if blob == getattr(gvar, '_oss_position_last_blob', None):
        return False
    _oss_put_utf8_body(gvar.oss_key_position, blob, 'application/json; charset=utf-8')
    gvar._oss_position_last_blob = blob
    return True


def save_strategy_position(defer_oss=False):
    if gvar.is_backtest:
        return
    to_save = _collect_strategy_position_dict()
    if getattr(gvar, 'use_oss_for_state', False):
        if defer_oss:
            gvar._oss_position_deferred = True
            return
        gvar._oss_position_deferred = False
        if _oss_put_position_if_changed(to_save):
            log_info('[OSS] 已写入 position.json cash=%.2f trail=%s pos=%s' % (
                gvar.strategy_available_cash,
                getattr(gvar, 'trail_stop', None),
                gvar.strategy_position))
        return


def _flush_oss_position_deferred():
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if not getattr(gvar, '_oss_position_deferred', False):
        return
    try:
        if _oss_put_position_if_changed(_collect_strategy_position_dict()):
            log_info('[OSS] 延迟写入 position.json cash=%.2f' % gvar.strategy_available_cash)
        gvar._oss_position_deferred = False
    except Exception as e:
        log_info('[OSS] 写入失败: %s' % e)


def load_strategy_position():
    if gvar.is_backtest:
        gvar.strategy_position = {}
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        gvar.trail_stop = None
        gvar.entry_bar_low = None
        return
    if not getattr(gvar, 'use_oss_for_state', False):
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        return
    try:
        raw = _oss_read_utf8_body(gvar.oss_key_position).strip()
        if not raw:
            gvar.strategy_position = {}
            gvar.strategy_available_cash = float(ACCOUNT_MONEY)
            gvar.trail_stop = None
            gvar.entry_bar_low = None
            save_strategy_position()
            log_info('[OSS] 初始化账本 cash=%.0f' % ACCOUNT_MONEY)
            return
        data = json.loads(raw)
        gvar.strategy_position = {}
        gvar.strategy_available_cash = float(data.get('_available_cash', ACCOUNT_MONEY))
        ts = data.get('_trail_stop')
        gvar.trail_stop = float(ts) if ts is not None else None
        ebl = data.get('_entry_bar_low')
        gvar.entry_bar_low = float(ebl) if ebl is not None else None
        gvar.live_data_last_index = data.get('live_last_bar_index')
        for code, info in data.items():
            if _reserved_position_key(code) or not isinstance(info, dict):
                continue
            gvar.strategy_position[code] = dict(info)
        gvar._oss_position_last_blob = _position_json_blob(_collect_strategy_position_dict())
        log_info('[OSS] 加载账本 cash=%.2f trail=%s pos=%s' % (
            gvar.strategy_available_cash, gvar.trail_stop, gvar.strategy_position))
    except Exception as e:
        log_info('[OSS] 加载失败: %s' % e)
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)


def reload_strategy_position_from_oss():
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        load_strategy_position()


def _ledger_apply_buy(vol, px):
    code = STOCK_CODE
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0, 'avg_cost': 0.0}
    ent = gvar.strategy_position[code]
    old_v = int(ent.get('volume', 0) or 0)
    old_c = float(ent.get('avg_cost', 0) or 0)
    new_v = old_v + vol
    ent['avg_cost'] = (old_c * old_v + px * vol) / new_v if new_v > 0 else px
    ent['volume'] = new_v
    gvar.strategy_available_cash = max(0.0, float(gvar.strategy_available_cash) - vol * px)


def _ledger_apply_sell(vol, px):
    code = STOCK_CODE
    ent = gvar.strategy_position.get(code)
    if not ent:
        return
    sold = min(int(vol), int(ent.get('volume', 0) or 0))
    ent['volume'] = int(ent.get('volume', 0) or 0) - sold
    gvar.strategy_available_cash = float(gvar.strategy_available_cash) + sold * px
    if ent['volume'] <= 0:
        del gvar.strategy_position[code]
        gvar.trail_stop = None
        gvar.entry_bar_low = None


def _strategy_equity(price, hold_vol, cash):
    return max(0.0, float(cash) + int(hold_vol) * float(price))


def _max_shares_for_equity(equity, price):
    p = float(price)
    if p <= 0:
        return 0
    return int(0.999 * float(equity) / p / 100.0) * 100


# ---------- 指标 ----------
def _wma(series, period):
    '''WMA：纯 numpy 实现，避免 QMT 旧版 pandas rolling.apply 异常。'''
    period = int(period)
    if period <= 0:
        return pd.Series(np.nan, index=series.index)
    arr = series.astype(float).values
    out = np.full(len(arr), np.nan, dtype=float)
    weights = np.arange(1, period + 1, dtype=float)
    wsum = weights.sum()
    for i in range(period - 1, len(arr)):
        out[i] = np.dot(arr[i - period + 1:i + 1], weights) / wsum
    return pd.Series(out, index=series.index)


def _calc_atr(high, low, close, period):
    prev_close = close.shift(1)
    tr = pd.concat([
        (high - low).abs(),
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    return tr.rolling(int(period)).mean()


def _calc_er(close, period):
    period = int(period)
    change = (close - close.shift(period)).abs()
    volatility = close.diff().abs().rolling(period).sum()
    return change / volatility.replace(0, np.nan)


def _calc_rsi(close, period):
    period = int(period)
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def _rsi_adjust_er(er, rsi):
    if er is None or np.isnan(er):
        er = 0.5
    er = float(max(0.0, min(1.0, er)))
    rsi = float(rsi) if rsi is not None and not np.isnan(rsi) else 50.0
    w = float(ER_RSI_WEIGHT)
    if rsi >= RSI_OVERBOUGHT:
        er *= max(0.0, 1.0 - w * (rsi - RSI_OVERBOUGHT) / (100.0 - RSI_OVERBOUGHT))
    elif rsi <= RSI_OVERSOLD:
        er *= min(1.0, 1.0 + w * (RSI_OVERSOLD - rsi) / RSI_OVERSOLD)
    return max(0.0, min(1.0, er))


def calc_rumi_indicators(df):
    '''返回含 os/aos/hi_aos/lo_aos/atr/er/rsi 列的 DataFrame（与 df 同索引）。'''
    close = df['close'].astype(float)
    high = df['high'].astype(float)
    low = df['low'].astype(float)
    sma_s = close.rolling(int(LENGTH_S)).mean()
    wma_l = _wma(close, int(LENGTH_L))
    os_line = sma_s / wma_l.replace(0, np.nan)
    aos = os_line.rolling(int(LENGTH_OS)).mean()
    # 通道须用「不含当根」的前 N 根高/低点，否则 AOS 永远无法上穿 hi（入场恒为 0）
    hi_aos = aos.rolling(int(HI_AOS_PERIOD)).max().shift(1)
    lo_aos = aos.rolling(int(LO_AOS_PERIOD)).min().shift(1)
    out = df.copy()
    out['os'] = os_line
    out['aos'] = aos
    out['hi_aos'] = hi_aos
    out['lo_aos'] = lo_aos
    out['atr'] = _calc_atr(high, low, close, ATR_PERIOD)
    out['er'] = _calc_er(close, ER_PERIOD)
    out['rsi'] = _calc_rsi(close, RSI_PERIOD)
    return out


def _cross_over(a_prev, b_prev, a_cur, b_cur):
    if any(v is None or (isinstance(v, float) and np.isnan(v)) for v in (a_prev, b_prev, a_cur, b_cur)):
        return False
    return float(a_prev) <= float(b_prev) and float(a_cur) > float(b_cur)


def _cross_under(a_prev, b_prev, a_cur, b_cur):
    if any(v is None or (isinstance(v, float) and np.isnan(v)) for v in (a_prev, b_prev, a_cur, b_cur)):
        return False
    return float(a_prev) >= float(b_prev) and float(a_cur) < float(b_cur)


def _update_trailing_stop_long(bar_low, bar_close, atr, er, rsi, trail_stop, entry_bar_low):
    adj_er = _rsi_adjust_er(er, rsi)
    er_factor = max(float(TRAIL_DIST_FLOOR), float(TRAIL_ER_SCALE) - adj_er)
    dist = float(ATR_TRAIL_MULT) * float(atr) * er_factor
    candidate = float(bar_close) - dist
    if trail_stop is None:
        base = float(entry_bar_low) if entry_bar_low else float(bar_close)
        trail_stop = base - float(ATR_INIT_MULT) * float(atr)
    else:
        trail_stop = max(float(trail_stop), candidate)
    hit = float(bar_low) <= float(trail_stop)
    return trail_stop, hit, adj_er, dist


def _min_bars_needed():
    '''WMA+OS+AOS+通道 shift 至少需 LENGTH_L+LENGTH_OS+max(HI,LO)+1 根。'''
    return int(
        LENGTH_L + LENGTH_OS + max(HI_AOS_PERIOD, LO_AOS_PERIOD)
        + max(ATR_PERIOD, ER_PERIOD, RSI_PERIOD) + 10
    )


def _stock_codes_for_fetch():
    codes = [STOCK_CODE]
    alt = STOCK_CODE.replace('.SH', '.XSHG').replace('.SZ', '.XSHE')
    if alt != STOCK_CODE:
        codes.append(alt)
    return codes


def _pick_df_from_data(data):
    if not data:
        return None
    for c in _stock_codes_for_fetch():
        if c in data and data[c] is not None and len(data[c]) > 0:
            return data[c]
    for k, v in data.items():
        if v is not None and len(v) > 0 and _norm_code(k) == _norm_code(STOCK_CODE):
            return v
    return None


def _fetch_bars(ContextInfo, end_time, count=None):
    need = _min_bars_needed()
    cnt = max(int(count or need + 40), need + 40, 150)
    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    if gvar.is_backtest:
        div_type = getattr(ContextInfo, 'dividend_type', 'back') or 'back'
        try:
            bp = int(getattr(ContextInfo, 'barpos', 0) or 0)
            cnt = max(cnt, bp + need + 5)
        except Exception:
            pass
    codes = _stock_codes_for_fetch()
    sub_modes = [False, True] if gvar.is_backtest else [True, False]
    last_err = None
    for sub in sub_modes:
        try:
            data = ContextInfo.get_market_data_ex(
                fields=['open', 'high', 'low', 'close', 'volume'],
                stock_code=codes, period=BAR_PERIOD, end_time=end_time,
                count=cnt, dividend_type=div_type, fill_data=True, subscribe=sub,
            )
            df = _pick_df_from_data(data)
            if df is None:
                continue
            if len(df.index) > 1 and df.index[0] > df.index[-1]:
                df = df.iloc[::-1].copy()
            return df
        except Exception as e:
            last_err = e
    if not getattr(gvar, '_fetch_warned', False):
        gvar._fetch_warned = True
        log_info('get_market_data_ex 失败 end=%s period=%s count=%d err=%s' % (
            end_time, BAR_PERIOD, cnt, last_err))
    return None


def _get_price(ContextInfo, endtime_str=None):
    if gvar.is_backtest and endtime_str:
        df = _fetch_bars(ContextInfo, endtime_str, 1)
        if df is not None and len(df) > 0:
            p = float(df['close'].iloc[-1])
            return p if p > 0 else None
    try:
        tick_df = ContextInfo.get_full_tick([STOCK_CODE])
        t = (tick_df or {}).get(STOCK_CODE) or {}
        p = t.get('lastPrice') if hasattr(t, 'get') else getattr(t, 'lastPrice', None)
        return float(p) if p and p > 0 else None
    except Exception:
        return None


def _hold_volume_backtest():
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []
    position_dict = {
        p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume}
        for p in position_list
    }
    target = _norm_code(STOCK_CODE)
    for k, v in (position_dict or {}).items():
        if _norm_code(k) == target:
            return int(v.get('volume', 0) or 0)
    return 0


def _try_sell(ContextInfo, sell_vol, price, reason):
    if sell_vol < 100:
        return False
    if not gvar.is_backtest:
        ymd = datetime.now().strftime('%Y%m%d')
        if gvar.live_sell_done_ymd == ymd:
            log_info('本交易日已卖过，跳过: %s' % reason)
            return False
        reload_strategy_position_from_oss()
        hold = _ledger_hold_volume()
        sell_vol = min(sell_vol, hold)
        sell_vol = int(sell_vol / 100) * 100
        if sell_vol < 100:
            return False
    log_info('%s 卖出 [%s] %d 份 参考价=%.3f' % (reason, STOCK_CODE, sell_vol, price))
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
              PRTYPE_OPPOSITEBEST, -1, sell_vol, STRATEGY_NAME, gvar.quick_trade,
              STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S'), ContextInfo)
    gvar.trail_stop = None
    gvar.entry_bar_low = None
    if not gvar.is_backtest:
        gvar.live_sell_done_ymd = datetime.now().strftime('%Y%m%d')
        _ledger_apply_sell(sell_vol, price)
        save_strategy_position(defer_oss=True)
        _flush_oss_position_deferred()
    return True


def _try_buy(ContextInfo, price, reason, entry_bar_low, atr_val):
    if gvar.is_backtest:
        try:
            account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
            avail_cash = float(getattr(account, 'm_dAvailable', 0) or 0)
        except Exception:
            avail_cash = float(ACCOUNT_MONEY)
        hold = _hold_volume_backtest()
    else:
        reload_strategy_position_from_oss()
        avail_cash = float(gvar.strategy_available_cash)
        hold = _ledger_hold_volume()

    equity = _strategy_equity(price, hold, avail_cash)
    cap = _max_shares_for_equity(equity, price)
    volume = int(0.999 * avail_cash / price / 100) * 100
    if cap >= 100:
        room = cap - int(hold)
        if room < 100:
            log_info('账面净值=%.0f 已达上限%d股，跳过买入' % (equity, cap))
            return False
        if volume > room:
            volume = int(room / 100) * 100
    if volume < 100:
        log_info('现金不足买入 (cash=%.0f hold=%d)' % (avail_cash, hold))
        return False

    log_info('%s 买入 [%s] %d 份 参考价=%.3f trail_init=%.3f' % (
        reason, STOCK_CODE, volume, price,
        float(entry_bar_low) - float(ATR_INIT_MULT) * float(atr_val)))
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
              PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade,
              STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S'), ContextInfo)
    if not gvar.is_backtest:
        _ledger_apply_buy(volume, price)
        gvar.entry_bar_low = float(entry_bar_low)
        gvar.trail_stop = float(entry_bar_low) - float(ATR_INIT_MULT) * float(atr_val)
        save_strategy_position(defer_oss=True)
        _flush_oss_position_deferred()
    else:
        gvar.entry_bar_low = float(entry_bar_low)
        gvar.trail_stop = float(entry_bar_low) - float(ATR_INIT_MULT) * float(atr_val)
    return True


def execute_rumi_on_bar(ContextInfo, bar_ts, is_live_poll=False):
    need = _min_bars_needed()
    df = _fetch_bars(ContextInfo, bar_ts)
    ts_short = str(bar_ts)[:14] if bar_ts else ''
    if df is None:
        log_info('K[%s] 无K线（请确认已下载 %s %s 数据）' % (ts_short, STOCK_CODE, BAR_PERIOD))
        return
    if len(df) < need:
        log_info('K[%s] K线不足 len=%d 需要>=%d' % (ts_short, len(df), need))
        return

    try:
        ind = calc_rumi_indicators(df)
    except Exception as e:
        log_info('K[%s] 指标计算异常: %s' % (ts_short, e))
        return
    if len(ind) < 2:
        return

    cur = ind.iloc[-1]
    prev = ind.iloc[-2]
    bar_low = float(cur['low'])
    bar_close = float(cur['close'])
    atr = float(cur['atr']) if not np.isnan(cur['atr']) else None
    er = float(cur['er']) if not np.isnan(cur['er']) else 0.5
    rsi = float(cur['rsi']) if not np.isnan(cur['rsi']) else 50.0
    aos_prev, aos_cur = float(prev['aos']), float(cur['aos'])
    hi_prev, hi_cur = float(prev['hi_aos']), float(cur['hi_aos'])
    lo_prev, lo_cur = float(prev['lo_aos']), float(cur['lo_aos'])

    if any(np.isnan(x) for x in (aos_prev, aos_cur, hi_prev, hi_cur, lo_prev, lo_cur)):
        if not getattr(gvar, '_warmup_logged', False):
            gvar._warmup_logged = True
            log_info('K[%s] 指标预热中 len=%d need=%d aos=%s hi=%s' % (
                ts_short, len(df), need, cur.get('aos'), cur.get('hi_aos')))
        return

    price = bar_close if gvar.is_backtest else (_get_price(ContextInfo, bar_ts) or bar_close)

    if gvar.is_backtest:
        hold = _hold_volume_backtest()
    else:
        reload_strategy_position_from_oss()
        hold = _ledger_hold_volume()

    long_entry = _cross_over(aos_prev, hi_prev, aos_cur, hi_cur)
    long_exit_sig = _cross_under(aos_prev, lo_prev, aos_cur, lo_cur)
    # 突破备选：AOS 站上通道高点（部分环境 cross 边界比较严格）
    if not long_entry and aos_cur > hi_cur and aos_prev <= hi_prev + 1e-9:
        long_entry = True

    if long_entry or long_exit_sig:
        log_info('K[%s] *** 信号 *** AOS=%.5f hi=%.5f lo=%.5f entry=%s exit=%s hold=%d' % (
            ts_short, aos_cur, hi_cur, lo_cur, long_entry, long_exit_sig, hold))
    elif getattr(gvar, '_diag_bar_cnt', 0) < 3 or (long_entry or long_exit_sig):
        gvar._diag_bar_cnt = getattr(gvar, '_diag_bar_cnt', 0) + 1
        log_info('K[%s] AOS=%.5f hi=%.5f lo=%.5f hold=%d' % (
            ts_short, aos_cur, hi_cur, lo_cur, hold))

    if hold >= 100 and atr is not None and atr > 0:
        ebl = getattr(gvar, 'entry_bar_low', None) or bar_low
        trail, hit, adj_er, dist = _update_trailing_stop_long(
            bar_low, bar_close, atr, er, rsi, getattr(gvar, 'trail_stop', None), ebl)
        gvar.trail_stop = trail
        if not gvar.is_backtest:
            save_strategy_position(defer_oss=True)
        log_info('跟踪止损 trail=%.4f ER=%.3f RSI=%.1f dist=%.4f adjER=%.3f' % (
            trail, er, rsi, dist, adj_er))
        if hit:
            _try_sell(ContextInfo, hold, price, 'KRange止损触发')
            return

    if hold >= 100 and long_exit_sig:
        _try_sell(ContextInfo, hold, price, 'AOS跌破%d日低点' % LO_AOS_PERIOD)
        return

    if hold < 100 and long_entry and atr is not None and atr > 0:
        _try_buy(ContextInfo, price, 'AOS突破%d日高点' % HI_AOS_PERIOD, bar_low, atr)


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
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        try:
            download_history_data(STOCK_CODE, BAR_PERIOD, DOWNLOAD_START)
            log_info('已请求下载 %s %s 自 %s' % (STOCK_CODE, BAR_PERIOD, DOWNLOAD_START))
        except Exception as e:
            log_info('download_history_data 跳过: %s' % e)
        log_info('%s 回测 mode=%s period=%s 预热K线>=%d S/L/OS=%d/%d/%d 主图须同周期' % (
            SCRIPT_VERSION, gvar.is_backtest, BAR_PERIOD, _min_bars_needed(),
            LENGTH_S, LENGTH_L, LENGTH_OS))
        return

    log_info('%s 实盘模式 period=%s' % (SCRIPT_VERSION, BAR_PERIOD))
    if BROKER_FORBIDS_FILE_IO:
        _init_oss_for_strategy()
    else:
        gvar.use_oss_for_state = False
    load_strategy_position()
    handle_history_orders(ContextInfo)
    rt = '1990-01-01 09:30:00'
    ContextInfo.run_time('on_timer_rumi_live', '30nSecond', rt)
    ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
    ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


def handlebar(ContextInfo):
    gvar.is_backtest = bool(getattr(ContextInfo, 'do_back_test', False))
    if not gvar.is_backtest:
        return
    bar_ts = bar_end_time_str(ContextInfo)
    if not bar_ts:
        return
    log_info('------------ %s ------------' % bar_ts)
    execute_rumi_on_bar(ContextInfo, bar_ts)


def on_timer_rumi_live(ContextInfo):
    if gvar.is_backtest or not is_trading_time():
        return
    try:
        now_s = datetime.now().strftime('%Y%m%d%H%M%S')
        df = _fetch_bars(ContextInfo, now_s)
        if df is None or len(df) < 2:
            return
        ix = df.index[-1]
        cur_ix = ix.strftime('%Y%m%d%H%M%S') if hasattr(ix, 'strftime') else str(ix)[:14]
        if gvar.live_data_last_index == cur_ix:
            return
        gvar.live_data_last_index = cur_ix
        execute_rumi_on_bar(ContextInfo, now_s, is_live_poll=True)
        save_strategy_position()
    except Exception as e:
        log_info('on_timer_rumi_live 异常: %s' % e)


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME) or []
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
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME) or []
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
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME) or []
        for order in order_list:
            if order.m_strOrderSysID not in gvar.canceling_order_id_list:
                continue
            if order.m_nOrderStatus not in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
                continue
            gvar.canceling_order_id_list.remove(order.m_strOrderSysID)
            rem = order.m_nVolumeTotalOriginal - order.m_nVolumeTraded
            rem = int(rem / 100) * 100
            if rem < 100:
                continue
            opt = OPTYPE_BUY if order.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else OPTYPE_SELL
            passorder(opt, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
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
    if _norm_code(code) != _norm_code(STOCK_CODE):
        return
    vol = int(dealInfo.m_nVolume)
    px = float(dealInfo.m_dPrice)
    if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
        _ledger_apply_buy(vol, px)
    else:
        _ledger_apply_sell(vol, px)
    save_strategy_position()
    log_info('成交回报 %s %s vol=%d px=%.4f cash=%.2f hold=%d trail=%s' % (
        code, '买' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else '卖',
        vol, px, gvar.strategy_available_cash, _ledger_hold_volume(), getattr(gvar, 'trail_stop', None)))


def is_trading_time():
    now = datetime.now().time()
    return (time(9, 30) <= now < time(11, 30)) or (time(13, 0) <= now < time(15, 0))
