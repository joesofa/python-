#encoding:gbk
'''
159949 枢轴区间带 · 日内二层马丁 — QMT 回测+实盘一体（OSS 账本）

逻辑（由原 Pivot-Zone 二层脚本迁移）：
- 前日 H/L/C + ATR(14) 计算 PP 及 S1/S2/R1/R2 区间带（带宽 ATR×ZONE_ATR_MULT）
- 开盘>=PP 或 开盘在[S1下沿,PP) 可做多；开盘<S1下沿观望
- 第1层：进入S1区，开盘在S1~PP时首层/回踩走廊，或强势开盘后PP附近回踩小首层；第2层：进入S2区
- 止盈：回升 PP 减仓 10%；触及 R1 区带减 80%；剩余尾仓跌回PP或触及R2全平；卖出遵守T+1，仅卖昨日以前持仓
- v1.6(20260922)：交易窗口延至15:00（60m主图含收盘决策点，加仓仍受14:30限制）；R1减仓50%→80%（60m口径全区间反事实验证：+25.9%→+35.4%，MDD 19.6%→17.1%）
- 止损：5m 收盘 <= S2 下沿(s2_lo) 全平
- 日内净值回撤>=DAILY_LOSS_LIM 强平；默认不尾盘强平（ENABLE_EOD_FLAT=False）
- 实盘 OSS 账本，不读柜台 POSITION；回测内存账本

环境变量：OSS_ACCESS_KEY_ID、OSS_ACCESS_KEY_SECRET（或 ALIYUN_*）
'''
import os
import json
import hmac
import hashlib
import base64
import datetime as _dt
import requests
from datetime import datetime, timedelta

# =========== 账户与标的 ===========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MONEY = 50000
STRATEGY_PATH = r'D:\迅投QMT实盘交易端_一创证券版\python'
BROKER_FORBIDS_FILE_IO = True

STOCK_CODE = '159949.SZ'
STRATEGY_NAME = 'PivotZone2L159949'
SCRIPT_VERSION = 'PivotZone2L159949-v1.6-T1'

BAR_PERIOD = '5m'
PIVOT_PERIOD = '1d'

MAX_LAYERS = 2
LAYER1_RATIO = 0.40
LAYER2_RATIO = 0.60
POSITION_BUDGET_PCT = 0.95
COMPOUND_POSITION_BUDGET = True
PP_PULLBACK_ENTRY = True
PP_PULLBACK_LAYER1_RATIO = 0.35
PP_NEAR_PULLBACK_ATR_MULT = 0.08

ATR_PERIOD = 14
ZONE_ATR_MULT = 0.60
DAILY_LOSS_LIM = 0.05
TP_PP_REDUCE = True
TP_PP_REDUCE_PCT = 0.10
TP_R1_REDUCE = True
TP_R1_REDUCE_PCT = 0.80
TP_R1_TRAIL_TO_PP = True

TRADE_WINDOW_START = 93000
TRADE_WINDOW_END = 150000
NO_NEW_LAYER_AFTER = 143000
FORCE_FLAT_TIME = 145500
ENABLE_EOD_FLAT = False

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

OSS_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = (
    os.environ.get('OSS_ACCESS_KEY_ID')
    or os.environ.get('ALIYUN_OSS_ACCESS_KEY_ID')
    or os.environ.get('ALIYUN_ACCESS_KEY_ID')
    or ''
)
OSS_ACCESS_KEY_SECRET = (
    os.environ.get('OSS_ACCESS_KEY_SECRET')
    or os.environ.get('ALIYUN_OSS_ACCESS_KEY_SECRET')
    or os.environ.get('ALIYUN_ACCESS_KEY_SECRET')
    or ''
)
OSS_BUCKET_NAME = os.environ.get('OSS_BUCKET_NAME', 'quantlily')
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_OBJECT_PREFIX = '159949PivotZone2L/'
PROXY_ENABLED = False
PROXY_URL = 'http://127.0.0.1:8899'
OSS_POSITION_META_KEYS = (
    '_available_cash', '_martin_layer', '_pivot_ymd', '_avg_cost', '_tp_done',
    '_day_start_nav', '_daily_stopped', '_entry_allow', '_entry_bias_mode', '_open_first_layer_done',
)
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
gvar.trade_day_ymd = None
gvar.day_start_nav = float(ACCOUNT_MONEY)
gvar.daily_stopped = False
gvar.entry_allow = False
gvar.entry_bias_mode = None
gvar.today_open = None
gvar.open_first_layer_done = False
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
    ent = (gvar.strategy_position or {}).get(STOCK_CODE)
    if not ent:
        for k, v in (gvar.strategy_position or {}).items():
            if _norm_code(k) == _norm_code(STOCK_CODE) and isinstance(v, dict):
                ent = v
                break
    if not ent:
        return float(getattr(gvar, '_avg_cost', 0) or 0)
    return float(ent.get('avg_cost', 0) or getattr(gvar, '_avg_cost', 0) or 0)


