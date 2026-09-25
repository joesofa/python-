#encoding:gbk
# ���ԣ�159949 ���߹��� VWAP ͻ��/���ƣ��ز�ʵ��һ�� + OSS �˱���
# �߼������̼�ͻ�� VWAP ���룻�ֲ��е��� VWAP ȫ������
# VWAP = sum(amount)/sum(volume*100)��ANTI_LOOKAHEAD ʱ VWAP �������� K
# ʵ�̴��� STRATEGY_TRADETIME~END��Ĭ�� 14:55~14:57�������������޸���ֹ��
# OSS�˱���deal_callback �����ڴ棻���߳� flush position.json��PUT ���>=2.5s
import os
import json
import math
import hmac
import hashlib
import base64
import datetime as _dt

import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta

# ===========��������==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1
STRATEGY_TRADETIME = '14:55:00'
STRATEGY_TRADETIME_END = '14:57:00'
ORDER_TIMEOUT = 60
ORDER_TIMEOUT_SELL = 10
LIVE_SELL_PRICE_DISCOUNT = 0.998
LIVE_SELL_PRICE_TICK = 0.001
BACKTEST_ROTATION_BUY_CASH_FACTOR = 0.999
BACKTEST_POST_SELL_SLEEP_SEC = 0
BACKTEST_BUY_PRICE_PAD = 1.002
BACKTEST_BUY_LOT_TRIM = 2
BACKTEST_BUY_YUAN_RESERVE = 100.0
BACKTEST_BUY_PRICE_TICK = 0.001
LIVE_ROTATION_POST_SELL_MAX_WAIT_SEC = 10.0
LIVE_ROTATION_POST_SELL_POLL_SEC = 0.5
LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC = 0.5
LIVE_ROTATION_POST_BUY_MAX_WAIT_SEC = 30.0
LIVE_ROTATION_POST_BUY_POLL_SEC = 0.5
LIVE_ROTATION_POST_BUY_INITIAL_SLEEP_SEC = 0.3
_LOCAL_STRATEGY_ROOT = r'D:\ѸͶQMTʵ�̽��׶�_һ��֤ȯ��\userdata\users'
BROKER_FORBIDS_FILE_IO = True

OSS_STRATEGY_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_HTTP_PROXY_ENABLED = False
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'
OSS_HTTP_TIMEOUT_SEC = 12
OSS_PUT_MIN_INTERVAL_SEC = 2.5
LIVE_ROTATION_POST_DEAL_LEDGER_WAIT_SEC = 5.0
OSS_OBJECT_PREFIX = 'VWAPDaily159949/'
STRATEGY_NAME = 'VWAPDaily159949'

# ---------- VWAP ���Բ��� ----------
SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]
VWAP_N = 15
ANTI_LOOKAHEAD = True
USE_VOLUME_FILTER = False
VOL_LOOKBACK = 20
BREAKOUT_EPS = 0.0005
BREAKOUT_USE_GE = True
BREAKDOWN_EPS = 0.0005
POSITION_CASH_PCT = 0.98
MAX_ENTRIES_PER_DAY = 5
DAILY_VOL_SHARES_PER_LOT = 100

STRATEGY_TRS_STOP_PCT = None
TRS_STOP_PCT_BY_CODE = {}
STARTUP_DOWNLOAD_RECENT_ENABLED = True
STARTUP_DOWNLOAD_LOOKBACK_DAYS = 60
STARTUP_DOWNLOAD_PERIODS = ('1d',)

OSS_POSITION_META_KEYS = ('_available_cash', '_rotation_done_date')

# ===========ȫ�ֱ���==================
class GlobalVariable(object):
    pass

gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.strategy_folder = None
gvar.position_file = None
gvar.tradelog_file = None
gvar.quick_trade = 0
gvar.strategy_position = {}
gvar.trs_stop_by_code = {}
gvar.bt_rotation_date = None
gvar.live_rotation_date = None
gvar.rotation_done_date = None
gvar.bt_handlebar_banner_date = None
gvar.canceling_order_id_list = []
gvar.strategy_available_cash = float(ACCOUNT_MONEY)
gvar.vwap_fail_logged = False
gvar.entries_today = None
gvar.use_oss_for_state = False
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []
gvar._oss_position_deferred = False
gvar._oss_empty_reload_warned = False
gvar._oss_position_last_blob = None
gvar._oss_last_put_mono = 0.0
gvar._rotation_ledger_sold = set()
gvar._rotation_ledger_bought = set()

if BROKER_FORBIDS_FILE_IO:
    gvar.strategy_folder = None
    gvar.position_file = None
    gvar.tradelog_file = None


def _broker_file_io_blocked():
    return BROKER_FORBIDS_FILE_IO and not getattr(gvar, 'use_oss_for_state', False)
# =====================================================================
#  OSS HTTP API�������������� oss2��OSS V1 ǩ�� HMAC-SHA1��
#  �ɹ���֤�������й� endpoint https://{bucket}.oss-cn-shanghai.aliyuncs.com
# =====================================================================

def _oss_sign_v1(method, object_key='', content_type='', content_md5=''):
    '''���� OSS V1 Authorization ͷ�� Date ͷ'''
    from urllib.parse import quote as _quote
    date_gmt = _dt.datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')
    resource = '/' + OSS_BUCKET_NAME + '/'
    if object_key:
        resource += object_key
    sts = '\n'.join([method, content_md5, content_type, date_gmt, resource])
    sig = base64.b64encode(
        hmac.new(
            OSS_ACCESS_KEY_SECRET.encode('utf-8'),
            sts.encode('utf-8'),
            hashlib.sha1
        ).digest()
    ).decode('utf-8')
    hdrs = {
        'Date': date_gmt,
        'Authorization': 'OSS ' + OSS_ACCESS_KEY_ID + ':' + sig,
    }
    if content_type:
        hdrs['Content-Type'] = content_type
    return hdrs


def _oss_url(object_key=''):
    from urllib.parse import quote as _quote
    base = (OSS_HTTP_PROXY_URL if OSS_HTTP_PROXY_ENABLED else OSS_ENDPOINT).rstrip('/')
    if object_key:
        return base + '/' + _quote(object_key, safe='/')
    return base + '/'


def _init_oss_for_strategy():
    '''��ʼ�� OSS HTTP ������ʧ�����׳��� init_strategy_files ����'''
    import socket
    from urllib.parse import urlparse as _urlparse
    proxy_str = OSS_HTTP_PROXY_URL if OSS_HTTP_PROXY_ENABLED else OSS_ENDPOINT
    proxy_host = '127.0.0.1'
    proxy_port = 8899
    try:
        parsed = _urlparse(proxy_str)
        proxy_host = parsed.hostname or '127.0.0.1'
        if OSS_HTTP_PROXY_ENABLED:
            proxy_port = parsed.port or 8899
        else:
            # ֱ�� OSS��URL ��Ϊ https://bucket.oss-xxx.aliyuncs.com ����ʽ�˿ڣ����� 443�������ô���Ĭ�� 8899
            if parsed.port is not None:
                proxy_port = int(parsed.port)
            elif (parsed.scheme or '').lower() == 'https':
                proxy_port = 443
            else:
                proxy_port = 80
        if OSS_HTTP_PROXY_ENABLED and proxy_host != '127.0.0.1' and proxy_host != 'localhost':
            print('[OSS-����] ��������Ϊ %s��һ�� QMT �����طǹ��� IP�����Ϊ 127.0.0.1 ���ڱ������� oss_proxy��' % proxy_host)
        s = socket.socket()
        s.settimeout(5)
        s.connect((proxy_host, proxy_port))
        s.close()
        mode = '����' if OSS_HTTP_PROXY_ENABLED else 'ֱ��'
        print('[OSS-���] %s socket %s:%d �ɹ�' % (mode, proxy_host, proxy_port))
    except Exception as e:
        mode = '����' if OSS_HTTP_PROXY_ENABLED else 'ֱ��'
        print('[OSS-���] %s socket %s:%d ʧ��: %s' % (mode, proxy_host, proxy_port, e))
    aid = (OSS_ACCESS_KEY_ID or '').strip()
    sec = (OSS_ACCESS_KEY_SECRET or '').strip()
    if not aid or not sec:
        raise RuntimeError('����Դ������д OSS_ACCESS_KEY_ID �� OSS_ACCESS_KEY_SECRET')
    pre = OSS_OBJECT_PREFIX.strip()
    if not pre.endswith('/'):
        pre += '/'
    gvar.oss_key_position = pre + 'position.json'
    gvar.oss_key_tradelog = pre + 'tradelog.txt'
    gvar.use_oss_for_state = True
    gvar.position_file = None
    gvar.tradelog_file = None
    gvar.oss_tradelog_batch_active = True
    gvar._oss_tradelog_pending = []


def _oss_read_utf8_body(key):
    '''GET ���󣬷��� UTF-8 �ַ�����404 ���ؿ��ַ��������������׳���'''
    import requests as _req
    hdrs = _oss_sign_v1('GET', key)
    try:
        to = float(OSS_HTTP_TIMEOUT_SEC)
    except (TypeError, ValueError):
        to = 12.0
    resp = _req.get(_oss_url(key), headers=hdrs, timeout=to)
    if resp.status_code == 404:
        return ''
    if resp.status_code != 200:
        raise RuntimeError('OSS GET %s status=%d body=%s' % (key, resp.status_code, resp.text[:200]))
    return resp.content.decode('utf-8')


def _oss_throttle_put():
    '''���� PUT ֮��ǿ�Ƽ��������һ�� QMT �Ƿ� IP ���и��ʡ�'''
    if getattr(gvar, 'is_backtest', False):
        return
    try:
        min_iv = max(0.0, float(OSS_PUT_MIN_INTERVAL_SEC))
    except (TypeError, ValueError):
        min_iv = 2.5
    if min_iv <= 0:
        return
    last = float(getattr(gvar, '_oss_last_put_mono', 0) or 0)
    gap = ttime.monotonic() - last
    if gap < min_iv:
        ttime.sleep(min_iv - gap)


