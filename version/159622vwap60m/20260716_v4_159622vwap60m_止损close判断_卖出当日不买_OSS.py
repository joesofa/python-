#encoding:gbk
'''
�Ļ� K012 ���159622.SZ��60 ���ӣ�

�Ա� K012����.py����׼�棩��
- ��/�� VWAP��signal_length=5������=5��N=15
- ���֣�Ĭ�ϡ���VWAP>��VWAP��+ ����ͻ��ǰ RANGE �� HHV��������ݲ����ѡ ENTRY_SIGNAL_MODE='cross' �ָ��Ļ��ϸ��档
  ���ղ�ʱһ����ȫ�����루����ί�У����ֲ��ڼ��źŲ��ټӲ֡�
- ƽ�֣�TRS ����ֹ���Ļ�ģʽ2��ֹ��ê�� = ���̼ۡ�(1-TRS/1000)����**���� 60m ���̼� �� ֹ����** ����ȫ���������� low����
  һ����ȫ������������ί�У���
  **���뵱�ղ�����**��**T+1 ������Ҳ������**�������������������Ȼ�գ������� **T+2 ������**������ֹ��ƽ�֣��������������һ�Բ������ܶ����������
  **�������ղ������**�����շ�����������ֹ��ƽ�֣��󣬵����ڼ�ʹ�ٴγ��ֿ����ź�Ҳ�����룬���շ��ɿ��֡�
- ETF �����ࣺ�����ա�����ȯ���յ��� short_stop �߼���ʡ��

��Ҫ��QMT �ز���ʵ����ͼ������Ϊ��60 ���ӡ����� BAR_PERIOD='60m' һ�¡�
      - �ز⣺K ������ 60 ���ӣ����� handlebar �ƽ�������ָ�겻���롣
      - ʵ�̣����ز��Ե�ͼ������ 60 ���ӣ���ͼ������ BAR_PERIOD ��һ�»ᵼ���ź�Ƶ���쳣��

�ز��µ�ʹ�á��޼�=���� K ���̼ۡ���������ּ۳ɽ�ʱ����ʾ�쳣��
��־��ÿ�� 60m ����һ��״̬���� LOG_EACH_60M_CLOSE������������������� / ƽ������ / �ɽ��ر��������������ӡ sv/lv/HHV ����ϸ��
�ز��ʽ������õ�ǰ����ȫ�ȫ�֣�������һ����ƽ��ȫ���ֲ֡�
ʵ�̣����밴 ACCOUNT_MONEY��POSITION_CASH_PCT һ����ȫ�֣����ղ֣�������һ����ƽ��ȫ�������ֲ֡�
**OSS �˱���λ**��OSS_STRATEGY_STATE_ENABLED����ʵ�̲�����̨ POSITION���ֲ�/_available_cash/buy_date �� OSS position.json Ϊ׼��
�� deal_callback �����ڴ桢���߳��ӳ� PUT����2.5s �����������Ԥ��=min(��̨����, OSS._available_cash)��
ʵ�̣�handlebar �����ף��� on_timer ÿ 10 ���飬�� 60m K ���̺�ִ��һ�Ρ�
��ʼ�ʽ���ͬʱ�� QMT �ز���������Ϊ 100000���� ACCOUNT_MONEY һ�£���

ʵ���״��㣨�Ѱ����������������
�� MONEY ģʽ�����ù�̨�������ʽ����룬����ֻ�� ACCOUNT_MONEY �������������Ϊ 0 ʱ��������һ�֡�ί��ʧ�ܻ��޵�����
�� ��ʱ���� ContextInfo.barpos ���ܲ��������ƽ������� K �߽���ʱ�䲻�䡢�� last_bar_time ȥ�غ����β����߼���ʵ�������� get_market_data_ex ���һ�� 60m ��������ʱ�����
�� ��ʵ���ź��������ڻز⣺����� _bar_end_time_str ���� barpos ���ˣ�����ͼ������ BAR_PERIOD ��һ�¡������ͼ��Ϊ 60 ���Ӳ�ȷ�� 159622 �� 60m ����ɶ��ģ���־�����һ���ԡ�barpos ���ˡ����档


'''
import os
import json
import hmac
import hashlib
import base64
import time as ttime
import requests
import numpy as np
import pandas as pd
from datetime import datetime, time, timedelta

# ===========����==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\ѸͶQMTʵ�̽��׶�\python'
BROKER_FORBIDS_FILE_IO = True

