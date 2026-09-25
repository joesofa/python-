#encoding:gbk
'''
���ԣ�ETFЧ�ʶ����ֶ�����V2���ز�ʵ��һ��棩
�����ߣ����ںš�������Ҳ��
΢��WeChat��quantman01
������ʾ���г��з��գ�Ͷ���������
���в���˼·�Ͳ���Դ������ο���ѧϰ��������Ͷ�ʽ��飬
���Իز��������ʷ���棬������δ�����档

��ֹ�𡿸���ֹ�� STRATEGY_TRS_STOP_PCT / TRS_STOP_PCT_BY_CODE��Ĭ�� 5%������ TRS_STOP_BAR_PERIOD��5m�����̼����� trs_stop ê�㣻**������ TRS_STOP_CONSECUTIVE_CLOSE_BARS��Ĭ�� 2���� 5m K �����̼۾� �� trs_stop ������**������ low �������������붯���� K �������ʵ��ֹ�����߼�� **5nMinute**��**trs_stop ̧��д OSS �˱� 30nMinute�����¸�ʱ PUT��**��ί��/OSS ˢ����Ϊ 5s/2s��
ʵ�� restart��init ���� OSS ��Գֲ� trs_stop = max(OSS ֵ, �ּۡ�(1-pct))������ÿ 30 ���Ӱ� 5m ����̧�ۣ�**���� trs_stop ���¸�ʱ**д�� position.json��**ʵ��ȡ���� dividend_type=none������Ȩ��**����ɽ���/OSS ֹ���ͬһ�߶ȡ�

��OSS �˱���λ��ʵ������ OSS ʱ���ֲ�/�ֽ��˱��� deal_callback ���ɽ����£��ֶ�����Ԥ��=min(��̨ m_dAvailable, OSS._available_cash+����Ԥ��������)��0.999������ OSS ˢ�¡�д OSS position.json ���δ��ί�н����� deal_callback ��ˢ���ڴ��˱����ֶ�������д position ��д tradelog��PUT �����2.5s������һ���Ƿ� IP��
��ʵ�������ۡ��ֶ�/ֹ��������ָ���ۣ��ּۡ�LIVE_SELL_PRICE_DISCOUNT�������öԷ����żۣ����� ORDER_TIMEOUT_SELL ��δ�ɽ��򳷵��������¼��عҡ�

�������������ֵ��MOMENTUM_CEILING_BY_CODE�������붯����%��������ֵ���ֶ��������Ҹôβ������룻�Ե÷���������ѡȡ��δ��������ֵ���� SELECT_NUM ֻ��

��v9��ʵ�� OSS��OBJECT_PREFIX �� position.json / tradelog.txt���� HTTP + OSS V1 ǩ����HMAC-SHA1�������� oss2��
��v12 OSS�˱���λ���� moss �����棺ȥ���ֹ��ֱ�����ʵ�̲�����̨�ֲ֣������� OSS position.json Ϊ׼�����ϣ���
���뱾�ذ���롿���ײ�������ѡ�ء��ֶ�/�ز�/ʵ���ʽ��߼��� `20260513_v12_ETF�����ֶ�5m���ذ�.py` һ�£�`STRATEGY_NAME` ��ΪȫӢ���Ա��̨��ע�� OSS ǰ׺һ�£����־û��� OSS������ IO ʱ��·�����ԣ���
��v30������ v25�������½��˳�������Ϊ **momentum_delta < -1**���˳���**�� score ����**ѡ�֡������˳����ǵ÷ֵ�1��ѡ�÷ֵ�2������ѡ�÷ֵ�1��**���� delta/momentum ����**����ͨ�ֶ�/�ղ����ͬ v25��
��v35������ v30��ʵ�� **30min** �� 5m ����̧�� trs_stop��**�����¸�ʱ**д OSS position.json��ֹ�����߼���� **5min**��init �� max(OSS, �ּۡ�(1-pct)) ���㡣
'''
import os
import json
import math
import sys
import hmac
import hashlib
import base64
import datetime as _dt

import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta
from sklearn.linear_model import LinearRegression

# ===========��������==================
# �ʽ��˺ţ���д�Լ��Ĺ�Ʊ�ʽ��˺�
ACCOUNT_ID = '162011872'
# �˺����ͣ���Ʊ
ACCOUNT_TYPE = 'STOCK'
# �ܲ�λģʽ�������ö���Ǯ��������ԣ���ѡֵΪMONEY��RATIO
# MONEY-���̶������������˻��ʽ�仯���仯
# RATIO-��ռ�����˻��ı������������˻��ʽ�仯���仯
ACCOUNT_MODE = 'MONEY'
# ���̶���������ܲ�λ��ACCOUNT_MODEΪMONEYʱ��Ч
ACCOUNT_MONEY = 50000 # 15��Ԫ
# ���̶����������ܲ�λ��ACCOUNT_MODEΪRATIOʱ��Ч
ACCOUNT_RATIO = 1 # ռ�����˻��ʽ��30%����ֵ��0~1.0֮��
# ���Խ��н��׵�ʱ�䣬��ʽΪHH:MM:SS�������ڽ���ʱ�����
STRATEGY_TRADETIME = '09:35:00' # �ֶ��µ�������ʼ
STRATEGY_TRADETIME_END = '09:40:00' # �ֶ��µ����ڽ�����������ʱ�䣨�����������ٷ��ֶ�������
# ������ʱʱ�䣬��λΪ��
ORDER_TIMEOUT = 60  # �򵥵ȣ�����������δ�ɽ��򳷵��ع�
ORDER_TIMEOUT_SELL = 10  # �������۱��ʱ���̳�ʱ�����������¼��ع�
# ʵ������ָ���� = �ּ� �� ��ϵ�������üۣ����⡸�Է����š����ͺ������
LIVE_SELL_PRICE_DISCOUNT = 0.998
LIVE_SELL_PRICE_TICK = 0.001
# �ز��ֶ����룺�����ʽ� = ��ϵ�� �������ɽ���ˢ�º�� m_dAvailable�����ڴ˵������������
BACKTEST_ROTATION_BUY_CASH_FACTOR = 0.999
# �ز⣺�ֶ�����ί�к�ȴ��������ٶ��˻����±�ģ���ʵ�̡������ٵȳɽ���һ�£����̿��� m_dAvailable δ���£�
BACKTEST_POST_SELL_SLEEP_SEC = 0
# �زⰴ��09:40 ���׼ۡ���ϵ�����ٰ���С�۲�����ȡ��������������
BACKTEST_BUY_PRICE_PAD = 1.002
# �ز��������������ټ��������֣�1=��100�ɣ�����һ������ϵ�
BACKTEST_BUY_LOT_TRIM = 2
# �ز⣺�ָ��ñ�ĵ��ֽ��ټ���ô�ࡸԪ���������������Ӷ��/������
BACKTEST_BUY_YUAN_RESERVE = 100.0
# �ز⣺�۸�����ȡ��������С�۲A�� ETF ��Ϊ 0.001��
BACKTEST_BUY_PRICE_TICK = 0.001
# ʵ�̣��ֶ���������ѯ����������ֱ����δ�᡹��ʧ��ʱ��������δ������򵥷ϵ�
LIVE_ROTATION_POST_SELL_MAX_WAIT_SEC = 10.0
LIVE_ROTATION_POST_SELL_POLL_SEC = 0.5
LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC = 0.5
# ʵ�̣��ֶ��������ѯ��������ֱ����δ�᡹��ʧ��ʱ����ˢ OSS position.json
LIVE_ROTATION_POST_BUY_MAX_WAIT_SEC = 30.0
LIVE_ROTATION_POST_BUY_POLL_SEC = 0.5
LIVE_ROTATION_POST_BUY_INITIAL_SLEEP_SEC = 0.3
# ��������ļ��ı��ش洢��·������ BROKER_FORBIDS_FILE_IO=False �� OSS δ����ʱʹ�ã�
_LOCAL_STRATEGY_ROOT = r'D:\ѸͶQMTʵ�̽��׶�_һ��֤ȯ��\userdata\users'
# ȯ�̽�ֹ�����ļ���дʱ��Ϊ True����д��־�ļ�������д�ֲ��ļ����ֲָ�Ϊ�ӹ�̨�ӿ�ʵʱ��ȡ��
BROKER_FORBIDS_FILE_IO = True

