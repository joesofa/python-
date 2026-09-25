#encoding:gbk
'''
动量轮动策略 V2 - 第一名集中版（回测+实盘一体，参照ETF效率动量轮动策略V4模式）
方向：做多
【交易节奏】
  - 每个交易日 14:50-14:55：用10日动量轮动；卖出与买入均在该窗口内执行一次
  - 至少持有一个自然日：仅当「上次成功买入日」早于「当前交易日」时才允许卖出池内仓
  - 换仓阈值：仅当新第一名相对当前持仓最强标的动量差 >= 0.1% 时才换仓
【轮动排序】10日收益率：(截至当前分钟价格 / 10日前收盘价) - 1；当日未走完的日线收盘不参与，避免 14:30 用到 15:00 收盘。只取第 1 名直接买入（无均线趋势过滤）
【移动止损/止盈】自买入以来最高价回撤 3% 触发卖出（无固定成本止损）
【仓位管理】仅持有轮动第 1 名，资金约 98% 用于该标的
【T+1】A股 ETF当日买入份额当日不可卖；卖出数量仅用柜台「可卖」m_nCanUseVolume；移动止损/止盈亦遵守买入日≠当日
【回测说明】日线/分钟回测均可；动量分子与买卖参考价均为截至当前 K 的价格（分钟图=当根收盘，日线图=当日收盘，实盘=最新价）；回测下单走 QMT 原生 passorder（固定价=该截至价），资金曲线/收益率/回撤等由 QMT 回测界面统计，脚本内不再自算绩效。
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
import os
import json
from datetime import datetime, timedelta

# ===========参数设置==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
INIT_FUND = 100000

# 交易窗口：14:50-14:55，更贴近收盘价
STRATEGY_TRADETIME_START = '14:30:00'
STRATEGY_TRADETIME_END = '14:35:00'
TRADE_WINDOW_START = 143000
TRADE_WINDOW_END = 143500

# 回测 init 里 download_history_data 的起算日
DOWNLOAD_DAILY_START = '20250401'
DOWNLOAD_INTRADAY_START = '20250401'
# 增量下载
DOWNLOAD_INCREMENTAL = True
DOWNLOAD_OVERLAP_DAYS = 7
DOWNLOAD_FORCE_FULL = False  # True 时忽略状态文件，等价全量重下

# 动量/开仓参数
MOMENTUM_DAYS = 10          # 动量周期：10日
TOP_N = 1                   # 只买第一名
SWITCH_THRESHOLD = 0.001    # 换仓动量差阈值：0.1%
TRAILING_STOP_PCT = 0.03    # 移动止损/止盈：最高点回撤 3%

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
gvar.backtest_position_info = {}  # 回测：移动止损用本地记录（成本与最高价）；持仓数量以 QMT 为准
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
    log_info('动量轮动V2 init完成 is_backtest=%s quick_trade=%s' % (gvar.is_backtest, gvar.quick_trade))
    log_info('参数：动量%d日 | Top%d持仓 | 换仓阈值%.2f%% | 移动回撤%.1f%%' % (
        MOMENTUM_DAYS, TOP_N, SWITCH_THRESHOLD * 100,
        TRAILING_STOP_PCT * 100))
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
        # QMT 内置资金曲线/收益率依赖初始资金
        try:
            if hasattr(ContextInfo, 'capital'):
                ContextInfo.capital = INIT_FUND
        except Exception:
            pass
        log_info('行情下载阶段结束，回测将推进 handlebar；绩效请在 QMT 回测报告中查看')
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
        return
    # 分钟模式（如 5m/1m）：仅在 14:50-14:55 内每日执行一次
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
    '''检查所有持仓的移动止损/止盈（T+1：仅可卖数量；买入当日不触发）'''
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

        # 移动止损/止盈：自买入以来最高价回撤超过阈值
        if highest_price > 0 and (highest_price - current_price) / highest_price >= TRAILING_STOP_PCT:
            drawdown_pct = (highest_price - current_price) / highest_price * 100
            log_info('[移动止损] %s 买入价%.3f 最高价%.3f 现价%.3f 回撤%.2f%%' % (
                code, buy_price, highest_price, current_price, drawdown_pct))
            do_stop_loss_sell(ContextInfo, code, current_price, '移动止损卖出')
            sold_codes.add(code)

    return sold_codes

def do_buy_top_n(ContextInfo, yymmdd, endtime_str=None):
    '''轮动排序，只买进动量第 1 名（比价与委托价均用日线收盘价）。成功下单返回买入的代码列表'''
    list_etfs = CODE_LIST
    es = _resolve_endtime_str(endtime_str)
    needed_count = MOMENTUM_DAYS + 2
    hist = get_history_closes(ContextInfo, list_etfs, needed_count, yymmdd.replace('-', ''), es)
    if not hist:
        log_info('获取历史数据失败，跳过买入')
        return False, []

    # 计算动量排名
    scores = calc_momentum_rank(hist, list_etfs)
    if not scores:
        log_info('无法计算动量排名（可能数据不全），跳过')
        return False, []

    buy_list = []
    available = _get_available(ContextInfo)
    if available <= 0:
        log_info('无可用资金，跳过买入')
        return False, []

    per_code_budget = available * 0.98 / TOP_N  # 留 2% 缓冲

    for score, code in scores[:TOP_N]:
        closes = hist.get(code)
        if not closes or len(closes) < MOMENTUM_DAYS + 1:
            continue

        current_close = closes[-1]
        if current_close <= 0:
            continue

        # 计算买入量
        vol = int((per_code_budget / current_close) / 100) * 100
        if vol < 100:
            log_info('[开仓过滤] %s 资金不足1手' % code)
            continue

        log_info('[买进] %s %d股 约%.0f元 | 截至价%.3f | 动量%.2f%%' % (
            code, vol, vol * current_close, current_close, score * 100))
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

def _need_momentum_rebalance(ContextInfo, yymmdd, held_codes, endtime_str=None):
    '''
    换仓：全市场动量第一名与当前持仓中「动量最强标的」代码不同，
    且 (新第一名动量 - 持仓最强动量) >= SWITCH_THRESHOLD 时才认为需要换仓。
    无持仓或数据不全时返回 True（需要正常卖买流程）。
    '''
    if not held_codes:
        return True
    needed_count = MOMENTUM_DAYS + 2
    hist = get_history_closes(ContextInfo, CODE_LIST, needed_count, yymmdd.replace('-', ''), endtime_str)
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
    '''14:50 窗口逻辑：移动止损检查 -> 满自然日卖 -> 轮动买入第一名'''
    es = _resolve_endtime_str(endtime_str)

    # 第一步：检查所有持仓的移动止损/止盈
    stop_sold_codes = _check_stop_loss_all(ContextInfo, es)

    # 第二步：满自然日逻辑 - 仅当上次买入日 < 当前自然日才卖剩余持仓
    last_bd = _last_buy_date()
    can_sell = last_bd is not None and yymmdd > last_bd
    just_sold = False
    held_codes = set(_get_current_codes(ContextInfo))
    if can_sell and _has_pool_position(ContextInfo):
        skip_rebalance = bool(held_codes) and (not stop_sold_codes) and (not _need_momentum_rebalance(ContextInfo, yymmdd, held_codes, es))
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

def _to_ymd_dash(val):
    '''任意时间戳/索引转 YYYY-MM-DD'''
    if val is None:
        return None
    digits = ''.join(ch for ch in str(val) if ch.isdigit())
    if len(digits) >= 8:
        d = digits[:8]
        return '%s-%s-%s' % (d[:4], d[4:6], d[6:8])
    return None


def _last_bar_ymd(df):
    if df is None or not hasattr(df, 'columns') or len(df) < 1:
        return None
    for col in ('time', 'stime', 'date'):
        if col in df.columns:
            y = _to_ymd_dash(df[col].iloc[-1])
            if y:
                return y
    try:
        return _to_ymd_dash(df.index[-1])
    except Exception:
        return None


def _pick_code_df(data, code):
    if not data:
        return None
    df = data.get(code)
    if df is not None:
        return df
    alt = code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE')
    return data.get(alt)


def _get_asof_prices(ContextInfo, stock_list, endtime_str):
    '''截至当前时刻的价格：实盘最新价；分钟回测用当根K；日线回测用当日收盘。'''
    es = _resolve_endtime_str(endtime_str)
    out = {}
    if not gvar.is_backtest:
        try:
            tick_df = ContextInfo.get_full_tick(list(stock_list))
        except Exception:
            tick_df = None
        for code in stock_list:
            t = (tick_df or {}).get(code) or {}
            p = t.get('lastPrice') if hasattr(t, 'get') else getattr(t, 'lastPrice', None)
            try:
                pf = float(p) if p else 0.0
            except (TypeError, ValueError):
                pf = 0.0
            if pf > 0:
                out[code] = pf
        return out
    period = getattr(ContextInfo, 'period', '1d')
    is_daily = str(period).lower() in ('1d', 'day', 'daily')
    use_period = '1d' if is_daily else period
    end_time = es[:8] if is_daily else es
    try:
        kw = dict(
            fields=['close', 'lastPrice'],
            stock_code=list(stock_list),
            end_time=end_time,
            count=1,
            period=use_period,
            dividend_type='none',
            fill_data=False,
            subscribe=False,
        )
        data = ContextInfo.get_market_data_ex(**kw)
    except Exception as e:
        log_info('_get_asof_prices: %s' % e)
        return out
    for code in stock_list:
        df = _pick_code_df(data, code)
        px = _pick_bar_price(df, prefer_lastprice=(not is_daily))
        if px and px > 0:
            out[code] = float(px)
    return out


def get_history_closes(ContextInfo, stock_list, count, end_date=None, endtime_str=None):
    '''日线收盘序列，最后一点改为截至当前分钟价格 {code: [oldest,..., asof]}'''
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
        last_ymd = {}
        for code in stock_list:
            df = _pick_code_df(data, code)
            if df is None or not hasattr(df, 'columns'):
                continue
            if 'close' in df.columns:
                closes = [float(x) for x in df['close'].dropna().tolist() if x == x]
            else:
                closes = []
            if len(closes) >= 4:
                out[code] = closes
                last_ymd[code] = _last_bar_ymd(df)
        if not out:
            return None
        today = _to_ymd_dash(end_date) or _yymmdd_str_from_endtime(endtime_str)
        asof_map = _get_asof_prices(ContextInfo, list(out.keys()), endtime_str)
        period = str(getattr(ContextInfo, 'period', '1d')).lower()
        is_daily = period in ('1d', 'day', 'daily')
        for code, closes in list(out.items()):
            last_d = last_ymd.get(code)
            # 分钟/实盘：丢掉当天日 K（回测里常已是 15:00 收盘）；日期解析失败时同样丢掉末根再改挂截至价
            strip_today = bool(today) and (last_d == today or (last_d is None and not is_daily))
            if strip_today and closes:
                closes.pop()
            px = asof_map.get(code)
            if px and px > 0:
                closes.append(px)
        return out
    except Exception as e:
        log_info('get_history_closes: %s' % e)
        return None

def calc_momentum_rank(hist, list_etfs):
    '''10日动量排名：(截至价 / 10日前收盘) - 1，返回 [(momentum, code), ...] 降序'''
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
