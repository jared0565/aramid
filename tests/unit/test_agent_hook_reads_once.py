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
    """A repo whose ledger holds two runs (one finding found, then gone) and
    one event of each other kind the hook's helpers read a payload from."""
    r = _repo(tmp_path)
    led = Ledger(r / ".aramid" / "ledger.db")
    led.record_run("r1", "2026-01-01T00:00:01+00:00", "pre-push", {"ruff"}, {"app.py"}, [_f("id1", file="app.py")])
    led.record_run("r2", "2026-01-01T00:00:02+00:00", "pre-push", {"ruff"}, {"app.py"}, [])
    led.append(Event(EventType.CONSUMER_RUN_FINISHED, "c1", "2026-01-01T00:00:03+00:00",
                     payload={"consumer": "llm-review", "state": "ok", "note": "", "duration_s": 1.5}))
    led.append(Event(EventType.RESOLVER_YIELD, "y1", "2026-01-01T00:00:04+00:00",
                     payload={"resolver": "r", "tool": "ruff", "considered": 2, "resolved": 1}))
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
    assert "aramid: open findings: " in with_block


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
