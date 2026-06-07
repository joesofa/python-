# -*- coding: utf-8 -*-
'''
策略：XGBoost 159949 创业板ETF（日线）+ 回测绩效与基准曲线
在 XGBoost159949策略.py 基础上增加：区间净值记录、收益/年化/回撤/波动/夏普、
与沪深300ETF(510300)对比及净值曲线图（回测结束后写出）。
回测请在 QMT 中将起止日期包含下方 BT_RANGE；图表需 matplotlib。
绩效文件目录见日志「[回测绩效] 输出目录」；可设 BT_REPORT_OUTPUT_ROOT 或 BT_MANUAL_LAST_DAY。
标的：159949.SZ；基准：510300.SH
'''
import os
import json
import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    HAS_MPL = True
except Exception:
    HAS_MPL = False

try:
    import xgboost as xgb
    HAS_XGB = True
except Exception as e:
    HAS_XGB = False
    print(f'未安装 xgboost，请运行: pip install xgboost，错误: {e}')

# =========== 回测统计区间（与 QMT 回测起止对齐或为其子集）==========
BT_RANGE_START = '20250101'
BT_RANGE_END = '20251231'
# 绩效文件输出根目录：None 则自动多路径尝试（策略同目录 / 用户文档 / 系统 TEMP）
BT_REPORT_OUTPUT_ROOT = r'D:\迅投QMT实盘交易端_一创证券版\python'
# 若回测结束日早于 BT_RANGE_END，可填 QMT 回测最后一天 YYYYMMDD，否则留空靠「最后一根K」判断
BT_MANUAL_LAST_DAY = ''
# 基准：沪深300ETF
BENCHMARK_CODE = '510300.SH'
BENCHMARK_NAME = '沪深300ETF(510300)'

# =========== 参数设置 ==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
ACCOUNT_MODE = 'MONEY'
ACCOUNT_MONEY = 100000
ACCOUNT_RATIO = 1
STRATEGY_TRADETIME = '09:45:00'
ORDER_TIMEOUT = 10
STRATEGY_PATH = r'D:\迅投QMT实盘交易端_一创证券版\python'
BROKER_FORBIDS_FILE_IO = True
# 委托备注首段勿含下划线，否则 deal_callback 按 remark 解析会错位
STRATEGY_NAME = 'XGBoost159949BT绩效'

STOCK_CODE = '159949.SZ'

LOOKBACK = 20
TRAIN_MIN_BARS = 80
RETURN_THRESHOLD = 0.0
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

TRADING_DAYS_PER_YEAR = 252
RISK_FREE_DAILY = 0.0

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
gvar.last_trade_date = None

gvar.bt_dates = []
gvar.bt_equity = []
gvar.bt_bench = []
gvar.bt_report_done = False
gvar.bt_last_trading_day_in_range = None  # 区间内最后一根交易日（用于触发汇总）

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


def _backtest_report_dir():
    if BT_REPORT_OUTPUT_ROOT and str(BT_REPORT_OUTPUT_ROOT).strip():
        base = os.path.abspath(os.path.expanduser(str(BT_REPORT_OUTPUT_ROOT).strip()))
        try:
            os.makedirs(base, exist_ok=True)
        except Exception:
            pass
    else:
        candidates = []
        try:
            here = os.path.dirname(os.path.abspath(__file__))
            candidates.append(os.path.join(here, 'qmt_bt_reports'))
        except Exception:
            pass
        sd = os.environ.get('USERPROFILE') or os.environ.get('HOME')
        if sd:
            candidates.append(os.path.join(sd, 'Documents', 'qmt_bt_reports'))
        candidates.append(os.path.join(os.environ.get('TEMP', os.getcwd()), 'qmt_bt_reports'))
        if os.path.isdir(STRATEGY_PATH):
            candidates.append(os.path.join(STRATEGY_PATH, STRATEGY_NAME + '_reports'))
        candidates.append(os.path.join(os.getcwd(), 'qmt_bt_reports'))
        base = None
        for c in candidates:
            if not c:
                continue
            try:
                os.makedirs(c, exist_ok=True)
                test = os.path.join(c, '.write_test')
                with open(test, 'w', encoding='utf-8') as f:
                    f.write('ok')
                os.remove(test)
                base = c
                break
            except Exception:
                continue
        if base is None:
            base = os.getcwd()
    d = os.path.join(base, STRATEGY_NAME + '_export')
    try:
        os.makedirs(d, exist_ok=True)
    except Exception:
        d = base
    return os.path.abspath(d)


