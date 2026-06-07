#encoding:gbk
"""
优化版：XGBoost 159949 创业板ETF 60分钟策略（回测+实盘一体）

相对原版的主要改动：
1. 修复标签泄漏：最后一根没有未来收益的K线不再参与训练。
2. 只用最近窗口训练，降低全历史重训带来的性能压力与风格漂移。
3. 增加趋势、波动、K线形态、量能特征，不只看简单收益率。
4. 多空阈值分离：开仓更谨慎，平仓更果断，减少来回打脸。
5. 加入基础趋势过滤，避免明显弱势区间频繁抄底。
"""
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
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1
ORDER_TIMEOUT = 10
STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = 'XGBoost159949策略60m优化版'

BAR_PERIOD = '60m'
STOCK_CODE = '159949.SZ'

# 模型相关
LOOKBACK = 60
TRAIN_MIN_BARS = 120
TRAIN_WINDOW_BARS = 500
RETURN_THRESHOLD = 0.0
LONG_SIGNAL_MIN_PROBA = 0.56
EXIT_SIGNAL_MAX_PROBA = 0.42
TREND_FILTER_ENABLED = True

XGB_PARAMS = {
    'max_depth': 4,
    'n_estimators': 120,
    'learning_rate': 0.05,
    'subsample': 0.85,
    'colsample_bytree': 0.85,
    'min_child_weight': 4,
    'reg_lambda': 1.5,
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
gvar.signal_for_today = None
gvar.last_executed_bar = None
gvar.live_strategy_shares = 0
gvar.live_data_last_index = None
gvar.live_exec_at = None
gvar.live_exec_signal = 0
gvar.live_exec_fired_id = None
gvar.live_exec_from_bar = None
gvar.xgb_sell_done_ymd = None
gvar.last_prediction_proba = None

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


def _load_persisted_live_state_60m():
    p = _live_strategy_state_path()
    if not os.path.isfile(p):
        return None, None
    try:
        with open(p, 'r', encoding='utf-8') as f:
            d = json.load(f)
        v = int(d.get('live_strategy_shares', 0) or 0)
        shares = max(0, int(v / 100) * 100)
        sy = d.get('sell_done_ymd')
        sy = str(sy) if sy else None
        if sy and len(sy) != 8:
            sy = None
        return shares, sy
    except Exception:
        return None, None


def save_live_strategy_shares_persist_60m():
    if gvar.is_backtest:
        return
    try:
        p = _live_strategy_state_path()
        dn = os.path.dirname(p)
        if dn:
            os.makedirs(dn, exist_ok=True)
        payload = {
            'live_strategy_shares': int(gvar.live_strategy_shares),
            'sell_done_ymd': gvar.xgb_sell_done_ymd,
        }
        with open(p, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)
    except Exception as e:
        print('save_live_strategy_shares_persist_60m: %s' % e)


def restore_live_strategy_shares_on_init_60m():
    if gvar.is_backtest:
        return
    saved_shares, sell_ymd = _load_persisted_live_state_60m()
    gvar.xgb_sell_done_ymd = sell_ymd
    pos = _counter_position_shares_60m()
    if pos <= 0:
        gvar.live_strategy_shares = 0
        save_live_strategy_shares_persist_60m()
        return
    if saved_shares is not None:
        gvar.live_strategy_shares = min(saved_shares, pos)
    else:
        gvar.live_strategy_shares = pos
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


def _live_wall_exec_datetime_after_bar_close(completed_bar_ts):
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
    if is_backtest and bar_ts_for_price:
        dt = _parse_bar_ts_to_datetime(bar_ts_for_price)
        if dt is not None:
            return dt.strftime('%Y%m%d')
    return datetime.now().strftime('%Y%m%d')


def _hold_volume_for_stock(position_dict):
    target = STOCK_CODE.upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
    for k, v in (position_dict or {}).items():
        if not v:
            continue
        kn = str(k).upper().replace('XSHE', 'SZ').replace('XSHG', 'SH')
        if kn == target:
            return int(v.get('volume', 0) or 0)
    return 0


def _live_initial_cash_budget():
    if ACCOUNT_MODE.upper() == 'MONEY':
        return 0.999 * float(ACCOUNT_MONEY)
    return 0.999 * float(ACCOUNT_MONEY) * min(abs(float(ACCOUNT_RATIO)), 1.0)


def _live_max_strategy_shares_for_budget(price):
    p = float(price)
    if p <= 0:
        return 0
    return int(_live_initial_cash_budget() / p / 100.0) * 100


def _do_xgb_position_orders(ContextInfo, signal_to_execute, is_backtest, bar_ts_for_price):
    ymd = _order_calendar_ymd(is_backtest, bar_ts_for_price)
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO:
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
            log_info('本交易日已执行过卖出委托，跳过。')
            return
        sell_vol = hold_vol
        if not is_backtest:
            if gvar.live_strategy_shares <= 0:
                log_info('空仓信号但无策略记录股数，跳过卖出，避免误卖手工仓。')
                sell_vol = 0
            else:
                sell_vol = int(min(hold_vol, gvar.live_strategy_shares) / 100) * 100
        if sell_vol >= 100:
            log_info('信号=空仓 卖出 [%s] %d 份，价格 %.3f' % (STOCK_CODE, sell_vol, price))
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                      PRTYPE_OPPOSITEBEST, -1, sell_vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
            gvar.xgb_sell_done_ymd = ymd
            if not is_backtest:
                gvar.live_strategy_shares = max(0, gvar.live_strategy_shares - sell_vol)
                save_live_strategy_shares_persist_60m()
                ttime.sleep(2)

    elif signal_to_execute == 1:
        if is_backtest:
            if hold_vol > 0:
                log_info('回测持仓中，做多信号不加仓。')
            else:
                account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
                cash = 0.999 * account.m_dAvailable
                volume = int(cash / price / 100) * 100
                if volume >= 100:
                    log_info('信号=做多 买入 [%s] %d 份，价格 %.3f' % (STOCK_CODE, volume, price))
                    uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                    passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                              PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            cap = _live_max_strategy_shares_for_budget(price)
            cur_rec = int(getattr(gvar, 'live_strategy_shares', 0) or 0)
            if cap < 100 or cur_rec >= 100 or hold_vol > 0:
                return
            cash_budget = _live_initial_cash_budget()
            volume = int(cash_budget / price / 100.0) * 100
            try:
                acct = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
                av = float(getattr(acct, 'm_dAvailable', 0) or 0)
                max_v = int(0.999 * av / price / 100.0) * 100
                volume = min(volume, max_v, cap)
            except Exception:
                volume = min(volume, cap)
            if volume >= 100:
                log_info('信号=做多 实盘一次性买入 [%s] %d 份，价格 %.3f' % (STOCK_CODE, volume, price))
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                          PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
                gvar.live_strategy_shares = cur_rec + volume
                save_live_strategy_shares_persist_60m()
    else:
        log_info('持仓=%d, 信号=%s，无需操作' % (hold_vol, signal_to_execute))


def bar_end_time_str(ContextInfo):
    try:
        timetag = ContextInfo.get_bar_timetag(ContextInfo.barpos)
        return timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
    except Exception:
        return None


def _safe_div(a, b):
    return a / (b.replace(0, np.nan) + 1e-8)


def build_features(df):
    if df is None or len(df) < LOOKBACK:
        return None
    x = df.copy()
    for col in ('open', 'high', 'low', 'close', 'volume'):
        if col not in x.columns:
            if col == 'volume':
                x[col] = 1.0
            else:
                return None

    open_ = x['open'].astype(float)
    high = x['high'].astype(float)
    low = x['low'].astype(float)
    close = x['close'].astype(float)
    volume = x['volume'].astype(float).replace(0, np.nan)
    ret = close.pct_change()
    rng = (high - low).replace(0, np.nan)

    ma5 = close.rolling(5).mean()
    ma10 = close.rolling(10).mean()
    ma20 = close.rolling(20).mean()
    ma30 = close.rolling(30).mean()
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    macd_signal = macd.ewm(span=9, adjust=False).mean()

    feat = pd.DataFrame(index=x.index)
    feat['ret1'] = close.pct_change(1)
    feat['ret2'] = close.pct_change(2)
    feat['ret3'] = close.pct_change(3)
    feat['ret5'] = close.pct_change(5)
    feat['ret8'] = close.pct_change(8)
    feat['ret13'] = close.pct_change(13)
    feat['ret21'] = close.pct_change(21)
    feat['bias5'] = _safe_div(close - ma5, ma5)
    feat['bias10'] = _safe_div(close - ma10, ma10)
    feat['bias20'] = _safe_div(close - ma20, ma20)
    feat['bias30'] = _safe_div(close - ma30, ma30)
    feat['ma5_ma20'] = _safe_div(ma5 - ma20, ma20)
    feat['ma10_ma30'] = _safe_div(ma10 - ma30, ma30)
    feat['vol5'] = ret.rolling(5).std()
    feat['vol10'] = ret.rolling(10).std()
    feat['vol20'] = ret.rolling(20).std()
    feat['vol_ratio'] = _safe_div(feat['vol5'], feat['vol20'])
    feat['body_pct'] = _safe_div(close - open_, open_)
    feat['range_pct'] = _safe_div(high - low, close)
    feat['upper_shadow'] = _safe_div(high - np.maximum(open_, close), rng)
    feat['lower_shadow'] = _safe_div(np.minimum(open_, close) - low, rng)
    feat['close_to_high'] = _safe_div(high - close, rng)
    feat['close_to_low'] = _safe_div(close - low, rng)
    feat['breakout20'] = _safe_div(close - high.rolling(20).max().shift(1), close)
    feat['breakdown20'] = _safe_div(close - low.rolling(20).min().shift(1), close)
    feat['volume_ratio5'] = _safe_div(volume, volume.rolling(5).mean())
    feat['volume_ratio20'] = _safe_div(volume, volume.rolling(20).mean())
    feat['macd'] = macd
    feat['macd_signal'] = macd_signal
    feat['macd_hist'] = macd - macd_signal
    feat['trend_strength'] = close.rolling(10).mean().pct_change(5)
    feat['rsi_like'] = 100.0 - 100.0 / (1.0 + (_safe_div(ret.clip(lower=0).rolling(14).mean(), (-ret.clip(upper=0)).rolling(14).mean())))
    feat = feat.replace([np.inf, -np.inf], np.nan).dropna(how='all', axis=1).fillna(0.0)
    return feat


def get_labels(close_series, threshold=RETURN_THRESHOLD):
    fwd = close_series.shift(-1) / close_series - 1.0
    labels = pd.Series(np.where(fwd.notna(), (fwd > threshold).astype(int), np.nan), index=close_series.index)
    return labels


def _apply_signal_filters(df, p_up):
    last_close = float(df['close'].iloc[-1])
    ma20 = float(df['close'].rolling(20).mean().iloc[-1]) if len(df) >= 20 else np.nan
    ma30 = float(df['close'].rolling(30).mean().iloc[-1]) if len(df) >= 30 else np.nan

    trend_ok = True
    if TREND_FILTER_ENABLED and np.isfinite(ma20) and np.isfinite(ma30):
        trend_ok = (last_close >= ma20) and (ma20 >= ma30 * 0.997)

    if p_up >= LONG_SIGNAL_MIN_PROBA and trend_ok:
        return 1
    if p_up <= EXIT_SIGNAL_MAX_PROBA:
        return 0

    if getattr(gvar, 'signal_for_today', None) is not None:
        return int(gvar.signal_for_today)
    return 0


def train_and_predict(ContextInfo, end_bar_str):
    if not HAS_XGB or not end_bar_str:
        return None, None, None

    count = max(TRAIN_WINDOW_BARS, LOOKBACK + TRAIN_MIN_BARS + 50)
    price_dict = ContextInfo.get_market_data_ex(
        fields=['open', 'high', 'low', 'close', 'volume'],
        stock_code=[STOCK_CODE], period=BAR_PERIOD, end_time=end_bar_str,
        count=count, dividend_type='back', fill_data=False, subscribe=False
    )
    df = price_dict.get(STOCK_CODE)
    if df is None or len(df) < LOOKBACK + TRAIN_MIN_BARS + 10:
        return None, None, None

    df = df.copy()
    if hasattr(df.index, 'tolist'):
        df.index = [str(x) for x in df.index]
    if len(df) > TRAIN_WINDOW_BARS:
        df = df.iloc[-TRAIN_WINDOW_BARS:].copy()

    features = build_features(df)
    if features is None or len(features) < TRAIN_MIN_BARS:
        return None, None, None

    close = df['close'].astype(float)
    labels = get_labels(close, RETURN_THRESHOLD)
    common_idx = features.index.intersection(labels.index)
    features_all = features.loc[common_idx]
    labels_all = labels.loc[common_idx]

    # 最后一行没有未来标签，只用于预测，不参与训练
    train_mask = labels_all.notna()
    features_train = features_all.loc[train_mask]
    labels_train = labels_all.loc[train_mask].astype(int)

    if len(features_train) < TRAIN_MIN_BARS:
        return None, None, None
    if labels_train.nunique() < 2:
        p_up = float(labels_train.iloc[-1]) if len(labels_train) else 0.5
        pred = _apply_signal_filters(df, p_up)
        return pred, None, p_up

    try:
        pos_count = int((labels_train == 1).sum())
        neg_count = int((labels_train == 0).sum())
        spw = (neg_count / max(pos_count, 1)) if pos_count > 0 else 1.0
        spw = float(min(max(spw, 0.5), 10.0))
        params = dict(XGB_PARAMS)
        params['scale_pos_weight'] = spw

        model = xgb.XGBClassifier(**params)
        model.fit(features_train.iloc[:-1], labels_train.iloc[:-1], verbose=False)

        last_feat = features_all.iloc[-1:].values
        prob = model.predict_proba(last_feat)[0]
        cls_list = list(model.classes_)
        p_up = float(prob[cls_list.index(1)]) if 1 in cls_list else float(prob[-1])
        pred = _apply_signal_filters(df, p_up)
        return int(pred), model, p_up
    except Exception as e:
        log_info(f'XGBoost 训练/预测异常: {e}')
        return None, None, None


def _live_poll_bar_train_schedule(ContextInfo):
    if not HAS_XGB:
        return
    latest = _live_poll_last_bar_index(ContextInfo)
    if not latest:
        return
    old = gvar.live_data_last_index
    if old is None:
        gvar.live_data_last_index = latest
        return
    if latest == old:
        return
    completed_bar = old
    gvar.live_data_last_index = latest
    pred_next, model, p_up = train_and_predict(ContextInfo, completed_bar)
    sig = pred_next if pred_next is not None else 0
    gvar.model = model
    gvar.signal_for_today = sig
    gvar.last_prediction_proba = p_up
    exec_at = _live_wall_exec_datetime_after_bar_close(completed_bar)
    if exec_at is None:
        return
    gvar.live_exec_at = exec_at
    gvar.live_exec_signal = sig
    gvar.live_exec_from_bar = completed_bar
    gvar.live_exec_fired_id = None
    log_info(
        '实盘：K[%s] 训练完成，下一根信号=%d, P(up)=%.3f, 预约下单=%s'
        % (completed_bar, sig, p_up if p_up is not None else -1.0, exec_at.strftime('%Y-%m-%d %H:%M:%S'))
    )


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
        '实盘：到达预约时点 %s 执行信号=%d (来自K结束=%s, P(up)=%.3f)'
        % (
            gvar.live_exec_at.strftime('%H:%M:%S'),
            gvar.live_exec_signal,
            gvar.live_exec_from_bar,
            gvar.last_prediction_proba if gvar.last_prediction_proba is not None else -1.0,
        )
    )
    _do_xgb_position_orders(ContextInfo, gvar.live_exec_signal, False, None)


