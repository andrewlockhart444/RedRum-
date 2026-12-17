# SPX final-minute ticker for TradingView

This read-only overlay uses the one-minute candles on the selected chart. It can run independently of the Python worker and has no order, brokerage, trader-consensus or option-chain connection. Its optional alerts describe a price crossing only. The regular Red Rum paper scanner has separate confirmation rules.

## Set up the chart

1. Open [SPX from Spreadex](https://www.tradingview.com/symbols/SPX/?exchange=SPREADEX) to follow the chart source shown in the example, or open the [S&P 500 index feed](https://www.tradingview.com/symbols/SPX/) for comparison. Choose **Full chart**. Verify the provider in the symbol picker. `SPREADEX:SPX` and `SP:SPX` can print different highs and lows. Use one source consistently.
2. Select **1 minute** and standard candlesticks. Verify real-time data access on the selected feed. A delayed chart can miss the entire window.
3. In the Pine Editor, create a blank indicator, replace its contents with [last_minute.pine](last_minute.pine), save, and add it to the chart. Check the provider, latest SPX value and Central timestamp in the upper-right panel.
4. For optional paper notifications, set the indicator inputs **before** creating an alert. Select the indicator in **Create alert**, then choose **Any alert() function call**. For mobile delivery, select app notification and enable [TradingView notifications on the phone](https://www.tradingview.com/support/solutions/43000474389-how-to-receive-phone-notifications-for-alerts/). Recreate the alert after changing code, settings, symbol or interval. TradingView stores its own snapshot.
5. Start observation before the reference minute. The script must see an update during that minute. A chart or alert started in the last minute stays muted for that session. Verify that the chart compiles and the provider delivers timely updates before relying on any indication.

## Read the panel

| Phase | Regular close, Central | Scheduled early close, Central |
| --- | --- | --- |
| Start watching | 2:50 p.m. | 11:50 a.m. |
| Measure the complete candle | 2:58 p.m. | 11:58 a.m. |
| Watch for the first strict break | 2:59 p.m. | 11:59 a.m. |
| Stop | 3:00 p.m. | Noon |

The ten-minute shading is context. The two range levels use only the completed penultimate minute, including its wicks. A touch alone does nothing. The first move below its low is the put side. The first move above its high is the call side. An upward break consumes the only event even in bearish-only mode. Enable **Also alert on a first break above the high** to allow either direction.

A move back to the boundary or inside the range voids the displayed setup. A break of both sides is a whipsaw. Neither can issue a second alert or retract an earlier notification. The completed-bar triangles denote single-side excursions. **BOTH ?** means both levels traded through and one-minute OHLC alone cannot establish the sequence. Reloading a chart cannot reconstruct the exact intrabar trigger price or alert history.

The two grid values are illustrations. At a hypothetical downside break of 6,979.85 with five-point spacing, the next lower strike is 6,975. That put would be **out of the money** at that price. The nearest strictly in-the-money grid put is 6,980. The logic reverses for calls and advances one full step at an exact grid point. Confirm actual expiration, available strikes, bid/ask and cutoff in an authorized chain. The example does not define a reproducible exit level. Neither grid implies an exit, a fill or a profit.

## Limits

The timer and price update only when the chart runs on an incoming update. The timestamp records when the script ran. Exchange quotes may be older. No update means the display may freeze. The script mutes alerts outside the active minute and cannot certify sub-minute latency, detect every outage or account for unscheduled closures. Only the 2026 and 2027 scheduled sessions are enabled. Keep the dates aligned with [sessions.py](sessions.py).

[TradingView alert setup](https://www.tradingview.com/support/solutions/43000597494-alerts-on-alert-function/) · [Pine execution model](https://www.tradingview.com/pine-script-docs/language/execution-model/) · [Pine time](https://www.tradingview.com/pine-script-docs/concepts/time/) · [NYSE calendar](https://www.nyse.com/trade/hours-calendars) · [Cboe expiration hours](https://www.cboe.com/tradable-products/sp-500/spx-options/spx-specifications/)
