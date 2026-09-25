#encoding:gbk
"""
策略：菜场大妈选股策略行业冥灯版V2（回测实盘一体版）
开发者：公众号【量化君也】
微信WeChat：quantman01
风险提示：市场有风险，投资需谨慎。
所有策略思路和策略源码仅供参考和学习，不构成投资建议，
策略回测仅代表历史收益，不代表未来收益。
"""
import os
import json
import numpy as np
import pandas as pd
import importlib.util
import time as ttime
from datetime import datetime, time, timedelta


# ===========参数设置==================
# 资金账号，填写自己的股票资金账号
ACCOUNT_ID = '162011872'
# 账号类型：股票
ACCOUNT_TYPE = 'STOCK'
# 总仓位模式：打算用多少钱跑这个策略，可选值为MONEY和RATIO
# MONEY-按固定金额，不会随着账户资金变化而变化
# RATIO-按占整个账户的比例，会随着账户资金变化而变化
ACCOUNT_MODE = 'MONEY'
# 按固定金额配置总仓位，ACCOUNT_MODE为MONEY时有效
ACCOUNT_MONEY = 100000 # 10万元
# 按固定比例配置总仓位，ACCOUNT_MODE为RATIO时有效
ACCOUNT_RATIO = 0.3 # 占整个账户资金的30%，数值在0~1.0之间
# 策略进行交易的时间，格式为HH:MM:SS，必须在交易时间段内
STRATEGY_TRADETIME = '09:45:00' # 09:45:00开始交易
# 订单超时时间，单位为秒
ORDER_TIMEOUT = 60  # 超过60秒未成交的订单，自动撤单再重新下单
# 策略相关文件的存储路径，策略持仓文件、交易日志文件等都保存在这个路径下
STRATEGY_PATH = r'D:\迅投QMT实盘交易端_一创证券版\python'  # 请修改为自己的路径
# 策略名称，一旦开启实盘之后，策略名称不要随意修改，不然无法识别策略持仓文件
# 策略名称中可以包含中文和英文，但不要包含下划线、空格等特殊字符
STRATEGY_NAME = '菜场大妈选股策略行业冥灯版V2'
# 选股数目
SELECT_NUM = 10
# 价格阈值下限，不能低于这个价格
PRICE_DN = 2.0
# 价格阈值上限，不能高于这个价格
PRICE_UP = 9.0
# PEG阈值下限
PEG_DN = -3.0
# PEG阈值上限
PEG_UP = 3.0
# 每周第几个交易日交易
WEEK_DAY = 1
# 均线长度
MA_LEN = 20
# 行业冥灯列表，空列表表示不过滤。默认是：银行，有色金属，钢铁，煤炭。
JINX_INDU_LIST = ['801780.SI', '801050.SI', '801040.SI', '801950.SI']
# 过滤的月份，空列表表示不限制
FILTER_MONTH_LIST = [1, 4]
# Tushare的token
TOKEN = '3664fe220cb675ae1661e7ad96c51e2592a0ef72c93d29da3d65b692'

# 初始化Tushare (QMT兼容：通过importlib加载DataApi，避免import tushare触发lxml崩溃)
def _load_tushare_api():
    # tushare pro/client.py 路径，请根据实际安装位置修改
    client_py = r'D:\迅投QMT实盘交易端_一创证券版\bin.x64\Lib\site-packages\tushare\pro\client.py'
    spec = importlib.util.spec_from_file_location("tushare.pro.client", client_py)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.DataApi(token=TOKEN)

pro = _load_tushare_api()

# ===========全局变量==================
# 全局变量
class GlobalVariable(object):
    pass
gvar = GlobalVariable()
gvar.trading_date_list = None  # 保存交易日列表
gvar.select_list = None# 当前选中的股票列表
gvar.stg_start_dt = None  # 本次策略程序启动的日期时间
gvar.is_backtest = True  # 是否为回测模式
gvar.strategy_folder = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\菜场大妈选股策略行业冥灯版V2'#策略文件夹路径
gvar.position_file = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\菜场大妈选股策略行业冥灯版V2\position.json'  # 持仓文件路径
gvar.tradelog_file = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\菜场大妈选股策略行业冥灯版V2\tradelog.txt'
gvar.quick_trade = 0 # passorder函数的快速下单模式，0-否，1-是
gvar.strategy_position = {}  # 策略持仓
gvar.canceling_order_id_list = [] # 用于存储需待撤单成功的委托单ID，防止重复撤单
gvar.sw_code_name_dict = None # 申万行业代码名称字典
gvar.sw_cons_df = None  # 申万行业的全部成分股数据
gvar.above_df = None  # 股票在均线之上的全部数据
gvar.select_list = []  # 当前选中的股票列表

