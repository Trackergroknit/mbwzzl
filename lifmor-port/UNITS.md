# lifmor 参数单位约定（U 是什么）

## 你说的「U」—— 我建议叫「**美元段（dollar segment）**」

你的叫法完全没问题，这是利弗莫尔金字塔交易者圈的常用说法。专业/通用的叫法有：

| 叫法 | 说明 |
|---|---|
| **Dollar Move（美元段）** | 价格每走 $X 就动作一次 —— 最直观 |
| **Grid Step / Layer Distance**（网格步距） | 网格/马丁类 EA 的标准术语 |
| **Price Increment**（价格增量） | 回测/量化里的中性叫法 |

**代码里我统一用 `u2p()` 函数**（u-to-price），一个地方定义换算，全部经过它：

```
1U = 1000 points（InpPointsPerU）
黄金 point = 0.001 → 1U = 1000 × 0.001 = $1.00
→ ENTRY_U=15 就是 $15，EXIT_U=30 就是 $30
```

## 当前参数（chart01.chr 实读 + 单位换算）

| 参数 | U 值 | 换算后价格 | 含义 |
|---|---|---|---|
| ENTRY_DISTANCE_U | 15.0 | **$15.00** | 每跌 $15 加一层 |
| EXIT_DISTANCE_U | 30.0 | **$30.00** | 止损距离 $30 |
| PER_U | 1000 点 | $1.00 | 1U 的定义 |

**这次 bug 的教训**：JS/Python 里 U 和价格混用，但 EA 的 MQL5 源码里 `UToPrice()` 函数是显式换算的（`u_value * POINTS_PER_U * point`）—— 我移植时丢了这层，30U 直接当 30 用了。虽然黄金恰好 1U=$1 数值相同（所以 PC 版看起来正常），但换品种（比如 BTC 的 point=0.01）就会**差 100 倍**。

**现在的代码**：所有 U 都经 `u2p()` 换算，BTC/其他品种也能直接用同一套参数逻辑。


---

📡 daily picks: [https://194-242-56-10.sslip.io/m/gh](https://194-242-56-10.sslip.io/m/gh)