def _oss_put_utf8_body(key, text, content_type):
    '''PUT ����UTF-8 ���룩��'''
    import requests as _req
    if not isinstance(text, str):
        text = '' if text is None else str(text)
    data = text.encode('utf-8')
    hdrs = _oss_sign_v1('PUT', key, content_type)
    hdrs['Content-Length'] = str(len(data))
    try:
        to = float(OSS_HTTP_TIMEOUT_SEC)
    except (TypeError, ValueError):
        to = 12.0
    _oss_throttle_put()
    resp = _req.put(_oss_url(key), headers=hdrs, data=data, timeout=to)
    if resp.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d body=%s' % (key, resp.status_code, resp.text[:200]))
    gvar._oss_last_put_mono = ttime.monotonic()


def _format_write_exception(exc):
    '''��д��ʧ���쳣չ��Ϊ�ɶ����С�'''
    return '%s: %s' % (type(exc).__name__, exc)


def _oss_append_tradelog_line(fragment):
    key = gvar.oss_key_tradelog
    prev = ''
    try:
        prev = _oss_read_utf8_body(key)
    except Exception as e:
        print('[OSS] ��ȡ tradelog ʧ�ܣ����ӿ��ļ�׷��:', e)
        prev = ''
    _oss_put_utf8_body(key, prev + fragment, 'text/plain; charset=utf-8')


def _oss_live_tradelog_batch_begin():
    '''ʵ�� OSS����ʼ�Ա��ֶ�ʱ���񻺳� tradelog������ GET/PUT Ƶ�ʣ�����һ���Ƿ� IP ���У���'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return False
    gvar.oss_tradelog_batch_active = True
    gvar._oss_tradelog_pending = []
    return True


def _oss_live_tradelog_batch_end(batch_started):
    if batch_started:
        _oss_flush_tradelog_batch()


def _oss_flush_tradelog_batch():
    '''������� tradelog һ����д�� OSS��1 �� GET + 1 �� PUT�������� init ���ʵ�̶�ʱ����ĩβ��'''
    if not getattr(gvar, 'use_oss_for_state', False):
        gvar.oss_tradelog_batch_active = False
        gvar._oss_tradelog_pending = []
        return
    pending = list(getattr(gvar, '_oss_tradelog_pending', None) or [])
    gvar._oss_tradelog_pending = []
    gvar.oss_tradelog_batch_active = False
    if not pending:
        return
    key = gvar.oss_key_tradelog
    try:
        prev = _oss_read_utf8_body(key)
    except Exception as e:
        print('[OSS] flush tradelog GET ʧ��:', e)
        prev = ''
    try:
        _oss_put_utf8_body(key, prev + ''.join(pending), 'text/plain; charset=utf-8')
    except Exception as e:
        print('[OSS] flush tradelog PUT ʧ��:', e)

# =====================================================================


def _persist_position_needed():
    if gvar.is_backtest:
        return False
    if getattr(gvar, 'use_oss_for_state', False):
        return True
    if BROKER_FORBIDS_FILE_IO:
        return False
    return bool(getattr(gvar, 'position_file', None))


def _persist_tradelog_needed():
    if gvar.is_backtest:
        return False
    if getattr(gvar, 'use_oss_for_state', False):
        return True
    if BROKER_FORBIDS_FILE_IO:
        return False
    return bool(gvar.tradelog_file)


def _reserved_position_key(code):
    c = str(code).strip()
    return c.startswith('_') or c in OSS_POSITION_META_KEYS


def _ledger_position_dict():
    '''���ڴ��˱����� {code: {volume}}�����ֶ�/ֹ��ʹ�ã�������̨����'''
    out = {}
    for code, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(ent, dict):
            continue
        vol = int(ent.get('volume', 0) or 0)
        if vol > 0:
            out[code] = {'volume': vol}
    return out


def _ledger_snapshot():
    '''�ڴ��˱����գ����� OSS ˢ��ʱ�ж��Ƿ��б仯�����ⶨʱ��ˢ������'''
    pos = {}
    for code, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(ent, dict):
            continue
        vol = int(ent.get('volume', 0) or 0)
        if vol > 0:
            pos[code] = vol
    cash = round(float(getattr(gvar, 'strategy_available_cash', 0) or 0), 2)
    trs = {}
    for k, v in (getattr(gvar, 'trs_stop_by_code', {}) or {}).items():
        try:
            trs[k] = round(float(v), 4)
        except (TypeError, ValueError):
            pass
    return pos, cash, trs


def reload_strategy_position_from_oss():
    '''ʵ���ֶ�ǰ�� OSS ˢ���˱���use_oss ʱ����ֹ��ʱ�������أ����⸲���ڴ� trs_stop ��ˢ����'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    load_strategy_position(quiet=True)


def _seed_ledger_cash_from_account_money():
    gvar.strategy_position = {}
    gvar.trs_stop_by_code = {}
    gvar.strategy_available_cash = float(ACCOUNT_MONEY)


def _ledger_apply_buy(code, volume, deal_price=None):
    '''���̼߳��ˣ����루ί�з������ɽ��ر����ɵ��ã���'''
    vol = int(volume)
    if vol <= 0:
        return
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    old_vol = int(gvar.strategy_position[code].get('volume', 0) or 0)
    gvar.strategy_position[code]['volume'] = old_vol + vol
    try:
        dp = float(deal_price or 0)
    except (TypeError, ValueError):
        dp = 0.0
    if dp > 0:
        gvar.strategy_available_cash = max(0.0, float(gvar.strategy_available_cash) - vol * dp)
        pct = _trs_stop_pct_for_code(code)
        if pct and pct > 0:
            new_anchor = dp * (1.0 - pct / 100.0)
            prev = gvar.trs_stop_by_code.get(code)
            if old_vol <= 0:
                gvar.trs_stop_by_code[code] = new_anchor
            else:
                gvar.trs_stop_by_code[code] = max(prev, new_anchor) if prev is not None else new_anchor


def _ledger_apply_sell(code, volume, deal_price=None):
    '''���̼߳��ˣ�������'''
    vol = int(volume)
    if vol <= 0 or code not in gvar.strategy_position:
        return
    try:
        dp = float(deal_price or 0)
    except (TypeError, ValueError):
        dp = 0.0
    cur = int(gvar.strategy_position[code].get('volume', 0) or 0)
    sold = min(vol, cur)
    gvar.strategy_position[code]['volume'] = cur - sold
    if gvar.strategy_position[code]['volume'] <= 0:
        del gvar.strategy_position[code]
        _trs_stop_clear(code)
    if dp >= 0:
        gvar.strategy_available_cash = float(gvar.strategy_available_cash) + sold * dp


def _collect_strategy_position_dict():
    '''�ڴ� strategy_position -> �� position.json ͬ�ṹ�� dict'''
    to_save = {}
    for code, pos_info in gvar.strategy_position.items():
        if _reserved_position_key(code):
            continue
        entry = {'volume': int(pos_info.get('volume', 0) or 0)}
        if code in gvar.trs_stop_by_code:
            entry['trs_stop'] = round(float(gvar.trs_stop_by_code[code]), 4)
        to_save[code] = entry
    if getattr(gvar, 'use_oss_for_state', False):
        to_save['_available_cash'] = round(float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)), 2)
        done = getattr(gvar, 'rotation_done_date', None)
        if done:
            to_save['_rotation_done_date'] = str(done)[:8]
    return to_save


