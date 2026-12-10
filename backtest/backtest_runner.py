#!/usr/bin/env python3
# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
# -*- coding: utf-8 -*-
"""backtest_runner.py — 用真实历史数据回测【原生 Python EA】

原理（关键）：
  1. sys.modules['MetaTrader5'] = mt5_shim   ← 把官方包替换成模拟器
  2. import lifmor_ea                        ← EA 代码一行不改
  3. 逐根 bar 推进模拟器，每根 bar 调用 EA.on_tick_once()

⇒ 同一份 EA 代码：真机跑官方包，回测跑 shim，手机跑 JS 适配层。
"""
import sys
import os
import importlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pandas as pd

import mt5_shim


def load_data(csv_path):
    df = pd.read_csv(csv_path, index_col=0, parse_dates=True)
    df.columns = [c.strip() for c in df.columns]
    need = ['Open', 'High', 'Low', 'Close']
    for c in need:
        if c not in df.columns:
            raise ValueError('缺少列: %s' % c)
    return df[need]


def run_backtest(csv_path, symbol='XAUUSDc', balance=10000.0, verbose=True):
    df = load_data(csv_path)
    sim = mt5_shim.MT5Simulator(df, symbol=symbol, balance=balance,
                               digits=3, point=0.001, spread_points=260,
                               contract_size=1.0, tick_value=0.1, verbose=verbose)

    # ★ 关键：注入 shim 后再导入 EA —— EA 完全不知道自己在回测
    sys.modules['MetaTrader5'] = mt5_shim
    mt5_shim.attach(sim)
    if 'lifmor_ea' in sys.modules:
        del sys.modules['lifmor_ea']
    ea = importlib.import_module('lifmor_ea')

    equity_curve, trades_log = [], []
    max_layers_seen = 0

    for i in range(len(df)):
        sim.set_bar(i)
        try:
            ea.on_tick_once()
        except Exception as e:
            if verbose:
                print('  bar %d EA 异常: %r' % (i, e))
        n = len(sim._positions)
        max_layers_seen = max(max_layers_seen, n)
        eq = sim._balance + sum(mt5_shim._unrealized(sim, p) for p in sim._positions)
        equity_curve.append((df.index[i], eq, n))

    # 收尾清仓
    if sim._positions:
        mt5_shim.close_all_positions(sim)

    # 统计
    final_balance = sim._balance
    ret_pct = (final_balance - balance) / balance * 100
    deals_close = [d for d in sim._deals if d.entry == 1]
    wins = [d for d in deals_close if d.profit > 0]
    losses = [d for d in deals_close if d.profit <= 0]

    print('\n' + '=' * 58)
    print('回测结果 · %s · %d 根 bar' % (symbol, len(df)))
    print('=' * 58)
    print('区间          %s → %s' % (df.index[0], df.index[-1]))
    print('初始资金      %.2f' % balance)
    print('最终余额      %.2f   (%+.2f%%)' % (final_balance, ret_pct))
    print('平仓次数      %d' % len(deals_close))
    print('  盈利 %d / 亏损 %d   胜率 %.1f%%' % (
        len(wins), len(losses), (len(wins) / len(deals_close) * 100) if deals_close else 0))
    print('  止损触发 %d · 止盈触发 %d' % (sim._sl_hits, sim._tp_hits))
    print('最大同时层数  %d' % max_layers_seen)
    if equity_curve:
        peak = max(e for _, e, _ in equity_curve)
        low = min(e for _, e, _ in equity_curve)
        print('权益峰值      %.2f' % peak)
        print('权益谷底      %.2f' % low)
        print('最大回撤      %.2f%%' % ((peak - low) / peak * 100 if peak else 0))
    print('=' * 58)
    return {
        'final_balance': final_balance, 'return_pct': ret_pct,
        'trades': len(deals_close), 'win_rate': (len(wins) / len(deals_close) * 100) if deals_close else 0,
        'max_layers': max_layers_seen, 'equity_curve': equity_curve,
    }


if __name__ == '__main__':
    csv = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'raw_XAUUSDc_240.csv')
    bal = float(sys.argv[2]) if len(sys.argv) > 2 else 10000.0
    run_backtest(csv, balance=bal)
