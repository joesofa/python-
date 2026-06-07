#encoding:gbk
'''
动量轮动 - 本地运行 · 实盘/回测一体
依赖 QMT 运行时注入: timetag_to_datetime, get_trade_detail_data, passorder
【策略逻辑】
  轮动排序：现价相对 1日前2日均线 的涨幅排序，选第一名
  开仓：现价 > 近4日均线
  平仓：近3日均线 < 20日前的3日均线；最少持有2个自然日
  已持策略标的（第1名）时不再买入同标的，仅判断平仓；持策略池其他标的时先卖再买第1名（同资金）
  持仓时仅判断平仓/调仓，空仓时仅判断开仓
  每天 14:30 执行交易
【约束】券商禁止本地文件读写，状态仅内存保存，重启后持仓从柜台查询
'''

import time
import re
import sys
from datetime import datetime, timedelta

class G(): pass
g = G()

# ---------- 配置 ----------
def init(ContextInfo):
	g.acc_id = '162011872'
	g.init_fund = 100000
	g.commission = float(1.0)   # 万1
	g.trade_time_hhmm = 1430    # 14:30
	g.lst_etf = {
		"创业板指": "159915.SZ", "黄金ETF": "518880.SH", "中证消费": "159928.SZ",
		"中证1000": "512100.SH", "中证煤炭": "515220.SH", "CS人工智": "159819.SZ",
		"军工龙头": "512710.SH", "通信设备": "515880.SH", "日经ETF": "513520.SH",
		"科创50": "588000.SH", "光伏产业": "515790.SH", "细分化工": "159870.SZ",
		"800证保": "515630.SH", "动漫游戏": "159869.SZ", "SHS创新药": "159622.SZ",
		"CS电池": "159796.SZ", "CS稀金属": "562800.SH", "中证旅游": "159766.SZ",
		"金融科技": "159851.SZ", "中国互联网30": "159605.SZ", "机器人": "562500.SH",
		"中韩半导体": "513310.SH", "绿色电力": "562550.SH"
	}
	# 内存状态（不写文件）
	g.hold_code = None
	g.hold_since_date = None
	g.last_trade_date = None
	g.last_bar_date = None
	# 股票池与账户（回测/实盘共用）
	if hasattr(ContextInfo, 'set_universe'):
		ContextInfo.set_universe(list(g.lst_etf.values()))
	if hasattr(ContextInfo, 'set_account'):
		ContextInfo.set_account(g.acc_id)
	# 回测初始资金（回测时用此资金，不用实盘资金）
	if hasattr(ContextInfo, 'capital'):
		ContextInfo.capital = g.init_fund
	append_log('动量轮动本地版已初始化，交易时间 14:30，回测初始资金 %s' % g.init_fund)
	# 实盘定时：每 10 秒检查，14:30 执行；回测时 run_time 不生效，由 handlebar 按日执行
	ContextInfo.run_time("myhandlebar", "10nSecond", "1990-05-25 09:30:00")

def handlebar(ContextInfo):
	# 回测时 run_time 不触发，需在 handlebar 中按日执行
	try:
		if getattr(ContextInfo, 'do_back_test', False):
			barpos = getattr(ContextInfo, 'barpos', -1)
			timetag = ContextInfo.get_bar_timetag(barpos)
			if timetag:
				bar_date = timetag_to_datetime(timetag, '%Y-%m-%d')
				_run_rotation_and_trade(ContextInfo, bar_date)
	except Exception as e:
		append_log('handlebar(backtest) %s' % e)

def myhandlebar(ContextInfo):
	# 实盘：由 run_time 定时 14:30 触发
	now = time.time()
	trade_date, hhmm = _current_date_and_time(ContextInfo, now)
	if trade_date is None:
		return
	if hhmm != g.trade_time_hhmm:
		return
	if g.last_bar_date == trade_date:
		return
	g.last_bar_date = trade_date
	_run_rotation_and_trade(ContextInfo, trade_date)

