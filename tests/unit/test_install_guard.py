"""The guard every command enters: it holds the install lock for the command,
and refuses the command when the install is being replaced or was replaced."""
import argparse
import contextlib
import os

import pytest

from aramid import cli, hooks, install, install_lock, work_registry
from aramid.models import Gate


def free(target):
    """True when nobody holds the lock: the exclusive lock could be taken (and was given straight back)."""
    fd = install_lock.try_exclusive(target)
    if fd is not None:
        install_lock.release(fd)
    return fd is not None


def refuse_at(monkeypatch, value):
    def try_shared(target):
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(install_lock, "try_shared", try_shared)


def test_from_this_checkout_the_guard_lets_the_body_run():
    ran = []
    with install_lock.guard("status"):
        ran.append(1)
    assert ran == [1]


def test_the_lock_is_held_for_the_body_and_freed_after(lock_here):
    with install_lock.guard("status"):
        assert not free(lock_here)
    assert free(lock_here)


def test_the_lock_is_freed_when_the_body_raises(lock_here):
    with pytest.raises(ZeroDivisionError):
        with install_lock.guard("status"):
            1 / 0
    assert free(lock_here)


def test_entered_again_while_held_it_does_nothing(lock_here, monkeypatch):
    with install_lock.guard("drain"):
        # Refused if the inner entry compared the versions again.
        monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
        with install_lock.guard("check"):
            assert not free(lock_here)
        assert not free(lock_here)                   # the inner one released nothing
    assert free(lock_here)


def test_an_exclusive_holder_refuses_the_command(lock_here, monkeypatch):
    refuse_at(monkeypatch, None)
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert caught.value.kind == "updating"
    assert install_lock.cli_message(caught.value) == "aramid is being updated; run this again"


def test_with_the_metadata_gone_in_mid_replacement_the_lock_still_decides(lock_here, monkeypatch):
    monkeypatch.setattr(install, "dist_info_dir", lambda pkg_dir=None: None)
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: None)
    if lock_here.suffix == ".lock":
        lock_here.write_bytes(b"")              # Windows: the exclusive side created it before it began
    refuse_at(monkeypatch, None)
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert caught.value.kind == "updating"


@pytest.mark.parametrize("win, lock_file, metadata, want", [
    (False, False, False, True), (True, False, False, False), (True, True, False, True), (True, False, True, True)])
def test_where_the_lock_applies(tmp_path, monkeypatch, win, lock_file, metadata, want):
    pkg = tmp_path / "site" / "aramid"
    pkg.mkdir(parents=True)
    monkeypatch.setattr(install_lock, "_WIN", win)
    monkeypatch.setattr(install, "_WIN", win)
    if lock_file:
        (tmp_path / "site" / install.LOCK_NAME).write_bytes(b"")
    if metadata:
        (tmp_path / "site" / "aramid-1.2.3.dist-info").mkdir()
    assert install_lock.applies(pkg) is want
    assert install_lock.applies(tmp_path / "nowhere" / "aramid") is False


@pytest.mark.parametrize("win", [False, True])
def test_a_lock_that_cannot_be_looked_at_is_not_an_absent_one(tmp_path, monkeypatch, win):
    """From Python 3.14 on, `Path.exists` answers False here instead of raising."""
    monkeypatch.setattr(install_lock, "_WIN", win)
    monkeypatch.setattr(install, "_WIN", win)
    pkg, real = tmp_path / "site" / "aramid", os.stat
    pkg.mkdir(parents=True)
    target = os.fspath(install.lock_target(pkg))

    def denied(path, *args, **kwargs):
        if not isinstance(path, int) and os.fspath(path) == target:
            raise PermissionError(13, "no access", target)
        return real(path, *args, **kwargs)
    monkeypatch.setattr(os, "stat", denied)
    monkeypatch.setattr(os.path, "exists", lambda path: False)
    with pytest.raises(PermissionError):
        install_lock.applies(pkg)