# ---------- ������ OSS��position.json / tradelog.txt��v9��----------
# ������ʾ����ԿдԴ����й¶�����ύ�����ֿ⣻й©���� RAM ���ò��ֻ���
# �� HTTP + OSS V1 ǩ����HMAC-SHA1�������� oss2������ QMT ɳ�䣨��ֹ�ļ�IO����
OSS_STRATEGY_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
# �����йܸ�ʽ��https://{bucket}.oss-{region}.aliyuncs.com����Ҫ�� Access Point endpoint��
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
# Ĭ��ֱ�� OSS��HTTPS 443�������� QMT �������� requests ʱ�ٸ�Ϊ True������������ oss_proxy��
OSS_HTTP_PROXY_ENABLED = False
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'  # �� OSS_HTTP_PROXY_ENABLED=True ʱ��Ч���� 127.0.0.1�����þ����� IP
# requests ��д OSS ��ʱ���룩���ɽ��ر��߳��ڲ��˳�����
OSS_HTTP_TIMEOUT_SEC = 12
# ���� OSS PUT ��С������룩��һ�� QMT ��ʱ���������������С��Ƿ� IP��
OSS_PUT_MIN_INTERVAL_SEC = 2.5
# �ֶ���ί�����˽��ȴ� deal_callback ˢ���ڴ��˱����ʱ�䣨�룩
LIVE_ROTATION_POST_DEAL_LEDGER_WAIT_SEC = 5.0
# ����ǰ׺��ĩβ��Ϊ��/������ userdata ��һ��Ŀ¼ͬ�����ڶ���
OSS_OBJECT_PREFIX = 'ETFMomentumRotationStrategyV3/'
# �������ƣ�QMT ί�б�ע��ORDER ���ˡ�deal_callback ǰ׺����������ʷһ���뱣��Ӣ�ģ����»��ߡ��ո�
STRATEGY_NAME = 'ETFMomentumRotationStrategyV3'
# ��ѡ��ETF�б�
CODE_LIST = [
    '159949.SZ',  # ��ҵ��ETF�������ɳ�
    '513100.SH',  # ��ָETF����������
    '518880.SH',   # �ƽ�ETF��������Ʒ
    '159928.SZ',   #����
    '516510.SH',   #�Ƽ���
    '515980.SH',   #�˹�����
    '512710.SH',   #������ͷ
    '515880.SH',   #ͨ��
    '588000.SH',   #�ƴ�50
    '515790.SH',   #���
    '515630.SH',   #֤��
    '159869.SZ',   #��Ϸ
    '159796.SZ',   #���
    '562800.SH',   #ϡ�н���
    '159766.SZ',   #����
    '159851.SZ',   #���ڿƼ�
    '562500.SH',   #������
    '588200.SH',   #�ƴ�оƬ
    '562550.SH',   #����
    '159865.SZ',   #����
    '159622.SZ',   #����ҩ
]
# ������Ч��ϵ�����㳤��
N_DAYS = 20
# �ֲֶ����½��˳���momentum_delta = ��ǰ���� - ǰһ�����ն�����С�ڸ���ֵ������
MOMENTUM_DROP_EXIT_THRESHOLD = -1.0
# v30���ֲֶ����½��˳��� score ����ѡ�֣��� _select_after_momentum_drop_by_score_rank���������� v30 δʹ�ã������� v25 ����������
MOMENTUM_REPLACEMENT_TOP_N = 5
# ��������Ҫ�� momentum_delta > 0
BUY_REQUIRE_MOMENTUM_DELTA_POSITIVE = False
# �г��������ˣ�����300�� N �������ʾ���ֵ������ֵ����Ϊ�𵴣�Ŀ���λ��Ϊ 0
MARKET_FILTER_INDEX = '000300.SH'
MARKET_FILTER_LOOKBACK_DAYS = 5
# �ж��𵴣�|�� N ��������|��%��С�ڱ�ֵ��Ŀ��ղ֣���Ϊ���������� abs(x) < ����ֵ�㲻����
MARKET_FILTER_ABS_RETURN_THRESHOLD = 0.2
# ѡ��ETF��Ŀ
SELECT_NUM = 1
# ����Ķ������ޣ�%�������� > ��ֵ��Ϊ���ȣ��ֶ�����������**����**ѡ���²֣�Ϊ None ��ʾ�ñ�Ĳ�������
# ȱ��ʱ�� MOMENTUM_CEILING
MOMENTUM_CEILING = 16
# ��ETF�ֱ���ֵ������=100*ln(ĩ/��pivot)��������ֻ�ӡ������ܸ�����ֵ���ı���а��÷ִӸߵ���ѡ SELECT_NUM
MOMENTUM_CEILING_BY_CODE = {
    '159622.SZ': 19,
    '159766.SZ': 11,
    '159796.SZ': 29,
    '515980.SH': 38,
    '159851.SZ': 18,
    '159865.SZ': 8,
    '159869.SZ': 18,
    '159928.SZ': 7,
    '159949.SZ': 24,
    '512710.SH': 28,
    '513100.SH': 14,
    '515200.SH': 18,
    '515630.SH': 9,
    '515790.SH': 20,
    '515880.SH': 38,
    '518880.SH': 18,
    '562550.SH': 17,
    '562500.SH': 17,
    '562800.SH': 20,
    '588000.SH': 21,
    '588200.SH': 30,
}
# ���ʸ���ֹ��%�������̼�����ê�㣻������ N �� 5m ���� �� trs_stop �������� None �ر�
STRATEGY_TRS_STOP_PCT = None
# ��Ʒ�ָ���ֹ��%�����߲���Ʒ���ʵ��ſ���δ�г���ʹ�� STRATEGY_TRS_STOP_PCT
TRS_STOP_PCT_BY_CODE = {
    '515790.SH': 5.0,  # ������߲������ſ�ֹ��
    '588200.SH': 5.0,  # �ƴ�оƬ
    '518880.SH': 5.0,  # �ƽ𣬽��ȶ�����ͻ������
}
# ����ֹ��ͳһ�ø����� K ��ȡ close�������� K�����������������ߣ�
TRS_STOP_BAR_PERIOD = '5m'
# �����������������ٸ� TRS_STOP_BAR_PERIOD K �����̼� �� trs_stop��Ĭ�� 2��
TRS_STOP_CONSECUTIVE_CLOSE_BARS = 2
# ʵ�̣�trs_stop ê��̧����д OSS �˱�����ѯ��������ӣ������� trs_stop ���¸�ʱ�� PUT
TRS_STOP_OSS_PERSIST_MINUTES = 30

