import os
import pandas as pd
import numpy as np
from sklearn.preprocessing import StandardScaler

# ===================== 1. 核心配置 =====================
# CSV 与脚本同目录，避免 Windows 路径里 \1、\r 等被当成转义（勿用单引号裸写 D:\...）
_HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(_HERE, "15994960m.csv")
# 均线周期配置
MA_PERIODS = [5, 10, 20]
# ATR周期
ATR_PERIOD = 14
# MACD默认参数
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
# 预测目标：未来N天收盘价上涨为正标签
PREDICT_DAYS = 1

# ===================== 2. 读取并清洗数据 =====================
def load_clean_data(file_path):
    """读取CSV，处理日期、排序、去重"""
    df = pd.read_csv(file_path)
    # 60m 导出常见为 time / datetime；日线常为 date
    if "date" not in df.columns:
        if "time" in df.columns:
            df = df.rename(columns={"time": "date"})
        elif "datetime" in df.columns:
            df = df.rename(columns={"datetime": "date"})
    # 必备列校验
    required_cols = ["date", "open", "high", "low", "close", "volume"]
    for col in required_cols:
        if col not in df.columns:
            raise ValueError(f"CSV缺少必备列：{col}，当前列：{list(df.columns)}")
    
    # 日期处理 + 排序
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    # 去除空值行
    df = df.dropna(subset=["open", "high", "low", "close"])
    return df

# ===================== 3. 技术指标计算 =====================
def calculate_indicators(df):
    """计算均线、ATR、MACD，直接追加到原DataFrame"""
    # -------- 1. 计算均线 MA --------
    for period in MA_PERIODS:
        df[f"MA{period}"] = df["close"].rolling(window=period).mean()

    # -------- 2. 计算 ATR --------
    # 真实波幅 TR = max(最高价-最低价, |最高价-昨收|, |最低价-昨收|)
    df["tr"] = np.maximum(
        df["high"] - df["low"],
        abs(df["high"] - df["close"].shift(1)),
        abs(df["low"] - df["close"].shift(1))
    )
    # ATR = TR的移动平均
    df["ATR"] = df["tr"].rolling(window=ATR_PERIOD).mean()
    df = df.drop("tr", axis=1)  # 删除临时列

    # -------- 3. 计算 MACD --------
    # 快速EMA、慢速EMA
    ema_fast = df["close"].ewm(span=MACD_FAST, adjust=False).mean()
    ema_slow = df["close"].ewm(span=MACD_SLOW, adjust=False).mean()
    # DIF = 快线 - 慢线
    df["MACD_DIF"] = ema_fast - ema_slow
    # DEA = DIF的信号线
    df["MACD_DEA"] = df["MACD_DIF"].ewm(span=MACD_SIGNAL, adjust=False).mean()
    # MACD柱 = DIF - DEA
    df["MACD_BAR"] = df["MACD_DIF"] - df["MACD_DEA"]

    return df

# ===================== 4. 构建特征X 和 标签y =====================
def build_dataset(df, predict_days=1):
    """
    构建机器学习数据集
    X: 所有技术指标+行情数据（特征）
    y: 未来N天涨跌标签（1=涨，0=跌/平）
    """
    # 1. 删除指标计算产生的缺失值（滚动计算前N行无值）
    df = df.dropna().reset_index(drop=True)
    
    # 2. 定义特征列（所有可用指标）
    feature_cols = [
        "open", "high", "low", "close", "volume",
        "MA5", "MA10", "MA20", "ATR",
        "MACD_DIF", "MACD_DEA", "MACD_BAR"
    ]
    
    # 3. 构建标签y：未来N天收盘价 > 当前收盘价 = 1（上涨）
    df["future_close"] = df["close"].shift(-predict_days)
    df["y"] = (df["future_close"] > df["close"]).astype(int)
    
    # 4. 剔除最后一行（无未来数据）
    df = df[df["y"].notna()].reset_index(drop=True)
    
    # 5. 特征矩阵X + 标准化
    X = df[feature_cols].values
    scaler = StandardScaler()
    X_scaled = scaler.fit_transform(X)
    
    # 6. 标签y
    y = df["y"].values
    
    # 返回：标准化特征、标签、原始数据、特征名、标准化器
    return X_scaled, y, df, feature_cols, scaler

# ===================== 主运行函数 =====================
if __name__ == "__main__":
    # 1. 加载数据
    df_raw = load_clean_data(CSV_PATH)
    print("[OK] 数据读取完成，总行数：", len(df_raw))

    # 2. 计算所有技术指标
    df_indicators = calculate_indicators(df_raw)
    print("[OK] 均线/ATR/MACD 计算完成")

    # 3. 构建X和y
    X, y, df_final, features, scaler = build_dataset(df_indicators, PREDICT_DAYS)

    # ===================== 输出结果 =====================
    print("\n========== 数据集信息 ==========")
    print(f"特征矩阵 X 形状：{X.shape}  (行=样本数，列=特征数)")
    print(f"标签向量 y 形状：{y.shape}")
    print(f"使用的特征：{features}")
    print(f"标签含义：1=未来{PREDICT_DAYS}天上涨，0=下跌/平")

    print("\n========== 前5行数据预览 ==========")
    print(df_final[["date", "close", "MA5", "ATR", "MACD_DIF", "y"]].head())

    # 可选：保存完整数据到新CSV
    df_final.to_csv("stock_with_indicators.csv", index=False, encoding="utf-8-sig")
    print("\n[OK] 完整数据已保存为：stock_with_indicators.csv")