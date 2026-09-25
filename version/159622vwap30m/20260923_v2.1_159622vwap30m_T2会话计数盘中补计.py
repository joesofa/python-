#encoding:gbk
'''
文华 K012 风格（159622.SZ，30 分钟）

对标 K012策略.py（标准版）：
- 短/长 VWAP：signal_length=5、长期=5×N=15
- 开仓：默认「短VWAP>长VWAP」+ 收盘突破前 RANGE 根 HHV（含相对容差）；可选 ENTRY_SIGNAL_MODE='cross' 恢复文华严格金叉。
  仅空仓时一次性全仓买入（单笔委托）；持仓期间信号不再加仓。
- 平仓：TRS 跟踪止损（文华模式2：止损锚价 = 收盘价×(1-TRS/1000)，TRS=50 即约 5%）；一次性全仓卖出（单笔委托）。
  **买入当日不可卖**；**T+1 交易日也不可卖**（按沪深交易日历，非自然日）；最早 **T+2 交易日**才允许止损平仓（例：周五买→周一仍不卖，周二起可卖）。
- **卖出当根不再买**：同一根 30m K 线触发止损卖出后，当根不再响应开仓信号（避免 10:00 卖、10:00 再买）。
- ETF 仅做多：不做空、不融券；空单与 short_stop 逻辑已省略

重要：QMT 回测与实盘主图均须设为「30 分钟」，与 BAR_PERIOD='30m' 一致。
      - 回测：K 线周期 30 分钟，否则 handlebar 推进节奏与指标不对齐。
      - 实盘：挂载策略的图表周期 30 分钟；主图周期与 BAR_PERIOD 不一致会导致信号频率异常。

回测下单使用「限价=当根 K 收盘价」，避免对手价成交时间显示异常。
日志：每根 30m 收盘一行状态（见 LOG_EACH_30M_CLOSE）；另输出「开仓理由 / 平仓理由 / 成交回报」，不再逐根打印 sv/lv/HHV 等明细。
回测资金：买入用当前可用全额（全仓），卖出一次性平掉全部持仓。
实盘：OSS 启用时买入预算=min(柜台可用, OSS._available_cash)×POSITION_CASH_PCT（无 ACCOUNT_MONEY 上限）；非 OSS 用柜台可用全仓。卖出一次性平掉全部可卖持仓。
**OSS 账本仓位**（OSS_STRATEGY_STATE_ENABLED）：实盘不读柜台 POSITION；持仓/_available_cash/buy_date 以 OSS position.json 为准，
由 deal_callback 更新内存、主线程延迟 PUT（成交后再等 OSS_PUT_AFTER_DEAL_SEC，PUT 间隔未到则跳过而非 sleep）；买入预算=min(柜台可用, OSS._available_cash)，不设策略资金上限；**trs_stop 写入 OSS position.json**，重启 init 恢复并 max(账本, 最新30m锚价)。
实盘：handlebar 不交易，由 on_timer 每 10 秒检查，新 30m K 收盘后执行一次。
**15:00 收盘 K（盘后定价）**：实盘在 15:00~15:30 用 passorder **prType=49（PRTP_AFTER_FIX_PRICE）**、price=收盘价申报买卖；盘中信号仍用对手价。
初始资金请同时在 QMT 回测设置里设为 100000（与 ACCOUNT_MONEY 一致）。

实盘易错点（已按下面代码修正）：
① OSS 实盘买入以 OSS._available_cash 为策略可用资金口径（再与柜台可用取 min 防拒单）；勿再设 ACCOUNT_MONEY 上限。
② 定时器里 ContextInfo.barpos 可能不随行情推进，导致 K 线结束时间不变、被 last_bar_time 去重后整段不跑逻辑；实盘优先用 get_market_data_ex 最后一根 30m 的索引做时间戳。
③ 若实盘信号明显慢于回测：多半是 _bar_end_time_str 走了 barpos 回退，而主图周期与 BAR_PERIOD 不一致。请把主图改为 30 分钟并确保 159622 的 30m 行情可订阅；日志会出现一次性「barpos 回退」警告。
【v1.9】新增「深跌反弹通道」解决长期下跌后入场过晚：原入场须 短VWAP≥长VWAP（长VWAP=225根≈28个交易日，深跌后高悬价格上方5%~23%，等金叉平均错过底部后10%涨幅）。
  新增独立入场通道（与主通道 OR）：收盘连续 ≥REBOUND_DEEP_BARS 根低于长VWAP（深跌状态）时，
  若 价格收复短VWAP 且 短VWAP 高于 K 根前 且 收盘突破前 REBOUND_RANGE_LENGTH 根 HHV → 提前入场。
  主通道（短≥长+突破前5根HHV）逐字未动。15962230m.csv 全样本（2023-10~2026-08，费用万2.5）双真镜像验证
  （v1.8/v1.9 均直接 exec 策略源码逐根驱动）：CAGR 35.41%→41.14%，MDD 13.85%→13.60%，回合 98→114，
  深跌事件入场滞后中位 102→35根，错过涨幅中位 9.7%→4.9%；反弹通道自身 17 笔胜率 71%、最差单笔 -9.3%。
  参数建议（经网格+SIG敏感性+费用敏感性验证）：deep=140/k=2/rng2=8（默认）；更激进可 120/1/8（滞后中位22根）。
  注意：REBOUND_DEEP_BARS 须 ≤175（取数窗口400根减去长VWAP 225根暖机）。
【v2.0】修复 v1.9 反弹通道两处缺陷（2026-09-21 实况：9/14 低点反弹超10%仍零触发）：
  ① streak 从当根往回连续计数，价格站上长VWAP 瞬间归零——强反弹「一越而过」时通道彻底锁死
    （9/18 15:00 streak 峰值 80 < 140 门槛；9/21 10:00 收 1.213 > 长线 1.195 即归零）；
  ② 连续 140 根门槛过高，本轮仅 80 根（历史上 17 笔全部集中在 2023-12~2024-04 超级熊市）。
  新增 OPEN 通道（与 ARMED 通道 OR；主通道、卖出、止损、账本逐字未动）：深跌背景改用价格深度——
  过去 REBOUND_OPEN_DEPTH_WINDOW(80) 根最低收盘距当根长VWAP 下行 ≥ REBOUND_OPEN_DEPTH_PCT(6)%；
  首次收复长VWAP 后 REBOUND_OPEN_BARS(8) 根解锁窗内「收复短VWAP+短VWAP回升+突破前8根HHV」即入场。
  深度背景不受 streak 归零影响，跨站线场景依然有效。
  全样本（CSV 2023-10~2026-08 + TDX 2026-08~09-21，费用万2.5）：CAGR 40.19%→40.16%、MDD 13.60% 持平、
  反弹通道 17→23 笔（ARMED 17 笔逐笔不变；OPEN 新增 6 笔胜率 50%，含 25-04-22 +3.4%、26-03-31 +4.7%）；
  9/21 10:00 触发 OPEN @1.213（v1.9 同场景零触发）。曾测「提前至线下入场」（降门槛 48~80 根 / 深度制
  ARMED / 双条件，30+ 组合）：9 月可提前到 9/17@1.164，但全样本 CAGR -2~-5pp、MDD +1.7pp——线下中级
  反弹历史质量差，140 根门槛是保护不是缺陷，故 ARMED 通道保持原样。
  REBOUND_OPEN_ENABLED=False 可独立关闭 OPEN（回到 v1.9 行为）。
【v1.8】重启后按墙上时钟补今日已收盘 30m（10:00/10:30/11:00…）并打收盘日志。行情末根若仍是昨收，不再空等；昨日 15:00 仍不交易。
【v1.7】实盘只处理「今天」已收盘 30m。早盘行情末根常是昨日 15:00，v1.6 会把它当整点收盘打日志/下单；隔夜 K 跳过，等今日 10:00/10:30。
【v1.6】实盘只认已收盘 30m（忽略还在走的下一根），否则 last_bar_time 钉在未完成 K 上，整点收盘不再打日志也不再下单。11:30 收盘补跑一次。tradelog 同 v1.5。
【v1.5】tradelog 长期追加同一个 tradelog_a.txt，不再按日新建；旧 tradelog.txt 是普通 PUT 对象，OSS 不能再 Append。position.json 仍 GET+PUT，成交后延迟 1 分钟同 v1.3。
【v1.4】tradelog 按日 AppendObject 只上传新增字节，禁止 GET 历史全文；旧 tradelog.txt 不再读写。position.json 仍 GET+PUT，成交后延迟 1 分钟同 v1.3。
【v1.3】成交后延迟改为 1 分钟（OSS_PUT_AFTER_DEAL_SEC=60）。网格参数同 v1.2。
【v1.2】写入 30m 网格最优：SIGNAL_LENGTH=50, N_LONG=5, RANGE_LENGTH=5, TRS=12（全样本约 CAGR 34.4%、回撤 10.8%、192 笔）。OSS 延迟写同 v1.1。
【v1.1】对齐 60m v7.4：修复实盘收线/整点写 OSS 非法 IP。10s 定时器不再 sleep 等成交/立刻 PUT；deal_callback 只更新内存；2s flush 在成交结束后延迟 OSS_PUT_AFTER_DEAL_SEC 再写 position.json；同一轮不写 tradelog；PUT 间隔未到则跳过而不是 sleep。
【v1-30m】由 60m v7.3 另存为 30 分钟：BAR_PERIOD=30m，OSS prefix=`159622K01230m/`（勿与 60m 实盘共用 position.json），STRATEGY_NAME=159622K01230m。盘后定价仍走当日 15:00 收盘 K。K012 短/长/HHV/TRS 仍按根数，未换成 2 倍根数。
【v7.3】修复一创 QMT 启动即停：残缺 ast 导致 import pandas 报 ast.mod。导入前从标准库目录强制装回 ast。交易/OSS 逻辑同 v7。
【v7】基于 v6.1：持仓 **trs_stop** 持久化至 OSS position.json；30m 抬升时延迟 PUT；init 恢复 max(OSS trs_stop, 最新30m收盘价锚价) 并写回。

'''
import os
import sys
import json
import base64
import hashlib
import hmac
import importlib.util
import time as ttime
import requests
from datetime import datetime, time, timedelta
from urllib.parse import quote as _quote, urlparse as _urlparse
import socket