# ʵ�� init������ʱԤ�� download_history_data�����Ȿ��δ������ص�������/��ʱͣ�ھɽ����ա��÷ֽ���
STARTUP_DOWNLOAD_RECENT_ENABLED = True
STARTUP_DOWNLOAD_LOOKBACK_DAYS = 7
STARTUP_DOWNLOAD_PERIODS = ('1d', '5m', '1m')

# OSS position.json �������޹صı�����������֤ȯ���룩
OSS_POSITION_META_KEYS = ('_available_cash', '_rotation_done_date')

# ===========ȫ�ֱ���==================
# ȫ�ֱ���
class GlobalVariable(object):
    pass
gvar = GlobalVariable()
gvar.stg_start_dt = None  # ���β��Գ�������������ʱ��
gvar.is_backtest = True  # �Ƿ�Ϊ�ز�ģʽ
gvar.strategy_folder = r'D:\ѸͶQMTʵ�̽��׶�_һ��֤ȯ��\userdata\users\ETFЧ�ʶ����ֶ�����V2'  # �� OSS δ��������������IOʱʹ��
gvar.position_file = r'D:\ѸͶQMTʵ�̽��׶�_һ��֤ȯ��\userdata\users\ETFЧ�ʶ����ֶ�����V2\position.json'  # �ֲ��ļ�·��
gvar.tradelog_file = r'D:\ѸͶQMTʵ�̽��׶�_һ��֤ȯ��\userdata\users\ETFЧ�ʶ����ֶ�����V2\tradelog.txt'  # ������־�ļ�·��
gvar.quick_trade = 0 # passorder�����Ŀ����µ�ģʽ��0-��1-��
gvar.strategy_position = {}  # ���Գֲ�
gvar.trs_stop_by_code = {}  # ���� -> ����ֹ��ۣ��������� TRS �߼�һ�£�
gvar.bt_rotation_date = None  # �ز⣺��ִ�й��ֶ����׵Ľ����գ���ֹ����ÿ������һ�Σ�
gvar.live_rotation_date = None  # ʵ�̣������̵����Ƿ���ִ���ֶ�������ʱ���ظ���
gvar.rotation_done_date = None  # OSS/���أ�YYYYMMDD�������ֶ�����ɣ��������ظ��µ���
gvar.bt_handlebar_banner_date = None  # �ز⣺handlebar ���ں���Ѵ�ӡ���Ľ����գ����� 5m ÿ�� K ˢ��
gvar.canceling_order_id_list = []
gvar.strategy_available_cash = float(ACCOUNT_MONEY)  # OSS �˱������ʽ�Ԫ�� # ���ڴ洢��������ɹ���ί�е�ID����ֹ�ظ�����
gvar.momentum_by_code = {}  # ���һ�� calculate_etf_scores ����õ��� ����->����(%)�����ֶ�����ֵ�ж�
gvar.prev_momentum_by_code = {}  # ���һ�μ���õ���ǰһ�����ն��������ֲֶ����½��˳��ж�
gvar.ranked_list = []  # ���һ�ε÷�����
gvar.momentum_ranked_list = []  # ���һ�ΰ� momentum �Ӹߵ�������
gvar.score_df = None  # ���һ�ε÷ֱ�
gvar.market_filter_is_range = False  # ����300�𵴹����Ƿ񴥷�
gvar.market_filter_momentum = None  # ����300�� N �������ʣ�%��
gvar.trs_stop_sold_by_date = {}  # ���� -> �����ѱ�����ֹ�������Ĵ��뼯�ϣ������ֶ��������

# OSS v9���� init_strategy_files ��λ��
gvar.use_oss_for_state = False
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
# ʵ�� init��OSS tradelog �Ȼ����һ����д�룬���� HTTP ����
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []
# һ�� QMT��deal_callback �߳���ֱ�� requests д OSS �������أ��Ƿ� IP/���������ɽ���ֻ��λ���� run_time ���߳�ˢ position.json
gvar._oss_position_deferred = False
gvar._oss_empty_reload_warned = False  # OSS GET Ϊ��ʱ������һ�Σ���ÿ 10 ��ˢ��
gvar._oss_position_last_blob = None  # �ϴγɹ� PUT �� JSON������δ��������д��
gvar._oss_last_put_mono = 0.0  # �ϴ� OSS PUT ����ʱ�ӣ���������
gvar._rotation_ledger_sold = set()  # �����ֶ������Ĵ��루finally �ȳɽ��ر�����д OSS��
gvar._rotation_ledger_bought = set()

# ȯ�̽�ֹ�κα��� userdata ��дʱ������ģ�鶥���Ĭ�ϴ���·����
# ���� init() ���� init_strategy_files �� log_info ����д��ֹ·������ Forbidden FileIO��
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


def _mark_trs_stop_sold(ContextInfo, code):
    d = _context_date_key(ContextInfo)
    if not d:
        return
    if not isinstance(getattr(gvar, 'trs_stop_sold_by_date', None), dict):
        gvar.trs_stop_sold_by_date = {}
    s = gvar.trs_stop_sold_by_date.get(d)
    if not isinstance(s, set):
        s = set(s or [])
    s.add(code)
    gvar.trs_stop_sold_by_date[d] = s


def _trs_stop_sold_codes(date_key):
    d = str(date_key)[:8] if date_key else ''
    s = getattr(gvar, 'trs_stop_sold_by_date', {}).get(d, set())
    return set(s or [])


def _trs_stop_pct_for_code(code):
    pct = TRS_STOP_PCT_BY_CODE.get(code, STRATEGY_TRS_STOP_PCT)
    try:
        return float(pct)
    except (TypeError, ValueError):
        return None


def _trs_stop_bar_dividend_type(ContextInfo):
    '''ֹ�� K �߸�Ȩ��ʵ�̶̹� none����ɽ���/OSS trs_stop ͬ�߶ȣ��ز�������ͼ dividend_type��'''
    if not getattr(gvar, 'is_backtest', True):
        return 'none'
    return getattr(ContextInfo, 'dividend_type', 'none') or 'none'


def _momentum_delta_for_code(code):
    try:
        if getattr(gvar, 'score_df', None) is None:
            return None
        v = gvar.score_df.loc[code, 'momentum_delta']
        f = float(v)
        return f if f == f else None
    except Exception:
        return None


def _score_rank_for_code(code, ranked_list=None):
    rl = ranked_list if ranked_list is not None else (getattr(gvar, 'ranked_list', []) or [])
    try:
        return rl.index(code) + 1
    except ValueError:
        return None


def _rotation_candidate_ok(code, exclude_codes, stop_sold_today):
    if code in exclude_codes or code in stop_sold_today:
        return False
    mom = gvar.momentum_by_code.get(code) if isinstance(gvar.momentum_by_code, dict) else None
    if mom is None:
        return False
    cap = MOMENTUM_CEILING_BY_CODE.get(code, MOMENTUM_CEILING)
    if cap is not None and float(mom) > float(cap):
        return False
    return True


def _select_after_momentum_drop_by_score_rank(momentum_drop_hold_codes, today):
    '''
    v30�������½��˳��� score ����ѡ�֡�
    ���˳��ĳֲ�Ϊ�÷ֵ�1 �� ѡ�÷ֵ�2������ѡ�÷ֵ�1������ delta/momentum ������
    ���ų�����ֹ���������������С��մ����˳��Ĵ��롣
    '''
    ranked_list = getattr(gvar, 'ranked_list', []) or []
    if not ranked_list:
        return [], None, None
    stop_sold_today = _trs_stop_sold_codes(today)
    exclude = set(momentum_drop_hold_codes or [])
    exited_was_first = any(_score_rank_for_code(c, ranked_list) == 1 for c in exclude)
    target_idx = 1 if exited_was_first else 0
    target_rank = 2 if exited_was_first else 1
    if target_idx >= len(ranked_list):
        return [], target_rank, None
    candidate = ranked_list[target_idx]
    if not _rotation_candidate_ok(candidate, exclude, stop_sold_today):
        return [], target_rank, candidate
    return [candidate], target_rank, candidate