@pytest.mark.parametrize("win, beside", [(False, None), (True, install.LOCK_NAME), (True, "aramid-1.2.3.dist-info")])
def test_the_lock_applies_while_the_package_directory_is_away(tmp_path, monkeypatch, win, beside):
    """pip renames the package directory away while it replaces it."""
    site = tmp_path / "site"
    site.mkdir()
    monkeypatch.setattr(install_lock, "_WIN", win)
    monkeypatch.setattr(install, "_WIN", win)
    if beside == install.LOCK_NAME:
        (site / beside).write_bytes(b"")
    elif beside:
        (site / beside).mkdir()
    assert install_lock.applies(site / "aramid") is True


def test_on_windows_a_checkout_takes_no_lock_and_leaves_no_file(tmp_path, monkeypatch):
    pkg = tmp_path / "src" / "aramid"
    pkg.mkdir(parents=True)
    monkeypatch.setattr(install_lock, "_WIN", True)
    monkeypatch.setattr(install, "_WIN", True)
    monkeypatch.setattr(install, "package_dir", lambda: pkg)
    tried = []
    monkeypatch.setattr(install_lock, "try_shared", lambda t: tried.append(t))
    with install_lock.guard("status"):
        pass
    assert tried == [] and not (tmp_path / "src" / install.LOCK_NAME).exists()


def test_a_different_version_on_disk_refuses_the_command_and_frees_the_lock(lock_here, monkeypatch):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert (caught.value.kind, caught.value.version) == ("updated", "9.9.9")
    assert install_lock.cli_message(caught.value) == (
        "aramid was updated to 9.9.9; run this again. If this repeats, the install is inconsistent:"
        " reinstall aramid.")
    assert free(lock_here)


def test_a_lock_that_cannot_be_opened_lets_the_command_run(lock_here, monkeypatch):
    refuse_at(monkeypatch, OSError("read-only"))
    ran = []
    with install_lock.guard("status"):
        ran.append(1)
    assert ran == [1]


def test_the_versions_are_compared_even_when_the_lock_cannot_be_opened(lock_here, monkeypatch):
    refuse_at(monkeypatch, OSError("read-only"))
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert caught.value.kind == "updated"


@pytest.mark.parametrize("on_disk, kind", [(None, None), ("9.9.9", "updated")])
def test_an_install_that_cannot_be_looked_at_fails_open_but_is_compared(lock_here, monkeypatch, on_disk, kind):
    """`Path.is_dir` and `Path.exists` raise PermissionError before Python 3.14."""
    def applies(pkg_dir=None):
        raise PermissionError("no access")
    monkeypatch.setattr(install_lock, "applies", applies)
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: on_disk)
    ran, refused = [], None
    try:
        with install_lock.guard("status"):
            ran.append(1)
    except install_lock.Refused as exc:
        refused = exc.kind
    assert (ran, refused) == ([] if kind else [1], kind)


def test_a_holder_is_named_when_one_is_known():
    exc = install_lock.Refused("updating", None, "doctor --fix (pid 7)")
    assert install_lock.cli_message(exc) == (
        "aramid is being updated by doctor --fix (pid 7); run this again when it has finished")


def test_a_refused_command_exits_four_and_runs_nothing(monkeypatch, capsys):
    @contextlib.contextmanager
    def refuse(command):
        raise install_lock.Refused("updating")
        yield
    ran = []
    monkeypatch.setattr(install_lock, "guard", refuse)
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: ran.append("root") or cwd)
    monkeypatch.setattr(cli, "_dispatch", lambda args, root: ran.append("dispatch") or 0)
    assert cli.main(["status"]) == 4
    assert capsys.readouterr().err.strip() == "aramid: aramid is being updated; run this again"
    assert ran == []


def test_the_lock_is_held_while_the_command_runs(lock_here, monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: cwd)
    monkeypatch.setattr(cli, "_dispatch", lambda args, root: seen.append(free(lock_here)) or 0)
    assert cli.main(["status"]) == 0
    assert seen == [False] and free(lock_here)