#======passorder下单常用函数参数(勿改)======
#交易类型：买入
OPTYPE_BUY = 23
#交易类型：卖出
OPTYPE_SELL = 24
#下单类型：股/手方式下单
ORDER_TYPE_VOLUME = 1101
#下单类型：金额（元）方式下单
ORDER_TYPE_MONEY = 1102
# 下单选价类型：
# 对手价(对方一档价格)
PRTYPE_OPPOSITEBEST = 14 
# 指定价
PRTYPE_FIXED = 11
#======order对象的枚举值(勿改)======
ORDER_DIRECTION = {
    'BUY': 48, # 买入
    'SELL': 49, # 卖出
}
# 委托状态字典
ORDER_STATUS = {
    'WAIT_REPORTING': 49, # 待报
    'REPORTED': 50, # 已报（已报出到柜台，待成交）
    'REPORTED_CANCEL': 51, # 已报待撤（对已报状态的委托撤单吗，等待柜台处理撤单请求）
    'PARTSUCC_CANCEL': 52, # 部成待撤（已报到柜台，已有部分成交，已发出对剩余部分的撤单，待柜台处理撤单请求）
    'PART_CANCELED': 53, # 部撤（已报到柜台，已有部分成交，剩余部分已撤）
    'CANCELED': 54, # 已撤
    'PART_SUCC': 55, # 部成（已报到柜台，已有部分成交）
    'SUCCEEDED': 56, # 已成
    'JUNK': 57 # 废单（不符合报单条件，委托被打回，相关信息再委托的废单原因字段查看）
}
# 停牌状态标志列表
PAUSE_STATUS_LIST = [1, 17]

def init(ContextInfo):
    '''
    策略初始化函数
    '''
    # 检查Token的有效性
    if TOKEN == '请填入自己Tushare的token':
        raise ValueError(f'策略暂停！请先填入Tushare的有效token！')
        
    # 设定交易账号
    ContextInfo.set_account(ACCOUNT_ID)
    
    # 记录程序启动时间，将时间提前，防止本地电脑时间比服务器的快
    gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
    
    # 判断是否为回测模式
    gvar.is_backtest = ContextInfo.do_back_test
    
    if gvar.is_backtest:
        log_info('目前是回测模式')
        gvar.quick_trade = 0
    else:
        log_info('目前是实盘模式')
        gvar.quick_trade = 1

        # 初始化策略相关文件
        init_strategy_files()
        # 加载策略持仓文件
        load_strategy_position()
        # 获取实际账户持仓并校验持仓数据
        verify_and_update_position()
        # 检查和处理历史订单
        handle_history_orders(ContextInfo)
        
        # 设置定时任务
        if datetime.now().strftime('%H:%M:%S') <= STRATEGY_TRADETIME:
            stg_run_time = gvar.stg_start_dt.strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME
            log_info(f'策略[{STRATEGY_NAME}]将在 [{stg_run_time}] 开始交易，请等待...')
        else:
            if datetime.now().strftime('%H:%M:%S') < '15:00:00':
                stg_run_time = (datetime.now() + timedelta(seconds=3)).strftime('%Y-%m-%d %H:%M:%S')
                log_info(f'策略[{STRATEGY_NAME}]立即开始交易...')
            else:
                stg_run_time = (gvar.stg_start_dt + timedelta(days=1)).strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME
                log_info(f'今日市场已收盘，策略[{STRATEGY_NAME}]将在 [{stg_run_time}] 开始交易，请等待...')
        
        # 获取每周第WEEK_DAY个交易日序列
        today_obj = gvar.stg_start_dt.date()
        start_date = (today_obj - timedelta(days=30)).strftime('%Y%m%d')
        end_date = (today_obj + timedelta(days=365)).strftime('%Y%m%d')
        gvar.trading_date_list = get_week_nth_trading_date(ContextInfo, start_date, end_date, WEEK_DAY)
        
        # 定时执行选股策略，在设定的时间执行一次
        ContextInfo.run_time('select_stocks_and_trade', '1nDay', stg_run_time)
        
        # 每隔10秒检查一次委托单，对超时未全部成交的委托进行撤单
        ContextInfo.run_time('handle_pending_orders', '10nSecond', stg_run_time)

        # 每隔2秒检查一次待撤单，对已撤单成功的委托进行重新下单
        ContextInfo.run_time('handle_canceling_orders', '2nSecond', stg_run_time)
        
        
def handlebar(ContextInfo):
    '''
    K线处理函数
    '''
    
    # 实盘模式下不使用handlebar函数执行交易
    if not gvar.is_backtest:
        return
    
    # 回测模式下获取每周第WEEK_DAY个交易日序列
    if gvar.trading_date_list is None:
        start_date = pd.to_datetime(ContextInfo.start).strftime('%Y%m%d')
        end_date = pd.to_datetime(ContextInfo.end).strftime('%Y%m%d')
        gvar.trading_date_list = get_week_nth_trading_date(ContextInfo, start_date, end_date, WEEK_DAY)
        print(gvar.trading_date_list)
    
    # 执行选股和交易
    select_stocks_and_trade(ContextInfo)


