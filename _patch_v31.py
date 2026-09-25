# -*- coding: utf-8 -*-
from pathlib import Path

src = list(Path(r'd:/pythonstrategy/version').glob('ETF*/20260708_v25*.py'))[0]
dst = src.parent / '20260710_v31_ETF动量轮动5m_OSS账本_等柜台资金覆盖再买.py'
text = src.read_bytes().decode('utf-8')
nl = '\r\n' if '\r\n' in text else '\n'

# 1) header
needle = '【整仓重选】持仓动量下降后替代池要求 momentum_delta > MOMENTUM_DROP_EXIT_THRESHOLD'
idx = text.find(needle)
assert idx >= 0, 'header missing'
eol = text.find(nl, idx)
old_line = text[idx:eol + len(nl)]
new_line = old_line + (
    '【v31】基于 v25：实盘轮动卖出了结后，**轮询柜台 m_dAvailable，直至可完全覆盖本轮买入预算**'
    ' 再下买单；超时仍不足则本轮不下买。其余逻辑同 v25。' + nl
)
text = text[:idx] + new_line + text[eol + len(nl):]

# 2) params after POST_SELL_INITIAL_SLEEP
p_needle = 'LIVE_ROTATION_POST_SELL_INITIAL_SLEEP_SEC = 0.5'
p_idx = text.find(p_needle)
assert p_idx >= 0
p_eol = text.find(nl, p_idx)
insert_at = p_eol + len(nl)
insert = (
    '# 实盘：卖单了结后，轮询柜台 m_dAvailable，直至可覆盖本轮买入预算再下买单' + nl
    + 'LIVE_ROTATION_WAIT_BROKER_CASH_MAX_SEC = 15.0' + nl
    + 'LIVE_ROTATION_WAIT_BROKER_CASH_POLL_SEC = 0.5' + nl
)
text = text[:insert_at] + insert + text[insert_at:]

# 3) helpers
helpers = (
    nl
    + 'def _live_get_broker_account():' + nl
    + '    """读取柜台账户；失败返回 (None, 0.0)。"""' + nl
    + '    try:' + nl
    + "        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]" + nl
    + "        broker_avail = max(0.0, float(getattr(account, 'm_dAvailable', 0) or 0))" + nl
    + '        return account, broker_avail' + nl
    + '    except Exception:' + nl
    + '        return None, 0.0' + nl
    + nl
    + nl
    + 'def _live_rotation_buy_need_cash(sell_proceeds_est):' + nl
    + '    """' + nl
    + '    本轮买入所需柜台可用资金下限（元）。' + nl
    + '    OSS：0.999 × (OSS现金 + 本轮预估卖出额)；MONEY：0.999 × ACCOUNT_MONEY；RATIO：0.999 × 余额×比例。' + nl
    + '    """' + nl
    + "    if getattr(gvar, 'use_oss_for_state', False):" + nl
    + '        try:' + nl
    + "            oss_cash = max(0.0, float(getattr(gvar, 'strategy_available_cash', ACCOUNT_MONEY)))" + nl
    + '        except (TypeError, ValueError):' + nl
    + '            oss_cash = max(0.0, float(ACCOUNT_MONEY))' + nl
    + '        try:' + nl
    + '            proceeds = max(0.0, float(sell_proceeds_est or 0))' + nl
    + '        except (TypeError, ValueError):' + nl
    + '            proceeds = 0.0' + nl
    + '        return 0.999 * (oss_cash + proceeds)' + nl
    + "    if ACCOUNT_MODE.upper() == 'MONEY':" + nl
    + '        return 0.999 * float(ACCOUNT_MONEY)' + nl
    + '    account, _ = _live_get_broker_account()' + nl
    + '    if account is None:' + nl
    + '        return 0.0' + nl
    + '    try:' + nl
    + "        bal = float(getattr(account, 'm_dBalance', 0) or 0)" + nl
    + '    except (TypeError, ValueError):' + nl
    + '        bal = 0.0' + nl
    + '    return 0.999 * bal * min(abs(ACCOUNT_RATIO), 1.0)' + nl
    + nl
    + nl
    + 'def _live_wait_broker_cash_covers(need_cash):' + nl
    + '    """' + nl
    + '    轮询柜台 m_dAvailable，直至 >= need_cash 再允许下买单。' + nl
    + '    返回 (ok, account, broker_avail)；超时仍不足则 ok=False。' + nl
    + '    """' + nl
    + '    try:' + nl
    + '        need = max(0.0, float(need_cash or 0))' + nl
    + '    except (TypeError, ValueError):' + nl
    + '        need = 0.0' + nl
    + '    if need <= 1e-6:' + nl
    + '        account, broker_avail = _live_get_broker_account()' + nl
    + '        return True, account, broker_avail' + nl
    + '    try:' + nl
    + '        max_wait = max(0.5, float(LIVE_ROTATION_WAIT_BROKER_CASH_MAX_SEC))' + nl
    + '    except (TypeError, ValueError):' + nl
    + '        max_wait = 15.0' + nl
    + '    try:' + nl
    + '        poll = max(0.1, float(LIVE_ROTATION_WAIT_BROKER_CASH_POLL_SEC))' + nl
    + '    except (TypeError, ValueError):' + nl
    + '        poll = 0.5' + nl
    + '    deadline = ttime.time() + max_wait' + nl
    + '    logged = False' + nl
    + '    account, broker_avail = None, 0.0' + nl
    + '    while ttime.time() < deadline:' + nl
    + '        account, broker_avail = _live_get_broker_account()' + nl
    + '        if account is not None and broker_avail + 1e-6 >= need:' + nl
    + '            log_info(' + nl
    + "                '实盘轮动：柜台可用=%.2f 已覆盖买入预算=%.2f，开始下买单'" + nl
    + '                % (broker_avail, need)' + nl
    + '            )' + nl
    + '            return True, account, broker_avail' + nl
    + '        if not logged:' + nl
    + '            log_info(' + nl
    + "                '实盘轮动：等待柜台可用资金覆盖买入预算 %.2f（当前=%.2f，最长 %.0fs，每 %.1fs）…'" + nl
    + '                % (need, broker_avail, max_wait, poll)' + nl
    + '            )' + nl
    + '            logged = True' + nl
    + '        ttime.sleep(poll)' + nl
    + '    account, broker_avail = _live_get_broker_account()' + nl
    + '    if account is not None and broker_avail + 1e-6 >= need:' + nl
    + '        log_info(' + nl
    + "            '实盘轮动：柜台可用=%.2f 已覆盖买入预算=%.2f，开始下买单'" + nl
    + '            % (broker_avail, need)' + nl
    + '        )' + nl
    + '        return True, account, broker_avail' + nl
    + '    log_info(' + nl
    + "        '实盘轮动：等待柜台资金超时（需≥%.2f，当前=%.2f），本轮不下买单'" + nl
    + '        % (need, broker_avail)' + nl
    + '    )' + nl
    + '    return False, account, broker_avail' + nl
    + nl
    + nl
)
h_idx = text.find('def _live_wait_after_rotation_sells(sold_codes_set):')
assert h_idx > 0
text = text[:h_idx] + helpers + text[h_idx:]

