"""The exclusive side of the install lock: `doctor --fix` and the promotion
script replace packages only while they hold it, and otherwise do nothing."""
import contextlib
import io
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from aramid import cli, install, install_lock, work_registry
from aramid.commands import doctor


def free(target):
    """True when nobody holds the lock: the exclusive lock could be taken (and was given straight back)."""
    fd = install_lock.try_exclusive(target)
    if fd is not None:
        install_lock.release(fd)
    return fd is not None


def _all_present():
    return {
        "gitleaks": doctor.ToolStatus("gitleaks", True, "8.21.2"),
        "semgrep": doctor.ToolStatus("semgrep", True, "1.100.0"),
        "ruff": doctor.ToolStatus("ruff", True, "0.6.0"),
        "pip-audit": doctor.ToolStatus("pip-audit", True, "2.7.0"),
        "interpreter": doctor.ToolStatus("interpreter", True, sys.executable),
    }


def cannot_open(target):
    raise OSError("read-only")


def test_a_command_can_take_the_lock_exclusively_over_its_own_shared_hold(lock_here):
    with install_lock.guard("doctor"):
        with install_lock.exclusive("doctor --fix"):
            assert install_lock.try_shared(lock_here) is None
        assert not free(lock_here)                                  # shared again
    assert free(lock_here)


def test_while_it_is_exclusive_it_is_listed_as_the_one_updating(lock_here, monkeypatch):
    monkeypatch.setattr(work_registry, "_alive", lambda pids: set(pids))
    with install_lock.guard("doctor"):
        with install_lock.exclusive("doctor --fix"):
            assert work_registry.exclusive_holder(time.time(), lock=lock_here) == f"doctor --fix (pid {os.getpid()})"


def test_another_running_command_makes_it_busy_and_the_shared_hold_comes_back(lock_here, monkeypatch):
    monkeypatch.setattr(work_registry, "holders", lambda now, *, lock, exclude_pid=None:
                        [{"cmd": "check", "repo": "r", "pid": 7}] if exclude_pid == os.getpid() else [])
    with install_lock.guard("doctor"):
        with monkeypatch.context() as m:
            m.setattr(install_lock, "try_exclusive", lambda target: None)
            with pytest.raises(install_lock.Busy) as caught:
                with install_lock.exclusive("doctor --fix"):
                    raise AssertionError("the body ran")
        assert not free(lock_here)                                  # still held shared by this process
    assert work_registry.describe(caught.value.holders) == "check in r (pid 7)"


def test_a_lock_that_cannot_be_opened_stops_the_exclusive_side(lock_here, monkeypatch):
    with install_lock.guard("doctor"):
        with monkeypatch.context() as m:
            m.setattr(install_lock, "try_exclusive", lambda target: (_ for _ in ()).throw(OSError("read-only")))
            with pytest.raises(install_lock.Unlockable):
                with install_lock.exclusive("doctor --fix"):
                    raise AssertionError("the body ran")
        assert not free(lock_here)


def test_if_the_shared_hold_cannot_be_taken_back_the_command_stops(lock_here, monkeypatch):
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("doctor"):
            with install_lock.exclusive("doctor --fix"):
                monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
            raise AssertionError("the command went on unlocked")
    assert caught.value.kind == "updating"


def test_called_by_a_process_that_holds_nothing_it_takes_it_and_leaves_nothing_held(lock_here):
    with install_lock.exclusive("doctor --fix"):
        assert install_lock.try_shared(lock_here) is None
    assert free(lock_here)                                          # no shared hold was left behind


def test_a_registry_that_cannot_be_read_still_gives_a_refusal(lock_here, monkeypatch):
    monkeypatch.setattr(work_registry, "entries", lambda now: 1 / 0)
    monkeypatch.setattr(install_lock, "try_exclusive", lambda target: None)
    with pytest.raises(install_lock.Busy) as caught:
        with install_lock.exclusive_at(lock_here, "promotion"):
            raise AssertionError("the body ran")
    assert work_registry.describe(caught.value.holders) == "cannot tell which"


def test_where_no_lock_applies_the_body_just_runs(monkeypatch):
    monkeypatch.setattr(install_lock, "applies", lambda pkg_dir=None: False)
    monkeypatch.setattr(install_lock, "try_exclusive", lambda target: 1 / 0)
    ran = []
    with install_lock.exclusive("doctor --fix"):
        ran.append(1)
    assert ran == [1]


