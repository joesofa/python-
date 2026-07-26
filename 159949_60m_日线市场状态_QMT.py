# -*- coding: utf-8 -*-
"""
159949.SZ 日线市场状态 + 60 分钟执行策略（QMT 回测/实盘一体）

职责划分：
1. 日线模块只计算市场状态：UP_TREND、DOWN_TREND、RANGE、TRANSITION。
   状态必须连续 STATE_CONFIRM_DAYS 个交易日一致才会切换。
2. 60 分钟模块只负责入场、出场及 ATR 跟踪止损。日线仅决定是否允许新开多，
   DOWN_TREND 作为风险开关要求平仓。

QMT 使用：
  - 新建 Python 策略，周期选 60 分钟，标的选 159949.SZ。
  - 回测初始资金设为 ACCOUNT_MONEY（默认 100000）。
  - 回测时使用当前 60m K 收盘价限价撮合；实盘使用对手价。

本地历史验证（不依赖 QMT）：
  .\\Quantstrategy\\Scripts\\python.exe 159949_60m_日线市场状态_QMT.py \
      --intraday-csv 15994960m.csv --daily-csv 159949.csv

本地回测严格使用上一交易日确认后的日线状态，避免日线未来函数。
"""
from __future__ import print_function

import argparse
import json
from datetime import datetime, timedelta

import numpy as np
import pandas as pd


# ==================== QMT 与资金参数 ====================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1.0
STRATEGY_NAME = '159949日线状态60m'

SYMBOL = '159949.SZ'
CODE_LIST = [SYMBOL]
BAR_PERIOD = '60m'
POSITION_CASH_PCT = 0.99
FEE_RATE = 0.00025
ORDER_TIMEOUT = 60

OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11


# ==================== 日线市场状态参数 ====================
DAILY_EMA_FAST = 20
DAILY_EMA_SLOW = 60
DAILY_ADX_PERIOD = 14
DAILY_ADX_TREND_MIN = 22.0
DAILY_ADX_RANGE_MAX = 18.0
DAILY_ATR_PERIOD = 14
DAILY_BB_PERIOD = 20
DAILY_BB_STD = 2.0
DAILY_BB_WIDTH_RANGE_MAX = 0.055
STATE_CONFIRM_DAYS = 2


# ==================== 60 分钟执行参数 ====================
INTRA_EMA_FAST = 20
INTRA_EMA_SLOW = 60
INTRA_ATR_PERIOD = 14
INTRA_BREAKOUT_BARS = 20
INTRA_BREAKOUT_EPS = 0.001
INTRA_ATR_STOP_MULT = 2.5


class GlobalVariable(object):
    pass


gvar = GlobalVariable()
gvar.is_backtest = True
gvar.last_bar_time = None
gvar.last_state = None
gvar.last_state_date = None
gvar.trail_high = None
gvar.data_warned = False
gvar.quick_trade = 0
gvar.canceling_order_id_list = []


def _sort_time_asc(df):
    """QMT 有时按时间倒序返回行情；指标计算始终使用正序。"""
    if df is None or len(df) < 2:
        return df
    try:
        if df.index[0] > df.index[-1]:
            return df.iloc[::-1].copy()
    except Exception:
        pass
    return df.copy()


def _pick_stock_df(data, symbol=SYMBOL):
    if not data:
        return None
    if symbol in data:
        return data[symbol]
    target = str(symbol).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    for key, value in data.items():
        norm = str(key).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if norm == target:
            return value
    return None


def _wilder_ema(series, period):
    """Wilder 平滑，供 ATR / DMI / ADX 使用。"""
    return series.ewm(alpha=1.0 / float(period), adjust=False, min_periods=period).mean()


