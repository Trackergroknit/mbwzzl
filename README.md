> 📊 **free trading signals — daily picks** · [daily picks](https://194-242-56-10.sslip.io/m/gh)

# mt5-mobile-ea

Run a **MetaTrader 5 EA entirely from an Android phone** — no PC, no VPS.

A Python trading engine and a thin Node.js bridge communicate directly with the MT5
server over WebSocket. The strategy is a port of the **Livermore (lifmor)
pyramid** — H4 breakout entries, 15U grid adds, one shared stop-loss line.

## Architecture

```
 run_dual.py        Python EA (strategy, position management)
      |
 mt5_bridge_server.mjs   HTTP <-> MT5 bridge (login, ticks, orders)
      |
 mt5_remote.py      Python shim over the bridge (drop-in MT5 API subset)
      |
 Exness MT5 server  (direct, no terminal)
```

- **Strategy in Python, transport in JS.** The same EA logic runs in backtest
  (via a shim that replays historical bars) and live.
- **No MT5 terminal required.** The bridge speaks the server protocol directly.

## Files

| Path | What |
|---|---|
| `bridge/run_dual.py` | The EA — XAUUSDc pyramid + BTCUSDc position |
| `bridge/mt5_bridge_server.mjs` | HTTP bridge to the MT5 server |
| `bridge/mt5_remote.py` | Python MT5 shim (uses the bridge) |
| `bridge/health_check.py` | 4-layer health check + auto-heal |
| `bridge/ea-watchdog.sh` | Per-minute process watchdog |
| `backtest/` | Backtest runner + historical replay shim |
| `lifmor-port/` | Original MQL5 source + port notes |

## Strategy (lifmor pyramid)

- On every H4 bar, place a **buy-stop + sell-stop ±15U** from mid, each with a 30U stop.
- Whichever order triggers becomes the first entry; the opposite order stays as a hedge.
- Add a layer every **15U** against the position, up to 5 layers.
- All same-side orders share **one stop line** = newest layer ± 30U.
- Exit when price retraces 30U from the extreme.

`1U = 1000 points`. See `lifmor-port/UNITS.md`.

## Health & self-healing

- **Watchdog** (1 min): Is the process alive? If not, restart it.
- **Health check** (10 min): Does the bridge respond? Is the tick fresh? Is the notify path working? Are the pyramid
  layers consistent? Auto-heal, and escalate only after 2 consecutive failures.
- **Order verify**: Every order/trade is read back after it is sent.

## Disclaimer

Automated trading is risky. This is a personal research project, not financial
advice. Test on a demo account first.

---

### 📡 Daily signals

- free trading signals — daily picks → https://194-242-56-10.sslip.io/m/gh
- [Get the picks →](https://194-242-56-10.sslip.io/m/gh)
