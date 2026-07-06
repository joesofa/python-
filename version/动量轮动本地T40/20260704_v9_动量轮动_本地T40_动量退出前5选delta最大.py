#encoding:gbk
'''
动量轮动策略 V2 - 第一名集中版（回测+实盘一体，参照ETF效率动量轮动策略V4模式）
方向：做多
【交易节奏】
  - 每个交易日 09:35-09:40：用10日动量轮动；卖出与买入均在该窗口内执行一次
  - 买卖取价：5m 主图 09:35 那根 K 的收盘价（非日线收盘）
  - 至少持有一个自然日：仅当「上次成功买入日」早于「当前交易日」时才允许卖出池内仓
  - 换仓阈值：仅当新第一名相对当前持仓最强标的动量差 >= 0.1% 时才换仓
【轮动排序】10日收益率：(最新收盘价 / 10日前收盘价) - 1，只取第 1 名直接买入（无均线趋势过滤）；每个交易日交易窗口内打印完整动量排行表
【动量退出】持仓标的：今日 10 日动量较前一交易日下降 ≥ 3 个百分点（与排行同口径）则卖出；退出后买入从动量排名前 MOMENTUM_DROP_REPLACEMENT_TOP_N 中选 momentum_delta（今动量-昨动量）最大者（普通轮动仍买第一名）
【当日卖出不买回】当日已卖出的标的（动量退出/轮动卖出）当日不再买入；Top1 被过滤时向下选未卖出者
【仓位管理】仅持有轮动第 1 名，资金约 99% 用于该标的
【T+1】A股 ETF当日买入份额当日不可卖；卖出数量仅用柜台「可卖」m_nCanUseVolume；动量退出亦遵守买入日≠当日
【回测说明】日线/5m 回测均可；轮动买卖比价与委托参考价均取 5m 在 09:35 的 close；动量排名仍用日线；回测下单走 QMT 原生 passorder（固定价=上述 5m 收盘价）
【行情下载】回测 init 下载最近 7 日历天（增量见 动量轮动V2_download_state.json）；实盘 init 静默批量预下载 1d/5m/1m（汇总日志，失败不中断）
【OSS 账本仓位】实盘启用 OSS 时：position.json / tradelog.txt 走 HTTP + OSS V1 签名；持仓与 _available_cash 以 OSS 为准，deal_callback 仅处理备注为 STRATEGY_NAME 的本策略成交
【OSS 写入时机】成交回报只更新内存账本并 defer；position.json 须等本策略 **买/卖委托全部结束** 后由主线程 flush（避免半完成轮动落盘）
【OSS 轮动买入】先卖后买；卖单未完结且柜台可用 < 预估卖出额时不买。若柜台 m_dAvailable ≥ 本轮预估卖出额，可不等卖成交/OSS 账本刷新直接买；预算=min(柜台可用, OSS现金+预估卖出)×0.99
'''
# QMT runtime built-ins (use QMT's if present, else stub for IDE)
def _stub_get_trade_detail_data(*args, **kwargs):
    return []
def _stub_timetag_to_datetime(timetag, fmt): return ''
def _stub_download_history_data(*args, **kwargs): pass
get_trade_detail_data = globals().get('get_trade_detail_data', _stub_get_trade_detail_data)
timetag_to_datetime = globals().get('timetag_to_datetime', _stub_timetag_to_datetime)
download_history_data = globals().get('download_history_data', _stub_download_history_data)

# 保存 QMT 原生 passorder（如果有），在 gvar 之后用它
_passorder_qmt_ref = globals().get('passorder', None)

import time
import os
import json
import hmac
import hashlib
import base64
import datetime as _dt
from datetime import datetime, timedelta

# ===========参数设置==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
INIT_FUND = 1000000

# 交易窗口：09:35-09:40（5m 主图 9:35 收盘价取价）
STRATEGY_TRADETIME_START = '09:35:00'
STRATEGY_TRADETIME_END = '09:50:00'
TRADE_WINDOW_START = 93500
TRADE_WINDOW_END = 95000
# 轮动买卖取价：主图 5m，取 9:35 那根 K 的收盘价（与交易窗口对齐）
TRADE_PRICE_BAR_PERIOD = '5m'
TRADE_PRICE_END_HHMMSS = '093500'

# 回测 init 里 download_history_data：最近 N 日历天（替代固定起算日）
DOWNLOAD_LOOKBACK_DAYS = 7
# 增量下载
DOWNLOAD_INCREMENTAL = True
DOWNLOAD_OVERLAP_DAYS = 7
DOWNLOAD_FORCE_FULL = False  # True 时忽略状态文件，等价全量重下

# 动量/开仓参数
MOMENTUM_DAYS = 10          # 动量周期：10日
TOP_N = 1                   # 只买第一名
SWITCH_THRESHOLD = 0.001    # 换仓动量差阈值：0.1%
MOMENTUM_DROP_EXIT_PCT = 0.03  # 动量退出：今日10日动量较昨下降≥3个百分点（0.03）则卖
MOMENTUM_DROP_REPLACEMENT_TOP_N = 5  # 动量下降退出后：在动量前 N 名中选 momentum_delta 最大者买入

# 券商禁止本地 userdata 读写时设为 True（OSS 未启用且无本地路径时无法写 tradelog/position）
BROKER_FORBIDS_FILE_IO = True

# ---------- 阿里云 OSS：position.json / tradelog.txt ----------
OSS_STRATEGY_STATE_ENABLED = True
OSS_ACCESS_KEY_ID = ''
OSS_ACCESS_KEY_SECRET = ''
OSS_BUCKET_NAME = 'quantstategy-fwh'
OSS_ENDPOINT = 'https://' + OSS_BUCKET_NAME + '.oss-cn-shanghai.aliyuncs.com'
OSS_HTTP_PROXY_ENABLED = False
OSS_HTTP_PROXY_URL = 'http://127.0.0.1:8899'
OSS_HTTP_TIMEOUT_SEC = 12
OSS_OBJECT_PREFIX = 'MomentumRotationT40V2/'
OSS_POSITION_META_KEYS = ('_available_cash',)
_LOCAL_STRATEGY_ROOT = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users'

# 实盘 init：预下载近期行情（与 ETF OSS 版一致；汇总日志，不逐条刷屏）
STARTUP_DOWNLOAD_RECENT_ENABLED = True
STARTUP_DOWNLOAD_LOOKBACK_DAYS = 7
STARTUP_DOWNLOAD_PERIODS = ('1d', '5m', '1m')
# 实盘轮动：先卖后买，等待卖出委托结束再买入（秒）
LIVE_ROTATION_POST_SELL_MAX_WAIT_SEC = 30.0
LIVE_ROTATION_POST_SELL_POLL_SEC = 0.5
LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC = 0.5
LIVE_ROTATION_POST_BUY_MAX_WAIT_SEC = 30.0
LIVE_ROTATION_POST_BUY_POLL_SEC = 0.5
LIVE_ROTATION_POST_BUY_INITIAL_SLEEP_SEC = 0.3

# ===========全局变量==================
class GlobalVariable(object):
    pass
gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.daily_trade_date = None  # 上次成功买入的自然日（与持仓信息一致）
gvar.trade_window_executed_date = None  # 实盘：当日 09:35 窗口是否已执行过一轮（防定时器重复）
gvar.work_date_last = None
gvar.quick_trade = 0  # 回测 0 / 实盘 2
gvar.backtest_position_info = {}  # 回测：移动止损用本地记录（成本与最高价）；持仓数量以 QMT 为准
gvar.live_position_info = {}  # 非 OSS 实盘：{code: {'buy_price', 'buy_date'}}
gvar.strategy_folder = None
gvar.position_file = None
gvar.tradelog_file = None
gvar.strategy_position = {}  # OSS/本地账本：{code: {volume, buy_price, buy_date}}
gvar.strategy_available_cash = float(INIT_FUND)
gvar.use_oss_for_state = False
gvar.oss_key_position = None
gvar.oss_key_tradelog = None
gvar.oss_tradelog_batch_active = False
gvar._oss_tradelog_pending = []
gvar._oss_position_deferred = False
gvar._oss_empty_reload_warned = False
gvar._oss_position_last_blob = None
gvar.sold_codes_by_date = {}  # 'YYYY-MM-DD' -> set(当日已卖出、当日不再买入的代码)

if BROKER_FORBIDS_FILE_IO:
    gvar.strategy_folder = None
    gvar.position_file = None
    gvar.tradelog_file = None

LST_ETF = {
    "创业板指": "159915.SZ", "黄金ETF": "518880.SH", "中证消费": "159928.SZ",
    "中证1000": "512100.SH", "中证煤炭": "515220.SH", "CS人工智": "159819.SZ",
    "军工龙头": "512710.SH", "通信设备": "515880.SH", "日经ETF": "513520.SH",
    "科创50": "588000.SH", "光伏产业": "515790.SH", "细分化工": "159870.SZ",
    "800证保": "515630.SH", "动漫游戏": "159869.SZ", "SHS创新药": "159622.SZ",
    "CS电池": "159796.SZ", "CS稀金属": "562800.SH", "中证旅游": "159766.SZ",
    "金融科技": "159851.SZ", "中国互联网30": "159605.SZ", "机器人": "562500.SH",
    "科创半导体": "588200.SH", "绿色电力": "562550.SH"
}
CODE_LIST = list(LST_ETF.values())
STRATEGY_NAME = '动量轮动V2'
_CODE_TO_NAME = {v: k for k, v in LST_ETF.items()}

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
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


