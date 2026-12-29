#!/usr/bin/env python3
"""Measure distinct booking creation and durable delivery on an isolated local service."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

GUEST = "scale@example.test"
TOTAL_KEYS = ("bookings", "pending", "acked", "inbox")


def percentile(samples: list[float], fraction: float) -> float | None:
    if not samples:
        return None
    ordered = sorted(samples)
    index = max(0, math.ceil(fraction * len(ordered)) - 1)
    return round(ordered[index], 3)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://booking:8000")
    parser.add_argument("--count", type=int, default=200_000)
    parser.add_argument("--concurrency", type=int, default=64)
    parser.add_argument("--deadline", type=float, default=1200)
    parser.add_argument("--drain-deadline", type=float, default=1200)
    parser.add_argument("--offline-first", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    parsed = urlparse(args.base_url)
    if parsed.scheme != "http" or parsed.hostname not in {
        "booking",
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        parser.error("Target must be the local isolated booking service over HTTP")
    if (
        parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        parser.error("--base-url must contain only the local service origin")
    if (
        args.count < 1
        or args.count > 1_000_000
        or args.concurrency < 1
        or args.deadline <= 0
        or args.drain_deadline <= 0
    ):
        parser.error("count must be 1..1,000,000 and concurrency and deadlines must be positive")
    return args


def totals_from_state(state: dict) -> dict[str, int]:
    totals = state.get("totals")
    if not isinstance(totals, dict) or any(type(totals.get(key)) is not int for key in TOTAL_KEYS):
        raise RuntimeError("/demo/state did not return valid bounded totals")
    return {key: totals[key] for key in TOTAL_KEYS}


def load_average() -> list[float] | None:
    try:
        return [round(value, 3) for value in os.getloadavg()]
    except (AttributeError, OSError):
        return None


async def run(args: argparse.Namespace) -> dict[str, Any]:
    start = time.monotonic()
    counters = {
        "posts_attempted": 0,
        "accepted_201": 0,
        "unexpected_200": 0,
        "other_http_status": {},
        "timeouts_unknown": 0,
        "transport_errors": {},
        "raw_transport_error_samples": [],
        "reconciled_existing": 0,
        "reconciled_created201": 0,
        "reconciled_replayed200": 0,
        "unreconciled": 0,
        "reconciliation_samples": [],
        "protocol_violations": [],
        "protocol_violation_count": 0,
        "monitor_gets": 0,
        "verification_gets": 0,
        "lookup_gets": 0,
        "recovery_gets": 0,
        "recovery_health_gets": 0,
        "recovery_post_attempts": 0,
        "guest_control_patches": 0,
        "offline_verification_gets": 0,
    }
    latencies: list[float] = []
    snapshots: list[dict[str, Any]] = []
    peak_load = [0.0, 0.0, 0.0]
    latest_totals = {key: 0 for key in TOTAL_KEYS}
    next_index = 0
    progress_at = start + 5
    progress_lock = asyncio.Lock()
    issue_stop = start + args.deadline
    drain_error: str | None = None
    offline_proof: dict[str, Any] | None = None
    limits = httpx.Limits(
        max_connections=args.concurrency + 2,
        max_keepalive_connections=args.concurrency + 2,
        keepalive_expiry=2.0,
    )
    timeout = httpx.Timeout(connect=5, read=30, write=30, pool=30)

    def record_violation(message: str) -> None:
        counters["protocol_violation_count"] += 1
        if len(counters["protocol_violations"]) < 20:
            counters["protocol_violations"].append(message)

    async def reconcile_unknown(
        client: httpx.AsyncClient,
        reservation_id: str,
        payload: dict[str, str],
        raw_error: dict[str, str],
    ) -> None:
        """Resolve one ambiguous POST by identity; at most one exact-payload replay."""
        outcome = "unreconciled"
        try:
            response = await client.get(
                "/demo/state",
                params={"reservationId": reservation_id, "limit": 1, "offset": 0},
                timeout=10,
            )
            counters["recovery_gets"] += 1
            response.raise_for_status()
            state = response.json()
            records = state.get("bookings") if isinstance(state, dict) else None
            if not isinstance(records, list):
                raise RuntimeError("targeted state response omitted bookings list")
            if any(not isinstance(record, dict) for record in records):
                raise RuntimeError("targeted state response contains invalid booking records")
            matching = [
                record for record in records if record.get("reservationId") == reservation_id
            ]
            if matching:
                record = matching[0]
                if len(matching) != 1 or record.get("guest") != payload["guest"]:
                    raise RuntimeError("reservation identity exists with unexpected payload")
                if record.get("status") not in {"PENDING", "ACKED"}:
                    raise RuntimeError("targeted booking has an unexpected status")
                counters["reconciled_existing"] += 1
                outcome = "existing"
            else:
                health = await client.get("/health", timeout=10)
                counters["recovery_health_gets"] += 1
                if health.status_code != 200:
                    raise RuntimeError(f"health check returned HTTP {health.status_code}")
                counters["recovery_post_attempts"] += 1
                replay = await client.post("/bookings", json=payload, timeout=30)
                if replay.status_code in (200, 201):
                    body = replay.json()
                    if not isinstance(body, dict) or body.get("reservationId") != reservation_id:
                        raise RuntimeError("same-payload replay returned mismatched identity")
                    if "confirmationCode" in body or "location" in replay.headers:
                        record_violation(f"{reservation_id}: recovery response contract violation")
                    if replay.status_code == 201:
                        counters["reconciled_created201"] += 1
                        outcome = "created201"
                    else:
                        counters["reconciled_replayed200"] += 1
                        outcome = "replayed200"
                else:
                    raise RuntimeError(f"same-payload replay returned HTTP {replay.status_code}")
        except (httpx.HTTPError, ValueError, RuntimeError) as error:
            counters["unreconciled"] += 1
            outcome = f"unreconciled:{type(error).__name__}"
        sample = {"reservationId": reservation_id, "raw_error": raw_error, "result": outcome}
        if len(counters["reconciliation_samples"]) < 20:
            counters["reconciliation_samples"].append(sample)
            print(json.dumps({"reconciliation": sample}, separators=(",", ":")), flush=True)

    async def set_guest_online(client: httpx.AsyncClient, online: bool) -> bool:
        response = await client.patch("/demo/guest", json={"online": online}, timeout=10)
        counters["guest_control_patches"] += 1
        response.raise_for_status()
        body = response.json()
        return isinstance(body, dict) and body.get("online") is online

    async def verify_offline_gate(client: httpx.AsyncClient) -> dict[str, Any]:
        records_checked = 0
        attempts_total = 0
        code_leaks = 0
        scan_error: str | None = None
        initial_totals: dict[str, int] = {key: -1 for key in TOTAL_KEYS}
        paused = False
        parked_count = -1
        offset = 0
        while True:
            response = await client.get(
                "/demo/state", params={"limit": 1000, "offset": offset}, timeout=30
            )
            response.raise_for_status()
            state = response.json()
            counters["offline_verification_gets"] += 1
            page = state.get("bookings")
            if not isinstance(page, list):
                scan_error = "bookings page is not a list"
                break
            if offset == 0:
                initial_totals = totals_from_state(state)
                delivery = state.get("delivery", {})
                paused = delivery.get("paused") is True if isinstance(delivery, dict) else False
                parked_count = delivery.get("parked", -1) if isinstance(delivery, dict) else -1
            for record in page:
                if not isinstance(record, dict):
                    scan_error = "booking page contains invalid record"
                    continue
                records_checked += 1
                attempts = record.get("attempts")
                if type(attempts) is not int:
                    scan_error = "booking record omitted integer attempts"
                else:
                    attempts_total += attempts
                if "confirmationCode" in record:
                    code_leaks += 1
                if record.get("status") != "PENDING":
                    scan_error = "booking was not pending while guest was offline"
            offset += len(page)
            next_offset = state.get("pagination", {}).get("nextOffset")
            if next_offset is None or not page:
                break
            offset = next_offset

        await asyncio.sleep(2)
        hold_response = await client.get(
            "/demo/state", params={"limit": 1, "offset": 0}, timeout=10
        )
        hold_response.raise_for_status()
        hold_state = hold_response.json()
        counters["offline_verification_gets"] += 1
        hold_totals = totals_from_state(hold_state)
        hold_page = hold_state.get("bookings", [])
        hold_sample_attempts = [
            record.get("attempts") for record in hold_page if isinstance(record, dict)
        ]
        hold_delivery = hold_state.get("delivery", {})
        paused_after_hold = (
            hold_delivery.get("paused") is True if isinstance(hold_delivery, dict) else False
        )
        parked_after_hold = (
            hold_delivery.get("parked", -1) if isinstance(hold_delivery, dict) else -1
        )
        proof_checks = (
            records_checked == args.count
            and attempts_total == 0
            and initial_totals["bookings"] == args.count
            and initial_totals["pending"] == args.count
            and initial_totals["acked"] == 0
            and initial_totals["inbox"] == 0
            and paused
            and parked_count == args.count
            and code_leaks == 0
            and hold_totals["bookings"] == args.count
            and hold_totals["pending"] == args.count
            and hold_totals["acked"] == 0
            and hold_totals["inbox"] == 0
            and paused_after_hold
            and parked_after_hold == args.count
            and all(value == 0 for value in hold_sample_attempts)
            and scan_error is None
        )
        return {
            "records_checked": records_checked,
            "attempts_total": attempts_total,
            "hold_seconds": 2,
            "parked_count": parked_count,
            "paused": paused_after_hold,
            "passed": proof_checks,
            "parked_count_after_hold": parked_after_hold,
            "initial_totals": initial_totals,
            "hold_totals": hold_totals,
            "hold_sample_attempts": hold_sample_attempts,
            "code_leaks": code_leaks,
            "scan_error": scan_error,
        }

    async with httpx.AsyncClient(
        base_url=args.base_url.rstrip("/"),
        timeout=timeout,
        limits=limits,
        headers={"Accept": "application/json"},
        trust_env=False,
    ) as client:
        preflight = await client.get("/demo/state", params={"limit": 1, "offset": 0}, timeout=10)
        preflight.raise_for_status()
        latest_totals = totals_from_state(preflight.json())
        counters["monitor_gets"] += 1
        if any(latest_totals.values()):
            raise RuntimeError(f"Target is not fresh; refusing to mix workloads: {latest_totals}")
        offline_first = getattr(args, "offline_first", False)
        if offline_first and not await set_guest_online(client, False):
            raise RuntimeError("Guest offline control did not confirm committed offline state")
        initial_load = load_average()
        if initial_load:
            peak_load[:] = initial_load

        async def sample_progress(now: float) -> None:
            nonlocal progress_at, latest_totals
            if now < progress_at:
                return
            async with progress_lock:
                now = time.monotonic()
                if now < progress_at:
                    return
                try:
                    response = await client.get(
                        "/demo/state", params={"limit": 1, "offset": 0}, timeout=10
                    )
                    response.raise_for_status()
                    latest_totals = totals_from_state(response.json())
                    counters["monitor_gets"] += 1
                except (httpx.HTTPError, RuntimeError) as error:
                    counters.setdefault("monitor_errors", []).append(
                        f"{type(error).__name__}: {error}"
                    )
                average = load_average()
                if average:
                    peak_load[:] = [max(old, new) for old, new in zip(peak_load, average)]
                snapshot = {
                    "elapsed_seconds": round(now - start, 2),
                    "posts_attempted": counters["posts_attempted"],
                    "accepted_201": counters["accepted_201"],
                    "raw_post_errors": counters["timeouts_unknown"]
                    + sum(counters["transport_errors"].values())
                    + sum(counters["other_http_status"].values())
                    + counters["unexpected_200"]
                    + counters["protocol_violation_count"],
                    "unreconciled": counters["unreconciled"],
                    "totals": latest_totals,
                    "load_average": average,
                }
                snapshots.append(snapshot)
                print(json.dumps({"progress": True, **snapshot}, separators=(",", ":")), flush=True)
                progress_at = now + 5

        async def post_worker() -> None:
            nonlocal next_index
            while True:
                if time.monotonic() >= issue_stop:
                    return
                if next_index >= args.count:
                    return
                index = next_index
                next_index += 1
                reservation_id = f"SCALE-{index:06d}"
                payload = {"reservationId": reservation_id, "guest": GUEST}
                counters["posts_attempted"] += 1
                request_start = time.monotonic()
                try:
                    response = await client.post(
                        "/bookings",
                        json=payload,
                        timeout=30,
                    )
                    latencies.append((time.monotonic() - request_start) * 1000)
                    if response.status_code == 201:
                        counters["accepted_201"] += 1
                    elif response.status_code == 200:
                        counters["unexpected_200"] += 1
                    else:
                        key = str(response.status_code)
                        counts = counters["other_http_status"]
                        counts[key] = counts.get(key, 0) + 1
                    try:
                        body = response.json()
                    except (ValueError, json.JSONDecodeError):
                        body = None
                    if response.status_code in (200, 201):
                        if (
                            not isinstance(body, dict)
                            or body.get("reservationId") != reservation_id
                        ):
                            record_violation(f"{reservation_id}: invalid response body")
                        elif "confirmationCode" in body:
                            record_violation(f"{reservation_id}: leaked confirmationCode")
                        if "location" in response.headers:
                            record_violation(f"{reservation_id}: unexpected Location header")
                except httpx.TimeoutException as error:
                    latencies.append((time.monotonic() - request_start) * 1000)
                    counters["timeouts_unknown"] += 1
                    raw_error = {
                        "exception_type": type(error).__name__,
                        "message": str(error)[:300],
                    }
                    if len(counters["raw_transport_error_samples"]) < 20:
                        sample = {"reservationId": reservation_id, **raw_error}
                        counters["raw_transport_error_samples"].append(sample)
                        print(
                            json.dumps({"ambiguous_post_error": sample}, separators=(",", ":")),
                            flush=True,
                        )
                    await reconcile_unknown(
                        client,
                        reservation_id,
                        payload,
                        raw_error,
                    )
                except httpx.TransportError as error:
                    latencies.append((time.monotonic() - request_start) * 1000)
                    name = type(error).__name__
                    counts = counters["transport_errors"]
                    counts[name] = counts.get(name, 0) + 1
                    raw_error = {"exception_type": name, "message": str(error)[:300]}
                    if len(counters["raw_transport_error_samples"]) < 20:
                        sample = {"reservationId": reservation_id, **raw_error}
                        counters["raw_transport_error_samples"].append(sample)
                        print(
                            json.dumps({"ambiguous_post_error": sample}, separators=(",", ":")),
                            flush=True,
                        )
                    await reconcile_unknown(
                        client,
                        reservation_id,
                        payload,
                        raw_error,
                    )
                await sample_progress(time.monotonic())

        workers = [
            asyncio.create_task(post_worker(), name=f"scaled-load-post-{index}")
            for index in range(args.concurrency)
        ]
        try:
            await asyncio.gather(*workers)
        except BaseException:
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise

        issue_finished = time.monotonic()
        if offline_first:
            try:
                offline_proof = await verify_offline_gate(client)
            except Exception as error:
                offline_proof = {
                    "records_checked": 0,
                    "attempts_total": None,
                    "hold_seconds": 2,
                    "parked_count": None,
                    "paused": False,
                    "passed": False,
                    "error": f"{type(error).__name__}: {error}",
                }
            try:
                if not await set_guest_online(client, True):
                    offline_proof["passed"] = False
                    offline_proof["resume_error"] = "Guest online control was not confirmed"
            except Exception as error:
                offline_proof["passed"] = False
                offline_proof["resume_error"] = f"{type(error).__name__}: {error}"

        drain_started = time.monotonic()
        drain_stop = drain_started + args.drain_deadline
        drained = False
        while time.monotonic() < drain_stop:
            try:
                response = await client.get(
                    "/demo/state", params={"limit": 1, "offset": 0}, timeout=10
                )
                response.raise_for_status()
                latest_totals = totals_from_state(response.json())
                counters["monitor_gets"] += 1
            except (httpx.HTTPError, RuntimeError) as error:
                drain_error = f"{type(error).__name__}: {error}"
                break
            average = load_average()
            if average:
                peak_load[:] = [max(old, new) for old, new in zip(peak_load, average)]
            snapshots.append(
                {
                    "elapsed_seconds": round(time.monotonic() - start, 2),
                    "phase": "drain",
                    "totals": latest_totals,
                    "load_average": average,
                }
            )
            if (
                latest_totals["bookings"] == args.count
                and latest_totals["acked"] == args.count
                and latest_totals["pending"] == 0
                and latest_totals["inbox"] == args.count
            ):
                drained = True
                break
            await asyncio.sleep(2)

        inbox_count = 0
        delivery_ids: set[str] = set()
        confirmation_codes: set[str] = set()
        reservation_numbers: set[int] = set()
        sample_lookups: list[dict[str, str]] = []
        verify_error: str | None = None
        if drained:
            offset = 0
            while True:
                try:
                    response = await client.get(
                        "/demo/state", params={"limit": 1000, "offset": offset}, timeout=30
                    )
                    response.raise_for_status()
                    state = response.json()
                except (httpx.HTTPError, ValueError) as error:
                    verify_error = f"inbox page {offset}: {type(error).__name__}: {error}"
                    break
                page = state.get("guest", {}).get("inbox")
                if not isinstance(page, list):
                    verify_error = "paged inbox response is not a list"
                    break
                counters["verification_gets"] += 1
                if not page:
                    break
                inbox_count += len(page)
                for item in page:
                    delivery = item.get("deliveryId")
                    code = item.get("confirmationCode")
                    reservation = item.get("reservationId")
                    match = re.fullmatch(r"SCALE-(\d{6})", reservation or "")
                    if not isinstance(delivery, str) or not isinstance(code, str) or not match:
                        verify_error = (
                            "inbox item has invalid delivery, code or reservation identity"
                        )
                        continue
                    delivery_ids.add(delivery)
                    confirmation_codes.add(code)
                    reservation_numbers.add(int(match.group(1)))
                    if len(sample_lookups) < 5:
                        sample_lookups.append({"code": code, "reservationId": reservation})
                offset += len(page)
                if offset >= latest_totals["inbox"]:
                    break

            if inbox_count != args.count or len(delivery_ids) != args.count:
                verify_error = verify_error or "inbox count or delivery ID uniqueness mismatch"
            if len(confirmation_codes) != args.count or len(reservation_numbers) != args.count:
                verify_error = (
                    verify_error or "confirmation code or reservation ID uniqueness mismatch"
                )
            if reservation_numbers and (
                min(reservation_numbers) != 0 or max(reservation_numbers) != args.count - 1
            ):
                verify_error = (
                    verify_error or "reservation ID range does not match requested workload"
                )
            for sample in sample_lookups:
                try:
                    lookup = await client.get(f"/{sample['code']}", timeout=10)
                    counters["lookup_gets"] += 1
                    matches = (
                        lookup.status_code == 200
                        and lookup.json().get("reservationId") == sample["reservationId"]
                    )
                except (httpx.HTTPError, ValueError):
                    matches = False
                if not matches:
                    verify_error = verify_error or f"lookup mismatch for {sample['reservationId']}"

    finished = time.monotonic()
    elapsed = finished - start
    issue_elapsed = max(issue_finished - start, 0.001)
    reconciled = (
        counters["reconciled_existing"]
        + counters["reconciled_created201"]
        + counters["reconciled_replayed200"]
    )
    logical_accepted = counters["accepted_201"] + reconciled
    raw_wire_errors = counters["timeouts_unknown"] + sum(counters["transport_errors"].values())
    reservation_ids_exact = (
        len(reservation_numbers) == args.count
        and min(reservation_numbers, default=-1) == 0
        and max(reservation_numbers, default=-1) == args.count - 1
        if drained
        else False
    )
    result = {
        "target": args.base_url.rstrip("/"),
        "workload": {
            "count": args.count,
            "concurrency": args.concurrency,
            "offline_first": getattr(args, "offline_first", False),
            "guest": GUEST,
            "reservation_id_pattern": "SCALE-{index:06d}",
            "retry_policy": "No general retries; at most one identical replay after targeted absence and HTTP 200 health",
            "identity_reconciliation": "targeted state lookup; at most one identical POST after confirmed absence and healthy service",
            "fresh_target_required": True,
            "delivery": "real HTTP loopback to durable simulated guest",
        },
        "posts": {
            **counters,
            "not_issued_before_deadline": args.count - counters["posts_attempted"],
            "raw_ambiguous_post_errors": raw_wire_errors,
            "logical_accepted": logical_accepted,
            "unknowns_reconciled": reconciled,
        },
        "timing": {
            "elapsed_seconds": round(elapsed, 3),
            "issue_elapsed_seconds": round(issue_elapsed, 3),
            "post_throughput_per_second": round(counters["posts_attempted"] / issue_elapsed, 3),
            "latency_ms": {
                "p50": percentile(latencies, 0.50),
                "p95": percentile(latencies, 0.95),
                "p99": percentile(latencies, 0.99),
                "max": round(max(latencies), 3) if latencies else None,
            },
        },
        "delivery": {
            "drained": drained,
            "drain_elapsed_seconds": round(finished - drain_started, 3),
            "drain_error": drain_error,
            "final_totals": latest_totals,
            "inbox_records_scanned": inbox_count,
            "unique_delivery_ids": len(delivery_ids),
            "unique_confirmation_codes": len(confirmation_codes),
            "unique_reservation_ids": len(reservation_numbers),
            "reservation_ids_exact_range": reservation_ids_exact,
            "sample_lookup_checks": len(sample_lookups),
            "verification_error": verify_error,
        },
        "resources": {
            "peak_load_average_1m_5m_15m": peak_load if load_average() is not None else None,
            "load_samples": snapshots,
        },
        "request_counts": {
            "post_attempts": counters["posts_attempted"],
            "monitor_gets": counters["monitor_gets"],
            "verification_gets": counters["verification_gets"],
            "lookup_gets": counters["lookup_gets"],
            "recovery_gets": counters["recovery_gets"],
            "recovery_health_gets": counters["recovery_health_gets"],
            "recovery_post_attempts": counters["recovery_post_attempts"],
            "guest_control_patches": counters["guest_control_patches"],
            "offline_verification_gets": counters["offline_verification_gets"],
        },
        "offline_proof": offline_proof,
        "interpretation": (
            "Raw transport failures were recovered through verified reservation identity; "
            "they remain reported as wire errors and do not imply zero wire errors."
            if raw_wire_errors and counters["unreconciled"] == 0
            else "Raw wire errors and reconciliation outcomes are reported separately."
        ),
    }
    return result


def main() -> int:
    args = parse_args()
    try:
        result = asyncio.run(run(args))
    except Exception as error:
        result = {
            "target": args.base_url,
            "setup_or_run_error": f"{type(error).__name__}: {error}",
            "configuration": vars(args) | {"output": str(args.output) if args.output else None},
        }
    encoded = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
    print(encoded, flush=True)
    delivery = result.get("delivery", {})
    posts = result.get("posts", {})
    return int(
        bool(
            result.get("setup_or_run_error")
            or posts.get("not_issued_before_deadline", 0)
            or posts.get("logical_accepted") != args.count
            or posts.get("unexpected_200")
            or posts.get("other_http_status")
            or posts.get("unreconciled")
            or posts.get("protocol_violations")
            or posts.get("monitor_errors")
            or (
                getattr(args, "offline_first", False)
                and not result.get("offline_proof", {}).get("passed", False)
            )
            or delivery.get("drain_error")
            or not delivery.get("drained")
            or delivery.get("final_totals", {}).get("pending") != 0
            or delivery.get("inbox_records_scanned") != args.count
            or delivery.get("unique_delivery_ids") != args.count
            or delivery.get("unique_confirmation_codes") != args.count
            or delivery.get("unique_reservation_ids") != args.count
            or not delivery.get("reservation_ids_exact_range")
            or delivery.get("verification_error")
        )
    )


if __name__ == "__main__":
    sys.exit(main())
