import unittest
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from redrum import Snapshot, assess

class SignalTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.s = Snapshot(self.now, 2.5, True, True, True, True, True, True, True, True, True, False)
    def test_confirmed(self):
        self.assertEqual(assess(self.s,self.now)["state"],"PAPER_RED")
        self.assertFalse(assess(self.s,self.now)["live_alert"])
    def test_veto(self):
        self.assertEqual(assess(replace(self.s,veto=True),self.now)["state"],"STANDBY")
    def test_stale(self):
        self.assertEqual(assess(self.s,self.now+timedelta(seconds=31))["state"],"STANDBY")
    def test_no_continuation(self):
        self.assertNotEqual(assess(replace(self.s,continuation=False),self.now)["state"],"PAPER_RED")
    def test_low_volume(self):
        self.assertNotEqual(assess(replace(self.s,relative_volume=1.5),self.now)["state"],"PAPER_RED")
    def test_illiquid(self):
        self.assertNotEqual(assess(replace(self.s,liquid_contract=False),self.now)["state"],"PAPER_RED")
