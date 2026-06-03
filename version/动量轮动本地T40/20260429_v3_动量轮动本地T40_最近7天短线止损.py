#encoding:gbk
'''
动量轮动策略 - 本地计算版（回测+实盘一体，参照ETF效率动量轮动策略V4模式）
方向：做多
【交易节奏】
  - 每个交易日 09:40–09:45 窗口内执行一次：5m 价算动量/轮动（与主图 5m 对齐）
  - 短线止损：**交易时段内任意时刻**监控（回测每根 K、实盘 `run_time` 每 5 分钟）：当前 5m 价跌破最近 12 根 5m K 前低并带 0.1% 缓冲则卖出（T+1：买入当日不卖）
  - 轮动卖出：无「须满自然日」限制；**次一交易日**起可卖（与 T+1 一致）。若持仓仍为动量第一则继续持有，否则换仓
  - 当日买入的仓位：当日不可卖（T+1），当日不再加仓
【轮动排序】5分钟K最新价相对1日前2日均线的涨幅排序；仅买入第一名；持仓不是第一名则换仓
【开仓条件】5分钟K最新价 > 近4日均线
【T+1】A股 ETF 当日买入份额当日不可卖；清仓时仅用柜台可卖数量 m_nCanUseVolume；判断是否「已有仓」用总持仓 m_nVolume，避免当日重复买入
【回测说明】日线/分钟回测均可；比价用5mK；回测下单走 QMT 原生 passorder（固定价=参考5m价），净值曲线与成交由回测引擎维护
【行情下载】每次固定下载最近 7 天数据，不再读取增量状态文件
'''
# QMT runtime built-ins (use QMT's if present, else stub for IDE)
def _stub_get_trade_detail_data(*args, **kwargs):
    return []
def _stub_timetag_to_datetime(timetag, fmt): return ''
def _stub_download_history_data(*args, **kwargs): pass
get_trade_detail_data = globals().get('get_trade_detail_data', _stub_get_trade_detail_data)
timetag_to_datetime = globals().get('timetag_to_datetime', _stub_timetag_to_datetime)
download_history_data = globals().get('download_history_data', _stub_download_history_data)

# 保存 QMT 原生 passorder（如果有），在 gvar 之后用它
_passorder_qmt_ref = globals().get('passorder', None)

import time
import re
import os
import json
from datetime import datetime, timedelta

# ===========参数设置==================
ACCOUNT_ID = '162011872'
ACCOUNT_TYPE = 'STOCK'
INIT_FUND = 100000
# 每日定时：09:40；分钟/5m 回测在 09:40 窗口内触发
STRATEGY_TRADETIME = '09:40:00'
TRADE_WINDOW_START = 94000
TRADE_WINDOW_END = 94500
# 旧斐波止损参数保留作参考，当前工作版不再主动调用
FIB618_PREV_DAILY_RATIO = 0.618
# 短线止损：当前 5m 价跌破前 N 根 5mK 低点并带缓冲则卖
SHORT_STOP_LOOKBACK_BARS = 12
SHORT_STOP_BREAK_PCT = 0.001
# 轮动：仅持仓仍为动量第一时不换仓；卖出量受 T+1 可卖限制
# 轮动/开仓比价均基于 5 分钟K
RANK_PRICE_PERIOD = '5m'
# 每次启动下载最近 N 个自然日数据
DOWNLOAD_RECENT_DAYS = 7

# ===========全局变量==================
class GlobalVariable(object):
	pass
gvar = GlobalVariable()
gvar.stg_start_dt = None
gvar.is_backtest = True
gvar.daily_trade_date = None  # 当日是否已执行过 09:40 窗口内的卖/买逻辑
gvar.position_buy_date = None  # 上次成功买入日 'YYYY-MM-DD'（短线止损 T+1：与当日比较）
gvar.work_date_last = None
gvar.quick_trade = 0  # 回测 0 / 实盘 2，与 QMT passorder 约定一致
gvar.backtest_nav = []  # [{'date': 'YYYY-MM-DD', 'nav': 1.0, 'cash': 0, 'position_value': 0}]
gvar.backtest_performance_printed = False  # 确保绩效只打印一次
gvar._backtest_total_bars = 0  # 回测总日线数（基准1d），init 里算出
gvar._cached_total_bars = None  # 运行时探测主图 K 线总根数，用于分钟周期绩效收尾

LST_ETF = {
	"创业板指": "159915.SZ", "黄金ETF": "518880.SH", "中证消费": "159928.SZ",
	"中证1000": "512100.SH", "中证煤炭": "515220.SH", "CS人工智": "159819.SZ",
	"军工龙头": "512710.SH", "通信设备": "515880.SH", "日经ETF": "513520.SH",
	"科创50": "588000.SH", "光伏产业": "515790.SH", "细分化工": "159870.SZ",
	"800证保": "515630.SH", "动漫游戏": "159869.SZ", "SHS创新药": "159622.SZ",
	"CS电池": "159796.SZ", "CS稀金属": "562800.SH", "中证旅游": "159766.SZ",
	"金融科技": "159851.SZ", "中国互联网30": "159605.SZ", "机器人": "562500.SH",
	"科创芯片": "588200.SH", "绿色电力": "562550.SH"
}
CODE_LIST = list(LST_ETF.values())
STRATEGY_NAME = '动量轮动本地T40'

# passorder 常量（与 QMT / 趋势线策略一致）
OPTYPE_BUY = 23
OPTYPE_SELL = 24
ORDER_TYPE_VOLUME = 1101
PRTYPE_OPPOSITEBEST = 14
PRTYPE_FIXED = 11

def _strategy_base_dir():
	try:
		return os.path.dirname(os.path.abspath(__file__))
	except Exception:
		return os.getcwd()

def _download_state_path():
	return os.path.join(_strategy_base_dir(), '动量轮动_本地T40_download_state.json')

def _load_download_state():
	p = _download_state_path()
	if not os.path.isfile(p):
		return {}
	try:
		with open(p, 'r', encoding='utf-8') as f:
			d = json.load(f)
		return d if isinstance(d, dict) else {}
	except Exception:
		return {}

