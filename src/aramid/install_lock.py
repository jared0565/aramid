"""install_lock -- the operating-system lock on an install.

Commands hold it shared and whatever replaces the package holds it exclusively.
The system drops it when its holder dies, so there is never anything stale to
clean up. One try, no waiting: the caller decides what a refusal means.

Standard library and aramid's light modules only (`install`, `work_registry`),
for the reason `install` gives.
"""
from __future__ import annotations

import contextlib
import ctypes
import os
import sys
from pathlib import Path

import aramid
from aramid import install, work_registry

_WIN = sys.platform == "win32"
if _WIN:
    import msvcrt
else:
    import fcntl

EXIT_UPDATED = 4            # the exit code of a refused command

_FAIL_IMMEDIATELY = 1       # LOCKFILE_FAIL_IMMEDIATELY
_EXCLUSIVE = 2              # LOCKFILE_EXCLUSIVE_LOCK
_LOCK_VIOLATION = 33        # ERROR_LOCK_VIOLATION: somebody else holds it
# The three ways CPython refuses a bad descriptor.
_BAD_FD = (OSError, ValueError, OverflowError)


class _Overlapped(ctypes.Structure):
    """Win32 OVERLAPPED, from plain types so that this imports everywhere."""
    _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                ("Offset", ctypes.c_uint32), ("OffsetHigh", ctypes.c_uint32),
                ("hEvent", ctypes.c_void_p)]


def _overlapped() -> _Overlapped:
    # The locked byte is the first one. An older install locks it too, and two
    # that locked different bytes would not exclude each other.
    return _Overlapped(Offset=0, OffsetHigh=0)


def _k32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle, dword = ctypes.c_void_p, ctypes.c_uint32
    overlapped = ctypes.POINTER(_Overlapped)
    k32.LockFileEx.argtypes = [handle, dword, dword, dword, dword, overlapped]
    k32.UnlockFileEx.argtypes = [handle, dword, dword, dword, overlapped]
    return k32


def _handle(fd: int) -> int:
    return msvcrt.get_osfhandle(fd)


def _last_error() -> int:
    return ctypes.get_last_error()


def _open(target: Path) -> int:
    if not _WIN:
        return os.open(target, os.O_RDONLY)     # a directory
    try:
        return os.open(target, os.O_RDWR | os.O_CREAT)
    except PermissionError:
        # Somebody else's lock file: reading it is enough to lock it.
        with contextlib.suppress(FileNotFoundError):
            return os.open(target, os.O_RDONLY)
        # There is none, and it may not be made here: that is what went wrong.
        raise


def _lock(fd: int, exclusive: bool) -> bool:
    """False only when another holder stands in the way; OSError otherwise, so
    that a file system that cannot lock never reads as "being updated"."""
    if not _WIN:
        # flock, not lockf: POSIX record locks do not conflict within one process.
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True
    flags = _FAIL_IMMEDIATELY | (_EXCLUSIVE if exclusive else 0)
    if _k32().LockFileEx(_handle(fd), flags, 0, 1, 0, ctypes.byref(_overlapped())):
        return True
    error = _last_error()
    if error == _LOCK_VIOLATION:
        return False
    raise OSError(f"LockFileEx failed with Windows error {error}")


def _try(target: Path, exclusive: bool) -> int | None:
    fd = _open(target)
    held = False
    try:
        held = _lock(fd, exclusive)
    finally:
        if not held:
            os.close(fd)
    return fd if held else None


def try_shared(target: Path) -> int | None:
    """A descriptor holding the lock shared, or None if it is held exclusively."""
    return _try(target, exclusive=False)


def try_exclusive(target: Path) -> int | None:
    """A descriptor holding the lock exclusively, or None if anyone holds it."""
    return _try(target, exclusive=True)


def release(fd: int) -> None:
    """Unlock and close; never raises."""
    # Explicitly: Windows frees a lock on close only eventually.
    with contextlib.suppress(*_BAD_FD):
        if _WIN:
            _k32().UnlockFileEx(_handle(fd), 0, 1, 0, ctypes.byref(_overlapped()))
        else:
            fcntl.flock(fd, fcntl.LOCK_UN)
    with contextlib.suppress(*_BAD_FD):
        os.close(fd)


class Refused(Exception):
    """The command must not run: the install is being replaced (``"updating"``)
    or was replaced after this process loaded its code (``"updated"``)."""

    def __init__(self, kind: str, version: str | None = None, holder: str | None = None):
        super().__init__(kind, version, holder)
        self.kind, self.version, self.holder = kind, version, holder


class Busy(Exception):
    """Nothing may be replaced: `holders`, as the work registry lists them,
    hold the lock. The list may be empty, which says only that nobody is known."""

    def __init__(self, holders: list[dict]):
        super().__init__(holders)
        self.holders = holders


class Unlockable(Exception):
    """Nothing may be replaced: the lock at `target` cannot be opened or taken,
    so nothing says whether a command is running."""

    def __init__(self, target: Path, error: OSError):
        super().__init__(target, error)
        self.target, self.error = target, error


def cli_message(exc: Refused) -> str:
    if exc.kind == "updated":
        return (f"aramid was updated to {exc.version}; run this again. If this repeats,"
                " the install is inconsistent: reinstall aramid.")
    if exc.holder is not None:
        return f"aramid is being updated by {exc.holder}; run this again when it has finished"
    return "aramid is being updated; run this again"