def _run_rotation_and_trade(ContextInfo, trade_date):
	''' 轮动排序 + 开平仓逻辑，供 handlebar(回测) 与 myhandlebar(实盘) 共用 '''
	list_etfs = list(g.lst_etf.values())
	# 获取日线数据（需要至少 22 根：算 20 日前 3 日均线）
	hist = get_history_closes(ContextInfo, list_etfs, 25)
	if not hist:
		append_log('获取历史收盘价失败，本次跳过')
		return

	# 同步当前持仓（从柜台或内存）
	sync_hold_from_account(ContextInfo)

	# 轮动排序：现价相对 1 日前 2 日均线的涨幅，取第一名
	rank1_code = calc_rank_first(hist, list_etfs)
	if rank1_code is None:
		append_log('无法计算轮动第一名，跳过')
		return

	name1 = code_to_name(rank1_code)
	append_log('轮动第1名: %s (%s)' % (name1, rank1_code))

	if g.hold_code:
		if g.hold_code == rank1_code:
    			# 已持有策略标的（第1名），不再买入同标的，仅判断平仓
			should_close, reason = check_close_condition(hist, g.hold_code, trade_date)
			if should_close:
				append_log('平仓: %s, 原因: %s' % (g.hold_code, reason))
				sell_all(ContextInfo, g.hold_code)
				g.hold_code = None
				g.hold_since_date = None
				g.last_trade_date = trade_date
		else:
			# 持仓中是策略池其他标的：先卖持仓，再用同样资金买入第1名
			append_log('调仓: 卖出 %s，买入第1名 %s (%s)' % (g.hold_code, name1, rank1_code))
			sell_all(ContextInfo, g.hold_code)
			g.hold_code = None
			g.hold_since_date = None
			g.last_trade_date = trade_date
			can_open, reason = check_open_condition(hist, rank1_code)
			if can_open:
				buy_full(ContextInfo, rank1_code)
				g.hold_code = rank1_code
				g.hold_since_date = trade_date
			else:
				append_log('调仓后暂不开仓第1名: %s' % reason)
	else:
		# 空仓时仅判断开仓
		can_open, reason = check_open_condition(hist, rank1_code)
		if can_open:
			append_log('开仓: 买入第1名 %s (%s), %s' % (name1, rank1_code, reason))
			buy_full(ContextInfo, rank1_code)
			g.hold_code = rank1_code
			g.hold_since_date = trade_date
			g.last_trade_date = trade_date
		else:
			append_log('不开仓: %s' % reason)

# ---------- 数据与时间 ----------
def _current_date_and_time(ContextInfo, now_ts):
	''' 当前交易日期与 HHMM（回测用 bar 时间，实盘用本地时间） '''
	try:
		if getattr(ContextInfo, 'do_back_test', False):
			# 回测：按当前 K 线时间，每日 bar 执行一次即视为 14:30
			barpos = getattr(ContextInfo, 'barpos', 0)
			timetag = ContextInfo.get_bar_timetag(barpos)
			if timetag:
				# timetag 毫秒，转为日期
				dt_str = timetag_to_datetime(timetag, '%Y-%m-%d')
				return dt_str, g.trade_time_hhmm
	except Exception:
		pass
	# 实盘：本地时间
	t = datetime.fromtimestamp(now_ts)
	return t.strftime('%Y-%m-%d'), t.hour * 100 + t.minute

def get_history_closes(ContextInfo, stock_list, count):
	''' 获取日线收盘价，返回 {code: [close_oldest,..., close_newest]}，满足 22 根以上用于 MA '''
	out = {}
	try:
		# QMT: get_market_data(fields, stock_code=[], start_time='', end_time='', skip_paused=True, period='1d', dividend_type='none', count=-1)
		# count>=0 时按个数取；多标的多日返回 Panel(items=代码, major_axis=日期, minor_axis=字段)
		data = ContextInfo.get_market_data(
			['close'], stock_code=stock_list, period='1d',
			skip_paused=True, dividend_type='front', count=count
		)
		if data is None:
			return None
		# Panel: data[code]['close'] 或 data.minor_xs('close')[code]
		if hasattr(data, 'items') and hasattr(data, 'minor_axis'):
			# pandas.Panel (旧版)
			for code in stock_list:
				try:
					if code in data.items:
						ser = data[code]['close']
					else:
						continue
					if ser is not None and len(ser) >= 22:
						out[code] = ser.dropna().tolist()
				except Exception:
					pass
		elif hasattr(data, 'columns') and hasattr(data, 'index'):
			# DataFrame: 可能 columns=代码 或 index=代码
			if 'close' in getattr(data, 'columns', []) or (len(data.columns) and hasattr(data.columns[0], '__str__') and 'close' in str(data.columns[0]).lower()):
				for code in stock_list:
					if code in data.columns:
						ser = data[code].dropna()
					elif code in data.index:
						ser = data.loc[code].dropna()
					else:
						continue
					if len(ser) >= 22:
						out[code] = ser.tolist()
			else:
				for code in stock_list:
					for c in data.columns:
						if c == code or (hasattr(c, 'upper') and str(c).strip() == code):
							ser = data[c].dropna()
							if len(ser) >= 22:
								out[code] = ser.tolist()
							break
		if len(out) < 1:
			append_log('get_history_closes 解析无有效数据')
			return None
		return out
	except Exception as e:
		append_log('get_history_closes 异常: %s' % e)
		return None

