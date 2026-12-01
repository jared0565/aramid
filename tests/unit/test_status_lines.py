"""`aramid status`'s line renderers at unit scope on a real tmp ledger: the
aging count, the bake-day and per-rule lines, the queue line for a single
queued item, and the command's two engine-error exits.

The drain confirms a mutant against the unit suite alone, and eight of this
module's generator mutants sat on lines the unit suite never executed --
the aging increment, the bake day's `+ 1`, the per-rule hit increment and
the (-count, rule) sort key, the first queued item, both `return 3`s:
tests/integration/test_status*.py cover them and the drain never runs that
directory."""
import uuid
from datetime import date, datetime, timedelta, timezone

from aramid import config as config_mod
from aramid import queue as queue_mod
from aramid.commands import status
from aramid.ledger import Ledger
from aramid.models import Event, EventType


def _ledger(tmp_path):
    return Ledger(tmp_path / ".aramid" / "ledger.db")


def _detect(led, fid, at, tool="semgrep", rule="r"):
    led.append(Event(EventType.FINDING_DETECTED, uuid.uuid4().hex, at, finding_id=fid,
                     payload={"tool": tool, "rule": rule, "file": "a.py", "verdict": "warn",
                              "severity": "high", "line": 1, "message": "m",
                              "evidence": "", "historical": False}))


