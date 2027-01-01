"""The registry of running aramid commands: what is written, what is read back
from a file anyone could have written to, and who is named in a refusal."""
import json
import os
import stat
import subprocess
import sys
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


def updater(run_id, pid, at, **fields):
    plant(id=run_id, pid=pid, cmd="doctor --fix", repo=None, mode="exclusive", at=at, **fields)


def named(now=1600.0):
    return work_registry.exclusive_holder(now, lock=LOCK), [e["pid"] for e in work_registry.holders(now, lock=LOCK)]


@pytest.mark.parametrize("at", [1500.0, 900.0])         # 900: the clock was set back in between
def test_of_two_unfinished_updaters_only_the_later_one_is_named(all_alive, at):
    """One killed in the middle leaves its entry unfinished, and its process id
    may be another program's by now."""
    updater("a", 7, 1000.0)
    updater("b", 8, at)
    assert named() == ("doctor --fix (pid 8)", [8])


def test_an_updater_that_another_one_followed_is_not_named_after_that_one_finished(all_alive):
    updater("a", 7, 1000.0)
    updater("b", 8, 1500.0)
    fleet.append_line(fleet.store_dir() / work_registry.FILE, {"kind": "end", "id": "b", "at": 1550.0})
    assert named() == (None, [])
    updater("c", 9, 1590.0)                             # one that finished is still told about
    assert [e["pid"] for e in work_registry.entries(1600.0)] == [8, 9]


def test_a_followed_updater_stays_unnamed_when_the_later_one_is_no_longer_told_about(all_alive, monkeypatch):
    """A finished run is told about for half an hour, an unfinished one for a day."""
    updater("a", 7, 1000.0)
    updater("b", 8, 1500.0)
    fleet.append_line(fleet.store_dir() / work_registry.FILE, {"kind": "end", "id": "b", "at": 1550.0})
    late = 1550.0 + work_registry.KEEP_S + 1
    assert named(late) == (None, [])
    monkeypatch.setattr(work_registry, "MAX_BYTES", 300)
    work_registry._prune(late)                          # drops the line of "b"; "a" must not outlive it
    assert registry().read_bytes() == b""
    assert named(late) == (None, [])


def test_an_updater_that_another_one_followed_is_not_named_when_that_one_is_dead(monkeypatch):
    monkeypatch.setattr(work_registry, "_alive", lambda pids: {7} & set(pids))
    updater("a", 7, 1000.0)
    updater("b", 8, 1500.0)
    assert named() == (None, [])


def test_an_updater_of_another_install_or_a_running_command_hides_nobody(all_alive):
    plant(id="s", pid=5)
    updater("a", 7, 1000.0)
    updater("b", 8, 1500.0, lock="site-b")
    plant(id="t", pid=6, at=1500.0)
    assert named() == ("doctor --fix (pid 7)", [5, 7, 6])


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


def test_of_two_ends_of_one_run_only_the_later_one_is_kept(monkeypatch):
    plant()
    for at in (1010.0, 1020.0):
        fleet.append_line(registry(), {"kind": "end", "id": "a", "at": at})
    whole = registry().read_bytes()
    start, _, later = whole.splitlines(keepends=True)
    monkeypatch.setattr(work_registry, "MAX_BYTES", len(whole) - 1)
    work_registry._prune(1030.0)
    assert registry().read_bytes() == start + later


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


def test_nobody_listed_is_said_so_and_does_not_read_as_a_name():
    assert work_registry.describe([]) == "cannot tell which"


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
    path.write_bytes(b'{"\xff\n{"a": ' + b"[" * 200_000 + b'\n{"a": ' + b"1" * 5000 + b"}\n")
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
    plant()
    monkeypatch.setattr(work_registry, "MAX_BYTES", (fleet.store_dir() / work_registry.FILE).stat().st_size - 1)
    moved = []
    monkeypatch.setattr(work_registry.os, "replace", lambda a, b: moved.append(a))
    with work_registry.running("status", tmp_path, lock=LOCK):
        pass
    monkeypatch.setattr(work_registry, "MAX_BYTES", 262_144)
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


def registry():
    path = fleet.store_dir() / work_registry.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def start_line(**fields):
    return json.dumps({"kind": "start", "id": "a", "pid": 7, "cmd": "check", "repo": "r", "worker": None,
                       "lock": str(LOCK), "mode": "shared", "at": 1000.0, **fields}).encode()


