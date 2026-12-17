"""End-to-end offline tests. All prices, trades and votes are fictitious."""
from contextlib import closing, redirect_stdout
from copy import deepcopy
from datetime import timedelta
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs

from demo import synthetic
from engine import Detector, parse_at
from journal import Journal
from notify import push
from panel import export
from redrum import assess, Snapshot
from sessions import bounds
from worker import Observer, replay

DATA = list(synthetic())
END = parse_at(DATA[-1]['at'])


def detect(records, *, stream=False):
    d = Detector()
    return [d.step(r, parse_at(r["at"]), 50000, stream=stream) for r in records]


def qualified():
    row = replay()['scans'][-1]
    row['consensus'].update(independent_groups=3, bearish=3, confirmed=True)
    return row


class EngineTests(unittest.TestCase):
    def test_demo_reclaim_then_confirmation(self):
        rows = replay()['scans']
        self.assertEqual(len(rows), 31)
        self.assertEqual(rows[12]['state'], 'ARMED')
        self.assertEqual(rows[14]['reason'], 'Support reclaimed')
        self.assertEqual(rows[14]['state'], 'STANDBY')
        self.assertEqual(rows[29]['state'], 'ARMED')
        self.assertEqual([i for i,r in enumerate(rows) if r['state']=='PAPER_RED'], [30])
        self.assertEqual(rows[30]['support'], 7012)
        self.assertEqual(rows[30]['targets'], [6996, 6988])
        self.assertFalse(any(r['live_alert'] or r['consensus']['confirmed'] for r in rows))

    def test_bad_data_resets_the_sequence(self):
        for changes in (dict(sell_volume=2000000), dict(volume=False), dict(weak_sectors=12),
                        dict(max_age=20.01), dict(max_age=-1), dict(spy=float("nan")),
                        dict(option=None), dict(vix=None), dict(spx=0)):
            with self.subTest(changes=changes):
                recs = deepcopy(DATA)
                recs[-3].update(changes)
                rows = detect(recs)
                self.assertEqual(rows[-3]['state'], 'STANDBY')
                self.assertEqual(rows[-1]['state'], 'STANDBY')

    def test_missing_retest_or_gap(self):
        self.assertNotEqual(detect(DATA[:-2]+DATA[-1:])[-1]['state'], 'PAPER_RED')
        self.assertNotEqual(detect(DATA[:-2]+[dict(DATA[-2], spx=7005),DATA[-1]])[-1]['state'], 'PAPER_RED')

    def test_no_future_data(self):
        self.assertEqual(detect(DATA[:-1]), detect(DATA)[:-1])
        r = DATA[-1]
        for offset in (-1, 5):
            self.assertNotIn('spx', Detector().step(r, END+timedelta(seconds=offset), 50000))

    def test_strict_volume_and_hard_gates(self):
        for changes in [dict(volume=100000, sell_volume=90000), dict(weak_sectors=7),
                        dict(qqq=800), dict(vix=14), dict(spy=900), dict(sell_volume=10)]:
            self.assertNotEqual(detect(DATA[:-1]+[dict(DATA[-1], **changes)])[-1]['state'], 'PAPER_RED')

    def test_no_chasing_and_contract_integrity(self):
        for changes in [dict(bid=22, ask=22.1), dict(bid=1), dict(volume=3),
                        dict(symbol='O:SPXW270107P07010000'), dict(symbol='O:SPXW270106C07010000'),
                        dict(symbol='O:SPXW270106P07005000'), dict(ask=1)]:
            recs = deepcopy(DATA)
            recs[-1]['option'].update(changes)
            self.assertNotEqual(detect(recs)[-1]['state'], 'PAPER_RED')

    def test_marginal_setup_fails_score(self):
        recs = deepcopy(DATA)
        recs[-1].update(volume=110000, sell_volume=62000, weak_sectors=8)
        recs[-1]["option"]["volume"] = 12
        r = detect(recs)[-1]
        self.assertEqual(r['score'], 88)
        self.assertNotEqual(r['state'], 'PAPER_RED')
        recs[-1]["option"]["volume"] = 50
        self.assertEqual(detect(recs)[-1]['state'], 'PAPER_RED')

    def test_legacy_flags_cannot_be_truthy_strings(self):
        s = Snapshot(END, 3, *([True]*8), 'false', False)
        self.assertEqual(assess(s, END)['state'], 'STANDBY')

    def test_no_replay_in_stream(self):
        self.assertTrue(all('spx' not in r for r in detect(DATA, stream=True)))
        self.assertIsNone(Detector().step(DATA[-1], END.replace(tzinfo=None), 5).get('spx'))

    def test_missing_baseline_and_close_cutoff(self):
        self.assertNotIn('score', Detector().step(DATA[-1], END, None))
        recs = deepcopy(DATA)
        for r in recs:
            r['at'] = (parse_at(r['at'])+timedelta(hours=4,minutes=56)).isoformat()
        self.assertNotEqual(detect(recs)[-1]['state'], 'PAPER_RED')


