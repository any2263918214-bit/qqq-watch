"""日线数据源解析与回退逻辑的单元测试（不发真实网络请求）。"""
import unittest
from unittest import mock

from engine import market_data as md
from engine.strategy import Bar


class TwelveDataParseTests(unittest.TestCase):
    def test_parse_ok_sorted_dedup(self):
        payload = {
            "meta": {"symbol": "QQQ", "interval": "1day"},
            "status": "ok",
            "values": [
                {"datetime": "2024-01-03", "open": "400.0", "high": "402.5", "low": "399.0", "close": "401.2", "volume": "1000"},
                {"datetime": "2024-01-02", "open": "398.0", "high": "400.0", "low": "397.0", "close": "399.5", "volume": "900"},
                {"datetime": "2024-01-03", "open": "400.0", "high": "402.5", "low": "399.0", "close": "401.2", "volume": "1000"},
                {"datetime": "2024-01-04", "open": "bad", "high": "1", "low": "1", "close": "1", "volume": "1"},
            ],
        }
        bars = md.parse_twelve_data(payload)
        self.assertEqual([b.date for b in bars], ["2024-01-02", "2024-01-03"])
        self.assertIsInstance(bars[0], Bar)
        self.assertAlmostEqual(bars[0].close, 399.5)
        self.assertAlmostEqual(bars[1].high, 402.5)
        self.assertAlmostEqual(bars[1].volume, 1000.0)

    def test_parse_error_payload_raises(self):
        payload = {"code": 401, "message": "apikey parameter is incorrect", "status": "error"}
        with self.assertRaises(RuntimeError) as ctx:
            md.parse_twelve_data(payload)
        self.assertIn("apikey", str(ctx.exception))


class YahooParseTests(unittest.TestCase):
    def test_parse_skips_null_close(self):
        payload = {"chart": {"result": [{
            "meta": {"symbol": "QQQ"},
            "timestamp": [1704168000, 1704254400, 1704340800],   # 2024-01-02 / 03 / 04 UTC
            "indicators": {"quote": [{
                "open": [398.0, 400.0, None],
                "high": [400.0, 402.5, None],
                "low": [397.0, 399.0, None],
                "close": [399.5, 401.2, None],
                "volume": [900, 1000, None],
            }]},
        }]}}
        bars = md.parse_yahoo(payload)
        self.assertEqual([b.date for b in bars], ["2024-01-02", "2024-01-03"])
        self.assertAlmostEqual(bars[1].close, 401.2)
        self.assertAlmostEqual(bars[0].open, 398.0)

    def test_parse_error_payload_raises(self):
        payload = {"chart": {"result": None, "error": {"code": "Not Found", "description": "No data found"}}}
        with self.assertRaises(RuntimeError):
            md.parse_yahoo(payload)


class FetchDailyFallbackTests(unittest.TestCase):
    BARS = [Bar(date="2024-01-02", open=1, high=2, low=1, close=1.5)]
    BARS2 = [Bar(date="2024-01-03", open=1, high=2, low=1, close=1.6)]

    def test_prefers_twelve_data_when_key_present(self):
        with mock.patch.object(md, "fetch_twelve_data", return_value=self.BARS) as m12, \
             mock.patch.object(md, "fetch_yahoo", return_value=self.BARS2) as myh:
            bars, source, warnings = md.fetch_daily("QQQ", "dummy-key")
        self.assertEqual(bars, self.BARS)
        self.assertIn("Twelve Data", source)
        self.assertEqual(warnings, [])
        myh.assert_not_called()
        m12.assert_called_once()

    def test_falls_back_to_yahoo_when_twelve_fails(self):
        with mock.patch.object(md, "fetch_twelve_data", side_effect=RuntimeError("rate limited")), \
             mock.patch.object(md, "fetch_yahoo", return_value=self.BARS2):
            bars, source, warnings = md.fetch_daily("QQQ", "dummy-key")
        self.assertEqual(bars, self.BARS2)
        self.assertIn("Yahoo", source)
        self.assertEqual(len(warnings), 1)
        self.assertIn("Twelve Data", warnings[0])

    def test_no_key_goes_straight_to_yahoo(self):
        with mock.patch.object(md, "fetch_twelve_data") as m12, \
             mock.patch.object(md, "fetch_yahoo", return_value=self.BARS2):
            bars, source, warnings = md.fetch_daily("QQQ", None)
        self.assertEqual(bars, self.BARS2)
        self.assertIn("Yahoo", source)
        m12.assert_not_called()

    def test_both_fail_raises(self):
        with mock.patch.object(md, "fetch_twelve_data", side_effect=RuntimeError("x")), \
             mock.patch.object(md, "fetch_yahoo", side_effect=RuntimeError("y")):
            with self.assertRaises(RuntimeError):
                md.fetch_daily("QQQ", "dummy-key")


if __name__ == "__main__":
    unittest.main()