def add_atr_and_adx(df, atr_period, adx_period, prefix=''):
    """添加 ATR、+DI、-DI、ADX；输入必须含 high/low/close。"""
    out = df.copy()
    high = out['high'].astype(float)
    low = out['low'].astype(float)
    close = out['close'].astype(float)
    prev_close = close.shift(1)

    tr = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1).max(axis=1)
    atr = _wilder_ema(tr, atr_period)

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=out.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=out.index)
    plus_di = 100.0 * _wilder_ema(plus_dm, adx_period) / atr.replace(0, np.nan)
    minus_di = 100.0 * _wilder_ema(minus_dm, adx_period) / atr.replace(0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    adx = _wilder_ema(dx, adx_period)

    out[prefix + 'atr'] = atr
    out[prefix + 'plus_di'] = plus_di
    out[prefix + 'minus_di'] = minus_di
    out[prefix + 'adx'] = adx
    return out


def classify_raw_state(row):
    """只依据当日收盘后的日线指标产生原始状态，不做确认。"""
    values = ('ema_fast', 'ema_slow', 'adx', 'plus_di', 'minus_di', 'bb_width')
    if any(pd.isna(row[x]) for x in values):
        return 'TRANSITION'

    close = float(row['close'])
    ema_fast = float(row['ema_fast'])
    ema_slow = float(row['ema_slow'])
    adx = float(row['adx'])
    plus_di = float(row['plus_di'])
    minus_di = float(row['minus_di'])
    bb_width = float(row['bb_width'])

    if close > ema_fast > ema_slow and adx >= DAILY_ADX_TREND_MIN and plus_di > minus_di:
        return 'UP_TREND'
    if close < ema_fast < ema_slow and adx >= DAILY_ADX_TREND_MIN and minus_di > plus_di:
        return 'DOWN_TREND'
    if adx <= DAILY_ADX_RANGE_MAX or bb_width <= DAILY_BB_WIDTH_RANGE_MAX:
        return 'RANGE'
    return 'TRANSITION'


def add_confirmed_state(daily_df):
    """为日线添加指标、raw_state 与连续确认后的 confirmed_state。"""
    out = _sort_time_asc(daily_df)
    for name in ('open', 'high', 'low', 'close'):
        out[name] = pd.to_numeric(out[name], errors='coerce')
    out = out.dropna(subset=['open', 'high', 'low', 'close']).copy()
    out['ema_fast'] = out['close'].ewm(span=DAILY_EMA_FAST, adjust=False, min_periods=DAILY_EMA_FAST).mean()
    out['ema_slow'] = out['close'].ewm(span=DAILY_EMA_SLOW, adjust=False, min_periods=DAILY_EMA_SLOW).mean()
    out = add_atr_and_adx(out, DAILY_ATR_PERIOD, DAILY_ADX_PERIOD)
    out['bb_mid'] = out['close'].rolling(DAILY_BB_PERIOD, min_periods=DAILY_BB_PERIOD).mean()
    bb_std = out['close'].rolling(DAILY_BB_PERIOD, min_periods=DAILY_BB_PERIOD).std(ddof=0)
    out['bb_upper'] = out['bb_mid'] + DAILY_BB_STD * bb_std
    out['bb_lower'] = out['bb_mid'] - DAILY_BB_STD * bb_std
    out['bb_width'] = (out['bb_upper'] - out['bb_lower']) / out['bb_mid'].replace(0, np.nan)
    out['raw_state'] = out.apply(classify_raw_state, axis=1)

    confirmed = []
    last_state = 'TRANSITION'
    prev_raw = None
    run_length = 0
    for raw_state in out['raw_state']:
        if raw_state == prev_raw:
            run_length += 1
        else:
            prev_raw = raw_state
            run_length = 1
        if run_length >= STATE_CONFIRM_DAYS:
            last_state = raw_state
        confirmed.append(last_state)
    out['confirmed_state'] = confirmed
    return out


def _add_60m_indicators(df):
    out = _sort_time_asc(df)
    for name in ('open', 'high', 'low', 'close'):
        out[name] = pd.to_numeric(out[name], errors='coerce')
    out = out.dropna(subset=['open', 'high', 'low', 'close']).copy()
    out['ema_fast_60m'] = out['close'].ewm(span=INTRA_EMA_FAST, adjust=False, min_periods=INTRA_EMA_FAST).mean()
    out['ema_slow_60m'] = out['close'].ewm(span=INTRA_EMA_SLOW, adjust=False, min_periods=INTRA_EMA_SLOW).mean()
    out = add_atr_and_adx(out, INTRA_ATR_PERIOD, INTRA_ATR_PERIOD, prefix='intra_')
    out['breakout_high_prev'] = out['high'].rolling(INTRA_BREAKOUT_BARS, min_periods=INTRA_BREAKOUT_BARS).max().shift(1)
    return out


def state_allows_new_long(state):
    return state == 'UP_TREND'


def state_forces_flat(state):
    return state == 'DOWN_TREND'


def get_60m_signals(row, market_state, trail_high):
    """60 分钟层的独立信号。日线状态只作为开仓许可和风险开关。"""
    values = ('ema_fast_60m', 'ema_slow_60m', 'intra_atr', 'breakout_high_prev')
    if any(pd.isna(row[x]) for x in values):
        return False, False, None, '指标预热中'

    close = float(row['close'])
    low = float(row['low'])
    high = float(row['high'])
    atr = float(row['intra_atr'])
    high_water = max(float(trail_high or high), high)
    stop_price = high_water - INTRA_ATR_STOP_MULT * atr

    entry = (
        state_allows_new_long(market_state)
        and close > float(row['ema_fast_60m']) > float(row['ema_slow_60m'])
        and close >= float(row['breakout_high_prev']) * (1.0 - INTRA_BREAKOUT_EPS)
    )
    exit_by_60m = low <= stop_price or close < float(row['ema_slow_60m'])
    exit_signal = state_forces_flat(market_state) or exit_by_60m
    if state_forces_flat(market_state):
        reason = '日线DOWN_TREND风险开关'
    elif low <= stop_price:
        reason = '60m ATR止损 %.4f' % stop_price
    elif close < float(row['ema_slow_60m']):
        reason = '60m收盘跌破慢EMA'
    else:
        reason = '60m突破开仓'
    return entry, exit_signal, high_water, reason


def _bar_end_time_str(ContextInfo):
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _fetch_ohlcv(ContextInfo, end_time_str, period, count):
    try:
        data = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close', 'volume', 'amount'],
            stock_code=CODE_LIST,
            period=period,
            end_time=end_time_str,
            count=count,
            dividend_type=getattr(ContextInfo, 'dividend_type', 'none') or 'none',
            fill_data=True,
            subscribe=True,
        )
        df = _pick_stock_df(data)
        return _sort_time_asc(df)
    except Exception as exc:
        log_info('取 %s 行情失败: %s' % (period, exc))
        return None


