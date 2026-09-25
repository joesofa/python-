#encoding:gbk
'''
策略：ETF效率动量轮动策略V2（回测实盘一体版）
开发者：公众号【量化君也】
微信WeChat：quantman01
风险提示：市场有风险，投资需谨慎。
所有策略思路和策略源码仅供参考和学习，不构成投资建议，
策略回测仅代表历史收益，不代表未来收益。

【止损】跟踪止损 STRATEGY_TRS_STOP_PCT / TRS_STOP_PCT_BY_CODE（默认 5%）：用 TRS_STOP_BAR_PERIOD（5m）收盘价上移 trs_stop 锚点；**须连续 TRS_STOP_CONSECUTIVE_CLOSE_BARS（默认 2）根 5m K 线收盘价均 ≤ trs_stop 才卖出**（不用 low 单根触发）。与动量日 K 排名解耦；实盘止损破线检查 **5nMinute**；**trs_stop 抬价写 OSS 账本 30nMinute（仅新高时 PUT）**；委托/OSS 刷新仍为 5s/2s。
实盘 restart：init 加载 OSS 后对持仓 trs_stop = max(OSS 值, 现价×(1-pct))；盘中每 30 分钟按 5m 收盘抬价，**仅当 trs_stop 创新高时**写入 position.json。**实盘取价用 dividend_type=none（不复权）**，与成交价/OSS 止损价同一尺度。

【OSS 账本仓位】实盘启用 OSS 时：持仓/现金账本由 deal_callback 按成交更新；轮动买入须**柜台可用≥OSS._available_cash+本轮预估卖出额**后再委托；预算=min(柜台, 账本)×0.999。写 OSS position.json 须等未结委托结束且 deal_callback 已刷新内存账本；轮动结束先写 position 再写 tradelog，PUT 间隔≥2.5s，避免一创非法 IP。
【实盘卖出价】轮动/止损卖单用指定价（现价×LIVE_SELL_PRICE_DISCOUNT），不用对方最优价；卖单 ORDER_TIMEOUT_SELL 秒未成交则撤单并按最新价重挂。

【动量单标的阈值】MOMENTUM_CEILING_BY_CODE：各代码动量（%）超过该值则轮动卖出、且该次不予买入；自得分排名向下选取「未超各自阈值」的 SELECT_NUM 只。

【v9】实盘 OSS：OBJECT_PREFIX 下 position.json / tradelog.txt；纯 HTTP + OSS V1 签名（HMAC-SHA1），无需 oss2。
【v12 OSS账本仓位】由 moss 版另存：去除手工仓保护；实盘不读柜台持仓；买卖以 OSS position.json 为准（见上）。
【与本地版对齐】交易参数、候选池、轮动/回测/实盘资金逻辑与 `20260513_v12_ETF动量轮动5m本地版.py` 一致；`STRATEGY_NAME` 仍为全英文以便柜台备注与 OSS 前缀一致；仅持久化走 OSS（及禁 IO 时的路径策略）。
【v30】基于 v25：动量下降退出触发仍为 **momentum_delta < -1**；退出后**按 score 名次**选仓——若退出的是得分第1则选得分第2，否则选得分第1；**不看 delta/momentum 排名**。普通轮动/空仓买等同 v25。
【v35】基于 v30：实盘 **30min** 按 5m 收盘抬升 trs_stop，**仅创新高时**写 OSS position.json；止损破线检查仍 **5min**；init 仍 max(OSS, 现价×(1-pct)) 重算。
【v36】基于 v35：30min 抬价改用 **max(tick最新价, tick最高, 5m收盘)**；增加抬价/OSS 诊断日志；PUT 失败置延迟写入重试；**init 重算 trs_stop 后同步写 OSS**。
【v36.1】基于 v36：轮动卖单了结后**轮询柜台 m_dAvailable，直至≥账本买入预算**再下买单；超时仍不足则本轮跳过买入（同 v31）。
【v36.2】基于 v36.1：修复轮动 finally 过早清空 _rotation_ledger_sold/bought，导致 2s 定时器跳过账本对齐检查、先写入旧持仓再写正确持仓的双 PUT 问题。
【v36.4】基于 v36.2：买卖委托了结后不再轮询等待 deal_callback；成交完成后延迟 LIVE_ROTATION_OSS_FLUSH_DELAY_SEC（默认10s）再写 OSS position.json，避免轮动线程内立刻 PUT 与 2s 定时器叠加以致一创非法 IP。deal_callback 仍只更新内存、不写 OSS。
【v36.5】修复 09:35 日 K 未收盘时 get_previous_nth_trading_date 越界导致轮动无列表；算分失败不再标记今日已轮动。
【v36.7】tradelog 长期追加同一个 tradelog_a.txt，禁止 GET 历史全文；旧 tradelog.txt 是普通 PUT 对象不能再 Append。position.json 仍 GET+PUT，成交后延迟 1 分钟同 v36.6。
【v36.8】基于 v36.7（2026-09-20 回测日志诊断落地，反事实引擎 J4 方案）：①市场过滤增加下跌侧——HS300近6日收益率 < -MARKET_FILTER_DOWN_RETURN_THRESHOLD(1.5%) 时目标空仓（原仅 |x|<0.2% 防震荡不防下跌，8/26 六日-3.99% 仍满仓致回撤扩大）；②买入新鲜度门控——新买入标的须 近FRESHNESS_MOM_DAYS(10)日动量 >= BUY_FRESHNESS_GATE_RATIO(0.3)×20日动量（拦截“20日动量榜首但近10日已衰减”的追高买点，8月86.4%买入处于衰减段）；③跟踪止损 5.0%→3.5%（STRATEGY_TRS_STOP_PCT 与 TRS_STOP_PCT_BY_CODE 同步）。N_DAYS=20、T-1取数、09:35轮动节奏一律不动；门控只在买入时拦截（当日空仓、不换下一名），动量不可用同样拦截。引擎对照(2026-01~09)：总收益+77.6%（基线+89.4%），最大回撤-9.2%（基线-16.0%），8-9月回撤-6.9%（基线-12.9%）。
【v36.6】成交后延迟 1 分钟再 PUT OSS 账本（OSS_PUT_AFTER_DEAL_SEC=60 / LIVE_ROTATION_OSS_FLUSH_DELAY_SEC=60）；deal_callback 只更新内存；PUT 间隔未到则跳过而非 sleep。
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
from urllib.parse import quote as _quote, urlparse as _urlparse
import socket
import requests
from sklearn.linear_model import LinearRegression

# ===========参数设置==================
# 资金账号，填写自己的股票资金账号
SCRIPT_VERSION = 'ETFMomentumRotation-20260920-v36.8-downside-filter-freshness-trs35'
ACCOUNT_ID = '162011872'
# 账号类型：股票
ACCOUNT_TYPE = 'STOCK'
# 总仓位模式：打算用多少钱跑这个策略，可选值为MONEY和RATIO
# MONEY-按固定金额，不会随着账户资金变化而变化
# RATIO-按占整个账户的比例，会随着账户资金变化而变化
ACCOUNT_MODE = 'MONEY'
# 按固定金额配置总仓位，ACCOUNT_MODE为MONEY时有效
ACCOUNT_MONEY = 50000 # 15万元
# 按固定比例配置总仓位，ACCOUNT_MODE为RATIO时有效
ACCOUNT_RATIO = 1 # 占整个账户资金的30%，数值在0~1.0之间
# 策略进行交易的时间，格式为HH:MM:SS，必须在交易时间段内
STRATEGY_TRADETIME = '09:35:00' # 轮动下单窗口起始
STRATEGY_TRADETIME_END = '09:40:00' # 轮动下单窗口结束；超过此时间（含重启）不再发轮动买卖单
# 订单超时时间，单位为秒
ORDER_TIMEOUT = 60  # 买单等：超过该秒数未成交则撤单重挂
ORDER_TIMEOUT_SELL = 10  # 卖单：价变快时缩短超时，撤单后按最新价重挂
# 实盘卖出指定价 = 现价 × 本系数（略让价，避免「对方最优」价滞后挂死）
LIVE_SELL_PRICE_DISCOUNT = 0.998
LIVE_SELL_PRICE_TICK = 0.001
# 回测轮动买入：可买资金 = 本系数 ×卖出成交并刷新后的 m_dAvailable（不在此叠加名义卖出额）
BACKTEST_ROTATION_BUY_CASH_FACTOR = 0.999
# 回测：轮动卖出委托后等待秒数，再读账户买新标的（与实盘「先卖再等成交」一致；过短可能 m_dAvailable 未更新）
BACKTEST_POST_SELL_SLEEP_SEC = 0
# 回测按「09:40 交易价×本系数」再按最小价差向上取整，估算可买股数
BACKTEST_BUY_PRICE_PAD = 1.002
# 回测在上述股数上再减多少整手（1=减100股），进一步避免废单
BACKTEST_BUY_LOT_TRIM = 2
# 回测：分给该标的的现金再减这么多「元」后再算股数（含佣金/冻结误差）
BACKTEST_BUY_YUAN_RESERVE = 100.0
# 回测：价格向上取整到的最小价差（A股 ETF 多为 0.001）
BACKTEST_BUY_PRICE_TICK = 0.001
# 实盘：轮动卖出后轮询本策略卖单直至「未结」消失或超时，避免卖未完就买、买单废单
LIVE_ROTATION_POST_SELL_MAX_WAIT_SEC = 10.0
LIVE_ROTATION_POST_SELL_POLL_SEC = 0.5
LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC = 0.5
# 实盘：卖单了结后，轮询柜台 m_dAvailable，直至可覆盖本轮买入预算再下买单
LIVE_ROTATION_WAIT_BROKER_CASH_MAX_SEC = 30.0
LIVE_ROTATION_WAIT_BROKER_CASH_POLL_SEC = 0.5
# 实盘：轮动买入后轮询本策略买单直至「未结」消失或超时，再刷 OSS position.json
LIVE_ROTATION_POST_BUY_MAX_WAIT_SEC = 30.0
LIVE_ROTATION_POST_BUY_POLL_SEC = 0.5
LIVE_ROTATION_POST_BUY_INITIAL_SLEEP_SEC = 0.3
# 策略相关文件的本地存储根路径（仅 BROKER_FORBIDS_FILE_IO=False 且 OSS 未启用时使用）
_LOCAL_STRATEGY_ROOT = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users'
# 券商禁止本地文件读写时设为 True（不写日志文件、不读写持仓文件，持仓改为从柜台接口实时获取）
BROKER_FORBIDS_FILE_IO = True

# ---------- 阿里云 OSS：position.json GET+PUT；tradelog 长期追加 tradelog_a.txt ----------
# 风险提示：密钥写源码易泄露，勿提交公共仓库；泄漏后请 RAM 禁用并轮换。
# 纯 HTTP + OSS V1 签名（HMAC-SHA1），无需 oss2，兼容 QMT 沙箱（禁止文件IO）。
OSS_STRATEGY_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
# 虚拟托管格式：https://{bucket}.oss-{region}.aliyuncs.com（不要用 Access Point endpoint）
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
# 默认直连 OSS（HTTPS 443）。仅当 QMT 拦截外网 requests 时再改为 True，并启动本机 oss_proxy。
OSS_HTTP_PROXY_ENABLED = False
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'  # 仅 OSS_HTTP_PROXY_ENABLED=True 时生效；须 127.0.0.1，勿用局域网 IP
# requests 读写 OSS 超时（秒）；成交回报线程内不宜长阻塞
OSS_HTTP_TIMEOUT_SEC = 12
# 两次 OSS PUT 最小间隔（秒）；一创 QMT 短时间多次外网请求易判「非法 IP」
OSS_PUT_MIN_INTERVAL_SEC = 2.5
# 轮动：委托已了结后，延迟这么多秒再把内存账本写入 OSS position.json（避免立刻 PUT 触发非法 IP）
OSS_PUT_AFTER_DEAL_SEC = 60.0  # 任意成交回报后延迟再写 position.json
LIVE_ROTATION_OSS_FLUSH_DELAY_SEC = 60.0
# 对象前缀，末尾须为「/」，与 userdata 下一级目录同名便于对照
OSS_OBJECT_PREFIX = 'ETFMomentumRotationStrategyV3/'
# 策略名称（QMT 委托备注、ORDER 过滤、deal_callback 前缀）：须与历史一致请保持英文；勿含下划线、空格
STRATEGY_NAME = 'ETFMomentumRotationStrategyV3'
# 候选池ETF列表
CODE_LIST = [
    '159949.SZ',  # 创业板ETF，代表成长
    '513100.SH',  # 纳指ETF，代表外盘
    '518880.SH',   # 黄金ETF，代表商品
    '159928.SZ',   #消费
    '516510.SH',   #云计算
    '515980.SH',   #人工智能
    '512710.SH',   #军工龙头
    '515880.SH',   #通信
    '588000.SH',   #科创50
    '515790.SH',   #光伏
    '515630.SH',   #证保
    '159869.SZ',   #游戏
    '159796.SZ',   #电池
    '562800.SH',   #稀有金属
    '159766.SZ',   #旅游
    '159851.SZ',   #金融科技
    '562500.SH',   #机器人
    '588200.SH',   #科创芯片
    '562550.SH',   #电力
    '159865.SZ',   #畜牧
    '159622.SZ',   #创新药
]
# 动量和效率系数计算长度
N_DAYS = 20
# 持仓动量下降退出：momentum_delta = 当前动量 - 前一交易日动量；小于该阈值才卖出
MOMENTUM_DROP_EXIT_THRESHOLD = -1.0
# v30：持仓动量下降退出后按 score 名次选仓（见 _select_after_momentum_drop_by_score_rank）；本常量 v30 未使用，保留与 v25 参数区对齐
MOMENTUM_REPLACEMENT_TOP_N = 5
# 新买入标的要求 momentum_delta > 0
BUY_REQUIRE_MOMENTUM_DELTA_POSITIVE = False
# v36.8 新鲜度门控：新买入标的须 近FRESHNESS_MOM_DAYS日动量 >= BUY_FRESHNESS_GATE_RATIO × 20日动量
# （动量口径与 N_DAYS 相同：日线pivot对数收益×100，asof=T-1；None 关闭门控）
BUY_FRESHNESS_GATE_RATIO = 0.3
FRESHNESS_MOM_DAYS = 10
# 市场环境过滤：沪深300近 N 日收益率绝对值低于阈值，认为震荡，目标仓位降为 0
MARKET_FILTER_INDEX = '000300.SH'
MARKET_FILTER_LOOKBACK_DAYS = 6
# 判定震荡：|近 N 日收益率|（%）小于本值则目标空仓；须为正数，否则 abs(x) < 负阈值恒不成立
MARKET_FILTER_ABS_RETURN_THRESHOLD = 0.2
# v36.8 判定下跌：近 N 日收益率（%）低于 -本值 时目标空仓（与震荡过滤共用 market_filter_is_range 空仓/卖出通道）；None 关闭
MARKET_FILTER_DOWN_RETURN_THRESHOLD = 1.5
# 选入ETF数目
SELECT_NUM = 1
# 单标的动量上限（%）：动量 > 此值视为过热，轮动中卖出，且**不得**选入新仓；为 None 表示该标的不做上限
# 缺码时用 MOMENTUM_CEILING
MOMENTUM_CEILING = 16
# 各ETF分别阈值（动量=100*ln(末/初pivot)）；买入只从「动量≤各自阈值」的标的中按得分从高到低选 SELECT_NUM
MOMENTUM_CEILING_BY_CODE = {
    '159622.SZ': 19,
    '159766.SZ': 11,
    '159796.SZ': 29,
    '515980.SH': 38,
    '159851.SZ': 18,
    '159865.SZ': 8,
    '159869.SZ': 18,
    '159928.SZ': 8,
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
    #'588000.SH': 21,
    '588200.SH': 30,
}
# 单笔跟踪止损（%）：收盘价上移锚点；须连续 N 根 5m 收盘 ≤ trs_stop 才卖；设 None 关闭
# v36.8：5.0→3.5（8月诊断：TRS5% 从峰值起算，顶部买入≈容忍-5%；与引擎 J4 对齐）
STRATEGY_TRS_STOP_PCT = 3.5
# 分品种跟踪止损（%）：高波动品种适当放宽；未列出则使用 STRATEGY_TRS_STOP_PCT
TRS_STOP_PCT_BY_CODE = {
    '515790.SH': 3.5,  # 光伏，高波动；v36.8 与全局同步 5.0→3.5
    '588200.SH': 3.5,  # 科创芯片；v36.8 与全局同步
    '518880.SH': 3.5,  # 黄金；v36.8 与全局同步
}
# 跟踪止损统一用该周期 K 线取 close（不用日 K；动量排名仍用日线）
TRS_STOP_BAR_PERIOD = '5m'
# 触发卖出：连续多少根 TRS_STOP_BAR_PERIOD K 线收盘价 ≤ trs_stop（默认 2）
TRS_STOP_CONSECUTIVE_CLOSE_BARS = 2
# 实盘：trs_stop 锚点抬升后写 OSS 账本的轮询间隔（分钟）；仅当 trs_stop 创新高时才 PUT
TRS_STOP_OSS_PERSIST_MINUTES = 30

# 实盘 init：启动时预先 download_history_data，避免本地未完成下载导致日线/分时停在旧交易日、得分僵化
STARTUP_DOWNLOAD_RECENT_ENABLED = True
STARTUP_DOWNLOAD_LOOKBACK_DAYS = 7
STARTUP_DOWNLOAD_PERIODS = ('1d', '5m', '1m')

# OSS position.json 中与标的无关的保留键（勿当作证券代码）
OSS_POSITION_META_KEYS = ('_available_cash', '_rotation_done_date')

# ===========全局变量==================
# 全局变量
class GlobalVariable(object):
    pass
gvar = GlobalVariable()
gvar.stg_start_dt = None  # 本次策略程序启动的日期时间
gvar.is_backtest = True  # 是否为回测模式
gvar.strategy_folder = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\ETF效率动量轮动策略V2'  # 仅 OSS 未启用且允许本地IO时使用
gvar.position_file = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\ETF效率动量轮动策略V2\position.json'  # 持仓文件路径
gvar.tradelog_file = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\ETF效率动量轮动策略V2\tradelog.txt'  # 交易日志文件路径
gvar.quick_trade = 0 # passorder函数的快速下单模式，0-否，1-是
gvar.strategy_position = {}  # 策略持仓
gvar.trs_stop_by_code = {}  # 代码 -> 跟踪止损价（与趋势线 TRS 逻辑一致）
gvar.bt_rotation_date = None  # 回测：已执行过轮动交易的交易日（与止损解耦，每日至多一次）
gvar.live_rotation_date = None  # 实盘：本进程当日是否已执行轮动（防定时器重复）
gvar.rotation_done_date = None  # OSS/本地：YYYYMMDD，当日轮动已完成（防重启重复下单）
gvar.bt_handlebar_banner_date = None  # 回测：handlebar 日期横幅已打印到的交易日，避免 5m 每根 K 刷屏
gvar.canceling_order_id_list = []
gvar.strategy_available_cash = float(ACCOUNT_MONEY)  # OSS 账本可用资金（元） # 用于存储需待撤单成功的委托单ID，防止重复撤单
gvar.momentum_by_code = {}  # 最近一次 calculate_etf_scores 计算得到的 代码->动量(%)，供轮动超阈值判断
gvar.prev_momentum_by_code = {}  # 最近一次计算得到的前一交易日动量，供持仓动量下降退出判断
gvar.mom_short_by_code = {}  # v36.8 最近一次计算得到的 代码->近FRESHNESS_MOM_DAYS日动量(%)，供新鲜度门控判断
gvar.ranked_list = []  # 最近一次得分排名
gvar.momentum_ranked_list = []  # 最近一次按 momentum 从高到低排序
gvar.score_df = None  # 最近一次得分表
gvar.market_filter_is_range = False  # 沪深300震荡过滤是否触发
gvar.market_filter_momentum = None  # 沪深300近 N 日收益率（%）
gvar.trs_stop_sold_by_date = {}  # 日期 -> 当日已被跟踪止损卖出的代码集合；当日轮动不再买回

# OSS v9（由 init_strategy_files 置位）
gvar.use_oss_for_state = False
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
# 实盘 init：OSS tradelog 先缓冲后一次性写入，减少 HTTP 往返
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []
gvar._oss_tradelog_flush_deferred = False
gvar._oss_tradelog_append_pos = 0
# 一创 QMT：deal_callback 线程里直接 requests 写 OSS 常被拦截（非法 IP/卡死）；成交后只置位，由 run_time 主线程刷 position.json
gvar._oss_position_deferred = False
gvar._oss_empty_reload_warned = False  # OSS GET 为空时仅警告一次，勿每 10 秒刷屏
gvar._oss_position_last_blob = None  # 上次成功 PUT 的 JSON，内容未变则跳过写入
gvar._oss_last_put_mono = 0.0  # 上次 OSS PUT 单调时钟，用于限速
gvar._rotation_ledger_sold = set()  # 本轮轮动卖出的代码（账本对齐并成功 PUT 后再清空）
gvar._rotation_ledger_bought = set()
gvar._rotation_oss_pending = False  # 轮动成交后须等 deal_callback 对齐再写 OSS，防双 PUT 旧持仓
gvar._oss_rotation_flush_after_mono = 0.0  # 轮动成交后最早允许 PUT position.json 的单调时钟
gvar._oss_put_after_deal_mono = 0.0  # 任意成交后最早允许 PUT 的单调时钟

# 券商禁止任何本地 userdata 读写时：勿保留模块顶层的默认磁盘路径，
# 否则 init() 早于 init_strategy_files 的 log_info 会误写禁止路径并报 Forbidden FileIO。
if BROKER_FORBIDS_FILE_IO:
    gvar.strategy_folder = None
    gvar.position_file = None
    gvar.tradelog_file = None


def _broker_file_io_blocked():
    return BROKER_FORBIDS_FILE_IO and not getattr(gvar, 'use_oss_for_state', False)


# =====================================================================
#  OSS HTTP API（纯内联，无需 oss2；OSS V1 签名 HMAC-SHA1）
#  成功验证：虚拟托管 endpoint https://{bucket}.oss-cn-shanghai.aliyuncs.com
# =====================================================================

def _oss_sign_v1(method, object_key='', content_type='', content_md5='', subresource=''):
    '''生成 OSS V1 Authorization 头和 Date 头。subresource 如 append&position=0'''
    date_gmt = _dt.datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')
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
    '''距上次 PUT 已满间隔，且已过成交后延迟。未就绪则跳过，避免在定时器里 sleep。'''
    if getattr(gvar, 'is_backtest', False):
        return True
    now = ttime.monotonic()
    after = float(getattr(gvar, '_oss_put_after_deal_mono', 0) or 0)
    if after > 0 and now < after:
        return False
    rot = float(getattr(gvar, '_oss_rotation_flush_after_mono', 0) or 0)
    if rot > 0 and now < rot:
        return False
    try:
        min_iv = max(0.0, float(OSS_PUT_MIN_INTERVAL_SEC))
    except (TypeError, ValueError):
        min_iv = 2.5
    if min_iv <= 0:
        return True
    last = float(getattr(gvar, '_oss_last_put_mono', 0) or 0)
    if last <= 0:
        return True
    return (now - last) >= min_iv


def _oss_put_utf8_body(key, text, content_type):
    '''PUT 对象（UTF-8 编码）。调用方须先 _oss_put_ready()。'''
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
    '''将缓冲 tradelog 追加上传同一个 tradelog_a.txt（不 GET 历史全文）。'''
    if not getattr(gvar, 'use_oss_for_state', False):
        gvar.oss_tradelog_batch_active = False
        gvar._oss_tradelog_pending = []
        gvar._oss_tradelog_flush_deferred = False
        return False
    gvar.oss_tradelog_batch_active = False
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
    '''从内存账本构造 {code: {volume}}，供轮动/止损使用（不读柜台）。'''
    out = {}
    for code, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(ent, dict):
            continue
        vol = int(ent.get('volume', 0) or 0)
        if vol > 0:
            out[code] = {'volume': vol}
    return out


def _ledger_snapshot():
    '''内存账本快照，用于 OSS 刷新时判断是否有变化（避免定时器刷屏）。'''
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
    '''实盘轮动前从 OSS 刷新账本（use_oss 时）。止损定时器不重载，以免覆盖内存 trs_stop 并刷屏。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    load_strategy_position(quiet=True)