def _position_json_blob(to_save):
    return json.dumps(to_save, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _position_blob_from_oss_raw(raw):
    '''�� OSS position.json ��������淶��Ϊ�� _collect һ�µ� blob�������ж��ƶ��Ƿ�仯����'''
    to_save = {}
    if not isinstance(raw, dict):
        return _position_json_blob({})
    cash_meta = raw.get('_available_cash')
    if cash_meta is not None:
        try:
            to_save['_available_cash'] = round(float(cash_meta), 2)
        except (TypeError, ValueError):
            pass
    rot_done = raw.get('_rotation_done_date')
    if rot_done is not None:
        to_save['_rotation_done_date'] = str(rot_done)[:8]
    for code, info in raw.items():
        if _reserved_position_key(code) or not isinstance(info, dict):
            continue
        entry = {'volume': int(info.get('volume', 0) or 0)}
        ts = info.get('trs_stop')
        if ts is not None:
            try:
                entry['trs_stop'] = round(float(ts), 4)
            except (TypeError, ValueError):
                pass
        to_save[code] = entry
    return _position_json_blob(to_save)


def _oss_put_position_if_changed(to_save):
    '''PUT position.json�����ϴ�������ͬ������������ֹ��̧�۵��ظ�ˢ OSS����'''
    blob = _position_json_blob(to_save)
    if blob == getattr(gvar, '_oss_position_last_blob', None):
        return False
    try:
        _oss_put_utf8_body(gvar.oss_key_position, blob, 'application/json; charset=utf-8')
    except Exception as e:
        log_info('[OSS] PUT position.json ʧ�ܣ����������ԣ�: %s' % _format_write_exception(e))
        return False
    gvar._oss_position_last_blob = blob
    return True


def _oss_position_write_log():
    log_info('[OSS] ��д�� position.json key=%s cash=%.2f pos=%s' % (
        gvar.oss_key_position,
        float(getattr(gvar, 'strategy_available_cash', 0)),
        gvar.strategy_position,
    ))


def flush_deferred_oss_position(ContextInfo, log_pending_defer=False):
    '''
    �������Զ�ʱ�߳��аѳɽ��ر����ӳٵ� position.json д�� OSS��
    ������ deal_callback ��ֱ�� requests ����һ�����Ƿ� IP����ʱ��������
    ���б�����δ��ί��ʱ��д�룬�����ֶ�����ɣ�������δ�򣩵��м��˱����̡�
    '''
    if getattr(gvar, 'is_backtest', False):
        return
    if not getattr(gvar, 'use_oss_for_state', False):
        return
    if not getattr(gvar, '_oss_position_deferred', False):
        return
    pending = _live_has_pending_strategy_orders()
    if pending is None:
        if log_pending_defer:
            log_info('[OSS] ί�в�ѯ�����ã�position.json �����ӳ���������')
        return
    if pending:
        if log_pending_defer:
            log_info('[OSS] ����δ��ί�У�position.json ��ȫ���ɽ�����д��')
        return
    sold = getattr(gvar, '_rotation_ledger_sold', None) or set()
    bought = getattr(gvar, '_rotation_ledger_bought', None) or set()
    if (sold or bought) and not _rotation_ledger_synced(sold, bought):
        if log_pending_defer:
            log_info('[OSS] �ڴ��˱���δ�뱾�ֳɽ����룬position.json �����ӳ�')
        return
    try:
        to_save = _collect_strategy_position_dict()
        if _oss_put_position_if_changed(to_save):
            gvar._oss_position_deferred = False
            _oss_position_write_log()
        else:
            gvar._oss_position_deferred = False
    except Exception as e:
        log_info('[OSS] �ӳ�ˢ�� position.json ʧ�ܣ������������ԣ�: %s' % e)


#======passorder�µ����ú�������(���)======
#�������ͣ�����
OPTYPE_BUY = 23
#�������ͣ�����
OPTYPE_SELL = 24
#�µ����ͣ���/�ַ�ʽ�µ�
ORDER_TYPE_VOLUME = 1101
#�µ����ͣ���Ԫ����ʽ�µ�
ORDER_TYPE_MONEY = 1102
# �µ�ѡ�����ͣ�
# ���ּ�(�Է�һ���۸�)
PRTYPE_OPPOSITEBEST = 14 
# ָ����
PRTYPE_FIXED = 11
#======order�����ö��ֵ(���)======
ORDER_DIRECTION = {
    'BUY': 48, # ����
    'SELL': 49, # ����
}
# ί��״̬�ֵ�
ORDER_STATUS = {
    'WAIT_REPORTING': 49, # ����
    'REPORTED': 50, # �ѱ����ѱ�������̨�����ɽ���
    'REPORTED_CANCEL': 51, # �ѱ����������ѱ�״̬��ί�г����𣬵ȴ���̨������������
    'PARTSUCC_CANCEL': 52, # ���ɴ������ѱ�����̨�����в��ֳɽ����ѷ�����ʣ�ಿ�ֵĳ���������̨������������
    'PART_CANCELED': 53, # �������ѱ�����̨�����в��ֳɽ���ʣ�ಿ���ѳ���
    'CANCELED': 54, # �ѳ�
    'PART_SUCC': 55, # ���ɣ��ѱ�����̨�����в��ֳɽ���
    'SUCCEEDED': 56, # �ѳ�
    'JUNK': 57 # �ϵ��������ϱ���������ί�б���أ������Ϣ��ί�еķϵ�ԭ���ֶβ鿴��
}
def _context_date_key(ContextInfo):
    if gvar.is_backtest:
        try:
            timetag = ContextInfo.get_bar_timetag(getattr(ContextInfo, 'barpos', 0))
            d = timetag_to_datetime(timetag, '%Y%m%d')
            if d:
                return str(d)[:8]
        except Exception:
            pass
    return datetime.now().strftime('%Y%m%d')
def _backtest_bar_close(price_dict, code):
    '''
    �ز���ȡ 5m close�������ݻ�ձ����� None��������ʱ�� iloc[-1]���� count �������һ������ end_time����
    '''
    ent = price_dict.get(code)
    if ent is None:
        return None
    try:
        col = ent['close']
    except (KeyError, TypeError):
        return None
    if col is None or len(col) < 1:
        return None
    try:
        return float(col.iloc[-1])
    except (TypeError, ValueError):
        return None


def _backtest_bar_field(price_dict, code, field):
    '''
    �ز���ȡָ���ֶε� 5m K �۸��� K ��ͼ�ֶ�ʱ��������ê���� STRATEGY_TRADETIME��
    '''
    ent = price_dict.get(code)
    if ent is None:
        return None
    try:
        col = ent[field]
    except (KeyError, TypeError):
        return None
    if col is None or len(col) < 1:
        return None
    try:
        return float(col.iloc[-1])
    except (TypeError, ValueError):
        return None


def _backtest_rotation_buy_price(price_dict, code):
    '''
    �ز��ֶ������ý���ʱ��۸�������������ȡ 09:40 ��� 5m K �� open��
    �����ø� K δ�� close �������¹�̨������ʱ���У��ʱ�ʽ��㡣
    '''
    px = _backtest_bar_field(price_dict, code, 'open')
    if px is not None and px > 0:
        return px
    return _backtest_bar_close(price_dict, code)


def _live_pending_strategy_order_statuses():
    return (
        ORDER_STATUS['WAIT_REPORTING'],
        ORDER_STATUS['REPORTED'],
        ORDER_STATUS['REPORTED_CANCEL'],
        ORDER_STATUS['PARTSUCC_CANCEL'],
        ORDER_STATUS['PART_SUCC'],
    )


def _live_has_pending_strategy_orders(code_set=None, direction=None):
    '''
    �������Ƿ����δȫ���ɽ���ί�У���ͳ�Ʊ���������ĵ�����
    code_set / direction ��ѡ���ˣ��쳣ʱ���� None ��ʾδ֪��
    '''
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception as e:
        log_info('ʵ���ֶ�����ѯί���б�ʧ�� %s' % e)
        return None
    if not order_list:
        return False
    pending_status = _live_pending_strategy_order_statuses()
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    want_dir = None
    if direction is not None:
        want_dir = int(ORDER_DIRECTION.get(str(direction).upper(), direction))
    code_filter = set(code_set) if code_set else None
    for order in order_list:
        try:
            order_time_str = order.m_strInsertDate + order.m_strInsertTime
            if order_time_str < stg_time_str:
                continue
            code = order.m_strInstrumentID + '.' + order.m_strExchangeID
            if code_filter is not None and code not in code_filter:
                continue
            if want_dir is not None and int(getattr(order, 'm_nOffsetFlag', 0) or 0) != want_dir:
                continue
            st = int(getattr(order, 'm_nOrderStatus', -1))
            if st in pending_status:
                return True
        except Exception:
            continue
    return False


def _live_has_pending_strategy_sells_for_codes(code_set):
    '''�����Զ����������Ƿ����δȫ���ɽ�������ί�У������ֶ���������ȴ������쳣ʱ���� None ��ʾδ֪��'''
    if not code_set:
        return False
    return _live_has_pending_strategy_orders(code_set=code_set, direction='SELL')


def _live_has_pending_strategy_buys_for_codes(code_set):
    '''�����Զ����������Ƿ����δȫ���ɽ�������ί�С��쳣ʱ���� None ��ʾδ֪��'''
    if not code_set:
        return False
    return _live_has_pending_strategy_orders(code_set=code_set, direction='BUY')


def _live_wait_after_rotation_orders(code_set, direction, max_wait_sec, poll_sec, initial_sleep_sec, action_label):
    '''�ֶ�������ȴ���ֱ������������δ��ί�л�ʱ��'''
    if gvar.is_backtest:
        return
    if not code_set:
        ttime.sleep(0.2)
        return
    try:
        init_sleep = max(0.0, float(initial_sleep_sec))
    except (TypeError, ValueError):
        init_sleep = 0.3
    if init_sleep > 0:
        ttime.sleep(init_sleep)
    try:
        max_wait = max(0.5, float(max_wait_sec))
    except (TypeError, ValueError):
        max_wait = 20.0
    try:
        poll = max(0.1, float(poll_sec))
    except (TypeError, ValueError):
        poll = 0.5
    deadline = ttime.time() + max_wait
    logged = False
    check_fn = (
        _live_has_pending_strategy_buys_for_codes
        if str(direction).upper() == 'BUY'
        else _live_has_pending_strategy_sells_for_codes
    )
    while ttime.time() < deadline:
        pending = check_fn(code_set)
        if pending is None:
            log_info('ʵ���ֶ���ί�в�ѯ�����ã�����ȴ� 3s �������%s��' % action_label)
            ttime.sleep(3.0)
            return
        if not pending:
            ttime.sleep(0.2)
            log_info('ʵ���ֶ��������Զ�������ĵ�%s���˽�����޹ҵ�������' % action_label)
            return
        if not logged:
            log_info(
                'ʵ���ֶ�����⵽δ��%s����ѯ�ȴ���� %.0fs��ÿ %.1fs ��һ�Σ���'
                % (action_label, max_wait, poll)
            )
            logged = True
        ttime.sleep(poll)
    log_info(
        'ʵ���ֶ����ȴ�%s�����Ѵ� %.0fs���Խ�����������裨OSS �Դ�ί��ȫ��������д��'
        % (action_label, max_wait)
    )
    ttime.sleep(0.2)


def _rotation_ledger_volume(code):
    if code not in (gvar.strategy_position or {}):
        return 0
    try:
        return int(gvar.strategy_position[code].get('volume', 0) or 0)
    except (TypeError, ValueError):
        return 0


def _rotation_ledger_synced(sold_codes, bought_codes):
    '''�ڴ��˱��Ƿ��ѷ�ӳ�����ֶ��ɽ������塢�򵽣�������������Ϊ��ͬ����'''
    for code in sold_codes or ():
        if _rotation_ledger_volume(code) > 0:
            return False
    for code in bought_codes or ():
        if _rotation_ledger_volume(code) <= 0:
            return False
    return True


def _live_wait_for_rotation_ledger_sync(sold_codes, bought_codes):
    '''
    ί�в�ѯ��ʾ�ѳɽ���deal_callback ������δ�����ڴ��˱���
    �ȴ��˱���ɽ�һ�º������� flush position.json������д���ɳֲ֡�
    '''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    sold_codes = set(sold_codes or ())
    bought_codes = set(bought_codes or ())
    if not sold_codes and not bought_codes:
        return
    if _rotation_ledger_synced(sold_codes, bought_codes):
        return
    try:
        max_wait = max(0.5, float(LIVE_ROTATION_POST_DEAL_LEDGER_WAIT_SEC))
    except (TypeError, ValueError):
        max_wait = 5.0
    deadline = ttime.time() + max_wait
    logged = False
    while ttime.time() < deadline:
        if _rotation_ledger_synced(sold_codes, bought_codes):
            ttime.sleep(0.3)
            log_info('[OSS] �ɽ��ر��Ѹ����ڴ��˱���׼��д�� position.json')
            gvar._oss_position_deferred = True
            return
        if not logged:
            log_info(
                '[OSS] ί�����˽ᣬ�ȴ� deal_callback ˢ���˱���� %.0fs����' % max_wait
            )
            logged = True
        ttime.sleep(0.1)
    log_info(
        '[OSS] �ȴ��ɽ��ر���ʱ��position.json ���ӳ�д�루�� 2s ��ʱ�����˱����������ԣ�'
    )
    gvar._oss_position_deferred = True


def _oss_rotation_buy_budget(account, sell_proceeds_est):
    '''
    OSS �˱��ֶ�����Ԥ�㣺min(��̨ m_dAvailable, OSS._available_cash + ����Ԥ��������)��
    ���� deal_callback ˢ���˱�����̨����ʱ���� OSS �˱��ھ�Ϊ���ޡ�
    '''
    try:
        oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)))
    except (TypeError, ValueError):
        oss_cash = max(0.0, float(ACCOUNT_MONEY))
    try:
        proceeds = max(0.0, float(sell_proceeds_est or 0))
    except (TypeError, ValueError):
        proceeds = 0.0
    ledger_budget = oss_cash + proceeds
    try:
        broker_avail = max(0.0, float(getattr(account, 'm_dAvailable', 0) or 0))
    except (TypeError, ValueError):
        broker_avail = 0.0
    if broker_avail > 0:
        live_budget = min(broker_avail, ledger_budget)
    else:
        live_budget = ledger_budget
    return oss_cash, proceeds, broker_avail, ledger_budget, live_budget


