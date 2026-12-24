"""Commands of an installed aramid, as real processes, around an update."""
from pathlib import Path

import aramid
from aramid import fleet

REFUSED = ("being updated", "was updated")


def not_refused(got):
    return got.returncode != 4 and not any(word in got.stderr for word in REFUSED)


def end(p):
    p.stdin.close()
    return p.wait(10)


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
