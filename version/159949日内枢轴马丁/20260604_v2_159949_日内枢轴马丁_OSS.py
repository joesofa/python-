#encoding:gbk
'''
159949 日内枢轴马丁 — QMT 回测+实盘一体（OSS 账本）

逻辑：
- 前一交易日 H/L/C 计算当日固定枢轴 PP/S1/S2/S3/R1/R2/R3（盘中不变）
- 主图 5m：三层马丁加仓，档位 S1→S2→S3，仓位权重 1 : 1.2 : 1.5
- 结构止损：5m 收盘价 < S3 全平（避免 S2 止损过早）
- 买入：首层触及 S1 且收盘>PP；二/三层触及 Sx 且收盘>上一层支撑
- 分批止盈：5m 最高价触及 R1/R2/R3 各卖约 1/3（三档各卖一份）
- 14:30 后不再新开/加仓；14:55 有仓则强平（可选日内结束）
- 实盘：OSS position.json（_available_cash、持仓、_martin_layer）；不读柜台 POSITION 做决策
- 回测：主图请选「5分钟」；账本逻辑与实盘一致（内存账本，不写 OSS）

环境变量：OSS_ACCESS_KEY_ID、OSS_ACCESS_KEY_SECRET（或 ALIYUN_*）
'''
import os
import json
import hmac
import hashlib
import base64
import datetime as _dt
import requests
from datetime import datetime, time, timedelta

# =========== 账户与标的 ===========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0
STRATEGY_PATH = r'D:\迅投QMT实盘交易端_一创证券版\python'
BROKER_FORBIDS_FILE_IO = True

STOCK_CODE = '159949.SZ'
STRATEGY_NAME = 'PivotMartin159949'
SCRIPT_VERSION = 'PivotMartin159949-v1.3'

BAR_PERIOD = '5m'
PIVOT_PERIOD = '1d'

# 三层马丁权重（和=3.7）
MAX_LAYERS = 3
LAYER_WEIGHTS = (1.0, 1.2, 1.5)
LAYER_LEVELS = ('S1', 'S2', 'S3')
STRUCT_STOP_LEVEL = 'S3'
TAKE_PROFIT_LEVELS = ('R1', 'R2', 'R3')
POSITION_BUDGET_PCT = 0.95

TRADE_WINDOW_START = 93000
TRADE_WINDOW_END = 145500
NO_NEW_LAYER_AFTER = 143000
FORCE_FLAT_TIME = 145500

ORDER_TIMEOUT = 60
OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11
ORDER_DIRECTION = {'BUY': 48, 'SELL': 49}
ORDER_STATUS = {
    'WAIT_REPORTING': 49, 'REPORTED': 50, 'PART_SUCC': 55, 'SUCCEEDED': 56,
    'PARTSUCC_CANCEL': 52, 'PART_CANCELED': 53, 'CANCELED': 54,
}

# OSS
OSS_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = os.environ.get('OSS_BUCKET_NAME', 'quantstategy-fwh')
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_OBJECT_PREFIX = '159949PivotMartin/'
PROXY_ENABLED = False
PROXY_URL = 'http://127.0.0.1:8899'
OSS_POSITION_META_KEYS = ('_available_cash', '_martin_layer', '_pivot_ymd', '_avg_cost', '_tp_done')
DEAL_LOG_MERGE_IDLE_SEC = 1.0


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
gvar._oss_position_deferred = False
gvar._oss_position_last_blob = None
gvar._deal_log_batch = None
gvar.canceling_order_id_list = []
gvar.last_bar_time = None
gvar.pivot_ymd = None
gvar.pivots = {}
gvar.martin_layer = 0
gvar.tp_done = set()
gvar.trade_window_done_date = None
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []


def _stub_get_trade_detail_data(*args, **kwargs):
    return []


def _stub_timetag_to_datetime(timetag, fmt):
    return ''


get_trade_detail_data = globals().get('get_trade_detail_data', _stub_get_trade_detail_data)
timetag_to_datetime = globals().get('timetag_to_datetime', _stub_timetag_to_datetime)


