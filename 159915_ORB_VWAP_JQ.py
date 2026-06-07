# -*- coding: utf-8 -*-
"""
159915 ETF ORB + VWAP（聚宽回测版）

参数（与 QMT 版一致）：
- 标的：159915.XSHE
- 周期：5m
- 开盘区间：9:30-10:00（前6根5m）
- 单笔止损：0.5%
- 日内最大回撤：1.5%
- 风格：低胜率高盈亏比（保本 + ATR移动止损）

使用说明：
1) 聚宽回测必须选「分钟」频率；策略用 handle_data 每分钟执行。
2) 建议起始资金 >= 100000。
"""

# ===== 参数 =====
SYMBOL = "159915.XSHE"

STOP_LOSS_PCT = 0.005
BREAKEVEN_PROFIT_PCT = 0.008
TRAIL_ATR_MULT = 2.0
DAY_MAX_DRAWDOWN = 0.015

USE_VOLUME_FILTER = False   # 先关闭量能过滤，避免无交易
RISK_PER_TRADE = 0.006      # 单笔风险预算（权益的0.6%）


def initialize(context):
    set_benchmark(SYMBOL)
    set_option("use_real_price", True)
    log.set_level("order", "error")

    g.symbol = SYMBOL
    g.day = None
    g.day_start_equity = 0.0
    g.trading_disabled_today = False
    g.orh = None
    g.orl = None
    g.or_logged_today = False

    g.entry_price = 0.0
    g.highest_since_entry = 0.0
    g.stop_price = 0.0
    g.orb_fail_logged = False


def handle_data(context, data):
    """分钟回测下聚宽每分钟调用；勿依赖 run_daily(every_bar) 在日线回测里每天只跑一次。"""
    on_bar(context)


def on_bar(context):
    now = context.current_dt
    date_str = now.strftime("%Y-%m-%d")
    hhmm = int(now.strftime("%H%M"))

    # 新交易日重置
    if g.day != date_str:
        g.day = date_str
        g.day_start_equity = float(context.portfolio.total_value)
        g.trading_disabled_today = False
        g.orh = None
        g.orl = None
        g.or_logged_today = False
        g.orb_fail_logged = False
        if _has_pos(context):
            p = _get_position(context)
            g.entry_price = float(p.avg_cost)
            g.highest_since_entry = g.entry_price
            g.stop_price = g.entry_price * (1.0 - STOP_LOSS_PCT)
        else:
            g.entry_price = 0.0
            g.highest_since_entry = 0.0
            g.stop_price = 0.0
        log.info("=== 新交易日 %s，起始权益 %.2f ===" % (date_str, g.day_start_equity))

    # 交易时间过滤
    if hhmm < 930 or hhmm > 1500:
        return
    if 1130 < hhmm < 1300:
        return

    # 日内回撤控制
    _update_day_drawdown_control(context)

    # 开盘区间（9:30-10:00）
    _update_opening_range(context)

    # 14:55 强平
    if hhmm >= 1455:
        if _has_pos(context):
            _sell_all(context, "14:55强平")
        return

    # 先管理持仓（止损、移动止损）
    _manage_open_position(context)

    # 10:00-14:30 尝试开仓
    if 1000 <= hhmm <= 1430 and (not _has_pos(context)) and (not g.trading_disabled_today):
        _try_open(context)


def _update_day_drawdown_control(context):
    if g.day_start_equity <= 0:
        return
    eq = float(context.portfolio.total_value)
    dd = (g.day_start_equity - eq) / g.day_start_equity
    if dd >= DAY_MAX_DRAWDOWN:
        g.trading_disabled_today = True
        log.info("触发日内最大回撤：%.2f%%，今日停止开仓" % (dd * 100.0))


def _update_opening_range(context):
    # 仅在10:00后计算一次
    hhmm = int(context.current_dt.strftime("%H%M"))
    if hhmm < 1000 or g.orh is not None:
        return

    # 取最近6根5m（约9:30-10:00）
    df = get_price(
        g.symbol,
        end_date=context.current_dt,
        frequency="5m",
        fields=["high", "low"],
        count=6,
        panel=False,
        fill_paused=True,
    )
    if df is None or len(df) < 6:
        if not g.orb_fail_logged:
            g.orb_fail_logged = True
            n = 0 if df is None else len(df)
            log.info(
                "ORB未就绪：5m数据不足 need=6 got=%s（请确认分钟回测）" % n
            )
        return

    g.orh = float(df["high"].max())
    g.orl = float(df["low"].min())
    if not g.or_logged_today:
        g.or_logged_today = True
        log.info("开盘区间完成 ORH=%.3f ORL=%.3f" % (g.orh, g.orl))