def _buy_delta_ok(code):
    if not BUY_REQUIRE_MOMENTUM_DELTA_POSITIVE:
        return True
    d = _momentum_delta_for_code(code)
    return d is not None and d > 0


def _calc_market_filter_momentum(ContextInfo, end_date):
    try:
        lookback = max(1, int(MARKET_FILTER_LOOKBACK_DAYS))
    except (TypeError, ValueError):
        lookback = 5
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['close'],
            stock_code=[MARKET_FILTER_INDEX],
            period='1d',
            end_time=end_date,
            count=lookback + 1,
            dividend_type='none',
            fill_data=False,
            subscribe=False,
        )
        df = data.get(MARKET_FILTER_INDEX) if data else None
        if df is None or len(df) < lookback + 1:
            return None
        close = df['close'].astype(float)
        first = float(close.iloc[0])
        last = float(close.iloc[-1])
        if first <= 0:
            return None
        return 100.0 * (last / first - 1.0)
    except Exception as e:
        log_info(f'[�г�����] ����{MARKET_FILTER_INDEX}��{MARKET_FILTER_LOOKBACK_DAYS}��������ʧ��: {e}')
        return None


def _startup_download_recent_history():
    '''
    ��ʵ�̣�����ʱ���� download_history_data����ȫ CODE_LIST ���г�����ָ������ 1d/5m/1m��
    end Ϊ�ձ�ʾ���ص��ͻ��˵�ǰ���õ��������䡣
    '''
    if getattr(gvar, 'is_backtest', True):
        return
    if not STARTUP_DOWNLOAD_RECENT_ENABLED:
        return
    try:
        n = max(1, int(STARTUP_DOWNLOAD_LOOKBACK_DAYS))
    except (TypeError, ValueError):
        n = 7
    periods = tuple(STARTUP_DOWNLOAD_PERIODS) if STARTUP_DOWNLOAD_PERIODS else ('1d', '5m', '1m')
    try:
        start = (datetime.now().date() - timedelta(days=n)).strftime('%Y%m%d')
    except Exception:
        start = datetime.now().strftime('%Y%m%d')
    codes = list(CODE_LIST)
    ix = MARKET_FILTER_INDEX.strip() if isinstance(MARKET_FILTER_INDEX, str) else ''
    if ix and ix not in codes:
        codes.append(ix)
    total = len(codes) * len(periods)
    ok = 0
    failed = []

    log_info('[����Ԥ����] ������Լ %d ������ periods=%s codes=%d tasks=%d start=%s end=latest'
             % (n, ','.join(periods), len(codes), total, start))

    for code in codes:
        for period in periods:
            try:
                download_history_data(code, period, start, '')
                ok += 1
            except Exception as e:
                failed.append((code, period, str(e)))

    log_info('[����Ԥ����] ��ɣ��ɹ� %d / %d' % (ok, total))
    if failed:
        for code, period, err in failed[:20]:
            log_info('[����Ԥ����] ʧ�� %s %s : %s' % (code, period, err))
        if len(failed) > 20:
            log_info('[����Ԥ����] �� ���� %d ��ʧ��ʡ��' % (len(failed) - 20))


def init(ContextInfo):
    '''
    ���Գ�ʼ������
    '''
    # �趨�����˺�
    ContextInfo.set_account(ACCOUNT_ID)
    
    # ��¼��������ʱ�䣬��ʱ����ǰ����ֹ���ص���ʱ��ȷ������Ŀ�
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    
    # �ж��Ƿ�Ϊ�ز�ģʽ
    gvar.is_backtest = ContextInfo.do_back_test

    if gvar.is_backtest:
        log_info('Ŀǰ�ǻز�ģʽ')
        gvar.quick_trade = 0
        gvar.bt_rotation_date = None
        gvar.bt_handlebar_banner_date = None
        gvar.live_rotation_date = None
        gvar.rotation_done_date = None
        gvar.prev_momentum_by_code = {}
        gvar.ranked_list = []
        gvar.momentum_ranked_list = []
        gvar.score_df = None
        gvar.market_filter_is_range = False
        gvar.market_filter_momentum = None
        gvar.trs_stop_sold_by_date = {}
    else:
        gvar.quick_trade = 1
        gvar.live_rotation_date = None
        gvar.rotation_done_date = None
        gvar.prev_momentum_by_code = {}
        gvar.ranked_list = []
        gvar.momentum_ranked_list = []
        gvar.score_df = None
        gvar.market_filter_is_range = False
        gvar.market_filter_momentum = None
        gvar.trs_stop_sold_by_date = {}

        _startup_download_recent_history()

        # ���������� log_info����� OSS ��ʼ������ս�ֹ IO �µ�Ĭ�ϴ���·�������� Forbidden FileIO
        init_strategy_files()

        log_info('Ŀǰ��ʵ��ģʽ��OSS �˱���λ��������̨�ֲ֣�')

        load_strategy_position()
        _refresh_trs_stop_after_load(ContextInfo)
        verify_and_update_position()
        # ���ʹ�����ʷ����
        handle_history_orders(ContextInfo)
        
        rotation_run_time = _resolve_live_rotation_run_time()
        monitor_run_time = _resolve_live_monitor_run_time()

        _oss_flush_tradelog_batch()

        # �ֶ���ÿ�ս��� STRATEGY_TRADETIME ~ STRATEGY_TRADETIME_END ������ִ��
        ContextInfo.run_time('execute_rotation_trade', '1nDay', rotation_run_time)
        
        # ί��/OSS ˢ�£�5s/2s��ֹ�����߼�� 5min��trs_stop ̧��д OSS 30min�����¸ߣ�
        ContextInfo.run_time('handle_pending_orders', '5nSecond', monitor_run_time)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', monitor_run_time)
        ContextInfo.run_time('check_trailing_stop_and_sell', '5nMinute', monitor_run_time)
        ContextInfo.run_time('raise_trs_stop_and_persist_oss', '%dnMinute' % int(TRS_STOP_OSS_PERSIST_MINUTES), monitor_run_time)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', monitor_run_time)

        
def handlebar(ContextInfo):
    '''
    K�ߴ�������
    '''
    
    # ʵ��ģʽ�²�ʹ��handlebar����ִ�н���
    if not gvar.is_backtest:
        return
    
    barpos = getattr(ContextInfo, 'barpos', 0)
    timetag = ContextInfo.get_bar_timetag(barpos)
    today = timetag_to_datetime(timetag, '%Y%m%d')
    hhmmss_str = timetag_to_datetime(timetag, '%H%M%S')
    hhmmss = int(hhmmss_str) if hhmmss_str and hhmmss_str.isdigit() else 0
    period = getattr(ContextInfo, 'period', '1d')
    is_daily = _is_daily_period(period)

    if gvar.bt_handlebar_banner_date != today:
        gvar.bt_handlebar_banner_date = today
        log_info(f'------------{today}------------')

    # ֹ���붯���ֶ������ͼ K �����������࣬ȡ���� TRS_STOP_BAR_PERIOD��5m��
    if STRATEGY_TRS_STOP_PCT is not None or TRS_STOP_PCT_BY_CODE:
        if is_daily or _in_a_share_trading_session(hhmmss):
            check_trailing_stop_and_sell(ContextInfo)

    # �ֶ�����ʵ�� 1nDay+STRATEGY_TRADETIME ���룬ÿ������������һ��
    if _should_run_rotation_backtest(today, hhmmss, is_daily):
        execute_rotation_trade(ContextInfo)


