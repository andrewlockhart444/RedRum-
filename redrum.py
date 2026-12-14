"""Research-only signal evaluator. No order execution or network calls."""
from dataclasses import dataclass
from math import isfinite
from datetime import datetime, timezone

@dataclass(frozen=True)
class Snapshot:
    observed_at: datetime
    relative_volume: float
    sell_pressure: bool
    support_break: bool
    failed_retest: bool
    continuation: bool
    breadth_weak: bool
    volatility_rising: bool
    cross_market: bool
    liquid_contract: bool
    risk_defined: bool
    veto: bool

def assess(s: Snapshot, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    if s.observed_at.tzinfo is None or now.tzinfo is None:
        return {"state": "STANDBY", "reason": "missing timezone"}
    age = (now - s.observed_at).total_seconds()
    if not 0 <= age <= 30 or not isfinite(s.relative_volume) or s.relative_volume < 0:
        return {"state": "STANDBY", "reason": "invalid or stale input"}
    volume = s.relative_volume >= 2 and s.sell_pressure
    score = sum(weight for flag, weight in [
        (volume,20),(s.support_break,15),(s.failed_retest,20),
        (s.breadth_weak,15),(s.volatility_rising,10),
        (s.cross_market,10),(s.liquid_contract and s.risk_defined,10)
    ] if flag)
    eligible = all([volume,s.support_break,s.failed_retest,s.continuation,
                    s.breadth_weak,s.volatility_rising,s.liquid_contract,
                    s.risk_defined,not s.veto,score >= 90])
    return {"state": "PAPER_RED" if eligible else ("ARMED" if volume and not s.veto else "STANDBY"),
            "score": score, "age_seconds": age, "live_alert": False}
