# -*- coding: utf-8 -*-
'''
策略：XGBoost 159949 创业板ETF 自动买卖（回测+实盘一体）
标的：159949.SZ，初始资金10万，账号162011872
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
# 策略资金：10万元
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1
# 交易时间
STRATEGY_TRADETIME = '09:45:00'
ORDER_TIMEOUT = 10
STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'
BROKER_FORBIDS_FILE_IO = True
STRATEGY_NAME = 'XGBoost159949策略'

# 标的
STOCK_CODE = '159949.SZ'

# XGBoost 策略参数
LOOKBACK = 20          # 特征回溯天数
TRAIN_MIN_BARS = 80    # 最少多少根K线后才开始训练并交易
RETURN_THRESHOLD = 0.0 # 下一日收益率超过此值标为1（看涨），否则0
# 做多：P(下一日标为「涨」) >= 该阈值。日频模型概率刻度常偏低，0.45 仍偏严；需要更多信号可设 0.2~0.25（信号多、噪声也大）
LONG_SIGNAL_MIN_PROBA = 0.25
XGB_PARAMS = {
    'max_depth': 4,
    'n_estimators': 80,
    'learning_rate': 0.08,
    'subsample': 0.8,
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
gvar.signal_for_today = None   # 当日执行信号：1=买入/持有，0=卖出/空仓
gvar.last_trade_date = None   # 上次交易日期，避免同一天重复下单

# 下单参数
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


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test

    if gvar.is_backtest:
        log_info('XGBoost策略-回测模式')
        gvar.quick_trade = 0
    else:
        log_info('XGBoost策略-实盘模式')
        gvar.quick_trade = 1
        if not HAS_XGB:
            log_info('错误: 未安装 xgboost，策略无法运行')
            return
        init_strategy_files()
        load_strategy_position()
        verify_and_update_position()
        handle_history_orders(ContextInfo)

        if datetime.now().strftime('%H:%M:%S') <= STRATEGY_TRADETIME:
            stg_run_time = gvar.stg_start_dt.strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME
            log_info(f'策略将在 [{stg_run_time}] 执行交易')
        else:
            if datetime.now().strftime('%H:%M:%S') < '15:00:00':
                stg_run_time = (datetime.now() + timedelta(seconds=3)).strftime('%Y-%m-%d %H:%M:%S')
                log_info('策略立即执行一次交易...')
            else:
                stg_run_time = (gvar.stg_start_dt + timedelta(days=1)).strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME
                log_info(f'今日已收盘，策略将在 [{stg_run_time}] 执行')

        ContextInfo.run_time('execute_xgboost_trade', '1nDay', stg_run_time)
        ContextInfo.run_time('handle_pending_orders', '10nSecond', stg_run_time)
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', stg_run_time)


def handlebar(ContextInfo):
    if not gvar.is_backtest:
        return
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    log_info(f'------------ {today} ------------')
    execute_xgboost_trade(ContextInfo)


def get_previous_nth_trading_date(ContextInfo, date_str, n=1):
    if n < 1:
        return date_str
    date_list = ContextInfo.get_market_data_ex(
        fields=['close'], stock_code=['000300.SH'], period='1d',
        end_time=date_str, count=n + 1, dividend_type='none'
    )['000300.SH'].index.tolist()
    if not date_list:
        return date_str
    if date_str == date_list[-1]:
        return date_list[0]
    return date_list[1]


def build_features(df):
    '''根据 OHLCV DataFrame 构建特征，每行对应一个交易日。'''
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
    '''下一日收益率，大于 threshold 为 1，否则 0。'''
    fwd = close_series.shift(-1) / close_series - 1
    return (fwd > threshold).astype(int)


def train_and_predict(ContextInfo, end_date, for_next_day_signal=True):
    '''
    取 end_date 及之前的行情，构建特征、训练 XGBoost，并预测下一日涨跌。
    for_next_day_signal: True 表示预测的是「下一日」的信号，用于当日收盘后算次日信号。
    返回 (pred, model, p_up)；失败时 (None, None, None)。p_up 为 P(下一日标为涨)。
    '''
    if not HAS_XGB:
        return None, None, None
    # 多取一些用于特征和训练
    count = max(TRAIN_MIN_BARS + LOOKBACK + 5, 150)
    price_dict = ContextInfo.get_market_data_ex(
        fields=['open', 'high', 'low', 'close', 'volume'],
        stock_code=[STOCK_CODE], period='1d', end_time=end_date,
        count=count, dividend_type='back', fill_data=False, subscribe=False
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
    # 对齐：每一行特征对应的是「当日」的 label 是「下一日」的涨跌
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
        # 缓解「跌/平」样本远多于「涨」时模型一味预测 0
        spw = (neg_count / max(pos_count, 1)) if pos_count > 0 else 1.0
        spw = float(min(max(spw, 1.0), 20.0))
        params = dict(XGB_PARAMS)
        params['scale_pos_weight'] = spw
        model = xgb.XGBClassifier(**params)
        model.fit(features_train, labels_train, verbose=False)
        # 必须用「当日 end_date」的特征预测下一日；过滤 valid 时丢掉了最后一行（无 label），iloc[-1] 曾错取成前一日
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
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d') if gvar.is_backtest else datetime.now().strftime('%Y%m%d')
    if not HAS_XGB:
        return

    # 1) 获取当前持仓
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    elif BROKER_FORBIDS_FILE_IO:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    else:
        position_dict = gvar.strategy_position
    hold_vol = position_dict.get(STOCK_CODE, {}).get('volume', 0) or 0

    # 2) 回测：先执行「上一天给出的今日信号」；实盘：用「昨日收盘后算出的今日信号」
    if gvar.is_backtest:
        signal_to_execute = gvar.signal_for_today
    else:
        # 实盘：若今日尚未计算过信号，用昨日数据算今日信号
        if gvar.last_trade_date != today:
            prev_date = get_previous_nth_trading_date(ContextInfo, today, 1)
            pred, _, _ = train_and_predict(ContextInfo, prev_date, for_next_day_signal=True)
            gvar.signal_for_today = pred if pred is not None else 0
            gvar.last_trade_date = today
        signal_to_execute = gvar.signal_for_today

    if signal_to_execute is None:
        signal_to_execute = 0

    # 3) 执行交易：signal 1 -> 需要持仓；0 -> 空仓
    if gvar.is_backtest:
        price_dict = ContextInfo.get_market_data_ex(
            fields=['open', 'close'], stock_code=[STOCK_CODE], period='1d',
            end_time=today, count=1, dividend_type=ContextInfo.dividend_type if hasattr(ContextInfo, 'dividend_type') else 'back',
            fill_data=True, subscribe=True
        )
        price = float(price_dict[STOCK_CODE]['close'].iloc[0])
    else:
        price_dict = ContextInfo.get_full_tick([STOCK_CODE])
        price = float(price_dict[STOCK_CODE]['lastPrice'])

    # 卖出：有持仓且信号为0
    if hold_vol > 0 and signal_to_execute == 0:
        msg = f'信号=空仓 卖出 [{STOCK_CODE}] {hold_vol} 份，价格: {price:.3f}'
        log_info(msg)
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                  PRTYPE_OPPOSITEBEST, -1, hold_vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        if not gvar.is_backtest:
            ttime.sleep(2)

    # 买入：无持仓且信号为1
    elif hold_vol == 0 and signal_to_execute == 1:
        if gvar.is_backtest:
            account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
            cash = 0.999 * account.m_dAvailable
        else:
            if ACCOUNT_MODE.upper() == 'MONEY':
                cash = 0.999 * ACCOUNT_MONEY
            else:
                account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
                cash = 0.999 * account.m_dBalance * min(abs(ACCOUNT_RATIO), 1.0)
        volume = int(cash / price / 100) * 100
        if volume >= 100:
            msg = f'信号=做多 买入 [{STOCK_CODE}] {volume} 份，价格: {price:.3f}'
            log_info(msg)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                      PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            log_info(f'资金不足，无法买入 (需至少 100 份)')
    else:
        log_info(f'持仓={hold_vol}, 信号={signal_to_execute}，无需操作')

    # 4) 回测：用「当日」收盘前数据训练，得到「下一日」信号，供下一根K线执行
    if gvar.is_backtest:
        pred_next, _, p_up = train_and_predict(ContextInfo, today, for_next_day_signal=True)
        gvar.signal_for_today = pred_next if pred_next is not None else 0
        if pred_next is not None:
            log_info(f'下一日预测信号: {gvar.signal_for_today}, P(涨)={p_up:.3f}')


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
        except Exception as e:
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
            passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        elif remaining_volume <= -100:
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE, PRTYPE_OPPOSITEBEST, -1, abs(remaining_volume), STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)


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
