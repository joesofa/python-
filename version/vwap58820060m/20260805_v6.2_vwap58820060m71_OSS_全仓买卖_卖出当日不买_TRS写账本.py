#encoding:gbk
'''
159949 创业板50ETF — 文华 K012 风格（QMT 内仅使用 60 分钟 K 线拉数与计算）

命名说明：旧称「120m 版 / 120mfile」仅表示与同系参数（如 159949_K012_60m_通达信.txt）同源；
在 QMT 中 **不** 拉取、**不** 合成交易所原生 120 分钟 K。全策略只有 BAR_PERIOD='60m'：
get_market_data_ex、回测 handlebar、实盘定时器均以 **一根 K = 1 小时** 推进，指标里的「N根」
均指 **N 根 60m**，不是 N 根 120m。

对标 K012策略.py（标准版）：
- 短/长 VWAP：signal_length=5、长期=5×N=15
- 开仓：默认「短VWAP>长VWAP」+ 收盘突破前 RANGE 根 HHV（含相对容差）；可选 ENTRY_SIGNAL_MODE='cross' 恢复文华严格金叉。
  **仅空仓全仓买入**（单笔委托）；持仓期间不再加仓。
  **买入当日不可卖**（588200 T+1）；**T+1 次日** 起才允许止损平仓（`buy_date` 写入 OSS）。
  **卖出当日不再买进**（止损/换仓卖出后，当日后续 60m 信号不再开仓）。
- 平仓：TRS 跟踪止损（文华模式2：止损锚价 = 收盘价×(1-TRS/1000)，TRS=50 即约 5%）
- ETF 仅做多：不做空、不融券；空单与 short_stop 逻辑已省略

重要：为与代码内 BAR_PERIOD 完全一致，QMT 中「回测」与「实盘」请都使用同一周期——「60 分钟」主图（不要选 120 分钟）。
      - 回测：在回测界面将 K 线周期设为 60 分钟，与下方 BAR_PERIOD='60m' 一致，否则 handlebar 推进节奏与指标含义不对齐。
      - 实盘：在挂载本策略的同一品种图表上，将周期设为 60 分钟；若用 120 分钟，barpos 约每 2 小时才变一次，信号/下单频率会与回测不一致。
      指标在 60m 根上计算（每根=1 小时），与交易所原生 120m 合成 K 在时间上不完全等同。

回测下单使用「限价=当根 K 收盘价」，避免对手价成交时间显示异常。
日志：开仓/平仓/成交仍有简短行；实盘若 LOG_SIGNAL=True，每根 60m 收盘在 QMT 策略终端多一行「开多/短≥长/突破」摘要（非写文件，即 print）。
回测资金：买入用当前可用全额（全仓），不受 ACCOUNT_MONEY/成本上限约束；卖出仍一次性平掉全部持仓。
实盘 OSS：买入预算=min(柜台可用, OSS._available_cash)×POSITION_CASH_PCT；仅空仓全仓买、止损全仓卖；trs_stop 写入 588200.SH 条目持久化 OSS。
实盘：handlebar 不交易，由 on_timer 每 10 秒检查，新 60m K 收盘后执行一次。
**OSS 账本仓位**（OSS_STATE_ENABLED）：实盘不读柜台 POSITION；持仓/_available_cash 以 OSS position.json 为准，由 deal_callback 更新、主线程延迟 PUT（与 ETF OSS 账本版一致）。
**15:00 收盘 K（盘后定价）**：实盘在 15:00~15:30 用迅投 `passorder` **prType=49（盘后定价申报 / PRTP_AFTER_FIX_PRICE）**、price=当日收盘价提交买卖，**不再顺延次日 9:30**。回测仍按当根收盘价限价撮合。
初始资金请同时在 QMT 回测设置里设为 100000（与 ACCOUNT_MONEY 一致）。

实盘易错点（已按下面代码修正）：
① MONEY 模式必须用柜台「可用资金」买入，不能只用 ACCOUNT_MONEY 常数（否则可用为 0 时仍算能买一手、委托失败或无单）。
② 定时器里 ContextInfo.barpos 可能不随行情推进，导致 K 线结束时间不变、被 last_bar_time 去重后整段不跑逻辑；实盘优先用 get_market_data_ex 最后一根 60m 的索引做时间戳。
③ 若回测里每60 分钟跑一根，实盘却约每 120 分钟才出信号/下单：多半是 _bar_end_time_str 走了 barpos 回退，而当前策略所在主图（或运行周期）选成了 120 分钟——barpos 按主图周期推进，与 BAR_PERIOD=60m 不一致。请把该策略绑定的主图周期改为「60 分钟」，并保证 159949 的 60m 行情能拉到；日志会出现一次性「barpos 回退」警告。
④ 禁止文件 IO 且启用 OSS 时，持仓/可卖数量仅以 OSS position.json 账本为准，不与柜台 POSITION 对账（与 ETF OSS 账本版一致）。
⑤ 成交回报线程内禁止 requests 写 OSS（易触发一创「非法 IP」）；position 延迟至主线程 flush；tradelog 缓冲后在定时器末尾一次性写入。
【v4】基于 v3：OSS PUT 间隔 ≥2.5s（`OSS_PUT_MIN_INTERVAL_SEC`）；position 写入成功后 tradelog **延迟至下一轮** `flush_deferred`（≥2s），避免同轮连续 PUT 触发一创非法 IP。
【v6.2】基于 v6.1：**卖出当日不再买进**（同一交易日任意 60m 根均跳过开仓）。
【v6.1】基于 v6：588200 **T+1** — 买入日及 T+1 不可卖，满 2 个交易日才止损卖；`buy_date` 持久化 OSS。
【v6】基于 v4：取消加仓/分批；空仓全仓买、止损全仓卖；trs_stop 改存 `588200.SH.trs_stop`（兼容旧 `_long_stop_trs`）；init max(OSS,60m锚价) 恢复。

通达信同源交易系统见：159949_K012_60m_通达信.txt（参数缺省与类 K012Params 一致）。
'''
import os
import json
import math
import sys
import hmac
import hashlib
import base64
import datetime as _dt
import requests
import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta

# ===========参数==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True

# ======== OSS 状态持久化（HTTP API + V1 签名，兼容 QMT 沙箱）========
OSS_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
PROXY_ENABLED = False
# 一创 QMT 常拦截局域网 IP；同机请用 127.0.0.1 并在本机运行 oss_proxy
PROXY_URL = 'http://127.0.0.1:8899'
OSS_OBJECT_PREFIX = 'vwap58817060m/'
# 两次 OSS PUT 最小间隔（秒）；一创 QMT 短时间多次外网 PUT 易判「非法 IP」
OSS_PUT_MIN_INTERVAL_SEC = 2.5
OSS_HTTP_TIMEOUT_SEC = 12
# OSS position.json 保留键（非证券代码）
OSS_POSITION_META_KEYS = ('_available_cash', '_long_stop_trs')  # _long_stop_trs 仅兼容旧文件读取