def _last_completed_daily_state(ContextInfo, end_time_str):
    """当日 60m K 永远使用前一日状态，避免当天日线未收盘信息进入信号。"""
    daily = _fetch_ohlcv(ContextInfo, end_time_str, '1d', 220)
    if daily is None or len(daily) < DAILY_EMA_SLOW + DAILY_ADX_PERIOD + 10:
        return None, None
    states = add_confirmed_state(daily)
    current_date = pd.Timestamp(end_time_str).normalize()
    states = states[pd.to_datetime(states.index).normalize() < current_date]
    if len(states) == 0:
        return None, None
    return str(states['confirmed_state'].iloc[-1]), pd.Timestamp(states.index[-1]).strftime('%Y-%m-%d')


def _position_info():
    """返回（总持仓，可卖持仓）。总持仓用于判断是否已开仓，可卖量用于实际卖出。"""
    try:
        positions = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        for pos in positions or []:
            exchange = str(getattr(pos, 'm_strExchangeID', '')).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
            code = '%s.%s' % (getattr(pos, 'm_strInstrumentID', ''), exchange)
            if code.upper() == SYMBOL.upper():
                total = int(getattr(pos, 'm_nVolume', 0) or 0)
                sellable = int(getattr(pos, 'm_nCanUseVolume', total) or 0)
                return total, sellable
    except Exception:
        pass
    return 0, 0


