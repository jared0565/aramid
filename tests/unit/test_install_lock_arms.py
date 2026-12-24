"""The install lock's two platform arms, both run on whatever machine this is."""
import ctypes
import errno
import os
import types

import pytest

from aramid import install_lock


class FakeFcntl:
    LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8

    def __init__(self, error=None):
        self.calls, self.error = [], error

    def flock(self, fd, op):
        self.calls.append((fd, op))
        if self.error is not None and op != self.LOCK_UN:
            raise self.error


class FakeK32:
    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def LockFileEx(self, handle, flags, reserved, low, high, overlapped):
        at = overlapped._obj
        self.calls.append(("lock", handle, flags, reserved, low, high, at.Offset, at.OffsetHigh))
        return self.ok

    def UnlockFileEx(self, handle, reserved, low, high, overlapped):
        at = overlapped._obj
        self.calls.append(("unlock", handle, reserved, low, high, at.Offset, at.OffsetHigh))
        return True


def closed(fd):
    try:
        os.fstat(fd)
    except OSError:
        return True
    return False


@pytest.fixture
def target(tmp_path):
    t = tmp_path / "t"
    t.write_bytes(b"")
    return t


def posix(monkeypatch, fake):
    monkeypatch.setattr(install_lock, "_WIN", False)
    monkeypatch.setattr(install_lock, "fcntl", fake, raising=False)


def windows(monkeypatch, fake, last_error=33):
    """Returns the list of descriptors the code under test asked a handle for."""
    fds = []
    monkeypatch.setattr(install_lock, "_WIN", True)
    monkeypatch.setattr(install_lock, "_k32", lambda: fake)
    monkeypatch.setattr(install_lock, "_handle", lambda fd: fds.append(fd) or 77)
    monkeypatch.setattr(install_lock, "_last_error", lambda: last_error)
    return fds


def test_posix_shared_and_exclusive_are_non_blocking_flocks(target, monkeypatch):
    fake = FakeFcntl()
    posix(monkeypatch, fake)
    a, b = install_lock.try_shared(target), install_lock.try_exclusive(target)
    assert [op for _, op in fake.calls] == [1 | 4, 2 | 4]
    install_lock.release(a)
    install_lock.release(b)
    assert [op for _, op in fake.calls][2:] == [8, 8] and closed(a) and closed(b)


def test_posix_a_lock_somebody_holds_is_none_and_leaves_no_descriptor(target, monkeypatch):
    fake = FakeFcntl(BlockingIOError(errno.EAGAIN, "locked"))
    posix(monkeypatch, fake)
    assert install_lock.try_exclusive(target) is None
    assert closed(fake.calls[0][0])


def test_posix_a_file_system_that_cannot_lock_is_an_error_not_a_refusal(target, monkeypatch):
    fake = FakeFcntl(OSError(errno.ENOLCK, "no locks available"))
    posix(monkeypatch, fake)
    with pytest.raises(OSError):
        install_lock.try_shared(target)
    assert closed(fake.calls[0][0])


def test_windows_it_is_one_byte_at_offset_zero_failing_at_once(target, monkeypatch):
    fake = FakeK32()
    windows(monkeypatch, fake)
    a, b = install_lock.try_shared(target), install_lock.try_exclusive(target)
    # handle, flags, reserved, length low and high, offset low and high
    assert fake.calls == [("lock", 77, 1, 0, 1, 0, 0, 0), ("lock", 77, 1 | 2, 0, 1, 0, 0, 0)]
    install_lock.release(a)
    install_lock.release(b)
    assert fake.calls[2:] == [("unlock", 77, 0, 1, 0, 0, 0)] * 2 and closed(a) and closed(b)


def test_windows_a_lock_violation_is_none_and_any_other_failure_is_an_error(target, monkeypatch):
    fds = windows(monkeypatch, FakeK32(ok=False), last_error=33)
    assert install_lock.try_exclusive(target) is None
    assert closed(fds[0])
    fds = windows(monkeypatch, FakeK32(ok=False), last_error=5)
    with pytest.raises(OSError):
        install_lock.try_exclusive(target)
    assert closed(fds[0])


@pytest.mark.parametrize("arm", [posix, windows])
def test_an_attempt_that_fails_some_other_way_still_closes_the_descriptor(target, monkeypatch, arm):
    fds = []

    def fail(fd_or_handle, *a):
        raise RuntimeError("boom")
    arm(monkeypatch, types.SimpleNamespace(LOCK_SH=1, LOCK_EX=2, LOCK_NB=4, flock=fail, LockFileEx=fail))
    real = os.open
    monkeypatch.setattr(install_lock.os, "open", lambda *a: fds.append(real(*a)) or fds[-1])
    with pytest.raises(RuntimeError):
        install_lock.try_exclusive(target)
    assert len(fds) == 1 and closed(fds[0])


