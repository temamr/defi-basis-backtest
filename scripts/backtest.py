import csv
import json
from bisect import bisect_right
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from math import isclose, isfinite, sqrt
from pathlib import Path
from statistics import mean, stdev

from fractal.core.base import Action, ActionToTake, BaseStrategy, BaseStrategyParams, NamedEntity
from fractal.core.entities import HyperliquidEntity, UniswapV3SpotEntity

from scripts.fractal_feed import MarketHour, _observation, build_observations, load_market_hours

CAPITAL = 10_000.0
TARGET = 1.5
SPLIT = datetime(2026, 10, 1, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
DATA = Path("data")
OUTPUT = Path("results")


@dataclass(frozen=True)
class Costs:
    spot_fee: float = 0.0005
    perp_fee: float = 0.00045
    spot_slip: float = 0.0002
    perp_slip: float = 0.0002
    swap_gas: float = 3.0
    aave_gas: float = 3.0


def action(venue, name, **args):
    return ActionToTake(venue, Action(name, args))


class Basis(BaseStrategy[BaseStrategyParams]):
    def __init__(self, costs, band, end):
        self.costs = costs
        self.band = band
        self.end = end
        self.rows = []
        self.reason = ""
        self.entered = False
        self.signal = False
        self.liquidated = False
        self.funding = self.fees = self.slippage = self.gas = self.turnover = 0.0
        self.spot_pnl = self.perp_pnl = self.liquidation_pnl = 0.0
        self.rebalances = 0
        super().__init__()

    def set_up(self):
        self.register_entity(NamedEntity("SPOT", UniswapV3SpotEntity(
            trading_fee=self.costs.spot_fee + self.costs.spot_slip,
        )))
        self.register_entity(NamedEntity("HEDGE", HyperliquidEntity(
            trading_fee=self.costs.perp_fee + self.costs.perp_slip,
            max_leverage=25,
        )))

    def step(self, observation):
        self.time = observation.timestamp
        spot = self.get_entity("SPOT")
        hedge = self.get_entity("HEDGE")
        states = observation.states
        qty = spot.internal_state.amount
        size = hedge.size
        s = states["SPOT"].price
        p = states["HEDGE"].mark_price
        payment = -size * p * states["HEDGE"].funding_rate
        self.funding += payment
        self.spot_pnl += qty * (s - spot.global_state.price)
        self.perp_pnl += size * (p - hedge.global_state.mark_price)
        self.expected_margin = hedge.balance + size * (p - hedge.global_state.mark_price) + payment
        self.old_size = size
        self.reason = ""
        super().step(observation)
        nav = spot.balance + hedge.balance
        explained = (CAPITAL + self.spot_pnl + self.perp_pnl + self.funding
                     + self.liquidation_pnl - self.fees - self.slippage - self.gas)
        assert isclose(nav, explained, abs_tol=1e-7), (self.time, nav, explained)
        assert spot.internal_state.cash >= -1e-8
        if not self.liquidated:
            assert isclose(spot.internal_state.amount, -hedge.size, abs_tol=1e-9)
        if states["HEDGE"].can_trade:
            self.rows.append({
                "time": self.time, "nav": nav, "spot": s, "perp": p,
                "basis_bps": (p / s - 1) * 10_000,
                "qty": spot.internal_state.amount, "short_qty": -hedge.size,
                "leverage": hedge.leverage, "pretrade_leverage": self.pretrade_leverage,
                "margin_equity": hedge.balance,
                "spot_cash": spot.internal_state.cash, "event": self.reason,
                "funding": self.funding, "fees": self.fees, "slippage": self.slippage,
                "gas": self.gas, "turnover": self.turnover, "spot_pnl": self.spot_pnl,
                "perp_pnl": self.perp_pnl, "liquidation_pnl": self.liquidation_pnl,
            })

    def predict(self):
        spot = self.get_entity("SPOT")
        hedge = self.get_entity("HEDGE")
        qty = spot.internal_state.amount
        self.pretrade_leverage = hedge.leverage
        if self.old_size and not hedge.size:
            self.liquidated = True
            self.liquidation_pnl -= self.expected_margin
        if not hedge.global_state.can_trade:
            return []
        if self.liquidated:
            return self.trade(-qty, "liquidation_exit") if qty else []
        if self.time == self.end:
            return self.trade(-qty, "exit") if qty else []
        s = spot.global_state.price
        p = hedge.global_state.mark_price
        perp_rate = self.costs.perp_fee + self.costs.perp_slip
        spot_rate = self.costs.spot_fee + self.costs.spot_slip
        if not self.entered:
            self.entered = True
            reserve = CAPITAL * 0.10
            qty = (CAPITAL - reserve - self.costs.swap_gas) / (
                s / (1 - spot_rate) + p * (1 / TARGET + perp_rate)
            )
            margin = qty * p * (1 / TARGET + perp_rate)
            return [
                action("SPOT", "deposit", amount_in_notional=CAPITAL - margin),
                action("HEDGE", "deposit", amount_in_notional=margin),
                *self.trade(qty, "entry"),
            ]
        if self.band is None:
            return []
        execute = self.signal
        leverage = hedge.leverage
        self.signal = abs(leverage - TARGET) > self.band
        if not execute or not self.signal:
            return []
        side = 1 if leverage < TARGET else -1
        delta = (TARGET * hedge.balance / p - qty) / (1 + side * TARGET * perp_rate)
        max_buy = max(0.0, spot.internal_state.cash - self.costs.swap_gas) * (1 - spot_rate) / s
        delta = min(delta, max_buy)
        if abs(delta) * s < 10:
            return []
        self.rebalances += 1
        self.signal = False
        return self.trade(delta, "rebalance")

    def trade(self, delta, reason):
        spot = self.get_entity("SPOT")
        hedge = self.get_entity("HEDGE")
        spot_value = abs(delta) * spot.global_state.price
        trade_perp = hedge.size != 0 or delta > 0
        perp_value = abs(delta) * hedge.global_state.mark_price if trade_perp else 0.0
        if delta > 0:
            spot_value /= 1 - self.costs.spot_fee - self.costs.spot_slip
            swap = action("SPOT", "buy", amount_in_notional=spot_value)
        else:
            swap = action("SPOT", "sell", amount_in_product=-delta)
        self.reason = reason
        self.turnover += abs(delta) * spot.global_state.price + perp_value
        self.fees += spot_value * self.costs.spot_fee + perp_value * self.costs.perp_fee
        self.slippage += spot_value * self.costs.spot_slip + perp_value * self.costs.perp_slip
        self.gas += self.costs.swap_gas
        actions = [swap, action("SPOT", "withdraw", amount_in_notional=self.costs.swap_gas)]
        if trade_perp:
            actions.append(action("HEDGE", "open_position", amount_in_product=-delta))
        return actions


def closing_quotes(path):
    quotes = {}
    with path.open(newline="") as file:
        for row in csv.DictReader(file):
            end = datetime.fromisoformat(row["timestamp_utc"]) + HOUR
            quotes[end] = MarketHour(end, end, float(row["spot_close_usdc_per_weth"]),
                                     float(row["perp_close"]), 0.0)
    return quotes


def run_basis(hours, finish, costs, band):
    observations = build_observations(hours)
    observations.append(_observation(finish, finish.timestamp, can_trade=True, settle_funding=False))
    model = Basis(costs, band, finish.timestamp)
    result = model.run(observations)
    assert len(model.rows) == len(hours) + 1
    assert model.rows[-1]["qty"] == model.rows[-1]["short_qty"] == 0
    assert sum(row["event"] == "rebalance" for row in model.rows) == model.rebalances
    assert isclose(sum(row.fee_paid for row in result.execution_records),
                   model.fees + model.slippage, abs_tol=1e-7)
    return model.rows


def read_aave():
    rates = []
    for path in (DATA / "aave_usdc_warmup.csv", DATA / "aave_usdc_daily.csv"):
        with path.open(newline="") as file:
            rates.extend((datetime.fromisoformat(r["observed_at_utc"]),
                          float(r["apy_base_pct"]) / 100) for r in csv.DictReader(file))
    assert all(t.utcoffset() == timedelta(0) and isfinite(r) and r > -1 for t, r in rates)
    assert all(a[0] < b[0] for a, b in zip(rates, rates[1:]))
    return rates


def run_aave(times, rates, costs):
    stamps = [time for time, _ in rates]
    idx = bisect_right(stamps, times[0]) - 1
    if idx < 0:
        raise ValueError("Aave must have a historical rate at entry")
    value = CAPITAL - costs.aave_gas
    rows = [{"time": times[0], "nav": value, "gas": costs.aave_gas}]
    for start, end in zip(times, times[1:]):
        while idx + 1 < len(rates) and stamps[idx + 1] <= end:
            change = stamps[idx + 1]
            value *= accrue(rates[idx][1], start, change)
            start = change
            idx += 1
        value *= accrue(rates[idx][1], start, end)
        gas = costs.aave_gas if end == times[-1] else 0
        rows.append({"time": end, "nav": value - gas, "gas": costs.aave_gas + gas})
    return rows


def accrue(apy, start, end):
    return (1 + apy) ** ((end - start).total_seconds() / (365 * 86400))


def metrics(rows):
    end = rows[-1]
    nav = [CAPITAL, *(r["nav"] for r in rows)]
    peak = CAPITAL
    mdd = 0.0
    for value in nav:
        peak = max(peak, value)
        mdd = max(mdd, 1 - value / peak)
    days = (end["time"] - rows[0]["time"]).total_seconds() / 86400
    daily = [CAPITAL, *(r["nav"] for r in rows[24::24])]
    returns = [b / a - 1 for a, b in zip(daily, daily[1:])]
    sigma = stdev(returns) if len(returns) > 1 else 0
    return {
        "net_pnl": end["nav"] - CAPITAL, "return_pct": 100 * (end["nav"] / CAPITAL - 1),
        "annualized_pct": 100 * ((end["nav"] / CAPITAL) ** (365 / days) - 1),
        "sharpe": sqrt(365) * mean(returns) / sigma if sigma else None,
        "max_drawdown_pct": 100 * mdd,
        "turnover": end.get("turnover", 0), "fees": end.get("fees", 0),
        "slippage": end.get("slippage", 0), "gas": end["gas"],
        "funding": end.get("funding", 0), "spot_pnl": end.get("spot_pnl", 0),
        "perp_pnl": end.get("perp_pnl", 0),
        "rebalances": sum(r.get("event") == "rebalance" for r in rows),
        "liquidations": sum(r.get("event") == "liquidation_exit" for r in rows),
        "max_leverage": max(max(r.get("leverage", 0), r.get("pretrade_leverage", 0)) for r in rows),
        "outside_1_75_hours": sum(r.get("pretrade_leverage", 0) > 1.75 for r in rows),
    }


def daily_regimes(dynamic, static, lending):
    groups = {"up": [], "down": []}
    for index in range(24, len(dynamic), 24):
        start = index - 24
        rising = dynamic[index]["spot"] >= dynamic[start]["spot"]
        groups["up" if rising else "down"].append(index)
    return {
        label: {
            "days": len(indices),
            **{
                name: sum(rows[i]["nav"] - (rows[i - 24]["nav"] if i > 24 else CAPITAL)
                          for i in indices)
                for name, rows in (("dynamic", dynamic), ("static", static), ("aave", lending))
            },
        }
        for label, indices in groups.items()
    }


def cap_basis(hour, limit=0.005):
    low = hour.perp_open / (1 + limit)
    high = hour.perp_open / (1 - limit)
    return replace(hour, spot_open=min(max(hour.spot_open, low), high))


def save_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    path = DATA / "basis_hourly.csv"
    hours = load_market_hours(path)
    closes = closing_quotes(path)
    finish = closes[hours[-1].timestamp + HOUR]
    assert len(hours) == 2160
    cal = [h for h in hours if h.timestamp < SPLIT]
    test = [h for h in hours if h.timestamp >= SPLIT]
    boundary = closes[SPLIT]
    costs = Costs()
    calibration = {}
    for band in (0.15, 0.25, 0.35):
        calibration[band] = metrics(run_basis(cal, boundary, costs, band))
    # Prefer the highest net PnL among bands that keep the observed maximum
    # leverage at or below 2.0x. If none qualify, prefer the lowest leverage.
    eligible = [b for b, m in calibration.items() if m["max_leverage"] <= 2]
    band = (max(eligible, key=lambda b: calibration[b]["net_pnl"]) if eligible
            else min(calibration, key=lambda b: calibration[b]["max_leverage"]))
    rates = read_aave()
    summary = {"band": band, "calibration": calibration, "periods": {}, "sensitivity": {}}
    OUTPUT.mkdir(exist_ok=True)
    for name, period in (("test", test), ("full", hours)):
        dynamic = run_basis(period, finish, costs, band)
        static = run_basis(period, finish, costs, None)
        lending = run_aave([r["time"] for r in dynamic], rates, costs)
        summary["periods"][name] = {
            label: metrics(rows)
            for label, rows in (("dynamic", dynamic), ("static", static), ("aave", lending))
        }
        if name == "test":
            summary["regimes"] = daily_regimes(dynamic, static, lending)
        for label, rows in (("dynamic", dynamic), ("static", static), ("aave", lending)):
            save_csv(OUTPUT / f"{name}_{label}.csv", rows)
    for multiple in (0, 2):
        sample = replace(costs, spot_slip=costs.spot_slip * multiple,
                         perp_slip=costs.perp_slip * multiple,
                         swap_gas=costs.swap_gas * multiple, aave_gas=costs.aave_gas * multiple)
        summary["sensitivity"][multiple] = {
            "dynamic": metrics(run_basis(test, finish, sample, band)),
            "static": metrics(run_basis(test, finish, sample, None)),
            "aave": metrics(run_aave([h.timestamp for h in test] + [finish.timestamp], rates, sample)),
        }
    capped = [cap_basis(h) for h in test]
    capped_finish = cap_basis(finish)
    summary["quote_sensitivity"] = {
        "changed_hours": [a.timestamp.isoformat() for a, b in zip(test, capped)
                          if a.spot_open != b.spot_open],
        "dynamic": metrics(run_basis(capped, capped_finish, costs, band)),
        "static": metrics(run_basis(capped, capped_finish, costs, None)),
    }
    (OUTPUT / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n")
    print(json.dumps(summary["periods"]["test"], indent=2))


if __name__ == "__main__":
    main()
