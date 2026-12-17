"""Paper-only decision gates. No network or order capabilities."""
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from math import isfinite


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


def assess(s: Snapshot, now: datetime | None = None, *, quality_deduction: int = 0) -> dict:
    now = now or datetime.now(timezone.utc)
    invalid = dict(state="STANDBY", reason="Invalid or stale input", live_alert=False)
    if (type(quality_deduction) is not int or not 0 <= quality_deduction <= 12
            or not isinstance(s.observed_at, datetime) or s.observed_at.utcoffset() is None
            or now.utcoffset() is None or type(s.relative_volume) not in (int, float)
            or not 0 <= s.relative_volume < 1e12 or not isfinite(s.relative_volume)
            or any(type(getattr(s, f.name)) is not bool for f in fields(s)[2:])):
        return invalid
    age = now.timestamp() - s.observed_at.timestamp()
    if not 0 <= age <= 30:
        return invalid
    pressure = s.relative_volume > 2 and s.sell_pressure
    checks = {
        "Selling above 2× volume": pressure,
        "Support broken": s.support_break,
        "Failed retest": s.failed_retest,
        "Renewed selling": s.continuation,
        "Weak sectors": s.breadth_weak,
        "VIX rising": s.volatility_rising,
        "SPY and QQQ falling": s.cross_market,
        "Liquid SPXW put": s.liquid_contract,
        "Defined risk": s.risk_defined and not s.veto,
    }
    weights = (20, 15, 15, 10, 10, 10, 10, 5, 5)
    score = sum(w for ok, w in zip(checks.values(), weights, strict=True) if ok)
    score = max(0, score - quality_deduction)
    checks["Score at least 90"] = score >= 90
    ready = all(checks.values())
    state = "PAPER_RED" if ready else "ARMED" if (pressure or s.support_break) and not s.veto else "STANDBY"
    return dict(state=state, score=score, checks=checks, age_seconds=age, live_alert=False)