def _seed_ledger_cash_from_account_money():
    gvar.strategy_position = {}
    gvar.trs_stop_by_code = {}
    gvar.strategy_available_cash = float(ACCOUNT_MONEY)


def _ledger_apply_buy(code, volume, deal_price=None):
    '''主线程记账：买入（委托发出后或成交回报均可调用）。'''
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
    '''主线程记账：卖出。'''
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
    '''内存 strategy_position -> 与 position.json 同结构的 dict'''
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
    '''将 OSS position.json 解析结果规范化为与 _collect 一致的 blob（用于判断云端是否变化）。'''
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
    '''PUT position.json；与上次内容相同则跳过（避免止损抬价等重复刷 OSS）。'''
    blob = _position_json_blob(to_save)
    if blob == getattr(gvar, '_oss_position_last_blob', None):
        return False
    if not _oss_put_ready():
        return False
    try:
        _oss_put_utf8_body(gvar.oss_key_position, blob, 'application/json; charset=utf-8')
    except Exception as e:
        log_info('[OSS] PUT position.json 失败（下周期重试）: %s' % _format_write_exception(e))
        return False
    gvar._oss_position_last_blob = blob
    return True


def _oss_position_write_log():
    log_info('[OSS] 已写入 position.json key=%s cash=%.2f pos=%s' % (
        gvar.oss_key_position,
        float(getattr(gvar, 'strategy_available_cash', 0)),
        gvar.strategy_position,
    ))


