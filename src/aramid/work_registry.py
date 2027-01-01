"""work_registry -- which aramid commands are running, for messages only.

One file in the machine store, two lines for each run. It says who stands in
the way of an update; the operating-system lock decides whether anybody does,
and nothing may rest on this file alone. Anyone who can write the store can
write it, so a line is checked field by field when it is read, and no trouble
with it ever stops a command.

Standard library and aramid's light modules only, for the reason given in
`install`: this is loaded wherever the install lock is.
"""
from __future__ import annotations

import contextlib
import csv
import json
import math
import os
import re
import secrets
import stat
import subprocess
import sys
import time
from pathlib import Path

from aramid import handover, storefile, toolpath

FILE = "work.jsonl"
KEEP_S = 1800               # how long a run that ended is still told about
MAX_RUN_S = 86_400          # an unfinished one older than this is not believed
MAX_AHEAD_S = 300           # nor a time further in the future than this
MAX_BYTES = 262_144         # a larger file is cut down
MAX_TEXT = 200
MAX_NAMED = 5               # the holders `describe` names

_now = time.time
_WIN = sys.platform == "win32"
_MODES = ("shared", "exclusive")
_WORKER = re.compile(r"[A-Za-z0-9-]{1,64}")
_LISTING_TIMEOUT_S = 10


def _path() -> Path:
    return storefile.store_dir() / FILE


def _size() -> int:
    """The size of the registry, 0 when there is none. OSError when something
    else is in its place, so that it is not opened at all. `storefile` opens
    without waiting, for what is put there after this look."""
    try:
        found = os.stat(_path())
    except FileNotFoundError:
        return 0
    if not stat.S_ISREG(found.st_mode):
        raise OSError(f"{_path()} is not a regular file")
    return found.st_size


def _tail(size: int) -> bytes:
    """The whole lines among the last ``2 * MAX_BYTES`` bytes of a registry of
    `size` bytes. Every command reads it, so what it costs has a limit."""
    length = min(size, 2 * MAX_BYTES)
    if not length:
        return b""
    with open(_path(), "rb", opener=storefile.regular_only) as f:
        f.seek(size - length)
        data = f.read(length)
    # Cut in front, the first line is only the end of one.
    return data if length == size else data.partition(b"\n")[2]


def _append(line: dict) -> None:
    _size()                                     # raises when it must not be opened
    storefile.append_line(_path(), line)


def _is_worker(value: object) -> bool:
    return isinstance(value, str) and _WORKER.fullmatch(value) is not None


def _time(value: object) -> float | None:
    if type(value) not in (int, float):         # a bool is an int
        return None
    try:
        number = float(value)
    except OverflowError:                       # an integer of 400 digits
        return None
    return number if math.isfinite(number) else None


def _shown(text: str) -> str:
    # Cut before as well: escaping never shortens a text, and a planted one
    # may be megabytes long.
    return handover.printable_line(text[:MAX_TEXT])[:MAX_TEXT]


def _entry(line: dict) -> dict | None:
    """The entry a start line begins, or None when any field is not what
    `running` writes."""
    pid, cmd, lock, mode = (line.get(k) for k in ("pid", "cmd", "lock", "mode"))
    # False is what neither may be, so that a missing field is a wrong one.
    repo, worker = line.get("repo", False), line.get("worker", False)
    started = _time(line.get("at"))
    if not (type(pid) is int and 0 < pid < 2**31        # a larger one makes os.kill raise
            and isinstance(cmd, str) and isinstance(lock, str) and mode in _MODES
            and (repo is None or isinstance(repo, str))
            and (worker is None or _is_worker(worker)) and started is not None):
        return None
    return {"pid": pid, "cmd": _shown(cmd), "repo": None if repo is None else _shown(repo),
            "worker": worker, "lock": lock, "mode": mode, "started": started, "finished": None}


def _needed(data: bytes, now: float) -> dict[str, tuple[dict, list[bytes]]]:
    """By id: each entry still worth telling about, with the lines it came from."""
    found: dict[str, tuple[dict, list[bytes]]] = {}
    for raw in data.split(b"\n"):
        if not raw.startswith(b"{"):
            continue
        try:
            line = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        run_id = line.get("id")
        if not isinstance(run_id, str) or not run_id:
            continue
        if line.get("kind") == "start":
            entry = _entry(line)
            if entry is not None:
                found[run_id] = (entry, [raw])
        elif line.get("kind") == "end" and run_id in found:
            finished = _time(line.get("at"))
            if finished is not None:
                entry, lines = found[run_id]
                entry["finished"] = finished
                lines[1:] = [raw]

    # One run at a time can hold a lock exclusively, so whoever did before the
    # last one has let go. One that was killed stays unfinished, and its process
    # id may be another program's by now.
    updaters = {entry["lock"]: entry for entry, _ in found.values() if entry["mode"] == "exclusive"}

    def wanted(entry: dict) -> bool:
        started, finished = entry["started"], entry["finished"]
        if finished is None and entry["mode"] == "exclusive" and entry is not updaters[entry["lock"]]:
            return False
        last, keep = (started, MAX_RUN_S) if finished is None else (finished, KEEP_S)
        return max(started, last) - now <= MAX_AHEAD_S and now - last <= keep
    return {run_id: pair for run_id, pair in found.items() if wanted(pair[0])}