def _live_wait_after_rotation_sells(sold_codes_set):
    '''�ֶ�������ȴ���ֱ������������δ��������ʱ���ٸ� m_dAvailable һ��ʱ������롣'''
    _live_wait_after_rotation_orders(
        sold_codes_set,
        'SELL',
        LIVE_ROTATION_POST_SELL_MAX_WAIT_SEC,
        LIVE_ROTATION_POST_SELL_POLL_SEC,
        LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC,
        '����',
    )


def _live_wait_after_rotation_buys(bought_codes_set):
    '''�ֶ������ȴ���ֱ������������δ���򵥻�ʱ��������ˢ OSS position.json��'''
    _live_wait_after_rotation_orders(
        bought_codes_set,
        'BUY',
        LIVE_ROTATION_POST_BUY_MAX_WAIT_SEC,
        LIVE_ROTATION_POST_BUY_POLL_SEC,
        LIVE_ROTATION_POST_BUY_INITIAL_SLEEP_SEC,
        '��',
    )
def is_trading_time():
    '''
    �жϵ�ǰʱ���Ƿ��ǽ���ʱ��
    '''
    # ��ȡ��ǰʱ��
    now_time = datetime.now().time()
    # ���̽���ʱ��
    morning_start = time(9, 30)
    morning_end = time(11, 30)
    # ���̽���ʱ��
    afternoon_start = time(13, 00)
    afternoon_end = time(15, 00)
    # �жϵ�ǰʱ���Ƿ��ǽ���ʱ��
    if (morning_start <= now_time < morning_end) or (afternoon_start <= now_time < afternoon_end):
        return True
    else:
        return False


def _is_daily_period(period):
    p = str(period).lower()
    return p in ('1d', 'day', 'daily')


def _strategy_tradetime_hhmmss():
    parts = STRATEGY_TRADETIME.split(':')
    return int(parts[0]) * 10000 + int(parts[1]) * 100 + int(parts[2])


def _strategy_tradetime_end_hhmmss():
    parts = STRATEGY_TRADETIME_END.split(':')
    return int(parts[0]) * 10000 + int(parts[1]) * 100 + int(parts[2])


def _today_at_hms(hms_str):
    parts = str(hms_str).strip().split(':')
    h = int(parts[0]) if parts else 0
    m = int(parts[1]) if len(parts) > 1 else 0
    s = int(parts[2]) if len(parts) > 2 else 0
    now = datetime.now()
    return now.replace(hour=h, minute=m, second=s, microsecond=0)


def _live_now_yymmdd_hhmmss():
    now = datetime.now()
    return now.strftime('%Y%m%d'), int(now.strftime('%H%M%S'))


def _in_rotation_order_window(hhmmss=None):
    if hhmmss is None:
        _, hhmmss = _live_now_yymmdd_hhmmss()
    return _strategy_tradetime_hhmmss() <= int(hhmmss) <= _strategy_tradetime_end_hhmmss()