# ---------- ������ OSS��position.json / tradelog.txt ----------
OSS_STRATEGY_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_HTTP_PROXY_ENABLED = False
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'
OSS_HTTP_TIMEOUT_SEC = 12
OSS_PUT_MIN_INTERVAL_SEC = 2.5
OSS_OBJECT_PREFIX = '159622K01260m/'
OSS_POSITION_META_KEYS = ('_available_cash', '_last_sell_date')

STRATEGY_NAME = '159622K01260m'
ORDER_TIMEOUT = 10

SYMBOL = '159622.SZ'
CODE_LIST = [SYMBOL]

# K012 �ɵ�������Ĭ�� 5,3,10,50���� 159949_K012_60m_ͨ����.txt �в���һ�£���������ֵ���ɣ�
class K012Params(object):
    SIGNAL_LENGTH = 20    # �� VWAP ����
    N_LONG = 5             # �� VWAP ���� = SIGNAL_LENGTH * N_LONG
    RANGE_LENGTH = 3      # HHV ͻ���������
    TRS_BASE_POINTS =20   # ǧ�ֱȣ�50 ��Լ 5% ����ֹ��ê

# QMT �ز���ʵ����ͼ���ѡ��60 ���ӡ����뱾����һ��
BAR_PERIOD = '60m'

# �ɽ���������/������ ETF ��Ϊ���֡�
DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

POSITION_CASH_PCT = 1.0
# T �����룺T+1 �����ղ����������� T+2 �����գ�������֮���ۼ��� 2 �������գ�������ֹ����
MIN_TRADING_SESSIONS_AFTER_BUY = 2
# �Ѹ�Ϊ���ڡ�����/ƽ��/�ɽ���ʱ�������У����������ӡ sv/lv/HHV �ȣ������ر������ݣ���ǰδʹ�ã�
LOG_SIGNAL = False
# ÿ�� 60m ���̴���ʱ��һ��״̬������/�̡ݳ�/ͻ��/���̼ۣ���ʵ����ز����Ч
LOG_EACH_60M_CLOSE = True

# ---------- �����źţ������������桢����ͻ�� HHV����----------
# �Ļ��ϸ��棺��һ�� ��VWAP<=��VWAP������ ��>�������̻����۽ӽ�ʱ �ֳ̡�����漫�ѳ��֡�
# 'cross'     ���ϸ��棨ԭ�߼���
# 'short_above_long'������ ��VWAP >= ��VWAP����������ȣ����� sv��lv �Կ����㣩
ENTRY_SIGNAL_MODE = 'short_above_long'

# HHV ����ݲ���� > HHV_prev * (1-eps)���� eps=0.002 ʱ 0.980 �ɸ��� 0.981*0.998
HHV_BREAKOUT_REL_EPS = 0.002

# �Ƚ϶�/�� VWAP ʱ����С�۲���� float ������У�
VWAP_CMP_EPS = 1e-6

# True��Ҫ������ͻ�� HHV_prev�����ݲ��False����������ͻ�ƣ�������������������֤�µ���·��
USE_HHV_BREAKOUT = True

# ��־�汾��
SCRIPT_VERSION = 'K012-159622-60m-v4-oss-close'

# ===========ȫ��==========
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
gvar._oss_last_put_mono = 0.0
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []
gvar.canceling_order_id_list = []
gvar.last_bar_time = None
gvar.data_warned = False
gvar.ohlcv_fetch_diag = False
gvar.bar_time_warned = False
gvar._k012_warned_barpos_ts = False
gvar.long_stop_trs = None
gvar.last_order_reason = ''  # ʵ�̳ɽ��ر���
gvar._hold_block_log_date = None
gvar.last_sell_trade_date = None
gvar._sell_block_buy_log_date = None

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
# ָ���ۣ��޼ۣ����ز������̼��޼ۣ��ɱ��⡸���ּ� -1���ڱ�����ɽ�ʱ��ȫ�� 15:00 / ���� 0:00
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

if BROKER_FORBIDS_FILE_IO:
    gvar.strategy_folder = None
    gvar.position_file = None
    gvar.tradelog_file = None


# =====================================================================
#  OSS HTTP API�������������� oss2��OSS V1 ǩ�� HMAC-SHA1��
# =====================================================================

