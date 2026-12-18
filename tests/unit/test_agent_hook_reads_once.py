import contextlib
import subprocess

import pytest

from aramid.commands import agent_hook as ah
from aramid.ledger import Ledger
from aramid.models import Event, EventType, Finding, Gate, Severity, Verdict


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


def _f(fid, file="a.py"):
    return Finding(fid, "ruff", "S102", "high", Severity.HIGH, Verdict.WARN,
                   file, 1, "m", "e", Gate.PRE_PUSH)


@pytest.fixture
def reads(monkeypatch):
    """One entry for each time the log was really read."""
    count = []
    real = Ledger._read_events
    monkeypatch.setattr(Ledger, "_read_events", lambda self: count.append(1) or real(self))
    return count


def seeded(tmp_path):
    """A repo whose ledger makes the hook's lines depend on more than its
    first read (open findings, some of them new since a baseline, and a tool
    skipped in every run), and holds one event of each kind the hook's
    helpers read a payload from.

    Seeded thinner, the two tests that compare what the block serves could
    not fail: with no open finding, no baseline and no skipped tool, every
    line after the first was the same whatever the later reads returned
    (found in review, 2026-12-18)."""
    r = _repo(tmp_path)
    led = Ledger(r / ".aramid" / "ledger.db")
    led.record_run("r1", "2026-01-01T00:00:01+00:00", "pre-push", {"ruff"}, {"app.py"}, [_f("id1", file="app.py")])
    led.record_run("r2", "2026-01-01T00:00:02+00:00", "pre-push", {"ruff"}, {"app.py"}, [])
    led.append(Event(EventType.CONSUMER_RUN_FINISHED, "c1", "2026-01-01T00:00:03+00:00",
                     payload={"consumer": "llm-review", "state": "ok", "note": "", "duration_s": 1.5}))
    led.append(Event(EventType.RESOLVER_YIELD, "y1", "2026-01-01T00:00:04+00:00",
                     payload={"resolver": "r", "tool": "ruff", "considered": 2, "resolved": 1}))
    # Seven findings in another file, and semgrep expected but not run.
    led.record_run("r3", "2026-01-01T00:00:05+00:00", "pre-push", {"ruff"}, {"b.py"},
                   [_f(f"id{n}", file="b.py") for n in range(2, 9)],
                   expected_tools={"ruff", "semgrep"})
    led.write_baseline("b1", "2026-01-01T00:00:06+00:00", {"id2"})
    # One transition of each kind whose payload `_materialize` reads. id1's
    # `finding_resolved` came from r2; id2, id3 and id8 end up open.
    for kind, fid, payload in (
            (EventType.FINDING_MOVED, "id3", {"line": 9}),
            (EventType.FINDING_OVERRIDDEN, "id4", {"reason": "accepted"}),
            (EventType.FINDING_NOT_A_SECRET, "id5", {"reason": "a fixture"}),
            (EventType.FINDING_UNREACHABLE, "id6", {"reason": "dead code"}),
            (EventType.FINDING_OUT_OF_SCOPE, "id7", {"reason": "vendored"}),
            (EventType.FINDING_OVERRIDDEN, "id8", {"reason": "accepted"}),
            (EventType.FINDING_OVERRIDE_INVALIDATED, "id8", {"cause": "the code changed"})):
        led.append(Event(kind, "t1", "2026-01-01T00:00:07+00:00", finding_id=fid, payload=payload))
    led.close()
    return r


def as_shipped(monkeypatch):
    """The hook without the block: `read_once` does nothing."""
    monkeypatch.setattr(Ledger, "read_once", contextlib.nullcontext)


def test_a_session_start_reads_the_log_one_time(tmp_path, reads):
    r = seeded(tmp_path)
    reads.clear()                          # the seeding reads the log too
    ah._posture_context(r)
    assert len(reads) == 1


def test_without_the_block_it_reads_more_than_once(tmp_path, reads, monkeypatch):
    """The control: the count can be above one, so the test above can fail."""
    as_shipped(monkeypatch)
    r = seeded(tmp_path)
    reads.clear()
    ah._posture_context(r)
    assert len(reads) > 1


def test_the_block_prints_what_was_printed_without_it(tmp_path, monkeypatch):
    r = seeded(tmp_path)
    with_block = ah._posture_context(r)
    as_shipped(monkeypatch)
    assert ah._posture_context(r) == with_block
    # Each of these lines comes from a different read of the log, so the
    # comparison above fails if the block serves a later read wrongly.
    lines = with_block.split("\n")
    assert lines[0].startswith("aramid: open findings: 3 (")
    assert lines[1:4] == ["aramid: NEW since baseline: 2", "aramid: per-tool skip streaks:",
                          "aramid:   semgrep: skipped last 3 pre-push run(s)"]


def test_no_helper_changes_an_event_it_was_handed(tmp_path, monkeypatch):
    r = seeded(tmp_path)
    handed = []
    real = Ledger._read_events
    with monkeypatch.context() as m:       # never monkeypatch.undo(): it would also undo the suite's isolation
        m.setattr(Ledger, "_read_events", lambda self: handed.append(real(self)) or handed[-1])
        ah._posture_context(r)
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        fresh = led.events()
    finally:
        led.close()
    flat = lambda es: [(e.type, e.run_id, e.at, e.finding_id, e.payload) for e in es]   # noqa: E731
    assert len(handed) == 1 and flat(handed[0]) == flat(fresh)