STRATEGY_NAME = 'vwap58817060m'
ORDER_TIMEOUT = 60
# False：超时不再撤单重下，避免一笔意图拆成两笔委托
LIVE_ENABLE_ORDER_RETRY = False
# False：仅空仓买入（全仓一笔）
ALLOW_POSITION_ADD_ON = False
# 60m K 结束时刻 ≥ 此值视为日收盘信号；实盘改走盘后定价，不再顺延次日 9:30
DEFER_CLOSE_BAR_END_HMS = 150000
# 盘后固定价格申报窗口（上交所科创板/相关品种盘后定价；用户要求 15:00~15:30）
AFTER_HOURS_FIX_START = time(15, 0)
AFTER_HOURS_FIX_END = time(15, 30)

SYMBOL = '588200.SH'
CODE_LIST = [SYMBOL]

# K012 可调参数（默认 5,3,10,50；与 159949_K012_60m_通达信.txt 中参数一致，改类内数值即可）
class K012Params(object):
    SIGNAL_LENGTH = 9      # 短 VWAP 根数
    N_LONG = 2             # 长 VWAP 根数 = SIGNAL_LENGTH * N_LONG
    RANGE_LENGTH = 6      # HHV 突破区间根数
    TRS_BASE_POINTS = 60   # 千分比，50 即约 5% 跟踪止损锚

# QMT 回测与实盘主图请均选「60 分钟」，与本常量一致（勿用 120 分钟主图跑本策略，否则实盘易与回测不同步）
BAR_PERIOD = '60m'

# 成交量：日线/分钟线 ETF 多为「手」
DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

POSITION_CASH_PCT = 1.0
# T 日买入：T+1 不可卖；T+1：买入当日不可卖，次一交易日起允许止损卖
MIN_TRADING_SESSIONS_AFTER_BUY = 1
# 实盘买入委托价（信号价 = 当根已走完的 60m K 收盘价，用于 VWAP/突破判断与资金试算）：
# 'OPP_BEST'：对手最优（passorder 价填 -1），不是收盘价限价。
# 'LIMIT_REF'：限价 = 信号收盘价 × (1 + LIVE_BUY_LIMIT_PREMIUM)，略抬高便于吃进卖盘；股数按该限价折算，避免超出可用/room。
LIVE_BUY_PRICE_MODE = 'OPP_BEST'
LIVE_BUY_LIMIT_PREMIUM = 0.003
# True：每根 60m K 收盘后在 QMT 策略终端 print 一行信号摘要（仅实盘，回测不设 True 以免刷屏）
LOG_SIGNAL = True

# ---------- 开仓信号（解决「永不金叉、永不突破 HHV」）----------
# 文华严格金叉：上一根 短VWAP<=长VWAP，本根 短>长。横盘或量价接近时 短≈长，金叉极难出现。
# 'cross'     ：严格金叉（原逻辑）
# 'short_above_long'：本根 短VWAP >= 长VWAP（含近似相等；横盘 sv≈lv 仍可满足）
ENTRY_SIGNAL_MODE = 'short_above_long'

# HHV 相对容差：收盘 > HHV_prev * (1-eps)。例 eps=0.002 时 0.980 可高于 0.981*0.998
HHV_BREAKOUT_REL_EPS = 0.002

# 比较短/长 VWAP 时的最小价差（避免 float 相等误判）
VWAP_CMP_EPS = 1e-6

# True：要求收盘突破 HHV_prev（含容差）；False：不看区间突破（仅趋势条件，用于验证下单链路）
USE_HHV_BREAKOUT = True

# 日志版本号（历史文件名含 120m，实际仅 60m 数据与计算）
SCRIPT_VERSION = 'K012-120mfile-60data-v6.2-fullPos-trsOss-t1-sellDayNoBuy'

# ===========全局==========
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
gvar._k012_warned_barpos_ts = False
gvar.long_stop_trs = None
gvar.last_order_reason = ''  # 实盘成交回报用
gvar._hold_block_log_date = None
gvar.last_sell_bar_dt = None
gvar.pending_after_hours = None  # 15:00 收盘信号：待盘后窗口提交的买卖意图
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []
gvar._oss_last_put_mono = 0.0
gvar._oss_tradelog_flush_deferred = False

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
# 指定价（限价）。回测用收盘价限价，可避免「对手价 -1」在报表里成交时间全是 15:00 / 卖出 0:00
PRTYPE_FIXED = 11
# 迅投官方：盘后定价申报 prType=49（PRTP_AFTER_FIX_PRICE / 科创板盘后定价），price 填收盘价
PRTYPE_AFTER_FIX = 49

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


# ======== OSS HTTP API 工具函数 ========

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
        to = float(OSS_HTTP_TIMEOUT_SEC)
        r = requests.get(url, headers=hdrs, timeout=to)
        if r.status_code == 404:
            return ''
        r.raise_for_status()
        return r.content.decode('utf-8', errors='replace')
    except Exception as e:
        print('[OSS-ERR] GET %s -> %s' % (_oss_url(key), e))
        if '404' in str(e):
            return ''
        raise


def _oss_throttle_put():
    '''两次 PUT 之间强制间隔，降低一创 QMT 非法 IP 误判概率。'''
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


def _oss_put_utf8_body(key, text, content_type='application/octet-stream'):
    if isinstance(text, bytes):
        text = text.decode('utf-8', errors='replace')
    body = text.encode('utf-8')
    if 'charset' not in (content_type or ''):
        content_type = (content_type or 'application/octet-stream') + '; charset=utf-8'
    url = _oss_url(key)
    hdrs = _oss_sign_v1('PUT', key, content_type=content_type)
    _oss_throttle_put()
    to = float(OSS_HTTP_TIMEOUT_SEC)
    r = requests.put(url, headers=hdrs, data=body, timeout=to)
    if r.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d' % (key, r.status_code))
    gvar._oss_last_put_mono = ttime.monotonic()
    return True


def _oss_queue_tradelog_line(message):
    '''实盘 OSS：仅缓冲 tradelog，由主线程定时 flush（避免 deal/flush 线程内频繁 HTTP）。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if not getattr(gvar, 'oss_key_tradelog', None):
        return
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    gvar._oss_tradelog_pending.append('[%s] %s\n' % (ts, message))


def _oss_append_tradelog_line(fragment):
    key = gvar.oss_key_tradelog
    prev = ''
    try:
        prev = _oss_read_utf8_body(key)
    except Exception as e:
        print('[OSS] 读取 tradelog 失败，将从空文件追加:', e)
        prev = ''
    _oss_put_utf8_body(key, prev + fragment, 'text/plain; charset=utf-8')


def _oss_live_tradelog_batch_begin():
    '''兼容旧调用；实盘 OSS 改为始终缓冲，不在 begin 时清空 pending。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return False
    gvar.oss_tradelog_batch_active = True
    return True