def _oss_sign_v1(method, object_key='', content_type='', content_md5=''):
    date_gmt = datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')
    resource = '/' + OSS_BUCKET_NAME + '/'
    if object_key:
        resource += object_key
    sts = '\n'.join([method, content_md5, content_type, date_gmt, resource])
    sig = base64.b64encode(
        hmac.new(
            OSS_ACCESS_KEY_SECRET.encode('utf-8'),
            sts.encode('utf-8'),
            hashlib.sha1,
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
            if parsed.port is not None:
                proxy_port = int(parsed.port)
            elif (parsed.scheme or '').lower() == 'https':
                proxy_port = 443
            else:
                proxy_port = 80
        if OSS_HTTP_PROXY_ENABLED and proxy_host not in ('127.0.0.1', 'localhost'):
            print('[OSS-����] ��������Ϊ %s��һ�� QMT �����طǹ��� IP�����Ϊ 127.0.0.1��' % proxy_host)
        s = socket.socket()
        s.settimeout(5)
        s.connect((proxy_host, proxy_port))
        s.close()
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
    hdrs = _oss_sign_v1('GET', key)
    try:
        to = float(OSS_HTTP_TIMEOUT_SEC)
    except (TypeError, ValueError):
        to = 12.0
    resp = requests.get(_oss_url(key), headers=hdrs, timeout=to)
    if resp.status_code == 404:
        return ''
    if resp.status_code != 200:
        raise RuntimeError('OSS GET %s status=%d body=%s' % (key, resp.status_code, resp.text[:200]))
    return resp.content.decode('utf-8')


def _oss_throttle_put():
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
    resp = requests.put(_oss_url(key), headers=hdrs, data=data, timeout=to)
    if resp.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d body=%s' % (key, resp.status_code, resp.text[:200]))
    gvar._oss_last_put_mono = ttime.monotonic()


def _format_write_exception(exc):
    return '%s: %s' % (type(exc).__name__, exc)


def _oss_append_tradelog_line(fragment):
    key = gvar.oss_key_tradelog
    prev = ''
    try:
        prev = _oss_read_utf8_body(key)
    except Exception as e:
        print('[OSS] ��ȡ tradelog ʧ�ܣ����ӿ��ļ�׷��:', e)
    _oss_put_utf8_body(key, prev + fragment, 'text/plain; charset=utf-8')


def _oss_live_tradelog_batch_begin():
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return False
    gvar.oss_tradelog_batch_active = True
    gvar._oss_tradelog_pending = []
    return True


def _oss_live_tradelog_batch_end(batch_started):
    if batch_started:
        _oss_flush_tradelog_batch()


def _oss_flush_tradelog_batch():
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
        bd = pos_info.get('buy_date')
        if bd:
            entry['buy_date'] = str(bd)[:8]
        to_save[code] = entry
    if getattr(gvar, 'use_oss_for_state', False):
        to_save['_available_cash'] = round(float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)), 2)
        ls = getattr(gvar, 'last_sell_trade_date', None)
        if ls:
            to_save['_last_sell_date'] = str(ls)[:8]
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
    ls = raw.get('_last_sell_date')
    if ls:
        to_save['_last_sell_date'] = str(ls)[:8]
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
        bd = info.get('buy_date')
        if bd:
            entry['buy_date'] = str(bd)[:8]
        to_save[code] = entry
    return _position_json_blob(to_save)


def _oss_put_position_if_changed(to_save):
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


def _live_pending_strategy_order_statuses():
    return (
        ORDER_STATUS['WAIT_REPORTING'],
        ORDER_STATUS['REPORTED'],
        ORDER_STATUS['REPORTED_CANCEL'],
        ORDER_STATUS['PARTSUCC_CANCEL'],
        ORDER_STATUS['PART_SUCC'],
    )


def _live_has_pending_strategy_orders(code_set=None, direction=None):
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception as e:
        log_info('[OSS] ��ѯί���б�ʧ�� %s' % e)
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