def select_stocks(ContextInfo):
    '''
    选股
    '''
    # 当前交易日
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')    
    # 上一个交易日
    yestoday = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos-1), '%Y%m%d') 

    # -------------------准备数据-------------------
    # 获取基本信息：上市日期、净利润增长率
    bak_df = get_bak_basic_by_date(yestoday, fields='ts_code,list_date,profit_yoy')
    # 获取股票名称数据，用于判断是否ST
    if gvar.is_backtest:
        name_df = get_bak_basic_by_date(today, fields='ts_code,name')
    else:
        name_df = bak_df[['ts_code']].copy()
        name_df['name'] = name_df['ts_code'].apply(lambda x: ContextInfo.get_stock_name(x))
    # 获取日度指标：股票市值、分红率、市盈率
    daily_df = get_daily_basic_by_date(yestoday, fields='ts_code,total_mv,dv_ttm,pe_ttm')
    # 合并数据
    factor_df = pd.merge(name_df, bak_df, on='ts_code', how='inner')
    factor_df = pd.merge(factor_df, daily_df, on='ts_code', how='inner')
    # 计算PEG因子
    factor_df['peg'] = factor_df.apply(lambda x: x.pe_ttm/x.profit_yoy if x.profit_yoy!=0 else np.nan, axis=1)
    # 计算上市天数
    factor_df = factor_df[factor_df['list_date']>='19900101'] #去除日期异常的股票
    yestoday_obj = pd.to_datetime(yestoday, format='%Y%m%d')
    factor_df['list_date'] = pd.to_datetime(factor_df['list_date'], format='%Y%m%d')
    factor_df['list_days'] = factor_df['list_date'].apply(lambda x: (yestoday_obj - x).days + 1)

    # 获取当前价格和涨跌停价格数据
    limit_df = get_stock_limit_price_by_date(today, fields='ts_code,up_limit,down_limit')
    if gvar.is_backtest:
        price_df = get_daily_basic_by_date(today, fields='ts_code,close').rename(columns={'close':'price'})
    else:
        price_dict = ContextInfo.get_full_tick(limit_df['ts_code'].tolist())
        price_df = pd.DataFrame(np.nan, index=price_dict.keys(), columns=['ts_code', 'price', 'status'])
        price_df['ts_code'] = price_df.index
        price_df['price'] = price_df['ts_code'].apply(lambda x: price_dict[x]['lastPrice'])
        price_df['status'] = price_df['ts_code'].apply(lambda x: price_dict[x]['openInt'])
    limit_df = pd.merge(limit_df, price_df, on='ts_code', how='inner')

    # 汇总全部数据，回测模式下当中只包含当日正常交易的股票，实盘模式后面会多一步剔除停牌股
    df = pd.merge(factor_df, limit_df, on='ts_code', how='inner')

    # -------------------过滤部分-------------------
    # 剔除科创版和北交所股票
    df = df[~df.ts_code.str.startswith('688')]
    df = df[~df.ts_code.str.endswith('BJ')]
    # 剔除ST及其他具有退市标签的股票
    df = df[~df.name.str.contains(r'S|ST|\*|退', regex=True, na=False, case=False)]
    # 剔除涨停和跌停的股票
    df = df[df.price < df.up_limit]
    df = df[df.price > df.down_limit]
    # 实盘模式下，剔除停牌股
    if not gvar.is_backtest:
        df = df[df['status'].apply(lambda x: x not in PAUSE_STATUS_LIST)]
    
    # -------------------选股部分-------------------
    # 选择高股息股票(全市场前25%)
    df = df.sort_values('dv_ttm', ascending=False).head(round(0.25 * df.shape[0]))    
    # 选择PEG在指定范围的股票
    df = df[df.peg < PEG_UP]
    df = df[df.peg > PEG_DN]
    # 选择股价在指定范围内的股票
    df = df[df.price < PRICE_UP]
    df = df[df.price > PRICE_DN]

    # 选择市值最小的N个股票
    select_df = df.sort_values('total_mv', ascending=True).head(SELECT_NUM)
    gvar.select_list = select_df['ts_code'].tolist()
 
    log_info(f'[{today}]选股排序结果: {select_df}')
    log_info(f'[{today}]选中的股票列表: {gvar.select_list}')
                         

