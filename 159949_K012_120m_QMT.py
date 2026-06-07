#encoding:gbk
'''
159949 创业板50ETF — 文华 K012 风格（本文件为 120m 版脚本，但数据按 60m 拉取）

对标 K012策略.py（标准版）：
- 短/长 VWAP：signal_length=5、长期=5×N=15
- 开仓：默认「短VWAP>长VWAP」+ 收盘突破前 RANGE 根 HHV（含相对容差）；可选 ENTRY_SIGNAL_MODE='cross' 恢复文华严格金叉
- 平仓：TRS 跟踪止损（文华模式2：止损锚价 = 收盘价×(1-TRS/1000)，TRS=50 即约 5%）
- ETF 仅做多：不做空、不融券；空单与 short_stop 逻辑已省略

重要：多数 QMT 回测无法选 120 分钟主图，故 BAR_PERIOD 固定为「60m」取数。
      回测/主图请务必选「60 分钟」K 线，与 BAR_PERIOD 一致。
      指标在 60m 根上计算（每根=1 小时），与交易所原生 120m 合成 K 在时间上不完全等同。

回测下单使用「限价=当根 K 收盘价」，避免对手价成交时间显示异常。
实盘：handlebar 不交易，由 on_timer 每 10 秒检查，新 60m K 收盘后执行一次。
初始资金请同时在 QMT 回测设置里设为 100000（与 ACCOUNT_MONEY 一致）。
实盘买卖（与回测不同）：买入量按 ACCOUNT_MONEY×POSITION_CASH_PCT 算手数（可用不足则下调）；卖出只卖本策略记录的买入股数，避免清掉手工加仓。
策略记录股数写入策略同目录 JSON，每日重开软件后从文件与柜台恢复，避免 init 清零后无法卖策略仓。

实盘易错点（已按下面代码修正）：
① MONEY 模式必须用柜台「可用资金」买入，不能只用 ACCOUNT_MONEY 常数（否则可用为 0 时仍算能买一手、委托失败或无单）。
② 定时器里 ContextInfo.barpos 可能不随行情推进，导致 K 线结束时间不变、被 last_bar_time 去重后整段不跑逻辑；实盘改用行情最后一根 K 的索引做时间戳。

通达信同源交易系统见：159949_K012_60m_通达信.txt（参数缺省与类 K012Params 一致）。
'''
import os
import json
import numpy as np
import pandas as pd
from datetime import datetime, time, timedelta

# ===========参数==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1.0

STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = '159949K012120m'
ORDER_TIMEOUT = 60

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]

# K012 可调参数（默认 5,3,10,50；与 159949_K012_60m_通达信.txt 中参数一致，改类内数值即可）
class K012Params(object):
    SIGNAL_LENGTH = 5      # 短 VWAP 根数
    N_LONG = 3             # 长 VWAP 根数 = SIGNAL_LENGTH * N_LONG
    RANGE_LENGTH = 10      # HHV 突破区间根数
    TRS_BASE_POINTS = 50   # 千分比，50 即约 5% 跟踪止损锚

# 与 QMT 回测主图一致：用 60 分钟拉 K 线（回测无法选 120m 时使用本配置）
BAR_PERIOD = '60m'

# 成交量：日线/分钟线 ETF 多为「手」
DAILY_VOL_UNIT = 'lot'
DAILY_VOL_SHARES_PER_LOT = 100

POSITION_CASH_PCT = 1.0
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

# 日志中带此版本号（120m 脚本 + 60m 数据）
SCRIPT_VERSION = 'K012-120mfile-60data-v2'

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
gvar.canceling_order_id_list = []
gvar.last_bar_time = None
gvar.data_warned = False
gvar.ohlcv_fetch_diag = False
gvar.bar_time_warned = False
gvar.long_stop_trs = None
gvar.live_strategy_shares = 0  # 实盘：最近一次策略开仓委托股数，平仓只卖这部分

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
# 指定价（限价）。回测用收盘价限价，可避免「对手价 -1」在报表里成交时间全是 15:00 / 卖出 0:00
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