def flush_deferred_oss_position(ContextInfo, log_pending_defer=False):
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
    try:
        to_save = _collect_strategy_position_dict()
        if _oss_put_position_if_changed(to_save):
            gvar._oss_position_deferred = False
            log_info('[OSS] ��д�� position.json key=%s cash=%.2f pos=%s' % (
                gvar.oss_key_position,
                float(getattr(gvar, 'strategy_available_cash', 0)),
                {k: v for k, v in (gvar.strategy_position or {}).items() if not _reserved_position_key(k)},
            ))
        else:
            gvar._oss_position_deferred = False
    except Exception as e:
        log_info('[OSS] �ӳ�ˢ�� position.json ʧ�ܣ������������ԣ�: %s' % e)


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.long_stop_trs = None
    gvar.ohlcv_fetch_diag = False
    gvar.bar_time_warned = False
    gvar._k012_warned_barpos_ts = False
    gvar._hold_block_log_date = None
    gvar.last_sell_trade_date = None
    gvar._sell_block_buy_log_date = None

    if gvar.is_backtest:
        log_info(
            '[%s] �ز� %s K012-60m �ʽ�=%s ģʽ=%s HHV����=%s �ݲ�=%.4f TRSǧ��=%d BAR_PERIOD=%s �ز��޼�=���̼�'
            % (
                SCRIPT_VERSION,
                SYMBOL,
                ACCOUNT_MONEY,
                ENTRY_SIGNAL_MODE,
                USE_HHV_BREAKOUT,
                HHV_BREAKOUT_REL_EPS,
                K012Params.TRS_BASE_POINTS,
                BAR_PERIOD,
            )
        )
        log_info(
            '[%s]��ȷ�ϣ�QMT �ز���ͼ��������Ϊ��60 ���ӡ����� BAR_PERIOD=%s һ�£�������ʵ��/ָ��Ƶ�ʲ����롣'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('ʵ�� K012-60m ������ %s' % SYMBOL)
        log_info(
            '[%s] ��ȷ�ϣ����б����Ե�ͼ������Ϊ��60 ���ӡ����� BAR_PERIOD=%s һ�¡�'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_k012_60m', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', rt)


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


def _df_add_vol_shares(df):
    out = df.copy()
    mult = float(DAILY_VOL_SHARES_PER_LOT) if str(DAILY_VOL_UNIT).lower() in ('lot', 'hand', '��') else 1.0
    out['vol_shares'] = out['volume'].fillna(0).astype(float) * mult
    return out


def _rolling_vwap_close(df, period):
    v = df['vol_shares'].astype(float)
    pv = df['close'].astype(float) * v
    num = pv.rolling(window=period, min_periods=period).sum()
    den = v.rolling(window=period, min_periods=period).sum()
    return num / den.replace(0, np.nan)


def _golden_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    ap, bp = float(short_s.iloc[-2]), float(long_s.iloc[-2])
    if np.isnan(a) or np.isnan(b) or np.isnan(ap) or np.isnan(bp):
        return False
    return (a > b + VWAP_CMP_EPS) and (ap <= bp + VWAP_CMP_EPS)


def _short_vwap_above_long(short_s, long_s):
    """���� ��VWAP >= ��VWAP������������ȣ����� sv==lv ʱ��Զ�����㣩"""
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
    '''��������һ�仰�����������λ/������'''
    bits = []
    if str(ENTRY_SIGNAL_MODE).lower() in ('short_above_long', 'above', 'trend'):
        if trend_ok:
            bits.append('��VWAP�ݳ�VWAP')
    else:
        if gc:
            bits.append('���')
        elif trend_ok:
            bits.append('����')
    if breakout_ok:
        bits.append('ͻ��ǰ��')
    return '+'.join(bits) if bits else '����'


def _death_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    ap, bp = float(short_s.iloc[-2]), float(long_s.iloc[-2])
    if np.isnan(a) or np.isnan(b) or np.isnan(ap) or np.isnan(bp):
        return False
    return (a < b - VWAP_CMP_EPS) and (ap >= bp - VWAP_CMP_EPS)


def trs_stop_long_anchor(close_px):
    """�Ļ�ģʽ2��TRS/1000 Ϊ����������TRS=50 �� 5%"""
    return float(close_px) * (1.0 - K012Params.TRS_BASE_POINTS / 1000.0)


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
    '''
    �ز⣺��ǰ barpos ��Ӧ K �߽���ʱ�̡�
    ʵ�̣������� get_market_data_ex(period=BAR_PERIOD) ���һ�� K ��������ʱ�����
    ��������ӿ�������ʱ�Ż��� barpos����ʱʱ����������ͼ�����ƽ������� BAR_PERIOD һ�£���
    '''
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
                log_info('ʵ�� _bar_end_time_str ȡ����ĩ���쳣�������� barpos: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        out = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
        if (not gvar.is_backtest) and (not getattr(gvar, '_k012_warned_barpos_ts', False)):
            gvar._k012_warned_barpos_ts = True
            log_info(
                '[%s] ʵ�̣�K ��ʱ������� barpos������ get_market_data_ex δ����ĩ������'
                '��Ѳ�����ͼ��Ϊ 60 ���Ӳ�ȷ�� %s �� %s ���ݿɶ��ġ�'
                % (SCRIPT_VERSION, SYMBOL, BAR_PERIOD)
            )
        return out
    except Exception:
        return None


def _passorder_price_type_px(ref_close_px):
    """
    �ز⣺�޼� = ��ǰ K �����̼ۣ�3 λС�������� BAR_PERIOD�������� 60m��������ʱ�̴��һ�¡�
    ʵ�̣����ö��ּ� -1�����ڼ�ʱ�ɽ���
    """
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _min_bars():
    long_p = K012Params.SIGNAL_LENGTH * K012Params.N_LONG
    return max(long_p, K012Params.RANGE_LENGTH + 1) + 15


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
            log_info('get_market_data_ex �з��ص���ƥ��Ʒ�֣�keys=%s ����=%s' % (list(data.keys())[:8], SYMBOL))
        return None
    return _sort_df_time_asc(df)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_k012(ContextInfo)


def on_timer_k012_60m(ContextInfo):
    if gvar.is_backtest:
        return
    batch = _oss_live_tradelog_batch_begin()
    try:
        _run_once_k012(ContextInfo)
    finally:
        flush_deferred_oss_position(ContextInfo)
        _oss_live_tradelog_batch_end(batch)


def _norm_symbol_for_position(code, ex):
    '''�� SYMBOL(159949.SZ) �Ƚ��ã�ͳһ XSHE/XSHG��'''
    exu = str(ex).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    return ('%s.%s' % (code, exu)).upper()


def _strategy_store_key():
    return SYMBOL


def _position_cost_from_api(p):
    '''��̨�ֲֶ����ϳ���ȡ�ɱ�/��ֵ�����ڽ�ֹ�ļ�IOʱ��ʼ�� buy_cost��'''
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


def _trade_date_key_from_dt_str(dt_str):
    if not dt_str:
        return None
    s = str(dt_str).replace('-', '').replace(' ', '').replace(':', '')
    return s[:8] if len(s) >= 8 else None


def _ledger_entry_for_symbol():
    key = _strategy_store_key()
    st = gvar.strategy_position.get(key)
    if isinstance(st, dict):
        return st
    for kk, vv in (gvar.strategy_position or {}).items():
        if _reserved_position_key(kk) or not isinstance(vv, dict):
            continue
        ku = str(kk).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if ku == SYMBOL.upper():
            return vv
    return None


def _position_state():
    return _ledger_entry_for_symbol()


def _position_buy_date_key():
    st = _position_state()
    if not st:
        return None
    bd = st.get('buy_date')
    return str(bd)[:8] if bd else None


def _mark_position_buy_date(date_key):
    if not date_key:
        return
    key = _strategy_store_key()
    st = _position_state()
    if st is None:
        st = {'volume': 0, 'buy_cost': 0.0}
    st['buy_date'] = str(date_key)[:8]
    gvar.strategy_position[key] = st
    if not gvar.is_backtest:
        save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))


