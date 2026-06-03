#encoding:gbk
'''
超级趋势策略 — 60分钟K线版（由 超级趋势策略_588200.py 另存）
交易标的：588200.SH（科创芯片ETF）
逻辑与日线版相同：CROSS(C,LSX) 买入；连续 N 根 K 收盘<LSX 卖出（参数名仍叫 SELL_CONFIRM_DAYS，在 60m 下表示「根数」）

回测：请在 QMT 中选择 60 分钟 K 线，由 handlebar 每根收盘执行一次。
实盘：handlebar 不交易；on_timer 每 10 秒检查，新 60m K 收盘后执行（按返回数据最后一根去重）。
手续费万一等设置同日线版。
'''
import time
import numpy as np

# =========== 参数配置 ===========
STOCK_CODE = '588200.SH'
ACCOUNT_ID = '162011872'
INIT_CAPITAL = 200000
COMMISSION = 1.0
STRATEGY_NAME = '超级趋势588200_60m'
BAR_PERIOD = '60m'
ATR_PERIOD = 13
# 60m 下为「连续 N 根 60 分钟 K」收盘<LSX 才卖；1=当根下穿即卖
SELL_CONFIRM_DAYS = 2

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14


class _G(object):
    last_bar_key = None


gvar = _G()


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    if hasattr(ContextInfo, 'set_universe'):
        ContextInfo.set_universe([STOCK_CODE])
    if hasattr(ContextInfo, 'capital'):
        ContextInfo.capital = INIT_CAPITAL
    is_bt = getattr(ContextInfo, 'do_back_test', False)
    log_info(
        '超级趋势60m已初始化 | 标的:%s | 资金:%s | 确认%d根K | 周期:%s'
        % (STOCK_CODE, INIT_CAPITAL, SELL_CONFIRM_DAYS, BAR_PERIOD)
    )
    gvar.last_bar_key = None
    if is_bt:
        try:
            download_history_data(STOCK_CODE, '1d', '20150101', '')
            download_history_data(STOCK_CODE, BAR_PERIOD, '20150101', '')
        except Exception as e:
            log_info('download_history_data: %s' % e)
    else:
        ContextInfo.run_time('on_timer_st_60m', '10nSecond', '1990-01-01 09:30:00')


def handlebar(ContextInfo):
    if not getattr(ContextInfo, 'do_back_test', False):
        return
    run_super_trend(ContextInfo)


def on_timer_st_60m(ContextInfo):
    if getattr(ContextInfo, 'do_back_test', False):
        return
    run_super_trend(ContextInfo)


def _end_time_str(ContextInfo, is_backtest):
    if is_backtest:
        try:
            barpos = getattr(ContextInfo, 'barpos', -1)
            timetag = ContextInfo.get_bar_timetag(barpos)
            return timetag_to_datetime(timetag, '%Y%m%d%H%M%S') if timetag else ''
        except Exception:
            return ''
    try:
        barpos = getattr(ContextInfo, 'barpos', -1)
        if barpos >= 0:
            timetag = ContextInfo.get_bar_timetag(barpos)
            s = timetag_to_datetime(timetag, '%Y%m%d%H%M%S') if timetag else ''
            if s:
                return s
    except Exception:
        pass
    return time.strftime('%Y%m%d%H%M%S', time.localtime())


def _bar_key_from_df(df):
    if df is None or len(df) < 1:
        return None
    try:
        return str(df.index[-1])
    except Exception:
        return None


