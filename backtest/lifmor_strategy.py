#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lifmor_strategy.py — lifmor EA 的策略层（与 JS 实盘版共享同一套参数语义）

设计要点：这是"通用策略"的第一份实现。策略只描述意图（加仓/止损/出场），
不关心是谁在执行 —— 回测时由 backtesting 引擎执行，实盘时由 JS 适配层执行。

参数与实盘一致（chart01.chr 实读）：
  ENTRY_U=15 加仓层距 / EXIT_U=30 止损距离 / MAX_LAYERS=5 / TRAIL_START=5 / TRAIL_PCT=75%
  PER_U=1000 points = 1U（黄金 1U = $1）
"""
import pandas as pd
from backtesting import Strategy


class LifmorStrategy(Strategy):
    """利弗莫尔式金字塔：首单 → 顺趋势层距加仓 → 固定止损 → 百分比追踪"""

    # —— 与 MT5 EA 对齐的参数 ——
    entry_u = 15.0          # 加仓层距（U）
    exit_u = 30.0           # 止损距离（U）
    max_layers = 5          # 最大层数
    trail_start_layer = 5   # 第 N 层起启用百分比追踪
    trail_pct = 0.75        # 追踪比例
    lots = 1.0              # 回测单位（1=满仓单位；实盘对应 0.01 手）

    def init(self):
        self.first_price = None      # 首单价（最老那笔）
        self.last_price = None       # 最新层价
        self.extreme = None          # 谷底/峰值
        self.layers = 0              # 当前层数

    def next(self):
        price = self.data.Close[-1]
        high = self.data.High[-1]
        low = self.data.Low[-1]

        # 无仓：开首单（SELL，与当前实盘方向一致）
        if self.layers == 0:
            if not self.position:
                self.sell()
                self.first_price = price
                self.last_price = price
                self.extreme = price
                self.layers = 1
            return

        # 更新谷底（SELL 方向：越低越好）
        if self.extreme is None or low < self.extreme:
            self.extreme = low

        # 加仓判定：信号方向距离 ≥ layers × entry_u
        if self.layers < self.max_layers:
            dist_u = self.first_price - price      # SELL：价格下跌为正
            need = self.layers * self.entry_u
            if dist_u >= need:
                self.sell()
                self.last_price = price
                self.layers += 1
                return

        # 止损线计算
        if self.layers >= self.trail_start_layer:
            # 百分比追踪：SL 在首单与谷底之间的 trail_pct 位置
            sl = self.first_price - (self.first_price - self.extreme) * self.trail_pct
        else:
            # 固定距离：最新层 + exit_u
            sl = self.last_price + self.exit_u

        # 触发止损 → 平掉全部
        if high >= sl:
            self.position.close()
            self.layers = 0
            self.first_price = self.last_price = self.extreme = None


if __name__ == '__main__':
    from backtesting import Backtest
    import sys
    csv = sys.argv[1] if len(sys.argv) > 1 else '/var/minis/shared/mt5-direct/backtest/raw_XAUUSDc_240.csv'
    df = pd.read_csv(csv, index_col=0, parse_dates=True)
    df.columns = [c.strip() for c in df.columns]
    bt = Backtest(df, LifmorStrategy, cash=100000, commission=0.0002,
                  exclusive_orders=False, trade_on_close=True, margin=1/100)
    stats = bt.run()
    print(stats[['Start', 'End', 'Duration', '# Trades', 'Return [%]', 'Max. Drawdown [%]',
                 'Win Rate [%]', 'Sharpe Ratio']].to_string())