def _ensure_stdlib_ast():
    '''一创 QMT 执行策略时会把残缺 ast 塞进 sys.modules，pandas 导入报 ast.mod 并直接停策略。'''
    cur = sys.modules.get('ast')
    if cur is not None and hasattr(cur, 'mod'):
        return
    ast_path = os.path.join(os.path.dirname(os.__file__), 'ast.py')
    sys.modules.pop('ast', None)
    if os.path.isfile(ast_path):
        spec = importlib.util.spec_from_file_location('ast', ast_path)
        if spec is not None and spec.loader is not None:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            sys.modules['ast'] = mod


_ensure_stdlib_ast()
import numpy as np
import pandas as pd
# ===========参数==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True

# ---------- 阿里云 OSS：position.json GET+PUT；tradelog 只追加、不 GET ----------
OSS_STRATEGY_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_HTTP_PROXY_ENABLED = False
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'
OSS_HTTP_TIMEOUT_SEC = 12
OSS_PUT_MIN_INTERVAL_SEC = 3.0
OSS_PUT_AFTER_DEAL_SEC = 60.0  # 成交回报后延迟 1 分钟再写 position.json
OSS_OBJECT_PREFIX = '159622K01230m/'
OSS_POSITION_META_KEYS = ('_available_cash',)

STRATEGY_NAME = '159622K01230m'
ORDER_TIMEOUT = 10
# 实盘：买入发单后等待未结委托/成交回报（秒），避免 OSS 账本未更新即误判「未成交」
LIVE_POST_BUY_ORDER_WAIT_SEC = 20.0
LIVE_POST_DEAL_LEDGER_WAIT_SEC = 5.0
LIVE_ORDER_POLL_SEC = 0.5
LIVE_ORDER_INITIAL_SLEEP_SEC = 0.3

SYMBOL = '159622.SZ'
CODE_LIST = [SYMBOL]

# K012 可调参数（15962230m.csv 网格最优 50/5/5/12；按根数，未按时长折算）
class K012Params(object):
    SIGNAL_LENGTH = 45    # 短 VWAP 根数
    N_LONG = 5             # 长 VWAP 根数 = SIGNAL_LENGTH * N_LONG
    RANGE_LENGTH = 5      # HHV 突破区间根数
    TRS_BASE_POINTS = 12  # 千分比，12 即约 1.2% 跟踪止损锚
    # ---- v1.9 深跌反弹通道（长期下跌后提前入场；仅作用于空仓时的开仓判定，主通道不受影响）----
    REBOUND_DEEP_BARS = 140   # 「深跌」= 收盘连续低于长VWAP至少 N 根（140根≈17.5个交易日；须≤175）
    REBOUND_SV_UP_K = 2       # 短VWAP 须高于 K 根前（回升确认）
    REBOUND_RANGE_LENGTH = 8  # 反弹通道专用 HHV 突破根数（比主通道 5 更严，用于压回撤/滤假突破）
    # ---- v2.0 OPEN 通道（深跌后首次收复长VWAP 短窗解锁；修复 streak 归零锁死缺陷）----
    REBOUND_OPEN_DEPTH_WINDOW = 80   # 深度回看窗（根）：窗内最低收盘距长VWAP 的下行深度
    REBOUND_OPEN_DEPTH_PCT = 6.0     # 深度门槛（%）：≥此值才构成深跌背景（历史17笔深跌深度 min 4.4%/中位 7.7%）
    REBOUND_OPEN_BARS = 8            # 首次收复长VWAP 后解锁根数（窗内 reclaim+突破 即入场）