def _passorder_price(ref_price):
    if gvar.is_backtest and ref_price is not None:
        price = round(float(ref_price), 3)
        if price > 0:
            return PRTYPE_FIXED, price
    return PRTYPE_OPPOSITEBEST, -1


def _buy_all(ContextInfo, price):
    try:
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        if gvar.is_backtest:
            cash = float(getattr(account, 'm_dAvailable', 0) or 0) * POSITION_CASH_PCT
        elif ACCOUNT_MODE.upper() == 'MONEY':
            cash = float(ACCOUNT_MONEY) * POSITION_CASH_PCT
        else:
            cash = float(getattr(account, 'm_dBalance', 0) or 0) * min(abs(ACCOUNT_RATIO), 1.0) * POSITION_CASH_PCT
        volume = int(cash / float(price) / 100) * 100
        if volume < 100:
            log_info('开仓跳过：资金不足 100 股，cash=%.2f' % cash)
            return
        prtype, order_price = _passorder_price(price)
        user_order_id = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, prtype, order_price,
                  volume, STRATEGY_NAME, gvar.quick_trade, user_order_id, ContextInfo)
        log_info('买入 %d 股 @ %.4f' % (volume, float(price)))
    except Exception as exc:
        log_info('买入失败: %s' % exc)


def _sell_all(ContextInfo, volume, price, reason):
    volume = int(volume / 100) * 100
    if volume < 100:
        return
    try:
        prtype, order_price = _passorder_price(price)
        user_order_id = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, SYMBOL, prtype, order_price,
                  volume, STRATEGY_NAME, gvar.quick_trade, user_order_id, ContextInfo)
        log_info('卖出 %d 股 @ %.4f，%s' % (volume, float(price), reason))
    except Exception as exc:
        log_info('卖出失败: %s' % exc)


def _run_strategy(ContextInfo):
    end_time_str = _bar_end_time_str(ContextInfo)
    if not end_time_str or end_time_str == gvar.last_bar_time:
        return
    gvar.last_bar_time = end_time_str

    need = max(INTRA_EMA_SLOW, INTRA_BREAKOUT_BARS) + INTRA_ATR_PERIOD + 20
    intraday = _fetch_ohlcv(ContextInfo, end_time_str, BAR_PERIOD, max(need, 180))
    if intraday is None or len(intraday) < need:
        if not gvar.data_warned:
            gvar.data_warned = True
            log_info('60m 数据不足：need=%d，got=%d' % (need, len(intraday) if intraday is not None else 0))
        return
    market_state, state_date = _last_completed_daily_state(ContextInfo, end_time_str)
    if market_state is None:
        log_info('日线状态数据不足，跳过本根 60m K')
        return

    row = _add_60m_indicators(intraday).iloc[-1]
    price = float(row['close'])
    position, sellable = _position_info()
    entry, exit_signal, next_high, reason = get_60m_signals(row, market_state, gvar.trail_high)

    if market_state != gvar.last_state or state_date != gvar.last_state_date:
        log_info('日线状态 %s（确认日 %s），新开仓=%s' % (market_state, state_date, state_allows_new_long(market_state)))
        gvar.last_state = market_state
        gvar.last_state_date = state_date

    if position > 0:
        gvar.trail_high = next_high
        if exit_signal:
            if sellable >= 100:
                _sell_all(ContextInfo, sellable, price, reason)
                gvar.trail_high = None
            else:
                log_info('平仓信号已出现但当前无可卖份额：%s' % reason)
        return

    gvar.trail_high = None
    if entry:
        _buy_all(ContextInfo, price)
        gvar.trail_high = float(row['high'])


