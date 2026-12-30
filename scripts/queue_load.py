"""Bounded backlog characterization using the real file store and Dispatcher.

Fixtures are seeded directly, NOT claimed as bookings ingested through HTTP.
A small processing sample characterizes snapshot cost; draining all native queue
entries measures the queue container only, NOT delivery of all confirmations.
"""

import argparse
import asyncio
import gc
import json
import os
import resource
import tempfile
import time
from pathlib import Path

import httpx

from app.dispatcher import Dispatcher
from app.domain import Bookings, now


def base36(number):
    alphabet = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    chars = []
    for _ in range(5):
        number, digit = divmod(number, 36)
        chars.append(alphabet[digit])
    return "".join(reversed(chars))


def rss_mib():
    # This script's supported benchmark target is the Linux container.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


async def characterize(count, samples, directory):
    path = directory / f"queue-{count}.jsonl"
    created = now()
    due = time.time() + 3600
    repo = Bookings(path)
    await repo.open()
    fixture_start = time.perf_counter()
    for begin in range(0, count, 256):
        events = [
            {
                "op": "create",
                "record": {
                    "reservationId": f"R-{i:06d}",
                    "guest": "queue@example.test",
                    "confirmationCode": base36(i),
                    "deliveryId": f"D-{i:06d}",
                    "status": "PENDING",
                    "attempts": 0,
                    "createdAt": created,
                    "acknowledgedAt": None,
                    "nextAttemptAt": due,
                    "lastError": None,
                },
            }
            for i in range(begin, min(count, begin + 256))
        ]
        await asyncio.gather(*(repo.store.append(event) for event in events))
    await repo.store.close()
    fixture_seconds = time.perf_counter() - fixture_start
    del repo, events
    gc.collect()
    repo = Bookings(path)
    started = time.perf_counter()
    await repo.open()
    reload_seconds = time.perf_counter() - started
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(503, json={"detail": "offline simulator"})
        ),
        base_url="http://guest",
    ) as offline:
        dispatcher = Dispatcher(repo, offline)
        started = time.perf_counter()
        await dispatcher.start()
        recovery_seconds = time.perf_counter() - started
        recovered = dispatcher.queue.qsize()
        await dispatcher.close()
        assert recovered == count
        sample_ids = []
        for _ in range(min(count, samples)):
            identity = dispatcher.queue.get_nowait()[1]
            dispatcher.queue.task_done()
            dispatcher.queued.discard(identity)
            sample_ids.append(identity)
        elapsed = []
        for identity in sample_ids:
            started = time.perf_counter()
            await dispatcher.deliver_once(identity)
            elapsed.append(time.perf_counter() - started)
            print(
                json.dumps(
                    {
                        "progress": "queue sample",
                        "backlog": count,
                        "processed_samples": len(elapsed),
                        "seconds": elapsed[-1],
                    }
                ),
                flush=True,
            )
        assert dispatcher.queue.qsize() == count, "Pending retry disappeared"

        # Confirm that a real ACK transition still commits within the large inventory.
        def acknowledged(request):
            envelope = json.loads(request.content)
            return httpx.Response(
                200,
                json={
                    "deliveryId": envelope["deliveryId"],
                    "reservationId": envelope["reservationId"],
                    "acknowledged": True,
                },
            )

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(acknowledged), base_url="http://guest"
        ) as online:
            dispatcher.client = online
            started = time.perf_counter()
            await dispatcher.deliver_once(sample_ids[0])
            ack_seconds = time.perf_counter() - started

        pending = len(repo.pending)
        acked = len(repo.records) - pending
        assert len(repo.records) == count and pending == count - 1 and acked == 1
        started = time.perf_counter()
        ids = set()
        previous_due = float("-inf")
        while not dispatcher.queue.empty():
            scheduled, identity = dispatcher.queue.get_nowait()
            assert scheduled >= previous_due
            previous_due = scheduled
            ids.add(identity)
        drain_seconds = time.perf_counter() - started
        assert len(ids) == count, "Duplicate or missing queue identities"
        await repo.store.close()
        return {
            "backlog_records": count,
            "journal_bytes": path.stat().st_size,
            "fixture_seed_seconds": fixture_seconds,
            "file_reload_seconds": reload_seconds,
            "queue_recovery_seconds": recovery_seconds,
            "recovered_queue_entries": recovered,
            "sampled_offline_deliveries": len(elapsed),
            "sample_seconds": elapsed,
            "sample_processing_per_second": len(elapsed) / sum(elapsed),
            "ack_commit_seconds": ack_seconds,
            "native_queue_drain_seconds": drain_seconds,
            "unique_queue_entries_drained": len(ids),
            "persisted_records_after_sample": count,
            "pending_after_sample": pending,
            "acknowledged_after_sample": acked,
            "process_peak_rss_mib": rss_mib(),
            "scope": "Journal-seeded backlog; indexed repository and durable transitions; native queue drain is not bulk delivery",
        }


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--counts", type=int, nargs="+", default=[1000, 10000, 200000])
    parser.add_argument("--samples", type=int, default=3)
    options = parser.parse_args()
    if any(n < 1 or n > 500000 for n in options.counts) or not 1 <= options.samples <= 10:
        parser.error("Use1..500000 records and1..10 processing samples")
    results = []
    root = Path(os.getenv("DATA_DIR", "/app/data"))
    with tempfile.TemporaryDirectory(prefix="queue-load-", dir=root) as temporary:
        for count in options.counts:
            result = await characterize(count, options.samples, Path(temporary))
            results.append(result)
            print(json.dumps({"result": result}), flush=True)
            gc.collect()
    print(json.dumps({"benchmark": "queue", "results": results}), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