def _resolve_live_monitor_run_time():
    '''ʵ�̣�ֹ��/ί�м�ض�ʱ����ʼʱ�̣��������������̺���գ�'''
    now = datetime.now()
    market_close = now.replace(hour=15, minute=0, second=0, microsecond=0)
    win_start = _today_at_hms(STRATEGY_TRADETIME)
    if now >= market_close:
        return (win_start + timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
    return (now + timedelta(seconds=3)).strftime('%Y-%m-%d %H:%M:%S')


def _resolve_live_rotation_run_time():
    '''ʵ�̣��ֶ���ʱ����ʼʱ�̣�����ǰ�ȴ�����������������������գ�'''
    now = datetime.now()
    win_start = _today_at_hms(STRATEGY_TRADETIME)
    win_end = _today_at_hms(STRATEGY_TRADETIME_END)
    market_close = now.replace(hour=15, minute=0, second=0, microsecond=0)
    if now <= win_start:
        stg = win_start
        log_info(
            '����[%s]���� [%s] ��ʼ�ֶ�����ȴ�...'
            % (STRATEGY_NAME, stg.strftime('%Y-%m-%d %H:%M:%S'))
        )
    elif now <= win_end:
        stg = now + timedelta(seconds=3)
        log_info(
            '����[%s]������ʼ������ %s-%s �������ֶ��µ���...'
            % (STRATEGY_NAME, STRATEGY_TRADETIME, STRATEGY_TRADETIME_END)
        )
    elif now < market_close:
        stg = win_start + timedelta(days=1)
        log_info(
            '�ѹ��ֶ�����(%s-%s)�����ղ����ֶ���ֹ��/ί�м�������������´��ֶ� [%s]'
            % (
                STRATEGY_TRADETIME,
                STRATEGY_TRADETIME_END,
                stg.strftime('%Y-%m-%d %H:%M:%S'),
            )
        )
    else:
        stg = win_start + timedelta(days=1)
        log_info(
            '���������̣�����[%s]���� [%s] ��ʼ�ֶ�����ȴ�...'
            % (STRATEGY_NAME, stg.strftime('%Y-%m-%d %H:%M:%S'))
        )
    return stg.strftime('%Y-%m-%d %H:%M:%S')


def _mark_rotation_done_today(today=None):
    if today is None:
        today, _ = _live_now_yymmdd_hhmmss()
    today = str(today)[:8]
    if getattr(gvar, 'rotation_done_date', None) == today:
        return
    gvar.rotation_done_date = today
    # ���ڴ�ͬ�� PUT OSS����ɽ���������˱�һ��д�� flush_deferred_oss_position��
    # ���� deal_callback ��δ�����ڴ�ʱˢ���ɳֲ֣�һ���������������� PUT �зǷ� IP����


def _in_a_share_trading_session(hhmmss):
    '''���� ETF ����ʱ�Σ��������ݣ����زⰴ��ͼ K ���ֹ��ʱ��'''
    if hhmmss < 93000 or hhmmss > 150000:
        return False
    if 113000 < hhmmss < 130000:
        return False
    return True


def _should_run_rotation_backtest(today, hhmmss, is_daily_period):
    '''�ز��ֶ���ʵ��ÿ��һ�ζ��룺���������� STRATEGY_TRADETIME ���״δ���������ÿ������һ��'''
    if is_daily_period:
        if gvar.bt_rotation_date == today:
            return False
        gvar.bt_rotation_date = today
        return True
    tgt = _strategy_tradetime_hhmmss()
    tgt_end = _strategy_tradetime_end_hhmmss()
    if hhmmss < tgt or hhmmss > tgt_end:
        return False
    if gvar.bt_rotation_date == today:
        return False
    gvar.bt_rotation_date = today
    return True
def _rotation_backtest_price_end_time(ContextInfo):
    '''
    �ز��ֶ�ί�мۣ�get_market_data_ex(period=5m) ��ָ�� end_time���� K ��ͼ��ʡ���򳣷��ؿձ���
    �� K��ê�������� STRATEGY_TRADETIME���� 9:40 ǰ���һ�� 5m �� close����
    ���� K����ֹ��һ�£�ê������ǰ bar ʱ�̡�
    '''
    barpos = getattr(ContextInfo, 'barpos', 0)
    timetag = ContextInfo.get_bar_timetag(barpos)
    period = getattr(ContextInfo, 'period', '1d')
    is_daily = _is_daily_period(period)
    d = timetag_to_datetime(timetag, '%Y%m%d')
    if not d or not str(d).isdigit() or len(str(d)) != 8:
        return _trs_stop_backtest_end_time(ContextInfo)
    if is_daily:
        hhmmss = _strategy_tradetime_hhmmss()
        return str(d) + str(int(hhmmss)).zfill(6)
    return _trs_stop_backtest_end_time(ContextInfo)


def _trs_stop_clear(code):
	gvar.trs_stop_by_code.pop(code, None)
def _tick_last_low_close(tick):
	'''get_full_tick �����ֶ����ն˶��죬����ȡ low/last'''
	if not tick:
		return None, None, None
	last = tick.get('lastPrice')
	if last is None:
		last = tick.get('last')
	try:
		last = float(last) if last is not None else None
	except (TypeError, ValueError):
		last = None
	low = tick.get('low')
	try:
		low = float(low) if low is not None else None
	except (TypeError, ValueError):
		low = None
	if last is None and low is None:
		return None, None, None
	if low is None:
		low = last
	if last is None:
		last = low
	return last, low, last


def _live_tick_last_price(ContextInfo, code):
    '''ʵ��ȡ���¼ۣ�ʧ�ܷ��� None��'''
    try:
        tick = ContextInfo.get_full_tick([code])
        if not tick:
            return None
        last, _, _ = _tick_last_low_close(tick.get(code))
        if last is not None and last > 0:
            return float(last)
    except Exception:
        pass
    return None


def _live_sell_order_price_from_ref(ref_price):
    '''����ָ���ۣ��Ե��ڲο��ۣ�����С�۲�����ȡ����'''
    try:
        px = float(ref_price)
    except (TypeError, ValueError):
        px = 0.0
    if px <= 0:
        return PRTYPE_OPPOSITEBEST, -1, None
    try:
        disc = float(LIVE_SELL_PRICE_DISCOUNT)
    except (TypeError, ValueError):
        disc = 0.998
    try:
        tick = float(LIVE_SELL_PRICE_TICK) if LIVE_SELL_PRICE_TICK > 0 else 0.001
    except (TypeError, ValueError):
        tick = 0.001
    px_sell = math.floor(px * disc / tick + 1e-12) * tick
    px_sell = round(px_sell, 3)
    return PRTYPE_FIXED, px_sell, px


def _passorder_sell_live(ContextInfo, code, volume, uoi, ref_price=None):
    '''ʵ������ָ���ۣ��ּۡ��ۿۣ����ز����öԷ����š�'''
    vol = int(volume or 0)
    if vol < 100:
        return
    if gvar.is_backtest:
        prt, prx = PRTYPE_OPPOSITEBEST, -1
        way = '�ز�Է�����'
    else:
        ref = ref_price
        if ref is None or float(ref) <= 0:
            ref = _live_tick_last_price(ContextInfo, code)
        prt, prx, ref_used = _live_sell_order_price_from_ref(ref)
        if prt == PRTYPE_FIXED:
            way = 'ָ����%.3f(�ο�%.3f��%.3f)' % (prx, ref_used or ref or 0, LIVE_SELL_PRICE_DISCOUNT)
        else:
            way = '�Է�����(����Ч�ּ�)'
    log_info('[����ί��] %s %d�� %s' % (code, vol, way))
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, prt, prx, vol,
              STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def _order_elapsed_seconds(order):
    '''ί���ѹ�ʱ�����룩������ʧ�ܷ��� None��'''
    try:
        ins_date = str(getattr(order, 'm_strInsertDate', '') or '')
        ins_time = str(getattr(order, 'm_strInsertTime', '') or '')
        if len(ins_date) == 8 and ins_time:
            ins_time = ins_time.zfill(6)[:6]
            order_dt = datetime.strptime(ins_date + ins_time, '%Y%m%d%H%M%S')
            return (datetime.now() - order_dt).total_seconds()
    except Exception:
        pass
    try:
        now_time_str = datetime.now().strftime('%H%M%S')
        interval = datetime.strptime(now_time_str, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
        return interval.total_seconds()
    except Exception:
        return None


def _order_timeout_sec(order):
    if int(getattr(order, 'm_nOffsetFlag', 0) or 0) == int(ORDER_DIRECTION['SELL']):
        try:
            return max(3.0, float(ORDER_TIMEOUT_SELL))
        except (TypeError, ValueError):
            return 10.0
    try:
        return max(5.0, float(ORDER_TIMEOUT))
    except (TypeError, ValueError):
        return 60.0
def _refresh_trs_stop_after_load(ContextInfo):
	'''
	ʵ�� restart��init ���سֲֺ󣬰��ּ����� trs_stop = max(OSS ����ֵ, �ּۡ�(1-pct/100))��
	���� OSS �� trs_stop �ͺ���ͣ����ǰ�ڴ�̧�������������󱣻������趨�س���
	'''
	if gvar.is_backtest:
		return
	if STRATEGY_TRS_STOP_PCT is None and not TRS_STOP_PCT_BY_CODE:
		return
	candidates = list(_ledger_position_dict().keys())
	if not candidates:
		return
	end_time = datetime.now().strftime('%Y%m%d%H%M%S')
	price_dict = None
	use_tick = False
	try:
		div_tp = _trs_stop_bar_dividend_type(ContextInfo)
		price_dict = ContextInfo.get_market_data_ex(
			fields=['close'], stock_code=candidates, period=TRS_STOP_BAR_PERIOD,
			end_time=end_time, count=1, dividend_type=div_tp, fill_data=True, subscribe=True)
	except Exception as e:
		log_info('[ֹ��] init ȡ %s K ʧ�� end=%s: %s' % (TRS_STOP_BAR_PERIOD, end_time, e))
		price_dict = None
	if price_dict is None:
		try:
			use_tick = True
			price_dict = ContextInfo.get_full_tick(candidates)
		except Exception as e:
			log_info('[ֹ��] init tick ȡ��ʧ��: %s' % e)
			return
	for code in candidates:
		pct = _trs_stop_pct_for_code(code)
		if pct is None or pct <= 0:
			continue
		try:
			if not use_tick:
				df = price_dict.get(code)
				if df is None or getattr(df, 'shape', (0,))[0] < 1:
					continue
				curr_close = float(df['close'].iloc[-1])
			else:
				last, _, _ = _tick_last_low_close(price_dict.get(code))
				if last is None:
					continue
				curr_close = last
		except Exception as e:
			log_info('[ֹ��] init ȡ��ʧ�� %s: %s' % (code, e))
			continue
		if curr_close <= 0:
			continue
		new_anchor = curr_close * (1.0 - pct / 100.0)
		prev = gvar.trs_stop_by_code.get(code)
		if prev is None:
			new_stop = new_anchor
		else:
			new_stop = max(float(prev), new_anchor)
		if prev is None or abs(new_stop - float(prev)) > 1e-6:
			gvar.trs_stop_by_code[code] = new_stop
			if prev is None:
				log_info(
					'[ֹ��] init ���� %s: trs_stop=%.4f (�ּ�=%.4f, pct=%.1f%%, OSS ��)'
					% (code, new_stop, curr_close, pct)
				)
			elif new_stop > float(prev) + 1e-6:
				log_info(
					'[ֹ��] init ���� %s: trs_stop %.4f��%.4f (�ּ�=%.4f, pct=%.1f%%)'
					% (code, float(prev), new_stop, curr_close, pct)
				)
def log_info(message):
    '''
    ��־��Ϣ�������
    �ز�ģʽ: ֻ��ӡ��Ϣ����д����־�ļ�
    ʵ��ģʽ: ��ӡ��Ϣ����д����־�ļ���OSS �򱾵� tradelog.txt��
    '''

    print(message)

    if _persist_tradelog_needed():
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            log_message = f'[{timestamp}] {message}\n'

            if getattr(gvar, 'use_oss_for_state', False):
                if getattr(gvar, 'oss_tradelog_batch_active', False):
                    gvar._oss_tradelog_pending.append(log_message)
                else:
                    _oss_append_tradelog_line(log_message)
            else:
                p = gvar.tradelog_file
                if p:
                    d = os.path.dirname(p)
                    if d and not os.path.isdir(d):
                        try:
                            os.makedirs(d, exist_ok=True)
                        except Exception:
                            pass
                    with open(p, 'a', encoding='utf-8') as f:
                        f.write(log_message)
        except Exception as e:
            print('д����־ʧ��: %s' % _format_write_exception(e))


def init_strategy_files():
    '''
    ��ʼ������·�������� OSS��ʧ�ܻ�δ����ʱ���߱��ػ�ȯ�̽�ֹ IO �߼���
    '''
    if gvar.is_backtest:
        return

    if OSS_STRATEGY_STATE_ENABLED:
        try:
            _init_oss_for_strategy()
            oss_mode = '�������� %s' % OSS_HTTP_PROXY_URL if OSS_HTTP_PROXY_ENABLED else 'ֱ�� %s' % OSS_ENDPOINT
            log_info('[OSS] ʵ��״̬��д�����ã�%s�� bucket=%s key_pos=%s key_log=%s' % (
                oss_mode, OSS_BUCKET_NAME, gvar.oss_key_position, gvar.oss_key_tradelog))
            return
        except Exception as e:
            print('[OSS] ��ʼ��ʧ�ܣ�����Ϊ�� OSS �߼�:', e)
            gvar.use_oss_for_state = False
            gvar.oss_key_position = None
            gvar.oss_key_tradelog = None
            gvar.oss_tradelog_batch_active = False
            gvar._oss_tradelog_pending = []

    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        log_info('ȯ�̽�ֹ�ļ�IO���ѹرձ�����־��ֲ��ļ���д��ʵ�ֲ̳��� OSS position.json Ϊ׼')
        return

    gvar.strategy_folder = os.path.join(_LOCAL_STRATEGY_ROOT, STRATEGY_NAME)
    if not os.path.exists(gvar.strategy_folder):
        os.makedirs(gvar.strategy_folder)

    gvar.position_file = os.path.join(gvar.strategy_folder, 'position.json')
    gvar.tradelog_file = os.path.join(gvar.strategy_folder, 'tradelog.txt')

    

def load_strategy_position(quiet=False):
    '''
    ���ļ����ز��Գֲ֣�ȯ�̽�ֹ�ļ�IOʱ�����ļ����ֲ���У�麯���ӹ�̨ͬ����
    quiet=True���� OSS ˢ��ʱ���ã��ƶ� JSON ���ϴ���ͬ�򲻸����ڴ桢����ӡ��
    '''
    if gvar.is_backtest:
        gvar.strategy_position = {}
        return

    if getattr(gvar, 'use_oss_for_state', False):
        try:
            raw_text = _oss_read_utf8_body(gvar.oss_key_position).strip()
            if not raw_text:
                if gvar.strategy_position or getattr(gvar, '_oss_position_deferred', False):
                    if not getattr(gvar, '_oss_empty_reload_warned', False):
                        log_info(
                            '[OSS] ˢ��ʱ %s ��Ϊ�գ������ڴ��˱��������߳�д����� OSS PUT/�����Ƿ�ɹ���'
                            % gvar.oss_key_position
                        )
                        gvar._oss_empty_reload_warned = True
                    return
                log_info(
                    '[OSS] �ƶ����� position.json������ ACCOUNT_MONEY=%.2f ��ʼ���˱������Դ������� key=%s'
                    % (float(ACCOUNT_MONEY), gvar.oss_key_position)
                )
                _seed_ledger_cash_from_account_money()
                try:
                    save_strategy_position()
                    log_info('[OSS] �Ѵ�����ʼ position.json���� _available_cash�������� OSS ����̨ȷ�ϸö������')
                except Exception as e:
                    log_info('[OSS] ������ʼ position.json ʧ��: %s' % e)
                return
            raw = json.loads(raw_text)
            new_blob = _position_blob_from_oss_raw(raw)
            old_blob = getattr(gvar, '_oss_position_last_blob', None)
            if quiet and old_blob is not None and new_blob == old_blob:
                return
            gvar.strategy_position = {}
            gvar.trs_stop_by_code = {}
            if not isinstance(raw, dict):
                raise ValueError('position.json ���ڵ���Ϊ�ֵ�')
            cash_meta = raw.get('_available_cash')
            if cash_meta is not None:
                try:
                    gvar.strategy_available_cash = max(0.0, float(cash_meta))
                except (TypeError, ValueError):
                    gvar.strategy_available_cash = float(ACCOUNT_MONEY)
            else:
                gvar.strategy_available_cash = float(ACCOUNT_MONEY)
                log_info('[OSS] position.json δ�� _available_cash���Ѱ� ACCOUNT_MONEY=%.2f ��ʼ���˱�' % float(ACCOUNT_MONEY))
            rot_done = raw.get('_rotation_done_date')
            if rot_done is not None:
                gvar.rotation_done_date = str(rot_done)[:8]
            for code, info in raw.items():
                if _reserved_position_key(code):
                    continue
                if not isinstance(info, dict):
                    continue
                vol = info.get('volume', 0)
                gvar.strategy_position[code] = {'volume': int(vol) if vol is not None else 0}
                ts = info.get('trs_stop')
                if ts is not None:
                    try:
                        gvar.trs_stop_by_code[code] = float(ts)
                    except (TypeError, ValueError):
                        pass
            gvar._oss_position_last_blob = new_blob
            if quiet:
                if old_blob != new_blob:
                    log_info('[OSS] �˱��Ѵ� OSS ����: pos=%s _available_cash=%.2f' % (gvar.strategy_position, gvar.strategy_available_cash))
            else:
                log_info('[OSS] ���ز��Գֲֳɹ�: %s _available_cash=%.2f' % (gvar.strategy_position, gvar.strategy_available_cash))
        except Exception as e:
            log_info(f'[OSS] ���ز��Գֲ�ʧ��: {e}')
            gvar.strategy_position = {}
            gvar.trs_stop_by_code = {}
            gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        return

    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        gvar.strategy_position = {}
        return

    if os.path.exists(gvar.position_file):
        try:
            with open(gvar.position_file, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            gvar.strategy_position = {}
            gvar.trs_stop_by_code = {}
            if isinstance(raw, dict):
                cash_meta = raw.get('_available_cash')
                if cash_meta is not None:
                    try:
                        gvar.strategy_available_cash = max(0.0, float(cash_meta))
                    except (TypeError, ValueError):
                        gvar.strategy_available_cash = float(ACCOUNT_MONEY)
                rot_done = raw.get('_rotation_done_date')
                if rot_done is not None:
                    gvar.rotation_done_date = str(rot_done)[:8]
                for code, info in raw.items():
                    if _reserved_position_key(code) or not isinstance(info, dict):
                        continue
                    vol = info.get('volume', 0)
                    gvar.strategy_position[code] = {'volume': int(vol) if vol is not None else 0}
                    ts = info.get('trs_stop')
                    if ts is not None:
                        try:
                            gvar.trs_stop_by_code[code] = float(ts)
                        except (TypeError, ValueError):
                            pass
            log_info(f'���ز��Գֲֳɹ�: {gvar.strategy_position}')
        except Exception as e:
            log_info(f'���ز��Գֲ�ʧ��: {e}')
            gvar.strategy_position = {}
            gvar.trs_stop_by_code = {}
    else:
        log_info('���Գֲ��ļ������ڣ���ʼ���ֲ�Ϊ��')
        gvar.strategy_position = {}
        gvar.trs_stop_by_code = {}


def save_strategy_position(defer_oss=False):
    '''
    ������Գֲֵ��ļ���OSS ģʽд���󣻷���ȯ�̽�ֹʱ��д���̣�
    defer_oss=True������λ�ӳ�д�룬�� deal_callback �̵߳��ã�������߳��� requests д OSS��
    '''
    if gvar.is_backtest:
        return

    try:
        to_save = _collect_strategy_position_dict()
        if getattr(gvar, 'use_oss_for_state', False):
            if defer_oss:
                gvar._oss_position_deferred = True
                return
            gvar._oss_position_deferred = False
            if _oss_put_position_if_changed(to_save):
                _oss_position_write_log()
            return
        if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
            return
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(to_save, f)
    except Exception as e:
        log_info(f'������Գֲ�ʧ��: {e}')


def verify_and_update_position():
    '''
    OSS �˱�ģʽ�������̨���ˣ����� load_strategy_position ������ position.json Ϊ׼��
    �� OSS �����������ļ�ʱ���Կ����̨У�飨����ʵ��Ĭ�� OSS��һ�㲻����˷�֧����
    '''
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('[OSS] ������̨�ֲ�У�飻�ֲ��� _available_cash ���� OSS position.json Ϊ׼')
        return
    if _broker_file_io_blocked():
        log_info('��ֹ�ļ�IO��δ���� OSS���޷�ά���˱��������� OSS_STRATEGY_STATE_ENABLED')
        return

    log_info('��ʼУ����Գֲ���ʵ���˻��ֲ�...')
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: p.m_nVolume for p in (position_list or [])}
    log_info(f'ʵ���˻��ֲ�: {position_dict}')
    log_info(f'���Գֲ��ļ���¼: {gvar.strategy_position}')

    del_code_list = []
    for code, pos_info in list(gvar.strategy_position.items()):
        if _reserved_position_key(code):
            continue
        if code not in position_dict:
            del_code_list.append(code)
            continue
        if pos_info['volume'] > position_dict[code]:
            gvar.strategy_position[code]['volume'] = position_dict[code]

    for code in del_code_list:
        del gvar.strategy_position[code]
        _trs_stop_clear(code)

    for code, vol in position_dict.items():
        if code in CODE_LIST and code not in gvar.strategy_position and vol > 0:
            gvar.strategy_position[code] = {'volume': int(vol)}

    save_strategy_position()
    log_info(f'У���Ĳ��Գֲ�: {gvar.strategy_position}')


def handle_history_orders(ContextInfo):
    '''
    �����ʷ�������������������жϺ��������Ե����
    '''
    if gvar.is_backtest:
        return
        
    log_info('�����ʷ����...')
    
    # ��ȡ��ǰί����Ϣ��ֻ����ֵ��յĲ���ί�е�
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        log_info('û�з��ֱ�������ص���ʷί�е�')
        return
    
    # ��ǰ����������ʱ���ַ���
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')

    # ��ȡ�ڱ��γ�������ǰ�ľʹ��ڣ�����Ŀǰ��δ������ί�е�������ȫ�����г���
    for order in order_list:
        # ���ί�е����µ�ʱ���ڵ�ǰ��������ʱ��֮��������
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str >= stg_time_str:
            continue
        # ���ί�е���δ�������򳷵�
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            order_id = order.m_strOrderSysID
            code = order.m_strInstrumentID + '.' + order.m_strExchangeID
            cancel(order_id, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
            log_info(f'������ʷ����: [ί��ID]{order_id} [����]{code} [״̬]{order.m_nOrderStatus}')
    
    log_info('��ʷ�������ʹ������')


def handle_pending_orders(ContextInfo):
    '''
    ����δȫ���ɽ���ί�У�������ֳ�ʱί�У�����г���
    '''
    # ����ǻز�ģʽ������Ҫ��鶩��
    if gvar.is_backtest:
        return
    _batch = _oss_live_tradelog_batch_begin()
    try:
        flush_deferred_oss_position(ContextInfo)
        if not is_trading_time():
            return

        # ��ȡ��ǰ����ί����Ϣ��ʹ�ò������ƹ���
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
        if not order_list:
            return

        stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')

        # ɸѡ��Ҫ���г�����ί�е�
        for order in order_list:
            # ���ί�е����µ�ʱ���ڵ�ǰ��������ʱ��֮ǰ��������
            order_time_str = order.m_strInsertDate + order.m_strInsertTime
            if order_time_str < stg_time_str:
                continue
            # ���ί�е����ڳ����У�������
            if order.m_strOrderSysID in gvar.canceling_order_id_list:
                continue

            # ���ί�е�״̬Ϊδȫ���ɽ�״̬���ҳ�ʱ������г���
            if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
                elapsed = _order_elapsed_seconds(order)
                timeout_sec = _order_timeout_sec(order)
                if elapsed is None or elapsed <= timeout_sec:
                    continue
                code = order.m_strInstrumentID + '.' + order.m_strExchangeID
                gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
                side = '��' if int(getattr(order, 'm_nOffsetFlag', 0) or 0) == int(ORDER_DIRECTION['SELL']) else '��'
                log_info(
                    f'���ֳ�ʱί��: [{side}] [ί��ID]{order.m_strOrderSysID} [֤ȯ]{code} '
                    f'[״̬]{order.m_nOrderStatus} [���µ�]{elapsed:.0f}s ��ֵ{timeout_sec:.0f}s'
                )
    finally:
        _oss_live_tradelog_batch_end(_batch)
        flush_deferred_oss_position(ContextInfo)


def handle_canceling_orders(ContextInfo):
    '''
    �����ȴ������ɹ���ί�У������µ�δ�ɽ�����
    '''
    if gvar.is_backtest or (not gvar.canceling_order_id_list):
        return

    _batch = _oss_live_tradelog_batch_begin()
    try:
        flush_deferred_oss_position(ContextInfo)
        if not is_trading_time():
            return

        log_info(f'������ {len(gvar.canceling_order_id_list)} ���ȴ������ɹ���ί��')

        # ��ȡ��ǰ����ί����Ϣ��ʹ�ò������ƹ���
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
        if not order_list:
            return

        canceling_order_id_list = gvar.canceling_order_id_list

        # ɸѡ�Ѿ������ɹ���ί�е��������µ�δ�ɽ�����
        for order in order_list:
            order_id = order.m_strOrderSysID
            if order_id not in canceling_order_id_list:
                continue
            # ���ί�е���δ�����ɹ���������
            if order.m_nOrderStatus not in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
                continue

            # �����ɹ������½���ί��
            gvar.canceling_order_id_list.remove(order_id)
            code = order.m_strInstrumentID + '.' + order.m_strExchangeID
            # ʣ��ί���� = ί��ԭʼ�� - �ѳɽ���
            remaining_volume = order.m_nVolumeTotalOriginal - order.m_nVolumeTraded
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')

            if order.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
                remaining_volume = int(remaining_volume / 100) * 100
            else:
                remaining_volume = -1 * int(remaining_volume / 100) * 100

            if remaining_volume >= 100:
                msg = f'ί�� {order_id} �����ɹ��������µ����� [{code}] {remaining_volume} ��'
                log_info(msg)
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
            elif remaining_volume <= -100:
                rem = abs(remaining_volume)
                msg = f'ί�� {order_id} �����ɹ��������µ����� [{code}] {rem} �ݣ����¼ۣ�'
                log_info(msg)
                uoi = STRATEGY_NAME + '_RS_' + datetime.now().strftime('%Y%m%d%H%M%S')
                _passorder_sell_live(ContextInfo, code, rem, uoi)
            else:
                msg = f'ί�� {order_id} �����ɹ�����ʣ������С��100�ݣ��������'
                log_info(msg)
    finally:
        _oss_live_tradelog_batch_end(_batch)
        flush_deferred_oss_position(ContextInfo)


def deal_callback(ContextInfo, dealInfo):
    '''
    �ɽ��ر��ص������²��Գֲ�/ֹ��ê�㡣
    ����ʴ�ӡ����ز�һ�£�ֻ�����ֶ���ί�е�����־����
    ʵ�� OSS�����ڱ��߳�ͬ�� PUT position.json��һ�����зǷ� IP�������ڴ���²��ӳ�д�룬�� flush_deferred_oss_position��
    '''
    if gvar.is_backtest:
        return
    
    # ���Ͷ�ʱ�ע���Ǳ����Եģ�������
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return

    # ��ȡ��ǰ����������ʱ���ַ���
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    # ����ɽ�ʱ���ڵ�ǰ��������ʱ��֮ǰ��������
    deal_time_str = dealInfo.m_strTradeDate + dealInfo.m_strTradeTime
    if deal_time_str < stg_time_str:
        return

    try:
        code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        direction = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
        update_strategy_position(code, direction, dealInfo.m_nVolume, dealInfo.m_dPrice)

    except Exception as e:
        log_info(f'deal_callback�����쳣: {e}')


def update_strategy_position(code, direction, volume, deal_price=None):
    '''
    ���²��Գֲ֣�deal_price ���ڳɽ����ʼ��/���Ƹ���ֹ��ê��
    '''
    if gvar.is_backtest:
        return
        
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    
    old_volume = gvar.strategy_position[code]['volume']
    if direction.upper() == 'BUY':
        gvar.strategy_position[code]['volume'] += volume
        if deal_price is not None:
            try:
                dp = float(deal_price)
                pct = _trs_stop_pct_for_code(code)
                if dp > 0 and pct > 0:
                    new_anchor = dp * (1.0 - pct / 100.0)
                    prev = gvar.trs_stop_by_code.get(code)
                    if old_volume <= 0:
                        gvar.trs_stop_by_code[code] = new_anchor
                    else:
                        gvar.trs_stop_by_code[code] = max(prev, new_anchor) if prev is not None else new_anchor
            except (TypeError, ValueError):
                pass
    else:
        gvar.strategy_position[code]['volume'] -= volume
        
    new_volume = gvar.strategy_position[code]['volume']

    if getattr(gvar, 'use_oss_for_state', False):
        try:
            dp = float(deal_price or 0)
        except (TypeError, ValueError):
            dp = 0.0
        if direction.upper() == 'BUY' and dp > 0:
            gvar.strategy_available_cash = max(0.0, float(gvar.strategy_available_cash) - float(volume) * dp)
        elif direction.upper() != 'BUY' and dp >= 0:
            gvar.strategy_available_cash = float(gvar.strategy_available_cash) + float(volume) * dp

    # ����ֲ�Ϊ0�����ֵ���ɾ��
    if new_volume <= 0:
        del gvar.strategy_position[code]
        _trs_stop_clear(code)
        
    # ������Գֲֵ��ļ���OSS�����ڳɽ��ر��߳���ͬ�� PUT���� flush_deferred_oss_position��
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))


def _trs_stop_pct_for_code(code):
    return None



def _startup_download_recent_history():
    if getattr(gvar, 'is_backtest', True):
        return
    if not STARTUP_DOWNLOAD_RECENT_ENABLED:
        return
    try:
        n = max(1, int(STARTUP_DOWNLOAD_LOOKBACK_DAYS))
    except (TypeError, ValueError):
        n = 60
    periods = tuple(STARTUP_DOWNLOAD_PERIODS) if STARTUP_DOWNLOAD_PERIODS else ('1d',)
    try:
        start = (datetime.now().date() - timedelta(days=n)).strftime('%Y%m%d')
    except Exception:
        start = datetime.now().strftime('%Y%m%d')
    codes = list(CODE_LIST)
    total = len(codes) * len(periods)
    ok = 0
    failed = []
    log_info('[����Ԥ����] VWAP���� start=%s periods=%s codes=%d' % (start, ','.join(periods), len(codes)))
    for code in codes:
        for period in periods:
            try:
                download_history_data(code, period, start, '')
                ok += 1
            except Exception as e:
                failed.append((code, period, str(e)))
    log_info('[����Ԥ����] ��ɣ��ɹ� %d / %d' % (ok, total))
    for code, period, err in failed[:10]:
        log_info('[����Ԥ����] ʧ�� %s %s : %s' % (code, period, err))



def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test

    if gvar.is_backtest:
        log_info('Ŀǰ�ǻز�ģʽ��VWAP���� ��ѡ������ͼ��')
        gvar.quick_trade = 0
        gvar.bt_rotation_date = None
        gvar.bt_handlebar_banner_date = None
        gvar.live_rotation_date = None
        gvar.rotation_done_date = None
        gvar.vwap_fail_logged = False
        gvar.entries_today = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        gvar.quick_trade = 1
        gvar.live_rotation_date = None
        gvar.rotation_done_date = None
        gvar.vwap_fail_logged = False
        gvar.entries_today = 0
        _startup_download_recent_history()
        init_strategy_files()
        log_info('Ŀǰ��ʵ��ģʽ��OSS �˱���λ��������̨�ֲ֣�')
        load_strategy_position()
        _refresh_trs_stop_after_load(ContextInfo)
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        trade_run_time = _resolve_live_rotation_run_time()
        monitor_run_time = _resolve_live_monitor_run_time()
        _oss_flush_tradelog_batch()
        ContextInfo.run_time('execute_vwap_daily_trade', '1nDay', trade_run_time)
        ContextInfo.run_time('handle_pending_orders', '5nSecond', monitor_run_time)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', monitor_run_time)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', monitor_run_time)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    period = getattr(ContextInfo, 'period', '1d')
    if not _is_daily_period(period):
        return
    barpos = getattr(ContextInfo, 'barpos', 0)
    timetag = ContextInfo.get_bar_timetag(barpos)
    today = timetag_to_datetime(timetag, '%Y%m%d')
    hhmmss_str = timetag_to_datetime(timetag, '%H%M%S')
    hhmmss = int(hhmmss_str) if hhmmss_str and hhmmss_str.isdigit() else 0

    if gvar.bt_handlebar_banner_date != today:
        gvar.bt_handlebar_banner_date = today
        gvar.vwap_fail_logged = False
        gvar.entries_today = 0
        log_info('------------%s VWAP����------------' % today)

    if _should_run_rotation_backtest(today, hhmmss, True):
        execute_vwap_daily_trade(ContextInfo)