def flush_deferred_oss_position(ContextInfo, log_pending_defer=False):
    '''
    在主策略定时线程中把成交回报里延迟的 position.json 写入 OSS。
    避免在 deal_callback 里直接 requests 触发一创「非法 IP」或长时间阻塞。
    尚有本策略未结委托时不写入，避免轮动半完成（如已卖未买）的中间账本落盘。
    '''
    if getattr(gvar, 'is_backtest', False):
        return
    if not getattr(gvar, 'use_oss_for_state', False):
        return
    if not getattr(gvar, '_oss_position_deferred', False):
        pending_logs = list(getattr(gvar, '_oss_tradelog_pending', None) or [])
        if pending_logs or getattr(gvar, '_oss_tradelog_flush_deferred', False):
            _oss_flush_tradelog_batch()
        return
    ready_at = float(getattr(gvar, '_oss_rotation_flush_after_mono', 0) or 0)
    if ready_at > 0 and ttime.monotonic() < ready_at:
        return
    if not _oss_put_ready():
        return
    pending = _live_has_pending_strategy_orders()
    if pending is None:
        if log_pending_defer:
            log_info('[OSS] 委托查询不可用，position.json 继续延迟至下周期')
        return
    if pending:
        if log_pending_defer:
            log_info('[OSS] 尚有未结委托，position.json 待全部成交后再写入')
        return
    sold = getattr(gvar, '_rotation_ledger_sold', None) or set()
    bought = getattr(gvar, '_rotation_ledger_bought', None) or set()
    rotation_pending = bool(getattr(gvar, '_rotation_oss_pending', False))
    if rotation_pending and not _rotation_ledger_synced(sold, bought):
        if log_pending_defer:
            log_info('[OSS] 内存账本尚未与本轮成交对齐，position.json 继续延迟')
        return
    try:
        to_save = _collect_strategy_position_dict()
        if _oss_put_position_if_changed(to_save):
            gvar._oss_position_deferred = False
            gvar._oss_rotation_flush_after_mono = 0.0
            if rotation_pending:
                gvar._rotation_oss_pending = False
                gvar._rotation_ledger_sold = set()
                gvar._rotation_ledger_bought = set()
            _oss_position_write_log()
        else:
            gvar._oss_position_deferred = False
            gvar._oss_rotation_flush_after_mono = 0.0
            if rotation_pending and _rotation_ledger_synced(sold, bought):
                gvar._rotation_oss_pending = False
                gvar._rotation_ledger_sold = set()
                gvar._rotation_ledger_bought = set()
    except Exception as e:
        log_info('[OSS] 延迟刷新 position.json 失败（将下周期重试）: %s' % e)