def _strategy_nav(px):
    return float(gvar.strategy_available_cash) + _ledger_hold_volume() * float(px)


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
        if int(pos.get('today_buy_volume', 0) or 0) > 0:
            if pos.get('today_buy_date'):
                entry['today_buy_date'] = str(pos['today_buy_date'])
            entry['today_buy_volume'] = int(pos.get('today_buy_volume', 0) or 0)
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
        to_save['_day_start_nav'] = round(float(getattr(gvar, 'day_start_nav', ACCOUNT_MONEY)), 2)
        to_save['_daily_stopped'] = bool(getattr(gvar, 'daily_stopped', False))
        to_save['_entry_allow'] = bool(getattr(gvar, 'entry_allow', False))
        if gvar.entry_bias_mode:
            to_save['_entry_bias_mode'] = str(gvar.entry_bias_mode)
        to_save['_open_first_layer_done'] = bool(getattr(gvar, 'open_first_layer_done', False))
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
            log_info('[OSS] 已写入 position.json cash=%.2f layer=%d' % (
                gvar.strategy_available_cash, gvar.martin_layer))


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
        gvar.day_start_nav = float(data.get('_day_start_nav', ACCOUNT_MONEY) or ACCOUNT_MONEY)
        gvar.daily_stopped = bool(data.get('_daily_stopped', False))
        gvar.entry_allow = bool(data.get('_entry_allow', False))
        gvar.entry_bias_mode = str(data.get('_entry_bias_mode', '') or '') or None
        gvar.open_first_layer_done = bool(data.get('_open_first_layer_done', False))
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


def _reset_tp_tracking():
    gvar.tp_done = set()


def _compact_ymd(ymd):
    return ''.join(c for c in str(ymd or '') if c.isdigit())[:8]


def _same_ymd(a, b):
    ca = _compact_ymd(a)
    cb = _compact_ymd(b)
    return bool(ca and cb and ca == cb)


def _ledger_today_buy_volume(ymd):
    ent = (gvar.strategy_position or {}).get(STOCK_CODE)
    if not ent:
        for k, v in (gvar.strategy_position or {}).items():
            if _norm_code(k) == _norm_code(STOCK_CODE) and isinstance(v, dict):
                ent = v
                break
    if not ent:
        return 0
    vol = int(ent.get('volume', 0) or 0)
    tbv = int(ent.get('today_buy_volume', 0) or 0)
    if tbv > 0 and _same_ymd(ent.get('today_buy_date'), ymd):
        return min(vol, tbv)
    if tbv <= 0 and _same_ymd(ent.get('buy_date'), ymd):
        return vol
    return 0


def _ledger_sellable_volume(ymd):
    hold = _ledger_hold_volume()
    today_buy = _ledger_today_buy_volume(ymd)
    return max(0, hold - today_buy)


def _roll_t1_flags_for_day(ymd):
    for k, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(k) or not isinstance(ent, dict):
            continue
        if not _same_ymd(ent.get('today_buy_date'), ymd):
            ent['today_buy_volume'] = 0
            ent['today_buy_date'] = ''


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
    if _same_ymd(ent.get('today_buy_date'), ymd):
        ent['today_buy_volume'] = int(ent.get('today_buy_volume', 0) or 0) + int(vol)
    else:
        ent['today_buy_date'] = ymd
        ent['today_buy_volume'] = int(vol)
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


# ---------- 区间枢轴 ----------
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
                continue
            if len(df.index) > 1 and df.index[0] > df.index[-1]:
                df = df.iloc[::-1].copy()
            return df
        except Exception as e:
            last_err = e
    if last_err is not None:
        log_info('get_market_data_ex %s: %s end=%s' % (period, last_err, end_time))
    return None