def test_an_install_directory_that_cannot_be_listed_is_not_replaced_unlocked(tmp_path, monkeypatch):
    """Windows, before the first lock file: only the metadata says that this is an install."""
    (tmp_path / "site" / "aramid").mkdir(parents=True)
    (tmp_path / "site" / "aramid-1.2.3.dist-info").mkdir()
    monkeypatch.setattr(install_lock, "_WIN", True)
    monkeypatch.setattr(install, "_WIN", True)
    monkeypatch.setattr(install, "package_dir", lambda: tmp_path / "site" / "aramid")

    def scandir(path="."):
        raise PermissionError(13, "no access", str(path))
    monkeypatch.setattr(os, "scandir", scandir)
    with pytest.raises(install_lock.Unlockable) as caught:
        with install_lock.exclusive("doctor --fix"):
            raise AssertionError("the body ran")
    assert caught.value.target == tmp_path / "site" / install.LOCK_NAME
    assert isinstance(caught.value.error, PermissionError)
    ran = []
    with install_lock.guard("status"):                              # the shared side goes on
        ran.append(install_lock._held)
    assert ran == [None]


def test_exclusive_at_is_held_busy_or_unlockable(lock_here, monkeypatch):
    with install_lock.exclusive_at(lock_here, "promotion"):
        assert install_lock.try_shared(lock_here) is None
    assert free(lock_here)
    with monkeypatch.context() as m:
        m.setattr(install_lock, "try_exclusive", lambda target: None)
        with pytest.raises(install_lock.Busy):
            with install_lock.exclusive_at(lock_here, "promotion"):
                raise AssertionError("the body ran")
    with monkeypatch.context() as m:
        m.setattr(install_lock, "try_exclusive", lambda target: (_ for _ in ()).throw(OSError("no")))
        with pytest.raises(install_lock.Unlockable) as caught:
            with install_lock.exclusive_at(lock_here, "promotion"):
                raise AssertionError("the body ran")
    assert caught.value.target == lock_here


@contextlib.contextmanager
def allowed(what):
    yield


def test_doctor_fix_launches_pip_isolated_from_the_working_directory(monkeypatch):
    seen = []
    monkeypatch.setattr(install_lock, "exclusive", allowed)
    monkeypatch.setattr(doctor.subprocess, "run", lambda argv, **kw: seen.append(argv))
    assert doctor._fix_pip_toolchain() is True
    assert seen[0][:4] == [sys.executable, "-P", "-m", "pip"]


@pytest.mark.parametrize("error, said", [
    (install_lock.Busy([{"cmd": "check", "repo": "r", "pid": 7}]),
     "not upgrading the toolchain while other aramid commands are running: check in r (pid 7)."
     " Run this again when they have finished."),
    (install_lock.Unlockable(Path("x"), PermissionError("no")),
     "not upgrading the toolchain: the install cannot be locked (PermissionError)")])
def test_doctor_fix_installs_nothing_when_it_cannot_have_the_lock(monkeypatch, capsys, error, said):
    @contextlib.contextmanager
    def refused(what):
        raise error
        yield
    ran = []
    monkeypatch.setattr(install_lock, "exclusive", refused)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: ran.append(a))
    assert doctor._fix_pip_toolchain() is False
    assert said in capsys.readouterr().err and ran == []


@pytest.mark.parametrize("has_tests", [False, True])
@pytest.mark.parametrize("fixed, want", [(False, 3), (True, 0), (None, 0)])
def test_a_refused_fix_is_not_a_clean_doctor(tmp_path, monkeypatch, fixed, want, has_tests):
    """`_all_present` is the helper of that name in tests/integration/test_doctor.py; copy it here.
    `cmd_doctor` has two ways to return 0 (`doctor.py:1772` with a warning about tests, `1774` without):
    in a bare directory it takes the first, and with `probe_tests` answering nothing it takes the second."""
    def probe(root):
        statuses = _all_present()
        statuses["ruff"] = doctor.ToolStatus("ruff", False, detail="not found")
        return statuses
    monkeypatch.setattr(doctor, "probe_toolchain", probe)
    monkeypatch.setattr(doctor, "_fix_pip_toolchain", lambda: fixed)
    monkeypatch.setattr(doctor, "_fix_gitleaks", lambda: True)
    if has_tests:
        monkeypatch.setattr(doctor, "probe_tests", lambda root, cfg: [])
    assert doctor.cmd_doctor(tmp_path, fix=True) == want


# --- what the lock does when something else goes wrong as well -----------------