#======passorder下单常用函数参数(勿改)======
#交易类型：买入
OPTYPE_BUY = 23
#交易类型：卖出
OPTYPE_SELL = 24
#下单类型：股/手方式下单
ORDER_TYPE_VOLUME = 1101
#下单类型：金额（元）方式下单
ORDER_TYPE_MONEY = 1102
# 下单选价类型：
# 对手价(对方一档价格)
PRTYPE_OPPOSITEBEST = 14 
# 指定价
PRTYPE_FIXED = 11
#======order对象的枚举值(勿改)======
ORDER_DIRECTION = {
    'BUY': 48, # 买入
    'SELL': 49, # 卖出
}
# 委托状态字典
ORDER_STATUS = {
    'WAIT_REPORTING': 49, # 待报
    'REPORTED': 50, # 已报（已报出到柜台，待成交）
    'REPORTED_CANCEL': 51, # 已报待撤（对已报状态的委托撤单吗，等待柜台处理撤单请求）
    'PARTSUCC_CANCEL': 52, # 部成待撤（已报到柜台，已有部分成交，已发出对剩余部分的撤单，待柜台处理撤单请求）
    'PART_CANCELED': 53, # 部撤（已报到柜台，已有部分成交，剩余部分已撤）
    'CANCELED': 54, # 已撤
    'PART_SUCC': 55, # 部成（已报到柜台，已有部分成交）
    'SUCCEEDED': 56, # 已成
    'JUNK': 57 # 废单（不符合报单条件，委托被打回，相关信息再委托的废单原因字段查看）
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
    '''止损 K 线复权：实盘固定 none，与成交价/OSS trs_stop 同尺度；回测沿用主图 dividend_type。'''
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
    v30：动量下降退出后按 score 名次选仓。
    若退出的持仓为得分第1 → 选得分第2；否则选得分第1。不看 delta/momentum 排名。
    仍排除当日止损已卖、动量超阈、刚触发退出的代码。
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
        log_info(f'[市场过滤] 计算{MARKET_FILTER_INDEX}近{MARKET_FILTER_LOOKBACK_DAYS}日收益率失败: {e}')
        return None


def _startup_download_recent_history():
    '''
    仅实盘：启动时批量 download_history_data，补全 CODE_LIST 及市场过滤指数近期 1d/5m/1m。
    end 为空表示下载到客户端当前可用的最新区间。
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

    log_info('[行情预下载] 启动：约 %d 日历天 periods=%s codes=%d tasks=%d start=%s end=latest'
             % (n, ','.join(periods), len(codes), total, start))

    for code in codes:
        for period in periods:
            try:
                download_history_data(code, period, start, '')
                ok += 1
            except Exception as e:
                failed.append((code, period, str(e)))

    log_info('[行情预下载] 完成：成功 %d / %d' % (ok, total))
    if failed:
        for code, period, err in failed[:20]:
            log_info('[行情预下载] 失败 %s %s : %s' % (code, period, err))
        if len(failed) > 20:
            log_info('[行情预下载] … 另有 %d 条失败省略' % (len(failed) - 20))


def init(ContextInfo):
    '''
    策略初始化函数
    '''
    # 设定交易账号
    ContextInfo.set_account(ACCOUNT_ID)
    log_info('[v36.7] %s tradelog长期追加同一文件不GET；OSS成交后延迟=%.0fs' % (
        SCRIPT_VERSION, float(OSS_PUT_AFTER_DEAL_SEC)))
    
    # 记录程序启动时间，将时间提前，防止本地电脑时间比服务器的快
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    
    # 判断是否为回测模式
    gvar.is_backtest = ContextInfo.do_back_test

    if gvar.is_backtest:
        log_info('目前是回测模式')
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

        # 须早于首条 log_info：完成 OSS 初始化或清空禁止 IO 下的默认磁盘路径，避免 Forbidden FileIO
        init_strategy_files()

        log_info('目前是实盘模式（OSS 账本仓位：不读柜台持仓）')

        load_strategy_position()
        _refresh_trs_stop_after_load(ContextInfo)
        verify_and_update_position()
        # 检查和处理历史订单
        handle_history_orders(ContextInfo)
        
        rotation_run_time = _resolve_live_rotation_run_time()
        monitor_run_time = _resolve_live_monitor_run_time()

        _oss_flush_tradelog_batch()

        # 轮动：每日仅在 STRATEGY_TRADETIME ~ STRATEGY_TRADETIME_END 窗口内执行
        ContextInfo.run_time('execute_rotation_trade', '1nDay', rotation_run_time)
        
        # 委托/OSS 刷新：5s/2s；止损破线检查 5min；trs_stop 抬价写 OSS 30min（仅新高）
        ContextInfo.run_time('handle_pending_orders', '5nSecond', monitor_run_time)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', monitor_run_time)
        ContextInfo.run_time('check_trailing_stop_and_sell', '5nMinute', monitor_run_time)
        ContextInfo.run_time('raise_trs_stop_and_persist_oss', '%dnMinute' % int(TRS_STOP_OSS_PERSIST_MINUTES), monitor_run_time)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', monitor_run_time)

        
def handlebar(ContextInfo):
    '''
    K线处理函数
    '''
    
    # 实盘模式下不使用handlebar函数执行交易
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

    # 止损：与动量轮动解耦；主图 K 仅作触发节奏，取价用 TRS_STOP_BAR_PERIOD（5m）
    if STRATEGY_TRS_STOP_PCT is not None or TRS_STOP_PCT_BY_CODE:
        if is_daily or _in_a_share_trading_session(hhmmss):
            check_trailing_stop_and_sell(ContextInfo)

    # 轮动：与实盘 1nDay+STRATEGY_TRADETIME 对齐，每个交易日至多一次
    if _should_run_rotation_backtest(today, hhmmss, is_daily):
        execute_rotation_trade(ContextInfo)


def calculate_etf_scores(ContextInfo):
    '''
    计算候选池所有ETF的动量得分
    '''
    # 当前交易日：实盘用本机日历（5m barpos 可能仍是昨日）；回测用主图 K
    if gvar.is_backtest:
        today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    else:
        today, _ = _live_now_yymmdd_hhmmss()
    # 上一个交易日
    previous_date = get_previous_nth_trading_date(ContextInfo, today) 

    # 获取ETF的历史价格数据：多取 1 天，用于比较当前动量与前一交易日动量
    price_dict = ContextInfo.get_market_data_ex(fields=['open','high','low','close'], stock_code=CODE_LIST, period='1d', end_time=previous_date, 
                                                count=N_DAYS + 1, dividend_type='back', fill_data=False, subscribe=False)
    
    score_df = pd.DataFrame(np.nan, index=CODE_LIST, columns=['score', 'momentum', 'prev_momentum', 'momentum_delta', 'mom_short'])

    for code in score_df.index:
        try:
            df = price_dict[code]  
            
            if (df is None) or (df.shape[0] < N_DAYS):
                continue
            
            df = df.copy()
            # 价格中枢
            df['pivot'] = (df['open'] + df['high'] + df['low'] + df['close']) / 4.0
            df_curr = df.iloc[-N_DAYS:]
            
            # 动量（斜率过大易回调，用阈值过滤）
            momentum = 100 * np.log(df_curr['pivot'].iloc[-1] / df_curr['pivot'].iloc[0])
            # v36.8 短窗动量（新鲜度门控用；df 已确保 >= N_DAYS=20 根，取末 10 根恒可得）
            df_short = df.iloc[-FRESHNESS_MOM_DAYS:]
            mom_short = 100 * np.log(df_short['pivot'].iloc[-1] / df_short['pivot'].iloc[0])
            prev_momentum = np.nan
            if df.shape[0] >= N_DAYS + 1:
                df_prev = df.iloc[-N_DAYS - 1:-1]
                prev_momentum = 100 * np.log(df_prev['pivot'].iloc[-1] / df_prev['pivot'].iloc[0])
            
            # 效率系数
            direction = abs(np.log(df_curr['pivot'].iloc[-1]) - np.log(df_curr['pivot'].iloc[0]))
            volatility = np.log(df_curr['pivot']).diff().abs().sum()
            efficiency_ratio = direction / volatility if volatility > 0 else np.nan
            
            # ETF动量得分 = 动量 x 效率系数
            score = momentum * efficiency_ratio
            score_df.loc[code, 'score'] = score
            score_df.loc[code, 'momentum'] = momentum
            score_df.loc[code, 'prev_momentum'] = prev_momentum
            score_df.loc[code, 'momentum_delta'] = momentum - prev_momentum if prev_momentum == prev_momentum else np.nan
            score_df.loc[code, 'mom_short'] = mom_short
        except Exception as e:
            log_info(f'[{code}] 得分计算遇到错误: {str(e)}')

    # 分数从大到小排列
    score_df = score_df.dropna(subset=['score']).sort_values(by='score', ascending=False)
    ranked_list = score_df.index.tolist()
    momentum_ranked_list = score_df.sort_values(by='momentum', ascending=False).index.tolist()

    gvar.momentum_by_code = {c: float(score_df.loc[c, 'momentum']) for c in score_df.index}
    gvar.mom_short_by_code = {c: float(score_df.loc[c, 'mom_short']) for c in score_df.index}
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
            f'[市场过滤] {MARKET_FILTER_INDEX}近{MARKET_FILTER_LOOKBACK_DAYS}日收益率={hs300_mom:.2f}% '
            f'< {MARKET_FILTER_ABS_RETURN_THRESHOLD:.2f}%，判定震荡，目标仓位降为0'
        )
        log_info(f'[{today}]得分排序结果:\n{score_df}')
        log_info(f'[{today}]选中的ETF: {gvar.select_list}')
        return

    # v36.8 下跌侧过滤：近N日收益率 < -阈值 → 目标空仓（共用 market_filter_is_range 空仓/卖出通道）
    if MARKET_FILTER_DOWN_RETURN_THRESHOLD is not None and hs300_mom is not None \
            and float(hs300_mom) < -float(MARKET_FILTER_DOWN_RETURN_THRESHOLD):
        gvar.market_filter_is_range = True
        gvar.select_list = []
        log_info(
            f'[市场过滤] {MARKET_FILTER_INDEX}近{MARKET_FILTER_LOOKBACK_DAYS}日收益率={hs300_mom:.2f}% '
            f'< -{MARKET_FILTER_DOWN_RETURN_THRESHOLD:.2f}%，判定下跌趋势，目标仓位降为0'
        )
        log_info(f'[{today}]得分排序结果:\n{score_df}')
        log_info(f'[{today}]选中的ETF: {gvar.select_list}')
        return

    # 只买入「动量未超过各标的自身阈值」的 ETF：自高分向下跳过超阈，直至凑满 SELECT_NUM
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
            '[轮动筛选] 动量>单标的阈不买: '
            + '; '.join(f'{c} 动{mom:.1f}>阈{cap}' for c, mom, cap in skipped_over_ceiling)
        )
    if skipped_stop_sold:
        log_info(
            '[轮动筛选] 当日已跟踪止损卖出，不再买回: '
            + ', '.join(skipped_stop_sold)
        )
    gvar.select_list = select_list
    if len(select_list) < SELECT_NUM:
        log_info(
            f'[{today}] 未选满 {SELECT_NUM} 只（多数动量已超各标的阈值或数据不足），实际目标: {gvar.select_list}'
        )

    log_info(f'[{today}]得分排序结果:\n{score_df}')
    log_info(f'[{today}]选中的ETF: {gvar.select_list}')


def _backtest_bar_close(price_dict, code):
    '''
    回测中取 5m close。无数据或空表返回 None；有数据时用 iloc[-1]（与 count 根中最后一根对齐 end_time）。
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
    回测中取指定字段的 5m K 价格。日 K 主图轮动时，行情已锚定到 STRATEGY_TRADETIME。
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
    回测轮动买入用交易时点价格估算股数：优先取 09:40 这根 5m K 的 open，
    避免用该 K 未来 close 算量导致柜台按交易时点价校验时资金不足。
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
    本策略是否存在未全部成交的委托（仅统计本次启动后的单）。
    code_set / direction 可选过滤；异常时返回 None 表示未知。
    '''
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception as e:
        log_info('实盘轮动：查询委托列表失败 %s' % e)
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
    '''本策略对上述代码是否存在未全部成交的卖出委托（用于轮动先卖后买等待）。异常时返回 None 表示未知。'''
    if not code_set:
        return False
    return _live_has_pending_strategy_orders(code_set=code_set, direction='SELL')


def _live_has_pending_strategy_buys_for_codes(code_set):
    '''本策略对上述代码是否存在未全部成交的买入委托。异常时返回 None 表示未知。'''
    if not code_set:
        return False
    return _live_has_pending_strategy_orders(code_set=code_set, direction='BUY')


def _live_wait_after_rotation_orders(code_set, direction, max_wait_sec, poll_sec, initial_sleep_sec, action_label):
    '''轮动发单后等待：直至上述代码无未结委托或超时。'''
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
            log_info('实盘轮动：委托查询不可用，额外等待 3s 后继续（%s）' % action_label)
            ttime.sleep(3.0)
            return
        if not pending:
            ttime.sleep(0.2)
            log_info('实盘轮动：本策略对上述标的的%s已了结或已无挂单，继续' % action_label)
            return
        if not logged:
            log_info(
                '实盘轮动：检测到未结%s，轮询等待（最长 %.0fs，每 %.1fs 查一次）…'
                % (action_label, max_wait, poll)
            )
            logged = True
        ttime.sleep(poll)
    log_info(
        '实盘轮动：等待%s结束已达 %.0fs，仍将进入后续步骤（OSS 仍待委托全部结束再写）'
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
    '''内存账本是否已反映本轮轮动成交（卖清、买到）。无买卖则视为已同步。'''
    for code in sold_codes or ():
        if _rotation_ledger_volume(code) > 0:
            return False
    for code in bought_codes or ():
        if _rotation_ledger_volume(code) <= 0:
            return False
    return True


def _schedule_rotation_oss_flush(sold_codes, bought_codes):
    '''
    委托已了结后不在轮动线程里轮询 deal_callback、也不立刻 PUT。
    deal_callback 仍只更新内存；等 LIVE_ROTATION_OSS_FLUSH_DELAY_SEC 后再由 2s 定时器写 OSS。
    '''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    sold_codes = set(sold_codes or ())
    bought_codes = set(bought_codes or ())
    gvar._rotation_ledger_sold = sold_codes
    gvar._rotation_ledger_bought = bought_codes
    if sold_codes or bought_codes:
        gvar._rotation_oss_pending = True
    gvar._oss_position_deferred = True
    try:
        delay = max(0.0, float(LIVE_ROTATION_OSS_FLUSH_DELAY_SEC))
    except (TypeError, ValueError):
        delay = 60.0
    gvar._oss_rotation_flush_after_mono = ttime.monotonic() + delay
    gvar._oss_put_after_deal_mono = ttime.monotonic() + delay
    log_info(
        '[OSS] 成交完成，延迟 %.0fs 后再写入 position.json（deal_callback 期间只更新内存，不访问 OSS）'
        % delay
    )


def _oss_rotation_buy_budget(account, sell_proceeds_est):
    '''
    OSS 账本轮动买入预算：min(柜台 m_dAvailable, OSS._available_cash + 本轮预估卖出额)。
    不等 deal_callback 刷新账本；柜台更大时仍以 OSS 账本口径为上限。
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


def _live_get_broker_account():
    try:
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        broker_avail = max(0.0, float(getattr(account, 'm_dAvailable', 0) or 0))
        return account, broker_avail
    except Exception:
        return None, 0.0


def _live_rotation_buy_need_cash(sell_proceeds_est):
    '''
    本轮买入所需柜台可用资金下限（元）。
    OSS：0.999 × (OSS现金 + 本轮预估卖出额)；MONEY：0.999 × ACCOUNT_MONEY；RATIO：0.999 × 余额×比例。
    '''
    if getattr(gvar, 'use_oss_for_state', False):
        try:
            oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)))
        except (TypeError, ValueError):
            oss_cash = max(0.0, float(ACCOUNT_MONEY))
        try:
            proceeds = max(0.0, float(sell_proceeds_est or 0))
        except (TypeError, ValueError):
            proceeds = 0.0
        return 0.999 * (oss_cash + proceeds)
    if ACCOUNT_MODE.upper() == 'MONEY':
        return 0.999 * float(ACCOUNT_MONEY)
    account, _ = _live_get_broker_account()
    if account is None:
        return 0.0
    try:
        bal = float(getattr(account, 'm_dBalance', 0) or 0)
    except (TypeError, ValueError):
        bal = 0.0
    return 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0)