def _calc_atr_series(d, period):
    if d is None or len(d) < period + 2:
        return None
    tr_list = []
    for i in range(1, len(d)):
        h = float(d['high'].iloc[i])
        l = float(d['low'].iloc[i])
        pc = float(d['close'].iloc[i - 1])
        tr_list.append(max(h - l, abs(h - pc), abs(l - pc)))
    if len(tr_list) < period:
        return None
    return sum(tr_list[-period:]) / float(period)


def _calc_zone_pivot_dict(H, L, C, atr, zone_mult):
    pp = (H + L + C) / 3.0
    half_band = (H - L) / 2.0
    full_band = H - L
    zone = atr * zone_mult / 2.0
    s1_mid = pp - half_band
    s2_mid = pp - full_band
    r1_mid = pp + half_band
    r2_mid = pp + full_band
    return {
        'PP': pp, 'atr': atr,
        's1_lo': s1_mid - zone, 's1_hi': s1_mid + zone,
        's2_lo': s2_mid - zone, 's2_hi': s2_mid + zone,
        'r1_lo': r1_mid - zone, 'r1_hi': r1_mid + zone,
        'r2_lo': r2_mid - zone, 'r2_hi': r2_mid + zone,
        's2_price': s2_mid - zone,
    }


def _calc_zone_pivots_from_daily(df_daily, trade_ymd):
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
    hist = d.iloc[:ref_idx + 1]
    atr = _calc_atr_series(hist, ATR_PERIOD)
    if atr is None or atr <= 0:
        return None
    H = float(d['high'].iloc[ref_idx])
    L = float(d['low'].iloc[ref_idx])
    C = float(d['close'].iloc[ref_idx])
    return _calc_zone_pivot_dict(H, L, C, atr, ZONE_ATR_MULT)


def _ensure_zone_pivots(ContextInfo, trade_ymd):
    if gvar.pivot_ymd == trade_ymd and gvar.pivots:
        return gvar.pivots
    end_s = trade_ymd.replace('-', '') + '150000'
    df = _fetch_bars(ContextInfo, PIVOT_PERIOD, end_s, ATR_PERIOD + 10, subscribe=False)
    pv = _calc_zone_pivots_from_daily(df, trade_ymd)
    if not pv:
        return None
    gvar.pivots = pv
    gvar.pivot_ymd = trade_ymd
    log_info('[枢轴] %s PP=%.4f S1=[%.4f,%.4f] S2=[%.4f,%.4f] R1=[%.4f,%.4f] ATR=%.4f SL=%.4f' % (
        trade_ymd, pv['PP'], pv['s1_lo'], pv['s1_hi'], pv['s2_lo'], pv['s2_hi'],
        pv['r1_lo'], pv['r1_hi'], pv['atr'], pv['s2_price']))
    return pv


def _zone(key):
    return float((gvar.pivots or {}).get(key, 0) or 0)


def _bar_hits_zone(l, h, lo, hi):
    if lo <= 0 or hi <= 0 or lo > hi:
        return False
    return l <= hi and h >= lo


def _resolve_open_bias(open_px, pp, s1_lo, s1_hi):
    '''开盘<S1下沿观望；[S1下沿,PP)可做多；>=PP可做多'''
    if pp <= 0 or s1_lo <= 0:
        return False, 'wait', '枢轴无效'
    if open_px < s1_lo:
        return False, 'wait', '开盘<S1下沿观望'
    if open_px < pp:
        return True, 'between', '开盘在S1~PP间可做多'
    return True, 'above_pp', '开盘>=PP可做多'


def _layer0_entry_ok(h, l, c, s1_lo, s1_hi, pp, mode):
    if _bar_hits_zone(l, h, s1_lo, s1_hi):
        return True, '进入S1区'
    if mode == 'between' and pp > s1_lo:
        if l <= pp and h >= s1_lo and s1_lo < c < pp:
            return True, 'S1~PP走廊'
        if l <= s1_hi and h >= s1_lo and c >= s1_lo:
            return True, 'S1区内回踩'
    if mode == 'above_pp' and pp > 0 and s1_hi > 0:
        if l <= pp and h >= s1_hi and c > s1_hi:
            return True, '回踩S1~PP'
    return False, ''


