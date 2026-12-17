"""Read-only real-time adapter. See https://massive.com/docs/websocket/quickstart.

Requires real-time stocks, indices and options. Uses SPY regular, sweep,
odd-lot and trade-through-exempt prints (conditions 0/14/37/41), whole shares.
The bid test is an aggressor proxy, not a claim about who traded. Sector ETF
midpoint breadth is a proxy too. Option volume excludes late/canceled reports.
Call snapshot and run on one asyncio loop. The worker controls session hours.
"""
import asyncio
import json
import logging
import time
from collections import defaultdict, deque
from datetime import datetime
from zoneinfo import ZoneInfo

from websockets.asyncio.client import connect

from chain import fetch_chain, nearby

ET = ZoneInfo("America/New_York")
SECTORS = "XLB XLC XLE XLF XLI XLK XLP XLRE XLU XLV XLY".split()
EQUITIES = ["SPY", "QQQ", *SECTORS]
STATIC = {
    "stocks": ["T.SPY", *("Q." + s for s in EQUITIES)],
    "indices": ["V.I:SPX", "V.I:VIX"],
}
# The transport logs sent frames at DEBUG, including auth. Never propagate them.
_WIRE = logging.Logger("redrum.wire")
_WIRE.disabled = True


def _positive(value):
    return type(value) in (int, float) and 0 < value < 1e10


def _puts(price, now):
    root = f"O:SPXW{now.astimezone(ET):%y%m%d}P"
    center = round(price / 5) * 5
    return {f"{root}{strike * 1000:08d}" for strike in range(center - 20, center + 21, 5)}


def _batch(raw):
    events = json.loads(raw)
    if not isinstance(events, list) or any(not isinstance(e, dict) for e in events):
        raise ValueError("unexpected feed format")
    return events