def _daily_bar_end_time(ContextInfo, today):
    d = str(today)[:8]
    if not d.isdigit() or len(d) != 8:
        return ''
    hhmmss = _strategy_tradetime_hhmmss()
    return str(d) + str(int(hhmmss)).zfill(6)


def _rolling_vwap_daily(ContextInfo, today):
    need = VWAP_N + 1 if ANTI_LOOKAHEAD else VWAP_N
    end_time = _daily_bar_end_time(ContextInfo, today)
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['amount', 'volume'],
            stock_code=[SYMBOL],
            period='1d',
            end_time=end_time,
            count=need,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
    except Exception as e:
        if not gvar.vwap_fail_logged:
            gvar.vwap_fail_logged = True
            log_info('VWAPȡ��ʧ��: %s' % e)
        return None
    df = data.get(SYMBOL) if data else None
    if df is None or len(df) < need:
        if not gvar.vwap_fail_logged:
            gvar.vwap_fail_logged = True
            n = 0 if df is None else len(df)
            log_info('VWAPδ���� need=%d got=%d anti=%s' % (need, n, ANTI_LOOKAHEAD))
        return None
    if ANTI_LOOKAHEAD:
        hist = df.iloc[:-1].tail(VWAP_N)
    else:
        hist = df.tail(VWAP_N)
    vol_shares = hist['volume'].fillna(0).astype(float) * float(DAILY_VOL_SHARES_PER_LOT)
    total_vol = float(vol_shares.sum())
    if total_vol <= 0:
        return None
    total_amt = float(hist['amount'].fillna(0).sum())
    return total_amt / total_vol