def _live_wait_broker_cash_covers(need_cash):
    '''
    轮询柜台 m_dAvailable，直至 >= need_cash 再允许下买单。
    返回 (ok, account, broker_avail)；超时仍不足则 ok=False。
    '''
    try:
        need = max(0.0, float(need_cash or 0))
    except (TypeError, ValueError):
        need = 0.0
    if need <= 1e-6:
        account, broker_avail = _live_get_broker_account()
        return True, account, broker_avail
    try:
        max_wait = max(0.5, float(LIVE_ROTATION_WAIT_BROKER_CASH_MAX_SEC))
    except (TypeError, ValueError):
        max_wait = 30.0
    try:
        poll = max(0.1, float(LIVE_ROTATION_WAIT_BROKER_CASH_POLL_SEC))
    except (TypeError, ValueError):
        poll = 0.5
    deadline = ttime.time() + max_wait
    logged = False
    account, broker_avail = None, 0.0
    while ttime.time() < deadline:
        account, broker_avail = _live_get_broker_account()
        if account is not None and broker_avail + 1e-6 >= need:
            log_info(
                '实盘轮动：柜台可用=%.2f 已覆盖买入预算=%.2f，开始下买单'
                % (broker_avail, need)
            )
            return True, account, broker_avail
        if not logged:
            log_info(
                '实盘轮动：等待柜台可用资金覆盖买入预算 %.2f（当前=%.2f，最长 %.0fs，每 %.1fs）…'
                % (need, broker_avail, max_wait, poll)
            )
            logged = True
        ttime.sleep(poll)
    account, broker_avail = _live_get_broker_account()
    if account is not None and broker_avail + 1e-6 >= need:
        log_info(
            '实盘轮动：柜台可用=%.2f 已覆盖买入预算=%.2f，开始下买单'
            % (broker_avail, need)
        )
        return True, account, broker_avail
    log_info(
        '实盘轮动：等待柜台资金超时（需≥%.2f，当前=%.2f），本轮不下买单'
        % (need, broker_avail)
    )
    return False, account, broker_avail


def _live_wait_after_rotation_sells(sold_codes_set):
    '''轮动发卖后等待：直至上述代码无未结卖单或超时，再给 m_dAvailable 一点时间后买入。'''
    _live_wait_after_rotation_orders(
        sold_codes_set,
        'SELL',
        LIVE_ROTATION_POST_SELL_MAX_WAIT_SEC,
        LIVE_ROTATION_POST_SELL_POLL_SEC,
        LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC,
        '卖单',
    )


def _live_wait_after_rotation_buys(bought_codes_set):
    '''轮动发买后等待：直至上述代码无未结买单或超时，再允许刷 OSS position.json。'''
    _live_wait_after_rotation_orders(
        bought_codes_set,
        'BUY',
        LIVE_ROTATION_POST_BUY_MAX_WAIT_SEC,
        LIVE_ROTATION_POST_BUY_POLL_SEC,
        LIVE_ROTATION_POST_BUY_INITIAL_SLEEP_SEC,
        '买单',
    )


def execute_rotation_trade(ContextInfo):
    '''
    执行轮动交易（止损由 handlebar 每 K / 实盘定时器单独检查）
    '''
    if not gvar.is_backtest:
        today, hhmmss = _live_now_yymmdd_hhmmss()
        if not _in_rotation_order_window(hhmmss):
            log_info(
                '[轮动] 当前不在下单窗口 %s-%s，跳过'
                % (STRATEGY_TRADETIME, STRATEGY_TRADETIME_END)
            )
            return
        if getattr(gvar, 'live_rotation_date', None) == today:
            log_info('[轮动] 本进程今日已执行轮动，跳过')
            return
    reload_strategy_position_from_oss()
    if not gvar.is_backtest:
        done = getattr(gvar, 'rotation_done_date', None)
        if done and str(done)[:8] == today:
            log_info('[轮动] OSS 记录今日(%s)已轮动，跳过（防重启重复下单）' % today)
            gvar.live_rotation_date = today
            return
    rotation_ok = False
    _batch = _oss_live_tradelog_batch_begin()
    try:
        _execute_rotation_trade_core(ContextInfo)
        rotation_ok = True
    except Exception as e:
        log_info('[轮动] 执行异常，今日不标记已轮动，窗口内可重试: %s' % e)
    finally:
        if not gvar.is_backtest:
            if rotation_ok:
                today, _ = _live_now_yymmdd_hhmmss()
                gvar.live_rotation_date = today
                _mark_rotation_done_today(today)
                if getattr(gvar, 'use_oss_for_state', False):
                    _schedule_rotation_oss_flush(
                        getattr(gvar, '_rotation_ledger_sold', None),
                        getattr(gvar, '_rotation_ledger_bought', None),
                    )
        _oss_live_tradelog_batch_end(_batch)