def _account_total_asset(ContextInfo):
    '''回测总资产：m_dBalance → 净值×初始资金 → 可用+市值。'''
    try:
        acct = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        bal = float(getattr(acct, 'm_dBalance', 0) or 0)
        if bal > 0:
            return bal
        cash = float(getattr(acct, 'm_dAvailable', 0) or 0)
        mv = float(getattr(acct, 'm_dStockValue', 0) or 0)
        if cash + mv > 0:
            return cash + mv
    except Exception:
        pass
    if gvar.is_backtest and ContextInfo is not None:
        try:
            barpos = getattr(ContextInfo, 'barpos', 0)
            net = ContextInfo.get_net_value(barpos)
            if net is not None and float(net) > 0:
                return float(net) * float(ACCOUNT_MONEY)
        except Exception:
            pass
    return None


def _ensure_last_trading_day_in_range(ContextInfo):
    if gvar.bt_last_trading_day_in_range is not None:
        return
    try:
        d = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=[STOCK_CODE], period='1d',
            end_time=BT_RANGE_END, count=400, dividend_type='none',
            fill_data=True, subscribe=False
        ).get(STOCK_CODE)
        if d is None or len(d) == 0:
            gvar.bt_last_trading_day_in_range = BT_RANGE_END
            return
        idx = [str(x) for x in d.index.tolist()]
        in_range = [x for x in idx if BT_RANGE_START <= x <= BT_RANGE_END]
        gvar.bt_last_trading_day_in_range = max(in_range) if in_range else str(idx[-1])
    except Exception:
        gvar.bt_last_trading_day_in_range = BT_RANGE_END


def record_bt_snapshot(ContextInfo, today):
    if not gvar.is_backtest:
        return
    if today < BT_RANGE_START or today > BT_RANGE_END:
        return
    if gvar.bt_dates and gvar.bt_dates[-1] == today:
        return
    total = _account_total_asset(ContextInfo)
    if total is None or total <= 0:
        return
    bench_close = None
    try:
        d = ContextInfo.get_market_data_ex(
            fields=['close'], stock_code=[BENCHMARK_CODE], period='1d',
            end_time=today, count=1, dividend_type='none', fill_data=True, subscribe=False
        )
        bench_close = float(d[BENCHMARK_CODE]['close'].iloc[0])
    except Exception:
        pass
    gvar.bt_dates.append(today)
    gvar.bt_equity.append(total)
    gvar.bt_bench.append(bench_close)