def _oss_live_tradelog_batch_end(batch_started):
    if batch_started:
        _oss_flush_tradelog_batch()


def _oss_flush_tradelog_batch():
    '''将缓冲 tradelog 一次性写入 OSS（1 次 GET + 1 次 PUT）；失败仅打印，不抛异常。'''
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
        print('[OSS] flush tradelog GET 失败:', e)
        gvar._oss_tradelog_pending[:0] = pending
        return
    try:
        _oss_put_utf8_body(key, prev + ''.join(pending), 'text/plain; charset=utf-8')
    except Exception as e:
        print('[OSS] flush tradelog PUT 失败:', e)
        gvar._oss_tradelog_pending[:0] = pending


def _oss_mark_tradelog_flush_deferred_if_pending():
    if list(getattr(gvar, '_oss_tradelog_pending', None) or []):
        gvar._oss_tradelog_flush_deferred = True


def _oss_try_flush_deferred_tradelog():
    '''position.json 写入后，tradelog 延迟到下一周期 flush，避免同轮连续 PUT 触发非法 IP。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if not getattr(gvar, '_oss_tradelog_flush_deferred', False):
        return
    if getattr(gvar, '_oss_position_deferred', False):
        return
    pending = _live_has_pending_strategy_orders(code_set={SYMBOL})
    if pending is None or pending:
        return
    gvar._oss_tradelog_flush_deferred = False
    _oss_flush_tradelog_batch()


def _live_pending_strategy_order_statuses():
    return (
        ORDER_STATUS['WAIT_REPORTING'],
        ORDER_STATUS['REPORTED'],
        ORDER_STATUS['REPORTED_CANCEL'],
        ORDER_STATUS['PARTSUCC_CANCEL'],
        ORDER_STATUS['PART_SUCC'],
    )


def _live_has_pending_strategy_orders(code_set=None, direction=None):
    '''本策略是否存在未全部成交的委托；异常时返回 None 表示未知。'''
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception as e:
        print('[OSS] 查询委托列表失败: %s' % e)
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
            code = _position_row_code(order)
            if code_filter is not None and code not in code_filter:
                continue
            if want_dir is not None and int(getattr(order, 'm_nOffsetFlag', 0) or 0) != want_dir:
                continue
            if int(getattr(order, 'm_nOrderStatus', -1)) in pending_status:
                return True
        except Exception:
            continue
    return False


def _init_oss_for_strategy():
    import socket
    from urllib.parse import urlparse as _urlparse
    if PROXY_ENABLED:
        proxy_host = '127.0.0.1'
        proxy_port = 8899
        try:
            parsed = _urlparse(PROXY_URL)
            proxy_host = parsed.hostname or '127.0.0.1'
            proxy_port = parsed.port or 8899
        except Exception:
            pass
        if proxy_host not in ('127.0.0.1', 'localhost'):
            print(
                '[OSS-警告] 代理主机为 %s，一创 QMT 常拦截非公网 IP；请改为 127.0.0.1 且在本机启动 oss_proxy。'
                % proxy_host
            )
        try:
            s = socket.socket()
            s.settimeout(5)
            s.connect((proxy_host, proxy_port))
            s.close()
            print('[OSS-诊断] socket连接 %s:%d 成功' % (proxy_host, proxy_port))
        except Exception as e:
            print('[OSS-诊断] socket连接 %s:%d 失败: %s' % (proxy_host, proxy_port, e))
    gvar.oss_key_position = OSS_OBJECT_PREFIX + 'position.json'
    gvar.oss_key_tradelog = OSS_OBJECT_PREFIX + 'tradelog.txt'
    gvar.use_oss_for_state = True
    gvar.strategy_available_cash = float(ACCOUNT_MONEY)
    gvar.oss_tradelog_batch_active = True
    gvar._oss_tradelog_pending = []
    print('[OSS] 状态读写已启用 prefix=%s' % OSS_OBJECT_PREFIX)


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.long_stop_trs = None
    gvar.ohlcv_fetch_diag = False
    gvar.bar_time_warned = False
    gvar._k012_warned_barpos_ts = False
    gvar.pending_after_hours = None
    gvar.pending_deferred = None  # 兼容旧字段，本版不用

    if gvar.is_backtest:
        log_info(
            '[%s] 回测 159949 K012(脚本120m版/数据60m) 资金=%s 模式=%s HHV开关=%s 容差=%.4f TRS千分=%d BAR_PERIOD=%s 回测限价=收盘价'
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
            '[%s]请确认：QMT 回测主图周期已设为「60 分钟」，与 BAR_PERIOD=%s 一致，否则与实盘/指标频率不对齐。'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        gvar.quick_trade = 1
        init_strategy_files()
        log_info('实盘 K012(120m脚本/60m数据) 仅做多')
        log_info(
            '[%s] 请确认：运行本策略的图表周期为「60 分钟」，与 BAR_PERIOD=%s 一致；'
            '若用 120 分钟主图，信号约每 2 小时才推进，与回测60m 不一致。'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        if getattr(gvar, 'use_oss_for_state', False):
            log_info('目前是实盘模式（OSS 账本仓位：不读柜台持仓）')
        elif _broker_file_io_blocked():
            log_info('禁止文件IO且 OSS 未启用：请设置 OSS_STATE_ENABLED=True')
        else:
            log_info('目前是实盘模式（本地 position.json）')
        load_strategy_position()
        verify_and_update_position()
        _restore_trs_stop_on_init(ContextInfo)
        handle_history_orders(ContextInfo)
        _oss_flush_tradelog_batch()
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_k012_120m', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', rt)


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


def _df_add_vol_shares(df):
    out = df.copy()
    mult = float(DAILY_VOL_SHARES_PER_LOT) if str(DAILY_VOL_UNIT).lower() in ('lot', 'hand', '手') else 1.0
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
    """本根 短VWAP >= 长VWAP（允许近似相等，避免 sv==lv 时永远不满足）"""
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
    '''开仓理由一句话（不含具体价位/量）。'''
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


def _death_cross(short_s, long_s):
    if len(short_s) < 2 or len(long_s) < 2:
        return False
    a, b = float(short_s.iloc[-1]), float(long_s.iloc[-1])
    ap, bp = float(short_s.iloc[-2]), float(long_s.iloc[-2])
    if np.isnan(a) or np.isnan(b) or np.isnan(ap) or np.isnan(bp):
        return False
    return (a < b - VWAP_CMP_EPS) and (ap >= bp - VWAP_CMP_EPS)


def trs_stop_long_anchor(close_px):
    """文华模式2：TRS/1000 为跌幅比例，TRS=50 → 5%"""
    return float(close_px) * (1.0 - K012Params.TRS_BASE_POINTS / 1000.0)


def _ledger_trs_stop_value():
    st = _ledger_entry_for_symbol()
    if not st:
        return None
    ts = st.get('trs_stop')
    if ts is None:
        return None
    try:
        return round(float(ts), 4)
    except (TypeError, ValueError):
        return None


def _position_store_key_for_symbol():
    key = _strategy_store_key()
    if key in (gvar.strategy_position or {}):
        return key
    for kk in (gvar.strategy_position or {}):
        if _reserved_position_key(kk):
            continue
        ku = str(kk).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if ku == SYMBOL.upper():
            return kk
    return key


def _clear_long_stop_trs(persist=True):
    gvar.long_stop_trs = None
    if gvar.is_backtest or not persist:
        return
    pk = _position_store_key_for_symbol()
    st = gvar.strategy_position.get(pk)
    if not isinstance(st, dict) or 'trs_stop' not in st:
        return
    st = dict(st)
    del st['trs_stop']
    gvar.strategy_position[pk] = st
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))


def _apply_long_stop_trs(new_val, persist=True, log_raise=False):
    try:
        tv = round(float(new_val), 4)
    except (TypeError, ValueError):
        return False
    if gvar.long_stop_trs is not None and tv <= float(gvar.long_stop_trs):
        return False
    gvar.long_stop_trs = tv
    if gvar.is_backtest or not persist:
        return True
    if _position_volume() <= 0:
        return True
    pk = _position_store_key_for_symbol()
    st = _ledger_entry_for_symbol()
    if not isinstance(st, dict):
        st = {'volume': _position_volume(), 'buy_cost': 0.0}
    else:
        st = dict(st)
    old = st.get('trs_stop')
    try:
        if old is not None and round(float(old), 4) >= tv:
            return False
    except (TypeError, ValueError):
        pass
    st['trs_stop'] = tv
    gvar.strategy_position[pk] = st
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))
    if log_raise and getattr(gvar, 'use_oss_for_state', False):
        log_info('[OSS] trs_stop 抬升至 %.4f' % tv)
    return True


def _raise_long_stop_trs(anchor, persist=True, log_raise=False):
    try:
        a = float(anchor)
    except (TypeError, ValueError):
        return
    if gvar.long_stop_trs is None:
        _apply_long_stop_trs(a, persist=persist, log_raise=log_raise)
    else:
        _apply_long_stop_trs(max(float(gvar.long_stop_trs), a), persist=persist, log_raise=log_raise)


def _restore_trs_stop_on_init(ContextInfo):
    st = _ledger_entry_for_symbol()
    if not st or int(st.get('volume', 0) or 0) <= 0:
        _clear_long_stop_trs(persist=not gvar.is_backtest)
        return
    oss_f = _ledger_trs_stop_value()
    anchor = None
    if not gvar.is_backtest:
        try:
            now_s = datetime.now().strftime('%Y%m%d%H%M%S')
            df = _fetch_ohlcv(ContextInfo, now_s, 'none', 3)
            if df is not None and len(df) >= 1:
                anchor = trs_stop_long_anchor(float(df['close'].iloc[-1]))
        except Exception:
            pass
    if oss_f is not None and anchor is not None:
        restored = max(float(oss_f), float(anchor))
    elif oss_f is not None:
        restored = float(oss_f)
    elif anchor is not None:
        restored = float(anchor)
    else:
        restored = None
    if restored is None:
        gvar.long_stop_trs = None
        return
    gvar.long_stop_trs = round(restored, 4)
    if not gvar.is_backtest:
        pk = _position_store_key_for_symbol()
        st2 = dict(_ledger_entry_for_symbol() or {})
        st2['trs_stop'] = gvar.long_stop_trs
        gvar.strategy_position[pk] = st2
        save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))
        log_info('[OSS] init 恢复 trs_stop=%.4f（OSS=%s 锚价=%s）' % (
            gvar.long_stop_trs,
            '%.4f' % oss_f if oss_f is not None else '-',
            '%.4f' % anchor if anchor is not None else '-',
        ))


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
    回测：当前 barpos 对应 K 线结束时刻。
    实盘：优先用 get_market_data_ex(period=BAR_PERIOD) 最后一根 K 的索引作时间戳。
    仅当行情接口无数据时才回退 barpos：此时 barpos 随「策略主图周期」推进，主图若选 120m会表现为约每 2 小时才变一次。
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
                log_info('实盘 _bar_end_time_str 取行情末根异常，将尝试 barpos: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        out = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
        if (not gvar.is_backtest) and (not getattr(gvar, '_k012_warned_barpos_ts', False)):
            gvar._k012_warned_barpos_ts = True
            log_info(
                '[%s] 实盘：K 线时间戳来自 barpos（行情 get_market_data_ex 未返回末根）。'
                '若此处主图周期是 120 分钟，信号会约每 2 小时才推进一次，与回测 60m 不一致；'
                '请把策略主图改为 60 分钟并确保 %s 的 %s 数据可订阅。'
                % (SCRIPT_VERSION, SYMBOL, BAR_PERIOD)
            )
        return out
    except Exception:
        return None


def _passorder_price_type_px(ref_close_px):
    """
    回测：限价 = 当前 K 线收盘价（3 位小数），与 BAR_PERIOD（本配置 60m）棒结束时刻撮合一致。
    实盘卖出：仍用对手价 -1。实盘买入见 _live_buy_passorder_px。
    """
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _live_buy_passorder_px(signal_close):
    '''
    实盘买入：(prt, prx, px_for_volume)。
    px_for_volume 用于把 cash 换成股数；LIMIT_REF 时与 prx 一致，避免限价高于信号价却按低价算数量导致超限。
    '''
    try:
        sc = float(signal_close)
    except (TypeError, ValueError):
        return PRTYPE_OPPOSITEBEST, -1, 0.0
    if sc <= 0:
        return PRTYPE_OPPOSITEBEST, -1, sc
    mode = str(LIVE_BUY_PRICE_MODE).strip().upper()
    if mode == 'LIMIT_REF':
        prem = max(0.0, float(LIVE_BUY_LIMIT_PREMIUM))
        lim = round(sc * (1.0 + prem), 3)
        if lim <= 0:
            lim = round(sc, 3)
        return PRTYPE_FIXED, lim, lim
    return PRTYPE_OPPOSITEBEST, -1, sc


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
            log_info('get_market_data_ex 有返回但无匹配品种：keys=%s 期望=%s' % (list(data.keys())[:8], SYMBOL))
        return None
    return _sort_df_time_asc(df)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_k012(ContextInfo)


def on_timer_k012_120m(ContextInfo):
    if gvar.is_backtest:
        return
    _batch = _oss_live_tradelog_batch_begin()
    try:
        _try_execute_after_hours_live(ContextInfo)
        _run_once_k012(ContextInfo)
    finally:
        flush_deferred_oss_position(ContextInfo, log_pending_defer=True)
        if not getattr(gvar, '_oss_tradelog_flush_deferred', False):
            _oss_live_tradelog_batch_end(_batch)
        else:
            gvar.oss_tradelog_batch_active = False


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


def _is_after_hours_fix_window(now=None):
    '''盘后固定价格申报窗口：默认 15:00~15:30（含起、不含终）。'''
    t = (now or datetime.now()).time()
    return AFTER_HOURS_FIX_START <= t < AFTER_HOURS_FIX_END


def _queue_after_hours_order(action, reason, signal_bar, close_px, sell_vol=0):
    '''15:00 收盘信号：排队至当日盘后窗口，用 prType=49 按收盘价申报。'''
    gvar.pending_after_hours = {
        'action': str(action),
        'reason': str(reason or '').strip(),
        'signal_bar': str(signal_bar),
        'signal_close': float(close_px),
        'sell_vol': int(sell_vol or 0),
        'executed': False,
    }
    log_info(
        '[%s] %s 信号 K=%s ≥15:00，排队盘后定价(prType=49) 窗口 %s~%s 收盘价=%.3f'
        % (
            SCRIPT_VERSION,
            '买入' if action == 'buy' else '卖出',
            signal_bar,
            AFTER_HOURS_FIX_START.strftime('%H:%M'),
            AFTER_HOURS_FIX_END.strftime('%H:%M'),
            float(close_px),
        )
    )


def _submit_close_bar_order(ContextInfo, action, reason, signal_bar, close_px, sell_vol=0):
    '''
    收盘 K 信号：
    - 回测：当根收盘价限价立即撮合；
    - 实盘：若已在 15:00~15:30 则立刻盘后定价，否则排队等窗口。
    '''
    if gvar.is_backtest:
        gvar.last_order_reason = str(reason or '').strip()
        if action == 'buy':
            _try_buy(ContextInfo, close_px, after_hours_fix=False)
            if _position_volume() > 0:
                _mark_position_buy_date(_trade_date_key_from_dt_str(signal_bar))
                _raise_long_stop_trs(trs_stop_long_anchor(close_px), persist=False)
        elif action == 'sell' and int(sell_vol or 0) >= 100:
            if _sell_min_hold_ok(ContextInfo, signal_bar):
                _sell_all(ContextInfo, int(sell_vol), reason, close_px, after_hours_fix=False)
                _mark_sell_bar(signal_bar)
                _clear_long_stop_trs(persist=False)
        return
    if _is_after_hours_fix_window():
        _execute_after_hours_order(ContextInfo, action, reason, close_px, sell_vol)
    else:
        _queue_after_hours_order(action, reason, signal_bar, close_px, sell_vol)


def _execute_after_hours_order(ContextInfo, action, reason, close_px, sell_vol=0):
    gvar.last_order_reason = str(reason or '').strip()
    try:
        px_f = float(close_px)
    except (TypeError, ValueError):
        px_f = 0.0
    if px_f <= 0:
        log_info('[%s] 盘后定价跳过：收盘价无效' % SCRIPT_VERSION)
        return
    if action == 'buy':
        _try_buy(ContextInfo, px_f, after_hours_fix=True)
        if _position_volume() > 0:
            _mark_position_buy_date(_trade_date_key_from_dt_str(gvar.last_bar_time))
            _raise_long_stop_trs(trs_stop_long_anchor(px_f))
    elif action == 'sell':
        vol = int(sell_vol or 0)
        if vol >= 100 and _sell_min_hold_ok(ContextInfo, gvar.last_bar_time):
            _sell_all(ContextInfo, vol, reason, px_f, after_hours_fix=True)
            _mark_sell_bar(gvar.last_bar_time)
            _clear_long_stop_trs()
    log_info(
        '[%s] 盘后定价已提交 %s @%.3f (prType=%d)'
        % (SCRIPT_VERSION, '买入' if action == 'buy' else '卖出', px_f, PRTYPE_AFTER_FIX)
    )


def _try_execute_after_hours_live(ContextInfo):
    pending = getattr(gvar, 'pending_after_hours', None)
    if not pending or pending.get('executed'):
        return
    now = datetime.now()
    if not _is_after_hours_fix_window(now):
        return
    sig_date, _ = _bar_dt_parts(pending.get('signal_bar', ''))
    if not sig_date or now.strftime('%Y%m%d') != sig_date:
        # 跨日未成交的盘后意图作废，避免次日误下
        if sig_date and now.strftime('%Y%m%d') > sig_date:
            pending['executed'] = True
            log_info('[%s] 盘后定价意图已过期作废 signal=%s' % (SCRIPT_VERSION, pending.get('signal_bar')))
        return
    try:
        px_f = float(pending.get('signal_close') or 0)
    except (TypeError, ValueError):
        px_f = 0.0
    if px_f <= 0:
        return
    _execute_after_hours_order(
        ContextInfo,
        pending.get('action'),
        pending.get('reason'),
        px_f,
        pending.get('sell_vol') or 0,
    )
    pending['executed'] = True


def _broker_file_io_blocked():
    return bool(BROKER_FORBIDS_FILE_IO) and not getattr(gvar, 'use_oss_for_state', False)


def _live_ledger_only():
    '''实盘是否仅以 OSS/内存账本计持仓（不读柜台 POSITION）。'''
    return not gvar.is_backtest and (
        getattr(gvar, 'use_oss_for_state', False) or bool(BROKER_FORBIDS_FILE_IO)
    )


def _norm_exchange(ex):
    '''柜台 m_strExchangeID 可能是 XSHG/XSHE、SSE/SZSE、SH/SZ 等，统一成 SH/SZ。'''
    exu = str(ex).upper().strip()
    if exu in ('XSHE', 'SZ', 'SZSE', 'SZE'):
        return 'SZ'
    if exu in ('XSHG', 'SH', 'SSE', 'SHH'):
        return 'SH'
    return exu.replace('XSHE', 'SZ').replace('XSHG', 'SH')


def _norm_symbol_for_position(code, ex):
    '''与 SYMBOL 比较用，统一交易所后缀。'''
    code = str(code).strip()
    exu = _norm_exchange(ex)
    return ('%s.%s' % (code, exu)).upper()


def _position_row_code(p):
    return _norm_symbol_for_position(
        getattr(p, 'm_strInstrumentID', '') or '',
        getattr(p, 'm_strExchangeID', '') or '',
    )


def _find_position_row():
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        sym_u = SYMBOL.upper()
        for p in position_list or []:
            if _position_row_code(p) == sym_u:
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
        ku = str(kk).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if ku == SYMBOL.upper():
            return vv
    return None


def _trade_date_key_from_dt_str(dt_str):
    if not dt_str:
        return None
    s = str(dt_str).replace('-', '').replace(' ', '').replace(':', '')
    return s[:8] if len(s) >= 8 else None


def _position_buy_date_key():
    st = _ledger_entry_for_symbol()
    if not st:
        return None
    bd = st.get('buy_date')
    return str(bd)[:8] if bd else None


def _mark_position_buy_date(date_key):
    if not date_key:
        return
    key = _strategy_store_key()
    st = _ledger_entry_for_symbol()
    if st is None:
        st = {'volume': 0, 'buy_cost': 0.0}
    else:
        st = dict(st)
    st['buy_date'] = str(date_key)[:8]
    gvar.strategy_position[key] = st
    if not gvar.is_backtest:
        save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))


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
    """买入日之后、当前日及之前（含）之间的交易日个数；买入日不计入。"""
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
    buy_d = _position_buy_date_key()
    if not buy_d:
        return True
    cur = _trade_date_key_from_dt_str(dt_str)
    if not cur:
        cur = datetime.now().strftime('%Y%m%d')
    try:
        need = max(1, int(MIN_TRADING_SESSIONS_AFTER_BUY))
    except (TypeError, ValueError):
        need = 1
    return _trading_sessions_after_buy(ContextInfo, buy_d, cur) >= need


def _mark_sell_bar(dt_str):
    if dt_str:
        gvar.last_sell_bar_dt = str(dt_str)


def _buy_blocked_after_sell_same_day(dt_str):
    '''卖出当日不再开仓（同一交易日任意 60m K 均不买）。'''
    ls = getattr(gvar, 'last_sell_bar_dt', None)
    if not ls or not dt_str:
        return False
    sell_d = _trade_date_key_from_dt_str(ls)
    cur_d = _trade_date_key_from_dt_str(dt_str)
    return bool(sell_d and cur_d and sell_d == cur_d)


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
        ts = pos_info.get('trs_stop')
        if ts is not None:
            try:
                entry['trs_stop'] = round(float(ts), 4)
            except (TypeError, ValueError):
                pass
        bd = pos_info.get('buy_date')
        if bd:
            entry['buy_date'] = str(bd)[:8]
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
    legacy_stop = raw.get('_long_stop_trs')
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
        ts = info.get('trs_stop')
        if ts is None and legacy_stop is not None and entry['volume'] > 0:
            ku = str(code).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            if ku == SYMBOL.upper():
                ts = legacy_stop
        if ts is not None:
            try:
                entry['trs_stop'] = round(float(ts), 4)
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
    _oss_put_utf8_body(gvar.oss_key_position, blob, 'application/json; charset=utf-8')
    gvar._oss_position_last_blob = blob
    return True


def flush_deferred_oss_position(ContextInfo, log_pending_defer=False):
    '''
    主策略定时线程写入延迟的 position.json；不在 deal_callback 内 HTTP。
    尚有未结委托时不写入，避免分批成交中间态落盘；失败仅打印，不中断策略。
    '''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if not getattr(gvar, '_oss_position_deferred', False):
        return
    pending = _live_has_pending_strategy_orders(code_set={SYMBOL})
    if pending is None:
        if log_pending_defer:
            print('[OSS] 委托查询不可用，position.json 继续延迟至下周期')
        return
    if pending:
        if log_pending_defer:
            print('[OSS] 尚有未结委托，position.json 待全部成交后再写入')
        return
    try:
        to_save = _collect_strategy_position_dict()
        if _oss_put_position_if_changed(to_save):
            gvar._oss_position_deferred = False
            print('[OSS] 已写入 position.json key=%s cash=%.2f pos=%s' % (
                gvar.oss_key_position,
                float(getattr(gvar, 'strategy_available_cash', 0)),
                {k: v for k, v in (gvar.strategy_position or {}).items() if not _reserved_position_key(k)},
            ))
            _oss_mark_tradelog_flush_deferred_if_pending()
        else:
            gvar._oss_position_deferred = False
    except Exception as e:
        print('[OSS] 延迟刷新 position.json 失败（将下周期重试）: %s' % e)
    _oss_try_flush_deferred_tradelog()


def _position_cost_from_api(p):
    '''
    禁止文件 IO 时用于初始化 strategy buy_cost。依次按字段取第一个有效正值。
    含 m_dInstrumentValue（持仓市值）：与柜台口径一致时，市值视为策略仓位资金占用参考。
    '''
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
    实盘：与 _try_buy 同一资金口径下的「名义预算」在当前价最多对应多少整手股，
    用于截断卖出量（回测勿调用，或调用前已用全仓 pos_vol）。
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
            log_info('K012 数据不足 need=%d got=%s BAR_PERIOD=%s code=%s' % (need, got, BAR_PERIOD, CODE_LIST))
            log_info(
                '排障：①回测/主图须选「60分钟」与 BAR_PERIOD=60m 一致。'
                '②在数据管理器中补充 159949 的 60m 历史。③上市日前无数据。④品种代码与 CODE_LIST 一致。'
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

    if LOG_SIGNAL and (not gvar.is_backtest):
        log_info(
            '[%s] %s 60m收盘 开多=%s | 短≥长=%s 突破=%s 收=%.3f'
            % (SCRIPT_VERSION, dt_str, long_cond, trend_ok, breakout_ok, close_px)
        )

    pos_vol = _position_volume()

    if pos_vol > 0:
        _raise_long_stop_trs(trs_stop_long_anchor(close_px), log_raise=True)
        if low_px <= gvar.long_stop_trs:
            gvar.last_order_reason = '跟踪止损'
            if _sell_min_hold_ok(ContextInfo, dt_str):
                sell_vol = int(pos_vol / 100) * 100
                if sell_vol >= 100:
                    if _is_session_close_bar(dt_str):
                        _submit_close_bar_order(
                            ContextInfo, 'sell', gvar.last_order_reason, dt_str, close_px, sell_vol
                        )
                    else:
                        _sell_all(ContextInfo, sell_vol, gvar.last_order_reason, close_px)
                        _mark_sell_bar(dt_str)
                    _clear_long_stop_trs()
                    return
            else:
                cur_d = _trade_date_key_from_dt_str(dt_str) or '-'
                if gvar._hold_block_log_date != cur_d:
                    gvar._hold_block_log_date = cur_d
                    buy_d = _position_buy_date_key() or '-'
                    sess = _trading_sessions_after_buy(ContextInfo, buy_d, cur_d)
                    try:
                        need = max(1, int(MIN_TRADING_SESSIONS_AFTER_BUY))
                    except (TypeError, ValueError):
                        need = 1
                    log_info(
                        '[%s] 跟踪止损暂缓：买入日%s 当前%s 已过%d个交易日(须%d,买入日不可卖)'
                        % (SCRIPT_VERSION, buy_d, cur_d, sess, need)
                    )

    pos_vol = _position_volume()
    if pos_vol <= 0:
        _clear_long_stop_trs()

    if long_cond and pos_vol <= 0:
        if _buy_blocked_after_sell_same_day(dt_str):
            log_info('[%s] %s 卖出当日不买，跳过开仓' % (SCRIPT_VERSION, _trade_date_key_from_dt_str(dt_str) or dt_str[:8]))
        else:
            open_reason = _k012_open_reason_short(gc, trend_ok, breakout_ok)
            log_info('%s 开仓 %s' % (dt_str, open_reason))
            gvar.last_order_reason = open_reason
            if _is_session_close_bar(dt_str):
                _submit_close_bar_order(ContextInfo, 'buy', open_reason, dt_str, close_px)
            else:
                _try_buy(ContextInfo, close_px)
                if _position_volume() > 0:
                    _mark_position_buy_date(_trade_date_key_from_dt_str(dt_str))
                    _raise_long_stop_trs(trs_stop_long_anchor(close_px), log_raise=True)
                else:
                    log_info('[%s] 买入未成交或持仓仍为0（或现金不足一手）' % SCRIPT_VERSION)


def _position_volume():
    if gvar.is_backtest:
        p = _find_position_row()
        if not p:
            return 0
        return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
    if _live_ledger_only():
        st = _ledger_entry_for_symbol()
        return int(st.get('volume', 0) or 0) if st else 0
    st = _ledger_entry_for_symbol()
    if st:
        return int(st.get('volume', 0) or 0)
    p = _find_position_row()
    if not p:
        return 0
    return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)


def _position_market_value(px):
    '''已有仓位市值（元）：OSS/禁止IO 实盘仅按账本股数×价；回测与本地文件模式可回退柜台。'''
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return 0.0
    if px_f <= 0:
        return 0.0
    if _live_ledger_only():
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
        for attr in ('m_dInstrumentValue', 'm_dMarketValue'):
            try:
                mv = float(getattr(p, attr, 0) or 0)
                if mv > 0:
                    return mv
            except (TypeError, ValueError):
                pass
        vol = int(getattr(p, 'm_nVolume', 0) or 0)
        if vol <= 0:
            vol = int(getattr(p, 'm_nCanUseVolume', 0) or 0)
        if vol > 0:
            return float(vol) * px_f
    return 0.0


def _try_buy(ContextInfo, px, after_hours_fix=False):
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
        # 回测：全仓买，不按初始资金/累计成本上限截断
        cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
    elif getattr(gvar, 'use_oss_for_state', False):
        # OSS 账本：空仓全仓买
        oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)))
        cash = 0.999 * min(max(0.0, available), oss_cash) * float(POSITION_CASH_PCT)
        log_info(
            '[%s] 空仓全仓买 预算 OSS=%.2f 柜台=%.2f → cash≈%.2f'
            % (SCRIPT_VERSION, oss_cash, available, cash)
        )
    else:
        cap_total = float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT)
        pos_mv = _position_market_value(px_f)
        if cap_total > 0 and pos_mv >= cap_total - 0.01:
            log_info(
                '[%s] 买入跳过：已达仓位上限（持仓市值≈%.0f 预算=%.0f）'
                % (SCRIPT_VERSION, pos_mv, cap_total)
            )
            return
        room = max(0.0, cap_total - pos_mv) if cap_total > 0 else float('inf')
        if pos_mv <= 0.01 and cap_total > 0:
            room = cap_total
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
    if after_hours_fix and (not gvar.is_backtest):
        # 迅投：prType=49 盘后定价，price=收盘价
        prt, prx, px_for_vol = PRTYPE_AFTER_FIX, round(px_f, 3), round(px_f, 3)
    elif gvar.is_backtest:
        px_for_vol = px_f
        prt, prx = _passorder_price_type_px(px_f)
    else:
        prt, prx, px_for_vol = _live_buy_passorder_px(px_f)
    if px_for_vol <= 0:
        log_info('[%s] 买入跳过：委托计价无效' % SCRIPT_VERSION)
        return
    volume = int(cash / px_for_vol / 100) * 100
    if volume < 100:
        log_info('[%s] 买入跳过：OSS/可用现金不足一手' % SCRIPT_VERSION)
        return
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    if not gvar.is_backtest:
        if after_hours_fix:
            px_note = ' 盘后定价(prType=49) 收盘价=%.3f' % float(prx)
        elif prx and float(prx) > 0:
            px_note = ' 信号价≈%.3f 限价=%.3f' % (px_f, float(prx))
        else:
            px_note = ' 信号价≈%.3f 对手价委托' % px_f
        log_info(
            '[%s] 买入委托 全仓 %d股 预算≈%.0f OSS=%.0f 柜台=%.0f%s'
            % (SCRIPT_VERSION, volume, volume * px_for_vol,
               float(getattr(gvar, 'strategy_available_cash', 0) or 0),
               float(available), px_note)
        )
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


def _sell_all(ContextInfo, volume, reason, ref_close_px=None, after_hours_fix=False):
    if volume < 100:
        return
    gvar.last_order_reason = str(reason or '平仓').strip()
    ts = getattr(gvar, 'last_bar_time', None) or '-'
    log_info('%s 平仓 %s' % (ts, gvar.last_order_reason))
    if after_hours_fix and (not gvar.is_backtest) and ref_close_px is not None:
        try:
            prx = round(float(ref_close_px), 3)
        except (TypeError, ValueError):
            prx = 0.0
        if prx <= 0:
            log_info('[%s] 盘后定价卖出跳过：收盘价无效' % SCRIPT_VERSION)
            return
        prt = PRTYPE_AFTER_FIX
        log_info('[%s] 卖出委托 盘后定价(prType=49) %d股 @%.3f' % (SCRIPT_VERSION, volume, prx))
    else:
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


def reload_strategy_position_from_oss():
    '''实盘交易前从 OSS 刷新账本（与 ETF OSS 账本版一致）；有待写入内存账本时不覆盖。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if getattr(gvar, '_oss_position_deferred', False):
        return
    load_strategy_position(quiet=True)


