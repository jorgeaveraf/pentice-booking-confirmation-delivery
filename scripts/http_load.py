#!/usr/bin/env python3
"""Bounded, reproducible HTTP load harness for the local booking demo."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

LOAD_RESERVATION_ID = "R-LOAD-BASE"
LOAD_GUEST = "load@example.test"
UNKNOWN_CODES = ("ZZ001", "ZZ002", "ZZ003", "ZZ004", "ZZ005")
SEED_WAIT_SECONDS = 10.0
SEED_POLL_SECONDS = 0.1
SAMPLE_SEED = 470707


def percentile(samples: list[float], fraction: float) -> float | None:
    if not samples:
        return None
    ordered = sorted(samples)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return round(ordered[index], 3)


def workload_for(index: int, valid_code: str) -> tuple[str, str, str]:
    """Return route label, method, path for a fixed 25/25/25/25 mix."""
    bucket = index % 4
    if bucket == 0:
        return "GET /health", "GET", "/health"
    if bucket == 1:
        return f"GET /{valid_code}", "GET", f"/{valid_code}"
    if bucket == 2:
        return "POST /bookings (idempotent)", "POST", "/bookings"
    unknown = UNKNOWN_CODES[(index // 4) % len(UNKNOWN_CODES)]
    if unknown == valid_code:
        unknown = "00000" if valid_code != "00000" else "00001"
    return "GET /{unknown} (expected 404)", "GET", f"/{unknown}"


async def get_confirmed_code(client: httpx.AsyncClient) -> str:
    """Wait briefly for ACK, then read the confirmation code from demo state."""
    deadline = time.monotonic() + SEED_WAIT_SECONDS
    while True:
        response = await client.get("/demo/state")
        response.raise_for_status()
        state = response.json()
        bookings = state.get("bookings", [])
        booking = next(
            (item for item in bookings if item.get("reservationId") == LOAD_RESERVATION_ID), None
        )
        if booking and booking.get("status") == "ACKED":
            break
        if time.monotonic() >= deadline:
            raise RuntimeError("Synthetic seed booking did not reach ACKED within 10 seconds")
        await asyncio.sleep(SEED_POLL_SECONDS)

    # The public demo state intentionally omits confirmationCode. Read it from the local
    # simulated guest inbox, whose envelope includes the same confirmation code.
    inbox = state.get("guest", {}).get("inbox", [])
    item = next(
        (entry for entry in inbox if entry.get("reservationId") == LOAD_RESERVATION_ID), None
    )
    if not item or not isinstance(item.get("confirmationCode"), str):
        raise RuntimeError("ACKED seed booking has no confirmation code in simulated guest inbox")
    return item["confirmationCode"]


async def seed_booking(client: httpx.AsyncClient) -> str:
    response = await client.post(
        "/bookings",
        json={"reservationId": LOAD_RESERVATION_ID, "guest": LOAD_GUEST},
    )
    if response.status_code not in (200, 201):
        raise RuntimeError(f"Could not seed synthetic booking: HTTP {response.status_code}")
    return await get_confirmed_code(client)


async def run_load(args: argparse.Namespace) -> dict[str, Any]:
    base_url = args.base_url.rstrip("/")
    timeout = httpx.Timeout(args.timeout)
    limits = httpx.Limits(
        max_connections=args.concurrency,
        max_keepalive_connections=args.concurrency,
    )
    async with httpx.AsyncClient(
        base_url=base_url,
        timeout=timeout,
        limits=limits,
        headers={"Accept": "application/json"},
        trust_env=False,
    ) as client:
        valid_code = await seed_booking(client)

        # Deterministic shuffle of operation order while preserving the exact route mix
        # for each complete four-request block.
        indexes = list(range(args.requests))
        random.Random(SAMPLE_SEED).shuffle(indexes)
        next_position = 0
        counter_lock = asyncio.Lock()
        latencies: list[float] = []
        by_route: Counter[str] = Counter()
        by_status: Counter[str] = Counter()
        expected_statuses: Counter[str] = Counter()
        unexpected_statuses: Counter[str] = Counter()
        transport_errors: Counter[str] = Counter()
        completed = 0
        last_progress_count = 0
        last_progress_time = started = time.monotonic()
        unissued = 0
        expired_deadline = False
        stop_at = started + args.deadline

        async def worker() -> None:
            nonlocal next_position, completed, unissued, expired_deadline
            nonlocal last_progress_count, last_progress_time

            def report_progress(now: float) -> None:
                nonlocal last_progress_count, last_progress_time
                if completed - last_progress_count >= 25_000 or now - last_progress_time >= 10:
                    interval = now - last_progress_time
                    message = {
                        "progress": True,
                        "completed": completed,
                        "target": args.requests,
                        "elapsed_seconds": round(now - started, 2),
                        "interval_throughput_per_second": round(
                            (completed - last_progress_count) / interval, 2
                        )
                        if interval
                        else 0,
                        "timeouts": transport_errors["timeout"],
                        "transport_errors": transport_errors["transport"],
                        "unexpected_statuses": sum(unexpected_statuses.values()),
                    }
                    print(json.dumps(message, separators=(",", ":")), flush=True)
                    last_progress_count = completed
                    last_progress_time = now

            while True:
                async with counter_lock:
                    if next_position >= args.requests:
                        return
                    if time.monotonic() >= stop_at:
                        unissued += args.requests - next_position
                        next_position = args.requests
                        expired_deadline = True
                        return
                    index = indexes[next_position]
                    next_position += 1

                route, method, path = workload_for(index, valid_code)
                request_started = time.monotonic()
                try:
                    if method == "POST":
                        response = await client.post(
                            path,
                            json={"reservationId": LOAD_RESERVATION_ID, "guest": LOAD_GUEST},
                        )
                    else:
                        response = await client.get(path)
                    elapsed_ms = (time.monotonic() - request_started) * 1000
                    latencies.append(elapsed_ms)
                    status = response.status_code
                    by_status[str(status)] += 1
                    by_route[route] += 1
                    expected = 404 if "expected 404" in route else (200, 201)
                    ok = status == expected if isinstance(expected, int) else status in expected
                    (expected_statuses if ok else unexpected_statuses)[str(status)] += 1
                    completed += 1
                except httpx.TimeoutException as exc:
                    latencies.append((time.monotonic() - request_started) * 1000)
                    transport_errors["timeout"] += 1
                    transport_errors[type(exc).__name__] += 1
                    by_route[route] += 1
                    completed += 1
                except httpx.TransportError as exc:
                    latencies.append((time.monotonic() - request_started) * 1000)
                    transport_errors["transport"] += 1
                    transport_errors[type(exc).__name__] += 1
                    by_route[route] += 1
                    completed += 1

                report_progress(time.monotonic())

        workers = [asyncio.create_task(worker()) for _ in range(args.concurrency)]
        await asyncio.gather(*workers)
        elapsed = time.monotonic() - started

    target_issued = args.requests - unissued
    result = {
        "base_url": base_url,
        "workload": {
            "description": "One stable synthetic booking; reads and idempotent POSTs only.",
            "synthetic_reservation_id": LOAD_RESERVATION_ID,
            "synthetic_guest": LOAD_GUEST,
            "valid_confirmation_code": valid_code,
            "distribution": {
                "GET /health": "25%",
                "GET /{valid_confirmation_code}": "25%",
                "POST /bookings (same idempotent booking)": "25%",
                "GET /{one of five fixed unknown codes}, expected 404": "25%",
            },
            "seed_wait_max_seconds": SEED_WAIT_SECONDS,
            "automatic_retries": False,
        },
        "configuration": {
            "requests_target": args.requests,
            "concurrency": args.concurrency,
            "timeout_seconds": args.timeout,
            "deadline_seconds": args.deadline,
        },
        "counts": {
            "attempted": target_issued,
            "completed": completed,
            "target": args.requests,
            "unissued": unissued,
            "by_route": dict(sorted(by_route.items())),
            "by_status": dict(sorted(by_status.items())),
            "expected_statuses": dict(sorted(expected_statuses.items())),
            "unexpected_statuses": dict(sorted(unexpected_statuses.items())),
            "transport_errors": dict(sorted(transport_errors.items())),
        },
        "timing": {
            "elapsed_seconds": round(elapsed, 3),
            "throughput_completed_per_second": round(completed / elapsed, 3) if elapsed else 0,
            "latency_ms": {
                "p50": percentile(latencies, 0.50),
                "p95": percentile(latencies, 0.95),
                "p99": percentile(latencies, 0.99),
                "max": round(max(latencies), 3) if latencies else None,
            },
        },
        "deadline": {
            "expired_before_target_issued": expired_deadline,
            "target_exhausted": completed + unissued == args.requests and unissued == 0,
        },
        "interpretation": "This measures HTTP handling and idempotent access to one booking; it does not measure growth in booking inserts or queue records.",
    }
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://booking:8000")
    parser.add_argument("--requests", type=int, default=200_000)
    parser.add_argument("--concurrency", type=int, default=32)
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--deadline", type=float, default=600.0)
    parser.add_argument("--output", type=Path, help="Optional path for the JSON result")
    args = parser.parse_args()
    if urlparse(args.base_url).hostname not in {"booking", "localhost", "127.0.0.1", "::1"}:
        parser.error("Load target must be the local isolated booking service")
    if args.requests <= 0:
        parser.error("--requests must be positive")
    if args.concurrency <= 0:
        parser.error("--concurrency must be positive")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.deadline <= 0:
        parser.error("--deadline must be positive")
    return args


async def async_main(args: argparse.Namespace) -> int:
    try:
        result = await run_load(args)
    except (httpx.HTTPError, RuntimeError) as exc:
        result = {
            "base_url": args.base_url,
            "setup_error": f"{type(exc).__name__}: {exc}",
            "configuration": {
                "requests_target": args.requests,
                "concurrency": args.concurrency,
                "timeout_seconds": args.timeout,
                "deadline_seconds": args.deadline,
            },
            "counts": {
                "attempted": 0,
                "completed": 0,
                "target": args.requests,
                "unissued": args.requests,
                "by_route": {},
                "by_status": {},
                "expected_statuses": {},
                "unexpected_statuses": {},
                "transport_errors": {},
            },
            "timing": {
                "elapsed_seconds": 0,
                "throughput_completed_per_second": 0,
                "latency_ms": {"p50": None, "p95": None, "p99": None, "max": None},
            },
            "deadline": {"expired_before_target_issued": False, "target_exhausted": False},
            "interpretation": "Load did not begin because setup failed.",
        }

    encoded = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
    print(encoded)
    counts = result["counts"]
    failed = bool(
        result.get("setup_error")
        or counts["unissued"]
        or counts["attempted"] != args.requests
        or counts["completed"] != args.requests
        or counts["unexpected_statuses"]
        or counts["transport_errors"]
    )
    return 1 if failed else 0


def main() -> int:
    return asyncio.run(async_main(parse_args()))


if __name__ == "__main__":
    sys.exit(main())
