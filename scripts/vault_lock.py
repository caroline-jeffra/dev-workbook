"""The one lock every vault-mutating script takes (`rename_note.py`, `delete_note.py`).

A rename and a delete both read every note, then change the vault; run in parallel, one would act
on links the other is about to change. The lock file lives in the temp dir, keyed by the vault's
path. It waits at most `WAIT` seconds (DEVWB_LOCK_WAIT overrides it), then raises `Busy`, so a
caller with a timeout of its own answers before that timeout does.
"""

from __future__ import annotations

import fcntl
import hashlib
import math
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

WAIT = 60.0


class Busy(Exception):
    """Another script held the lock for the whole wait."""


def wait_seconds() -> float:
    try:
        value = float(os.environ["DEVWB_LOCK_WAIT"])
    except (KeyError, ValueError):
        return WAIT
    return max(value, 0.0) if math.isfinite(value) else WAIT   # nan and inf would wait forever


@contextmanager
def locked(vault: Path, wait: float | None = None):
    key = hashlib.sha1(str(vault).encode()).hexdigest()[:12]
    # O_NOFOLLOW and no truncation: in a shared temp dir, a planted symlink must not turn
    # opening the lock into clobbering whatever it points at.
    fd = os.open(Path(tempfile.gettempdir()) / f"dev-workbook-rename-{key}.lock",
                 os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    deadline = time.monotonic() + (wait_seconds() if wait is None else wait)
    with os.fdopen(fd, "w") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:     # EWOULDBLOCK/EAGAIN: held elsewhere; any other OSError propagates
                if time.monotonic() >= deadline:
                    raise Busy("vault busy, retry") from None
                time.sleep(0.05)
        yield
