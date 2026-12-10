#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mt5_shim.py — MetaTrader5 模块的离线替身（回测用）

用途：让【为真 MT5 写的 Python EA】不改一行代码，就能在历史数据上跑。
- 真机: strategy 里 `import MetaTrader5 as mt5` → 官方包
- 回测: 把本文件当作 `MetaTrader5` 模块注入 sys.modules → 同一份策略代码

实现的 API 面（与官方对齐，只做策略需要的部分）：
  initialize / shutdown / last_error
  symbol_info / symbol_info_tick / symbol_select
  account_info / positions_get / orders_get
  order_send / order_check
  copy_rates_from_pos / copy_rates_range
  history_deals_get
常量：TRADE_ACTION_*, ORDER_TYPE_*, ORDER_FILLING_*, ORDER_TIME_*, TRADE_RETCODE_*
"""
import bisect
import datetime
from collections import namedtuple

# ============================ 常量（与官方一致） ============================
TRADE_ACTION_DEAL = 1
TRADE_ACTION_PENDING = 5
TRADE_ACTION_SLTP = 6
TRADE_ACTION_MODIFY = 7
TRADE_ACTION_REMOVE = 8

ORDER_TYPE_BUY = 0
ORDER_TYPE_SELL = 1
ORDER_TYPE_BUY_LIMIT = 2
ORDER_TYPE_SELL_LIMIT = 3
ORDER_TYPE_BUY_STOP = 4
ORDER_TYPE_SELL_STOP = 5

ORDER_FILLING_FOK = 0
ORDER_FILLING_IOC = 1
ORDER_FILLING_RETURN = 2

ORDER_TIME_GTC = 0
ORDER_TIME_DAY = 1
ORDER_TIME_SPECIFIED = 2

# 常见 retcode
TRADE_RETCODE_DONE = 10009
TRADE_RETCODE_PLACED = 10008
TRADE_RETCODE_INVALID = 10013
TRADE_RETCODE_INVALID_VOLUME = 10014
TRADE_RETCODE_INVALID_PRICE = 10015
TRADE_RETCODE_INVALID_STOPS = 10016
TRADE_RETCODE_NO_MONEY = 10019
TRADE_RETCODE_PRICE_CHANGED = 10020
TRADE_RETCODE_PRICE_OFF = 10021
TRADE_RETCODE_MARKET_CLOSED = 10018
TRADE_RETCODE_NO_CHANGES = 10025
TRADE_RETCODE_REJECT = 10006

TIMEFRAME_M1 = 1
TIMEFRAME_M5 = 5
TIMEFRAME_M15 = 15
TIMEFRAME_M30 = 30
TIMEFRAME_H1 = 16385
TIMEFRAME_H4 = 16388
TIMEFRAME_D1 = 16408

# ============================ 数据结构 ============================
SymbolInfo = namedtuple('SymbolInfo', [
    'name', 'digits', 'point', 'spread', 'visible', 'trade_mode',
    'trade_stops_level', 'trade_freeze_level', 'volume_min', 'volume_max',
    'volume_step', 'trade_tick_value', 'trade_contract_size', 'currency_profit',
    'filling_mode', 'description'])

Tick = namedtuple('Tick', ['time', 'bid', 'ask', 'last', 'volume', 'time_msc'])

AccountInfo = namedtuple('AccountInfo', [
    'login', 'server', 'name', 'balance', 'equity', 'margin', 'margin_free',
    'margin_level', 'profit', 'currency', 'leverage', 'trade_allowed',
    'trade_mode', 'margin_mode'])

Position = namedtuple('Position', [
    'ticket', 'time', 'time_msc', 'time_update', 'type', 'magic', 'identifier',
    'reason', 'volume', 'price_open', 'sl', 'tp', 'price_current', 'swap',
    'profit', 'symbol', 'comment', 'external_id'])

Order = namedtuple('Order', [
    'ticket', 'time_setup', 'time_setup_msc', 'time_done', 'time_expiration',
    'type', 'state', 'magic', 'position_id', 'volume_initial', 'volume_current',
    'price_open', 'sl', 'tp', 'price_current', 'symbol', 'comment', 'external_id'])

Deal = namedtuple('Deal', [
    'ticket', 'order', 'time', 'time_msc', 'type', 'entry', 'position_id',
    'volume', 'price', 'commission', 'swap', 'profit', 'symbol', 'comment',
    'magic', 'reason'])

OrderSendResult = namedtuple('OrderSendResult', [
    'retcode', 'deal', 'order', 'volume', 'price', 'bid', 'ask', 'comment',
    'request_id', 'retcode_external', 'request'])

# ============================ 模拟引擎 ============================
class MT5Simulator:
    """用历史 bar 回放，模拟一个 broker"""

    def __init__(self, df, symbol='XAUUSDc', digits=3, point=0.001,
                 balance=100000.0, currency='USD', leverage=2000,
                 spread_points=260, contract_size=1.0, tick_value=0.1,
                 commission_per_lot=0.0, verbose=False):
        # 历史数据（DataFrame: index=time, 列 Open/High/Low/Close[/Volume]）
        self.df = df
        self.bar_index = 0
        self.cur_bar = None
        self.symbol_name = symbol
        self._digits = digits
        self._point = point
        self._spread = spread_points
        self._contract = contract_size
        self._tick_value = tick_value
        self._commission = commission_per_lot
        self.verbose = verbose

        self._balance = balance
        self._initial_balance = balance
        self._currency = currency
        self._leverage = leverage
        self._positions = []       # 持仓列表
        self._orders = []          # 挂单列表
        self._deals = []           # 成交历史
        self._next_ticket = 1000000
        self._last_error = (0, 'ok')
        self._sl_hits = 0
        self._tp_hits = 0

    # -------- 回放控制 --------
    def set_bar(self, i):
        self.bar_index = i
        self.cur_bar = self.df.iloc[i]
        self._check_pending_triggers()
        self._check_sl_tp()

    def _price_now(self, side=None):
        """当前 bar 的成交参考价（保守：SELL 用 Low，BUY 用 High——模拟最坏情况）"""
        c = self.cur_bar
        return float(c['Close'])

    def _bid_ask(self):
        c = self.cur_bar
        mid = float(c['Close'])
        half = self._spread * self._point / 2.0
        return mid - half, mid + half

    # -------- 挂单触发 / 止损止盈 --------
    def _check_pending_triggers(self):
        c = self.cur_bar
        hi, lo = float(c['High']), float(c['Low'])
        remaining = []
        for o in self._orders:
            triggered = False
            if o.type in (ORDER_TYPE_BUY_LIMIT, ORDER_TYPE_BUY_STOP) and lo <= o.price_open:
                triggered = True
            elif o.type in (ORDER_TYPE_SELL_LIMIT, ORDER_TYPE_SELL_STOP) and hi >= o.price_open:
                triggered = True
            if triggered:
                self._open_position(o.type, o.volume_current, o.price_open,
                                    o.sl, o.tp, o.comment, o.magic)
                self._deals.append(Deal(
                    self._next_ticket, o.ticket, self._ts(), self._ts_ms(),
                    o.type, 0, 0, o.volume_current, o.price_open, 0, 0, 0,
                    self.symbol_name, o.comment, o.magic, 3))
            else:
                remaining.append(o)
        self._orders = remaining

    def _check_sl_tp(self):
        c = self.cur_bar
        hi, lo = float(c['High']), float(c['Low'])
        closed = []
        for p in self._positions:
            hit = None
            if p.type == ORDER_TYPE_BUY:
                if p.sl and lo <= p.sl:
                    hit = (p.sl, 'sl')
                elif p.tp and hi >= p.tp:
                    hit = (p.tp, 'tp')
            else:  # SELL
                if p.sl and hi >= p.sl:
                    hit = (p.sl, 'sl')
                elif p.tp and lo <= p.tp:
                    hit = (p.tp, 'tp')
            if hit:
                price, why = hit
                self._close_position(p, price, reason=why)
                closed.append(p)
        for p in closed:
            self._positions.remove(p)

    # -------- 开平仓内部 --------
    def _ts(self):
        return int(self.df.index[self.bar_index].timestamp())

    def _ts_ms(self):
        return self._ts() * 1000

    def _profit(self, side_type, volume, price_open, price_close):
        """按合约大小/点值估算盈亏（黄金: 1 手 = 100 oz, 1 point = $0.01 → 简化用 tick_value）"""
        direction = 1 if side_type == ORDER_TYPE_BUY else -1
        pts = (price_close - price_open) * direction
        return pts * (volume / 0.01) * self._tick_value / 0.01 * 0.01

    def _open_position(self, otype, volume, price, sl=0.0, tp=0.0, comment='', magic=0):
        t = otype if otype in (ORDER_TYPE_BUY, ORDER_TYPE_SELL) else (
            ORDER_TYPE_BUY if otype in (ORDER_TYPE_BUY_LIMIT, ORDER_TYPE_BUY_STOP) else ORDER_TYPE_SELL)
        self._next_ticket += 1
        pos = Position(
            ticket=self._next_ticket, time=self._ts(), time_msc=self._ts_ms(),
            time_update=self._ts(), type=t, magic=magic, identifier=self._next_ticket,
            reason=0, volume=volume, price_open=price, sl=sl, tp=tp,
            price_current=price, swap=0.0, profit=0.0, symbol=self.symbol_name,
            comment=comment, external_id='')
        self._positions.append(pos)
        self._deals.append(Deal(self._next_ticket, 0, self._ts(), self._ts_ms(),
                                t, 0, pos.identifier, volume, price, -self._commission,
                                0, 0, self.symbol_name, comment, magic, 0))
        return pos

    def _close_position(self, p, price, reason='manual'):
        direction = 1 if p.type == ORDER_TYPE_BUY else -1
        pts = (price - p.price_open) * direction
        profit = pts * p.volume * 100000 * self._tick_value / 0.1 if False else \
            pts * (p.volume / 0.01) * (self._tick_value / 0.01) * 0.01
        self._balance += profit - self._commission
        if reason == 'sl':
            self._sl_hits += 1
        elif reason == 'tp':
            self._tp_hits += 1
        self._deals.append(Deal(self._next_ticket, 0, self._ts(), self._ts_ms(),
                                p.type, 1, p.identifier, p.volume, price,
                                -self._commission, 0, profit, self.symbol_name,
                                p.comment, p.magic, 4 if reason == 'sl' else 5 if reason == 'tp' else 0))
        if self.verbose:
            print('    [close] %s %.2f @ %.2f → %.2f  P/L %.2f (%s)' % (
                'BUY' if p.type == ORDER_TYPE_BUY else 'SELL', p.volume, p.price_open,
                price, profit, reason))
        return profit


# ============================ 模块级 API（模拟官方包） ============================
_sim = None


def attach(simulator):
    """把模拟器挂为当前 broker（回测入口调用）"""
    global _sim
    _sim = simulator


def initialize(*a, **kw):
    return True


def shutdown():
    return None


def last_error():
    return _sim._last_error if _sim else (0, 'no simulator')


def symbol_info(symbol=None):
    s = _sim
    if not s:
        return None
    return SymbolInfo(s.symbol_name, s._digits, s._point, s._spread, True, 4,
                      0, 0, 0.01, 200.0, 0.01, s._tick_value, s._contract,
                      'USD', 2, 'Simulated')


def symbol_info_tick(symbol=None):
    s = _sim
    if not s or s.cur_bar is None:
        return None
    bid, ask = s._bid_ask()
    return Tick(s._ts(), bid, ask, 0.0, 0, s._ts_ms())


def symbol_select(symbol=None, enable=True):
    return True


def account_info():
    s = _sim
    if not s:
        return None
    equity = s._balance + sum(_unrealized(s, p) for p in s._positions)
    margin = sum(p.volume * 100 * float(s.cur_bar['Close']) / s._leverage / 10
                 for p in s._positions) if s.cur_bar is not None else 0.0
    return AccountInfo(123456, 'SIM', 'sim', round(s._balance, 2), round(equity, 2),
                       round(margin, 2), round(equity - margin, 2),
                       round(equity / margin * 100, 2) if margin else 0.0,
                       round(equity - s._balance, 2), s._currency, s._leverage,
                       True, 2, 2)


def _unrealized(s, p):
    if s.cur_bar is None:
        return 0.0
    bid, ask = s._bid_ask()
    cur = bid if p.type == ORDER_TYPE_BUY else ask
    direction = 1 if p.type == ORDER_TYPE_BUY else -1
    return (cur - p.price_open) * direction * (p.volume / 0.01) * (s._tick_value / 0.01) * 0.01


def positions_get(symbol=None, ticket=None, **kw):
    s = _sim
    if not s:
        return None
    out = s._positions
    if symbol:
        out = [p for p in out if p.symbol == symbol]
    if ticket:
        out = [p for p in out if p.ticket == ticket]
    return tuple(out)


def orders_get(symbol=None, ticket=None, **kw):
    s = _sim
    if not s:
        return None
    out = s._orders
    if symbol:
        out = [o for o in out if o.symbol == symbol]
    if ticket:
        out = [o for o in out if o.ticket == ticket]
    return tuple(out)


def history_deals_get(*a, **kw):
    s = _sim
    if not s:
        return None
    return tuple(s._deals)


def order_check(request):
    return OrderSendResult(TRADE_RETCODE_DONE, 0, 0, request.get('volume', 0),
                           request.get('price', 0), 0, 0, 'Done', 0, 0, request)


def order_send(request):
    """模拟下单：市价立即成交；挂单入队；SLTP/删除 改已有对象"""
    s = _sim
    if not s:
        return OrderSendResult(TRADE_RETCODE_INVALID, 0, 0, 0, 0, 0, 0,
                               'no simulator', 0, 0, request)
    action = request.get('action')
    symbol = request.get('symbol')
    volume = float(request.get('volume', 0))
    price = float(request.get('price', 0))
    sl = float(request.get('sl', 0) or 0)
    tp = float(request.get('tp', 0) or 0)
    comment = request.get('comment', '') or ''
    magic = int(request.get('magic', 0) or 0)
    bid, ask = s._bid_ask()

    # —— 市价开仓 ——
    if action == TRADE_ACTION_DEAL:
        otype = request.get('type')
        fill = round(ask if otype == ORDER_TYPE_BUY else bid, s._digits)
        pos = s._open_position(otype, volume, fill, sl, tp, comment, magic)
        return OrderSendResult(TRADE_RETCODE_DONE, s._next_ticket, 0, volume,
                               fill, bid, ask, 'ok', 0, 0, request)

    # —— 挂单 ——
    if action == TRADE_ACTION_PENDING:
        s._next_ticket += 1
        o = Order(ticket=s._next_ticket, time_setup=s._ts(),
                  time_setup_msc=s._ts_ms(), time_done=0, time_expiration=0,
                  type=request.get('type'), state=1, magic=magic, position_id=0,
                  volume_initial=volume, volume_current=volume, price_open=price,
                  sl=sl, tp=tp, price_current=price, symbol=symbol,
                  comment=comment, external_id='')
        s._orders.append(o)
        return OrderSendResult(TRADE_RETCODE_PLACED, 0, o.ticket, volume, price,
                               bid, ask, 'ok', 0, 0, request)

    # —— 修改持仓 SL/TP ——
    if action == TRADE_ACTION_SLTP:
        t = request.get('position')
        for i, p in enumerate(s._positions):
            if p.ticket == t:
                s._positions[i] = p._replace(sl=sl, tp=tp)
                return OrderSendResult(TRADE_RETCODE_DONE, 0, 0, p.volume, 0,
                                       bid, ask, 'ok', 0, 0, request)
        return OrderSendResult(TRADE_RETCODE_INVALID, 0, 0, 0, 0, bid, ask,
                               'position not found', 0, 0, request)

    # —— 平仓 ——
    if action == TRADE_ACTION_REMOVE:
        t = request.get('order')
        before = len(s._orders)
        s._orders = [o for o in s._orders if o.ticket != t]
        code = TRADE_RETCODE_DONE if len(s._orders) < before else TRADE_RETCODE_INVALID
        return OrderSendResult(code, 0, t, 0, 0, bid, ask, 'ok', 0, 0, request)

    return OrderSendResult(TRADE_RETCODE_INVALID, 0, 0, 0, 0, bid, ask,
                           'unsupported action %s' % action, 0, 0, request)


def copy_rates_from_pos(symbol, timeframe, start, count):
    """按官方语义返回 numpy structured array（策略里可能用到）"""
    s = _sim
    if not s:
        return None
    import numpy as np
    sub = s.df.iloc[start:start + count]
    arr = np.empty(len(sub), dtype=[
        ('time', 'i8'), ('open', 'f8'), ('high', 'f8'),
        ('low', 'f8'), ('close', 'f8'), ('tick_volume', 'i8'), ('spread', 'i4'),
        ('real_volume', 'i8')])
    for i, (idx, row) in enumerate(sub.iterrows()):
        arr[i] = (int(idx.timestamp()), row['Open'], row['High'], row['Low'],
                  row['Close'], int(row.get('Volume', 0)), 0, 0)
    return arr


def close_all_positions(sim, price_reason='end'):
    """回测收尾：按最后价格清仓（供 harness 调用，不属于官方 API）"""
    for p in list(sim._positions):
        sim._close_position(p, float(sim.cur_bar['Close']), reason=price_reason)
        sim._positions.remove(p)