def log_info(msg):
    print(msg)
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if getattr(gvar, 'oss_tradelog_batch_active', False):
        gvar._oss_tradelog_pending.append('[%s] %s\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg))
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
    if not OSS_ACCESS_KEY_ID or not OSS_ACCESS_KEY_SECRET:
        log_info('[OSS] 未配置密钥，实盘将仅用内存账本（请设 OSS_ACCESS_KEY_*）')
        gvar.use_oss_for_state = False
        return
    gvar.oss_key_position = OSS_OBJECT_PREFIX + 'position.json'
    gvar.oss_key_tradelog = OSS_OBJECT_PREFIX + 'tradelog.txt'
    gvar.use_oss_for_state = True
    log_info('[OSS] 账本 prefix=%s' % OSS_OBJECT_PREFIX)


def _reserved_position_key(code):
    c = str(code).strip()
    return c.startswith('_') or c in OSS_POSITION_META_KEYS


def _norm_code(code):
    return str(code).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')


def _stock_codes_for_fetch():
    codes = [STOCK_CODE]
    alt = STOCK_CODE.replace('.SH', '.XSHG').replace('.SZ', '.XSHE')
    if alt != STOCK_CODE:
        codes.append(alt)
    return codes


def _index_to_yyyymmdd(ix):
    try:
        s = timetag_to_datetime(ix, '%Y%m%d')
        if s and len(s) >= 8:
            return s[:8]
    except Exception:
        pass
    t = str(ix).strip()
    for fmt in ('%Y-%m-%d', '%Y/%m/%d'):
        try:
            return datetime.strptime(t[:10], fmt).strftime('%Y%m%d')
        except ValueError:
            pass
    digits = ''.join(c for c in t if c.isdigit())
    return digits[:8] if len(digits) >= 8 else ''


def _ledger_hold_volume():
    target = _norm_code(STOCK_CODE)
    for k, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(k) or not isinstance(ent, dict):
            continue
        if _norm_code(k) == target:
            return int(ent.get('volume', 0) or 0)
    return 0


def _ledger_avg_cost():
    ent = (gvar.strategy_position or {}).get(STOCK_CODE) or (gvar.strategy_position or {}).get(
        STOCK_CODE.replace('.SZ', '.XSHE')
    )
    if not ent:
        for k, v in (gvar.strategy_position or {}).items():
            if _norm_code(k) == _norm_code(STOCK_CODE) and isinstance(v, dict):
                ent = v
                break
    if not ent:
        return float(getattr(gvar, '_avg_cost', 0) or 0)
    return float(ent.get('avg_cost', 0) or getattr(gvar, '_avg_cost', 0) or 0)


def _collect_strategy_position_dict():
    to_save = {}
    for code, pos in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(pos, dict):
            continue
        entry = {'volume': int(pos.get('volume', 0) or 0)}
        if pos.get('avg_cost'):
            entry['avg_cost'] = round(float(pos['avg_cost']), 4)
        if pos.get('buy_date'):
            entry['buy_date'] = str(pos['buy_date'])
        to_save[code] = entry
    if getattr(gvar, 'use_oss_for_state', False):
        to_save['_available_cash'] = round(float(gvar.strategy_available_cash), 2)
        to_save['_martin_layer'] = int(getattr(gvar, 'martin_layer', 0) or 0)
        if gvar.pivot_ymd:
            to_save['_pivot_ymd'] = str(gvar.pivot_ymd)
        ac = _ledger_avg_cost()
        if ac > 0:
            to_save['_avg_cost'] = round(ac, 4)
        done = getattr(gvar, 'tp_done', None) or set()
        if done:
            to_save['_tp_done'] = sorted(done)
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
            log_info('[OSS] 已写入 position.json cash=%.2f layer=%d pos=%s' % (
                gvar.strategy_available_cash, gvar.martin_layer, gvar.strategy_position))
        return


def _flush_oss_position_deferred():
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if not getattr(gvar, '_oss_position_deferred', False):
        return
    try:
        if _oss_put_position_if_changed(_collect_strategy_position_dict()):
            log_info('[OSS] 已写入 position.json cash=%.2f layer=%d' % (
                gvar.strategy_available_cash, gvar.martin_layer))
        gvar._oss_position_deferred = False
    except Exception as e:
        log_info('[OSS] 写入失败: %s' % e)


def _flush_deal_log_summary():
    b = getattr(gvar, '_deal_log_batch', None)
    if not b or int(b.get('vol_sum', 0) or 0) <= 0:
        gvar._deal_log_batch = None
        return
    vol_sum = int(b['vol_sum'])
    avg_px = float(b['amt_sum']) / vol_sum if vol_sum else 0
    fills = int(b.get('fills', 1))
    note = '' if fills <= 1 else '（%d笔合并）' % fills
    log_info('成交回报 %s %s 数量=%d 均价=%.4f%s | 层=%d 持仓=%d 现金=%.2f' % (
        b.get('code'), b.get('side_cn'), vol_sum, avg_px, note,
        gvar.martin_layer, _ledger_hold_volume(), gvar.strategy_available_cash))
    gvar._deal_log_batch = None
    _flush_oss_position_deferred()


def _flush_deal_log_if_idle():
    b = getattr(gvar, '_deal_log_batch', None)
    if not b:
        return
    if (datetime.now() - b['last_at']).total_seconds() >= float(DEAL_LOG_MERGE_IDLE_SEC):
        _flush_deal_log_summary()


def _deal_log_accumulate(code, side_cn, vol, px):
    now = datetime.now()
    b = getattr(gvar, '_deal_log_batch', None)
    if b and (now - b['last_at']).total_seconds() >= float(DEAL_LOG_MERGE_IDLE_SEC):
        _flush_deal_log_summary()
        b = None
    if b is None:
        gvar._deal_log_batch = {
            'code': code, 'side_cn': side_cn, 'vol_sum': 0, 'amt_sum': 0.0,
            'fills': 0, 'last_at': now,
        }
        b = gvar._deal_log_batch
    b['vol_sum'] += int(vol)
    b['amt_sum'] += float(vol) * float(px)
    b['fills'] += 1
    b['last_at'] = now


def load_strategy_position():
    if gvar.is_backtest:
        gvar.strategy_position = {}
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        gvar.martin_layer = 0
        return
    if not getattr(gvar, 'use_oss_for_state', False):
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        return
    try:
        raw = _oss_read_utf8_body(gvar.oss_key_position).strip()
        if not raw:
            gvar.strategy_position = {}
            gvar.strategy_available_cash = float(ACCOUNT_MONEY)
            gvar.martin_layer = 0
            save_strategy_position()
            log_info('[OSS] 初始化账本 cash=%.0f' % ACCOUNT_MONEY)
            return
        data = json.loads(raw)
        gvar.strategy_position = {}
        gvar.strategy_available_cash = float(data.get('_available_cash', ACCOUNT_MONEY))
        gvar.martin_layer = int(data.get('_martin_layer', 0) or 0)
        gvar.pivot_ymd = str(data.get('_pivot_ymd', '') or '') or None
        gvar._avg_cost = float(data.get('_avg_cost', 0) or 0)
        raw_tp = data.get('_tp_done') or []
        gvar.tp_done = set(raw_tp) if isinstance(raw_tp, (list, tuple)) else set()
        for code, info in data.items():
            if _reserved_position_key(code) or not isinstance(info, dict):
                continue
            gvar.strategy_position[code] = dict(info)
        gvar._oss_position_last_blob = _position_json_blob(_collect_strategy_position_dict())
        log_info('[OSS] 加载账本 cash=%.2f layer=%d pos=%s' % (
            gvar.strategy_available_cash, gvar.martin_layer, gvar.strategy_position))
    except Exception as e:
        log_info('[OSS] 加载失败: %s' % e)
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        gvar.martin_layer = 0


def reload_strategy_position_from_oss():
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        load_strategy_position()


def _ledger_apply_buy(vol, px, ymd):
    code = STOCK_CODE
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0, 'avg_cost': 0.0, 'buy_date': ymd}
    ent = gvar.strategy_position[code]
    old_v = int(ent.get('volume', 0) or 0)
    if old_v <= 0:
        _reset_tp_tracking()
    old_c = float(ent.get('avg_cost', 0) or 0)
    new_v = old_v + vol
    ent['avg_cost'] = (old_c * old_v + px * vol) / new_v if new_v > 0 else px
    ent['volume'] = new_v
    ent['buy_date'] = ymd
    gvar.strategy_available_cash = max(0.0, float(gvar.strategy_available_cash) - vol * px)
    gvar.martin_layer = min(MAX_LAYERS, int(gvar.martin_layer) + 1)
    gvar._avg_cost = ent['avg_cost']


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
        gvar.martin_layer = 0
        gvar._avg_cost = 0.0
        _reset_tp_tracking()
    else:
        gvar._avg_cost = float(ent.get('avg_cost', 0) or 0)


