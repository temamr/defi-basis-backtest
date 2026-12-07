from datetime import datetime
from math import isclose
from pathlib import Path

from fractal.core.base import Action, ActionToTake, BaseStrategy, BaseStrategyParams, NamedEntity
from fractal.core.entities import HyperliquidEntity, UniswapV3SpotEntity

from scripts.fractal_feed import BasisPerpState, build_observations, load_market_hours


class CheckHedge(BaseStrategy[BaseStrategyParams]):
    """Open one pair at a prescribed hour to check the observation feed."""

    def __init__(self, enter_at: datetime):
        self.enter_at = enter_at
        self.timestamp = None
        self.entered = False
        super().__init__()

    def set_up(self):
        self.register_entity(
            NamedEntity("SPOT", UniswapV3SpotEntity(trading_fee=0.0))
        )
        self.register_entity(
            NamedEntity("HEDGE", HyperliquidEntity(trading_fee=0.0))
        )

    def step(self, observation):
        self.timestamp = observation.timestamp
        super().step(observation)

    def predict(self):
        spot = self.get_entity("SPOT")
        hedge = self.get_entity("HEDGE")
        state = hedge.global_state
        if self.entered or self.timestamp != self.enter_at or not state.can_trade:
            return []
        self.entered = True
        return [
            ActionToTake("SPOT", Action("deposit", {"amount_in_notional": spot.global_state.price})),
            ActionToTake("SPOT", Action("buy", {"amount_in_notional": spot.global_state.price})),
            ActionToTake("HEDGE", Action("deposit", {"amount_in_notional": state.mark_price})),
            ActionToTake("HEDGE", Action("open_position", {"amount_in_product": -1.0})),
        ]


def check_run(hours, entry_index):
    observations = build_observations(hours)
    if not observations:
        raise ValueError("No market hours to check")
    entry = hours[entry_index].timestamp
    result = CheckHedge(entry).run(observations)
    expected_collateral = 0.0
    net_funding = 0.0
    entered = False
    received_events = 0
    for timestamp, market, position in zip(
        result.timestamps, result.global_states, result.internal_states
    ):
        spot = market["SPOT"]
        hedge: BasisPerpState = market["HEDGE"]
        if entered and hedge.recorded_funding_rate is not None:
            funding = spot.price * hedge.recorded_funding_rate
            net_funding += funding
            expected_collateral += funding
            received_events += 1
        if timestamp == entry and hedge.can_trade:
            assert position["SPOT"].amount == 1
            assert len(position["HEDGE"].positions) == 1
            short = position["HEDGE"].positions[0]
            assert short.amount == -1 and short.entry_price == hedge.mark_price
            expected_collateral += hedge.mark_price
            entered = True
        assert isclose(position["HEDGE"].collateral, expected_collateral, abs_tol=1e-10)
    assert entered
    expected_events = sum(hour.funding_timestamp > entry for hour in hours)
    assert received_events == expected_events
    return len(observations), received_events, net_funding


if __name__ == "__main__":
    hours = load_market_hours(Path("data/basis_hourly.csv"))
    observations = build_observations(hours)
    assert sum(o.states["HEDGE"].recorded_funding_rate is not None for o in observations) == len(hours)
    first = observations[0].states
    assert first["SPOT"].price == hours[0].spot_open
    assert first["HEDGE"].mark_price == hours[0].perp_open
    assert first["SPOT"].price != first["HEDGE"].mark_price
    steps, events, funding = check_run(hours[:3], entry_index=1)
    print(f"{len(hours)} market hours, {len(observations)} Fractal observations")
    print(f"Spot open {first['SPOT'].price:.6f}, perp open {first['HEDGE'].mark_price:.6f}")
    print(f"Smoke run: {steps} steps, {events} funding events on the short, {funding:.8f} USDC")