def mcp_message(exc: Refused) -> str:
    """`cli_message` for the MCP server, which goes on running: it must be
    reconnected to load the new version."""
    if exc.kind == "updated":
        return f"aramid was updated to {exc.version}; reconnect this server from /mcp, or restart the session"
    return "aramid is being updated; try again in a minute"


def applies(pkg_dir: Path | None = None) -> bool:
    """Is there a lock for the aramid at `pkg_dir` (default: this one)? The
    package directory itself is not looked at: it is gone for a moment while
    the package is being replaced, and the lock must hold just then. OSError
    when it cannot be found out, which is no reason to replace anything."""
    pkg = install.package_dir() if pkg_dir is None else pkg_dir
    # Not `Path.exists`: from Python 3.14 on, it answers False for what it may
    # not look at.
    with contextlib.suppress(FileNotFoundError, NotADirectoryError):
        os.stat(install.lock_target(pkg))
        return True
    # On Windows the target is a file. Whoever replaces the package creates it
    # first, so it is there while the metadata directory is gone. A source
    # checkout has neither, so no lock file ever appears in its tree.
    return _WIN and install.dist_info_dir(pkg) is not None


def registry_lock() -> Path | None:
    """The lock a command is listed under in the work registry; None from a
    source checkout, which lists nothing."""
    try:
        return install.lock_target() if install.dist_info_dir() is not None else None
    except OSError:
        return None


# The descriptor `guard` holds the lock with, None when it holds none.
_held: int | None = None


def _updating(target: Path) -> Refused:
    """The refusal of a command that found `target` held exclusively."""
    holder = None
    with contextlib.suppress(Exception):
        holder = work_registry.exclusive_holder(work_registry._now(), lock=target)
    return Refused("updating", holder=holder)


def _compare() -> None:
    """Refuse when the version on disk is not the one this process loaded."""
    on_disk = install.installed_version()
    if on_disk is not None and on_disk != aramid.__version__:
        raise Refused("updated", on_disk)


@contextlib.contextmanager
def guard(command: str, *, compare: bool = True, named: bool = True):
    """Hold the lock shared for the block, or raise `Refused` before it starts.

    `command` names what is about to run. `compare=False` leaves out the check
    that the version on disk is the one this process loaded. `named=False`
    leaves out who is updating, for a caller that does not say it: on Windows
    looking it up takes seconds. A lock that cannot be opened or taken for any
    other reason than an update never stops a command. Entered again while it
    holds the lock, it does nothing."""
    global _held
    if _held is not None:
        yield
        return
    refused_at = None
    try:
        if applies():
            target = install.lock_target()
            _held = try_shared(target)
            if _held is None:
                refused_at = target
    except OSError:
        pass
    # Outside the `try`: no trouble in finding a name may read as lock trouble
    # and let the command run.
    if refused_at is not None:
        raise _updating(refused_at) if named else Refused("updating")
    try:
        # Only now: while this command holds the lock, an updater that takes it
        # cannot start after the check. A plain `pip install` takes none and can.
        if compare:
            _compare()
        yield
    finally:
        fd, _held = _held, None
        if fd is not None:
            release(fd)


def _take(target: Path) -> int | None:
    """`try_exclusive`, with a lock that cannot be opened or taken as `Unlockable`."""
    try:
        return try_exclusive(target)
    except OSError as exc:
        raise Unlockable(target, exc) from exc


@contextlib.contextmanager
def _replacing(fd: int, target: Path, what: str):
    """Listed as `what` for the block; then `fd`, the exclusive lock, is let go."""
    try:
        with work_registry.running(what, None, lock=target, mode="exclusive"):
            yield
    finally:
        release(fd)


@contextlib.contextmanager
def exclusive_at(target: Path, what: str):
    """Hold the lock at `target` exclusively for the block, or raise `Busy` or
    `Unlockable` before it starts: without the lock nothing may be replaced.
    For a process that holds nothing; `what` names it to the commands it stops."""
    fd = _take(target)
    if fd is None:
        raise Busy(work_registry.holders(work_registry._now(), lock=target))
    with _replacing(fd, target, what):
        yield


def _share_again(target: Path) -> None:
    """Take back the shared hold `exclusive` gave up. Lock trouble leaves the
    command without one, as in `guard`; an update that has begun since stops
    it, and so does one that came and went."""
    global _held
    refused = False
    try:
        _held = try_shared(target)
        refused = _held is None
    except OSError:
        pass
    if refused:
        raise _updating(target)
    _compare()


@contextlib.contextmanager
def exclusive(what: str):
    """`exclusive_at` this install, for a process inside `guard`: its shared
    hold is given up for the block and taken back after it, or when the lock
    was not to be had. Raises `Refused` when an update has begun or gone by
    then, so that the command never goes on beside it or with the old code.
    Where no lock applies, the block just runs."""
    global _held
    target = install.lock_target()
    try:
        locks = applies()
    except OSError as exc:
        raise Unlockable(target, exc) from exc
    if not locks:
        yield
        return
    shared, _held = _held, None
    if shared is not None:
        release(shared)
    fd = None
    try:
        fd = _take(target)
    finally:
        # Before the holders are looked up, which can take seconds.
        if fd is None and shared is not None:
            _share_again(target)
    if fd is None:
        raise Busy(work_registry.holders(work_registry._now(), lock=target, exclude_pid=os.getpid()))
    try:
        with _replacing(fd, target, what):
            yield
    except BaseException:
        # The block's own error is the one to tell, whatever happens here.
        if shared is not None:
            with contextlib.suppress(Exception):
                _share_again(target)
        raise
    if shared is not None:
        _share_again(target)