def _save_download_state(state):
	if not state:
		return
	try:
		p = _download_state_path()
		with open(p, 'w', encoding='utf-8') as f:
			json.dump(state, f, ensure_ascii=False, indent=2)
	except Exception as e:
		log_info('保存下载状态失败: %s' % e)

def _today_ymd():
	return datetime.now().strftime('%Y%m%d')

def _recent_download_start():
	'''最近 N 个自然日下载起点 YYYYMMDD'''
	try:
		days = max(1, int(DOWNLOAD_RECENT_DAYS))
	except Exception:
		days = 7
	return (datetime.now() - timedelta(days=days)).strftime('%Y%m%d')
def _download_period_all_codes(codes, period, start_ymd, end_ymd=''):
	'''同一周期对所有代码 download_history_data；全部成功返回 True'''
	ok_all = True
	for code in codes:
		try:
			log_info('下载 %s %s 自 %s ...' % (code, period, start_ymd))
			download_history_data(code, period, start_ymd, end_ymd)
		except Exception as e:
			log_info('下载 %s %s 失败: %s' % (code, period, e))
			ok_all = False
	return ok_all

def init(ContextInfo):
	'''策略初始化，参照ETF效率动量轮动策略V4'''
	try:
		ContextInfo.set_account(ACCOUNT_ID)
	except Exception:
		pass
	gvar.stg_start_dt = datetime.now() - timedelta(seconds=10)
	gvar.is_backtest = getattr(ContextInfo, 'do_back_test', False)
	gvar.quick_trade = 0 if gvar.is_backtest else 2
	gvar.backtest_nav = []
	gvar._cached_total_bars = None
	gvar.position_buy_date = None
	gvar.daily_trade_date = None
	gvar.work_date_last = None
	gvar.backtest_performance_printed = False
	log_info('动量轮动T40 init完成 is_backtest=%s quick_trade=%s' % (gvar.is_backtest, gvar.quick_trade))
	if gvar.is_backtest:
		log_info('[动量轮动T40] 回测模式：标的数=%d 界面初始资金参考=%.0f（以 QMT 回测账户为准）' % (len(CODE_LIST), INIT_FUND))
		log_info('目前是回测模式，开始下载行情(5m量大可能需几分钟)')
		start_recent = _recent_download_start()
		start_1d = start_recent
		start_1m = start_recent
		start_5m = start_recent
		log_info('行情下载：固定下载最近 %d 天，自 %s 起' % (DOWNLOAD_RECENT_DAYS, start_recent))
		_download_period_all_codes(CODE_LIST, '1d', start_1d, '')
		_download_period_all_codes(CODE_LIST, '1m', start_1m, '')
		_download_period_all_codes(CODE_LIST, RANK_PRICE_PERIOD, start_5m, '')
		# 下载基准（沪深300）日线，用于绩效对比
		try:
			log_info('下载基准 000300.SH 日线...')
			download_history_data('000300.SH', '1d', start_1d, '')
		except Exception as e:
			log_info('下载基准数据失败: %s' % e)
		# 记录回测总 bar 数（用于判断最后一根 K）
		gvar._backtest_total_bars = 0
		try:
			bm = ContextInfo.get_market_data_ex(fields=['close'], stock_code=['000300.SH'], period='1d',
				end_time=datetime.now().strftime('%Y-%m-%d'), count=9999, dividend_type='none', fill_data=True, subscribe=False)
			bm_df = bm.get('000300.SH')
			if bm_df is not None:
				gvar._backtest_total_bars = len(bm_df)
		except Exception:
			pass
		log_info('行情下载阶段结束，回测将推进 handlebar（总 bar 数=%d）' % gvar._backtest_total_bars)
	else:
		log_info('目前是实盘模式 quick_trade=%s' % gvar.quick_trade)
		now_str = datetime.now().strftime('%H:%M:%S')
		if now_str <= STRATEGY_TRADETIME:
			stg_run_time = gvar.stg_start_dt.strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME
			log_info('策略将在 [%s] 启动：09:40 轮动（T+1），请等待...' % stg_run_time)
		elif now_str < '15:00:00':
			stg_run_time = (datetime.now() + timedelta(seconds=3)).strftime('%Y-%m-%d %H:%M:%S')
			log_info('策略立即开始（若在 09:40–09:45 窗口内将执行卖/买）...')
		else:
			stg_run_time = (gvar.stg_start_dt + timedelta(days=1)).strftime('%Y-%m-%d') + ' ' + STRATEGY_TRADETIME
			log_info('今日已收盘，策略将在 [%s] 开始，请等待...' % stg_run_time)
		ContextInfo.run_time('execute_trade', '5nMinute', stg_run_time)
		ContextInfo.run_time('short_stop_intraday_check', '5nMinute', stg_run_time)

def _in_a_share_trading_session(hhmmss):
	'''沪深 ETF 交易时段（不含午休）'''
	if hhmmss < 93000 or hhmmss > 150000:
		return False
	if 113000 < hhmmss < 130000:
		return False
	return True

def handlebar(ContextInfo):
	'''K线处理：实盘不用handlebar，回测时按K线驱动'''
	if not gvar.is_backtest:
		return
	try:
		barpos = getattr(ContextInfo, 'barpos', 0)
		timetag = ContextInfo.get_bar_timetag(barpos)
		yymmdd = timetag_to_datetime(timetag, '%Y-%m-%d')
		hhmmss_str = timetag_to_datetime(timetag, '%H%M%S')
		hhmmss = int(hhmmss_str) if hhmmss_str and hhmmss_str.isdigit() else 0
		period = getattr(ContextInfo, 'period', '1d')
	except Exception as e:
		log_info('handlebar异常: %s' % e)
		return
	endtime_str = timetag_to_datetime(timetag, '%Y%m%d%H%M%S')
	# 短线止损：分钟/5m 仅在交易时段每根 K 检查；日线回测 timetag 可能非盘中时刻，仍用当日15:00 参考时点检查
	is_daily_period = period == '1d' or str(period).lower() in ('1d', 'day', 'daily')
	if is_daily_period or _in_a_share_trading_session(hhmmss):
		if is_daily_period:
			es_stop = yymmdd.replace('-', '') + '150000'
		else:
			es_stop = endtime_str if endtime_str else _resolve_endtime_str(None)
		_try_short_breakdown_stop(ContextInfo, yymmdd, es_stop)
	# 日线模式：每根日线在 09:40 时点执行一轮
	if period == '1d' or str(period).lower() in ('1d', 'day', 'daily'):
		if gvar.work_date_last == yymmdd:
			return
		gvar.work_date_last = yymmdd
		log_info('------------%s 日线回测（09:40）------------' % yymmdd)
		es_trade = yymmdd.replace('-', '') + '094000'
		_run_trade_cycle(ContextInfo, yymmdd, es_trade)
		_record_daily_nav(ContextInfo, yymmdd)
		_print_backtest_performance_at_end(ContextInfo, barpos)
		return
	# 分钟模式：09:40–09:45 轮动；短线止损已在上面按 K 检查
	execute_trade(ContextInfo, yymmdd, hhmmss, endtime_str)

