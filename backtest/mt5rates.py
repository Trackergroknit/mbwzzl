#!/usr/bin/env python3
# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
# -*- coding: utf-8 -*-
"""mt5rates.py — 解析 MT5 WebTerminal 的历史 K 线二进制 → pandas DataFrame

记录结构（36 字节/条）: [int32 time(UTC秒)][double open][double high][double low][double close]
已验证: XAUUSDc H4 37728 字节 → 1048 条（37728 = 1048*36，整除）
"""
import struct
import pandas as pd


def parse_rates(path, tz_offset_hours=0):
    """把 .bin 原始 K 线解析成 DataFrame（index=UTC datetime）"""
    b = open(path, 'rb').read()
    rec = 36
    n = len(b) // rec
    if len(b) % rec:
        # 允许尾部不足一条（服务端可能带尾部元数据）
        pass
    rows = []
    for i in range(n):
        off = i * rec
        t = struct.unpack_from('<i', b, off)[0]
        o, h, l, c = struct.unpack_from('<4d', b, off + 4)
        if not (1000000000 < t < 2000000000):   # 时间戳合理性过滤
            continue
        if not (h >= l and h >= o and h >= c and l <= o and l <= c):
            continue                            # OHLC 合法性过滤
        rows.append((t, o, h, l, c))
    df = pd.DataFrame(rows, columns=['ts', 'Open', 'High', 'Low', 'Close'])
    df['time'] = pd.to_datetime(df['ts'], unit='s', utc=True)
    if tz_offset_hours:
        df['time'] = df['time'].dt.tz_convert(f'Etc/GMT{-tz_offset_hours:+d}')
    df = df.set_index('time').drop(columns=['ts']).sort_index()
    df = df[~df.index.duplicated(keep='first')]
    return df


if __name__ == '__main__':
    import sys
    p = sys.argv[1] if len(sys.argv) > 1 else '/var/minis/shared/mt5-direct/backtest/raw_XAUUSDc_240.bin'
    df = parse_rates(p)
    print(df.head(3))
    print('...')
    print(df.tail(3))
    print(f'\n共 {len(df)} 条 · {df.index[0]} → {df.index[-1]}')
    print('价格区间:', round(df.Low.min(), 2), '~', round(df.High.max(), 2))
    out = p.replace('.bin', '.csv')
    df.to_csv(out)
    print('已存 CSV:', out)