def select_stocks_and_trade(ContextInfo):
    '''
    选股和交易
    '''
    # 当前交易日
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    # 上一个交易日
    yestoday = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos-1), '%Y%m%d')
    
    
    # 检查是否在需要清仓的月份
    if datetime.strptime(today, '%Y%m%d').month in FILTER_MONTH_LIST:
        log_info(f'------------[{today}]在过滤月份之中------------')
        # 执行清仓
        sell_all_positions(ContextInfo)
        return
    
    # 若当前日期不是每周第WEEK_DAY个交易日，则不交易
    if today not in gvar.trading_date_list:
        return
        
    log_info(f'------------[{today}]为当周第{WEEK_DAY}个交易日，执行选股策略------------')
    
    # 行业冥灯过滤
    indu_filter_flag = False
    if len(JINX_INDU_LIST) > 0:
        # 回测当中一次性加载全部数据
        if gvar.is_backtest:
            # 申万行业的全部成分股信息
            if gvar.sw_cons_df is None:
                gvar.sw_code_name_dict, gvar.sw_cons_df = get_sw_cons_info()
                
            # 全部股票在均线之上的数据
            if gvar.above_df is None:
                start_date = pd.to_datetime(ContextInfo.start).strftime('%Y%m%d')
                end_date = pd.to_datetime(ContextInfo.end).strftime('%Y%m%d')
                # 由于要计算均线，所以要往前多取数据，将日期提前
                true_start_date = get_previous_nth_trading_date(ContextInfo, start_date, n=MA_LEN+1)
                gvar.above_df = calc_all_stock_above_ma(ContextInfo, true_start_date, end_date)
        else: 
            #实盘当中每日进行数据更新
            # 申万行业的全部成分股信息
            gvar.sw_code_name_dict, gvar.sw_cons_df = get_sw_cons_info()
            # 全部股票在均线之上的数据
            start_date = yestoday
            end_date = yestoday
            # 由于要计算均线，所以要往前多取数据，将日期提前
            true_start_date = get_previous_nth_trading_date(ContextInfo, start_date, n=MA_LEN+1)
            gvar.above_df = calc_all_stock_above_ma(ContextInfo, true_start_date, end_date)
        
        # 计算行业宽度
        indu_width_df = calc_industry_width_by_date(ContextInfo, yestoday)
        
        # 行业宽度最高的行业
        indu_code = indu_width_df['width'].idxmax()
        indu_width = indu_width_df['width'].max()
        
        indu_filter_flag = indu_code in JINX_INDU_LIST
    
    if indu_filter_flag:
        print(f'[{today}] 遇到行业冥灯[{gvar.sw_code_name_dict[indu_code]}({indu_code})]，行业宽度{indu_width:.2f}，空仓不交易...')
        gvar.select_list = []
    else:
        if len(JINX_INDU_LIST) > 0:
            print(f'[{today}] 当前 [{gvar.sw_code_name_dict[indu_code]}({indu_code})] 行业宽度最高：{indu_width:.2f}，可以开仓交易')
        # 按逻辑选择SELECT_NUM支股票
        select_stocks(ContextInfo)
    
    # 获取当前持仓
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    else:
        position_dict = gvar.strategy_position
    hold_list = list(position_dict.keys())
    
    log_info(f'当前持仓: {hold_list}')
    log_info(f'目标持仓: {gvar.select_list}')
    
    # 获取最新行情数据
    mkt_code_list = list(set(hold_list + gvar.select_list))
    if gvar.is_backtest:
        price_dict = ContextInfo.get_market_data_ex(fields=['open', 'close'], stock_code=mkt_code_list, period='1d', end_time=today,  
                                                count=1, dividend_type=ContextInfo.dividend_type, fill_data=True, subscribe=True)
    else:
        price_dict = ContextInfo.get_full_tick(mkt_code_list)
    
    # 卖出不在目标持仓内的股票
    sell_num = 0
    for code in hold_list:
        if code not in gvar.select_list:
            volume = position_dict[code]['volume']
            if gvar.is_backtest:
                price = price_dict[code]['close'].iloc[0]
            else:
                price = price_dict[code]['lastPrice']
                # 若在停牌状态则继续持有
                status = price_dict[code]['openInt']
                if status in PAUSE_STATUS_LIST:
                    log_info(f'[{code}]停牌，继续持有')
                    continue
                
            if volume > 0:
                sell_num += 1
                msg = f'卖出 [{code}] {volume} 股，最新价格: {price:.3f}'
                log_info(msg)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, 
                         PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            log_info(f'继续持有[{code}]')
    
    if not gvar.is_backtest and sell_num > 0:
        ttime.sleep(5) # 等待成交完成和账户更新
    
    # 拟买入的股票列表
    buy_list = [code for code in gvar.select_list if code not in hold_list]
    # 当前持仓数量
    if gvar.is_backtest:
        hold_num = len(get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION'))
    else:
        hold_num = len(hold_list) - sell_num
    # 买入数量
    buy_num = SELECT_NUM - hold_num
        
    if buy_num > 0:
        # 获取账户信息
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        log_info(f'账户可用资金: {account.m_dAvailable:.2f}')
        # 确定策略占用资金，由于费率、滑点、撤单再下单等影响，建议不要100%满仓
        if gvar.is_backtest:
            cash = 0.999 * account.m_dAvailable
            # 平均分配资金
            cash_per_code = cash / buy_num 
        else:
            # 实盘模式下，根据设置确定策略资金
            if ACCOUNT_MODE.upper() == 'MONEY':
                cash = 0.999 * ACCOUNT_MONEY
            else:
                cash = 0.999 * account.m_dBalance * min(abs(ACCOUNT_RATIO), 1.0)
            # 平均分配资金
            cash_per_code = cash / SELECT_NUM

        for code in buy_list[:buy_num]:
            if gvar.is_backtest:
                price = price_dict[code]['close'].iloc[0]
            else:
                price = price_dict[code]['lastPrice']
                
            # 若股价为空或为0
            if pd.isna(price) or (price < 1e-8):
                continue
                
            # 按手数取整
            volume = int(cash_per_code / price / 100) * 100
            
            if volume >= 100:
                msg = f'买入 [{code}] {volume} 股，最新价格: {price:.3f}'
                log_info(msg)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, 
                         PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)

def sell_all_positions(ContextInfo):
    '''
    清空所有持仓
    '''
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')

    # 获取当前持仓
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    else:
        position_dict = gvar.strategy_position

    # 如果当前持仓为空，则直接返回
    if len(position_dict.keys()) < 1:
        return

    log_info(f'************[{today}]执行清仓操作************')

    hold_list = list(position_dict.keys())
    log_info(f'[{today}]当前持仓: {hold_list}')
    log_info(f'[{today}]开始清仓操作...')

    # 获取行情价格数据
    if gvar.is_backtest:
        price_dict = ContextInfo.get_market_data_ex(fields=['open', 'close'], stock_code=hold_list, period='1d', end_time=today,
                                                count=1, dividend_type=ContextInfo.dividend_type, fill_data=True, subscribe=True)
    else:
        price_dict = ContextInfo.get_full_tick(hold_list)

    # 卖出所有持仓
    for code in hold_list:
        volume = position_dict[code]['volume']
        if gvar.is_backtest:
            price = price_dict[code]['close'].iloc[0]
        else:
            price = price_dict[code]['lastPrice']
            # 若在停牌状态则继续持有，跳过
            status = price_dict[code]['openInt']
            if status in PAUSE_STATUS_LIST:
                log_info(f'[{code}]停牌，清仓跳过，继续持有')
                continue

        if volume > 0:
            msg = f'清仓卖出 [{code}] {volume} 股，最新价格: {price:.3f}'
            log_info(msg)
            uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, code,
                     PRTYPE_OPPOSITEBEST, -1, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)

    log_info(f'************[{today}]清仓操作完成************')
                        
                        