def test_in_an_install_nobody_can_lock_a_guarded_command_is_told_so_and_holds_nothing(lock_here, monkeypatch):
    """Windows, an install directory the user cannot write: `guard` let the command in without a hold."""
    monkeypatch.setattr(install_lock, "try_shared", cannot_open)
    monkeypatch.setattr(install_lock, "try_exclusive", cannot_open)
    with install_lock.guard("doctor"):
        with pytest.raises(install_lock.Unlockable) as caught:
            with install_lock.exclusive("doctor --fix"):
                raise AssertionError("the body ran")
        assert install_lock._held is None
    assert install_lock._held is None
    assert caught.value.target == lock_here and str(caught.value.error) == "read-only"


def test_a_command_let_in_without_a_hold_is_left_without_one(lock_here, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(install_lock, "try_shared", cannot_open)
        entered = install_lock.guard("doctor")
        entered.__enter__()
    with install_lock.exclusive("doctor --fix"):
        assert install_lock.try_shared(lock_here) is None
    assert install_lock._held is None and free(lock_here)
    entered.__exit__(None, None, None)


def test_an_install_that_cannot_be_looked_at_is_unlockable_and_the_shared_hold_stays(lock_here, monkeypatch):
    """`Path.is_dir` and `Path.exists` raise PermissionError before Python 3.14."""
    def applies(pkg_dir=None):
        raise PermissionError("no access")
    with install_lock.guard("doctor"):
        monkeypatch.setattr(install_lock, "applies", applies)
        with pytest.raises(install_lock.Unlockable) as caught:
            with install_lock.exclusive("doctor --fix"):
                raise AssertionError("the body ran")
        assert not free(lock_here)
    assert isinstance(caught.value.error, PermissionError)


@pytest.mark.parametrize("try_exclusive", [lambda target: None, cannot_open])
def test_refused_the_lock_and_the_shared_hold_gone_the_command_stops(lock_here, monkeypatch, try_exclusive):
    """An update began in the moment this process held nothing. `Busy` would let the command go on unlocked."""
    monkeypatch.setattr(work_registry, "exclusive_holder", lambda now, *, lock: "promotion (pid 7)")
    with install_lock.guard("doctor"):
        with monkeypatch.context() as m:
            m.setattr(install_lock, "try_exclusive", try_exclusive)
            m.setattr(install_lock, "try_shared", lambda target: None)
            with pytest.raises(install_lock.Refused) as caught:
                with install_lock.exclusive("doctor --fix"):
                    raise AssertionError("the body ran")
    assert (caught.value.kind, caught.value.holder) == ("updating", "promotion (pid 7)")


def test_the_shared_hold_is_back_before_the_holders_are_looked_up(lock_here, monkeypatch):
    """The lookup starts a program on Windows, and may take seconds."""
    held = []
    monkeypatch.setattr(work_registry, "holders",
                        lambda now, *, lock, exclude_pid=None: held.append(install_lock._held is not None) or [])
    with install_lock.guard("doctor"):
        monkeypatch.setattr(install_lock, "try_exclusive", lambda target: None)
        with pytest.raises(install_lock.Busy):
            with install_lock.exclusive("doctor --fix"):
                raise AssertionError("the body ran")
    assert held == [True]


def test_lock_trouble_at_the_end_does_not_stop_the_command(lock_here, monkeypatch):
    went_on = []
    with install_lock.guard("doctor"):
        with install_lock.exclusive("doctor --fix"):
            monkeypatch.setattr(install_lock, "try_shared", cannot_open)
        went_on.append(install_lock._held)
    assert went_on == [None] and free(lock_here)


def test_an_error_in_the_body_reaches_the_caller_and_the_shared_hold_comes_back(lock_here):
    with install_lock.guard("doctor"):
        with pytest.raises(OSError, match="pip could not be started"):      # not Unlockable
            with install_lock.exclusive("doctor --fix"):
                raise OSError("pip could not be started")
        assert install_lock._held is not None and not free(lock_here)
    assert free(lock_here)


@pytest.mark.parametrize("error", [ZeroDivisionError, KeyboardInterrupt])
def test_an_error_in_the_body_wins_over_a_shared_hold_that_cannot_be_taken_back(lock_here, monkeypatch, error):
    with pytest.raises(error):
        with install_lock.guard("doctor"):
            with install_lock.exclusive("doctor --fix"):
                monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
                raise error
    assert install_lock._held is None and free(lock_here)


def replaced(monkeypatch):
    """A whole replacement went by: nobody holds the lock any more, and another version is on disk."""
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")


@pytest.mark.parametrize("shared_again", [install_lock.try_shared, cannot_open])
def test_a_replacement_in_the_moment_without_a_hold_stops_the_command(lock_here, monkeypatch, shared_again):
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("doctor"):
            with install_lock.exclusive("doctor --fix"):
                replaced(monkeypatch)
                monkeypatch.setattr(install_lock, "try_shared", shared_again)
            raise AssertionError("the command went on with the old code")
    assert (caught.value.kind, caught.value.version) == ("updated", "9.9.9")
    assert install_lock._held is None and free(lock_here)


def test_a_replacement_seen_when_the_lock_was_not_to_be_had_stops_the_command(lock_here, monkeypatch):
    def try_exclusive(target):
        replaced(monkeypatch)
        return None
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("doctor"):
            monkeypatch.setattr(install_lock, "try_exclusive", try_exclusive)
            with install_lock.exclusive("doctor --fix"):
                raise AssertionError("the body ran")
    assert (caught.value.kind, caught.value.version) == ("updated", "9.9.9")


def test_an_error_in_the_body_wins_over_a_replacement_too(lock_here, monkeypatch):
    with pytest.raises(ZeroDivisionError):
        with install_lock.guard("doctor"):
            with install_lock.exclusive("doctor --fix"):
                replaced(monkeypatch)
                1 / 0
    assert install_lock._held is None and free(lock_here)


def test_exclusive_at_lets_go_when_the_body_raises(lock_here):
    with pytest.raises(ZeroDivisionError):
        with install_lock.exclusive_at(lock_here, "promotion"):
            1 / 0
    assert free(lock_here)


# --- doctor --fix --------------------------------------------------------------

def test_doctor_fix_runs_pip_only_while_it_holds_the_lock_exclusively(lock_here, monkeypatch):
    seen = []
    with install_lock.guard("doctor"):
        with monkeypatch.context() as m:
            m.setattr(doctor.subprocess, "run", lambda argv, **kw: seen.append(install_lock.try_shared(lock_here)))
            assert doctor._fix_pip_toolchain() is True
        assert seen == [None] and not free(lock_here)


def test_an_update_that_began_during_the_fix_ends_doctor_with_exit_four(lock_here, tmp_path, monkeypatch, capsys):
    """From the pip call to `cli.main`: nothing in `cmd_doctor` may catch the refusal."""
    def probe(root):
        return {**_all_present(), "ruff": doctor.ToolStatus("ruff", False, detail="not found")}

    def pip(argv, **kw):
        assert argv[1:4] == ["-P", "-m", "pip"]
        monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
        return subprocess.CompletedProcess(argv, 0)
    fixed = []
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: tmp_path)
    monkeypatch.setattr(doctor, "probe_toolchain", probe)
    monkeypatch.setattr(doctor, "_fix_gitleaks", lambda: fixed.append("gitleaks"))
    monkeypatch.setattr(work_registry, "exclusive_holder", lambda now, *, lock: None)
    monkeypatch.setattr(doctor.subprocess, "run", pip)
    assert cli.main(["doctor", "--fix"]) == 4
    out = capsys.readouterr()
    assert out.err.strip() == "aramid: aramid is being updated; run this again"
    assert "aramid doctor:" not in out.out and fixed == []


