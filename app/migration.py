"""One-time, restartable import of the original snapshots; originals are preserved."""

import asyncio
import json
import os
from pathlib import Path

from app.domain import Bookings, BookingState, Guest, GuestState, commit


def sync_directory(directory):
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def migration_marker(path, create):
    if create:
        with path.open("w") as stream:
            stream.write("Snapshot migration is not yet committed.\n")
            stream.flush()
            os.fsync(stream.fileno())
    else:
        path.unlink()
    sync_directory(path.parent)


async def open_repositories(directory: Path):
    old_paths = [directory / "bookings.json", directory / "guest.json"]
    new_paths = [directory / "bookings.jsonl", directory / "guest.jsonl"]
    old_present = await asyncio.to_thread(lambda: [p.exists() for p in old_paths])
    new_present = await asyncio.to_thread(lambda: [p.exists() for p in new_paths])
    marker = directory / ".migration-pending"
    migrating = await asyncio.to_thread(marker.exists)
    if migrating or (all(old_present) and not any(new_present)):
        if not all(old_present):
            raise RuntimeError("Incomplete snapshot pair; restore both files before migrating")

        def load_legacy():
            return (
                BookingState.model_validate(json.loads(old_paths[0].read_text())).model_dump(),
                GuestState.model_validate(json.loads(old_paths[1].read_text())).model_dump(),
            )

        sender_state, guest_state = await asyncio.to_thread(load_legacy)
        # Marker is fsynced before touching new-format files. No HTTP service starts until
        # this marker is durably removed. A crash can therefore safely redo this import.
        await asyncio.to_thread(migration_marker, marker, True)
        for path in new_paths:
            await asyncio.to_thread(path.unlink, missing_ok=True)
        sender, guest = Bookings(new_paths[0]), Guest(new_paths[1])
        try:
            await sender.open()
            await guest.open()
            records = list(sender_state["bookings"].values())
            for start in range(0, len(records), 128):
                await asyncio.gather(
                    *(
                        commit(sender.store, {"op": "create", "record": record})
                        for record in records[start : start + 128]
                    )
                )
            records = list(guest_state["inbox"].values())
            for start in range(0, len(records), 128):
                await asyncio.gather(
                    *(
                        commit(guest.store, {"op": "receive", "record": record})
                        for record in records[start : start + 128]
                    )
                )
            await guest.set_control({key: guest_state[key] for key in ("online", "dropNextAck")})
        finally:
            await sender.store.close()
            await guest.store.close()
        await asyncio.to_thread(migration_marker, marker, False)
    elif any(new_present) and not all(new_present):
        raise RuntimeError("Incomplete journal pair; restore both journals before starting")
    elif not any(new_present) and any(old_present) and not all(old_present):
        raise RuntimeError("Incomplete snapshot pair; restore both files before starting")

    sender, guest = Bookings(new_paths[0]), Guest(new_paths[1])
    try:
        await sender.open()
        await guest.open()
    except BaseException:
        await sender.store.close()
        await guest.store.close()
        raise
    return sender, guest