def _execute_rotation_trade_core(ContextInfo):
    if gvar.is_backtest:
        today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    else:
        today, _ = _live_now_yymmdd_hhmmss()
    
    # 计算候选池所有ETF的动量得分并选择前SELECT_NUM个ETF
    calculate_etf_scores(ContextInfo)
    
    # 持仓：回测用 QMT 撮合账户；实盘 OSS 模式仅用 position.json 账本（不读柜台）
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
            '[持仓动量下降退出] '
            + '; '.join(
                '%s 当前%.2f 前日%.2f delta=%.2f < %.2f'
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
            log_info(f'[持仓动量下降退出] 市场震荡过滤生效，目标从 {old_select} 调整为空仓')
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
                '[持仓动量下降退出] 退出标的得分名次: '
                + '; '.join(
                    '%s 第%d' % (c, r) if r is not None else '%s 未入榜' % c
                    for c, r in exited_ranks
                )
            )
            if target_rank is not None:
                if gvar.select_list:
                    log_info(
                        '[持仓动量下降退出] 按 score 第%d 选择: %s'
                        % (target_rank, gvar.select_list[0])
                    )
                elif candidate is not None:
                    log_info(
                        '[持仓动量下降退出] score 第%d (%s) 不可买（超阈/止损已卖/刚退出），目标空仓'
                        % (target_rank, candidate)
                    )
                else:
                    log_info('[持仓动量下降退出] 得分榜不足，目标空仓')
            log_info(f'[持仓动量下降退出] 目标从 {old_select} 调整为 {gvar.select_list}')
    elif getattr(gvar, 'market_filter_is_range', False):
        gvar.select_list = []
        log_info('[市场过滤] 震荡期不新开仓，目标持仓为空')
    
    log_info(f'当前持仓: {hold_list}')
    log_info(f'目标持仓: {gvar.select_list}')
    
    # 获取最新行情数据（只需候选池，只卖策略池内的ETF）
    if gvar.is_backtest:
        # 回测：轮动锚定 STRATEGY_TRADETIME，买入用该 5m K 的 open 估算和委托
        rot_end = _rotation_backtest_price_end_time(ContextInfo)
        price_dict_bt = ContextInfo.get_market_data_ex(fields=['open', 'close'], stock_code=CODE_LIST, period='5m',
                                                end_time=rot_end, count=1, dividend_type=ContextInfo.dividend_type, fill_data=True, subscribe=True)
        price_dict = price_dict_bt
    else:
        price_dict = ContextInfo.get_full_tick(CODE_LIST)
    
    # 只卖出策略池内、且不在目标持仓内的ETF；非策略池持仓保留不卖
    sell_volume = 0
    sell_proceeds_est = 0.0
    sold_codes_for_wait = set()
    for code in hold_list:
        if code not in CODE_LIST:
            log_info(f'[{code}] 非策略池持仓，保留')
            continue
        cap = MOMENTUM_CEILING_BY_CODE.get(code, MOMENTUM_CEILING)
        mom = gvar.momentum_by_code.get(code) if isinstance(gvar.momentum_by_code, dict) else None
        overheat = (mom is not None and cap is not None and float(mom) > float(cap))
        momentum_drop = code in momentum_drop_hold_codes
        should_sell = (code not in gvar.select_list) or overheat or momentum_drop
        if not should_sell:
            log_info(f'继续持有[{code}]')
            continue
        if overheat:
            log_info(f'[{code}] 动量{float(mom):.2f} > 单标的阈值{cap}，轮动卖出')
        if momentum_drop:
            prev_mom = gvar.prev_momentum_by_code.get(code)
            log_info(
                f'[{code}] 持仓动量下降 delta={float(mom) - float(prev_mom):.2f} < {float(MOMENTUM_DROP_EXIT_THRESHOLD):.2f}，轮动卖出'
            )
        if code not in price_dict or price_dict[code] is None:
            log_info(f'跳过卖出 [{code}]：无行情数据')
            continue
        volume = position_dict[code]['volume']
        if gvar.is_backtest:
            price = _backtest_bar_close(price_dict, code)
            if price is None:
                log_info(f'跳过卖出 [{code}]：当前 bar 无收盘价')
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
                tag = ' 持仓动量下降'
            elif overheat:
                tag = ' 超阈值'
            else:
                tag = ' 轮动换仓'
            sell_tag = tag
            if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
                sell_tag = tag + ' position账本全仓'
            msg = f'卖出 [{code}] {volume} 份，最新价格: {price:.3f}{sell_tag}'
            log_info(msg)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            _passorder_sell_live(ContextInfo, code, volume, uoi, ref_price=price)
            if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
                sold_codes_for_wait.add(code)
    
    if sell_volume > 0:
        if gvar.is_backtest:
            sec = float(BACKTEST_POST_SELL_SLEEP_SEC)
            if sell_proceeds_est > 0:
                log_info('回测轮动：本轮名义卖出合计约 %.2f 元，等待 %.1fs 后再用可用资金委托买入' % (sell_proceeds_est, sec))
            else:
                log_info('回测轮动：等待 %.1fs 后再用可用资金委托买入' % sec)
            ttime.sleep(sec)
        else:
            _live_wait_after_rotation_sells(sold_codes_for_wait)
    
    # 买入目标持仓的ETF
    buy_list = [code for code in gvar.select_list if code not in hold_list]
    if buy_list and BUY_REQUIRE_MOMENTUM_DELTA_POSITIVE:
        eligible_buy_list = []
        for code in buy_list:
            delta = _momentum_delta_for_code(code)
            if delta is not None and delta <= 0:
                log_info(f'跳过买入 [{code}]：momentum_delta={delta} <= 0，动量未继续上升')
                continue
            if delta is None:
                log_info(
                    f'买入 [{code}]：momentum_delta 不可用（多为日线不足 N_DAYS+1），'
                    f'不拦截下单；若需严格 delta>0 请保证历史长度'
                )
            eligible_buy_list.append(code)
        buy_list = eligible_buy_list
        
    # v36.8 新鲜度门控：近10日动量 >= 0.3×20日动量 才买（拦截衰减段追高；动量不可用同样拦截；不换下一名）
    if buy_list and BUY_FRESHNESS_GATE_RATIO is not None:
        eligible_buy_list = []
        for code in buy_list:
            mom_s = gvar.mom_short_by_code.get(code) if isinstance(getattr(gvar, 'mom_short_by_code', None), dict) else None
            mom_l = gvar.momentum_by_code.get(code) if isinstance(gvar.momentum_by_code, dict) else None
            try:
                ok_fresh = (mom_s is not None and mom_l is not None
                            and float(mom_s) == float(mom_s) and float(mom_l) == float(mom_l)
                            and float(mom_s) >= float(BUY_FRESHNESS_GATE_RATIO) * float(mom_l))
            except (TypeError, ValueError):
                ok_fresh = False
            if not ok_fresh:
                try:
                    ms = '%.2f' % float(mom_s) if (mom_s is not None and float(mom_s) == float(mom_s)) else 'NA'
                except (TypeError, ValueError):
                    ms = 'NA'
                try:
                    ml = '%.2f' % float(mom_l) if (mom_l is not None and float(mom_l) == float(mom_l)) else 'NA'
                except (TypeError, ValueError):
                    ml = 'NA'
                log_info(
                    f'跳过买入 [{code}]：近{FRESHNESS_MOM_DAYS}日动量{ms} < '
                    f'{BUY_FRESHNESS_GATE_RATIO}×20日动量{ml}，新鲜度不足，本轮不买（不换下一名）'
                )
                continue
            eligible_buy_list.append(code)
        buy_list = eligible_buy_list

    bought_codes_for_wait = set()
    if len(buy_list) > 0:
        account = None
        if not gvar.is_backtest:
            need_cash = _live_rotation_buy_need_cash(sell_proceeds_est)
            cash_ok, account, broker_avail = _live_wait_broker_cash_covers(need_cash)
            if not cash_ok:
                log_info(
                    '实盘轮动：跳过本轮买入（柜台可用=%.2f < 预算=%.2f）'
                    % (broker_avail, need_cash)
                )
                buy_list = []
        if len(buy_list) > 0:
            if gvar.is_backtest or account is None:
                account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
            # 确定策略占用资金，由于费率、滑点、撤单再下单等影响，建议不要100%满仓
            if gvar.is_backtest:
                try:
                    base_avail = float(account.m_dAvailable)
                except (TypeError, ValueError):
                    base_avail = 0.0
                log_info('回测轮动：买入按卖出后可用资金 m_dAvailable=%.2f（×系数 %.4f）' % (base_avail, BACKTEST_ROTATION_BUY_CASH_FACTOR))
                cash = BACKTEST_ROTATION_BUY_CASH_FACTOR * base_avail
                # 平均分配资金
                cash_per_code = cash / len(buy_list)
            else:
                if getattr(gvar, 'use_oss_for_state', False):
                    oss_cash, proceeds, broker_avail, ledger_budget, live_budget = _oss_rotation_buy_budget(
                        account, sell_proceeds_est
                    )
                    cash = 0.999 * max(0.0, live_budget)
                    cash_per_code = cash / max(len(buy_list), 1)
                    log_info(
                        'OSS账本轮动买入：OSS现金=%.2f + 预估卖出=%.2f = 账本预算%.2f；'
                        '柜台可用=%.2f → 取 min 后×0.999=%.2f，%d 只每只 %.2f'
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
                        log_info(f'跳过买入 [{code}]：当前 bar 无交易时点价格')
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
                        way = f'回测指定价{px_buy:.3f}'
                    else:
                        pr_buy, px_buy = PRTYPE_OPPOSITEBEST, -1
                        way = '对方最优价'
                    buy_note = ''
                    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
                        buy_note = ' position._available_cash全仓'
                    msg = f'买入 [{code}] {volume} 份，最新价格: {price:.3f} 委托:{way}{buy_note}'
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
        if sold_codes_for_wait or bought_codes_for_wait:
            gvar._rotation_oss_pending = True
            gvar._oss_position_deferred = True


def _index_to_yyyymmdd(ix):
    '''行情 index / 日期参数转 YYYYMMDD；失败返回空串。'''
    if ix is None:
        return ''
    if hasattr(ix, 'strftime'):
        try:
            return ix.strftime('%Y%m%d')
        except Exception:
            pass
    s = str(ix).strip()
    digits = ''.join(ch for ch in s if ch.isdigit())
    if len(digits) >= 8:
        return digits[:8]
    try:
        return pd.Timestamp(ix).strftime('%Y%m%d')
    except Exception:
        return ''


def get_previous_nth_trading_date(ContextInfo, date, n=1):
    '''
    获取日期date(可能为非交易日)往前的第n个交易日
    n=1：上一个交易日，如果date是周末，则上一个交易日是周五；
    n=2：往前的第2个交易日，也就是上一个交易日的上一个交易日。
    以此类推...
    开盘后当日日 K 往往尚未入库：end_time=今天 时可能只返回已收盘的上一根，
    此时上一交易日就是该序列最后一根，不能再取 date_list[1]。
    '''
    date_key = _index_to_yyyymmdd(date) or str(date)
    if n < 1:
        return date_key

    count = max(int(n) + 8, 10)
    df = None
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=['000300.SH'], period='1d',
            end_time=date_key, count=count, dividend_type='none',
            fill_data=False, subscribe=False,
        )
        df = data.get('000300.SH') if data else None
    except Exception as e:
        log_info('[交易日历] 拉 000300 日线失败 end=%s: %s' % (date_key, e))
        df = None

    keys = []
    if df is not None and len(df) > 0:
        for ix in df.index.tolist():
            k = _index_to_yyyymmdd(ix)
            if k and k <= date_key:
                keys.append(k)

    if not keys:
        log_info('[交易日历] 000300 日线为空，回退日历推算 end=%s' % date_key)
        try:
            d = datetime.strptime(date_key[:8], '%Y%m%d')
            for _ in range(14):
                d = d - timedelta(days=1)
                if d.weekday() < 5:
                    n -= 1
                    if n <= 0:
                        return d.strftime('%Y%m%d')
        except Exception:
            pass
        return date_key

    # 当日已有日 K：取再往前第 n 个；当日尚无日 K：末根已是上一交易日
    if keys[-1] == date_key:
        idx = len(keys) - 1 - n
    else:
        idx = len(keys) - n
    if idx < 0:
        idx = 0
    return keys[idx]
    