@pytest.fixture
def reads(monkeypatch):
    """How many bytes each read of a file asks for, by either way of reading one."""
    asked, real_open, real_read_bytes = [], open, Path.read_bytes

    def counting_open(*args, **kwargs):
        f = real_open(*args, **kwargs)
        real_read = f.read

        class Counted:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                f.close()

            def seek(self, *a):
                return f.seek(*a)

            def read(self, n):
                asked.append(n)
                return real_read(n)
        return Counted()

    def read_bytes(self):
        data = real_read_bytes(self)
        asked.append(len(data))
        return data
    monkeypatch.setattr(work_registry, "open", counting_open, raising=False)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    return asked


def test_a_file_many_times_the_limit_costs_one_bounded_read_and_ends_small(clock, monkeypatch, reads):
    monkeypatch.setattr(work_registry, "MAX_BYTES", 2_000)
    path = registry()
    path.write_bytes(b"garbage\n" * 50_000 + start_line(id="a", cmd="one") + b"\n" + start_line(id="b", cmd="two") + b"\n")
    assert [e["cmd"] for e in work_registry.entries(1000.0)] == ["one", "two"]
    assert reads == [4_000]
    reads.clear()
    with work_registry.running("status", None, lock=LOCK):
        assert reads == [4_000] and path.stat().st_size < 1_000
    assert [e["cmd"] for e in work_registry.entries(1000.0)] == ["one", "two", "status"]


