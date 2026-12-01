"""`aramid status` names what triage is carrying toward the threshold
(spec 2026-11-30-triage-carry-design). Whole lines."""
import subprocess
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from aramid import queue
from aramid.commands import status as status_mod
from aramid.commands.triage_cmd import cmd_triage
from aramid.ledger import Ledger

A, B, C = "a" * 40, "b" * 40, "c" * 40
NOW = "2026-11-30T12:00:00+00:00"
THREE_H_AGO = "2026-11-30T08:59:00+00:00"


def _cfg(**triage_keys):
    return SimpleNamespace(triage={"min_score": 40, **triage_keys})


@pytest.fixture
def led(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    yield ledger
    ledger.close()


@pytest.fixture
def head_is(monkeypatch):
    def set_head(sha):
        monkeypatch.setattr(status_mod.gitutil, "rev_sha", lambda root, rev: sha)
    return set_head


def _segment(led, cfg=None):
    return status_mod._carrying_segment("unused-root", cfg or _cfg(), led, now_iso=NOW)


def test_one_carried_code_commit(led, head_is):
    queue.record_triage(led, THREE_H_AGO, A, B, 25, False, ["src/x.py"])
    head_is(B)
    assert _segment(led) == "carrying 1 commit(s), score 25 of 40, oldest 3h"
    assert status_mod._queue_lines(led, carrying=_segment(led)) == [
        "queue: empty | carrying 1 commit(s), score 25 of 40, oldest 3h | "
        "0 drained | 0 expired"]


def test_with_no_min_score_configured_the_segment_names_40(led, head_is):
    queue.record_triage(led, THREE_H_AGO, A, B, 25, False, ["src/x.py"])
    head_is(B)
    assert _segment(led, SimpleNamespace(triage={})) == \
        "carrying 1 commit(s), score 25 of 40, oldest 3h"


def test_two_carried_commits_sum(led, head_is):
    queue.record_triage(led, THREE_H_AGO, A, B, 10, False, ["src/x.py"])
    queue.record_triage(led, NOW, B, C, 25, False, ["tests/unit/test_x.py"])
    head_is(C)
    assert _segment(led) == "carrying 2 commit(s), score 35 of 40, oldest 3h"


def test_a_run_of_prose_is_not_shown(led, head_is):
    queue.record_triage(led, THREE_H_AGO, A, B, 20, False, ["docs/a.md"])
    head_is(B)
    assert _segment(led) is None


def test_nothing_carried_leaves_both_old_shapes_alone(led, head_is):
    head_is(B)
    assert _segment(led) is None
    assert status_mod._queue_lines(led, carrying=None) == ["queue: empty"]
    assert status_mod._queue_lines(led) == ["queue: empty"]
    item = queue.enqueue(led, NOW, A, B, 70, ["x"])
    queue.mark_drained(led, item.id, "run", NOW, head=B)
    assert status_mod._queue_lines(led, carrying=None) == [
        "queue: empty | 1 drained | 0 expired"]


def test_carrying_sits_between_the_queued_item_and_the_counts(led):
    at = (datetime.now(timezone.utc) - timedelta(hours=2, minutes=5)).isoformat()
    queue.enqueue(led, at, A, B, 70, ["why"])
    assert status_mod._queue_lines(led, carrying="carrying 1 commit(s), score 20 of 40, oldest 0h") == [
        "queue: 1 queued (score 70, 2h old) | carrying 1 commit(s), score 20 of 40, "
        "oldest 0h | 0 drained | 0 expired",
        "  why"]


def test_carry_off_shows_nothing(led, head_is):
    queue.record_triage(led, THREE_H_AGO, A, B, 25, False, ["src/x.py"])
    head_is(B)
    assert _segment(led, _cfg(carry=False)) is None


def test_an_unreadable_head_shows_nothing(led, head_is):
    queue.record_triage(led, THREE_H_AGO, A, B, 25, False, ["src/x.py"])
    head_is(None)
    assert _segment(led) is None


def test_a_failure_reading_the_run_shows_nothing(led, head_is, monkeypatch):
    queue.record_triage(led, THREE_H_AGO, A, B, 25, False, ["src/x.py"])
    head_is(B)

    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(status_mod.triage, "current_run", broken)
    assert _segment(led) is None


def test_status_prints_the_carrying_line_for_a_real_repo(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(status_mod.config_mod, "_user_config_path",
                        lambda: tmp_path / "no-user-config" / "config.toml")
    r = tmp_path / "r"
    r.mkdir()

    def git(*a):
        subprocess.run(["git", *a], cwd=r, check=True, capture_output=True, text=True)
    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@t")
    git("config", "user.name", "t")
    for name, body in (("README.md", "x\n"), ("src/util.py", "def f():\n    return 1\n")):
        (r / name).parent.mkdir(parents=True, exist_ok=True)
        (r / name).write_text(body, encoding="utf-8")
        git("add", name)
        git("commit", "-m", name)
    assert cmd_triage(r, "HEAD") == 0
    capsys.readouterr()

    status_mod.cmd_status(r)

    out = capsys.readouterr().out.splitlines()
    assert ("queue: empty | carrying 1 commit(s), score 20 of 40, oldest 0h | "
            "0 drained | 0 expired") in out, out
