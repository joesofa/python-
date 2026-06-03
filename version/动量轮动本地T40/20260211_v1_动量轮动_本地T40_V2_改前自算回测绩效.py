#encoding:gbk
'''
动量轮动策略 V2 - 第一名集中版（回测+实盘一体，参照ETF效率动量轮动策略V4模式）
方向：做多
【交易节奏】
  - 每个交易日 14:50-14:55：用10日动量轮动；卖出与买入均在该窗口内执行一次
  - 至少持有一个自然日：仅当「上次成功买入日」早于「当前交易日」时才允许卖出池内仓
  - 换仓阈值：仅当新第一名相对当前持仓最强标的动量差 >= 0.5% 时才换仓
【轮动排序】10日收益率：(最新收盘价 / 10日前收盘价) - 1，只取第 1 名
【开仓条件】最新收盘价 > 近20日均线（MA20趋势过滤）
【止损/止盈】
  - 固定止损：持仓成本价下跌 -5% 触发止损卖出
  - 移动止盈：自买入以来最高价回撤 3% 触发止盈卖出
【仓位管理】仅持有轮动第 1 名，资金约 98% 用于该标的
【T+1】A股 ETF当日买入份额当日不可卖；卖出数量仅用柜台「可卖」m_nCanUseVolume；止损/止盈亦遵守买入日≠当日
【回测说明】日线/分钟回测均可；买入比价用日线收盘价；回测下单走 QMT 原生 passorder（固定价=当日收盘参考价），净值曲线与成交由回测引擎维护（不再 paint 副图，避免与系统资金曲线重叠）
【回测绩效】最后一根K打印收益率/回撤/夏普等；进程退出时 atexit 可兜底补打报告
【行情下载】默认增量：同目录下 动量轮动V2_download_state.json 记录各周期上次成功日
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
import re
import os
import json
import math
import atexit
from datetime import datetime, timedelta

_ATEXIT_BT_PERF_REGISTERED = False

# ===========参数设置==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
INIT_FUND = 100000

# 交易窗口：14:50-14:55，更贴近收盘价
STRATEGY_TRADETIME_START = '14:50:00'
STRATEGY_TRADETIME_END = '14:55:00'
TRADE_WINDOW_START = 145000
TRADE_WINDOW_END = 145500

# 回测 init 里 download_history_data 的起算日
DOWNLOAD_DAILY_START = '20250401'
DOWNLOAD_INTRADAY_START = '20250401'
# 增量下载
DOWNLOAD_INCREMENTAL = True
DOWNLOAD_OVERLAP_DAYS = 7
DOWNLOAD_FORCE_FULL = False  # True 时忽略状态文件，等价全量重下

# 动量/开仓参数
MOMENTUM_DAYS = 10          # 动量周期：10日
MA_FILTER_DAYS = 20         # 趋势过滤均线：20日
TOP_N = 1                   # 只买第一名
SWITCH_THRESHOLD = 0.005    # 换仓动量差阈值：0.5%
STOP_LOSS_PCT = 0.05        # 固定止损：-5%
TRAILING_STOP_PCT = 0.03    # 移动止盈：最高点回撤 3%

# ===========全局变量==================
class GlobalVariable(object):
    pass
gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.daily_trade_date = None  # 上次成功买入的自然日（与持仓信息一致）
gvar.trade_window_executed_date = None  # 实盘：当日 14:50 窗口是否已执行过一轮（防定时器重复）
gvar.work_date_last = None
gvar.quick_trade = 0  # 回测 0 / 实盘 2
gvar.backtest_position_info = {}  # 回测：止损/止盈用本地记录（成本与最高价）；持仓数量以 QMT 为准
gvar.backtest_nav = []  # [{'date': 'YYYY-MM-DD', 'nav': 1.0, 'cash': 0, 'position_value': 0}]
gvar.backtest_performance_printed = False
gvar._backtest_total_bars = 0  # 回测总 bar 数（init 预取，可能与主图标的不一致）
gvar._cached_total_bars = None  # 运行时一次性探测的 handlebar 总根数，用于绩效收尾
gvar._last_context_info = None  # 供 atexit 兜底打印绩效
# 实盘持仓跟踪
gvar.live_position_info = {}  # {code: {'buy_price': x, 'buy_date': 'YYYY-MM-DD', 'highest_price': x}}

LST_ETF = {
    "创业板指": "159915.SZ", "黄金ETF": "518880.SH", "中证消费": "159928.SZ",
    "中证1000": "512100.SH", "中证煤炭": "515220.SH", "CS人工智": "159819.SZ",
    "军工龙头": "512710.SH", "通信设备": "515880.SH", "日经ETF": "513520.SH",
    "科创50": "588000.SH", "光伏产业": "515790.SH", "细分化工": "159870.SZ",
    "800证保": "515630.SH", "动漫游戏": "159869.SZ", "SHS创新药": "159622.SZ",
    "CS电池": "159796.SZ", "CS稀金属": "562800.SH", "中证旅游": "159766.SZ",
    "金融科技": "159851.SZ", "中国互联网30": "159605.SZ", "机器人": "562500.SH",
    "中韩半导体": "513310.SH", "绿色电力": "562550.SH"
}
CODE_LIST = list(LST_ETF.values())
STRATEGY_NAME = '动量轮动V2'

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11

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

def _atexit_backtest_performance():
    '''部分 QMT 版本不在最后一根触发 handlebar 收尾时，进程退出前补打绩效'''
    if getattr(gvar, 'backtest_performance_printed', False):
        return
    if not getattr(gvar, 'is_backtest', False):
        return
    if len(getattr(gvar, 'backtest_nav', [])) < 2:
        return
    ci = getattr(gvar, '_last_context_info', None)
    if ci is None:
        return
    log_info('[回测绩效] 进程退出兜底：未在最后一根K触发打印，现补打完整绩效报告')
    try:
        _print_backtest_performance(ci)
        gvar.backtest_performance_printed = True
    except Exception as e:
        log_info('[回测绩效] 兜底打印失败: %s' % e)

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
    gvar.backtest_nav = []
    gvar.live_position_info = {}
    gvar.daily_trade_date = None
    gvar.trade_window_executed_date = None
    gvar.work_date_last = None
    gvar.backtest_performance_printed = False
    gvar._cached_total_bars = None
    gvar._logged_bt_period = False
    gvar._last_context_info = None
    log_info('动量轮动V2 init完成 is_backtest=%s quick_trade=%s' % (gvar.is_backtest, gvar.quick_trade))
    log_info('参数：动量%d日 | MA%d过滤 | Top%d持仓 | 换仓阈值%.2f%% | 止损%.1f%% | 止盈回撤%.1f%%' % (
        MOMENTUM_DAYS, MA_FILTER_DAYS, TOP_N, SWITCH_THRESHOLD * 100,
        STOP_LOSS_PCT * 100, TRAILING_STOP_PCT * 100))
    if gvar.is_backtest:
        log_info('[动量轮动V2] 回测模式：标的数=%d 界面初始资金参考=%.0f（以 QMT 回测账户为准）' % (len(CODE_LIST), INIT_FUND))
        log_info('目前是回测模式，开始下载行情(5m量大可能需几分钟)')
        state = {} if DOWNLOAD_FORCE_FULL else _load_download_state()
        start_1d = _effective_download_start('1d', DOWNLOAD_DAILY_START, state)
        start_1m = _effective_download_start('1m', DOWNLOAD_INTRADAY_START, state)
        start_5m = _effective_download_start('5m', DOWNLOAD_INTRADAY_START, state)
        if DOWNLOAD_INCREMENTAL and not DOWNLOAD_FORCE_FULL:
            if start_1d != DOWNLOAD_DAILY_START:
                log_info('日线增量：自 %s（全量起点 %s，重叠 %d 天）' % (start_1d, DOWNLOAD_DAILY_START, DOWNLOAD_OVERLAP_DAYS))
            if start_1m != DOWNLOAD_INTRADAY_START:
                log_info('1m 增量：自 %s' % start_1m)
            if start_5m != DOWNLOAD_INTRADAY_START:
                log_info('5m 增量：自 %s' % start_5m)
        new_state = dict(state)
        if _download_period_all_codes(CODE_LIST, '1d', start_1d, ''):
            new_state['1d'] = _today_ymd()
        if _download_period_all_codes(CODE_LIST, '1m', start_1m, ''):
            new_state['1m'] = _today_ymd()
        if _download_period_all_codes(CODE_LIST, '5m', start_5m, ''):
            new_state['5m'] = _today_ymd()
        _save_download_state(new_state)
        # 下载基准（沪深300）日线，用于绩效对比
        try:
            log_info('下载基准 000300.SH 日线...')
            download_history_data('000300.SH', '1d', DOWNLOAD_DAILY_START, '')
        except Exception as e:
            log_info('下载基准数据失败: %s' % e)
        # 记录回测总 bar 数（用于判断最后一根 K）
        gvar._backtest_total_bars = 0
        try:
            bm = ContextInfo.get_market_data_ex(fields=['close'], stock_code=CODE_LIST[:1], period='1d',
                count=9999, dividend_type='none', fill_data=True, subscribe=False)
            for k in (bm or {}):
                if bm[k] is not None:
                    gvar._backtest_total_bars = len(bm[k])
                    break
        except Exception:
            pass
        # QMT 内置资金曲线/收益率依赖初始资金
        try:
            if hasattr(ContextInfo, 'capital'):
                ContextInfo.capital = INIT_FUND
        except Exception:
            pass
        log_info('行情下载阶段结束，回测将推进 handlebar（总 bar 数=%d）' % gvar._backtest_total_bars)
        global _ATEXIT_BT_PERF_REGISTERED
        if not _ATEXIT_BT_PERF_REGISTERED:
            _ATEXIT_BT_PERF_REGISTERED = True
            atexit.register(_atexit_backtest_performance)
    else:
        log_info('目前是实盘模式 quick_trade=%s' % gvar.quick_trade)
        now_str = datetime.now().strftime('%H:%M:%S')
        if now_str <= STRATEGY_TRADETIME_START:
            stg_run_time = gvar.stg_start_dt.strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME_START
            log_info('策略将在 [%s] 启动（满自然日才卖），请等待...' % stg_run_time)
        elif now_str < '15:00:00':
            stg_run_time = (datetime.now() + timedelta(seconds=3)).strftime('%Y-%m-%d %H:%M:%S')
            log_info('策略立即开始（若在 %s-%s 窗口内将执行卖/买）...' % (STRATEGY_TRADETIME_START, STRATEGY_TRADETIME_END))
        else:
            stg_run_time = (gvar.stg_start_dt + timedelta(days=1)).strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME_START
            log_info('今日已收盘，策略将在 [%s] 开始，请等待...' % stg_run_time)
        ContextInfo.run_time('execute_trade', '10nSecond', stg_run_time)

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
        log_info('------------%s 日线回测（14:50窗口，至少持有一个自然日）------------' % yymmdd)
        es1450 = yymmdd.replace('-', '') + '145000'
        _run_trade_cycle(ContextInfo, yymmdd, es1450)
        _record_daily_nav(ContextInfo, yymmdd)
        _print_backtest_performance_at_end(ContextInfo, barpos)
        return
    # 分钟模式（如 5m/1m）：仅在 14:50-14:55 内每日执行一次；回测在此记净值
    if not getattr(gvar, '_logged_bt_period', False):
        gvar._logged_bt_period = True
        log_info('handlebar 周期=%s（非日线：每日仅在交易窗口内跑一轮，逻辑与日线版一致）' % period)
    endtime_str = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    execute_trade(ContextInfo, yymmdd, hhmmss, endtime_str)

def execute_trade(ContextInfo, yymmdd=None, hhmmss=None, endtime_str=None):
    '''每个交易日 14:50-14:55 窗口内至多一轮；满自然日先卖池内仓再买入第一名'''
    if yymmdd is None or hhmmss is None:
        tick_cur = time.time() * 1000
        yymmdd = timetag_to_datetime(tick_cur, '%Y-%m-%d')
        hhmmss = int(timetag_to_datetime(tick_cur, '%H%M%S'))
        endtime_str = None
    if hhmmss < 93000 or hhmmss > 150000:
        return
    if 113000 < hhmmss < 130000:
        return
    if not (TRADE_WINDOW_START <= hhmmss <= TRADE_WINDOW_END):
        return
    if getattr(gvar, 'trade_window_executed_date', None) == yymmdd:
        return
    es = endtime_str if endtime_str else _resolve_endtime_str(None)
    _run_trade_cycle(ContextInfo, yymmdd, es)
    gvar.trade_window_executed_date = yymmdd
    # 分钟K回测不走日线分支：在此记净值并尝试绩效收尾
    if gvar.is_backtest:
        _record_daily_nav(ContextInfo, yymmdd)
        _print_backtest_performance_at_end(ContextInfo, getattr(ContextInfo, 'barpos', 0))
    return

def _norm_code(code):
    '''标准化代码 XSHE->SZ, XSHG->SH'''
    if not code:
        return ''
    return code.replace('XSHE', 'SZ').replace('XSHG', 'SH')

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
    tick_df = ContextInfo.get_full_tick([code])
    t = (tick_df or {}).get(code) or {}
    p = t.get('lastPrice') if hasattr(t, 'get') else getattr(t, 'lastPrice', None)
    return float(p) if p and p > 0 else None

def _resolve_endtime_str(endtime_str):
    '''实盘/定时器无 endtime_str 时用当前时间拼 YYYYMMDDHHMMSS'''
    if endtime_str:
        return str(endtime_str)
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

def _passorder_sell_etf(ContextInfo, raw, code, vol, ref_price, sell_label):
    try:
        px = float(ref_price)
    except (TypeError, ValueError):
        px = 0.0
    if not px or px <= 0:
        px = 1.0
    if gvar.is_backtest:
        prt, prx = _passorder_price_type_px(px)
    else:
        prt, prx = PRTYPE_FIXED, round(px * 0.998, 3)
    log_info('[%s] %s %d股 参考%.4f pr=%s px=%s' % (sell_label, code, vol, px, prt, prx))
    passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, raw, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, '', ContextInfo)
    if gvar.is_backtest:
        log_info('成交回报 卖出 %d股 @%.3f | %s' % (vol, px, sell_label))
    _del_position_info(code)

def _get_position_info(ContextInfo, code):
    '''获取某标的的持仓信息（买入价、日期、最高价）'''
    if gvar.is_backtest:
        return gvar.backtest_position_info.get(code)
    return gvar.live_position_info.get(code)

def _set_position_info(code, info_dict):
    '''设置某标的的持仓信息'''
    if gvar.is_backtest:
        gvar.backtest_position_info[code] = info_dict
    else:
        gvar.live_position_info[code] = info_dict

def _del_position_info(code):
    '''删除某标的的持仓信息'''
    if gvar.is_backtest:
        if code in gvar.backtest_position_info:
            del gvar.backtest_position_info[code]
    else:
        if code in gvar.live_position_info:
            del gvar.live_position_info[code]

def _update_highest_price(code, current_price):
    '''更新持仓以来最高价（用于移动止盈）'''
    info = _get_position_info(None, code)
    if info and current_price > info['highest_price']:
        info['highest_price'] = current_price
        _set_position_info(code, info)

def do_sell_all(ContextInfo, endtime_str=None, skip_codes=None, only_codes=None, sell_label='卖出'):
    '''清仓策略池内ETF（回测/实盘均读柜台持仓，由 QMT 撮合）'''
    lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    list_etfs = CODE_LIST
    skip_set = skip_codes or set()
    only_set = only_codes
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
        price = _get_price(ContextInfo, code, endtime_str, use_open=False)
        if not price or price <= 0:
            price = 1.0
        _passorder_sell_etf(ContextInfo, raw, code, vol, price, sell_label)

def do_stop_loss_sell(ContextInfo, code, price, sell_label='止损'):
    '''止损卖出单个标的'''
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
    _passorder_sell_etf(ContextInfo, raw, code, vol, price, sell_label)

def _check_stop_loss_all(ContextInfo, endtime_str):
    '''检查所有持仓的止损/止盈，触发时卖出（T+1：仅可卖数量；买入当日不触发）'''
    today_d = _yymmdd_str_from_endtime(endtime_str)
    lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    positions = {}
    for pos in (lst or []):
        raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
        code = _norm_code(raw)
        if code in CODE_LIST:
            vol = int(getattr(pos, 'm_nCanUseVolume', 0) or 0)
            if vol >= 100:
                positions[code] = vol

    sold_codes = set()
    for code, vol in positions.items():
        if vol < 100:
            continue
        info = _get_position_info(None, code)
        if not info:
            continue
        if today_d and info.get('buy_date') == today_d:
            continue

        current_price = _get_price(ContextInfo, code, _resolve_endtime_str(endtime_str), use_open=False)
        if not current_price or current_price <= 0:
            continue

        # 更新最高价
        _update_highest_price(code, current_price)
        info = _get_position_info(None, code)  # 重新获取更新后的信息

        buy_price = info['buy_price']
        highest_price = info['highest_price']

        # 固定止损：从买入价下跌超过止损比例
        if buy_price > 0 and (current_price - buy_price) / buy_price <= -STOP_LOSS_PCT:
            loss_pct = (current_price - buy_price) / buy_price * 100
            log_info('[止损触发] %s 买入价%.3f 现价%.3f 亏损%.2f%%' % (code, buy_price, current_price, loss_pct))
            do_stop_loss_sell(ContextInfo, code, current_price, '止损卖出')
            sold_codes.add(code)

        # 移动止盈：从最高点回撤超过阈值
        if code not in sold_codes and highest_price > 0 and (highest_price - current_price) / highest_price >= TRAILING_STOP_PCT:
            drawdown_pct = (highest_price - current_price) / highest_price * 100
            log_info('[止盈触发] %s 最高价%.3f 现价%.3f 回撤%.2f%%' % (code, highest_price, current_price, drawdown_pct))
            do_stop_loss_sell(ContextInfo, code, current_price, '止盈卖出')
            sold_codes.add(code)

    return sold_codes

def do_buy_top_n(ContextInfo, yymmdd, endtime_str=None):
    '''轮动排序+开仓条件，只买进第1 名（比价与委托价均用日线收盘价，MA20趋势过滤）。成功下单返回买入的代码列表'''
    list_etfs = CODE_LIST
    es = _resolve_endtime_str(endtime_str)
    # 需要足够长的历史数据来计算动量和 MA 过滤
    needed_count = max(MOMENTUM_DAYS + 2, MA_FILTER_DAYS + 5)
    hist = get_history_closes(ContextInfo, list_etfs, needed_count, yymmdd.replace('-', ''))
    if not hist:
        log_info('获取历史数据失败，跳过买入')
        return False, []

    # 计算动量排名
    scores = calc_momentum_rank(hist, list_etfs)
    if not scores:
        log_info('无法计算动量排名（可能数据不全），跳过')
        return False, []

    # 开仓条件过滤（MA20）+ 获取价格
    buy_list = []
    available = _get_available(ContextInfo)
    if available <= 0:
        log_info('无可用资金，跳过买入')
        return False, []

    per_code_budget = available * 0.98 / TOP_N  # 留 2% 缓冲

    for score, code in scores[:TOP_N]:
        closes = hist.get(code)
        if not closes or len(closes) < MA_FILTER_DAYS:
            continue
        ma20 = _ma(closes, MA_FILTER_DAYS)
        if ma20 is None or ma20 <= 0:
            continue

        current_close = closes[-1]
        if current_close <= ma20:
            log_info('[开仓过滤] %s 收盘价%.3f <= MA20 %.3f' % (code, current_close, ma20))
            continue

        # 计算买入量
        vol = int((per_code_budget / current_close) / 100) * 100
        if vol < 100:
            log_info('[开仓过滤] %s 资金不足1手' % code)
            continue

        log_info('[买进] %s %d股 约%.0f元 | 收盘价%.3f | 动量%.2f%% | MA20=%.3f' % (
            code, vol, vol * current_close, current_close, score * 100, ma20))
        if gvar.is_backtest:
            prt, prx = _passorder_price_type_px(current_close)
        else:
            prt, prx = PRTYPE_FIXED, round(current_close * 1.002, 3)
        passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, '', ContextInfo)
        px_info = float(current_close)
        if not gvar.is_backtest:
            tick_px = _get_price(ContextInfo, code, es, use_open=False)
            if tick_px and tick_px > 0:
                px_info = float(tick_px)
        _set_position_info(code, {
            'buy_price': px_info,
            'buy_date': yymmdd,
            'highest_price': px_info,
        })
        if gvar.is_backtest:
            log_info('成交回报 买入 %d股 @%.3f | 轮动Top%d' % (vol, px_info, TOP_N))
        buy_list.append(code)

    if not buy_list:
        log_info('无标的满足开仓条件，跳过买入')
        return False, []

    return True, buy_list

def _has_pool_position(ContextInfo):
    '''策略池内是否有不少于 1 手持仓（含 T+1 锁定，避免当日重复开仓）'''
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
    needed_count = max(MOMENTUM_DAYS + 2, MA_FILTER_DAYS + 5)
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

def _run_trade_cycle(ContextInfo, yymmdd, endtime_str, sell_label='14:50卖出'):
    '''14:50 窗口逻辑：止损/止盈检查 -> 满自然日卖 -> 轮动买入第一名'''
    es = _resolve_endtime_str(endtime_str)

    # 第一步：检查所有持仓的止损/止盈
    stop_sold_codes = _check_stop_loss_all(ContextInfo, es)

    # 第二步：满自然日逻辑 - 仅当上次买入日 < 当前自然日才卖剩余持仓
    last_bd = _last_buy_date()
    can_sell = last_bd is not None and yymmdd > last_bd
    just_sold = False
    held_codes = set(_get_current_codes(ContextInfo))
    if can_sell and _has_pool_position(ContextInfo):
        skip_rebalance = bool(held_codes) and (not stop_sold_codes) and (not _need_momentum_rebalance(ContextInfo, yymmdd, held_codes))
        if skip_rebalance:
            log_info('[换仓过滤] 动量第一名相对持仓最强未切换或优势不足%.2f%%，保持持仓' % (SWITCH_THRESHOLD * 100))
        else:
            do_sell_all(ContextInfo, es, skip_codes=stop_sold_codes, sell_label=sell_label)
            just_sold = True
    elif last_bd is not None and not can_sell:
        log_info('未满一个自然日，跳过卖出（上次买入日 %s，当前 %s）' % (last_bd, yymmdd))

    # 第三步：轮动买入第一名
    if just_sold or stop_sold_codes or not _has_pool_position(ContextInfo):
        success, _ = do_buy_top_n(ContextInfo, yymmdd, es)
        if success:
            gvar.daily_trade_date = yymmdd
    else:
        log_info('已有持仓且未满自然日，跳过买入')

def _last_buy_date():
    '''获取上次买入日期（回测取 position_info 中最晚的 buy_date，实盘取 live_position_info）'''
    if gvar.is_backtest:
        dates = [info['buy_date'] for info in gvar.backtest_position_info.values() if 'buy_date' in info]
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

def _ma(closes, n):
    if not closes or len(closes) < n:
        return None
    return sum(closes[-n:]) / n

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

def _calc_portfolio_value(ContextInfo, yymmdd):
    '''回测当日净值：取 QMT 回测账户总资产'''
    if not gvar.is_backtest:
        return 0.0, 0.0, 0.0
    try:
        acct = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')
        if not acct:
            return 0.0, 0.0, 0.0
        a = acct[0]
        cash = float(getattr(a, 'm_dAvailable', 0) or 0)
        total = float(getattr(a, 'm_dBalance', 0) or getattr(a, 'm_dAsset', 0) or 0)
        if total <= 0:
            total = cash
        pos_value = max(0.0, total - cash)
        return cash, pos_value, total
    except Exception:
        return 0.0, 0.0, 0.0

def _record_daily_nav(ContextInfo, yymmdd):
    '''记录当日净值，回测绩效用'''
    cash, pos_val, total = _calc_portfolio_value(ContextInfo, yymmdd)
    gvar.backtest_nav.append({
        'date': yymmdd,
        'nav': total,
        'cash': cash,
        'position_value': pos_val,
    })

def _cache_total_bars_once(ContextInfo):
    '''一次性探测当前主图 K 线总根数（部分 QMT 版本 get_bar_timetag 越界不抛异常）'''
    if getattr(gvar, '_cached_total_bars', None) is not None:
        return
    tot = 0
    for i in range(0, 200000):
        try:
            t = ContextInfo.get_bar_timetag(i)
        except Exception:
            tot = i
            break
        if t is None:
            tot = i
            break
        tot = i + 1
    else:
        # 从不抛异常时无法可靠数 K 根数；勿填假总数，改由日线 timetag 日期辅助判断最后一根
        log_info('回测K线总数：向前探测未遇边界(200000)，最后一根K将依赖日期/timetag 辅助判断')
        gvar._cached_total_bars = 0
        return
    gvar._cached_total_bars = tot
    if tot > 0:
        log_info('回测K线总数(探测)=%d，用于最后一根K判定' % tot)

def _is_last_handlebar(ContextInfo, barpos):
    '''无下一根 K 的 timetag 时视为回测最后一根（QMT 常用判断）'''
    try:
        t_next = ContextInfo.get_bar_timetag(barpos + 1)
        if t_next is None:
            return True
        try:
            if isinstance(t_next, (int, float)) and float(t_next) == 0:
                return True
        except Exception:
            pass
        return False
    except Exception:
        return True

def _is_last_handlebar_daily_extra(ContextInfo, barpos):
    '''日线专用：部分终端最后一根仍返回「下一根」timetag（重复或日期回绕），据此补判为最后一根'''
    try:
        t_cur = ContextInfo.get_bar_timetag(barpos)
        t_next = ContextInfo.get_bar_timetag(barpos + 1)
    except Exception:
        return True
    if t_cur is not None and t_next is not None and t_cur == t_next:
        return True
    dc = timetag_to_datetime(t_cur, '%Y-%m-%d') if t_cur is not None else ''
    dn = timetag_to_datetime(t_next, '%Y-%m-%d') if t_next is not None else ''
    if dc and dn and len(str(dc)) >= 8 and len(str(dn)) >= 8:
        ds_cur = str(dc).replace('-', '')
        ds_next = str(dn).replace('-', '')
        if ds_next.isdigit() and ds_cur.isdigit() and ds_next <= ds_cur:
            return True
    return False

def _print_backtest_performance_at_end(ContextInfo, barpos, is_daily_chart=None):
    '''仅在回测最后一根 K 或 bar 计数到达末尾时打印一次绩效'''
    if gvar.backtest_performance_printed:
        return
    gvar._last_context_info = ContextInfo
    if is_daily_chart is None:
        p = getattr(ContextInfo, 'period', '1d')
        is_daily_chart = str(p).lower() in ('1d', 'day', 'daily')
    _cache_total_bars_once(ContextInfo)
    last_bar = _is_last_handlebar(ContextInfo, barpos)
    if is_daily_chart:
        last_bar = last_bar or _is_last_handlebar_daily_extra(ContextInfo, barpos)
    try:
        bc = int(getattr(ContextInfo, 'bar_count', 0) or 0)
        if bc > 0 and barpos + 1 >= bc:
            last_bar = True
    except Exception:
        pass
    for name in ('bar_total', 'all_bar_num', 'kline_count'):
        try:
            bc = int(getattr(ContextInfo, name, 0) or 0)
            if bc > 0 and barpos + 1 >= bc:
                last_bar = True
                break
        except Exception:
            pass
    total = gvar._backtest_total_bars
    if total > 0 and barpos >= total - 1:
        last_bar = True
    ct = getattr(gvar, '_cached_total_bars', None) or 0
    if ct > 0 and barpos + 1 >= ct:
        last_bar = True
    if last_bar and len(gvar.backtest_nav) >= 1:
        gvar.backtest_performance_printed = True
        log_info('[回测绩效] 已判定最后一根K(barpos=%s)，打印完整报告' % barpos)
        _print_backtest_performance(ContextInfo)

def _print_backtest_performance(ContextInfo):
    '''回测结束后计算并打印绩效指标'''
    nav_list = gvar.backtest_nav
    if len(nav_list) < 1:
        log_info('=== 回测绩效 === 无净值记录')
        return
    if len(nav_list) < 2:
        r0 = nav_list[0]
        log_info('=' * 60)
        log_info('回测绩效报告 [%s] 策略: %s（仅1个交易日样本）' % (r0['date'], STRATEGY_NAME))
        log_info('=' * 60)
        log_info('期末总资产: %.2f（现金 %.2f + 持仓 %.2f）' % (
            r0['nav'], r0['cash'], r0['position_value']))
        log_info('区间过短：年化、波动率、夏普、最大回撤需至少2个交易日')
        log_info('=' * 60)
        return
    # 净值序列
    dates = [r['date'] for r in nav_list]
    nav_vals = [r['nav'] for r in nav_list]
    init_nav = nav_vals[0]
    end_nav = nav_vals[-1]
    total_days = len(nav_vals)
    start_date = dates[0]
    end_date = dates[-1]

    # 总收益率
    total_ret = (end_nav - init_nav) / init_nav
    # 年化收益率（假设一年250交易日）
    if total_days > 1:
        ann_ret = (1 + total_ret) ** (250 / (total_days - 1)) - 1
    else:
        ann_ret = total_ret

    # 日收益率
    daily_rets = []
    for i in range(1, len(nav_vals)):
        dr = (nav_vals[i] - nav_vals[i - 1]) / nav_vals[i - 1]
        daily_rets.append(dr)

    # 波动率（年化）
    if len(daily_rets) > 1:
        mean_ret = sum(daily_rets) / len(daily_rets)
        var_ret = sum((r - mean_ret) ** 2 for r in daily_rets) / (len(daily_rets) - 1)
        std_daily = math.sqrt(var_ret)
        ann_vol = std_daily * math.sqrt(250)
    else:
        ann_vol = 0.0

    # 夏普比率（无风险利率按3%年化）
    rf_annual = 0.03
    sharpe = (ann_ret - rf_annual) / ann_vol if ann_vol > 0 else 0.0

    # 最大回撤
    peak = nav_vals[0]
    max_dd = 0.0
    max_dd_start = None
    max_dd_end = None
    cur_peak_date = dates[0]
    for i, nv in enumerate(nav_vals):
        if nv > peak:
            peak = nv
            cur_peak_date = dates[i]
        dd = (peak - nv) / peak
        if dd > max_dd:
            max_dd = dd
            max_dd_start = cur_peak_date
            max_dd_end = dates[i]

    # 沪深300基准收益
    bench_ret_str = 'N/A'
    bench_sharpe_str = 'N/A'
    try:
        bm_data = ContextInfo.get_market_data_ex(fields=['close'], stock_code=['000300.SH'], period='1d',
            end_time=end_date, count=total_days, dividend_type='none', fill_data=True, subscribe=False)
        bm_df = bm_data.get('000300.SH')
        if bm_df is not None and 'close' in bm_df.columns and len(bm_df) >= 2:
            bm_closes = bm_df['close'].dropna().tolist()
            bm_closes = bm_closes[-total_days:]
            if len(bm_closes) >= 2:
                bm_ret = (bm_closes[-1] - bm_closes[0]) / bm_closes[0]
                bench_ret_str = '%.2f%%' % (bm_ret * 100)
                if len(bm_closes) > 2:
                    bm_daily = [(bm_closes[i] - bm_closes[i - 1]) / bm_closes[i - 1] for i in range(1, len(bm_closes))]
                    bm_mean = sum(bm_daily) / len(bm_daily)
                    bm_var = sum((r - bm_mean) ** 2 for r in bm_daily) / (len(bm_daily) - 1)
                    bm_std = math.sqrt(bm_var) * math.sqrt(250)
                    bench_sharpe_str = '%.2f' % ((sum(bm_daily) / len(bm_daily) * 250 - rf_annual) / bm_std if bm_std > 0 else 0)
                else:
                    bench_sharpe_str = 'N/A'
    except Exception as e:
        bench_ret_str = '获取失败: %s' % e
        bench_sharpe_str = ''

    log_info('=' * 60)
    log_info('回测绩效报告 [%s] 策略: %s' % (start_date, STRATEGY_NAME))
    log_info('=' * 60)
    log_info('回测区间: %s ~ %s (%d个交易日)' % (start_date, end_date, total_days))
    log_info('初始净值: %.2f  期末净值: %.2f' % (init_nav, end_nav))
    log_info('总收益率: %.2f%%' % (total_ret * 100))
    log_info('年化收益率: %.2f%%' % (ann_ret * 100))
    log_info('年化波动率: %.2f%%' % (ann_vol * 100))
    log_info('夏普比率: %.2f (无风险利率 %.2f%%)' % (sharpe, rf_annual * 100))
    log_info('最大回撤: %.2f%% (%s ~ %s)' % (max_dd * 100, max_dd_start or '', max_dd_end or ''))
    log_info('基准(沪深300)同期收益: %s' % bench_ret_str)
    log_info('基准夏普: %s' % bench_sharpe_str)
    if init_nav != 0:
        excess = total_ret * 100
        bench_pct = float(bench_ret_str.replace('%', '')) if bench_ret_str not in ('N/A', '') and '%' in str(bench_ret_str) else None
        if bench_pct is not None:
            log_info('超额收益: %.2f%%' % (excess - bench_pct))
    log_info('=' * 60)

def _get_available(ContextInfo):
    try:
        lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')
        if lst:
            return float(getattr(lst[0], 'm_dAvailable', 0) or getattr(lst[0], 'm_dBalance', 0) or 0)
    except Exception:
        pass
    return float(INIT_FUND) * 0.99

def deal_callback(ContextInfo, dealInfo):
    '''实盘成交回报；回测由引擎撮合，不在此处理（与 T40/趋势线一致）'''
    if gvar.is_backtest:
        return
    try:
        raw = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        code = _norm_code(raw)
        if code not in CODE_LIST:
            return
        d = 'BUY' if dealInfo.m_nOffsetFlag == 48 else 'SELL'
        vol = int(dealInfo.m_nVolume)
        px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
        side = '买入' if d == 'BUY' else '卖出'
        log_info('成交回报 %s %s %d股 @%.3f' % (side, code, vol, px))
    except Exception:
        pass

def log_info(message):
    '''日志输出，参照ETF效率'''
    print(message)
    try:
        if 'xtquant' in __import__('sys').modules:
            from xtquant import xtdata
            xtdata.output(message)
    except Exception:
        pass