def _mark_sell_trade_date(date_key):
    if not date_key:
        return
    gvar.last_sell_trade_date = str(date_key)[:8]
    if not gvar.is_backtest:
        save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))


def _buy_blocked_after_sell_today(cur_date_key):
    if not cur_date_key:
        return False
    ls = getattr(gvar, 'last_sell_trade_date', None)
    return bool(ls) and str(ls)[:8] == str(cur_date_key)[:8]


def _date_key_from_market_index(ix):
    try:
        d = timetag_to_datetime(ix, '%Y%m%d')
        if d:
            return str(d)[:8]
    except Exception:
        pass
    try:
        s = str(ix).replace('-', '').replace(' ', '').replace(':', '')
        return s[:8] if len(s) >= 8 else None
    except Exception:
        return None


def _trading_sessions_after_buy(ContextInfo, buy_d, cur_d):
    '''������֮�󵽵�ǰ�գ����������Ľ����������������뵱�գ���'''
    if not buy_d or not cur_d:
        return 0
    buy_d = str(buy_d)[:8]
    cur_d = str(cur_d)[:8]
    if cur_d <= buy_d:
        return 0
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['close'],
            stock_code=['000300.SH'],
            period='1d',
            end_time=cur_d,
            count=512,
            dividend_type='none',
            fill_data=True,
            subscribe=True,
        )
        df = data.get('000300.SH') if data else None
        if df is None or len(df) < 1:
            return 0
        cnt = 0
        for ix in df.index:
            dk = _date_key_from_market_index(ix)
            if dk and buy_d < dk <= cur_d:
                cnt += 1
        return cnt
    except Exception:
        return 0