# 4) replace entire buy funding+order section more surgically:
# Find from bought_codes_for_wait through the end of buy wait, before ledger assign.
buy_start = text.find('    bought_codes_for_wait = set()' + nl)
assert buy_start > 0
ledger_assign = text.find(
    '    if not gvar.is_backtest:' + nl
    + '        gvar._rotation_ledger_sold = set(sold_codes_for_wait)' + nl,
    buy_start,
)
assert ledger_assign > buy_start

# Extract original buy body to rebuild with wait + indent
old_section = text[buy_start:ledger_assign]

# Original structure after "if len(buy_list) > 0:" starts with account fetch.
# We'll rebuild: wait cash, then keep original body indented under else.
marker_account = '        # 获取账户信息' + nl + "        account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]" + nl
assert marker_account in old_section
body_from_cash = old_section.split(marker_account, 1)[1]
# body_from_cash starts with "        # 确定策略占用资金..." through buy wait, still 8-space indent.
# Indent each non-empty line by 4 more spaces for else branch.
indented = []
for line in body_from_cash.splitlines(True):
    if line.strip() == '':
        indented.append(line)
    elif line.endswith('\r\n'):
        indented.append('    ' + line[:-2] + '\r\n')
    elif line.endswith('\n'):
        indented.append('    ' + line[:-1] + '\n')
    else:
        indented.append('    ' + line)

new_section = (
    '    bought_codes_for_wait = set()' + nl
    + '    if len(buy_list) > 0:' + nl
    + '        account = None' + nl
    + '        # 实盘：等柜台可用资金可完全覆盖本轮买入预算后再下买单' + nl
    + '        if not gvar.is_backtest:' + nl
    + '            need_cash = _live_rotation_buy_need_cash(sell_proceeds_est)' + nl
    + '            cash_ok, account, broker_avail = _live_wait_broker_cash_covers(need_cash)' + nl
    + '            if not cash_ok:' + nl
    + '                log_info(' + nl
    + "                    '实盘轮动：跳过本轮买入（柜台可用=%.2f < 预算=%.2f）'" + nl
    + '                    % (broker_avail, need_cash)' + nl
    + '                )' + nl
    + '                buy_list = []' + nl
    + '        if len(buy_list) > 0:' + nl
    + '            # 获取账户信息（实盘已在等待资金时读过；回测再读）' + nl
    + '            if gvar.is_backtest or account is None:' + nl
    + "                account = get_trade_detail_data(ACCOUNT_ID, ACCOUNT_TYPE, 'ACCOUNT')[0]" + nl
    + ''.join(indented)
)

text = text[:buy_start] + new_section + text[ledger_assign:]

compile(text, str(dst), 'exec')
dst.write_bytes(text.encode('utf-8'))
print('wrote', dst)
print('lines', text.count('\n') + 1)
print('ok helpers', '_live_wait_broker_cash_covers' in text)
print('ok v31', '【v31】' in text)
print('ok wait params', 'LIVE_ROTATION_WAIT_BROKER_CASH_MAX_SEC' in text)
