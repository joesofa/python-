#encoding:gbk
# 注：QMT 要求首行必须是 gbk 编码声明；文件内容用 UTF-8 保存即可
#     （v2.3 及更早版本同样是「声明 gbk + 内容 UTF-8」，保持不变）。
'''
趋势线理论策略(60分钟高频版) — 159622.SZ（创新药ETF）
账号：162011872
支持回测和实盘

【60分钟高频版特点】
- 相比日线版，交易频率提高 3-5 倍，捕捉更多短线趋势机会
- 趋势线窗口更小，反应更灵敏
- 止损更紧，控制单笔回撤
- 适合日内及隔日短线交易

【趋势线理论核心】
1. 上升趋势线：连接两个或多个逐步抬高的显著低点（Swing Lows）；本策略买入不依赖回踩该线
2. 下降趋势线：连接两个或多个逐步降低的显著高点（Swing Highs），价格跌破下降趋势线时清仓卖出
3. 趋势线突破：价格有效突破下降趋势线，作为趋势转多的辅助信号
4. 趋势线跌破：价格有效跌破上升趋势线，作为止损/清仓信号

【本策略信号规则】
- 买入：空仓且收盘在下降线上方。优先「放量上穿」；若已在线上也可开仓（放量）；
  若刚上穿后若干根内仍在线上，即使本根未放量也可补买（突破根放量即可）。
- 卖出（三个条件，任一成立即卖；原因按 2→1→3 优先级记录）：
  1) 价格有效跌破上升趋势线（收盘价低于趋势线超过 TRENDLINE_TOUCH_PCT）
  2) 跟踪止损触发（锚点＝持仓期最高价 × (1 - TRS_STOP_PCT%)）
  3) 结构止损：收盘跌破「入场后最近一个已确认 swing low」（USE_STRUCT_STOP，v2.4 新增）
- 趋势线有效期：需要至少 3 个有效触点才认为趋势线成立
- 周期：60分钟

【v2.4 / 2026-09-18】依据《159949趋势线策略_卖出滞后诊断与优化方案》「方案 B｜叠加结构止损（收益优先）：S11」改造。
只动卖出侧，买入信号逐字保持 v2.3 不变（这样 S11 的回测结论才与新版本可比）：
  (1) TRS_STOP_PCT 由 8.0 收回 5.0（v2.3 的 8% 经回测证伪：卖出 93% 由破线触发，放宽只增大单笔回撤）；
  (2) 跟踪止损锚点由「当根收盘价」改为「持仓期最高价」，且只用「截至上一根」的信息更新
      （既修复 60m 振幅 1~2% 导致锚点系统性偏低的问题，也消除同一根 K 内「先用收盘抬止损、
       再用最低价判破」的时序偏差）；
  (3) 新增条件 3 结构止损——提供一条与斜线无关、贴近价格的防线（上升线在峰值处天然位于
      价格下方约 2%，再叠加 1% 破线缓冲，导致从峰值到卖出至少要回撤约 3%）。
主区间 2023/10/09~2026/08/26 实测（同一份买入信号，只换卖出规则）：
  总收益 213.7% → 276.1%，CAGR 49.2% → 59.0%，夏普 1.79 → 2.24，卡玛 2.22 → 3.37，
  平均回吐 2.77pp → 2.18pp，峰值→卖出平均滞后 6.3 根 → 3.8 根；
  代价：回合数 78 → 96，含费（单边万5）后 241.9% 与不加结构止损的 241.5% 基本持平。
适用账户：佣金在万 2 以内、能承受更高换手。若更看重回撤与成本，改用方案 C（买入距离约束）。
本版有意保留、不修正的既有缺陷（改动会改变买入信号，破坏与上述回测的可比性）：
  - 放量均线含自身（实际门槛 1.227x 而非标注的 1.2x）
  - 买入路径 2「已在下降线上方」无距离约束，可在远离下降线处追高
  - 回测用后复权 'back'、实盘用不复权 'none'；回测限价、实盘对手价
（v2.3 由 v2.2 另存：跟踪止损 TRS_STOP_PCT 由 5 改为 8。v2.2 未覆盖。）

【159622 v2.5 / 2026-10-08】撤单后同根补单（移植 159622vwap30m v2.0 同款）：委托超时(ORDER_TIMEOUT=10s)撤单确认后，立即按未成交剩余股数 m_nVolumeTotalOriginal-m_nVolumeTraded（整百）以对手价重新下单——买侧直接补、卖侧 min(剩余,持仓)；撤→补可循环直至全成，首次下单仍为对手价。
【159622 v2.4 / 2026-09-30】实盘买入股数按下单时现价校核（只减不加）：现价高于信号参考价时按现价反推股数（预留佣金5元），防补决策旧 bar 价与现价偏离被柜台拒单（20260930 案例：1000股@1.218算、1.235下单+5佣金 vs 可用1233 差7元被拒，无委托记录）。现价取 get_full_tick 的 max(最新价,卖一)，取不到/回测维持原逻辑；现价低于信号价不加仓。_try_buy 与 _try_buy_up_to 两处生效。
【159622 v2.3 / 2026-09-30】修复手工线锚点换算单位错配：QMT df.index 实测为'YYYYMMDDHHMMSS' 字符串（int64 后约 2e13），与锚点毫秒 timetag（约 1.7e12）量级不符，锚点被误判到窗口外左侧，斜率/线值成天文数字（v2.2 日志 斜率-0.000001、线值-609.5 的根因）。现统一归一到毫秒 timetag；锚点支持 8 位（按当日 15:00）与 12 位（按原时刻）。
【159622 v2.2 / 2026-09-30】手工线不再等连续 3 根确认。下降线按两锚点平行上移 MANUAL_LINE_SHIFT_PCT=0.5% 后，本根开盘或收盘站上即买（不看放量）；上升线平行下移 0.5% 后，本根开盘或收盘跌破即卖。自动拟合线仍用 3 根确认、破线 1.5%、放量 1.2。跟踪止损/结构止损/OSS 同 v2.1。v2.1 未覆盖。

【159622 v2.1 / 2026-09-30】成交后写 OSS 账本由 10 秒改为 60 秒（OSS_PUT_AFTER_DEAL_SEC=60）。
tradelog 仍长期追加同一个 tradelog_a.txt，禁止 GET 全文；position.json 仍 GET+PUT。
未到延迟则 2s 定时器跳过，不 sleep。买卖规则与 v2 相同。v2 未覆盖。

【159622 v2 / 2026-09-25】由 159949 v2.7 另存。标的 159622.SZ。
`15962260m_补齐.csv` 972 组（v2.7 逻辑：峰值跟踪止损 + 结构止损 S11）综合分最高：
MIN_TOUCHES=3, CONFIRM=3, LOOKBACK=40~160, TOUCH=1.5%, TRS=5%, VOL=1.2。
全样本约 CAGR 27.5%、回撤 12.8%、90 笔。人工线默认关闭；手画上升线破线仍用 MANUAL_LINE_BREAK_PCT=0。
bucket=quantlily，prefix=159622Trendline60m/（与 159949 及旧 v1 账本隔离）。v1 未覆盖。

【v2.6 / 2026-09-19】OSS 账本（对齐 159622 vwap60m v7.5）：实盘持仓只读 OSS position.json，不读柜台 POSITION；
买入预算=min(柜台可用, OSS._available_cash)×POSITION_CASH_PCT×0.999；deal_callback 只改内存，主线程 2s flush
成交后延迟 OSS_PUT_AFTER_DEAL_SEC 再 PUT；tradelog 长期追加 tradelog_a.txt（禁止 GET 全文）。
账本字段：volume / _available_cash / trs_stop / long_peak / long_struct_low / long_bars_held。
bucket=quantlily，prefix=159622Trendline60m/。

【v2.5 / 2026-09-18】新增「人工线 MANUAL_LINE」开关（默认关闭＝逻辑与 v2.4 完全一致）。
在 QMT 图表上画好趋势线后，把两个锚点（K 线时间 + 价格）填进 MANUAL_LINE_UP / MANUAL_LINE_DOWN，
策略即用你手画的线替换自动拟合线：UP 线接管卖出条件 1（跌破上升线），DOWN 线接管买入（突破下降线）。
  - 锚点时间支持 'YYYYMMDD'（取该日 15:00 那根）或 'YYYYMMDDHHMM'（不晚于该时刻的最后一根 60m K）；
  - 锚点落在取数窗口内则精确换算；在窗口外按平均 K 线间隔外推（与图表 K 线等距的画法一致）；
  - 启用后取数窗口扩至 MANUAL_FETCH_BARS 根（约 150 个交易日）；
  - 价格口径须与数据一致：实盘不复权＝图表所见价；回测须填后复权价；
  - 换算失败（格式错/锚点同根）时自动沿用自动拟合线并打一行日志，不会静默停摆。

【启动状态对齐（仅实盘 init）】
- 启动时读取 JSON 中的 target_volume（股数，会自动向下取整到 100 的整数倍），与当前账户可用持仓对比。
- 实盘少于目标则按差额下买委托（不超过资金与 ACCOUNT_MONEY 上限）；多于目标则卖出 min(差额, 可用持仓)。
- 文件路径：优先 TARGET_POSITION_FILE；若为空且未禁止本地 IO，则使用 STRATEGY_PATH/STRATEGY_NAME/target_position.json。
- 若 BROKER_FORBIDS_FILE_IO=True，必须将 TARGET_POSITION_FILE 设为可读绝对路径，否则跳过对齐。
- 示例 JSON：{"target_volume": 5000}

【v2 波动窗】回看根数不固定：用 ATR% 估一个起始窗口，触点不够再加长，直到 MIN_TOUCHES 或 LOOKBACK_MAX。
摆动点窗口也随 ATR 在 SWING_WINDOW_MIN~MAX 之间变化。升破下降线 / 跌破上升线须连续 TRENDLINE_CONFIRM_BARS 根收盘都在线侧，才允许开平仓（跟踪止损仍当根触发）。
v1.1 的固定 BREAKOUT_LOOKBACK / 触点按窗口内摆动点数放宽 已去掉。

【60分钟参数说明】
- MIN_TOUCHES: 趋势线最少触点数（固定，不够就加长回看，不放宽）
- LOOKBACK_MIN/MAX: 回看根数上下限；起始值 = LOOKBACK_MIN * (ATR%/ATR_PCT_REF)
- SWING_WINDOW_MIN/MAX: 摆动点左右窗口随波动伸缩
- TRENDLINE_CONFIRM_BARS: 升破/跌破连续 N 根收盘确认
- TRS_STOP_PCT: 跟踪止损（不走 N 根确认）；锚点＝持仓期最高价，v2.4 由 8% 收回 5%
- USE_STRUCT_STOP: v2.4 结构止损开关——收盘跌破「入场后最近一个已确认 swing low」即卖出
- MANUAL_LINE_UP/DOWN: v2.5 人工线锚点，填 None 用自动拟合（默认）；填两个锚点则覆盖对应线
- MANUAL_LINE_BREAK_PCT: 自动线不用。v2.2 手工线改用 MANUAL_LINE_SHIFT_PCT：下降线上移、上升线下移，开盘或收盘越过即买卖
- MANUAL_LINE_SHIFT_PCT: 手工线相对两锚点直线的平行偏移（%）
- BREAKOUT_VOL_RATIO: 放量阈值
'''
import os
import sys
import json
import hmac
import hashlib
import base64
import socket
import time as ttime
import requests
from datetime import datetime, time, timedelta
from urllib.parse import quote as _quote, urlparse as _urlparse
import importlib.util


