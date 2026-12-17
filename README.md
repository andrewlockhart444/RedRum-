# RED RUM Ω · SPXW paper scanner

A read-only Python worker for studying whether a support break, failed retest and renewed selling coincide with a usable same-day put quote. No brokerage login, order API, X feed, AI vote or automatic execution. The demo uses invented prices. Neither the thresholds nor the strategy have been validated with historical market data.

## Final-minute ticker

Use the separate [SPXW closing range study](CLOSING.md) for the 2:58–2:59 p.m. Central setup. It observes both directions on incoming index updates, records reversals and adds an optional chain lookup. Open [the TradingView guide](TRADINGVIEW.md) for the chart-based version. For four offline examples run `python worker.py closing-demo` and open `closing-replay.html`. The study does not modify the regular scanner’s five-minute cutoff or push rules.

Run `python build_live.py` to create **RedRum-Live.html**. Open it in a browser for the Central countdown, chart links, manual range and break-even calculator, and a copy of the indicator. The embedded chart is view-only and can be delayed or unavailable. Automatic detection requires the Python worker with live data or the separately installed TradingView indicator.

## Try it in one minute

Use Python 3.11+ with the IANA time zone database. On systems without zone data, install the requirements first.

```sh
python worker.py demo
```

Open `redrum-replay.html` in a browser. **First event** jumps to the initial breakdown. Step through the reclaim at scan 15, then the failed retest at scan 30 and continuation at scan 31. The demo marks a market setup but withholds the push because there are no trader votes. Replay runs at one scan per second. The demo needs no keys, ignores external votes, never sends notifications and uses no persistent database.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

With Node 18+ run `node tests/live_ui.cjs` and `node tests/closing_ui.cjs` to exercise the display logic offline. These use simulated browser objects. Check actual phone layout, TradingView compilation, real-time feed access and delivery separately.

## Connect an authorized data feed

