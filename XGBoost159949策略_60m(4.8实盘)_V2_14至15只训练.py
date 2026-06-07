#encoding:gbk

'''
策略：XGBoost 159949 创业板ETF — 60分钟K线版 V2（回测+实盘一体）
在 XGBoost159949策略_60m(4.8实盘).py 基础上另存：标签仍为「下一根60m K 涨跌」。

【V2 与原版差异】每日最后一根 60m K（沪深常见为 15:00 收线，对应 14:00–15:00 这根）：
  - 仅 train_and_predict 更新 signal，不执行任何买卖信号（回测与实盘一致）。
  - 合法执行时点仍为三根 K 收线之后：10:30→10:32、11:30→13:02、14:00→14:02（见 _nominal_exec_slot_after_bar_close）。
  - 原版在 15:00 收线后会预约「次日 9:32」执行该根预测；V2 取消该预约。
  - 回测：15:00 这根 handlebar 不下单；且下一根 K（通常次日 10:30）上不再执行「来自上一日 15:00」的预测（与实盘不预约 9:32 对齐）。

标的：159949.SZ；回测请在 QMT 中选择「60分钟」周期与主图一致。
实盘：做多信号时按初始资金预算买入「策略仓」股数（记入 live_strategy_shares），不超过预算上限；若柜台已有手工仓，仍可在记录未达上限时继续买策略仓（卖出时只卖记录部分，不动手工仓）。已有策略记录达到上限则不再买。做空仓信号时「一次性卖出」策略记录股数。卖出仍每日最多一次。回测：空仓时全仓买、持仓不加仓。
实盘时点：按「刚走完那根 K」的交易所时间推算下一交易窗口的预约时刻（如 15:00 收线→次日 9:32；10:30→当日 10:32；11:30→13:02；14:00→14:02），再叠加 LIVE_EXEC_DELAY_AFTER_DETECT_MIN。
说明：沪深 60m 第一根为 9:30–10:30 收线，在此之前行情「最后一根」往往仍是昨日 15:00，索引不变则无法靠索引差检测收线。
故增加 catch-up：索引未变但当前时间已过该根的预约执行时点时，直接按该根训练并预约；索引随后从昨日 15:00 推到今日 10:30 时若已处理过同一根则不再重复训练。
若已过预约时点则当次定时器内仍会立刻下单。
策略记录股数会写入策略同目录下 JSON，重启后从文件与柜台持仓恢复，避免每日重开软件后无法卖出策略仓。
若 BROKER_FORBIDS_FILE_IO=False，会写入策略目录 JSON（含 live_last_trained_completed_bar），重启后恢复，避免已训练过的 K 再次 catch-up/索引推进时重复预约。
若 BROKER_FORBIDS_FILE_IO=True，不写该 JSON（避免券商沙箱 Forbidden FileIO）；重启后不恢复 live_last_trained_completed_bar。
使用前请安装: pip install xgboost pandas numpy
风险提示：市场有风险，投资需谨慎。策略仅供学习，不构成投资建议。
'''
import os
import json
import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta

try:
    import xgboost as xgb
    HAS_XGB = True
except Exception as e:
    HAS_XGB = False
    print(f'未安装 xgboost，请运行: pip install xgboost，错误: {e}')

# =========== 参数设置 ==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 50000
ACCOUNT_RATIO = 1
# 挂单未完全成交超过该秒数则撤单并重报（过短易误撤；ETF 可酌情调大）
ORDER_TIMEOUT = 60
# 实盘：True=用限价贴近盘口吃单（卖一+tick / 买一-tick）；False=保持对方最优价(14,-1)易排队
LIVE_AGGRESSIVE_LIMIT = True
# 买：卖一价 + EXTRA_TICKS*SIZE；卖：买一价 - 同上；EXTRA=0 则挂在卖一/买一
LIVE_LIMIT_EXTRA_TICKS = 2
LIVE_LIMIT_TICK_SIZE = 0.001
STRATEGY_PATH = r'D:\迅投QMT实盘交易端_一创证券版\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = 'XGBoost159949策略60m_V2_14至15只训练'

# K 线周期（须与回测主图、数据下载周期一致）
BAR_PERIOD = '60m'

# 实盘：在「按 K 线推算的预约时点」基础上再顺延的分钟数（0=严格用 9:32/10:32/13:02/14:02）
LIVE_EXEC_DELAY_AFTER_DETECT_MIN = 0