def calc_all_stock_above_ma(ContextInfo, start_date, end_date):
    """
    计算指定日期范围内全部股票是否在均线之上
    """
    stime = datetime.now()
    # 全部沪深A股
    code_list = ContextInfo.get_stock_list_in_sector('沪深A股')
    
    if gvar.is_backtest:
        print(f'正在计算全部沪深A股{len(code_list)}支股票{start_date}~{end_date}的均线数据，较为耗时(2~10min)，回测期间只需计算一次，请耐心等待...')
    else:
        print(f'正在计算全部沪深A股{len(code_list)}支股票{start_date}~{end_date}的均线数据，较为耗时(2~10min)，请耐心等待...')
    # 获取历史价格数据
    price_dict = ContextInfo.get_market_data_ex(fields=['close'], stock_code=code_list, period='1d', 
                                                start_time=start_date, end_time=end_date, 
                                                dividend_type='back_ratio', fill_data=True, subscribe=True)
    price_df = pd.DataFrame({code: df['close'] for code, df in price_dict.items() if df.shape[0]>0})
    price_df = price_df.sort_index().fillna(method='ffill')
    # 计算均线数据
    ma_df = price_df.rolling(MA_LEN).mean()
    # 股价是否在均线之上
    above_df = price_df > ma_df
    etime = datetime.now()
    print(f'计算完毕，耗时 {(etime-stime).seconds} s')
    return above_df
        
        
def calc_industry_width_by_date(ContextInfo, dt):
    """
    计算指定日期的行业宽度
    参数: dt: 日期, 格式为'YYYYMMDD' 
    返回: Dataframe，行业宽度数据
    """
    # 申万行业的全部成分股信息
    sw_cons_df = gvar.sw_cons_df.copy()
    # 当前日期在正常交易的全部沪深A股
    daily_df = get_daily_basic_by_date(dt, fields='ts_code,name')
    daily_df = daily_df[~daily_df['ts_code'].str.endswith('BJ')]
    # 获取基本信息：上市日期
    bak_df = get_bak_basic_by_date(dt, fields='ts_code,list_date')
    # 合并数据
    daily_df = pd.merge(daily_df, bak_df, on='ts_code', how='inner')
    # 计算上市天数
    daily_df = daily_df[daily_df['list_date']>='19900101'] #去除日期异常的股票
    dt_obj = pd.to_datetime(dt, format='%Y%m%d')
    daily_df['list_date'] = pd.to_datetime(daily_df['list_date'], format='%Y%m%d')
    daily_df['list_days'] = daily_df['list_date'].apply(lambda x: (dt_obj - x).days + 1)
    # 上市天数要足够计算均线
    daily_df = daily_df[daily_df['list_days'] >= 2*MA_LEN]
    # 筛选对应的成分股信息
    select_idx = (sw_cons_df['in_date'] <= dt) & ((sw_cons_df['out_date'] > dt) | pd.isna(sw_cons_df['out_date']))
    df = sw_cons_df[select_idx]
    df = df[df.code.isin(daily_df.ts_code.tolist())]
    df = df.sort_values(by=['code','in_date']).drop_duplicates(subset=['code'], keep='last')
    # 当日股价在均线之上的数据
    above_srs = gvar.above_df.loc[dt].copy()
    df = pd.merge(df, pd.DataFrame(above_srs).rename(columns={dt:'above'}), left_on='code', right_index=True, how='inner')
    # 计算行业宽度
    indu_df = df[['sw_code', 'above']].dropna(subset=['above'])
    indu_width_df = 100 * indu_df.groupby('sw_code').sum() / indu_df.groupby('sw_code').count()
    indu_width_df = indu_width_df.fillna(0).rename(columns={'above':'width'})
    
    return indu_width_df
    
    
def get_sw_cons_info():
    """
    获取申万一级行业全部的成分股信息
    """
    # 获取申万一级行业列表
    industry_df = pro.index_classify(level='L1', src='SW2021')
    # 申万行业代码名称字典数据
    sw_code_name_dict = industry_df.set_index('index_code')['industry_name'].to_dict()
    # 获取所有行业的全部成分股信息
    df_list = [pro.index_member_all(l1_code=v, fields='ts_code,name,l1_code,l1_name,in_date,out_date')
               for v in industry_df['index_code'].tolist()]
    all_cons_df = pd.concat(df_list, ignore_index=True).sort_values('ts_code').reset_index(drop=True)
    all_cons_df = all_cons_df.rename(columns={'ts_code':'code','l1_code':'sw_code','l1_name':'sw_name'})
    return sw_code_name_dict, all_cons_df
    
    
def get_previous_nth_trading_date(ContextInfo, date, n=1):
    '''
    获取日期date(可能为非交易日)往前的第n个交易日
    n=1：上一个交易日，如果date是周末，则上一个交易日是周五；
    n=2：往前的第2个交易日，也就是上一个交易日的上一个交易日。
    '''
    
    if n < 1:
        return date
    
    # 获取完整的交易日序列
    date_list = ContextInfo.get_market_data_ex(fields=['close'], stock_code=['000300.SH'], period='1d', 
                end_time=date, count=n+1, dividend_type='none')['000300.SH'].index.tolist()
    
    # 如果date是交易日
    if date == date_list[-1]:
        previous_date = date_list[0]
    else:
        previous_date = date_list[1]
    
    return previous_date
    