def _reset_tp_tracking():
    gvar.tp_done = set()


def _take_profit_slice_vol(hold, levels_left):
    '''剩余 N 档止盈时，本档卖出约 1/N 持仓（整手）；最后一档清仓'''
    if hold < 100 or levels_left < 1:
        return 0
    if levels_left == 1:
        return int(hold)
    vol = int(int(hold) / int(levels_left) / 100) * 100
    return int(hold) if vol < 100 else vol


def _process_take_profit(ContextInfo, h, c):
    hold = _ledger_hold_volume()
    if hold < 100:
        _reset_tp_tracking()
        return
    done = getattr(gvar, 'tp_done', None)
    if done is None:
        gvar.tp_done = set()
        done = gvar.tp_done
    for i, lvl in enumerate(TAKE_PROFIT_LEVELS):
        if lvl in done:
            continue
        rpx = _pivot_px(lvl)
        if rpx <= 0 or h < rpx:
            continue
        hold = _ledger_hold_volume()
        if hold < 100:
            break
        left = len(TAKE_PROFIT_LEVELS) - i
        sell_v = _take_profit_slice_vol(hold, left)
        if sell_v >= 100:
            _try_sell_partial(ContextInfo, sell_v, c, '止盈 触及%s 卖1份' % lvl)
            done.add(lvl)
            gvar.tp_done = done


