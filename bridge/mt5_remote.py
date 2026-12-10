#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mt5_remote.py — MetaTrader5 的【远程替身】

把 EA 的 mt5.xxx() 调用转成 HTTP → JS 桥 → 直连 MT5 服务器。
EA 代码一行不改：它以为自己在跟官方包说话。

用法：
    sys.modules['MetaTrader5'] = mt5_remote
    mt5_remote.connect('127.0.0.1', 8955)
"""
import json
import urllib.request as _url
import datetime
from collections import namedtuple

HOST, PORT = '127.0.0.1', 8955

# ============ 常量（与官方一致） ============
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
TRADE_RETCODE_DONE = 10009
TRADE_RETCODE_PLACED = 10008
TRADE_RETCODE_INVALID = 10013

TIMEFRAME_M1, TIMEFRAME_M5, TIMEFRAME_M15 = 1, 5, 15
TIMEFRAME_M30, TIMEFRAME_H1, TIMEFRAME_H4 = 30, 16385, 16388
TIMEFRAME_D1 = 16408

# ============ 数据结构 ============
Tick = namedtuple('Tick', ['time', 'bid', 'ask', 'last', 'volume', 'time_msc'])
Position = namedtuple('Position', [
    'ticket', 'time', 'time_msc', 'time_update', 'type', 'magic', 'identifier',
    'reason', 'volume', 'price_open', 'sl', 'tp', 'price_current', 'swap',
    'profit', 'symbol', 'comment', 'external_id'])
Order = namedtuple('Order', [
    'ticket', 'time_setup', 'time_setup_msc', 'time_done', 'time_expiration',
    'type', 'state', 'magic', 'position_id', 'volume_initial', 'volume_current',
    'price_open', 'sl', 'tp', 'price_current', 'symbol', 'comment', 'external_id'])
OrderSendResult = namedtuple('OrderSendResult', [
    'retcode', 'deal', 'order', 'volume', 'price', 'bid', 'ask', 'comment',
    'request_id', 'retcode_external', 'request'])


class _Dot(dict):
    """把 dict 变成属性可访问（EA 里写 si.point 而不是 si['point']）"""
    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            return None


def connect(host='127.0.0.1', port=8955):
    global HOST, PORT
    HOST, PORT = host, port


def _call(op, *args):
    req = _url.Request('http://%s:%d/' % (HOST, PORT),
                       data=json.dumps({'op': op, 'args': list(args)}).encode(),
                       headers={'Content-Type': 'application/json'})
    with _url.urlopen(req, timeout=60) as r:
        payload = json.loads(r.read())
    if not payload.get('ok'):
        raise RuntimeError('bridge error: %s' % payload.get('error'))
    return payload['result']


# ============ 模块级 API ============
def initialize(*a, **kw):
    try:
        return bool(_call('initialize'))
    except Exception:
        return False


def shutdown():
    try:
        _call('shutdown')
    except Exception:
        pass


def last_error():
    try:
        return tuple(_call('last_error'))
    except Exception:
        return (0, 'ok')


def symbol_info(symbol):
    r = _call('symbol_info', symbol)
    return _Dot(r) if r else None


def symbol_info_tick(symbol):
    r = _call('symbol_info_tick', symbol)
    return Tick(**r) if r else None


def symbol_select(symbol, enable=True):
    return bool(_call('symbol_select', symbol, enable))


def account_info():
    r = _call('account_info')
    return _Dot(r) if r else None


def positions_get(symbol=None, ticket=None, **kw):
    r = _call('positions_get', symbol, ticket)
    return tuple(Position(**x) for x in (r or []))


def orders_get(symbol=None, ticket=None, **kw):
    r = _call('orders_get', symbol, ticket)
    return tuple(Order(**x) for x in (r or []))


def history_deals_get(*a, **kw):
    r = _call('history_deals_get')
    return tuple(r or [])


def order_check(request):
    r = _call('order_check', request)
    return OrderSendResult(**r)


def order_send(request):
    r = _call('order_send', request)
    return OrderSendResult(**r)


def copy_rates_from_pos(symbol, timeframe, start, count):
    """最近 N 根 K 线（返回 [{time,open,high,low,close}, ...]）"""
    return _call('rates', symbol, timeframe, count)
