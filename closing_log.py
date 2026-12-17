"""Record last-ten-minute observations separately from Red Rum's 30-second decisions."""
from collections import deque
from datetime import datetime
import json

from closing import idle
from sessions import CT


class Ticker:
    def __init__(self, db):
        self.db = db
        self.view = dict(mode='Paper stream', frame=idle(datetime.now(CT)))
        self.pending = deque()
        self.db.db.execute("""CREATE TABLE IF NOT EXISTS closing_ticks (
                            id INTEGER PRIMARY KEY, session TEXT, payload TEXT NOT NULL)""")

    def record(self, frame):
        self.pending.append((frame["at"][:10], json.dumps(frame, allow_nan=False)))

    def flush(self):
        if self.pending:
            with self.db.db:
                self.db.db.executemany(
                    "INSERT INTO closing_ticks(session,payload) VALUES (?,?)", self.pending)
            self.pending.clear()

    def update(self, frame):
        self.view = dict(mode="Paper stream", frame=frame)
        self.flush()

    def archive(self, day):
        self.flush()
        result = self.db.db.execute(
            "SELECT payload FROM closing_ticks WHERE session=? ORDER BY id", (str(day),))
        frames, trail = [], []
        for (payload,) in result:
            frame = json.loads(payload)
            if frame.get("price") is not None:
                trail.append([frame.get("event_at") or frame["at"], frame["price"]])
            # Store only the final two minutes of frames but retain preceding chart context.
            t, close = (datetime.fromisoformat(frame[k]) for k in ('at', 'close'))
            if (close-t).total_seconds() <= 120:
                frame['trail'] = list(trail)
                frames.append(frame)
        if not any(f.get("price") is not None for f in frames):
            raise ValueError("No final two minutes recorded for this session")
        return dict(mode="Recorded replay", scenarios=[dict(name=str(day), frames=frames)])

    def summary(self):
        """One outcome per observed session. Missing data never becomes a no-break."""
        self.flush()
        stats = dict(sessions=0, incomplete=0, puts=0, calls=0, no_break=0,
                     break_with_quote=0, returned_inside=0, both_sides=0,
                     with_level=0, level_hits=0)
        rows = self.db.db.execute("""
            SELECT session,payload FROM closing_ticks WHERE id IN
            (SELECT max(id) FROM closing_ticks GROUP BY session)
        """)
        for day, raw in rows:
            row = json.loads(raw)
            stats['sessions'] += 1
            if (row['phase'] != 'ENDED' or row.get('issue') or row.get('age') is None
                    or not 0 <= row['age'] <= 5 or row['low'] is None or row['low'] >= row['high']):
                stats['incomplete'] += 1
                continue
            if not row['side']:
                stats['no_break'] += 1
                continue
            stats['puts' if row['side'] == 'P' else 'calls'] += 1
            stats['returned_inside'] += row['reentered']
            stats['both_sides'] += row['whipsaw']
            stats['break_with_quote'] += row['entry_ask'] is not None
            stats['with_level'] += row['target'] is not None
            stats['level_hits'] += row['target_hit']
        return stats