def log_info(message):
    print(message)
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False) and getattr(gvar, 'oss_key_tradelog', None):
        _oss_queue_tradelog_line(str(message))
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
        try:
            gvar.strategy_folder = None
            gvar.position_file = None
            gvar.tradelog_file = None
            _init_oss_for_strategy()
            oss_mode = '本机代理 %s' % PROXY_URL if PROXY_ENABLED else '直连 %s' % OSS_ENDPOINT
            log_info('[OSS] 实盘状态读写已启用（%s） bucket=%s key_pos=%s key_log=%s' % (
                oss_mode, OSS_BUCKET_NAME, gvar.oss_key_position, gvar.oss_key_tradelog))
            return
        except Exception as e:
            print('[OSS] 初始化失败，回退为非 OSS 逻辑:', e)
            gvar.use_oss_for_state = False
            gvar.oss_key_position = None
            gvar.oss_key_tradelog = None
            gvar.oss_tradelog_batch_active = False
            gvar._oss_tradelog_pending = []
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        log_info('券商禁止文件IO：实盘持仓须以 OSS position.json 为准，请启用 OSS_STATE_ENABLED')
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
                            '[OSS] 刷新时 %s 仍为空，保留内存账本（待主线程写入或检查 OSS PUT/网络）'
                            % gvar.oss_key_position
                        )
                        gvar._oss_empty_reload_warned = True
                    return
                log_info(
                    '[OSS] 云端尚无 position.json，将用 ACCOUNT_MONEY=%.2f 初始化 key=%s'
                    % (float(ACCOUNT_MONEY), gvar.oss_key_position)
                )
                _seed_ledger_cash_from_account_money()
                try:
                    save_strategy_position()
                    log_info('[OSS] 已创建初始 position.json（含 _available_cash）')
                except Exception as e:
                    log_info('[OSS] 创建初始 position.json 失败: %s' % e)
                return
            raw = json.loads(raw_text)
            new_blob = _position_blob_from_oss_raw(raw)
            old_blob = getattr(gvar, '_oss_position_last_blob', None)
            if quiet and old_blob is not None and new_blob == old_blob:
                return
            gvar.strategy_position = {}
            if not isinstance(raw, dict):
                raise ValueError('position.json 根节点须为字典')
            cash_meta = raw.get('_available_cash')
            if cash_meta is not None:
                try:
                    gvar.strategy_available_cash = max(0.0, float(cash_meta))
                except (TypeError, ValueError):
                    gvar.strategy_available_cash = float(ACCOUNT_MONEY)
            else:
                gvar.strategy_available_cash = float(ACCOUNT_MONEY)
                log_info('[OSS] position.json 未含 _available_cash，已按 ACCOUNT_MONEY=%.2f 初始化' % float(ACCOUNT_MONEY))
            legacy_stop = raw.get('_long_stop_trs')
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
                ts = info.get('trs_stop')
                if ts is None and legacy_stop is not None and entry['volume'] > 0:
                    ku = str(code).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
                    if ku == SYMBOL.upper():
                        ts = legacy_stop
                if ts is not None:
                    try:
                        entry['trs_stop'] = round(float(ts), 4)
                    except (TypeError, ValueError):
                        pass
                bd = info.get('buy_date')
                if bd:
                    entry['buy_date'] = str(bd)[:8]
                gvar.strategy_position[code] = entry
            gvar._oss_position_last_blob = new_blob
            if quiet:
                log_info('[OSS] 账本已从 OSS 更新: pos=%s _available_cash=%.2f' % (
                    {k: v for k, v in gvar.strategy_position.items() if not _reserved_position_key(k)},
                    gvar.strategy_available_cash,
                ))
            else:
                log_info('[OSS] 加载策略持仓成功: %s _available_cash=%.2f' % (
                    {k: v for k, v in gvar.strategy_position.items() if not _reserved_position_key(k)},
                    gvar.strategy_available_cash,
                ))
        except Exception as e:
            log_info('[OSS] 加载策略持仓失败: %s' % e)
            gvar.strategy_position = {}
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
            if isinstance(raw, dict):
                for code, info in raw.items():
                    if _reserved_position_key(code):
                        continue
                    if isinstance(info, dict):
                        gvar.strategy_position[code] = info
                    else:
                        gvar.strategy_position[code] = {'volume': int(info or 0), 'buy_cost': 0.0}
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
                print('[OSS] 已写入 position.json key=%s cash=%.2f pos=%s' % (
                    gvar.oss_key_position,
                    float(getattr(gvar, 'strategy_available_cash', 0)),
                    {k: v for k, v in (gvar.strategy_position or {}).items() if not _reserved_position_key(k)},
                ))
                _oss_mark_tradelog_flush_deferred_if_pending()
        except Exception as e:
            print('[OSS] save_strategy_position PUT 失败: %s' % e)
        return
    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        return
    try:
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(gvar.strategy_position, f, ensure_ascii=False)
    except Exception:
        pass


