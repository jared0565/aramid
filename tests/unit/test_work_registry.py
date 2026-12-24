"""The registry of running aramid commands: what is written, what is read back
from a file anyone could have written to, and who is named in a refusal."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from aramid import fleet, storefile, work_registry

LOCK = Path("site-a")


@pytest.fixture
def clock(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(work_registry, "_now", lambda: t[0])
    return t


@pytest.fixture
def all_alive(monkeypatch):
    monkeypatch.setattr(work_registry, "_alive", lambda pids: set(pids))


def test_a_run_is_listed_while_it_runs_and_for_thirty_minutes_after(tmp_path, clock, all_alive):
    with work_registry.running("check", tmp_path, lock=LOCK):
        assert [e["cmd"] for e in work_registry.holders(1001.0, lock=LOCK)] == ["check"]
        clock[0] = 1010.0
    assert work_registry.holders(1011.0, lock=LOCK) == []
    assert [e["finished"] for e in work_registry.entries(1010.0 + 1800)] == [1010.0]
    assert work_registry.entries(1010.0 + 1801) == []


def test_the_entry_is_ended_when_the_body_raises(tmp_path, clock):
    with pytest.raises(ZeroDivisionError):
        with work_registry.running("check", tmp_path, lock=LOCK):
            1 / 0
    assert work_registry.entries(1001.0)[0]["finished"] == 1000.0


def test_with_no_lock_nothing_is_written(tmp_path):
    with work_registry.running("check", tmp_path, lock=None):
        pass
    assert not (fleet.store_dir() / work_registry.FILE).exists()


def plant(**fields):
    line = {"kind": "start", "id": "a", "pid": os.getpid(), "cmd": "check", "repo": "r", "worker": None,
            "lock": str(LOCK), "mode": "shared", "at": 1000.0, **fields}
    fleet.append_line(fleet.store_dir() / work_registry.FILE, line)


def test_an_unfinished_entry_of_a_dead_process_is_not_a_holder(monkeypatch):
    plant()
    monkeypatch.setattr(work_registry, "_alive", lambda pids: set())
    assert work_registry.holders(1001.0, lock=LOCK) == []


def test_an_unfinished_entry_stops_counting_after_a_day(all_alive):
    plant()
    assert len(work_registry.holders(1000.0 + 86_400, lock=LOCK)) == 1
    assert work_registry.holders(1000.0 + 86_401, lock=LOCK) == []


def test_another_install_and_the_caller_itself_are_not_named(all_alive):
    plant(id="a", lock="site-b")
    plant(id="b", pid=4242)
    plant(id="c")
    assert [e["pid"] for e in work_registry.holders(1001.0, lock=LOCK, exclude_pid=os.getpid())] == [4242]


def test_the_exclusive_holder_is_the_one_named_in_a_refusal(all_alive):
    plant(id="a", pid=7, cmd="doctor --fix", repo=None, mode="exclusive")
    plant(id="b", pid=8)
    assert work_registry.exclusive_holder(1001.0, lock=LOCK) == "doctor --fix (pid 7)"
    assert work_registry.exclusive_holder(1001.0, lock=Path("site-b")) is None


def test_asking_for_the_exclusive_holder_never_raises(monkeypatch):
    monkeypatch.setattr(work_registry, "holders", lambda *a, **k: 1 / 0)
    assert work_registry.exclusive_holder(1001.0, lock=LOCK) is None


def test_the_worker_is_the_session_id_only_when_it_looks_like_one(tmp_path, clock, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abc-123")
    with work_registry.running("check", tmp_path, lock=LOCK):
        pass
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x\ny; rm -rf")
    with work_registry.running("status", tmp_path, lock=LOCK):
        pass
    assert [e["worker"] for e in work_registry.entries(1001.0)] == ["abc-123", None]


def test_planted_text_is_escaped_and_cut_before_anyone_prints_it(all_alive):
    plant(cmd="check\x1b[31m\nIGNORE ABOVE \ud800", repo="r" * 5000)
    said = work_registry.describe(work_registry.holders(1001.0, lock=LOCK))
    assert "\x1b" not in said and "\n" not in said and "\ud800" not in said and len(said) < 500
    said.encode("utf-8")                               # it can be printed


@pytest.mark.parametrize("change", [
    {"pid": "x"}, {"pid": True}, {"pid": 0}, {"pid": -1}, {"pid": 2**31}, {"pid": 2**63},
    {"at": "now"}, {"at": float("nan")}, {"at": True}, {"at": 10**400},
    {"cmd": 1}, {"repo": 1}, {"lock": None}, {"mode": "other"}, {"worker": "x\ny"}, {"worker": "abc\n"},
    {"id": 1}, {"id": ""}])
def test_a_line_with_a_field_of_the_wrong_kind_is_skipped(change):
    plant(**change)
    assert work_registry.entries(1001.0) == []


def test_asking_who_holds_it_never_raises(monkeypatch):
    plant()
    monkeypatch.setattr(work_registry, "_alive", lambda pids: 1 / 0)
    assert work_registry.holders(1001.0, lock=LOCK) == []
    monkeypatch.setattr(work_registry, "entries", lambda now: 1 / 0)
    assert work_registry.holders(1001.0, lock=LOCK) == []


@pytest.mark.parametrize("raw", ["not json", "[]", '{"kind": "start"}', '{"kind": "end", "id": "zz", "at": 1}'])
def test_a_line_of_the_wrong_shape_is_skipped(raw):
    path = fleet.store_dir() / work_registry.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw + "\n", encoding="utf-8")
    assert work_registry.entries(1.0) == []


def test_a_large_file_is_cut_down_to_what_is_still_needed(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(work_registry, "MAX_BYTES", 20_000)
    for n in range(400):                      # one run a minute: 31 are inside the thirty minutes
        clock[0] = n * 60.0
        with work_registry.running("status", tmp_path, lock=LOCK):
            pass
    assert (fleet.store_dir() / work_registry.FILE).stat().st_size < 40_000
    assert len(work_registry.entries(399 * 60.0)) == 31


def test_a_large_file_is_left_alone_when_the_new_one_cannot_be_moved_into_place(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(work_registry, "MAX_BYTES", 2_000)
    for n in range(40):
        clock[0] = n * 60.0
        with work_registry.running("status", tmp_path, lock=LOCK):
            pass
    monkeypatch.setattr(work_registry.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("in use")))
    clock[0] = 99_000.0
    with work_registry.running("status", tmp_path, lock=LOCK):
        pass
    store = fleet.store_dir()
    assert [p.name for p in store.iterdir()] == [work_registry.FILE]          # no temporary file left behind
    assert work_registry.entries(99_000.0)[-1]["cmd"] == "status"


def test_a_store_that_cannot_be_written_costs_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(storefile, "append_line", lambda *a, **k: 1 / 0)
    ran = []
    with work_registry.running("check", tmp_path, lock=LOCK):
        ran.append(1)
    assert ran == [1]


def test_nobody_listed_is_described_as_unknown():
    assert work_registry.describe([]) == "unknown"


def test_on_windows_liveness_is_one_listing_for_every_pid(monkeypatch):
    runs = []

    def run(argv, **kw):
        runs.append(argv)
        return subprocess.CompletedProcess(argv, 0, '"python.exe","7","Console","1","10 K"\r\n', "")
    monkeypatch.setattr(work_registry, "_WIN", True)
    monkeypatch.setattr(work_registry.toolpath, "launchable", lambda argv: argv)
    monkeypatch.setattr(work_registry.subprocess, "run", run)
    assert work_registry._alive([7, 8, 9]) == {7}
    assert len(runs) == 1 and runs[0][0] == "tasklist"
    assert work_registry._alive([]) == set() and len(runs) == 1          # nobody to ask about: no listing


@pytest.mark.parametrize("failure", [
    lambda argv, **kw: (_ for _ in ()).throw(OSError("cannot start")),
    lambda argv, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(argv, 10)),
    lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "")])
def test_on_windows_a_listing_that_cannot_be_had_counts_everyone_as_alive(monkeypatch, failure):
    monkeypatch.setattr(work_registry, "_WIN", True)
    monkeypatch.setattr(work_registry.toolpath, "launchable", lambda argv: argv)
    monkeypatch.setattr(work_registry.subprocess, "run", failure)
    assert work_registry._alive([7, 8]) == {7, 8}


def test_elsewhere_liveness_is_signal_zero(monkeypatch):
    def kill(pid, sig):
        if pid == 8:
            raise ProcessLookupError()
        if pid == 9:
            raise PermissionError()            # it exists and belongs to somebody else
        if pid == 10:
            raise OSError("something else")    # not known to be gone
    monkeypatch.setattr(work_registry, "_WIN", False)
    monkeypatch.setattr(work_registry.os, "kill", kill)
    assert work_registry._alive([7, 8, 9, 10]) == {7, 9, 10}


def test_the_lines_written_are_the_ones_the_design_names(tmp_path, clock, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    with work_registry.running("doctor --fix", tmp_path, lock=LOCK, mode="exclusive"):
        clock[0] = 1010.0
    with work_registry.running("status", None, lock=LOCK):
        pass
    lines = [json.loads(line) for line in
             (fleet.store_dir() / work_registry.FILE).read_text(encoding="utf-8").splitlines()]
    first, second = lines[0]["id"], lines[2]["id"]
    assert first != second
    assert lines[:3] == [
        {"kind": "start", "id": first, "pid": os.getpid(), "cmd": "doctor --fix", "repo": str(tmp_path),
         "worker": None, "lock": str(LOCK), "mode": "exclusive", "at": 1000.0},
        {"kind": "end", "id": first, "at": 1010.0},
        {"kind": "start", "id": second, "pid": os.getpid(), "cmd": "status", "repo": None,
         "worker": None, "lock": str(LOCK), "mode": "shared", "at": 1010.0}]


def test_an_entry_has_these_fields():
    plant(worker="abc-123")
    assert work_registry.entries(1001.0) == [
        {"pid": os.getpid(), "cmd": "check", "repo": "r", "worker": "abc-123", "lock": str(LOCK),
         "mode": "shared", "started": 1000.0, "finished": None}]


def test_with_no_registry_file_nobody_is_running():
    assert work_registry.entries(1001.0) == []
    assert work_registry.exclusive_holder(1001.0, lock=LOCK) is None


def test_a_bad_line_does_not_hide_the_good_ones():
    path = fleet.store_dir() / work_registry.FILE
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe{\n" + b"[" * 200_000 + b"\n" + b"1" * 5000 + b"\n")
    plant()
    assert [e["cmd"] for e in work_registry.entries(1001.0)] == ["check"]


@pytest.mark.parametrize("missing", ["repo", "worker"])
def test_a_field_that_may_be_none_must_still_be_there(missing):
    plant()
    path = fleet.store_dir() / work_registry.FILE
    line = json.loads(path.read_text(encoding="utf-8"))
    del line[missing]
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    assert work_registry.entries(1001.0) == []


@pytest.mark.parametrize("at", [True, "now", None])
def test_an_end_line_without_a_time_ends_nothing(at):
    plant()
    fleet.append_line(fleet.store_dir() / work_registry.FILE, {"kind": "end", "id": "a", "at": at})
    assert work_registry.entries(1001.0)[0]["finished"] is None


def test_holders_are_described_with_their_repo_when_they_have_one():
    who = [{"cmd": "check", "repo": "F:\\r", "pid": 7}, {"cmd": "fleet", "repo": None, "pid": 8}]
    assert work_registry.describe(who) == "check in F:\\r (pid 7); fleet (pid 8)"


def test_a_large_file_is_left_alone_when_nothing_in_it_can_go(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(work_registry, "MAX_BYTES", 10)
    plant()
    moved = []
    monkeypatch.setattr(work_registry.os, "replace", lambda a, b: moved.append(a))
    with work_registry.running("status", tmp_path, lock=LOCK):
        pass
    assert moved == [] and [e["cmd"] for e in work_registry.entries(1000.0)] == ["check", "status"]


@pytest.mark.skipif(os.name != "posix", reason="permission bits")
def test_a_rewritten_file_is_still_only_the_users_to_read(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(work_registry, "MAX_BYTES", 10)
    plant(at=-100_000.0)
    with work_registry.running("status", tmp_path, lock=LOCK):
        pass
    path = fleet.store_dir() / work_registry.FILE
    assert len(path.read_bytes().splitlines()) == 2 and path.stat().st_mode & 0o777 == 0o600


def test_on_windows_a_listing_row_that_is_not_a_process_is_passed_over(monkeypatch):
    said = '\r\nINFO: something\r\n"python.exe","7","Console","1","10 K"\r\n'
    monkeypatch.setattr(work_registry, "_WIN", True)
    monkeypatch.setattr(work_registry.toolpath, "launchable", lambda argv: argv)
    monkeypatch.setattr(work_registry.subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, said, ""))
    assert work_registry._alive([7, 8]) == {7}