def is_trading_time():
    '''
    判断当前时间是否是交易时间
    '''
    # 获取当前时间
    now_time = datetime.now().time()
    # 早盘交易时间
    morning_start = time(9, 30)
    morning_end = time(11, 30)
    # 午盘交易时间
    afternoon_start = time(13, 00)
    afternoon_end = time(15, 00)
    # 判断当前时间是否是交易时间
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
    '''实盘：止损/委托监控定时器起始时刻（盘中立即，收盘后次日）'''
    now = datetime.now()
    market_close = now.replace(hour=15, minute=0, second=0, microsecond=0)
    win_start = _today_at_hms(STRATEGY_TRADETIME)
    if now >= market_close:
        return (win_start + timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
    return (now + timedelta(seconds=3)).strftime('%Y-%m-%d %H:%M:%S')


def _resolve_live_rotation_run_time():
    '''实盘：轮动定时器起始时刻（窗口前等待；窗口内立即；窗口外次日）'''
    now = datetime.now()
    win_start = _today_at_hms(STRATEGY_TRADETIME)
    win_end = _today_at_hms(STRATEGY_TRADETIME_END)
    market_close = now.replace(hour=15, minute=0, second=0, microsecond=0)
    if now <= win_start:
        stg = win_start
        log_info(
            '策略[%s]将在 [%s] 开始轮动，请等待...'
            % (STRATEGY_NAME, stg.strftime('%Y-%m-%d %H:%M:%S'))
        )
    elif now <= win_end:
        stg = now + timedelta(seconds=3)
        log_info(
            '策略[%s]立即开始（仅在 %s-%s 窗口内轮动下单）...'
            % (STRATEGY_NAME, STRATEGY_TRADETIME, STRATEGY_TRADETIME_END)
        )
    elif now < market_close:
        stg = win_start + timedelta(days=1)
        log_info(
            '已过轮动窗口(%s-%s)，今日不再轮动；止损/委托监控立即启动，下次轮动 [%s]'
            % (
                STRATEGY_TRADETIME,
                STRATEGY_TRADETIME_END,
                stg.strftime('%Y-%m-%d %H:%M:%S'),
            )
        )
    else:
        stg = win_start + timedelta(days=1)
        log_info(
            '今日已收盘，策略[%s]将在 [%s] 开始轮动，请等待...'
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
    # 不在此同步 PUT OSS；与成交后的最终账本一并写入 flush_deferred_oss_position，
    # 避免 deal_callback 尚未更新内存时刷出旧持仓（一创环境还会因连续 PUT 判非法 IP）。


def _in_a_share_trading_session(hhmmss):
    '''沪深 ETF 交易时段（不含午休），回测按主图 K 检查止损时用'''
    if hhmmss < 93000 or hhmmss > 150000:
        return False
    if 113000 < hhmmss < 130000:
        return False
    return True


def _should_run_rotation_backtest(today, hhmmss, is_daily_period):
    '''回测轮动与实盘每日一次对齐：分钟周期在 STRATEGY_TRADETIME 后首次触发；日线每交易日一次'''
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
    '''回测：取 5m K 的 end_time；日 K 主图用当日 15:00 附近最后一根 5m'''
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
    回测轮动委托价：get_market_data_ex(period=5m) 须指定 end_time，日 K 主图若省略则常返回空表。
    日 K：锚定到当日 STRATEGY_TRADETIME（如 9:40 前最后一根 5m 的 close）；
    分钟 K：与止损一致，锚定到当前 bar 时刻。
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
	'''最近 N 根 K 线收盘价是否均 ≤ stop_px（N=TRS_STOP_CONSECUTIVE_CLOSE_BARS）。'''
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
	'''get_full_tick 返回字段因终端而异，尽量取 low/last'''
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
    '''实盘取最新价；失败返回 None。'''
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
    '''卖单指定价：略低于参考价，按最小价差向下取整。'''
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
    '''实盘卖：指定价（现价×折扣）；回测仍用对方最优。'''
    vol = int(volume or 0)
    if vol < 100:
        return
    if gvar.is_backtest:
        prt, prx = PRTYPE_OPPOSITEBEST, -1
        way = '回测对方最优'
    else:
        ref = ref_price
        if ref is None or float(ref) <= 0:
            ref = _live_tick_last_price(ContextInfo, code)
        prt, prx, ref_used = _live_sell_order_price_from_ref(ref)
        if prt == PRTYPE_FIXED:
            way = '指定价%.3f(参考%.3f×%.3f)' % (prx, ref_used or ref or 0, LIVE_SELL_PRICE_DISCOUNT)
        else:
            way = '对方最优(无有效现价)'
    log_info('[卖出委托] %s %d份 %s' % (code, vol, way))
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, prt, prx, vol,
              STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def _order_elapsed_seconds(order):
    '''委托已挂时长（秒）；解析失败返回 None。'''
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
	'''当前持仓中需跟踪止损的候选代码（实盘 OSS 用账本；否则柜台可卖量）。'''
	if getattr(gvar, 'use_oss_for_state', False) and not gvar.is_backtest:
		position_dict = _ledger_position_dict()
	else:
		position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
		position_dict = {
			p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume}
			for p in (position_list or [])
		}
	return [c for c in position_dict if c in CODE_LIST and position_dict[c]['volume'] > 0]


def _trs_stop_raise_ref_price(ContextInfo, code, price_dict):
	'''实盘抬价参考价：max(tick最新价, tick当日最高, 5m收盘)；取不到则 None。'''
	ref_px = None
	try:
		tick_map = ContextInfo.get_full_tick([code])
		tick = tick_map.get(code) if tick_map else None
		if tick:
			last, _, _ = _tick_last_low_close(tick)
			if last is not None and last > 0:
				ref_px = float(last)
			try:
				high = tick.get('high')
				if high is not None:
					high_f = float(high)
					if high_f > 0:
						ref_px = max(ref_px or 0.0, high_f)
			except (TypeError, ValueError):
				pass
	except Exception:
		pass
	try:
		df = price_dict.get(code) if price_dict else None
		if df is not None and getattr(df, 'shape', (0,))[0] >= 1:
			bar_close = float(df['close'].iloc[-1])
			if bar_close > 0:
				ref_px = max(ref_px or 0.0, bar_close)
	except Exception:
		pass
	return ref_px


def _persist_trs_stop_oss_after_raise():
	'''trs_stop 抬价后写 OSS；失败则置延迟位供 flush 重试。'''
	if not getattr(gvar, 'use_oss_for_state', False):
		if not _broker_file_io_blocked() and gvar.position_file:
			save_strategy_position()
		return
	try:
		to_save = _collect_strategy_position_dict()
		if _oss_put_position_if_changed(to_save):
			gvar._oss_position_deferred = False
			_oss_position_write_log()
		else:
			log_info('[OSS] trs_stop抬价后PUT跳过(与上次blob相同，请检查trs_stop是否已入内存)')
	except Exception as e:
		gvar._oss_position_deferred = True
		log_info('[OSS] trs_stop抬价后PUT失败，已置延迟写入: %s' % _format_write_exception(e))


def _trs_stop_raise_anchor(code, curr_close, pct):
	'''按收盘价抬升 trs_stop 锚点；返回是否创新高。'''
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
	实盘：每 TRS_STOP_OSS_PERSIST_MINUTES 分钟抬升 trs_stop（参考价=max(tick,5m收盘)）；
	仅当至少一只标的 trs_stop 创新高时写入 OSS position.json（无新高则不 PUT）。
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
	log_info('[止损] %dmin检查 %d只持仓 trs_stop' % (int(TRS_STOP_OSS_PERSIST_MINUTES), len(candidates)))
	end_time = datetime.now().strftime('%Y%m%d%H%M%S')
	price_dict = None
	try:
		div_tp = _trs_stop_bar_dividend_type(ContextInfo)
		price_dict = ContextInfo.get_market_data_ex(
			fields=['close'], stock_code=candidates, period=TRS_STOP_BAR_PERIOD,
			end_time=end_time, count=1, dividend_type=div_tp, fill_data=True, subscribe=True)
	except Exception as e:
		log_info('[止损] 抬价取%sK失败 end=%s: %s（将仅用tick）' % (TRS_STOP_BAR_PERIOD, end_time, e))
		price_dict = None
	raised = []
	for code in candidates:
		pct = _trs_stop_pct_for_code(code)
		if pct is None or pct <= 0:
			log_info('[止损] 30min跳过 %s: 未配置TRS_STOP_PCT' % code)
			continue
		ref_px = _trs_stop_raise_ref_price(ContextInfo, code, price_dict)
		if ref_px is None or ref_px <= 0:
			log_info('[止损] 30min跳过 %s: 无有效参考价' % code)
			continue
		prev = gvar.trs_stop_by_code.get(code)
		try:
			calc_anchor = float(ref_px) * (1.0 - float(pct) / 100.0)
		except (TypeError, ValueError):
			calc_anchor = None
		if not _trs_stop_raise_anchor(code, ref_px, pct):
			log_info(
				'[止损] 30min未抬价 %s ref=%.4f stop=%s anchor=%.4f pct=%.1f%%'
				% (
					code, float(ref_px),
					'%.4f' % float(prev) if prev is not None else '无',
					float(calc_anchor) if calc_anchor is not None else 0.0,
					float(pct),
				)
			)
			continue
		new_stop = gvar.trs_stop_by_code.get(code)
		raised.append((code, prev, new_stop, ref_px, pct))
	if not raised:
		return
	for code, prev, new_stop, ref_px, pct in raised:
		if prev is None:
			log_info(
				'[止损] 抬价 %s: trs_stop=%.4f (ref=%.4f, pct=%.1f%%)'
				% (code, float(new_stop), ref_px, pct)
			)
		else:
			log_info(
				'[止损] 抬价 %s: trs_stop %.4f→%.4f (ref=%.4f, pct=%.1f%%)'
				% (code, float(prev), float(new_stop), ref_px, pct)
			)
	_persist_trs_stop_oss_after_raise()


def _refresh_trs_stop_after_load(ContextInfo):
	'''
	实盘 restart：init 加载持仓后，按现价重算 trs_stop = max(OSS 读入值, 现价×(1-pct/100))。
	避免 OSS 中 trs_stop 滞后于停策略前内存抬升，导致重启后保护弱于设定回撤。
	'''
	if gvar.is_backtest:
		return
	if STRATEGY_TRS_STOP_PCT is None and not TRS_STOP_PCT_BY_CODE:
		return
	candidates = list(_ledger_position_dict().keys())
	if not candidates:
		return
	refreshed = False
	end_time = datetime.now().strftime('%Y%m%d%H%M%S')
	price_dict = None
	use_tick = False
	try:
		div_tp = _trs_stop_bar_dividend_type(ContextInfo)
		price_dict = ContextInfo.get_market_data_ex(
			fields=['close'], stock_code=candidates, period=TRS_STOP_BAR_PERIOD,
			end_time=end_time, count=1, dividend_type=div_tp, fill_data=True, subscribe=True)
	except Exception as e:
		log_info('[止损] init 取 %s K 失败 end=%s: %s' % (TRS_STOP_BAR_PERIOD, end_time, e))
		price_dict = None
	if price_dict is None:
		try:
			use_tick = True
			price_dict = ContextInfo.get_full_tick(candidates)
		except Exception as e:
			log_info('[止损] init tick 取价失败: %s' % e)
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
			log_info('[止损] init 取价失败 %s: %s' % (code, e))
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
			refreshed = True
			if prev is None:
				log_info(
					'[止损] init 重算 %s: trs_stop=%.4f (现价=%.4f, pct=%.1f%%, OSS 无)'
					% (code, new_stop, curr_close, pct)
				)
			elif new_stop > float(prev) + 1e-6:
				log_info(
					'[止损] init 重算 %s: trs_stop %.4f→%.4f (现价=%.4f, pct=%.1f%%)'
					% (code, float(prev), new_stop, curr_close, pct)
				)
	if refreshed:
		_persist_trs_stop_oss_after_raise()


def check_trailing_stop_and_sell(ContextInfo):
	_batch = _oss_live_tradelog_batch_begin()
	try:
		_check_trailing_stop_and_sell_core(ContextInfo)
	finally:
		_oss_live_tradelog_batch_end(_batch)
		flush_deferred_oss_position(ContextInfo)


def _check_trailing_stop_and_sell_core(ContextInfo):
	'''
	跟踪止损：须连续 N 根 5m 收盘 ≤ trs_stop 才卖（默认 N=2）。
	实盘由 5nMinute 定时器触发；trs_stop 抬价由 raise_trs_stop_and_persist_oss 单独处理。
	回测仍在检查前按 5m 收盘抬升内存锚点。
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
		log_info(f'[止损] 取{TRS_STOP_BAR_PERIOD}K失败 end={end_time}: {e}')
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
			log_info(f'[止损] 取价失败 {code}: {e}')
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
			f'[跟踪止损 {pct:.1f}%] 卖出 [{code}] {vol} 份 '
			f'(连续{n_close}根5m收盘{close_vals} ≤ stop={float(stop_px):.4f})'
		)
		log_info(msg)
		uoi = STRATEGY_NAME + '_止损_' + datetime.now().strftime('%Y%m%d%H%M%S')
		_passorder_sell_live(ContextInfo, code, vol, uoi, ref_price=curr_close)
		_mark_trs_stop_sold(ContextInfo, code)
		_trs_stop_clear(code)


def log_info(message):
    '''
    日志信息输出函数
    回测模式: 只打印信息，不写入日志文件
    实盘模式: 打印信息，并写入日志文件（OSS 或本地 tradelog.txt）
    '''

    print(message)

    if _persist_tradelog_needed():
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            log_message = f'[{timestamp}] {message}\n'

            if getattr(gvar, 'use_oss_for_state', False):
                gvar._oss_tradelog_pending.append(log_message)
                gvar._oss_tradelog_flush_deferred = True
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
            print('写入日志失败: %s' % _format_write_exception(e))


def init_strategy_files():
    '''
    初始化策略路径：优先 OSS；失败或未开启时再走本地或券商禁止 IO 逻辑。
    '''
    if gvar.is_backtest:
        return

    if OSS_STRATEGY_STATE_ENABLED:
        try:
            _init_oss_for_strategy()
            oss_mode = '本机代理 %s' % OSS_HTTP_PROXY_URL if OSS_HTTP_PROXY_ENABLED else '直连 %s' % OSS_ENDPOINT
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
        log_info('券商禁止文件IO，已关闭本地日志与持仓文件读写；实盘持仓以 OSS position.json 为准')
        return

    gvar.strategy_folder = os.path.join(_LOCAL_STRATEGY_ROOT, STRATEGY_NAME)
    if not os.path.exists(gvar.strategy_folder):
        os.makedirs(gvar.strategy_folder)

    gvar.position_file = os.path.join(gvar.strategy_folder, 'position.json')
    gvar.tradelog_file = os.path.join(gvar.strategy_folder, 'tradelog.txt')

    

def load_strategy_position(quiet=False):
    '''
    从文件加载策略持仓（券商禁止文件IO时不读文件，持仓由校验函数从柜台同步）
    quiet=True：从 OSS 刷新时调用；云端 JSON 与上次相同则不覆盖内存、不打印。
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
                            '[OSS] 刷新时 %s 仍为空，保留内存账本（待主线程写入或检查 OSS PUT/网络是否成功）'
                            % gvar.oss_key_position
                        )
                        gvar._oss_empty_reload_warned = True
                    return
                log_info(
                    '[OSS] 云端尚无 position.json，将用 ACCOUNT_MONEY=%.2f 初始化账本并尝试创建对象 key=%s'
                    % (float(ACCOUNT_MONEY), gvar.oss_key_position)
                )
                _seed_ledger_cash_from_account_money()
                try:
                    save_strategy_position()
                    log_info('[OSS] 已创建初始 position.json（含 _available_cash），请在 OSS 控制台确认该对象存在')
                except Exception as e:
                    log_info('[OSS] 创建初始 position.json 失败: %s' % e)
                return
            raw = json.loads(raw_text)
            new_blob = _position_blob_from_oss_raw(raw)
            old_blob = getattr(gvar, '_oss_position_last_blob', None)
            if quiet and old_blob is not None and new_blob == old_blob:
                return
            gvar.strategy_position = {}
            gvar.trs_stop_by_code = {}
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
                log_info('[OSS] position.json 未含 _available_cash，已按 ACCOUNT_MONEY=%.2f 初始化账本' % float(ACCOUNT_MONEY))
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
                    log_info('[OSS] 账本已从 OSS 更新: pos=%s _available_cash=%.2f' % (gvar.strategy_position, gvar.strategy_available_cash))
            else:
                log_info('[OSS] 加载策略持仓成功: %s _available_cash=%.2f' % (gvar.strategy_position, gvar.strategy_available_cash))
        except Exception as e:
            log_info(f'[OSS] 加载策略持仓失败: {e}')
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
            log_info(f'加载策略持仓成功: {gvar.strategy_position}')
        except Exception as e:
            log_info(f'加载策略持仓失败: {e}')
            gvar.strategy_position = {}
            gvar.trs_stop_by_code = {}
    else:
        log_info('策略持仓文件不存在，初始化持仓为空')
        gvar.strategy_position = {}
        gvar.trs_stop_by_code = {}