# ---------- 行情与枢轴 ----------
def _pick_df(data, code=STOCK_CODE):
    if not data:
        return None
    if code in data:
        return data[code]
    nu = _norm_code(code)
    for k, v in data.items():
        if _norm_code(k) == nu:
            return v
    return None


def _fetch_bars(ContextInfo, period, end_time, count, subscribe=None):
    cnt = max(int(count), 40) if gvar.is_backtest else int(count)
    codes = _stock_codes_for_fetch()
    if gvar.is_backtest:
        sub_modes = [True, False] if subscribe is None else [bool(subscribe)]
    else:
        sub_modes = [True if subscribe is None else bool(subscribe)]
    diag_key = '_fetch_diag_' + str(period)
    last_err = None
    for sub in sub_modes:
        try:
            data = ContextInfo.get_market_data_ex(
                fields=['open', 'high', 'low', 'close', 'volume'],
                stock_code=codes,
                period=period,
                end_time=end_time,
                count=cnt,
                dividend_type=getattr(ContextInfo, 'dividend_type', 'none') or 'none',
                fill_data=True,
                subscribe=sub,
            )
            df = _pick_df(data)
            if df is None or len(df) < 1:
                if data and isinstance(data, dict) and not getattr(gvar, diag_key, False):
                    setattr(gvar, diag_key, True)
                    log_info('get_market_data_ex %s 无匹配K线 keys=%s end=%s subscribe=%s' % (
                        period, list(data.keys())[:6], end_time, sub))
                continue
            if len(df.index) > 1 and df.index[0] > df.index[-1]:
                df = df.iloc[::-1].copy()
            return df
        except Exception as e:
            last_err = e
    if last_err is not None:
        log_info('get_market_data_ex %s: %s end=%s' % (period, last_err, end_time))
    return None


def _calc_pivots_from_daily(df_daily, trade_ymd=None):
    if df_daily is None or len(df_daily) < 1:
        return None
    d = df_daily.copy()
    if len(d.index) > 1 and d.index[0] > d.index[-1]:
        d = d.iloc[::-1].copy()
    tkey = (trade_ymd or '').replace('-', '')
    ref_idx = None
    if tkey:
        for i in range(len(d) - 1, -1, -1):
            y = _index_to_yyyymmdd(d.index[i])
            if y and y < tkey:
                ref_idx = i
                break
    if ref_idx is None:
        if len(d) < 2:
            return None
        ref_idx = len(d) - 2
    h = float(d['high'].iloc[ref_idx])
    l = float(d['low'].iloc[ref_idx])
    c = float(d['close'].iloc[ref_idx])
    pp = (h + l + c) / 3.0
    rng = h - l
    return {
        'PP': pp,
        'S1': 2 * pp - h,
        'S2': pp - rng,
        'S3': pp - 2 * rng,
        'R1': 2 * pp - l,
        'R2': pp + rng,
        'R3': pp + 2 * rng,
        'ref_h': h, 'ref_l': l, 'ref_c': c,
    }


