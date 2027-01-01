"""storefile -- where aramid's machine store is, the one way a line is
appended to a file in it, and how to open a file that somebody else may have
put there.

Standard library only: the lock code writes to the store and must not load
`fleet`, which brings most of aramid with it.
"""
import json
import os
import stat
from pathlib import Path

# An env seam rather than a monkeypatchable function, for the reason
# `toolpath.TOOLS_DIR_ENV` is one: the gate runs in a SPAWNED process under a
# git hook, and a monkeypatch in the pytest process cannot reach it. The
# suite-wide autouse fixture in tests/conftest.py sets this, so no test --
# and no gate a test drives through a real hook -- ever writes to the
# developer's real store.
FLEET_DIR_ENV = "ARAMID_FLEET_DIR"

# Opening a named pipe waits for somebody at the other end, and a command that
# waits for ever also holds the install lock for ever. Windows has no such files.
_NO_WAIT = getattr(os, "O_NONBLOCK", 0)


def store_dir() -> Path:
    override = os.environ.get(FLEET_DIR_ENV)
    if override:
        return Path(override)
    return Path.home() / ".aramid"


def regular_only(path: str | os.PathLike, flags: int) -> int:
    """An `opener` for `open`: OSError, and never a wait, when what is there is
    not a regular file. It looks at what it has opened, so nothing can be put
    in the file's place after the look."""
    fd = os.open(path, flags | _NO_WAIT)
    if stat.S_ISREG(os.fstat(fd).st_mode):
        return fd
    os.close(fd)
    raise OSError(f"{path} is not a regular file")


def append_line(path: Path, obj: dict) -> None:
    """One write of one newline-terminated line in O_APPEND mode: concurrent
    gates in different repos interleave WHOLE lines. O_BINARY on Windows,
    or the C runtime turns the newline into CRLF. A named pipe that nobody
    reads is an OSError and not a wait."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(obj, sort_keys=True) + "\n").encode("utf-8")
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | _NO_WAIT | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