def execute_trade(ContextInfo, yymmdd=None, hhmmss=None, endtime_str=None):
	'''每个交易日 09:40–09:45：至多一轮轮动（仅第一名可持有，T+1）。短线止损由 handlebar/定时器全程检查'''
	if yymmdd is None or hhmmss is None:
		tick_cur = time.time() * 1000
		yymmdd = timetag_to_datetime(tick_cur, '%Y-%m-%d')
		hhmmss = int(timetag_to_datetime(tick_cur, '%H%M%S'))
		endtime_str = None
	if not _in_a_share_trading_session(hhmmss):
		return
	if not (TRADE_WINDOW_START <= hhmmss <= TRADE_WINDOW_END):
		return
	if gvar.daily_trade_date == yymmdd:
		return
	gvar.daily_trade_date = yymmdd
	es = endtime_str if endtime_str else _resolve_endtime_str(None)
	_run_trade_cycle(ContextInfo, yymmdd, es)
	if gvar.is_backtest:
		try:
			barpos = getattr(ContextInfo, 'barpos', 0)
		except Exception:
			barpos = 0
		_record_daily_nav(ContextInfo, yymmdd)
		_print_backtest_performance_at_end(ContextInfo, barpos)
	return

def short_stop_intraday_check(ContextInfo):
	'''实盘：交易时段内每 5 分钟检查短线 5m 破位止损（与 execute_trade 同周期并行）'''
	if gvar.is_backtest:
		return
	tick_cur = time.time() * 1000
	yymmdd = timetag_to_datetime(tick_cur, '%Y-%m-%d')
	hhmmss = int(timetag_to_datetime(tick_cur, '%H%M%S'))
	if not _in_a_share_trading_session(hhmmss):
		return
	endtime_str = timetag_to_datetime(tick_cur, '%Y%m%d%H%M%S')
	_try_short_breakdown_stop(ContextInfo, yymmdd, endtime_str)

def _norm_code(code):
	'''标准化代码 XSHE->SZ, XSHG->SH'''
	if not code:
		return ''
	return code.replace('XSHE', 'SZ').replace('XSHG', 'SH')

def _passorder_price_type_px(ref_close_px):
	'''回测：固定价委托（与趋势线策略一致）；实盘：对手价'''
	if gvar.is_backtest and ref_close_px is not None:
		try:
			p = round(float(ref_close_px), 3)
			if p > 0:
				return PRTYPE_FIXED, p
		except (TypeError, ValueError):
			pass
	return PRTYPE_OPPOSITEBEST, -1

def passorder(opType, orderType, accountID, code, prType, price, volume, strategyName, quickTrade, remark, ContextInfo):
	'''始终调用 QMT 原生 passorder（回测由引擎撮合并更新资产曲线）'''
	if volume <= 0:
		return
	if _passorder_qmt_ref is not None:
		_passorder_qmt_ref(opType, orderType, accountID, code, prType, price, volume, strategyName, quickTrade, remark, ContextInfo)
	else:
		log_info('[passorder无QMT] op=%s %s pr=%s px=%s vol=%d' % (opType, code, prType, price, volume))

