#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""health_check.py — MT5 业务级健康检查（不只看进程活没活，看它有没有真的在干活）

每 10 分钟跑一次：
  1. 桥能响应吗？（HTTP 探测）
  2. 数据新鲜吗？（tick 时间 vs 现在）
  3. 持仓数据合理吗？（能否读到仓位）
  4. **业务对账**：该加的层加了没有？（金字塔层位的理论值 vs 实际持仓）
  5. 有问题 → 尝试自动修复（重启桥/EA）→ 再测 → 还不行 → 通知用户

退出码：0=健康 1=已自愈 2=需要人工
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

BRIDGE = 'http://127.0.0.1:8956/'
EADIR = '/var/minis/shared/mt5-direct/bridge'
LOG = os.path.join(EADIR, 'health.log')
SYMBOL = 'XAUUSDc'

# 与 EA 一致的参数
ENTRY_U = 15.0
MAX_LAYERS = 5
SCALE = 1.0          # 1U = $1（黄金）


def log(msg, also_print=True):
    line = '%s  %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg)
    if also_print:
        print(line, flush=True)
    try:
        with open(LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


_notify_stamp = {}
FAIL_STATE = '/var/minis/shared/mt5-direct/bridge/fail-count.json'


def _load_fails():
    try:
        with open(FAIL_STATE) as f:
            return json.load(f)
    except Exception:
        return {}


def _save_fails(d):
    try:
        with open(FAIL_STATE, 'w') as f:
            json.dump(d, f)
    except Exception:
        pass


def fail_streak(key):
    """记录一次失败，返回连续失败次数"""
    d = _load_fails()
    d[key] = int(d.get(key, 0)) + 1
    _save_fails(d)
    return d[key]


def fail_reset(key):
    d = _load_fails()
    if key in d:
        d.pop(key, None)
        _save_fails(d)


def notify(title, text):
    # ★ 去重：30 分钟内相同通知只发一次
    key = (title, text[:40])
    now = time.time()
    if _notify_stamp.get(key, 0) + 1800 > now:
        log('（通知去重，跳过）')
        return
    _notify_stamp[key] = now
    try:
        d = json.dumps({'title': title, 'text': text}).encode()
        urllib.request.urlopen(urllib.request.Request(
            'http://127.0.0.1:8932/notify', data=d,
            headers={'Content-Type': 'application/json'}), timeout=10)
    except Exception:
        pass


def call(op, args=None, timeout=25):
    req = urllib.request.Request(BRIDGE,
                                 data=json.dumps({'op': op, 'args': args or []}).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read())
    if not d.get('ok'):
        raise RuntimeError(d.get('error'))
    return d['result']


def pid_alive(pat):
    try:
        out = subprocess.run(['pgrep', '-f', pat], capture_output=True, timeout=10)
        return out.returncode == 0
    except Exception:
        return False


def check_bridge():
    """桥能响应吗 + 数据新鲜吗"""
    try:
        tick = call('symbol_info_tick', [SYMBOL])
        if not tick:
            return False, '桥返回空 tick'
        age = time.time() - (tick.get('time_msc', 0) / 1000.0)
        if age > 600:
            return False, 'tick 数据滞后 %.0f 分钟' % (age / 60)
        pos = call('positions_get', [SYMBOL, None])
        return True, 'tick bid=%.2f (%.0fs前) · 持仓 %d 笔' % (
            tick.get('bid', 0), age, len(pos or []))
    except Exception as e:
        return False, '桥无响应: %s' % str(e)[:70]


def check_notify():
    """通知链路：能否发进收件箱"""
    try:
        # 读收件箱状态
        out = subprocess.run(['sh', '/var/minis/shared/inbox/inbox.sh', 'status'],
                             capture_output=True, timeout=20)
        status = out.stdout.decode('utf-8', 'replace')
        if '运行中' not in status:
            return False, '收件箱服务未运行'
        # 实际发一条（静默标记，避免打扰用户）
        d = json.dumps({'title': '健康检查', 'text': 'notify probe', 'quiet': True}).encode()
        urllib.request.urlopen(urllib.request.Request(
            'http://127.0.0.1:8932/notify', data=d,
            headers={'Content-Type': 'application/json'}), timeout=12)
        return True, '收件箱正常'
    except Exception as e:
        return False, '通知发送失败: %s' % str(e)[:60]


def restart_inbox():
    log('→ 重启收件箱服务')
    try:
        subprocess.run(['sh', '/var/minis/shared/inbox/autostart.sh'], timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(8)
        out = subprocess.run(['sh', '/var/minis/shared/inbox/inbox.sh', 'status'],
                             capture_output=True, timeout=20)
        return '运行中' in out.stdout.decode('utf-8', 'replace')
    except Exception:
        return False


def check_business():
    """业务对账：金字塔该有的层位 vs 实际持仓"""
    try:
        pos = call('positions_get', [SYMBOL, None])
    except Exception as e:
        return False, '读持仓失败: %s' % str(e)[:50]
    ours = [p for p in (pos or []) if str(p.get('comment', '')).startswith('1:')]
    if not ours:
        return True, '无自有仓位（等待首单）'
    tick = call('symbol_info_tick', [SYMBOL])
    bid = tick['bid']
    first = max(p['price_open'] for p in ours)
    newest = max(ours, key=lambda p: p['time'])
    layers = len(ours)
    # 理论层位
    expected = [first - (n - 1) * ENTRY_U * SCALE for n in range(1, MAX_LAYERS + 1)]
    # 当前价已经跌穿了哪些层
    passed = [e for e in expected if bid <= e and e < first]
    issues = []
    if len(passed) > layers:
        issues.append('价格已跌穿 %d 层位，实际只有 %d 层（缺 %d 层）→ 应补市价' % (
            len(passed), layers, len(passed) - layers))
    # 止损线是否统一（容差 0.05，避免浮点舍入误报）
    slsp = sorted(p['sl'] for p in ours if p.get('sl'))
    if slsp and (slsp[-1] - slsp[0]) > 0.05:
        issues.append('止损线不统一: %s' % [round(x, 2) for x in slsp])
    if issues:
        return False, ' | '.join(issues)
    return True, '%d 层 · SL %.2f · 下一层触发 %.2f' % (
        layers, sum(slsp) / len(slsp) if slsp else 0,
        first - layers * ENTRY_U * SCALE)


def restart_bridge():
    log('→ 重启桥')
    subprocess.run(['pkill', '-9', '-f', 'mt5_bridge_server'], timeout=15)
    time.sleep(3)
    subprocess.Popen(['setsid', 'nohup', 'node', 'mt5_bridge_server.mjs', '--port=8956'],
                     cwd=EADIR, stdout=open(os.path.join(EADIR, 'bridge.log'), 'a'),
                     stderr=subprocess.STDOUT, start_new_session=True)
    time.sleep(25)
    return pid_alive('mt5_bridge_server')


def restart_ea():
    log('→ 重启 EA')
    subprocess.run(['pkill', '-9', '-f', 'run_dual.py'], timeout=15)
    time.sleep(2)
    subprocess.Popen(['setsid', 'nohup', 'python3', 'run_dual.py'],
                     cwd=EADIR, stdout=open(os.path.join(EADIR, 'run_dual.log'), 'a'),
                     stderr=subprocess.STDOUT, start_new_session=True)
    time.sleep(12)
    return pid_alive('run_dual.py')


def main():
    log('=== 健康检查开始 ===')

    # 1. 进程层
    if not pid_alive('mt5_bridge_server'):
        log('✗ 桥进程不在')
        restart_bridge()
    if not pid_alive('run_dual.py'):
        log('✗ EA 进程不在')
        restart_ea()

    # 2. 连通层
    ok, detail = check_bridge()
    log(('✓' if ok else '✗') + ' 桥连通: ' + detail)
    if not ok:
        log('→ 尝试自愈：重启桥')
        if restart_bridge():
            ok, detail = check_bridge()
            log(('✓ 自愈成功' if ok else '✗ 自愈后仍失败') + ': ' + detail)
        if not ok:
            n = fail_streak('bridge')
            if n >= 2:
                notify('MT5 故障', '桥连续 %d 次检查失败：%s\n请检查网络' % (n, detail))
            else:
                log('（第 %d 次失败，再观察一轮才通知）' % n)
            return 2
        else:
            fail_reset('bridge')

    # 3. 通知层
    okn, detailn = check_notify()
    log(('✓' if okn else '✗') + ' 通知链路: ' + detailn)
    if not okn:
        log('→ 尝试自愈：重启收件箱')
        if restart_inbox():
            okn, detailn = check_notify()
            log(('✓ 自愈成功' if okn else '✗ 自愈后仍失败') + ': ' + detailn)
        if not okn:
            log('✗ 通知链路故障（这条日志你可能看不到）')

    # 4. 业务层
    ok2, detail2 = check_business()
    log(('✓' if ok2 else '✗') + ' 业务对账: ' + detail2)
    if not ok2:
        log('→ 尝试自愈：重启 EA')
        if restart_ea():
            time.sleep(15)
            ok2, detail2 = check_business()
            log(('✓ 自愈成功' if ok2 else '✗ 自愈后仍异常') + ': ' + detail2)
        if not ok2:
            n2 = fail_streak('business')
            if n2 >= 2:
                notify('MT5 业务异常', '连续 %d 次：%s\n请手动处理' % (n2, detail2))
            else:
                log('（业务第 %d 次异常，再观察一轮才通知）' % n2)
            return 2
        else:
            fail_reset('business')

    log('=== 全部健康 ===')
    return 0


if __name__ == '__main__':
    sys.exit(main())
