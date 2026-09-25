#encoding:GBK

'''
策略：XGBoost 159949 创业板ETF — 60分钟K线版（回测+实盘一体）【再预测覆盖版】
版本：v5.4.13（20260918）基于 v5.4.12。实盘卖出补 T+1：OSS 账本写入 buy_date，买入当日即使信号=空仓也不卖；次一自然日（下一交易日）才可卖。回测本来就用 m_nCanUseVolume；v5.4.12 实盘把账本股数当成可卖，所以当天买完下一根空仓信号会卖出。
在 XGBoost159949策略_60m(4.8实盘).py 基础上：本根 K 收盘后先训练并得「下一根」预测；
若原计划执行做空(0) 但当前预测下一根为涨(1)，则改为执行做多(1)（不卖出；空仓则按多信号买入）。
由 XGBoost159949策略.py 日线版另存改编：标签为「下一根60m 收益 > LABEL_MIN_RETURN（覆盖来回成本）」。
标的：159949.SZ；回测请在 QMT 中选择「60分钟」周期与主图一致。
实盘：持仓不读柜台 POSITION，以 OSS position.json 为准；买入预算=min(柜台可用, OSS._available_cash)×POSITION_CASH_PCT×0.999（对齐 159622 v7）；成交由 deal_callback 更新内存账本并延迟 PUT。
回测/实盘仓位：信号空仓时**一次性全仓卖出**；信号做多且当前空仓时**一次性全仓买入**；已有持仓（回测看总股数 m_nVolume，含当日买入未到 T+1）时做多信号不加仓。卖出用可用数量。
实盘时点：按「刚走完那根 K」推算预约时刻（10:30→当日 10:30；11:30→13:00；14:00→14:00；15:00→当日 15:00 盘后定价），再叠加 LIVE_EXEC_DELAY_AFTER_DETECT_MIN。
说明：沪深 60m 第一根为 9:30–10:30 收线，在此之前行情「最后一根」往往仍是昨日 15:00，索引不变则无法靠索引差检测收线。
回测仍在每根 K（含 15:00）收盘的 handlebar 下单。实盘 15:00 信号改在当日 15:00~15:30 用盘后定价通道申报，不再用 LIVE_OVERNIGHT_EXEC_MODE 拖到次日。
故增加 catch-up：索引未变但当前时间已过该根的预约执行时点时，直接按该根训练并预约；索引随后从昨日 15:00 推到今日 10:30 时若已处理过同一根则不再重复训练。
若已过预约时点则当次定时器内仍会立刻下单。
若 BROKER_FORBIDS_FILE_IO=False：策略记录股数写入策略同目录下 JSON，重启后从文件与柜台持仓恢复；同一 JSON 可写入 live_last_trained_completed_bar 避免 catch-up 重复预约。
若 BROKER_FORBIDS_FILE_IO=True：状态走 OSS position.json（含 _available_cash、持仓股数、xgb 辅助字段）；禁止本地 JSON 写入。
【v5.3】实盘禁止在 log_info / 10s 训练定时器内同步写 OSS。tradelog 仅内存缓冲；position 由 deal_callback 置延迟标志，2s 定时器限速 PUT；同一轮写完 position 后 tradelog 延到下一轮 flush。
【v5.4】当日执行过卖出后不再开仓（SELL_DAY_NO_BUY=True）；次一交易日恢复。标记优先 OSS。
【v5.4.1】实盘下单节点改为收线/午盘开盘时刻：10:30、13:00、14:00，不再 +2 分钟。
【v5.4.2】15:00 收盘信号当天盘后定价（prType=49，价格=该根收盘），窗口 15:00~15:30；过期作废，不隔夜。
【v5.4.3】成交后延迟 1 分钟再 PUT OSS 账本（OSS_PUT_AFTER_DEAL_SEC=60）；deal_callback 只更新内存；PUT 间隔未到则跳过。
【v5.4.5】tradelog 按日 AppendObject 只上传新增字节，禁止 GET tradelog；旧 tradelog.txt 不再追加。
【v5.4.6】改为长期追加同一个 tradelog_a.txt，不再每天新建文件。
【v5.4.7】实盘是否卖出只看 OSS 账本持仓；不再扫描柜台当日卖单来恢复 sell_done。买入当日不买仍看账本里的 xgb_sell_done_ymd。
【v5.4.8】实盘只认已收盘 K（忽略未走完的下一根）；OSS 已有 last_trained 时本进程仍补预约，空仓整点也会打训练/执行日志。
【v5.4.9】昨日及更早的 K（含 15:00）不补执行；盘后定价过期只打一条日志并清空 live_exec_at，避免定时器刷屏。
【v5.4.10】重启后 last_trained 跟今日已收盘 60m：OSS 隔夜 15:00 只作历史；10:30 后启动则补训今日 10:30 并写回账本。
【v5.4.12】本根已写入 last_trained（含空仓不买）则重启不重训不补单。14:00 P=0.33 信号=0 已执行后，14:39 不得再训出 P=0.50 去买。
【v5.4.14】08:56 启动不再把昨日 15:00 的 last_trained 清成 None。10:30 前没有今日已收盘 60m；今日补训只在 K 标签不同时进行，昨日记录挡不住。
【v5.4.15】卖出后 T+2 买回：SELL_REBUY_COOLDOWN_SESSIONS=1，卖出清仓日及其后 1 个交易日禁买（K=8 seed 回测 全CAGR +8.1pp/全MDD -10.7pp）；买入当日不卖不变。
【v5.4.13】实盘 T+1：position.json 持仓带 buy_date；买入当日不卖。旧账本无 buy_date 时，本进程若已发买单也拦当日卖。
使用前请安装: pip install xgboost pandas numpy
风险提示：市场有风险，投资需谨慎。策略仅供学习，不构成投资建议。
'''
import os
import json
import math
import sys
import hmac
import hashlib
import base64
import datetime as _dt
import socket
import requests
import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta
from urllib.parse import quote as _quote, urlparse as _urlparse

try:
    import xgboost as xgb
    HAS_XGB = True
except Exception as e:
    HAS_XGB = False
    print(f'未安装 xgboost，请运行: pip install xgboost，错误: {e}')

# =========== 参数设置 ==================
SCRIPT_VERSION = 'XGBoost15994960m-20260924-v5.4.15-sellRebuyT2'
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1
# 回测：全仓买入只留固定金额（元）应付佣金/价差
BUY_CASH_RESERVE_YUAN = 5.0
# 实盘（v7 口径）：买入预算 = min(柜台可用, OSS._available_cash) * POSITION_CASH_PCT * 0.999
POSITION_CASH_PCT = 1.0
# 挂单未完全成交超过该秒数则撤单并重报（过短易误撤；ETF 可酌情调大）
ORDER_TIMEOUT = 60
# 实盘：True=用限价贴近盘口吃单（卖一+tick / 买一-tick）；False=保持对方最优价(14,-1)易排队
LIVE_AGGRESSIVE_LIMIT = True
# 买：卖一价 + EXTRA_TICKS*SIZE；卖：买一价 - 同上；EXTRA=0 则挂在卖一/买一
LIVE_LIMIT_EXTRA_TICKS = 2
LIVE_LIMIT_TICK_SIZE = 0.001
STRATEGY_PATH = r'D:\迅投QMT实盘交易端_一创证券版\python'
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
OSS_OBJECT_PREFIX = 'XGBoost15994960mRepredict/'
STRATEGY_NAME = 'XGBoost15994960mRepredict'
# OSS position.json 保留键（非证券代码）
OSS_POSITION_META_KEYS = ('_available_cash', 'xgb_sell_done_ymd', 'live_last_trained_completed_bar')
OSS_HTTP_TIMEOUT_SEC = 12
OSS_PUT_MIN_INTERVAL_SEC = 3.0
OSS_PUT_AFTER_DEAL_SEC = 60.0  # 成交回报后延迟再写 position.json，避免一创非法 IP

# K 线周期（须与回测主图、数据下载周期一致）
BAR_PERIOD = '60m'

# 实盘：在「按 K 线推算的预约时点」基础上再顺延的分钟数（0=严格用下述槽位）
LIVE_EXEC_DELAY_AFTER_DETECT_MIN = 0
# 实盘：False=不限制卖出时段（全天可卖，仅受预约时点 execute_xgboost_trade 与每日最多卖一次等逻辑约束）；True=仅在 START–END 内允许发卖单
LIVE_SELL_TIME_WINDOW_ENABLED = False
LIVE_SELL_TIME_START = time(10, 30, 0)
LIVE_SELL_TIME_END = time(10, 35, 59)
# 15:00 那根 K 的信号：实盘当天 15:00~15:30 盘后定价（prType=49）；此开关仅保留兼容，不再把 15:00 信号拖到次日
LIVE_OVERNIGHT_EXEC_MODE = 'first60m'
# 60m K 结束时刻 ≥ 此值视为日收盘信号；实盘走盘后定价 prType=49
DEFER_CLOSE_BAR_END_HMS = 150000
# 盘后固定价格申报窗口（沪市 ETF：申报 15:00~15:30，撮合约 15:05~15:30）；迅投 PRTP_AFTER_FIX_PRICE
AFTER_HOURS_FIX_START = time(15, 0)
AFTER_HOURS_FIX_END = time(15, 30)

# 标的
STOCK_CODE = '159949.SZ'

# XGBoost 策略参数（单位为「根 60m K」）
LOOKBACK = 60         # 长窗口收益率回溯根数
TRAIN_MIN_BARS = 50    # 至少多少根有效样本后才训练（特征增多后略提高）
RETURN_THRESHOLD = 0.0 # 兼容旧名；实际标签阈值用 LABEL_MIN_RETURN
# 下一根收益超过该值才标 1（约覆盖 ETF 来回佣金+滑点）；0 则退回「只要涨」
LABEL_MIN_RETURN = 0
LONG_SIGNAL_MIN_PROBA = 0.45
# v5.4：当日执行过卖出后，当日不再买入（回测/实盘一致）
SELL_DAY_NO_BUY = True
# v5.4.15：卖出清仓后，再等 N 个交易日才可买回（0=原 v5.4 仅卖出当日不买；1=T+2 买回）
SELL_REBUY_COOLDOWN_SESSIONS = 1
# 本版固定启用：原计划 0（卖）且本根收盘后 pred_next==1 时执行改为 1（买/不卖）
REPREDICT_OVERRIDE_SELL_WHEN_NEXT_BULL = True
# 回测：True=本根 K 内所有 log_info 合并为一次 print，减少 QMT/终端在「每条 print」前插入的机器时间戳（无法从脚本里关闭客户端前缀）
BACKTEST_LOG_BATCH_PRINT = True
XGB_PARAMS = {
    'max_depth': 4,
    'n_estimators': 60,
    'learning_rate': 0.08,
    'subsample': 0.8,
    'colsample_bytree': 0.8,
    'min_child_weight': 3,
    'random_state': 42,
    'use_label_encoder': False,
    'eval_metric': 'logloss',
}