def _sell_min_hold_ok(ContextInfo, dt_str=None):
    '''T �����룺���� MIN_TRADING_SESSIONS_AFTER_BUY �������գ�Ĭ�� 2���� T+2 ���������'''
    buy_d = _position_buy_date_key()
    if not buy_d:
        return True
    cur = _trade_date_key_from_dt_str(dt_str)
    if not cur:
        cur = datetime.now().strftime('%Y%m%d')
    try:
        need = max(2, int(MIN_TRADING_SESSIONS_AFTER_BUY))
    except (TypeError, ValueError):
        need = 2
    return _trading_sessions_after_buy(ContextInfo, buy_d, cur) >= need


def _run_once_k012(ContextInfo):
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
            log_info('K012 ���ݲ��� need=%d got=%s BAR_PERIOD=%s code=%s' % (need, got, BAR_PERIOD, CODE_LIST))
            log_info(
                '���ϣ��ٻز�/��ͼ��ѡ��60���ӡ��� BAR_PERIOD=60m һ�¡�'
                '�������ݹ������в��� 159949 �� 60m ��ʷ����������ǰ�����ݡ���Ʒ�ִ����� CODE_LIST һ�¡�'
            )
        return
    gvar.last_bar_time = dt_str

    df = _df_add_vol_shares(df0)
    short_p = K012Params.SIGNAL_LENGTH
    long_p = K012Params.SIGNAL_LENGTH * K012Params.N_LONG
    short_v = _rolling_vwap_close(df, short_p)
    long_v = _rolling_vwap_close(df, long_p)

    close_px = float(df['close'].iloc[-1])
    high_prev = float(df['high'].iloc[-(K012Params.RANGE_LENGTH + 1) : -1].max())

    gc = _golden_cross(short_v, long_v)
    trend_ok = _entry_trend_ok(short_v, long_v)
    thr_hhv = high_prev * (1.0 - HHV_BREAKOUT_REL_EPS)
    if USE_HHV_BREAKOUT:
        breakout_ok = close_px > thr_hhv
    else:
        breakout_ok = True
    long_cond = trend_ok and breakout_ok

    if LOG_EACH_60M_CLOSE:
        log_info(
            '[%s] %s 60m���� ����=%s | �̡ݳ�=%s ͻ��=%s ��=%.3f'
            % (SCRIPT_VERSION, dt_str, long_cond, trend_ok, breakout_ok, close_px)
        )

    pos_vol = _position_volume()

    if pos_vol > 0:
        anchor = trs_stop_long_anchor(close_px)
        if gvar.long_stop_trs is None:
            gvar.long_stop_trs = anchor
        else:
            gvar.long_stop_trs = max(gvar.long_stop_trs, anchor)
        if close_px <= gvar.long_stop_trs:
            gvar.last_order_reason = '����ֹ��'
            if _sell_min_hold_ok(ContextInfo, dt_str):
                sell_vol = int(pos_vol / 100) * 100
                if sell_vol >= 100:
                    _sell_all(ContextInfo, sell_vol, gvar.last_order_reason, close_px)
                    _mark_sell_trade_date(_trade_date_key_from_dt_str(dt_str))
                    gvar.long_stop_trs = None
                    pos_vol = 0
            else:
                cur_d = _trade_date_key_from_dt_str(dt_str) or '-'
                if gvar._hold_block_log_date != cur_d:
                    gvar._hold_block_log_date = cur_d
                    buy_d = _position_buy_date_key() or '-'
                    sess = _trading_sessions_after_buy(ContextInfo, buy_d, cur_d)
                    try:
                        need = max(2, int(MIN_TRADING_SESSIONS_AFTER_BUY))
                    except (TypeError, ValueError):
                        need = 2
                    log_info(
                        '[%s] ����ֹ���ݻ���������%s ��ǰ%s �ѹ�%d��������(��%d,T+1������)'
                        % (SCRIPT_VERSION, buy_d, cur_d, sess, need)
                    )

    pos_vol = _position_volume()
    if pos_vol <= 0:
        gvar.long_stop_trs = None

    if long_cond and pos_vol <= 0:
        cur_d = _trade_date_key_from_dt_str(dt_str)
        if _buy_blocked_after_sell_today(cur_d):
            if gvar._sell_block_buy_log_date != cur_d:
                gvar._sell_block_buy_log_date = cur_d
                log_info(
                    '[%s] �����ݻ����������������������ղ��������%s��'
                    % (SCRIPT_VERSION, cur_d or '-')
                )
        else:
            open_reason = _k012_open_reason_short(gc, trend_ok, breakout_ok)
            log_info('%s ���� %s' % (dt_str, open_reason))
            gvar.last_order_reason = open_reason
            _try_buy(ContextInfo, close_px)
            if _position_volume() > 0:
                _mark_position_buy_date(_trade_date_key_from_dt_str(dt_str))
                na = trs_stop_long_anchor(close_px)
                if gvar.long_stop_trs is None:
                    gvar.long_stop_trs = na
                else:
                    gvar.long_stop_trs = max(gvar.long_stop_trs, na)
            else:
                log_info('[%s] ����δ�ɽ���ֲ���Ϊ0' % SCRIPT_VERSION)