def get_bak_basic_by_date(dt, fields='ts_code,name', retry_count=300, pause_seconds=2):
    """
    获取指定日期的股票名称、上市日期、净利润增长率等数据
    参数: dt: 日期, 格式为'YYYYMMDD' 
    返回: Dataframe，股票名称数据
    """
    current_dt = dt
    for _ in range(retry_count):
        try:
            # 获取股票名称数据
            df = pro.bak_basic(trade_date=current_dt, fields=fields)
            
            if (df is not None) and (df.shape[0] > 0):
                return df
            else:
                # 往前推一天，再重新取数据，直到有数据为止
                current_dt = (datetime.strptime(current_dt, '%Y%m%d').date() - timedelta(days=1)).strftime('%Y%m%d')
        except Exception as e:
            log_info(f'获取数据异常或超限,{pause_seconds}秒后重试，原因: {str(e)}')
            ttime.sleep(pause_seconds)
    raise ValueError(f'获取数据超过最大重试次数{retry_count}, 暂停策略, 请稍后重新运行！')


def get_daily_basic_by_date(dt, fields='ts_code,total_mv', retry_count=300, pause_seconds=2):
    """
    获取指定日期的股票市值、分红率、市盈率等数据
    参数: dt: 日期, 格式为'YYYYMMDD' 
    返回: Dataframe，股票市值数据
    """
    current_dt = dt
    for _ in range(retry_count):
        try:
            # 获取市值数据
            df = pro.daily_basic(trade_date=current_dt, fields=fields)
            
            if (df is not None) and (df.shape[0] > 0):
                return df
            else:
                # 往前推一天，再重新取数据，直到有数据为止
                current_dt = (datetime.strptime(current_dt, '%Y%m%d').date() - timedelta(days=1)).strftime('%Y%m%d')
        except Exception as e:
            log_info(f'获取数据异常或超限,{pause_seconds}秒后重试，原因: {str(e)}')
            ttime.sleep(pause_seconds)
    raise ValueError(f'获取数据超过最大重试次数{retry_count}, 暂停策略, 请稍后重新运行！')
    

def get_stock_limit_price_by_date(dt, fields='ts_code,up_limit,down_limit', retry_count=300, pause_seconds=2):
    """
    获取指定日期的股票涨跌停价格数据
    参数: dt: 日期, 格式为'YYYYMMDD' 
    返回: Dataframe，股票涨跌停价格数据
    """
    current_dt = dt
    for _ in range(retry_count):
        try:
            # 获取涨跌停价格数据
            df = pro.stk_limit(trade_date=current_dt, fields=fields)
            
            if (df is not None) and (df.shape[0] > 0):
                return df
            else:
                # 往前推一天，再重新取数据，直到有数据为止
                current_dt = (datetime.strptime(current_dt, '%Y%m%d').date() - timedelta(days=1)).strftime('%Y%m%d')
        except Exception as e:
            log_info(f'获取数据异常或超限,{pause_seconds}秒后重试，原因: {str(e)}')
            ttime.sleep(pause_seconds)
    raise ValueError(f'获取数据超过最大重试次数{retry_count}, 暂停策略, 请稍后重新运行！')
    
    
def get_week_nth_trading_date(ContextInfo, start_date, end_date, n=1):
    """
    获取从start_date到end_date期间每周的第n个交易日
    如果该周交易日数少于n，则返回这周最后一个交易日
    """
    # 获取完整的交易日序列
    df = pro.trade_cal(exchange='SSE', start_date=start_date, end_date=end_date, is_open=1)
    
    # 将日期字符串转换为datetime对象便于处理
    date_df = df.rename(columns={'cal_date':'date_str'})[['date_str']]
    date_df['date_obj'] = pd.to_datetime(date_df['date_str'], format='%Y%m%d')
    date_df = date_df.sort_values('date_str')
    
    # 计算每个日期所在周的周一日期，作为唯一的周标识符
    date_df['week_start'] = date_df['date_obj'].apply(lambda x: x - pd.Timedelta(days=x.weekday()))
    
    # 按周分组（使用周一日期作为分组键），获取每周的第n个交易日或最后一个交易日
    result_date_list = []
    for week_start, group in date_df.groupby('week_start'):
        if len(group) >= n:
            # 如果该周交易日数大于等于n，取第n个交易日
            result_date_list.append(group.sort_values(by='date_obj').iloc[n-1]['date_str'])
        else:
            # 如果该周交易日数小于n，取该周最后一个交易日
            result_date_list.append(group.sort_values(by='date_obj').iloc[-1]['date_str'])
    
    return result_date_list


def is_trading_time():
    '''
    判断当前时间是否是交易时间
    '''
    # 获取当前时间
    now_time = datetime.now().time()
    # 早盘交易时间
    morning_start = time(9, 30)
    morning_end = time(11, 30)
    # 午盘交易时间
    afternoon_start = time(13, 00)
    afternoon_end = time(15, 00)
    # 判断当前时间是否是交易时间
    if (morning_start <= now_time < morning_end) or (afternoon_start <= now_time < afternoon_end):
        return True
    else:
        return False
    

def log_info(message):
    '''
    日志信息输出函数
    回测模式: 只打印信息，不写入日志文件
    实盘模式: 打印信息，并写入日志文件
    '''

    print(message)
    
    # 如果是实盘模式，同时写入日志文件
    if (not gvar.is_backtest) and (gvar.tradelog_file is not None):
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            log_message = f'[{timestamp}] {message}\n'
            
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write(log_message)
        except Exception as e:
            print(f'写入日志失败: {e}')


