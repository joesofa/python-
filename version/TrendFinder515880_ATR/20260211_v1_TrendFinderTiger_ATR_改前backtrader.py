import backtrader as bt
import pandas as pd
import numpy as np
import datetime

class ETF_TrendFinder_ATR(bt.Strategy):
    # 策略参数定义
    params = (
        ('channel_period', 20),    # 通道突破周期 N
        ('atr_period', 14),        # ATR 计算周期
        ('atr_mult', 2.5),         # ATR 止损倍数 (ETF波动相对小，可以适当放宽)
    )

    def __init__(self):
        # 初始化指标
        self.atr = bt.indicators.AverageTrueRange(self.data, period=self.p.atr_period)
        
        # 初始化通道上下轨 (使用前一日的最高/最低价)
        self.highest_high = bt.indicators.Highest(self.data.high, period=self.p.channel_period)
        self.lowest_low = bt.indicators.Lowest(self.data.low, period=self.p.channel_period)
        
        # 记录持仓期间的最高价（用于计算多头跟踪止损）
        self.max_price = None

    def notify_trade(self, trade):
        if trade.isclosed:
            print(f'{self.data.datetime.date()} | 卖出平仓 | 净利润: {trade.pnl:.2f}')

    def next(self):
        current_close = self.data.close[0]
        current_high = self.data.high[0]
        current_low = self.data.low[0]
        
        # 获取前一根K线的通道上下轨（防止盘中假突破，使用收盘价确认）
        prev_highest = self.highest_high[-1]
        prev_lowest = self.lowest_low[-1]

        # 计算当前的 ATR 止损距离
        stop_distance = self.atr[0] * self.p.atr_mult

        # 1. 持仓状态下的逻辑
        if self.position:
            # 更新持仓期间的最高价
            self.max_price = max(self.max_price, current_high)
            
            # 移动跟踪止损价 = 持仓期间的最高价 - ATR止损距离
            stop_price = self.max_price - stop_distance
            
            # 跌破下轨 或 触发ATR移动止损，卖出离场
            if current_close < prev_lowest or current_low < stop_price:
                self.close()
                self.max_price = None
                reason = "跌破通道下轨" if current_close < prev_lowest else "触发ATR移动止损"
                print(f'{self.data.datetime.date()} | {reason} | 卖出价: {current_close:.2f}')
        
        # 2. 空仓状态下的逻辑
        else:
            # 收盘价突破上轨，买入开仓
            if current_close > prev_highest:
                self.buy()
                self.max_price = current_close
                print(f'{self.data.datetime.date()} | 突破通道上轨 | 买入价: {current_close:.2f} | 初始止损距: {stop_distance:.2f}')

# ================= 回测主程序 =================
if __name__ == '__main__':
    # 1. 创建回测引擎
    cerebro = bt.Cerebro()
    
    # 2. 添加策略
    cerebro.addstrategy(ETF_TrendFinder_ATR)
    
    # 3. 准备数据 (这里以生成模拟数据为例，实盘可替换为读取CSV)
    # 模拟 2 年的日线数据
    dates = pd.date_range(start='2024-01-01', periods=500)
    np.random.seed(42)
    close_prices = 1.0 + np.cumsum(np.random.randn(500) * 0.02)
    high_prices = close_prices + np.random.rand(500) * 0.02
    low_prices = close_prices - np.random.rand(500) * 0.02
    open_prices = low_prices + np.random.rand(500) * (high_prices - low_prices)
    
    data_df = pd.DataFrame({
        'open': open_prices, 'high': high_prices, 
        'low': low_prices, 'close': close_prices, 'volume': np.random.randint(1000, 5000, 500)
    }, index=dates)
    
    data = bt.feeds.PandasData(dataname=data_df)
    cerebro.adddata(data)
    
    # 4. 设置初始资金
    cerebro.broker.setcash(100000.0)
    # 5. 设置单笔交易规模 (ETF通常按股/份交易，这里简化为每次买卖 10000 份)
    cerebro.addsizer(bt.sizers.FixedSize, stake=10000)
    
    print(f'初始资金: {cerebro.broker.getvalue():.2f}')
    
    # 6. 运行回测
    cerebro.run()
    
    print(f'最终资金: {cerebro.broker.getvalue():.2f}')
    
    # 7. 绘制回测结果图 (如果本地有图形界面支持)
    # cerebro.plot()