@pytest.mark.parametrize("has_tests", [False, True])
@pytest.mark.parametrize("fixed", [False, True])
def test_a_refused_fix_has_the_last_word(tmp_path, monkeypatch, fixed, has_tests):
    printed = io.StringIO()
    monkeypatch.setattr(sys, "stdout", printed)
    monkeypatch.setattr(sys, "stderr", printed)
    monkeypatch.setattr(doctor, "probe_toolchain", lambda root: {
        **_all_present(), "ruff": doctor.ToolStatus("ruff", False, detail="not found")})
    monkeypatch.setattr(doctor, "_fix_pip_toolchain", lambda: fixed)
    if has_tests:
        monkeypatch.setattr(doctor, "probe_tests", lambda root, cfg: [])
    doctor.cmd_doctor(tmp_path, fix=True)
    lines = printed.getvalue().splitlines()
    refusal = "aramid: doctor: the toolchain was NOT upgraded (see above); exit 3."
    assert (lines[-1] == refusal) is not fixed and lines.count(refusal) == (not fixed)
    assert any(line.startswith("aramid: doctor: all BLOCK-tier") for line in lines)


def test_a_refused_fix_does_not_hide_a_missing_block_tier_tool(tmp_path, monkeypatch):
    def probe(root):
        missing = {n: doctor.ToolStatus(n, False, detail="not found") for n in ("ruff", "semgrep")}
        return {**_all_present(), **missing}
    monkeypatch.setattr(doctor, "probe_toolchain", probe)
    monkeypatch.setattr(doctor, "_fix_pip_toolchain", lambda: False)
    assert doctor.cmd_doctor(tmp_path, fix=True) == 2
