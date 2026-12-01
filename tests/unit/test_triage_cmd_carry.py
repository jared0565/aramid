"""`aramid triage` says what it is carrying, and `--queue-carried` queues it
on request (spec 2026-11-30-triage-carry-design). Real temp git repos; whole
output lines."""
import subprocess
from pathlib import Path

from aramid import queue
from aramid.commands.triage_cmd import cmd_triage
from aramid.ledger import Ledger


def _git(root, *a):
    return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True,
                          text=True).stdout.strip()


def _repo(tmp_path) -> Path:
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    _commit(r, "README.md", "x\n", "base")
    return r


def _commit(root, name, content, msg) -> str:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(content, encoding="utf-8")
    _git(root, "add", name)
    _git(root, "commit", "-m", msg)
    return _git(root, "rev-parse", "HEAD")


def _queued(r):
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        return [i for i in queue.materialize_queue(led.events()).values()
                if i.state == queue.QUEUED]
    finally:
        led.close()


def _lines(capsys):
    return capsys.readouterr().out.splitlines()


def test_a_carried_code_commit_is_named_on_the_triage_line(tmp_path, capsys):
    r = _repo(tmp_path)
    head = _commit(r, "src/util.py", "def f():\n    return 1\n", "small")
    assert cmd_triage(r, "HEAD") == 0
    assert _lines(capsys) == [
        f"aramid triage: {head[:7]} score 20 (below threshold; carrying 20 of 40 over "
        f"1 commit(s)); novelty: 1 unseen path(s) incl. src/util.py"]


def test_a_prose_commit_under_the_threshold_reads_as_before(tmp_path, capsys):
    r = _repo(tmp_path)
    head = _commit(r, "docs/notes.md", "hello\n", "notes")
    assert cmd_triage(r, "HEAD") == 0
    assert _lines(capsys) == [
        f"aramid triage: {head[:7]} score 20 (below threshold); "
        f"novelty: 1 unseen path(s) incl. docs/notes.md"]


def test_queue_carried_queues_the_run_and_says_what_it_covers(tmp_path, capsys):
    r = _repo(tmp_path)
    base = _git(r, "rev-parse", "HEAD")
    _commit(r, "src/util.py", "def f():\n    return 1\n", "small")
    cmd_triage(r, "HEAD")
    head = _commit(r, "src/util.py", "def f():\n    return 2\n", "smaller")
    cmd_triage(r, "HEAD")
    assert _queued(r) == []
    capsys.readouterr()

    assert cmd_triage(r, queue_carried=True) == 0

    assert _lines(capsys) == [
        f"aramid triage: queued {base[:12]}..{head[:12]}: 2 commit(s) carried, score 40"]
    (item,) = _queued(r)
    assert (item.base, item.head, item.score) == (base, head, 40)
    assert item.reasons == ("carried: 2 commit(s) under the threshold, queued on request",)


def test_queue_carried_queues_a_run_of_tests_only(tmp_path, capsys):
    r = _repo(tmp_path)
    head = _commit(r, "tests/test_util.py", "def test_f():\n    assert True\n", "a test")
    cmd_triage(r, "HEAD")
    capsys.readouterr()
    assert cmd_triage(r, queue_carried=True) == 0
    (item,) = _queued(r)
    assert item.head == head


def test_queue_carried_twice_says_nothing_carried_the_second_time(tmp_path, capsys):
    r = _repo(tmp_path)
    _commit(r, "src/util.py", "def f():\n    return 1\n", "small")
    cmd_triage(r, "HEAD")
    cmd_triage(r, queue_carried=True)
    capsys.readouterr()
    assert cmd_triage(r, queue_carried=True) == 0
    assert _lines(capsys) == ["aramid triage: nothing carried"]
    assert len(_queued(r)) == 1


def test_queue_carried_with_no_triage_row_for_head_says_nothing_carried(tmp_path, capsys):
    r = _repo(tmp_path)                       # HEAD was never triaged
    assert cmd_triage(r, queue_carried=True) == 0
    assert _lines(capsys) == ["aramid triage: nothing carried"]
    assert _queued(r) == []


def test_queue_carried_joins_an_item_that_is_already_queued(tmp_path, capsys):
    r = _repo(tmp_path)
    base = _git(r, "rev-parse", "HEAD")
    _commit(r, "src/auth/login.py", "def f(x):\n    exec(x)\n", "risky")
    cmd_triage(r, "HEAD")
    assert len(_queued(r)) == 1
    head = _commit(r, "docs/notes.md", "hello\n", "notes")      # prose: carried, not joined
    cmd_triage(r, "HEAD")
    assert _queued(r)[0].head != head
    capsys.readouterr()

    assert cmd_triage(r, queue_carried=True) == 0

    (item,) = _queued(r)
    assert (item.base, item.head) == (base, head)
    assert _lines(capsys) == [
        f"aramid triage: queued {base[:12]}..{head[:12]}: 1 commit(s) carried, "
        f"score {item.score}"]


def test_with_no_min_score_configured_the_triage_line_names_40(tmp_path):
    from types import SimpleNamespace

    from aramid.commands import triage_cmd
    led = Ledger(tmp_path / "l.db")
    try:
        queue.record_triage(led, triage_cmd._now(), "a" * 40, "b" * 40, 25, False, ["src/x.py"])
        state = triage_cmd._state(tmp_path, SimpleNamespace(triage={}), led, "b" * 40, False)
    finally:
        led.close()
    assert state == "below threshold; carrying 25 of 40 over 1 commit(s)"


def test_queue_carried_outside_a_repository_is_an_engine_error(tmp_path, capsys):
    assert cmd_triage(tmp_path / "nowhere", queue_carried=True) == 3
