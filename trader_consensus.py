"""Paper-only votes from a locally curated registry. Never fetch submitted links."""

import json
import math
import re
from calendar import monthrange
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit

DIRECTIONS = ("bearish", "bullish", "neutral")


def _summary(groups, status):
    n = len(groups)
    counts = {d: sum(v == {d} for v in groups.values()) for d in DIRECTIONS}
    conflicts = sum(len(v) > 1 for v in groups.values())
    bears = counts["bearish"]
    return {
        "status": status,
        "independent_groups": n,
        **counts,
        "conflicted": conflicts,
        "confirmed": (bears >= 3 and 5 * bears >= 4 * n
                      and not counts["bullish"] and not conflicts),
    }


def _instant(value):
    when = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(when, datetime) or when.utcoffset() is None:
        raise ValueError("Offset required")
    return when.astimezone(UTC)


def _id(value):
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", value):
        raise ValueError("Invalid identifier")
    return value.lower()


def _link(value):
    # Treat tracking variants of a permalink as a single source.
    if not isinstance(value, str) or re.search(r"[\s\x00-\x1f\\]", value):
        raise ValueError("Invalid URL")
    link = urlsplit(value)
    host = link.hostname or ""
    if (link.scheme != "https" or link.username is not None or link.port not in (443, None)
            or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", host)):
        raise ValueError("Expected HTTPS permalink")
    path = unquote(link.path).rstrip("/")
    if not path:
        raise ValueError("Missing permalink path")
    return host.removeprefix("www."), path


def _number(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("Finite number required")
    return value


def _six_months_after(start):
    year, month = divmod(start.month - 1 + 6, 12)
    year, month = start.year + year, month + 1
    return start.replace(year=year, month=month, day=min(start.day, monthrange(year, month)[1]))


def _evaluate(doc, now):
    if not isinstance(doc["traders"], list) or not isinstance(doc["calls"], list):
        raise ValueError("Expected arrays")
    registry, records, known = {}, {}, set()
    for record in doc["traders"]:
        trader, group = _id(record["trader"]), _id(record["source_group"])
        if trader in known:
            raise ValueError("Duplicate trader")
        known.add(trader)
        start = _instant(record["history_start"])
        end = _instant(record["history_end"])
        reviewed = _instant(record["reviewed_at"])
        evidence = _link(record["record_url"])
        net = _number(record["net_expectancy"])
        drawdown = _number(record["max_drawdown_pct"])
        if not start < end <= reviewed or not 0 <= drawdown <= 100:
            raise ValueError("Invalid review")
        if reviewed > now or net <= 0 or end < _six_months_after(start):
            continue
        if records.setdefault(evidence, trader) != trader:
            raise ValueError("Shared performance record")
        registry[trader] = group, reviewed

    latest, posts = {}, {}
    for call in doc["calls"]:
        trader = _id(call["trader"])
        if trader not in registry:
            continue
        group, reviewed = registry[trader]
        published = _instant(call["published_at"])
        observed = _instant(call["observed_at"])
        if observed > now or published > now:
            continue
        direction, url = call["direction"], _link(call["url"])
        if direction not in DIRECTIONS or observed < published:
            raise ValueError("Invalid call")
        if reviewed > published:
            continue
        if posts.setdefault(url, (group, published)) != (group, published):
            raise ValueError("Duplicate post across groups or timestamps")
        if (now - published).total_seconds() > 300:
            continue
        # A tie with different directions is a conflict, regardless of input order.
        if trader not in latest or published > latest[trader][0]:
            latest[trader] = published, set()
        if published == latest[trader][0]:
            latest[trader][1].add(direction)

    groups = {}
    for trader, (_, directions) in latest.items():
        groups.setdefault(registry[trader][0], set()).update(directions)
    return _summary(groups, "evaluated" if groups else "no_current_calls")


def _unique(pairs):
    doc = dict(pairs)
    if len(doc) != len(pairs):
        raise ValueError("Duplicate JSON keys")
    return doc


def load_consensus(path: Path | None, now: datetime) -> dict:
    """Return only aggregate counts. Bad input discards the whole vote."""
    if path is None:
        return _summary({}, "unconfigured")
    try:
        with path.open("rb") as source:
            raw = source.read(1_048_577)
        if len(raw) > 1_048_576:
            raise ValueError("Oversized document")
        return _evaluate(json.loads(raw.decode("utf-8"), object_pairs_hook=_unique),
                         _instant(now))
    except (OSError, TypeError, KeyError, ValueError, OverflowError, RecursionError):
        return _summary({}, "invalid")