def _live_strategy_state_path_k012():
    try:
        base = os.path.dirname(os.path.abspath(__file__))
    except Exception:
        base = STRATEGY_PATH if os.path.isdir(STRATEGY_PATH) else os.getcwd()
    return os.path.join(base, STRATEGY_NAME + '_live_strategy_shares.json')


def _counter_position_shares_k012():
    try:
        for p in get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper():
                v = int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
                return int(v / 100) * 100
    except Exception:
        pass
    return 0


def _load_persisted_live_shares_k012():
    p = _live_strategy_state_path_k012()
    if not os.path.isfile(p):
        return None
    try:
        with open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
        v = int(d.get('live_strategy_shares', 0) or 0)
        return max(0, int(v / 100) * 100)
    except Exception:
        return None


def save_live_strategy_shares_persist_k012():
    if gvar.is_backtest:
        return
    try:
        p = _live_strategy_state_path_k012()
        dn = os.path.dirname(p)
        if dn:
            os.makedirs(dn, exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            json.dump({'live_strategy_shares': int(gvar.live_strategy_shares)}, f, ensure_ascii=False)
    except Exception as e:
        print('save_live_strategy_shares_persist_k012: %s' % e)


def restore_live_strategy_shares_on_init_k012():
    if gvar.is_backtest:
        return
    pos = _counter_position_shares_k012()
    saved = _load_persisted_live_shares_k012()
    if pos <= 0:
        gvar.live_strategy_shares = 0
        save_live_strategy_shares_persist_k012()
        if saved:
            log_info('实盘初始化：当前无持仓，策略记录股数已清零（上次存档=%d）' % saved)
        return
    if saved is not None:
        gvar.live_strategy_shares = min(saved, pos)
        log_info('实盘初始化：恢复策略记录 存档=%d 柜台=%d 采用=%d' % (saved, pos, gvar.live_strategy_shares))
    else:
        gvar.live_strategy_shares = pos
        log_info(
            '实盘初始化：无存档，按柜台持仓回填记录=%d（若含手工仓请校对或删除 %s）'
            % (pos, os.path.basename(_live_strategy_state_path_k012()))
        )
    save_live_strategy_shares_persist_k012()


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.last_bar_time = None
    gvar.long_stop_trs = None
    gvar.ohlcv_fetch_diag = False
    gvar.bar_time_warned = False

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
        gvar.quick_trade = 0
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        log_info('实盘 K012(120m脚本/60m数据) 仅做多')
        gvar.quick_trade = 1
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        restore_live_strategy_shares_on_init_k012()
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_k012_120m', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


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
    实盘：优先用 get_market_data_ex 返回的最后一根 K 索引（定时器里 barpos 常不更新，会导致去重后永不执行）。
    '''
    div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
    if not gvar.is_backtest:
        try:
            now_s = datetime.now().strftime('%Y%m%d%H%M%S')
            df_q = _fetch_ohlcv(ContextInfo, now_s, div_type, 8)
            if df_q is not None and len(df_q) >= 1:
                return _bar_index_to_dt_str(df_q.index[-1])
        except Exception as e:
            if not gvar.bar_time_warned:
                gvar.bar_time_warned = True
                log_info('实盘 _bar_end_time_str 取行情末根失败，回退 barpos: %s' % e)
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _passorder_price_type_px(ref_close_px):
    """
    回测：限价 = 当前 K 线收盘价（3 位小数），与 BAR_PERIOD（本配置 60m）棒结束时刻撮合一致。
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


def on_timer_k012_120m(ContextInfo):
    if gvar.is_backtest:
        return
    _run_once_k012(ContextInfo)


def _run_once_k012(ContextInfo):
    dt_str = _bar_end_time_str(ContextInfo)
    if not dt_str:
        return
    if gvar.last_bar_time == dt_str:
        return
    gvar.last_bar_time = dt_str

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

    df = _df_add_vol_shares(df0)
    short_p = K012Params.SIGNAL_LENGTH
    long_p = K012Params.SIGNAL_LENGTH * K012Params.N_LONG
    short_v = _rolling_vwap_close(df, short_p)
    long_v = _rolling_vwap_close(df, long_p)

    close_px = float(df['close'].iloc[-1])
    low_px = float(df['low'].iloc[-1])
    high_prev = float(df['high'].iloc[-(K012Params.RANGE_LENGTH + 1) : -1].max())

    gc = _golden_cross(short_v, long_v)
    dc = _death_cross(short_v, long_v)
    trend_ok = _entry_trend_ok(short_v, long_v)
    thr_hhv = high_prev * (1.0 - HHV_BREAKOUT_REL_EPS)
    if USE_HHV_BREAKOUT:
        breakout_ok = close_px > thr_hhv
    else:
        breakout_ok = True
    long_cond = trend_ok and breakout_ok

    if LOG_SIGNAL:
        sv, lv = short_v.iloc[-1], long_v.iloc[-1]
        log_info(
            '[K012@60m][%s] %s c=%.4f sv=%.4f lv=%.4f 金叉=%s 死叉=%s 模式=%s 趋势OK=%s HHV_prev=%.4f 突破OK=%s 开仓=%s'
            % (
                SCRIPT_VERSION,
                dt_str,
                close_px,
                sv if not np.isnan(sv) else -1,
                lv if not np.isnan(lv) else -1,
                gc,
                dc,
                ENTRY_SIGNAL_MODE,
                trend_ok,
                high_prev,
                breakout_ok,
                long_cond,
            )
        )

    pos_vol = _position_volume()

    if pos_vol > 0:
        anchor = trs_stop_long_anchor(close_px)
        if gvar.long_stop_trs is None:
            gvar.long_stop_trs = anchor
        else:
            gvar.long_stop_trs = max(gvar.long_stop_trs, anchor)
        if low_px <= gvar.long_stop_trs:
            _sell_all(
                ContextInfo,
                pos_vol,
                'TRS跟踪止损 low=%.4f stop=%.4f' % (low_px, gvar.long_stop_trs),
                close_px,
            )
            gvar.long_stop_trs = None
            pos_vol = 0

    pos_vol = _position_volume()
    if pos_vol <= 0:
        gvar.long_stop_trs = None

    if pos_vol <= 0 and long_cond:
        log_info('[%s] 满足开仓条件，调用买入 dt=%s' % (SCRIPT_VERSION, dt_str))
        _try_buy(ContextInfo, close_px)
        if _position_volume() > 0:
            gvar.long_stop_trs = trs_stop_long_anchor(close_px)
        else:
            log_info('[%s] 买入后持仓仍为0（检查资金、最小100股、回测初始资金）' % SCRIPT_VERSION)


def _position_volume():
    try:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        for p in position_list or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper():
                return int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
    except Exception:
        pass
    return 0


def _try_buy(ContextInfo, px):
    account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
    available = float(getattr(account, 'm_dAvailable', 0) or 0)
    if gvar.is_backtest:
        cash = 0.999 * available * POSITION_CASH_PCT
    else:
        if ACCOUNT_MODE.upper() == 'MONEY':
            # 实盘：按「初始名义资金」算目标买量，再用可用资金封顶
            cash = 0.999 * float(ACCOUNT_MONEY) * POSITION_CASH_PCT
        else:
            # 实盘：同样按 ACCOUNT_MONEY×比例 算目标量，不用当日总资产
            cash = 0.999 * float(ACCOUNT_MONEY) * min(abs(ACCOUNT_RATIO), 1.0) * POSITION_CASH_PCT
    log_info(
        '[%s] _try_buy: m_dAvailable=%.2f 目标现金=%.2f px=%.4f mode=%s bt=%s'
        % (SCRIPT_VERSION, available, cash, px, ACCOUNT_MODE, gvar.is_backtest)
    )
    if cash <= 0:
        log_info('[%s] _try_buy 放弃：cash<=0' % SCRIPT_VERSION)
        return
    volume = int(cash / px / 100) * 100
    if not gvar.is_backtest:
        max_by_av = int(available / px / 100) * 100
        if volume > max_by_av:
            volume = max_by_av
            log_info('[%s] 实盘买入按初始量=%d股，可用不足下调为=%d股' % (SCRIPT_VERSION, int(cash / px / 100) * 100, volume))
    if volume < 100:
        log_info(
            '[%s] 买入跳过：不足100股 cash=%.2f px=%.4f 可算=%d股'
            % (SCRIPT_VERSION, cash, px, int(cash / px))
        )
        return
    prt, prx = _passorder_price_type_px(px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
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
    if not gvar.is_backtest:
        gvar.live_strategy_shares = volume
        save_live_strategy_shares_persist_k012()
    log_info('K012开多: px=%.4f vol=%d prType=%s limit=%s' % (px, volume, prt, prx))


def _sell_all(ContextInfo, volume, reason, ref_close_px=None):
    if volume < 100:
        return
    eff = volume
    if not gvar.is_backtest:
        if gvar.live_strategy_shares <= 0:
            log_info('[%s] 实盘平仓跳过：无策略记录股数(不卖出非策略仓位) reason=%s' % (SCRIPT_VERSION, reason))
            return
        eff = int(min(volume, gvar.live_strategy_shares) / 100) * 100
        if eff < 100:
            log_info('[%s] 实盘平仓跳过：策略记录=%d 与可卖=%d 取整后不足100股' % (SCRIPT_VERSION, gvar.live_strategy_shares, volume))
            return
        log_info('[%s] 实盘平仓：仅卖策略记录股数 委托=%d (可卖=%d 记录=%d)' % (SCRIPT_VERSION, eff, volume, gvar.live_strategy_shares))
    if eff < 100:
        return
    prt, prx = _passorder_price_type_px(ref_close_px)
    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
    passorder(
        OPTYPE_SELL,
        ORDER_TYPE_VOLUME,
        ACCOUNT_ID,
        SYMBOL,
        prt,
        prx,
        eff,
        STRATEGY_NAME,
        gvar.quick_trade,
        uoi,
        ContextInfo,
    )
    if not gvar.is_backtest:
        gvar.live_strategy_shares = max(0, gvar.live_strategy_shares - eff)
        save_live_strategy_shares_persist_k012()
    log_info('平仓: %s vol=%d prType=%s limit=%s' % (reason, eff, prt, prx))


def log_info(message):
    print(message)
    if (not gvar.is_backtest) and (not BROKER_FORBIDS_FILE_IO) and (gvar.tradelog_file is not None):
        try:
            ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write('[%s] %s\n' % (ts, message))
        except Exception as e:
            print('写日志失败: %s' % e)


def init_strategy_files():
    if gvar.is_backtest:
        return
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


def load_strategy_position():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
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


def save_strategy_position():
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
        return
    try:
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(gvar.strategy_position, f)
    except Exception:
        pass


def verify_and_update_position():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        gvar.strategy_position = {}
        for p in position_list or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == SYMBOL.upper() and p.m_nVolume > 0:
                gvar.strategy_position[code] = {'volume': p.m_nVolume}
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {}
    for p in position_list or []:
        ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        code = '%s.%s' % (p.m_strInstrumentID, ex)
        position_dict[code] = p.m_nVolume
    for code, vol in position_dict.items():
        if code.upper() == SYMBOL.upper() and vol > 0 and code not in gvar.strategy_position:
            gvar.strategy_position[code] = {'volume': vol}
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
        update_strategy_position(code, d, dealInfo.m_nVolume)
    except Exception:
        pass


def update_strategy_position(code, direction, volume):
    if code.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH') != SYMBOL.upper():
        return
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    if direction.upper() == 'BUY':
        gvar.strategy_position[code]['volume'] += volume
    else:
        gvar.strategy_position[code]['volume'] -= volume
    if gvar.strategy_position[code]['volume'] <= 0:
        del gvar.strategy_position[code]
    save_strategy_position()