# V2：当日最后一根 60m K 收线 HHMM（沪深 ETF 常见为 15:00）— 只训练、不执行、不预约
LAST_DAILY_60M_BAR_END_HHMM = '1500'

# 标的
STOCK_CODE = '159949.SZ'

# XGBoost 策略参数（单位为「根 60m K」）
LOOKBACK = 60         # 特征回溯：20 根 60m K
TRAIN_MIN_BARS = 40    # 至少多少根有效 K 后才训练
RETURN_THRESHOLD = 0.0 # 下一根 K 收益率超过此值标为 1，否则 0
LONG_SIGNAL_MIN_PROBA = 0.20
XGB_PARAMS = {
    'max_depth': 6,
    'n_estimators': 50,
    'learning_rate': 0.08,
    'subsample': 0.7,
    'colsample_bytree': 0.8,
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
gvar.canceling_order_id_list = []
gvar.model = None
gvar.signal_for_today = None   # 上一根 K 收盘时算出的信号：1 多 / 0 空
gvar.last_executed_bar = None  # 实盘：同一根 K 内定时器去重
gvar.live_strategy_shares = 0   # 实盘：策略开仓股数，平仓只卖这部分
# 实盘：K 线推进与延迟下单
gvar.live_data_last_index = None   # 行情最后一根 K 索引（用于检测「刚走完」的那根）
gvar.live_exec_at = None           # 该信号应执行的本地时间 datetime
gvar.live_exec_signal = 0          
# 待执行信号 0/1
gvar.live_exec_fired_id = None     # 已执行过的 (bar+slot) 防重复
gvar.live_exec_from_bar = None     # 产生待执行信号的那根 K 结束时间（日志）
gvar.live_last_trained_completed_bar = None  # 已对哪根「已完成 K」做过训练+预约（防 10:30 索引才推进时重复）
gvar.xgb_sell_done_ymd = None      # 已发出卖出委托的交易日 YYYYMMDD
gvar.skip_signal_exec_next_bar = False  # 回测：上一根为日末最后一根K时，下一根 handlebar 跳过一次下单

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
ORDER_TYPE_MONEY = 1102
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11
ORDER_DIRECTION = {'BUY': 48, 'SELL': 49}
ORDER_STATUS = {
    'WAIT_REPORTING': 49, 'REPORTED': 50, 'REPORTED_CANCEL': 51,
    'PARTSUCC_CANCEL': 52, 'PART_CANCELED': 53, 'CANCELED': 54,
    'PART_SUCC': 55, 'SUCCEEDED': 56, 'JUNK': 57
}


def _live_strategy_state_path():
    try:
        base = os.path.dirname(os.path.abspath(__file__))
    except Exception:
        base = STRATEGY_PATH if os.path.isdir(STRATEGY_PATH) else os.getcwd()
    return os.path.join(base, STRATEGY_NAME + '_live_strategy_shares.json')


def _counter_position_shares_60m():
    try:
        for p in get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []:
            ex = str(p.m_strExchangeID).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (p.m_strInstrumentID, ex)
            if code.upper() == STOCK_CODE.upper():
                v = int(getattr(p, 'm_nCanUseVolume', 0) or getattr(p, 'm_nVolume', 0) or 0)
                return int(v / 100) * 100
    except Exception:
        pass
    return 0


def _normalize_bar_ts_str(s):
    if s is None:
        return None
    t = str(s).strip().replace('-', '').replace(' ', '').replace(':', '')[:14]
    return t if len(t) >= 14 else None


def _load_persisted_live_state_60m():
    '''返回 (shares_or_none, sell_done_ymd, last_trained_bar_or_none)。无文件时 shares 为 None。'''
    p = _live_strategy_state_path()
    if not os.path.isfile(p):
        return None, None, None
    try:
        with open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
        v = int(d.get('live_strategy_shares', 0) or 0)
        shares = max(0, int(v / 100) * 100)
        sy = d.get('sell_done_ymd')
        sy = str(sy) if sy else None
        if sy and len(sy) != 8:
            sy = None
        lt = _normalize_bar_ts_str(d.get('live_last_trained_completed_bar'))
        return shares, sy, lt
    except Exception:
        return None, None, None


def save_live_strategy_shares_persist_60m():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        return
    try:
        p = _live_strategy_state_path()
        dn = os.path.dirname(p)
        if dn:
            os.makedirs(dn, exist_ok=True)
        payload = {
            'live_strategy_shares': int(gvar.live_strategy_shares),
            'sell_done_ymd': gvar.xgb_sell_done_ymd,
            'live_last_trained_completed_bar': getattr(
                gvar, 'live_last_trained_completed_bar', None
            ),
        }
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception as e:
        print('save_live_strategy_shares_persist_60m: %s' % e)


def restore_live_strategy_shares_on_init_60m():
    if gvar.is_backtest:
        return
    saved_shares, sell_ymd, saved_last_trained = _load_persisted_live_state_60m()
    gvar.xgb_sell_done_ymd = sell_ymd
    if (not BROKER_FORBIDS_FILE_IO) and saved_last_trained:
        gvar.live_last_trained_completed_bar = saved_last_trained
        log_info(
            '实盘初始化：已从存档恢复已训练K线 live_last_trained_completed_bar=%s（避免重启重复预约）'
            % saved_last_trained
        )
    pos = _counter_position_shares_60m()
    if pos <= 0:
        gvar.live_strategy_shares = 0
        save_live_strategy_shares_persist_60m()
        if saved_shares:
            log_info('实盘初始化：当前无持仓，策略记录股数已清零（上次存档=%d）' % saved_shares)
        return
    if saved_shares is not None:
        gvar.live_strategy_shares = min(saved_shares, pos)
        log_info('实盘初始化：恢复策略记录 存档=%d 柜台=%d 采用=%d' % (saved_shares, pos, gvar.live_strategy_shares))
    else:
        gvar.live_strategy_shares = pos
        log_info(
            '实盘初始化：无存档，按柜台持仓回填记录=%d（若含手工仓请校对或删除 %s）'
            % (pos, os.path.basename(_live_strategy_state_path()))
        )
    save_live_strategy_shares_persist_60m()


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
    预约在「下一根 K 开始后约 2 分钟」：10:32、13:02、14:02；15:00 收盘信号→次日 9:32（避开整点）。
    '''
    dt = _parse_bar_ts_to_datetime(completed_bar_ts)
    if dt is None:
        return None
    d = dt.date()
    h, m = dt.hour, dt.minute
    if (h, m) >= (15, 0):
        nd = _next_trade_day_after(d)
        return datetime.combine(nd, time(9, 32))
    if (h, m) >= (11, 30) and (h, m) < (13, 0):
        return datetime.combine(d, time(13, 2))
    if h == 14 and m == 0:
        return datetime.combine(d, time(14, 2))
    if (h, m) >= (10, 30) and (h, m) < (11, 30):
        return datetime.combine(d, time(10, 32))
    return dt + timedelta(minutes=2)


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


def _bar_ts_end_hhmm(bar_ts):
    '''从 YYYYMMDDHHMMSS 或带分隔符的 bar 标签取 HHMM。'''
    if not bar_ts:
        return ''
    s = str(bar_ts).replace('-', '').replace(' ', '').replace(':', '')
    return s[8:12] if len(s) >= 12 else ''


def _live_poll_last_bar_index(ContextInfo):
    try:
        div_type = getattr(ContextInfo, 'dividend_type', 'none') or 'none'
        now_s = datetime.now().strftime('%Y%m%d%H%M%S')
        price_dict = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=[STOCK_CODE], period=BAR_PERIOD,
            end_time=now_s, count=8, dividend_type=div_train_compat(div_type),
            fill_data=True, subscribe=True,
        )
        df = price_dict.get(STOCK_CODE)
        if df is None or len(df) < 1:
            return None
        ix = df.index[-1]
        if hasattr(ix, 'strftime'):
            return ix.strftime('%Y%m%d%H%M%S')
        return str(ix)[:14] if len(str(ix)) >= 14 else str(ix)
    except Exception:
        return None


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


def _live_initial_cash_budget():
    '''实盘：与下单一致的初始资金预算（不含半档拆分）。'''
    if ACCOUNT_MODE.upper() == 'MONEY':
        return 0.999 * float(ACCOUNT_MONEY)
    return 0.999 * float(ACCOUNT_MONEY) * min(abs(float(ACCOUNT_RATIO)), 1.0)


def _live_max_strategy_shares_for_budget(price):
    '''初始预算按当前价最多可买股数（整百），策略记录股数不应超过此值。'''
    p = float(price)
    if p <= 0:
        return 0
    return int(_live_initial_cash_budget() / p / 100.0) * 100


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


def _do_xgb_position_orders(ContextInfo, signal_to_execute, is_backtest, bar_ts_for_price):
    '''仅下单，不含训练。is_backtest=True 时用 bar_ts 收盘价；实盘用五档/最新价。'''
    ymd = _order_calendar_ymd(is_backtest, bar_ts_for_price)
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    elif BROKER_FORBIDS_FILE_IO:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    else:
        position_dict = gvar.strategy_position
    hold_vol = _hold_volume_for_stock(position_dict)

    if is_backtest:
        price_dict = ContextInfo.get_market_data_ex(
            fields=['open', 'close'], stock_code=[STOCK_CODE], period=BAR_PERIOD,
            end_time=bar_ts_for_price, count=1,
            dividend_type=ContextInfo.dividend_type if hasattr(ContextInfo, 'dividend_type') else 'back',
            fill_data=True, subscribe=True
        )
        price = float(price_dict[STOCK_CODE]['close'].iloc[0])
    else:
        price_dict = ContextInfo.get_full_tick([STOCK_CODE])
        price = float(price_dict[STOCK_CODE]['lastPrice'])

    if hold_vol > 0 and signal_to_execute == 0:
        if gvar.xgb_sell_done_ymd == ymd:
            log_info('本交易日已执行过卖出委托，跳过（每日最多卖一次）')
            return
        sell_vol = hold_vol
        if not is_backtest:
            if gvar.live_strategy_shares <= 0:
                log_info('信号=空仓 实盘跳过卖出：无策略记录股数(避免卖掉手工仓位)')
                sell_vol = 0
            else:
                sell_vol = int(min(hold_vol, gvar.live_strategy_shares) / 100) * 100
                if sell_vol < 100:
                    log_info('信号=空仓 实盘跳过卖出：策略记录=%d 与可卖取整不足100股' % gvar.live_strategy_shares)
                    sell_vol = 0
                else:
                    log_info('信号=空仓 实盘仅卖策略记录: 委托=%d (可卖=%d 记录=%d)' % (sell_vol, hold_vol, gvar.live_strategy_shares))
        if sell_vol >= 100:
            if is_backtest:
                pr_t, ord_px = PRTYPE_OPPOSITEBEST, -1
            else:
                pr_t, ord_px = _live_passorder_prtype_price(ContextInfo, False)
            ref_note = price
            if not is_backtest and pr_t == PRTYPE_FIXED and ord_px > 0:
                ref_note = ord_px
            msg = '信号=空仓 卖出 [%s] %d 份，参考价: %.3f (prtype=%s 委托价=%s)' % (
                STOCK_CODE, sell_vol, ref_note, pr_t, ord_px if ord_px > 0 else '对手价')
            log_info(msg)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                      pr_t, ord_px, sell_vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
            gvar.xgb_sell_done_ymd = ymd
            if not is_backtest:
                gvar.live_strategy_shares = max(0, gvar.live_strategy_shares - sell_vol)
                save_live_strategy_shares_persist_60m()
                ttime.sleep(2)

    elif signal_to_execute == 1:
        if is_backtest:
            if hold_vol > 0:
                log_info('回测：持仓=%d 信号=做多，不加仓（仅空仓时全仓买）' % hold_vol)
            else:
                account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
                cash = 0.999 * account.m_dAvailable
                volume = int(cash / price / 100) * 100
                if volume >= 100:
                    msg = '信号=做多 买入 [%s] %d 份，价格: %.3f' % (STOCK_CODE, volume, price)
                    log_info(msg)
                    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                              PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
                else:
                    log_info('资金不足，无法买入 (需至少 100 份)')
        else:
            # 实盘：买到「策略仓」预算上限；柜台可有手工仓，仍允许补买策略仓（卖出只减 live_strategy_shares）
            cap = _live_max_strategy_shares_for_budget(price)
            cur_rec = int(getattr(gvar, 'live_strategy_shares', 0) or 0)
            if cap < 100:
                log_info('实盘：初始资金预算按当前价不足一手，跳过买入')
                return
            if cur_rec >= cap:
                log_info(
                    '实盘：策略记录已达初始资金上限（记录=%d股 ≥ 预算上限=%d股@%.3f），跳过买入'
                    % (cur_rec, cap, price)
                )
                return
            room = cap - cur_rec
            if room < 100:
                log_info('实盘：距策略预算上限不足一手（记录=%d 上限=%d），跳过买入' % (cur_rec, cap))
                return
            if hold_vol > cur_rec:
                log_info(
                    '实盘：柜台持仓=%d 策略记录=%d（多出的多为手工仓），信号做多仍买入策略仓至预算上限'
                    % (hold_vol, cur_rec)
                )
            cash_budget = _live_initial_cash_budget()
            volume = int(cash_budget / price / 100.0) * 100
            try:
                acct = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
                av = float(getattr(acct, 'm_dAvailable', 0) or 0)
                max_v = int(0.999 * av / price / 100.0) * 100
                if volume > max_v:
                    log_info('实盘一次性买入 计划=%d股，可用资金不足下调为=%d股' % (volume, max_v))
                    volume = max_v
            except Exception:
                pass
            room100 = int(room / 100) * 100
            if volume > room100:
                log_info('实盘：计划 %d 股超过剩余策略额度 %d 股（上限=%d 已记录=%d），按额度买入' % (volume, room100, cap, cur_rec))
                volume = room100
            if cap >= 100 and volume > cap:
                log_info(
                    '实盘：计划 %d 股超过初始资金对应上限 %d 股@%.3f，按上限买入'
                    % (volume, cap, price)
                )
                volume = int(cap / 100) * 100
            if volume >= 100:
                pr_t, ord_px = _live_passorder_prtype_price(ContextInfo, True)
                ref_note = ord_px if (pr_t == PRTYPE_FIXED and ord_px > 0) else price
                msg = '信号=做多 实盘一次性买入 [%s] %d 份，参考价: %.3f (prtype=%s 委托价=%s)' % (
                    STOCK_CODE, volume, ref_note, pr_t, ord_px if ord_px > 0 else '对手价')
                log_info(msg)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                          pr_t, ord_px, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
                gvar.live_strategy_shares = cur_rec + volume
                save_live_strategy_shares_persist_60m()
            else:
                log_info('资金不足，一次性买入无法成交 (需至少 100 份)')
    else:
        log_info('持仓=%d, 信号=%s，无需操作' % (hold_vol, signal_to_execute))


def _live_train_schedule_for_completed_bar(ContextInfo, completed_bar):
    '''对已走完的一根 K 训练、写入待执行预约（并记下已处理，避免索引滞后重复训练）。'''
    if not completed_bar or not HAS_XGB:
        return
    pred_next, _, p_up = train_and_predict(ContextInfo, completed_bar)
    sig = pred_next if pred_next is not None else 0
    gvar.signal_for_today = sig
    gvar.live_last_trained_completed_bar = completed_bar
    hhmm_done = _bar_ts_end_hhmm(completed_bar)
    if hhmm_done == LAST_DAILY_60M_BAR_END_HHMM:
        gvar.live_exec_at = None
        gvar.live_exec_signal = 0
        gvar.live_exec_from_bar = completed_bar
        gvar.live_exec_fired_id = None
        log_info(
            '实盘：K[%s] 日末最后一根(15:00)仅训练，不预约执行（无次日9:32），下一根信号=%d P(涨)=%.3f'
            % (completed_bar, sig, p_up if pred_next is not None else -1.0)
        )
        save_live_strategy_shares_persist_60m()
        return
    exec_at = _live_wall_exec_datetime_for_completed_bar(completed_bar)
    if exec_at is None:
        return
    gvar.live_exec_at = exec_at
    gvar.live_exec_signal = sig
    gvar.live_exec_from_bar = completed_bar
    gvar.live_exec_fired_id = None
    log_info(
        '实盘：K[%s] 已走完 下一根信号=%d P(涨)=%.3f 预约下单时刻=%s'
        % (completed_bar, sig, p_up if pred_next is not None else -1.0, exec_at.strftime('%Y-%m-%d %H:%M:%S'))
    )
    save_live_strategy_shares_persist_60m()


def _live_try_catchup_stale_completed_bar(ContextInfo, latest):
    '''
    最后一根 K 的索引长时间不变（常见于隔夜后仍为昨日 15:00，直到今日 10:30 第一根 60m 收线）时，
    只要当前时间已过该根对应的预约执行时点，即按该根补做训练与预约。
    '''
    if not latest or not HAS_XGB:
        return
    if latest == getattr(gvar, 'live_last_trained_completed_bar', None):
        return
    exec_at = _live_wall_exec_datetime_for_completed_bar(latest)
    if exec_at is None:
        return
    if datetime.now() < exec_at:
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
    fid = '%s|%s' % (gvar.live_exec_from_bar, gvar.live_exec_at.strftime('%Y%m%d%H%M'))
    if gvar.live_exec_fired_id == fid:
        return
    gvar.live_exec_fired_id = fid
    log_info(
        '实盘：执行信号=%d 预约时点=%s 当前=%s (来自K结束=%s)'
        % (
            gvar.live_exec_signal,
            gvar.live_exec_at.strftime('%Y-%m-%d %H:%M:%S'),
            now.strftime('%Y-%m-%d %H:%M:%S'),
            gvar.live_exec_from_bar,
        )
    )
    _do_xgb_position_orders(ContextInfo, gvar.live_exec_signal, False, None)


def on_timer_xgb_60m_live(ContextInfo):
    if gvar.is_backtest:
        return
    _live_poll_bar_train_schedule(ContextInfo)
    _live_execute_pending_orders(ContextInfo)


def bar_end_time_str(ContextInfo):
    '''当前 bar 结束时刻字符串，供 get_market_data_ex 的 end_time 使用。'''
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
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
    gvar.skip_signal_exec_next_bar = False

    if gvar.is_backtest:
        log_info('XGBoost159949 60m V2 — 回测模式（主图请选 60 分钟；日末最后一根K只训练不执行）')
        gvar.quick_trade = 0
    else:
        log_info(
            'XGBoost159949 60m V2 — 实盘模式（执行时点 10:32/13:02/14:02；日末15:00收线仅训练不预约次日9:32；定时顺延+%d分钟）'
            % LIVE_EXEC_DELAY_AFTER_DETECT_MIN
        )
        gvar.quick_trade = 1
        if not HAS_XGB:
            log_info('错误: 未安装 xgboost，策略无法运行')
            return
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)
        restore_live_strategy_shares_on_init_60m()
        rt = '1990-01-01 09:30:00'
        ContextInfo.run_time('on_timer_xgb_60m_live', '10nSecond', rt)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', rt)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', rt)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    bar_ts = bar_end_time_str(ContextInfo)
    log_info(f'------------ {bar_ts} ------------')
    execute_xgboost_trade(ContextInfo)


def build_features(df):
    '''根据 OHLCV 构建特征，每行对应一根 K（本策略为 60m）。'''
    if df is None or len(df) < LOOKBACK:
        return None
    df = df.copy()
    close = df['close'].astype(float)
    if 'volume' in df.columns:
        vol = df['volume'].astype(float).replace(0, np.nan)
    else:
        vol = pd.Series(1.0, index=df.index)

    ret1 = close.pct_change(1)
    ret3 = close.pct_change(3)
    ret5 = close.pct_change(5)
    ret10 = close.pct_change(10)
    ret20 = close.pct_change(LOOKBACK)
    vol_10 = close.pct_change().rolling(10).std()
    vol_5 = close.pct_change().rolling(5).std()
    vol_ratio = vol_5 / (vol_10.replace(0, np.nan) + 1e-8)
    if vol is not None and vol.notna().any():
        vol_ma5 = vol.rolling(5).mean().replace(0, np.nan)
        volume_ratio = vol / vol_ma5
    else:
        volume_ratio = pd.Series(1.0, index=df.index)

    features = pd.DataFrame(index=df.index)
    features['ret1'] = ret1
    features['ret3'] = ret3
    features['ret5'] = ret5
    features['ret10'] = ret10
    features['ret20'] = ret20
    features['vol_10'] = vol_10
    features['vol_ratio'] = vol_ratio
    features['volume_ratio'] = volume_ratio
    features = features.dropna(how='all', axis=1).fillna(0)
    return features


def get_labels(close_series, threshold=RETURN_THRESHOLD):
    '''下一根 K 收益率，大于 threshold 为 1，否则 0。'''
    fwd = close_series.shift(-1) / close_series - 1
    return (fwd > threshold).astype(int)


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

    features = build_features(df)
    if features is None or len(features) < TRAIN_MIN_BARS:
        return None, None, None
    close = df['close'].astype(float)
    labels = get_labels(close, RETURN_THRESHOLD)
    common_idx = features.index.intersection(labels.index)
    features_all = features.loc[common_idx]
    labels = labels.loc[common_idx]
    valid = labels.notna()
    features_train = features_all.loc[valid]
    labels_train = labels[valid].astype(int)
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
    '''回测专用：本根按上一根收盘信号下单，再训练更新 signal_for_today。实盘走 on_timer_xgb_60m_live。
    V2：日末最后一根（15:00 收线）仅训练；其预测不在下一根 K 上执行（与实盘不预约次日9:32一致）。
    其余时点：先执行再训练；执行时点对应 10:32 / 13:02 / 14:02（由上一根收线预约，与原版一致）。
    '''
    if not gvar.is_backtest:
        return
    bar_ts = bar_end_time_str(ContextInfo)
    if not bar_ts or not HAS_XGB:
        return

    signal_to_execute = gvar.signal_for_today
    if signal_to_execute is None:
        signal_to_execute = 0

    hhmm_bar = _bar_ts_end_hhmm(bar_ts)
    skip_exec = False
    if getattr(gvar, 'skip_signal_exec_next_bar', False):
        gvar.skip_signal_exec_next_bar = False
        skip_exec = True
        log_info('回测：跳过本根信号执行（预测来自上一交易日最后一根K，V2 规定不交易）')
    elif hhmm_bar == LAST_DAILY_60M_BAR_END_HHMM:
        skip_exec = True
        log_info('回测：K[%s] 为当日最后一根(15:00收线)，仅训练不执行本根上的信号' % bar_ts)

    if not skip_exec:
        _do_xgb_position_orders(ContextInfo, signal_to_execute, True, bar_ts)

    pred_next, _, p_up = train_and_predict(ContextInfo, bar_ts)
    gvar.signal_for_today = pred_next if pred_next is not None else 0
    if hhmm_bar == LAST_DAILY_60M_BAR_END_HHMM and pred_next is not None:
        gvar.skip_signal_exec_next_bar = True
    if pred_next is not None:
        if hhmm_bar == LAST_DAILY_60M_BAR_END_HHMM:
            log_info(f'收盘 K[{bar_ts}] 预测(不执行): {gvar.signal_for_today}, P(涨)={p_up:.3f}')
        else:
            log_info(f'下一根K预测信号: {gvar.signal_for_today}, P(涨)={p_up:.3f}')


def is_trading_time():
    now_time = datetime.now().time()
    if (time(9, 30) <= now_time < time(11, 30)) or (time(13, 0) <= now_time < time(15, 0)):
        return True
    return False


def log_info(message):
    print(message)
    if (not gvar.is_backtest) and (not BROKER_FORBIDS_FILE_IO) and (gvar.tradelog_file is not None):
        try:
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write(f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] {message}\n')
        except Exception as e:
            print(f'写日志失败: {e}')


def init_strategy_files():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        log_info('券商禁止文件IO，持仓从柜台获取')
        return
    gvar.strategy_folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    os.makedirs(gvar.strategy_folder, exist_ok=True)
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
    except Exception as e:
        print(f'保存持仓失败: {e}')


def verify_and_update_position():
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        gvar.strategy_position = {}
        for p in position_list:
            code = p.m_strInstrumentID + '.' + p.m_strExchangeID
            if code == STOCK_CODE and p.m_nVolume > 0:
                gvar.strategy_position[code] = {'volume': p.m_nVolume}
        return
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    pos_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: p.m_nVolume for p in position_list}
    for code in list(gvar.strategy_position.keys()):
        if code not in pos_dict or pos_dict[code] < gvar.strategy_position[code].get('volume', 0):
            gvar.strategy_position[code]['volume'] = pos_dict.get(code, 0)
    if STOCK_CODE in pos_dict and pos_dict[STOCK_CODE] > 0 and STOCK_CODE not in gvar.strategy_position:
        gvar.strategy_position[STOCK_CODE] = {'volume': pos_dict[STOCK_CODE]}
    save_strategy_position()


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
            pr_t, ord_px = _live_passorder_prtype_price(ContextInfo, False)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, pr_t, ord_px, abs(remaining_volume), STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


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
    log_info(f'成交: {code} {direction} {dealInfo.m_nVolume} @ {dealInfo.m_dPrice}')
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    if direction == 'BUY':
        gvar.strategy_position[code]['volume'] += dealInfo.m_nVolume
    else:
        gvar.strategy_position[code]['volume'] -= dealInfo.m_nVolume
    if gvar.strategy_position[code]['volume'] <= 0:
        del gvar.strategy_position[code]
    save_strategy_position()
