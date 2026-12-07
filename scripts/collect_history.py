import argparse
from datetime import date, datetime, timedelta, timezone
from math import isfinite
from pathlib import Path

from collect_day import collect_market, midnight_utc, request_json, write_csv


AAVE_POOL = "aa70268e-4b52-42bf-a116-608b370f9501"
AAVE_API = f"https://yields.llama.fi/chart/{AAVE_POOL}"
START = date(2026, 9, 1)
END = date(2026, 11, 30)


def collect_lending(start, end):
    indexed = {}
    response = request_json(AAVE_API)
    for item in response["data"]:
        timestamp = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
        timestamp = timestamp.astimezone(timezone.utc)
        day = timestamp.date()
        if not start <= day < end:
            continue
        if day in indexed:
            raise ValueError(f"Aave: duplicate USDC APY observation on {day}")
        apy = item["apyBase"]
        if apy is None or not isfinite(apy):
            raise ValueError(f"Aave: missing or invalid base USDC APY on {day}")
        indexed[day] = {
            "date_utc": day.isoformat(),
            "observed_at_utc": timestamp.isoformat(),
            "apy_base_pct": apy,
        }

    days = [start + timedelta(days=offset) for offset in range((end - start).days)]
    missing = [day for day in days if day not in indexed]
    if missing:
        raise ValueError(f"Aave: {len(missing)} missing days, first is {missing[0]}")
    return [indexed[day] for day in days]


def main():
    parser = argparse.ArgumentParser(description="Collect the fixed research period in UTC")
    parser.add_argument("--output-dir", type=Path, default=Path("data"))
    args = parser.parse_args()

    market = collect_market(midnight_utc(START), midnight_utc(END))
    warmup, *lending = collect_lending(START - timedelta(days=1), END)
    market_path = args.output_dir / "basis_hourly.csv"
    lending_path = args.output_dir / "aave_usdc_daily.csv"
    write_csv(market_path, market)
    write_csv(lending_path, lending)
    write_csv(args.output_dir / "aave_usdc_warmup.csv", [warmup])
    print(f"{len(market)} UTC hours saved to {market_path}")
    print(f"{len(lending)} UTC days saved to {lending_path}")


if __name__ == "__main__":
    main()
