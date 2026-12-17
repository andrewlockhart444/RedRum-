# SPXW final-minute range break

This study records one price event per closing session. The core scanner still applies its separate volume, retest, risk and consensus rules, including its cutoff for new signals in the last five minutes. A final-minute crossing does not authorize a RED ALERT or place an order.

## Run the ticker

Use Python 3.11+ and the [project setup](README.md). Use the demo without network access or credentials.

| Goal | Command |
| --- | --- |
| Try four synthetic paths | `python worker.py closing-demo` |
| Watch the SPX stream without option data | `python worker.py ticker --index-only` |
| Add SPXW listings and quotes | `python worker.py ticker` |
| Run both scanners during 2027 | `python worker.py paper` |
| Replay an observed date | `python worker.py closing-review --date 2027-01-06 --out data/review.html` |
| Count observed events | `python worker.py closing-report` |

**Use one worker at a time.** The standalone ticker supports 2026 and 2027 sessions. The integrated paper scanner only streams in 2027. The local server binds to loopback. Visit [the closing ticker](http://127.0.0.1:8765/closing) on that same machine. The default Docker command is headless. Use the [TradingView overlay](TRADINGVIEW.md) for a separate chart-based mobile workflow.

For live observations, set `MASSIVE_API_KEY` privately in the environment. Verify entitlement to the real-time [SPX index feed](https://massive.com/docs/websocket/indices/value) and, for contracts, [definitions](https://massive.com/docs/rest/options/contracts/all-contracts), [trades](https://massive.com/docs/websocket/options/trades) and [quotes](https://massive.com/docs/websocket/options/quotes). Keep keys and licensed data outside Git. There is no fallback to simulated prices in stream mode. No account or order access is needed.

## Rules to retain

| Event | Central time on a full day | Behavior |
| --- | --- | --- |
| Watch | 2:50 p.m. | Collect the final ten minutes for context. |
| Reference | 2:58:00–2:58:59.999 p.m. | Collect the entire one-minute high and low including wicks. |
| Freeze | 2:59:00 p.m. | Lock the range. A boundary touch is insufficient. |
| First break | From 2:59:00 to just before 3 p.m. | Below the low marks a put observation. Above the high marks a call observation. Evaluate every incoming index value. |
| Reversal | Before the close | Record re-entry at the broken boundary or inside the range. Flag a break of both sides as a whipsaw. Never take a second signal. |
| Cutoff | 3 p.m. | End the study. No assumed sale, exercise, or settlement value. |

Times use America/Chicago with daylight saving. On a scheduled half-day, use 11:50 a.m., 11:58 a.m., 11:59 a.m. and noon. See [NYSE calendar](https://www.nyse.com/trade/hours-calendars) and [Cboe SPXW cutoff](https://www.cboe.com/tradable-products/sp-500/spx-options/spx-specifications/). Unscheduled closures are outside this calendar.

The video uses Spreadex. The Python feed uses Massive I:SPX. A CFD price and a cash index value can differ. Each implementation computes its range and trigger from the same source. Never splice a range from one chart onto another.

### Which strike?

The example moves from 6,979.85 to a 6,975 put. At the stated index value this is out of the money. Assuming five-point spacing, 6,980 would be the closest strictly in-the-money put. The ticker shows both interpretations at the first break. For calls the directional strike is above spot and the in-the-money alternative is below. When spot equals a listed strike, the study steps past it. It never labels the directional strike as a verified fill.

At about 11 minutes to close, the full ticker requests that day's SPXW listings. In the last ten minutes it follows nearby calls and puts, retaining the directional contract after the first crossing. Only a strike from the retrieved definitions is displayed in the Python ticker. Missing definitions leave the strike fields blank. The chart overlay uses a labeled hypothetical grid instead.

### Exit and evidence

The source says to watch the next level without specifying a formula. Pre-mark levels for one date if available. For example, `python worker.py ticker --date 2027-01-06 --levels 6975 6990` uses fictional numbers for illustration. The nearest supplied level strictly beyond the first break in its direction is tracked until a reversal. With no levels, the target stays unset. A level touch is a price observation, never an option fill.

The following choices are implementation safeguards, not validated trading rules.

- A gap over five seconds during the reference or trigger, an out-of-order index event, a delayed tick over three seconds, a disconnect or a missing range can block the study. Connect before the reference minute. No catch-up alerts.
- The browser polls the local state every 500 ms. Incoming index events drive the detector directly, independently of display refresh. A fresh index value is mandatory. A lost or stale display hides the setup.
- A same-day directional ask is recorded at the break only if a two-sided quote was already available, no more than two seconds old, with a spread at most 10% of ask. A later quote cannot backfill that field. The contract can lose its entire premium.
- The local SQLite journal keeps final-window observations separately in `closing_ticks`. Recorded replays use the event sequence observed by the worker. The report separates incomplete sessions, first direction, returns into range, two-sided breaks, usable quotes and pre-marked levels. These counts can overlap. No observed sessions means no evidence.
- One-minute bars alone cannot reconstruct which boundary broke first when both were breached. Two 30-second samples cannot reliably recover the one-minute high or low either. No return from any example was used to fit or validate the rules.

Verify real-time access, exchange cutoffs and broker rules separately. Treat all results as unvalidated research. The source's return claims are unverified.
