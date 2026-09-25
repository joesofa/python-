#encoding:gbk
'''
动量轮动策略 V2 - 14:30 MA2动量版（回测+实盘一体）
方向：做多
【交易节奏】
  - 每个交易日 14:30–14:35 窗口内执行一次；T 日 14:30 价判断并模拟/实盘交易
  - 建仓日不可卖；次一交易日仍不可卖（如周一买、周二不卖）
  - 自然日差 ≥2 才可卖/调仓（如周一买、周三可卖；周五买、周一自然日差 3 也可卖）
  - 均线平仓另需最少持有 2 个自然日
  - 仅持有轮动第 1 名；持仓时只判平仓，空仓时只判开仓
  - 换仓：持仓非第 1 名时，仅当第 1 名动量 − 持仓动量 ≥ 0.5% 才调仓，否则继续持有
【大盘择时】无
【轮动排序】14:30 现价相对 1 日前 2 日均线 的涨幅，只取第 1 名
【开仓条件】14:30 现价 > 近 4 日收盘均线
【平仓条件】近 3 日收盘均线 < 20 日前的 3 日收盘均线，且已持有 ≥2 自然日
【仓位管理】仅持有第 1 名，资金约 98% 用于该标的
【T+1】A股 ETF 当日买入份额当日不可卖；卖出仅用柜台可卖 m_nCanUseVolume
【回测说明】比价用 5m K 在 14:30 的代表价；日线/5m 回测均可（5m 主图与实盘更一致）
【回测绩效】最后一根 K 打印收益率/回撤/夏普等；进程退出时 atexit 可兜底补打报告
【行情下载】默认增量：同目录下 动量轮动V2_1430_download_state.json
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

# 交易窗口：14:30–14:35（下午 30 版）
STRATEGY_TRADETIME_START = '14:30:00'
STRATEGY_TRADETIME_END = '14:35:00'
TRADE_WINDOW_START = 143000
TRADE_WINDOW_END = 143500
RANK_PRICE_PERIOD = '5m'

# 回测 init 里 download_history_data 的起算日
DOWNLOAD_DAILY_START = '20250401'
DOWNLOAD_INTRADAY_START = '20250507'
# 增量下载
DOWNLOAD_INCREMENTAL = True
DOWNLOAD_OVERLAP_DAYS = 7
DOWNLOAD_FORCE_FULL = False  # True 时忽略状态文件，等价全量重下

# 动量/开平仓参数
TOP_N = 1                   # 只买第一名
MA_OPEN_DAYS = 4            # 开仓：现价 > 近4日收盘均线
MIN_HOLD_CALENDAR_DAYS = 2   # 平仓（MA3）：最少持有自然日
MIN_SELL_CALENDAR_DAYS = 2   # 卖出/调仓：自然日差≥2（周一买→周三卖；周五买→周一卖）
SWITCH_THRESHOLD = 0.005     # 换仓：第1名动量 − 持仓动量 < 0.5% 时不换
HIST_BARS = 25              # 日线根数（含 MA3_20日前，需 >=22）

# ===========全局变量==================
class GlobalVariable(object):
    pass
gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.daily_trade_date = None  # 上次成功买入的自然日（与持仓信息一致）
gvar.trade_window_executed_date = None  # 实盘：当日 14:30 窗口是否已执行过一轮（防定时器重复）
gvar.work_date_last = None
gvar.quick_trade = 0  # 回测 0 / 实盘 2
gvar.backtest_position_info = {}  # 回测：建仓日/成本记录；持仓数量以 QMT 为准
gvar.backtest_nav = []  # [{'date': 'YYYY-MM-DD', 'nav': 1.0, 'cash': 0, 'position_value': 0}]
gvar.backtest_performance_printed = False
gvar._backtest_total_bars = 0  # 回测总 bar 数（init 预取，可能与主图标的不一致）
gvar._cached_total_bars = None  # 运行时一次性探测的 handlebar 总根数，用于绩效收尾
gvar._last_context_info = None  # 供 atexit 兜底打印绩效
# 实盘持仓跟踪
gvar.live_position_info = {}  # {code: {'buy_price': x, 'buy_date': 'YYYY-MM-DD'}}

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
STRATEGY_NAME = '动量轮动V2_1430'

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
    return os.path.join(_strategy_base_dir(), '动量轮动V2_1430_download_state.json')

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
    log_info('动量轮动V2_1430 init完成 is_backtest=%s quick_trade=%s' % (gvar.is_backtest, gvar.quick_trade))
    log_info('参数：MA2动量+14:30/%s | 开仓MA%d | 换仓阈值%.2f%% | 平仓MA3≥%d自然日 | 卖出自然日差≥%d | Top%d' % (
        RANK_PRICE_PERIOD, MA_OPEN_DAYS, SWITCH_THRESHOLD * 100,
        MIN_HOLD_CALENDAR_DAYS, MIN_SELL_CALENDAR_DAYS, TOP_N))
    if gvar.is_backtest:
        log_info('[动量轮动V2_1430] 回测模式：标的数=%d 界面初始资金参考=%.0f（以 QMT 回测账户为准）' % (len(CODE_LIST), INIT_FUND))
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
            log_info('策略将在 [%s] 启动，请等待...' % stg_run_time)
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
        log_info('------------%s 日线回测（14:30窗口）------------' % yymmdd)
        es1430 = yymmdd.replace('-', '') + '143000'
        _run_trade_cycle(ContextInfo, yymmdd, es1430)
        _record_daily_nav(ContextInfo, yymmdd)
        _print_backtest_performance_at_end(ContextInfo, barpos)
        return
    # 分钟模式（如 5m/1m）：仅在 14:30-14:35 内每日执行一次；回测在此记净值
    if not getattr(gvar, '_logged_bt_period', False):
        gvar._logged_bt_period = True
        log_info('handlebar 周期=%s（非日线：每日仅在交易窗口内跑一轮，逻辑与日线版一致）' % period)
    endtime_str = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    execute_trade(ContextInfo, yymmdd, hhmmss, endtime_str)

def execute_trade(ContextInfo, yymmdd=None, hhmmss=None, endtime_str=None):
    '''每个交易日 14:30-14:35 窗口内至多一轮：持仓判平仓/调仓，空仓判开仓'''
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

def _get_5m_ref_price(ContextInfo, code, endtime_str):
    '''取 endtime 前最新一根 5m K 代表价，供 14:30 轮动与开平仓比较'''
    es = _resolve_endtime_str(endtime_str)
    if not es or len(es) < 8:
        return None
    try:
        kw = dict(
            fields=['open', 'close', 'lastPrice'],
            stock_code=[code],
            end_time=es,
            count=1,
            period=RANK_PRICE_PERIOD,
            dividend_type='none',
            fill_data=True,
            subscribe=False,
        )
        data = ContextInfo.get_market_data_ex(**kw)
        df = data.get(code) if data else None
        if df is None and data:
            df = data.get(code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE'))
        return _pick_bar_price(df, prefer_lastprice=False)
    except Exception as e:
        log_info('_get_5m_ref_price %s: %s' % (code, e))
        return None

def _get_5m_ref_prices(ContextInfo, list_etfs, endtime_str=None):
    out = {}
    for code in list_etfs:
        p = _get_5m_ref_price(ContextInfo, code, endtime_str)
        if p and p > 0:
            out[code] = {'lastPrice': p}
    return out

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

def _ref_price_from_map(ref_prices, code):
    rp = (ref_prices or {}).get(code)
    if not rp:
        return None
    p = rp.get('lastPrice') if hasattr(rp, 'get') else getattr(rp, 'lastPrice', None)
    try:
        pf = float(p)
        return pf if pf > 0 else None
    except (TypeError, ValueError):
        return None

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

def _calendar_days(start_date, end_date):
    try:
        a = datetime.strptime(str(start_date)[:10], '%Y-%m-%d')
        b = datetime.strptime(str(end_date)[:10], '%Y-%m-%d')
        return (b - a).days
    except Exception:
        return 0

def _can_sell_after_min_days(buy_date, trade_date, min_days=MIN_SELL_CALENDAR_DAYS):
    '''自然日差≥min_days 才可卖（周一买周二不卖、周三可卖；周五买周一可卖）'''
    if not buy_date:
        return False, '无建仓日'
    held = _calendar_days(buy_date, trade_date)
    if held < min_days:
        return False, '自然日差%d<%d不可卖(建仓%s 当前%s)' % (held, min_days, buy_date, trade_date)
    return True, ''

def _primary_held_code(ContextInfo):
    codes = _get_current_codes(ContextInfo)
    return codes[0] if codes else None

def check_close_condition(hist, code, trade_date, buy_date):
    '''平仓：近3日均线 < 20日前的3日均线，且最少持有 MIN_HOLD_CALENDAR_DAYS 自然日'''
    if not buy_date:
        return False, '无建仓日'
    hold_days = _calendar_days(buy_date, trade_date)
    if hold_days < MIN_HOLD_CALENDAR_DAYS:
        return False, '持有不足%d自然日(%d)' % (MIN_HOLD_CALENDAR_DAYS, hold_days)
    closes = hist.get(code)
    if not closes or len(closes) < 22:
        return False, '数据不足'
    ma3 = _ma(closes, 3)
    ma3_20ago = (closes[-20] + closes[-21] + closes[-22]) / 3.0
    if ma3 is None:
        return False, 'MA3无效'
    if ma3 < ma3_20ago:
        return True, 'MA3 %.3f < MA3_20日前 %.3f' % (ma3, ma3_20ago)
    return False, '未触发均线平仓'

def check_open_condition(hist, code, price_now):
    '''开仓：14:30 现价 > 近4日收盘均线'''
    closes = hist.get(code)
    if not closes or len(closes) < MA_OPEN_DAYS:
        return False, '数据不足'
    if not price_now or price_now <= 0:
        return False, '无14:30比价'
    ma4 = _ma(closes, MA_OPEN_DAYS)
    if ma4 is None or ma4 <= 0:
        return False, 'MA4无效'
    if price_now > ma4:
        return True, '14:30价%.3f>MA4%.3f' % (price_now, ma4)
    return False, '14:30价%.3f<=MA4%.3f' % (price_now, ma4)

def do_buy_rank1(ContextInfo, yymmdd, endtime_str, rank1_code, price_now, momentum):
    '''买入轮动第1名（调用方已确认开仓条件）。成功返回 True'''
    if not rank1_code or not price_now or price_now <= 0:
        return False
    available = _get_available(ContextInfo)
    if available <= 0:
        log_info('无可用资金，跳过买入')
        return False
    per_code_budget = available * 0.98 / TOP_N
    vol = int((per_code_budget / price_now) / 100) * 100
    if vol < 100:
        log_info('[开仓过滤] %s 资金不足1手' % rank1_code)
        return False
    log_info('[买进] %s %d股 约%.0f元 | 14:30价%.3f | 动量%.2f%%' % (
        rank1_code, vol, vol * price_now, price_now, momentum * 100))
    if gvar.is_backtest:
        prt, prx = _passorder_price_type_px(price_now)
    else:
        prt, prx = PRTYPE_FIXED, round(price_now * 1.002, 3)
    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, rank1_code, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, '', ContextInfo)
    px_info = float(price_now)
    if not gvar.is_backtest:
        tick_px = _get_price(ContextInfo, rank1_code, _resolve_endtime_str(endtime_str), use_open=False)
        if tick_px and tick_px > 0:
            px_info = float(tick_px)
    _set_position_info(rank1_code, {
        'buy_price': px_info,
        'buy_date': yymmdd,
    })
    if gvar.is_backtest:
        log_info('成交回报 买入 %d股 @%.3f | 轮动Top%d' % (vol, px_info, TOP_N))
    return True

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

def _run_trade_cycle(ContextInfo, yymmdd, endtime_str, sell_label='14:30卖出'):
    '''14:30 窗口：持仓只判平仓/跌出第1名调仓；空仓只判开仓买第1名'''
    es = _resolve_endtime_str(endtime_str)
    hist = get_history_closes(ContextInfo, CODE_LIST, HIST_BARS, yymmdd.replace('-', ''))
    if not hist:
        log_info('获取历史数据失败，跳过')
        return

    ref_prices = _get_5m_ref_prices(ContextInfo, CODE_LIST, es)
    scores = calc_momentum_rank(hist, CODE_LIST, ref_prices)
    if not scores:
        log_info('无法计算动量排名（可能缺5m价或日线），跳过')
        return

    rank1_m, rank1_code = scores[0]
    log_info('轮动第1名: %s 动量=%.2f%%' % (rank1_code, rank1_m * 100))
    rank1_px = _ref_price_from_map(ref_prices, rank1_code)

    held = _primary_held_code(ContextInfo)
    held_codes = _get_current_codes(ContextInfo)
    buy_date = _last_buy_date()
    if held:
        info = _get_position_info(None, held)
        if info and info.get('buy_date'):
            buy_date = info.get('buy_date')
    can_sell, sell_block = _can_sell_after_min_days(buy_date, yymmdd)

    if len(held_codes) > 1:
        if can_sell:
            log_info('[持仓] 池内多标的 %s，先清仓' % held_codes)
            do_sell_all(ContextInfo, es, sell_label=sell_label)
            held = None
        else:
            log_info('[卖出限制] 多标的 %s' % sell_block)

    if held:
        if not can_sell:
            log_info('[卖出限制] %s %s，保持持仓' % (held, sell_block))
        elif held == rank1_code:
            should_close, reason = check_close_condition(hist, held, yymmdd, buy_date)
            if should_close:
                log_info('[平仓] %s %s' % (held, reason))
                do_sell_all(ContextInfo, es, only_codes={held}, sell_label=sell_label)
            else:
                log_info('[持仓] %s 仍为第1名，%s' % (held, reason))
        else:
            held_m = _momentum_from_scores(scores, held)
            if not _need_rebalance_switch(scores, held, rank1_m, rank1_code):
                hm = held_m * 100 if held_m is not None else -999
                log_info(
                    '[换仓过滤] %s 动量%.2f%% vs 第1名 %s %.2f%% 差距不足%.2f%%，保持持仓'
                    % (held, hm, rank1_code, rank1_m * 100, SWITCH_THRESHOLD * 100)
                )
            else:
                log_info('[调仓] 持仓 %s 非第1名(%s)，卖出' % (held, rank1_code))
                do_sell_all(ContextInfo, es, only_codes={held}, sell_label=sell_label)
                if rank1_px is None:
                    log_info('[调仓] 第1名 %s 无14:30价，跳过买入' % rank1_code)
                else:
                    can_open, open_reason = check_open_condition(hist, rank1_code, rank1_px)
                    if can_open:
                        if do_buy_rank1(ContextInfo, yymmdd, es, rank1_code, rank1_px, rank1_m):
                            gvar.daily_trade_date = yymmdd
                    else:
                        log_info('[调仓后不开仓] %s' % open_reason)
    else:
        if rank1_px is None:
            log_info('[空仓] 第1名 %s 无14:30价，跳过' % rank1_code)
            return
        can_open, open_reason = check_open_condition(hist, rank1_code, rank1_px)
        if can_open:
            log_info('[开仓] 买入第1名 %s，%s' % (rank1_code, open_reason))
            if do_buy_rank1(ContextInfo, yymmdd, es, rank1_code, rank1_px, rank1_m):
                gvar.daily_trade_date = yymmdd
        else:
            log_info('[空仓] 不开仓: %s' % open_reason)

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

def calc_momentum_rank(hist, list_etfs, ref_prices=None):
    '''14:30 现价相对 1 日前 2 日均线的涨幅，降序 [(momentum, code), ...]'''
    scores = []
    for code in list_etfs:
        closes = hist.get(code)
        if not closes or len(closes) < 3:
            continue
        ma2_1d_ago = (closes[-2] + closes[-3]) / 2.0
        if ma2_1d_ago <= 0:
            continue
        price_now = _ref_price_from_map(ref_prices, code)
        if price_now is None or price_now <= 0:
            continue
        momentum = (price_now - ma2_1d_ago) / ma2_1d_ago
        scores.append((momentum, code))
    if not scores:
        return []
    scores.sort(key=lambda x: -x[0])
    return scores

def _momentum_from_scores(scores, code):
    for m, c in scores:
        if c == code:
            return m
    return None

def _need_rebalance_switch(scores, held, rank1_m, rank1_code):
    '''持仓非第1名时：第1名动量领先不足 SWITCH_THRESHOLD 则不换仓'''
    if not held or held == rank1_code:
        return False
    held_m = _momentum_from_scores(scores, held)
    if held_m is None:
        return True
    return (rank1_m - held_m) >= SWITCH_THRESHOLD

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