def _broker_file_io_blocked():
    return BROKER_FORBIDS_FILE_IO and not getattr(gvar, 'use_oss_for_state', False)


def _oss_sign_v1(method, object_key='', content_type='', content_md5=''):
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
        s = socket.socket()
        s.settimeout(5)
        s.connect((proxy_host, proxy_port))
        s.close()
    except Exception as e:
        print('[OSS-诊断] socket %s:%d 失败: %s' % (proxy_host, proxy_port, e))
    aid = (OSS_ACCESS_KEY_ID or '').strip()
    sec = (OSS_ACCESS_KEY_SECRET or '').strip()
    if not aid or not sec:
        raise RuntimeError('请设置 OSS_ACCESS_KEY_ID 与 OSS_ACCESS_KEY_SECRET（或源码填写）')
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


def _oss_put_utf8_body(key, text, content_type):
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
    resp = _req.put(_oss_url(key), headers=hdrs, data=data, timeout=to)
    if resp.status_code not in (200, 204):
        raise RuntimeError('OSS PUT %s status=%d body=%s' % (key, resp.status_code, resp.text[:200]))


def _format_write_exception(exc):
    return '%s: %s' % (type(exc).__name__, exc)


def _oss_append_tradelog_line(fragment):
    key = gvar.oss_key_tradelog
    try:
        prev = _oss_read_utf8_body(key)
    except Exception as e:
        print('[OSS] 读取 tradelog 失败，将从空文件追加:', e)
        prev = ''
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
        print('[OSS] flush tradelog GET 失败:', e)
        prev = ''
    try:
        _oss_put_utf8_body(key, prev + ''.join(pending), 'text/plain; charset=utf-8')
    except Exception as e:
        print('[OSS] flush tradelog PUT 失败:', e)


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
    out = {}
    for code, ent in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(ent, dict):
            continue
        vol = int(ent.get('volume', 0) or 0)
        if vol > 0:
            out[code] = dict(ent)
            out[code]['volume'] = vol
    return out


def reload_strategy_position_from_oss():
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    load_strategy_position(quiet=True)


def _seed_ledger_cash_from_init_fund():
    gvar.strategy_position = {}
    gvar.strategy_available_cash = float(INIT_FUND)


def _position_meta_from_entry(ent):
    info = {}
    if not isinstance(ent, dict):
        return info
    for k in ('buy_price', 'buy_date'):
        if k in ent and ent[k] is not None:
            info[k] = ent[k]
    if 'buy_price' in info:
        try:
            info['buy_price'] = float(info['buy_price'])
        except (TypeError, ValueError):
            pass
    return info


def _collect_strategy_position_dict():
    to_save = {}
    for code, pos_info in (gvar.strategy_position or {}).items():
        if _reserved_position_key(code) or not isinstance(pos_info, dict):
            continue
        entry = {'volume': int(pos_info.get('volume', 0) or 0)}
        entry.update(_position_meta_from_entry(pos_info))
        to_save[code] = entry
    if getattr(gvar, 'use_oss_for_state', False):
        to_save['_available_cash'] = round(float(getattr(gvar, 'strategy_available_cash', INIT_FUND)), 2)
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
        entry.update(_position_meta_from_entry(info))
        to_save[code] = entry
    return _position_json_blob(to_save)


def _oss_put_position_if_changed(to_save):
    blob = _position_json_blob(to_save)
    if blob == getattr(gvar, '_oss_position_last_blob', None):
        return False
    _oss_put_utf8_body(gvar.oss_key_position, blob, 'application/json; charset=utf-8')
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
    主策略定时线程写入延迟的 position.json。
    尚有本策略未结买/卖委托时不写入，避免轮动半完成（如已卖未买）的中间账本落盘。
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
            log_info('[OSS] 委托查询不可用，position.json 继续延迟至下周期')
        return
    if pending:
        if log_pending_defer:
            log_info('[OSS] 尚有未结买/卖委托，position.json 待全部成交后再写入')
        return
    try:
        to_save = _collect_strategy_position_dict()
        if _oss_put_position_if_changed(to_save):
            gvar._oss_position_deferred = False
            _oss_position_write_log()
        else:
            gvar._oss_position_deferred = False
    except Exception as e:
        log_info('[OSS] 延迟刷新 position.json 失败（将下周期重试）: %s' % e)