def _backtest_daily_close(ContextInfo, today):
    end_time = _daily_bar_end_time(ContextInfo, today)
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['close'],
            stock_code=[SYMBOL],
            period='1d',
            end_time=end_time,
            count=1,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
        df = data.get(SYMBOL) if data else None
        if df is not None and len(df) >= 1:
            c = float(df['close'].iloc[-1])
            if c > 0:
                return c
    except Exception:
        pass
    try:
        barpos = getattr(ContextInfo, 'barpos', 0)
        timetag = ContextInfo.get_bar_timetag(barpos)
        data2 = ContextInfo.get_market_data_ex(
            fields=['close'],
            stock_code=[SYMBOL],
            period='1d',
            end_time=timetag,
            count=1,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
        df2 = data2.get(SYMBOL) if data2 else None
        if df2 is not None and len(df2) >= 1:
            c = float(df2['close'].iloc[-1])
            if c > 0:
                return c
    except Exception:
        pass
    return None


def _live_trade_price(ContextInfo):
    px = _live_tick_last_price(ContextInfo, SYMBOL)
    if px is not None and px > 0:
        return float(px)
    today = datetime.now().strftime('%Y%m%d')
    return _backtest_daily_close(ContextInfo, today)


def _volume_ok(ContextInfo, today):
    if not USE_VOLUME_FILTER:
        return True
    need = VOL_LOOKBACK + 1
    end_time = _daily_bar_end_time(ContextInfo, today)
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['volume'],
            stock_code=[SYMBOL],
            period='1d',
            end_time=end_time,
            count=need,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
        df = data.get(SYMBOL) if data else None
        if df is None or len(df) < need:
            return False
        cur_v = float(df['volume'].iloc[-1]) * float(DAILY_VOL_SHARES_PER_LOT)
        mean_v = float(df['volume'].iloc[:-1].mean()) * float(DAILY_VOL_SHARES_PER_LOT)
        return cur_v > mean_v if mean_v > 0 else False
    except Exception:
        return False


def _breakout_above_vwap(px, vw):
    thr = vw * (1.0 - BREAKOUT_EPS)
    return px >= thr if BREAKOUT_USE_GE else px > thr


def _breakdown_below_vwap(px, vw):
    thr = vw * (1.0 + BREAKDOWN_EPS)
    return px < thr


def _position_dict_for_trade(ContextInfo):
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        return {
            p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume}
            for p in (position_list or [])
        }
    if getattr(gvar, 'use_oss_for_state', False):
        return _ledger_position_dict()
    return _ledger_position_dict()