def get_current_price(ContextInfo, code):
	''' 当前价 '''
	try:
		if hasattr(ContextInfo, 'get_full_tick'):
			df = ContextInfo.get_full_tick([code])
			if df and code in df:
				return float(df[code].get('lastPrice', 0))
		try:
			from xtquant import xtdata
			tick = xtdata.get_full_tick([code])
			if tick and code in tick:
				return float(tick[code].get('lastPrice', 0))
		except Exception:
			pass
	except Exception:
		pass
	return None

# ---------- 策略计算 ----------
def _ma(closes, n):
	if not closes or len(closes) < n:
		return None
	return sum(closes[-n:]) / n

def calc_rank_first(hist, list_etfs):
	''' 按现价相对 1 日前 2 日均线的涨幅排序，返回第一名 code '''
	scores = []
	for code in list_etfs:
		closes = hist.get(code)
		if not closes or len(closes) < 3:
			continue
		# 1 日前 2 日均线: 昨收、前收
		ma2_1d_ago = (closes[-2] + closes[-3]) / 2.0
		if ma2_1d_ago <= 0:
			continue
		# 现价用最新收盘
		price_now = closes[-1]
		pct = (price_now - ma2_1d_ago) / ma2_1d_ago
		scores.append((pct, code))
	if not scores:
		return None
	scores.sort(key=lambda x: -x[0])
	return scores[0][1]

def check_open_condition(hist, code):
	''' 开仓：现价 > 近4日均线 '''
	closes = hist.get(code)
	if not closes or len(closes) < 4:
		return False, '数据不足'
	price = closes[-1]
	ma4 = _ma(closes, 4)
	if ma4 is None:
		return False, 'MA4 无效'
	if price > ma4:
		return True, '现价 %.3f > MA4 %.3f' % (price, ma4)
	return False, '现价 %.3f <= MA4 %.3f' % (price, ma4)

def check_close_condition(hist, code, trade_date):
	''' 平仓：近3日均线 < 20日前的3日均线，且最少持有2个自然日 '''
	if not g.hold_since_date:
		return False, '无建仓日'
	hold_days = _calendar_days(g.hold_since_date, trade_date)
	if hold_days < 2:
		return False, '持有不足2日(%d)' % hold_days
	closes = hist.get(code)
	if not closes or len(closes) < 22:
		return False, '数据不足'
	ma3 = _ma(closes, 3)
	# 20日前的3日均线 = 当日及前两日收盘价的均线
	ma3_20ago = (closes[-20] + closes[-21] + closes[-22]) / 3.0
	if ma3 < ma3_20ago:
		return True, 'MA3 %.3f < MA3_20日前 %.3f' % (ma3, ma3_20ago)
	return False, '未触发均线平仓'

def _calendar_days(start_date, end_date):
	''' 自然日差 '''
	try:
		a = datetime.strptime(start_date[:10], '%Y-%m-%d')
		b = datetime.strptime(end_date[:10], '%Y-%m-%d')
		return (b - a).days
	except Exception:
		return 0

def code_to_name(code):
	for k, v in g.lst_etf.items():
		if v == code:
			return k
	return code

