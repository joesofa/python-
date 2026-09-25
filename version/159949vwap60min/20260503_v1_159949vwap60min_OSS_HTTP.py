#encoding:gbk
'''
159949 ��ҵ��50ETF �� �Ļ� K012 ��񣨱��ļ�Ϊ 120m ��ű��������ݰ� 60m ��ȡ��

�Ա� K012����.py����׼�棩��
- ��/�� VWAP��signal_length=5������=5��N=15
- ����/�Ӳ֣�Ĭ�ϡ���VWAP>��VWAP��+ ����ͻ��ǰ RANGE �� HHV��������ݲ����ѡ ENTRY_SIGNAL_MODE='cross' �ָ��Ļ��ϸ��档
  �����ܲ�λ���� = ACCOUNT_MONEY��POSITION_CASH_PCT���� 5 �򣩣������ۼ�����ɱ��= ��������ɽ��ۡ��ɽ�����֮�ͣ�ʵ�̳ɽ��ر�ά��������������ʱ�ֲ־��۳���ɱ���δ����ɼӲ֣������ֽ�=min(����, ʣ��ɱ����)���������źŲ��ټӲ֡�
- ƽ�֣�TRS ����ֹ���Ļ�ģʽ2��ֹ��ê�� = ���̼ۡ�(1-TRS/1000)��TRS=50 ��Լ 5%��
- ETF �����ࣺ�����ա�����ȯ���յ��� short_stop �߼���ʡ��

��Ҫ��Ϊ������� BAR_PERIOD ��ȫһ�£�QMT �С��ز⡹�롸ʵ�̡��붼ʹ��ͬһ���ڡ�����60 ���ӡ���ͼ����Ҫѡ 120 ���ӣ���
      - �ز⣺�ڻز���潫 K ��������Ϊ 60 ���ӣ����·� BAR_PERIOD='60m' һ�£����� handlebar �ƽ�������ָ�꺬�岻���롣
      - ʵ�̣��ڹ��ر����Ե�ͬһƷ��ͼ���ϣ���������Ϊ 60 ���ӣ����� 120 ���ӣ�barpos Լÿ 2 Сʱ�ű�һ�Σ��ź�/�µ�Ƶ�ʻ���زⲻһ�¡�
      ָ���� 60m ���ϼ��㣨ÿ��=1 Сʱ�����뽻����ԭ�� 120m �ϳ� K ��ʱ���ϲ���ȫ��ͬ��

�ز��µ�ʹ�á��޼�=���� K ���̼ۡ���������ּ۳ɽ�ʱ����ʾ�쳣��
��־��ÿ�� 60m ����һ��״̬���� LOG_EACH_60M_CLOSE������������������� / ƽ������ / �ɽ��ر��������������ӡ sv/lv/HHV ����ϸ��
�ز��ʽ������õ�ǰ����ȫ�ȫ�֣������� ACCOUNT_MONEY/�ɱ�����Լ����������һ����ƽ��ȫ���ֲ֡�
ʵ�̣����밴���ۼ���ɱ���ACCOUNT_MONEY��POSITION_CASH_PCT���ز֣�����ֹ������������������ʼ�ʽ�Ԥ���ڵ�ǰ���µ�������֣��������⺬�ֹ��Ӳ����ڵ�ȫ���ֲ֣����ز��������ܸ����ޡ�
ʵ�̣�handlebar �����ף��� on_timer ÿ 10 ���飬�� 60m K ���̺�ִ��һ�Ρ�
��ʼ�ʽ���ͬʱ�� QMT �ز���������Ϊ 100000���� ACCOUNT_MONEY һ�£���

ʵ���״��㣨�Ѱ����������������
�� MONEY ģʽ�����ù�̨�������ʽ����룬����ֻ�� ACCOUNT_MONEY �������������Ϊ 0 ʱ��������һ�֡�ί��ʧ�ܻ��޵�����
�� ��ʱ���� ContextInfo.barpos ���ܲ��������ƽ������� K �߽���ʱ�䲻�䡢�� last_bar_time ȥ�غ����β����߼���ʵ�������� get_market_data_ex ���һ�� 60m ��������ʱ�����
�� ���ز���ÿ60 ������һ����ʵ��ȴԼÿ 120 ���Ӳų��ź�/�µ�������� _bar_end_time_str ���� barpos ���ˣ�����ǰ����������ͼ�����������ڣ�ѡ���� 120 ���ӡ���barpos ����ͼ�����ƽ����� BAR_PERIOD=60m ��һ�¡���Ѹò��԰󶨵���ͼ���ڸ�Ϊ��60 ���ӡ�������֤ 159949 �� 60m ��������������־�����һ���ԡ�barpos ���ˡ����档

ͨ����ͬԴ����ϵͳ����159949_K012_60m_ͨ����.txt������ȱʡ���� K012Params һ�£���

v1 �Ķ���2026-05-03�����ֲ�/��־��Ϊ OSS HTTP API ��д���������� QMT �����ļ� IO ���ơ�
��ѡ·��������`OSS_HTTP_PROXY_ENABLED=True` ʱ�߱��� oss_proxy��������������ֱ�� OSS �� False��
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

# ===========����==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\ѸͶQMTʵ�̽��׶�\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = '159949K012120m'
ORDER_TIMEOUT = 10

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]

# ======== OSS ״̬�־û���HTTP API + V1 ǩ�������� QMT ɳ�䣩========
OSS_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
# ·��������True ʱ HTTP �������� oss_proxy��V1 ǩ��������ʵ bucket/object_key
OSS_HTTP_PROXY_ENABLED = True
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'
OSS_OBJECT_PREFIX = '159949vwap60min/'

# K012 �ɵ�������Ĭ�� 5,3,10,50���� 159949_K012_60m_ͨ����.txt �в���һ�£���������ֵ���ɣ�
class K012Params(object):
    SIGNAL_LENGTH = 10    # �� VWAP ����
    N_LONG = 2             # �� VWAP ���� = SIGNAL_LENGTH * N_LONG
    RANGE_LENGTH = 8      # HHV ͻ���������
    TRS_BASE_POINTS =40   # ǧ�ֱȣ�50 ��Լ 5% ����ֹ��ê

# QMT �ز���ʵ����ͼ���ѡ��60 ���ӡ����뱾����һ�£����� 120 ������ͼ�ܱ����ԣ�����ʵ������زⲻͬ����
BAR_PERIOD = '60m'

# �ɽ���������/������ ETF ��Ϊ���֡�
DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

POSITION_CASH_PCT = 1.0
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

# ��־�д��˰汾�ţ�120m �ű� + 60m ���ݣ�
SCRIPT_VERSION = 'K012-120mfile-60data-v2'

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
gvar.canceling_order_id_list = []
gvar.last_bar_time = None
gvar.data_warned = False
gvar.ohlcv_fetch_diag = False
gvar.bar_time_warned = False
gvar._k012_warned_barpos_ts = False
gvar.long_stop_trs = None
gvar.last_order_reason = ''  # ʵ�̳ɽ��ر���
gvar.oss_key_position = None
gvar.oss_key_tradelog = None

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


# ======== OSS HTTP API ���ߺ��� ========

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
    base = (OSS_HTTP_PROXY_URL if OSS_HTTP_PROXY_ENABLED else OSS_ENDPOINT).rstrip('/')
    return base + '/' + _quote(object_key, safe='/') if object_key else base + '/'


def _oss_read_utf8_body(key):
    try:
        hdrs = _oss_sign_v1('GET', key)
        r = requests.get(_oss_url(key), headers=hdrs, timeout=15)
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
    hdrs = _oss_sign_v1('PUT', key, content_type=content_type)
    r = requests.put(_oss_url(key), headers=hdrs, data=body, timeout=30)
    if r.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d' % (key, r.status_code))
    return True


def _oss_append_tradelog_line(fragment):
    key = OSS_OBJECT_PREFIX + 'tradelog.txt'
    old = _oss_read_utf8_body(key)
    if isinstance(fragment, bytes):
        fragment = fragment.decode('utf-8', errors='replace')
    new_line = '[%s] %s\n' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), fragment)
    _oss_put_utf8_body(key, old + new_line, 'text/plain')


def _init_oss_for_strategy():
    gvar.oss_key_position = OSS_OBJECT_PREFIX + 'position.json'
    gvar.oss_key_tradelog = OSS_OBJECT_PREFIX + 'tradelog.txt'
    print('[OSS] ״̬��д������ prefix=%s' % OSS_OBJECT_PREFIX)


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.long_stop_trs = None
    gvar.ohlcv_fetch_diag = False
    gvar.bar_time_warned = False
    gvar._k012_warned_barpos_ts = False

    if gvar.is_backtest:
        log_info(
            '[%s] �ز� 159949 K012(�ű�120m��/����60m) �ʽ�=%s ģʽ=%s HHV����=%s �ݲ�=%.4f TRSǧ��=%d BAR_PERIOD=%s �ز��޼�=���̼�'
            % (
                SCRIPT_VERSION,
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
        log_info('ʵ�� K012(120m�ű�/60m����) ������')
        log_info(
            '[%s] ��ȷ�ϣ����б����Ե�ͼ������Ϊ��60 ���ӡ����� BAR_PERIOD=%s һ�£�'
            '���� 120 ������ͼ���ź�Լÿ 2 Сʱ���ƽ�����ز�60m ��һ�¡�'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 1
        _init_oss_for_strategy()
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_k012_120m', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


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
    ��������ӿ�������ʱ�Ż��� barpos����ʱ barpos �桸������ͼ���ڡ��ƽ�����ͼ��ѡ 120m�����ΪԼÿ 2 Сʱ�ű�һ�Ρ�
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
                '���˴���ͼ������ 120 ���ӣ��źŻ�Լÿ 2 Сʱ���ƽ�һ�Σ���ز� 60m ��һ�£�'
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


def on_timer_k012_120m(ContextInfo):
    if gvar.is_backtest:
        return
    _run_once_k012(ContextInfo)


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


def _live_max_sell_shares_for_initial_cap(px):
    '''
    ʵ�̣��� _try_buy ͬһ�ʽ�ھ��µġ�����Ԥ�㡹�ڵ�ǰ������Ӧ�������ֹɣ�
    ���ڽض����������ز�����ã������ǰ����ȫ�� pos_vol����
    '''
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
    '''���Լ��ˣ��ۼ�����ɱ���Ԫ����������ӯ���ɳɽ��ر�������'''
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
    low_px = float(df['low'].iloc[-1])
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
        if low_px <= gvar.long_stop_trs:
            gvar.last_order_reason = '����ֹ��'
            if gvar.is_backtest:
                sell_vol = pos_vol
            else:
                cap = _live_max_sell_shares_for_initial_cap(close_px)
                if cap < 100:
                    log_info('[%s] ����ֹ�𣺳�ʼ�ʽ��Ӧ��������һ�֣���������' % SCRIPT_VERSION)
                    sell_vol = 0
                else:
                    sell_vol = min(pos_vol, cap)
                    sell_vol = int(sell_vol / 100) * 100
                    if sell_vol < 100:
                        log_info('[%s] ����ֹ�𣺿���ȡ������һ�֣�����' % SCRIPT_VERSION)
                        sell_vol = 0
                    elif sell_vol < pos_vol:
                        log_info(
                            '[%s] ����ֹ��ʵ�̰���ʼ�ʽ��������� %d �ɣ���ǰ�ֲ� %d��'
                            % (SCRIPT_VERSION, sell_vol, pos_vol)
                        )
            if sell_vol >= 100:
                _sell_all(ContextInfo, sell_vol, gvar.last_order_reason, close_px)
                gvar.long_stop_trs = None
                pos_vol = 0

    pos_vol = _position_volume()
    if pos_vol <= 0:
        gvar.long_stop_trs = None

    if long_cond:
        open_reason = _k012_open_reason_short(gc, trend_ok, breakout_ok)
        if pos_vol > 0:
            log_info('%s ����(�Ӳ�) %s' % (dt_str, open_reason))
        else:
            log_info('%s ���� %s' % (dt_str, open_reason))
        gvar.last_order_reason = open_reason
        _try_buy(ContextInfo, close_px)
        if _position_volume() > 0:
            na = trs_stop_long_anchor(close_px)
            if gvar.long_stop_trs is None:
                gvar.long_stop_trs = na
            else:
                gvar.long_stop_trs = max(gvar.long_stop_trs, na)
        else:
            log_info('[%s] ����δ�ɽ���ֲ���Ϊ0' % SCRIPT_VERSION)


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
        log_info('[%s] �����������۸���Ч' % SCRIPT_VERSION)
        return
    if px_f <= 0:
        log_info('[%s] �����������۸���Ч' % SCRIPT_VERSION)
        return

    if gvar.is_backtest:
        # �ز⣺ȫ���򣬲�����ʼ�ʽ�/�ۼƳɱ����޽ض�
        cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
    else:
        cap_total = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
        used_cost = _get_strategy_buy_cost()
        if cap_total > 0 and used_cost >= cap_total - 0.01:
            log_info('[%s] �����������Ѵ�ɱ�����' % SCRIPT_VERSION)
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
        log_info('[%s] ���������������ʽ���' % SCRIPT_VERSION)
        return
    volume = int(cash / px_f / 100) * 100
    if volume < 100:
        log_info('[%s] ��������������һ�ֻ��Ѵ�ɱ�����' % SCRIPT_VERSION)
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
    if (not gvar.is_backtest) and OSS_STATE_ENABLED and (gvar.oss_key_tradelog is not None):
        try:
            _oss_append_tradelog_line(str(message))
        except Exception as e:
            print('OSSд��־ʧ��: %s' % e)


def init_strategy_files():
    if gvar.is_backtest:
        return
    # OSS ģʽ�����豾���ļ�������ӡȷ��
    log_info('[OSS] init_strategy_files: ʹ�� OSS ��д�����������ļ���ʼ��')


def load_strategy_position():
    if gvar.is_backtest:
        gvar.strategy_position = {}
        return
    if OSS_STATE_ENABLED and gvar.oss_key_position:
        try:
            raw = _oss_read_utf8_body(gvar.oss_key_position)
            if raw and raw.strip():
                gvar.strategy_position = json.loads(raw)
                for _k, v in list((gvar.strategy_position or {}).items()):
                    if isinstance(v, dict) and 'buy_cost' not in v:
                        v['buy_cost'] = 0.0
                log_info('[OSS] �ֲ��Ѽ���: %s' % str(gvar.strategy_position))
            else:
                gvar.strategy_position = {}
                log_info('[OSS] �ֲ��ļ�Ϊ�գ���ʼ��Ϊ��')
        except Exception as e:
            gvar.strategy_position = {}
            log_info('[OSS] ���سֲ�ʧ��: %s' % e)
    else:
        gvar.strategy_position = {}


def save_strategy_position():
    if gvar.is_backtest:
        return
    if OSS_STATE_ENABLED and gvar.oss_key_position:
        try:
            _oss_put_utf8_body(
                gvar.oss_key_position,
                json.dumps(gvar.strategy_position, ensure_ascii=False),
                'application/json'
            )
        except Exception as e:
            log_info('[OSS] ����ֲ�ʧ��: %s' % e)


def verify_and_update_position():
    if gvar.is_backtest:
        return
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
                    pd = ContextInfo.get_full_tick([SYMBOL])
                    lp = float(pd[SYMBOL]['lastPrice']) if pd and SYMBOL in pd else 0.0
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
            log_info('[%s] �ɽ��ر� �������Ч���԰���������' % SCRIPT_VERSION)
        update_strategy_position(code, d, vol, px)
        rs = (getattr(gvar, 'last_order_reason', '') or '').strip() or ('��' if d == 'BUY' else '��')
        side = '����' if d == 'BUY' else '����'
        log_info('�ɽ��ر� %s %d�� @%.3f | %s' % (side, vol, px, rs))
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