def init_strategy_files():
    '''
    初始化策略相关文件
    '''
    if gvar.is_backtest:
        return

    # 创建策略文件夹
    gvar.strategy_folder = os.path.join(STRATEGY_PATH, STRATEGY_NAME)
    if not os.path.exists(gvar.strategy_folder):
        os.makedirs(gvar.strategy_folder)
    
    # 设置文件路径
    gvar.position_file = os.path.join(gvar.strategy_folder, 'position.json')
    gvar.tradelog_file = os.path.join(gvar.strategy_folder, 'tradelog.txt')
    

def load_strategy_position():
    '''
    从文件加载策略持仓
    '''
    if gvar.is_backtest:
        gvar.strategy_position = {}
        return
        
    if os.path.exists(gvar.position_file):
        try:
            with open(gvar.position_file, 'r', encoding='utf-8') as f:
                gvar.strategy_position = json.load(f)
            log_info(f'加载策略持仓成功: {gvar.strategy_position}')
        except Exception as e:
            log_info(f'加载策略持仓失败: {e}')
            gvar.strategy_position = {}
    else:
        log_info('策略持仓文件不存在，初始化持仓为空')
        gvar.strategy_position = {}


def save_strategy_position():
    '''
    保存策略持仓到文件
    '''
    if gvar.is_backtest:
        return
        
    try:
        with open(gvar.position_file, 'w', encoding='utf-8') as f:
            json.dump(gvar.strategy_position, f)
        log_info(f'保存策略持仓成功: {gvar.strategy_position}')
    except Exception as e:
        log_info(f'保存策略持仓失败: {e}')


def verify_and_update_position():
    '''
    可能存在人工干预策略的情况，导致策略持仓与实际账户持仓不一致，
    校验并更新策略持仓数据，解决策略持仓与实际账户持仓不一致的问题。
    '''
    if gvar.is_backtest:
        return
    
    log_info('开始校验策略持仓与实际账户持仓...')
    
    # 获取实际账户持仓
    position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
    position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: p.m_nVolume for p in position_list}

    log_info(f'实际账户持仓: {position_dict}')
    log_info(f'策略持仓文件记录: {gvar.strategy_position}')
    
    # 校验和更新策略持仓
    del_code_list = []
    for code, pos_info in gvar.strategy_position.items():
        # 如果实际账户中不存在该证券，则从策略持仓中删除
        if code not in position_dict.keys():
            del_code_list.append(code)
            log_info(f'实际账户中不存在证券 {code}，从策略持仓中删除')
            continue
        
        # 如果策略持仓量超过实际账户持仓量，则以实际账户为准
        if pos_info['volume'] > position_dict[code]:
            gvar.strategy_position[code]['volume'] = position_dict[code]
            log_info(f"证券 {code} 策略持仓量 {pos_info['volume']} 超过实际账户持仓量 {position_dict[code]}，以实际账户为准")
        else:
            log_info(f"证券 {code} 策略持仓量 {pos_info['volume']} 小于等于实际账户持仓量 {position_dict[code]}，保持不变")
    
    # 从策略持仓中删除不在实际账户中的证券
    for code in del_code_list:
        del gvar.strategy_position[code]

    # 保存更新后的策略持仓到文件
    save_strategy_position()
    log_info(f'校验后的策略持仓: {gvar.strategy_position}')
    log_info('策略持仓校验和更新完成') 


