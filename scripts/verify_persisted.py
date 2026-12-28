"""HTTP-only independent verification after a forced restart."""

import argparse
import json
import time
from urllib.parse import urlparse

import httpx

parser = argparse.ArgumentParser()
parser.add_argument("--base-url", default="http://booking:8000")
parser.add_argument("--count", type=int, default=200000)
args = parser.parse_args()
if (
    urlparse(args.base_url).hostname not in {"booking", "localhost", "127.0.0.1", "::1"}
    or args.count < 1
):
    parser.error("Use an owned local service and a positive count")
started = time.monotonic()
with httpx.Client(base_url=args.base_url, timeout=30, trust_env=False) as client:
    state = client.get("/demo/state", params={"limit": 1})
    state.raise_for_status()
    totals = state.json()["totals"]
    assert totals == {
        "bookings": args.count,
        "pending": 0,
        "acked": args.count,
        "inbox": args.count,
    }, totals
    deliveries, reservations, codes = set(), set(), set()
    samples = []
    for offset in range(0, args.count, 1000):
        response = client.get("/demo/state", params={"limit": 1000, "offset": offset})
        response.raise_for_status()
        for item in response.json()["guest"]["inbox"]:
            deliveries.add(item["deliveryId"])
            reservations.add(item["reservationId"])
            codes.add(item["confirmationCode"])
            if len(samples) < 5:
                samples.append((item["confirmationCode"], item["reservationId"]))
    assert len(deliveries) == len(reservations) == len(codes) == args.count
    for code, reservation in samples:
        response = client.get("/" + code)
        response.raise_for_status()
        assert response.json()["reservationId"] == reservation
print(
    json.dumps(
        {
            "result": "PASS",
            "totals_after_restart": totals,
            "unique_delivery_ids": len(deliveries),
            "unique_reservation_ids": len(reservations),
            "unique_confirmation_codes": len(codes),
            "lookup_checks": len(samples),
            "verification_seconds": round(time.monotonic() - started, 3),
        }
    )
)
