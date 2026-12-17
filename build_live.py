"""Build the portable chart companion from the same calendar and Pine study as the worker."""
from datetime import date, timedelta
from html import escape
import json
from pathlib import Path

from sessions import bounds

BASE = Path(__file__).resolve().parent


def build():
    page = (BASE / 'live_template.html').read_text(encoding='utf-8')
    indicator = (BASE / 'last_minute.pine').read_text(encoding='utf-8')
    start, stop = date(2026,1,1), date(2028,1,1)
    closes = []
    for i in range((stop-start).days):
        session = bounds(start+timedelta(days=i))
        if session:
            closes.append(int(session[1].timestamp()))
    assert page.count('%%PINE%%') == page.count('%%CLOSES%%') == 1
    return page.replace('%%CLOSES%%',json.dumps(closes,separators=(',',':'))).replace(
        '%%PINE%%', escape(indicator, quote=False))


if __name__ == '__main__':
    target = Path('RedRum-Live.html')
    target.write_text(build(), encoding='utf-8')
    print(target)
