"""Opt-in paper-only push. Never send account data or log provider errors."""
from contextlib import closing
from http.client import HTTPSConnection, HTTPException
import json
from urllib.parse import urlencode

from engine import parse_at
from sessions import is_open


def push(row, now, token, user):
    t = parse_at(row['at'])
    if (row['state'] != 'PAPER_RED' or not row['consensus']['confirmed']
            or not token or not user or not is_open(now) or t.year != 2027
            or not 0 <= now.timestamp() - t.timestamp() <= 5):
        return False
    op = row["option"]
    votes = row["consensus"]
    acceleration = row.get('acceleration')
    change = f"{acceleration}×" if acceleration is not None else "no comparison"
    message = (
        f"{t:%Y-%m-%d %H:%M:%S %Z} · SPX {row['spx']:.2f} · {row['score']}/100\n"
        f"RVOL {row['rvol']:.2f}× · est. sell volume {change} vs prior 30s\n"
        f"{op['symbol']} {op['bid']:.2f}/{op['ask']:.2f} · {op['volume']} contracts\n"
        f"Reclaim {row['invalidation']} · scenarios {row['targets'][0]} / {row['targets'][1]}\n"
        f"One put at ask risks ${op['ask']*100:.2f} plus fees. "
        f"{votes['bearish']}/{votes['independent_groups']} reviewed groups bearish. "
        f"Oldest input {row['max_age']:.1f}s. Paper observation only."
    )
    body = urlencode(dict(token=token, user=user, title="RED ALERT Ω · PAPER", message=message,
                          timestamp=int(t.timestamp()), ttl=30))
    try:
        with closing(HTTPSConnection("api.pushover.net", timeout=5)) as conn:
            conn.request('POST', '/1/messages.json', body,
                         headers={'Content-Type': 'application/x-www-form-urlencoded'})
            res = conn.getresponse()
            return res.status == 200 and json.loads(res.read(8192)).get('status') == 1
    except (OSError, HTTPException, ValueError, AttributeError):
        return False