def _ensure_stdlib_ast():
    '''一创 QMT 执行策略时会把残缺 ast 塞进 sys.modules，pandas/numpy 导入可能报 ast.mod。'''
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

# =========== 参数配置 ===========
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 1000000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
# True=券商禁止本地文件 IO；状态走 OSS，不写本地 JSON
BROKER_FORBIDS_FILE_IO = True

# ---------- 阿里云 OSS：position.json / tradelog_a.txt ----------
OSS_STRATEGY_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantlily'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_HTTP_PROXY_ENABLED = False
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'
OSS_HTTP_TIMEOUT_SEC = 12
OSS_PUT_MIN_INTERVAL_SEC = 3.0
OSS_PUT_AFTER_DEAL_SEC = 60.0  # 成交回报后延迟 1 分钟再写 position.json；未到则跳过不 sleep
OSS_OBJECT_PREFIX = '159622Trendline60m/'
OSS_POSITION_META_KEYS = ('_available_cash',)

STRATEGY_NAME = '159622趋势线60mS11'
SCRIPT_VERSION = '159622Trendline60m-20261008-v2.5-cancelReorder'
ORDER_TIMEOUT = 10

SYMBOL = '159622.SZ'
CODE_LIST = [SYMBOL]
BAR_PERIOD = '60m'

# 趋势线：触点固定、回看随波动、升破/跌破 N 根确认
TRENDLINE_TOUCH_PCT = 1.5   # 价格与趋势线距离阈值（%）；15962260m_补齐 网格最优
MIN_TOUCHES = 3             # 最少触点数（固定，不够则加长回看）
TRENDLINE_CONFIRM_BARS = 3  # 升破/跌破须连续 N 根收盘都在线侧

ATR_PERIOD = 14             # 用 ATR 度量波动
ATR_PCT_REF = 0.012         # 约 1.2% ATR 对应 LOOKBACK_MIN
LOOKBACK_MIN = 40           # 最短回看；15962260m_补齐 网格最优
LOOKBACK_MAX = 160          # 最长回看（约 40 个交易日）
LOOKBACK_STEP = 8           # 触点不够时每次加长
SWING_WINDOW_MIN = 3        # 摆动点窗口下限
SWING_WINDOW_MAX = 12       # 摆动点窗口上限
SWING_ATR_SCALE = 400       # swing ≈ clamp(round(ATR% * scale), MIN, MAX)

# 止损参数（60分钟版 - 更紧）
# v2.4：锚点改为「持仓期最高价」后，5% 才是最优档（锚点=收盘价时 5% vs 8% 只差 19.6pp；
#       锚点=最高价时 5% vs 8% 差 69.1pp）。故由 v2.3 的 8.0 收回 5.0。
TRS_STOP_PCT = 5.0         # 跟踪止损比例（%），锚点＝持仓期最高价
# v2.4 结构止损：收盘跌破「入场后最近一个已确认 swing low」即卖出。
# 这是与趋势线斜率无关的第二条防线；置 False 即退化为「方案 A」。
USE_STRUCT_STOP = True

# ---------- v2.5 人工线：把你手画的线转录给策略 ----------
# 在 QMT 图表上画好线，取两个锚点（该锚点所属 K 线的时间 + 价格）填进来：
#   MANUAL_LINE_UP   手画上升趋势线（支撑）：覆盖自动拟合线，接管卖出条件 1「跌破上升线」
#   MANUAL_LINE_DOWN 手画下降趋势线（压力）：覆盖自动拟合线，接管买入「突破下降线」
# 每条线 = 两个锚点 ((时间1, 价格1), (时间2, 价格2))；时间 'YYYYMMDD'（该日 15:00 根）
# 或 'YYYYMMDDHHMM'（不晚于该时刻的最后一根 60m K）。价格填图表所见价（实盘=不复权；
# 回测须填后复权价）。填 None 则用自动拟合线（默认，＝v2.4 行为，回测结论仍适用）。
MANUAL_LINE_UP = None        # 例：(('20260901', 0.520), ('20260915', 0.548))
MANUAL_LINE_DOWN = (('20260922',1.240),('20260929',1.220))       # 例：(('20260810', 0.500), ('20260820', 0.480))
MANUAL_FETCH_BARS = 600      # 人工线启用时的取数根数（60m 约 150 个交易日，尽量把锚点包进窗口）
# v2.2：手工线相对两锚点直线平行偏移（%）。下降线上移、上升线下移，用来滤掉贴线毛刺。
# 越过偏移后的线即可：本根开盘或收盘站上下降线就买，开盘或收盘跌破上升线就卖。不等 3 根确认，买也不看放量。
MANUAL_LINE_SHIFT_PCT = 0.5
# 手画上升线旧阈值。v2.2 手工线卖出改走平行下移，不再用本值；自动拟合线仍用 TRENDLINE_TOUCH_PCT=1.5。
MANUAL_LINE_BREAK_PCT = 0.0

# 突破时成交量确认（60分钟版 - 稍低要求）
BREAKOUT_VOL_RATIO = 1.2  # 突破时成交量需 >= 均量的倍数；15962260m_补齐 网格最优
VOL_MA_PERIOD = 10        # 成交量均线周期（从20降到10）
# 买入：不只抓上穿那一根。已在下降线上方且放量也可开仓；突破后 N 根内仍在线上可补买。
ALLOW_BUY_ALREADY_ABOVE_DOWNTREND = True
BREAKOUT_CATCHUP_BARS = 8  # 含本根，60m 约 2 个交易日

# 日志：已不再逐根打印行情；仅开仓/平仓/成交回报等简短行（本开关保留兼容，当前未使用）
LOG_SIGNAL = False
POSITION_CASH_PCT = 1.0
# 回测：开仓用 ORDER_TYPE_MONEY；金额=柜台可用×0.999×POSITION_CASH_PCT（卖出后复利满仓，不重置为 ACCOUNT_MONEY）。
# 界面初始资金建议≥ ACCOUNT_MONEY。QMT 回测若设「保证金比例」为非 0，会压缩可用购买力（易表现为只买到约三分之一）；普通股票/ETF 满仓回测可改为 0%。

# ---------- 启动状态对齐（实盘 init 一次）----------
ENABLE_STATE_ALIGN = True
# 目标仓位 JSON。留空则：未禁止 IO 时使用 STRATEGY_PATH/STRATEGY_NAME/target_position.json；禁止 IO 时必须填绝对路径。
TARGET_POSITION_FILE = r''
ALIGN_LOG_TAG = '[状态对齐]'

