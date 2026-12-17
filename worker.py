"""Run an offline replay or a strictly paper-only, 30-second market observer."""
import argparse
import asyncio
from contextlib import closing, suppress
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import time

from baseline import fetch_day
from demo import synthetic
from engine import Detector, parse_at, slot_end, validate
from journal import Journal
from notify import push
from panel import export, serve
from sessions import CT, bounds, is_open
from trader_consensus import load_consensus


def read_archive(path):
    """One normalized observation per line. Keep order and reject malformed times."""
    with path.open(encoding='utf-8') as source:
        previous = -1
        for i, line in enumerate(source, 1):
            try:
                raw = json.loads(line)
                t = parse_at(raw['at'])
                if slot_end(t) <= previous:
                    raise ValueError
                previous = slot_end(t)
            except (TypeError, ValueError, KeyError, OverflowError):
                raise ValueError(f"Bad or unordered timestamp at row {i}") from None
            yield raw


def replay(source=None, traders=None):
    demo = source is None
    engine = Detector()
    with closing(Journal()) as db:
        for raw in (synthetic() if demo else read_archive(source)):
            t = parse_at(raw['at'])
            row = engine.step(raw, t, 50000 if demo else db.baseline(t))
            row['consensus'] = load_consensus(None if demo else traders, t)
            db.record(row)
        scans = db.recent()
        if not scans:
            raise ValueError("No replay data")
        report = db.report()
        status = ("Simulated prices · Push off" if demo else
                  f"Last {len(scans)} scans · {report['paper_signals']} paper signals in file · Push off")
        return dict(scans=scans, status=status, report=report,
                    mode="Synthetic replay" if demo else "Historical replay")


def seed(db, api_key, now, count):
    """Import only completed sessions. A failed import never writes a partial day."""
    d, loaded = now.astimezone(CT).date(), 0
    for _ in range(45):
        d -= timedelta(days=1)
        if bounds(d):
            db.seed(d, fetch_day(d, api_key))
            loaded += 1
            print(f"SPY history · {d} · {loaded}/{count}", flush=True)
            if loaded == count:
                return
            time.sleep(1)
    raise ValueError("Not enough supported sessions for this history request")


class Observer:
    def __init__(self, db, traders=None, credentials=None):
        self.db = db
        self.traders = traders
        self.credentials = credentials
        self.detector = Detector()
        self.display("Waiting for the 2027 session")

    def display(self, status):
        self.view = dict(mode="Paper stream", status=status, scans=self.db.recent(120))

    async def scan(self, feed, now):
        if not is_open(now) or now.astimezone(CT).year != 2027:
            return
        try:
            raw = feed.snapshot(now)
        except ValueError as e:
            # Only MassiveFeed's fixed messages are accepted here.
            row = self.detector.reject(now, str(e))
        else:
            row = self.detector.step(raw, now, self.db.baseline(now), stream=True)
        row['consensus'] = load_consensus(self.traders, now)
        reserved = self.db.record(row, allow_push=bool(self.credentials))
        if reserved:
            sent = await asyncio.to_thread(push, row, datetime.now(CT), *self.credentials)
            self.db.finish(now, sent)
        last = self.db.recent(1)[0]
        print(json.dumps({k: last[k] for k in ("at", "state", "reason", "delivery")}), flush=True)
        self.display("Paper push gated by trader agreement" if self.credentials else "Push off")


async def probe(key, *, timeout=90):
    """Explicit one-time feed check. No storage, strategy evaluation or push."""
    from massive_feed import MassiveFeed

    if not is_open(datetime.now(CT)):
        raise ValueError("Run the feed check during a supported regular session")
    feed = MassiveFeed(key)
    task = asyncio.create_task(feed.run())
    stop = time.monotonic() + timeout
    reason = "waiting for a 30-second window"
    try:
        while time.monotonic() < stop:
            now = datetime.now(CT)
            if not is_open(now):
                break
            if now.timestamp() - slot_end(now) < 2:
                try:
                    row = feed.snapshot(now)
                except ValueError as e:
                    reason = str(e)
                else:
                    if row.get('realtime') is True and validate(row, now, False):
                        print(f"Received fresh stocks, indices and options at {now:%H:%M:%S %Z}.")
                        return
                    reason = "snapshot did not pass validation"
            await asyncio.sleep(.5)
        raise ValueError(f"Feed check incomplete · {reason}")
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


