#encoding:gbk
'''
策略：ETF效率动量轮动策略V2（回测实盘一体版）
开发者：公众号【量化君也】
微信WeChat：quantman01
风险提示：市场有风险，投资需谨慎。
所有策略思路和策略源码仅供参考和学习，不构成投资建议，
策略回测仅代表历史收益，不代表未来收益。
实盘轮动卖出：单笔卖出股数不超过 min(柜台可卖, 策略记录, 初始资金预算在当前价下的最大整手股数)；回测仍按账户持仓全量卖出轮动标的。
'''
import os
import json
import numpy as np
import pandas as pd
import time as ttime
from datetime import datetime, time, timedelta
from sklearn.linear_model import LinearRegression

# ===========参数设置==================
# 资金账号，填写自己的股票资金账号
ACCOUNT_ID = '162011872'
# 账号类型：股票
ACCOUNT_TYPE = 'STOCK'
# 总仓位模式：打算用多少钱跑这个策略，可选值为MONEY和RATIO
# MONEY-按固定金额，不会随着账户资金变化而变化
# RATIO-按占整个账户的比例，会随着账户资金变化而变化
ACCOUNT_MODE = 'MONEY'
# 按固定金额配置总仓位；仅在「本轮无卖出、需首次买入」时使用。正常轮动时买入资金=本轮卖出参考市值（与卖出相当）
ACCOUNT_MONEY = 100000 # 1万元
# 按固定比例配置总仓位，ACCOUNT_MODE为RATIO时有效
ACCOUNT_RATIO = 1 # 占整个账户资金的30%，数值在0~1.0之间
# 策略进行交易的时间，格式为HH:MM:SS，必须在交易时间段内
STRATEGY_TRADETIME = '09:45:00' # 09:45:00开始交易
# 订单超时时间，单位为秒
ORDER_TIMEOUT = 15  # 超过15秒未成交的订单，自动撤单再重新下单
# 实盘首次：仅挂第N档限价（买=卖N价，卖=买N；N=3 即卖三/买三），不向卖二买二退档；该档无效则首单直接用对方最优价。
# 超时仍未全部成交则撤单，重单仅用对方最优价 PR_TYPE=14（QMT 下为对手一档，非交易所市价单）。
LIMIT_BOOK_LEVEL = 3
# 策略相关文件的存储路径，策略持仓文件、交易日志文件等都保存在这个路径下
STRATEGY_PATH = r'D:\迅投QMT实盘交易端\python'  # 请修改为自己的路径
# 券商禁止本地文件读写时设为 True（不写日志文件、不读写持仓文件，持仓改为从柜台接口实时获取）
BROKER_FORBIDS_FILE_IO = True
# 策略名称，一旦开启实盘之后，策略名称不要随意修改，不然无法识别策略持仓文件
# 策略名称中可以包含中文和英文，但不要包含下划线、空格等特殊字符
STRATEGY_NAME = 'ETF效率动量轮动策略V2'
# 候选池ETF列表
CODE_LIST = [
    '510880.SH',  # 红利ETF，代表价值
    '159949.SZ',  # 创业板ETF，代表成长
    '513100.SH',  # 纳指ETF，代表外盘
    '518880.SH'   # 黄金ETF，代表商品
]
# 动量和效率系数计算长度
N_DAYS = 20
# 选入ETF数目
SELECT_NUM = 1
# 动量上限阈值：排名第一的ETF若动量超过此值视为过热（易回调），改为买入排名第二的ETF；设为 None 或足够大的数则关闭此逻辑
MOMENTUM_CEILING = 15
# 单只ETF动量上限（覆盖上面的默认值）：513100纳指9，518880黄金18，159949创业板20；未列出的用 MOMENTUM_CEILING
MOMENTUM_CEILING_BY_CODE = {
    '513100.SH': 9,
    '518880.SH': 18,
    '159949.SZ': 20,
}

# ===========全局变量==================
# 全局变量
class GlobalVariable(object):
    pass
