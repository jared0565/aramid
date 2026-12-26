"""Commands of an installed aramid, as real processes, around an update."""
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import aramid
from aramid import fleet, install_lock, work_registry

REFUSED = ("being updated", "was updated")


def free(target):
    """True when nobody holds the lock: the exclusive lock could be taken (and was given straight back)."""
    fd = install_lock.try_exclusive(target)
    if fd is not None:
        install_lock.release(fd)
    return fd is not None


def not_refused(got):
    return got.returncode != 4 and not any(word in got.stderr for word in REFUSED)


def end(p):
    p.stdin.close()
    return p.wait(30)


def test_a_command_started_during_an_update_exits_four_and_writes_nothing(scratch_install):
    repo = scratch_install.repo()
    store = Path(scratch_install.env[fleet.FLEET_DIR_ENV])
    a = scratch_install.holder("exclusive")
    got = scratch_install.run("check", "--gate", "pre-commit", "--staged", cwd=repo)
    end(a)
    assert got.returncode == 4
    assert got.stderr.strip() == "aramid: aramid is being updated; run this again"
    assert not (repo / ".aramid" / "ledger.db").exists()
    assert not (store / "fleet_health.jsonl").exists()


def test_the_same_with_the_metadata_directory_gone(scratch_install):
    repo = scratch_install.repo()
    a = scratch_install.holder("exclusive")
    scratch_install.hide_metadata()
    got = scratch_install.run("check", "--gate", "pre-commit", "--staged", cwd=repo)
    end(a)
    assert got.returncode == 4 and not (repo / ".aramid" / "ledger.db").exists()


_LOADED_BEFORE = """
import sys
from aramid import cli
print("loaded", flush=True)
sys.stdin.readline()
sys.exit(cli.main(["status"]))
"""


def test_a_command_that_loaded_before_the_package_directory_went_away_exits_four(scratch_install):
    repo = scratch_install.repo()
    a = scratch_install.holder("exclusive")
    p = subprocess.Popen([sys.executable, "-P", "-c", _LOADED_BEFORE], cwd=repo, env=scratch_install.env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace")
    scratch_install.holders.append(p)                   # ended by the fixture whatever happens here
    first = []
    reader = threading.Thread(target=lambda: first.append(p.stdout.readline()), daemon=True)
    reader.start()
    reader.join(60)
    assert first == ["loaded\n"]
    # pip's own name for a directory it is replacing
    package = (scratch_install.site / "aramid").rename(scratch_install.site / "~ramid")
    scratch_install.hide_metadata()
    said, _ = p.communicate("\n", timeout=60)
    package.rename(scratch_install.site / "aramid")
    end(a)
    assert (p.returncode, said.strip()) == (4, "aramid: aramid is being updated; run this again")
    assert not (repo / ".aramid" / "ledger.db").exists()


def test_a_drain_started_during_an_update_exits_four(scratch_install):
    """A dry run, in the scratch repo: when the guard does not refuse (the red run), this must not be a real drain."""
    a = scratch_install.holder("exclusive")
    got = scratch_install.run("drain", "--dry-run", cwd=scratch_install.repo())
    end(a)
    assert got.returncode == 4


def test_a_command_started_after_the_version_changed_exits_four_and_writes_nothing(scratch_install):
    repo = scratch_install.repo()
    scratch_install.set_version("9.9.9")
    got = scratch_install.run("status", cwd=repo)
    assert got.returncode == 4
    assert got.stderr.strip().startswith("aramid: aramid was updated to 9.9.9; run this again.")
    assert not (repo / ".aramid" / "ledger.db").exists()


def test_the_agent_hook_is_never_refused(scratch_install):
    repo = scratch_install.repo()
    a = scratch_install.holder("exclusive")
    got = scratch_install.run("agent-hook", "session-start", cwd=repo)
    end(a)
    assert got.returncode == 0 and not any(word in got.stderr for word in REFUSED)


def test_with_no_update_a_command_is_not_refused(scratch_install):
    got = scratch_install.run("--version", cwd=scratch_install.site)
    assert got.returncode == 0 and got.stdout.strip() == f"aramid {aramid.__version__}"
    assert not_refused(scratch_install.run("status", cwd=scratch_install.repo()))


def test_a_command_that_is_running_holds_off_an_update_until_it_ends(scratch_install):
    """`handover write` reads its body from standard input, so it sits inside
    the guard for as long as this test keeps that input open."""
    repo = scratch_install.repo()
    p = subprocess.Popen([sys.executable, "-P", "-m", "aramid", "handover", "write"], cwd=repo,
                         env=scratch_install.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT)
    scratch_install.holders.append(p)                   # ended by the fixture whatever happens here
    deadline = time.monotonic() + 60                    # the child compiles the whole command line first
    while not any(e["cmd"] == "handover" and e["finished"] is None for e in work_registry.entries(time.time())):
        assert p.poll() is None and time.monotonic() < deadline, "the command never listed itself"
        time.sleep(0.05)
    assert not free(scratch_install.target)             # it is listed, so it already holds the lock
    assert end(p) != 4
    said = p.stdout.read().decode("utf-8", "replace")
    assert not any(word in said for word in REFUSED)
    deadline = time.monotonic() + 5
    while not free(scratch_install.target):
        assert time.monotonic() < deadline, "the lock outlived the command"


def test_the_system_says_which_process_has_ended(tmp_path, monkeypatch):
    # Past its limit the listing counts everyone as alive, and with every core
    # busy it has taken more than 60 seconds. So it is asked again: this fails
    # when the ended process is still called alive, or nothing answers, for 240.
    monkeypatch.setattr(work_registry, "_LISTING_TIMEOUT_S", 60)
    p = subprocess.Popen([sys.executable, "-I", "-c", ""], cwd=tmp_path)
    p.wait(60)
    deadline = time.monotonic() + 240
    while (alive := work_registry._alive([os.getpid(), p.pid])) != {os.getpid()}:
        assert time.monotonic() < deadline, f"{alive} alive, and {p.pid} has ended"
        time.sleep(1)
