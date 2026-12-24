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
import subprocess
import sys
import time
from pathlib import Path

from aramid import handover, storefile, toolpath

FILE = "work.jsonl"
KEEP_S = 1800               # how long a run that ended is still told about
MAX_RUN_S = 86_400          # an unfinished one older than this is not believed
MAX_BYTES = 262_144
MAX_TEXT = 200

_now = time.time
_WIN = sys.platform == "win32"
_MODES = ("shared", "exclusive")
_WORKER = re.compile(r"[A-Za-z0-9-]{1,64}")
_LISTING_TIMEOUT_S = 10


def _path() -> Path:
    return storefile.store_dir() / FILE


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
        try:
            line = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        run_id = line.get("id") if isinstance(line, dict) else None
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

    def wanted(entry: dict) -> bool:
        if entry["finished"] is not None:
            return now - entry["finished"] <= KEEP_S
        return now - entry["started"] <= MAX_RUN_S
    return {run_id: pair for run_id, pair in found.items() if wanted(pair[0])}


def _prune(now: float) -> None:
    """Rewrite a file that has grown large with only the lines still needed. A
    line another process appends meanwhile can be lost."""
    path = _path()
    if path.stat().st_size <= MAX_BYTES:
        return
    data = path.read_bytes()
    kept = b"".join(raw + b"\n" for _, lines in _needed(data, now).values() for raw in lines)
    if len(kept) >= len(data):
        return
    tmp = path.with_name(f"{FILE}.{os.getpid()}.tmp")
    try:
        tmp.touch(mode=0o600)                   # as `append_line` creates the file
        tmp.write_bytes(kept)
        os.replace(tmp, path)                   # on Windows refused while another process has it open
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
        storefile.append_line(_path(), {
            "kind": "start", "id": run_id, "pid": os.getpid(), "cmd": command,
            "repo": None if repo is None else str(repo), "worker": worker if _is_worker(worker) else None,
            "lock": str(lock), "mode": mode, "at": _now()})
    try:
        yield
    finally:
        with contextlib.suppress(Exception):
            storefile.append_line(_path(), {"kind": "end", "id": run_id, "at": _now()})


def entries(now: float) -> list[dict]:
    """The runs still worth telling about, oldest first; empty when the file
    cannot be read. Never raises."""
    try:
        return [entry for entry, _ in _needed(_path().read_bytes(), now).values()]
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
    except (OSError, subprocess.SubprocessError):
        return set(pids)
    if out.returncode != 0:
        return set(pids)
    listed = {row[1] for row in csv.reader(out.stdout.splitlines()) if len(row) > 1}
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
    return "; ".join(
        f"{e['cmd']} (pid {e['pid']})" if e["repo"] is None else f"{e['cmd']} in {e['repo']} (pid {e['pid']})"
        for e in holders) or "unknown"


def exclusive_holder(now: float, *, lock: Path) -> str | None:
    """Whoever is replacing the install, described, or None. Never raises."""
    try:
        found = [e for e in holders(now, lock=lock) if e["mode"] == "exclusive"]
        return describe(found) if found else None
    except Exception:  # noqa: BLE001 -- see the docstring
        return None
