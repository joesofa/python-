# -*- coding: utf-8 -*-
"""
QMT ETF动量轮动策略
因子：一阶斜率(动量)+二阶加速度(动量加速度) 标准化加权打分
调仓：每日换仓，单票持仓1只，内置离场预警空仓逻辑
候选ETF池：用户指定行业/宽基ETF
"""
import numpy as np
import pandas as pd
from scipy import stats
from xtquant import xtdata
from xtquant.xttrader import XtTrader
from xtquant.xttype import StockAccount, OrderVolume
import datetime

# ====================== 1. 策略全局参数配置 ======================
# 候选ETF代码池
CODE_LIST = [
    '159949.SZ',  # 创业板ETF，代表成长
    '513100.SH',  # 纳指ETF，代表外盘
    '518880.SH',  # 黄金ETF，代表商品
    '159928.SZ',  # 消费
    '516510.SH',  # 云计算
    '515980.SH',  # 人工智能
    '512710.SH',  # 军工龙头
    '515880.SH',  # 通信
    '588000.SH',  # 科创50
    '515790.SH',  # 光伏
    '515630.SH',  # 证保
    '159869.SZ',  # 游戏
    '159796.SZ',  # 电池
    '562800.SH',  # 稀有金属
    '159766.SZ',  # 旅游
    '159851.SZ',  # 金融科技
    '562500.SH',  # 机器人
    '588200.SH',  # 科创芯片
    '562550.SH',  # 电力
    '159865.SZ',  # 畜牧
    '159622.SZ'   # 创新药
]

# 动量计算周期（日线数量）
MOM_WINDOW = 20          # 20日线计算斜率、加速度
# 因子权重：一阶斜率(动量)权重70%，二阶加速度30%
SLOPE_WEIGHT = 0.7
ACC_WEIGHT = 0.3
# 风控预警阈值
WARN_POOL_AVG_SCORE = -0.5  # 全池平均标准化得分低于该值触发空仓
STOCK_DROP_THRESH = -0.08   # 持仓标的单日回撤超8%离场
# QMT实盘账户（自行替换你的资金账号）
ACCOUNT_ID = "你的QMT资金账号"
# 复权类型 0不复权 1前复权 2后复权
ADJUST_FLAG = 1

# ====================== 2. 工具函数：因子计算、标准化 ======================
def calc_slope_and_acc(price_series: np.ndarray) -> tuple[float, float]:
    """
    输入价格序列，计算一阶斜率(动量)、二阶加速度
    :param price_series: 收盘价数组
    :return: slope一阶斜率, acc二阶加速度
    """
    x = np.arange(len(price_series))
    # 一阶线性拟合：斜率=动量强度
    slope = np.polyfit(x, price_series, deg=1)[0]
    # 二阶多项式拟合，二阶系数=加速度
    poly2 = np.polyfit(x, price_series, deg=2)
    acc = poly2[0]
    return slope, acc

def zscore_normalize(factor_list: list) -> np.ndarray:
    """因子Z-score标准化，去极值（3倍标准差截断）"""
    arr = np.array(factor_list)
    mean_val = np.mean(arr)
    std_val = np.std(arr)
    if std_val < 1e-8:
        return np.zeros_like(arr)
    z = (arr - mean_val) / std_val
    # 3σ去极值
    z = np.clip(z, -3, 3)
    return z

def get_etf_daily_data(stock_code: str, end_date: str, n_bar: int) -> pd.DataFrame:
    """QMT获取ETF日线前复权数据"""
    data = xtdata.get_market_data(
        stock_list=[stock_code],
        period='1d',
        start_time="",
        end_time=end_date,
        count=n_bar + 5,
        fill_data=True,
        adjust=ADJUST_FLAG
    )
    df = data[stock_code].copy()
    df = df.sort_index()
    df = df.tail(n_bar)
    return df

# ====================== 3. 每日因子打分主函数 ======================
def calc_all_etf_score(end_date: str) -> pd.DataFrame:
    """计算全部候选ETF标准化综合得分，返回排序表"""
    stock_res = []
    slope_raw = []
    acc_raw = []
    code_list_valid = []

    for code in CODE_LIST:
        try:
            df = get_etf_daily_data(code, end_date, MOM_WINDOW)
            if len(df) < MOM_WINDOW:
                print(f"{code} 历史K线不足，跳过")
                continue
            close_arr = df["close"].values
            slope, acc = calc_slope_and_acc(close_arr)
            stock_res.append({"code": code})
            slope_raw.append(slope)
            acc_raw.append(acc)
            code_list_valid.append(code)
        except Exception as e:
            print(f"{code} 数据获取失败: {str(e)}")
            continue

    # 双因子分别标准化
    slope_z = zscore_normalize(slope_raw)
    acc_z = zscore_normalize(acc_raw)
    # 加权综合得分
    total_score = SLOPE_WEIGHT * slope_z + ACC_WEIGHT * acc_z

    # 组装打分DataFrame
    score_df = pd.DataFrame({
        "code": code_list_valid,
        "slope_z": slope_z,
        "acc_z": acc_z,
        "total_score": total_score
    })
    # 得分从高到低排序
    score_df = score_df.sort_values("total_score", ascending=False).reset_index(drop=True)
    print("===== 当日ETF动量打分排序 =====")
    print(score_df.round(4))
    return score_df