def _last_price(context):
    d = get_current_data()
    p = d[g.symbol].last_price
    if p is None or p <= 0:
        return None
    return float(p)


def _vwap(context):
    # 当日从9:30到当前的5m VWAP
    df = get_price(
        g.symbol,
        end_date=context.current_dt,
        frequency="5m",
        fields=["money", "volume"],
        count=100,
        panel=False,
        fill_paused=True,
    )
    if df is None or len(df) == 0:
        return None
    vol = float(df["volume"].fillna(0).sum())
    if vol <= 0:
        return None
    amt = float(df["money"].fillna(0).sum())
    return amt / vol


def _volume_ok(context):
    if not USE_VOLUME_FILTER:
        return True
    df = get_price(
        g.symbol,
        end_date=context.current_dt,
        frequency="5m",
        fields=["volume"],
        count=13,
        panel=False,
        fill_paused=True,
    )
    if df is None or len(df) < 13:
        return False
    cur_v = float(df["volume"].iloc[-1])
    mean_v = float(df["volume"].iloc[-13:-1].mean())
    return cur_v > mean_v if mean_v > 0 else False


def _atr14(context):
    df = get_price(
        g.symbol,
        end_date=context.current_dt,
        frequency="5m",
        fields=["high", "low", "close"],
        count=30,
        panel=False,
        fill_paused=True,
    )
    if df is None or len(df) < 15:
        return None

    highs = df["high"].tolist()
    lows = df["low"].tolist()
    closes = df["close"].tolist()
    tr = []
    for i in range(1, len(df)):
        tr_i = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        tr.append(float(tr_i))
    if len(tr) < 14:
        return None
    return sum(tr[-14:]) / 14.0


def _try_open(context):
    if g.orh is None:
        return
    px = _last_price(context)
    if px is None:
        return
    vwap = _vwap(context)
    if not (px > g.orh and vwap is not None and px > vwap and _volume_ok(context)):
        return

    cash = float(context.portfolio.available_cash)
    if cash <= 0:
        return

    eq = float(context.portfolio.total_value)
    risk_cash = eq * RISK_PER_TRADE
    per_share_risk = px * STOP_LOSS_PCT
    if per_share_risk <= 0:
        return

    shares_by_risk = int(risk_cash / per_share_risk)
    shares_by_cash = int(cash * 0.98 / px)
    shares = min(shares_by_risk, shares_by_cash)
    # A股ETF按100股一手
    shares = int(shares / 100) * 100
    if shares < 100:
        return

    order(g.symbol, shares)
    g.entry_price = px
    g.highest_since_entry = px
    g.stop_price = px * (1.0 - STOP_LOSS_PCT)
    log.info("开仓: price=%.3f shares=%d ORH=%.3f VWAP=%.3f" % (px, shares, g.orh, vwap))


def _manage_open_position(context):
    if not _has_pos(context):
        return
    px = _last_price(context)
    if px is None:
        return

    # 更新进场价（防止首次成交价与记录有偏差）
    p = _get_position(context)
    if p is None:
        return
    amt = _position_amount(p)
    if amt > 0 and p.avg_cost > 0:
        if g.entry_price <= 0:
            g.entry_price = float(p.avg_cost)
        g.highest_since_entry = max(g.highest_since_entry, px)

    hard_stop = g.entry_price * (1.0 - STOP_LOSS_PCT)
    new_stop = max(g.stop_price, hard_stop)

    if g.entry_price > 0 and (px / g.entry_price - 1.0) >= BREAKEVEN_PROFIT_PCT:
        new_stop = max(new_stop, g.entry_price)

    atr = _atr14(context)
    if atr is not None and atr > 0:
        trail_stop = g.highest_since_entry - TRAIL_ATR_MULT * atr
        new_stop = max(new_stop, trail_stop)

    g.stop_price = new_stop
    if px <= g.stop_price:
        _sell_all(context, "止损/移动止损 %.3f<=%.3f" % (px, g.stop_price))


def _sell_all(context, reason):
    if _has_pos(context):
        order_target(g.symbol, 0)
        log.info("平仓: reason=%s" % reason)
    g.entry_price = 0.0
    g.highest_since_entry = 0.0
    g.stop_price = 0.0


def _get_position(context):
    pos = context.portfolio.positions
    if g.symbol not in pos:
        return None
    return pos[g.symbol]


def _position_amount(p):
    if p is None:
        return 0
    for name in ("total_amount", "closeable_amount", "amount"):
        v = getattr(p, name, None)
        if v is not None and int(v) > 0:
            return int(v)
    return 0


def _has_pos(context):
    p = _get_position(context)
    return _position_amount(p) > 0