def _get_price(ContextInfo, code, endtime_str=None, use_open=False):
	'''获取当前价：回测用 get_market_data_ex，实盘用 get_full_tick。日线模式use_open=True取开盘价'''
	if gvar.is_backtest and endtime_str:
		try:
			period = getattr(ContextInfo, 'period', '1d')
			is_daily = str(period).lower() in ('1d', 'day', 'daily')
			fields = ['open', 'close', 'lastPrice'] if is_daily else ['close', 'lastPrice']
			end_time = endtime_str[:8] if is_daily else endtime_str
			kw = dict(fields=fields, stock_code=[code], end_time=end_time, count=1, period='1d' if is_daily else period, dividend_type='none', fill_data=True, subscribe=False)
			data = ContextInfo.get_market_data_ex(**kw)
			df = data.get(code) if data else None
			if df is None and data:
				df = data.get(code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE'))
			if df is not None:
				if hasattr(df, 'columns') and len(df) > 0:
					if use_open and 'open' in df.columns:
						p = df['open'].iloc[-1]
					else:
						# Daily backtest: many ETFs have empty/zero lastPrice; prefer close.
						lp = None
						if 'lastPrice' in df.columns:
							lp = df['lastPrice'].iloc[-1]
						cl = df['close'].iloc[-1] if 'close' in df.columns else None
						if is_daily:
							p = None
							for cand in (lp, cl):
								if cand is not None and cand == cand and float(cand) > 0:
									p = cand
									break
						elif 'lastPrice' in df.columns:
							p = lp
						else:
							p = cl
					if p is not None and p == p:
						try:
							pf = float(p)
							if pf > 0:
								return pf
						except (TypeError, ValueError):
							pass
		except Exception as e:
			log_info('_get_price回测 %s: %s' % (code, e))
		return None
	tick_df = ContextInfo.get_full_tick([code])
	t = (tick_df or {}).get(code) or {}
	p = t.get('lastPrice') if hasattr(t, 'get') else getattr(t, 'lastPrice', None)
	return float(p) if p and p > 0 else None

def _resolve_endtime_str(endtime_str):
	'''实盘/定时器无 endtime_str 时用当前时间拼 YYYYMMDDHHMMSS'''
	if endtime_str:
		return str(endtime_str)
	try:
		s = timetag_to_datetime(time.time() * 1000, '%Y%m%d%H%M%S')
		if s and len(str(s)) >= 8:
			return str(s)
	except Exception:
		pass
	return datetime.now().strftime('%Y%m%d%H%M%S')

def _pick_bar_price(df, prefer_lastprice=False):
	'''从单行或最后一根K取正价格：优先 close，再 lastPrice（与日线 ETF 逻辑一致）'''
	if df is None or not hasattr(df, 'columns') or len(df) < 1:
		return None
	row = df.iloc[-1]
	cl = row['close'] if 'close' in df.columns else None
	lp = row['lastPrice'] if 'lastPrice' in df.columns else None
	order = (lp, cl) if prefer_lastprice else (cl, lp)
	for cand in order:
		if cand is not None and cand == cand:
			try:
				pf = float(cand)
				if pf > 0:
					return pf
			except (TypeError, ValueError):
				pass
	for cand in (cl, lp):
		if cand is not None and cand == cand:
			try:
				pf = float(cand)
				if pf > 0:
					return pf
			except (TypeError, ValueError):
				pass
	return None

def _get_5m_ref_price(ContextInfo, code, endtime_str):
	'''取指定时刻前最新一根5mK的代表价（close/lastPrice），供轮动与开仓比较'''
	es = _resolve_endtime_str(endtime_str)
	if not es or len(es) < 8:
		return None
	try:
		kw = dict(
			fields=['open', 'close', 'lastPrice'],
			stock_code=[code],
			end_time=es,
			count=1,
			period=RANK_PRICE_PERIOD,
			dividend_type='none',
			fill_data=True,
			subscribe=False,
		)
		data = ContextInfo.get_market_data_ex(**kw)
		df = data.get(code) if data else None
		if df is None and data:
			df = data.get(code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE'))
		return _pick_bar_price(df, prefer_lastprice=False)
	except Exception as e:
		log_info('_get_5m_ref_price %s: %s' % (code, e))
		return None

def _get_5m_ref_prices(ContextInfo, list_etfs, endtime_str=None):
	'''各标的 5m 比价，结构同原 tick 字典便于 calc_rank_first 复用'''
	out = {}
	for code in list_etfs:
		p = _get_5m_ref_price(ContextInfo, code, endtime_str)
		if p and p > 0:
			out[code] = {'lastPrice': p}
	return out

def _passorder_sell_etf(ContextInfo, raw, code, vol, ref_price, sell_label):
	try:
		px = float(ref_price)
	except (TypeError, ValueError):
		px = 0.0
	if not px or px <= 0:
		px = 1.0
	if gvar.is_backtest:
		prt, prx = _passorder_price_type_px(px)
	else:
		prt, prx = PRTYPE_FIXED, round(px * 0.998, 3)
	log_info('[%s] %s %d股 参考%.4f pr=%s px=%s' % (sell_label, code, vol, px, prt, prx))
	passorder(OPTYPE_SELL, ORDER_TYPE_VOLUME, ACCOUNT_ID, raw, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, '', ContextInfo)
	if gvar.is_backtest:
		log_info('成交回报 卖出 %d股 @%.3f | %s' % (vol, px, sell_label))

def do_sell_all(ContextInfo, endtime_str=None, skip_codes=None, only_codes=None, sell_label='卖出'):
	'''清仓策略池内ETF（回测/实盘均读柜台持仓，由 QMT 撮合）'''
	lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
	list_etfs = CODE_LIST
	skip_set = skip_codes or set()
	only_set = only_codes
	for pos in (lst or []):
		raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
		code = _norm_code(raw)
		if not code or code not in list_etfs:
			continue
		if only_set is not None and code not in only_set:
			continue
		if skip_set and code in skip_set:
			continue
		# T+1：只卖可卖数量，不回退到总持仓
		vol = int(getattr(pos, 'm_nCanUseVolume', 0) or 0)
		if vol < 100:
			continue
		price = _get_5m_ref_price(ContextInfo, code, endtime_str)
		if not price or price <= 0:
			price = _get_price(ContextInfo, code, endtime_str, use_open=False)
		if not price or price <= 0:
			price = 1.0
		_passorder_sell_etf(ContextInfo, raw, code, vol, price, sell_label)

def do_buy_rank1(ContextInfo, yymmdd, endtime_str=None):
	'''轮动排序+开仓条件，买进第一名（比价与委托价均用5mK，不用tick/昨收代替）。成功下单返回 True'''
	list_etfs = CODE_LIST
	es = _resolve_endtime_str(endtime_str)
	hist = get_history_closes(ContextInfo, list_etfs, 10, yymmdd.replace('-', ''))
	if not hist:
		log_info('获取历史数据失败，跳过买入')
		return False
	ref_df = _get_5m_ref_prices(ContextInfo, list_etfs, es)
	rank1 = calc_rank_first(hist, list_etfs, ref_df)
	if not rank1:
		log_info('无法计算轮动第一名（可能5m数据不全），跳过')
		return False
	t = (ref_df or {}).get(rank1) or {}
	price = t.get('lastPrice') if hasattr(t, 'get') else getattr(t, 'lastPrice', None)
	if not price or price <= 0:
		price = _get_5m_ref_price(ContextInfo, rank1, es)
	if not price or price <= 0:
		log_info('无法获取 %s 的5m价格，跳过买入' % rank1)
		return False
	can_open, reason = check_open_condition(hist, rank1, price)
	if not can_open:
		log_info('不开仓: %s' % reason)
		return False
	available = _get_available(ContextInfo)
	if available <= 0:
		log_info('无可用资金，跳过买入')
		return False
	vol = int((available * 0.99 / price) / 100) * 100
	if vol < 100:
		log_info('资金不足1手，跳过')
		return False
	log_info('[09:40买进] %s %d股 约%.0f元 | 5m价%.3f | %s' % (rank1, vol, vol * price, price, reason))
	if gvar.is_backtest:
		prt, prx = _passorder_price_type_px(price)
	else:
		prt, prx = PRTYPE_FIXED, round(price * 1.002, 3)
	passorder(OPTYPE_BUY, ORDER_TYPE_VOLUME, ACCOUNT_ID, rank1, prt, prx, vol, STRATEGY_NAME, gvar.quick_trade, '', ContextInfo)
	if gvar.is_backtest:
		log_info('成交回报 买入 %d股 @%.3f | %s' % (vol, price, reason))
	return True

def _get_primary_pool_holding_code(ContextInfo):
	'''池内单一主持仓代码（总持仓>=1手）；无则 None'''
	lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
	for pos in (lst or []):
		raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
		code = _norm_code(raw)
		if code and code in CODE_LIST:
			if int(getattr(pos, 'm_nVolume', 0) or 0) >= 100:
				return code
	return None

def _daily_bar_date_compact(df, i):
	'''日线第 i 行对应交易日 YYYYMMDD，失败返回空字符串'''
	try:
		idx = df.index[i]
		if hasattr(idx, 'strftime'):
			return idx.strftime('%Y%m%d')
		if isinstance(idx, str) and len(idx) >= 8:
			return idx.replace('-', '').replace('/', '')[:8]
		v = int(float(idx))
		s = timetag_to_datetime(v, '%Y%m%d')
		if s:
			return str(s).replace('-', '')[:8]
	except Exception:
		pass
	try:
		for col in ('stime', 'time', 'date'):
			if col not in df.columns:
				continue
			v = df[col].iloc[i]
			if v is None or (isinstance(v, float) and v != v):
				continue
			s = timetag_to_datetime(int(float(v)), '%Y%m%d')
			if s:
				return str(s).replace('-', '')[:8]
	except Exception:
		pass
	return ''

def _prev_daily_high_low(ContextInfo, code, yymmdd):
	'''严格「前一根交易日」日 K 的 (high, low)：取日期 < 当前日 yymmdd 的最后一根日线（不用固定 iloc[-2]，避免 QMT 返回末根不是当日时取错）'''
	try:
		cur_compact = yymmdd.replace('-', '').replace('/', '')
		if len(cur_compact) != 8 or not cur_compact.isdigit():
			return None, None
		kw = dict(
			fields=['high', 'low'],
			stock_code=[code],
			period='1d',
			end_time=cur_compact,
			count=60,
			dividend_type='none',
			fill_data=True,
			subscribe=False,
		)
		if gvar.is_backtest:
			kw['subscribe'] = False
		data = ContextInfo.get_market_data_ex(**kw)
		df = data.get(code) if data else None
		if df is None and data:
			df = data.get(code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE'))
		if df is None or not hasattr(df, 'columns') or len(df) < 1:
			return None, None
		if 'high' not in df.columns or 'low' not in df.columns:
			return None, None
		picked = None
		for i in range(len(df) - 1, -1, -1):
			dstr = _daily_bar_date_compact(df, i)
			if dstr and len(dstr) == 8 and dstr.isdigit() and dstr < cur_compact:
				row = df.iloc[i]
				hi = float(row['high'])
				lo = float(row['low'])
				if hi > 0 and lo >= 0 and hi >= lo:
					picked = (hi, lo)
					break
		if picked:
			return picked[0], picked[1]
		if len(df) >= 2:
			row = df.iloc[-2]
			hi = float(row['high'])
			lo = float(row['low'])
			if hi > 0 and lo >= 0 and hi >= lo:
				log_info('[斐波] %s 日线日期解析失败，回退用倒数第二根 high/low' % code)
				return hi, lo
		return None, None
	except Exception as e:
		log_info('_prev_daily_high_low %s: %s' % (code, e))
		return None, None

def _get_5m_recent_low_stop_ref(ContextInfo, code, endtime_str, lookback_bars):
	'''取当前 5m 代表价和前 N 根 5mK 的最低价（不含当前K）'''
	es = _resolve_endtime_str(endtime_str)
	if not es or len(es) < 8:
		return None, None, 0
	try:
		lookback = max(1, int(lookback_bars))
		kw = dict(
			fields=['low', 'close', 'lastPrice'],
			stock_code=[code],
			end_time=es,
			count=lookback + 1,
			period=RANK_PRICE_PERIOD,
			dividend_type='none',
			fill_data=True,
			subscribe=False,
		)
		data = ContextInfo.get_market_data_ex(**kw)
		df = data.get(code) if data else None
		if df is None and data:
			df = data.get(code.replace('.SH', '.XSHG').replace('.SZ', '.XSHE'))
		if df is None or not hasattr(df, 'columns') or len(df) < 2:
			return None, None, 0
		if 'low' not in df.columns:
			return None, None, 0
		prior = df.iloc[:-1].tail(lookback)
		lows = []
		for v in prior['low'].dropna().tolist():
			try:
				fv = float(v)
				if fv > 0:
					lows.append(fv)
			except (TypeError, ValueError):
				pass
		if not lows:
			return None, None, 0
		cur = _pick_bar_price(df.tail(1), prefer_lastprice=False)
		return cur, min(lows), len(lows)
	except Exception as e:
		log_info('_get_5m_recent_low_stop_ref %s: %s' % (code, e))
		return None, None, 0


def _try_short_breakdown_stop(ContextInfo, yymmdd, endtime_str):
	'''短线止损：当前 5m 价跌破前 N 根 5mK 低点。T+1：买入当日不触发。'''
	if SHORT_STOP_LOOKBACK_BARS is None or SHORT_STOP_LOOKBACK_BARS <= 0:
		return False
	held = _get_primary_pool_holding_code(ContextInfo)
	if not held:
		return False
	if gvar.position_buy_date == yymmdd:
		return False
	lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
	vol = 0
	for pos in (lst or []):
		r = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
		c = _norm_code(r)
		if c != held:
			continue
		vol = int(getattr(pos, 'm_nCanUseVolume', 0) or 0)
		break
	if vol < 100:
		return False
	es = _resolve_endtime_str(endtime_str)
	cur, recent_low, samples = _get_5m_recent_low_stop_ref(ContextInfo, held, es, SHORT_STOP_LOOKBACK_BARS)
	if not cur or cur <= 0:
		cur = _get_5m_ref_price(ContextInfo, held, es)
	if not cur or cur <= 0:
		cur = _get_price(ContextInfo, held, es, use_open=False)
	if not recent_low or recent_low <= 0:
		miss_key = (yymmdd, held, es)
		if getattr(gvar, '_short_stop_miss_key', None) != miss_key:
			gvar._short_stop_miss_key = miss_key
			log_info('[短线止损] %s 5m样本不足，无法计算近%d根前低（有效样本%d）' % (held, SHORT_STOP_LOOKBACK_BARS, samples))
		return False
	stop_line = recent_low * (1.0 - float(SHORT_STOP_BREAK_PCT))
	if cur > stop_line:
		return False
	log_info('[短线止损] %s 5m价%.3f <= 近%d根前低%.3f 的破位线%.3f（缓冲%.2f%%）' % (held, cur, SHORT_STOP_LOOKBACK_BARS, recent_low, stop_line, SHORT_STOP_BREAK_PCT * 100.0))
	do_sell_all(ContextInfo, es, only_codes={held}, sell_label='短线5m破位')
	gvar.position_buy_date = None
	return True

def _try_fib618_prev_daily_stop(ContextInfo, yymmdd, endtime_str):
	'''前日 K 区间61.8% 分位（自下往上）：现价跌破则清仓。任意交易时刻可调用。T+1：买入当日不触发'''
	if FIB618_PREV_DAILY_RATIO is None or FIB618_PREV_DAILY_RATIO <= 0:
		return False
	held = _get_primary_pool_holding_code(ContextInfo)
	if not held:
		return False
	if gvar.position_buy_date == yymmdd:
		return False
	lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
	vol = 0
	for pos in (lst or []):
		r = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
		c = _norm_code(r)
		if c != held:
			continue
		vol = int(getattr(pos, 'm_nCanUseVolume', 0) or 0)
		break
	if vol < 100:
		return False
	hi, lo = _prev_daily_high_low(ContextInfo, held, yymmdd)
	if hi is None or lo is None:
		miss_key = (yymmdd, held)
		if getattr(gvar, '_fib_hl_miss_key', None) != miss_key:
			gvar._fib_hl_miss_key = miss_key
			log_info('[斐波] %s 未取到前交易日日K高低，本日仅提示一次（请确认已下日线 high/low）' % held)
		return False
	span = hi - lo
	if span <= 0:
		return False
	level = lo + float(FIB618_PREV_DAILY_RATIO) * span
	es = _resolve_endtime_str(endtime_str)
	cur = _get_5m_ref_price(ContextInfo, held, es)
	if not cur or cur <= 0:
		cur = _get_price(ContextInfo, held, es, use_open=False)
	if not cur or cur <= 0:
		return False
	if cur > level:
		return False
	log_info('[斐波止损] %s 5m价%.3f <= 前日K61.8%%位%.3f（前日高%.3f 低%.3f）' % (held, cur, level, hi, lo))
	do_sell_all(ContextInfo, es, only_codes={held}, sell_label='斐波前日61.8破位')
	gvar.position_buy_date = None
	return True

def _has_pool_position(ContextInfo):
	'''策略池内是否有不少于 1 手持仓（含 T+1 锁定，避免当日重复开仓）'''
	lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'POSITION')
	for pos in (lst or []):
		raw = getattr(pos, 'm_strInstrumentID', '') + '.' + getattr(pos, 'm_strExchangeID', '')
		code = _norm_code(raw)
		if not code or code not in CODE_LIST:
			continue
		vol = int(getattr(pos, 'm_nVolume', 0) or 0)
		if vol >= 100:
			return True
	return False

def _run_trade_cycle(ContextInfo, yymmdd, endtime_str, sell_label='09:40卖出'):
	'''09:40：轮动（仅第一名可持有，卖出额受 T+1 可卖量限制）→ 必要时买入第一名。短线止损在 handlebar/实盘定时器中全程检查'''
	es = _resolve_endtime_str(endtime_str)

	held = _get_primary_pool_holding_code(ContextInfo)
	just_sold_rot = False

	if held:
		hist = get_history_closes(ContextInfo, CODE_LIST, 10, yymmdd.replace('-', ''))
		if not hist:
			log_info('[轮动] 无日线数据，跳过换仓判断')
		else:
			ref_df = _get_5m_ref_prices(ContextInfo, CODE_LIST, es)
			rank1 = calc_rank_first(hist, CODE_LIST, ref_df)
			if not rank1:
				log_info('[轮动] 无法计算动量第一名，跳过换仓判断')
			elif held == rank1:
				log_info('[轮动] %s 仍为动量第一，不换仓' % held)
			else:
				log_info('[轮动] %s 非动量第一（当前第一 %s），换仓' % (held, rank1))
				do_sell_all(ContextInfo, es, sell_label=sell_label)
				gvar.position_buy_date = None
				just_sold_rot = True
	else:
		if gvar.position_buy_date is not None:
			gvar.position_buy_date = None

	if just_sold_rot or not _has_pool_position(ContextInfo):
		if do_buy_rank1(ContextInfo, yymmdd, es):
			gvar.position_buy_date = yymmdd
	else:
		log_info('已有持仓（动量第一保留），跳过买入')

def get_history_closes(ContextInfo, stock_list, count, end_date=None):
	'''获取日线收盘价 {code: [close_oldest,..., close_newest]}'''
	try:
		kw = dict(fields=['close'], stock_code=stock_list, period='1d', count=count, dividend_type='none', fill_data=False)
		if end_date:
			kw['end_time'] = end_date
		if gvar.is_backtest:
			kw['subscribe'] = False
		data = ContextInfo.get_market_data_ex(**kw)
		if data is None:
			return None
		out = {}
		for code in stock_list:
			if code not in data or data[code] is None:
				continue
			df = data[code]
			if df is None or not hasattr(df, 'columns'):
				continue
			if 'close' in df.columns:
				closes = df['close'].dropna().tolist()
			else:
				closes = []
			if len(closes) >= 4:
				out[code] = closes
		return out if out else None
	except Exception as e:
		log_info('get_history_closes: %s' % e)
		return None

def _ma(closes, n):
	if not closes or len(closes) < n:
		return None
	return sum(closes[-n:]) / n

def _momentum_rank_scores(hist, list_etfs, tick_df=None):
	'''5m代表价相对1日前2日均线的涨幅，降序列表 [(pct, code), ...]'''
	scores = []
	for code in list_etfs:
		closes = hist.get(code)
		if not closes or len(closes) < 3:
			continue
		ma2_1d_ago = (closes[-2] + closes[-3]) / 2.0
		if ma2_1d_ago <= 0:
			continue
		price_now = None
		if tick_df and code in tick_df:
			t = tick_df[code]
			live = t.get('lastPrice') if hasattr(t, 'get') else getattr(t, 'lastPrice', None)
			if live and live > 0:
				price_now = live
		if price_now is None or price_now <= 0:
			continue
		pct = (price_now - ma2_1d_ago) / ma2_1d_ago
		scores.append((pct, code))
	scores.sort(key=lambda x: -x[0])
	return scores

def calc_rank_first(hist, list_etfs, tick_df=None):
	'''5m代表价相对1日前2日均线的涨幅，取第1名。无5m价的标的不参与排名'''
	scores = _momentum_rank_scores(hist, list_etfs, tick_df)
	return scores[0][1] if scores else None

def calc_rank_top_n(hist, list_etfs, tick_df, n):
	'''动量排名前 n 名代码（不足 n 则有几个返回几个）'''
	if not n or n < 1:
		return []
	scores = _momentum_rank_scores(hist, list_etfs, tick_df)
	return [c for _, c in scores[:n]]

def check_open_condition(hist, code, price_now=None):
	'''开仓：5m价 > 近4日均线。price_now 须由调用方传入5m价'''
	closes = hist.get(code)
	if not closes or len(closes) < 4:
		return False, '数据不足'
	price = price_now if price_now and price_now > 0 else None
	if price is None:
		return False, '无5m比价'
	ma4 = _ma(closes, 4)
	if ma4 is None:
		return False, 'MA4无效'
	if price > ma4:
		return True, '5m价%.3f>MA4%.3f' % (price, ma4)
	return False, '5m价%.3f<=MA4%.3f' % (price, ma4)

def _calc_portfolio_value(ContextInfo, yymmdd):
	'''回测当日净值：取 QMT 回测账户总资产'''
	if not gvar.is_backtest:
		return 0.0, 0.0, 0.0
	try:
		acct = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')
		if not acct:
			return 0.0, 0.0, 0.0
		a = acct[0]
		cash = float(getattr(a, 'm_dAvailable', 0) or 0)
		total = float(getattr(a, 'm_dBalance', 0) or getattr(a, 'm_dAsset', 0) or 0)
		if total <= 0:
			total = cash
		pos_value = max(0.0, total - cash)
		return cash, pos_value, total
	except Exception:
		return 0.0, 0.0, 0.0

def _record_daily_nav(ContextInfo, yymmdd):
	'''记录当日净值，回测绩效用'''
	cash, pos_val, total = _calc_portfolio_value(ContextInfo, yymmdd)
	gvar.backtest_nav.append({
		'date': yymmdd,
		'nav': total,
		'cash': cash,
		'position_value': pos_val,
	})

def _is_last_handlebar(ContextInfo, barpos):
	'''无下一根 K 的 timetag 时视为回测最后一根'''
	try:
		t_next = ContextInfo.get_bar_timetag(barpos + 1)
		if t_next is None:
			return True
		try:
			if isinstance(t_next, (int, float)) and float(t_next) == 0:
				return True
		except Exception:
			pass
		return False
	except Exception:
		return True

def _is_last_handlebar_daily_extra(ContextInfo, barpos):
	'''日线：部分终端最后一根仍返回重复/回绕的下一根 timetag'''
	try:
		t_cur = ContextInfo.get_bar_timetag(barpos)
		t_next = ContextInfo.get_bar_timetag(barpos + 1)
	except Exception:
		return True
	if t_cur is not None and t_next is not None and t_cur == t_next:
		return True
	dc = timetag_to_datetime(t_cur, '%Y-%m-%d') if t_cur is not None else ''
	dn = timetag_to_datetime(t_next, '%Y-%m-%d') if t_next is not None else ''
	if dc and dn and len(str(dc)) >= 8 and len(str(dn)) >= 8:
		ds_cur = str(dc).replace('-', '')
		ds_next = str(dn).replace('-', '')
		if ds_next.isdigit() and ds_cur.isdigit() and ds_next <= ds_cur:
			return True
	return False

def _cache_total_bars_once(ContextInfo):
	'''探测主图 K 线总根数（分钟回测时 barpos 与 1d 基准根数不一致）'''
	if getattr(gvar, '_cached_total_bars', None) is not None:
		return
	tot = 0
	for i in range(0, 200000):
		try:
			t = ContextInfo.get_bar_timetag(i)
		except Exception:
			tot = i
			break
		if t is None:
			tot = i
			break
		tot = i + 1
	else:
		gvar._cached_total_bars = 0
		return
	gvar._cached_total_bars = tot
	if tot > 0:
		log_info('回测K线总数(探测)=%d，用于最后一根K判定' % tot)

def _print_backtest_performance_at_end(ContextInfo, barpos):
	'''仅在回测最后一根 K 打印一次绩效（兼容日线与5m 主图）'''
	if gvar.backtest_performance_printed:
		return
	p = getattr(ContextInfo, 'period', '1d')
	is_daily_chart = str(p).lower() in ('1d', 'day', 'daily')
	_cache_total_bars_once(ContextInfo)
	last_bar = _is_last_handlebar(ContextInfo, barpos)
	if is_daily_chart:
		last_bar = last_bar or _is_last_handlebar_daily_extra(ContextInfo, barpos)
	try:
		bc = int(getattr(ContextInfo, 'bar_count', 0) or 0)
		if bc > 0 and barpos + 1 >= bc:
			last_bar = True
	except Exception:
		pass
	for name in ('bar_total', 'all_bar_num', 'kline_count'):
		try:
			bc = int(getattr(ContextInfo, name, 0) or 0)
			if bc > 0 and barpos + 1 >= bc:
				last_bar = True
				break
		except Exception:
			pass
	total = gvar._backtest_total_bars
	if total > 0 and barpos >= total - 1:
		last_bar = True
	ct = getattr(gvar, '_cached_total_bars', None) or 0
	if ct > 0 and barpos + 1 >= ct:
		last_bar = True
	if last_bar and len(gvar.backtest_nav) >= 2:
		gvar.backtest_performance_printed = True
		log_info('[回测绩效] 已判定最后一根K(barpos=%s)，打印完整报告' % barpos)
		_print_backtest_performance(ContextInfo)

def _print_backtest_performance(ContextInfo):
	'''回测结束后计算并打印绩效指标'''
	nav_list = gvar.backtest_nav
	if len(nav_list) < 2:
		log_info('=== 回测绩效 === 净值数据不足（需>=2个交易日）')
		return
	import math
	# 净值序列
	dates = [r['date'] for r in nav_list]
	nav_vals = [r['nav'] for r in nav_list]
	init_nav = nav_vals[0]
	end_nav = nav_vals[-1]
	total_days = len(nav_vals)
	start_date = dates[0]
	end_date = dates[-1]

	# 总收益率
	total_ret = (end_nav - init_nav) / init_nav
	# 年化收益率（假设一年250交易日）
	if total_days > 1:
		ann_ret = (1 + total_ret) ** (250 / (total_days - 1)) - 1
	else:
		ann_ret = total_ret

	# 日收益率
	daily_rets = []
	for i in range(1, len(nav_vals)):
		dr = (nav_vals[i] - nav_vals[i - 1]) / nav_vals[i - 1]
		daily_rets.append(dr)

	# 波动率（年化）
	if len(daily_rets) > 1:
		mean_ret = sum(daily_rets) / len(daily_rets)
		var_ret = sum((r - mean_ret) ** 2 for r in daily_rets) / (len(daily_rets) - 1)
		std_daily = math.sqrt(var_ret)
		ann_vol = std_daily * math.sqrt(250)
	else:
		ann_vol = 0.0

	# 夏普比率（无风险利率按3%年化）
	rf_annual = 0.03
	sharpe = (ann_ret - rf_annual) / ann_vol if ann_vol > 0 else 0.0

	# 最大回撤
	peak = nav_vals[0]
	max_dd = 0.0
	max_dd_start = None
	max_dd_end = None
	cur_peak_date = dates[0]
	for i, nv in enumerate(nav_vals):
		if nv > peak:
			peak = nv
			cur_peak_date = dates[i]
		dd = (peak - nv) / peak
		if dd > max_dd:
			max_dd = dd
			max_dd_start = cur_peak_date
			max_dd_end = dates[i]

	# 沪深300基准收益
	bench_ret_str = 'N/A'
	bench_sharpe_str = 'N/A'
	try:
		bm_data = ContextInfo.get_market_data_ex(fields=['close'], stock_code=['000300.SH'], period='1d',
			end_time=end_date, count=total_days, dividend_type='none', fill_data=True, subscribe=False)
		bm_df = bm_data.get('000300.SH')
		if bm_df is not None and 'close' in bm_df.columns and len(bm_df) >= 2:
			bm_closes = bm_df['close'].dropna().tolist()
			# 与策略同期
			bm_closes = bm_closes[-total_days:]
			if len(bm_closes) >= 2:
				bm_ret = (bm_closes[-1] - bm_closes[0]) / bm_closes[0]
				bench_ret_str = '%.2f%%' % (bm_ret * 100)
				if len(bm_closes) > 2:
					bm_daily = [(bm_closes[i] - bm_closes[i - 1]) / bm_closes[i - 1] for i in range(1, len(bm_closes))]
					bm_mean = sum(bm_daily) / len(bm_daily)
					bm_var = sum((r - bm_mean) ** 2 for r in bm_daily) / (len(bm_daily) - 1)
					bm_std = math.sqrt(bm_var) * math.sqrt(250)
					bench_sharpe_str = '%.2f' % ((sum(bm_daily) / len(bm_daily) * 250 - rf_annual) / bm_std if bm_std > 0 else 0)
				else:
					bench_sharpe_str = 'N/A'
	except Exception as e:
		bench_ret_str = '获取失败: %s' % e
		bench_sharpe_str = ''

	log_info('=' * 60)
	log_info('回测绩效报告 [%s] 策略: %s' % (start_date, STRATEGY_NAME))
	log_info('=' * 60)
	log_info('回测区间: %s ~ %s (%d个交易日)' % (start_date, end_date, total_days))
	log_info('初始净值: %.2f  期末净值: %.2f' % (init_nav, end_nav))
	log_info('总收益率: %.2f%%' % (total_ret * 100))
	log_info('年化收益率: %.2f%%' % (ann_ret * 100))
	log_info('年化波动率: %.2f%%' % (ann_vol * 100))
	log_info('夏普比率: %.2f (无风险利率 %.2f%%)' % (sharpe, rf_annual * 100))
	log_info('最大回撤: %.2f%% (%s ~ %s)' % (max_dd * 100, max_dd_start or '', max_dd_end or ''))
	log_info('基准(沪深300)同期收益: %s' % bench_ret_str)
	log_info('基准夏普: %s' % bench_sharpe_str)
	if init_nav != 0:
		excess = total_ret * 100
		bench_pct = float(bench_ret_str.replace('%', '')) if bench_ret_str not in ('N/A', '') and '%' in str(bench_ret_str) else None
		if bench_pct is not None:
			log_info('超额收益: %.2f%%' % (excess - bench_pct))
	log_info('=' * 60)

def _get_available(ContextInfo):
	try:
		lst = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')
		if lst:
			return float(getattr(lst[0], 'm_dAvailable', 0) or getattr(lst[0], 'm_dBalance', 0) or 0)
	except Exception:
		pass
	return float(INIT_FUND) * 0.99

def deal_callback(ContextInfo, dealInfo):
	'''实盘成交回报；回测由引擎撮合，不在此处理（与趋势线策略一致）'''
	if gvar.is_backtest:
		return
	try:
		raw = dealInfo.m_strInstrumentID + '.' + dealInfo.m_strExchangeID
		code = _norm_code(raw)
		if code not in CODE_LIST:
			return
		d = 'BUY' if dealInfo.m_nOffsetFlag == 48 else 'SELL'
		vol = int(dealInfo.m_nVolume)
		px = float(getattr(dealInfo, 'm_dPrice', 0) or 0)
		side = '买入' if d == 'BUY' else '卖出'
		log_info('成交回报 %s %s %d股 @%.3f' % (side, code, vol, px))
	except Exception:
		pass

def log_info(message):
	'''日志输出，参照ETF效率'''
	print(message)
	try:
		if 'xtquant' in __import__('sys').modules:
			from xtquant import xtdata
			xtdata.output(message)
	except Exception:
		pass