# QMT 回测与实盘主图请均选「30 分钟」，与本常量一致
BAR_PERIOD = '30m'
# 30m K 结束时刻 ≥ 此值视为日收盘信号；实盘改走盘后定价 prType=49
DEFER_CLOSE_BAR_END_HMS = 150000
# 盘后固定价格申报窗口（深交所 ETF：申报 15:00~15:30，撮合约 15:05~15:30）
AFTER_HOURS_FIX_START = time(15, 0)
AFTER_HOURS_FIX_END = time(15, 30)

# 成交量：日线/分钟线 ETF 多为「手」
DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

POSITION_CASH_PCT = 1.0
# T 日买入：T+1 交易日不可卖；最早 T+2 交易日（买入日之后累计满 2 个交易日）才允许止损卖
# v2.1(20260923)：修复盘中重启当日日K未就绪导致会话计数少1、T+2止损被推迟一天的问题（当日缺失时补计1）；买入逻辑未动
MIN_TRADING_SESSIONS_AFTER_BUY = 2
# 已改为仅在「开仓/平仓/成交」时输出简短行，不再逐根打印 sv/lv/HHV 等（本开关保留兼容，当前未使用）
LOG_SIGNAL = False
# 每根 30m 收盘处理时打一行状态（开多/短≥长/突破/收盘价）；实盘与回测均生效
LOG_EACH_30M_CLOSE = True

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

# v1.9 深跌反弹通道总开关：False 时行为与 v1.8 完全一致
REBOUND_LANE_ENABLED = True

# v2.0 OPEN 通道开关：False 时行为与 v1.9 完全一致（ARMED 通道仍受 REBOUND_LANE_ENABLED 控制）
REBOUND_OPEN_ENABLED = True

# 日志版本号
SCRIPT_VERSION = 'K012-159622-30m-v2.1-reboundOpen'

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
gvar._k012_skip_prior_day_logged = False
gvar.long_stop_trs = None
gvar.last_order_reason = ''  # 实盘成交回报用
gvar._hold_block_log_date = None
gvar.last_sell_bar_dt = None
gvar.pending_after_hours = None  # 15:00 收盘信号：待盘后窗口提交的买卖意图
gvar._oss_await_buy_ledger = False  # 买入发单后：deal_callback 入账前禁止写出空仓 position.json
gvar._oss_put_after_deal_mono = 0.0
gvar._oss_flush_busy = False
gvar._oss_tradelog_flush_deferred = False
gvar._oss_tradelog_append_pos = 0
gvar._oss_tradelog_append_ymd = ''

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
# 指定价（限价）。回测用收盘价限价，可避免「对手价 -1」在报表里成交时间全是 15:00 / 卖出 0:00
PRTYPE_FIXED = 11
# 迅投官方：盘后定价申报 prType=49（PRTP_AFTER_FIX_PRICE），price 填收盘价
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
# =====================================================================
#  OSS HTTP API（纯内联，无需 oss2；OSS V1 签名 HMAC-SHA1）
#  成功验证：虚拟托管 endpoint https://{bucket}.oss-cn-shanghai.aliyuncs.com
# =====================================================================

def _oss_sign_v1(method, object_key='', content_type='', content_md5='', subresource=''):
    '''生成 OSS V1 Authorization 头和 Date 头。subresource 如 append&position=0'''
    date_gmt = datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')
    resource = '/' + OSS_BUCKET_NAME + '/'
    if object_key:
        resource += object_key
    if subresource:
        resource += '?' + subresource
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
    base = (OSS_HTTP_PROXY_URL if OSS_HTTP_PROXY_ENABLED else OSS_ENDPOINT).rstrip('/')
    if object_key:
        return base + '/' + _quote(object_key, safe='/')
    return base + '/'

def _init_oss_for_strategy():
    '''初始化 OSS HTTP 参数；失败则抛出供 init_strategy_files 捕获。'''
    proxy_str = OSS_HTTP_PROXY_URL if OSS_HTTP_PROXY_ENABLED else OSS_ENDPOINT
    proxy_host = '127.0.0.1'
    proxy_port = 8899
    try:
        parsed = _urlparse(proxy_str)
        proxy_host = parsed.hostname or '127.0.0.1'
        if OSS_HTTP_PROXY_ENABLED:
            proxy_port = parsed.port or 8899
        else:
            # 直连 OSS：URL 常为 https://bucket.oss-xxx.aliyuncs.com 无显式端口，须用 443，勿误用代理默认 8899
            if parsed.port is not None:
                proxy_port = int(parsed.port)
            elif (parsed.scheme or '').lower() == 'https':
                proxy_port = 443
            else:
                proxy_port = 80
        if OSS_HTTP_PROXY_ENABLED and proxy_host != '127.0.0.1' and proxy_host != 'localhost':
            print('[OSS-警告] 代理主机为 %s，一创 QMT 常拦截非公网 IP；请改为 127.0.0.1 且在本机启动 oss_proxy。' % proxy_host)
        s = socket.socket()
        s.settimeout(5)
        s.connect((proxy_host, proxy_port))
        s.close()
        mode = '代理' if OSS_HTTP_PROXY_ENABLED else '直连'
        print('[OSS-诊断] %s socket %s:%d 成功' % (mode, proxy_host, proxy_port))
    except Exception as e:
        mode = '代理' if OSS_HTTP_PROXY_ENABLED else '直连'
        print('[OSS-诊断] %s socket %s:%d 失败: %s' % (mode, proxy_host, proxy_port, e))
    aid = (OSS_ACCESS_KEY_ID or '').strip()
    sec = (OSS_ACCESS_KEY_SECRET or '').strip()
    if not aid or not sec:
        raise RuntimeError('请在源码中填写 OSS_ACCESS_KEY_ID 与 OSS_ACCESS_KEY_SECRET')
    pre = OSS_OBJECT_PREFIX.strip()
    if not pre.endswith('/'):
        pre += '/'
    gvar.oss_key_position = pre + 'position.json'
    gvar.oss_key_tradelog = pre + 'tradelog_a.txt'  # 长期追加；旧 PUT 版 tradelog.txt 不能再追加
    gvar.use_oss_for_state = True
    gvar.position_file = None
    gvar.tradelog_file = None
    gvar.oss_tradelog_batch_active = True
    gvar._oss_tradelog_pending = []

