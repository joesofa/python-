#encoding:gbk
'''
超级趋势策略 - 通达信公式改写QMT版（收益优先优化）
交易标的：588200.SH（科创芯片ETF）
初始资金：200000
交易账号：162011872
手续费：万一（0.01%）——回测时请在QMT回测参数中设置佣金为0.0001
支持回测和实盘

【优化逻辑】收益优先、回撤其次：
- 买入：保持原样 CROSS(C,LSX)，不增加过滤
- 卖出：需连续2日收盘价<LSX才卖（原版是第1日下穿即卖），减少震荡假突破，多拿一段趋势
'''
import time
import numpy as np

# =========== 参数配置 ===========
STOCK_CODE = '588200.SH'      # 交易标的：科创芯片ETF
ACCOUNT_ID = '162011872'      # 交易账号
INIT_CAPITAL = 200000         # 初始资金
COMMISSION = 1.0              # 佣金万一（1表示万分之一）
STRATEGY_NAME = '超级趋势588200'
STRATEGY_TRADETIME = '09:35:00'  # 每日交易执行时间
ATR_PERIOD = 13               # ATR周期
SELL_CONFIRM_DAYS = 2          # 卖出确认：连续N日C<LSX才卖，1=原版即时卖，2=多拿一天减少假突破

# passorder 参数
OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14  # 对手价
PRTYPE_FIXED = 11         # 指定价


def init(ContextInfo):
    '''策略初始化'''
    ContextInfo.set_account(ACCOUNT_ID)
    if hasattr(ContextInfo, 'set_universe'):
        ContextInfo.set_universe([STOCK_CODE])
    if hasattr(ContextInfo, 'capital'):
        ContextInfo.capital = INIT_CAPITAL
    log_info('超级趋势策略(收益优先)已初始化 | 标的:%s | 初始资金:%s | 卖出确认%d日' % (STOCK_CODE, INIT_CAPITAL, SELL_CONFIRM_DAYS))
    # 实盘：定时执行；回测时由 handlebar 按日执行
    ContextInfo.run_time('run_super_trend', '1nDay', '1990-05-25 ' + STRATEGY_TRADETIME)


def handlebar(ContextInfo):
    '''回测模式：每根K线触发'''
    if not getattr(ContextInfo, 'do_back_test', False):
        return
    run_super_trend(ContextInfo)