def calculate_etf_scores(ContextInfo):
    '''
    �����ѡ������ETF�Ķ����÷�
    '''
    # ��ǰ������
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    # ��һ��������
    previous_date = get_previous_nth_trading_date(ContextInfo, today) 

    # ��ȡETF����ʷ�۸����ݣ���ȡ 1 �죬���ڱȽϵ�ǰ������ǰһ�����ն���
    price_dict = ContextInfo.get_market_data_ex(fields=['open','high','low','close'], stock_code=CODE_LIST, period='1d', end_time=previous_date, 
                                                count=N_DAYS + 1, dividend_type='back', fill_data=False, subscribe=False)
    
    score_df = pd.DataFrame(np.nan, index=CODE_LIST, columns=['score', 'momentum', 'prev_momentum', 'momentum_delta'])

    for code in score_df.index:
        try:
            df = price_dict[code]  
            
            if (df is None) or (df.shape[0] < N_DAYS):
                continue
            
            df = df.copy()
            # �۸�����
            df['pivot'] = (df['open'] + df['high'] + df['low'] + df['close']) / 4.0
            df_curr = df.iloc[-N_DAYS:]
            
            # ������б�ʹ����׻ص�������ֵ���ˣ�
            momentum = 100 * np.log(df_curr['pivot'].iloc[-1] / df_curr['pivot'].iloc[0])
            prev_momentum = np.nan
            if df.shape[0] >= N_DAYS + 1:
                df_prev = df.iloc[-N_DAYS - 1:-1]
                prev_momentum = 100 * np.log(df_prev['pivot'].iloc[-1] / df_prev['pivot'].iloc[0])
            
            # Ч��ϵ��
            direction = abs(np.log(df_curr['pivot'].iloc[-1]) - np.log(df_curr['pivot'].iloc[0]))
            volatility = np.log(df_curr['pivot']).diff().abs().sum()
            efficiency_ratio = direction / volatility if volatility > 0 else np.nan
            
            # ETF�����÷� = ���� x Ч��ϵ��
            score = momentum * efficiency_ratio
            score_df.loc[code, 'score'] = score
            score_df.loc[code, 'momentum'] = momentum
            score_df.loc[code, 'prev_momentum'] = prev_momentum
            score_df.loc[code, 'momentum_delta'] = momentum - prev_momentum if prev_momentum == prev_momentum else np.nan
        except Exception as e:
            log_info(f'[{code}] �÷ּ�����������: {str(e)}')

    # �����Ӵ�С����
    score_df = score_df.dropna(subset=['score']).sort_values(by='score', ascending=False)
    ranked_list = score_df.index.tolist()
    momentum_ranked_list = score_df.sort_values(by='momentum', ascending=False).index.tolist()

    gvar.momentum_by_code = {c: float(score_df.loc[c, 'momentum']) for c in score_df.index}
    gvar.prev_momentum_by_code = {
        c: float(score_df.loc[c, 'prev_momentum'])
        for c in score_df.index
        if score_df.loc[c, 'prev_momentum'] == score_df.loc[c, 'prev_momentum']
    }
    gvar.ranked_list = ranked_list
    gvar.momentum_ranked_list = momentum_ranked_list
    gvar.score_df = score_df

    hs300_mom = _calc_market_filter_momentum(ContextInfo, previous_date)
    gvar.market_filter_momentum = hs300_mom
    gvar.market_filter_is_range = False
    if hs300_mom is not None and abs(float(hs300_mom)) < float(MARKET_FILTER_ABS_RETURN_THRESHOLD):
        gvar.market_filter_is_range = True
        gvar.select_list = []
        log_info(
            f'[�г�����] {MARKET_FILTER_INDEX}��{MARKET_FILTER_LOOKBACK_DAYS}��������={hs300_mom:.2f}% '
            f'< {MARKET_FILTER_ABS_RETURN_THRESHOLD:.2f}%���ж��𵴣�Ŀ���λ��Ϊ0'
        )
        log_info(f'[{today}]�÷�������:\n{score_df}')
        log_info(f'[{today}]ѡ�е�ETF: {gvar.select_list}')
        return

    # ֻ���롸����δ���������������ֵ���� ETF���Ը߷������������У�ֱ������ SELECT_NUM
    select_list = []
    skipped_over_ceiling = []
    stop_sold_today = _trs_stop_sold_codes(today)
    skipped_stop_sold = []
    for code in ranked_list:
        if code in stop_sold_today:
            skipped_stop_sold.append(code)
            continue
        mom = float(score_df.loc[code, 'momentum'])
        cap = MOMENTUM_CEILING_BY_CODE.get(code, MOMENTUM_CEILING)
        if cap is not None and mom > cap:
            skipped_over_ceiling.append((code, mom, cap))
            continue
        select_list.append(code)
        if len(select_list) >= SELECT_NUM:
            break
    if skipped_over_ceiling:
        log_info(
            '[�ֶ�ɸѡ] ����>������в���: '
            + '; '.join(f'{c} ��{mom:.1f}>��{cap}' for c, mom, cap in skipped_over_ceiling)
        )
    if skipped_stop_sold:
        log_info(
            '[�ֶ�ɸѡ] �����Ѹ���ֹ���������������: '
            + ', '.join(skipped_stop_sold)
        )
    gvar.select_list = select_list
    if len(select_list) < SELECT_NUM:
        log_info(
            f'[{today}] δѡ�� {SELECT_NUM} ֻ�����������ѳ��������ֵ�����ݲ��㣩��ʵ��Ŀ��: {gvar.select_list}'
        )

    log_info(f'[{today}]�÷�������:\n{score_df}')
    log_info(f'[{today}]ѡ�е�ETF: {gvar.select_list}')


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


def execute_rotation_trade(ContextInfo):
    '''
    ִ���ֶ����ף�ֹ���� handlebar ÿ K / ʵ�̶�ʱ��������飩
    '''
    if not gvar.is_backtest:
        today, hhmmss = _live_now_yymmdd_hhmmss()
        if not _in_rotation_order_window(hhmmss):
            log_info(
                '[�ֶ�] ��ǰ�����µ����� %s-%s������'
                % (STRATEGY_TRADETIME, STRATEGY_TRADETIME_END)
            )
            return
        if getattr(gvar, 'live_rotation_date', None) == today:
            log_info('[�ֶ�] �����̽�����ִ���ֶ�������')
            return
    reload_strategy_position_from_oss()
    if not gvar.is_backtest:
        done = getattr(gvar, 'rotation_done_date', None)
        if done and str(done)[:8] == today:
            log_info('[�ֶ�] OSS ��¼����(%s)���ֶ����������������ظ��µ���' % today)
            gvar.live_rotation_date = today
            return
    _batch = _oss_live_tradelog_batch_begin()
    try:
        _execute_rotation_trade_core(ContextInfo)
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