def _iso(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


# ------------------------------------------------------------- _aging_line --

def test_aging_line_counts_only_open_findings_past_the_window(tmp_path):
    led = _ledger(tmp_path)
    try:
        _detect(led, "a" * 64, _iso(status._AGING_DAYS + 5))          # old and open
        _detect(led, "b" * 64, _iso(status._AGING_DAYS + 5))          # old but fixed
        led.append(Event(EventType.FINDING_RESOLVED, uuid.uuid4().hex, _iso(1),
                         finding_id="b" * 64))
        _detect(led, "c" * 64, _iso(status._AGING_DAYS - 1))          # young
        state = led.open_findings()
        assert status._aging_line(led, state) == \
            f"aging: 1 finding(s) open > {status._AGING_DAYS}d"
    finally:
        led.close()


# -------------------------------------------------------------- _bake_lines --

def _cfg(**over):
    base = dict(schema_version=1, semgrep_block_armed=False, bake_started=None,
                ignore_paths=[], test_command=None, timeouts={},
                block_rules={}, triage={}, drain={}, pack={}, llm={}, mutation={},
                shadow={}, fuzz={}, js_mutation={})
    base.update(over)
    fields = {f for f in config_mod.Config.__dataclass_fields__}
    return config_mod.Config(**{k: v for k, v in base.items() if k in fields})


def test_aging_line_sets_aside_findings_that_carry_a_suppression_entry(tmp_path):
    """A suppression entry in the tracked file is a decision about the
    finding, so an open row that carries one is not waiting for anyone:
    counting it as aging left `aging: 3` on this repo for a month with
    nothing to do about it (2026-09-16). Suppressed rows past the window
    are set aside and counted in a tail; the base form is unchanged when
    none are."""
    led = _ledger(tmp_path)
    try:
        _detect(led, "a" * 64, _iso(status._AGING_DAYS + 5))   # old, open, suppressed
        _detect(led, "b" * 64, _iso(status._AGING_DAYS + 5))   # old, open, not suppressed
        _detect(led, "c" * 64, _iso(status._AGING_DAYS - 1))   # young, suppressed: not counted anywhere
        state = led.open_findings()
        assert status._aging_line(led, state, suppressed={"a" * 64, "c" * 64}) == \
            f"aging: 1 finding(s) open > {status._AGING_DAYS}d, 1 suppressed"
        assert status._aging_line(led, state, suppressed={"a" * 64, "b" * 64}) == \
            f"aging: 0 finding(s) open > {status._AGING_DAYS}d, 2 suppressed"
        assert status._aging_line(led, state, suppressed=set()) == \
            f"aging: 2 finding(s) open > {status._AGING_DAYS}d"
        assert status._aging_line(led, state) == \
            f"aging: 2 finding(s) open > {status._AGING_DAYS}d", "the default sets nothing aside"
    finally:
        led.close()


def test_suppressed_ids_reads_the_tracked_file_and_reads_empty_when_it_is_unreadable(tmp_path):
    """The set the aging line sets aside comes from `.aramid-suppressions.toml`
    at the root, the same file `ledger filter` tags rows from. A missing or
    malformed file reads as no suppressions, so the count stays conservative
    (everything aged is counted) rather than the command failing."""
    assert status._suppressed_ids(tmp_path) == set()
    (tmp_path / ".aramid-suppressions.toml").write_text(
        '[[suppress]]\nid = "%s"\ntool = "semgrep"\nrule = "r"\npath = "a.py"\n'
        'reason = "reviewed"\n' % ("a" * 64), encoding="utf-8")
    assert status._suppressed_ids(tmp_path) == {"a" * 64}
    (tmp_path / ".aramid-suppressions.toml").write_text("[[suppress\n", encoding="utf-8")
    assert status._suppressed_ids(tmp_path) == set()


def test_bake_lines_day_count_and_per_rule_hits_sorted_by_count_then_name():
    today = date.today().isoformat()
    state = {"1": {"tool": "semgrep", "rule": "z-rule"},
             "2": {"tool": "semgrep", "rule": "a-rule"},
             "3": {"tool": "semgrep", "rule": "m-rule"},
             "4": {"tool": "semgrep", "rule": "m-rule"},
             "5": {"tool": "ruff", "rule": "F401"}}
    assert status._bake_lines(_cfg(bake_started=today), state) == [
        "bake in progress, day 1",
        "semgrep per-rule hit counts (demote noisy rules before `aramid arm`):",
        "  m-rule: 2",
        "  a-rule: 1",
        "  z-rule: 1"]
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    assert status._bake_lines(_cfg(bake_started=week_ago), {}) == ["bake in progress, day 8"]
    assert status._bake_lines(_cfg(bake_started="last tuesday"), {}) == [
        "bake in progress, day ? (unparseable bake_started in aramid.toml)"]
    assert status._bake_lines(_cfg(), {}) == [
        "bake in progress, day ? (bake_started not set in aramid.toml)"]
    assert status._bake_lines(_cfg(semgrep_block_armed=True, bake_started=today), state) == []


# ------------------------------------------------------------- _queue_lines --

def test_queue_line_describes_the_single_queued_item(tmp_path):
    led = _ledger(tmp_path)
    try:
        assert status._queue_lines(led) == ["queue: empty"]
        # 100 whole hours: `// 3600` reads 100h and the derive's `// 3601`
        # would read 99h (a 5h30m age floored the same under both)
        at = (datetime.now(timezone.utc) - timedelta(hours=100)).isoformat()
        queue_mod.enqueue(led, at, "a" * 40, "b" * 40, 75,
                          ["security-path: src/auth.py", "novelty: 1 unseen path(s)"])
        assert status._queue_lines(led) == [
            "queue: 1 queued (score 75, 100h old) | 0 drained | 0 expired",
            "  novelty: 1 unseen path(s)",
            "  security-path: src/auth.py"]
    finally:
        led.close()


# --------------------------------------------------------------- cmd_status --

def test_status_exits_3_on_an_unparseable_config(tmp_path, capsys):
    (tmp_path / "aramid.toml").write_text("this is = not = toml\n", encoding="utf-8")
    assert status.cmd_status(tmp_path) == 3
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("aramid: status: engine error: ")


def test_status_exits_3_when_the_report_itself_fails(tmp_path, capsys, monkeypatch):
    def boom(self):
        raise RuntimeError("ledger torn")
    monkeypatch.setattr(Ledger, "open_findings", boom)
    assert status.cmd_status(tmp_path) == 3
    assert capsys.readouterr() == ("", "aramid: status: engine error: ledger torn\n")


def test_aging_line_excludes_a_finding_at_exactly_the_window(tmp_path):
    """`> _AGING_DAYS`, not `>=`: a finding detected the window's own
    number of days ago (plus an hour, so the day count is exact) is not
    yet aged. And the open test is `!= "open"`: a fixed one that old is
    not counted either way."""
    led = _ledger(tmp_path)
    try:
        at = (datetime.now(timezone.utc) - timedelta(days=status._AGING_DAYS, hours=1)).isoformat()
        _detect(led, "a" * 64, at)
        _detect(led, "b" * 64, _iso(status._AGING_DAYS + 5))
        led.append(Event(EventType.FINDING_RESOLVED, uuid.uuid4().hex, _iso(1),
                         finding_id="b" * 64))
        assert status._aging_line(led, led.open_findings()) == \
            f"aging: 0 finding(s) open > {status._AGING_DAYS}d"
        _detect(led, "c" * 64, _iso(status._AGING_DAYS + 1))
        assert status._aging_line(led, led.open_findings()) == \
            f"aging: 1 finding(s) open > {status._AGING_DAYS}d"
    finally:
        led.close()


def test_queue_lines_count_drained_and_expired_items_and_age_in_whole_hours(tmp_path):
    """The empty-queue line names the drained and expired counts whenever
    either is non-zero (`or`), one per item; a queued item's age is its
    seconds floored to hours (`// 3600`: 2h and 59 minutes reads 2h)."""
    led = _ledger(tmp_path)
    try:
        old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
        queue_mod.enqueue(led, old, "a" * 40, "b" * 40, 60, ["r"])
        assert len(queue_mod.expire_stale(led, _iso(0), 30)) == 1
        assert status._queue_lines(led) == ["queue: empty | 0 drained | 1 expired"], \
            "one count alone is enough for the counted line (the derive drew or -> and)"
        drained = queue_mod.enqueue(led, _iso(3), "c" * 40, "d" * 40, 60, ["r"])
        queue_mod.mark_drained(led, drained.id, uuid.uuid4().hex, _iso(2))
        assert status._queue_lines(led) == ["queue: empty | 1 drained | 1 expired"]

        at = (datetime.now(timezone.utc) - timedelta(hours=2, minutes=59)).isoformat()
        queue_mod.enqueue(led, at, "e" * 40, "f" * 40, 75, ["security-path: src/auth.py"])
        assert status._queue_lines(led) == [
            "queue: 1 queued (score 75, 2h old) | 1 drained | 1 expired",
            "  security-path: src/auth.py"]
    finally:
        led.close()


def test_scheduled_drain_line_probes_schtasks_on_windows_and_the_crontab_elsewhere(monkeypatch):
    """Both platform branches, faked at their seam, so the line's two
    comparisons run on every CI leg."""
    import subprocess
    import sys
    from types import SimpleNamespace

    from aramid import toolpath
    from aramid.commands import schedule as schedule_mod
    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: calls.append(argv) or SimpleNamespace(returncode=0))
    assert status._scheduled_drain_line() == "scheduled drain: installed"
    assert calls == [toolpath.launchable(schedule_mod._query_xml_argv())]
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: SimpleNamespace(returncode=1))
    assert status._scheduled_drain_line() == "scheduled drain: not installed"

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0))
    monkeypatch.setattr(schedule_mod, "_read_crontab",
                        lambda: "0 3 * * * /x/backup.sh\n"
                                f"0 */4 * * * aramid {schedule_mod.CRON_MARKER}\n")
    assert status._scheduled_drain_line() == "scheduled drain: installed"
    monkeypatch.setattr(schedule_mod, "_read_crontab", lambda: "0 3 * * * /x/backup.sh\n")
    assert status._scheduled_drain_line() == "scheduled drain: not installed"


