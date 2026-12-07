import unittest
from datetime import datetime, timedelta, timezone

from scripts.check_fractal import check_run
from scripts.fractal_feed import MarketHour, build_observations


START = datetime(2026, 9, 1, tzinfo=timezone.utc)


def sample(hour, delay_ms, funding):
    timestamp = START + timedelta(hours=hour)
    return MarketHour(timestamp, timestamp + timedelta(milliseconds=delay_ms), 100.0, 110.0, funding)


class FractalFeedTest(unittest.TestCase):
    def test_settlement_at_entry_and_both_funding_signs(self):
        hours = [
            sample(0, 10, 0.1),
            sample(1, 0, 0.1),
            sample(2, 10, 0.01),
            sample(3, 0, -0.02),
        ]
        observations = build_observations(hours)
        self.assertEqual(len(observations), 6)
        self.assertEqual(len({o.timestamp for o in observations}), 6)
        steps, events, funding = check_run(hours, entry_index=1)
        self.assertEqual((steps, events), (6, 2))
        self.assertAlmostEqual(funding, -1.0)

    def test_funding_after_open_within_same_hour(self):
        hours = [sample(0, 30, 0.01)]
        steps, events, funding = check_run(hours, entry_index=0)
        self.assertEqual((steps, events), (2, 1))
        self.assertAlmostEqual(funding, 1.0)

    def test_duplicate_hour_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "duplicate or missing"):
            build_observations([sample(0, 15, 0.01), sample(0, 20, 0.01)])


if __name__ == "__main__":
    unittest.main()