def on_timer_xgb_60m_live(ContextInfo):
    if gvar.is_backtest:
        return
    _live_poll_bar_train_schedule(ContextInfo)
    _live_execute_pending_orders(ContextInfo)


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
    gvar.xgb_sell_done_ymd = None
    gvar.last_prediction_proba = None

    if gvar.is_backtest:
        log_info('XGBoost159949 60m 优化版：回测模式。')
        gvar.quick_trade = 0
    else:
        log_info('XGBoost159949 60m 优化版：实盘模式。')
        gvar.quick_trade = 1
        if not HAS_XGB:
            log_info('错误：未安装 xgboost，策略无法运行。')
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
    execute_xgboost_trade(ContextInfo)


def execute_xgboost_trade(ContextInfo):
    if not gvar.is_backtest:
        return
    bar_ts = bar_end_time_str(ContextInfo)
    if not bar_ts or not HAS_XGB:
        return

    signal_to_execute = gvar.signal_for_today
    if signal_to_execute is None:
        signal_to_execute = 0
    _do_xgb_position_orders(ContextInfo, signal_to_execute, True, bar_ts)

    pred_next, model, p_up = train_and_predict(ContextInfo, bar_ts)
    gvar.model = model
    gvar.signal_for_today = pred_next if pred_next is not None else 0
    gvar.last_prediction_proba = p_up
    if pred_next is not None:
        log_info('下一根预测信号=%d, P(up)=%.3f' % (gvar.signal_for_today, p_up if p_up is not None else -1.0))


def is_trading_time():
    now_time = datetime.now().time()
    return (time(9, 30) <= now_time < time(11, 30)) or (time(13, 0) <= now_time < time(15, 0))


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
        log_info('券商禁止文件IO，持仓从柜台获取。')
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
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                      PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        elif remaining_volume <= -100:
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                      PRTYPE_OPPOSITEBEST, -1, abs(remaining_volume), STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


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