def _task_xml(interval, limit):
    """What `schtasks /Query /XML` printed for the live task, trimmed to the
    two elements the line reads, at the priority install writes today (the
    priority note has its own tests). Task Scheduler normalises a duration when
    it stores it: PT235M registered reads back PT3H55M (measured
    2026-09-28 on a disabled throwaway task)."""
    return ("<Task><Triggers><TimeTrigger><Repetition>"
            f"<Interval>{interval}</Interval></Repetition></TimeTrigger></Triggers>"
            f"<Settings><ExecutionTimeLimit>{limit}</ExecutionTimeLimit>"
            "<Priority>4</Priority></Settings></Task>")


def test_scheduled_drain_line_names_a_task_installed_before_its_time_limit_was_fixed(monkeypatch):
    """FN-14. A task registered by 0.19.0 or earlier keeps its PT1H limit --
    the drain is killed at the hour, recording nothing -- until the user
    re-runs `schedule install`. The fix does not reach them unless
    something says so. Read against the task's OWN interval, since the
    config it was installed from may not be this repo's; unreadable
    elements say nothing rather than guess."""
    import subprocess
    import sys
    from types import SimpleNamespace

    monkeypatch.setattr(sys, "platform", "win32")

    def answer(xml):
        monkeypatch.setattr(subprocess, "run",
                            lambda argv, **kw: SimpleNamespace(returncode=0, stdout=xml))

    answer(_task_xml("PT4H", "PT1H"))
    assert status._scheduled_drain_line() == (
        "scheduled drain: installed -- its time limit PT1H predates the drain's own "
        "deadline; re-run `aramid schedule install` (limit should be PT3H55M)")
    answer(_task_xml("PT4H", "PT3H55M"))
    assert status._scheduled_drain_line() == "scheduled drain: installed"
    answer(_task_xml("PT4H", "PT235M"))
    assert status._scheduled_drain_line() == "scheduled drain: installed"
    answer(_task_xml("PT6H", "PT3H55M"))
    assert status._scheduled_drain_line().endswith("(limit should be PT5H55M)")
    for unreadable in ("", "<Task/>", _task_xml("PT4H", "soon"), _task_xml("P1W", "PT1H")):
        answer(unreadable)
        assert status._scheduled_drain_line() == "scheduled drain: installed", unreadable