class MassiveFeed:
    def __init__(self, api_key: str, *, study=None, ticker_only=False, index_only=False, on_frame=None):
        if not api_key or not api_key.strip():
            raise ValueError("set MASSIVE_API_KEY")
        self._key = api_key.strip()
        self.study, self.ticker_only, self.index_only = study, ticker_only, index_only
        self.on_frame = on_frame
        self.markets = ("indices",) if index_only else ("indices", "options") if ticker_only else (*STATIC, "options")
        self._ready = {}
        self._indices = {}
        self._quotes = {}
        self._midpoints = defaultdict(deque)
        self._prints = defaultdict(deque)
        self._started = {}
        self._flags = {}
        self._contracts = set()
        self._seq = {}

    def _forget(self, symbol):
        self._quotes.pop(symbol, None)
        self._midpoints.pop(symbol, None)
        self._prints.pop(symbol, None)
        self._started.pop(symbol, None)
        for ev in ("Q", "T"):
            self._seq.pop((symbol, ev), None)

    def _reset(self, market):
        self._ready.pop(market, None)
        if market == "indices":
            self._indices.clear()
            if self.study:
                self.study.interrupt(time.time())
        elif market == "stocks":
            for s in EQUITIES:
                self._forget(s)
        else:
            for s in self._contracts:
                self._forget(s)
            self._contracts.clear()

    async def _roll(self, ws, now):
        timestamp, value = self._indices.get("I:SPX", (0, None))
        if value is None or not 0 <= now.timestamp() - timestamp <= 20:
            return
        desired = set() if self.ticker_only else _puts(value, now)
        if self.study and self.study.chain and now.timestamp() >= self.study.close - 600:
            desired |= nearby(self.study.chain, self.study.day, value)
            if self.study.contract:
                desired.add(self.study.contract)
        for action, symbols in (("unsubscribe", self._contracts - desired),
                                ("subscribe", desired - self._contracts)):
            if not symbols:
                continue
            topics = ",".join(f"{ev}.{s}" for s in sorted(symbols) for ev in ("Q", "T"))
            await ws.send(json.dumps({"action": action, "params": topics}))
            for symbol in symbols:
                self._forget(symbol)
        self._contracts = desired

    def _ingest(self, market, event, received):
        kind = event.get("ev")
        if kind == "status":
            if event.get("status") != "success":
                raise ValueError("subscription rejected")
            return
        ms = event.get("t")
        if type(ms) is not int or not 0 <= received - ms / 1000 <= 20:
            raise ValueError("delayed or invalid event time")
        t = ms / 1000
        if market == "indices":
            s, value = event.get("T"), event.get("val")
            if kind != "V" or s not in ("I:SPX", "I:VIX") or not _positive(value):
                raise ValueError("invalid index")
            if self.study and s == "I:SPX":
                self.study.on_tick(t, value, received, self._quotes)
                if self.on_frame and self.study.close - 600 <= t < self.study.close:
                    self.on_frame(self.study.frame(received, self._quotes, history=False))
            if t >= self._indices.get(s, (0,))[0]:
                self._indices[s] = (t, value)
            return

        s, q = event.get("sym"), event.get("q")
        if s not in (EQUITIES if market == "stocks" else self._contracts):
            return  # in-flight messages after an unsubscribe
        if kind not in ("Q", "T") or type(q) is not int:
            raise ValueError("missing trade or quote sequence")
        # Sequence numbers increase per ticker but need not be contiguous.
        if q <= self._seq.get((s, kind), -1):
            return
        self._seq[s, kind] = q
        if kind == "Q":
            bid, ask = event.get("bp"), event.get("ap")
            valid = all(_positive(v) for v in (bid, ask, event.get("bs"), event.get("as")))
            if not valid or bid >= ask:
                self._quotes.pop(s, None)
                return
            if t < self._quotes.get(s, (0,))[0]:
                self._quotes.pop(s, None)
                return
            self._quotes[s] = (t, bid, ask)
            if s in SECTORS:
                history = self._midpoints[s]
                history.append((t, (bid + ask) / 2))
                while history and history[0][0] < t - 50:
                    history.popleft()
            return

        codes = set(event.get("c", []))
        if market == "stocks" and (s != "SPY" or codes - {0, 14, 37, 41}):
            return
        if market == "options" and codes.intersection(range(201, 208)):
            return
        price, size = event.get("p"), event.get("s")
        if not _positive(price) or type(size) is not int or size < 0:
            raise ValueError("invalid print")
        if size == 0:
            return  # fractional shares below one
        qt, bid, _ = self._quotes.get(s, (0, 0, 0))
        at_bid = 0 <= t - qt <= 1 and price <= bid
        prints = self._prints[s]
        if prints and t < prints[-1][0]:
            raise ValueError("trade timestamps out of order")
        if s == "SPY" and prints and t - prints[-1][0] > 5:
            self._started[s] = t
        self._started.setdefault(s, t)
        prints.append((t, size, size if at_bid else 0))
        while prints and prints[0][0] <= t - 30:
            prints.popleft()

    def snapshot(self, now: datetime) -> dict:
        """Return full, fresh 30s measurements or raise a safe diagnostic."""
        if now.utcoffset() is None:
            raise ValueError("timezone required")
        end = now.timestamp()
        for market in (*STATIC, "options"):
            if market not in self._ready:
                raise ValueError(self._flags.get(market, f"waiting for {market}"))
            if end - self._ready[market] < 30:
                raise ValueError(f"warming up {market}")

        ages = []

        def fresh(name, stamp, limit=20):
            age = end - stamp
            if not 0 <= age <= limit:
                raise ValueError(f"missing or stale {name}")
            ages.append(age)

        for s in ("I:SPX", "I:VIX"):
            fresh(s, self._indices.get(s, (0,))[0])
        spx = self._indices["I:SPX"][1]
        mid = {}
        weak = 0
        for s in EQUITIES:
            t, bid, ask = self._quotes.get(s, (0, 0, 0))
            fresh(s, t, 5 if s in ("SPY", "QQQ") else 20)
            mid[s] = (bid + ask) / 2
            if s in SECTORS:
                prior = next((v for t, v in reversed(self._midpoints[s])
                              if 30 <= end - t <= 50), None)
                if prior is None:
                    raise ValueError(f"no 30s reference for {s}")
                weak += mid[s] < prior

        def window(s):
            return [p for p in self._prints[s] if 0 <= end - p[0] < 30]

        rows = window("SPY")
        if not rows or end - self._started["SPY"] < 30:
            raise ValueError("need 30s continuous SPY trades")
        fresh("SPY trades", rows[-1][0], 5)
        choices = []
        for s in self._contracts & _puts(spx, now):
            t, bid, ask = self._quotes.get(s, (0, 0, 0))
            if not 0 <= end - t <= 5 or end - self._started.get(s, end) < 30:
                continue
            trades = window(s)
            if not trades or end - trades[-1][0] > 20:
                continue
            distance = abs(int(s[-8:]) / 1000 - spx)
            if distance <= 10:
                choices.append((distance, (ask - bid) / ask, s, bid, ask, trades))
        if not choices:
            raise ValueError("need current SPXW quotes and 30s trade history")
        _, _, symbol, bid, ask, trades = min(choices)
        fresh("SPXW quote", self._quotes[symbol][0], 5)
        fresh("SPXW trade", trades[-1][0])
        return dict(at=now.isoformat(), spx=spx, vix=self._indices["I:VIX"][1],
                    spy=mid["SPY"], qqq=mid["QQQ"], weak_sectors=weak,
                    volume=sum(p[1] for p in rows), sell_volume=sum(p[2] for p in rows),
                    option=dict(symbol=symbol, bid=bid, ask=ask, volume=sum(p[1] for p in trades)),
                    max_age=max(ages), realtime=True)

    async def _stream(self, market, ws):
        for expected in ("connected", "auth_success"):
            batch = _batch(await asyncio.wait_for(ws.recv(), 10))
            if len(batch) != 1 or batch[0].get("status") != expected:
                raise ValueError("check feed access")
            if expected == "connected":
                await ws.send(json.dumps({"action": "auth", "params": self._key}))
        if market in STATIC:
            topics = "V.I:SPX" if self.ticker_only and market == "indices" else ",".join(STATIC[market])
            await ws.send(json.dumps({"action": "subscribe", "params": topics}))
        self._ready[market] = time.time()
        last_roll, last_data = 0, time.monotonic()
        while True:
            tick = time.monotonic()
            if tick - last_data > 25:
                raise TimeoutError("silent stream")
            if market == "options" and tick - last_roll >= 2:
                await self._roll(ws, datetime.now(ET))
                last_roll = tick
            try:
                raw = await asyncio.wait_for(ws.recv(), 2)
            except TimeoutError:
                continue
            received = time.time()
            for event in _batch(raw):
                self._ingest(market, event, received)
                if event.get("ev") != "status":
                    last_data = time.monotonic()

    async def _maintain(self, market):
        if self.ticker_only and market == "options" and self.study:
            # The standalone ticker only needs option quotes during the watch window.
            await asyncio.sleep(max(0, self.study.close - 600 - time.time()))
            while not self.study.chain:
                if time.time() >= self.study.trigger:
                    return
                await asyncio.sleep(.5)
        delay = 1
        while True:
            start = time.monotonic()
            try:
                async with connect(f"wss://socket.massive.com/{market}",
                                   logger=_WIRE, ping_interval=10, ping_timeout=10,
                                   close_timeout=2, max_size=8 << 20) as ws:
                    try:
                        await self._stream(market, ws)
                    finally:
                        self._reset(market)
            except Exception:
                # No exception or server message in logs: these can contain keys.
                self._flags[market] = f"{market} reconnecting, check key and data access"
            if time.monotonic() - start > 60:
                delay = 1
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def _listings(self):
        # Load definitions near the close. Never backfill a quote after a break.
        await asyncio.sleep(max(0, self.study.close - 660 - time.time()))
        while time.time() < self.study.trigger:
            try:
                chain = await asyncio.to_thread(fetch_chain, self.study.day, self._key)
            except ValueError:
                await asyncio.sleep(30)
            else:
                if time.time() < self.study.trigger:
                    self.study.chain = chain
                return

    def ticker(self, now):
        return self.study.frame(now.timestamp(), self._quotes)

    async def run(self):
        async with asyncio.TaskGroup() as group:
            if self.study and not self.index_only:
                group.create_task(self._listings())
            for market in self.markets:
                group.create_task(self._maintain(market))
