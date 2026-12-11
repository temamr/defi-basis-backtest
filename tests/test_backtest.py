import unittest
from datetime import datetime, timedelta, timezone

from scripts.backtest import CAPITAL, Costs, accrue, cap_basis, run_aave, run_basis
from scripts.fractal_feed import MarketHour


class BacktestTest(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 9, 1, tzinfo=timezone.utc)

    def market(self, prices, rates):
        hours = []
        for i, (price, rate) in enumerate(zip(prices, rates)):
            time = self.start + timedelta(hours=i)
            hours.append(MarketHour(time, time, price, price, rate))
        time = self.start + timedelta(hours=len(prices))
        return hours, MarketHour(time, time, prices[-1], prices[-1], 0.0)

    def test_equal_legs_and_funding_before_trade(self):
        hours, finish = self.market([100, 120, 110], [0.1, 0.001, -0.002])
        rows = run_basis(hours, finish, Costs(0, 0, 0, 0, 0, 0), None)
        qty = rows[0]["qty"]
        self.assertAlmostEqual(rows[1]["nav"], CAPITAL + qty * 120 * 0.001)
        self.assertAlmostEqual(rows[-1]["nav"], CAPITAL + qty * (120 * 0.001 - 110 * 0.002))
        self.assertEqual(rows[-1]["event"], "exit")

    def test_rebalance_waits_for_next_quote(self):
        hours, finish = self.market([100, 118, 120, 121], [0, 0, 0, 0])
        rows = run_basis(hours, finish, Costs(), 0.25)
        self.assertEqual(rows[1]["event"], "")
        self.assertEqual(rows[2]["event"], "rebalance")
        self.assertAlmostEqual(rows[2]["leverage"], 1.5)
        self.assertAlmostEqual(rows[2]["qty"], rows[2]["short_qty"])

    def test_liquidation_closes_spot_without_phantom_perp_fee(self):
        hours, finish = self.market([100, 250, 240], [0, 0, 0])
        rows = run_basis(hours, finish, Costs(), None)
        self.assertEqual(rows[1]["event"], "liquidation_exit")
        self.assertEqual(rows[1]["qty"], 0)
        self.assertEqual(rows[1]["short_qty"], 0)
        self.assertEqual(rows[1]["nav"], rows[-1]["nav"])

    def test_observed_aave_rate_applies_from_snapshot(self):
        middle = self.start + timedelta(minutes=30)
        end = self.start + timedelta(hours=1)
        rows = run_aave([self.start, end], [(self.start, 0.01), (middle, 0.10)], Costs())
        expected = (CAPITAL - 3) * accrue(0.01, self.start, middle) * accrue(0.10, middle, end) - 3
        self.assertAlmostEqual(rows[-1]["nav"], expected)

    def test_cap_uses_same_timestamp_prices_and_keeps_funding(self):
        hour = MarketHour(self.start, self.start, 120, 100, -0.001)
        capped = cap_basis(hour)
        self.assertAlmostEqual(capped.perp_open / capped.spot_open - 1, -0.005)
        self.assertEqual(capped.funding_rate, hour.funding_rate)