gvar = GlobalVariable()
gvar.stg_start_dt = None  # 本次策略程序启动的日期时间
gvar.is_backtest = True  # 是否为回测模式
gvar.strategy_folder = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\ETF效率动量轮动策略V2'  # 策略文件夹路径
gvar.position_file = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\ETF效率动量轮动策略V2\position.json'  # 持仓文件路径
gvar.tradelog_file = r'D:\迅投QMT实盘交易端_一创证券版\userdata\users\ETF效率动量轮动策略V2\tradelog.txt'  # 交易日志文件路径
gvar.quick_trade = 0 # passorder函数的快速下单模式，0-否，1-是
gvar.strategy_position = {}  # 策略持仓
gvar.canceling_order_id_list = [] # 用于存储需待撤单成功的委托单ID，防止重复撤单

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


def _book_level_price(tick, is_buy, level):
    '''
    只取第 level 档一口价，不向其它档位退让：买用 askPrice[level-1]（卖N），卖用 bidPrice[level-1]（买N）。
    无效则返回 None，由上层改对方最优价。
    '''
    if not tick or not isinstance(tick, dict):
        return None
    arr = tick.get('askPrice') if is_buy else tick.get('bidPrice')
    if arr is None:
        return None
    try:
        n = len(arr)
        if n == 0 or level < 1:
            return None
        j = min(level - 1, n - 1)
        if j < 0:
            return None
        p = arr[j]
        pf = float(p)
        if pf > 0:
            return round(pf, 3)
    except (TypeError, ValueError, IndexError):
        return None
    return None


def _live_limit_or_opposite(ContextInfo, code, is_buy, tick):
    '''
    实盘：仅 LIMIT_BOOK_LEVEL 一档限价；无效则对方最优价；涨跌停夹紧。
    返回 (prtype, price_arg) 供 passorder 使用。
    '''
    px = _book_level_price(tick, is_buy, LIMIT_BOOK_LEVEL)
    if px is None or px <= 0:
        return PRTYPE_OPPOSITEBEST, -1
    try:
        det = ContextInfo.get_instrumentdetail(code)
        if det and isinstance(det, dict):
            if is_buy:
                up = det.get('UpStopPrice')
                if up is not None:
                    upf = float(up)
                    if upf > 0 and px > upf:
                        px = round(upf, 3)
            else:
                dn = det.get('DownStopPrice')
                if dn is not None:
                    dnf = float(dn)
                    if dnf > 0 and px < dnf:
                        px = round(dnf, 3)
    except Exception:
        pass
    return PRTYPE_FIXED, px


def _live_initial_budget_cash():
    '''与 execute_rotation_trade 中「无卖出时首次买入」资金口径一致（不含与可用资金取 min）。'''
    if ACCOUNT_MODE.upper() == 'MONEY':
        return 0.999 * float(ACCOUNT_MONEY)
    try:
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        bal = float(getattr(account, 'm_dBalance', 0) or 0)
        return 0.999 * bal * min(abs(float(ACCOUNT_RATIO)), 1.0)
    except Exception:
        return 0.999 * float(ACCOUNT_MONEY)


def _live_max_shares_for_initial_budget(price):
    '''初始资金预算在当前价下最多对应股数（向下整百）。'''
    p = float(price)
    if p <= 0:
        return 0
    return int(_live_initial_budget_cash() / p / 100.0) * 100


def init(ContextInfo):
    '''
    策略初始化函数
    '''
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

        # 定时执行ETF轮动策略，在设定的时间执行一次
        ContextInfo.run_time('execute_rotation_trade', '1nDay', stg_run_time)
        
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
    
    # 当前日期
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    log_info(f'------------{today}------------')
    
    # 执行ETF轮动交易
    execute_rotation_trade(ContextInfo)


