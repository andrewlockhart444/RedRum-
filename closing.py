"""Final-minute range study. All times use provider event time, never receipt bars."""
from bisect import bisect_left, bisect_right
from collections import deque
from datetime import datetime
from math import isfinite

from chain import symbol
from sessions import CT, bounds

MAX_QUOTE_AGE = 2
MAX_TICK_DELAY = 3
MAX_INDEX_GAP = 5


def ct(stamp):
    return datetime.fromtimestamp(stamp, CT).isoformat(timespec='milliseconds')


def valid_price(x):
    return type(x) in (int, float) and 0 < x < 100000 and isfinite(x)


def adjacent(strikes, price, side):
    """Strictly next strike along the break, and nearest strike already ITM."""
    i, j = bisect_left(strikes, price), bisect_right(strikes, price)
    below = strikes[i-1] if i else None
    above = strikes[j] if j < len(strikes) else None
    return (below, above) if side == 'P' else (above, below)


def fresh_quote(quotes, name, stamp, *, received=None):
    """Check both event time and the time at which the observer could first act."""
    if name is None or name not in quotes:
        return None
    value = quotes[name]
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        return None
    t, bid, ask = value
    received = stamp if received is None else received
    if (type(t) not in (float, int) or not valid_price(bid) or not valid_price(ask)
            or bid >= ask or not t <= stamp <= received or received - t > MAX_QUOTE_AGE):
        return None
    return dict(symbol=name, bid=bid, ask=ask, age=round(received-t, 3))


def idle(now):
    if now.utcoffset() is None:
        raise ValueError("Time zone required")
    local = now.astimezone(CT)
    hours = bounds(local.date())
    open_now = hours and hours[0] <= local < hours[1]
    return dict(at=local.isoformat(), close=hours[1].isoformat() if hours else None,
                phase="WAITING" if open_now else "CLOSED", source="Massive · I:SPX",
                reason="Waiting for the index stream" if open_now else "Outside the regular session",
                trail=[], price=None, age=None, valid=False)


