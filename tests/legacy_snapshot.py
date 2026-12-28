"""Historical full-snapshot baseline, retained for comparison tests only.

The running application uses app.journal.AppendJournal.
"""

import asyncio
import copy
import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path


class JsonStore:
    def __init__(self, path: Path, initial: dict, validate: Callable):
        self.path = path
        self.initial = initial
        self.validate = validate
        self.lock = asyncio.Lock()
        self.state = None
        self.failure = None

    async def open(self):
        async with self.lock:
            self.state = await asyncio.to_thread(self._load)

    def _load(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            return self.validate(json.loads(self.path.read_text()))
        state = self.validate(copy.deepcopy(self.initial))
        self._write(state)
        return state

    def _write(self, state):
        # The previous snapshot survives errors before replace; failed writes are never published
        # to readers. fsync both file and containing directory on this supported POSIX runtime.
        fd, temporary = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(state, stream, ensure_ascii=True, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    async def read(self):
        async with self.lock:
            self.check_health()
            return copy.deepcopy(self.state)

    def check_health(self):
        if self.failure:
            raise OSError(
                "Snapshot write failed; restart after restoring storage"
            ) from self.failure

    async def change(self, operation):
        async with self.lock:
            self.check_health()
            candidate = copy.deepcopy(self.state)
            result = operation(candidate)
            candidate = self.validate(candidate)
            if candidate != self.state:
                writing = asyncio.create_task(asyncio.to_thread(self._write, candidate))
                cancelled = False
                try:
                    await asyncio.shield(writing)
                except asyncio.CancelledError:
                    # Cancellation cannot release the lock while a disk thread still writes.
                    cancelled = True
                    try:
                        await writing
                    except OSError as error:
                        self.failure = error
                        raise
                except OSError as error:
                    # A failure after replace has an uncertain commit outcome. Fail closed,
                    # rather than serving stale memory and risking identity/code reuse.
                    self.failure = error
                    raise
                self.state = candidate
                if cancelled:
                    raise asyncio.CancelledError
            return copy.deepcopy(result)