def calculate_etf_scores(ContextInfo):
    '''
    计算候选池所有ETF的动量得分
    '''
    # 当前交易日
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    # 上一个交易日
    previous_date = get_previous_nth_trading_date(ContextInfo, today) 

    # 获取ETF的历史价格数据
    price_dict = ContextInfo.get_market_data_ex(fields=['open','high','low','close'], stock_code=CODE_LIST, period='1d', end_time=previous_date, 
                                                count=N_DAYS, dividend_type='back', fill_data=False, subscribe=False)
    
    score_df = pd.DataFrame(np.nan, index=CODE_LIST, columns=['score', 'momentum'])

    for code in score_df.index:
        try:
            df = price_dict[code]  
            
            if (df is None) or (df.shape[0] < N_DAYS):
                continue
            
            # 价格中枢
            df['pivot'] = (df['open'] + df['high'] + df['low'] + df['close']) / 4.0
            
            # 动量（斜率过大易回调，用阈值过滤）
            momentum = 100 * np.log(df['pivot'].iloc[-1] / df['pivot'].iloc[0])
            
            # 效率系数
            direction = abs(np.log(df['pivot'].iloc[-1]) - np.log(df['pivot'].iloc[0]))
            volatility = np.log(df['pivot']).diff().abs().sum()
            efficiency_ratio = direction / volatility if volatility > 0 else np.nan
            
            # ETF动量得分 = 动量 x 效率系数
            score = momentum * efficiency_ratio
            score_df.loc[code, 'score'] = score
            score_df.loc[code, 'momentum'] = momentum
            
            print(f'[{code}] 动量: {momentum:.2f}, 效率系数: {efficiency_ratio:.2f}, 得分: {score:.2f}')
        except Exception as e:
            print(f'[{code}] 得分计算遇到错误: {str(e)}')

    # 分数从大到小排列
    score_df = score_df.dropna(subset=['score']).sort_values(by='score', ascending=False)
    ranked_list = score_df.index.tolist()

    # 动量上限逻辑：第一名动量超过该标的阈值则视为过热，改买第二名（不同ETF可设不同上限）
    first_code = ranked_list[0]
    ceiling = MOMENTUM_CEILING_BY_CODE.get(first_code, MOMENTUM_CEILING)
    if (ceiling is not None and len(ranked_list) >= 2 and
            score_df.loc[first_code, 'momentum'] > ceiling):
        gvar.select_list = ranked_list[1:1 + SELECT_NUM]
        log_info(f'第一名[{first_code}]动量{score_df.loc[first_code, "momentum"]:.2f}超过阈值{ceiling}，改为买入第二名: {gvar.select_list}')
    else:
        gvar.select_list = ranked_list[:SELECT_NUM]
 
    print(f'[{today}]得分排序结果: {score_df}')
    print(f'[{today}]选中的ETF: {gvar.select_list}')