1. Check that your account permits real-time [stock trades](https://massive.com/docs/websocket/stocks/trades) and [quotes](https://massive.com/docs/websocket/stocks/quotes), [index values](https://massive.com/docs/websocket/indices/value) for SPX and VIX, and SPXW [trades](https://massive.com/docs/websocket/options/trades) and [quotes](https://massive.com/docs/websocket/options/quotes). Delayed access is insufficient. The worker never asks for a brokerage password.
2. Set `MASSIVE_API_KEY` privately in the process environment or hosting service. The worker does not load a .env file. Never commit secrets, data archives, personal records or account information.
3. During regular hours, run `python worker.py probe` for a one-time coverage check in 2026 or 2027. It waits up to 90 seconds for a fresh, complete observation. It does not store data or score setups.
4. To load a starting volume baseline, run `python worker.py seed --days 20`. It requests one completed SPY session at a time using [30-second bars](https://massive.com/docs/rest/stocks/aggregates/custom-bars). An incomplete day stops the import. Without a seed the scanner waits for at least five previously observed sessions per time slot.
5. Run `python worker.py paper`. Visit [the local dashboard](http://127.0.0.1:8765/) on the machine running the worker. Press Ctrl+C to stop. The dashboard shows the last 120 scans and refreshes every five seconds. It suppresses the latest signal if disconnected or more than 45 seconds old.

The main `paper` command only connects during **2027** core trading sessions, every 30 seconds from 08:30 through 14:59:30 Central, or through 11:59:30 on November 26. It stays idle before 2027, observes scheduled holidays and stops after 2027. The first slot is warm-up. Reconnects clear affected data, then require 30 seconds of observation. Late, missing or unusable scans reset the price pattern. Static hours cannot anticipate unscheduled closures or halts. See [NYSE hours](https://www.nyse.com/trade/hours-calendars) and [Cboe expiration hours](https://www.cboe.com/tradable-products/sp-500/spx-options/spx-specifications/).

## Read the signal

| Stage | Initial research rule |
| --- | --- |
| Pressure | SPY volume above 2× the average for that half-minute across 5–20 earlier sessions within 45 days. At least 55% of measured shares print at or below a bid no older than one second. |
| Break | SPX moves more than 0.05% below the lowest of ten preceding observations on elevated selling. Freeze that support level. |
| Retest | A later upward sample comes within 0.04% of support and stays below it. A reclaim or a setup older than five minutes cancels the sequence. |
| Continuation | On a separate scan, SPX makes a fresh low, pressure recurs and estimated sell volume rises more than 20% from the preceding scan. |
| Other markets | At least 8 of 11 sector ETF midpoints decline over roughly 30 seconds, VIX rises versus 90 seconds earlier, and both SPY and QQQ midpoints fall. |
| Quote | A same-day SPXW put within 0.5% of SPX, 10+ contracts traded in the window, and spread at most 10% of ask. The stream monitors nine candidate strikes at five-point increments and selects the nearest eligible fresh quote within ten points. |
| Risk | At least five minutes remain. SPX is no more than 0.35% below support. The same put was observed before the break and its ask has risen at most 50% from that reference. |

Each check is mandatory. A score below 90 also blocks a signal. Starting weights are 20 for pressure, 15 each for break and retest, 10 each for continuation, sectors, VIX and cross-market alignment, then 5 each for liquidity and risk. Marginal conditions cost up to 12 points if volume is below 2.5×, the sell estimate is below 60%, fewer than ten sectors fall, or fewer than 50 contracts trade. **The score is a rule summary. It has no calibrated probability interpretation.**

The support reclaim is an invalidation scenario. Downside levels are one and two times the distance back to support projected below SPX. They are hypothetical. Ask × 100 estimates one long put's debit before fees. The full debit can be lost. No fill, exit or stop price is assured.

SPY bid-side volume and sector ETF breadth are estimates. They cannot establish who traded or measure exchange-wide breadth. The adapter counts selected SPY sale conditions and whole shares. Historical bars can differ because of eligibility rules and corrections. Compare simultaneous samples and reconcile coverage before treating RVOL as calibrated. The option volume field counts observed prints and does not identify a buyer's intent. The worker does not compute Greeks, dealer exposure or news signals.

## Notifications and trader evidence

The market model can log `PAPER_RED` without external votes. **Pushes are off by default.** To enable paper notices, first provide [reviewed trader records and timestamped calls](TRADERS.md) using a local `TRADER_FILE` path or `--traders data/traders.json`. A trusted operator must maintain the file and review the evidence. No one is prequalified.

For an authorized [Pushover](https://pushover.net/api) recipient, set `PUSHOVER_TOKEN`, `PUSHOVER_USER` and `PAPER_PUSH=1` privately. Only the paper stream can attempt delivery. A market signal needs at least three independent bearish groups, at least 80% agreement and no opposing or conflicted groups **on that same scan**. Calls expire after five minutes. The next push requires at least ten minutes and a support change of at least 0.1% within the same session. Reservations persist across restarts. A crash or ambiguous response may lose a message because the worker does not retry. A provider acceptance does not guarantee phone delivery.

## Review results

The single-writer SQLite file defaults to `data/paper.sqlite`. Set `REDRUM_DB` or use `--db` to change it. Keep the DB, exported HTML and raw data private.

```sh
python worker.py report
python worker.py archive --out data/archive.jsonl
python worker.py replay --input data/archive.jsonl --out data/review.html
```

Each valid row includes offset-aware `at`, SPX and VIX values, SPY and QQQ midpoints, the declining sector count, SPY share and estimated sell counts, worst input age in seconds, plus an option symbol, bid, ask and 30-second contract count. See `demo.py` for exact names. Supply one JSON object per line sorted by time, each within two seconds after a half-minute boundary. A row with a valid timestamp but missing inputs records a rejection. Bad or duplicated time slots abort replay. Export to a new JSONL file each time.

Replay uses 2026–27 sessions, recomputes the prior-session baseline in memory and ignores stored signal labels. Include at least five earlier sessions per slot. Imported REST seed bars are absent from an archive, so the early results can differ from a seeded run. The exported dashboard shows the last 780 rows. Console metrics cover the whole input.

The report measures SPX point change five minutes later. It marks the put at the later bid versus the initial ask only for a matching contract. Pending or missing marks and different strikes do not count as wins. This limited subset can be biased. These are observations before fees, latency, slippage or actual fills. For a real study, separate training and held-out dates, measure missing coverage, compare signals with failures and evaluate subsequent paper sessions before changing thresholds.

## Optional headless deployment

The root [Dockerfile](https://docs.railway.com/builds/dockerfiles) starts a single paper worker with `--port 0`. No public HTTP service is required. If using Railway, set the same private environment variables and attach a [persistent volume](https://docs.railway.com/volumes) at `/data`. Make sure UID 10001 can write to the mount. The container defaults to `/data/paper.sqlite`. Run the optional seed command in the mounted container before normal observation. Avoid simultaneous workers or scheduled restarts. Hosting and data subscriptions may incur charges. Neither running tests nor cloning the repository deploys a service.
