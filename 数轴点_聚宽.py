# 数轴点策略 - 聚宽回测版
# 复制到聚宽 https://www.joinquant.com 策略中运行
#
# 回测设置（在聚宽界面中配置）：
#   - 初始资金：10万
#   - 回测区间：如 2023-01-01 至 2024-12-31
#   - 标的：588200.XSHG（科创芯片ETF）
#
# 策略逻辑：枢轴点支撑位买入、阻力位/跌破支撑卖出
# 执行时机：每日开盘时（open）下单，可成交；收盘后（after_close）下单会0成交

def initialize(context):
    """初始化：设置标的、基准、仓位比例"""
    # 标的：科创芯片ETF（上海）
    g.stock = '588200.XSHG'
    g.position_ratio = 1.0   # 全仓买卖
    
    # 必须：设置股票池，否则回测无法成交
    set_universe([g.stock])
    # 设置基准为沪深300
    set_benchmark('000300.XSHG')
    # 使用真实价格
    set_option('use_real_price', True)
    
    # 开盘时运行（after_close 收盘后无法成交，必须开盘时下单）
    run_daily(trade_by_pivot, time='open', reference_security=g.stock)


def trade_by_pivot(context):
    """每日开盘时：根据昨日数据计算枢轴点信号，开盘价成交"""
    # 使用 attribute_history 获取历史数据（run_daily 中更可靠）
    df = attribute_history(g.stock, 50, '1d', ['high', 'low', 'close'])
    if df is None or len(df) < 3:
        return
    
    # 取最近两行：昨日、今日（-1 为最新/今日）
    prev = df.iloc[-2]
    curr = df.iloc[-1]
    
    # 枢轴点（基于昨日高低收）
    prev_high = float(prev['high'])
    prev_low = float(prev['low'])
    prev_close = float(prev['close'])
    PP = (prev_high + prev_low + prev_close) / 3
    S1 = 2 * PP - prev_high
    S2 = PP - (prev_high - prev_low)
    R1 = 2 * PP - prev_low
    R2 = PP + (prev_high - prev_low)
    
    curr_high = float(curr['high'])
    curr_low = float(curr['low'])
    curr_close = float(curr['close'])
    
    # 买入信号：触及S1或S2 且 收盘站上S1（支撑反弹）
    touch_S1 = curr_low <= S1
    touch_S2 = curr_low <= S2
    above_S1 = curr_close > S1
    buy_signal = (touch_S1 or touch_S2) and above_S1
    
    # 卖出信号：触及R1/R2（止盈）或 跌破S2（止损，仅持仓时有效）
    hit_R1 = curr_high >= R1
    hit_R2 = curr_high >= R2
    break_S2 = curr_low <= S2
    # 注意：break_S2 与 touch_S2 同条件，若用于“阻挡买入”会导致触及支撑时永远买不进
    # 因此：买入时仅用 R1/R2 阻挡；卖出时用 R1/R2/break_S2
    sell_signal = hit_R1 or hit_R2 or break_S2
    block_buy = hit_R1 or hit_R2  # 仅阻力位阻挡买入，触及支撑不阻挡
    
    # 当前持仓（用 in 判断避免“不存在返回空对象”的警告）
    has_position = g.stock in context.portfolio.positions and context.portfolio.positions[g.stock].total_amount > 0
    
    # 调试：有信号时打印（便于确认开仓/平仓）
    if buy_signal or (sell_signal and has_position):
        try:
            dt_str = str(context.current_dt.date()) if hasattr(context, 'current_dt') else ''
            log.info(f'[信号] {dt_str} | 买:{buy_signal} 卖:{sell_signal} 持仓:{has_position} | PP:{PP:.3f} S1:{S1:.3f} R1:{R1:.3f}')
        except Exception:
            pass
    
    # 执行交易（与原版一致：同一天既有买又有卖时，卖出优先）
    if sell_signal and has_position:
        # 卖出/平仓：清仓
        order_target(g.stock, 0)
        log.info(f'【平仓】卖出信号 | 价格:{curr_close:.3f} | 清仓')
    elif buy_signal and not block_buy and not has_position:
        # 开仓/买入：全仓，股数取整到100的倍数
        cash = context.portfolio.available_cash
        buy_value = cash * 0.95  # 留5%缓冲，全仓买入
        if buy_value > 100 and curr_close > 0:
            buy_amount = int(buy_value / curr_close / 100) * 100  # ETF需100整数倍
            if buy_amount >= 100:
                order_target(g.stock, buy_amount)
                log.info(f'【开仓】买入信号 | 价格:{curr_close:.3f} | 数量:{buy_amount}股 | 约{buy_value:.0f}元')