def run_super_trend(ContextInfo):
    is_backtest = getattr(ContextInfo, 'do_back_test', False)
    end_ts = _end_time_str(ContextInfo, is_backtest)
    if not end_ts:
        return

    count = max(ATR_PERIOD * 2 + SELL_CONFIRM_DAYS + 5, 200)
    try:
        price_dict = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close'],
            stock_code=[STOCK_CODE],
            period=BAR_PERIOD,
            end_time=end_ts,
            count=count,
            dividend_type='back' if is_backtest else 'none',
            fill_data=False,
            subscribe=not is_backtest,
        )
    except Exception as e:
        log_info('获取行情失败: %s' % e)
        return

    df = price_dict.get(STOCK_CODE)
    if df is None or len(df) < ATR_PERIOD + SELL_CONFIRM_DAYS + 2:
        return

    try:
        if df.index[0] > df.index[-1]:
            df = df.iloc[::-1].copy()
    except Exception:
        pass

    bar_key = _bar_key_from_df(df)
    if bar_key is not None and bar_key == gvar.last_bar_key:
        return
    gvar.last_bar_key = bar_key

    high = np.array(df['high'].values, dtype=float)
    low = np.array(df['low'].values, dtype=float)
    close = np.array(df['close'].values, dtype=float)

    ref_c = np.roll(close, 1)
    ref_c[0] = close[0]
    tr1 = np.maximum(high - low, np.maximum(np.abs(ref_c - high), np.abs(ref_c - low)))

    atr = _ma(tr1, ATR_PERIOD)

    ref_atr = np.roll(atr, 1)
    ref_atr[0] = atr[0]
    var1 = ref_c - ref_atr

    lsx = _hhv(var1, ATR_PERIOD)

    c_curr = float(close[-1])
    c_prev = float(close[-2])
    lsx_curr = float(lsx[-1])
    lsx_prev = float(lsx[-2])
    if np.isnan(lsx_curr) or np.isnan(lsx_prev):
        return

    buy_signal = c_prev < lsx_prev and c_curr >= lsx_curr

    if SELL_CONFIRM_DAYS <= 1:
        sell_signal = c_prev > lsx_prev and c_curr <= lsx_curr
    else:
        ok = True
        for i in range(1, SELL_CONFIRM_DAYS + 1):
            if close[-i] >= lsx[-i] or np.isnan(lsx[-i]):
                ok = False
                break
        sell_signal = ok

    position_list = get_trade_detail_data(ACCOUNT_ID, 'stock', 'POSITION')
    hold_vol = 0
    for p in position_list:
        code = p.m_strInstrumentID + '.' + p.m_strExchangeID
        if code == STOCK_CODE:
            hold_vol = p.m_nCanUseVolume
            break

    if buy_signal and hold_vol == 0:
        if is_backtest:
            account = get_trade_detail_data(ACCOUNT_ID, 'stock', 'ACCOUNT')
            cash = account[0].m_dAvailable * 0.999 if account else INIT_CAPITAL * 0.999
            price = c_curr
        else:
            account = get_trade_detail_data(ACCOUNT_ID, 'stock', 'ACCOUNT')
            avail = account[0].m_dAvailable if account else 0
            cash = min(avail, INIT_CAPITAL) * 0.999
            tick = ContextInfo.get_full_tick([STOCK_CODE])
            tick_data = tick.get(STOCK_CODE, {}) if tick else {}
            price = tick_data.get('lastPrice', c_curr) if tick_data else c_curr

        if cash > 100:
            vol = int((cash * (1 - COMMISSION / 10000)) / price / 100) * 100
            if vol >= 100:
                log_info('60m买入 | 价:%.3f 量:%d LSX:%.3f end=%s' % (price, vol, lsx_curr, end_ts))
                passorder(
                    OPTYPE_BUY,
                    ORDER_TYPE_VOLUME,
                    ACCOUNT_ID,
                    STOCK_CODE,
                    PRTYPE_OPPOSITEBEST,
                    -1,
                    vol,
                    STRATEGY_NAME,
                    1 if not is_backtest else 0,
                    '',
                    ContextInfo,
                )

    elif sell_signal and hold_vol > 0:
        if is_backtest:
            price = c_curr
        else:
            tick = ContextInfo.get_full_tick([STOCK_CODE])
            tick_data = tick.get(STOCK_CODE, {}) if tick else {}
            price = tick_data.get('lastPrice', c_curr) if tick_data else c_curr
        log_info('60m卖出 | 价:%.3f 量:%d LSX:%.3f end=%s' % (price, hold_vol, lsx_curr, end_ts))
        passorder(
            OPTYPE_SELL,
            ORDER_TYPE_VOLUME,
            ACCOUNT_ID,
            STOCK_CODE,
            PRTYPE_OPPOSITEBEST,
            -1,
            hold_vol,
            STRATEGY_NAME,
            1 if not is_backtest else 0,
            '',
            ContextInfo,
        )


def _ma(arr, n):
    ret = np.full_like(arr, np.nan)
    for i in range(n - 1, len(arr)):
        ret[i] = np.mean(arr[i - n + 1 : i + 1])
    return ret


def _hhv(arr, n):
    ret = np.full_like(arr, np.nan)
    for i in range(n - 1, len(arr)):
        ret[i] = np.max(arr[i - n + 1 : i + 1])
    return ret


def log_info(msg):
    print('[%s] %s' % (time.strftime('%m-%d %H:%M:%S', time.localtime()), msg))