def _execute_rotation_trade_core(ContextInfo):
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    
    # �����ѡ������ETF�Ķ����÷ֲ�ѡ��ǰSELECT_NUM��ETF
    calculate_etf_scores(ContextInfo)
    
    # �ֲ֣��ز��� QMT ����˻���ʵ�� OSS ģʽ���� position.json �˱���������̨��
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {
            p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume}
            for p in (position_list or [])
        }
    elif getattr(gvar, 'use_oss_for_state', False):
        position_dict = _ledger_position_dict()
    elif _broker_file_io_blocked():
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {
            p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume}
            for p in (position_list or [])
        }
    else:
        position_dict = _ledger_position_dict()
    hold_list = list(position_dict.keys())

    momentum_drop_hold_codes = set()
    try:
        drop_threshold = float(MOMENTUM_DROP_EXIT_THRESHOLD)
    except (TypeError, ValueError):
        drop_threshold = -1.0
    for code in hold_list:
        if code not in CODE_LIST:
            continue
        mom = gvar.momentum_by_code.get(code) if isinstance(gvar.momentum_by_code, dict) else None
        prev_mom = gvar.prev_momentum_by_code.get(code) if isinstance(gvar.prev_momentum_by_code, dict) else None
        if mom is None or prev_mom is None:
            continue
        try:
            mom_f = float(mom)
            prev_f = float(prev_mom)
        except (TypeError, ValueError):
            continue
        delta_f = mom_f - prev_f
        if delta_f < drop_threshold:
            momentum_drop_hold_codes.add(code)

    if momentum_drop_hold_codes:
        log_info(
            '[�ֲֶ����½��˳�] '
            + '; '.join(
                '%s ��ǰ%.2f ǰ��%.2f delta=%.2f < %.2f'
                % (
                    c,
                    float(gvar.momentum_by_code.get(c)),
                    float(gvar.prev_momentum_by_code.get(c)),
                    float(gvar.momentum_by_code.get(c)) - float(gvar.prev_momentum_by_code.get(c)),
                    drop_threshold,
                )
                for c in sorted(momentum_drop_hold_codes)
            )
        )
        old_select = list(gvar.select_list)
        if getattr(gvar, 'market_filter_is_range', False):
            gvar.select_list = []
            log_info(f'[�ֲֶ����½��˳�] �г��𵴹�����Ч��Ŀ��� {old_select} ����Ϊ�ղ�')
        else:
            new_select, target_rank, candidate = _select_after_momentum_drop_by_score_rank(
                momentum_drop_hold_codes, today
            )
            gvar.select_list = new_select[:SELECT_NUM]
            exited_ranks = [
                (c, _score_rank_for_code(c))
                for c in sorted(momentum_drop_hold_codes)
            ]
            log_info(
                '[�ֲֶ����½��˳�] �˳���ĵ÷�����: '
                + '; '.join(
                    '%s ��%d' % (c, r) if r is not None else '%s δ���' % c
                    for c, r in exited_ranks
                )
            )
            if target_rank is not None:
                if gvar.select_list:
                    log_info(
                        '[�ֲֶ����½��˳�] �� score ��%d ѡ��: %s'
                        % (target_rank, gvar.select_list[0])
                    )
                elif candidate is not None:
                    log_info(
                        '[�ֲֶ����½��˳�] score ��%d (%s) �����򣨳���/ֹ������/���˳�����Ŀ��ղ�'
                        % (target_rank, candidate)
                    )
                else:
                    log_info('[�ֲֶ����½��˳�] �÷ְ��㣬Ŀ��ղ�')
            log_info(f'[�ֲֶ����½��˳�] Ŀ��� {old_select} ����Ϊ {gvar.select_list}')
    elif getattr(gvar, 'market_filter_is_range', False):
        gvar.select_list = []
        log_info('[�г�����] ���ڲ��¿��֣�Ŀ��ֲ�Ϊ��')
    
    log_info(f'��ǰ�ֲ�: {hold_list}')
    log_info(f'Ŀ��ֲ�: {gvar.select_list}')
    
    # ��ȡ�����������ݣ�ֻ���ѡ�أ�ֻ�����Գ��ڵ�ETF��
    if gvar.is_backtest:
        # �ز⣺�ֶ�ê�� STRATEGY_TRADETIME�������ø� 5m K �� open �����ί��
        rot_end = _rotation_backtest_price_end_time(ContextInfo)
        price_dict_bt = ContextInfo.get_market_data_ex(fields=['open', 'close'], stock_code=CODE_LIST, period='5m',
                                                end_time=rot_end, count=1, dividend_type=ContextInfo.dividend_type, fill_data=True, subscribe=True)
        price_dict = price_dict_bt
    else:
        price_dict = ContextInfo.get_full_tick(CODE_LIST)
    
    # ֻ�������Գ��ڡ��Ҳ���Ŀ��ֲ��ڵ�ETF���ǲ��Գسֱֲ�������
    sell_volume = 0
    sell_proceeds_est = 0.0
    sold_codes_for_wait = set()
    for code in hold_list:
        if code not in CODE_LIST:
            log_info(f'[{code}] �ǲ��Գسֲ֣�����')
            continue
        cap = MOMENTUM_CEILING_BY_CODE.get(code, MOMENTUM_CEILING)
        mom = gvar.momentum_by_code.get(code) if isinstance(gvar.momentum_by_code, dict) else None
        overheat = (mom is not None and cap is not None and float(mom) > float(cap))
        momentum_drop = code in momentum_drop_hold_codes
        should_sell = (code not in gvar.select_list) or overheat or momentum_drop
        if not should_sell:
            log_info(f'��������[{code}]')
            continue
        if overheat:
            log_info(f'[{code}] ����{float(mom):.2f} > �������ֵ{cap}���ֶ�����')
        if momentum_drop:
            prev_mom = gvar.prev_momentum_by_code.get(code)
            log_info(
                f'[{code}] �ֲֶ����½� delta={float(mom) - float(prev_mom):.2f} < {float(MOMENTUM_DROP_EXIT_THRESHOLD):.2f}���ֶ�����'
            )
        if code not in price_dict or price_dict[code] is None:
            log_info(f'�������� [{code}]������������')
            continue
        volume = position_dict[code]['volume']
        if gvar.is_backtest:
            price = _backtest_bar_close(price_dict, code)
            if price is None:
                log_info(f'�������� [{code}]����ǰ bar �����̼�')
                continue
        else:
            price = price_dict[code]['lastPrice']

        if volume > 0:
            sell_volume += volume
            try:
                sell_proceeds_est += float(volume) * float(price)
            except (TypeError, ValueError):
                pass
            if momentum_drop:
                tag = ' �ֲֶ����½�'
            elif overheat:
                tag = ' ����ֵ'
            else:
                tag = ' �ֶ�����'
            sell_tag = tag
            if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
                sell_tag = tag + ' position�˱�ȫ��'
            msg = f'���� [{code}] {volume} �ݣ����¼۸�: {price:.3f}{sell_tag}'
            log_info(msg)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            _passorder_sell_live(ContextInfo, code, volume, uoi, ref_price=price)
            if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
                sold_codes_for_wait.add(code)
    
    if sell_volume > 0:
        if gvar.is_backtest:
            sec = float(BACKTEST_POST_SELL_SLEEP_SEC)
            if sell_proceeds_est > 0:
                log_info('�ز��ֶ����������������ϼ�Լ %.2f Ԫ���ȴ� %.1fs �����ÿ����ʽ�ί������' % (sell_proceeds_est, sec))
            else:
                log_info('�ز��ֶ����ȴ� %.1fs �����ÿ����ʽ�ί������' % sec)
            ttime.sleep(sec)
        else:
            _live_wait_after_rotation_sells(sold_codes_for_wait)
    
    # ����Ŀ��ֲֵ�ETF
    buy_list = [code for code in gvar.select_list if code not in hold_list]
    if buy_list and BUY_REQUIRE_MOMENTUM_DELTA_POSITIVE:
        eligible_buy_list = []
        for code in buy_list:
            delta = _momentum_delta_for_code(code)
            if delta is not None and delta <= 0:
                log_info(f'�������� [{code}]��momentum_delta={delta} <= 0������δ��������')
                continue
            if delta is None:
                log_info(
                    f'���� [{code}]��momentum_delta �����ã���Ϊ���߲��� N_DAYS+1����'
                    f'�������µ��������ϸ� delta>0 �뱣֤��ʷ����'
                )
            eligible_buy_list.append(code)
        buy_list = eligible_buy_list
        
    bought_codes_for_wait = set()
    if len(buy_list) > 0:
        # ��ȡ�˻���Ϣ
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        # ȷ������ռ���ʽ����ڷ��ʡ����㡢�������µ���Ӱ�죬���鲻Ҫ100%����
        if gvar.is_backtest:
            try:
                base_avail = float(account.m_dAvailable)
            except (TypeError, ValueError):
                base_avail = 0.0
            log_info('�ز��ֶ������밴����������ʽ� m_dAvailable=%.2f����ϵ�� %.4f��' % (base_avail, BACKTEST_ROTATION_BUY_CASH_FACTOR))
            cash = BACKTEST_ROTATION_BUY_CASH_FACTOR * base_avail
            # ƽ�������ʽ�
            cash_per_code = cash / len(buy_list) 
        else:
            if getattr(gvar, 'use_oss_for_state', False):
                oss_cash, proceeds, broker_avail, ledger_budget, live_budget = _oss_rotation_buy_budget(
                    account, sell_proceeds_est
                )
                cash = 0.999 * max(0.0, live_budget)
                cash_per_code = cash / max(len(buy_list), 1)
                log_info(
                    'OSS�˱��ֶ����룺OSS�ֽ�=%.2f + Ԥ������=%.2f = �˱�Ԥ��%.2f��'
                    '��̨����=%.2f �� ȡ min ���0.999=%.2f��%d ֻÿֻ %.2f'
                    % (
                        oss_cash, proceeds, ledger_budget,
                        broker_avail, cash, len(buy_list), cash_per_code,
                    )
                )
            elif ACCOUNT_MODE.upper() == 'MONEY':
                try:
                    avail = float(getattr(account, 'm_dAvailable', 0) or 0)
                except (TypeError, ValueError):
                    avail = 0.0
                cap_nominal = float(ACCOUNT_MONEY)
                if avail + 1e-6 >= cap_nominal:
                    budget = cap_nominal
                else:
                    budget = max(0.0, avail)
                cash = 0.999 * budget
                cash_per_code = cash / SELECT_NUM
            else:
                cash = 0.999 * account.m_dBalance * min(abs(ACCOUNT_RATIO), 1.0)
                cash_per_code = cash / SELECT_NUM

        for code in buy_list:
            if gvar.is_backtest:
                price = _backtest_rotation_buy_price(price_dict, code)
                if price is None:
                    log_info(f'�������� [{code}]����ǰ bar �޽���ʱ��۸�')
                    continue
            else:
                price = price_dict[code]['lastPrice']
            try:
                px = float(price)
            except (TypeError, ValueError):
                px = 0.0
            if gvar.is_backtest and px > 0:
                tick = float(BACKTEST_BUY_PRICE_TICK) if BACKTEST_BUY_PRICE_TICK > 0 else 0.001
                px_raw = px * float(BACKTEST_BUY_PRICE_PAD)
                px_eff = math.ceil(px_raw / tick - 1e-12) * tick
                cash_for_vol = max(0.0, float(cash_per_code) - float(BACKTEST_BUY_YUAN_RESERVE))
                volume = int(cash_for_vol / px_eff / 100) * 100
                trim = int(BACKTEST_BUY_LOT_TRIM) * 100
                if trim > 0 and volume >= trim + 100:
                    volume -= trim
                while volume >= 100 and (volume * px_eff) > cash_for_vol + 1e-6:
                    volume -= 100
            else:
                volume = int(cash_per_code / px / 100) * 100 if px > 0 else 0
            
            if volume >= 100:
                if gvar.is_backtest and px > 0:
                    pr_buy, px_buy = PRTYPE_FIXED, round(px, 3)
                    way = f'�ز�ָ����{px_buy:.3f}'
                else:
                    pr_buy, px_buy = PRTYPE_OPPOSITEBEST, -1
                    way = '�Է����ż�'
                buy_note = ''
                if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
                    buy_note = ' position._available_cashȫ��'
                msg = f'���� [{code}] {volume} �ݣ����¼۸�: {price:.3f} ί��:{way}{buy_note}'
                log_info(msg)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, 
                         pr_buy, px_buy, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
                if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
                    bought_codes_for_wait.add(code)
                if gvar.is_backtest:
                    try:
                        pct = _trs_stop_pct_for_code(code)
                        if pct > 0 and price and float(price) > 0:
                            gvar.trs_stop_by_code[code] = float(price) * (1.0 - pct / 100.0)
                    except (TypeError, ValueError):
                        pass

        if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False) and bought_codes_for_wait:
            _live_wait_after_rotation_buys(bought_codes_for_wait)

    if not gvar.is_backtest:
        gvar._rotation_ledger_sold = set(sold_codes_for_wait)
        gvar._rotation_ledger_bought = set(bought_codes_for_wait)


