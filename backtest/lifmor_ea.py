#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lifmor_ea.py — lifmor 策略的【原生 Python EA】

★ 设计约束（用户硬要求）：本文件必须能原封不动跑在真 MT5 上。
   ⇒ 只使用 MetaTrader5 官方包的 API：initialize/shutdown/symbol_info/
     symbol_info_tick/account_info/positions_get/orders_get/order_send
   ⇒ 没有回测专属代码、没有自创接口。回测时只需把 `MetaTrader5` 换成 shim。

运行方式：
  真机:  py -3 lifmor_ea.py            （Windows + MT5 终端 + 官方包）
  回测:  python3 backtest_runner.py    （自动注入 mt5_shim）

参数与实盘 chart01.chr 一致：15U 层距 / 30U 止损 / 5 层上限 / 75% 追踪
"""
import time
import sys

import MetaTrader5 as mt5

# ============================== 策略参数 ==============================
SYMBOL = "XAUUSDc"
MAGIC = 20260913
COMMENT_PREFIX = "1:"

POINTS_PER_U = 1000          # 1U = 1000 points（黄金 1U = $1.00）
ENTRY_DISTANCE_U = 15.0      # 加仓层距
EXIT_DISTANCE_U = 30.0       # 止损距离
MAX_LAYERS = 5
TRAIL_START_LAYER = 5        # 第 N 层起启用百分比追踪
TRAIL_PERCENT = 75.0         # 追踪比例（%）

LOTS = 0.01
MAX_TOTAL_LOTS = 0.10        # 风控上限
POLL_SECONDS = 3
AUTO_START = True            # 回测/独立运行=True；跟随 PC 实盘=False

# ============================== 状态 ==============================
_state = {
    "layers": 0,
    "first_price": 0.0,
    "last_price": 0.0,
    "extreme": 0.0,          # SELL 方向的谷底
    "side": None,            # 'sell' / 'buy'
}


def log(msg):
    print("[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg), flush=True)


def get_our_positions():
    """只认自己的仓位（按 comment 前缀）"""
    pos = mt5.positions_get(symbol=SYMBOL) or ()
    return [p for p in pos if (p.comment or "").startswith(COMMENT_PREFIX)]


def get_pc_positions():
    """PC 版 lifmor 的仓位（用于镜像对账）"""
    pos = mt5.positions_get(symbol=SYMBOL) or ()
    return [p for p in pos if (p.comment or "").startswith("lifmor")]


def u_to_price(u_value):
    si = mt5.symbol_info(SYMBOL)
    return u_value * POINTS_PER_U * si.point


def norm_price(p):
    si = mt5.symbol_info(SYMBOL)
    return round(p, si.digits)


def market_order(ptype, lots, sl=0.0, tp=0.0, comment=""):
    """市价开仓 —— 用 positionOpen 等价的标准 request（官方 API 可用）"""
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick is None:
        return None
    price = tick.ask if ptype == mt5.ORDER_TYPE_BUY else tick.bid
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": SYMBOL,
        "volume": lots,
        "type": ptype,
        "price": price,
        "sl": sl,
        "tp": tp,
        "magic": MAGIC,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
    }
    # filling 按品种能力自动协商
    si = mt5.symbol_info(SYMBOL)
    if si and si.filling_mode in (1, 3):
        req["type_filling"] = mt5.ORDER_FILLING_IOC
    else:
        req["type_filling"] = mt5.ORDER_FILLING_RETURN
    r = mt5.order_send(req)
    return r


def close_position(p, comment="close"):
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick is None:
        return None
    ctype = mt5.ORDER_TYPE_SELL if p.type == mt5.ORDER_TYPE_BUY else mt5.ORDER_TYPE_BUY
    price = tick.bid if p.type == mt5.ORDER_TYPE_BUY else tick.ask
    req = {
        "action": mt5.TRADE_ACTION_DEAL,
        "position": p.ticket,
        "symbol": SYMBOL,
        "volume": p.volume,
        "type": ctype,
        "price": price,
        "magic": MAGIC,
        "comment": comment,
        "type_time": mt5.ORDER_TIME_GTC,
    }
    return mt5.order_send(req)


def set_sl(p, sl, tp=None):
    req = {
        "action": mt5.TRADE_ACTION_SLTP,
        "symbol": SYMBOL,
        "position": p.ticket,
        "sl": norm_price(sl),
        "tp": norm_price(tp) if tp else (p.tp or 0.0),
    }
    return mt5.order_send(req)


# ============================== 策略核心 ==============================

def sync_state():
    """把内部状态与现实对齐（按最老那笔定首单价）"""
    mine = get_our_positions()
    if not mine:
        _state.update(layers=0, first_price=0.0, last_price=0.0,
                      extreme=0.0, side=None)
        return 0
    oldest = min(mine, key=lambda p: p.time)
    newest = max(mine, key=lambda p: p.time)
    _state["layers"] = len(mine)
    _state["first_price"] = oldest.price_open
    _state["last_price"] = newest.price_open
    _state["side"] = "sell" if oldest.type == mt5.ORDER_TYPE_SELL else "buy"
    return len(mine)


def should_add(tick):
    """加仓判定：信号方向距离 ≥ layers × ENTRY_DISTANCE_U"""
    if _state["layers"] <= 0 or _state["layers"] >= MAX_LAYERS:
        return False
    if _state["first_price"] <= 0:
        return False
    si = mt5.symbol_info(SYMBOL)
    if _state["side"] == "sell":
        dist = (_state["first_price"] - tick.bid) / (si.point * POINTS_PER_U)
    else:
        dist = (tick.ask - _state["first_price"]) / (si.point * POINTS_PER_U)
    return dist >= _state["layers"] * ENTRY_DISTANCE_U


def update_extreme(tick):
    if _state["side"] == "sell":
        if _state["extreme"] <= 0 or tick.bid < _state["extreme"]:
            _state["extreme"] = tick.bid
    else:
        if _state["extreme"] <= 0 or tick.ask > _state["extreme"]:
            _state["extreme"] = tick.ask


def calc_side_sl():
    """止损线：未到追踪层数 → 最新层 ± EXIT_U；到达后 → 首单与极值间按 75% 追踪"""
    if _state["layers"] <= 0:
        return 0.0
    if _state["layers"] >= TRAIL_START_LAYER:
        ratio = TRAIL_PERCENT / 100.0
        if _state["side"] == "sell":
            return _state["first_price"] - (_state["first_price"] - _state["extreme"]) * ratio
        else:
            return _state["first_price"] + (_state["extreme"] - _state["first_price"]) * ratio
    if _state["side"] == "sell":
        return _state["last_price"] + u_to_price(EXIT_DISTANCE_U)
    return _state["last_price"] - u_to_price(EXIT_DISTANCE_U)


def manage_stop_loss():
    """给同向所有仓位设置同一条止损线"""
    sl = calc_side_sl()
    if sl <= 0:
        return
    sl = norm_price(sl)
    for p in get_our_positions():
        cur = p.sl or 0.0
        if abs(cur - sl) < 0.01:
            continue
        r = set_sl(p, sl)
        code = getattr(r, "retcode", None) if r else None
        if code == mt5.TRADE_RETCODE_DONE:
            log("SL 更新 %.2f → %.2f (ticket %s)" % (cur, sl, p.ticket))
        else:
            log("SL 失败 code=%s (ticket %s)" % (code, p.ticket))


def maybe_add_layer(tick):
    if not should_add(tick):
        return
    next_layer = _state["layers"] + 1
    total = sum(p.volume for p in get_our_positions())
    if total + LOTS > MAX_TOTAL_LOTS + 1e-9:
        log("总手数上限，跳过加仓")
        return
    ctype = mt5.ORDER_TYPE_SELL if _state["side"] == "sell" else mt5.ORDER_TYPE_BUY
    comment = "%slifmor_add_%s_%d" % (COMMENT_PREFIX,
                                      "sell" if ctype == mt5.ORDER_TYPE_SELL else "buy",
                                      next_layer)
    r = market_order(ctype, LOTS, comment=comment)
    code = getattr(r, "retcode", None) if r else None
    log("加仓第 %d 层 → retcode=%s" % (next_layer, code))
    if code == mt5.TRADE_RETCODE_DONE:
        sync_state()


def maybe_mirror_first(tick):
    """无自有仓位时开首单。

    两种模式：
      - AUTO_START=True（回测/独立运行）：按策略信号自开首单（SELL）
      - AUTO_START=False（跟 PC 实盘）：镜像 PC 版 lifmor 的首单
    """
    if _state["layers"] > 0:
        return
    if AUTO_START:
        # 独立启动：开一个 SELL 首单（含止损），方向与实盘 lifmor 一致
        sl = norm_price(tick.bid + u_to_price(EXIT_DISTANCE_U))
        r = market_order(mt5.ORDER_TYPE_SELL, LOTS, sl=sl,
                         comment="%slifmor_entry_sell" % COMMENT_PREFIX)
        code = getattr(r, "retcode", None) if r else None
        log("自启动首单 → retcode=%s" % code)
        if code == mt5.TRADE_RETCODE_DONE:
            sync_state()
        return
    pc = get_pc_positions()
    if not pc:
        return
    oldest = min(pc, key=lambda p: p.time)
    ptype = mt5.ORDER_TYPE_SELL if oldest.type == mt5.ORDER_TYPE_SELL else mt5.ORDER_TYPE_BUY
    sl = norm_price(u_to_price(EXIT_DISTANCE_U) +
                    (tick.bid if ptype == mt5.ORDER_TYPE_SELL else tick.ask))
    comment = "%slifmor_entry_%s" % (COMMENT_PREFIX, "sell" if ptype == mt5.ORDER_TYPE_SELL else "buy")
    r = market_order(ptype, LOTS, sl=sl, comment=comment)
    code = getattr(r, "retcode", None) if r else None
    log("镜像首单 → retcode=%s" % code)
    if code == mt5.TRADE_RETCODE_DONE:
        sync_state()


# ============================== 主循环 ==============================

def on_tick_once():
    """一次决策循环（回测时由 harness 反复调用）"""
    tick = mt5.symbol_info_tick(SYMBOL)
    if tick is None:
        return
    sync_state()
    if _state["layers"] == 0:
        maybe_mirror_first(tick)
        return
    update_extreme(tick)
    maybe_add_layer(tick)
    manage_stop_loss()


def main():
    if not mt5.initialize():
        log("initialize 失败: %s" % str(mt5.last_error()))
        return 1
    log("lifmor EA 启动 · %s · %.2f手 · comment 前缀 %s" % (SYMBOL, LOTS, COMMENT_PREFIX))
    try:
        while True:
            try:
                on_tick_once()
            except Exception as e:
                log("循环错误: %r" % e)
            time.sleep(POLL_SECONDS)
    finally:
        mt5.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
