import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path

from fractal.core.base import Observation
from fractal.core.entities import HyperliquidGlobalState, UniswapV3SpotGlobalState


@dataclass(frozen=True)
class MarketHour:
    timestamp: datetime
    funding_timestamp: datetime
    spot_open: float
    perp_open: float
    funding_rate: float


@dataclass
class BasisPerpState(HyperliquidGlobalState):
    can_trade: bool = True
    recorded_funding_rate: float | None = None


def load_market_hours(path: Path) -> list[MarketHour]:
    with path.open(newline="", encoding="utf-8") as file:
        return [
            MarketHour(
                timestamp=datetime.fromisoformat(row["timestamp_utc"]),
                funding_timestamp=datetime.fromisoformat(row["funding_timestamp_utc"]),
                spot_open=float(row["spot_open_usdc_per_weth"]),
                perp_open=float(row["perp_open"]),
                funding_rate=float(row["funding_rate"]),
            )
            for row in csv.DictReader(file)
        ]


def build_observations(hours: list[MarketHour]) -> list[Observation]:
    observations = []
    previous = None
    for hour in hours:
        start = hour.timestamp
        funding_time = hour.funding_timestamp
        if start.utcoffset() != timedelta(0) or funding_time.utcoffset() != timedelta(0):
            raise ValueError("Both timestamps must be in UTC")
        if start != start.replace(minute=0, second=0, microsecond=0):
            raise ValueError(f"{start.isoformat()}: expected an hour boundary")
        if previous is not None and start != previous + timedelta(hours=1):
            raise ValueError(f"{start.isoformat()}: duplicate or missing market hour")
        if not start <= funding_time < start + timedelta(hours=1):
            raise ValueError(f"{start.isoformat()}: funding event is outside its hour")
        if not all(isfinite(p) and p > 0 for p in (hour.spot_open, hour.perp_open)):
            raise ValueError(f"{start.isoformat()}: invalid price")
        if not isfinite(hour.funding_rate):
            raise ValueError(f"{start.isoformat()}: invalid funding rate")
        previous = start

        if funding_time == start:
            observations.append(_observation(hour, start, can_trade=True, settle_funding=True))
        else:
            observations.append(_observation(hour, start, can_trade=True, settle_funding=False))
            observations.append(_observation(
                hour, funding_time, can_trade=False, settle_funding=True
            ))
    return observations


def _observation(hour, timestamp, *, can_trade, settle_funding):
    # Fractal computes funding with its mark_price field. Scale the rate
    # so the payment uses spot_open as the oracle-price proxy instead.
    actual_rate = hour.funding_rate if settle_funding else None
    effective_rate = 0.0 if actual_rate is None else actual_rate * hour.spot_open / hour.perp_open
    return Observation(timestamp=timestamp.astimezone(timezone.utc), states={
        "SPOT": UniswapV3SpotGlobalState(price=hour.spot_open),
        "HEDGE": BasisPerpState(
            mark_price=hour.perp_open,
            funding_rate=effective_rate,
            can_trade=can_trade,
            recorded_funding_rate=actual_rate,
        ),
    })