# ---------- 持仓同步（不读本地文件，仅柜台/内存） ----------
def sync_hold_from_account(ContextInfo):
	''' 从柜台/回测持仓查询，更新 g.hold_code；建仓日未知时用今日保守处理 '''
	try:
		lst = get_trade_detail_data(g.acc_id, 'stock', 'position')
	except Exception:
		lst = []
	hold_code_now = None
	for pos in (lst or []):
		code = getattr(pos, 'm_strInstrumentID', None) or getattr(pos, 'stock_code', None)
		if not code:
			continue
		vol = getattr(pos, 'm_nVolume', 0) or getattr(pos, 'volume', 0)
		if code in g.lst_etf.values() and vol > 0:
			hold_code_now = code
			break
	if hold_code_now is None:
		g.hold_code = None
		g.hold_since_date = None
		return
	if g.hold_code != hold_code_now:
		g.hold_code = hold_code_now
		# 无法从文件恢复建仓日，保守设为今日，保证至少 2 日后才可均线平仓
		if not g.hold_since_date:
			g.hold_since_date = g.last_bar_date or datetime.now().strftime('%Y-%m-%d')

# ---------- 下单（实盘/回测统一用 passorder，回测由 QMT 模拟） ----------
def _get_available_for_buy(ContextInfo):
	''' 可用于买入的资金：回测用净值×初始资金，实盘用柜台可用 '''
	if getattr(ContextInfo, 'do_back_test', False):
		try:
			barpos = getattr(ContextInfo, 'barpos', 0)
			net = ContextInfo.get_net_value(barpos)
			if net is not None and net > 0:
				# 净值 × 初始资金 = 当前总资产，按 99% 用于买入
				return float(net) * g.init_fund * 0.99
		except Exception:
			pass
		return g.init_fund * 0.99
	try:
		lst = get_trade_detail_data(g.acc_id, 'stock', 'account')
		if lst:
			return getattr(lst[0], 'm_dAvailable', 0) or getattr(lst[0], 'available', 0)
	except Exception:
		pass
	return 0

def buy_full(ContextInfo, code):
	''' 全仓买入标的 '''
	try:
		available = _get_available_for_buy(ContextInfo)
		if available <= 0:
			append_log('无法获取可用资金，跳过买入')
			return
		price = get_current_price(ContextInfo, code)
		if price is None or price <= 0:
			append_log('无法获取 %s 现价，跳过买入' % code)
			return
		vol = int((available / price) / 100) * 100
		if vol < 100:
			append_log('可用资金不足 1 手(需约 %.0f 元)，跳过买入' % (price * 100))
			return
		# 回测用最新价，避免指定价超出当根K线高低价区间报错
		if getattr(ContextInfo, 'do_back_test', False):
			passorder(23, 1101, g.acc_id, code, 5, -1, vol, 'momentum_rotation', 2, '', ContextInfo)
		else:
			passorder(23, 1101, g.acc_id, code, 11, round(price * 1.002, 3), vol, 'momentum_rotation', 2, '', ContextInfo)
		append_log('委托买入 %s 数量 %s (约 %.0f 元)' % (code, vol, vol * price))
	except Exception as e:
		append_log('买入异常: %s' % e)

def sell_all(ContextInfo, code):
	''' 清仓标的 '''
	try:
		lst = get_trade_detail_data(g.acc_id, 'stock', 'position')
		vol = 0
		for pos in (lst or []):
			c = getattr(pos, 'm_strInstrumentID', None) or getattr(pos, 'stock_code', None)
			if c == code:
				vol = getattr(pos, 'm_nVolume', 0) or getattr(pos, 'volume', 0)
				break
		if vol < 100:
			append_log('无 %s 持仓或不足 1 手，跳过卖出' % code)
			return
		price = get_current_price(ContextInfo, code)
		if price is None or price <= 0:
			price = 0.998
		else:
			price = round(price * 0.998, 3)
		# 回测用最新价，避免指定价不在当根K线[最低,最高]内报错
		if getattr(ContextInfo, 'do_back_test', False):
			passorder(24, 1101, g.acc_id, code, 5, -1, vol, 'momentum_rotation', 2, '', ContextInfo)
		else:
			passorder(24, 1101, g.acc_id, code, 11, price, vol, 'momentum_rotation', 2, '', ContextInfo)
		append_log('委托卖出 %s 数量 %s' % (code, vol))
	except Exception as e:
		append_log('卖出异常: %s' % e)

def append_log(msg):
	print(msg)
	try:
		if 'xtquant' in sys.modules:
			from xtquant import xtdata
			xtdata.output(msg)
	except Exception:
		pass
