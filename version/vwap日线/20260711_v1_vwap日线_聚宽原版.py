# 导入函数库
from jqdata import *

# -*- coding: utf-8 -*-
"""
159915 ETF — 滚动 VWAP 突破/跌破（聚宽日线回测）

逻辑：
- VWAP：最近 n 根日 K 的 sum(money)/sum(volume)，n=20
- 收盘价突破 VWAP → 买入；持仓中收盘价跌破 VWAP → 全部卖出
- 防未来开关 ANTI_LOOKAHEAD：True 时 VWAP 仅用「截至昨日」的 n 根日线，再与今日收盘比较；
  False 时 VWAP 窗口含当日 K（与旧版一致，更乐观）
- 可选日线量能过滤；可隔夜，无强制平仓时点

回测请选择「日线」频率；依赖 handle_data 每个交易日执行一次。
"""

# ===== 参数 =====
SYMBOL = "159949.XSHE"

# 滚动 VWAP 所用日线根数
VWAP_N = 15

# True：VWAP 不含当日 K，仅用昨日及以前 n 根日线，再与今日收盘比较（避免把当日成交额计入 VWAP）
# False：VWAP 含当日（与当日收盘同属一日数据，回测可能偏乐观）
ANTI_LOOKAHEAD = True

USE_VOLUME_FILTER = False

# 量能过滤：当日成交量 > 前 VOL_LOOKBACK 日日均量（不含当日）
VOL_LOOKBACK = 20

# 突破：收盘 >= VWAP * (1 - eps)
BREAKOUT_EPS = 0.0005
BREAKOUT_USE_GE = True

# 跌破：收盘 < VWAP * (1 + eps)
BREAKDOWN_EPS = 0.0005

POSITION_CASH_PCT = 0.98
# 日线下 handle_data 每日只跑一次，通常每天最多一笔买入；保留参数便于以后扩展
MAX_ENTRIES_PER_DAY = 5


def initialize(context):
    set_benchmark("000300.XSHG")
    set_option("use_real_price", True)
    log.set_level("order", "error")

    g.symbol = SYMBOL
    g.day = None
    g.vwap_fail_logged = False
    g.entries_today = 0
    log.info("ANTI_LOOKAHEAD(防未来)=%s" % ANTI_LOOKAHEAD)


def handle_data(context, data):
    on_bar(context, data)


def on_bar(context, data):
    date_str = context.current_dt.strftime("%Y-%m-%d")

    if g.day != date_str:
        g.day = date_str
        g.vwap_fail_logged = False
        g.entries_today = 0
        log.info("=== 新交易日 %s（日线 突破VWAP买/跌破VWAP卖 n=%d）===" % (date_str, VWAP_N))

    vw = _rolling_vwap_daily(context)
    if vw is None:
        return

    px = _daily_close(context, data)
    if px is None:
        return

    if _has_pos(context):
        _try_vwap_breakdown_sell(context, px, vw)

    if not _has_pos(context) and g.entries_today < MAX_ENTRIES_PER_DAY:
        _try_vwap_breakout_buy(context, px, vw)


def _rolling_vwap_daily(context):
    """最近 VWAP_N 根日线：sum(money)/sum(volume)。ANTI_LOOKAHEAD 时排除最后一根（当日）。"""
    if ANTI_LOOKAHEAD:
        need = VWAP_N + 1
        df = get_price(
            g.symbol,
            end_date=context.current_dt,
            frequency="daily",
            fields=["money", "volume"],
            count=need,
            panel=False,
            fill_paused=True,
        )
        if df is None or len(df) < need:
            if not g.vwap_fail_logged:
                g.vwap_fail_logged = True
                n = 0 if df is None else len(df)
                log.info(
                    "VWAP未就绪：日线不足 need=%d(防未来 n+1) got=%s（请用日线回测）"
                    % (need, n)
                )
            return None
        hist = df.iloc[: -1].tail(VWAP_N)
    else:
        df = get_price(
            g.symbol,
            end_date=context.current_dt,
            frequency="daily",
            fields=["money", "volume"],
            count=VWAP_N,
            panel=False,
            fill_paused=True,
        )
        if df is None or len(df) < VWAP_N:
            if not g.vwap_fail_logged:
                g.vwap_fail_logged = True
                n = 0 if df is None else len(df)
                log.info(
                    "VWAP未就绪：日线不足 need=%d got=%s（请用日线回测）"
                    % (VWAP_N, n)
                )
            return None
        hist = df

    vol = float(hist["volume"].fillna(0).sum())
    if vol <= 0:
        return None
    return float(hist["money"].fillna(0).sum()) / vol


def _daily_close(context, data):
    try:
        if g.symbol in data:
            p = data[g.symbol].close
            if p is not None and float(p) > 0:
                return float(p)
    except Exception:
        pass
    df = get_price(
        g.symbol,
        end_date=context.current_dt,
        frequency="daily",
        fields=["close"],
        count=1,
        panel=False,
        fill_paused=True,
    )
    if df is None or len(df) < 1:
        return None
    c = float(df["close"].iloc[-1])
    return c if c > 0 else None


def _volume_ok(context):
    if not USE_VOLUME_FILTER:
        return True
    need = VOL_LOOKBACK + 1
    df = get_price(
        g.symbol,
        end_date=context.current_dt,
        frequency="daily",
        fields=["volume"],
        count=need,
        panel=False,
        fill_paused=True,
    )
    if df is None or len(df) < need:
        return False
    cur_v = float(df["volume"].iloc[-1])
    mean_v = float(df["volume"].iloc[:-1].mean())
    return cur_v > mean_v if mean_v > 0 else False


def _breakout_above_vwap(px, vw):
    thr = vw * (1.0 - BREAKOUT_EPS)
    return px >= thr if BREAKOUT_USE_GE else px > thr


def _breakdown_below_vwap(px, vw):
    thr = vw * (1.0 + BREAKDOWN_EPS)
    return px < thr


def _try_vwap_breakout_buy(context, px, vw):
    if not _breakout_above_vwap(px, vw):
        return
    if not _volume_ok(context):
        return

    cash = float(context.portfolio.available_cash)
    if cash <= 0:
        return
    use_cash = cash * POSITION_CASH_PCT
    shares = int(use_cash / px / 100) * 100
    if shares < 100:
        return

    order(g.symbol, shares)
    g.entries_today += 1
    log.info(
        "买入#%d: close=%.3f VWAP(n日)=%.3f shares=%d"
        % (g.entries_today, px, vw, shares)
    )


def _try_vwap_breakdown_sell(context, px, vw):
    if _breakdown_below_vwap(px, vw):
        _sell_all(
            context,
            "跌破VWAP close=%.3f thr=%.3f (n=%d)"
            % (px, vw * (1.0 + BREAKDOWN_EPS), VWAP_N),
        )


def _sell_all(context, reason):
    if _has_pos(context):
        order_target(g.symbol, 0)
        log.info("卖出: %s" % reason)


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
    return _position_amount(_get_position(context)) > 0