def run_super_trend(ContextInfo):
    '''超级趋势交易逻辑（回测/实盘共用）'''
    is_backtest = getattr(ContextInfo, 'do_back_test', False)
    
    # 获取当前日期
    if is_backtest:
        barpos = getattr(ContextInfo, 'barpos', -1)
        timetag = ContextInfo.get_bar_timetag(barpos)
        today = timetag_to_datetime(timetag, '%Y%m%d') if timetag else ''
    else:
        today = time.strftime('%Y%m%d', time.localtime())
    
    if not today:
        return
    
    # 获取历史K线（需满足LSX及卖出确认天数）
    count = ATR_PERIOD * 2 + SELL_CONFIRM_DAYS + 5
    try:
        price_dict = ContextInfo.get_market_data_ex(
            fields=['open', 'high', 'low', 'close'],
            stock_code=[STOCK_CODE],
            period='1d',
            end_time=today,
            count=count,
            dividend_type='back' if is_backtest else 'none',
            fill_data=False,
            subscribe=not is_backtest
        )
    except Exception as e:
        log_info('获取行情失败: %s' % e)
        return
    
    df = price_dict.get(STOCK_CODE)
    if df is None or len(df) < ATR_PERIOD + SELL_CONFIRM_DAYS + 2:
        return
    
    # 转为 numpy 便于计算
    high = np.array(df['high'].values, dtype=float)
    low = np.array(df['low'].values, dtype=float)
    close = np.array(df['close'].values, dtype=float)
    
    # 通达信公式实现
    # TR1 = MAX(MAX(H-L, ABS(REF(C,1)-H)), ABS(REF(C,1)-L))
    ref_c = np.roll(close, 1)
    ref_c[0] = close[0]
    tr1 = np.maximum(high - low, np.maximum(np.abs(ref_c - high), np.abs(ref_c - low)))
    
    # ATR = MA(TR1, 13)
    atr = _ma(tr1, ATR_PERIOD)
    
    # VAR1 = REF(C,1) - REF(ATR,1)
    ref_atr = np.roll(atr, 1)
    ref_atr[0] = atr[0]
    var1 = ref_c - ref_atr
    
    # LSX = HHV(VAR1, 13)
    lsx = _hhv(var1, ATR_PERIOD)
    
    c_curr = float(close[-1])
    c_prev = float(close[-2])
    lsx_curr = float(lsx[-1])
    lsx_prev = float(lsx[-2])
    if np.isnan(lsx_curr) or np.isnan(lsx_prev):
        return
    
    # 买入：原版 CROSS(C, LSX)，不增加过滤
    buy_signal = c_prev < lsx_prev and c_curr >= lsx_curr
    
    # 卖出：连续N日 C<LSX 才卖（原版N=1即第1日下穿就卖）
    if SELL_CONFIRM_DAYS <= 1:
        sell_signal = c_prev > lsx_prev and c_curr <= lsx_curr  # 原版
    else:
        # 需连续 SELL_CONFIRM_DAYS 日收盘价 < LSX
        ok = True
        for i in range(1, SELL_CONFIRM_DAYS + 1):
            if close[-i] >= lsx[-i] or np.isnan(lsx[-i]):
                ok = False
                break
        sell_signal = ok
    
    # 获取持仓
    position_list = get_trade_detail_data(ACCOUNT_ID, 'stock', 'POSITION')
    hold_vol = 0
    for p in position_list:
        code = p.m_strInstrumentID + '.' + p.m_strExchangeID
        if code == STOCK_CODE:
            hold_vol = p.m_nCanUseVolume
            break
    
    # 执行交易
    if buy_signal and hold_vol == 0:
        # 买入（实盘/回测均按初始资金200000的99.9%计算可用，实盘取min(账户可用,策略资金)）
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
            vol = int((cash * (1 - COMMISSION/10000)) / price / 100) * 100
            if vol >= 100:
                log_info('买入信号 | 价格:%.3f | 数量:%d | LSX:%.3f' % (price, vol, lsx_curr))
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                         PRTYPE_OPPOSITEBEST, -1, vol, STRATEGY_NAME, 1 if not is_backtest else 0, '', ContextInfo)
    
    elif sell_signal and hold_vol > 0:
        if is_backtest:
            price = c_curr
        else:
            tick = ContextInfo.get_full_tick([STOCK_CODE])
            tick_data = tick.get(STOCK_CODE, {}) if tick else {}
            price = tick_data.get('lastPrice', c_curr) if tick_data else c_curr
        log_info('卖出信号 | 价格:%.3f | 数量:%d | LSX:%.3f' % (price, hold_vol, lsx_curr))
        passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, STOCK_CODE,
                 PRTYPE_OPPOSITEBEST, -1, hold_vol, STRATEGY_NAME, 1 if not is_backtest else 0, '', ContextInfo)


def _ma(arr, n):
    '''简单移动平均'''
    ret = np.full_like(arr, np.nan)
    for i in range(n - 1, len(arr)):
        ret[i] = np.mean(arr[i - n + 1:i + 1])
    return ret


def _hhv(arr, n):
    '''N周期最高值'''
    ret = np.full_like(arr, np.nan)
    for i in range(n - 1, len(arr)):
        ret[i] = np.max(arr[i - n + 1:i + 1])
    return ret


def log_info(msg):
    print('[%s] %s' % (time.strftime('%m-%d %H:%M:%S', time.localtime()), msg))
