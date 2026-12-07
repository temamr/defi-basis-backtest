import argparse
import csv
import json
from datetime import date, datetime, time, timedelta, timezone
from math import isfinite
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


POOL = "0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
USDC = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
SPOT_API = f"https://api.geckoterminal.com/api/v2/networks/eth/pools/{POOL}/ohlcv/hour"
PERP_API = "https://api.hyperliquid.xyz/info"
HOUR = 3600
DAY = 24 * HOUR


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
        if hour % HOUR:
            raise ValueError(f"{source}: timestamp is outside the hourly grid: {utc_text(hour)}")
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


def midnight_utc(day):
    return int(datetime.combine(day, time.min, tzinfo=timezone.utc).timestamp())


def collect_spot(start, end):
    candles = []
    cursor = end - 1
    while cursor >= start:
        params = urlencode({
            "aggregate": 1,
            "before_timestamp": cursor,
            "limit": min(1000, (cursor - start) // HOUR + 1),
            "currency": "token",
            "token": WETH,
        })
        response = request_json(f"{SPOT_API}?{params}")
        meta = response["meta"]
        if (meta["base"]["address"].lower(), meta["quote"]["address"].lower()) != (WETH, USDC):
            raise ValueError("Unexpected token order in the Uniswap pool response")
        page = response["data"]["attributes"]["ohlcv_list"]
        if not page:
            break
        earliest = min(row[0] for row in page)
        if earliest > cursor:
            raise ValueError("Uniswap pagination did not advance")
        candles.extend(page)
        cursor = earliest - 1
    return candles


def collect_funding(start, end):
    rows = []
    batch = 15 * DAY
    for lower in range(start, end, batch):
        upper = min(lower + batch, end)
        rows.extend(request_json(PERP_API, {
            "type": "fundingHistory",
            "coin": "ETH",
            "startTime": lower * 1000,
            "endTime": upper * 1000 - 1,
        }))
    return rows


def collect_market(start, end):
    if start >= end or start % HOUR or end % HOUR:
        raise ValueError("Expected a non-empty window bounded by UTC hours")
    candles = collect_spot(start, end)
    spot = index_hours(((row[0], row) for row in candles), start, end, "Uniswap")

    time_range = {"startTime": start * 1000, "endTime": end * 1000 - 1}
    perp_response = request_json(PERP_API, {
        "type": "candleSnapshot",
        "req": {"coin": "ETH", "interval": "1h", **time_range},
    })
    perp = index_hours(((row["t"] // 1000, row) for row in perp_response),
                       start, end, "Hyperliquid candles")
    funding_response = collect_funding(start, end)
    funding = index_hours(((row["time"] // (HOUR * 1000) * HOUR, row)
                           for row in funding_response), start, end, "Hyperliquid funding")

    rows = [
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
    price_columns = ("spot_open_usdc_per_weth", "spot_close_usdc_per_weth", "perp_open", "perp_close")
    for row in rows:
        prices = (float(row[column]) for column in price_columns)
        if not all(isfinite(price) and price > 0 for price in prices):
            raise ValueError(f"Invalid price at {row['timestamp_utc']}")
        if not isfinite(float(row["funding_rate"])):
            raise ValueError(f"Invalid funding rate at {row['timestamp_utc']}")
    return rows


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description="Collect one full UTC day for the basis study")
    parser.add_argument("day", type=date.fromisoformat)
    parser.add_argument("--output", type=Path, default=Path("data/basis_day.csv"))
    args = parser.parse_args()

    start = midnight_utc(args.day)
    end = midnight_utc(args.day + timedelta(days=1))
    rows = collect_market(start, end)
    write_csv(args.output, rows)
    print(f"{len(rows)} UTC hours saved to {args.output}")


if __name__ == "__main__":
    main()
