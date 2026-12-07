import argparse
import csv
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
SPOT_API = f"https://api.geckoterminal.com/api/v2/networks/eth/pools/{POOL}/ohlcv/hour"
PERP_API = "https://api.hyperliquid.xyz/info"
HOUR = 3600


def request_json(url, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    request = Request(url, data=body, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def index_hours(rows, start, end, source):
    indexed = {}
    for hour, row in rows:
        if not start <= hour < end:
            continue
        if hour in indexed:
            raise ValueError(f"{source}: duplicate UTC hour {utc_text(hour)}")
        indexed[hour] = row
    missing = set(range(start, end, HOUR)) - indexed.keys()
    if missing:
        first = utc_text(min(missing))
        raise ValueError(f"{source}: {len(missing)} missing hours, first is {first}")
    return indexed


def utc_text(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


def collect_day(day):
    start = int(datetime.combine(day, time.min, tzinfo=timezone.utc).timestamp())
    end = start + int(timedelta(days=1).total_seconds())

    spot_params = urlencode({
        "aggregate": 1,
        "before_timestamp": end - 1,
        "limit": 24,
        "currency": "token",
        "token": WETH,
    })
    spot_response = request_json(f"{SPOT_API}?{spot_params}")
    meta = spot_response["meta"]
    if (meta["base"]["address"].lower(), meta["quote"]["address"].lower()) != (WETH, USDC):
        raise ValueError("Unexpected token order in the Uniswap pool response")
    candles = spot_response["data"]["attributes"]["ohlcv_list"]
    spot = index_hours(((row[0], row) for row in candles), start, end, "Uniswap")

    time_range = {"startTime": start * 1000, "endTime": end * 1000 - 1}
    perp_response = request_json(PERP_API, {
        "type": "candleSnapshot",
        "req": {"coin": "ETH", "interval": "1h", **time_range},
    })
    perp = index_hours(((row["t"] // 1000, row) for row in perp_response),
                       start, end, "Hyperliquid candles")
    funding_response = request_json(PERP_API, {
        "type": "fundingHistory",
        "coin": "ETH",
        **time_range,
    })
    funding = index_hours(((row["time"] // (HOUR * 1000) * HOUR, row)
                           for row in funding_response), start, end, "Hyperliquid funding")

    return [
        {
            "timestamp_utc": utc_text(hour),
            "spot_open_usdc_per_weth": spot[hour][1],
            "spot_close_usdc_per_weth": spot[hour][4],
            "perp_open": perp[hour]["o"],
            "perp_close": perp[hour]["c"],
            "funding_rate": funding[hour]["fundingRate"],
            "funding_timestamp_utc": utc_text(funding[hour]["time"] / 1000),
        }
        for hour in range(start, end, HOUR)
    ]


def main():
    parser = argparse.ArgumentParser(description="Collect one full UTC day for the basis study")
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--output", type=Path, default=Path("data/basis_day.csv"))
    args = parser.parse_args()

    rows = collect_day(args.day)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} UTC hours saved to {args.output}")


if __name__ == "__main__":
    main()
