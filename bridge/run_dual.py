#!/usr/bin/env python3
# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
# -*- coding: utf-8 -*-
"""run_dual.py — Python EA 管两笔单：XAUUSDc lifmor 金字塔 + BTCUSDc 裸仓持有

通过 JS 桥 → 直连 MT5 服务器。走 MT5 官方 API 形状。
"""
import sys, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, '/var/minis/shared/mt5-direct/backtest')

import mt5_remote as mt5

mt5.connect('127.0.0.1', 8956)

# ============================== 策略参数 ==============================
XAU = 'XAUUSDc'
BTC = 'BTCUSDc'
ENTRY_U = 15.0
EXIT_U = 30.0
PER_U = 1.0            # 1U = $1（黄金：1000点 × 0.001点值 = 1.00）

def u2p(u):  return u * PER_U    # U → 价格单位
MAX_LAYERS = 5
TRAIL_START = 5
TRAIL_PCT = 0.75
LOTS_XAU = 0.01
MAGIC = 20260913
PREFIX = '1:'
POLL = 5

def log(msg):
    print('[%s] %s' % (time.strftime('%H:%M:%S'), msg), flush=True)

def notify(msg):
    import urllib.request
    try:
        req = urllib.request.Request('http://127.0.0.1:8932/notify',
            data=str('{"title":"MT5 EA","text":"%s"}' % msg).encode(),
            headers={'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=10)
    except: pass

def get_pos(sym):
    return mt5.positions_get(symbol=sym) or ()

def get_ours(sym):
    return [p for p in get_pos(sym) if (p.comment or '').startswith('1:')]

def get_pc(sym):
    return [p for p in get_pos(sym) if (p.comment or '').startswith('lifmor')]

def tick(sym):
    return mt5.symbol_info_tick(sym)

def norm(sym, p):
    si = mt5.symbol_info(sym)
    return round(p, si.digits) if si else round(p, 2)

def send(sym, ptype, lots, sl=0, tp=0, comment=''):
    req = {'action': mt5.TRADE_ACTION_DEAL, 'symbol': sym, 'volume': lots,
           'type': ptype, 'price': 0, 'sl': norm(sym, sl), 'tp': norm(sym, tp),
           'magic': MAGIC, 'comment': comment, 'type_time': mt5.ORDER_TIME_GTC}
    return mt5.order_send(req)

def modify_sltp(pos, sym, sl, tp):
    req = {'action': mt5.TRADE_ACTION_SLTP, 'symbol': sym, 'position': pos.ticket,
           'sl': norm(sym, sl), 'tp': norm(sym, tp)}
    return mt5.order_send(req)

# ============================== XAUUSDc lifmor 逻辑 ==============================
def sync_xau():
    ours = get_ours(XAU)
    if not ours: return None, 0
    oldest = min(ours, key=lambda p: p.time)
    newest = max(ours, key=lambda p: p.time)
    first = oldest.price_open
    progress = len(ours)
    return {'first': first, 'last': newest.price_open, 'side': 'sell' if oldest.type == 1 else 'buy'}, progress

FILL_OK = (10008, 10009)


_last_bar = [0]        # 上一次处理的 K 线时间戳

def current_bar_time():
    """当前 H4 K 线的时间戳（原版是图表周期，我们固定 H4）"""
    try:
        # 桥的 rates 接口 → 最近 2 根 H4（period 16388）
        r = mt5.copy_rates_from_pos(XAU, 16388, 0, 2)
        if r and len(r):
            return int(r[-1]['time'])
    except Exception:
        pass
    return int(time.time()) // 14400   # 兜底


def place_initial_pending():
    """原版 PlacePendingOrdersOnNewBar：现价上下各 15U 挂双向 stop 单，带好止损"""
    t = tick(XAU)
    if not t or not t.bid:
        return
    mid = (t.bid + t.ask) / 2.0
    dist_entry = u2p(ENTRY_U)     # 15U
    dist_exit = u2p(EXIT_U)       # 30U
    upper = norm(XAU, mid + dist_entry)   # buy stop 触发价
    lower = norm(XAU, mid - dist_entry)   # sell stop 触发价
    buy_sl = norm(XAU, upper - dist_exit)
    sell_sl = norm(XAU, lower + dist_exit)
    ok_any = False
    for ptype, price, sl, cmt in (
            (4, upper, buy_sl, '%slifmor_entry_buy' % PREFIX),     # ORDER_TYPE_BUY_STOP=4
            (5, lower, sell_sl, '%slifmor_entry_sell' % PREFIX)):  # ORDER_TYPE_SELL_STOP=5
        req = {'action': mt5.TRADE_ACTION_PENDING, 'symbol': XAU, 'volume': LOTS_XAU,
               'type': ptype, 'price': price, 'sl': sl, 'tp': 0, 'magic': MAGIC,
               'comment': cmt, 'type_time': mt5.ORDER_TIME_GTC, 'type_filling': 2}
        try:
            r = mt5.order_send(req)
            code = getattr(r, 'retcode', None)
        except Exception as e:
            code = 'ERR %s' % str(e)[:40]
        log('挂初始单 %s @%.3f SL=%.3f → %s' % (cmt.split(':')[-1], price, sl, code))
        if code in FILL_OK:
            ok_any = True
    if ok_any:
        notify('已挂双向初始单 · 上 %.0f / 下 %.0f · 各带 30U 止损' % (upper, lower))


def sync_initial_on_new_bar():
    """原版 SyncInitialPendingOrders：新 K 线时删掉旧挂单重挂（跟随最新价格）"""
    bt = current_bar_time()
    if bt == _last_bar[0]:
        return False
    _last_bar[0] = bt
    # 删除自己的初始挂单
    try:
        ords = mt5.orders_get(symbol=XAU) or ()
        for o in ords:
            c = str(getattr(o, 'comment', '') or '')
            if c.startswith(PREFIX) and ('entry_buy' in c or 'entry_sell' in c):
                mt5.order_send({'action': mt5.TRADE_ACTION_REMOVE, 'order': o.ticket})
        log('新 K 线 %s → 重挂初始单' % time.strftime('%m-%d %H:%M', time.localtime(bt)))
    except Exception as e:
        log('清旧挂单失败: %r' % e)
    place_initial_pending()
    return True


def xau_tick():
    positions = get_ours(XAU)
    if not positions:
        # ★ 原版行为：每根新 K 线都删旧挂单重挂（让挂单跟随最新价）
        if sync_initial_on_new_bar():
            return
        # 非新K线：只在完全没挂单时补挂（防手工删除）
        try:
            ords = mt5.orders_get(symbol=XAU) or ()
        except Exception:
            ords = ()
        mine_ords = [o for o in ords if str(getattr(o, 'comment', '') or '').startswith(PREFIX)]
        if not mine_ords:
            place_initial_pending()
        return
    t = tick(XAU)
    if t is None: return
    sell = positions[0].type == 1
    first = min(positions, key=lambda p: p.time).price_open   # 首单=最老那笔（不是最低价）
    last_newest = max(positions, key=lambda p: p.time).price_open
    progress = len(positions)
    extreme = min(t.bid, last_newest) if sell else max(t.ask, last_newest)

    # 加仓判定
    if progress < 5:
        dU = (first - t.bid) if sell else (t.ask - first)   # 价格差（=U，因 1U=$1）
        need = progress * u2p(ENTRY_U)
        if dU >= need:
            next_l = progress + 1
            if sum(x.volume for x in positions) + LOTS_XAU <= 0.10:
                ptype = 1 if sell else 0
                cmt = '%slifmor_add_sell_%d' % (PREFIX, next_l)
                r = send(XAU, ptype, LOTS_XAU, comment=cmt)
                code = getattr(r, 'retcode', None)
                log('XAU 加仓 %d 层: retcode=%s' % (next_l, code))
                if code == 10009: notify('XAU 加仓第 %d 层' % next_l)
                return  # 下轮再管理
    # 止损线
    if progress >= 5:
        sl = (first - (first - extreme) * 0.75) if sell else (first + (extreme - first) * 0.75)  # 追踪：已按价格算
    else:
        sl = (last_newest + u2p(EXIT_U)) if sell else (last_newest - u2p(EXIT_U))
    sl = norm(XAU, sl)
    for x in positions:
        cur = x.sl or 0
        if abs(cur - sl) > 0.01:
            r = modify_sltp(x, XAU, sl, 0)
            code = getattr(r, 'retcode', None)
            if code == 10009:
                log('XAU SL → %.2f' % sl)
            break  # 一次只改一张

# ============================== BTC 裸仓管理 ==============================
def btc_tick():
    positions = get_ours(BTC)
    if not positions: return
    pos = positions[0]
    # 不动仓位，但确保 SL 在保本线
    if pos.sl and abs(pos.sl - pos.price_open) < 0.01: return  # 已经保本
    if pos.price_open:
        r = modify_sltp(pos, BTC, pos.price_open, 0)
        code = getattr(r, 'retcode', None)
        if code == 10009:
            log('BTC SL → 保本 %.2f' % pos.price_open)
            notify('BTC SL → 保本线')

# ============================== 主循环 ==============================
_prev_pos = {}
_loop_count = [0]

def check_position_changes():
    global _prev_pos
    first_run = (not _prev_pos)
    cur = {}
    for sym in ('XAUUSDc','BTCUSDc'):
        for p in get_pos(sym):
            # ★ 用 comment 做键：挂单成交后 ticket 会变，但 comment 延续
            key = (p.comment or '') or str(p.ticket)
            cur[key] = (p.symbol, 'sell' if p.type==1 else 'buy', p.volume, p.price_open, p.profit, p.comment or '')
    if first_run:
        _prev_pos = cur; return
    for k in _prev_pos:
        if k not in cur:
            o=_prev_pos[k]
            notify('已平仓 %s %s %.2f手 @%.2f 浮盈 %.2f' % (o[0],o[1],o[2],o[3],o[4]))
            log('通知: 已平仓 %s %s %.2f @%.2f P/L %.2f' % (o[0],o[1],o[2],o[3],o[4]))
    for k in cur:
        if k not in _prev_pos:
            v=cur[k]
            notify('新持仓 %s %s %.2f手 @%.2f %s' % (v[0],v[1],v[2],v[3],v[5][:16]))
            log('通知: 新持仓 %s %s %.2f @%.2f %s' % (v[0],v[1],v[2],v[3],v[5][:16]))
        # 浮盈变动不通知（静默）
    _prev_pos = cur

def log_status():
    global _loop_count
    # 每分钟报一次状态（由主循环按计数器调用）
    for sym in ('XAUUSDc','BTCUSDc'):
        pos = get_pos(sym)
        t = tick(sym)
        if not pos or not t: continue
        for x in pos:
            if (x.comment or '').startswith('1:'):
                pnl = x.profit
                sl = x.sl or 0
                log('状态: %s %.2f手 @%.2f SL=%.2f 浮盈 %.2f bid %.2f' % (
                    sym, x.volume, x.price_open, sl, pnl, t.bid))
    # 影子加仓触发距离
    xau_ours = [p for p in get_pos(XAU) if (p.comment or '').startswith('1:')]
    if xau_ours and tick(XAU):
        tk = tick(XAU)
        first = min(xau_ours, key=lambda p: p.time).price_open
        prog = len(xau_ours)
        dU = (first - tk.bid) / 1.0
        need = prog * ENTRY_U
        log('状态: 加仓距离 %.1fU / %.1fU （还差 %.1fU）' % (dU, need, need - dU))
    # 每次都发通知（手机能看到状态）
    status_parts = []
    for sym in ('XAUUSDc','BTCUSDc'):
        for p in get_pos(sym):
            if (p.comment or '').startswith('1:'):
                status_parts.append('%s %.2f P/L %.2f' % (p.symbol, p.volume, p.profit))
    # 状态只写日志，不发通知（避免刷屏）


log('启动：XAUUSDc lifmor 金字塔 + BTCUSDc 裸仓持有')
while True:
    try:
        # 订阅检查（断线重连后自动恢复）
        try: tick(XAU)
        except: pass
        try: tick(BTC)
        except: pass
        xau_tick()
        btc_tick()
        check_position_changes()
        _loop_count[0] += 1
        if _loop_count[0] % 60 == 0:
            log_status()
    except Exception as e:
        log('循环错误: %r → 重连' % e)
        time.sleep(5)
        try: mt5.connect('127.0.0.1', 8956); mt5.initialize()
        except: pass
    time.sleep(POLL)
