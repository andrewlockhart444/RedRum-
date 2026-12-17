"""Synthetic definitions only. Every HTTP request is intercepted."""
from datetime import date, datetime
from decimal import Decimal
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from chain import fetch_chain, nearby, symbol

DAY = date(2027, 1, 6)
NEXT = "https://api.massive.com/v3/reference/options/contracts?cursor=abc.123%3D"
PUT = dict(ticker="O:SPXW270106P06975000", contract_type="put",
           expiration_date=str(DAY), strike_price=6975, underlying_ticker="SPX")
CALL = dict(ticker="O:SPXW270106C06982500", contract_type="call",
            expiration_date=str(DAY), strike_price=6982.5, underlying_ticker="SPXW")


def page(*items, **fields):
    return json.dumps(dict(status="OK", results=items, **fields)).encode()


class Symbols(unittest.TestCase):
    def test_strikes_are_exact(self):
        self.assertEqual(symbol(DAY, "P", 6975), PUT["ticker"])
        self.assertEqual(symbol(DAY, "C", 6982.5), CALL["ticker"])
        self.assertEqual(symbol(DAY, "C", 6979.123), "O:SPXW270106C06979123")
        for value in (0, -1, True, None, "6975", 100000, 1.0001, float("nan"),
                      float("inf"), Decimal("6979.12300000000000001")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                symbol(DAY, "P", value)
        with self.assertRaises(ValueError):
            symbol(DAY, "X", 6975)

    def test_per_side_neighbors_include_exact_atm(self):
        chain = {"C": [6880, 6950, 6975, 6982.5, 6995], "P": [6970, 6980, 7000]}
        expected = {symbol(DAY, "C", k) for k in (6950, 6975, 6982.5)}
        expected.update(symbol(DAY, "P", k) for k in (6970, 6980))
        self.assertEqual(nearby(chain, DAY, 6975, 1), expected)
        self.assertEqual(nearby(chain, DAY, 6979.85, 1), expected - {symbol(DAY, "C", 6950)})
        self.assertEqual(nearby(chain, DAY, 7100, 1),
                         {symbol(DAY, "P", 7000), symbol(DAY, "C", 6995)})
        for spot, radius in ((0, 1), (float("nan"), 1), (7000, 0), (7000, False)):
            with self.assertRaises(ValueError):
                nearby(chain, DAY, spot, radius)


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        http = patch("chain.HTTPSConnection")
        self.http = http.start()
        self.addCleanup(http.stop)
        self.conn = self.http.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200

    def test_headers_filters_root_and_all_pages(self):
        standard = dict(PUT, ticker="O:SPX270106P06975000", strike_price=6960)
        other = dict(PUT, ticker="O:SPXW270106P06973125", strike_price=6973.125)
        self.response.read.side_effect = [page(standard, PUT, next_url=NEXT), page(CALL, other, PUT)]
        result = fetch_chain(DAY, "fake-key")
        self.assertEqual(result, {"P": [6973.125, 6975.], "C": [6982.5]})
        first, second = self.conn.request.call_args_list
        self.assertEqual(parse_qs(urlsplit(first.args[1]).query), {
            "underlying_ticker": ["SPX"], "expiration_date": [str(DAY)],
            "as_of": [str(DAY)], "limit": ["1000"]})
        self.assertEqual(second.args[1], NEXT.removeprefix("https://api.massive.com"))
        for call in (first, second):
            self.assertEqual(call.args[0], "GET")
            self.assertNotIn("fake-key", call.args[1])
            self.assertEqual(call.kwargs["headers"], {"Authorization": "Bearer fake-key"})
        self.assertEqual(self.conn.close.call_count, 2)

    def test_reject_bad_keys_and_closed_sessions_before_network(self):
        for day, key in ((DAY, ""), (DAY, "a\nb"), (date(2027, 1, 1), "dummy"),
                         (datetime(2027, 1, 6), "dummy")):
            with self.assertRaises(ValueError):
                fetch_chain(day, key)
        self.http.assert_not_called()

    def test_reject_partial_or_malformed_pages(self):
        for raw in [b"[]", b"{", b"{}", page(), page(PUT), page(None),
                    b'{"status":"ERROR","results":[]}', page(PUT, CALL, next_url=None)]:
            self.response.read.return_value = raw
            with self.assertRaises(ValueError):
                fetch_chain(DAY, "dummy")
        self.response.read.side_effect = [page(PUT, CALL, next_url=NEXT), b"{}"]
        with self.assertRaises(ValueError):
            fetch_chain(DAY, "dummy")

    def test_duplicate_reference_fields_rejected(self):
        original = page(PUT, CALL)
        corrupt = (
            original.replace(b'"status":', b'"status":"ERROR","status":'),
            original.replace(b'"strike_price":', b'"strike_price":123,"strike_price":'),
        )
        for bad in corrupt:
            self.response.read.return_value = bad
            with self.assertRaises(ValueError):
                fetch_chain(DAY, "dummy")

    def test_bad_contract_invalidates_entire_chain(self):
        for patch_row in ({"expiration_date": "2027-01-07"}, {"underlying_ticker": "SPY"},
                          {"contract_type": "call"}, {"strike_price": 6975.1},
                          {"strike_price": 6975.0001}, {"strike_price": True},
                          {"ticker": "O:SPXW270107P06975000"}, {"exercise_style": "american"},
                          {"shares_per_contract": 10}, {"additional_underlyings": [{}]}):
            self.response.read.return_value = page(PUT, CALL, PUT | patch_row)
            with self.subTest(data=patch_row), self.assertRaises(ValueError):
                fetch_chain(DAY, "dummy")

    def test_no_redirects_or_unsafe_pagination(self):
        for url in (NEXT.replace("https:", "http:"), NEXT.replace(".com/", ".com.example/"),
                    NEXT.replace("/contracts", "/secret"), NEXT + "&apiKey=bad",
                    NEXT + "#fragment", NEXT + "\n", NEXT.split("=")[0]+"="):
            self.conn.request.reset_mock()
            self.response.read.return_value = page(PUT, CALL, next_url=url)
            with self.assertRaises(ValueError):
                fetch_chain(DAY, "dummy")
            self.conn.request.assert_called_once()
        self.response.status = 302
        self.conn.request.reset_mock()
        with self.assertRaisesRegex(ValueError, "302"):
            fetch_chain(DAY, "dummy")
        self.conn.request.assert_called_once()

    def test_loop_and_page_limit_fail_closed(self):
        self.response.read.return_value = page(PUT, CALL, next_url=NEXT)
        with self.assertRaisesRegex(ValueError, "repeated"):
            fetch_chain(DAY, "dummy")
        self.assertEqual(self.conn.request.call_count, 2)
        with patch("chain._MAX_PAGES", 1), self.assertRaisesRegex(ValueError, "Too many"):
            fetch_chain(DAY, "dummy")

    def test_no_secret_leak_on_connection_failure(self):
        self.response.read.side_effect = TimeoutError("dummy")
        with self.assertRaises(ValueError) as error:
            fetch_chain(DAY, "dummy")
        self.assertNotIn("dummy", str(error.exception))