class JournalTests(unittest.TestCase):
    def test_volume_history_uses_only_same_slot_before_today(self):
        with closing(Journal()) as db:
            k = 179
            for i in range(1,5):
                db.seed(END.date()-timedelta(days=i), {k:1000,k+1:9000})
            for i in (0,-1,100):
                db.seed(END.date()-timedelta(days=i), {k:3000})
            self.assertIsNone(db.baseline(END))
            db.seed(END.date()-timedelta(days=6), {k:2000})
            self.assertEqual(db.baseline(END), 1200)

    def test_restart_still_blocks_duplicate(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/'test.db'
            r = qualified()
            with closing(Journal(path)) as db:
                self.assertTrue(db.record(r, allow_push=True))
            with closing(Journal(path)) as db:
                self.assertFalse(db.record(r, allow_push=True))
                for m,level,expected in [(9,7001,False),(12,7011,False),(13,6990,True)]:
                    r.update(at=(END+timedelta(minutes=m)).isoformat(),support=level)
                    self.assertEqual(db.record(r, allow_push=True), expected)

    def test_mark_only_same_contract_and_full_interval(self):
        for same in (True,False):
            with closing(Journal()) as db:
                r = qualified()
                db.record(r)
                self.assertEqual(db.report()['missing_or_pending'], 1)
                r.update(at=(END+timedelta(minutes=5)).isoformat(), state='STANDBY', spx=6999)
                r['option']['bid'] = r['option']['ask'] + 2
                if not same:
                    r['option']['symbol'] = 'O:SPXW270106P07000000'
                db.record(r)
                self.assertEqual(db.report()['spx_lower_5m'], 1)
                self.assertEqual(db.report()['mean_gross_dollars_5m'], 200 if same else None)

    def test_historical_replay_with_prior_days_and_no_network(self):
        with TemporaryDirectory() as folder, patch('notify.HTTPSConnection') as send:
            path = Path(folder)/"history.jsonl"
            with path.open('w') as out:
                for i in range(12,-1,-1):
                    day = END.date()-timedelta(days=i)
                    if not bounds(day):
                        continue
                    for r in deepcopy(DATA):
                        r['at'] = (parse_at(r['at'])-timedelta(days=i)).isoformat()
                        r['option']['symbol'] = f'O:SPXW{day:%y%m%d}P07010000'
                        if i:
                            r.update(volume=50000,sell_volume=22000)
                        print(json.dumps(r), file=out)
            result = replay(path)
            self.assertEqual(result['report']['paper_signals'], 1)
            self.assertEqual(result['scans'][-1]['rvol'],3.12)
            send.assert_not_called()
            path.write_text(json.dumps(DATA[0])+'\n'+json.dumps(DATA[0]))
            with self.assertRaises(ValueError):
                replay(path)

    def test_export_contains_all_data_and_no_injected_script(self):
        with TemporaryDirectory() as folder:
            file = Path(folder)/'demo.html'
            data = replay()
            data['status'] = '</script><script>alert(1)</script>'
            export(file, data)
            html = file.read_text()
            self.assertNotIn(data['status'],html)
            parsed = json.loads(html.split('id="payload">')[1].split('</script>')[0])
            self.assertEqual(parsed,data)


class PushTests(unittest.TestCase):
    @patch("notify.HTTPSConnection")
    def test_disabled_late_and_unconfirmed(self, http):
        r = qualified()
        self.assertFalse(push(r, END+timedelta(seconds=6), 'app','uk'))
        self.assertFalse(push(r, END, '','uk'))
        r['consensus']['confirmed'] = False
        self.assertFalse(push(r, END, 'app','uk'))
        http.assert_not_called()

    @patch("notify.HTTPSConnection")
    def test_only_one_paper_notification_request(self,http):
        client = http.return_value
        client.getresponse.return_value.status = 200
        client.getresponse.return_value.read.return_value = b'{"status":1}'
        self.assertTrue(push(qualified(),END,'app','uk'))
        client.request.assert_called_once()
        body = parse_qs(client.request.call_args.args[2])
        self.assertIn('PAPER', body['title'][0])
        self.assertIn('Reclaim 7012', body['message'][0])
        self.assertIn('plus fees',body['message'][0])


class WorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_unauthorized_or_closed_never_calls_feed(self):
        with closing(Journal()) as db:
            o, f = Observer(db), Mock()
            for t in (END.replace(year=2026),END.replace(hour=15)):
                await o.scan(f,t)
            f.snapshot.assert_not_called()

    async def test_integrated_stream_no_votes_no_push(self):
        with closing(Journal()) as db, patch("worker.push") as send, redirect_stdout(StringIO()):
            for i in range(1,12):
                if bounds(END.date()-timedelta(days=i)):
                    db.seed(END.date()-timedelta(days=i),dict.fromkeys(range(780),50000))
            o = Observer(db,credentials=('token','user'))
            feed = Mock()
            for rec in DATA:
                feed.snapshot.return_value = dict(rec,realtime=True)
                await o.scan(feed,parse_at(rec['at']))
            self.assertEqual(o.view['scans'][-1]['state'], 'PAPER_RED')
            self.assertEqual(db.report()['paper_signals'], 1)
            send.assert_not_called()
            feed.snapshot.side_effect=ValueError("No incoming data")
            await o.scan(feed,END+timedelta(seconds=30))
            self.assertEqual(o.view['scans'][-1]['state'], 'STANDBY')

    @patch("worker.datetime")
    @patch("massive_feed.MassiveFeed")
    async def test_probe_isolated_from_decision_and_delivery(self, feed, clock):
        from unittest.mock import AsyncMock
        from worker import probe
        clock.now.return_value = END
        feed.return_value.run = AsyncMock()
        feed.return_value.snapshot.return_value = dict(DATA[-1],realtime=True)
        with patch("worker.Journal") as journal, patch("worker.push") as send, redirect_stdout(StringIO()):
            await probe("dummy")
            journal.assert_not_called()
            send.assert_not_called()
            clock.now.return_value = END.replace(hour=15)
            with self.assertRaisesRegex(ValueError,"regular session"):
                await probe("dummy")
            self.assertEqual(feed.call_count,1)