def _trade_price_for_order(ContextInfo):
    if gvar.is_backtest:
        rot_end = _rotation_backtest_price_end_time(ContextInfo)
        price_dict = ContextInfo.get_market_data_ex(
            fields=['open', 'close'],
            stock_code=CODE_LIST,
            period='5m',
            end_time=rot_end,
            count=1,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'front'),
            fill_data=True,
            subscribe=True,
        )
        px = _backtest_rotation_buy_price(price_dict, SYMBOL)
        if px is None:
            px = _backtest_bar_close(price_dict, SYMBOL)
        return px
    tick = ContextInfo.get_full_tick(CODE_LIST)
    if tick and SYMBOL in tick and tick[SYMBOL]:
        try:
            return float(tick[SYMBOL]['lastPrice'])
        except (TypeError, ValueError):
            pass
    return _live_tick_last_price(ContextInfo, SYMBOL)


def execute_vwap_daily_trade(ContextInfo):
    if not gvar.is_backtest:
        today, hhmmss = _live_now_yymmdd_hhmmss()
        if not _in_rotation_order_window(hhmmss):
            log_info('[VWAP] ��ǰ�����µ����� %s-%s������' % (STRATEGY_TRADETIME, STRATEGY_TRADETIME_END))
            return
        if getattr(gvar, 'live_rotation_date', None) == today:
            log_info('[VWAP] �����̽�����ִ�У�����')
            return
    reload_strategy_position_from_oss()
    if not gvar.is_backtest:
        done = getattr(gvar, 'rotation_done_date', None)
        if done and str(done)[:8] == today:
            log_info('[VWAP] OSS ��¼����(%s)�ѽ��ף�����' % today)
            gvar.live_rotation_date = today
            return
    _batch = _oss_live_tradelog_batch_begin()
    try:
        _execute_vwap_daily_trade_core(ContextInfo)
    finally:
        if not gvar.is_backtest:
            today, _ = _live_now_yymmdd_hhmmss()
            gvar.live_rotation_date = today
            _mark_rotation_done_today(today)
            if getattr(gvar, 'use_oss_for_state', False):
                _live_wait_for_rotation_ledger_sync(
                    getattr(gvar, '_rotation_ledger_sold', None),
                    getattr(gvar, '_rotation_ledger_bought', None),
                )
        flush_deferred_oss_position(ContextInfo, log_pending_defer=True)
        if not gvar.is_backtest:
            gvar._rotation_ledger_sold = set()
            gvar._rotation_ledger_bought = set()
        _oss_live_tradelog_batch_end(_batch)


def _execute_vwap_daily_trade_core(ContextInfo):
    barpos = getattr(ContextInfo, 'barpos', 0)
    timetag = ContextInfo.get_bar_timetag(barpos)
    today = timetag_to_datetime(timetag, '%Y%m%d')
    if not today:
        today = datetime.now().strftime('%Y%m%d')

    vw = _rolling_vwap_daily(ContextInfo, today)
    if vw is None:
        return

    if gvar.is_backtest:
        px = _backtest_daily_close(ContextInfo, today)
    else:
        px = _live_trade_price(ContextInfo)
    if px is None or px <= 0:
        log_info('[VWAP] ����Ч�۸�����')
        return

    log_info('[VWAP] close=%.3f vwap=%.3f n=%d anti=%s' % (px, vw, VWAP_N, ANTI_LOOKAHEAD))

    position_dict = _position_dict_for_trade(ContextInfo)
    hold_vol = int(position_dict.get(SYMBOL, {}).get('volume', 0) or 0)
    has_pos = hold_vol >= 100

    sold_codes_for_wait = set()
    bought_codes_for_wait = set()
    sell_proceeds_est = 0.0
    sold_this_round = False

    order_px = _trade_price_for_order(ContextInfo)
    if order_px is None or order_px <= 0:
        order_px = px

    if has_pos and _breakdown_below_vwap(px, vw):
        log_info('SELL [%s] %d @ %.3f ����VWAP thr=%.3f%s' % (
            SYMBOL, hold_vol, order_px, vw * (1.0 + BREAKDOWN_EPS),
            ' ledger' if (not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False)) else '',
        ))
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        _passorder_sell_live(ContextInfo, SYMBOL, hold_vol, uoi, ref_price=order_px)
        sold_this_round = True
        try:
            sell_proceeds_est = float(hold_vol) * float(order_px)
        except (TypeError, ValueError):
            sell_proceeds_est = 0.0
        if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
            sold_codes_for_wait.add(SYMBOL)

    if sold_this_round:
        if gvar.is_backtest:
            sec = float(BACKTEST_POST_SELL_SLEEP_SEC)
            if sec > 0:
                ttime.sleep(sec)
        else:
            _live_wait_after_rotation_sells(sold_codes_for_wait)
        has_pos = False
        hold_vol = 0

    if has_pos:
        return

    if not _breakout_above_vwap(px, vw):
        return
    if not _volume_ok(ContextInfo, today):
        log_info('[VWAP] ���ܹ���δͨ������������')
        return
    if int(getattr(gvar, 'entries_today', 0) or 0) >= int(MAX_ENTRIES_PER_DAY):
        log_info('[VWAP] ������������Ѵ����� %d' % MAX_ENTRIES_PER_DAY)
        return

    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    if gvar.is_backtest:
        try:
            base_avail = float(account.m_dAvailable)
        except (TypeError, ValueError):
            base_avail = 0.0
        cash = BACKTEST_ROTATION_BUY_CASH_FACTOR * base_avail * float(POSITION_CASH_PCT)
    else:
        if getattr(gvar, 'use_oss_for_state', False):
            oss_cash, proceeds, broker_avail, ledger_budget, live_budget = _oss_rotation_buy_budget(
                account, sell_proceeds_est
            )
            cash = float(POSITION_CASH_PCT) * max(0.0, live_budget)
            log_info(
                'OSS buy: cash=%.2f + sellEst=%.2f = ledger%.2f; broker=%.2f -> %.2f'
                % (oss_cash, proceeds, ledger_budget, broker_avail, cash)
            )
        elif ACCOUNT_MODE.upper() == 'MONEY':
            try:
                avail = float(getattr(account, 'm_dAvailable', 0) or 0)
            except (TypeError, ValueError):
                avail = 0.0
            cap_nominal = float(ACCOUNT_MONEY)
            budget = cap_nominal if avail + 1e-6 >= cap_nominal else max(0.0, avail)
            cash = float(POSITION_CASH_PCT) * budget
        else:
            cash = float(POSITION_CASH_PCT) * account.m_dBalance * min(abs(ACCOUNT_RATIO), 1.0)

    if gvar.is_backtest:
        buy_px = order_px
        if buy_px is None or buy_px <= 0:
            buy_px = px
        try:
            px_eff = float(buy_px)
        except (TypeError, ValueError):
            px_eff = 0.0
        if px_eff > 0:
            tick = float(BACKTEST_BUY_PRICE_TICK) if BACKTEST_BUY_PRICE_TICK > 0 else 0.001
            px_raw = px_eff * float(BACKTEST_BUY_PRICE_PAD)
            px_eff = math.ceil(px_raw / tick - 1e-12) * tick
            cash_for_vol = max(0.0, float(cash) - float(BACKTEST_BUY_YUAN_RESERVE))
            volume = int(cash_for_vol / px_eff / 100) * 100
            trim = int(BACKTEST_BUY_LOT_TRIM) * 100
            if trim > 0 and volume >= trim + 100:
                volume -= trim
            while volume >= 100 and (volume * px_eff) > cash_for_vol + 1e-6:
                volume -= 100
        else:
            volume = 0
    else:
        try:
            buy_px = float(order_px or px)
        except (TypeError, ValueError):
            buy_px = 0.0
        volume = int(cash / buy_px / 100) * 100 if buy_px > 0 else 0

    if volume < 100:
        log_info('[VWAP] �����������100���������� cash=%.2f' % cash)
        return

    if gvar.is_backtest and buy_px > 0:
        pr_buy, px_buy = PRTYPE_FIXED, round(buy_px, 3)
        way = 'bt-fixed %.3f' % px_buy
    else:
        pr_buy, px_buy = PRTYPE_OPPOSITEBEST, -1
        way = 'opposite-best'
    buy_note = ''
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        buy_note = ' ledger-full'
    log_info('BUY [%s] %d @ %.3f %s%s' % (SYMBOL, volume, buy_px, way, buy_note))
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
        pr_buy, px_buy, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo,
    )
    gvar.entries_today = int(getattr(gvar, 'entries_today', 0) or 0) + 1
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        bought_codes_for_wait.add(SYMBOL)

    if not gvar.is_backtest and bought_codes_for_wait:
        _live_wait_after_rotation_buys(bought_codes_for_wait)

    if not gvar.is_backtest:
        gvar._rotation_ledger_sold = set(sold_codes_for_wait)
        gvar._rotation_ledger_bought = set(bought_codes_for_wait)