# What `schtasks /Query /TN aramid-drain /XML` printed on 2026-11-20 for the
# live task after something had disabled it (only the user SID replaced).
# Task Scheduler writes <Enabled>false</Enabled> into <Settings> and leaves
# the trigger's own <Enabled> out. The XML `schedule install` registers has
# <Enabled>true</Enabled> INSIDE <TimeTrigger>, so a read of the first
# <Enabled> in the document would call a disabled task enabled.
_DISABLED_TASK_XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>aramid: scheduled queue drain (zero-token triage consumers)</Description>
    <URI>\\aramid-drain</URI>
  </RegistrationInfo>
  <Principals>
    <Principal id="Author">
      <UserId>S-1-5-21-0-0-0-1001</UserId>
      <LogonType>InteractiveToken</LogonType>
    </Principal>
  </Principals>
  <Settings>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <Enabled>false</Enabled>
    <ExecutionTimeLimit>PT3H55M</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <StartWhenAvailable>true</StartWhenAvailable>
    <IdleSettings>
      <StopOnIdleEnd>true</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
  </Settings>
  <Triggers>
    <TimeTrigger>
      <StartBoundary>2026-09-28T15:00:00</StartBoundary>
      <Repetition>
        <Interval>PT4H</Interval>
      </Repetition>
    </TimeTrigger>
  </Triggers>
  <Actions Context="Author">
    <Exec>
      <Command>C:\\Python314\\python.exe</Command>
      <Arguments>-P -m aramid drain --all</Arguments>
    </Exec>
  </Actions>