def handle_history_orders(ContextInfo):
    '''
    检查历史订单，处理程序意外中断后重启策略的情况
    '''
    if gvar.is_backtest:
        return
        
    log_info('检查历史订单...')
    
    # 获取当前委托信息，只会出现当日的策略委托单
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        log_info('没有发现本策略相关的历史委托单')
        return
    
    # 当前策略启动的时间字符串
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')

    # 获取在本次程序启动前的就存在，并且目前仍未结束的委托单，对其全部进行撤单
    for order in order_list:
        # 如果委托单的下单时间在当前策略启动时间之后，则跳过
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str >= stg_time_str:
            continue
        # 如果委托单仍未结束，则撤单
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            order_id = order.m_strOrderSysID
            code = order.m_strInstrumentID + '.' + order.m_strExchangeID
            cancel(order_id, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
            log_info(f'撤销历史订单: [委托ID]{order_id} [代码]{code} [状态]{order.m_nOrderStatus}')
    
    log_info('历史订单检查和处理完成')


def handle_pending_orders(ContextInfo):
    '''
    处理未全部成交的委托，如果发现超时委托，则进行撤单
    '''
    # 如果是回测模式，不需要检查订单
    if gvar.is_backtest:
        return

    if not is_trading_time():
        return
    
    # 获取当前策略委托信息，使用策略名称过滤
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return

    # 获取当前策略启动的时间字符串
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    now_time_str = datetime.now().strftime('%H%M%S')
    
    # 筛选需要进行撤单的委托单
    for order in order_list:
        # 如果委托单的下单时间在当前策略启动时间之前，则跳过
        order_time_str = order.m_strInsertDate + order.m_strInsertTime
        if order_time_str < stg_time_str:
            continue
        # 如果委托单已在撤单中，则跳过
        if order.m_strOrderSysID in gvar.canceling_order_id_list:
            continue
        
        # 如果委托单状态为未全部成交状态并且超时，则进行撤单
        if order.m_nOrderStatus in [ORDER_STATUS['WAIT_REPORTING'], ORDER_STATUS['REPORTED'], ORDER_STATUS['PART_SUCC']]:
            interval = datetime.strptime(now_time_str, '%H%M%S') - datetime.strptime(order.m_strInsertTime, '%H%M%S')
            # 如果委托单下单时间超过ORDER_TIMEOUT秒，则进行撤单
            if interval.total_seconds() > ORDER_TIMEOUT:
                code = order.m_strInstrumentID + '.' + order.m_strExchangeID
                gvar.canceling_order_id_list.append(order.m_strOrderSysID)
                cancel(order.m_strOrderSysID, ACCOUNT_ID, ACCOUNT_TYPE, ContextInfo)
                log_info(f'发现超时委托: [委托ID]{order.m_strOrderSysID} [证券]{code} [状态]{order.m_nOrderStatus} [已下单]{interval.total_seconds()}秒')


def handle_canceling_orders(ContextInfo):
    '''
    处理等待撤单成功的委托，重新下单未成交部分
    '''
    if gvar.is_backtest or (not gvar.canceling_order_id_list):
        return
    
    if not is_trading_time():
        return

    log_info(f'待处理 {len(gvar.canceling_order_id_list)} 个等待撤单成功的委托')
    
    # 获取当前策略委托信息，使用策略名称过滤
    order_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ORDER', STRATEGY_NAME)
    if not order_list:
        return
        
    canceling_order_id_list = gvar.canceling_order_id_list

    # 筛选已经撤单成功的委托单，重新下单未成交部分
    for order in order_list:
        order_id = order.m_strOrderSysID
        if order_id not in canceling_order_id_list:
            continue
        # 如果委托单仍未撤单成功，则跳过
        if order.m_nOrderStatus not in [ORDER_STATUS['PART_CANCELED'], ORDER_STATUS['CANCELED']]:
            continue
        
        # 撤单成功，重新进行委托
        gvar.canceling_order_id_list.remove(order_id)
        code = order.m_strInstrumentID + '.' + order.m_strExchangeID
        # 剩余委托量 = 委托原始量 - 已成交量
        remaining_volume = order.m_nVolumeTotalOriginal - order.m_nVolumeTraded 
        uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')

        if order.m_nOffsetFlag == ORDER_DIRECTION['BUY']:
            remaining_volume = int(remaining_volume / 100) * 100
        else:
            remaining_volume = -1 * int(remaining_volume / 100) * 100

        if remaining_volume >= 100:
            msg = f'委托 {order_id} 撤单成功，重新下单买入 [{code}] {remaining_volume} 份'
            log_info(msg)
            passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        elif remaining_volume <= -100:
            msg = f'委托 {order_id} 撤单成功，重新下单卖出 [{code}] {abs(remaining_volume)} 份'
            log_info(msg)
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, PRTYPE_OPPOSITEBEST, -1, abs(remaining_volume), STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            msg = f'委托 {order_id} 撤单成功，但剩余数量小于100份，无需操作'
            log_info(msg)


def deal_callback(ContextInfo, dealInfo):
    '''
    成交回报回调函数，委托成交后系统会自动调用该函数，更新策略持仓
    注意点1：一个委托单可能分多次成交
    注意点2：利用deal对象的投资备注m_strRemark属性，可以判断是否是策略委托的成交
    注意点3：策略程序重启后，柜台有可能重新发送当日成交回报，要注意根据时间进行过滤
    '''
    if gvar.is_backtest:
        return
    
    # 如果投资备注不是本策略的，则跳过
    if dealInfo.m_strRemark.strip().split('_')[0] != STRATEGY_NAME:
        return

    # 获取当前策略启动的时间字符串
    stg_time_str = gvar.stg_start_dt.strftime('%Y%m%d%H%M%S')
    # 如果成交时间在当前策略启动时间之前，则跳过
    deal_time_str = dealInfo.m_strTradeDate + dealInfo.m_strTradeTime
    if deal_time_str < stg_time_str:
        return

    try:
        # 成交信息
        code = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
        direction = 'BUY' if dealInfo.m_nOffsetFlag == ORDER_DIRECTION['BUY'] else 'SELL'
        log_info(f'收到成交回报: [代码]{code} [方向]{direction} [数量]{dealInfo.m_nVolume} [价格]{dealInfo.m_dPrice} [成交ID]{dealInfo.m_strTradeID}')
        
        # 更新策略持仓
        update_strategy_position(code, direction, dealInfo.m_nVolume)

    except Exception as e:
        log_info(f'deal_callback处理异常: {e}')


def update_strategy_position(code, direction, volume):
    '''
    更新策略持仓
    '''
    if gvar.is_backtest:
        return
        
    if code not in gvar.strategy_position:
        gvar.strategy_position[code] = {'volume': 0}
    
    old_volume = gvar.strategy_position[code]['volume']
    if direction.upper() == 'BUY':
        gvar.strategy_position[code]['volume'] += volume
    else:
        gvar.strategy_position[code]['volume'] -= volume
        
    new_volume = gvar.strategy_position[code]['volume']
    log_info(f'更新持仓: {code}, {direction}, 数量: {volume}, 原持仓: {old_volume}, 新持仓: {new_volume}')
        
    # 如果持仓为0，从字典中删除
    if new_volume <= 0:
        del gvar.strategy_position[code]
        log_info(f'持仓为0，从持仓字典中删除: {code}')
        
    # 保存策略持仓到文件
    save_strategy_position()









