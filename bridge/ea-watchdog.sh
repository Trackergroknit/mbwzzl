#!/bin/sh
# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
# MT5 EA 看门狗 —— 桥和 EA 任何一个死了就拉起，并推手机通知
LOG=/var/minis/shared/mt5-direct/bridge/watchdog.log
BRIDGE=/var/minis/shared/mt5-direct/bridge/mt5_bridge_server.mjs
EADIR=/var/minis/shared/mt5-direct/bridge
ts() { date '+%F %T'; }
NOTIFY_STAMP=/tmp/mt5-notify-stamp
notify() {
  # ★ 去重：30 分钟内同类通知只发一次（防轰炸）
  KEY=$(echo "$1" | md5sum | cut -c1-8)
  NOW=$(date +%s)
  if [ -f "$NOTIFY_STAMP" ]; then
    LAST=$(grep "^$KEY " "$NOTIFY_STAMP" 2>/dev/null | awk '{print $2}')
    [ -n "$LAST" ] && [ $((NOW - LAST)) -lt 1800 ] && return 0
  fi
  echo "$KEY $NOW" >> "$NOTIFY_STAMP"
  # 只保留最近 50 条
  tail -50 "$NOTIFY_STAMP" > "$NOTIFY_STAMP.tmp" 2>/dev/null && mv "$NOTIFY_STAMP.tmp" "$NOTIFY_STAMP"
  python3 -c "
import urllib.request,json,sys
d=json.dumps({'title':'MT5 看门狗','text':sys.argv[1]}).encode()
try: urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8932/notify',data=d,headers={'Content-Type':'application/json'}),timeout=8)
except: pass
" "$1" 2>/dev/null
}
# 1. 桥
# 冷却：30 分钟内最多重启一次（避免通知轰炸 + 激怒服务器）
COOL=/tmp/mt5-watchdog-cool
NOW=$(date +%s)
if [ -f "$COOL" ]; then
  LAST=$(cat "$COOL" 2>/dev/null || echo 0)
  [ $((NOW - LAST)) -lt 1800 ] && exit 0  # 30 分钟冷却
fi
echo $NOW > "$COOL"

# 桥健康 = 进程在 + HTTP 200（503/500 也算不健康）
BRIDGE_OK=0
if pgrep -f 'mt5_bridge_server' >/dev/null; then
  CODE=$(timeout 12 curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:8956/ \
    -H 'Content-Type: application/json' -d '{"op":"symbol_info_tick","args":["XAUUSDc"]}' 2>/dev/null)
  [ "$CODE" = "200" ] && BRIDGE_OK=1
fi
if [ "$BRIDGE_OK" = "1" ]; then
  rm -f /tmp/mt5-fail-streak
fi
if [ "$BRIDGE_OK" != "1" ]; then
  # ★ 若桥自己标记了"登录冷却"，说明服务器在限流 —— 别重启，等它自己恢复
  if [ -f /tmp/mt5-login-cooldown ]; then
    COOL_UNTIL=$(cat /tmp/mt5-login-cooldown 2>/dev/null || echo 0)
    if [ "$(date +%s)" -lt "$COOL_UNTIL" ]; then
      exit 0
    fi
    rm -f /tmp/mt5-login-cooldown
  fi
  # ★ 连续 2 次异常才重启/通知（MT5 本身不稳定，单次失败忽略）
  FS=/tmp/mt5-fail-streak
  N=$(cat $FS 2>/dev/null || echo 0)
  N=$((N + 1))
  echo $N > $FS
  if [ "$N" -lt 2 ]; then
    echo "$(ts) 桥异常第 $N 次，再观察一轮" >> $LOG
    exit 0
  fi
  pgrep -f 'mt5_bridge_server' >/dev/null && { echo "$(ts) 桥连续 $N 次异常，重启" >> $LOG; pkill -9 -f 'mt5_bridge_server'; sleep 2; }
  echo "$(ts) 桥不在/不健康，拉起" >> $LOG
  cd $EADIR && setsid nohup node $BRIDGE --port=8956 >> $EADIR/bridge.log 2>&1 &
  sleep 20
  pgrep -f 'mt5_bridge_server' >/dev/null && notify "桥已自动拉起 ✓（$(date +%H:%M)）" || notify "桥拉起失败 ✗"
fi
# 2. EA
if ! pgrep -f 'run_dual.py' >/dev/null; then
  echo "$(ts) EA 不在，拉起" >> $LOG
  cd $EADIR && setsid nohup python3 run_dual.py >> $EADIR/run_dual.log 2>&1 &
  sleep 8
  pgrep -f 'run_dual.py' >/dev/null && notify "EA 已自动拉起 ✓" || notify "EA 拉起失败 ✗"
fi
