"""Causal SPX breakdown -> retest -> continuation on complete 30-second observations."""
from collections import deque
from datetime import datetime
import re

from redrum import Snapshot, assess
from sessions import CT, bounds, is_open


def parse_at(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("Offset required")
    return dt.astimezone(CT)


def slot_end(t):
    return int(t.timestamp()) // 30 * 30


def bucket(t):
    """Time-adjust a trailing window by the start of its preceding 30s slot."""
    start = bounds(t.date())[0]
    return (slot_end(t) - int(start.timestamp())) // 30 - 1


def number(value, lo=0, hi=1e12):
    return type(value) in (float, int) and lo <= value <= hi


def validate(raw, now, stream):
    if not isinstance(raw, dict) or not is_open(now):
        return None
    try:
        t = parse_at(raw['at'])
        if (not is_open(t) or not 0 <= now.timestamp() - t.timestamp() <= 2
                or slot_end(now) != slot_end(t) or t.timestamp() - slot_end(t) > 2
                or not number(raw["max_age"], 0, 20)
                or (stream and (raw['realtime'] is not True or t.year != 2027))):
            return None
        if not all(number(raw[k], 0.0001, 1e7) for k in ('spx', 'spy', 'qqq', 'vix', 'volume')):
            return None
        if (type(raw['weak_sectors']) is not int or not 0 <= raw['weak_sectors'] <= 11
                or not number(raw['sell_volume'], 0, raw['volume'])):
            return None
        op = raw['option']
        if (not re.fullmatch('O:SPXW' + t.strftime('%y%m%d') + 'P[0-9]{8}', op['symbol'])
                or not number(op['bid'], .01, 1e5) or not number(op['ask'], op['bid'], 1e5)
                or not number(op['volume'], 0, 1e8)):
            return None
        quote = {k: op[k] for k in ('symbol', 'bid', 'ask', 'volume')}
        record = {k: raw[k] for k in ('spx', 'spy', 'qqq', 'vix', 'volume', 'sell_volume',
                                      'weak_sectors', 'max_age')}
        return dict(record, at=t.isoformat(), option=quote)
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


class Detector:
    """Hold a frozen support level across scans. Reset state across any data gap."""
    def __init__(self):
        self.window = deque(maxlen=10)
        self.setup = None

    def reject(self, now, reason):
        self.window.clear()
        self.setup = None
        return dict(at=now.isoformat(), state="STANDBY", reason=reason, live_alert=False)

    def step(self, raw, now, baseline, *, stream=False):
        now = now.astimezone(CT) if now.utcoffset() is not None else now
        row = validate(raw, now, stream)
        if not row:
            return self.reject(now, "Incomplete, delayed or invalid observation")
        if self.window and slot_end(now) - slot_end(parse_at(self.window[-1]["at"])) != 30:
            self.reject(now, "Missing scan")
        if bucket(now) < 0 or not number(baseline, 1):
            return dict(self.reject(now, "Waiting for same-time volume history"), **row)
        prior = list(self.window)
        self.window.append(row)
        rv = row['volume'] / baseline
        row['rvol'] = round(rv, 4)
        if len(prior) < self.window.maxlen:
            return dict(row, state='STANDBY', live_alert=False,
                        reason=f"Building price history · {len(prior)+1}/10")
        last = prior[-1]
        x = row['spx']
        selling = row['sell_volume'] >= row['volume'] * .55
        pressure = selling and rv > 2
        support = min(p['spx'] for p in prior)
        action = 'Watching for a support break'
        continuation = False
        veto = False
        if self.setup:
            s = self.setup
            support = s['level']
            if x >= support or slot_end(now) - s['start'] > 300:
                action = 'Support reclaimed' if x >= support else 'Setup expired'
                self.setup = None
                veto = True
            elif not s['retested'] and last['spx'] < x and x >= support * .9996:
                s['retested'] = True
                action = 'Retest held below support'
            elif s['retested']:
                continuation = (x < s['low'] and pressure
                                and row['sell_volume'] > last['sell_volume'] * 1.2)
                action = 'Checking continuation' if continuation else 'Waiting for renewed selling'
            else:
                action = 'Waiting for a retest'
            s['low'] = min(s['low'], x)
        elif x < support * .9995 and pressure:
            self.setup = dict(start=slot_end(now), level=support, low=x, retested=False)
            action = 'Support broke on heavy selling'
        elif pressure:
            action = 'Elevated selling without a break'

        quote = row['option']
        strike = int(quote['symbol'][-8:]) / 1000
        spread = (quote['ask'] - quote['bid']) / quote['ask']
        liquid = (quote['volume'] >= 10 and spread <= .10
                  and abs(strike / x - 1) <= .005)
        # Ignore late entries, large extensions and contracts already up >50%
        # vs their last pre-break ask. Unknown premium history fails closed.
        if self.setup and 'asks' not in self.setup:
            self.setup['asks'] = {p['option']['symbol']: p['option']['ask'] for p in prior}
        ref = self.setup['asks'].get(quote['symbol']) if self.setup else None
        time_left = (bounds(now.date())[1] - now).total_seconds()
        risk_ok = bool(self.setup and ref and quote['ask'] <= 1.5 * ref
                       and x >= support * .9965 and time_left >= 300)
        snap = Snapshot(parse_at(row['at']), rv, selling, bool(self.setup),
                        bool(self.setup and self.setup['retested']), continuation,
                        row['weak_sectors'] >= 8, row['vix'] > prior[-3]['vix'],
                        row['spy'] < last['spy'] and row['qqq'] < last['qqq'],
                        liquid, risk_ok, veto)
        # Preserve non-negotiable gates. Marginal passes can still miss 90.
        deduction = (4 * (2 < rv < 2.5)
                     + 3 * (selling and row['sell_volume'] < row['volume'] * .60)
                     + 3 * (8 <= row['weak_sectors'] < 10)
                     + 2 * (liquid and quote['volume'] < 50))
        result = assess(snap, now, quality_deduction=deduction)
        if self.setup:
            stop = round(support, 2)
            row.update(invalidation=stop, targets=[round(x - (stop-x) * k, 2) for k in (1, 2)])
        if continuation:
            if result['state'] == 'PAPER_RED':
                action = 'Bearish continuation · paper only'
            else:
                action = 'Blocked · ' + ', '.join(k for k, ok in result['checks'].items() if not ok)
            # Consume the break once, including a denied entry. Never chase it.
            self.setup = None
        return dict(row, **result, support=round(support, 2), reason=action,
                    acceleration=round(row['sell_volume'] / last['sell_volume'], 2)
                    if last['sell_volume'] else None)
