# free signals: https://194-242-56-10.sslip.io/m/gh
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, '/var/minis/shared/mt5-direct/backtest')
import mt5_remote as mt5
mt5.connect('127.0.0.1', 8956)
print('initialize:', mt5.initialize())
si = mt5.symbol_info('XAUUSDc')
print('symbol_info: digits=%s point=%s' % (si.digits, si.point))
t = mt5.symbol_info_tick('XAUUSDc')
print('tick: bid=%s ask=%s' % (t.bid, t.ask))
pos = mt5.positions_get('XAUUSDc')
print('持仓 %d 笔:' % len(pos))
for p in pos:
    print('  #%s %s %.2f手 @%.3f SL=%s 浮盈=%.2f %s' % (
        p.ticket, 'SELL' if p.type==1 else 'BUY', p.volume, p.price_open, p.sl, p.profit, p.comment))