async def run(observer, key):
    """Run one feed task per session. Align to the wall clock without catch-up scans."""
    from massive_feed import MassiveFeed

    while True:
        now = datetime.now(CT)
        if now.year > 2027:
            raise ValueError("Calendar expired. Monitoring stopped.")
        if now.year != 2027 or not is_open(now):
            await asyncio.sleep(30 - time.time() % 30)
            continue
        feed = MassiveFeed(key)
        task = asyncio.create_task(feed.run())
        try:
            while is_open(now):
                if task.done():
                    await task
                    raise RuntimeError("Stream exited")
                await observer.scan(feed, datetime.now(CT))
                await asyncio.sleep(30 - time.time() % 30)
                now = datetime.now(CT)
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            observer.detector = Detector()
            observer.display("Session closed")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["demo", "replay", "paper", "seed", "probe", "report", "archive"])
    cli.add_argument("--db", type=Path, default=Path(os.getenv("REDRUM_DB", "data/paper.sqlite")))
    cli.add_argument("--traders", type=Path, default=os.getenv("TRADER_FILE"))
    cli.add_argument("--input", type=Path)
    cli.add_argument("--out", type=Path)
    cli.add_argument("--days", type=int, default=20)
    cli.add_argument("--port", type=int, default=8765, help="local dashboard, 0 for headless")
    args = cli.parse_args()
    if args.command in {"demo", "replay"}:
        if args.command == "replay" and not args.input:
            cli.error("replay requires --input")
        payload = replay(args.input if args.command == "replay" else None, args.traders)
        target = args.out or Path("redrum-replay.html")
        if target.suffix.lower() != ".html" or target.resolve() == Path(__file__).with_name("dashboard.html").resolve():
            cli.error("Choose a separate .html export path")
        export(target, payload)
        print(target, json.dumps(payload['report']))
        return
    key = os.getenv("MASSIVE_API_KEY", "").strip()
    if args.command in ("seed", "probe", "paper") and not key:
        cli.error("Set MASSIVE_API_KEY in your private environment")
    if args.command == "probe":
        asyncio.run(probe(key))
        return
    with closing(Journal(args.db)) as db:
        if args.command == "report":
            print(json.dumps(db.report(), indent=2))
            return
        if args.command == "archive":
            if not args.out:
                cli.error("archive requires --out")
            with args.out.open("x", encoding="utf-8") as dest:
                for raw, in db.db.execute('SELECT payload FROM observations ORDER BY stamp'):
                    dest.write(raw+'\n')
            return
        if args.command == "seed":
            if not 5 <= args.days <= 20:
                cli.error("Use 5 to 20 days")
            seed(db, key, datetime.now(CT), args.days)
            return
        credentials = None
        if os.getenv('PAPER_PUSH') == '1':
            credentials = (os.getenv("PUSHOVER_TOKEN"), os.getenv("PUSHOVER_USER"))
            if not all(credentials) or not args.traders or not args.traders.is_file():
                cli.error("Paper pushes require Pushover keys and a local trader file")
        observer = Observer(db, args.traders, credentials)
        server = serve(lambda: observer.view, args.port) if args.port else None
        if server:
            print(f"Local paper dashboard http://127.0.0.1:{server.server_port}/")
        print("Paper mode · 2027 Central trading sessions only · No order access", flush=True)
        try:
            asyncio.run(run(observer, key))
        finally:
            if server:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    except KeyboardInterrupt:
        pass
