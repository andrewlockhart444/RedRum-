"""Download one complete regular SPY session for paper RVOL research.

Massive historical bars reflect qualifying trades and late corrections. They
can differ from summed live trade prints. Reconcile before using thresholds.
https://massive.com/docs/rest/stocks/aggregates/custom-bars
https://massive.com/knowledge-base/article/does-massive-have-per-second-aggregates-available
"""
import json
import time
from contextlib import closing
from datetime import date
from http.client import HTTPException, HTTPSConnection

from sessions import bounds, slots

_MAX_BYTES = 1_048_576


def _read(path: str, api_key: str) -> dict:
    # HTTPSConnection does not follow redirects. Keep secrets out of the URL
    # and never include provider response text in logs or raised exceptions.
    try:
        with closing(HTTPSConnection("api.massive.com", timeout=20)) as conn:
            conn.request("GET", path, headers={"Authorization": f"Bearer {api_key}"})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f"SPY history HTTP status {response.status}")
            raw = response.read(_MAX_BYTES + 1)
    except (OSError, HTTPException):
        raise ValueError("SPY history connection failed") from None
    if len(raw) > _MAX_BYTES:
        raise ValueError("SPY history response too large")
    try:
        return json.loads(raw)
    except (ValueError, RecursionError):
        raise ValueError("Invalid SPY history response") from None


def fetch_day(day: date, api_key: str) -> dict[int, int]:
    """Return zero-based half-minute slots mapped to nearest whole shares.

    Raises ValueError if any slot is missing, out of sequence or invalid.
    A missing bar is never imputed as zero.
    """
    if not isinstance(api_key, str) or not api_key or not api_key.isascii() or any(
        not 33 <= ord(ch) <= 126 for ch in api_key
    ):
        raise ValueError("Missing or invalid Massive API key")
    session = bounds(day)
    if session is None or time.time() < session[1].timestamp():
        raise ValueError("A completed scheduled session is required")
    start, close = (int(t.timestamp() * 1000) for t in session)
    # Inclusive milliseconds. At most 23,400 base seconds per core session.
    data = _read(
        f"/v2/aggs/ticker/SPY/range/30/second/{start}/{close - 1}"
        "?adjusted=false&sort=asc&limit=50000",
        api_key,
    )
    expected = slots(day)
    if (not isinstance(data, dict) or data.get("status") != "OK"
            or data.get("ticker") != "SPY" or data.get("adjusted") is not False
            or data.get("next_url") or not isinstance(data.get("results"), list)
            or len(data["results"]) != expected or data.get("resultsCount", expected) != expected):
        raise ValueError("Missing or incomplete unadjusted SPY session")
    result = {}
    for i, row in enumerate(data["results"]):
        if (not isinstance(row, dict) or type(row.get("t")) is not int
                or row["t"] != start + i * 30_000):
            raise ValueError(f"Unexpected SPY bar time at slot {i}")
        volume = row.get("v")
        if type(volume) not in (int, float) or not 1 <= volume < 2**63:
            raise ValueError(f"Invalid SPY share volume at slot {i}")
        result[i] = round(volume)
    return result
