"""The install lock between real processes, on this machine's own arm."""
import sys
import time

import pytest

from aramid import install, install_lock


def free(target):
    """True when nobody holds the lock: the exclusive lock could be taken (and was given straight back)."""
    fd = install_lock.try_exclusive(target)
    if fd is not None:
        install_lock.release(fd)
    return fd is not None


def end(p):
    p.stdin.close()
    return p.wait(10)


def test_two_shared_holders_coexist(scratch_install):
    a, b = scratch_install.holder("shared"), scratch_install.holder("shared")
    assert end(a) == 0 and end(b) == 0


def test_an_exclusive_attempt_is_refused_while_anyone_holds_it_shared(scratch_install):
    a = scratch_install.holder("shared")
    assert not free(scratch_install.target)
    end(a)
    assert free(scratch_install.target)


def test_a_shared_attempt_is_refused_while_it_is_held_exclusive(scratch_install):
    a = scratch_install.holder("exclusive")
    assert install_lock.try_shared(scratch_install.target) is None
    end(a)


def test_a_killed_holder_leaves_nothing_to_clean_up(scratch_install):
    a = scratch_install.holder("exclusive")
    a.kill()
    a.wait(10)
    deadline = time.monotonic() + 5
    while not free(scratch_install.target):
        assert time.monotonic() < deadline, "the lock of a killed holder was still held after 5 seconds"


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows the lock is a file; see the next test")
def test_there_is_no_lock_file_to_delete(scratch_install):
    a = scratch_install.holder("shared")
    assert not (scratch_install.site / install.LOCK_NAME).exists()
    assert not free(scratch_install.target)
    end(a)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_on_windows_the_lock_file_cannot_be_deleted_while_held(scratch_install):
    a = scratch_install.holder("shared")
    with pytest.raises(PermissionError):
        scratch_install.target.unlink()
    assert not free(scratch_install.target)
    end(a)


def test_a_holder_that_is_refused_raises(scratch_install):
    a = scratch_install.holder("exclusive")
    with pytest.raises(AssertionError, match="it said 'refused'"):
        scratch_install.holder("exclusive")
    assert end(a) == 0
