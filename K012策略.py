// K012策略（标准版）：双周期VWAP+区间突破+TRS跟踪止损
// 参数完全匹配：length(10)、signal_length(5)、N(3)、TRS(50)
PARAMS:
    signal_length(5),  // 短期VWAP周期（5根K线）
    N(3),              // 长期VWAP系数（长期周期=5×3=15）
    length(10),        // 区间高低点周期（10根K线）
    TRS(50);           // 跟踪止损基础系数（50基点/5%）

// 1. 计算核心指标
// 1.1 VWAP计算公式（成交量加权平均价）
def VWAP(period):
    sum_price_vol = SUM(CLOSE * VOLUME, period);
    sum_vol = SUM(VOLUME, period);
    if sum_vol == 0 then return CLOSE; // 避免除0错误
    return sum_price_vol / sum_vol;

// 1.2 长/短期VWAP
short_vwap = VWAP(signal_length);      // 5周期短期VWAP
long_vwap = VWAP(signal_length * N);   // 15周期长期VWAP

// 1.3 区间高低点（突破确认）
high_range = HHV(HIGH, length);        // 10根K线最高价
low_range = LLV(LOW, length);          // 10根K线最低价

// 1.4 趋势判断（金叉/死叉）
golden_cross = CROSS(short_vwap, long_vwap);  // 金叉=多头趋势
death_cross = CROSSDOWN(short_vwap, long_vwap);// 死叉=空头趋势

// 2. TRS跟踪止损计算（兼容两种模式，可按需切换）
// 模式1：基点模式（默认，适合期货/ETF）
def TRS_Stop_Long(enter_price):
    // 做多止损=入场价 - TRS×最小变动单位（以期货为例，1基点=0.1）
    min_tick = MINPRICE; // 软件内置函数，获取品种最小变动单位
    return enter_price - TRS * min_tick;
def TRS_Stop_Short(enter_price):
    // 做空止损=入场价 + TRS×最小变动单位
    min_tick = MINPRICE;
    return enter_price + TRS * min_tick;

// 模式2：百分比模式（适合股票，注释掉模式1后启用）
// def TRS_Stop_Long(enter_price):
//     return enter_price * (1 - TRS/1000); // TRS=50 → 5%止损
// def TRS_Stop_Short(enter_price):
//     return enter_price * (1 + TRS/1000);

// 3. 开仓/平仓逻辑
VAR:
    long_stop(0),  // 做多止损价
    short_stop(0); // 做空止损价

// 3.1 做多开仓：金叉+突破10周期高点
if golden_cross AND CLOSE > high_range AND HOLDING = 0 then begin
    buy(1, CLOSE, MARKET);          // 市价开多
    long_stop = TRS_Stop_Long(CLOSE);// 计算做多止损价
end;

// 3.2 做空开仓：死叉+跌破10周期低点
if death_cross AND CLOSE < low_range AND HOLDING = 0 then begin
    sellshort(1, CLOSE, MARKET);    // 市价开空
    short_stop = TRS_Stop_Short(CLOSE);// 计算做空止损价
end;

// 3.3 跟踪止损平仓（盈利后上移/下移止损）
// 做多止损：盈利时，止损价=MAX(原止损价, 现价-TRS×最小变动单位)
if HOLDING > 0 then begin
    long_stop = MAX(long_stop, TRS_Stop_Long(CLOSE));
    if LOW <= long_stop then sell(1, long_stop, MARKET);
end;

// 做空止损：盈利时，止损价=MIN(原止损价, 现价+TRS×最小变动单位)
if HOLDING < 0 then begin
    short_stop = MIN(short_stop, TRS_Stop_Short(CLOSE));
    if HIGH >= short_stop then buytocover(1, short_stop, MARKET);
end;

// 4. 指标画线（可视化）
plot1(short_vwap, "短期VWAP(5)", COLORRED, LINETHICK2);
plot2(long_vwap, "长期VWAP(15)", COLORGREEN, LINETHICK2);
plot3(high_range, "10周期高点", COLORYELLOW, LINETHICK1);
plot4(low_range, "10周期低点", COLORCYAN, LINETHICK1);
plot5(long_stop, "多单止损", COLORMAROON, LINETHICK1);
plot6(short_stop, "空单止损", COLORBLUE, LINETHICK1);