def _ensure_pivots(ContextInfo, trade_ymd):
    if gvar.pivot_ymd == trade_ymd and gvar.pivots:
        return gvar.pivots
    end_s = trade_ymd.replace('-', '') + '150000'
    df = _fetch_bars(ContextInfo, PIVOT_PERIOD, end_s, 30, subscribe=False)
    pv = _calc_pivots_from_daily(df, trade_ymd)
    if not pv:
        return None
    gvar.pivots = pv
    gvar.pivot_ymd = trade_ymd
    log_info('[枢轴] %s PP=%.3f S1=%.3f S2=%.3f S3=%.3f R1=%.3f R2=%.3f R3=%.3f' % (
        trade_ymd, pv['PP'], pv['S1'], pv['S2'], pv['S3'], pv['R1'], pv['R2'], pv['R3']))
    return pv


def _pivot_px(level):
    return float((gvar.pivots or {}).get(level, 0) or 0)


def _layer_budget_cash(layer_idx):
    wsum = sum(LAYER_WEIGHTS)
    total = float(ACCOUNT_MONEY) * float(POSITION_BUDGET_PCT)
    return 0.999 * total * float(LAYER_WEIGHTS[layer_idx]) / wsum


def _bar_end_time_str(ContextInfo):
    try:
        if not gvar.is_backtest:
            now_s = datetime.now().strftime('%Y%m%d%H%M%S')
            df = _fetch_bars(ContextInfo, BAR_PERIOD, now_s, 4, subscribe=True)
            if df is not None and len(df) >= 1:
                ix = df.index[-1]
                return timetag_to_datetime(ix, '%Y%m%d%H%M%S') if hasattr(ix, '__str__') else str(ix)[:14]
        tt = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(tt, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _hhmmss_from_bar(end_str):
    if not end_str or len(end_str) < 12:
        return 0
    try:
        return int(end_str[8:14])
    except ValueError:
        return 0


def _ymd_from_bar(end_str):
    if not end_str or len(end_str) < 8:
        return datetime.now().strftime('%Y-%m-%d')
    return '%s-%s-%s' % (end_str[0:4], end_str[4:6], end_str[6:8])


def _passorder_px(ref_px):
    if gvar.is_backtest and ref_px and ref_px > 0:
        return PRTYPE_FIXED, round(float(ref_px), 3)
    return PRTYPE_OPPOSITEBEST, -1


def _try_buy_layer(ContextInfo, layer_idx, px, ymd, reason):
    cash_need = _layer_budget_cash(layer_idx)
    cash = float(gvar.strategy_available_cash)
    if cash < cash_need * 0.5:
        cash_need = cash
    if cash_need < 100:
        log_info('[加仓跳过] 层%d 账本现金不足 %.2f' % (layer_idx + 1, cash))
        return False
    vol = int(cash_need / float(px) / 100) * 100
    if vol < 100:
        log_info('[加仓跳过] 层%d 不足一手' % (layer_idx + 1))
        return False
    prt, prx = _passorder_px(px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    log_info('[买进] 层%d/%d %s %d股 @%.3f 权重%.1f | %s' % (
        layer_idx + 1, MAX_LAYERS, LAYER_LEVELS[layer_idx], vol, px, LAYER_WEIGHTS[layer_idx], reason))
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, prt, prx, vol,
              STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        _ledger_apply_buy(vol, float(px), ymd)
        save_strategy_position()
        log_info('成交回报 买入 %d股 @%.3f | 层%d' % (vol, px, gvar.martin_layer))
    return True


def _try_sell_partial(ContextInfo, vol, px, reason):
    if vol < 100:
        return
    prt, prx = _passorder_px(px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    log_info('[卖出] %s %d股 @%.3f | %s' % (STOCK_CODE, vol, px, reason))
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, prt, prx, vol,
              STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        _ledger_apply_sell(vol, float(px))
        save_strategy_position()
        log_info('成交回报 卖出 %d股 @%.3f 剩%d' % (vol, px, _ledger_hold_volume()))


def _try_sell_all(ContextInfo, vol, px, reason):
    if vol < 100:
        return
    prt, prx = _passorder_px(px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    log_info('[卖出] %s %d股 @%.3f | %s' % (STOCK_CODE, vol, px, reason))
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, prt, prx, vol,
              STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        _ledger_apply_sell(vol, float(px))
        gvar.martin_layer = 0
        _reset_tp_tracking()
        save_strategy_position()
        log_info('成交回报 卖出 %d股 @%.3f' % (vol, px))


def _layer_trigger_ok(layer_idx, o, h, l, c):
    '''首层：触及 S1 且收盘>PP（与数轴点一致）；加仓层：触及 Sx 且收盘>上一层支撑即可'''
    lv = LAYER_LEVELS[layer_idx]
    p = _pivot_px(lv)
    if p <= 0 or l > p:
        return False
    if layer_idx == 0:
        pp = _pivot_px('PP')
        return c > pp if pp > 0 else c > p
    prev_p = _pivot_px(LAYER_LEVELS[layer_idx - 1])
    return c > prev_p if prev_p > 0 else c > p


def _run_once(ContextInfo, end_str):
    if not end_str or gvar.last_bar_time == end_str:
        return
    hhmmss = _hhmmss_from_bar(end_str)
    if hhmmss < TRADE_WINDOW_START or hhmmss > TRADE_WINDOW_END:
        return
    ymd = _ymd_from_bar(end_str)
    if not getattr(gvar, 'use_oss_for_state', False) or gvar.is_backtest:
        pass
    else:
        reload_strategy_position_from_oss()

    pv = _ensure_pivots(ContextInfo, ymd)
    if not pv:
        return

    df = _fetch_bars(ContextInfo, BAR_PERIOD, end_str, 20)
    if df is None or len(df) < 1:
        if gvar.is_backtest and getattr(gvar, '_warn5m_day', None) != ymd:
            gvar._warn5m_day = ymd
            log_info('[数据] 5m 无K线 end=%s（主图请选5m，并下载 %s 的5m数据）' % (end_str, STOCK_CODE))
        return
    row = df.iloc[-1]
    o, h, l, c = float(row['open']), float(row['high']), float(row['low']), float(row['close'])
    gvar.last_bar_time = end_str

    hold = _ledger_hold_volume()
    stop_px = _pivot_px(STRUCT_STOP_LEVEL)

    if hold >= 100:
        if c < stop_px:
            _try_sell_all(ContextInfo, hold, c, '结构止损 收盘<%s' % STRUCT_STOP_LEVEL)
            return
        _process_take_profit(ContextInfo, h, c)
        hold = _ledger_hold_volume()
        if hold >= 100 and hhmmss >= FORCE_FLAT_TIME:
            _try_sell_all(ContextInfo, hold, c, '日终强平')
            return

    if hhmmss >= NO_NEW_LAYER_AFTER:
        return

    cur_layer = int(getattr(gvar, 'martin_layer', 0) or 0)
    if cur_layer >= MAX_LAYERS:
        return

    if _layer_trigger_ok(cur_layer, o, h, l, c):
        _try_buy_layer(ContextInfo, cur_layer, c, ymd, '触及%s加仓' % LAYER_LEVELS[cur_layer])


def handlebar(ContextInfo):
    end_str = _bar_end_time_str(ContextInfo)
    if not end_str:
        return
    _run_once(ContextInfo, end_str)


def on_timer_pivot_martin(ContextInfo):
    if gvar.is_backtest:
        return
    batch = False
    if getattr(gvar, 'use_oss_for_state', False):
        gvar.oss_tradelog_batch_active = True
        gvar._oss_tradelog_pending = []
        batch = True
    try:
        end_str = _bar_end_time_str(ContextInfo)
        if end_str:
            _run_once(ContextInfo, end_str)
    finally:
        if batch:
            pending = ''.join(gvar._oss_tradelog_pending or [])
            gvar._oss_tradelog_pending = []
            gvar.oss_tradelog_batch_active = False
            if pending:
                try:
                    old = _oss_read_utf8_body(gvar.oss_key_tradelog)
                    _oss_put_utf8_body(gvar.oss_key_tradelog, old + pending, 'text/plain')
                except Exception as e:
                    print('[OSS] tradelog flush: %s' % e)
        _flush_deal_log_if_idle()
        flush_deferred_oss_position(ContextInfo)


def flush_deferred_oss_position(ContextInfo):
    if gvar.is_backtest:
        return
    _flush_deal_log_if_idle()
    if getattr(gvar, '_deal_log_batch', None) is not None:
        return
    _flush_oss_position_deferred()


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.pivots = {}
    gvar.pivot_ymd = None
    gvar.martin_layer = 0
    gvar.tp_done = set()
    gvar._deal_log_batch = None

    if gvar.is_backtest:
        gvar.quick_trade = 0
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        gvar.strategy_position = {}
        log_info('[%s] 回测 5m | %s | 三层权重 %s | OSS账本逻辑(内存)' % (
            SCRIPT_VERSION, STOCK_CODE, LAYER_WEIGHTS))
        log_info('回测主图请选 5 分钟；结构止损 收盘<%s；分批止盈 %s 各卖约1/3' % (
            STRUCT_STOP_LEVEL, '/'.join(TAKE_PROFIT_LEVELS)))
    else:
        gvar.quick_trade = 1
        if OSS_STATE_ENABLED:
            _init_oss_for_strategy()
        load_strategy_position()
        gvar.martin_layer = int(getattr(gvar, 'martin_layer', 0) or 0)
        log_info('[%s] 实盘 | %s | OSS=%s' % (SCRIPT_VERSION, STOCK_CODE, gvar.use_oss_for_state))
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_pivot_martin', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', rt)


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    if (dealInfo.m_strTradeDate + dealInfo.m_strTradeTime) < stg:
        return
    code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
    if _norm_code(code) != _norm_code(STOCK_CODE):
        return
    px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
    vol = int(getattr(dealInfo, 'm_nVolume', 0) or 0)
    if vol <= 0 or px <= 0:
        return
    ymd = dealInfo.m_strTradeDate
    if len(ymd) == 8:
        ymd = '%s-%s-%s' % (ymd[0:4], ymd[4:6], ymd[6:8])
    if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
        _ledger_apply_buy(vol, px, ymd)
        side = '买入'
    else:
        _ledger_apply_sell(vol, px)
        side = '卖出'
    save_strategy_position(defer_oss=True)
    _deal_log_accumulate(code, side, vol, px)


def handle_pending_orders(ContextInfo):
    if gvar.is_backtest:
        return
    orders = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME) or []
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    now = datetime.now().strftime('%H%M%S')
    for o in orders:
        ts = o.m_strInsertDate + o.m_strInsertTime
        if ts < stg or o.m_strOrderSysID in gvar.canceling_order_id_list:
            continue
        if o.m_nOrderStatus in (ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']):
            dt = datetime.strptime(now, '%H%M%S') - datetime.strptime(o.m_strInsertTime, '%H%M%S')
            if dt.total_seconds() > ORDER_TIMEOUT:
                gvar.canceling_order_id_list.append(o.m_strOrderSysID)
                cancel(o.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or not gvar.canceling_order_id_list:
        return
    orders = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME) or []
    for o in orders:
        if o.m_strOrderSysID not in gvar.canceling_order_id_list:
            continue
        if o.m_nOrderStatus not in (ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED'], ORDER_STATUS['PARTSUCC_CANCEL']):
            continue
        gvar.canceling_order_id_list.remove(o.m_strOrderSysID)
        rem = o.m_nVolumeTotalOriginal - o.m_nVolumeTraded
        if o.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
            rem = int(rem / 100) * 100
            if rem >= 100:
                prt, prx = _passorder_px(None)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, prt, prx, rem,
                          STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            rem = int(rem / 100) * 100
            hold = _ledger_hold_volume()
            rem = min(rem, hold)
            if rem >= 100:
                prt, prx = _passorder_px(None)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, prt, prx, rem,
                          STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
