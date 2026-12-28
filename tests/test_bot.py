"""Unit tests for the Quiet Theta Options bot helpers (stdlib unittest)."""

from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "bot", Path(__file__).resolve().parent.parent / "python" / "main.py")
bot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bot)


class StrikeSelection(unittest.TestCase):
    def test_call_rounds_up_put_rounds_down(self):
        self.assertEqual(bot.pick_strike(48778, "C", 1000), 49000)
        self.assertEqual(bot.pick_strike(48778, "P", 1000), 48000)
        self.assertEqual(bot.pick_strike(1563, "C", 50), 1600)
        self.assertEqual(bot.pick_strike(1563, "P", 50), 1550)

    def test_exact_grid_strike_kept(self):
        self.assertEqual(bot.pick_strike(49000, "C", 1000), 49000)
        self.assertEqual(bot.pick_strike(49000, "P", 1000), 49000)

    def test_symbol_formats(self):
        self.assertEqual(bot.deribit_symbol("BTC", "15JAN27", 49000, "C"),
                         "BTC_USDC-15JAN27-49000-C")
        self.assertEqual(bot.deribit_symbol("ETH", "8JAN27", 1600, "P"),
                         "ETH_USDC-8JAN27-1600-P")
        self.assertEqual(bot.occ_symbol("SPY", "270108", "C", 740),
                         "SPY270108C00740000")
        self.assertEqual(bot.occ_symbol("QQQ", "270115", "C", 612.5),
                         "QQQ270115C00612500")


class SpreadGate(unittest.TestCase):
    def test_tight_quote_passes(self):
        self.assertTrue(bot.spread_ok(1935, 1975))   # ~2% of mid
        self.assertTrue(bot.spread_ok(51, 53))       # ~3.8% of mid

    def test_wide_quote_refused(self):
        self.assertFalse(bot.spread_ok(100, 120))    # 18% of mid
        self.assertFalse(bot.spread_ok(100, 109))    # 8.6% of mid, over 8% cap

    def test_small_absolute_spread_allowed(self):
        self.assertTrue(bot.spread_ok(0.05, 0.15))   # $0.10 spread, venue rule

    def test_bad_quotes_refused(self):
        self.assertFalse(bot.spread_ok(None, 10))
        self.assertFalse(bot.spread_ok(10, None))
        self.assertFalse(bot.spread_ok(0, 10))
        self.assertFalse(bot.spread_ok(11, 10))      # crossed


class SizingAndTags(unittest.TestCase):
    def test_premium_budget_cap(self):
        self.assertTrue(bot.premium_fits(0, 100, 100000))
        self.assertTrue(bot.premium_fits(2900, 100, 100000))
        self.assertFalse(bot.premium_fits(2950, 100, 100000))  # over 3% cap

    def test_single_order_cap(self):
        self.assertFalse(bot.premium_fits(0, 26000, 100000, cap_frac=0.50))

    def test_order_tag_format(self):
        self.assertEqual(bot.order_tag("0123abcd", 7), "mf1.0123abcd.7")

    def test_tranche_minimums(self):
        for coin, _kind, qty, _step in bot.TRANCHES:
            self.assertGreaterEqual(qty, 0.01 if coin == "BTC" else 0.1)


class SessionGate(unittest.TestCase):
    def test_regular_session_open(self):
        # Monday 2026-12-28 15:00 UTC = 10:00 ET.
        self.assertTrue(bot.nyse_open(
            datetime(2026, 12, 28, 15, 0, tzinfo=timezone.utc)))

    def test_closed_outside_hours_weekend_holiday(self):
        self.assertFalse(bot.nyse_open(   # 08:00 ET, pre-market
            datetime(2026, 12, 28, 13, 0, tzinfo=timezone.utc)))
        self.assertFalse(bot.nyse_open(   # Saturday
            datetime(2027, 1, 2, 15, 0, tzinfo=timezone.utc)))
        self.assertFalse(bot.nyse_open(   # New Year's Day holiday (Friday)
            datetime(2027, 1, 1, 15, 0, tzinfo=timezone.utc)))


if __name__ == "__main__":
    unittest.main()