# QMT 回测入口：回测周期必须设置为 60m。
def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.is_backtest = bool(getattr(ContextInfo, 'do_back_test', False))
    gvar.quick_trade = 0 if gvar.is_backtest else 1
    gvar.last_bar_time = None
    gvar.trail_high = None
    if gvar.is_backtest:
        log_info('[%s] QMT回测：60m执行，前一交易日日线状态过滤，初始资金请设为 %d' % (STRATEGY_NAME, ACCOUNT_MONEY))
        try:
            download_history_data(SYMBOL, '1d', '20150101', '')
            download_history_data(SYMBOL, BAR_PERIOD, '20150101', '')
        except Exception as exc:
            log_info('下载历史行情提示: %s' % exc)
    else:
        log_info('[%s] 实盘：60m K 收盘后检查一次' % STRATEGY_NAME)
        ContextInfo.run_time('on_timer_market_state_60m', '10nSecond', '1990-01-01 09:30:00')


def handlebar(ContextInfo):
    if gvar.is_backtest:
        _run_strategy(ContextInfo)


def on_timer_market_state_60m(ContextInfo):
    if not gvar.is_backtest:
        _run_strategy(ContextInfo)


def log_info(message):
    print(message)


# ==================== 本地 CSV 回测 ====================
def _read_csv(path, time_column):
    df = pd.read_csv(path)
    if time_column not in df.columns:
        raise ValueError('%s 缺少 %s 列' % (path, time_column))
    df[time_column] = pd.to_datetime(df[time_column].astype(str), errors='coerce')
    df = df.dropna(subset=[time_column]).set_index(time_column).sort_index()
    return df


def _daily_from_intraday(intraday):
    grouped = intraday.groupby(intraday.index.normalize())
    return pd.DataFrame({
        'open': grouped['open'].first(),
        'high': grouped['high'].max(),
        'low': grouped['low'].min(),
        'close': grouped['close'].last(),
    }).sort_index()


def _merge_daily_data(provided_daily, derived_daily):
    """优先使用单独日线 CSV；其缺失日期从 60m 聚合补齐。"""
    if provided_daily is None:
        return derived_daily
    cols = ['open', 'high', 'low', 'close']
    provided = provided_daily[cols].copy()
    return pd.concat([provided, derived_daily[~derived_daily.index.isin(provided.index)]], axis=0).sort_index()


def _attach_previous_daily_state(intraday, daily_state):
    """日期 t 的 60m K 映射到日期 t 的 previous_state，即 t-1 日确认状态。"""
    previous_state = daily_state['confirmed_state'].shift(1)
    out = intraday.copy()
    out['trade_date'] = out.index.normalize()
    out['market_state'] = out['trade_date'].map(previous_state)
    return out.drop(columns=['trade_date'])


def _performance_summary(equity, trades):
    series = pd.Series(equity, dtype=float)
    peak = series.cummax()
    drawdown = series / peak - 1.0
    total_return = series.iloc[-1] / series.iloc[0] - 1.0
    daily_eq = series.groupby(pd.Index([x.normalize() for x in series.index])).last()
    daily_ret = daily_eq.pct_change().dropna()
    sharpe = 0.0 if len(daily_ret) < 2 or daily_ret.std() == 0 else float(daily_ret.mean() / daily_ret.std() * np.sqrt(252))
    return {
        'initial_equity': round(float(series.iloc[0]), 2),
        'final_equity': round(float(series.iloc[-1]), 2),
        'total_return': round(float(total_return), 6),
        'max_drawdown': round(float(drawdown.min()), 6),
        'sharpe_daily': round(sharpe, 4),
        'trade_actions': len(trades),
        'completed_trades': int(sum(1 for x in trades if x['side'] == 'SELL')),
    }


