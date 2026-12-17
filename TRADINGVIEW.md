# SPX final-minute ticker for TradingView

This read-only overlay uses the one-minute candles on the selected chart. It can run independently of the Python worker and has no order, brokerage, trader-consensus or option-chain connection. Its optional alerts describe a price crossing only. The regular Red Rum paper scanner has separate confirmation rules.

## Set up the chart

1. Open [SPX from Spreadex](https://www.tradingview.com/symbols/SPX/?exchange=SPREADEX) to follow the chart source shown in the example, or open the [S&P 500 index feed](https://www.tradingview.com/symbols/SPX/) for comparison. Choose **Full chart**. Verify the provider in the symbol picker. `SPREADEX:SPX` and `SP:SPX` can print different highs and lows. Use one source consistently. The overlay accepts only those two provider and symbol pairs. The Spreadex feed can differ from the value used to settle the index option.
2. Select **1 minute** and standard candlesticks. Verify real-time data access on the selected feed. A delayed chart can miss the entire window.
3. In the Pine Editor, create a blank indicator, replace its contents with [last_minute.pine](last_minute.pine), save, and add it to the chart. Check the provider, latest SPX value and Central timestamp in the upper-right panel.
4. For optional paper notifications, set the indicator inputs **before** creating an alert. Select the indicator in **Create alert**, then choose **Any alert() function call**. For mobile delivery, select app notification and enable [TradingView notifications on the phone](https://www.tradingview.com/support/solutions/43000474389-how-to-receive-phone-notifications-for-alerts/). Recreate the alert after changing code, settings, symbol or interval. TradingView stores its own snapshot.
5. Start the chart and create the alert **before** the reference minute. The first live update must arrive within five seconds of its start. During the reference and final minutes a gap over five seconds mutes further alerts for the rest of the session. The same applies to a late start or backward clock jump. These checks use script execution time. They cannot prove how recent a quote is. Verify chart compilation and feed timeliness before relying on any indication.

## One-line phone alerts

In **Settings → Inputs** enable **Also alert on a first break above the high** and **Compact SPXW phone alerts**. Create one alert using **Any alert() function call** and **Notify in App**. Replace any old alert to avoid duplicates. Choose a name such as “SPX final minute · paper” so the notification is easy to identify.

| First strict SPX crossing in the final minute | Message |
| --- | --- |
| Above the previous minute’s high | 🟢 SPXW CALLS |
| Below the previous minute’s low | 🔴 SPXW PUTS |
| Only a touch, no break, ambiguous order or muted feed | Silent |

The short message describes an SPX observation. It carries no quote, expiration, fill or confirmation from the separate scanner. Check the alert timestamp. Ignore messages that arrive after the window, after a reversal or from a delayed chart. Compact mode only changes the text. With the upside setting off, a first upside break stays silent and consumes the session's event. TradingView delivers its own messages separately from ChatGPT.

## Read the panel

| Phase | Regular close, Central | Scheduled early close, Central |
| --- | --- | --- |
| Start watching | 2:50 p.m. | 11:50 a.m. |
| Measure the complete candle | 2:58 p.m. | 11:58 a.m. |
| Watch for the first strict break | 2:59 p.m. | 11:59 a.m. |
| Stop | 3:00 p.m. | Noon |

The ten-minute shading is context. **H / L so far** shows a developing range. A missing or flat reference candle cannot arm the study. The two range levels use only the completed penultimate minute, including its wicks. A touch alone does nothing. The first move below its low is the put side. The first move above its high is the call side. An upward break consumes the only event even in bearish-only mode. Enable **Also alert on a first break above the high** to allow either direction.

A move back to the boundary or inside the range voids the displayed setup. A break of both sides is a whipsaw. Neither can issue a second alert or retract an earlier notification. The panel keeps the original break time and price for review during the final minute, and hides grid values when the setup is void. The full message includes a cutoff. Disregard late messages. The completed-bar triangles denote single-side excursions. **BOTH ?** means both levels traded through and one-minute OHLC alone cannot establish the sequence. Reloading a chart cannot reconstruct the exact intrabar trigger price or alert history.

The two grid values are illustrations. At a hypothetical downside break of 6,979.85 with five-point spacing, the next lower strike is 6,975. That put would be **out of the money** at that price. The nearest strictly in-the-money grid put is 6,980. The logic reverses for calls and advances one full step at an exact grid point. Confirm actual expiration, available strikes, bid/ask and cutoff in an authorized chain. The example does not define a reproducible exit level. Neither grid implies an exit, a fill or a profit.

## Installation check

1. Open one saved chart on each supported source. Confirm the header matches the selected symbol. On a five-minute chart or a different symbol, expect an error.
2. On a completed trading day, compare the two plotted levels against the reference candle's high and low. Changing the chart's displayed time zone should leave the Central labels unchanged. Historical markers do not prove that a live alert would have fired.
3. During a live reference minute, verify that the running high and low update and then lock. Check the alert log afterward. The first strict break can produce at most one paper notification, and a touch alone cannot produce one. Repeat after a script change only after deleting the old server alert and creating a new one.

## Limits

The timer and price update only when the chart runs on an incoming update. The timestamp records when the script ran. Exchange quotes may be older. No update means the display may freeze. The script mutes alerts outside the active minute and cannot certify sub-minute latency, detect every outage or account for unscheduled closures. On a quiet feed, even a valid market may hit the five-second mute. The gap warning can only appear on the next update. Only the 2026 and 2027 scheduled sessions are enabled. Keep the dates aligned with [sessions.py](sessions.py).

[TradingView alert setup](https://www.tradingview.com/support/solutions/43000597494-alerts-on-alert-function/) · [TradingView server alert snapshots](https://www.tradingview.com/pine-script-docs/concepts/alerts/) · [Pine execution model](https://www.tradingview.com/pine-script-docs/language/execution-model/) · [Pine time](https://www.tradingview.com/pine-script-docs/concepts/time/) · [NYSE calendar](https://www.nyse.com/trade/hours-calendars) · [Cboe expiration hours](https://www.cboe.com/tradable-products/sp-500/spx-options/spx-specifications/)
