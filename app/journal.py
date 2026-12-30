"""Append-only, checksummed event journal with durable batched writes."""

import asyncio
import copy
import json
import os
import zlib
from collections.abc import Callable
from pathlib import Path

_STOP = object()
_MAX_PENDING = 8192


def _payload(sequence: int, event: dict) -> bytes:
    return json.dumps(
        {"sequence": sequence, "event": event},
        ensure_ascii=True,
        separators=(",", ":"),
        sort_keys=True,
        allow_nan=False,
    ).encode("utf-8")


class AppendJournal:
    """Persist opaque event dictionaries before applying them to in-memory state."""

    def __init__(
        self,
        path: Path,
        apply: Callable[[dict], None],
        batch_size: int = 256,
        batch_delay: float = 0.002,
    ):
        if batch_size < 1 or batch_delay < 0:
            raise ValueError("batch_size must be positive and batch_delay nonnegative")
        self.path = Path(path)
        self.apply = apply
        self.batch_size = batch_size
        self.batch_delay = batch_delay
        self._queue: asyncio.Queue = asyncio.Queue()
        self._slots = asyncio.Semaphore(_MAX_PENDING)
        self._admission_lock = asyncio.Lock()
        self._writer: asyncio.Task | None = None
        self._close_task: asyncio.Task | None = None
        self._opened = False
        self._closing = False
        self._closed = False
        self._failure: BaseException | None = None
        self._next_sequence = 1

    async def open(self) -> None:
        if self._opened:
            raise RuntimeError("journal already opened")
        self._next_sequence = await asyncio.to_thread(self._replay)
        self._opened = True
        self._writer = asyncio.create_task(self._write_loop(), name="append-journal-writer")

    def _replay(self) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        expected = 1
        with self.path.open("r+b") as stream:
            while True:
                start = stream.tell()
                line = stream.readline()
                if not line:
                    break
                if not line.endswith(b"\n"):
                    stream.seek(start)
                    stream.truncate()
                    stream.flush()
                    os.fsync(stream.fileno())
                    break
                try:
                    envelope = json.loads(line)
                    if set(envelope) != {"sequence", "event", "crc32"}:
                        raise ValueError("unexpected journal fields")
                    sequence = envelope["sequence"]
                    event = envelope["event"]
                    checksum = envelope["crc32"]
                    if (
                        type(sequence) is not int
                        or sequence != expected
                        or not isinstance(event, dict)
                    ):
                        raise ValueError("invalid journal sequence or event")
                    if (
                        not isinstance(checksum, str)
                        or checksum != f"{zlib.crc32(_payload(sequence, event)):08x}"
                    ):
                        raise ValueError("journal checksum mismatch")
                except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError) as error:
                    raise OSError(f"Invalid complete journal entry at byte {start}") from error
                self.apply(event)
                expected += 1
        return expected

    def _append_batch(self, entries: list[tuple[int, dict]]) -> None:
        """Blocking durability primitive; kept separate for deterministic failure tests."""
        with self.path.open("ab") as stream:
            for sequence, event in entries:
                payload = _payload(sequence, event)
                checksum = f"{zlib.crc32(payload):08x}"
                envelope = json.loads(payload)
                envelope["crc32"] = checksum
                stream.write(
                    json.dumps(
                        envelope, ensure_ascii=True, separators=(",", ":"), sort_keys=True
                    ).encode("utf-8")
                    + b"\n"
                )
            stream.flush()
            os.fsync(stream.fileno())

    def check_health(self) -> None:
        if self._failure is not None:
            raise OSError(
                "Journal write failed; restart after restoring storage"
            ) from self._failure
        if not self._opened or self._closed:
            raise OSError("Journal is not open")

    async def append(self, event: dict) -> None:
        if not isinstance(event, dict):
            raise TypeError("journal events must be dictionaries")
        snapshot = copy.deepcopy(event)
        async with self._admission_lock:
            self.check_health()
            if self._closing:
                raise OSError("Journal is closing")
        # Capacity acquisition is cancellable and happens before admission. Once a queue
        # item is accepted, shielding keeps caller cancellation from cancelling its commit.
        await self._slots.acquire()
        try:
            async with self._admission_lock:
                self.check_health()
                if self._closing:
                    raise OSError("Journal is closing")
                sequence = self._next_sequence
                _payload(sequence, snapshot)  # fail serialization before accepting the event
                future = asyncio.get_running_loop().create_future()
                future.add_done_callback(
                    lambda done: done.exception() if not done.cancelled() else None
                )
                self._queue.put_nowait((sequence, snapshot, future))
                self._next_sequence += 1
        except BaseException:
            self._slots.release()
            raise
        await asyncio.shield(future)

    async def close(self) -> None:
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._close_impl(), name="append-journal-close")
        await asyncio.shield(self._close_task)

    async def _close_impl(self) -> None:
        if not self._opened:
            self._closed = True
            return
        async with self._admission_lock:
            self._closing = True
        await self._queue.put(_STOP)
        if self._writer is not None:
            await self._writer
        self._closed = True

    async def _write_loop(self) -> None:
        while True:
            first = await self._queue.get()
            if first is _STOP:
                return
            batch = [first]
            stopping = False
            deadline = asyncio.get_running_loop().time() + self.batch_delay
            while len(batch) < self.batch_size and self.batch_delay:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    break
                try:
                    item = await asyncio.wait_for(self._queue.get(), remaining)
                except TimeoutError:
                    break
                if item is _STOP:
                    stopping = True
                    break
                batch.append(item)
            entries = [(sequence, event) for sequence, event, _future in batch]
            try:
                await asyncio.to_thread(self._append_batch, entries)
            except BaseException as error:
                self._failure = error
                for _sequence, _event, future in batch:
                    if not future.done():
                        future.set_exception(OSError("Journal commit failed"))
                    self._slots.release()
                self._fail_queued(error)
                return
            for index, (_sequence, event, future) in enumerate(batch):
                try:
                    self.apply(event)
                except BaseException as error:
                    self._failure = error
                    for _pending_sequence, _pending_event, pending_future in batch[index:]:
                        if not pending_future.done():
                            pending_future.set_exception(
                                OSError("Journal apply failed after durable commit")
                            )
                        self._slots.release()
                    self._fail_queued(error)
                    return
                if not future.done():
                    future.set_result(None)
                self._slots.release()
            if stopping:
                return

    def _fail_queued(self, error: BaseException) -> None:
        while True:
            try:
                item = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            if item is _STOP:
                continue
            _sequence, _event, future = item
            if not future.done():
                future.set_exception(OSError("Journal commit failed"))
            self._slots.release()
