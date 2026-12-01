"""The drain task's priority. Task Scheduler registers a task at priority 7
(below normal) unless told otherwise, and every consumer subprocess inherits
it. Measured 2026-12-01 on pivot-parlor at 2bf2936, `npm test` in a throwaway
worktree, ten runs: at priority 7 (two task runs and the real drain) it
failed every time, with 14, 19 and 25 tests past the runner's 5 s default
and 1,122 to 1,633 s of test time; at normal priority (shell, or a task at
4) it passed five times of seven in 270 to 735 s, with 2 and 5 such tests
in the other two."""
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from aramid.commands import schedule, status

NOTE = ("it runs at below-normal priority (7), which slows every test run the drain "
        "starts; re-run `aramid schedule install`")


def _settings(xml: str) -> str:
    return re.search(r"<Settings>(.*?)</Settings>", xml, re.S).group(1)


def test_install_writes_normal_priority_into_the_task_settings():
    xml = schedule.render_task_xml(Path("C:/py/python.exe"), 4, "2026-07-13T00:00:00")
    assert re.findall(r"<Priority>([^<]*)</Priority>", xml) == ["4"]
    assert "<Priority>4</Priority>" in _settings(xml)
    assert schedule.TASK_PRIORITY == 4


def _xml(settings: str) -> str:
    return f"<Task><Settings>{settings}</Settings></Task>"


def test_a_task_with_no_priority_element_has_the_scheduler_default_of_7():
    # What `schtasks /Query /XML` prints for a task registered without one
    # (the live aramid-drain task, 2026-12-01): no <Priority> at all.
    assert schedule.stale_priority_note(
        _xml("<ExecutionTimeLimit>PT3H55M</ExecutionTimeLimit>")) == NOTE


def test_a_task_at_7_or_lower_priority_is_named_with_its_own_number():
    assert schedule.stale_priority_note(_xml("<Priority>7</Priority>")) == NOTE
    assert schedule.stale_priority_note(_xml("<Priority> 9 </Priority>")) == NOTE.replace(
        "(7)", "(9)")


def test_a_task_at_normal_priority_or_above_says_nothing():
    for value in ("4", "5", "6", "2", "0"):
        assert schedule.stale_priority_note(_xml(f"<Priority>{value}</Priority>")) is None, value


def test_an_unreadable_task_says_nothing_about_priority():
    for xml in ("", "<Task/>", _xml("<Priority>fast</Priority>")):
        assert schedule.stale_priority_note(xml) is None, xml


def test_a_priority_outside_settings_is_not_the_tasks():
    assert schedule.stale_priority_note(
        "<Task><Priority>4</Priority><Settings></Settings></Task>") == NOTE


def _answer(monkeypatch, xml):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: SimpleNamespace(returncode=0, stdout=xml))


def _task(interval, limit, priority=""):
    return ("<Task><Triggers><TimeTrigger><Repetition>"
            f"<Interval>{interval}</Interval></Repetition></TimeTrigger></Triggers>"
            f"<Settings><ExecutionTimeLimit>{limit}</ExecutionTimeLimit>{priority}"
            "</Settings></Task>")


def test_status_names_a_task_installed_before_the_priority_was_set(monkeypatch):
    _answer(monkeypatch, _task("PT4H", "PT3H55M"))
    assert status._scheduled_drain_line() == f"scheduled drain: installed -- {NOTE}"


def test_status_says_nothing_once_the_task_is_reinstalled(monkeypatch):
    _answer(monkeypatch, _task("PT4H", "PT3H55M", "<Priority>4</Priority>"))
    assert status._scheduled_drain_line() == "scheduled drain: installed"


def test_status_gives_both_notes_when_the_limit_is_stale_too(monkeypatch):
    _answer(monkeypatch, _task("PT4H", "PT1H"))
    assert status._scheduled_drain_line() == (
        "scheduled drain: installed -- its time limit PT1H predates the drain's own "
        "deadline; re-run `aramid schedule install` (limit should be PT3H55M); " + NOTE)


def test_what_install_renders_reads_back_with_no_note_of_either_kind(monkeypatch):
    _answer(monkeypatch, schedule.render_task_xml(Path("C:/py/python.exe"), 4,
                                                  "2026-07-13T00:00:00"))
    assert status._scheduled_drain_line() == "scheduled drain: installed"