def _position_volume():
    if gvar.is_backtest:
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
    if getattr(gvar, 'use_oss_for_state', False):
        st = _ledger_entry_for_symbol()
        return int(st.get('volume', 0) or 0) if st else 0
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
        log_info('[%s] �����������۸���Ч' % SCRIPT_VERSION)
        return
    if px_f <= 0:
        log_info('[%s] �����������۸���Ч' % SCRIPT_VERSION)
        return

    if gvar.is_backtest:
        cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
    else:
        cap_total = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
        if ACCOUNT_MODE.upper() == 'MONEY':
            if getattr(gvar, 'use_oss_for_state', False):
                oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)))
                if cap_total > 0:
                    cash = 0.999 * min(available, oss_cash, cap_total)
                else:
                    cash = 0.999 * min(available, oss_cash)
            elif cap_total > 0:
                cash = 0.999 * min(available, cap_total)
            else:
                cash = 0.999 * available
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            base = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
            if cap_total > 0:
                cash = min(base, cap_total)
            else:
                cash = base
    if cash <= 0:
        log_info('[%s] ���������������ʽ���' % SCRIPT_VERSION)
        return
    volume = int(cash / px_f / 100) * 100
    if volume < 100:
        log_info('[%s] ��������������һ��' % SCRIPT_VERSION)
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
    rs = (getattr(gvar, 'last_order_reason', '') or '����').strip()
    if gvar.is_backtest:
        log_info('�ɽ��ر� ���� %d�� @%.3f | %s' % (volume, px_f, rs))