def _ensure_trade_day(ymd, nav_px):
    if gvar.trade_day_ymd == ymd:
        return
    gvar.trade_day_ymd = ymd
    _roll_t1_flags_for_day(ymd)
    gvar.day_start_nav = _strategy_nav(nav_px) if nav_px > 0 else float(ACCOUNT_MONEY)
    gvar.daily_stopped = False
    gvar.entry_allow = False
    gvar.entry_bias_mode = None
    gvar.today_open = None
    gvar.open_first_layer_done = False
    _reset_tp_tracking()


def _budget_base_cash(ref_px=None):
    if not COMPOUND_POSITION_BUDGET:
        return float(ACCOUNT_MONEY)
    px = float(ref_px or 0)
    if px <= 0:
        px = _ledger_avg_cost()
    if px > 0:
        return max(0.0, _strategy_nav(px))
    return max(0.0, float(gvar.strategy_available_cash))


def _layer_budget_cash(layer_idx, ref_px=None, budget_ratio=None):
    total = _budget_base_cash(ref_px) * float(POSITION_BUDGET_PCT)
    ratio = float(budget_ratio) if budget_ratio is not None else (LAYER1_RATIO if layer_idx == 0 else LAYER2_RATIO)
    return 0.999 * total * ratio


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


def _try_buy_layer(ContextInfo, layer_idx, px, ymd, reason, budget_ratio=None):
    cash_need = _layer_budget_cash(layer_idx, px, budget_ratio)
    cash = float(gvar.strategy_available_cash)
    if cash < cash_need * 0.5:
        cash_need = cash
    if cash_need < 100:
        log_info('[加仓跳过] 层%d 现金不足 %.2f' % (layer_idx + 1, cash))
        return False
    vol = int(cash_need / float(px) / 100) * 100
    if vol < 100:
        log_info('[加仓跳过] 层%d 不足一手' % (layer_idx + 1))
        return False
    prt, prx = _passorder_px(px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    pct = (float(budget_ratio) if budget_ratio is not None else (LAYER1_RATIO if layer_idx == 0 else LAYER2_RATIO)) * 100
    log_info('[买进] 层%d/%d %d股 @%.3f 预算%.0f%% | %s' % (
        layer_idx + 1, MAX_LAYERS, vol, px, pct, reason))
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, prt, prx, vol,
              STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        _ledger_apply_buy(vol, float(px), ymd)
        save_strategy_position()
        log_info('成交回报 买入 %d股 @%.3f | 层%d' % (vol, px, gvar.martin_layer))
    return True


def _try_sell_partial(ContextInfo, vol, px, reason, layer_after=None, ymd=None):
    sellable = _ledger_sellable_volume(ymd or getattr(gvar, 'trade_day_ymd', None))
    if sellable < 100:
        log_info('[卖出跳过] T+1无可卖持仓 hold=%d today_buy=%d | %s' % (
            _ledger_hold_volume(), _ledger_today_buy_volume(ymd or getattr(gvar, 'trade_day_ymd', None)), reason))
        return 0
    vol = min(int(vol), int(sellable))
    vol = int(vol / 100) * 100
    if vol < 100:
        return 0
    prt, prx = _passorder_px(px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    log_info('[卖出] %s %d股 @%.3f | %s' % (STOCK_CODE, vol, px, reason))
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, prt, prx, vol,
              STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        _ledger_apply_sell(vol, float(px))
        if layer_after is not None:
            gvar.martin_layer = int(layer_after)
        save_strategy_position()
        log_info('成交回报 卖出 %d股 @%.3f 剩%d 层=%d' % (
            vol, px, _ledger_hold_volume(), gvar.martin_layer))
    return int(vol)


def _try_sell_all(ContextInfo, vol, px, reason, ymd=None):
    sellable = _ledger_sellable_volume(ymd or getattr(gvar, 'trade_day_ymd', None))
    if sellable < 100:
        log_info('[卖出跳过] T+1无可卖持仓 hold=%d today_buy=%d | %s' % (
            _ledger_hold_volume(), _ledger_today_buy_volume(ymd or getattr(gvar, 'trade_day_ymd', None)), reason))
        return 0
    vol = min(int(vol), int(sellable))
    vol = int(vol / 100) * 100
    if vol < 100:
        return 0
    prt, prx = _passorder_px(px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    log_info('[卖出] %s %d股 @%.3f | %s' % (STOCK_CODE, vol, px, reason))
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, prt, prx, vol,
              STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        _ledger_apply_sell(vol, float(px))
        if _ledger_hold_volume() <= 0:
            gvar.martin_layer = 0
            _reset_tp_tracking()
        save_strategy_position()
        log_info('成交回报 卖出 %d股 @%.3f' % (vol, px))
    return int(vol)


def _try_sell_pp_reduce(ContextInfo, c, ymd=None):
    hold = _ledger_hold_volume()
    if hold < 100:
        return 0
    sell_v = int(hold * float(TP_PP_REDUCE_PCT) / 100) * 100
    sell_v = min(sell_v, hold)
    if sell_v < 100:
        return 0
    sent = _try_sell_partial(
        ContextInfo, sell_v, c, '止盈 回到PP 减%.0f%%' % (TP_PP_REDUCE_PCT * 100), ymd=ymd)
    if sent >= 100:
        gvar.tp_done.add('PP')
    return sent


def _try_sell_r1_reduce(ContextInfo, c, ymd=None):
    hold = _ledger_hold_volume()
    if hold < 100:
        return 0
    sell_v = int(hold * float(TP_R1_REDUCE_PCT) / 100) * 100
    sell_v = min(sell_v, hold)
    if sell_v < 100:
        return 0
    sent = _try_sell_partial(
        ContextInfo, sell_v, c, '止盈 触及R1区 减%.0f%%' % (TP_R1_REDUCE_PCT * 100), ymd=ymd)
    if sent >= 100:
        gvar.tp_done.add('R1')
    return sent


def _run_once(ContextInfo, end_str):
    if not end_str or gvar.last_bar_time == end_str:
        return
    hhmmss = _hhmmss_from_bar(end_str)
    if hhmmss < TRADE_WINDOW_START or hhmmss > TRADE_WINDOW_END:
        return
    ymd = _ymd_from_bar(end_str)
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        reload_strategy_position_from_oss()

    pv = _ensure_zone_pivots(ContextInfo, ymd)
    if not pv:
        return

    df = _fetch_bars(ContextInfo, BAR_PERIOD, end_str, 20)
    if df is None or len(df) < 1:
        if gvar.is_backtest and getattr(gvar, '_warn5m_day', None) != ymd:
            gvar._warn5m_day = ymd
            log_info('[数据] 5m 无K线 end=%s（主图请选5m）' % end_str)
        return
    row = df.iloc[-1]
    o, h, l, c = float(row['open']), float(row['high']), float(row['low']), float(row['close'])
    gvar.last_bar_time = end_str

    _ensure_trade_day(ymd, c)
    pp = _zone('PP')
    s1_lo, s1_hi = _zone('s1_lo'), _zone('s1_hi')
    if gvar.today_open is None and hhmmss >= TRADE_WINDOW_START:
        gvar.today_open = o
        allow, mode, msg = _resolve_open_bias(o, pp, s1_lo, s1_hi)
        gvar.entry_allow = allow
        gvar.entry_bias_mode = mode
        gvar.open_first_layer_done = False
        log_info('[开盘] open=%.4f PP=%.4f S1=[%.4f,%.4f] %s' % (o, pp, s1_lo, s1_hi, msg))

    if gvar.daily_stopped:
        return

    hold = _ledger_hold_volume()
    s2_price = _zone('s2_price')
    r1_lo = _zone('r1_lo')
    r2_lo = _zone('r2_lo')

    # 日内强停
    nav = _strategy_nav(c)
    if gvar.day_start_nav > 0:
        loss = (gvar.day_start_nav - nav) / gvar.day_start_nav
        if loss >= DAILY_LOSS_LIM and hold >= 100:
            log_info('[日内强停] 回撤%.2f%%>=%.0f%%' % (loss * 100, DAILY_LOSS_LIM * 100))
            _try_sell_all(ContextInfo, hold, c, '日内强停', ymd=ymd)
            gvar.daily_stopped = True
            return

    if hold >= 100:
        if s2_price > 0 and c <= s2_price:
            _try_sell_all(ContextInfo, hold, c, '止损 收盘<=S2下沿%.4f' % s2_price, ymd=ymd)
            return
        if TP_PP_REDUCE and gvar.martin_layer >= 1 and h >= pp and 'PP' not in gvar.tp_done:
            sent = _try_sell_pp_reduce(ContextInfo, c, ymd=ymd)
            hold = max(0, hold - int(sent or 0))
        if hold >= 100 and r2_lo > 0 and h >= r2_lo:
            _try_sell_all(ContextInfo, hold, c, '止盈 触及R2区', ymd=ymd)
            return
        if TP_R1_REDUCE and hold >= 100 and r1_lo > 0 and h >= r1_lo and 'R1' not in gvar.tp_done:
            sent = _try_sell_r1_reduce(ContextInfo, c, ymd=ymd)
            hold = max(0, hold - int(sent or 0))
        if TP_R1_TRAIL_TO_PP and hold >= 100 and 'R1' in gvar.tp_done and pp > 0 and c <= pp:
            _try_sell_all(ContextInfo, hold, c, 'R1尾仓回落至PP止盈', ymd=ymd)
            return
        if ENABLE_EOD_FLAT and hold >= 100 and hhmmss >= FORCE_FLAT_TIME:
            _try_sell_all(ContextInfo, hold, c, '日终强平', ymd=ymd)
            return

    if gvar.daily_stopped or hhmmss >= NO_NEW_LAYER_AFTER:
        return
    if not gvar.entry_allow:
        return

    cur_layer = int(gvar.martin_layer or 0)
    if cur_layer >= MAX_LAYERS:
        return

    s2_lo, s2_hi = _zone('s2_lo'), _zone('s2_hi')
    mode = getattr(gvar, 'entry_bias_mode', None) or 'above_pp'

    if cur_layer == 0:
        bought = False
        if PP_PULLBACK_ENTRY and mode == 'above_pp' and not gvar.open_first_layer_done:
            atr = _zone('atr')
            near_pp = pp + max(0.0, atr) * float(PP_NEAR_PULLBACK_ATR_MULT)
            if pp > 0 and l <= near_pp and c >= pp:
                bought = _try_buy_layer(
                    ContextInfo, 0, c, ymd, '强势开盘PP附近回踩小首层', PP_PULLBACK_LAYER1_RATIO)
                if bought:
                    gvar.open_first_layer_done = True
        if mode == 'between' and not gvar.open_first_layer_done:
            bought = _try_buy_layer(ContextInfo, 0, c, ymd, '开盘S1~PP首层')
            if bought:
                gvar.open_first_layer_done = True
        if not bought and int(gvar.martin_layer or 0) == 0:
            ok, reason = _layer0_entry_ok(h, l, c, s1_lo, s1_hi, pp, mode)
            if ok:
                _try_buy_layer(ContextInfo, 0, c, ymd, reason)
    elif cur_layer == 1 and _bar_hits_zone(l, h, s2_lo, s2_hi):
        _try_buy_layer(ContextInfo, 1, c, ymd, '进入S2区')


def handlebar(ContextInfo):
    end_str = _bar_end_time_str(ContextInfo)
    if not end_str:
        return
    _run_once(ContextInfo, end_str)


def on_timer_zone2l(ContextInfo):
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
    gvar.trade_day_ymd = None
    gvar.daily_stopped = False
    gvar._deal_log_batch = None

    if gvar.is_backtest:
        gvar.quick_trade = 0
        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        gvar.strategy_position = {}
        gvar.day_start_nav = float(ACCOUNT_MONEY)
        log_info('[%s] 回测 %s | %s | 二层 %.0f%%/%.0f%% | OSS账本(内存)' % (
            SCRIPT_VERSION, BAR_PERIOD, STOCK_CODE, LAYER1_RATIO * 100, LAYER2_RATIO * 100))
        log_info('区间ATR×%.2f；复利预算=%s；PP附近%.2fATR小首层；PP减%.0f%%；R1减%.0f%%留尾仓；止损<=S2下沿；尾盘强平=%s' % (
            ZONE_ATR_MULT, '开' if COMPOUND_POSITION_BUDGET else '关',
            PP_NEAR_PULLBACK_ATR_MULT,
            TP_PP_REDUCE_PCT * 100, TP_R1_REDUCE_PCT * 100,
            '开' if ENABLE_EOD_FLAT else '关'))
    else:
        gvar.quick_trade = 1
        if OSS_STATE_ENABLED:
            _init_oss_for_strategy()
        load_strategy_position()
        gvar.martin_layer = int(getattr(gvar, 'martin_layer', 0) or 0)
        log_info('[%s] 实盘 | %s | OSS=%s' % (SCRIPT_VERSION, STOCK_CODE, gvar.use_oss_for_state))
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_zone2l', '10nSecond', rt)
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