def get_previous_nth_trading_date(ContextInfo, date, n=1):
    '''
    ��ȡ����date(����Ϊ�ǽ�����)��ǰ�ĵ�n��������
    n=1����һ�������գ����date����ĩ������һ�������������壻
    n=2����ǰ�ĵ�2�������գ�Ҳ������һ�������յ���һ�������ա�
    �Դ�����...
    '''
    
    if n < 1:
        return date
    
    # ��ȡ�����Ľ���������
    date_list = ContextInfo.get_market_data_ex(fields=['close'], stock_code=['000300.SH'], period='1d', 
                end_time=date, count=n+1, dividend_type='none')['000300.SH'].index.tolist()
    
    # ���date�ǽ�����
    if date == date_list[-1]:
        previous_date = date_list[0]
    else:
        previous_date = date_list[1]
    
    return previous_date
    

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


def _trs_stop_backtest_end_time(ContextInfo):
    '''�ز⣺ȡ 5m K �� end_time���� K ��ͼ�õ��� 15:00 �������һ�� 5m'''
    barpos = getattr(ContextInfo, 'barpos', 0)
    timetag = ContextInfo.get_bar_timetag(barpos)
    period = getattr(ContextInfo, 'period', '1d')
    is_daily = _is_daily_period(period)
    full = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    if full and str(full).isdigit() and len(str(full)) >= 14:
        return str(full)
    d = timetag_to_datetime(timetag, '%Y%m%d')
    if d and str(d).isdigit() and len(str(d)) == 8:
        if is_daily or not full:
            return str(d) + '150000'
    return str(d) if d else ''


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


def _trs_stop_consecutive_close_bars():
	try:
		n = int(TRS_STOP_CONSECUTIVE_CLOSE_BARS)
	except (TypeError, ValueError):
		n = 2
	return max(1, n)


def _trs_stop_consecutive_close_break(closes, stop_px):
	'''��� N �� K �����̼��Ƿ�� �� stop_px��N=TRS_STOP_CONSECUTIVE_CLOSE_BARS����'''
	try:
		threshold = float(stop_px)
	except (TypeError, ValueError):
		return False
	n = _trs_stop_consecutive_close_bars()
	if closes is None or len(closes) < n:
		return False
	for i in range(-n, 0):
		try:
			c = float(closes.iloc[i])
		except (TypeError, ValueError, IndexError):
			return False
		if c > threshold + 1e-9:
			return False
	return True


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


