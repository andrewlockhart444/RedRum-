"""Disposable replay journals and a persistent, single-writer paper journal."""
from datetime import timedelta
import json
from pathlib import Path
import sqlite3

from engine import bucket, parse_at, slot_end
from sessions import CT, is_open


class Journal:
    def __init__(self, path=":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS history (
                session TEXT, bucket INTEGER, shares INTEGER NOT NULL,
                PRIMARY KEY (session, bucket));
            CREATE TABLE IF NOT EXISTS observations (
                stamp INTEGER PRIMARY KEY, payload TEXT NOT NULL, delivery TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS outcomes (
                stamp INTEGER PRIMARY KEY, points REAL NOT NULL, gross REAL);
        """)

    def seed(self, day, bars):
        with self.db:
            self.db.executemany('INSERT OR REPLACE INTO history VALUES (?,?,?)',
                                [(day.isoformat(), k, v) for k, v in bars.items()])

    def baseline(self, t):
        if not is_open(t):
            return None
        t = t.astimezone(CT)
        avg, n = self.db.execute("""
            SELECT avg(shares), count(*) FROM (
              SELECT shares FROM history WHERE bucket=? AND session<? AND session>=?
              ORDER BY session DESC LIMIT 20)
        """, (bucket(t), t.date().isoformat(), (t.date()-timedelta(days=45)).isoformat())).fetchone()
        return avg if n >= 5 else None

    def record(self, row, *, allow_push=False):
        t = parse_at(row["at"])
        stamp = slot_end(t)
        signal = row["state"] == "PAPER_RED"
        with self.db:
            # Reserve once before attempting delivery, never retry an ambiguous send.
            status = 'off'
            if allow_push and signal and row["consensus"]["confirmed"]:
                status = 'reserved'
                start = int(t.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
                recent = self.db.execute("""
                    SELECT stamp,payload FROM observations WHERE stamp>=? AND stamp<?
                    AND delivery IN ('reserved','sent','unconfirmed') ORDER BY stamp DESC LIMIT 1
                """, (start, stamp)).fetchone()
                if recent and (stamp - recent[0] < 600 or
                               abs(row['support']/json.loads(recent[1])['support']-1) < .001):
                    status = 'duplicate'
            inserted = self.db.execute('INSERT OR IGNORE INTO observations VALUES (?,?,?)',
                                       (stamp, json.dumps(row, allow_nan=False), status)).rowcount
            if not inserted:
                return False
            if 'volume' in row and is_open(t) and bucket(t) >= 0:
                self.db.execute('INSERT OR IGNORE INTO history VALUES (?,?,?)',
                                (t.date().isoformat(), bucket(t), row['volume']))
            # Five-minute endpoint mark only. Never substitute a different contract.
            if 'spx' in row:
                prior = self.db.execute("SELECT payload FROM observations WHERE stamp=?",
                                        (stamp-300,)).fetchone()
                if prior:
                    entry = json.loads(prior[0])
                    if entry["state"] == "PAPER_RED":
                        a, b = entry['option'], row['option']
                        gross = round((b['bid'] - a['ask'])*100, 2) if a['symbol'] == b['symbol'] else None
                        self.db.execute("INSERT INTO outcomes VALUES (?,?,?)",
                                        (stamp-300, round(row['spx']-entry['spx'], 4), gross))
        return status == 'reserved'

    def finish(self, t, sent):
        with self.db:
            self.db.execute("UPDATE observations SET delivery=? WHERE stamp=? AND delivery='reserved'",
                            ('sent' if sent else 'unconfirmed', slot_end(t)))

    def report(self):
        n, lower, priced, avg = self.db.execute("""
            SELECT count(*), sum(points<0), count(gross), avg(gross) FROM outcomes
        """).fetchone()
        total = self.db.execute("""SELECT count(*) FROM observations
                    WHERE json_extract(payload, '$.state')='PAPER_RED'""").fetchone()[0]
        return dict(paper_signals=total, measured_5m=n, spx_lower_5m=lower or 0,
                    missing_or_pending=total-n, same_contract_marks=priced,
                    mean_gross_dollars_5m=None if avg is None else round(avg, 2))

    def recent(self, count=780):
        result = self.db.execute("""SELECT payload,delivery FROM observations
                                  ORDER BY stamp DESC LIMIT ?""", (count,)).fetchall()
        return [dict(json.loads(raw), delivery=status) for raw, status in reversed(result)]

    def close(self):
        self.db.close()
