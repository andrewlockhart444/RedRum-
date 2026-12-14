"""30-second research worker. Supply an authorized adapter; no broker execution."""
import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Protocol
from redrum import Snapshot, assess

class Adapter(Protocol):
    async def snapshot(self) -> Snapshot: ...
    async def is_session_open(self) -> bool: ...

async def run(adapter: Adapter, interval: float = 30.0):
    if interval <= 0:
        raise ValueError("interval must be positive")
    deadline = time.monotonic()
    while True:
        try:
            if await asyncio.wait_for(adapter.is_session_open(), timeout=5):
                snap = await asyncio.wait_for(adapter.snapshot(), timeout=10)
                result = assess(snap)
                print(json.dumps({"timestamp":datetime.now(timezone.utc).isoformat(), **result}), flush=True)
        except Exception:
            logging.exception("Scan failed; signal suppressed")
        deadline += interval
        now = time.monotonic()
        if deadline <= now:
            deadline = now + interval
        await asyncio.sleep(deadline-now)