def test_a_line_that_was_cut_in_front_is_not_used(monkeypatch):
    """What is left of it could read as a whole one."""
    tail = start_line(id="a", cmd="cut") + b"\n" + start_line(id="b", cmd="whole") + b"\n"
    tail = tail if len(tail) % 2 == 0 else tail[:-1] + b" \n"
    monkeypatch.setattr(work_registry, "MAX_BYTES", len(tail) // 2)
    registry().write_bytes(b"x" * 1_000 + tail)
    assert [e["cmd"] for e in work_registry.entries(1000.0)] == ["whole"]


def test_only_a_line_that_could_be_an_object_is_parsed(monkeypatch):
    registry().write_bytes(b"\n\ngarbage\n[1]\n" + start_line() + b"\n")
    parsed, real = [], json.loads
    monkeypatch.setattr(work_registry.json, "loads", lambda raw: parsed.append(raw) or real(raw))
    assert len(work_registry.entries(1000.0)) == 1
    assert parsed == [start_line()]


@pytest.mark.parametrize("start, end, listed", [
    (1300.0, None, True), (1300.5, None, False), (1e300, None, False),
    (1000.0, 1300.0, True), (1000.0, 1300.5, False), (1300.5, 1000.0, False)])
def test_a_time_in_the_future_is_believed_for_five_minutes_only(start, end, listed):
    raw = start_line(at=start) + b"\n"
    if end is not None:
        raw += json.dumps({"kind": "end", "id": "a", "at": end}).encode() + b"\n"
    registry().write_bytes(raw)
    assert len(work_registry.entries(1000.0)) == listed


def test_a_directory_in_the_registrys_place_costs_nothing(tmp_path):
    registry().mkdir()
    ran = []
    with work_registry.running("check", tmp_path, lock=LOCK):
        ran.append(1)
    assert ran == [1] and work_registry.entries(1000.0) == [] and list(registry().iterdir()) == []


def test_a_named_pipe_in_the_registrys_place_is_never_opened(monkeypatch):
    path, real_stat, opened = registry(), os.stat, []

    def fake_stat(p, *args, **kwargs):
        if os.fspath(p) == os.fspath(path):
            return os.stat_result((stat.S_IFIFO | 0o600, 0, 0, 1, 0, 0, 10**9, 0, 0, 0))
        return real_stat(p, *args, **kwargs)

    def never(*args, **kwargs):
        opened.append(args)
        raise OSError("opened")
    monkeypatch.setattr(work_registry.os, "stat", fake_stat)
    monkeypatch.setattr(work_registry.os, "open", never)
    monkeypatch.setattr(work_registry, "open", never, raising=False)
    monkeypatch.setattr(Path, "read_bytes", never)
    ran = []
    with work_registry.running("check", None, lock=LOCK):
        ran.append(1)
    assert ran == [1] and work_registry.entries(1000.0) == [] and opened == []


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="named pipes in the file system")
def test_a_real_named_pipe_does_not_hold_up_a_command(tmp_path, checkout_env):
    """In a child with a time limit: opening one waits for somebody at the other end."""
    os.mkfifo(registry())
    got = subprocess.run([sys.executable, "-P", "-c",
                          "from pathlib import Path\n"
                          "from aramid import work_registry as w\n"
                          "with w.running('check', None, lock=Path('x')):\n"
                          "    print('ran', w.entries(1000.0))\n"],
                         env=checkout_env, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert (got.returncode, got.stdout.strip(), got.stderr) == (0, "ran []", "")


def test_a_line_appended_during_the_rewrite_is_not_lost(monkeypatch):
    monkeypatch.setattr(work_registry, "MAX_BYTES", 1_000)
    path = registry()
    before = b"garbage\n" * 200 + start_line() + b"\n"
    path.write_bytes(before)
    late, real = start_line(id="late") + b"\n", work_registry._needed

    def needed(data, now):
        with open(path, "ab") as f:
            f.write(late)
        return real(data, now)
    monkeypatch.setattr(work_registry, "_needed", needed)
    work_registry._prune(1000.0)
    assert path.read_bytes() == before + late
    assert [p.name for p in path.parent.iterdir()] == [work_registry.FILE]


@pytest.mark.parametrize("name", ["{file}.{pid}.tmp", "{file}.chosen.tmp"])
def test_a_link_in_the_place_of_the_rewritten_file_is_not_followed(tmp_path, clock, monkeypatch, name):
    """The first is a name that could be guessed, the second is the very one that will be used."""
    monkeypatch.setattr(work_registry, "MAX_BYTES", 1_000)
    monkeypatch.setattr(work_registry.secrets, "token_hex", lambda n: "chosen")
    other = tmp_path / "other"
    other.write_bytes(b"precious")
    path = registry()
    path.write_bytes(b"garbage\n" * 200 + start_line() + b"\n")
    planted = path.with_name(name.format(file=work_registry.FILE, pid=os.getpid()))
    try:
        planted.symlink_to(other)
    except OSError:
        pytest.skip("this user cannot make links")
    with work_registry.running("status", None, lock=LOCK):
        pass
    assert other.read_bytes() == b"precious"
    assert planted.is_symlink() and not path.is_symlink()
    assert [e["cmd"] for e in work_registry.entries(1000.0)] == ["check", "status"]


def test_the_rewritten_file_is_made_anew(monkeypatch):
    """Without links, so that it runs for every user: a file that is there is neither used nor removed."""
    monkeypatch.setattr(work_registry, "MAX_BYTES", 1_000)
    monkeypatch.setattr(work_registry.secrets, "token_hex", lambda n: "chosen")
    path = registry()
    before = b"garbage\n" * 200 + start_line() + b"\n"
    path.write_bytes(before)
    planted = path.with_name(f"{work_registry.FILE}.chosen.tmp")
    planted.write_bytes(b"precious")
    with pytest.raises(FileExistsError):
        work_registry._prune(1000.0)
    assert planted.read_bytes() == b"precious" and path.read_bytes() == before


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="named pipes in the file system")
def test_a_named_pipe_put_there_after_the_look_does_not_hold_up_a_command(tmp_path, checkout_env):
    """In a child with a time limit. `_size` answers as it did before the pipe took the file's place."""
    os.mkfifo(registry())
    got = subprocess.run([sys.executable, "-P", "-c",
                          "from pathlib import Path\n"
                          "from aramid import work_registry as w\n"
                          "w._size = lambda: 10**6\n"
                          "with w.running('check', None, lock=Path('x')):\n"
                          "    print('ran', w.entries(1000.0))\n"],
                         env=checkout_env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert (got.returncode, got.stdout.strip(), got.stderr) == (0, "ran []", "")


@pytest.mark.parametrize("count, more", [(5, ""), (6, "; and 1 more"), (5_000, "; and 4995 more")])
def test_only_the_first_five_are_named(count, more):
    who = [{"cmd": "check", "repo": None, "pid": n} for n in range(1, count + 1)]
    assert work_registry.describe(who) == "; ".join(f"check (pid {n})" for n in range(1, 6)) + more


@pytest.mark.parametrize("said", ["", "INFO: No tasks, none at all\r\n", '"' + "x" * 200_000 + '","7"\r\n'],
                         ids=["empty", "no process", "not csv"])
def test_on_windows_a_listing_without_a_process_counts_everyone_as_alive(monkeypatch, said):
    """tasklist is itself a process; and the csv module refuses a field that long."""
    monkeypatch.setattr(work_registry, "_WIN", True)
    monkeypatch.setattr(work_registry.toolpath, "launchable", lambda argv: argv)
    monkeypatch.setattr(work_registry.subprocess, "run",
                        lambda argv, **kw: subprocess.CompletedProcess(argv, 0, said, ""))
    assert work_registry._alive([7, 8]) == {7, 8}


@pytest.mark.parametrize("stop", [KeyboardInterrupt("x"), SystemExit(3)])
def test_a_run_that_is_stopped_is_ended_and_the_stop_goes_on(clock, stop):
    with pytest.raises(type(stop)) as caught:
        with work_registry.running("check", None, lock=LOCK):
            raise stop
    assert caught.value is stop
    assert work_registry.entries(1001.0)[0]["finished"] == 1000.0