def execute_rotation_trade(ContextInfo):
    '''
    执行轮动交易
    '''
    today = timetag_to_datetime(ContextInfo.get_bar_timetag(ContextInfo.barpos), '%Y%m%d')
    
    # 计算候选池所有ETF的动量得分并选择前SELECT_NUM个ETF
    calculate_etf_scores(ContextInfo)
    
    # 获取当前持仓（实盘在禁止文件IO时直接从柜台获取，否则使用策略内存持仓）
    if gvar.is_backtest:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    elif BROKER_FORBIDS_FILE_IO:
        position_list = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        position_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: {'volume': p.m_nCanUseVolume} for p in position_list}
    else:
        position_dict = gvar.strategy_position
    hold_list = list(position_dict.keys())
    
    log_info(f'当前持仓: {hold_list}')
    log_info(f'目标持仓: {gvar.select_list}')
    
    # 实盘：柜台可卖数量（用于与本策略持仓取 min，避免多记策略仓时废单）
    acct_vol_dict = {}
    if not gvar.is_backtest:
        pl_acct = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
        acct_vol_dict = {p.m_strInstrumentID + '.' + p.m_strExchangeID: p.m_nCanUseVolume for p in pl_acct}
    
    # 获取最新行情数据（只需候选池，只卖策略池内的ETF）
    if gvar.is_backtest:
        price_dict = ContextInfo.get_market_data_ex(fields=['open', 'close'], stock_code=CODE_LIST, period='1d', end_time=today,  
                                                count=1, dividend_type=ContextInfo.dividend_type, fill_data=True, subscribe=True)
    else:
        price_dict = ContextInfo.get_full_tick(CODE_LIST)
    
    # 只卖出策略池内、且不在目标持仓内的ETF；非策略池持仓保留不卖。
    # 仅卖出本策略成交回报累计的仓位（gvar.strategy_position），不卖出手工或其它策略买入的同名标的。
    sell_volume = 0
    sell_notional = 0.0  # 本轮卖出参考市值（量×价），用于买入资金与卖出对齐
    for code in hold_list:
        if code not in CODE_LIST:
            log_info(f'[{code}] 非策略池持仓，保留')
            continue
        if code not in gvar.select_list:
            if code not in price_dict or price_dict[code] is None:
                log_info(f'跳过卖出 [{code}]：无行情数据')
                continue
            if gvar.is_backtest:
                volume = position_dict[code]['volume']
                price = price_dict[code]['close'].iloc[0]
            else:
                strategy_vol = int((gvar.strategy_position.get(code) or {}).get('volume', 0) or 0)
                if strategy_vol <= 0:
                    log_info(f'[{code}] 无本策略持仓记录，不卖出（可能为手工或其它策略建仓）')
                    continue
                acct_vol = int(acct_vol_dict.get(code, 0) or 0)
                volume = min(acct_vol, strategy_vol)
                if volume <= 0:
                    log_info(f'[{code}] 本策略可卖数量为 0，跳过卖出')
                    continue
                price = price_dict[code]['lastPrice']
                cap = _live_max_shares_for_initial_budget(float(price))
                if cap < 100:
                    log_info(f'[{code}] 初始资金预算@{float(price):.3f} 不足一手，跳过卖出')
                    continue
                if volume > cap:
                    log_info(f'[{code}] 实盘卖出按初始资金上限截断: {volume} -> {cap} 股')
                    volume = cap

            if volume > 0:
                sell_volume += volume
                try:
                    sell_notional += float(volume) * float(price)
                except (TypeError, ValueError):
                    pass
                if gvar.is_backtest:
                    pr_sell, px_sell = PRTYPE_OPPOSITEBEST, -1
                    way = '回测对手价'
                else:
                    pr_sell, px_sell = _live_limit_or_opposite(ContextInfo, code, False, price_dict[code])
                    way = f'限价{px_sell:.3f}(仅买{LIMIT_BOOK_LEVEL}档)' if pr_sell == PRTYPE_FIXED else '对方最优价'
                msg = f'卖出 [{code}] {volume} 份，现价参考:{price:.3f} 委托:{way}'
                log_info(msg)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, code,
                         pr_sell, px_sell, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        else:
            log_info(f'继续持有[{code}]')
    
    if not gvar.is_backtest and sell_volume > 0:
        ttime.sleep(2) # 等待成交完成和账户更新
    
    # 买入目标持仓的ETF
    buy_list = [code for code in gvar.select_list if code not in hold_list]
        
    if len(buy_list) > 0:
        # 获取账户信息
        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]
        # 买入资金：本轮有卖出时与卖出参考市值对齐（留一点费率余量）；无卖出时（如首次建仓）用 MONEY/RATIO
        avail = getattr(account, 'm_dAvailable', 0) or 0
        if sell_notional > 0:
            cash = 0.999 * sell_notional
            if not gvar.is_backtest:
                cash = min(cash, 0.999 * float(avail))
            log_info(f'本轮卖出参考市值约 {sell_notional:.2f} 元，用于买入资金约 {cash:.2f} 元')
        else:
            if gvar.is_backtest:
                cash = 0.999 * float(avail)
            else:
                if ACCOUNT_MODE.upper() == 'MONEY':
                    cash = 0.999 * ACCOUNT_MONEY
                else:
                    cash = 0.999 * getattr(account, 'm_dBalance', 0) * min(abs(ACCOUNT_RATIO), 1.0)
                cash = min(cash, 0.999 * float(avail))
            log_info(f'本轮无卖出，买入按备用资金约 {cash:.2f} 元（MONEY/RATIO/可用）')
        cash_per_code = cash / len(buy_list)

        for code in buy_list:
            if gvar.is_backtest:
                price = price_dict[code]['close'].iloc[0]
            else:
                price = price_dict[code]['lastPrice']
            # 按手数取整
            volume = int(cash_per_code / price / 100) * 100
            
            if volume >= 100:
                if gvar.is_backtest:
                    pr_buy, px_buy = PRTYPE_OPPOSITEBEST, -1
                    way = '回测对手价'
                else:
                    pr_buy, px_buy = _live_limit_or_opposite(ContextInfo, code, True, price_dict[code])
                    way = f'限价{px_buy:.3f}(仅卖{LIMIT_BOOK_LEVEL}档)' if pr_buy == PRTYPE_FIXED else '对方最优价'
                msg = f'买入 [{code}] {volume} 份，现价参考:{price:.3f} 委托:{way}'
                log_info(msg)
                uoi = STRATEGY_NAME + '_' + datetime.now().strftime('%Y%m%d%H%M%S')
                passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code,
                         pr_buy, px_buy, volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
                         

