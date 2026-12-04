#!/usr/bin/env python3
"""The one lock every vault writer takes: the CLI scripts, the app's tools and the hooks.

    from vault_lock import Busy, locked
    with locked(vault, wait=10, who="rename"):
        ...

    vault_lock.py run VAULT [--wait N] [--who NAME] -- CMD...    # for shell hooks

`run` exits with the command's status, 75 when the lock stayed busy and 74 when it could not be
taken for another reason. A `--wait` that is not a finite, non-negative number is the default wait.

One exclusive `flock` per vault, on `~/.local/state/dev-workbook/locks/vault-<st_dev>-<st_ino>.lock`.
The name comes from `HOME` and the vault folder's device and inode only (no TMPDIR, no
XDG_STATE_HOME, no git call, no path string), so every process of one user agrees on the file for
one vault however its path is spelled: through a symlink, or as a case variant on a case-insensitive
volume. The file is opened O_NOFOLLOW, mode 0600, and never deleted.

Waits, per writer (a `wait` of None means `wait_seconds()`: DEVWB_LOCK_WAIT, else 60 s; when
DEVWB_LOCK_WAIT is set it also caps every other wait below):

    rename_note, delete_note, qualify_links, workspace_closeout   DEVWB_LOCK_WAIT or 60 s
    the app's tools (not the syncs)                                30 s
    maintain (skips with a warning)                                20 s
    spool apply (session start: 3 s, capped by the hook; end)      3 s / 10 s
    the commit phase of vault-push.sh (end / start leftovers)      10 s / 3 s
    the fast-forward of vault-pull.sh (session start, skips)       3 s, capped by the hook

Lock order: the session-end lock, then this one. Nothing takes the session-end lock while holding
this one.

There is no stale rule: a holder that dies releases the lock (the OS drops the flock), a live holder
keeps it, and the busy message names it (pid, `who`, start time) so the user can act. The holder
writes that record into the lock file after it takes the lock and clears it before it lets go.

Reentrant in one thread: a nested `locked()` on the same vault returns at once; another thread waits
on the flock. Across processes by inheritance, not by claim: a holder that starts a child which
takes the lock passes the open descriptor (`pass_fds`) and DEVWB_VAULT_LOCK_HELD=<fd>, both built by
`child_args`. The child skips the wait only when that descriptor is open and is the vault's lock
file. A process that has the variable but not the descriptor waits as normal; the variable is never
set in a holder's own environment.

The descriptor is for the holder's direct child only. A child that starts long-lived processes (git
and what it spawns, ssh) closes it first, as `vault-push.sh` does at the start of both its phases and `vault-pull.sh merge` does,
so nothing detached keeps the flock after the holder lets go.
"""

from __future__ import annotations

import argparse
import errno
import fcntl
import json
import math
import os
import stat
import subprocess
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path

WAIT = 60.0
HELD_ENV = "DEVWB_VAULT_LOCK_HELD"
WHO_MAX = 60
EXIT_BUSY = 75
EXIT_UNLOCKED = 74      # the lock could not be taken for a reason other than busy; the shell caller
#                         also treats any other status it does not know (126, 127, 1, 2) as "no lock"

_flock = fcntl.flock             # a seam for tests: a flock error that is not 'busy' must propagate
_local = threading.local()      # this thread's holds: {(dev, ino): Held}


class Busy(Exception):
    """Another process held the lock for the whole wait."""


class Held:
    """A lock this thread holds, or one its process inherited."""

    def __init__(self, fd: int, key: tuple[int, int]):
        self.fd = fd
        self.key = key
        self.depth = 1

    def child_args(self, env: dict | None = None) -> tuple[dict, tuple[int, ...]]:
        """`env` and `pass_fds` for a child that may take this lock: it skips the wait."""
        out = dict(os.environ if env is None else env)
        out[HELD_ENV] = str(self.fd)
        return out, (self.fd,)


def wait_seconds() -> float:
    try:
        value = float(os.environ["DEVWB_LOCK_WAIT"])
    except (KeyError, ValueError):
        return WAIT
    return max(value, 0.0) if math.isfinite(value) else WAIT   # nan and inf would wait forever


def effective_wait(wait: float | None) -> float:
    """Seconds to wait: `wait`, or `wait_seconds()` for None. DEVWB_LOCK_WAIT, when set, caps every
    wait (the writers' own defaults are only ceilings), so a tester or a user can shorten them all."""
    if wait is None:
        return wait_seconds()
    if not math.isfinite(wait) or wait < 0:      # nan and inf would wait forever; a negative is the default too
        return wait_seconds()
    return min(wait, wait_seconds()) if "DEVWB_LOCK_WAIT" in os.environ else wait


def parse_wait(text: object, default: float | None) -> float | None:
    """A wait from a command line or the environment: a finite, non-negative number of seconds,
    else `default` (nan, inf, a negative number or junk never means 'wait forever')."""
    try:
        value = float(text)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) and value >= 0 else default


def lock_path(vault: Path) -> tuple[Path, tuple[int, int]]:
    st = os.stat(vault)
    try:
        home = Path.home()
    except (RuntimeError, KeyError) as exc:     # no HOME and no passwd entry: callers handle OSError
        raise OSError(errno.ENOENT, f"cannot determine the home directory: {exc}") from exc
    if not home.is_absolute():
        raise OSError(errno.ENOENT, f"the home directory is not absolute: {home}")
    return (home / ".local" / "state" / "dev-workbook" / "locks"
            / f"vault-{st.st_dev}-{st.st_ino}.lock"), (st.st_dev, st.st_ino)


