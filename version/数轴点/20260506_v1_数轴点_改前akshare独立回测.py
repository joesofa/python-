import pandas as pd
import numpy as np
import warnings
warnings.filterwarnings('ignore')

class PivotPointLongOnlyStrategy:
    """基于枢轴点理论的纯多头自动交易策略（仅做多）"""
    
    def __init__(self, initial_capital=100000, position_ratio=0.1, stop_loss_ratio=0.05):
        """
        初始化策略参数
        :param initial_capital: 初始资金（默认10万）
        :param position_ratio: 单只标的仓位比例（默认10%）
        :param stop_loss_ratio: 止损比例（默认5%，可选）
        """
        self.initial_capital = initial_capital
        self.current_capital = initial_capital
        self.position_ratio = position_ratio  # 单品种仓位占总资金比例
        self.stop_loss_ratio = stop_loss_ratio  # 止损比例
        
        self.holdings = {}  # 持仓字典 {标的代码: {'买入价': price, '数量': volume, '买入时间': time}}
        self.trade_logs = []  # 交易日志，记录每笔买卖
    
    def calculate_pivot_points(self, df):
        """
        计算枢轴点及支撑/阻力位（核心逻辑不变）
        :param df: 包含high/low/close的DataFrame（按时间排序）
        :return: 新增PP/S1/S2/R1/R2列的DataFrame
        """
        df = df.copy()
        
        # 前一日的高低收
        df['prev_high'] = df['high'].shift(1)
        df['prev_low'] = df['low'].shift(1)
        df['prev_close'] = df['close'].shift(1)
        
        # 枢轴点计算公式
        df['PP'] = (df['prev_high'] + df['prev_low'] + df['prev_close']) / 3
        df['S1'] = 2 * df['PP'] - df['prev_high']  # 第一支撑
        df['S2'] = df['PP'] - (df['prev_high'] - df['prev_low'])  # 第二支撑
        df['R1'] = 2 * df['PP'] - df['prev_low']  # 第一阻力
        df['R2'] = df['PP'] + (df['prev_high'] - df['prev_low'])  # 第二阻力
        
        # 剔除首日无历史数据的行
        df = df.dropna().reset_index(drop=True)
        return df
    
    def generate_long_signals(self, df):
        """
        生成纯多头交易信号
        :param df: 包含枢轴点的DataFrame
        :return: 新增signal列的DataFrame（1=买入，2=卖出，0=无信号）
        """
        df = df.copy()
        df['signal'] = 0  # 初始化信号
        
        # ===== 买入信号 =====
        # 条件1：价格回调到S1/S2支撑位（最低价触及S1或S2）
        df['touch_S1'] = df['low'] <= df['S1']
        df['touch_S2'] = df['low'] <= df['S2']
        # 条件2：收盘反弹站上PP（确认支撑有效）
        df['above_PP'] = df['close'] > df['PP']
        # 触发买入（满足支撑+反弹）
        df.loc[(df['touch_S1'] | df['touch_S2']) & df['above_PP'], 'signal'] = 1
        
        # ===== 卖出信号 =====
        # 止盈1：价格触及R1（第一阻力）
        df['hit_R1'] = df['high'] >= df['R1']
        # 止盈2：价格触及R2（第二阻力）
        df['hit_R2'] = df['high'] >= df['R2']
        # 止损：价格跌破S2（第二支撑）
        df['break_S2'] = df['low'] <= df['S2']
        # 触发卖出（止盈或止损）
        df.loc[(df['hit_R1'] | df['hit_R2'] | df['break_S2']), 'signal'] = 2
        
        return df
    
    def execute_trade(self, symbol, signal, price, timestamp):
        """
        执行买卖交易（仅做多）
        :param symbol: 标的代码（如股票代码）
        :param signal: 1=买入，2=卖出
        :param price: 成交价格（用收盘价模拟）
        :param timestamp: 交易时间
        """
        # 计算可买入数量（按仓位比例，取整）
        max_buy_amount = self.current_capital * self.position_ratio
        buy_volume = int(max_buy_amount / price)
        
        if buy_volume <= 0:
            return
        
        # ===== 买入操作 =====
        if signal == 1 and symbol not in self.holdings:
            # 扣除买入资金
            cost = buy_volume * price
            if cost > self.current_capital:
                print(f"[{timestamp}] 资金不足，无法买入 {symbol}")
                return
            
            self.current_capital -= cost
            # 记录持仓
            self.holdings[symbol] = {
                'buy_price': price,
                'volume': buy_volume,
                'buy_time': timestamp
            }
            # 记录交易日志
            self.trade_logs.append({
                'symbol': symbol,
                'action': '买入',
                'price': price,
                'volume': buy_volume,
                'cost': cost,
                'time': timestamp,
                'remaining_capital': self.current_capital
            })
            print(f"[{timestamp}] 买入 {symbol} | 价格: {price} | 数量: {buy_volume} | 花费: {cost:.2f}")
        
        # ===== 卖出操作 =====
        elif signal == 2 and symbol in self.holdings:
            # 获取持仓信息
            holding = self.holdings[symbol]
            sell_volume = holding['volume']
            buy_price = holding['buy_price']
            
            # 计算盈亏
            revenue = sell_volume * price
            profit = revenue - (sell_volume * buy_price)
            # 回笼资金
            self.current_capital += revenue
            # 清空持仓
            del self.holdings[symbol]
            # 记录交易日志
            self.trade_logs.append({
                'symbol': symbol,
                'action': '卖出',
                'sell_price': price,
                'buy_price': buy_price,
                'volume': sell_volume,
                'profit': profit,
                'revenue': revenue,
                'time': timestamp,
                'remaining_capital': self.current_capital
            })
            print(f"[{timestamp}] 卖出 {symbol} | 买入价: {buy_price} | 卖出价: {price} | 盈亏: {profit:.2f}")
    
    def backtest(self, df, symbol='STOCK001'):
        """
        策略回测（用历史数据验证效果）
        :param df: 历史数据（需包含datetime/high/low/close列）
        :param symbol: 标的名称/代码
        :return: 回测结果汇总（含收益率、最大回撤率）
        """
        # 1. 计算枢轴点
        df = self.calculate_pivot_points(df)
        # 2. 生成交易信号
        df = self.generate_long_signals(df)
        
        # 3. 逐行执行交易，并记录每日净值用于计算回撤
        equity_curve = []
        for idx, row in df.iterrows():
            self.execute_trade(
                symbol=symbol,
                signal=row['signal'],
                price=row['close'],
                timestamp=row['datetime']
            )
            # 计算当日总资产（现金+持仓市值）
            pos_value = sum(h['volume'] * row['close'] for h in self.holdings.values()) if self.holdings else 0
            total_value = self.current_capital + pos_value
            equity_curve.append({'datetime': row['datetime'], 'value': total_value})
        
        # 4. 计算回测结果
        total_trades = len([log for log in self.trade_logs if log['action'] == '卖出'])
        total_profit = self.current_capital - self.initial_capital
        profit_rate = (total_profit / self.initial_capital) * 100
        
        # 5. 计算最大回撤率
        equity_series = pd.Series([e['value'] for e in equity_curve])
        cummax = equity_series.cummax()
        drawdown = (equity_series - cummax) / cummax * 100
        max_drawdown_rate = drawdown.min()  # 最大回撤率（负值）
        
        # 输出回测总结
        print("\n========== 纯多头枢轴点策略回测总结 ==========")
        print(f"标的: {symbol}")
        print(f"初始资金: {self.initial_capital:.2f} 元")
        print(f"最终资金: {self.current_capital:.2f} 元")
        print(f"总盈亏: {total_profit:.2f} 元")
        print(f"收益率: {profit_rate:.2f} %")
        print(f"最大回撤率: {max_drawdown_rate:.2f} %")
        print(f"完成交易次数: {total_trades} 次")
        print(f"剩余持仓: {list(self.holdings.keys())}")
        
        return {
            'initial_capital': self.initial_capital,
            'final_capital': self.current_capital,
            'total_profit': total_profit,
            'profit_rate': profit_rate,
            'max_drawdown_rate': max_drawdown_rate,
            'total_trades': total_trades,
            'trade_logs': self.trade_logs,
            'equity_curve': equity_curve
        }

