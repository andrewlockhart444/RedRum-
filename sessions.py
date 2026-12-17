"""Scheduled NYSE core equity hours in Central time for 2026–27.

Source: https://www.nyse.com/trade/hours-calendars
These are the scanner's hours. Unscheduled halts require feed checks.
"""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CT = ZoneInfo("America/Chicago")

# Observed closures, including Good Friday. No New Year's closure on Dec 31, 2027.
_CLOSED = {
    2026: {"01-01", "01-19", "02-16", "04-03", "05-25", "06-19", "07-03",
           "09-07", "11-26", "12-25"},
    2027: {"01-01", "01-18", "02-15", "03-26", "05-31", "06-18", "07-05",
           "09-06", "11-25", "12-24"},
}
_EARLY = {date(2026, 11, 27), date(2026, 12, 24), date(2027, 11, 26)}


def bounds(day: date) -> tuple[datetime, datetime] | None:
    """Return [open, close) in CT for a Central calendar date, or None."""
    if isinstance(day, datetime) or day.year not in _CLOSED or day.weekday() >= 5:
        return None
    if day.strftime("%m-%d") in _CLOSED[day.year]:
        return None
    close = time(12) if day in _EARLY else time(15)
    return datetime.combine(day, time(8, 30), CT), datetime.combine(day, close, CT)


def is_open(now: datetime) -> bool:
    """Accept aware instants in any time zone. Never guess a naive timestamp."""
    if now.utcoffset() is None:
        return False
    local = now.astimezone(CT)
    session = bounds(local.date())
    return session is not None and session[0] <= local < session[1]


def slots(day: date) -> int:
    """Count scheduled 30-second scan slots, including the opening slot."""
    session = bounds(day)
    if session is None:
        return 0
    start, end = session
    return (end - start) // timedelta(seconds=30)