def test_every_command_but_the_hook_enters_the_guard_before_it_looks_for_the_repo(monkeypatch):
    order = []

    @contextlib.contextmanager
    def count(command):
        order.append(("guard", command))
        yield
    monkeypatch.setattr(install_lock, "guard", count)
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: order.append(("root",)) or cwd)
    monkeypatch.setattr(cli, "_dispatch", lambda args, root: 0)
    assert cli.main(["status"]) == 0
    assert cli.main(["agent-hook", "no-such-event"]) == 0
    assert cli.main(["--version"]) == 0
    assert order == [("guard", "status"), ("root",)]


def test_the_hook_is_the_only_command_that_is_not_guarded():
    """Over every command the parser knows, so one added later is guarded without anyone remembering to."""
    sub = next(a for a in cli.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    assert len(sub.choices) > 10
    assert sorted(name for name in sub.choices if not cli._guarded(name)) == ["agent-hook"]


def test_the_version_comparison_can_be_left_out_but_not_the_lock(lock_here, monkeypatch):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    with install_lock.guard("mcp:aramid_version", compare=False):
        assert not free(lock_here)
    refuse_at(monkeypatch, None)
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("mcp:aramid_version", compare=False):
            raise AssertionError("the body ran")
    assert caught.value.kind == "updating"


@pytest.mark.parametrize("gate", list(Gate))
@pytest.mark.parametrize("match_ci", [False, True])
def test_every_hook_tier_fails_on_exit_four(gate, match_ci):
    lines = hooks._exit_case_lines(gate, match_ci)
    assert '  *) exit "$status" ;;' in lines
    assert not any("4" in ln for ln in lines if ln.strip().endswith("exit 0 ;;"))


def test_a_refusal_names_the_exclusive_holder_the_registry_knows(lock_here, monkeypatch):
    monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
    monkeypatch.setattr(work_registry, "exclusive_holder", lambda now, *, lock: "doctor --fix (pid 7)")
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert caught.value.holder == "doctor --fix (pid 7)"


def test_a_command_that_never_says_who_is_updating_does_not_look_it_up(lock_here, monkeypatch):
    asked = []
    refuse_at(monkeypatch, None)
    monkeypatch.setattr(work_registry, "exclusive_holder", lambda now, *, lock: asked.append(lock))
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("mcp:aramid_status", named=False):
            raise AssertionError("the body ran")
    assert (caught.value.kind, caught.value.holder, asked) == ("updating", None, [])


def test_a_command_is_listed_only_from_a_real_install(lock_here, monkeypatch):
    seen = []

    @contextlib.contextmanager
    def running(command, repo, *, lock, mode="shared"):
        seen.append((command, lock))
        yield
    monkeypatch.setattr(work_registry, "running", running)
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: cwd)
    monkeypatch.setattr(cli, "_dispatch", lambda args, root: 0)
    cli.main(["status"])
    cli.main(["agent-hook", "no-such-event"])
    monkeypatch.setattr(install, "dist_info_dir", lambda pkg_dir=None: None)
    cli.main(["status"])
    assert seen == [("status", lock_here), ("status", None)]


def test_trouble_with_the_registry_does_not_turn_a_refusal_into_a_run(lock_here, monkeypatch):
    def exclusive_holder(now, *, lock):
        raise OSError("the store is gone")
    refuse_at(monkeypatch, None)
    monkeypatch.setattr(work_registry, "exclusive_holder", exclusive_holder)
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert (caught.value.kind, caught.value.holder) == ("updating", None)


def test_an_install_that_cannot_be_looked_at_is_not_listed(monkeypatch):
    def dist_info_dir(pkg_dir=None):
        raise PermissionError("no access")
    monkeypatch.setattr(install, "dist_info_dir", dist_info_dir)
    assert install_lock.registry_lock() is None