def get_previous_nth_trading_date(ContextInfo, date, n=1):
    '''
    获取日期date(可能为非交易日)往前的第n个交易日
    n=1：上一个交易日，如果date是周末，则上一个交易日是周五；
    n=2：往前的第2个交易日，也就是上一个交易日的上一个交易日。
    以此类推...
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
    
    # 如果是实盘模式且券商允许文件IO，则同时写入日志文件
    if (not gvar.is_backtest) and (not BROKER_FORBIDS_FILE_IO) and (gvar.tradelog_file is not None):
        try:
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            log_message = f'[{timestamp}] {message}\n'
            
            with open(gvar.tradelog_file, 'a', encoding='utf-8') as f:
                f.write(log_message)
        except Exception as e:
            print(f'写入日志失败: {e}')


def init_strategy_files():
    '''
    初始化策略相关文件（券商禁止文件IO时不创建目录、不读写文件）
    '''
    if gvar.is_backtest:
        return

    if BROKER_FORBIDS_FILE_IO:
        gvar.strategy_folder = None
        gvar.position_file = None
        gvar.tradelog_file = None
        log_info('券商禁止文件IO，已关闭本地日志与持仓文件读写，持仓从柜台接口获取')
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
    从文件加载策略持仓（券商禁止文件IO时不读文件，持仓由校验函数从柜台同步）
    '''
    if gvar.is_backtest:
        gvar.strategy_position = {}
        return

    if BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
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
    保存策略持仓到文件（券商禁止文件IO时不写文件）
    '''
    if gvar.is_backtest or BROKER_FORBIDS_FILE_IO or gvar.position_file is None:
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
    校验并更新策略持仓数据。券商禁止文件IO时仅做内存同步（不写文件），供未禁用文件时使用。
    '''
    if gvar.is_backtest:
        return
    if BROKER_FORBIDS_FILE_IO:
        # 禁止文件IO时不能用柜台满仓初始化策略持仓，否则会把手工/其它策略的池内ETF当成策略仓并在轮动时卖出。
        # 策略持仓仅由 deal_callback 根据本策略备注的成交回报累积；重启后内存为空则本轮不会对池内标的自动卖（直至本策略有新成交）。
        gvar.strategy_position = {}
        log_info('禁止文件IO模式：策略持仓不从柜台同步，仅由本策略成交回报维护；手工或其它策略持有的池内ETF不会被本策略卖出')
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

    # 不再把「账户有仓但策略文件无记录」的池内ETF同步进策略持仓，避免手工/其它策略建仓被误卖。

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
            msg = f'委托 {order_id} 撤单成功，重下买入 [{code}] {remaining_volume} 份（对方最优价，不退档）'
            log_info(msg)
            passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, PRTYPE_OPPOSITEBEST, -1, remaining_volume, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
        elif remaining_volume <= -100:
            abs_vol = abs(remaining_volume)
            try:
                pd = ContextInfo.get_full_tick([code])
                lp = float(pd[code]['lastPrice']) if pd and code in pd else 0.0
            except Exception:
                lp = 0.0
            cap = _live_max_shares_for_initial_budget(lp) if lp > 0 else abs_vol
            acct_v = 0
            strat_v = int((gvar.strategy_position.get(code) or {}).get('volume', 0) or 0)
            for p in get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION') or []:
                c = p.m_strInstrumentID + '.' + p.m_strExchangeID
                if c == code:
                    acct_v = int(getattr(p, 'm_nCanUseVolume', 0) or 0)
                    break
            abs_vol = int(min(abs_vol, acct_v, strat_v, cap) / 100) * 100
            if abs_vol < 100:
                log_info(f'委托 {order_id} 撤单成功，重卖数量经上限截断后不足一手，跳过')
                continue
            msg = f'委托 {order_id} 撤单成功，重下卖出 [{code}] {abs_vol} 份（对方最优价，不退档）'
            log_info(msg)
            passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, code, PRTYPE_OPPOSITEBEST, -1, abs_vol, STRATEGY_NAME, gvar.quick_trade, uoi, ContextInfo)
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