# =========== 全局变量 ==================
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
gvar.strategy_available_cash = float(ACCOUNT_MONEY)
gvar.use_oss_for_state = False
gvar._oss_position_deferred = False
gvar._oss_position_last_blob = None
gvar._oss_empty_reload_warned = False
gvar._oss_last_put_mono = 0.0
gvar._oss_tradelog_flush_deferred = False
gvar._oss_put_after_deal_mono = 0.0
gvar._oss_tradelog_append_pos = 0
gvar._oss_tradelog_append_ymd = ''
gvar.canceling_order_id_list = []
gvar.model = None
gvar.signal_for_today = None   # 上一根 K 收盘时算出的信号：1 多 / 0 空
gvar.last_executed_bar = None  # 实盘：同一根 K 内定时器去重
gvar.live_strategy_shares = 0   # 兼容日志；实盘持仓以 OSS 账本 strategy_position 为准
# 实盘：K 线推进与延迟下单
gvar.live_data_last_index = None   # 行情最后一根 K 索引（用于检测「刚走完」的那根）
gvar.live_exec_at = None           # 该信号应执行的本地时间 datetime
gvar.live_exec_signal = 0          
# 待执行信号 0/1
gvar.live_exec_fired_id = None     # 已执行过的 (bar+slot) 防重复
gvar.live_exec_from_bar = None     # 产生待执行信号的那根 K 结束时间（日志）
gvar.live_last_trained_completed_bar = None  # 已对哪根「已完成 K」做过训练+预约（防 10:30 索引才推进时重复）
gvar.xgb_sell_done_ymd = None      # 已发出卖出委托的交易日 YYYYMMDD（买入当日不买用；卖出不看柜台）
gvar._live_sell_order_placed = False  # 本进程已按账本发出卖单，防定时器连发；重启后以账本仓位为准
gvar._bt_log_buf = None            # 回测：非 None 时 log_info 只入缓冲，handlebar 末尾一次 print
gvar.last_pred_p_up = -1.0       # 实盘/成交回报：最近一次训练得到的 P(涨)
gvar.last_exec_signal = None     # 实盘/成交回报：最近一次 passorder 使用的执行信号 0/1
gvar._live_sell_window_logged = None  # 实盘：(ymd, 'early'|'late') 卖出时段日志去重
# 实盘：缓冲 OSS tradelog 后追加到同一个 tradelog_a.txt，禁止 GET 历史全文
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []
# 实盘：分笔成交合并为一条 log（秒）
DEAL_LOG_MERGE_IDLE_SEC = 1.0
gvar._deal_log_batch = None

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
ORDER_TYPE_MONEY = 1102
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11
# 迅投官方：盘后定价申报 prType=49（PRTP_AFTER_FIX_PRICE），price 填收盘价
PRTYPE_AFTER_FIX = 49
ORDER_DIRECTION = {'BUY': 48, 'SELL': 49}
ORDER_STATUS = {
    'WAIT_REPORTING': 49, 'REPORTED': 50, 'REPORTED_CANCEL': 51,
    'PARTSUCC_CANCEL': 52, 'PART_CANCELED': 53, 'CANCELED': 54,
    'PART_SUCC': 55, 'SUCCEEDED': 56, 'JUNK': 57
}


# ======== OSS HTTP API 工具函数 ========

def _oss_sign_v1(method, object_key='', content_type='', content_md5='', subresource=''):
    '''生成 OSS V1 签名头（HMAC-SHA1）。subresource 如 append&position=0'''
    date_gmt = _dt.datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')
    resource = '/' + OSS_BUCKET_NAME + '/' + (object_key or '')
    if subresource:
        resource += '?' + subresource
    sts = '\n'.join([method, content_md5, content_type, date_gmt, resource])
    sig = base64.b64encode(hmac.new(OSS_ACCESS_KEY_SECRET.encode('utf-8'),
        sts.encode('utf-8'), hashlib.sha1).digest()).decode('utf-8')
    hdrs = {'Date': date_gmt, 'Authorization': 'OSS ' + OSS_ACCESS_KEY_ID + ':' + sig}
    if content_type:
        hdrs['Content-Type'] = content_type
    return hdrs


def _oss_url(object_key=''):
    '''构建 OSS 对象 URL（路径含 URL 编码）。'''
    if PROXY_ENABLED:
        return PROXY_URL + '/' + _quote(object_key, safe='/') if object_key else PROXY_URL + '/'
    return OSS_ENDPOINT + '/' + _quote(object_key, safe='/') if object_key else OSS_ENDPOINT + '/'


def _oss_read_utf8_body(key):
    '''GET OSS 对象并返回 UTF-8 文本；404 返回空串，其他状态码抛出。
    强制用 UTF-8 解码，避免 requests 自动检测编码导致乱码。'''
    try:
        hdrs = _oss_sign_v1('GET', key)
        r = requests.get(_oss_url(key), headers=hdrs, timeout=float(OSS_HTTP_TIMEOUT_SEC))
        if r.status_code == 404:
            return ''
        r.raise_for_status()
        # 强制 UTF-8 解码，不依赖 requests 的自动编码检测
        return r.content.decode('utf-8', errors='replace')
    except Exception as e:
        if '404' in str(e):
            return ''
        raise


def _oss_put_ready():
    '''距上次 PUT 已满间隔，且已过成交后延迟。未就绪则跳过，避免在定时器里 sleep。'''
    if getattr(gvar, 'is_backtest', False):
        return True
    now = ttime.monotonic()
    after = float(getattr(gvar, '_oss_put_after_deal_mono', 0) or 0)
    if after > 0 and now < after:
        return False
    try:
        min_iv = max(0.0, float(OSS_PUT_MIN_INTERVAL_SEC))
    except (TypeError, ValueError):
        min_iv = 3.0
    if min_iv <= 0:
        return True
    last = float(getattr(gvar, '_oss_last_put_mono', 0) or 0)
    if last <= 0:
        return True
    return (now - last) >= min_iv


def _oss_put_utf8_body(key, text, content_type='application/octet-stream'):
    '''PUT 文本到 OSS 对象；非 200/204 抛出。调用方须先 _oss_put_ready()。'''
    if isinstance(text, bytes):
        text = text.decode('utf-8', errors='replace')
    body = text.encode('utf-8')
    if 'charset' not in (content_type or ''):
        content_type = (content_type or 'application/octet-stream') + '; charset=utf-8'
    hdrs = _oss_sign_v1('PUT', key, content_type=content_type)
    r = requests.put(_oss_url(key), headers=hdrs, data=body, timeout=float(OSS_HTTP_TIMEOUT_SEC))
    if r.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d' % (key, r.status_code))
    gvar._oss_last_put_mono = ttime.monotonic()
    return True