def _prune(now: float) -> None:
    """Rewrite a file that has grown large with only the lines still needed."""
    path, size = _path(), _size()
    if size <= MAX_BYTES:
        return
    kept = b"".join(raw + b"\n" for _, lines in _needed(_tail(size), now).values() for raw in lines)
    if len(kept) >= size:
        return
    # Made anew, and written through the descriptor that made it: a file or a link
    # that is already there is never written to. The mode is `append_line`'s.
    tmp = path.with_name(f"{FILE}.{secrets.token_hex(8)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(kept)
        # Another command may have appended since the read; the next one to
        # start cuts the file down instead. A line appended between this look
        # and the move is still lost.
        if _size() == size:
            os.replace(tmp, path)               # on Windows refused while another process has it open
    finally:
        tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def running(command: str, repo: Path | None, *, lock: Path | None, mode: str = "shared"):
    """List `command` as running for the block. With no `lock` it is not
    listed. Never raises of its own and never stops the block."""
    if lock is None:
        yield
        return
    run_id = secrets.token_hex(8)
    with contextlib.suppress(Exception):
        _prune(_now())
    with contextlib.suppress(Exception):
        worker = os.environ.get("CLAUDE_CODE_SESSION_ID")
        _append({
            "kind": "start", "id": run_id, "pid": os.getpid(), "cmd": command,
            "repo": None if repo is None else str(repo), "worker": worker if _is_worker(worker) else None,
            "lock": str(lock), "mode": mode, "at": _now()})
    try:
        yield
    finally:
        with contextlib.suppress(Exception):
            _append({"kind": "end", "id": run_id, "at": _now()})


def entries(now: float) -> list[dict]:
    """The runs still worth telling about, oldest first; empty when the file
    cannot be read. Never raises."""
    try:
        return [entry for entry, _ in _needed(_tail(_size()), now).values()]
    except Exception:  # noqa: BLE001 -- information only (module docstring)
        return []


def _alive(pids: list[int]) -> set[int]:
    """Those of `pids` not known to be gone. Naming a process that has gone
    costs one wrong line; calling a live one gone hides what is in the way."""
    if not pids:
        return set()
    if not _WIN:
        alive = set(pids)
        for pid in pids:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                alive.discard(pid)
            except OSError:         # PermissionError: it is somebody else's
                continue
        return alive
    try:
        # S603 justification: fixed argv, started by its absolute path. One
        # listing for all of them, not `drain._pid_alive`'s one per process.
        # errors="replace": it answers in the console code page, and the
        # process ids are ASCII in every one of them.
        out = subprocess.run(  # noqa: S603
            toolpath.launchable(["tasklist", "/FO", "CSV", "/NH"]),
            capture_output=True, text=True, errors="replace", timeout=_LISTING_TIMEOUT_S)
        listed = {row[1] for row in csv.reader(out.stdout.splitlines())
                  if len(row) > 1 and row[1].isdigit()}
    except (OSError, subprocess.SubprocessError, csv.Error):
        return set(pids)
    # tasklist is a process itself, so one that lists none has not answered.
    if out.returncode != 0 or not listed:
        return set(pids)
    return {pid for pid in pids if str(pid) in listed}


def holders(now: float, *, lock: Path, exclude_pid: int | None = None) -> list[dict]:
    """The runs that hold `lock` as far as the registry knows. Never raises:
    a refusal is built from this and must not become a traceback."""
    try:
        found = [e for e in entries(now)
                 if e["finished"] is None and e["lock"] == str(lock) and e["pid"] != exclude_pid]
        alive = _alive([e["pid"] for e in found])
        return [e for e in found if e["pid"] in alive]
    except Exception:  # noqa: BLE001 -- see the docstring
        return []


def describe(holders: list[dict]) -> str:
    """The first `MAX_NAMED` of them, and how many more there are."""
    named = "; ".join(
        f"{e['cmd']} (pid {e['pid']})" if e["repo"] is None else f"{e['cmd']} in {e['repo']} (pid {e['pid']})"
        for e in holders[:MAX_NAMED]) or "cannot tell which"
    more = len(holders) - MAX_NAMED
    return f"{named}; and {more} more" if more > 0 else named


def exclusive_holder(now: float, *, lock: Path) -> str | None:
    """Whoever is replacing the install, described, or None. Never raises."""
    try:
        found = [e for e in holders(now, lock=lock) if e["mode"] == "exclusive"]
        return describe(found) if found else None
    except Exception:  # noqa: BLE001 -- see the docstring
        return None