</Task>"""

_DISABLED_LINE = ("scheduled drain: installed but DISABLED -- no drain runs until it "
                  "is re-enabled; ")


def test_scheduled_drain_line_says_disabled_when_the_task_or_its_cron_line_is_off(monkeypatch):
    """2026-11-20: the task had been disabled for 12 hours -- the 23Z, 03Z
    and 07Z drains never ran -- while this line said `installed`, because a
    successful query was all it asked. On POSIX a crontab line commented
    out to stop the drain still carries CRON_MARKER, and read the same way.
    Each platform's hint is the command that turns it back on without
    changing anything else: `/change /enable` keeps the task's interval and
    limit; install replaces the commented line (strip-then-append)."""
    import subprocess
    import sys
    from pathlib import Path
    from types import SimpleNamespace

    from aramid.commands import schedule as schedule_mod

    monkeypatch.setattr(sys, "platform", "win32")

    def answer(xml):
        monkeypatch.setattr(subprocess, "run",
                            lambda argv, **kw: SimpleNamespace(returncode=0, stdout=xml))

    # That task had no <Priority> either, so it also ran below normal
    # (test_schedule_priority.py); the capture is kept as it was read.
    priority = ("it runs at below-normal priority (7), which slows every test run the "
                "drain starts; re-run `aramid schedule install`")
    answer(_DISABLED_TASK_XML)
    assert status._scheduled_drain_line() == (
        _DISABLED_LINE + "run `schtasks /change /tn aramid-drain /enable` -- " + priority)
    answer(_DISABLED_TASK_XML.replace("    <Enabled>false</Enabled>\n", ""))
    assert status._scheduled_drain_line() == "scheduled drain: installed -- " + priority
    answer(schedule_mod.render_task_xml(Path("C:/Python314/python.exe"), 4,
                                        "2026-09-28T15:00:00"))
    assert status._scheduled_drain_line() == "scheduled drain: installed", \
        "the trigger's own <Enabled>true</Enabled> is not the task's"
    answer(schedule_mod.render_task_xml(Path("C:/Python314/python.exe"), 4,
                                        "2026-09-28T15:00:00")
           .replace("<Settings>", "<Settings>\n    <Enabled>false</Enabled>"))
    assert status._scheduled_drain_line() == (
        _DISABLED_LINE + "run `schtasks /change /tn aramid-drain /enable`"), \
        "the trigger's <Enabled>true</Enabled> comes first and must not win"

    monkeypatch.setattr(sys, "platform", "linux")
    line = f"0 */4 * * * /usr/bin/python3 -P -m aramid drain --all  {schedule_mod.CRON_MARKER}"
    posix_hint = "uncomment its crontab line or re-run `aramid schedule install`"
    for crontab in (f"0 3 * * * /x/backup.sh\n# {line}\n", f"  #{line}\n"):
        monkeypatch.setattr(schedule_mod, "_read_crontab", lambda c=crontab: c)
        assert status._scheduled_drain_line() == _DISABLED_LINE + posix_hint, crontab
    for crontab in (f"{line}\n", f"# {line}\n{line}\n"):
        monkeypatch.setattr(schedule_mod, "_read_crontab", lambda c=crontab: c)
        assert status._scheduled_drain_line() == "scheduled drain: installed", crontab


def test_status_exits_0_on_a_fresh_repo(tmp_path, capsys):
    (tmp_path / "aramid.toml").write_text("schema_version = 1\n", encoding="utf-8")
    assert status.cmd_status(tmp_path) == 0
    out, err = capsys.readouterr()
    assert err == "" and out.startswith("aramid status")


# ------------------------------------------------------- _last_drain_line --

def test_last_drain_line_names_the_newest_consumer_run_and_its_count(tmp_path):
    """Never drained reads `never`; otherwise the NEWEST consumer_run_finished
    event's time, consumer and finding count -- the count read with a 0
    default, so a payload without one reads `0 finding(s)`, not 1. The line
    was reached only through tests/integration (the ratchet leg counted its
    default latent after step 4)."""
    led = _ledger(tmp_path)
    try:
        assert status._last_drain_line(led) == "last drain: never"
        led.append(Event(EventType.CONSUMER_RUN_FINISHED, "d1", _iso(2),
                         payload={"consumer": "mutation", "finding_count": 2}))
        at = _iso(1)
        led.append(Event(EventType.CONSUMER_RUN_FINISHED, "d2", at, payload={"consumer": "fuzz"}))
        assert status._last_drain_line(led) == f"last drain: {at} (fuzz, 0 finding(s))"
        at = _iso(0)
        led.append(Event(EventType.CONSUMER_RUN_FINISHED, "d3", at,
                         payload={"consumer": "mutation", "finding_count": 3}))
        assert status._last_drain_line(led) == f"last drain: {at} (mutation, 3 finding(s))"
    finally:
        led.close()


def test_last_drain_line_reads_an_idle_visit_so_a_dead_scheduler_and_an_empty_queue_differ(tmp_path):
    """An idle drain used to write nothing, so seven idle drains later the
    line still named a consumer run from the day before and could not tell
    "the scheduler is dead" from "nothing to do" (2026-09-16 07:41Z, the
    scheduled task was the only witness). The drain now writes a
    DRAIN_VISITED row per repo it looks at; the newest of that and a
    consumer run is the line. A visit that found an item names it until
    the consumers' own rows follow."""
    led = _ledger(tmp_path)
    try:
        at = _iso(3)
        led.append(Event(EventType.DRAIN_VISITED, "d1", at, payload={"queued": None}))
        assert status._last_drain_line(led) == f"last drain: {at} (idle: nothing to drain)"

        at = _iso(2)
        led.append(Event(EventType.DRAIN_VISITED, "d2", at, payload={"queued": "0123abcd" + "e" * 24}))
        assert status._last_drain_line(led) == \
            f"last drain: {at} (item 0123abcd queued, not yet consumed)"

        at = _iso(1)
        led.append(Event(EventType.CONSUMER_RUN_FINISHED, "d2", at,
                         payload={"consumer": "mutation", "finding_count": 1}))
        assert status._last_drain_line(led) == f"last drain: {at} (mutation, 1 finding(s))", \
            "the consumers' rows follow the visit and win"

        at = _iso(0)
        led.append(Event(EventType.DRAIN_VISITED, "d3", at, payload={}))
        assert status._last_drain_line(led) == f"last drain: {at} (idle: nothing to drain)", \
            "a visit without the key is idle"
    finally:
        led.close()


# --- FN-38: the inline-marker count line ------------------------------------

def _rec(tool, status="open", rule=None):
    from aramid.runners import inline
    return {"tool": tool, "rule": rule or inline.RULE, "status": status, "file": "a.py"}


def test_inline_markers_line_counts_open_findings_per_label_and_the_accepted_ones():
    from aramid.runners import inline
    state = {
        "a": _rec(inline.RUFF), "b": _rec(inline.RUFF), "c": _rec(inline.GITLEAKS),
        "d": _rec(inline.RUFF),                       # accepted below
        "e": _rec(inline.RUFF, status="fixed"),       # gone: not counted
        "f": _rec("ruff", rule="S105"),               # not an inline finding
    }
    assert status._inline_markers_line(state, suppressed={"d"}) == (
        "inline markers: 3 open finding(s) where a tool's own marker hides a "
        "BLOCK rule (gitleaks-inline 1, ruff-inline 2), 1 accepted in "
        ".aramid-suppressions.toml")


def test_inline_markers_line_is_absent_when_there_is_nothing_to_count():
    assert status._inline_markers_line({"f": _rec("ruff", rule="S105")}, set()) is None