def _trs_stop_holding_candidates(ContextInfo):
	'''��ǰ�ֲ��������ֹ��ĺ�ѡ���루ʵ�� OSS ���˱��������̨����������'''
	if getattr(gvar, 'use_oss_for_state', False) and not gvar.is_backtest:
		position_dict = _ledger_position_dict()
	else:
		position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
		position_dict = {
			p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume}
			for p in (position_list or [])
		}
	return [c for c in position_dict if c in CODE_LIST and position_dict[c]['volume'] > 0]


def _trs_stop_raise_anchor(code, curr_close, pct):
	'''�����̼�̧�� trs_stop ê�㣻�����Ƿ��¸ߡ�'''
	try:
		px = float(curr_close)
		p = float(pct)
	except (TypeError, ValueError):
		return False
	if px <= 0 or p <= 0:
		return False
	new_anchor = px * (1.0 - p / 100.0)
	prev = gvar.trs_stop_by_code.get(code)
	if prev is None:
		gvar.trs_stop_by_code[code] = new_anchor
		return True
	prev_f = float(prev)
	if new_anchor > prev_f + 1e-6:
		gvar.trs_stop_by_code[code] = new_anchor
		return True
	return False


def raise_trs_stop_and_persist_oss(ContextInfo):
	'''
	ʵ�̣�ÿ TRS_STOP_OSS_PERSIST_MINUTES ���Ӱ� 5m ����̧�� trs_stop��
	��������һֻ��� trs_stop ���¸�ʱд�� OSS position.json�����¸��� PUT����
	'''
	if gvar.is_backtest:
		return
	if STRATEGY_TRS_STOP_PCT is None and not TRS_STOP_PCT_BY_CODE:
		return
	if not is_trading_time():
		return
	candidates = _trs_stop_holding_candidates(ContextInfo)
	if not candidates:
		return
	end_time = datetime.now().strftime('%Y%m%d%H%M%S')
	try:
		div_tp = _trs_stop_bar_dividend_type(ContextInfo)
		price_dict = ContextInfo.get_market_data_ex(
			fields=['close'], stock_code=candidates, period=TRS_STOP_BAR_PERIOD,
			end_time=end_time, count=1, dividend_type=div_tp, fill_data=True, subscribe=True)
	except Exception as e:
		log_info('[ֹ��] ̧��ȡ%sKʧ�� end=%s: %s' % (TRS_STOP_BAR_PERIOD, end_time, e))
		return
	if price_dict is None:
		return
	raised = []
	for code in candidates:
		pct = _trs_stop_pct_for_code(code)
		if pct is None or pct <= 0:
			continue
		try:
			df = price_dict.get(code)
			if df is None or getattr(df, 'shape', (0,))[0] < 1:
				continue
			curr_close = float(df['close'].iloc[-1])
		except Exception as e:
			log_info('[ֹ��] ̧��ȡ��ʧ�� %s: %s' % (code, e))
			continue
		prev = gvar.trs_stop_by_code.get(code)
		if not _trs_stop_raise_anchor(code, curr_close, pct):
			continue
		new_stop = gvar.trs_stop_by_code.get(code)
		raised.append((code, prev, new_stop, curr_close, pct))
	if not raised:
		return
	for code, prev, new_stop, curr_close, pct in raised:
		if prev is None:
			log_info(
				'[ֹ��] ̧�� %s: trs_stop=%.4f (close=%.4f, pct=%.1f%%)'
				% (code, float(new_stop), curr_close, pct)
			)
		else:
			log_info(
				'[ֹ��] ̧�� %s: trs_stop %.4f��%.4f (close=%.4f, pct=%.1f%%)'
				% (code, float(prev), float(new_stop), curr_close, pct)
			)
	if getattr(gvar, 'use_oss_for_state', False):
		save_strategy_position()
	elif not _broker_file_io_blocked() and gvar.position_file:
		save_strategy_position()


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


def check_trailing_stop_and_sell(ContextInfo):
	_batch = _oss_live_tradelog_batch_begin()
	try:
		_check_trailing_stop_and_sell_core(ContextInfo)
	finally:
		_oss_live_tradelog_batch_end(_batch)
		flush_deferred_oss_position(ContextInfo)


def _check_trailing_stop_and_sell_core(ContextInfo):
	'''
	����ֹ�������� N �� 5m ���� �� trs_stop ������Ĭ�� N=2����
	ʵ���� 5nMinute ��ʱ��������trs_stop ̧���� raise_trs_stop_and_persist_oss ����������
	�ز����ڼ��ǰ�� 5m ����̧���ڴ�ê�㡣
	'''
	if STRATEGY_TRS_STOP_PCT is None and not TRS_STOP_PCT_BY_CODE:
		return
	if not gvar.is_backtest and not is_trading_time():
		return

	candidates = _trs_stop_holding_candidates(ContextInfo)
	if not candidates:
		return
	position_dict = {}
	if getattr(gvar, 'use_oss_for_state', False) and not gvar.is_backtest:
		position_dict = _ledger_position_dict()
	else:
		position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
		position_dict = {
			p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume}
			for p in (position_list or [])
		}

	n_close = _trs_stop_consecutive_close_bars()
	end_time = ''
	price_dict = None
	try:
		if gvar.is_backtest:
			end_time = _trs_stop_backtest_end_time(ContextInfo)
		else:
			end_time = datetime.now().strftime('%Y%m%d%H%M%S')
		div_tp = _trs_stop_bar_dividend_type(ContextInfo)
		price_dict = ContextInfo.get_market_data_ex(
			fields=['close'], stock_code=candidates, period=TRS_STOP_BAR_PERIOD,
			end_time=end_time, count=n_close, dividend_type=div_tp, fill_data=True, subscribe=True)
	except Exception as e:
		log_info(f'[ֹ��] ȡ{TRS_STOP_BAR_PERIOD}Kʧ�� end={end_time}: {e}')
		price_dict = None
	if price_dict is None:
		return

	for code in list(candidates):
		vol = int((position_dict.get(code) or {}).get('volume', 0) or 0)
		if vol <= 0:
			continue
		pct = _trs_stop_pct_for_code(code)
		if pct is None or pct <= 0:
			continue
		try:
			df = price_dict.get(code)
			if df is None or getattr(df, 'shape', (0,))[0] < n_close:
				continue
			closes = df['close']
			curr_close = float(closes.iloc[-1])
		except Exception as e:
			log_info(f'[ֹ��] ȡ��ʧ�� {code}: {e}')
			continue

		if gvar.is_backtest:
			_trs_stop_raise_anchor(code, curr_close, pct)

		stop_px = gvar.trs_stop_by_code.get(code)
		if stop_px is None:
			continue

		if not _trs_stop_consecutive_close_break(closes, stop_px):
			continue
		close_vals = [float(closes.iloc[i]) for i in range(-n_close, 0)]
		msg = (
			f'[����ֹ�� {pct:.1f}%] ���� [{code}] {vol} �� '
			f'(����{n_close}��5m����{close_vals} �� stop={float(stop_px):.4f})'
		)
		log_info(msg)
		uoi = STRATEGY_NAME + '_ֹ��_' + datetime.now().strftime('%Y%m%d%H%M%S')
		_passorder_sell_live(ContextInfo, code, vol, uoi, ref_price=curr_close)
		_mark_trs_stop_sold(ContextInfo, code)
		_trs_stop_clear(code)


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