# =========== 全局变量 ===========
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
gvar.long_stop_trs = None
gvar.data_warned = False
gvar.last_order_reason = ''  # 供成交回报一行展示（开仓/平仓理由简写）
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
gvar._oss_await_buy_ledger = False
gvar._oss_put_after_deal_mono = 0.0
gvar._oss_flush_busy = False
gvar._oss_tradelog_flush_deferred = False
gvar._oss_tradelog_append_pos = 0
# ---- v2.4 持仓态（与 long_stop_trs 同生命周期，开仓时建立、清仓时清空）----
gvar.long_peak = None        # 持仓期最高价，作为跟踪止损锚点
gvar.long_struct_low = None  # 结构止损位（入场后最近一个已确认 swing low）
gvar.long_bars_held = 0      # 入场后已处理的 K 根数，用于在滚动窗口内定位入场根
# ---- v2.5 人工线状态签名（启用/换线/失败时打一行日志，平时静默）----
gvar.manual_line_sig = {}

# passorder 常量
OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
ORDER_TYPE_MONEY = 1102  # 按金额（元）委托买入；回测用于避免股数单被柜台可用截断
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11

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
# =====================================================================

def _oss_sign_v1(method, object_key='', content_type='', content_md5='', subresource=''):
    date_gmt = datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')
    resource = '/' + OSS_BUCKET_NAME + '/'
    if object_key:
        resource += object_key
    if subresource:
        resource += '?' + subresource
    sts = '\n'.join([method, content_md5, content_type, date_gmt, resource])
    sig = base64.b64encode(
        hmac.new(OSS_ACCESS_KEY_SECRET.encode('utf-8'), sts.encode('utf-8'), hashlib.sha1).digest()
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
            print('[OSS-警告] 代理主机为 %s，一创 QMT 常拦截非公网 IP；请改为 127.0.0.1。' % proxy_host)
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
    gvar.oss_key_tradelog = pre + 'tradelog_a.txt'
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


def _oss_put_ready():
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
    return '%s: %s' % (type(exc).__name__, exc)


def _oss_tradelog_append_key():
    pre = OSS_OBJECT_PREFIX.strip()
    if not pre.endswith('/'):
        pre += '/'
    return pre + 'tradelog_a.txt'


def _oss_extract_next_append_pos(resp):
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


def _oss_live_tradelog_batch_begin():
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return False
    gvar.oss_tradelog_batch_active = True
    return True


def _oss_flush_pending_tradelog(force=False):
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
    if broker_available is None:
        broker_available = _broker_available_cash()
    oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', 0) or 0))
    base = min(float(broker_available), oss_cash)
    return 0.999 * base * float(POSITION_CASH_PCT)


def _seed_ledger_cash_from_broker():
    gvar.strategy_position = {}
    cash = _broker_available_cash()
    gvar.strategy_available_cash = cash if cash > 0 else float(ACCOUNT_MONEY)


def _strategy_store_key():
    return SYMBOL


def _norm_symbol_for_position(code, ex):
    exu = str(ex).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    return ('%s.%s' % (code, exu)).upper()


def _ledger_entry_for_symbol():
    target = SYMBOL.upper()
    for k, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(k) or not isinstance(ent, dict):
            continue
        kn = str(k).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if kn == target:
            return ent
    return None


def _pos_entry_from_info(info):
    entry = {'volume': int((info or {}).get('volume', 0) or 0)}
    for fld, nd in (('trs_stop', 4), ('long_peak', 4), ('long_struct_low', 4)):
        raw = (info or {}).get(fld)
        if raw is None:
            continue
        try:
            entry[fld] = round(float(raw), nd)
        except (TypeError, ValueError):
            pass
    bh = (info or {}).get('long_bars_held')
    if bh is not None:
        try:
            entry['long_bars_held'] = int(bh)
        except (TypeError, ValueError):
            pass
    bd = str((info or {}).get('buy_date') or '').strip()
    if len(bd) >= 8:
        entry['buy_date'] = bd[:8]
    return entry


def _collect_strategy_position_dict():
    to_save = {}
    for code, pos_info in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(pos_info, dict):
            continue
        to_save[code] = _pos_entry_from_info(pos_info)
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
        log_info('[OSS] PUT position.json 失败（稍后重试）: %s' % _format_write_exception(e))
        return False
    gvar._oss_position_last_blob = blob
    return True


def _live_has_pending_strategy_orders():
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
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    for order in order_list:
        try:
            ot = order.m_strInsertDate + order.m_strInsertTime
            if ot < stg_time_str:
                continue
            if int(getattr(order, 'm_nOrderStatus', -1)) in pending_st:
                return True
        except Exception:
            continue
    return False


def flush_deferred_oss_position(ContextInfo, log_pending_defer=False):
    '''2s 主线程：先写 position（限速+成交后延迟），同一轮不写 tradelog。'''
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
                    if _position_json_blob(to_save) == getattr(gvar, '_oss_position_last_blob', None):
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


def _sync_hold_state_to_ledger():
    '''把峰值/跟踪止损/结构位写入内存账本，延迟 PUT（blob 不变则 2s flush 会跳过）。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    if _position_volume() < 100:
        return
    pk = _strategy_store_key()
    st = dict(_ledger_entry_for_symbol() or {})
    st['volume'] = int(_position_volume())
    if gvar.long_stop_trs is not None:
        try:
            st['trs_stop'] = round(float(gvar.long_stop_trs), 4)
        except (TypeError, ValueError):
            pass
    if gvar.long_peak is not None:
        try:
            st['long_peak'] = round(float(gvar.long_peak), 4)
        except (TypeError, ValueError):
            pass
    if gvar.long_struct_low is not None:
        try:
            st['long_struct_low'] = round(float(gvar.long_struct_low), 4)
        except (TypeError, ValueError):
            pass
    st['long_bars_held'] = int(gvar.long_bars_held or 0)
    gvar.strategy_position[pk] = st
    save_strategy_position(defer_oss=True)


def _restore_hold_state_from_ledger():
    '''重启：从 OSS 账本恢复跟踪止损/峰值/结构位。'''
    st = _ledger_entry_for_symbol()
    if not st or int(st.get('volume', 0) or 0) < 100:
        return
    ts = st.get('trs_stop')
    if ts is not None:
        try:
            gvar.long_stop_trs = float(ts)
        except (TypeError, ValueError):
            pass
    pk = st.get('long_peak')
    if pk is not None:
        try:
            gvar.long_peak = float(pk)
        except (TypeError, ValueError):
            pass
    sl = st.get('long_struct_low')
    if sl is not None:
        try:
            gvar.long_struct_low = float(sl)
        except (TypeError, ValueError):
            pass
    try:
        gvar.long_bars_held = int(st.get('long_bars_held', 0) or 0)
    except (TypeError, ValueError):
        gvar.long_bars_held = 0
    log_info('[OSS] 已恢复持仓态 volume=%d peak=%s trs=%s struct=%s held=%s' % (
        int(st.get('volume', 0) or 0),
        gvar.long_peak, gvar.long_stop_trs, gvar.long_struct_low, gvar.long_bars_held,
    ))


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = getattr(ContextInfo, 'do_back_test', False)
    gvar.last_bar_time = None
    gvar.long_stop_trs = None
    gvar.long_peak = None
    gvar.long_struct_low = None
    gvar.long_bars_held = 0
    gvar.data_warned = False
    gvar.manual_line_sig = {}

    if gvar.is_backtest:
        log_info('[趋势线60m v2.2/S11+OSS] 回测 标的=%s 资金=%s 触点>=%d 确认=%d根 回看%d~%d ATR=%d '
                 '跟踪止损=%.1f%%(锚=持仓期最高价) 结构止损=%s 放量=%.1fx 手工线偏移=%.2f%% UP=%s DOWN=%s'
                 % (SYMBOL, ACCOUNT_MONEY, MIN_TOUCHES, TRENDLINE_CONFIRM_BARS,
                    LOOKBACK_MIN, LOOKBACK_MAX, ATR_PERIOD, TRS_STOP_PCT,
                    '开' if USE_STRUCT_STOP else '关', BREAKOUT_VOL_RATIO,
                    MANUAL_LINE_SHIFT_PCT, MANUAL_LINE_UP, MANUAL_LINE_DOWN))
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, '60m', '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('[趋势线60m v2.2 OSS] 实盘 标的=%s 只读账本；手工线平行偏移=%.2f%%（下降线上移/上升线下移，开盘或收盘越过即买卖）' % (
            SYMBOL, MANUAL_LINE_SHIFT_PCT))
        log_info('[%s] tradelog 长期追加同一文件不 GET；position.json 仍 GET+PUT；成交后延迟 %.0fs 再写账本' % (
            SCRIPT_VERSION, float(OSS_PUT_AFTER_DEAL_SEC)))
        gvar.quick_trade = 1
        gvar._oss_tradelog_append_pos = 0
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        _warn_oss_broker_ledger_mismatch()
        _restore_hold_state_from_ledger()
        handle_history_orders(ContextInfo)
        align_position_on_startup(ContextInfo)
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_trendline', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', rt)


# ==================== 趋势线核心算法 ====================

def find_swing_lows(lows, window):
    '''寻找显著低点：该点低点比前后 window 根 K 的低点都低'''
    n = len(lows)
    indices = []
    for i in range(window, n - window):
        is_low = True
        for j in range(i - window, i + window + 1):
            if j == i:
                continue
            if lows[j] <= lows[i]:
                is_low = False
                break
        if is_low:
            indices.append(i)
    return indices


def find_swing_highs(highs, window):
    '''寻找显著高点：该点高点比前后 window 根 K 的高点都高'''
    n = len(highs)
    indices = []
    for i in range(window, n - window):
        is_high = True
        for j in range(i - window, i + window + 1):
            if j == i:
                continue
            if highs[j] >= highs[i]:
                is_high = False
                break
        if is_high:
            indices.append(i)
    return indices


def _atr_last(highs, lows, closes, period):
    '''简单 ATR：最近 period 根 True Range 均值。'''
    n = len(closes)
    if n < period + 1 or period <= 0:
        return None
    trs = []
    for i in range(n - period, n):
        prev_c = float(closes[i - 1])
        hi = float(highs[i])
        lo = float(lows[i])
        tr = max(hi - lo, abs(hi - prev_c), abs(lo - prev_c))
        trs.append(tr)
    return float(np.mean(trs)) if trs else None


def _adaptive_lookback(atr, close_px):
    '''波动大则回看加长，限制在 LOOKBACK_MIN~MAX。'''
    if atr is None or close_px is None or close_px <= 0:
        return int(LOOKBACK_MIN)
    atr_pct = float(atr) / float(close_px)
    ref = max(1e-8, float(ATR_PCT_REF))
    lb = int(round(float(LOOKBACK_MIN) * (atr_pct / ref)))
    return max(int(LOOKBACK_MIN), min(int(LOOKBACK_MAX), lb))


def _adaptive_swing_window(atr, close_px):
    '''波动大则摆动点窗口加大，过滤碎噪声。'''
    if atr is None or close_px is None or close_px <= 0:
        return int(SWING_WINDOW_MIN)
    atr_pct = float(atr) / float(close_px)
    w = int(round(atr_pct * float(SWING_ATR_SCALE)))
    return max(int(SWING_WINDOW_MIN), min(int(SWING_WINDOW_MAX), w))


def fit_trendline_min_touches(indices, values, current_idx, start_lookback, min_touches, touch_pct, slope_sign):
    '''
    从 start_lookback 起，窗口内摆动点不够或触点 < min_touches 就加长回看。
    用窗口内最早、最晚两个摆动点定线（经典趋势线），斜率须与 slope_sign 同向。
    成功返回 (slope, intercept, eff_lookback, touches)，否则 None。
    '''
    if not indices:
        return None
    raw = sorted(set(indices))
    try:
        need = max(2, int(min_touches))
    except (TypeError, ValueError):
        need = 2
    try:
        cap = int(LOOKBACK_MAX)
        step = max(1, int(LOOKBACK_STEP))
    except (TypeError, ValueError):
        cap, step = 160, 8
    hard = min(cap, max(1, int(current_idx)))
    eff = max(1, min(hard, int(start_lookback or 1)))
    while True:
        flt = [i for i in raw if current_idx - eff <= i <= current_idx]
        if len(flt) >= need:
            x0, x1 = flt[0], flt[-1]
            if x1 != x0:
                y0, y1 = float(values[x0]), float(values[x1])
                slope = (y1 - y0) / float(x1 - x0)
                intercept = y0 - slope * x0
                ok_dir = (slope_sign > 0 and slope > 0) or (slope_sign < 0 and slope < 0)
                if ok_dir:
                    touches, _ = count_touches(
                        raw, values, slope, intercept, touch_pct, current_idx, eff
                    )
                    if touches >= need:
                        return (slope, intercept, eff, int(touches))
        if eff >= hard:
            break
        nxt = min(hard, eff + step)
        if nxt <= eff:
            break
        eff = nxt
    return None


def trendline_value_at(slope, intercept, idx):
    '''计算趋势线在指定索引处的值'''
    return slope * idx + intercept


def manual_line_level(slope, intercept, idx, shift_pct):
    '''两锚点直线在 idx 的价格，再按百分比平行偏移。正数上移，负数下移。'''
    try:
        tv = float(trendline_value_at(slope, intercept, idx))
    except Exception:
        return None
    if not np.isfinite(tv) or tv <= 0:
        return None
    level = tv * (1.0 + float(shift_pct) / 100.0)
    if not np.isfinite(level) or level <= 0:
        return None
    return level


def count_touches(indices, values, slope, intercept, touch_pct, current_idx, lookback=None):
    '''统计趋势线被触及的次数（价格在 touch_pct% 范围内）'''
    if lookback is None:
        lookback = len(values)

    touch_count = 0
    touched_indices = []
    for i in indices:
        if i < current_idx - lookback or i > current_idx:
            continue
        tv = trendline_value_at(slope, intercept, i)
        if tv <= 0:
            continue
        dist_pct = abs(values[i] - tv) / tv * 100.0
        if dist_pct <= touch_pct:
            touch_count += 1
            touched_indices.append(i)
    return touch_count, touched_indices


def price_above_trendline(slope, intercept, price, idx):
    '''价格是否在趋势线之上'''
    tv = trendline_value_at(slope, intercept, idx)
    return price > tv


def _vol_surge_at(volumes, bar_i, period, ratio):
    '''第 bar_i 根是否放量（相对截至该根的成交量均线）。'''
    n = len(volumes)
    if bar_i < 0 or bar_i >= n:
        return False
    start = bar_i - period + 1
    if start < 0:
        start = 0
    ma = float(np.mean(volumes[start:bar_i + 1]))
    if ma <= 0:
        return float(volumes[bar_i]) > 0
    return float(volumes[bar_i]) >= ma * ratio


def _n_bars_all_above(slope, intercept, closes, n_bars):
    '''最近 n_bars 根收盘都在趋势线上方。'''
    n = len(closes)
    need = max(1, int(n_bars))
    if n < need:
        return False
    for k in range(1, need + 1):
        i = n - k
        if not price_above_trendline(slope, intercept, closes[i], i):
            return False
    return True


def _n_bars_all_below(slope, intercept, closes, n_bars):
    '''最近 n_bars 根收盘都在趋势线下方。'''
    n = len(closes)
    need = max(1, int(n_bars))
    if n < need:
        return False
    for k in range(1, need + 1):
        i = n - k
        if price_above_trendline(slope, intercept, closes[i], i):
            return False
    return True


def _downtrend_cross_up_on_bar(slope, intercept, closes, bar_i):
    '''本根收盘上穿下降线：上一根在线下，本根在线上。'''
    if bar_i < 1:
        return False
    above = price_above_trendline(slope, intercept, closes[bar_i], bar_i)
    prev_below = not price_above_trendline(slope, intercept, closes[bar_i - 1], bar_i - 1)
    return bool(above and prev_below)


def _recent_downtrend_breakout_bar(slope, intercept, closes, last_i, catchup_bars):
    '''从 last_i 往回（含本根）找最近一次上穿下降线的 K 索引；没有则 -1。'''
    if last_i < 1:
        return -1
    look = min(max(0, int(catchup_bars)), last_i)
    for back in range(0, look + 1):
        j = last_i - back
        if _downtrend_cross_up_on_bar(slope, intercept, closes, j):
            return j
    return -1


def price_distance_from_trendline_pct(slope, intercept, price, idx):
    '''价格偏离趋势线的百分比（正值=在上方，负值=在下方）'''
    tv = trendline_value_at(slope, intercept, idx)
    if tv <= 0:
        return 0.0
    return (price - tv) / tv * 100.0


# ==================== v2.5 人工线换算 ====================
# 把「图表上手画的线」（两个锚点）转成策略索引空间的 (slope, intercept)，
# 之后所有破线/升破判定函数（_n_bars_all_below 等）与自动拟合线完全共用。

def _dt_str_to_timetag(s):
    '''锚点时间 -> 毫秒 timetag（本地时区，与 QMT 图表一致）。
    'YYYYMMDD' 按该日 15:00（当日最后一根 60m K）；'YYYYMMDDHHMM'/'YYYYMMDDHHMMSS' 按原值。'''
    s = str(s).strip()
    try:
        if len(s) == 8 and s.isdigit():
            d = datetime.strptime(s, '%Y%m%d')
            return int(d.replace(hour=15, minute=0, second=0).timestamp() * 1000)
        for fmt in ('%Y%m%d%H%M%S', '%Y%m%d%H%M'):
            if (len(s) == 14 and fmt == '%Y%m%d%H%M%S') or (len(s) == 12 and fmt == '%Y%m%d%H%M'):
                return int(datetime.strptime(s, fmt).timestamp() * 1000)
    except ValueError:
        pass
    return None


def _manual_anchor_idx(tags, tt, gap_ms):
    '''锚点时间 -> 当前窗口内 K 线序号。
    锚点在窗口内：取不晚于锚点时间的最后一根（精确）；
    锚点在窗口外：按最近 40 根的平均间隔外推（与图表 K 线等距的画线语义一致）。'''
    n = len(tags)
    i = int(np.searchsorted(tags, tt, side='right')) - 1
    if 0 <= i < n:
        return i
    if gap_ms <= 0:
        return None
    if tt < tags[0]:
        return -max(1, int(round(float(tags[0] - tt) / gap_ms)))
    return (n - 1) + max(1, int(round(float(tt - tags[-1]) / gap_ms)))


def _normalize_index_to_ms(tags):
    '''K 线索引归一到毫秒 timetag（v2.3）。
    QMT get_market_data_ex 的 df.index 实测为 'YYYYMMDDHHMMSS' 字符串，int64 化后
    约 2e13；锚点 timetag 是真实毫秒（约 1.7e12）。量级错配会让锚点被误判到窗口外、
    gap 变成伪时间差（v2.2 手工线 斜率-0.000001/线值-609 的根因），此处统一转毫秒。''' 
    try:
        arr = np.asarray(tags, dtype='int64').copy()
        if len(arr) == 0:
            return None
        last = int(arr[-1])
        if last < 10 ** 11:          # 秒级 timetag（约 1.7e9）
            return arr * 1000
        if last < 10 ** 13:          # 毫秒 timetag（约 1.7e12）
            return arr
        for k in range(len(arr)):    # 14 位 YYYYMMDDHHMMSS 数字（约 2e13）
            s = str(int(arr[k]))
            if len(s) != 14:
                return None
            arr[k] = int(datetime.strptime(s, '%Y%m%d%H%M%S').timestamp() * 1000)
        return arr
    except Exception:
        return None


def _manual_line_fit(df, anchors):
    '''人工线锚点 ((t1,p1),(t2,p2)) -> 索引空间 (slope, intercept)。
    任一环节失败（格式错、锚点同根、锚点时间倒序）返回 None，调用方沿用自动拟合线。'''
    try:
        (t1s, p1), (t2s, p2) = anchors
        p1 = float(p1)
        p2 = float(p2)
    except Exception:
        return None
    tt1 = _dt_str_to_timetag(t1s)
    tt2 = _dt_str_to_timetag(t2s)
    if tt1 is None or tt2 is None or tt1 >= tt2:
        return None
    try:
        tags = _normalize_index_to_ms(np.asarray(df.index, dtype='int64'))
    except Exception:
        return None
    if tags is None:
        return None
    n = len(df)
    if n < 5:
        return None
    gap_ms = float(np.median(np.diff(tags[-41:])))
    i1 = _manual_anchor_idx(tags, tt1, gap_ms)
    i2 = _manual_anchor_idx(tags, tt2, gap_ms)
    if i1 is None or i2 is None or i1 == i2:
        return None
    slope = (p2 - p1) / float(i2 - i1)
    return (slope, p1 - slope * i1)


def _manual_line_notify(mode, fit, idx_now):
    '''人工线状态变化（首次启用/换线/换算失败）时打一行日志，平时静默不刷屏。'''
    if fit is None:
        sig = mode + ':FAIL'
    else:
        sig = '%s:slope=%.8f' % (mode, fit[0])
    if gvar.manual_line_sig.get(mode) == sig:
        return
    gvar.manual_line_sig[mode] = sig
    if fit is None:
        log_info('[人工线%s] 锚点换算失败，本根沿用自动拟合线（检查时间/价格格式、锚点时间须递增）' % mode)
    else:
        log_info('[人工线%s] 已启用，覆盖自动拟合线 | 斜率=%.6f 当前根线值=%.4f'
                 % (mode, fit[0], trendline_value_at(fit[0], fit[1], idx_now)))


def analyze_trendlines(df):
    '''
    波动自适应回看 + 固定最少触点。
    返回 dict 另含 atr、swing_window、lookback_seed、up/down_lookback。
    '''
    n = len(df)
    if n < SWING_WINDOW_MAX * 2 + ATR_PERIOD + 5:
        return None

    lows = df['low'].values.astype(float)
    highs = df['high'].values.astype(float)
    closes = df['close'].values.astype(float)
    current_idx = n - 1
    curr_close = float(closes[-1])
    atr = _atr_last(highs, lows, closes, ATR_PERIOD)
    swing_w = _adaptive_swing_window(atr, curr_close)
    seed_lb = _adaptive_lookback(atr, curr_close)

    swing_low_idx = find_swing_lows(lows, swing_w)
    swing_high_idx = find_swing_highs(highs, swing_w)

    up_line = None
    up_touches = 0
    up_dist = 0.0
    up_lb = seed_lb
    up_fit = fit_trendline_min_touches(
        swing_low_idx, lows, current_idx, seed_lb, MIN_TOUCHES, TRENDLINE_TOUCH_PCT, 1
    )
    if up_fit is not None:
        slope, intercept, up_lb, up_touches = up_fit
        up_line = (slope, intercept)
        up_dist = price_distance_from_trendline_pct(slope, intercept, curr_close, current_idx)

    down_line = None
    down_touches = 0
    down_dist = 0.0
    down_lb = seed_lb
    down_fit = fit_trendline_min_touches(
        swing_high_idx, highs, current_idx, seed_lb, MIN_TOUCHES, TRENDLINE_TOUCH_PCT, -1
    )
    if down_fit is not None:
        slope, intercept, down_lb, down_touches = down_fit
        down_line = (slope, intercept)
        down_dist = price_distance_from_trendline_pct(slope, intercept, curr_close, current_idx)

    return {
        'uptrend': up_line,
        'downtrend': down_line,
        'up_touches': up_touches,
        'down_touches': down_touches,
        'up_dist_pct': up_dist,
        'down_dist_pct': down_dist,
        'swing_lows': swing_low_idx,
        'swing_highs': swing_high_idx,
        'atr': atr,
        'swing_window': swing_w,
        'lookback_seed': seed_lb,
        'up_lookback': up_lb,
        'down_lookback': down_lb,
    }


# ==================== 交易逻辑 ====================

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


def _bar_index_to_dt_str(ix):
    if ix is None:
        return None
    try:
        return timetag_to_datetime(ix, '%Y%m%d%H%M%S')
    except Exception:
        try:
            return str(ix)[:14]
        except Exception:
            return None


def _bar_end_time_str(ContextInfo):
    if not gvar.is_backtest:
        try:
            now_s = datetime.now().strftime('%Y%m%d%H%M%S')
            data = ContextInfo.get_market_data_ex(
                fields=['close'], stock_code=CODE_LIST, period=BAR_PERIOD,
                end_time=now_s, count=3, dividend_type='none',
                fill_data=True, subscribe=True,
            )
            df = _pick_stock_df(data)
            if df is not None and len(df) >= 1:
                return _bar_index_to_dt_str(df.index[-1])
        except Exception as e:
            if not gvar.data_warned:
                gvar.data_warned = True
                log_info('实盘取最后一根K时间失败，回退 barpos: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _fetch_ohlcv(ContextInfo, end_time_str, count):
    div_type = 'none' if not gvar.is_backtest else 'back'
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close', 'volume'],
            stock_code=CODE_LIST,
            period=BAR_PERIOD,
            end_time=end_time_str,
            count=count,
            dividend_type=div_type,
            fill_data=True,
            subscribe=not gvar.is_backtest,
        )
    except Exception as e:
        log_info('get_market_data_ex: %s' % e)
        return None
    df = _pick_stock_df(data)
    if df is None:
        return None
    return _sort_df_time_asc(df)


def _passorder_price_type_px(ref_close_px):
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1


def _live_last_price_for_recheck(ContextInfo, px_f):
    """v2.4: 取下单时现价（max(最新价, 卖一)）用于股数校核；取不到/异常退回信号参考价 px_f。"""
    try:
        ticks = ContextInfo.get_full_tick([SYMBOL])
        if not ticks:
            return px_f
        tk = None
        if isinstance(ticks, dict):
            tk = ticks.get(SYMBOL)
        elif isinstance(ticks, (list, tuple)) and ticks:
            tk = ticks[0]
        if tk is None:
            return px_f
        def _g(attr):
            try:
                v = float(tk.get(attr, 0) or 0) if isinstance(tk, dict) else float(getattr(tk, attr, 0) or 0)
            except Exception:
                v = 0.0
            return v if v > 0 else 0.0
        last = _g('lastPrice') if 'lastPrice' in (tk if isinstance(tk, dict) else dir(tk)) else _g('m_dLastPrice')
        ask = 0.0
        try:
            arr = tk.get('askPrice') if isinstance(tk, dict) else getattr(tk, 'm_dAskPrice', None)
            if arr:
                ask = float(arr[0] or 0)
        except Exception:
            pass
        px = max(last, ask)
        return px if px > 0 else px_f
    except Exception:
        return px_f


def _live_recheck_volume_by_price(volume, px_f, available):
    """v2.4: 按现价校核买入股数（只减不加），预留佣金5元（不免5）。返回 (股数, 用价)；不足一手返回 (0, px_f)。"""
    try:
        volume = int(volume)
        px_f = float(px_f)
        available = float(available)
        if volume < 100 or px_f <= 0 or available <= 0:
            return volume, px_f
        if px_f * volume + 5.0 <= available:
            return volume, px_f
        vol2 = int((available - 5.0) * 0.999 / px_f / 100) * 100
        if vol2 >= 100:
            log_info('买入股数按现价校核 px=%.3f: %d -> %d（含佣金预扣5元）' % (px_f, volume, vol2))
            return vol2, px_f
        log_info('买入跳过：现价校核后资金不足一手 px=%.3f 可用=%.0f' % (px_f, available))
        return 0, px_f
    except Exception:
        return volume, px_f


def _position_volume():
    if gvar.is_backtest:
        try:
            position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
            sym_u = SYMBOL.upper()
            for p in position_list or []:
                c = getattr(p, 'm_strInstrumentID', '') or ''
                ex = getattr(p, 'm_strExchangeID', '') or ''
                code_u = ('%s.%s' % (c, ex)).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
                if code_u == sym_u:
                    return int(getattr(p, 'm_nVolume', 0) or 0)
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
            code_u = ('%s.%s' % (c, ex)).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            if code_u == sym_u:
                return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _try_buy(ContextInfo, px):
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return
    if px_f <= 0:
        return

    if gvar.is_backtest:
        # 回测：金额单按柜台可用（卖出后资金复利满仓）；股数单在部分终端仍按 m_dAvailable 截断
        account = None
        try:
            account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        except Exception:
            pass
        if account is None:
            log_info('回测买入跳过：无法读取账户资金')
            return
        available = float(getattr(account, 'm_dAvailable', 0) or 0)
        if ACCOUNT_MODE.upper() == 'MONEY':
            cash = 0.999 * available * float(POSITION_CASH_PCT)
        else:
            bal = float(getattr(account, 'm_dBalance', 0) or 0)
            cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
        money_amt = max(100, int(round(cash)))
        if money_amt < 100 or cash <= 0:
            log_info('回测买入跳过：可用不足（约%.0f元）' % available)
            return
        prt, prx = _passorder_price_type_px(px_f)
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        log_info('回测买入 金额委托=%d元（可用×0.999×POSITION_CASH_PCT）参考收=%.4f' % (money_amt, px_f))
        passorder(OPTYPE_BUY, ORDER_TYPE_MONEY, ACCOUNT_ID, SYMBOL,
                  prt, prx, money_amt, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        reason = (getattr(gvar, 'last_order_reason', '') or '开仓').strip()
        est_vol = int(money_amt / px_f / 100) * 100
        log_info('成交回报 买入 金额单(约%d股@%.3f) | %s' % (est_vol, px_f, reason))
        return

    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    available = float(getattr(account, 'm_dAvailable', 0) or 0)
    if ACCOUNT_MODE.upper() == 'MONEY':
        if getattr(gvar, 'use_oss_for_state', False):
            cash = _oss_buy_budget_cash(available)
        else:
            cash = 0.999 * min(available, float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT))
    else:
        bal = float(getattr(account, 'm_dBalance', 0) or 0)
        cash = 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)

    if cash <= 0:
        if getattr(gvar, 'use_oss_for_state', False):
            log_info('[%s] 买入跳过：可用资金不足 OSS=%.0f 柜台=%.0f' % (
                SCRIPT_VERSION,
                float(getattr(gvar, 'strategy_available_cash', 0) or 0),
                float(available),
            ))
        return
    volume = int(cash / px_f / 100) * 100
    if volume < 100:
        log_info('买入跳过：资金不足一手')
        return

    # v2.4: 实盘按下单时现价校核股数（补决策旧 bar 价与现价偏离的缺口，只减不加）
    if not gvar.is_backtest:
        px_chk = _live_last_price_for_recheck(ContextInfo, px_f)
        if px_chk > px_f + 1e-9:
            volume, _unused = _live_recheck_volume_by_price(volume, px_chk, available)
            if volume < 100:
                return

    prt, prx = _passorder_price_type_px(px_f)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('[%s] 买入委托 %d股 预算≈%.0f OSS可用=%.0f 柜台=%.0f' % (
            SCRIPT_VERSION, volume, cash,
            float(getattr(gvar, 'strategy_available_cash', 0) or 0),
            float(available)))
        gvar._oss_await_buy_ledger = True
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


def _sell_all(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    gvar.last_order_reason = str(reason or '平仓')
    prt, prx = _passorder_price_type_px(ref_close_px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        px_log = float(ref_close_px) if ref_close_px is not None else 0.0
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (volume, px_log, gvar.last_order_reason))


def _resolve_target_position_path():
    p = (TARGET_POSITION_FILE or '').strip()
    if p:
        return p
    if BROKER_FORBIDS_FILE_IO:
        return ''
    folder = gvar.strategy_folder
    if not folder:
        folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    return os.path.join(folder, 'target_position.json')


def _parse_target_volume(data):
    if not isinstance(data, dict):
        return None
    if 'target_volume' in data:
        return int(data['target_volume'])
    for k in (SYMBOL, '159622.SZ', '159622'):
        if k not in data:
            continue
        sub = data[k]
        if isinstance(sub, dict):
            if 'target_volume' in sub:
                return int(sub['target_volume'])
            if 'volume' in sub:
                return int(sub['volume'])
        else:
            return int(sub)
    return None


def _get_last_close_for_align(ContextInfo):
    try:
        now_s = datetime.now().strftime('%Y%m%d%H%M%S')
        data = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=CODE_LIST, period=BAR_PERIOD,
            end_time=now_s, count=2, dividend_type='none',
            fill_data=True, subscribe=True,
        )
        df = _pick_stock_df(data)
        if df is None or len(df) < 1:
            return None
        df = _sort_df_time_asc(df)
        return float(df['close'].iloc[-1])
    except Exception as e:
        log_info('%s 取价失败: %s' % (ALIGN_LOG_TAG, e))
        return None


def _align_cash_available():
    if gvar.is_backtest:
        return 0.0
    try:
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        available = float(getattr(account, 'm_dAvailable', 0) or 0)
        if ACCOUNT_MODE.upper() == 'MONEY':
            if getattr(gvar, 'use_oss_for_state', False):
                return _oss_buy_budget_cash(available)
            return 0.999 * min(available, float(ACCOUNT_MONEY) * float(POSITION_CASH_PCT))
        bal = float(getattr(account, 'm_dBalance', 0) or 0)
        return 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0) * float(POSITION_CASH_PCT)
    except Exception:
        return 0.0


def _try_buy_up_to(ContextInfo, px, want_shares):
    try:
        px_f = float(px)
    except (TypeError, ValueError):
        return
    if px_f <= 0 or want_shares < 100:
        return
    want_shares = int(want_shares // 100) * 100
    if want_shares < 100:
        return
    cash = _align_cash_available()
    if cash <= 0:
        log_info('%s 买入跳过：可用资金为0' % ALIGN_LOG_TAG)
        return
    max_vol = int(cash / px_f / 100) * 100
    volume = min(want_shares, max_vol)
    if volume < 100:
        log_info('%s 买入跳过：资金不足一手' % ALIGN_LOG_TAG)
        return
    # v2.4: 实盘按下单时现价校核股数（同 _try_buy，只减不加）
    if not gvar.is_backtest:
        px_chk = _live_last_price_for_recheck(ContextInfo, px_f)
        if px_chk > px_f + 1e-9:
            volume, _unused = _live_recheck_volume_by_price(volume, px_chk, cash)
            if volume < 100:
                return
    gvar.last_order_reason = '启动仓位对齐买'
    prt, prx = _passorder_price_type_px(px_f)
    uoi = STRATEGY_NAME + '_align_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        log_info('成交回报 买入 %d股 @%.3f | %s' % (volume, px_f, gvar.last_order_reason))


def _try_sell_shares(ContextInfo, want_shares, ref_close_px=None):
    can = _position_volume()
    vol = min(int(want_shares), int(can))
    if vol < 1:
        return
    try:
        px_f = float(ref_close_px) if ref_close_px is not None else None
    except (TypeError, ValueError):
        px_f = None
    prt, prx = _passorder_price_type_px(px_f)
    uoi = STRATEGY_NAME + '_align_' + datetime.now().strftime('%Y%m%d%H%M%S')
    gvar.last_order_reason = '启动仓位对齐卖'
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
              prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
    if gvar.is_backtest:
        px_log = float(ref_close_px) if ref_close_px is not None else 0.0
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (vol, px_log, gvar.last_order_reason))


def align_position_on_startup(ContextInfo):
    if gvar.is_backtest or not ENABLE_STATE_ALIGN:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('%s OSS 账本模式跳过本地 target_position 对齐（持仓以 position.json 为准）' % ALIGN_LOG_TAG)
        return
    path = _resolve_target_position_path()
    if not path:
        log_info('%s 未配置 TARGET_POSITION_FILE（禁止 IO 时无默认路径），跳过' % ALIGN_LOG_TAG)
        return
    if not os.path.isfile(path):
        log_info('%s 无文件 %s，跳过' % (ALIGN_LOG_TAG, path))
        return
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        log_info('%s 读取失败: %s' % (ALIGN_LOG_TAG, e))
        return
    try:
        target_raw = _parse_target_volume(data)
    except Exception as e:
        log_info('%s 解析 target_volume 失败: %s' % (ALIGN_LOG_TAG, e))
        return
    if target_raw is None:
        log_info('%s JSON 中无有效 target_volume' % ALIGN_LOG_TAG)
        return
    target = max(0, int(target_raw))
    target = (target // 100) * 100
    actual = _position_volume()
    diff = target - actual
    if diff == 0:
        log_info('%s 已与目标股数一致' % ALIGN_LOG_TAG)
        return
    px = _get_last_close_for_align(ContextInfo)
    if px is None or px <= 0:
        log_info('%s 无法取价，跳过对齐' % ALIGN_LOG_TAG)
        return
    log_info('%s 对齐下单 目标与实盘差额=%d股' % (ALIGN_LOG_TAG, diff))
    if diff > 0:
        _try_buy_up_to(ContextInfo, px, diff)
    else:
        sell_need = min(actual, -diff)
        _try_sell_shares(ContextInfo, sell_need, px)


def _run_trendline_strategy(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return

    # 需要足够 K 线：最长回看 + 最大摆动窗 + ATR
    need = LOOKBACK_MAX + SWING_WINDOW_MAX * 2 + TRENDLINE_CONFIRM_BARS + ATR_PERIOD + 10
    fetch_n = max(need, 200)
    # v2.5：人工线启用时扩大取数窗口，尽量把锚点包进窗口（包不进也能外推）
    if MANUAL_LINE_UP is not None or MANUAL_LINE_DOWN is not None:
        fetch_n = max(fetch_n, MANUAL_FETCH_BARS)
    df = _fetch_ohlcv(ContextInfo, dt_str, fetch_n)
    if df is None or len(df) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            got = len(df) if df is not None else 0
            log_info('数据不足: need=%d got=%d' % (need, got))
        return

    gvar.last_bar_time = dt_str

    # 分析趋势线
    ta = analyze_trendlines(df)
    if ta is None:
        return

    closes = df['close'].values.astype(float)
    opens = df['open'].values.astype(float)
    lows = df['low'].values.astype(float)
    highs = df['high'].values.astype(float)
    volumes = df['vol'].values if 'vol' in df.columns else df['volume'].values.astype(float)

    curr_close = closes[-1]
    curr_open = float(opens[-1])
    curr_low = lows[-1]
    curr_high = highs[-1]
    prev_close = closes[-2]
    curr_vol = float(volumes[-1])

    # 成交量均线（使用10根而非20根）
    vol_ma = float(np.mean(volumes[-VOL_MA_PERIOD:])) if len(volumes) >= VOL_MA_PERIOD else curr_vol
    vol_surge = curr_vol >= vol_ma * BREAKOUT_VOL_RATIO

    pos_vol = _position_volume()

    up_line = ta['uptrend']
    down_line = ta['downtrend']
    up_dist = ta['up_dist_pct']

    # ---- v2.5 人工线覆盖：填了锚点即替换对应自动拟合线；换算失败则沿用自动线 ----
    idx_now = len(df) - 1
    manual_up_active = False
    manual_down_active = False
    if MANUAL_LINE_UP is not None:
        fit_up = _manual_line_fit(df, MANUAL_LINE_UP)
        _manual_line_notify('UP', fit_up, idx_now)
        if fit_up is not None:
            up_line = fit_up
            up_dist = price_distance_from_trendline_pct(fit_up[0], fit_up[1], curr_close, idx_now)
            manual_up_active = True
    if MANUAL_LINE_DOWN is not None:
        fit_dn = _manual_line_fit(df, MANUAL_LINE_DOWN)
        _manual_line_notify('DOWN', fit_dn, idx_now)
        if fit_dn is not None:
            down_line = fit_dn
            manual_down_active = True

    # 不再逐根打印收盘价/距线百分比等；仅在出现开仓/平仓/成交回报时输出

    # ---- 买入逻辑 ----
    if pos_vol <= 0:
        buy_signal = False
        buy_reason = ''

        # 手工下降线：两锚点直线平行上移后，本根开盘或收盘站上即买，不等 3 根、不看放量。
        # 自动拟合线仍要连续确认，再走放量突破 / 已在线上 / 补买。
        if manual_down_active and down_line is not None:
            level = manual_line_level(
                down_line[0], down_line[1], len(df) - 1, MANUAL_LINE_SHIFT_PCT
            )
            if level is not None and (curr_open >= level or curr_close >= level):
                buy_signal = True
                open_ok = curr_open >= level
                close_ok = curr_close >= level
                if open_ok and close_ok:
                    buy_reason = '开盘或收盘站上手工下降线'
                elif open_ok:
                    buy_reason = '开盘站上手工下降线'
                else:
                    buy_reason = '收盘站上手工下降线'
        elif down_line is not None:
            idx = len(df) - 1
            ds, di_ln = down_line[0], down_line[1]
            above_now = price_above_trendline(ds, di_ln, curr_close, idx)
            confirmed_up = _n_bars_all_above(ds, di_ln, closes, TRENDLINE_CONFIRM_BARS)
            if above_now and confirmed_up:
                prev_below = not price_above_trendline(ds, di_ln, prev_close, idx - 1)
                brk_j = _recent_downtrend_breakout_bar(
                    ds, di_ln, closes, idx, BREAKOUT_CATCHUP_BARS
                )
                brk_vol = False
                if brk_j >= 0:
                    brk_vol = _vol_surge_at(
                        volumes, brk_j, VOL_MA_PERIOD, BREAKOUT_VOL_RATIO
                    )
                if prev_below and vol_surge:
                    buy_signal = True
                    buy_reason = '放量突破下降线'
                elif ALLOW_BUY_ALREADY_ABOVE_DOWNTREND and vol_surge:
                    buy_signal = True
                    buy_reason = '已在下降线上方'
                elif brk_j >= 0 and (vol_surge or brk_vol):
                    buy_signal = True
                    buy_reason = '突破后补买'

        if buy_signal:
            log_info('%s 开仓 %s | ATR回看种子=%s 降线回看=%s 摆动窗=%s 触点=%s 确认=%d'
                     % (dt_str, buy_reason, ta.get('lookback_seed'), ta.get('down_lookback'),
                        ta.get('swing_window'),
                        '人工线' if manual_down_active else ta.get('down_touches'),
                        TRENDLINE_CONFIRM_BARS))
            gvar.last_order_reason = buy_reason
            _try_buy(ContextInfo, curr_close)
            # 初始化持仓态（v2.4）
            # 峰值锚点以入场当根最高价起步（该信息在收盘时已确定，不是未来函数）；
            # 结构位留待入场后的第一根 K 线再建立，与回测引擎口径一致。
            if _position_volume() > 0:
                gvar.long_peak = curr_high
                gvar.long_stop_trs = curr_close * (1.0 - TRS_STOP_PCT / 100.0)
                gvar.long_struct_low = None
                gvar.long_bars_held = 0
                _sync_hold_state_to_ledger()

    # ---- 持仓管理（v2.4：跟踪止损锚点＝持仓期最高价 + 结构止损）----
    if pos_vol > 0:
        if gvar.long_peak is None:
            gvar.long_peak = curr_close        # 兜底：策略启动时账户已有持仓

        # 本根是入场后的第几根；据此刻画入场根在当前滚动窗口内的索引
        gvar.long_bars_held = int(gvar.long_bars_held or 0) + 1
        entry_i = len(df) - 1 - gvar.long_bars_held

        # 步骤 1：先用「截至上一根」的持仓期最高价抬高跟踪止损位。
        #   原码是「先用当根收盘价抬止损、再用当根最低价判是否破止损」，而最低价发生在收盘之前，
        #   那一刻止损其实还是旧值，会高估触发率。v2.4 改为只用上一根及更早的信息。
        anchor = gvar.long_peak * (1.0 - TRS_STOP_PCT / 100.0)
        if gvar.long_stop_trs is None:
            gvar.long_stop_trs = anchor
        else:
            gvar.long_stop_trs = max(gvar.long_stop_trs, anchor)

        # 步骤 2：维护结构位＝「入场后最近一个已确认 swing low」，低点只上移、不下移。
        #   find_swing_lows 只返回右侧 window 根已走完的点，故 swing_lows 里的都是已确认点。
        #   入场根仍在本窗口内（entry_i >= 0）时才更新；已滚出窗口则冻结在最后一次的值。
        if USE_STRUCT_STOP and entry_i >= 0:
            if gvar.long_struct_low is None:
                gvar.long_struct_low = float(np.min(lows[entry_i:]))
            sw_all = ta.get('swing_lows') or []
            after_entry = [b for b in sw_all if b > entry_i]
            if after_entry:
                gvar.long_struct_low = max(gvar.long_struct_low, float(lows[max(after_entry)]))

        # 步骤 3：卖出判定。原因按跟踪止损 → 破线 → 结构止损 记录，避免后写覆盖先写。
        sell_signal = False
        sell_reason = ''
        # 手工上升线：两锚点直线平行下移。没跌破时这里为 None，后面仍可走结构止损。
        manual_sell_level = None
        if manual_up_active and up_line is not None:
            manual_sell_level = manual_line_level(
                up_line[0], up_line[1], len(df) - 1, -MANUAL_LINE_SHIFT_PCT
            )
        manual_line_broken = (
            manual_sell_level is not None
            and (curr_open < manual_sell_level or curr_close < manual_sell_level)
        )

        # 条件 2：跟踪止损（归因优先级最高）
        if gvar.long_stop_trs is not None and curr_low <= gvar.long_stop_trs:
            sell_signal = True
            sell_reason = '跟踪止损'
        elif manual_line_broken:
            sell_signal = True
            open_brk = curr_open < manual_sell_level
            close_brk = curr_close < manual_sell_level
            if open_brk and close_brk:
                sell_reason = '开盘或收盘跌破手工上升线'
            elif open_brk:
                sell_reason = '开盘跌破手工上升线'
            else:
                sell_reason = '收盘跌破手工上升线'
        # 自动拟合线：连续 N 根收盘在上升线下方，且本根偏离超过触及阈值
        elif (not manual_up_active) and up_line is not None and up_dist < -TRENDLINE_TOUCH_PCT:
            us, ui_ln = up_line[0], up_line[1]
            if _n_bars_all_below(us, ui_ln, closes, TRENDLINE_CONFIRM_BARS):
                sell_signal = True
                sell_reason = '跌破上升线确认'
        # 条件 3：结构止损（v2.4 新增）——收盘跌破入场后最近一个已确认 swing low
        elif USE_STRUCT_STOP and gvar.long_struct_low is not None and curr_close < gvar.long_struct_low:
            sell_signal = True
            sell_reason = '跌破结构低点'

        if sell_signal:
            log_info('%s 平仓 %s | 收=%.4f 结构位=%s 跟踪位=%s 峰值=%.4f 持仓%d根'
                     % (dt_str, sell_reason, curr_close,
                        ('%.4f' % gvar.long_struct_low) if gvar.long_struct_low is not None else '-',
                        ('%.4f' % gvar.long_stop_trs) if gvar.long_stop_trs is not None else '-',
                        gvar.long_peak, gvar.long_bars_held))
            _sell_all(ContextInfo, pos_vol, sell_reason, curr_close)
            gvar.long_stop_trs = None
            gvar.long_peak = None
            gvar.long_struct_low = None
            gvar.long_bars_held = 0
        else:
            # 步骤 4：未卖出才用当根最高价抬高峰值锚点（下一根才生效，避免同根内未来函数）
            gvar.long_peak = max(gvar.long_peak, curr_high)
            _sync_hold_state_to_ledger()

    # 清仓后重置持仓态
    if _position_volume() <= 0:
        gvar.long_stop_trs = None
        gvar.long_peak = None
        gvar.long_struct_low = None
        gvar.long_bars_held = 0


# ==================== 入口 ====================

def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    _run_trendline_strategy(ContextInfo)


def on_timer_trendline(ContextInfo):
    if gvar.is_backtest:
        return
    batch = _oss_live_tradelog_batch_begin()
    try:
        _run_trendline_strategy(ContextInfo)
    finally:
        if batch:
            gvar.oss_tradelog_batch_active = False
            gvar._oss_tradelog_flush_deferred = True


# ==================== 辅助功能 ====================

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
                        log_info('[OSS] 刷新时 %s 仍为空，保留内存账本' % gvar.oss_key_position)
                        gvar._oss_empty_reload_warned = True
                    return
                log_info('[OSS] 云端尚无 position.json，将用柜台可用资金初始化 key=%s' % gvar.oss_key_position)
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
            for code, info in raw.items():
                if _reserved_position_key(code) or not isinstance(info, dict):
                    continue
                gvar.strategy_position[code] = _pos_entry_from_info(info)
            gvar._oss_position_last_blob = new_blob
            if not quiet:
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


def _warn_oss_broker_ledger_mismatch():
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    oss_vol = _position_volume()
    broker_vol = 0
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        su = SYMBOL.upper()
        for p in position_list or []:
            c = getattr(p, 'm_strInstrumentID', '') or ''
            ex = getattr(p, 'm_strExchangeID', '') or ''
            if _norm_symbol_for_position(c, ex) == su:
                broker_vol = int(getattr(p, 'm_nVolume', 0) or 0)
                break
    except Exception:
        return
    if broker_vol >= 100 and oss_vol <= 0:
        log_info('[OSS] 警告：柜台持仓 %d 股，OSS 账本为 0。请先改 position.json 再跑，避免重复买入。' % broker_vol)
    elif oss_vol >= 100 and broker_vol <= 0:
        log_info('[OSS] 警告：OSS 账本 %d 股，柜台为 0。请核对账本是否过期。' % oss_vol)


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
                gvar.strategy_position[SYMBOL] = {'volume': int(p.m_nVolume)}
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {}
    for p in position_list or []:
        ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        code = '%s.%s' % (p.m_strInstrumentID, ex)
        position_dict[code] = p.m_nVolume
    sym_vol = 0
    for c, v in position_dict.items():
        if c.upper() == SYMBOL.upper():
            sym_vol = int(v)
            break
    for ck in list((gvar.strategy_position or {}).keys()):
        ku = str(ck).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if ku != SYMBOL.upper():
            continue
        v_old = int(gvar.strategy_position.get(ck, {}).get('volume', 0) or 0)
        if sym_vol <= 0:
            del gvar.strategy_position[ck]
        elif sym_vol != v_old:
            gvar.strategy_position[ck]['volume'] = sym_vol
    save_strategy_position()


def handle_history_orders(ContextInfo):
    if gvar.is_backtest:
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER')
    if not order_list:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    for order in order_list:
        try:
            ot = order.m_strInsertDate + order.m_strInsertTime
            if ot >= stg:
                continue
            if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
                log_info('撤销历史委托: %s' % order.m_strOrderSysID)
        except Exception:
            pass


def is_trading_time():
    now_time = datetime.now().time()
    return (time(9, 30) <= now_time < time(11, 30)) or (time(13, 0) <= now_time < time(15, 0))


def handle_pending_orders(ContextInfo):
    if gvar.is_backtest or not is_trading_time():
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER')
    if not order_list:
        return
    stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    now_ts = datetime.now().strftime('%H%M%S')
    for order in order_list:
        try:
            ot = order.m_strInsertDate + order.m_strInsertTime
            if ot < stg or order.m_strOrderSysID in gvar.canceling_order_id_list:
                continue
            if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
                interval = datetime.strptime(now_ts, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
                if interval.total_seconds() > ORDER_TIMEOUT:
                    gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                    cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
        except Exception:
            pass


def handle_canceling_orders(ContextInfo):
    if gvar.is_backtest or not gvar.canceling_order_id_list:
        return
    if not is_trading_time():
        return
    try:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    except Exception:
        order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER')
    if not order_list:
        return
    for order in order_list:
        try:
            oid = order.m_strOrderSysID
            if oid not in gvar.canceling_order_id_list:
                continue
            if order.m_nOrderStatus in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
                gvar.canceling_order_id_list.remove(oid)
                # v2.5: 撤单确认后立即按最新行情（对手价）补足未成交剩余股数（移植 159622vwap30m v2.0）
                ord_total = int(getattr(order, 'm_nVolumeTotalOriginal', 0) or 0)
                ord_dealt = int(getattr(order, 'm_nVolumeTraded', 0) or 0)
                rem = int((ord_total - ord_dealt) / 100) * 100
                if rem >= 100:
                    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                    if order.m_nOffsetFlag == 48:   # 48=BUY
                        log_info('撤单补单 买入 %d股（委托%d 已成交%d）' % (rem, ord_total, ord_dealt))
                        passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
                                  PRTYPE_OPPOSITEBEST, -1, rem, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
                    else:
                        pos_now = _position_volume()
                        rem_sell = int(min(rem, pos_now) / 100) * 100
                        if rem_sell >= 100:
                            log_info('撤单补单 卖出 %d股（委托%d 已成交%d 持仓%d）' % (rem_sell, ord_total, ord_dealt, pos_now))
                            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL,
                                      PRTYPE_OPPOSITEBEST, -1, rem_sell, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        except Exception:
            pass


def deal_callback(ContextInfo, dealInfo):
    if gvar.is_backtest:
        return
    try:
        if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
            return
        stg = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
        if dealInfo.m_strTradeDate + dealInfo.m_strTradeTime < stg:
            return
        code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        d = 'BUY' if dealInfo.m_nOffsetFlag == 48 else 'SELL'
        vol = int(dealInfo.m_nVolume)
        px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
        update_strategy_position(code, d, vol, px, getattr(dealInfo, 'm_strTradeDate', None))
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
            if getattr(gvar, 'use_oss_for_state', False):
                if gvar.long_peak is None and px > 0:
                    gvar.long_peak = px
                    gvar.long_stop_trs = px * (1.0 - TRS_STOP_PCT / 100.0)
                    gvar.long_struct_low = None
                    gvar.long_bars_held = 0
                _sync_hold_state_to_ledger()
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
        gvar.strategy_position[key] = {'volume': 0}
    st = gvar.strategy_position[key]
    if not isinstance(st, dict):
        st = {'volume': int(st) if st else 0}
    v = int(st.get('volume', 0) or 0)
    vol = int(volume)
    try:
        tp = float(trade_price or 0)
    except (TypeError, ValueError):
        tp = 0.0
    if direction.upper() == 'BUY':
        st['volume'] = v + vol
        td = trade_date or datetime.now().strftime('%Y%m%d')
        st['buy_date'] = str(td)[:8]
        if tp > 0 and getattr(gvar, 'use_oss_for_state', False):
            gvar.strategy_available_cash = max(
                0.0, float(getattr(gvar, 'strategy_available_cash', 0)) - vol * tp)
    else:
        sold = min(vol, v) if v > 0 else vol
        st['volume'] = v - sold
        if sold > 0 and tp > 0 and getattr(gvar, 'use_oss_for_state', False):
            gvar.strategy_available_cash = float(getattr(gvar, 'strategy_available_cash', 0)) + sold * tp
    if st['volume'] <= 0:
        if key in gvar.strategy_position:
            del gvar.strategy_position[key]
        gvar.long_stop_trs = None
        gvar.long_peak = None
        gvar.long_struct_low = None
        gvar.long_bars_held = 0
    else:
        gvar.strategy_position[key] = st
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))