def _oss_read_utf8_body(key):
    '''GET 对象，返回 UTF-8 字符串；404 返回空字符串；其他错误抛出。'''
    requests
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

def _oss_put_ready():
    """距上次 PUT 是否已满间隔，且已过成交后延迟。未就绪则跳过，避免在定时器里 sleep。"""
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

def _oss_put_utf8_body(key, text, content_type):
    """PUT 对象（UTF-8 编码）。调用方须先 _oss_put_ready()。"""
    requests
    if not isinstance(text, str):
        text = '' if text is None else str(text)
    data = text.encode('utf-8')
    hdrs = _oss_sign_v1('PUT', key, content_type)
    hdrs['Content-Length'] = str(len(data))
    try:
        to = float(OSS_HTTP_TIMEOUT_SEC)
    except (TypeError, ValueError):
        to = 12.0
    resp = requests.put(_oss_url(key), headers=hdrs, data=data, timeout=to)
    if resp.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d body=%s' % (key, resp.status_code, resp.text[:200]))
    gvar._oss_last_put_mono = ttime.monotonic()

def _format_write_exception(exc):
    '''把写入失败异常展开为可读单行。'''
    return '%s: %s' % (type(exc).__name__, exc)

def _oss_append_tradelog_line(fragment):
    '''兼容旧名：只入缓冲，禁止在日志路径上 GET/PUT tradelog。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if isinstance(fragment, bytes):
        fragment = fragment.decode('utf-8', errors='replace')
    text = '' if fragment is None else str(fragment)
    if text and not text.endswith('\n'):
        text += '\n'
    gvar._oss_tradelog_pending.append(text)
    gvar._oss_tradelog_flush_deferred = True

def _oss_live_tradelog_batch_begin():
    '''实盘 OSS：开始对本轮定时任务缓冲 tradelog，flush 时只追加上传、不 GET。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return False
    gvar.oss_tradelog_batch_active = True
    return True

def _oss_live_tradelog_batch_end(batch_started):
    if batch_started:
        gvar.oss_tradelog_batch_active = False
        _oss_flush_tradelog_batch()

def _oss_tradelog_append_key():
    '''长期追加同一个对象。旧 tradelog.txt 由普通 PUT 创建，OSS 不允许再 AppendObject。'''
    pre = OSS_OBJECT_PREFIX.strip()
    if not pre.endswith('/'):
        pre += '/'
    return pre + 'tradelog_a.txt'


def _oss_extract_next_append_pos(resp):
    '''从 AppendObject 响应头或错误 XML 取 next position；不 GET 对象正文。'''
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
    hdrs = _oss_sign_v1('POST', key, content_type, subresource=sub)
    hdrs['Content-Length'] = str(len(data))
    try:
        to = float(OSS_HTTP_TIMEOUT_SEC)
    except (TypeError, ValueError):
        to = 12.0
    r = requests.post(_oss_url(key) + '?' + sub, headers=hdrs, data=data, timeout=to)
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
    '''将缓冲 tradelog 追加上传 OSS（不 GET 历史全文）。'''
    _oss_flush_pending_tradelog(force=True)

def _oss_flush_pending_tradelog(force=False):
    '''主线程：合并缓冲 tradelog 追加上传；deal_callback 不直连 HTTP。'''
    if not getattr(gvar, 'use_oss_for_state', False) or gvar.is_backtest:
        return
    if not force and getattr(gvar, 'oss_tradelog_batch_active', False):
        return
    pending = list(getattr(gvar, '_oss_tradelog_pending', None) or [])
    if not pending:
        gvar._oss_tradelog_flush_deferred = False
        return
    if not _oss_put_ready():
        gvar._oss_tradelog_flush_deferred = True
        return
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
                return
        else:
            print('[OSS] flush tradelog APPEND 失败:', e)
            gvar._oss_tradelog_flush_deferred = True
            return
    gvar._oss_tradelog_append_pos = int(nxt)
    gvar._oss_tradelog_pending = []
    gvar._oss_tradelog_flush_deferred = False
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

def _broker_available_cash():
    try:
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        return max(0.0, float(getattr(account, 'm_dAvailable', 0) or 0))
    except Exception:
        return 0.0

def _oss_buy_budget_cash(broker_available=None):
    '''OSS 实盘买入预算：min(柜台可用, OSS._available_cash)×POSITION_CASH_PCT×0.999，不设 ACCOUNT_MONEY 上限。'''
    if broker_available is None:
        broker_available = _broker_available_cash()
    oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', 0) or 0))
    base = min(float(broker_available), oss_cash)
    return 0.999 * base * float(POSITION_CASH_PCT)

def _seed_ledger_cash_from_broker():
    gvar.strategy_position = {}
    cash = _broker_available_cash()
    gvar.strategy_available_cash = cash if cash > 0 else float(ACCOUNT_MONEY)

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
        ts = pos_info.get('trs_stop')
        if ts is not None:
            try:
                entry['trs_stop'] = round(float(ts), 4)
            except (TypeError, ValueError):
                pass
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
        ts = info.get('trs_stop')
        if ts is not None:
            try:
                entry['trs_stop'] = round(float(ts), 4)
            except (TypeError, ValueError):
                pass
        to_save[code] = entry
    return _position_json_blob(to_save)

def _oss_put_position_if_changed(to_save):
    blob = _position_json_blob(to_save)
    if blob == getattr(gvar, '_oss_position_last_blob', None):
        return False
    try:
        _oss_put_utf8_body(gvar.oss_key_position, blob, 'application/json; charset=utf-8')
    except Exception as e:
        log_info('[OSS] PUT position.json 失败（稍后重试）: %s' % _format_write_exception(e))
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
        log_info('[OSS] 查询委托列表失败 %s' % e)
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

def _live_has_pending_strategy_buys():
    return _live_has_pending_strategy_orders(code_set={SYMBOL}, direction='BUY')

def _live_wait_after_buy_order():
    '''买入 passorder 后轮询未结委托，直至了结或超时。'''
    if gvar.is_backtest:
        return
    try:
        init_sleep = max(0.0, float(LIVE_ORDER_INITIAL_SLEEP_SEC))
    except (TypeError, ValueError):
        init_sleep = 0.3
    if init_sleep > 0:
        ttime.sleep(init_sleep)
    try:
        max_wait = max(0.5, float(LIVE_POST_BUY_ORDER_WAIT_SEC))
    except (TypeError, ValueError):
        max_wait = 20.0
    try:
        poll = max(0.1, float(LIVE_ORDER_POLL_SEC))
    except (TypeError, ValueError):
        poll = 0.5
    deadline = ttime.time() + max_wait
    logged = False
    while ttime.time() < deadline:
        pending = _live_has_pending_strategy_buys()
        if pending is None:
            log_info('[OSS] 委托查询不可用，额外等待 3s 后继续（买入）')
            ttime.sleep(3.0)
            return
        if not pending:
            ttime.sleep(0.2)
            return
        if not logged:
            log_info(
                '[OSS] 买入委托未了结，轮询等待（最长 %.0fs，每 %.1fs）…' % (max_wait, poll)
            )
            logged = True
        ttime.sleep(poll)