# ====================== 4. 风控离场预警判断函数 ======================
def risk_warn_check(score_df: pd.DataFrame, hold_code: str, end_date: str) -> bool:
    """
    风控校验，返回True=触发空仓离场
    1.全池平均得分过低 2.持仓标的单日大跌
    """
    # 条件1：全池平均综合得分低于阈值
    pool_avg_score = score_df["total_score"].mean()
    cond1 = pool_avg_score < WARN_POOL_AVG_SCORE

    cond2 = False
    if hold_code and hold_code in CODE_LIST:
        # 获取持仓标的最新两根K线，计算当日涨跌幅
        df_hold = get_etf_daily_data(hold_code, end_date, 2)
        if len(df_hold) >= 2:
            pre_close = df_hold["close"].iloc[-2]
            cur_close = df_hold["close"].iloc[-1]
            drop_rate = (cur_close - pre_close) / pre_close
            cond2 = drop_rate < STOCK_DROP_THRESH

    warn_trigger = cond1 or cond2
    if warn_trigger:
        print(f"【风控预警触发】全池均分:{pool_avg_score:.3f}, 标的大跌:{cond2}，执行空仓离场")
    return warn_trigger

# ====================== 5. QMT交易执行模块 ======================
def get_current_hold(xt_trader: XtTrader, account: StockAccount) -> str:
    """查询当前持仓，返回持仓ETF代码，无持仓返回空字符串"""
    pos_list = xt_trader.query_stock_positions(account)
    for pos in pos_list:
        if pos.volume > 0 and pos.stock_code in CODE_LIST:
            return pos.stock_code
    return ""

def trade_target(xt_trader: XtTrader, account: StockAccount, target_code: str, hold_code: str):
    """交易逻辑：清仓旧标的，满仓买入新标的；target为空则全部清仓空仓"""
    # 第一步：卖出原有持仓
    if hold_code:
        pos = xt_trader.query_stock_positions(account, hold_code)
        if pos and pos.volume > 0:
            sell_volume = OrderVolume(pos.volume)
            xt_trader.order_sell(account, hold_code, 0, sell_volume)
            print(f"卖出原有持仓 {hold_code}，数量{pos.volume}")

    # 第二步：买入目标标的（target不为空才买入）
    if target_code:
        cash = xt_trader.query_stock_asset(account).cash
        price_df = get_etf_daily_data(target_code, datetime.datetime.now().strftime("%Y%m%d"), 1)
        latest_price = price_df["close"].iloc[-1]
        # ETF最低1手100份，计算可买数量
        buy_shares = int(cash / latest_price / 100) * 100
        if buy_shares >= 100:
            xt_trader.order_buy(account, target_code, latest_price, OrderVolume(buy_shares))
            print(f"买入目标ETF {target_code}, 价格{latest_price:.3f}, 数量{buy_shares}")
        else:
            print(f"资金不足，无法买入{target_code}")

# ====================== 6. 每日轮动主入口（QMT定时任务调用） ======================
def daily_momentum_rotation():
    # 初始化交易对象、账户
    xt_trader = XtTrader()
    account = StockAccount(ACCOUNT_ID)
    today_str = datetime.datetime.now().strftime("%Y%m%d")

    # 1. 计算全池ETF打分排序
    score_df = calc_all_etf_score(today_str)
    if len(score_df) == 0:
        print("无有效ETF数据，当日不操作")
        return

    # 2. 获取当前持仓
    hold_code = get_current_hold(xt_trader, account)
    # 3. 风控预警校验
    warn_signal = risk_warn_check(score_df, hold_code, today_str)

    if warn_signal:
        # 触发风控：全部清仓，空仓
        trade_target(xt_trader, account, "", hold_code)
        return

    # 无风控信号：选得分第一标的作为目标
    top1_code = score_df.iloc[0]["code"]
    print(f"当日最优动量ETF：{top1_code}, 综合得分{score_df.iloc[0]['total_score']:.4f}")

    # 持仓切换逻辑：持仓≠第一名则调仓
    if hold_code != top1_code:
        trade_target(xt_trader, account, top1_code, hold_code)
    else:
        print(f"当前持仓{hold_code}仍是最优标的，无需调仓")

# ====================== 策略启动入口 ======================
if __name__ == "__main__":
    # QMT环境初始化数据接口
    xtdata.init()
    # 每日收盘后运行，建议绑定QMT定时任务 15:10执行
    daily_momentum_rotation()