def run_csv_backtest(intraday_csv, daily_csv=None, initial_cash=ACCOUNT_MONEY, output_json=None):
    intraday = _read_csv(intraday_csv, 'time')
    required = {'open', 'high', 'low', 'close'}
    if not required.issubset(intraday.columns):
        raise ValueError('60m CSV 必须包含 open/high/low/close 列')
    intraday = intraday[list(required)].copy()
    derived_daily = _daily_from_intraday(intraday)
    provided_daily = _read_csv(daily_csv, 'date') if daily_csv else None
    daily = _merge_daily_data(provided_daily, derived_daily)
    daily_state = add_confirmed_state(daily)
    bars = _attach_previous_daily_state(_add_60m_indicators(intraday), daily_state)

    cash = float(initial_cash)
    position = 0
    bought_today = 0
    previous_date = None
    trail_high = None
    equity = []
    equity_time = []
    trades = []

    for timestamp, row in bars.iterrows():
        date_key = timestamp.normalize()
        if date_key != previous_date:
            bought_today = 0
            previous_date = date_key
        price = float(row['close'])
        state = row['market_state'] if pd.notna(row['market_state']) else 'TRANSITION'
        entry, exit_signal, next_high, reason = get_60m_signals(row, state, trail_high)

        # A 股 ETF T+1：当日买入份额当天不可卖；先处理卖出，再判断开仓。
        sellable = position - bought_today
        if position > 0:
            trail_high = next_high
            if exit_signal and sellable >= 100:
                volume = int(sellable / 100) * 100
                proceeds = volume * price * (1.0 - FEE_RATE)
                cash += proceeds
                position -= volume
                trades.append({'time': str(timestamp), 'side': 'SELL', 'price': round(price, 4),
                               'volume': volume, 'state': state, 'reason': reason})
                if position == 0:
                    trail_high = None

        if position == 0 and entry:
            volume = int(cash / (price * (1.0 + FEE_RATE)) / 100) * 100
            if volume >= 100:
                cost = volume * price * (1.0 + FEE_RATE)
                cash -= cost
                position += volume
                bought_today += volume
                trail_high = float(row['high'])
                trades.append({'time': str(timestamp), 'side': 'BUY', 'price': round(price, 4),
                               'volume': volume, 'state': state, 'reason': '60m突破开仓'})
        equity_time.append(timestamp)
        equity.append(cash + position * price)

    result = _performance_summary(pd.Series(equity, index=equity_time), trades)
    result['parameters'] = {
        'daily_ema_fast': DAILY_EMA_FAST, 'daily_ema_slow': DAILY_EMA_SLOW,
        'daily_adx_trend_min': DAILY_ADX_TREND_MIN, 'state_confirm_days': STATE_CONFIRM_DAYS,
        'intra_breakout_bars': INTRA_BREAKOUT_BARS, 'intra_atr_stop_mult': INTRA_ATR_STOP_MULT,
    }
    result['state_counts'] = {str(k): int(v) for k, v in daily_state['confirmed_state'].value_counts().items()}
    result['trades'] = trades
    if output_json:
        with open(output_json, 'w', encoding='utf-8') as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
    return result


def _main():
    parser = argparse.ArgumentParser(description='159949 日线状态过滤 + 60m 本地回测')
    parser.add_argument('--intraday-csv', default='15994960m.csv', help='60m CSV，必须有 time/open/high/low/close')
    parser.add_argument('--daily-csv', default='159949.csv', help='日线 CSV，必须有 date/open/high/low/close；留空则由 60m 聚合')
    parser.add_argument('--cash', type=float, default=ACCOUNT_MONEY)
    parser.add_argument('--out-json', default='159949_market_state_60m_backtest.json')
    args = parser.parse_args()
    result = run_csv_backtest(args.intraday_csv, args.daily_csv or None, args.cash, args.out_json or None)
    print(json.dumps({k: v for k, v in result.items() if k != 'trades'}, ensure_ascii=False, indent=2))
    print('明细已写入: %s' % args.out_json)


if __name__ == '__main__':
    _main()