def finalize_backtest_report(ContextInfo):
    if gvar.bt_report_done or not gvar.bt_dates:
        if not gvar.bt_dates:
            log_info('[回测绩效] 无净值样本：请检查账户字段或 get_net_value；区间是否在 BT_RANGE 内')
        return
    df = pd.DataFrame({
        'date': gvar.bt_dates,
        'equity': gvar.bt_equity,
        'bench_close': gvar.bt_bench,
    })
    df = df.dropna(subset=['equity'])
    df = df[df['date'] <= BT_RANGE_END]
    if len(df) < 2:
        log_info(f'[回测绩效] 有效样本不足(len={len(df)})，未写文件；已记录日期数={len(gvar.bt_dates)}')
        gvar.bt_report_done = True
        return
    gvar.bt_report_done = True
    eq0 = float(df['equity'].iloc[0])
    eq1 = float(df['equity'].iloc[-1])
    total_ret = eq1 / eq0 - 1.0
    n = len(df)
    ann_ret = (1.0 + total_ret) ** (TRADING_DAYS_PER_YEAR / max(n - 1, 1)) - 1.0 if n > 1 else total_ret

    nav = df['equity'] / eq0
    peak = nav.cummax()
    dd = (nav / peak - 1.0).min()
    max_dd = float(abs(dd)) if pd.notna(dd) else 0.0

    daily_ret = nav.pct_change().dropna()
    vol_ann = float(daily_ret.std() * np.sqrt(TRADING_DAYS_PER_YEAR)) if len(daily_ret) > 0 else 0.0
    ex_ret = daily_ret - RISK_FREE_DAILY / TRADING_DAYS_PER_YEAR
    if daily_ret.std() and daily_ret.std() > 1e-12:
        sharpe = float(ex_ret.mean() / daily_ret.std() * np.sqrt(TRADING_DAYS_PER_YEAR))
    else:
        sharpe = 0.0

    bench_total_ret = None
    bench_ann = None
    if df['bench_close'].notna().sum() >= 2:
        b0 = float(df['bench_close'].dropna().iloc[0])
        b1 = float(df['bench_close'].dropna().iloc[-1])
        bench_total_ret = b1 / b0 - 1.0
        bench_ann = (1.0 + bench_total_ret) ** (TRADING_DAYS_PER_YEAR / max(n - 1, 1)) - 1.0

    excess = (total_ret - bench_total_ret) if bench_total_ret is not None else None

    lines = [
        '========== 回测绩效（区间内） ==========',
        f'区间: {BT_RANGE_START} ~ {BT_RANGE_END}  交易日样本: {n}',
        f'策略总收益率: {total_ret*100:.2f}%',
        f'策略年化收益率: {ann_ret*100:.2f}%',
        f'最大回撤: {max_dd*100:.2f}%',
        f'年化波动率: {vol_ann*100:.2f}%',
        f'夏普比率(日频, rf≈0): {sharpe:.3f}',
    ]
    if bench_total_ret is not None:
        lines.append(f'基准({BENCHMARK_NAME})总收益: {bench_total_ret*100:.2f}%')
        lines.append(f'基准年化(同口径): {bench_ann*100:.2f}%')
        if excess is not None:
            lines.append(f'超额收益(策略-基准): {excess*100:.2f}%')
    lines.append('========================================')
    for ln in lines:
        log_info(ln)

    out_dir = _backtest_report_dir()
    log_info(f'[回测绩效] 输出目录: {out_dir}')
    csv_path = os.path.join(out_dir, f'equity_curve_{BT_RANGE_START}_{BT_RANGE_END}.csv')
    try:
        df.to_csv(csv_path, index=False, encoding='utf-8-sig')
        log_info(f'[回测绩效] 净值 CSV: {csv_path}')
    except Exception as e:
        log_info(f'[回测绩效] 保存 CSV 失败: {e}')

    if not HAS_MPL:
        log_info('未安装 matplotlib，跳过曲线图（可 pip install matplotlib）')
        return

    try:
        x = range(len(nav))
        fig, ax1 = plt.subplots(figsize=(11, 5))
        ax1.plot(x, nav.values, label='策略净值(归一化)', color='#1f77b4')
        if df['bench_close'].notna().sum() >= 2:
            bnav = df['bench_close'].astype(float) / float(df['bench_close'].dropna().iloc[0])
            ax1.plot(x, bnav.values, label=f'基准{BENCHMARK_NAME}归一化', color='#ff7f0e', alpha=0.85)
        ax1.set_xlabel('交易日序号')
        ax1.set_ylabel('归一化净值')
        ax1.legend(loc='upper left')
        ax1.grid(True, alpha=0.3)
        ax1.set_title(f'{STRATEGY_NAME} vs 基准 ({BT_RANGE_START}-{BT_RANGE_END})')
        plt.tight_layout()
        png_path = os.path.join(out_dir, f'equity_curve_{BT_RANGE_START}_{BT_RANGE_END}.png')
        fig.savefig(png_path, dpi=120)
        plt.close(fig)
        log_info(f'[回测绩效] 曲线 PNG: {png_path}')
    except Exception as e:
        log_info(f'[回测绩效] 绘图失败: {e}')