def save_strategy_position(defer_oss=False):
    '''
    保存策略持仓到文件（OSS 模式写对象；否则券商禁止时不写磁盘）
    defer_oss=True：仅置位延迟写入，供 deal_callback 线程调用，避免该线程内 requests 写 OSS。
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
        log_info(f'保存策略持仓失败: {e}')


def verify_and_update_position():
    '''
    OSS 账本模式：不与柜台对账，仅以 load_strategy_position 读到的 position.json 为准。
    非 OSS 且允许本地文件时，仍可与柜台校验（本版实盘默认 OSS，一般不进入此分支）。
    '''
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('[OSS] 跳过柜台持仓校验；持仓与 _available_cash 仅以 OSS position.json 为准')
        return
    if _broker_file_io_blocked():
        log_info('禁止文件IO且未启用 OSS：无法维护账本，请启用 OSS_STRATEGY_STATE_ENABLED')
        return

    log_info('开始校验策略持仓与实际账户持仓...')
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: p.m_nVolume for p in (position_list or [])}
    log_info(f'实际账户持仓: {position_dict}')
    log_info(f'策略持仓文件记录: {gvar.strategy_position}')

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
    log_info(f'校验后的策略持仓: {gvar.strategy_position}')


def handle_history_orders(ContextInfo):
    '''
    检查历史订单，处理程序意外中断后重启策略的情况
    '''
    if gvar.is_backtest:
        return
        
    log_info('检查历史订单...')
    
    # 获取当前委托信息，只会出现当日的策略委托单
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        log_info('没有发现本策略相关的历史委托单')
        return
    
    # 当前策略启动的时间字符串
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')

    # 获取在本次程序启动前的就存在，并且目前仍未结束的委托单，对其全部进行撤单
    for order in order_list:
        # 如果委托单的下单时间在当前策略启动时间之后，则跳过
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str >= stg_time_str:
            continue
        # 如果委托单仍未结束，则撤单
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            order_id = order.m_strOrderSysID
            code = order.m_strInstrumentID + '.' + order.m_strExchangeID
            cancel(order_id, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
            log_info(f'撤销历史订单: [委托ID]{order_id} [代码]{code} [状态]{order.m_nOrderStatus}')
    
    log_info('历史订单检查和处理完成')


def handle_pending_orders(ContextInfo):
    '''
    处理未全部成交的委托，如果发现超时委托，则进行撤单
    '''
    # 如果是回测模式，不需要检查订单
    if gvar.is_backtest:
        return
    _batch = _oss_live_tradelog_batch_begin()
    try:
        flush_deferred_oss_position(ContextInfo)
        if not is_trading_time():
            return

        # 获取当前策略委托信息，使用策略名称过滤
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
        if not order_list:
            return

        stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')

        # 筛选需要进行撤单的委托单
        for order in order_list:
            # 如果委托单的下单时间在当前策略启动时间之前，则跳过
            order_time_str = order.m_strInsertDate + order.m_strInsertTime
            if order_time_str < stg_time_str:
                continue
            # 如果委托单已在撤单中，则跳过
            if order.m_strOrderSysID in gvar.canceling_order_id_list:
                continue

            # 如果委托单状态为未全部成交状态并且超时，则进行撤单
            if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
                elapsed = _order_elapsed_seconds(order)
                timeout_sec = _order_timeout_sec(order)
                if elapsed is None or elapsed <= timeout_sec:
                    continue
                code = order.m_strInstrumentID + '.' + order.m_strExchangeID
                gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
                side = '卖' if int(getattr(order, 'm_nOffsetFlag', 0) or 0) == int(ORDER_DIRECTION['SELL']) else '买'
                log_info(
                    f'发现超时委托: [{side}] [委托ID]{order.m_strOrderSysID} [证券]{code} '
                    f'[状态]{order.m_nOrderStatus} [已下单]{elapsed:.0f}s 阈值{timeout_sec:.0f}s'
                )
    finally:
        _oss_live_tradelog_batch_end(_batch)
        flush_deferred_oss_position(ContextInfo)


def handle_canceling_orders(ContextInfo):
    '''
    处理等待撤单成功的委托，重新下单未成交部分
    '''
    if gvar.is_backtest or (not gvar.canceling_order_id_list):
        return

    _batch = _oss_live_tradelog_batch_begin()
    try:
        flush_deferred_oss_position(ContextInfo)
        if not is_trading_time():
            return

        log_info(f'待处理 {len(gvar.canceling_order_id_list)} 个等待撤单成功的委托')

        # 获取当前策略委托信息，使用策略名称过滤
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
        if not order_list:
            return

        canceling_order_id_list = gvar.canceling_order_id_list

        # 筛选已经撤单成功的委托单，重新下单未成交部分
        for order in order_list:
            order_id = order.m_strOrderSysID
            if order_id not in canceling_order_id_list:
                continue
            # 如果委托单仍未撤单成功，则跳过
            if order.m_nOrderStatus not in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
                continue

            # 撤单成功，重新进行委托
            gvar.canceling_order_id_list.remove(order_id)
            code = order.m_strInstrumentID + '.' + order.m_strExchangeID
            # 剩余委托量 = 委托原始量 - 已成交量
            remaining_volume = order.m_nVolumeTotalOriginal - order.m_nVolumeTraded
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')

            if order.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
                remaining_volume = int(remaining_volume / 100) * 100
            else:
                remaining_volume = -1 * int(remaining_volume / 100) * 100

            if remaining_volume >= 100:
                msg = f'委托 {order_id} 撤单成功，重新下单买入 [{code}] {remaining_volume} 份'
                log_info(msg)
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
            elif remaining_volume <= -100:
                rem = abs(remaining_volume)
                msg = f'委托 {order_id} 撤单成功，重新下单卖出 [{code}] {rem} 份（最新价）'
                log_info(msg)
                uoi = STRATEGY_NAME + '_RS_' + datetime.now().strftime('%Y%m%d%H%M%S')
                _passorder_sell_live(ContextInfo, code, rem, uoi)
            else:
                msg = f'委托 {order_id} 撤单成功，但剩余数量小于100份，无需操作'
                log_info(msg)
    finally:
        _oss_live_tradelog_batch_end(_batch)
        flush_deferred_oss_position(ContextInfo)


def deal_callback(ContextInfo, dealInfo):
    '''
    成交回报回调：更新策略持仓/止损锚点。
    不逐笔打印（与回测一致，只保留轮动里委托单级日志）。
    实盘 OSS：不在本线程同步 PUT position.json（一创易判非法 IP），仅内存更新并延迟写入，见 flush_deferred_oss_position。
    '''
    if gvar.is_backtest:
        return
    
    # 如果投资备注不是本策略的，则跳过
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return

    # 获取当前策略启动的时间字符串
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    # 如果成交时间在当前策略启动时间之前，则跳过
    deal_time_str = dealInfo.m_strTradeDate + dealInfo.m_strTradeTime
    if deal_time_str < stg_time_str:
        return

    try:
        code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        direction = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
        update_strategy_position(code, direction, dealInfo.m_nVolume, dealInfo.m_dPrice)
        try:
            delay = max(0.0, float(OSS_PUT_AFTER_DEAL_SEC))
        except (TypeError, ValueError, NameError):
            delay = 60.0
        gvar._oss_put_after_deal_mono = ttime.monotonic() + delay
        rot_at = float(getattr(gvar, '_oss_rotation_flush_after_mono', 0) or 0)
        if rot_at < gvar._oss_put_after_deal_mono:
            gvar._oss_rotation_flush_after_mono = gvar._oss_put_after_deal_mono

    except Exception as e:
        log_info(f'deal_callback处理异常: {e}')


def update_strategy_position(code, direction, volume, deal_price=None):
    '''
    更新策略持仓；deal_price 用于成交后初始化/上移跟踪止损锚点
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

    # 如果持仓为0，从字典中删除
    if new_volume <= 0:
        del gvar.strategy_position[code]
        _trs_stop_clear(code)
        
    # 保存策略持仓到文件（OSS：不在成交回报线程内同步 PUT，见 flush_deferred_oss_position）
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))


