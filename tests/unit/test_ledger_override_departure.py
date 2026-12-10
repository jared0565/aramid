"""An override does not outlive the code it accepted (channel round 363,
bytes-web-agent, 2026-12-05; operator decision 2026-12-10, "option a").

Only `open` rows were resolved when a run that examined their file no
longer found them, so an overridden finding stayed `overridden` for good
after its line was deleted: an open finding on the same rule closed by
itself beside it, and no command lifts an override. An acceptance is a
judgement about specific code (operator ruling 2026-11-29: it does not
carry across an edit), so once that code is gone the row resolves by the
same rule as an open one -- `fixed`, or `superseded` when the line was
rewritten in place. If the identical line returns it is detected again as
`open` and has to be accepted again, rather than coming back silently
suppressed.

What does NOT change: an overridden finding that is still found stays
overridden (spec section 10 item 3, `test_overridden_rotated_not_a_secret_
do_not_reopen_on_redetect`), and every guard that keeps an open row from a
false close -- tool scope, file scope, `still_found`, `unvouched_files` --
keeps an overridden one too."""
import uuid

import pytest

from aramid.ledger import Ledger
from aramid.models import Event, EventType, Finding, Gate, Severity, Verdict


def _f(fid, tool="semgrep", file="a.js", line=10, rule="js-dangerous-function"):
    return Finding(fid, tool, rule, "high", Severity.HIGH, Verdict.WARN,
                   file, line, "m", "e", Gate.PRE_PUSH)


def _overridden(tmp_path, tool="semgrep"):
    led = Ledger(tmp_path / "l.db")
    led.record_run("r1", "t1", "pre-push", {tool}, {"a.js"}, [_f("id1", tool=tool)])
    led.append(Event(EventType.FINDING_OVERRIDDEN, uuid.uuid4().hex, "t2",
                     finding_id="id1", payload={"reason": "reviewed, input is constant"}))
    assert led.open_findings()["id1"]["status"] == "overridden"
    return led


def _resolutions(led, fid="id1"):
    return [e.payload for e in led.events()
            if e.type is EventType.FINDING_RESOLVED and e.finding_id == fid]


@pytest.mark.parametrize("tool", ["semgrep", "gitleaks"])
def test_an_overridden_finding_whose_line_is_gone_is_fixed(tmp_path, tool):
    led = _overridden(tmp_path, tool)

    led.record_run("r2", "t3", "pre-push", {tool}, {"a.js"}, [])

    rec = led.open_findings()["id1"]
    assert rec["status"] == "fixed"
    assert "reason" not in rec, "the override's reason justified a suppression that is gone"
    assert _resolutions(led) == [{"was": "overridden"}]


def test_the_same_line_back_is_open_again_not_silently_accepted(tmp_path):
    led = _overridden(tmp_path)
    led.record_run("r2", "t3", "pre-push", {"semgrep"}, {"a.js"}, [])

    led.record_run("r3", "t4", "pre-push", {"semgrep"}, {"a.js"}, [_f("id1")])

    assert led.open_findings()["id1"]["status"] == "open"


def test_a_rewritten_overridden_line_is_superseded_and_its_successor_is_open(tmp_path):
    """The line was edited in place: a new id on the same tool, rule and
    file nearby. The old row is superseded, as an open one would be, and
    the new one is open -- the acceptance does not carry (2026-11-29)."""
    led = _overridden(tmp_path)

    led.record_run("r2", "t3", "pre-push", {"semgrep"}, {"a.js"}, [_f("id2", line=11)])

    state = led.open_findings()
    assert state["id1"]["status"] == "superseded"
    assert state["id2"]["status"] == "open"
    assert _resolutions(led) == [{"auto_resolved": "rewritten", "superseded_by": "id2",
                                  "was": "overridden"}]


def test_an_overridden_finding_still_found_stays_overridden(tmp_path):
    led = _overridden(tmp_path)

    led.record_run("r2", "t3", "pre-push", {"semgrep"}, {"a.js"}, [_f("id1", line=12)])

    assert led.open_findings()["id1"]["status"] == "overridden"
    assert _resolutions(led) == []


@pytest.mark.parametrize("kw", [
    dict(scope_tools={"ruff"}, scope_files={"a.js"}),          # another tool ran
    dict(scope_tools={"semgrep"}, scope_files={"b.js"}),       # a.js not examined
    dict(scope_tools={"semgrep"}, scope_files={"a.js"}, still_found=frozenset({"id1"})),
    dict(scope_tools={"semgrep"}, scope_files={"a.js"}, unvouched_files=frozenset({"a.js"})),
])
def test_the_guards_that_keep_an_open_row_keep_an_overridden_one(tmp_path, kw):
    led = _overridden(tmp_path)
    scope_tools, scope_files = kw.pop("scope_tools"), kw.pop("scope_files")

    led.record_run("r2", "t3", "pre-push", scope_tools, scope_files, [], **kw)

    assert led.open_findings()["id1"]["status"] == "overridden"


def test_an_open_finding_resolves_as_before(tmp_path):
    """The payload of an ordinary close is unchanged: nothing marks it."""
    led = Ledger(tmp_path / "l.db")
    led.record_run("r1", "t1", "pre-push", {"semgrep"}, {"a.js"}, [_f("id1")])

    led.record_run("r2", "t2", "pre-push", {"semgrep"}, {"a.js"}, [])

    assert led.open_findings()["id1"]["status"] == "fixed"
    assert _resolutions(led) == [{}]
