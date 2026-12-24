"""install_lock -- the operating-system lock on an install.

Commands hold it shared and whatever replaces the package holds it exclusively.
The system drops it when its holder dies, so there is never anything stale to
clean up. One try, no waiting: the caller decides what a refusal means.

Standard library only, for the reason given in `install`.
"""
from __future__ import annotations

import contextlib
import ctypes
import os
import sys
from pathlib import Path

_WIN = sys.platform == "win32"
if _WIN:
    import msvcrt
else:
    import fcntl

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
        return os.open(target, os.O_RDONLY)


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
