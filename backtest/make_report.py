#!/usr/bin/env python3
# 📡 Trading signals: https://194-242-56-10.sslip.io/m/gh
# -*- coding: utf-8 -*-
"""make_report.py — 生成【完全离线自包含】的回测报告 HTML

backtesting 默认引用 cdn.bokeh.org（被墙 → 白屏）。
本脚本把 bokeh 的 JS 内联进 HTML，生成单文件报告，任何环境都能打开。
"""
import io
import os
import re
import sys

BOKEH_JS_DIR = '/usr/lib/python3.12/site-packages/bokeh/server/static/js'


def inline_bokeh(html_path, out_path=None):
    """把 HTML 里的 bokeh CDN 引用替换为本地内联 JS"""
    out_path = out_path or html_path
    h = io.open(html_path, encoding='utf-8').read()

    # 找出 CDN 引用（可能带 integrity/crossorigin）
    pat = re.compile(r'<script[^>]*src="https://cdn\.bokeh\.org/bokeh/release/(bokeh[^"]*?)"[^>]*></script>')

    def repl(m):
        fname = m.group(1)                       # 例: bokeh-3.10.0.min.js
        # 映射到本地文件名：bokeh-3.10.0.min.js → bokeh.min.js
        local = re.sub(r'-[\d.]+\.', '.', fname)  # bokeh.min.js
        path = os.path.join(BOKEH_JS_DIR, local)
        if not os.path.exists(path):
            # 退路：找同前缀的 min.js
            base = fname.split('-')[0]
            cands = [f for f in os.listdir(BOKEH_JS_DIR)
                     if f.startswith(base) and f.endswith('.min.js') and 'widgets' not in f and 'api' not in f]
            if cands:
                path = os.path.join(BOKEH_JS_DIR, cands[0])
            else:
                return m.group(0)                # 找不到就保持原样
        js = io.open(path, encoding='utf-8').read()
        return '<script type="text/javascript">\n%s\n</script>' % js

    h2, n = pat.subn(repl, h)
    if n == 0:
        print('  未找到 bokeh CDN 引用（可能已内联）')
    else:
        print('  已内联 %d 个 bokeh 资源' % n)
    io.open(out_path, 'w', encoding='utf-8').write(h2)
    print('  报告大小: %.1f MB → %s' % (len(h2) / 1048576, out_path))
    return out_path


if __name__ == '__main__':
    p = sys.argv[1] if len(sys.argv) > 1 else 'backtest_report.html'
    inline_bokeh(p)
