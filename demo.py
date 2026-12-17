"""Deterministic fixtures. These are invented prices, never real observations."""
from datetime import datetime, timedelta

from sessions import CT


def synthetic():
    start = datetime(2027, 1, 6, 9, 45, tzinfo=CT)
    # A reclaimed break, then a distinct breakdown, retest and continuation.
    prices = [
        7020, 7022, 7024, 7021, 7020, 7018, 7019, 7017, 7020, 7018,
        7019, 7017, 7012, 7015, 7018, 7020, 7019, 7022, 7018, 7017,
        7015, 7014, 7016, 7013, 7014, 7012, 7013, 7007, 7006, 7010,
        7004,
    ]
    for i, x in enumerate(prices):
        heavy = i in {12, 27, 30}
        vol = {12: 123000, 27: 134000, 28: 81000, 29: 44000, 30: 156000}.get(
            i, 38000 + (i * 1311) % 19000)
        bid = round(9.2 + (7015 - x) * .32, 1)
        yield dict(at=(start + timedelta(seconds=i * 30)).isoformat(), spx=x,
                   vix=round(16.7 + (7020 - x) * .035, 2), spy=round(x / 10, 2),
                   qqq=round(x * .085, 2), weak_sectors=10 if heavy else 3 + i % 5,
                   volume=vol, sell_volume=int(vol * (.685 if heavy else .42)),
                   option=dict(symbol="O:SPXW270106P07010000", bid=bid, ask=round(bid+.2, 2),
                               volume=535 if heavy else 85 + i), max_age=3.4, realtime=False)