def _oss_append_tradelog_line(fragment):
    '''兼容旧名：只入缓冲，禁止在日志路径上读写 OSS。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if isinstance(fragment, bytes):
        fragment = fragment.decode('utf-8', errors='replace')
    ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    gvar._oss_tradelog_pending.append('[%s] %s\n' % (ts, fragment))
    gvar._oss_tradelog_flush_deferred = True


def _oss_tradelog_append_key():
    '''长期追加同一个对象。旧 tradelog.txt 由普通 PUT 创建，OSS 不允许再 AppendObject。'''
    return OSS_OBJECT_PREFIX + 'tradelog_a.txt'


def _oss_extract_next_append_pos(resp):
    '''从 AppendObject 响应头或错误 XML 取 next position；不读对象正文。'''
    nxt = None
    try:
        nxt = resp.headers.get('x-oss-next-append-position') or resp.headers.get('X-Oss-Next-Append-Position')
    except Exception:
        nxt = None
    if nxt not in (None, ''):
        try:
            return int(nxt)
        except (TypeError, ValueError):
            pass
    body = ''
    try:
        body = resp.text or ''
    except Exception:
        body = ''
    tag = 'NextAppendPosition>'
    i = body.find(tag)
    if i < 0:
        return None
    j = body.find('<', i + len(tag))
    if j < 0:
        return None
    try:
        return int(body[i + len(tag):j].strip())
    except (TypeError, ValueError):
        return None


def _oss_append_utf8_body(key, text, position, content_type='text/plain; charset=utf-8'):
    '''OSS AppendObject：只上传新增字节，不 GET 原文。成功返回 next position。'''
    if isinstance(text, bytes):
        data = text
    else:
        data = ('' if text is None else str(text)).encode('utf-8')
    if not data:
        return max(0, int(position or 0))
    pos = max(0, int(position or 0))
    sub = 'append&position=%d' % pos
    hdrs = _oss_sign_v1('POST', key, content_type=content_type, subresource=sub)
    hdrs['Content-Length'] = str(len(data))
    url = _oss_url(key) + '?' + sub
    r = requests.post(url, headers=hdrs, data=data, timeout=float(OSS_HTTP_TIMEOUT_SEC))
    nxt = _oss_extract_next_append_pos(r)
    if r.status_code not in (200, 204):
        err = RuntimeError('OSS APPEND %s status=%d pos=%s body=%s' % (
            key, r.status_code, pos, (r.text or '')[:240]))
        err.oss_status = r.status_code
        err.oss_next_pos = nxt
        raise err
    gvar._oss_last_put_mono = ttime.monotonic()
    if nxt is None:
        return pos + len(data)
    return int(nxt)


def _oss_flush_tradelog_batch():
    '''将缓冲 tradelog 追加写入同一个对象（只上传新增，不 GET 历史全文）。'''
    if not (OSS_STATE_ENABLED and getattr(gvar, 'use_oss_for_state', False)):
        gvar._oss_tradelog_pending = []
        gvar._oss_tradelog_flush_deferred = False
        return False
    pending = list(getattr(gvar, '_oss_tradelog_pending', None) or [])
    if not pending:
        gvar._oss_tradelog_flush_deferred = False
        return False
    if not _oss_put_ready():
        gvar._oss_tradelog_flush_deferred = True
        return False
    key = getattr(gvar, 'oss_key_tradelog', None) or _oss_tradelog_append_key()
    chunk = ''.join(pending)
    pos = int(getattr(gvar, '_oss_tradelog_append_pos', 0) or 0)
    try:
        nxt = _oss_append_utf8_body(key, chunk, pos)
    except Exception as e:
        nxt_hdr = getattr(e, 'oss_next_pos', None)
        st = int(getattr(e, 'oss_status', 0) or 0)
        if st == 409 and nxt_hdr is not None:
            try:
                nxt = _oss_append_utf8_body(key, chunk, int(nxt_hdr))
            except Exception as e2:
                print('[OSS] flush tradelog APPEND 失败:', e2)
                gvar._oss_tradelog_flush_deferred = True
                return False
        else:
            print('[OSS] flush tradelog APPEND 失败:', e)
            gvar._oss_tradelog_flush_deferred = True
            return False
    gvar._oss_tradelog_append_pos = int(nxt)
    gvar._oss_tradelog_pending = []
    gvar._oss_tradelog_flush_deferred = False
    return True


def _init_oss_for_strategy():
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
    gvar.oss_key_tradelog = OSS_OBJECT_PREFIX + 'tradelog_a.txt'  # 长期追加；旧 PUT 版 tradelog.txt 不能再追加
    gvar.use_oss_for_state = True
    gvar.position_file = None
    gvar.tradelog_file = None
    gvar.oss_tradelog_batch_active = True
    gvar._oss_tradelog_pending = []
    print('[OSS] 实盘账本已启用 prefix=%s key_pos=%s' % (OSS_OBJECT_PREFIX, gvar.oss_key_position))


def _reserved_position_key(code):
    c = str(code).strip()
    return c.startswith('_') or c in OSS_POSITION_META_KEYS


def _pos_entry_from_info(info):
    '''持仓条目：股数 + 买入日（实盘 T+1）。'''
    entry = {'volume': int((info or {}).get('volume', 0) or 0)}
    bd = str((info or {}).get('buy_date') or '').strip()
    if len(bd) >= 8:
        entry['buy_date'] = bd[:8]
    return entry


def _ledger_hold_entry():
    target = STOCK_CODE.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    for k, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(k) or not isinstance(ent, dict):
            continue
        kn = str(k).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if kn == target:
            return ent
    return None


def _ledger_hold_volume():
    '''OSS 账本持仓股数（不读柜台）。'''
    ent = _ledger_hold_entry()
    if not ent:
        return 0
    return int(ent.get('volume', 0) or 0)


def _ledger_buy_date():
    '''OSS 账本买入日 YYYYMMDD；无则空串。'''
    ent = _ledger_hold_entry()
    if not ent:
        return ''
    bd = str(ent.get('buy_date') or '').strip()
    return bd[:8] if len(bd) >= 8 else ''


def _live_t1_sell_ok(ymd):
    '''实盘 T+1：买入当日不可卖。账本 buy_date 或本进程已发买单均拦截。'''
    y = str(ymd or '').strip()[:8]
    if len(y) != 8:
        y = datetime.now().strftime('%Y%m%d')
    bd = _ledger_buy_date()
    sess = str(getattr(gvar, '_live_bought_ymd', None) or '').strip()[:8]
    if bd and bd >= y:
        return False
    if sess and sess >= y:
        return False
    return True

def _sell_rebuy_cooldown_sessions():
    try:
        return max(0, int(globals().get('SELL_REBUY_COOLDOWN_SESSIONS', 0) or 0))
    except (TypeError, ValueError):
        return 0


def _date_key_from_daily_index(ix):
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


def _trading_sessions_after_sell(ContextInfo, sell_d, cur_d):
    """(sell_d, cur_d] 内的交易日数（含当前日）；当日日K缺失时补计1（2026-09-23 实盘案例惯例）。"""
    if not sell_d or not cur_d:
        return 0
    sell_d = str(sell_d)[:8]
    cur_d = str(cur_d)[:8]
    if cur_d <= sell_d:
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
            # 日K完全不可用：本函数仅在交易日被调用，(sell_d, cur_d] 至少含当前日
            return 1
        cnt = 0
        cur_counted = False
        for ix in df.index:
            dk = _date_key_from_daily_index(ix)
            if dk and sell_d < dk <= cur_d:
                cnt += 1
                if dk == cur_d:
                    cur_counted = True
        if not cur_counted:
            # 盘中当日日K未就绪（2026-09-23 案例）：当前日必为交易日，补计 1
            cnt += 1
        return cnt
    except Exception:
        return 0


def _sell_rebuy_blocked(ContextInfo, ymd):
    """v5.4.15 买回闸：卖出当日禁买（v5.4 原有）+ 卖出后 N 个交易日内禁买（T+2 买回）。
    会话计数异常时保守禁买；日历差>10 天视为残留状态不再拦（防永久拦）。"""
    sd = str(getattr(gvar, 'xgb_sell_done_ymd', None) or '').strip()[:8]
    y = str(ymd or '').strip()[:8]
    if not sd or not y:
        return False
    if y == sd:
        return True
    n = _sell_rebuy_cooldown_sessions()
    if n <= 0:
        return False
    try:
        if (datetime.strptime(y, '%Y%m%d') - datetime.strptime(sd, '%Y%m%d')).days > 10:
            return False
    except Exception:
        pass
    return _trading_sessions_after_sell(ContextInfo, sd, y) <= n


def _collect_strategy_position_dict():
    to_save = {}
    for code, pos_info in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(pos_info, dict):
            continue
        to_save[code] = _pos_entry_from_info(pos_info)
    if getattr(gvar, 'use_oss_for_state', False):
        to_save['_available_cash'] = round(float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)), 2)
        if getattr(gvar, 'xgb_sell_done_ymd', None):
            to_save['xgb_sell_done_ymd'] = str(gvar.xgb_sell_done_ymd)
        lt = getattr(gvar, 'live_last_trained_completed_bar', None)
        if lt:
            to_save['live_last_trained_completed_bar'] = str(lt)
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
    for mk in ('xgb_sell_done_ymd', 'live_last_trained_completed_bar'):
        if raw.get(mk) is not None:
            to_save[mk] = raw.get(mk)
    for code, info in raw.items():
        if _reserved_position_key(code) or not isinstance(info, dict):
            continue
        to_save[code] = _pos_entry_from_info(info)
    return _position_json_blob(to_save)


def _oss_put_position_if_changed(to_save):
    blob = _position_json_blob(to_save)
    if blob == getattr(gvar, '_oss_position_last_blob', None):
        return False
    if not _oss_put_ready():
        return False
    try:
        _oss_put_utf8_body(gvar.oss_key_position, blob, 'application/json; charset=utf-8')
    except Exception as e:
        log_info('[OSS] PUT position.json 失败（稍后重试）: %s' % e)
        return False
    gvar._oss_position_last_blob = blob
    return True


def _oss_position_write_log():
    log_info('[OSS] 已写入 position.json key=%s cash=%.2f pos=%s' % (
        gvar.oss_key_position,
        float(getattr(gvar, 'strategy_available_cash', 0)),
        gvar.strategy_position,
    ))


def _flush_deal_log_summary():
    '''将缓冲中的多笔分笔成交合并打印一条成交回报。'''
    b = getattr(gvar, '_deal_log_batch', None)
    if not b:
        return
    vol_sum = int(b.get('vol_sum', 0) or 0)
    if vol_sum <= 0:
        gvar._deal_log_batch = None
        return
    amt = float(b.get('amt_sum', 0) or 0)
    avg_px = amt / vol_sum if vol_sum > 0 else 0.0
    fills = int(b.get('fills', 1) or 1)
    merge_note = '' if fills <= 1 else '（%d笔合并）' % fills
    log_info(
        '成交回报 %s %s 数量=%d 均价=%.4f%s | 执行信号=%s | 预测P涨=%.3f | 账本持仓=%d 现金=%.2f'
        % (
            b.get('code', STOCK_CODE),
            b.get('side_cn', ''),
            vol_sum,
            avg_px,
            merge_note,
            b.get('sig_cn', '-'),
            float(b.get('pup', -1) or -1),
            _ledger_hold_volume(),
            float(getattr(gvar, 'strategy_available_cash', 0)),
        )
    )
    gvar._deal_log_batch = None


def _live_has_pending_strategy_orders():
    '''True=有未结委托；None=查询失败（本轮不写 OSS）。'''
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception:
        return None
    if not order_list:
        return False
    pending_st = (
        ORDER_STATUS['WAIT_REPORTING'],
        ORDER_STATUS['REPORTED'],
        ORDER_STATUS['REPORTED_CANCEL'],
        ORDER_STATUS['PARTSUCC_CANCEL'],
        ORDER_STATUS['PART_SUCC'],
    )
    for order in order_list:
        if getattr(order, 'm_nOrderStatus', None) in pending_st:
            return True
    return False


def _flush_oss_position_deferred():
    '''主线程 2s 定时器写 OSS position.json；未就绪/有未结委托则保留延迟标志。返回是否本轮 PUT。'''
    if getattr(gvar, 'is_backtest', False):
        return False
    if not getattr(gvar, 'use_oss_for_state', False):
        return False
    if not getattr(gvar, '_oss_position_deferred', False):
        return False
    pending = _live_has_pending_strategy_orders()
    if pending is None or pending:
        return False
    try:
        to_save = _collect_strategy_position_dict()
        blob = _position_json_blob(to_save)
        if blob == getattr(gvar, '_oss_position_last_blob', None):
            gvar._oss_position_deferred = False
            return False
        if not _oss_put_ready():
            return False
        if _oss_put_position_if_changed(to_save):
            gvar._oss_position_deferred = False
            _oss_position_write_log()
            gvar._oss_tradelog_flush_deferred = True
            return True
        return False
    except Exception as e:
        log_info('[OSS] 延迟刷新 position.json 失败（将下周期重试）: %s' % e)
        return False


def _flush_deal_log_if_idle(idle_sec=None):
    if gvar.is_backtest:
        return
    b = getattr(gvar, '_deal_log_batch', None)
    if not b:
        return
    sec = float(DEAL_LOG_MERGE_IDLE_SEC if idle_sec is None else idle_sec)
    last_at = b.get('last_at')
    if last_at is None:
        return
    if (datetime.now() - last_at).total_seconds() >= sec:
        _flush_deal_log_summary()


def _deal_log_accumulate(code, side_cn, direction, vol, px, sig_cn, pup):
    '''同一方向、短时间内的分笔成交先缓冲，空闲后合并一条日志。'''
    now = datetime.now()
    b = getattr(gvar, '_deal_log_batch', None)
    if b is not None:
        gap = (now - b['last_at']).total_seconds()
        same = b.get('code') == code and b.get('direction') == direction
        if not same or gap >= float(DEAL_LOG_MERGE_IDLE_SEC):
            _flush_deal_log_summary()
            b = None
    if b is None:
        gvar._deal_log_batch = {
            'code': code,
            'direction': direction,
            'side_cn': side_cn,
            'vol_sum': 0,
            'amt_sum': 0.0,
            'fills': 0,
            'sig_cn': sig_cn,
            'pup': pup,
            'last_at': now,
        }
        b = gvar._deal_log_batch
    b['vol_sum'] = int(b.get('vol_sum', 0) or 0) + int(vol)
    b['amt_sum'] = float(b.get('amt_sum', 0) or 0) + float(vol) * float(px)
    b['fills'] = int(b.get('fills', 0) or 0) + 1
    b['sig_cn'] = sig_cn
    b['pup'] = pup
    b['last_at'] = now


def flush_deferred_oss_position(ContextInfo):
    '''2s 主线程：先写 position（限速+成交后延迟），同一轮不写 tradelog；下一轮再 flush 日志。'''
    if getattr(gvar, 'is_backtest', False):
        return
    _flush_deal_log_if_idle()
    if getattr(gvar, '_deal_log_batch', None) is not None:
        return
    wrote_pos = _flush_oss_position_deferred()
    if wrote_pos:
        return
    pending_logs = list(getattr(gvar, '_oss_tradelog_pending', None) or [])
    if pending_logs or getattr(gvar, '_oss_tradelog_flush_deferred', False):
        _oss_flush_tradelog_batch()


def reload_strategy_position_from_oss():
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    load_strategy_position(quiet=True)


def _broker_available_cash():
    """柜台可用资金；失败返回 0。"""
    try:
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        return max(0.0, float(getattr(account, 'm_dAvailable', 0) or 0))
    except Exception:
        return 0.0


def _oss_buy_budget_cash(broker_available=None):
    """实盘买入预算：min(柜台可用, OSS._available_cash)×POSITION_CASH_PCT×0.999（对齐 159622 v7）。"""
    if broker_available is None:
        broker_available = _broker_available_cash()
    oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', 0) or 0))
    try:
        pct = float(POSITION_CASH_PCT)
    except (TypeError, ValueError, NameError):
        pct = 1.0
    base = min(float(broker_available), oss_cash)
    return 0.999 * base * pct


def _seed_ledger_cash_from_account_money():
    gvar.strategy_position = {}
    gvar.strategy_available_cash = float(ACCOUNT_MONEY)


def _seed_ledger_cash_from_broker():
    """首次无 OSS 对象时用柜台可用初始化；柜台为 0 则退回 ACCOUNT_MONEY。"""
    gvar.strategy_position = {}
    cash = _broker_available_cash()
    gvar.strategy_available_cash = cash if cash > 0 else float(ACCOUNT_MONEY)


def _sync_live_strategy_shares_from_ledger():
    gvar.live_strategy_shares = _ledger_hold_volume()


def _norm_code_u(code):
    return str(code).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')


def _live_sell_time_window_allows():
    '''
    实盘卖出时段门控。返回 (是否允许, 原因码 None|'early'|'late')。
    '''
    if not LIVE_SELL_TIME_WINDOW_ENABLED:
        return True, None
    now_t = datetime.now().time()
    if now_t < LIVE_SELL_TIME_START:
        return False, 'early'
    if now_t > LIVE_SELL_TIME_END:
        return False, 'late'
    return True, None


def _sync_xgb_sell_done_from_todays_orders():
    '''v5.4.7：不再从柜台委托推断是否已卖；卖出只看 OSS 账本仓位。'''
    return


def _live_prune_sell_done_if_not_today(ContextInfo):
    '''v5.4.15：T+2 买回需要昨日 sell_done 过夜存活；仅当冷却窗已过（会话数>N）才清。
    N=0 时保持 v5.4 原语义（非当日即清）。会话计数异常时保守保留，残留由买入闸日历差>10 天兜底。'''
    if gvar.is_backtest:
        return
    ymd = datetime.now().strftime('%Y%m%d')
    d = gvar.xgb_sell_done_ymd
    if d and str(d) != ymd:
        n = _sell_rebuy_cooldown_sessions()
        if n <= 0:
            gvar.xgb_sell_done_ymd = None
        elif _trading_sessions_after_sell(ContextInfo, str(d), ymd) > n:
            gvar.xgb_sell_done_ymd = None


def _normalize_bar_ts_str(s):
    if s is None:
        return None
    t = str(s).strip().replace('-', '').replace(' ', '').replace(':', '')[:14]
    return t if len(t) >= 14 else None


def save_live_strategy_shares_persist_60m():
    '''训练/预约后只置延迟标志，由 2s 定时器写入 OSS，避免时间节点同步 PUT。'''
    if gvar.is_backtest:
        return
    save_strategy_position(defer_oss=True)


def _log_ledger_state_on_init():
    if gvar.is_backtest:
        return
    _sync_live_strategy_shares_from_ledger()
    log_info(
        '[OSS账本] 初始化: _available_cash=%.2f 持仓=%d sell_done=%s last_trained=%s'
        % (
            float(getattr(gvar, 'strategy_available_cash', 0)),
            _ledger_hold_volume(),
            getattr(gvar, 'xgb_sell_done_ymd', None),
            getattr(gvar, 'live_last_trained_completed_bar', None),
        )
    )


def _silent_file_io_error(e):
    '''柜台禁止写本地文件时常见异常文案（含拼写变体），不再向 stdout 刷错误行。'''
    s = str(e).lower()
    return (
        'forbidden' in s
        or 'fileio' in s
        or 'foribdden' in s
        or 'foribdde' in s
        or '禁止' in str(e)
    )


def _parse_bar_ts_to_datetime(bar_ts):
    s = str(bar_ts).replace('-', '').replace(' ', '').replace(':', '')[:14]
    if len(s) < 14:
        return None
    try:
        return datetime.strptime(s, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _next_trade_day_after(d):
    nd = d + timedelta(days=1)
    while nd.weekday() >= 5:
        nd += timedelta(days=1)
    return nd


def _nominal_exec_slot_after_bar_close(completed_bar_ts):
    '''
    沪深 60m 常见收线：10:30、11:30、14:00、15:00。
    盘中预约在下一根 K / 午盘开始时刻：10:30、13:00、14:00。
    15:00 收盘信号：当天 15:00 盘后定价（prType=49），不再隔夜。
    '''
    dt = _parse_bar_ts_to_datetime(completed_bar_ts)
    if dt is None:
        return None
    d = dt.date()
    h, m = dt.hour, dt.minute
    if (h, m) >= (15, 0):
        return datetime.combine(d, time(15, 0))
    if (h, m) >= (11, 30) and (h, m) < (13, 0):
        return datetime.combine(d, time(13, 0))
    if h == 14 and m == 0:
        return datetime.combine(d, time(14, 0))
    if (h, m) >= (10, 30) and (h, m) < (11, 30):
        return datetime.combine(d, time(10, 30))
    return dt


def _bar_hms_int(bar_ts):
    s = str(bar_ts or '').replace('-', '').replace(' ', '').replace(':', '')
    digits = ''.join(ch for ch in s if ch.isdigit())
    if len(digits) >= 14:
        return int(digits[8:14])
    return 0


def _is_session_close_bar(bar_ts):
    return _bar_hms_int(bar_ts) >= int(DEFER_CLOSE_BAR_END_HMS)


def _is_after_hours_fix_window(now=None):
    '''盘后固定价格申报窗口：默认 15:00~15:30（含起、不含终）。迅投 prType=49。'''
    t = (now or datetime.now()).time()
    return AFTER_HOURS_FIX_START <= t < AFTER_HOURS_FIX_END


def _live_bar_close_px(ContextInfo, bar_ts):
    '''取指定 60m K 收盘价，供盘后定价 price=收盘价。'''
    if not bar_ts:
        return None
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=[STOCK_CODE], period=BAR_PERIOD,
            end_time=str(bar_ts)[:14], count=1, dividend_type='none',
            fill_data=True, subscribe=True,
        )
        df = data.get(STOCK_CODE) if data else None
        if df is None or len(df) < 1:
            return None
        v = float(df['close'].iloc[-1])
        if v > 0:
            return v
    except Exception as e:
        log_info('盘后定价取收盘价失败: %s' % e)
    return None


def _live_wall_exec_datetime_for_completed_bar(completed_bar_ts):
    '''预约下单的本地时刻：由 K 线结束标签推算 + LIVE_EXEC_DELAY_AFTER_DETECT_MIN。'''
    slot = _nominal_exec_slot_after_bar_close(completed_bar_ts)
    if slot is None:
        slot = datetime.now()
    try:
        m = int(LIVE_EXEC_DELAY_AFTER_DETECT_MIN)
    except (TypeError, ValueError):
        m = 0
    if m < 0:
        m = 0
    return slot + timedelta(minutes=m)


def _index_to_bar_ts(ix):
    if hasattr(ix, 'strftime'):
        return ix.strftime('%Y%m%d%H%M%S')
    s = str(ix)
    return s[:14] if len(s) >= 14 else s


def _live_expected_completed_60m_ts(now=None):
    '''按交易时段推算今日最后一根已收盘 60m 标签。10:30 前返回 None（不用昨日 15:00）。'''
    now = now or datetime.now()
    t = now.time()
    d = now.strftime('%Y%m%d')
    if t < time(10, 30):
        return None
    if t < time(11, 30):
        return d + '103000'
    if t < time(14, 0):
        return d + '113000'
    if t < time(15, 0):
        return d + '140000'
    return d + '150000'


def _live_poll_last_bar_index(ContextInfo):
    '''今日最后一根已收盘 60m。行情接口若仍停在昨日 15:00，改用墙上时钟对应的今日收线。'''
    now = datetime.now()
    expected = _live_expected_completed_60m_ts(now)
    try:
        div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
        end_s = expected or now.strftime('%Y%m%d%H%M%S')
        price_dict = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=[STOCK_CODE], period=BAR_PERIOD,
            end_time=end_s, count=32, dividend_type=div_train_compat(div_type),
            fill_data=True, subscribe=True,
        )
        df = price_dict.get(STOCK_CODE)
        today = now.strftime('%Y%m%d')
        last_today = None
        if df is not None and len(df) >= 1:
            for ix in reversed(list(df.index)):
                ts = _index_to_bar_ts(ix)
                dt = _parse_bar_ts_to_datetime(ts)
                if dt is None:
                    continue
                if now < dt:
                    continue
                if dt.strftime('%Y%m%d') < today:
                    break
                last_today = ts
                break
        if last_today:
            return last_today
        return expected
    except Exception:
        return expected


def _live_repredict_end_bar_for_pending_exec(ContextInfo):
    '''
    执行预约单前用于 train_and_predict 的 end_time：
    取 max(当前行情最后一根完整 K 标签, live_exec_from_bar)，与回测「本根收盘后再预测」对齐。
    '''
    latest = _live_poll_last_bar_index(ContextInfo)
    fb = getattr(gvar, 'live_exec_from_bar', None) or ''
    fb = str(fb).strip()
    if not latest:
        return fb if fb else None
    if not fb:
        return latest
    return max(str(latest), fb)


def _effective_signal_repredict_override(scheduled_sig, pred_next):
    '''
    再预测覆盖：scheduled==0 且 pred_next==1 → 返回 (1, True)；否则 (scheduled, False)。
    '''
    s = int(scheduled_sig) if scheduled_sig is not None else 0
    p = int(pred_next) if pred_next is not None else 0
    if REPREDICT_OVERRIDE_SELL_WHEN_NEXT_BULL and s == 0 and p == 1:
        return 1, True
    return s, False


def div_train_compat(div_type):
    return div_type if div_type else 'none'


def _order_calendar_ymd(is_backtest, bar_ts_for_price):
    '''回测用 K 线日期；实盘用本机当日（与预约执行时刻一致）。'''
    if is_backtest and bar_ts_for_price:
        dt = _parse_bar_ts_to_datetime(bar_ts_for_price)
        if dt is not None:
            return dt.strftime('%Y%m%d')
    return datetime.now().strftime('%Y%m%d')


def _hold_volume_for_stock(position_dict):
    '''柜台可能返回 159949.XSHE，与 STOCK_CODE 159949.SZ 统一比较。'''
    target = STOCK_CODE.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    for k, v in (position_dict or {}).items():
        if not v:
            continue
        kn = str(k).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if kn == target:
            return int(v.get('volume', 0) or 0)
    return 0



def _norm_stock_code(code):
    return str(code or '').upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')


def _backtest_position_volumes(position_list):
    '''回测：total=m_nVolume（含当日买入），avail=m_nCanUseVolume（T+1可用）。'''
    target = _norm_stock_code(STOCK_CODE)
    total = 0
    avail = 0
    for p in position_list or []:
        kn = _norm_stock_code(getattr(p, 'm_strInstrumentID', '') + '.' + getattr(p, 'm_strExchangeID', ''))
        if kn != target:
            continue
        try:
            total = int(getattr(p, 'm_nVolume', 0) or 0)
        except (TypeError, ValueError):
            total = 0
        try:
            avail = int(getattr(p, 'm_nCanUseVolume', 0) or 0)
        except (TypeError, ValueError):
            avail = 0
        break
    return total, avail

def _live_initial_cash_budget():
    '''实盘：与下单一致的初始资金预算（不含半档拆分）。'''
    if ACCOUNT_MODE.upper() == 'MONEY':
        return 0.999 * float(ACCOUNT_MONEY)
    return 0.999 * float(ACCOUNT_MONEY) * min(abs(float(ACCOUNT_RATIO)), 1.0)


def _live_strategy_equity_budget(price, hold_vol=0, available_cash=None):
    '''策略账面净值（现金+持仓市值）；available_cash 为未乘 0.999 的可用现金。'''
    p = float(price)
    if p <= 0:
        return 0.0
    hv = int(hold_vol or 0)
    if available_cash is not None:
        cash = float(available_cash)
    elif getattr(gvar, 'use_oss_for_state', False):
        cash = float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY))
    else:
        return _live_initial_cash_budget()
    return max(0.0, cash + hv * p)


def _live_max_strategy_shares_for_budget(price, hold_vol=0, available_cash=None):
    '''账面净值按当前价最多可持仓股数（整百）；买入加仓时总持股不应超过此值。'''
    p = float(price)
    if p <= 0:
        return 0
    equity = _live_strategy_equity_budget(price, hold_vol, available_cash)
    return int(0.999 * equity / p / 100.0) * 100


def _live_last_price_for_budget(ContextInfo):
    '''实盘取价：用于初始资金对应最大股数（卖单上限、初始化回填上限）。'''
    if ContextInfo is None:
        return None
    try:
        pd = ContextInfo.get_full_tick([STOCK_CODE])
        if pd and STOCK_CODE in pd:
            t = pd[STOCK_CODE]
            if isinstance(t, dict):
                lp = float(t.get('lastPrice') or 0)
                if lp > 0:
                    return lp
    except Exception:
        pass
    try:
        end_s = datetime.now().strftime('%Y%m%d%H%M%S')
        data = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=[STOCK_CODE], period=BAR_PERIOD,
            end_time=end_s, count=1, dividend_type='none',
            fill_data=True, subscribe=True,
        )
        if data and STOCK_CODE in data:
            ser = data[STOCK_CODE]['close']
            if ser is not None and len(ser) > 0:
                v = float(ser.iloc[-1])
                if v > 0:
                    return v
    except Exception:
        pass
    return None


def _live_passorder_prtype_price(ContextInfo, is_buy):
    '''
    实盘 passorder 的价格类型与委托价。
    LIVE_AGGRESSIVE_LIMIT=True 时：买用卖一+滑点、卖用买一-滑点（PRTYPE_FIXED），易立刻成交；
    盘口无效时回退 PRTYPE_OPPOSITEBEST,-1。
    '''
    if not LIVE_AGGRESSIVE_LIMIT:
        return PRTYPE_OPPOSITEBEST, -1
    try:
        pd = ContextInfo.get_full_tick([STOCK_CODE])
        tick = pd.get(STOCK_CODE) if pd else None
        if not isinstance(tick, dict):
            return PRTYPE_OPPOSITEBEST, -1
        arr = tick.get('askPrice') if is_buy else tick.get('bidPrice')
        p0 = None
        if arr is not None and len(arr) > 0:
            try:
                v = float(arr[0])
                if v > 0:
                    p0 = v
            except (TypeError, ValueError):
                pass
        if p0 is None:
            try:
                v = float(tick.get('lastPrice') or 0)
                if v > 0:
                    p0 = v
            except (TypeError, ValueError):
                pass
        if p0 is None or p0 <= 0:
            return PRTYPE_OPPOSITEBEST, -1
        try:
            nt = int(LIVE_LIMIT_EXTRA_TICKS)
        except (TypeError, ValueError):
            nt = 0
        tsz = float(LIVE_LIMIT_TICK_SIZE)
        if tsz <= 0:
            tsz = 0.001
        off = nt * tsz
        if is_buy:
            px = round(p0 + off, 3)
        else:
            px = round(max(p0 - off, tsz), 3)
        try:
            det = ContextInfo.get_instrumentdetail(STOCK_CODE)
            if det and isinstance(det, dict):
                if is_buy:
                    up = det.get('UpStopPrice')
                    if up is not None:
                        upf = float(up)
                        if upf > 0 and px > upf:
                            px = round(upf, 3)
                else:
                    dn = det.get('DownStopPrice')
                    if dn is not None:
                        dnf = float(dn)
                        if dnf > 0 and px < dnf:
                            px = round(dnf, 3)
        except Exception:
            pass
        return PRTYPE_FIXED, px
    except Exception:
        return PRTYPE_OPPOSITEBEST, -1



def _max_buy_volume(cash, px):
    '''按整手尽量买满：股数 = floor((现金-留存)/价/100)*100，保证 volume*价不超过预算。'''
    try:
        cash = float(cash)
        px = float(px)
    except (TypeError, ValueError):
        return 0
    if cash <= 0 or px <= 0:
        return 0
    try:
        reserve = max(0.0, float(BUY_CASH_RESERVE_YUAN))
    except (TypeError, ValueError):
        reserve = 5.0
    budget = max(0.0, cash - reserve)
    volume = int(budget / px / 100.0) * 100
    while volume >= 100 and (volume * px) > budget + 1e-9:
        volume -= 100
    return volume

def _do_xgb_position_orders(ContextInfo, signal_to_execute, is_backtest, bar_ts_for_price, after_hours_fix=False):
    '''仅下单，不含训练。is_backtest=True 时用 bar_ts 收盘价；实盘盘中用五档/最新价；15:00 用盘后定价 prType=49。'''
    gvar.last_exec_signal = int(signal_to_execute) if signal_to_execute is not None else 0
    ymd = _order_calendar_ymd(is_backtest, bar_ts_for_price)
    after_hours_fix = bool(after_hours_fix) and (not is_backtest)
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        hold_vol, avail_vol = _backtest_position_volumes(position_list)
    else:
        if getattr(gvar, 'use_oss_for_state', False):
            reload_strategy_position_from_oss()
        hold_vol = _ledger_hold_volume()
        avail_vol = hold_vol

    if is_backtest:
        price_dict = ContextInfo.get_market_data_ex(
            fields=['open', 'close'], stock_code=[STOCK_CODE], period=BAR_PERIOD,
            end_time=bar_ts_for_price, count=1,
            dividend_type=ContextInfo.dividend_type if hasattr(ContextInfo, 'dividend_type') else 'back',
            fill_data=True, subscribe=True
        )
        price = float(price_dict[STOCK_CODE]['close'].iloc[0])
    elif after_hours_fix:
        price = _live_bar_close_px(ContextInfo, bar_ts_for_price)
        if not price or price <= 0:
            log_info('[%s] 盘后定价跳过：收盘价无效 K=%s' % (SCRIPT_VERSION, bar_ts_for_price))
            return
    else:
        price_dict = ContextInfo.get_full_tick([STOCK_CODE])
        price = float(price_dict[STOCK_CODE]['lastPrice'])

    if hold_vol > 0 and signal_to_execute == 0:
        if is_backtest:
            if gvar.xgb_sell_done_ymd == ymd:
                log_info('本交易日已执行过卖出委托，跳过（每日最多卖一次）')
                return
        elif getattr(gvar, 'use_oss_for_state', False):
            if _ledger_hold_volume() < 100:
                log_info('信号=空仓 跳过卖出：OSS 账本已无仓位')
                return
            if getattr(gvar, '_live_sell_order_placed', False):
                log_info('信号=空仓 OSS账本仍有仓位=%d，本进程已发卖单，等待成交后账本归零' % _ledger_hold_volume())
                return
        elif gvar.xgb_sell_done_ymd == ymd:
            log_info('本交易日已执行过卖出委托，跳过（每日最多卖一次）')
            return
        if not is_backtest and (not after_hours_fix):
            ok_w, phase = _live_sell_time_window_allows()
            if not ok_w:
                key = (ymd, phase)
                if getattr(gvar, '_live_sell_window_logged', None) != key:
                    gvar._live_sell_window_logged = key
                    if phase == 'early':
                        log_info(
                            '实盘：未到允许卖出时段 %s–%s，跳过（定时器后续可再试）'
                            % (
                                LIVE_SELL_TIME_START.strftime('%H:%M'),
                                LIVE_SELL_TIME_END.strftime('%H:%M'),
                            )
                        )
                    else:
                        log_info(
                            '实盘：已过允许卖出时段 %s–%s，本日不再卖出'
                            % (
                                LIVE_SELL_TIME_START.strftime('%H:%M'),
                                LIVE_SELL_TIME_END.strftime('%H:%M'),
                            )
                        )
                return
        if is_backtest:
            # 回测：卖可用数量（T+1）；持仓判定已用总股数
            sell_vol = int(avail_vol / 100) * 100
            if hold_vol >= 100 and sell_vol < 100:
                log_info('信号=空仓 回测跳过卖出：总持仓=%d 当日可用=%d（T+1未到）' % (hold_vol, avail_vol))
        else:
            if not _live_t1_sell_ok(ymd):
                log_info(
                    '信号=空仓 跳过卖出：T+1未到 买入日=%s 今日=%s（次一交易日才可卖）'
                    % (_ledger_buy_date() or getattr(gvar, '_live_bought_ymd', None) or '-', ymd)
                )
                return
            sell_vol = int(hold_vol / 100) * 100
            if sell_vol < 100:
                log_info('信号=空仓 实盘跳过卖出：账本持仓=%d 不足100股' % hold_vol)
                sell_vol = 0
            else:
                log_info('信号=空仓 实盘一次性全仓卖出: 账本持仓=%d' % sell_vol)
        if sell_vol >= 100:
            if is_backtest:
                pr_t, ord_px = PRTYPE_OPPOSITEBEST, -1
            elif after_hours_fix:
                pr_t, ord_px = PRTYPE_AFTER_FIX, round(float(price), 3)
            else:
                pr_t, ord_px = _live_passorder_prtype_price(ContextInfo, False)
            ref_note = price
            if not is_backtest and pr_t == PRTYPE_FIXED and ord_px > 0:
                ref_note = ord_px
            if after_hours_fix:
                ref_note = ord_px
            msg = '信号=空仓 一次性全仓卖出 [%s] %d 份，参考价: %.3f (prtype=%s 委托价=%s)' % (
                STOCK_CODE, sell_vol, ref_note, pr_t, ord_px if ord_px > 0 else '对手价')
            if after_hours_fix:
                msg = '信号=空仓 盘后定价卖出(prType=49) [%s] %d 份 @%.3f' % (STOCK_CODE, sell_vol, ord_px)
            log_info(msg)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                      pr_t, ord_px, sell_vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
            gvar.xgb_sell_done_ymd = ymd
            if not is_backtest:
                gvar._live_sell_order_placed = True
            if (not is_backtest) and (not after_hours_fix):
                ttime.sleep(2)

    elif signal_to_execute == 1:
        if globals().get('SELL_DAY_NO_BUY', True) and _sell_rebuy_blocked(ContextInfo, ymd):
            log_info(
                '卖出后冷却期内不买入（v5.4.15 T+%d 买回）：sell_done=%s 今日=%s'
                % (_sell_rebuy_cooldown_sessions() + 1, getattr(gvar, 'xgb_sell_done_ymd', None), ymd)
            )
            return
        if hold_vol >= 100:
            log_info('信号=做多 已有持仓=%d（含当日买入），一次性买入模式不加仓' % hold_vol)
            return
        if is_backtest:
            account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
            avail_cash = float(getattr(account, 'm_dAvailable', 0) or 0)
            volume = _max_buy_volume(avail_cash, price)
            if volume >= 100:
                msg = '信号=做多 一次性全仓买入 [%s] %d 份，价格: %.3f (现金=%.2f 预留=%.1f)' % (
                    STOCK_CODE, volume, price, avail_cash, float(BUY_CASH_RESERVE_YUAN))
                log_info(msg)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                          PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
            else:
                log_info('资金不足，无法一次性买入 (现金=%.2f 持仓=%d 需至少 100 份)' % (avail_cash, hold_vol))
                return
        else:
            broker_cash = _broker_available_cash()
            if getattr(gvar, 'use_oss_for_state', False):
                avail_cash = _oss_buy_budget_cash(broker_cash)
            else:
                try:
                    pct = float(POSITION_CASH_PCT)
                except (TypeError, ValueError, NameError):
                    pct = 1.0
                avail_cash = 0.999 * broker_cash * pct
            if after_hours_fix:
                pr_t, ord_px = PRTYPE_AFTER_FIX, round(float(price), 3)
            else:
                pr_t, ord_px = _live_passorder_prtype_price(ContextInfo, True)
            px_size = ord_px if (pr_t in (PRTYPE_FIXED, PRTYPE_AFTER_FIX) and ord_px > 0) else price
            volume = 0
            if px_size > 0 and avail_cash > 0:
                volume = int(avail_cash / px_size / 100.0) * 100
                while volume >= 100 and (volume * px_size) > avail_cash + 1e-9:
                    volume -= 100
            if volume >= 100:
                ref_note = ord_px if (pr_t in (PRTYPE_FIXED, PRTYPE_AFTER_FIX) and ord_px > 0) else price
                if after_hours_fix:
                    msg = '信号=做多 盘后定价买入(prType=49) [%s] %d 份 @%.3f (预算=%.2f)' % (
                        STOCK_CODE, volume, ord_px, avail_cash)
                else:
                    msg = (
                        '信号=做多 一次性全仓买入 [%s] %d 份，参考价: %.3f '
                        '(预算=%.2f OSS=%.2f 柜台=%.2f prtype=%s 委托价=%s)'
                        % (
                            STOCK_CODE, volume, ref_note, avail_cash,
                            float(getattr(gvar, 'strategy_available_cash', 0) or 0),
                            broker_cash, pr_t,
                            ord_px if ord_px > 0 else '对手价',
                        )
                    )
                log_info(msg)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                          pr_t, ord_px, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
                gvar._live_bought_ymd = ymd
            else:
                log_info(
                    '资金不足，无法一次性买入 (预算=%.2f OSS=%.2f 柜台=%.2f 持仓=%d 需至少 100 份)'
                    % (
                        avail_cash,
                        float(getattr(gvar, 'strategy_available_cash', 0) or 0),
                        broker_cash,
                        hold_vol,
                    )
                )
                return
    else:
        log_info('空仓/无需下单 OSS账本持仓=%d 信号=%s（整点仍训练打日志）' % (hold_vol, signal_to_execute))


def _live_train_schedule_for_completed_bar(ContextInfo, completed_bar):
    '''对已走完的一根 K 训练、写入待执行预约（并记下已处理，避免索引滞后重复训练）。'''
    if not completed_bar or not HAS_XGB:
        return
    pred_next, _, p_up = train_and_predict(ContextInfo, completed_bar)
    sig = pred_next if pred_next is not None else 0
    gvar.signal_for_today = sig
    gvar.last_pred_p_up = float(p_up) if pred_next is not None else -1.0
    exec_at = _live_wall_exec_datetime_for_completed_bar(completed_bar)
    if exec_at is None:
        return
    gvar.live_exec_at = exec_at
    gvar.live_exec_signal = sig
    gvar.live_exec_from_bar = completed_bar
    gvar.live_exec_fired_id = None
    gvar.live_last_trained_completed_bar = completed_bar
    log_info(
        '实盘：K[%s] 已走完 下一根信号=%d P(涨)=%.3f 预约下单时刻=%s'
        % (completed_bar, sig, p_up if pred_next is not None else -1.0, exec_at.strftime('%Y-%m-%d %H:%M:%S'))
    )
    save_live_strategy_shares_persist_60m()


def _live_bar_ymd(bar_ts):
    dt = _parse_bar_ts_to_datetime(bar_ts)
    return dt.strftime('%Y%m%d') if dt is not None else ''


def _live_bar_is_prior_day(bar_ts, now=None):
    ymd = _live_bar_ymd(bar_ts)
    today = (now or datetime.now()).strftime('%Y%m%d')
    return bool(ymd and ymd < today)


def _live_prune_last_trained_if_prior_day():
    '''昨日已训练的 last_trained 保留。10:30 前没有今日已收盘 60m，不能清成 None。
    今日补训比较的是今日 K 标签是否等于 last_trained，昨日 15:00 挡不住 10:30。'''
    if getattr(gvar, 'is_backtest', False):
        return
    lt = getattr(gvar, 'live_last_trained_completed_bar', None)
    if lt and _live_bar_is_prior_day(lt):
        log_info('实盘：OSS last_trained=%s 为昨日已训练K，保留；10:30 前不补训' % lt)

def _clear_live_pending_exec():
    gvar.live_exec_at = None
    gvar.live_exec_from_bar = None


def _live_try_catchup_stale_completed_bar(ContextInfo, latest):
    '''
    最后一根已收盘 K 的索引长时间不变时，过了预约时点则补训练。
    只补「今天」的 K：昨日 15:00 盘后定价隔夜作废，不能在次日早晨再补预约。
    OSS 已有 last_trained 的当日 K 不再重训、不再补执行。
    '''
    if not latest or not HAS_XGB:
        return
    if _live_bar_is_prior_day(latest):
        return
    exec_at = _live_wall_exec_datetime_for_completed_bar(latest)
    if exec_at is None:
        return
    if datetime.now() < exec_at:
        return
    if latest == getattr(gvar, 'live_last_trained_completed_bar', None):
        if getattr(gvar, '_live_skip_retrained_logged', None) != latest:
            gvar._live_skip_retrained_logged = latest
            log_info(
                '实盘：K[%s] 本交易日已训练并执行过，不重训不补单（避免重启后P值翻转）'
                % latest
            )
        return
    log_info(
        '实盘：catch-up 索引仍为 K[%s] 但已过预约时点 %s，按该根补训练（60m 首根收线前常见）'
        % (latest, exec_at.strftime('%Y-%m-%d %H:%M:%S'))
    )
    _live_train_schedule_for_completed_bar(ContextInfo, latest)


def _live_poll_bar_train_schedule(ContextInfo):
    if not HAS_XGB:
        return
    latest = _live_poll_last_bar_index(ContextInfo)
    if not latest:
        return
    old = gvar.live_data_last_index
    if old is None:
        gvar.live_data_last_index = latest
        _live_try_catchup_stale_completed_bar(ContextInfo, latest)
        return
    if latest != old:
        completed_bar = old
        gvar.live_data_last_index = latest
        if completed_bar and completed_bar != getattr(gvar, 'live_last_trained_completed_bar', None):
            _live_train_schedule_for_completed_bar(ContextInfo, completed_bar)
        return
    _live_try_catchup_stale_completed_bar(ContextInfo, latest)


def _live_execute_pending_orders(ContextInfo):
    if gvar.live_exec_at is None:
        return
    now = datetime.now()
    if now < gvar.live_exec_at:
        return
    from_bar = getattr(gvar, 'live_exec_from_bar', None)
    close_bar = _is_session_close_bar(from_bar)
    fid = '%s|%s' % (from_bar, gvar.live_exec_at.strftime('%Y%m%d%H%M'))
    if close_bar:
        bar_ymd = _live_bar_ymd(from_bar)
        today = now.strftime('%Y%m%d')
        if bar_ymd and today > bar_ymd:
            if gvar.live_exec_fired_id != fid:
                log_info('[%s] 盘后定价已过期作废 signal_bar=%s' % (SCRIPT_VERSION, from_bar))
                gvar.live_exec_fired_id = fid
            _clear_live_pending_exec()
            return
        if not _is_after_hours_fix_window(now):
            return
    if gvar.live_exec_fired_id == fid:
        return
    gvar.live_exec_fired_id = fid
    sched = int(gvar.live_exec_signal) if gvar.live_exec_signal is not None else 0
    end_rep = _live_repredict_end_bar_for_pending_exec(ContextInfo)
    if not end_rep:
        end_rep = gvar.live_exec_from_bar
    pred_fresh, _, p_up = train_and_predict(ContextInfo, end_rep)
    if pred_fresh is None:
        pred_fresh = 0
        p_up = -1.0
    eff, ovr = _effective_signal_repredict_override(sched, pred_fresh)
    if ovr:
        log_info(
            '实盘：再预测覆盖 预约信号=%d → 执行=%d (至K[%s] 下一根P涨=%.3f) 时点=%s 当前=%s 原来自=%s'
            % (
                sched,
                eff,
                end_rep or '',
                p_up,
                gvar.live_exec_at.strftime('%Y-%m-%d %H:%M:%S'),
                now.strftime('%Y-%m-%d %H:%M:%S'),
                gvar.live_exec_from_bar,
            )
        )
    else:
        log_info(
            '实盘：执行信号=%d 预约时点=%s 当前=%s (来自K结束=%s)'
            % (
                eff,
                gvar.live_exec_at.strftime('%Y-%m-%d %H:%M:%S'),
                now.strftime('%Y-%m-%d %H:%M:%S'),
                gvar.live_exec_from_bar,
            )
        )
    gvar.last_pred_p_up = float(p_up) if pred_fresh is not None else -1.0
    _do_xgb_position_orders(ContextInfo, eff, False, from_bar or end_rep, after_hours_fix=close_bar)
    gvar.signal_for_today = int(pred_fresh)


def on_timer_xgb_60m_live(ContextInfo):
    if gvar.is_backtest:
        return
    try:
        _live_poll_bar_train_schedule(ContextInfo)
        _live_execute_pending_orders(ContextInfo)
    finally:
        _flush_deal_log_if_idle()


def bar_end_time_str(ContextInfo):
    '''当前 bar 结束时刻字符串，供 get_market_data_ex 的 end_time 使用。'''
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    log_info('[v5.4.14] %s 早盘保留昨日 last_trained；买入当日 T+1 不卖' % SCRIPT_VERSION)
    gvar._live_bought_ymd = None
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_executed_bar = None
    gvar.live_strategy_shares = 0
    gvar.live_data_last_index = None
    gvar.live_exec_at = None
    gvar.live_exec_signal = 0
    gvar.live_exec_fired_id = None
    gvar.live_exec_from_bar = None
    gvar.live_last_trained_completed_bar = None
    gvar.xgb_sell_done_ymd = None
    gvar._live_sell_order_placed = False
    gvar._live_sell_window_logged = None
    gvar.oss_key_position = None
    gvar.oss_key_tradelog = None
    gvar.oss_tradelog_batch_active = False
    gvar._oss_tradelog_pending = []
    gvar._deal_log_batch = None
    gvar._oss_put_after_deal_mono = 0.0
    gvar._oss_tradelog_append_pos = 0
    gvar._oss_tradelog_append_ymd = ''

    if gvar.is_backtest:
        log_info('XGBoost159949 60m — 回测模式（主图请选 60 分钟）')
        gvar.quick_trade = 0
    else:
        log_info(
            'XGBoost159949 60m — 实盘模式（定时器：检测 K 推进→训练→按 K 线推算预约时点+%d分钟；晚于该时点则立刻执行）'
            % LIVE_EXEC_DELAY_AFTER_DETECT_MIN
        )
        log_info(
            'XGBoost159949 60m — 15:00 收盘信号走盘后定价 prType=49，窗口 %s~%s'
            % (AFTER_HOURS_FIX_START.strftime('%H:%M'), AFTER_HOURS_FIX_END.strftime('%H:%M'))
        )
        gvar.quick_trade = 1
        if not HAS_XGB:
            log_info('错误: 未安装 xgboost，策略无法运行')
            return
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        _live_prune_last_trained_if_prior_day()
        _log_ledger_state_on_init()
        _live_prune_sell_done_if_not_today(ContextInfo)
        gvar._oss_tradelog_flush_deferred = True
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_xgb_60m_live', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', rt)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    if BACKTEST_LOG_BATCH_PRINT:
        gvar._bt_log_buf = []
    bar_ts = bar_end_time_str(ContextInfo)
    log_info(f'------------ {bar_ts} ------------')
    execute_xgboost_trade(ContextInfo)
    if BACKTEST_LOG_BATCH_PRINT and gvar._bt_log_buf is not None:
        if gvar._bt_log_buf:
            print('\n'.join(gvar._bt_log_buf))
        gvar._bt_log_buf = None


def _bar_hhmm_from_index(idx):
    s = str(idx).replace('-', '').replace(' ', '').replace(':', '')
    digits = ''.join(ch for ch in s if ch.isdigit())
    if len(digits) >= 12:
        return digits[-6:-2]
    if len(digits) >= 8:
        return digits[-4:]
    return ''


def _rolling_pct_rank(series, window):
    '''当前值在滚动窗口内的分位(0~1)。不用 Rolling.rank，兼容 QMT 旧 pandas。'''
    vals = np.asarray(series, dtype=float)
    n = len(vals)
    out = np.full(n, np.nan, dtype=float)
    w = int(window) if window else 60
    if w < 2:
        w = 2
    for i in range(n):
        last = vals[i]
        if last != last:
            continue
        start = i - w + 1
        if start < 0:
            start = 0
        chunk = vals[start:i + 1]
        valid = chunk[~np.isnan(chunk)]
        if valid.size < 2:
            continue
        out[i] = np.sum(valid <= last) / float(valid.size)
    return pd.Series(out, index=series.index)


def build_features(df):
    '''OHLCV 特征：多周期收益、波动、K线位置、均线偏离、缺口、量能、60m 时段。'''
    if df is None or len(df) < LOOKBACK:
        return None
    df = df.copy()
    close = df['close'].astype(float)
    high = df['high'].astype(float) if 'high' in df.columns else close
    low = df['low'].astype(float) if 'low' in df.columns else close
    opn = df['open'].astype(float) if 'open' in df.columns else close
    if 'volume' in df.columns:
        vol = df['volume'].astype(float).replace(0, np.nan)
    else:
        vol = pd.Series(np.nan, index=df.index)

    ret1 = close.pct_change(1)
    ret3 = close.pct_change(3)
    ret5 = close.pct_change(5)
    ret10 = close.pct_change(10)
    ret20 = close.pct_change(20)
    ret_lb = close.pct_change(LOOKBACK)
    vol_10 = ret1.rolling(10).std()
    vol_5 = ret1.rolling(5).std()
    vol_20 = ret1.rolling(20).std()
    vol_ratio = vol_5 / (vol_10.replace(0, np.nan) + 1e-12)
    vol_pct = _rolling_pct_rank(vol_10, LOOKBACK)
    ret1_z = ret1 / (vol_10.replace(0, np.nan) + 1e-12)

    ma5 = close.rolling(5).mean()
    ma20 = close.rolling(20).mean()
    ma5_dev = close / ma5.replace(0, np.nan) - 1.0
    ma20_dev = close / ma20.replace(0, np.nan) - 1.0
    ma_cross = ma5 / ma20.replace(0, np.nan) - 1.0

    bar_ret = opn.replace(0, np.nan)
    bar_ret = close / bar_ret - 1.0
    bar_range = (high - low) / close.replace(0, np.nan)
    hl = (high - low).replace(0, np.nan)
    close_loc = (close - low) / hl
    gap = opn / close.shift(1).replace(0, np.nan) - 1.0

    hhv20 = high.rolling(20).max()
    llv20 = low.rolling(20).min()
    rng20 = (hhv20 - llv20).replace(0, np.nan)
    hhv_pos20 = (close - llv20) / rng20

    if vol.notna().any():
        vol_ma5 = vol.rolling(5).mean().replace(0, np.nan)
        vol_ma20 = vol.rolling(20).mean().replace(0, np.nan)
        volume_ratio = vol / vol_ma5
        volume_ratio20 = vol / vol_ma20
    else:
        volume_ratio = pd.Series(1.0, index=df.index)
        volume_ratio20 = pd.Series(1.0, index=df.index)

    hhmm = pd.Series([_bar_hhmm_from_index(i) for i in df.index], index=df.index)
    slot_1030 = (hhmm == '1030').astype(float)
    slot_1130 = (hhmm == '1130').astype(float)
    slot_1400 = (hhmm == '1400').astype(float)
    slot_1500 = (hhmm == '1500').astype(float)

    features = pd.DataFrame(index=df.index)
    features['ret1'] = ret1
    features['ret3'] = ret3
    features['ret5'] = ret5
    features['ret10'] = ret10
    features['ret20'] = ret20
    features['ret_lb'] = ret_lb
    features['ret1_z'] = ret1_z
    features['vol_10'] = vol_10
    features['vol_20'] = vol_20
    features['vol_ratio'] = vol_ratio
    features['vol_pct'] = vol_pct
    features['ma5_dev'] = ma5_dev
    features['ma20_dev'] = ma20_dev
    features['ma_cross'] = ma_cross
    features['bar_ret'] = bar_ret
    features['bar_range'] = bar_range
    features['close_loc'] = close_loc
    features['gap'] = gap
    features['hhv_pos20'] = hhv_pos20
    features['volume_ratio'] = volume_ratio
    features['volume_ratio20'] = volume_ratio20
    features['slot_1030'] = slot_1030
    features['slot_1130'] = slot_1130
    features['slot_1400'] = slot_1400
    features['slot_1500'] = slot_1500
    features = features.replace([np.inf, -np.inf], np.nan)
    features = features.dropna(how='all', axis=1).fillna(0)
    return features


def get_labels(close_series, threshold=None):
    '''下一根 K 收益率；超过 LABEL_MIN_RETURN 为 1，最后一根无未来收益为 NaN（不进训练集）。'''
    if threshold is None:
        try:
            threshold = float(LABEL_MIN_RETURN)
        except (TypeError, ValueError, NameError):
            threshold = float(RETURN_THRESHOLD) if RETURN_THRESHOLD is not None else 0.0
    close_series = close_series.astype(float)
    fwd = close_series.shift(-1) / close_series.replace(0, np.nan) - 1.0
    lab = pd.Series(np.nan, index=close_series.index, dtype=float)
    ok = fwd.notna()
    lab.loc[ok] = (fwd.loc[ok] > threshold).astype(float)
    return lab


def train_and_predict(ContextInfo, end_bar_str):
    '''
    取 end_bar_str 及之前的 BAR_PERIOD 行情，训练并预测下一根 K 涨跌。
    返回 (pred, model, p_up)；失败时 (None, None, None)。
    '''
    if not HAS_XGB or not end_bar_str:
        return None, None, None
    count = max(TRAIN_MIN_BARS + LOOKBACK + 5, 150)
    div_train = 'back'
    price_dict = ContextInfo.get_market_data_ex(
        fields=['open', 'high', 'low', 'close', 'volume'],
        stock_code=[STOCK_CODE], period=BAR_PERIOD, end_time=end_bar_str,
        count=count, dividend_type=div_train, fill_data=False, subscribe=False
    )
    df = price_dict.get(STOCK_CODE)
    if df is None or len(df) < LOOKBACK + 10:
        return None, None, None
    df = df.copy()
    if hasattr(df.index, 'tolist'):
        df.index = [str(x) for x in df.index]

    try:
        features = build_features(df)
    except Exception as e:
        log_info('特征计算异常: %s' % e)
        return None, None, None
    if features is None or len(features) < TRAIN_MIN_BARS:
        return None, None, None
    close = df['close'].astype(float)
    labels = get_labels(close)
    common_idx = features.index.intersection(labels.index)
    features_all = features.loc[common_idx]
    labels = labels.loc[common_idx]
    valid = labels.notna()
    features_train = features_all.loc[valid]
    labels_train = labels[valid].astype(int)
    # 最后一根无未来收益，预测用 features_all 最后一行（可含当日已收盘 K）
    if len(features_train) < TRAIN_MIN_BARS or len(labels_train) < TRAIN_MIN_BARS:
        return None, None, None

    try:
        pos_count = int((labels_train == 1).sum())
        neg_count = int((labels_train == 0).sum())
        spw = (neg_count / max(pos_count, 1)) if pos_count > 0 else 1.0
        spw = float(min(max(spw, 1.0), 20.0))
        params = dict(XGB_PARAMS)
        params['scale_pos_weight'] = spw
        model = xgb.XGBClassifier(**params)
        model.fit(features_train, labels_train, verbose=False)
        last_feat = features_all.iloc[-1:].values
        prob = model.predict_proba(last_feat)[0]
        cls_list = list(model.classes_)
        p_up = float(prob[cls_list.index(1)]) if 1 in cls_list else float(prob[-1])
        pred = 1 if p_up >= LONG_SIGNAL_MIN_PROBA else 0
        return int(pred), model, p_up
    except Exception as e:
        log_info(f'XGBoost 训练/预测异常: {e}')
        return None, None, None


def execute_xgboost_trade(ContextInfo):
    '''回测专用：【再预测覆盖】本根先用当前 K 收盘价训练得 pred_next，再决定执行信号并下单，最后写回 signal_for_today。
    若 gvar.signal_for_today（上一根遗留计划）为 0 且 pred_next==1，则本根执行 1（不卖/可买），否则执行原计划。
    实盘预约执行前同样用「最近完整 K」重训并覆盖，见 _live_execute_pending_orders。
    '''
    if not gvar.is_backtest:
        return
    bar_ts = bar_end_time_str(ContextInfo)
    if not bar_ts or not HAS_XGB:
        return

    scheduled = gvar.signal_for_today
    if scheduled is None:
        scheduled = 0

    pred_next, _, p_up = train_and_predict(ContextInfo, bar_ts)
    if pred_next is None:
        pred_next = 0
        p_up = -1.0
    effective, ovr = _effective_signal_repredict_override(scheduled, pred_next)
    gvar.last_pred_p_up = float(p_up)
    if ovr:
        log_info(
            '回测：再预测覆盖 计划信号=%d → 执行=%d (K[%s] 收盘后下一根P涨=%.3f)'
            % (scheduled, effective, bar_ts, p_up)
        )
    _do_xgb_position_orders(ContextInfo, effective, True, bar_ts)

    gvar.signal_for_today = pred_next
    hhmm = bar_ts[8:12] if len(bar_ts) >= 12 else ''
    if hhmm == '1500':
        log_info(f'收盘 K[{bar_ts}] 预测次日信号: {gvar.signal_for_today}, P(涨)={p_up:.3f}')
    else:
        log_info(f'下一根K预测信号: {gvar.signal_for_today}, P(涨)={p_up:.3f}')


def is_trading_time():
    now_time = datetime.now().time()
    if (time(9, 30) <= now_time < time(11, 30)) or (time(13, 0) <= now_time < time(15, 0)):
        return True
    return False


def log_info(message):
    '''回测：可合并缓冲；实盘：始终 print；OSS tradelog 只入内存，由 2s 定时器追加上传（不 GET）。'''
    if (
        gvar.is_backtest
        and BACKTEST_LOG_BATCH_PRINT
        and getattr(gvar, '_bt_log_buf', None) is not None
    ):
        gvar._bt_log_buf.append(str(message))
        return
    print(message)
    if gvar.is_backtest:
        return
    if OSS_STATE_ENABLED and hasattr(gvar, 'oss_key_tradelog') and gvar.oss_key_tradelog:
        try:
            ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            gvar._oss_tradelog_pending.append('[%s] %s\n' % (ts, message))
            gvar._oss_tradelog_flush_deferred = True
        except Exception:
            pass
        return
    # 回退本地文件
    if gvar.tradelog_file is None:
        return
    try:
        with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
            f.write(f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] {message}\n')
    except Exception as e:
        if not _silent_file_io_error(e):
            print('写日志失败: %s' % e)
        gvar.tradelog_file = None


def init_strategy_files():
    if gvar.is_backtest:
        return
    # OSS 模式
    if OSS_STATE_ENABLED:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        _init_oss_for_strategy()
        return
    # 本地文件模式
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        return
    gvar.strategy_folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    os.makedirs(gvar.strategy_folder, exist_ok=True)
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
                        log_info('[OSS] 刷新时 %s 仍为空，保留内存账本' % gvar.oss_key_position)
                        gvar._oss_empty_reload_warned = True
                    return
                log_info('[OSS] 云端尚无 position.json，将用柜台可用资金初始化 key=%s' % (
                    gvar.oss_key_position,))
                _seed_ledger_cash_from_broker()
                try:
                    save_strategy_position()
                    log_info('[OSS] 已创建初始 position.json（含 _available_cash=%.0f）' % float(gvar.strategy_available_cash))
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
                    gvar.strategy_available_cash = _broker_available_cash() or float(ACCOUNT_MONEY)
            else:
                gvar.strategy_available_cash = _broker_available_cash() or float(ACCOUNT_MONEY)
                log_info('[OSS] position.json 未含 _available_cash，已按柜台可用 %.2f 初始化' % float(gvar.strategy_available_cash))
            sy = raw.get('xgb_sell_done_ymd')
            gvar.xgb_sell_done_ymd = str(sy) if sy else None
            if gvar.xgb_sell_done_ymd and len(gvar.xgb_sell_done_ymd) != 8:
                gvar.xgb_sell_done_ymd = None
            lt = _normalize_bar_ts_str(raw.get('live_last_trained_completed_bar'))
            if lt:
                gvar.live_last_trained_completed_bar = lt
            for code, info in raw.items():
                if _reserved_position_key(code) or not isinstance(info, dict):
                    continue
                gvar.strategy_position[code] = _pos_entry_from_info(info)
            gvar._oss_position_last_blob = new_blob
            _sync_live_strategy_shares_from_ledger()
            bd_load = _ledger_buy_date()
            if bd_load:
                gvar._live_bought_ymd = bd_load
            if quiet:
                if old_blob != new_blob:
                    log_info('[OSS] 账本已从 OSS 更新: pos=%s cash=%.2f' % (
                        gvar.strategy_position, gvar.strategy_available_cash))
            else:
                log_info('[OSS] 加载账本成功: pos=%s cash=%.2f' % (
                    gvar.strategy_position, gvar.strategy_available_cash))
        except Exception as e:
            log_info('[OSS] 加载账本失败: %s' % e)
            gvar.strategy_position = {}
            gvar.strategy_available_cash = _broker_available_cash() or float(ACCOUNT_MONEY)
        return
    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        gvar.strategy_position = {}
        return
    if os.path.exists(gvar.position_file):
        try:
            with open(gvar.position_file, 'r', encoding='utf-8') as f:
                gvar.strategy_position = json.load(f)
        except Exception:
            gvar.strategy_position = {}
    else:
        gvar.strategy_position = {}


def save_strategy_position(defer_oss=False):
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
        if not _silent_file_io_error(e):
            log_info('保存账本失败: %s' % e)
        gvar.position_file = None


def verify_and_update_position():
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('[OSS] 跳过柜台持仓校验；持仓与 _available_cash 仅以 OSS position.json 为准')
        return
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_position = {}
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    pos_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: p.m_nVolume for p in position_list}
    for code in list(gvar.strategy_position.keys()):
        if _reserved_position_key(code):
            continue
        if code not in pos_dict or pos_dict[code] < gvar.strategy_position[code].get('volume', 0):
            gvar.strategy_position[code]['volume'] = pos_dict.get(code, 0)
    if STOCK_CODE in pos_dict and pos_dict[STOCK_CODE] > 0 and STOCK_CODE not in gvar.strategy_position:
        gvar.strategy_position[STOCK_CODE] = {'volume': pos_dict[STOCK_CODE]}
    save_strategy_position()


def update_strategy_position(code, direction, volume, deal_price=None, trade_ymd=None):
    if gvar.is_backtest:
        return
    vol = int(volume)
    if vol <= 0:
        return
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    old_vol = int(gvar.strategy_position[code].get('volume', 0) or 0)
    try:
        dp = float(deal_price or 0)
    except (TypeError, ValueError):
        dp = 0.0
    if direction.upper() == 'BUY':
        gvar.strategy_position[code]['volume'] = old_vol + vol
        ymd8 = str(trade_ymd)[:8] if trade_ymd else datetime.now().strftime('%Y%m%d')
        if len(ymd8) != 8:
            ymd8 = datetime.now().strftime('%Y%m%d')
        gvar.strategy_position[code]['buy_date'] = ymd8
        gvar._live_bought_ymd = ymd8
        if dp > 0:
            gvar.strategy_available_cash = max(0.0, float(gvar.strategy_available_cash) - vol * dp)
    else:
        sold = min(vol, old_vol)
        gvar.strategy_position[code]['volume'] = old_vol - sold
        if dp >= 0:
            gvar.strategy_available_cash = float(gvar.strategy_available_cash) + sold * dp
        if trade_ymd:
            gvar.xgb_sell_done_ymd = str(trade_ymd)[:8]
        else:
            gvar.xgb_sell_done_ymd = datetime.now().strftime('%Y%m%d')
        if gvar.strategy_position[code]['volume'] <= 0:
            del gvar.strategy_position[code]
    _sync_live_strategy_shares_from_ledger()
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    for order in order_list:
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str >= stg_time_str:
            continue
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
            log_info(f'撤销历史委托: {order.m_strOrderSysID}')


def handle_pending_orders(ContextInfo):
    if gvar.is_backtest or not is_trading_time():
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    now_time_str = datetime.now().strftime('%H%M%S')
    for order in order_list:
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str < stg_time_str or order.m_strOrderSysID in gvar.canceling_order_id_list:
            continue
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            interval = datetime.strptime(now_time_str, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
            if interval.total_seconds() > ORDER_TIMEOUT:
                gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
                log_info(f'超时撤单: {order.m_strOrderSysID}')


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or not gvar.canceling_order_id_list or not is_trading_time():
        return
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
    for order in order_list:
        if order.m_strOrderSysID not in gvar.canceling_order_id_list:
            continue
        if order.m_nOrderStatus not in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
            continue
        gvar.canceling_order_id_list.remove(order.m_strOrderSysID)
        remaining_volume = order.m_nVolumeTotalOriginal - order.m_nVolumeTraded
        if order.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
            remaining_volume = int(remaining_volume / 100) * 100
        else:
            remaining_volume = -int(remaining_volume / 100) * 100
        if remaining_volume >= 100:
            pr_t, ord_px = _live_passorder_prtype_price(ContextInfo, True)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, pr_t, ord_px, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        elif remaining_volume <= -100:
            ok_w, _ = _live_sell_time_window_allows()
            if not ok_w:
                log_info('实盘：撤单重卖不在允许时段内，跳过')
                continue
            pr_t, ord_px = _live_passorder_prtype_price(ContextInfo, False)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            hold = _ledger_hold_volume()
            sell_abs = int(min(abs(remaining_volume), hold) / 100) * 100
            if sell_abs < 100:
                continue
            ymd_now = datetime.now().strftime('%Y%m%d')
            if not _live_t1_sell_ok(ymd_now):
                log_info('实盘：撤单重卖跳过 T+1未到 买入日=%s' % (_ledger_buy_date() or '-'))
                continue
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, pr_t, ord_px, sell_abs, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    if (dealInfo.m_strTradeDate + dealInfo.m_strTradeTime) < stg_time_str:
        return
    code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
    if code != STOCK_CODE:
        return
    direction = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
    side_cn = '买入' if direction == 'BUY' else '卖出'
    px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
    vol = int(getattr(dealInfo, 'm_nVolume', 0) or 0)
    if vol <= 0:
        return
    update_strategy_position(code, direction, vol, px, getattr(dealInfo, 'm_strTradeDate', None))
    try:
        delay = max(0.0, float(OSS_PUT_AFTER_DEAL_SEC))
    except (TypeError, ValueError, NameError):
        delay = 60.0
    gvar._oss_put_after_deal_mono = ttime.monotonic() + delay
    exs = getattr(gvar, 'last_exec_signal', None)
    if exs == 1:
        sig_cn = '做多(1)'
    elif exs == 0:
        sig_cn = '空仓/卖(0)'
    else:
        sig_cn = '-'
    pup = float(getattr(gvar, 'last_pred_p_up', -1) or -1)
    _deal_log_accumulate(code, side_cn, direction, vol, px, sig_cn, pup)
