"""Daily Massive option definitions, separate from real-time quotes and fills.

Reference queries use the bare index SPX. Only the exact SPXW contract root
qualifies. Run fetch_chain off the event loop, once per trading session.
https://massive.com/docs/rest/options/contracts/all-contracts
"""
import json
import re
from bisect import bisect_left, bisect_right
from contextlib import closing
from datetime import date
from decimal import Decimal, DecimalException
from http.client import HTTPException, HTTPSConnection

from sessions import bounds

_PATH = "/v3/reference/options/contracts"
_HOST = "api.massive.com"
_PAGE_BYTES = 2_097_152
_MAX_PAGES = 20
_CURSOR = re.compile(r"(?:[A-Za-z0-9_+=./~-]|%[a-fA-F0-9]{2})+")


def symbol(day: date, side: str, strike: float) -> str:
    """Encode the exact listed strike in thousandths. Never round to a grid."""
    if (type(day) is not date or side not in ("P", "C")
            or type(strike) not in (int, float, Decimal)):
        raise ValueError("Invalid option fields")
    value = Decimal(str(strike))
    if (not value.is_finite() or not Decimal("0.001") <= value < 100000
            or value != value.quantize(Decimal("0.001"))):
        raise ValueError("Invalid strike precision or range")
    return f"O:SPXW{day:%y%m%d}{side}{int(value * 1000):08d}"


def nearby(chain: dict[str, list[float]], day: date, price: float, radius: int = 5) -> set[str]:
    """Subscribe on each side of spot, plus exact ATM if present, per sorted list."""
    if (type(price) not in (float, int) or not 0 < price < 100000
            or type(radius) is not int or radius < 1):
        raise ValueError("Invalid spot or strike radius")
    result = set()
    for side in ("P", "C"):
        strikes = chain[side]
        left = max(0, bisect_left(strikes, price) - radius)
        right = bisect_right(strikes, price) + radius
        result.update(symbol(day, side, strike) for strike in strikes[left:right])
    return result


def _unique_fields(pairs):
    # Never let a repeated property (e.g., next_url or strike_price) silently
    # replace an earlier value and change the available strike ordering.
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate SPXW reference field")
    return data


def _read(path, key):
    # Fixed origin, no redirected requests. Never expose key or raw errors.
    try:
        with closing(HTTPSConnection(_HOST, timeout=8)) as conn:
            conn.request("GET", path, headers={"Authorization": f"Bearer {key}"})
            response = conn.getresponse()
            if response.status != 200:
                raise ValueError(f"SPXW reference HTTP status {response.status}")
            raw = response.read(_PAGE_BYTES + 1)
    except (OSError, HTTPException):
        raise ValueError("SPXW reference unavailable") from None
    if len(raw) > _PAGE_BYTES:
        raise ValueError("Oversized SPXW contract page")
    try:
        return json.loads(raw, parse_float=Decimal, object_pairs_hook=_unique_fields)
    except (ValueError, DecimalException, RecursionError):
        raise ValueError("Invalid SPXW reference response") from None


def _next(url, seen):
    # The provider's cursor carries all original filters. Accept only this endpoint.
    prefix = f"https://{_HOST}{_PATH}?cursor="
    if not isinstance(url, str) or not url.startswith(prefix):
        raise ValueError("Invalid SPXW pagination URL")
    cursor = url[len(prefix):]
    if len(cursor) > 8192 or not _CURSOR.fullmatch(cursor) or cursor in seen:
        raise ValueError("Invalid or repeated SPXW cursor")
    seen.add(cursor)
    return f"{_PATH}?cursor={cursor}"


def fetch_chain(day: date, api_key: str) -> dict[str, list[float]]:
    """Return complete matching daily reference listings or reject the lookup.

    The API returns definitions updated daily. It does not assert that a quote
    exists, whether the exchange is open or that an order could be filled.
    """
    if type(day) is not date or bounds(day) is None:
        raise ValueError("Unsupported trading date")
    if not isinstance(api_key, str) or not re.fullmatch(r"[!-~]+", api_key):
        raise ValueError("Missing or invalid Massive API key")
    path = f"{_PATH}?underlying_ticker=SPX&expiration_date={day}&as_of={day}&limit=1000"
    strikes, seen = {"P": set(), "C": set()}, set()
    for _ in range(_MAX_PAGES):
        page = _read(path, api_key)
        if (not isinstance(page, dict) or page.get("status") != "OK"
                or not isinstance(page.get("results"), list)
                or not 1 <= len(page["results"]) <= 1000):
            raise ValueError("Missing or incomplete SPXW contract page")
        for row in page["results"]:
            if not isinstance(row, dict) or not isinstance(row.get("ticker"), str):
                raise ValueError("Missing option ticker")
            ticker = row["ticker"]
            if re.fullmatch(r"O:SPX[0-9]{6}[PC][0-9]{8}", ticker):
                continue  # Standard SPX can share the expiration date.
            side = row.get("contract_type")
            if (side not in ("put", "call") or row.get("expiration_date") != str(day)
                    or row.get("underlying_ticker", "SPX") not in ("SPX", "SPXW")
                    or row.get("exercise_style", "european") != "european"
                    or row.get("shares_per_contract", 100) != 100
                    or row.get("additional_underlyings")):
                raise ValueError("Unexpected SPXW contract metadata")
            code = "P" if side == "put" else "C"
            strike = row.get("strike_price")
            if ticker != symbol(day, code, strike):
                raise ValueError("SPXW ticker disagrees with reference data")
            strikes[code].add(float(strike))
        if "next_url" not in page:
            if not all(strikes.values()):
                raise ValueError("Missing SPXW calls or puts")
            return {code: sorted(values) for code, values in strikes.items()}
        path = _next(page["next_url"], seen)
    raise ValueError("Too many SPXW contract pages")