def _live_wait_for_buy_ledger_sync():
    '''委托已了结后等待 deal_callback 刷新 OSS 内存账本，再判定是否成交。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if _position_volume() > 0:
        gvar._oss_await_buy_ledger = False
        return
    try:
        max_wait = max(0.5, float(LIVE_POST_DEAL_LEDGER_WAIT_SEC))
    except (TypeError, ValueError):
        max_wait = 5.0
    deadline = ttime.time() + max_wait
    logged = False
    while ttime.time() < deadline:
        if _position_volume() > 0:
            gvar._oss_await_buy_ledger = False
            ttime.sleep(0.2)
            log_info('[OSS] 成交回报已更新内存账本')
            return
        if not logged:
            log_info(
                '[OSS] 委托已了结，等待 deal_callback 刷新账本（最长 %.0fs）…' % max_wait
            )
            logged = True
        ttime.sleep(0.1)
    log_info('[OSS] 等待成交回报超时，position.json 仍延迟写入')

def flush_deferred_oss_position(ContextInfo, log_pending_defer=False):
    """2s 主线程：先写 position（限速+成交后延迟），同一轮不写 tradelog。"""
    if getattr(gvar, 'is_backtest', False):
        return
    if not getattr(gvar, 'use_oss_for_state', False):
        return
    if getattr(gvar, '_oss_flush_busy', False):
        return
    gvar._oss_flush_busy = True
    wrote_pos = False
    try:
        if getattr(gvar, '_oss_position_deferred', False):
            pending = _live_has_pending_strategy_orders()
            if pending is None:
                return
            if pending:
                return
            if getattr(gvar, '_oss_await_buy_ledger', False) and _position_volume() <= 0:
                return
            if not _oss_put_ready():
                return
            try:
                to_save = _collect_strategy_position_dict()
                if _oss_put_position_if_changed(to_save):
                    gvar._oss_position_deferred = False
                    wrote_pos = True
                    log_info('[OSS] 已写入 position.json key=%s cash=%.2f pos=%s' % (
                        gvar.oss_key_position,
                        float(getattr(gvar, 'strategy_available_cash', 0)),
                        {k: v for k, v in (gvar.strategy_position or {}).items() if not _reserved_position_key(k)},
                    ))
                else:
                    gvar._oss_position_deferred = False
            except Exception as e:
                log_info('[OSS] 延迟刷新 position.json 失败（稍后重试）: %s' % e)
                return
        if wrote_pos:
            gvar._oss_tradelog_flush_deferred = True
            return
        if getattr(gvar, 'oss_tradelog_batch_active', False):
            return
        pending_logs = list(getattr(gvar, '_oss_tradelog_pending', None) or [])
        if pending_logs or getattr(gvar, '_oss_tradelog_flush_deferred', False):
            try:
                _oss_flush_pending_tradelog(force=True)
            except Exception as e:
                print('[OSS] flush tradelog 异常: %s' % _format_write_exception(e))
    finally:
        gvar._oss_flush_busy = False
def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.long_stop_trs = None
    gvar.ohlcv_fetch_diag = False
    gvar.bar_time_warned = False
    gvar._k012_warned_barpos_ts = False
    gvar._k012_skip_prior_day_logged = False
    gvar._hold_block_log_date = None
    gvar.last_sell_bar_dt = None
    gvar._oss_tradelog_append_pos = 0
    gvar._oss_tradelog_append_ymd = ''

    if gvar.is_backtest:
        log_info(
            '[%s] 回测 %s K012-30m 资金=%s 模式=%s HHV开关=%s 容差=%.4f TRS千分=%d BAR_PERIOD=%s 回测限价=收盘价'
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
            '[%s]请确认：QMT 回测主图周期已设为「30 分钟」，与 BAR_PERIOD=%s 一致，否则与实盘/指标频率不对齐。'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('实盘 K012-30m 仅做多 %s' % SYMBOL)
        log_info(
            '[%s] 15:00 收盘 K 实盘走盘后定价 prType=49，窗口 %s~%s'
            % (SCRIPT_VERSION, AFTER_HOURS_FIX_START.strftime('%H:%M'), AFTER_HOURS_FIX_END.strftime('%H:%M'))
        )
        log_info(
            '[%s] 请确认：运行本策略的图表周期为「30 分钟」，与 BAR_PERIOD=%s 一致。'
            % (SCRIPT_VERSION, BAR_PERIOD)
        )
        log_info('[%s] 重启按墙上时钟补今日已收盘30m打日志；隔夜K不交易' % SCRIPT_VERSION)
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        _restore_trs_stop_on_init(ContextInfo)
        handle_history_orders(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_k012_30m', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', rt)
        try:
            _oss_flush_pending_tradelog()
        except Exception as e:
            print('[OSS] init tradelog flush:', e)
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
        log_info('[OSS] init 恢复 trs_stop=%.4f（账本=%s 锚价=%s）' % (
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

def _parse_bar_dt(dt_str):
    s = str(dt_str or '').replace('-', '').replace(' ', '').replace(':', '')
    if len(s) < 14:
        return None
    try:
        return datetime.strptime(s[:14], '%Y%m%d%H%M%S')
    except Exception:
        return None

def _live_expected_completed_30m_ts(now=None):
    '''按交易时段推算今日最后一根已收盘 30m。10:00 前返回 None（不用昨日 15:00）。'''
    now = now or datetime.now()
    t = now.time()
    d = now.strftime('%Y%m%d')
    if t < time(10, 0):
        return None
    if t < time(10, 30):
        return d + '100000'
    if t < time(11, 0):
        return d + '103000'
    if t < time(11, 30):
        return d + '110000'
    if t < time(13, 30):
        return d + '113000'
    if t < time(14, 0):
        return d + '133000'
    if t < time(14, 30):
        return d + '140000'
    if t < time(15, 0):
        return d + '143000'
    return d + '150000'


def _last_completed_bar_dt_str(df, now=None):
    '''取已收盘 30m：now >= K 结束时刻。实盘只要今天的 K。'''
    if df is None or len(df) < 1:
        return None
    now = now or datetime.now()
    today = now.strftime('%Y%m%d')
    live = not getattr(gvar, 'is_backtest', False)
    for ix in reversed(list(df.index)):
        ts = _bar_index_to_dt_str(ix)
        dt = _parse_bar_dt(ts)
        if dt is None:
            continue
        if now < dt:
            continue
        if live and dt.strftime('%Y%m%d') < today:
            return None
        return ts
    return None

def _trim_ohlcv_to_end(df, end_ts):
    if df is None or getattr(df, 'empty', True) or not end_ts:
        return df
    end_ts = str(end_ts).replace('-', '').replace(' ', '').replace(':', '')[:14]
    keep = []
    for ix in df.index:
        ts = _bar_index_to_dt_str(ix) or ''
        ts = str(ts).replace('-', '').replace(' ', '').replace(':', '')[:14]
        if ts and ts <= end_ts:
            keep.append(ix)
    if not keep:
        return df
    return df.loc[keep]

def _bar_end_time_str(ContextInfo):
    '''
    回测：当前 barpos 对应 K 线结束时刻。
    实盘：今日最后一根已收盘 30m；行情若停在昨收，用墙上时钟槽位补 10:00/10:30/11:00…。
    10:00 前不回退 barpos，避免把昨日 15:00 当当根。
    '''
    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    if not gvar.is_backtest:
        now = datetime.now()
        expected = _live_expected_completed_30m_ts(now)
        try:
            end_s = expected or now.strftime('%Y%m%d%H%M%S')
            df_q = _fetch_ohlcv(ContextInfo, end_s, div_type, 96)
            last_today = _last_completed_bar_dt_str(df_q, now) if df_q is not None else None
            if last_today:
                return last_today
            if expected:
                return expected
            return None
        except Exception as e:
            if not gvar.bar_time_warned:
                gvar.bar_time_warned = True
                log_info('实盘 _bar_end_time_str 取行情末根异常: %s' % e)
            return expected
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        out = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
        if (not gvar.is_backtest) and (not getattr(gvar, '_k012_warned_barpos_ts', False)):
            gvar._k012_warned_barpos_ts = True
            log_info(
                '[%s] 实盘：K 线时间戳来自 barpos（行情 get_market_data_ex 未返回末根）。'
                '请把策略主图改为 30 分钟并确保 %s 的 %s 数据可订阅。'
                % (SCRIPT_VERSION, SYMBOL, BAR_PERIOD)
            )
        return out
    except Exception:
        return None

def _passorder_price_type_px(ref_close_px):
    """
    回测：限价 = 当前 K 线收盘价（3 位小数），与 BAR_PERIOD（本配置 30m）棒结束时刻撮合一致。
    实盘：仍用对手价 -1，便于即时成交。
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
            log_info('get_market_data_ex 有返回但无匹配品种：keys=%s 期望=%s' % (list(data.keys())[:8], SYMBOL))
        return None
    return _sort_df_time_asc(df)

def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_once_k012(ContextInfo)


def on_timer_k012_30m(ContextInfo):
    if gvar.is_backtest:
        return
    batch = _oss_live_tradelog_batch_begin()
    try:
        _try_execute_after_hours_live(ContextInfo)
        now_t = datetime.now().time()
        morning_close = time(11, 30) <= now_t < time(11, 35)
        if is_trading_time() or _is_after_hours_fix_window() or morning_close:
            _run_once_k012(ContextInfo)
    finally:
        if batch:
            gvar.oss_tradelog_batch_active = False
            gvar._oss_tradelog_flush_deferred = True


def _norm_symbol_for_position(code, ex):
    '''与 SYMBOL(159949.SZ) 比较用，统一 XSHE/XSHG。'''
    exu = str(ex).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    return ('%s.%s' % (code, exu)).upper()

def _strategy_store_key():
    return SYMBOL

def _position_cost_from_api(p):
    '''柜台持仓对象上尝试取成本/市值，用于禁止文件IO时初始化 buy_cost。'''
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
    if getattr(gvar, 'use_oss_for_state', False):
        budget = _oss_buy_budget_cash()
    elif ACCOUNT_MODE.upper() == 'MONEY':
        budget = 0.999 * _broker_available_cash() * float(POSITION_CASH_PCT)
    else:
        try:
            account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            budget = 0.999 * bal * min(abs(float(ACCOUNT_RATIO)), 1.0) * float(POSITION_CASH_PCT)
        except Exception:
            budget = 0.0
    return int(budget / px_f / 100) * 100

def _get_strategy_buy_cost():
    '''策略记账：累计买入成本（元），不含浮盈；由成交回报增减。'''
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
    """Trading sessions in (buy_d, cur_d] (含当前日)；当日日K缺失时按已开盘会话补计1。"""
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
            # 日K完全不可用：本函数仅在交易日盘中被调用，(buy_d, cur_d] 至少含当前日
            return 1
        cnt = 0
        cur_counted = False
        for ix in df.index:
            dk = _date_key_from_market_index(ix)
            if dk and buy_d < dk <= cur_d:
                cnt += 1
                if dk == cur_d:
                    cur_counted = True
        if not cur_counted:
            # 盘中重启当日日K未就绪（实盘 2026-09-23 案例：返回止于昨日，cnt 少 1，
            # T+2 止损被错误推迟一天）；当前日必为交易日，补计 1
            cnt += 1
        return cnt
    except Exception:
        return 0

def _sell_min_hold_ok(ContextInfo, dt_str=None):
    """T+2 sell hold: MIN_TRADING_SESSIONS_AFTER_BUY trading sessions after buy."""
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

def _mark_sell_bar(dt_str):
    if dt_str:
        gvar.last_sell_bar_dt = str(dt_str)

def _buy_blocked_after_sell_same_bar(dt_str):
    ls = getattr(gvar, 'last_sell_bar_dt', None)
    return bool(ls and dt_str and str(ls) == str(dt_str))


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
                _raise_long_stop_trs(trs_stop_long_anchor(close_px), log_raise=True)
        elif action == 'sell' and int(sell_vol or 0) >= 100:
            _sell_all(ContextInfo, int(sell_vol), reason, close_px, after_hours_fix=False)
            _mark_sell_bar(signal_bar)
            _clear_long_stop_trs()
        return
    if _is_after_hours_fix_window():
        _execute_after_hours_order(ContextInfo, action, reason, close_px, sell_vol, signal_bar=signal_bar)
    else:
        _queue_after_hours_order(action, reason, signal_bar, close_px, sell_vol)


def _execute_after_hours_order(ContextInfo, action, reason, close_px, sell_vol=0, signal_bar=None):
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
            _mark_position_buy_date(_trade_date_key_from_dt_str(signal_bar or gvar.last_bar_time))
            _raise_long_stop_trs(trs_stop_long_anchor(px_f), log_raise=True)
    elif action == 'sell':
        vol = int(sell_vol or 0)
        if vol >= 100:
            _sell_all(ContextInfo, vol, reason, px_f, after_hours_fix=True)
            _mark_sell_bar(signal_bar or gvar.last_bar_time)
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
        signal_bar=pending.get('signal_bar'),
    )
    pending['executed'] = True


def _run_once_k012(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if (not gvar.is_backtest) and _parse_bar_dt(dt_str) is not None:
        bar_d = _parse_bar_dt(dt_str).strftime('%Y%m%d')
        if bar_d < datetime.now().strftime('%Y%m%d'):
            if not getattr(gvar, '_k012_skip_prior_day_logged', False):
                gvar._k012_skip_prior_day_logged = True
                log_info('[%s] 跳过隔夜K %s，等待今日已收盘30m' % (SCRIPT_VERSION, dt_str))
            return
    if gvar.last_bar_time == dt_str:
        return

    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    need = _min_bars()
    df0 = _fetch_ohlcv(ContextInfo, dt_str, div_type, max(need, 400))
    if (not gvar.is_backtest) and df0 is not None:
        df0 = _trim_ohlcv_to_end(df0, dt_str)
    if df0 is None or len(df0) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            got = len(df0) if df0 is not None else 0
            log_info('K012 数据不足 need=%d got=%s BAR_PERIOD=%s code=%s' % (need, got, BAR_PERIOD, CODE_LIST))
            log_info(
                '排障：①回测/主图须选「30分钟」与 BAR_PERIOD=30m 一致。'
                '②在数据管理器中补充 159622 的 30m 历史。③上市日前无数据。④品种代码与 CODE_LIST 一致。'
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

    # ---- v1.9 深跌反弹通道：长跌后不等短VWAP爬上长VWAP，收复短VWAP+更强突破即提前入场 ----
    # 与主通道 OR；仅空仓时经 long_cond 参与开仓判定，卖出/止损逻辑完全不受影响
    rebound_ok = False
    rebound_lane = ''  # 'ARMED'=v1.9 原通道；'OPEN'=v2.0 新通道
    if REBOUND_LANE_ENABLED and USE_HHV_BREAKOUT:
        deep_bars = int(K012Params.REBOUND_DEEP_BARS)
        up_k = max(1, int(K012Params.REBOUND_SV_UP_K))
        rng2 = max(2, int(K012Params.REBOUND_RANGE_LENGTH))
        # 连续收盘低于长VWAP的根数（从当根往回数；long_v NaN 比较得 False，不影响）
        below = (df['close'] < long_v)
        streak = 0
        for bv in below.values[::-1]:
            if bool(bv):
                streak += 1
            else:
                break
        # ① ARMED 通道（v1.9 原语义）：当根仍收在长VWAP下方
        armed_ok = (streak >= deep_bars)
        # ② OPEN 通道（v2.0 新增）：价格深度背景 + 首次收复长VWAP + 解锁窗；
        #   深度背景不受 streak 归零影响——修复「站上长线通道即锁死」缺陷
        open_ok = False
        if REBOUND_OPEN_ENABLED:
            dw = max(2, int(K012Params.REBOUND_OPEN_DEPTH_WINDOW))
            dpct = float(K012Params.REBOUND_OPEN_DEPTH_PCT)
            ob = max(1, int(K012Params.REBOUND_OPEN_BARS))
            if dpct > 0 and len(df) >= dw + ob + 2:
                below_all = below.fillna(False).astype(bool)
                above_all = (~below_all) & np.isfinite(long_v.values)
                cross_up = np.zeros(len(df), dtype=bool)
                cross_up[1:] = above_all.values[1:] & below_all.values[:-1]
                min_c = df['close'].rolling(dw, min_periods=1).min()
                dep = (long_v - min_c) / long_v * 100.0
                dep_prev = dep.shift(1)
                vc = pd.Series(cross_up, index=df.index) & (dep_prev >= dpct)
                open_win = vc.rolling(ob, min_periods=1).max().astype(bool)
                open_ok = bool(open_win.iloc[-1])
        if armed_ok or open_ok:
            sv_now = float(short_v.iloc[-1])
            sv_ref = float(short_v.iloc[-(up_k + 1)])
            reclaim_ok = (close_px > sv_now) and (sv_now > sv_ref)
            hhv2_prev = float(df['high'].iloc[-(rng2 + 1): -1].max())
            rebound_ok = reclaim_ok and (close_px > hhv2_prev * (1.0 - HHV_BREAKOUT_REL_EPS))
            if rebound_ok:
                rebound_lane = 'OPEN' if (open_ok and not armed_ok) else 'ARMED'
    rebound_only = rebound_ok and not long_cond  # 反弹通道独立触发（主通道未同时满足）
    if rebound_only:
        long_cond = True

    pos_vol = _position_volume()
    if LOG_EACH_30M_CLOSE:
        log_info(
            '[%s] %s 30m收盘 开多=%s | 短≥长=%s 突破=%s 反弹通道=%s 收=%.3f 持仓=%d'
            % (SCRIPT_VERSION, dt_str, long_cond, trend_ok, breakout_ok, (rebound_lane if rebound_lane else rebound_ok), close_px, int(pos_vol or 0))
        )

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
                        '[%s] 跟踪止损暂缓：买入日%s 当前%s 已过%d个交易日(须%d,T+1不可卖)'
                        % (SCRIPT_VERSION, buy_d, cur_d, sess, need)
                    )

    pos_vol = _position_volume()
    if pos_vol <= 0:
        _clear_long_stop_trs()

    if long_cond and pos_vol <= 0:
        if _buy_blocked_after_sell_same_bar(dt_str):
            log_info('[%s] %s 卖出当根不买，跳过开仓' % (SCRIPT_VERSION, dt_str))
        else:
            open_reason = _k012_open_reason_short(gc, trend_ok, breakout_ok)
            if rebound_only:
                _rb_reason = '深跌反弹收复长线' if rebound_lane == 'OPEN' else '深跌反弹收复短VWAP'
                open_reason = _rb_reason + ('+' + open_reason if open_reason != '开多' else '')
            log_info('%s 开仓 %s' % (dt_str, open_reason))
            gvar.last_order_reason = open_reason
            if _is_session_close_bar(dt_str):
                _submit_close_bar_order(ContextInfo, 'buy', open_reason, dt_str, close_px)
            else:
                _try_buy(ContextInfo, close_px)
                if gvar.is_backtest:
                    if _position_volume() > 0:
                        _mark_position_buy_date(_trade_date_key_from_dt_str(dt_str))
                        _raise_long_stop_trs(trs_stop_long_anchor(close_px), log_raise=True)
                elif getattr(gvar, 'use_oss_for_state', False):
                    log_info('[%s] 买入委托已提交；成交回报只更新内存，OSS 延迟写入' % SCRIPT_VERSION)
                else:
                    if _position_volume() > 0:
                        _mark_position_buy_date(_trade_date_key_from_dt_str(dt_str))
                        _raise_long_stop_trs(trs_stop_long_anchor(close_px), log_raise=True)
                    else:
                        pending_buy = _live_has_pending_strategy_buys()
                        if pending_buy:
                            log_info('[%s] 买入委托已提交，等待成交回报更新账本' % SCRIPT_VERSION)
                        elif pending_buy is None:
                            log_info('[%s] 买入委托已提交，委托状态未知，请查柜台/OSS' % SCRIPT_VERSION)
                        else:
                            log_info('[%s] 买入未成交或持仓仍为0' % SCRIPT_VERSION)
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
        cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
    else:
        if ACCOUNT_MODE.upper() == 'MONEY':
            if getattr(gvar, 'use_oss_for_state', False):
                cash = _oss_buy_budget_cash(available)
            else:
                cash = 0.999 * float(available) * float(POSITION_CASH_PCT)
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
    if cash <= 0:
        if getattr(gvar, 'use_oss_for_state', False) and not gvar.is_backtest:
            log_info('[%s] 买入跳过：可用资金不足 OSS=%.0f 柜台=%.0f' % (
                SCRIPT_VERSION,
                float(getattr(gvar, 'strategy_available_cash', 0) or 0),
                float(available),
            ))
        else:
            log_info('[%s] 买入跳过：可用资金不足' % SCRIPT_VERSION)
        return
    volume = int(cash / px_f / 100) * 100
    if volume < 100:
        log_info('[%s] 买入跳过：不足一手' % SCRIPT_VERSION)
        return
    if after_hours_fix and (not gvar.is_backtest):
        prt, prx = PRTYPE_AFTER_FIX, round(px_f, 3)
        px_note = ' 盘后定价(prType=49) 收盘价=%.3f' % float(prx)
    else:
        prt, prx = _passorder_price_type_px(px_f)
        px_note = ''
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    if not gvar.is_backtest:
        if getattr(gvar, 'use_oss_for_state', False):
            log_info('[%s] 买入委托 %d股 预算≈%.0f OSS可用=%.0f 柜台=%.0f%s' % (
                SCRIPT_VERSION, volume, cash,
                float(getattr(gvar, 'strategy_available_cash', 0) or 0),
                float(available), px_note))
            gvar._oss_await_buy_ledger = True
        else:
            log_info('[%s] 买入委托 %d股 预算≈%.0f%s' % (SCRIPT_VERSION, volume, cash, px_note))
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
def log_info(message):
    print(message)
    if not _persist_tradelog_needed():
        return
    try:
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        log_message = '[%s] %s\n' % (timestamp, message)
        if getattr(gvar, 'use_oss_for_state', False):
            gvar._oss_tradelog_pending.append(log_message)
        elif gvar.tradelog_file is not None:
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write(log_message)
    except Exception as e:
        print('写日志失败: %s' % _format_write_exception(e))
def init_strategy_files():
    if gvar.is_backtest:
        return
    if OSS_STRATEGY_STATE_ENABLED:
        try:
            _init_oss_for_strategy()
            oss_mode = '本地代理 %s' % OSS_HTTP_PROXY_URL if OSS_HTTP_PROXY_ENABLED else '直连 %s' % OSS_ENDPOINT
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
        log_info('禁止文件IO，不写本地持仓/日志')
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
                    '[OSS] 云端尚无 position.json，将用柜台可用资金初始化 key=%s'
                    % (gvar.oss_key_position,)
                )
                _seed_ledger_cash_from_broker()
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
                    gvar.strategy_available_cash = _broker_available_cash() or float(ACCOUNT_MONEY)
            else:
                gvar.strategy_available_cash = _broker_available_cash() or float(ACCOUNT_MONEY)
                log_info('[OSS] position.json 未含 _available_cash，已按柜台可用 %.2f 初始化' % float(gvar.strategy_available_cash))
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
                ts = info.get('trs_stop')
                if ts is not None:
                    try:
                        entry['trs_stop'] = round(float(ts), 4)
                    except (TypeError, ValueError):
                        pass
                gvar.strategy_position[code] = entry
            gvar._oss_position_last_blob = new_blob
            log_info('[OSS] 加载策略持仓成功: %s _available_cash=%.2f' % (
                {k: v for k, v in gvar.strategy_position.items() if not _reserved_position_key(k)},
                gvar.strategy_available_cash,
            ))
        except Exception as e:
            log_info('[OSS] 加载策略持仓失败: %s' % e)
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
                log_info('[OSS] 已写入 position.json key=%s cash=%.2f pos=%s' % (
                    gvar.oss_key_position,
                    float(getattr(gvar, 'strategy_available_cash', 0)),
                    {k: v for k, v in (gvar.strategy_position or {}).items() if not _reserved_position_key(k)},
                ))
        except Exception as e:
            log_info('[OSS] save_strategy_position PUT 失败: %s' % e)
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
        log_info('[OSS] 跳过柜台持仓校验；持仓与 _available_cash 均以 OSS position.json 为准')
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
            log_info('[%s] 成交回报 价格无效，仍按数量更新' % SCRIPT_VERSION)
        update_strategy_position(
            code, d, vol, px,
            trade_date=getattr(dealInfo, 'm_strTradeDate', None),
        )
        rs = (getattr(gvar, 'last_order_reason', '') or '').strip() or ('买' if d == 'BUY' else '卖')
        side = '买入' if d == 'BUY' else '卖出'
        log_info('成交回报 %s %d股 @%.3f | %s' % (side, vol, px, rs))
        if vol > 0:
            try:
                delay = max(0.0, float(OSS_PUT_AFTER_DEAL_SEC))
            except (TypeError, ValueError, NameError):
                delay = 60.0
            gvar._oss_put_after_deal_mono = ttime.monotonic() + delay
        if d == 'BUY' and vol > 0:
            gvar._oss_await_buy_ledger = False
            if px > 0 and gvar.long_stop_trs is None:
                _raise_long_stop_trs(trs_stop_long_anchor(px), persist=True, log_raise=False)
    except Exception as e:
        log_info('[%s] deal_callback 异常: %s' % (SCRIPT_VERSION, e))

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
    if st['volume'] <= 0:
        if 'trs_stop' in st:
            del st['trs_stop']
        del gvar.strategy_position[key]
        gvar.long_stop_trs = None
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