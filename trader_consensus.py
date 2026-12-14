"""Conservative independent-source agreement; no implied profitability."""
from dataclasses import dataclass
from datetime import datetime

@dataclass(frozen=True)
class Call:
    trader: str
    source_group: str
    url: str
    observed_at: datetime
    direction: str
    verified_record: bool

def consensus(calls: list[Call], now: datetime, ttl_seconds: int = 300) -> dict:
    groups: dict[str, set[str]] = {}
    seen = set()
    for c in sorted(calls, key=lambda x: x.observed_at.timestamp(), reverse=True):
        if not c.verified_record or not c.url.startswith("https://"):
            continue
        if c.observed_at.tzinfo is None or now.tzinfo is None:
            continue
        if not 0 <= (now-c.observed_at).total_seconds() <= ttl_seconds:
            continue
        if c.direction not in {"bearish", "bullish", "neutral"} or not c.source_group or not c.trader:
            continue
        if c.trader in seen:
            continue
        seen.add(c.trader)
        groups.setdefault(c.source_group,set()).add(c.direction)
    counts = {d:sum(v == {d} for v in groups.values()) for d in ("bearish","bullish","neutral")}
    return {"independent_groups":len(groups), **counts,
            "conflicted":sum(len(v)>1 for v in groups.values()),
            "confirmed":len(groups)>=3 and counts["bearish"]>=3 and counts["bullish"]==0 and counts["bearish"] / len(groups)>=0.8}