def clean_who(who: str) -> str:
    """One line of at most WHO_MAX characters: control characters removed."""
    text = "".join(ch for ch in str(who) if unicodedata.category(ch)[0] != "C")
    return " ".join(text.split())[:WHO_MAX]


def _open(path: Path) -> int:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    return os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)


def _inherited(fd_state: os.stat_result) -> int | None:
    """The descriptor this process inherited for the lock file `fd_state` describes, if any."""
    try:
        fd = int(os.environ.get(HELD_ENV, ""))
        st = os.fstat(fd)
    except (ValueError, OSError):
        return None
    same = stat.S_ISREG(st.st_mode) and (st.st_dev, st.st_ino) == (fd_state.st_dev, fd_state.st_ino)
    return fd if same else None


def _alive(pid: object) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:                  # EPERM: it exists, it is someone else's
        return True
    return True


def describe_holder(path: Path) -> str:
    """The busy message: names the holder only when its pid is alive."""
    holder = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            holder = json.loads(os.read(fd, 1024).decode("utf-8", "replace"))
        finally:
            os.close(fd)
    except (OSError, ValueError):
        pass
    if isinstance(holder, dict) and _alive(holder.get("pid")):
        who = clean_who(holder.get("who", "")) if isinstance(holder.get("who", ""), str) else ""
        try:
            since = f" since {time.strftime('%H:%M', time.localtime(float(holder['start'])))}"
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            since = ""
        return f"vault busy: held by pid {holder['pid']}{f' ({who})' if who else ''}{since}; retry"
    return "vault busy: held by another process; retry"


@contextmanager
def locked(vault: Path, wait: float | None = None, *, who: str = ""):
    """Hold the vault's lock for the block; yields a `Held`. Raises `Busy` after `wait` seconds."""
    path, key = lock_path(vault)
    mine = getattr(_local, "held", None)
    if mine is None:
        mine = _local.held = {}
    if key in mine:                              # nested, same thread
        held = mine[key]
        held.depth += 1
        try:
            yield held
        finally:
            held.depth -= 1
        return
    inherited = None
    try:                                         # before opening our own: its number must not be mistaken for it
        inherited = _inherited(os.stat(path))
    except OSError:
        pass
    if inherited is not None:                    # the holder is our parent: its flock covers us
        held = mine[key] = Held(inherited, key)
        try:
            yield held
        finally:
            del mine[key]
        return
    fd = _open(path)
    try:
        deadline = time.monotonic() + effective_wait(wait)
        while True:
            try:
                _flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:              # held elsewhere; any other OSError propagates
                if time.monotonic() >= deadline:
                    raise Busy(describe_holder(path)) from None
                time.sleep(0.05)
        record = json.dumps({"pid": os.getpid(), "start": time.time(), "who": clean_who(who)},
                            ensure_ascii=True).encode() + b"\n"
        try:
            os.ftruncate(fd, 0)
            os.pwrite(fd, record, 0)
        except OSError:
            pass                                 # the record only improves the busy message
        held = mine[key] = Held(fd, key)
        try:
            yield held
        finally:
            del mine[key]
            try:
                os.ftruncate(fd, 0)
            except OSError:
                pass
    finally:
        if fd >= 0:
            os.close(fd)                         # closing drops the flock


def child_args(vault: Path, env: dict | None = None) -> tuple[dict, tuple[int, ...]]:
    """`env` and `pass_fds` for a child started while this process holds, or inherited, the
    vault's lock; plain `env` and no fds when it holds neither. Every spawn site under the lock
    uses this."""
    out = dict(os.environ if env is None else env)
    out.pop(HELD_ENV, None)
    try:
        path, key = lock_path(vault)
    except OSError:
        return out, ()
    held = getattr(_local, "held", {}).get(key)
    if held is None:
        try:
            fd = int(os.environ.get(HELD_ENV, ""))
            st = os.fstat(fd)
            if stat.S_ISREG(st.st_mode) and path.exists() and (st.st_dev, st.st_ino) == _stat_key(path):
                held = Held(fd, key)
        except (ValueError, OSError):
            held = None
    return held.child_args(out) if held is not None else (out, ())


def _stat_key(path: Path) -> tuple[int, int]:
    st = os.stat(path)
    return st.st_dev, st.st_ino


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run a command while holding the vault lock.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="vault_lock.py run VAULT [--wait N] [--who NAME] -- CMD...")
    run.add_argument("vault")
    run.add_argument("--wait", type=lambda t: parse_wait(t, None), default=None)
    run.add_argument("--who", default="")
    argv = sys.argv[1:] if argv is None else list(argv)
    split = argv.index("--") if "--" in argv else len(argv)     # argparse would swallow the command's own flags
    a = ap.parse_args(argv[:split])
    command = argv[split + 1:]
    if not command:
        print("vault_lock: no command to run", file=sys.stderr)
        return 2
    vault = Path(a.vault)
    if not vault.is_dir():
        print(f"vault_lock: vault not found: {vault}", file=sys.stderr)
        return 2
    try:
        with locked(vault, a.wait, who=a.who) as held:
            env, fds = held.child_args()
            try:
                rc = subprocess.run(command, env=env, pass_fds=fds).returncode
                return 128 - rc if rc < 0 else rc    # a signal death reads as the shell's 128+N
            except OSError as exc:
                print(f"vault_lock: cannot run {command[0]}: {exc}", file=sys.stderr)
                return 127
    except Busy as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_BUSY
    except Exception as exc:                    # noqa: BLE001 - never look like the command's own 0 or 1
        print(f"vault_lock: cannot take the vault lock: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_UNLOCKED


if __name__ == "__main__":
    sys.exit(main())