# ------------------- 获取588200历史数据并回测 -------------------
def fetch_etf_data(symbol='588200', start_date='20250101', end_date='20251231'):
    """使用akshare获取ETF日线数据"""
    try:
        import akshare as ak
        df = ak.fund_etf_hist_em(symbol=symbol, period='daily', start_date=start_date, end_date=end_date, adjust='')
        # 列名映射：日期、开盘、收盘、最高、最低
        df = df.rename(columns={'日期': 'datetime', '开盘': 'open', '收盘': 'close', '最高': 'high', '最低': 'low'})
        df['datetime'] = pd.to_datetime(df['datetime'])
        return df[['datetime', 'high', 'low', 'close']]
    except Exception as e:
        print(f"akshare获取数据失败: {e}")
        print("尝试使用备用数据源...")
        try:
            import akshare as ak
            # 尝试股票接口（部分ETF可能用此接口）
            df = ak.stock_zh_a_hist(symbol=symbol, period='daily', start_date=start_date, end_date=end_date, adjust='qfq')
            df = df.rename(columns={'日期': 'datetime', '开盘': 'open', '收盘': 'close', '最高': 'high', '最低': 'low'})
            df['datetime'] = pd.to_datetime(df['datetime'])
            return df[['datetime', 'high', 'low', 'close']]
        except Exception as e2:
            print(f"备用数据源也失败: {e2}")
            return None


if __name__ == "__main__":
    # 配置
    SYMBOL = '588200'           # 科创芯片ETF
    INITIAL_CAPITAL = 100000    # 初始资金10万
    START_DATE = '20250101'     # 回测开始
    END_DATE = '20251231'       # 回测结束
    
    # 获取588200历史数据
    print(f"正在获取 {SYMBOL} 的日线数据 ({START_DATE}-{END_DATE})...")
    stock_df = fetch_etf_data(SYMBOL, START_DATE, END_DATE)
    
    if stock_df is None or len(stock_df) < 10:
        print("数据获取失败或数据不足，使用模拟数据演示")
        np.random.seed(42)
        dates = pd.date_range(start='2025-01-01', end='2025-12-31', freq='B')
        base_price = 1.0
        high, low, close = [], [], []
        for _ in range(len(dates)):
            daily_high = base_price * (1 + np.random.uniform(-0.02, 0.03))
            daily_low = base_price * (1 - np.random.uniform(0, 0.02))
            daily_close = np.random.uniform(daily_low, daily_high)
            high.append(daily_high)
            low.append(daily_low)
            close.append(daily_close)
            base_price = daily_close
        stock_df = pd.DataFrame({'datetime': dates, 'high': high, 'low': low, 'close': close})
    
    print(f"共获取 {len(stock_df)} 条数据")
    
    # 初始化并运行策略
    strategy = PivotPointLongOnlyStrategy(initial_capital=INITIAL_CAPITAL, position_ratio=0.1)
    backtest_result = strategy.backtest(stock_df, symbol=SYMBOL)
    
    # 输出关键指标
    print("\n========== 关键指标 ==========")
    print(f"收益率: {backtest_result['profit_rate']:.2f}%")
    print(f"最大回撤率: {backtest_result['max_drawdown_rate']:.2f}%")