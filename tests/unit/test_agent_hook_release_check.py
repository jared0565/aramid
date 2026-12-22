"""The background session-start check (update notice plan, Task 8): the
`release-check` event looks for a release each time a session opens and hands
the session any line the blocking hook could not have had. It would end its
own process after `RELEASE_CHECK_LIMIT_S`, and disarms that on every way out."""
import json
import os
import subprocess
import threading

import pytest

from aramid import release_check, update_lines
from aramid.commands import agent_hook


class Timer:
    """Stands in for `threading.Timer` in every test of this file."""
    made = []

    def __init__(self, seconds, fn, args):
        self.seconds, self.fn, self.args, self.started, self.cancelled = seconds, fn, args, False, False
        Timer.made.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True


@pytest.fixture(autouse=True)
def _no_real_timer(monkeypatch):
    Timer.made = []
    monkeypatch.setattr(threading, "Timer", Timer)
    yield
    assert all(t.cancelled for t in Timer.made), "a timer that ends the process was left armed"


def _repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
              ["config", "user.name", "t"]):
        subprocess.run(["git", *a], cwd=r, check=True, capture_output=True)
    (r / "aramid.toml").write_text("schema_version = 1\n", encoding="utf-8")
    (r / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=r, check=True,
                   capture_output=True)
    return r


@pytest.fixture
def onboarded_repo(tmp_path):
    return _repo(tmp_path)


def test_news_the_blocking_hook_could_not_have_is_handed_to_the_session(onboarded_repo, monkeypatch, capsys):
    answers = iter([["aramid: OLD"], ["aramid: OLD", "aramid: UPDATE-LINE"]])
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: next(answers))
    monkeypatch.setattr(release_check, "refresh", lambda **k: None)
    assert agent_hook.cmd_agent_hook("release-check", onboarded_repo) == 0
    assert json.loads(capsys.readouterr().out) == {"hookSpecificOutput": {
        "hookEventName": "SessionStart", "additionalContext": "aramid: UPDATE-LINE"}}


def test_nothing_new_prints_nothing(onboarded_repo, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: ["aramid: SAME"])
    monkeypatch.setattr(release_check, "refresh", lambda **k: None)
    assert agent_hook.cmd_agent_hook("release-check", onboarded_repo) == 0
    assert capsys.readouterr().out == ""


def test_any_failure_is_silent(onboarded_repo, monkeypatch, capsys):
    monkeypatch.setattr(release_check, "refresh", lambda **k: 1 / 0)
    assert agent_hook.cmd_agent_hook("release-check", onboarded_repo) == 0
    assert capsys.readouterr().out == ""


def test_it_would_end_itself_after_thirty_seconds_and_disarms_that_when_it_is_done(onboarded_repo, monkeypatch):
    armed_during = []
    monkeypatch.setattr(release_check, "refresh",
                        lambda **k: armed_during.append((Timer.made[0].started, Timer.made[0].cancelled)))
    agent_hook.cmd_agent_hook("release-check", onboarded_repo)
    (timer,) = Timer.made
    assert (timer.seconds, timer.fn, timer.args, timer.daemon) == (30, os._exit, (0,), True)
    assert armed_during == [(True, False)] and timer.cancelled


def test_the_timer_is_disarmed_when_the_check_raises(onboarded_repo, monkeypatch):
    monkeypatch.setattr(release_check, "refresh", lambda **k: 1 / 0)
    assert agent_hook.cmd_agent_hook("release-check", onboarded_repo) == 0
    assert [t.cancelled for t in Timer.made] == [True]


def test_it_asks_at_most_once_an_hour_and_compares_the_background_lines(onboarded_repo, monkeypatch):
    """Added beside the brief's tests: an interval of 0 would ask the network at
    every session start, and both sides of the comparison must be worked out
    the way the background hook works them out, or a line only the blocking
    hook shows would differ between them for a reason that is not news."""
    refreshes, asked = [], []
    monkeypatch.setattr(release_check, "refresh", lambda **k: refreshes.append(k))
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: asked.append(k) or [])
    assert agent_hook.cmd_agent_hook("release-check", onboarded_repo) == 0
    assert [k["min_interval_s"] for k in refreshes] == [release_check.AUTO_INTERVAL_S]
    assert [k["background"] for k in asked] == [True, True]


def test_outside_an_onboarded_repo_it_does_nothing(tmp_path, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(release_check, "refresh", lambda **k: calls.append(k))
    monkeypatch.chdir(tmp_path)                       # with no root given the hook looks from where it runs
    assert agent_hook.cmd_agent_hook("release-check", tmp_path) == 0
    assert agent_hook.cmd_agent_hook("release-check", None) == 0
    assert capsys.readouterr().out == "" and calls == []