def test_the_byte_locked_on_windows_is_the_first_one():
    o = install_lock._overlapped()
    assert (o.Offset, o.OffsetHigh) == (0, 0)


def test_windows_a_lock_file_that_cannot_be_written_is_opened_for_reading(target, monkeypatch):
    windows(monkeypatch, FakeK32())
    real, flags = os.open, []

    def fake_open(path, flag, *a):
        flags.append(flag)
        if flag & os.O_RDWR:
            raise PermissionError(13, "read-only")
        return real(path, flag, *a)
    monkeypatch.setattr(install_lock.os, "open", fake_open)
    fd = install_lock.try_shared(target)
    assert fd is not None and flags == [os.O_RDWR | os.O_CREAT, os.O_RDONLY]
    install_lock.release(fd)


def test_windows_a_lock_file_that_may_not_be_made_is_a_permission_error(target, monkeypatch):
    """Not the "no such file" of the second try, which would send the reader looking for a missing file."""
    windows(monkeypatch, FakeK32())
    first = PermissionError(13, "may not be made here")

    def fake_open(path, flag, *a):
        raise first if flag & os.O_CREAT else FileNotFoundError(2, "no such file")
    monkeypatch.setattr(install_lock.os, "open", fake_open)
    with pytest.raises(OSError) as caught:
        install_lock.try_exclusive(target)
    assert caught.value is first


@pytest.mark.parametrize("arm", [posix, windows])
def test_a_target_that_cannot_be_opened_is_an_error_on_either_arm(tmp_path, monkeypatch, arm):
    arm(monkeypatch, FakeFcntl() if arm is posix else FakeK32())
    with pytest.raises(OSError):
        install_lock.try_shared(tmp_path / "no-such-dir" / "x")


class Failing:
    """An unlock that fails the way each platform was measured to fail."""
    LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8

    def __init__(self, error):
        self.error = error

    def flock(self, fd, op):
        raise self.error

    def UnlockFileEx(self, *a):
        raise self.error


@pytest.mark.parametrize("arm", [posix, windows])
@pytest.mark.parametrize("error", [OSError("x"), ValueError("x"), OverflowError("x")])
def test_release_closes_the_descriptor_whatever_the_unlock_does(target, monkeypatch, arm, error):
    arm(monkeypatch, Failing(error))
    fd = os.open(target, os.O_RDONLY)
    install_lock.release(fd)
    assert closed(fd)


@pytest.mark.parametrize("arm", [posix, windows])
@pytest.mark.parametrize("fd", [-1, 2**63, -2**63])
def test_release_never_raises_on_a_descriptor_that_is_not_one(monkeypatch, arm, fd):
    arm(monkeypatch, FakeFcntl() if arm is posix else FakeK32())
    monkeypatch.setattr(install_lock, "_handle", lambda fd: (_ for _ in ()).throw(OverflowError("x")))
    install_lock.release(fd)


def test_the_windows_seams_ask_windows(monkeypatch):
    """The three one-line seams, run with fakes so that the Linux leg executes them too."""
    class Fn:
        argtypes = None

    class DLL:
        def __init__(self, name, use_last_error=False):
            self.name, self.use_last_error = name, use_last_error
            self.LockFileEx, self.UnlockFileEx = Fn(), Fn()
    monkeypatch.setattr(install_lock.ctypes, "WinDLL", DLL, raising=False)
    k = install_lock._k32()
    assert (k.name, k.use_last_error) == ("kernel32", True)
    # A handle is pointer-sized: a 32-bit type would cut it on 64-bit Windows.
    handle, dword = ctypes.c_void_p, ctypes.c_uint32
    overlapped = ctypes.POINTER(install_lock._Overlapped)
    assert k.LockFileEx.argtypes == [handle, dword, dword, dword, dword, overlapped]
    assert k.UnlockFileEx.argtypes == [handle, dword, dword, dword, overlapped]
    monkeypatch.setattr(install_lock, "msvcrt", types.SimpleNamespace(get_osfhandle=lambda fd: fd + 1000),
                        raising=False)
    assert install_lock._handle(3) == 1003
    monkeypatch.setattr(install_lock.ctypes, "get_last_error", lambda: 33, raising=False)
    assert install_lock._last_error() == 33