class ClosingStudy:
    """One instance per cash session. A missed reference or trigger cannot be rebuilt."""
    def __init__(self, day, *, levels=(), source="Massive · I:SPX"):
        hours = bounds(day)
        if not hours:
            raise ValueError('No supported session')
        if any(not valid_price(v) for v in levels):
            raise ValueError("Levels must be finite positive SPX prices")
        self.day, self.source = day, source
        self.open, self.close = (d.timestamp() for d in hours)
        self.start, self.trigger = self.close-120, self.close-60
        self.levels = sorted(set(levels))
        self.chain = {}
        self.trail = deque(maxlen=2000)
        self.last = self.price = self.low = self.high = self.error = None
        self.side = self.break_at = self.break_price = None
        self.strike = self.itm = self.contract = self.entry_bid = self.entry_ask = self.target = None
        self.entry_age = self.break_received = None
        self.target_hit = self.reentered = self.whipsaw = False
        self.reason_entry = None

    def interrupt(self, now, why="Index connection interrupted"):
        if now >= self.close:
            return  # Disconnect on teardown must not erase the last valid observation.
        if self.start <= now and not self.error:
            self.error = why
        self.last = self.price = None

    def _first_break(self, stamp, price, side, quotes, received):
        self.break_received = received
        self.side, self.break_at, self.break_price = side, stamp, price
        self.strike, self.itm = adjacent(self.chain.get(side, []), price, side)
        self.target = adjacent(self.levels, price, side)[0]
        if self.strike is None:
            self.reason_entry = "No verified next strike"
            return
        self.contract = symbol(self.day, side, self.strike)
        quote = fresh_quote(quotes, self.contract, stamp, received=received)
        if not quote:
            self.reason_entry = "No fresh quote at the break"
        elif (quote['ask']-quote['bid']) / quote['ask'] > .10 + 1e-10:
            self.reason_entry = "Spread above 10% of ask"
        else:
            self.entry_bid, self.entry_ask, self.entry_age = quote['bid'], quote['ask'], quote['age']

    def on_tick(self, stamp, price, received, quotes):
        """Consume every ordered SPX index event, including multiple updates per scan."""
        if not self.open <= stamp < self.close:
            return
        if received >= self.close:
            # A late pre-close observation may change the apparent first break.
            # It must never create a signal or be silently counted as no break.
            if stamp >= self.start and not (stamp == self.last and price == self.price):
                self.error = self.error or "Pre-close index update arrived after the cutoff"
            return
        if not valid_price(price) or not 0 <= received-stamp <= MAX_TICK_DELAY:
            self.interrupt(received, "Delayed, future or invalid index tick")
            return
        if self.last is not None and stamp <= self.last:
            if self.last != stamp or self.price != price:
                self.interrupt(received, "Index event order is ambiguous")
            return
        if stamp >= self.start:
            if (self.last is None and stamp != self.start) or (self.last is not None and stamp - self.last > MAX_INDEX_GAP):
                self.error = self.error or "Incomplete SPX coverage around the closing range"
        self.price, self.last = price, stamp
        if stamp >= self.close-600:
            self.trail.append([ct(stamp), price])
        if self.error or stamp < self.start:
            return
        if stamp < self.trigger:
            self.low = price if self.low is None else min(self.low, price)
            self.high = price if self.high is None else max(self.high, price)
            return
        if self.low is None or self.high <= self.low:
            self.error = "No usable reference range"
            return
        side = 'P' if price < self.low else 'C' if price > self.high else None
        if self.side is None and side:
            self._first_break(stamp, price, side, quotes, received)
        elif self.side:
            if side is None:
                self.reentered = True
            elif side != self.side:
                self.whipsaw = True
            if self.target and not (self.whipsaw or self.reentered):
                if (price <= self.target if self.side == 'P' else price >= self.target):
                    self.target_hit = True

    def _final_issue(self):
        if self.error:
            return self.error
        if self.last is None or not 0 < self.close - self.last <= MAX_INDEX_GAP:
            return "Missing fresh index data at the close"
        if self.low is None or self.low >= self.high:
            return "Missing or flat reference range"
        return None

    def _outcome(self):
        if self._final_issue():
            return "INCOMPLETE"
        if self.whipsaw:
            return "WHIPSAW"
        if self.reentered:
            return "REENTRY"
        return {"P": "PUT", "C": "CALL", None: "NO_BREAK"}[self.side]

    def _status(self, now, fresh):
        if now >= self.close:
            issue = self._final_issue()
            if issue:
                return "ENDED", "Incomplete session · " + issue
            detail = {"WHIPSAW": "Both boundaries broke", "REENTRY": "Price returned to the range",
                      "PUT": "First break below the low", "CALL": "First break above the high",
                      "NO_BREAK": "No break observed"}
            return "ENDED", detail[self._outcome()] + " · no settlement assumed"
        if now < self.open:
            return "CLOSED", "Outside the regular session"
        if self.error:
            return "BLOCKED", self.error
        if not fresh:
            return "BLOCKED", "Waiting for fresh SPX data"
        if now < self.close-600:
            return "WAITING", "Monitoring SPX before the final ten minutes"
        if now < self.start:
            return "WATCH", "Waiting for the reference minute"
        if now < self.trigger:
            return "BUILDING", "Collecting the high and low · still forming"
        if self.last < self.trigger:
            return "SYNC", "Waiting for a final-minute index tick to confirm the range"
        if self.low is None or self.high <= self.low:
            return "BLOCKED", "No usable reference range"
        if self.whipsaw:
            return "WHIPSAW", "Both boundaries broke · no second signal"
        if self.reentered:
            return "REENTRY", "Price returned to the range · no second signal"
        if not self.side:
            return "ARMED", "Range frozen · waiting for a strict break"
        label = "PUT" if self.side == 'P' else "CALL"
        return label, ("Below the low" if self.side == 'P' else "Above the high") + " · " + (
            self.reason_entry or ("Marked level reached" if self.target_hit else "Paper observation"))

    def frame(self, now, quotes, *, history=True):
        age = now - self.last if self.last is not None else None
        fresh = age is not None and 0 <= age <= MAX_INDEX_GAP and self.open <= now < self.close
        phase, reason = self._status(now, fresh)
        quote = fresh_quote(quotes, self.contract, now) if fresh and not self.error else None
        ended = phase == "ENDED"
        return dict(at=ct(now), close=ct(self.close), source=self.source,
                    phase=phase, reason=reason, price=self.price if fresh else None,
                    valid=fresh and phase not in ("SYNC", "BLOCKED"),
                    outcome=self._outcome() if ended else None,
                    issue=self._final_issue() if ended else self.error,
                    reentered=self.reentered, whipsaw=self.whipsaw,
                    contract=self.contract, entry_bid=self.entry_bid, entry_age=self.entry_age,
                    quote_issue=self.reason_entry,
                    break_received=ct(self.break_received) if self.side else None,
                    event_at=ct(self.last) if self.last is not None else None,
                    age=round(age, 3) if age is not None else None, low=self.low, high=self.high,
                    break_at=ct(self.break_at) if self.side else None, break_price=self.break_price,
                    side=self.side, strike=self.strike, itm=self.itm, target=self.target,
                    target_hit=self.target_hit, entry_ask=self.entry_ask, option=quote,
                    points=round(self.price-self.break_price, 3) if fresh and self.side else None,
                    **({"trail": list(self.trail)} if history else {}))


def simulated():
    """Deterministic synthetic ticks. Never exercise the network, broker or notifier."""
    from datetime import date
    from math import sin
    day = date(2027, 1, 6)
    scenarios = []
    for case in ('Put break', 'Call break', 'Whipsaw', 'No break'):
        study = ClosingStudy(day, levels=[6975, 6990], source="Synthetic SPX")
        study.chain = {'P':[6970,6975,6980,6985,6990], 'C':[6975,6980,6985,6990,6995]}
        frames = []
        for i in range(-45, 120):
            t = study.start + i
            price = round(6982 + 1.45*sin(i*.21) + .36*sin(i*.83), 2)
            if i == 14:
                price = 6984
            if i == 35:
                price = 6980
            if i >= 60:
                price = round(6982 + .66*sin(i*.8), 2)
            if i >= 68 and case != 'No break':
                move = (i-68) * .145 + .24 * sin((i-68)*.33)
                price = round(6984.15 + move if case == 'Call break' else 6979.85 - move, 2)
                if case == 'Whipsaw' and i > 76:
                    price = round(6978.50 + min(i-76, 24)*.35 + .5*sin(i*.65), 2)
            quotes = {}
            for side, k in [('P',6975),('C',6985)]:
                intrinsic = max(0, (price-k)*(1 if side=='C' else -1))
                ask = round(max(.10, 1.7*(120-i)/52 + intrinsic), 2)
                quotes[symbol(day,side,k)] = (t-.2, round(ask-.05,2), ask)
            study.on_tick(t, price, t+.1, quotes)
            if i >= 0:
                frames.append(study.frame(t+.1, quotes))
        frames.append(study.frame(study.close, {}))
        scenarios.append(dict(name=case, frames=frames))
    return dict(mode="Synthetic replay", scenarios=scenarios)