def _is_last_handlebar(ContextInfo):
    '''无下一根 K 的 timetag 时视为回测最后一根（QMT 常用判断）。'''
    try:
        ContextInfo.get_bar_timetag(ContextInfo.barpos + 1)
        return False
    except Exception:
        return True


def maybe_finalize_backtest_report(ContextInfo, today):
    if not gvar.is_backtest or gvar.bt_report_done:
        return
    _ensure_last_trading_day_in_range(ContextInfo)
    last_bar = _is_last_handlebar(ContextInfo)
    try:
        bc = int(getattr(ContextInfo, 'bar_count', 0) or 0)
        if bc > 0 and ContextInfo.barpos + 1 >= bc:
            last_bar = True
    except Exception:
        pass
    for name in ('bar_total', 'all_bar_num', 'kline_count'):
        try:
            bc = int(getattr(ContextInfo, name, 0) or 0)
            if bc > 0 and ContextInfo.barpos + 1 >= bc:
                last_bar = True
                break
        except Exception:
            pass
    last_cal = gvar.bt_last_trading_day_in_range or BT_RANGE_END
    hit_end_date = (today >= BT_RANGE_END) or (today == last_cal) or (today >= last_cal)
    manual = (BT_MANUAL_LAST_DAY and str(today) == str(BT_MANUAL_LAST_DAY).strip())
    if not hit_end_date and not last_bar and not manual:
        return
    finalize_backtest_report(ContextInfo)


def init(ContextInfo):
    ContextInfo.set_account(ACCOUNT_ID)
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    gvar.is_backtest = ContextInfo.do_back_test
    gvar.bt_dates = []
    gvar.bt_equity = []
    gvar.bt_bench = []
    gvar.bt_report_done = False
    gvar.bt_last_trading_day_in_range = None

    if gvar.is_backtest:
        log_info('XGBoost策略-回测模式（含绩效统计）')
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
    record_bt_snapshot(ContextInfo, today)
    maybe_finalize_backtest_report(ContextInfo, today)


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
    fwd = close_series.shift(-1) / close_series - 1
    return (fwd > threshold).astype(int)


def train_and_predict(ContextInfo, end_date, for_next_day_signal=True):
    if not HAS_XGB:
        return None, None, None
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
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d') if gvar.is_backtest else datetime.now().strftime('%Y%m%d')
    if not HAS_XGB:
        return

    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    elif BROKER_FORBIDS_FILE_IO:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    else:
        position_dict = gvar.strategy_position
    hold_vol = position_dict.get(STOCK_CODE, {}).get('volume', 0) or 0

    if gvar.is_backtest:
        signal_to_execute = gvar.signal_for_today
    else:
        if gvar.last_trade_date != today:
            prev_date = get_previous_nth_trading_date(ContextInfo, today, 1)
            pred, _, _ = train_and_predict(ContextInfo, prev_date, for_next_day_signal=True)
            gvar.signal_for_today = pred if pred is not None else 0
            gvar.last_trade_date = today
        signal_to_execute = gvar.signal_for_today

    if signal_to_execute is None:
        signal_to_execute = 0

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

    if hold_vol > 0 and signal_to_execute == 0:
        msg = f'信号=空仓 卖出 [{STOCK_CODE}] {hold_vol} 份，价格: {price:.3f}'
        log_info(msg)
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
        passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                  PRTYPE_OPPOSITEBEST, -1, hold_vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        if not gvar.is_backtest:
            ttime.sleep(2)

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
    remark = dealInfo.m_strRemark.strip()
    if not remark.startswith(STRATEGY_NAME):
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