def verify_and_update_position():
    '''
    OSS 账本模式：不与柜台对账，仅以 load_strategy_position 读到的 position.json 为准。
    禁止文件 IO 且未启用 OSS 时无法维护账本。
    '''
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('[OSS] 跳过柜台持仓校验；持仓与 _available_cash 仅以 OSS position.json 为准')
        return
    if _broker_file_io_blocked():
        log_info('禁止文件IO且未启用 OSS：无法维护账本，请启用 OSS_STATE_ENABLED')
        return
    log_info('开始校验策略持仓与实际账户持仓（本地文件模式）...')
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {}
    for p in position_list or []:
        code = _position_row_code(p)
        position_dict[code] = p.m_nVolume
    for code, vol in position_dict.items():
        if code.upper() != SYMBOL.upper() or vol <= 0:
            continue
        key = _strategy_store_key()
        if code not in gvar.strategy_position and key not in gvar.strategy_position:
            for p in position_list or []:
                pc = _position_row_code(p)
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
    if gvar.is_backtest or not is_trading_time() or not LIVE_ENABLE_ORDER_RETRY:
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
    if gvar.is_backtest or not gvar.canceling_order_id_list or not LIVE_ENABLE_ORDER_RETRY:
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
                pos = _position_volume()
                rem = int(min(rem, pos) / 100) * 100
                if rem >= 100:
                    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, PRTYPE_OPPOSITEBEST, -1, rem, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def deal_callback(ContextInfo, dealInfo):
    '''
    成交回报：仅更新内存账本并标记延迟写 OSS；不在本线程发 HTTP（一创易判非法 IP）。
    '''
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
        if d == 'BUY' and px <= 0:
            print('[%s] 成交回报 买入价无效，仍按股数记账' % SCRIPT_VERSION)
        td = getattr(dealInfo, 'm_strTradeDate', None) or datetime.now().strftime('%Y%m%d')
        update_strategy_position(code, d, vol, px, trade_date=td)
        rs = (getattr(gvar, 'last_order_reason', '') or '').strip() or ('买' if d == 'BUY' else '卖')
        side = '买入' if d == 'BUY' else '卖出'
        print('成交回报 %s %d股 @%.3f | %s' % (side, vol, px, rs))
        _oss_queue_tradelog_line('成交回报 %s %d股 @%.3f | %s' % (side, vol, px, rs))
    except Exception as e:
        print('deal_callback处理异常: %s' % e)


def update_strategy_position(code, direction, volume, trade_price=None, trade_date=None):
    s = str(code).strip()
    if '.' in s:
        a, b = s.rsplit('.', 1)
        norm = _norm_symbol_for_position(a, b)
    else:
        norm = str(s).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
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
    if st['volume'] <= 0:
        if 'trs_stop' in st:
            del st['trs_stop']
        del gvar.strategy_position[key]
        gvar.long_stop_trs = None
    else:
        gvar.strategy_position[key] = st
    if getattr(gvar, 'use_oss_for_state', False):
        tp = float(trade_price or 0)
        sold = min(vol, v) if direction.upper() != 'BUY' and v > 0 else vol
        if direction.upper() == 'BUY' and tp > 0:
            gvar.strategy_available_cash = max(0.0, float(gvar.strategy_available_cash) - vol * tp)
        elif direction.upper() != 'BUY' and tp >= 0:
            gvar.strategy_available_cash = float(gvar.strategy_available_cash) + float(sold) * tp
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))