def _sell_all(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    gvar.last_order_reason = str(reason or 'ƽ��').strip()
    ts = getattr(gvar, 'last_bar_time', None) or '-'
    log_info('%s ƽ�� %s' % (ts, gvar.last_order_reason))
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
        log_info('�ɽ��ر� ���� %d�� @%.3f | %s' % (volume, px_log, gvar.last_order_reason))


def log_info(message):
    print(message)
    if not _persist_tradelog_needed():
        return
    try:
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        log_message = '[%s] %s\n' % (timestamp, message)
        if getattr(gvar, 'use_oss_for_state', False):
            if getattr(gvar, 'oss_tradelog_batch_active', False):
                gvar._oss_tradelog_pending.append(log_message)
            else:
                _oss_append_tradelog_line(log_message)
        elif gvar.tradelog_file is not None:
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write(log_message)
    except Exception as e:
        print('д��־ʧ��: %s' % _format_write_exception(e))


def init_strategy_files():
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
        log_info('��ֹ�ļ�IO����д���سֲ�/��־')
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
                    if not getattr(gvar, '_oss_empty_reload_warned', False):
                        log_info(
                            '[OSS] ˢ��ʱ %s ��Ϊ�գ������ڴ��˱��������߳�д����� OSS PUT/���磩'
                            % gvar.oss_key_position
                        )
                        gvar._oss_empty_reload_warned = True
                    return
                log_info(
                    '[OSS] �ƶ����� position.json������ ACCOUNT_MONEY=%.2f ��ʼ�� key=%s'
                    % (float(ACCOUNT_MONEY), gvar.oss_key_position)
                )
                _seed_ledger_cash_from_account_money()
                try:
                    save_strategy_position()
                    log_info('[OSS] �Ѵ�����ʼ position.json���� _available_cash��')
                except Exception as e:
                    log_info('[OSS] ������ʼ position.json ʧ��: %s' % e)
                return
            raw = json.loads(raw_text)
            new_blob = _position_blob_from_oss_raw(raw)
            old_blob = getattr(gvar, '_oss_position_last_blob', None)
            if quiet and old_blob is not None and new_blob == old_blob:
                return
            gvar.strategy_position = {}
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
                log_info('[OSS] position.json δ�� _available_cash���Ѱ� ACCOUNT_MONEY=%.2f ��ʼ��' % float(ACCOUNT_MONEY))
            ls = raw.get('_last_sell_date')
            if ls:
                gvar.last_sell_trade_date = str(ls)[:8]
            else:
                gvar.last_sell_trade_date = None
            for code, info in raw.items():
                if _reserved_position_key(code) or not isinstance(info, dict):
                    continue
                vol = info.get('volume', 0)
                entry = {'volume': int(vol) if vol is not None else 0}
                bc = info.get('buy_cost')
                if bc is not None:
                    try:
                        entry['buy_cost'] = float(bc)
                    except (TypeError, ValueError):
                        entry['buy_cost'] = 0.0
                else:
                    entry['buy_cost'] = 0.0
                bd = info.get('buy_date')
                if bd:
                    entry['buy_date'] = str(bd)[:8]
                gvar.strategy_position[code] = entry
            gvar._oss_position_last_blob = new_blob
            log_info('[OSS] ���ز��Գֲֳɹ�: %s _available_cash=%.2f' % (
                {k: v for k, v in gvar.strategy_position.items() if not _reserved_position_key(k)},
                gvar.strategy_available_cash,
            ))
        except Exception as e:
            log_info('[OSS] ���ز��Գֲ�ʧ��: %s' % e)
            gvar.strategy_position = {}
            gvar.strategy_available_cash = float(ACCOUNT_MONEY)
        return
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


def save_strategy_position(defer_oss=False):
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        if defer_oss:
            gvar._oss_position_deferred = True
            return
        gvar._oss_position_deferred = False
        try:
            to_save = _collect_strategy_position_dict()
            if _oss_put_position_if_changed(to_save):
                log_info('[OSS] ��д�� position.json key=%s cash=%.2f pos=%s' % (
                    gvar.oss_key_position,
                    float(getattr(gvar, 'strategy_available_cash', 0)),
                    {k: v for k, v in (gvar.strategy_position or {}).items() if not _reserved_position_key(k)},
                ))
        except Exception as e:
            log_info('[OSS] save_strategy_position PUT ʧ��: %s' % e)
        return
    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        return
    try:
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(gvar.strategy_position, f)
    except Exception:
        pass


def verify_and_update_position():
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('[OSS] ������̨�ֲ�У�飻�ֲ��� _available_cash ���� OSS position.json Ϊ׼')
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
            if rem >= 100 and _sell_min_hold_ok(ContextInfo):
                pos = _position_volume()
                rem = int(min(rem, pos) / 100) * 100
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
            log_info('[%s] �ɽ��ر� �������Ч���԰���������' % SCRIPT_VERSION)
        update_strategy_position(
            code, d, vol, px,
            trade_date=getattr(dealInfo, 'm_strTradeDate', None),
        )
        rs = (getattr(gvar, 'last_order_reason', '') or '').strip() or ('��' if d == 'BUY' else '��')
        side = '����' if d == 'BUY' else '����'
        log_info('�ɽ��ر� %s %d�� @%.3f | %s' % (side, vol, px, rs))
    except Exception:
        pass


def update_strategy_position(code, direction, volume, trade_price=None, trade_date=None):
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
        if v <= 0:
            td = trade_date or datetime.now().strftime('%Y%m%d')
            st['buy_date'] = str(td)[:8]
    else:
        sold = min(vol, v) if v > 0 else vol
        if v > 0 and c > 0 and sold > 0:
            avg = c / float(v)
            st['buy_cost'] = max(0.0, c - sold * avg)
        elif sold > 0:
            st['buy_cost'] = 0.0
        st['volume'] = v - sold
        if sold > 0:
            td = trade_date or datetime.now().strftime('%Y%m%d')
            _mark_sell_trade_date(str(td)[:8])
    if st['volume'] <= 0:
        del gvar.strategy_position[key]
    else:
        gvar.strategy_position[key] = st
    use_oss = getattr(gvar, 'use_oss_for_state', False)
    if use_oss:
        try:
            tp = float(trade_price or 0)
        except (TypeError, ValueError):
            tp = 0.0
        if direction.upper() == 'BUY':
            if tp > 0:
                gvar.strategy_available_cash = max(
                    0.0,
                    float(getattr(gvar, 'strategy_available_cash', 0)) - vol * tp,
                )
        else:
            sold = min(vol, v) if v > 0 else vol
            if sold > 0 and tp > 0:
                gvar.strategy_available_cash = float(getattr(gvar, 'strategy_available_cash', 0)) + sold * tp
    save_strategy_position(defer_oss=use_oss)
