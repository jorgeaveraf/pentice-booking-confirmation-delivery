import asyncio
import json
import threading
import zlib

import pytest

from app.journal import AppendJournal, _payload


def read_entries(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


@pytest.mark.asyncio
async def test_replay_and_monotonic_sequences(tmp_path):
    path = tmp_path / "events.jsonl"
    applied = []
    journal = AppendJournal(path, applied.append, batch_delay=0)
    await journal.open()
    await journal.append({"kind": "one"})
    await journal.append({"kind": "two"})
    await journal.close()
    assert [entry["sequence"] for entry in read_entries(path)] == [1, 2]
    assert [entry["crc32"] for entry in read_entries(path)] == [
        f"{zlib.crc32(_payload(index, entry['event'])):08x}"
        for index, entry in enumerate(read_entries(path), 1)
    ]

    replayed = []
    reopened = AppendJournal(path, replayed.append, batch_delay=0)
    await reopened.open()
    await reopened.append({"kind": "three"})
    await reopened.close()
    assert [event["kind"] for event in replayed] == ["one", "two", "three"]
    assert [entry["sequence"] for entry in read_entries(path)] == [1, 2, 3]


@pytest.mark.asyncio
async def test_batches_share_one_durable_write(tmp_path, monkeypatch):
    journal = AppendJournal(
        tmp_path / "events", lambda _event: None, batch_size=8, batch_delay=0.02
    )
    await journal.open()
    calls = []
    original = journal._append_batch

    def count(entries):
        calls.append(len(entries))
        original(entries)

    monkeypatch.setattr(journal, "_append_batch", count)
    await asyncio.gather(*(journal.append({"n": n}) for n in range(6)))
    await journal.close()
    assert calls == [6]


@pytest.mark.asyncio
async def test_append_waits_for_fsync_before_apply_or_return(tmp_path, monkeypatch):
    started, release = threading.Event(), threading.Event()
    applied = []
    journal = AppendJournal(tmp_path / "events", applied.append, batch_delay=0)
    await journal.open()
    original = journal._append_batch

    def controlled(entries):
        started.set()
        assert release.wait(2)
        original(entries)

    monkeypatch.setattr(journal, "_append_batch", controlled)
    writing = asyncio.create_task(journal.append({"durable": True}))
    assert await asyncio.to_thread(started.wait, 2)
    await asyncio.sleep(0)
    assert not writing.done()
    assert applied == []
    release.set()
    await writing
    assert applied == [{"durable": True}]
    await journal.close()


@pytest.mark.asyncio
async def test_concurrent_appends_preserve_admission_order(tmp_path):
    applied = []
    journal = AppendJournal(tmp_path / "events", applied.append, batch_size=32, batch_delay=0.01)
    await journal.open()
    tasks = [asyncio.create_task(journal.append({"n": n})) for n in range(30)]
    await asyncio.gather(*tasks)
    await journal.close()
    entries = read_entries(tmp_path / "events")
    assert [entry["sequence"] for entry in entries] == list(range(1, 31))
    assert [event["n"] for event in applied] == [entry["event"]["n"] for entry in entries]


@pytest.mark.asyncio
async def test_cancelled_caller_does_not_cancel_accepted_commit(tmp_path, monkeypatch):
    started, release = threading.Event(), threading.Event()
    applied = []
    path = tmp_path / "events"
    journal = AppendJournal(path, applied.append, batch_delay=0)
    await journal.open()
    original = journal._append_batch

    def controlled(entries):
        started.set()
        assert release.wait(2)
        original(entries)

    monkeypatch.setattr(journal, "_append_batch", controlled)
    caller = asyncio.create_task(journal.append({"n": 1}))
    assert await asyncio.to_thread(started.wait, 2)
    caller.cancel()
    with pytest.raises(asyncio.CancelledError):
        await caller
    release.set()
    await journal.close()
    assert applied == [{"n": 1}]
    assert [entry["event"] for entry in read_entries(path)] == [{"n": 1}]


@pytest.mark.asyncio
async def test_final_partial_line_is_truncated_and_fsynced_for_recovery(tmp_path):
    path = tmp_path / "events"
    path.write_bytes(b'{"crc32":"bad","event":{"n":1},"sequence":1}\n{"partial":')
    applied = []
    journal = AppendJournal(path, applied.append, batch_delay=0)
    # A complete but invalid line fails closed; it is never treated as a partial tail.
    with pytest.raises(OSError):
        await journal.open()

    path.write_bytes(b'{"crc32":"bad","event":{"n":1},"sequence":1}\n')
    valid_event = {"n": 1}
    payload = _payload(1, valid_event)
    envelope = {"sequence": 1, "event": valid_event, "crc32": f"{zlib.crc32(payload):08x}"}
    path.write_text(json.dumps(envelope, separators=(",", ":")) + "\n" + '{"unfinished":')
    applied.clear()
    journal = AppendJournal(path, applied.append, batch_delay=0)
    await journal.open()
    assert applied == [valid_event]
    assert path.read_bytes().endswith(b"\n")
    await journal.append({"n": 2})
    await journal.close()
    assert [entry["sequence"] for entry in read_entries(path)] == [1, 2]


@pytest.mark.asyncio
@pytest.mark.parametrize("corruption", ["json", "checksum", "sequence"])
async def test_invalid_complete_entry_fails_startup(tmp_path, corruption):
    path = tmp_path / "events"
    event = {"n": 1}
    checksum = f"{zlib.crc32(_payload(1, event)):08x}"
    sequence = 1
    if corruption == "checksum":
        checksum = "00000000"
    elif corruption == "sequence":
        sequence = 2
    envelope = {"sequence": sequence, "event": event, "crc32": checksum}
    path.write_text("not-json\n" if corruption == "json" else json.dumps(envelope) + "\n")
    journal = AppendJournal(path, lambda _event: None)
    with pytest.raises(OSError):
        await journal.open()


@pytest.mark.asyncio
@pytest.mark.parametrize("after_write", [False, True])
async def test_write_failure_poisoning_refuses_future_writes_and_reads(
    tmp_path, monkeypatch, after_write
):
    applied = []
    journal = AppendJournal(tmp_path / "events", applied.append, batch_delay=0)
    await journal.open()
    original = journal._append_batch

    def fail(entries):
        if after_write:
            original(entries)
        raise OSError("injected disk failure")

    monkeypatch.setattr(journal, "_append_batch", fail)
    with pytest.raises(OSError):
        await journal.append({"n": 1})
    assert applied == []
    with pytest.raises(OSError):
        journal.check_health()
    with pytest.raises(OSError):
        await journal.append({"n": 2})
    await journal.close()


@pytest.mark.asyncio
async def test_close_drains_all_accepted_events(tmp_path):
    applied = []
    journal = AppendJournal(tmp_path / "events", applied.append, batch_size=64, batch_delay=0.01)
    await journal.open()
    writes = [asyncio.create_task(journal.append({"n": n})) for n in range(20)]
    await asyncio.sleep(0)
    closing = asyncio.create_task(journal.close())
    await asyncio.gather(*writes, closing)
    assert [event["n"] for event in applied] == list(range(20))
    assert len(read_entries(tmp_path / "events")) == 20


async def test_apply_failure_after_durable_write_fails_closed(tmp_path):
    def reject(event):
        raise ValueError("injected state invariant failure")

    journal = AppendJournal(tmp_path / "events", reject, batch_delay=0)
    await journal.open()
    with pytest.raises(OSError, match="apply failed"):
        await journal.append({"committed": True})
    assert len(read_entries(tmp_path / "events")) == 1
    with pytest.raises(OSError):
        journal.check_health()
    await journal.close()