def init_strategy_files():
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
        log_info('券商禁止文件IO，已关闭本地日志与持仓文件；实盘持仓以 OSS position.json 为准')
        return
    gvar.strategy_folder = os.path.join(_LOCAL_STRATEGY_ROOT, STRATEGY_NAME)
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
                log_info('[OSS] 云端尚无 position.json，将用 INIT_FUND=%.0f 初始化 key=%s' % (
                    float(INIT_FUND), gvar.oss_key_position))
                _seed_ledger_cash_from_init_fund()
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
                    gvar.strategy_available_cash = float(INIT_FUND)
            else:
                gvar.strategy_available_cash = float(INIT_FUND)
                log_info('[OSS] position.json 未含 _available_cash，已按 INIT_FUND=%.0f 初始化' % float(INIT_FUND))
            for code, info in raw.items():
                if _reserved_position_key(code) or not isinstance(info, dict):
                    continue
                ent = {'volume': int(info.get('volume', 0) or 0)}
                ent.update(_position_meta_from_entry(info))
                gvar.strategy_position[code] = ent
            gvar._oss_position_last_blob = new_blob
            if quiet:
                if old_blob != new_blob:
                    log_info('[OSS] 账本已从 OSS 更新: pos=%s cash=%.2f' % (gvar.strategy_position, gvar.strategy_available_cash))
            else:
                log_info('[OSS] 加载策略持仓成功: %s cash=%.2f' % (gvar.strategy_position, gvar.strategy_available_cash))
        except Exception as e:
            log_info('[OSS] 加载策略持仓失败: %s' % e)
            gvar.strategy_position = {}
            gvar.strategy_available_cash = float(INIT_FUND)
        return
    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        gvar.strategy_position = {}
        return
    if os.path.isfile(gvar.position_file):
        try:
            with open(gvar.position_file, 'r', encoding='utf-8') as f:
                raw = json.load(f)
            gvar.strategy_position = {}
            if isinstance(raw, dict):
                cash_meta = raw.get('_available_cash')
                if cash_meta is not None:
                    try:
                        gvar.strategy_available_cash = max(0.0, float(cash_meta))
                    except (TypeError, ValueError):
                        gvar.strategy_available_cash = float(INIT_FUND)
                for code, info in raw.items():
                    if _reserved_position_key(code) or not isinstance(info, dict):
                        continue
                    ent = {'volume': int(info.get('volume', 0) or 0)}
                    ent.update(_position_meta_from_entry(info))
                    gvar.strategy_position[code] = ent
            log_info('加载策略持仓成功: %s' % gvar.strategy_position)
        except Exception as e:
            log_info('加载策略持仓失败: %s' % e)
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
            json.dump(to_save, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log_info('保存策略持仓失败: %s' % e)


def verify_and_update_position():
    if gvar.is_backtest:
        return
    if getattr(gvar, 'use_oss_for_state', False):
        log_info('[OSS] 跳过柜台持仓校验；持仓与 _available_cash 仅以 OSS position.json 为准')
        return


def update_strategy_position(code, direction, volume, deal_price=None, buy_date=None):
    if gvar.is_backtest:
        return
    code = _norm_code(code)
    if code not in CODE_LIST:
        return
    vol = int(volume or 0)
    if vol <= 0:
        return
    try:
        dp = float(deal_price or 0)
    except (TypeError, ValueError):
        dp = 0.0
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    old_vol = int(gvar.strategy_position[code].get('volume', 0) or 0)
    if direction.upper() == 'BUY':
        gvar.strategy_position[code]['volume'] = old_vol + vol
        if dp > 0:
            gvar.strategy_available_cash = max(0.0, float(gvar.strategy_available_cash) - vol * dp)
            if old_vol <= 0:
                gvar.strategy_position[code]['buy_price'] = dp
                if buy_date:
                    gvar.strategy_position[code]['buy_date'] = buy_date
    else:
        sold = min(vol, old_vol)
        gvar.strategy_position[code]['volume'] = old_vol - sold
        if dp >= 0:
            gvar.strategy_available_cash = float(gvar.strategy_available_cash) + sold * dp
        if gvar.strategy_position[code]['volume'] <= 0:
            del gvar.strategy_position[code]
    save_strategy_position(defer_oss=getattr(gvar, 'use_oss_for_state', False))


def _startup_download_recent_history():
    '''
    仅实盘：启动时批量 download_history_data，补全 CODE_LIST 近期 1d/5m/1m。
    end 为空表示下载到客户端当前可用的最新区间；汇总日志，单条失败不中断 init。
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


def _strategy_base_dir():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except Exception:
        return os.getcwd()

def _download_state_path():
    return os.path.join(_strategy_base_dir(), '动量轮动V2_download_state.json')

def _load_download_state():
    p = _download_state_path()
    if not os.path.isfile(p):
        return {}
    try:
        with open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}

def _save_download_state(state):
    if not state:
        return
    try:
        p = _download_state_path()
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log_info('保存下载状态失败: %s' % e)

def _today_ymd():
    return datetime.now().strftime('%Y%m%d')

def _today_at_hms(hms_str):
    '''把 HH:MM:SS 解析为今日 datetime（用于定时器起始时刻）'''
    parts = str(hms_str).strip().split(':')
    h = int(parts[0]) if parts else 0
    m = int(parts[1]) if len(parts) > 1 else 0
    s = int(parts[2]) if len(parts) > 2 else 0
    now = datetime.now()
    return now.replace(hour=h, minute=m, second=s, microsecond=0)

def _live_now_yymmdd_hhmmss():
    '''实盘定时器：用系统时钟，勿用 timetag_to_datetime(time.time())'''
    now = datetime.now()
    return now.strftime('%Y-%m-%d'), int(now.strftime('%H%M%S'))

def _resolve_live_stg_run_time():
    '''实盘 run_time 起始时刻：开盘前等 9:35；盘中立即；收盘后等次日 9:35'''
    now = datetime.now()
    win_start = _today_at_hms(STRATEGY_TRADETIME_START)
    market_close = now.replace(hour=15, minute=0, second=0, microsecond=0)
    if now <= win_start:
        stg = win_start
        log_info('策略将在 [%s] 启动定时器（满自然日才卖），请等待...' % stg.strftime('%Y-%m-%d %H:%M:%S'))
    elif now < market_close:
        stg = now + timedelta(seconds=3)
        log_info('策略立即启动定时器（若在 %s-%s 窗口内将执行卖/买）...' % (
            STRATEGY_TRADETIME_START, STRATEGY_TRADETIME_END))
    else:
        stg = win_start + timedelta(days=1)
        log_info('今日已收盘，策略将在 [%s] 开始，请等待...' % stg.strftime('%Y-%m-%d %H:%M:%S'))
    return stg.strftime('%Y-%m-%d %H:%M:%S')

def _default_download_start():
    '''全量/首次下载起点：今天往前 DOWNLOAD_LOOKBACK_DAYS 个日历天'''
    try:
        n = max(1, int(DOWNLOAD_LOOKBACK_DAYS))
    except (TypeError, ValueError):
        n = 7
    return (datetime.now().date() - timedelta(days=n)).strftime('%Y%m%d')

def _effective_download_start(period_key, default_start_ymd, state):
    '''增量起点：max(配置起点, 上次成功日 - 重叠)；无记录或关闭增量时返回配置起点'''
    if not DOWNLOAD_INCREMENTAL or DOWNLOAD_FORCE_FULL:
        return default_start_ymd
    last = state.get(period_key)
    if not last or not isinstance(last, str) or len(last) != 8 or not last.isdigit():
        return default_start_ymd
    try:
        d = datetime.strptime(last, '%Y%m%d')
        inc = (d - timedelta(days=int(DOWNLOAD_OVERLAP_DAYS))).strftime('%Y%m%d')
        return max(default_start_ymd, inc)
    except Exception:
        return default_start_ymd

def _download_period_all_codes(codes, period, start_ymd, end_ymd=''):
    '''同一周期对所有代码 download_history_data；全部成功返回 True'''
    ok_all = True
    for code in codes:
        try:
            log_info('下载 %s %s 自 %s ...' % (code, period, start_ymd))
            download_history_data(code, period, start_ymd, end_ymd)
        except Exception as e:
            log_info('下载 %s %s 失败: %s' % (code, period, e))
            ok_all = False
    return ok_all

def init(ContextInfo):
    '''策略初始化'''
    try:
        ContextInfo.set_account(ACCOUNT_ID)
    except Exception:
        pass
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = getattr(ContextInfo, 'do_back_test', False)
    gvar.quick_trade = 0 if gvar.is_backtest else 2
    gvar.backtest_position_info = {}
    gvar.live_position_info = {}
    gvar.daily_trade_date = None
    gvar.trade_window_executed_date = None
    gvar.work_date_last = None
    gvar._logged_bt_period = False
    gvar.sold_codes_by_date = {}
    log_info('动量轮动V2 init完成 is_backtest=%s quick_trade=%s' % (gvar.is_backtest, gvar.quick_trade))
    log_info('参数：动量%d日 | Top%d持仓 | 换仓阈值%.2f%% | 动量退出下降≥%.2fpt' % (
        MOMENTUM_DAYS, TOP_N, SWITCH_THRESHOLD * 100,
        MOMENTUM_DROP_EXIT_PCT * 100))
    if gvar.is_backtest:
        log_info('[动量轮动V2] 回测模式：标的数=%d 界面初始资金参考=%.0f（以 QMT 回测账户为准）' % (len(CODE_LIST), INIT_FUND))
        log_info('目前是回测模式，开始下载行情(5m量大可能需几分钟)')
        state = {} if DOWNLOAD_FORCE_FULL else _load_download_state()
        default_start = _default_download_start()
        start_1d = _effective_download_start('1d', default_start, state)
        start_1m = _effective_download_start('1m', default_start, state)
        start_5m = _effective_download_start('5m', default_start, state)
        if DOWNLOAD_INCREMENTAL and not DOWNLOAD_FORCE_FULL:
            if start_1d != default_start:
                log_info('日线增量：自 %s（全量起点 %s，重叠 %d 天）' % (start_1d, default_start, DOWNLOAD_OVERLAP_DAYS))
            if start_1m != default_start:
                log_info('1m 增量：自 %s' % start_1m)
            if start_5m != default_start:
                log_info('5m 增量：自 %s' % start_5m)
        else:
            log_info('下载起点：最近 %d 日历天，自 %s' % (DOWNLOAD_LOOKBACK_DAYS, default_start))
        new_state = dict(state)
        if _download_period_all_codes(CODE_LIST, '1d', start_1d, ''):
            new_state['1d'] = _today_ymd()
        if _download_period_all_codes(CODE_LIST, '1m', start_1m, ''):
            new_state['1m'] = _today_ymd()
        if _download_period_all_codes(CODE_LIST, '5m', start_5m, ''):
            new_state['5m'] = _today_ymd()
        _save_download_state(new_state)
        # QMT 内置资金曲线/收益率依赖初始资金
        try:
            if hasattr(ContextInfo, 'capital'):
                ContextInfo.capital = INIT_FUND
        except Exception:
            pass
        log_info('行情下载阶段结束，回测将推进 handlebar；绩效请在 QMT 回测报告中查看')
    else:
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        log_info('目前是实盘模式 quick_trade=%s（OSS账本=%s）' % (
            gvar.quick_trade, getattr(gvar, 'use_oss_for_state', False)))
        stg_run_time = _resolve_live_stg_run_time()
        log_info('[定时器] execute_trade 起始=%s 间隔=10nSecond 窗口=%06d-%06d' % (
            stg_run_time, TRADE_WINDOW_START, TRADE_WINDOW_END))
        ContextInfo.run_time('execute_trade', '10nSecond', stg_run_time)
        ContextInfo.run_time('flush_deferred_oss_position', '2nSecond', stg_run_time)
        _oss_flush_tradelog_batch()
        _startup_download_recent_history()

def handlebar(ContextInfo):
    '''K线处理：实盘不用handlebar，回测时按K线驱动'''
    if not gvar.is_backtest:
        return
    try:
        barpos = getattr(ContextInfo, 'barpos', 0)
        timetag = ContextInfo.get_bar_timetag(barpos)
        yymmdd = timetag_to_datetime(timetag, '%Y-%m-%d')
        hhmmss_str = timetag_to_datetime(timetag, '%H%M%S')
        hhmmss = int(hhmmss_str) if hhmmss_str and hhmmss_str.isdigit() else 0
        period = getattr(ContextInfo, 'period', '1d')
    except Exception as e:
        log_info('handlebar异常: %s' % e)
        return
    # 日线模式：每根日线在收盘时点执行轮动
    if period == '1d' or str(period).lower() in ('1d', 'day', 'daily'):
        if gvar.work_date_last == yymmdd:
            return
        gvar.work_date_last = yymmdd
        log_info('------------%s 日线回测（09:35窗口，至少持有一个自然日）------------' % yymmdd)
        es0935 = yymmdd.replace('-', '') + TRADE_PRICE_END_HHMMSS
        _run_trade_cycle(ContextInfo, yymmdd, es0935)
        return
    # 5m/分钟主图：仅在 09:35-09:40 内每日执行一次
    if not getattr(gvar, '_logged_bt_period', False):
        gvar._logged_bt_period = True
        log_info('handlebar 周期=%s（非日线：每日仅在交易窗口内跑一轮，逻辑与日线版一致）' % period)
    endtime_str = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    execute_trade(ContextInfo, yymmdd, hhmmss, endtime_str)

def execute_trade(ContextInfo, yymmdd=None, hhmmss=None, endtime_str=None):
    '''每个交易日 09:35-09:40 窗口内至多一轮；满自然日先卖池内仓再买入第一名'''
    _batch = _oss_live_tradelog_batch_begin()
    try:
        if yymmdd is None or hhmmss is None:
            if gvar.is_backtest:
                tick_cur = time.time() * 1000
                yymmdd = timetag_to_datetime(tick_cur, '%Y-%m-%d')
                hs = timetag_to_datetime(tick_cur, '%H%M%S')
                hhmmss = int(hs) if hs and str(hs).isdigit() else 0
            else:
                yymmdd, hhmmss = _live_now_yymmdd_hhmmss()
            endtime_str = None
        if hhmmss < 93000 or hhmmss > 150000:
            return
        if 113000 < hhmmss < 130000:
            return
        if not (TRADE_WINDOW_START <= hhmmss <= TRADE_WINDOW_END):
            return
        if getattr(gvar, 'trade_window_executed_date', None) == yymmdd:
            return
        log_info('------------[%s %06d] 09:35 交易窗口触发------------' % (yymmdd, hhmmss))
        if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
            reload_strategy_position_from_oss()
        es = endtime_str if endtime_str else _resolve_endtime_str(None)
        _run_trade_cycle(ContextInfo, yymmdd, es)
        gvar.trade_window_executed_date = yymmdd
    except Exception as e:
        log_info('execute_trade异常: %s' % e)
    finally:
        _oss_live_tradelog_batch_end(_batch)
        flush_deferred_oss_position(ContextInfo, log_pending_defer=True)

def _norm_code(code):
    '''标准化代码 XSHE->SZ, XSHG->SH'''
    if not code:
        return ''
    return code.replace('XSHE', 'SZ').replace('XSHG', 'SH')

def _sold_codes_today(yymmdd):
    '''当日已卖出、不再买回的代码集合'''
    if not yymmdd:
        return set()
    s = getattr(gvar, 'sold_codes_by_date', {}).get(yymmdd)
    return set(s) if s else set()

def _mark_sold_today(yymmdd, code):
    '''记录当日卖出，买入阶段跳过该标的'''
    code = _norm_code(code)
    if not yymmdd or not code:
        return
    if not isinstance(getattr(gvar, 'sold_codes_by_date', None), dict):
        gvar.sold_codes_by_date = {}
    s = gvar.sold_codes_by_date.get(yymmdd)
    if s is None:
        s = set()
        gvar.sold_codes_by_date[yymmdd] = s
    s.add(code)

def _passorder_price_type_px(ref_close_px):
    '''回测：固定价委托（与趋势线/T40 一致）；实盘：对手价'''
    if gvar.is_backtest and ref_close_px is not None:
        try:
            p = round(float(ref_close_px), 3)
            if p > 0:
                return PRTYPE_FIXED, p
        except (TypeError, ValueError):
            pass
    return PRTYPE_OPPOSITEBEST, -1

def passorder(opType, orderType, accountID, code, prType, price, volume, strategyName, quickTrade, remark, ContextInfo):
    '''始终调用 QMT 原生 passorder（回测由引擎撮合并更新资产曲线）'''
    if volume <= 0:
        return
    if _passorder_qmt_ref is not None:
        _passorder_qmt_ref(opType, orderType, accountID, code, prType, price, volume, strategyName, quickTrade, remark, ContextInfo)
    else:
        log_info('[passorder无QMT] op=%s %s pr=%s px=%s vol=%d' % (opType, code, prType, price, volume))

def _get_price(ContextInfo, code, endtime_str=None, use_open=False):
    '''获取当前价：回测用 get_market_data_ex，实盘用 get_full_tick'''
    if gvar.is_backtest and endtime_str:
        try:
            period = getattr(ContextInfo, 'period', '1d')
            is_daily = str(period).lower() in ('1d', 'day', 'daily')
            fields = ['open', 'close', 'lastPrice'] if is_daily else ['close', 'lastPrice']
            end_time = endtime_str[:8] if is_daily else endtime_str
            kw = dict(fields=fields, stock_code=[code], end_time=end_time, count=1, period='1d' if is_daily else period, dividend_type='none', fill_data=True, subscribe=False)
            data = ContextInfo.get_market_data_ex(**kw)
            df = data.get(code) if data else None
            if df is None and data:
                df = data.get(code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE'))
            if df is not None:
                if hasattr(df, 'columns') and len(df) > 0:
                    if use_open and 'open' in df.columns:
                        p = df['open'].iloc[-1]
                    else:
                        lp = None
                        if 'lastPrice' in df.columns:
                            lp = df['lastPrice'].iloc[-1]
                        cl = df['close'].iloc[-1] if 'close' in df.columns else None
                        if is_daily:
                            p = None
                            for cand in (lp, cl):
                                if cand is not None and cand == cand and float(cand) > 0:
                                    p = cand
                                    break
                        elif 'lastPrice' in df.columns:
                            p = lp
                        else:
                            p = cl
                    if p is not None and p == p:
                        try:
                            pf = float(p)
                            if pf > 0:
                                return pf
                        except (TypeError, ValueError):
                            pass
        except Exception as e:
            log_info('_get_price回测 %s: %s' % (code, e))
        return None
    return _get_live_tick_price(ContextInfo, code)

def _resolve_endtime_str(endtime_str):
    '''实盘/定时器无 endtime_str 时用当前时间拼 YYYYMMDDHHMMSS'''
    if endtime_str:
        return str(endtime_str)
    if not gvar.is_backtest:
        return datetime.now().strftime('%Y%m%d%H%M%S')
    try:
        s = timetag_to_datetime(time.time() * 1000, '%Y%m%d%H%M%S')
        if s and len(str(s)) >= 8:
            return str(s)
    except Exception:
        pass
    return datetime.now().strftime('%Y%m%d%H%M%S')

def _yymmdd_str_from_endtime(endtime_str):
    '''从 endtime YYYYMMDD... 得到 YYYY-MM-DD，供 T+1 与买入日比较'''
    es = str(_resolve_endtime_str(endtime_str))
    d8 = es[:8]
    if len(d8) == 8 and d8.isdigit():
        return '%s-%s-%s' % (d8[:4], d8[4:6], d8[6:8])
    return None

def _trade_window_endtime(yymmdd=None, endtime_str=None):
    '''轮动买卖取价时刻：当日 YYYYMMDD + TRADE_PRICE_END_HHMMSS（默认 09:35:00）'''
    es = str(_resolve_endtime_str(endtime_str) if endtime_str else '')
    d8 = es[:8] if len(es) >= 8 and es[:8].isdigit() else ''
    if not d8 and yymmdd:
        d8 = str(yymmdd).replace('-', '')[:8]
    if len(d8) != 8 or not d8.isdigit():
        d8 = datetime.now().strftime('%Y%m%d')
    return d8 + TRADE_PRICE_END_HHMMSS

def _get_trade_bar_close(ContextInfo, code, yymmdd=None, endtime_str=None):
    '''轮动买卖价：5m 周期、9:35 那根 K 的 close（与主图 5m 对齐）'''
    bar = _fetch_trade_window_5m_bar(ContextInfo, code, yymmdd, endtime_str)
    if bar and bar.get('close'):
        return float(bar['close'])
    if not gvar.is_backtest:
        tick_px = _get_live_tick_price(ContextInfo, code)
        if tick_px and tick_px > 0:
            return float(tick_px)
    return None

def _fetch_trade_window_5m_bar(ContextInfo, code, yymmdd=None, endtime_str=None):
    '''取 9:35 窗口 5m K 的 OHLC；失败返回 None'''
    end_time = _trade_window_endtime(yymmdd, endtime_str)
    code_candidates = [code]
    alt = code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE')
    if alt != code:
        code_candidates.append(alt)
    last_err = None
    for c in code_candidates:
        try:
            kw = dict(
                fields=['open', 'high', 'low', 'close', 'lastPrice'],
                stock_code=[c],
                end_time=end_time,
                count=1,
                period=TRADE_PRICE_BAR_PERIOD,
                dividend_type='none',
                fill_data=True,
                subscribe=False if gvar.is_backtest else True,
            )
            data = ContextInfo.get_market_data_ex(**kw)
            df = data.get(c) if data else None
            if df is None and data:
                for k in data.keys():
                    if _norm_code(k) == _norm_code(code):
                        df = data[k]
                        break
            if df is None or not hasattr(df, 'columns') or len(df) < 1:
                continue
            row = df.iloc[-1]
            out = {}
            for fld in ('open', 'high', 'low', 'close'):
                if fld in df.columns:
                    try:
                        v = float(row[fld])
                        if v > 0 and v == v:
                            out[fld] = v
                    except (TypeError, ValueError):
                        pass
            cl = out.get('close') or _pick_bar_price(df, prefer_lastprice=False)
            if cl and cl > 0:
                out['close'] = float(cl)
            if out.get('close'):
                return out
        except Exception as e:
            last_err = e
    if last_err is not None:
        log_info('_fetch_trade_window_5m_bar %s end=%s: %s' % (code, end_time, last_err))
    return None

def _get_live_tick_price(ContextInfo, code):
    tick_df = ContextInfo.get_full_tick([code])
    t = (tick_df or {}).get(code) or {}
    p = t.get('lastPrice') if hasattr(t, 'get') else getattr(t, 'lastPrice', None)
    try:
        pf = float(p)
        return pf if pf > 0 else None
    except (TypeError, ValueError):
        return None

def _pick_bar_price(df, prefer_lastprice=False):
    '''从单行或最后一根K取正价格：优先 close，再 lastPrice'''
    if df is None or not hasattr(df, 'columns') or len(df) < 1:
        return None
    row = df.iloc[-1]
    cl = row['close'] if 'close' in df.columns else None
    lp = row['lastPrice'] if 'lastPrice' in df.columns else None
    order = (lp, cl) if prefer_lastprice else (cl, lp)
    for cand in order:
        if cand is not None and cand == cand:
            try:
                pf = float(cand)
                if pf > 0:
                    return pf
            except (TypeError, ValueError):
                pass
    for cand in (cl, lp):
        if cand is not None and cand == cand:
            try:
                pf = float(cand)
                if pf > 0:
                    return pf
            except (TypeError, ValueError):
                pass
    return None

def _broker_can_use_volume(code):
    '''柜台可卖数量（T+1）；查询失败返回 None。'''
    code = _norm_code(code)
    try:
        lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    except Exception:
        return None
    for pos in (lst or []):
        raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
        if _norm_code(raw) == code:
            return int(getattr(pos, 'm_nCanUseVolume', 0) or 0)
    return 0


def _sellable_volume_for_code(code, ledger_vol=None):
    '''OSS 实盘：卖出量 = min(账本股数, 柜台可卖)；回测用账本/总持仓。'''
    code = _norm_code(code)
    if ledger_vol is None:
        ent = (gvar.strategy_position or {}).get(code)
        ledger_vol = int(ent.get('volume', 0) or 0) if isinstance(ent, dict) else 0
    ledger_vol = int(ledger_vol or 0)
    if gvar.is_backtest:
        return ledger_vol
    if not getattr(gvar, 'use_oss_for_state', False):
        can_use = _broker_can_use_volume(code)
        return can_use if can_use is not None else ledger_vol
    can_use = _broker_can_use_volume(code)
    if can_use is None:
        return ledger_vol
    return min(ledger_vol, max(0, can_use))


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
        log_info('查询委托列表失败: %s' % e)
        return None
    if not order_list:
        return False
    pending_status = _live_pending_strategy_order_statuses()
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    want_dir = None
    if direction is not None:
        want_dir = int(ORDER_DIRECTION.get(str(direction).upper(), direction))
    code_filter = set(_norm_code(c) for c in code_set) if code_set else None
    for order in order_list:
        try:
            order_time_str = order.m_strInsertDate + order.m_strInsertTime
            if order_time_str < stg_time_str:
                continue
            oc = _norm_code(order.m_strInstrumentID + '.' + order.m_strExchangeID)
            if code_filter is not None and oc not in code_filter:
                continue
            if want_dir is not None and int(getattr(order, 'm_nOffsetFlag', 0) or 0) != want_dir:
                continue
            if int(getattr(order, 'm_nOrderStatus', -1)) in pending_status:
                return True
        except Exception:
            continue
    return False


def _broker_account():
    try:
        lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')
        if lst:
            return lst[0]
    except Exception:
        pass
    return None


def _broker_available():
    acc = _broker_account()
    if acc is None:
        return None
    try:
        return max(0.0, float(getattr(acc, 'm_dAvailable', 0) or 0))
    except (TypeError, ValueError):
        return None


def _oss_rotation_buy_budget(account, sell_proceeds_est):
    '''OSS 轮动买入预算：min(柜台 m_dAvailable, OSS._available_cash + 预估卖出额)。'''
    try:
        oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', INIT_FUND)))
    except (TypeError, ValueError):
        oss_cash = max(0.0, float(INIT_FUND))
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


def _live_maybe_wait_after_rotation_sells(code_set, sell_proceeds_est):
    '''卖单发出后：柜台可用≥预估卖出则不等；否则轮询至卖单结束或超时。'''
    if gvar.is_backtest or not code_set:
        return
    broker_avail = _broker_available()
    try:
        proceeds = max(0.0, float(sell_proceeds_est or 0))
    except (TypeError, ValueError):
        proceeds = 0.0
    if broker_avail is not None and proceeds > 0 and broker_avail + 1e-6 >= proceeds:
        log_info('[轮动] 柜台可用%.2f≥预估卖出%.2f，跳过等待卖成交' % (broker_avail, proceeds))
        return
    _live_wait_after_rotation_sells(code_set)


def _live_wait_after_rotation_sells(code_set):
    '''轮动卖出后等待未结卖单结束（先卖后买）。'''
    if gvar.is_backtest or not code_set:
        return
    try:
        time.sleep(max(0.0, float(LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC)))
    except (TypeError, ValueError):
        time.sleep(0.5)
    try:
        max_wait = max(0.5, float(LIVE_ROTATION_POST_SELL_MAX_WAIT_SEC))
    except (TypeError, ValueError):
        max_wait = 30.0
    try:
        poll = max(0.1, float(LIVE_ROTATION_POST_SELL_POLL_SEC))
    except (TypeError, ValueError):
        poll = 0.5
    deadline = time.time() + max_wait
    while time.time() < deadline:
        pending = _live_has_pending_strategy_orders(code_set=code_set, direction='SELL')
        if pending is False:
            return
        if pending is None:
            log_info('[轮动] 委托查询不可用，停止等待卖出')
            return
        time.sleep(poll)
    log_info('[轮动] 等待卖出成交超时(%.0fs)，后续将按账本判断是否买入' % max_wait)


def _live_wait_after_rotation_buys(code_set):
    '''轮动买入后等待未结买单结束，再允许刷 OSS position.json。'''
    if gvar.is_backtest or not code_set:
        return
    try:
        time.sleep(max(0.0, float(LIVE_ROTATION_POST_BUY_INITIAL_SLEEP_SEC)))
    except (TypeError, ValueError):
        time.sleep(0.3)
    try:
        max_wait = max(0.5, float(LIVE_ROTATION_POST_BUY_MAX_WAIT_SEC))
    except (TypeError, ValueError):
        max_wait = 30.0
    try:
        poll = max(0.1, float(LIVE_ROTATION_POST_BUY_POLL_SEC))
    except (TypeError, ValueError):
        poll = 0.5
    deadline = time.time() + max_wait
    while time.time() < deadline:
        pending = _live_has_pending_strategy_orders(code_set=code_set, direction='BUY')
        if pending is False:
            return
        if pending is None:
            log_info('[轮动] 委托查询不可用，停止等待买入')
            return
        time.sleep(poll)
    log_info('[轮动] 等待买入成交超时(%.0fs)，OSS 账本将待委托结束后再写入' % max_wait)


def _live_finalize_rotation_oss(ContextInfo, all_sell_codes, bought_codes, sell_proceeds_est):
    '''轮动结束：等待买/卖委托完结，再 flush position.json。'''
    if gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False):
        return
    bought_set = set(bought_codes or [])
    sell_set = set(all_sell_codes or [])
    if bought_set:
        _live_wait_after_rotation_buys(bought_set)
    elif sell_set:
        _live_maybe_wait_after_rotation_sells(sell_set, sell_proceeds_est)
    flush_deferred_oss_position(ContextInfo, log_pending_defer=True)


def _passorder_sell_etf(ContextInfo, raw, code, vol, ref_price, sell_label, yymmdd=None):
    try:
        px = float(ref_price)
    except (TypeError, ValueError):
        px = 0.0
    if not px or px <= 0:
        log_info('[卖出跳过] %s 无效参考价（无法取 %s 5m 收盘价）' % (code, TRADE_PRICE_END_HHMMSS))
        return
    if gvar.is_backtest:
        prt, prx = _passorder_price_type_px(px)
    else:
        prt, prx = PRTYPE_FIXED, round(px * 0.998, 3)
    log_info('[%s] %s %d股 参考%.4f pr=%s px=%s' % (sell_label, code, vol, px, prt, prx))
    order_code = _norm_code(code) or code or raw
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, order_code, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, STRATEGY_NAME, ContextInfo)
    if yymmdd and (gvar.is_backtest or not getattr(gvar, 'use_oss_for_state', False)):
        _mark_sold_today(yymmdd, code)
    if gvar.is_backtest:
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (vol, px, sell_label))
        _del_position_info(code)
    elif not getattr(gvar, 'use_oss_for_state', False):
        _del_position_info(code)

def _get_position_info(ContextInfo, code):
    '''获取某标的的持仓信息（买入价、日期）'''
    if gvar.is_backtest:
        return gvar.backtest_position_info.get(code)
    if getattr(gvar, 'use_oss_for_state', False):
        ent = (gvar.strategy_position or {}).get(code)
        if not ent or int(ent.get('volume', 0) or 0) <= 0:
            return None
        return {
            'buy_price': float(ent.get('buy_price') or 0),
            'buy_date': ent.get('buy_date') or '',
        }
    return gvar.live_position_info.get(code)

def _set_position_info(code, info_dict):
    '''设置某标的的持仓信息（回测或非 OSS 实盘）'''
    if gvar.is_backtest:
        gvar.backtest_position_info[code] = info_dict
    elif getattr(gvar, 'use_oss_for_state', False):
        if code not in gvar.strategy_position:
            gvar.strategy_position[code] = {'volume': 0}
        gvar.strategy_position[code].update(info_dict)
    else:
        gvar.live_position_info[code] = info_dict

def _del_position_info(code):
    '''删除某标的的持仓信息'''
    if gvar.is_backtest:
        if code in gvar.backtest_position_info:
            del gvar.backtest_position_info[code]
    elif getattr(gvar, 'use_oss_for_state', False):
        if code in gvar.strategy_position:
            del gvar.strategy_position[code]
    else:
        if code in gvar.live_position_info:
            del gvar.live_position_info[code]

def do_sell_all(ContextInfo, endtime_str=None, skip_codes=None, only_codes=None, sell_label='卖出'):
    '''清仓策略池内ETF（OSS 实盘读账本+柜台可卖；否则读柜台持仓）。返回 (已发卖单代码列表, 预估卖出金额)。'''
    list_etfs = CODE_LIST
    skip_set = skip_codes or set()
    only_set = only_codes
    yymmdd = _yymmdd_str_from_endtime(endtime_str)
    sent = []
    proceeds = 0.0
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        for code, ent in _ledger_position_dict().items():
            if code not in list_etfs:
                continue
            if only_set is not None and code not in only_set:
                continue
            if skip_set and code in skip_set:
                continue
            ledger_vol = int(ent.get('volume', 0) or 0)
            vol = _sellable_volume_for_code(code, ledger_vol)
            if vol < 100:
                if ledger_vol >= 100:
                    can_use = _broker_can_use_volume(code)
                    log_info('[卖出跳过] %s 可卖%d不足一手（账本%d）' % (code, can_use if can_use is not None else -1, ledger_vol))
                continue
            raw = code.replace('.SZ', '.XSHE').replace('.SH', '.XSHG')
            price = _get_trade_bar_close(ContextInfo, code, yymmdd, endtime_str)
            if not price or price <= 0:
                log_info('[卖出跳过] %s 无法取 %s 5m 收盘价' % (code, TRADE_PRICE_END_HHMMSS))
                continue
            _passorder_sell_etf(ContextInfo, raw, code, vol, price, sell_label, yymmdd)
            sent.append(code)
            proceeds += float(vol) * float(price)
        return sent, proceeds
    lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    for pos in (lst or []):
        raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
        code = _norm_code(raw)
        if not code or code not in list_etfs:
            continue
        if only_set is not None and code not in only_set:
            continue
        if skip_set and code in skip_set:
            continue
        # T+1：只卖可卖数量，不回退到总持仓（当日买入不可卖）
        vol = int(getattr(pos, 'm_nCanUseVolume', 0) or 0)
        if vol < 100:
            continue
        price = _get_trade_bar_close(ContextInfo, code, yymmdd, endtime_str)
        if not price or price <= 0:
            log_info('[卖出跳过] %s 无法取 %s 5m 收盘价' % (code, TRADE_PRICE_END_HHMMSS))
            continue
        _passorder_sell_etf(ContextInfo, raw, code, vol, price, sell_label, yymmdd)
        sent.append(code)
        proceeds += float(vol) * float(price)
    return sent, proceeds

def do_exit_sell(ContextInfo, code, price, sell_label='卖出', yymmdd=None):
    '''单标的卖出（动量退出等）'''
    code = _norm_code(code)
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        ent = (gvar.strategy_position or {}).get(code)
        ledger_vol = int(ent.get('volume', 0) or 0) if ent else 0
        vol = _sellable_volume_for_code(code, ledger_vol)
        raw = code.replace('.SZ', '.XSHE').replace('.SH', '.XSHG')
        if vol >= 100:
            _passorder_sell_etf(ContextInfo, raw, code, vol, price, sell_label, yymmdd)
        elif ledger_vol >= 100:
            can_use = _broker_can_use_volume(code)
            log_info('[卖出跳过] %s 可卖%d不足一手（账本%d）' % (code, can_use if can_use is not None else -1, ledger_vol))
        return
    lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    vol = 0
    raw = code.replace('.SZ', '.XSHE').replace('.SH', '.XSHG')
    for pos in (lst or []):
        r = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
        c = _norm_code(r)
        if c == code:
            vol = int(getattr(pos, 'm_nCanUseVolume', 0) or 0)
            raw = r
            break
    if vol < 100:
        return
    _passorder_sell_etf(ContextInfo, raw, code, vol, price, sell_label, yymmdd)

def _calc_momentum_from_closes(closes, latest_offset=-1):
    '''
    从日线 close 序列计算 10 日动量。
    latest_offset=-1 为最新一日，-2 为前一交易日（与 calc_momentum_rank 同口径）。
    '''
    if not closes:
        return None
    n = len(closes)
    i = n + int(latest_offset) if int(latest_offset) < 0 else int(latest_offset)
    j = i - MOMENTUM_DAYS
    if i < 0 or i >= n or j < 0:
        return None
    c0 = closes[i]
    c1 = closes[j]
    if c0 <= 0 or c1 <= 0:
        return None
    return (c0 - c1) / c1


def _momentum_delta_from_hist(hist, code):
    '''momentum_delta = 今日10日动量 - 昨日10日动量；数据不足返回 None。'''
    closes = hist.get(code) if hist else None
    if not closes:
        return None
    mom_t = _calc_momentum_from_closes(closes, -1)
    mom_y = _calc_momentum_from_closes(closes, -2)
    if mom_t is None or mom_y is None:
        return None
    return mom_t - mom_y


def _build_buy_candidate_list(hist, scores, yymmdd, after_momentum_exit=False):
    '''
    返回 [(momentum, code, delta_or_none), ...] 买入遍历顺序。
    普通轮动：按动量降序；动量退出后：动量前 MOMENTUM_DROP_REPLACEMENT_TOP_N 按 delta 降序。
    '''
    sold_today = _sold_codes_today(yymmdd)
    if not after_momentum_exit:
        return [(m, c, _momentum_delta_from_hist(hist, c)) for m, c in scores]

    pool = []
    for momentum, code in scores[:MOMENTUM_DROP_REPLACEMENT_TOP_N]:
        if code in sold_today:
            continue
        pool.append((momentum, code, _momentum_delta_from_hist(hist, code)))

    def _delta_sort_key(item):
        delta = item[2]
        if delta is None:
            return (1, 0.0)
        return (0, -float(delta))

    pool.sort(key=_delta_sort_key)
    if pool:
        parts = []
        for m, c, d in pool:
            if d is None:
                parts.append('%s mom=%.2f%% delta=N/A' % (c, m * 100))
            else:
                parts.append('%s mom=%.2f%% delta=%+.2fpt' % (c, m * 100, d * 100))
        log_info(
            '[动量退出买入] 候选池=动量前%d，按 delta 最大: %s'
            % (MOMENTUM_DROP_REPLACEMENT_TOP_N, '; '.join(parts))
        )
    return pool


def _momentum_today_and_yesterday(ContextInfo, code, yymmdd):
    '''返回 (今日10日动量, 昨日10日动量)；数据不足时对应值为 None'''
    needed = MOMENTUM_DAYS + 3
    hist = get_history_closes(ContextInfo, [code], needed, yymmdd.replace('-', ''))
    if not hist or code not in hist:
        return None, None
    closes = hist[code]
    return _calc_momentum_from_closes(closes, -1), _calc_momentum_from_closes(closes, -2)

def _check_momentum_drop_exit_all(ContextInfo, endtime_str, yymmdd=None):
    '''持仓：今日动量较昨日下降 ≥ MOMENTUM_DROP_EXIT_PCT（3个百分点）则卖出（T+1）'''
    today_d = yymmdd or _yymmdd_str_from_endtime(endtime_str)
    es = _resolve_endtime_str(endtime_str)
    positions = {}
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        for code, ent in _ledger_position_dict().items():
            if code in CODE_LIST:
                vol = _sellable_volume_for_code(code, int(ent.get('volume', 0) or 0))
                if vol >= 100:
                    positions[code] = vol
    else:
        lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        for pos in (lst or []):
            raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
            code = _norm_code(raw)
            if code in CODE_LIST:
                vol = int(getattr(pos, 'm_nCanUseVolume', 0) or 0)
                if vol >= 100:
                    positions[code] = vol

    sold_codes = set()
    sell_proceeds_est = 0.0
    for code, vol in positions.items():
        if vol < 100:
            continue
        info = _get_position_info(None, code)
        if not info:
            continue
        if today_d and info.get('buy_date') == today_d:
            continue

        mom_t, mom_y = _momentum_today_and_yesterday(ContextInfo, code, today_d)
        if mom_t is None or mom_y is None:
            continue
        drop = mom_y - mom_t
        if drop < MOMENTUM_DROP_EXIT_PCT:
            continue

        sell_px = _get_trade_bar_close(ContextInfo, code, today_d, es)
        if not sell_px or sell_px <= 0:
            log_info('[动量退出跳过] %s 无法取 %s 5m 收盘价' % (code, TRADE_PRICE_END_HHMMSS))
            continue

        log_info('[动量退出] %s 昨动量%.2f%% 今动量%.2f%% 下降%.2fpt（阈值%.2fpt）' % (
            code, mom_y * 100, mom_t * 100, drop * 100, MOMENTUM_DROP_EXIT_PCT * 100))
        do_exit_sell(ContextInfo, code, sell_px, '动量下降退出', today_d)
        sold_codes.add(code)
        sell_proceeds_est += float(vol) * float(sell_px)

    return sold_codes, sell_proceeds_est

def do_buy_top_n(ContextInfo, yymmdd, endtime_str=None, sell_proceeds_est=0.0, after_momentum_exit=False):
    '''轮动买入：普通模式买进动量第 1 名；动量退出后从动量前 N 选 delta 最大者。成功下单返回买入代码列表。'''
    list_etfs = CODE_LIST
    es = _resolve_endtime_str(endtime_str)
    needed_count = MOMENTUM_DAYS + 2
    hist = get_history_closes(ContextInfo, list_etfs, needed_count, yymmdd.replace('-', ''))
    if not hist:
        log_info('获取历史数据失败，跳过买入')
        return False, []

    # 计算动量排名
    scores = calc_momentum_rank(hist, list_etfs)
    if not scores:
        log_info('无法计算动量排名（可能数据不全），跳过')
        return False, []

    buy_list = []
    available = None
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        try:
            rot_proceeds = max(0.0, float(sell_proceeds_est or 0))
        except (TypeError, ValueError):
            rot_proceeds = 0.0
        if rot_proceeds > 0:
            account = _broker_account()
            if account is not None:
                oss_cash, proceeds, broker_avail, ledger_budget, live_budget = _oss_rotation_buy_budget(
                    account, rot_proceeds)
                available = max(0.0, live_budget)
                log_info(
                    'OSS轮动买入预算：OSS现金=%.2f + 预估卖出=%.2f = 账本%.2f；'
                    '柜台可用=%.2f → 取 min 后 %.2f'
                    % (oss_cash, proceeds, ledger_budget, broker_avail, available)
                )
    if available is None:
        available = _get_available(ContextInfo)
    if available <= 0:
        log_info('无可用资金，跳过买入')
        return False, []

    per_code_budget = available * 0.99 / TOP_N  # 留 1% 缓冲
    sold_today = _sold_codes_today(yymmdd)
    skipped_sold = []
    candidates = _build_buy_candidate_list(hist, scores, yymmdd, after_momentum_exit=after_momentum_exit)

    for score, code, delta in candidates:
        if len(buy_list) >= TOP_N:
            break
        if code in sold_today:
            skipped_sold.append(code)
            continue
        trade_px = _get_trade_bar_close(ContextInfo, code, yymmdd, es)
        if not trade_px or trade_px <= 0:
            log_info('[开仓过滤] %s 无法取 %s 5m 收盘价' % (code, TRADE_PRICE_END_HHMMSS))
            continue

        # 计算买入量
        vol = int((per_code_budget / trade_px) / 100) * 100
        if vol < 100:
            log_info('[开仓过滤] %s 资金不足1手' % code)
            continue

        if after_momentum_exit:
            delta_str = 'N/A' if delta is None else '%+.2fpt' % (delta * 100)
            buy_tag = '动量退出delta最大'
            log_info('[买进] %s %d股 约%.0f元 | 5m@%s收盘%.3f | 动量%.2f%% delta=%s | %s' % (
                code, vol, vol * trade_px, TRADE_PRICE_END_HHMMSS, trade_px, score * 100, delta_str, buy_tag))
        else:
            log_info('[买进] %s %d股 约%.0f元 | 5m@%s收盘%.3f | 动量%.2f%%' % (
                code, vol, vol * trade_px, TRADE_PRICE_END_HHMMSS, trade_px, score * 100))
        if gvar.is_backtest:
            prt, prx = _passorder_price_type_px(trade_px)
        else:
            prt, prx = PRTYPE_FIXED, round(trade_px * 1.002, 3)
        passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, STRATEGY_NAME, ContextInfo)
        px_info = float(trade_px)
        if not gvar.is_backtest and not getattr(gvar, 'use_oss_for_state', False):
            _set_position_info(code, {
                'buy_price': px_info,
                'buy_date': yymmdd,
            })
        if gvar.is_backtest:
            _set_position_info(code, {
                'buy_price': px_info,
                'buy_date': yymmdd,
            })
            log_info('成交回报 买入 %d股 @%.3f | %s' % (
                vol, px_info, '动量退出delta最大' if after_momentum_exit else ('轮动Top%d' % TOP_N)))
        buy_list.append(code)

    if skipped_sold:
        log_info('[买入过滤] 当日已卖出不再买回: %s' % ', '.join(skipped_sold))

    if not buy_list:
        log_info('无标的满足开仓条件，跳过买入')
        return False, []

    return True, buy_list

def _has_pool_position(ContextInfo):
    '''策略池内是否有不少于 1 手持仓（含 T+1 锁定，避免当日重复开仓）'''
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        for code, ent in _ledger_position_dict().items():
            if code in CODE_LIST and int(ent.get('volume', 0) or 0) >= 100:
                return True
        return False
    lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    for pos in (lst or []):
        raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
        code = _norm_code(raw)
        if not code or code not in CODE_LIST:
            continue
        vol = int(getattr(pos, 'm_nVolume', 0) or 0)
        if vol >= 100:
            return True
    return False

def _get_current_codes(ContextInfo):
    '''获取当前池内持仓代码（按总持仓计，含当日买入未可卖部分，用于换仓比较）'''
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        codes = []
        for code, ent in _ledger_position_dict().items():
            if code in CODE_LIST and int(ent.get('volume', 0) or 0) >= 100:
                codes.append(code)
        return codes
    lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    codes = []
    for pos in (lst or []):
        raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
        code = _norm_code(raw)
        if code in CODE_LIST:
            vol = int(getattr(pos, 'm_nVolume', 0) or 0)
            if vol >= 100:
                codes.append(code)
    return codes

def _need_momentum_rebalance(ContextInfo, yymmdd, held_codes):
    '''
    换仓：全市场动量第一名与当前持仓中「动量最强标的」代码不同，
    且 (新第一名动量 - 持仓最强动量) >= SWITCH_THRESHOLD 时才认为需要换仓。
    无持仓或数据不全时返回 True（需要正常卖买流程）。
    '''
    if not held_codes:
        return True
    needed_count = MOMENTUM_DAYS + 2
    hist = get_history_closes(ContextInfo, CODE_LIST, needed_count, yymmdd.replace('-', ''))
    if not hist:
        return True
    scores = calc_momentum_rank(hist, CODE_LIST)
    if not scores:
        return True
    new_m, new_c = scores[0]
    held_in_rank = [(s, c) for s, c in scores if c in held_codes]
    if not held_in_rank:
        return True
    held_best_m, held_best_c = max(held_in_rank, key=lambda x: x[0])
    if new_c == held_best_c:
        return False
    return (new_m - held_best_m) >= SWITCH_THRESHOLD

def _load_momentum_scores(ContextInfo, yymmdd):
    '''拉取当日日线并计算动量排名；失败返回 (None, None)'''
    needed_count = MOMENTUM_DAYS + 2
    hist = get_history_closes(ContextInfo, CODE_LIST, needed_count, yymmdd.replace('-', ''))
    if not hist:
        return None, None
    scores = calc_momentum_rank(hist, CODE_LIST)
    return hist, scores

def _log_momentum_rank_table(yymmdd, scores, held_codes=None):
    '''每个交易日打印动量排行（含目标/持仓标记）'''
    held = held_codes or set()
    if not scores:
        log_info('[动量排行] %s %d日动量：有效标的不足，无法排名' % (yymmdd, MOMENTUM_DAYS))
        return
    lines = [
        '[动量排行] %s  %d日动量  共%d只有效  买入目标Top%d' % (
            yymmdd, MOMENTUM_DAYS, len(scores), TOP_N),
        '%-4s %-12s %-10s %8s  %s' % ('排名', '代码', '名称', '动量%', '备注'),
        '-' * 48,
    ]
    for i, (m, code) in enumerate(scores, 1):
        tags = []
        if i <= TOP_N:
            tags.append('★买入目标')
        if code in held:
            tags.append('持仓')
        nm = _CODE_TO_NAME.get(code, '')
        lines.append('%-4d %-12s %-10s %7.2f%%  %s' % (
            i, code, nm, m * 100.0, ' '.join(tags)))
    log_info('\n'.join(lines))

def _run_trade_cycle(ContextInfo, yymmdd, endtime_str, sell_label='09:35卖出'):
    '''09:35 窗口逻辑：动量下降退出 -> 满自然日卖 -> 轮动买入第一名'''
    es = _resolve_endtime_str(endtime_str)
    held_codes = set(_get_current_codes(ContextInfo))
    _, day_scores = _load_momentum_scores(ContextInfo, yymmdd)
    _log_momentum_rank_table(yymmdd, day_scores, held_codes)

    # 第一步：动量较昨日下降 ≥ 阈值则退出
    exit_sold_codes, exit_proceeds = _check_momentum_drop_exit_all(ContextInfo, es, yymmdd)
    sell_proceeds_est = float(exit_proceeds or 0)
    all_sell_codes = set(exit_sold_codes or [])

    # 第二步：满自然日逻辑 - 仅当上次买入日 < 当前自然日才卖剩余持仓
    last_bd = _last_buy_date()
    can_sell = last_bd is not None and yymmdd > last_bd
    sold_codes = []
    if can_sell and _has_pool_position(ContextInfo):
        skip_rebalance = bool(held_codes) and (not exit_sold_codes) and (not _need_momentum_rebalance(ContextInfo, yymmdd, held_codes))
        if skip_rebalance:
            log_info('[换仓过滤] 动量第一名相对持仓最强未切换或优势不足%.2f%%，保持持仓' % (SWITCH_THRESHOLD * 100))
        else:
            sold_codes, reb_proceeds = do_sell_all(ContextInfo, es, skip_codes=exit_sold_codes, sell_label=sell_label)
            sell_proceeds_est += float(reb_proceeds or 0)
            all_sell_codes |= set(sold_codes or [])
    elif last_bd is not None and not can_sell:
        log_info('未满一个自然日，跳过卖出（上次买入日 %s，当前 %s）' % (last_bd, yymmdd))

    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False) and all_sell_codes:
        _live_maybe_wait_after_rotation_sells(all_sell_codes, sell_proceeds_est)

    # 第三步：轮动买入第一名
    should_buy = bool(exit_sold_codes) or not _has_pool_position(ContextInfo)
    if sold_codes:
        should_buy = True
    if should_buy and not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False) and all_sell_codes:
        remaining = set(_get_current_codes(ContextInfo))
        if remaining:
            broker_avail = _broker_available()
            try:
                proceeds_need = max(0.0, float(sell_proceeds_est or 0))
            except (TypeError, ValueError):
                proceeds_need = 0.0
            if broker_avail is not None and proceeds_need > 0 and broker_avail + 1e-6 >= proceeds_need:
                log_info(
                    '[轮动] 柜台可用%.2f≥预估卖出%.2f，允许并行买入（账本仍记%s）'
                    % (broker_avail, proceeds_need, sorted(remaining))
                )
            else:
                pending = _live_has_pending_strategy_orders(code_set=all_sell_codes, direction='SELL')
                if pending is True:
                    log_info('[轮动] 卖单未完结且柜台可用不足预估卖出，跳过买入')
                    should_buy = False
                elif pending is False:
                    log_info(
                        '[轮动] 卖单已完结，账本仍记%s（成交回报刷新前），继续买入'
                        % sorted(remaining)
                    )
                else:
                    log_info('[轮动] 卖单状态不可查且账本仍有持仓，跳过买入')
                    should_buy = False
    if should_buy:
        after_exit = bool(exit_sold_codes)
        success, bought_codes = do_buy_top_n(
            ContextInfo, yymmdd, es,
            sell_proceeds_est=sell_proceeds_est,
            after_momentum_exit=after_exit,
        )
        if success:
            gvar.daily_trade_date = yymmdd
    else:
        bought_codes = []
        if not sold_codes and not exit_sold_codes and _has_pool_position(ContextInfo):
            log_info('已有持仓，跳过买入')

    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False) and (all_sell_codes or bought_codes):
        _live_finalize_rotation_oss(ContextInfo, all_sell_codes, bought_codes, sell_proceeds_est)

def _last_buy_date():
    '''获取上次买入日期（回测取 position_info；OSS/实盘取账本 buy_date）'''
    if gvar.is_backtest:
        dates = [info['buy_date'] for info in gvar.backtest_position_info.values() if 'buy_date' in info]
    elif getattr(gvar, 'use_oss_for_state', False):
        dates = [info.get('buy_date') for info in gvar.strategy_position.values()
                 if isinstance(info, dict) and info.get('buy_date')]
    else:
        dates = [info['buy_date'] for info in gvar.live_position_info.values() if 'buy_date' in info]
    return max(dates) if dates else None

def get_history_closes(ContextInfo, stock_list, count, end_date=None):
    '''获取日线收盘价 {code: [close_oldest,..., close_newest]}'''
    try:
        kw = dict(fields=['close'], stock_code=stock_list, period='1d', count=count, dividend_type='none', fill_data=False)
        if end_date:
            kw['end_time'] = end_date
        if gvar.is_backtest:
            kw['subscribe'] = False
        data = ContextInfo.get_market_data_ex(**kw)
        if data is None:
            return None
        out = {}
        for code in stock_list:
            if code not in data or data[code] is None:
                continue
            df = data[code]
            if df is None or not hasattr(df, 'columns'):
                continue
            if 'close' in df.columns:
                closes = df['close'].dropna().tolist()
            else:
                closes = []
            if len(closes) >= 4:
                out[code] = closes
        return out if out else None
    except Exception as e:
        log_info('get_history_closes: %s' % e)
        return None

def calc_momentum_rank(hist, list_etfs):
    '''10日动量排名：(close_latest / close_Nd_ago) - 1，返回 [(momentum, code), ...] 降序'''
    scores = []
    for code in list_etfs:
        closes = hist.get(code)
        if not closes or len(closes) < MOMENTUM_DAYS + 1:
            continue
        close_latest = closes[-1]
        close_old = closes[-(MOMENTUM_DAYS + 1)]
        if close_old <= 0 or close_latest <= 0:
            continue
        momentum = (close_latest - close_old) / close_old
        scores.append((momentum, code))
    if not scores:
        return []
    scores.sort(key=lambda x: -x[0])
    return scores

def _get_available(ContextInfo):
    if not gvar.is_backtest and getattr(gvar, 'use_oss_for_state', False):
        broker_avail = None
        try:
            lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')
            if lst:
                broker_avail = float(getattr(lst[0], 'm_dAvailable', 0) or 0)
        except Exception:
            pass
        ledger_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', INIT_FUND)))
        if broker_avail is not None and broker_avail > 0:
            return min(broker_avail, ledger_cash)
        return ledger_cash
    try:
        lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')
        if lst:
            return float(getattr(lst[0], 'm_dAvailable', 0) or getattr(lst[0], 'm_dBalance', 0) or 0)
    except Exception:
        pass
    return float(INIT_FUND) * 0.99

def deal_callback(ContextInfo, dealInfo):
    '''实盘成交回报：OSS 模式下仅更新内存账本并 defer PUT；主线程待买卖委托全部结束后再写 position.json'''
    if gvar.is_backtest:
        return
    try:
        remark = (getattr(dealInfo, 'm_strRemark', '') or '').strip()
        if remark.split('_')[0] != STRATEGY_NAME:
            return
        stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
        deal_time_str = getattr(dealInfo, 'm_strTradeDate', '') + getattr(dealInfo, 'm_strTradeTime', '')
        if deal_time_str and deal_time_str < stg_time_str:
            return
        raw = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        code = _norm_code(raw)
        if code not in CODE_LIST:
            return
        vol = int(getattr(dealInfo, 'm_nVolume', 0) or 0)
        px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
        if vol <= 0:
            return
        if int(getattr(dealInfo, 'm_nOffsetFlag', 0) or 0) == int(ORDER_DIRECTION['BUY']):
            bd = getattr(dealInfo, 'm_strTradeDate', '')
            buy_date = '%s-%s-%s' % (bd[:4], bd[4:6], bd[6:8]) if len(bd) == 8 else None
            update_strategy_position(code, 'BUY', vol, px, buy_date=buy_date)
            side = '买入'
        else:
            update_strategy_position(code, 'SELL', vol, px)
            side = '卖出'
            bd = getattr(dealInfo, 'm_strTradeDate', '')
            if len(bd) == 8:
                _mark_sold_today('%s-%s-%s' % (bd[:4], bd[4:6], bd[6:8]), code)
        log_info('成交回报 %s %s %d股 @%.3f' % (side, code, vol, px))
    except Exception as e:
        log_info('deal_callback处理异常: %s' % e)

def log_info(message):
    '''日志输出；实盘 OSS/本地写 tradelog'''
    print(message)
    try:
        if 'xtquant' in __import__('sys').modules:
            from xtquant import xtdata
            xtdata.output(message)
    except Exception:
        pass
    if _persist_tradelog_needed():
        try:
            log_message = message + '\n'
            if getattr(gvar, 'use_oss_for_state', False):
                if getattr(gvar, 'oss_tradelog_batch_active', False):
                    gvar._oss_tradelog_pending.append(log_message)
                else:
                    _oss_append_tradelog_line(log_message)
            elif gvar.tradelog_file:
                with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                    f.write(log_message)
        except Exception as e:
            print('写入日志失败: %s' % _format_write_exception(e))
