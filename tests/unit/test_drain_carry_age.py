"""The carried run with no new commit: the drain's age rule and the
on-request queue (spec 2026-11-30-triage-carry-design)."""
import subprocess
from types import SimpleNamespace

import pytest

from aramid import carry, queue, triage
from aramid.commands import drain as drain_mod
from aramid.ledger import Ledger
from aramid.models import Event, EventType, Finding, Gate, Severity, Verdict

A, B, C = "a" * 40, "b" * 40, "c" * 40
NOW = "2026-11-30T12:00:00+00:00"
OLD = "2026-11-29T10:00:00+00:00"          # 26 h before NOW
YOUNG = "2026-11-30T09:00:00+00:00"        # 3 h before NOW
ROOT = "unused-root"


def _cfg(**triage_keys):
    return SimpleNamespace(triage={"min_score": 40, **triage_keys},
                           mutation={"enabled": True})


@pytest.fixture
def led(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    yield ledger
    ledger.close()


@pytest.fixture
def head_is(monkeypatch):
    def set_head(sha):
        monkeypatch.setattr(triage.gitutil, "rev_sha", lambda root, rev: sha)
    return set_head


def _row(led, base, head, score=25, *, at=OLD, paths=("src/x.py",), queued=False):
    queue.record_triage(led, at, base, head, score, queued, list(paths))


def _item(led):
    return queue.queued_item(queue.materialize_queue(led.events()))


def _rows_for(led, head):
    return [e.payload for e in led.events()
            if e.type is EventType.TRIAGE_RECORDED and e.payload["head"] == head]


def test_an_aged_run_holding_code_queues_and_writes_the_marker_row(led, head_is):
    _row(led, A, B)
    head_is(B)
    item, run = triage.queue_carried(ROOT, _cfg(), led, NOW, why="age")
    assert (item.base, item.head, item.score) == (A, B, 40)
    assert item.reasons == (
        "carried: 1 commit(s) under the threshold, oldest 26 h (limit 24 h)",)
    assert len(run.rows) == 1
    assert _item(led).id == item.id
    marker = _rows_for(led, B)[-1]
    assert marker == {"base": A, "head": B, "score": 25, "queued": True,
                      "paths": ["src/x.py"]}
    assert carry.carried_run(led.events(), head=B, now_iso=NOW, window_days=7) is None
    assert triage.queue_carried(ROOT, _cfg(), led, NOW, why="age") is None


def test_the_marker_row_covers_the_whole_run(led, head_is):
    _row(led, A, B, 10, paths=("src/x.py",))
    _row(led, B, C, 10, paths=("src/y.py",), at=YOUNG)
    head_is(C)
    item, _run = triage.queue_carried(ROOT, _cfg(), led, NOW, why="age")
    assert (item.base, item.head) == (A, C)
    assert _rows_for(led, C)[-1] == {"base": A, "head": C, "score": 20, "queued": True,
                                     "paths": ["src/x.py", "src/y.py"]}


def test_a_young_run_does_not_queue(led, head_is):
    _row(led, A, B, at=YOUNG)
    head_is(B)
    assert triage.queue_carried(ROOT, _cfg(), led, NOW, why="age") is None
    assert _item(led) is None and len(_rows_for(led, B)) == 1


def test_an_aged_run_of_tests_only_does_not_queue(led, head_is):
    _row(led, A, B, paths=("tests/unit/test_a.py", "docs/a.md"))
    head_is(B)
    assert triage.queue_carried(ROOT, _cfg(), led, NOW, why="age") is None
    assert _item(led) is None


def test_a_zero_age_limit_turns_the_rule_off(led, head_is):
    _row(led, A, B)
    head_is(B)
    assert triage.queue_carried(ROOT, _cfg(carry_max_age_hours=0), led, NOW, why="age") is None
    assert _item(led) is None


def test_carry_off_queues_nothing_by_age_or_on_request(led, head_is):
    _row(led, A, B)
    head_is(B)
    cfg = _cfg(carry=False)
    assert triage.queue_carried(ROOT, cfg, led, NOW, why="age") is None
    assert triage.queue_carried(ROOT, cfg, led, NOW, why="request") is None


def test_a_row_past_the_window_is_not_queued_by_age(led, head_is):
    _row(led, A, B, at="2026-11-20T10:00:00+00:00")
    head_is(B)
    assert triage.queue_carried(ROOT, _cfg(), led, NOW, why="age") is None


def test_on_request_a_young_run_of_tests_only_is_queued(led, head_is):
    _row(led, A, B, 10, at=YOUNG, paths=("tests/unit/test_a.py",))
    head_is(B)
    item, _run = triage.queue_carried(ROOT, _cfg(), led, NOW, why="request")
    assert (item.base, item.head, item.score) == (A, B, 40)
    assert item.reasons == ("carried: 1 commit(s) under the threshold, queued on request",)


def test_with_no_min_score_configured_a_carried_item_is_queued_at_40(led, head_is):
    # Finding 89111482 (2026-12-01): `get("min_score", 40)` here read as 41
    # and nothing noticed; every other test names min_score.
    _row(led, A, B, 10, at=YOUNG)
    head_is(B)
    cfg = SimpleNamespace(triage={}, mutation={"enabled": True})
    item, _run = triage.queue_carried(ROOT, cfg, led, NOW, why="request")
    assert item.score == 40


def test_on_request_with_nothing_carried_is_none(led, head_is):
    head_is(B)
    assert triage.queue_carried(ROOT, _cfg(), led, NOW, why="request") is None
    head_is(None)                                   # an empty repo
    assert triage.queue_carried(ROOT, _cfg(), led, NOW, why="request") is None


def test_on_request_the_run_joins_an_item_already_queued(led, head_is):
    queue.enqueue(led, NOW, A, B, 70, ["x"])
    queue.record_triage(led, NOW, A, B, 70, True, ["src/auth.py"])
    _row(led, B, C, 10, at=YOUNG, paths=("docs/a.md",))
    head_is(C)
    item, _run = triage.queue_carried(ROOT, _cfg(), led, NOW, why="request")
    queued = [i for i in queue.materialize_queue(led.events()).values()
              if i.state == queue.QUEUED]
    assert len(queued) == 1
    assert (item.base, item.head, item.score) == (A, C, 70)


# ----------------------------------------------- the drain's empty-queue step --

def _repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=r, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                    "--allow-empty", "-m", "base"], cwd=r, check=True)
    (r / ".aramid").mkdir()
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=r, check=True,
                          capture_output=True, text=True).stdout.strip()
    return r, head


def _pending_survivor(ledger, fid="f" * 64):
    ledger.record_run("r1", "2026-09-01T00:00:00+00:00", "drain", {"mutation"}, {"calc.py"},
                      [Finding(id=fid, tool="mutation", rule="int-bound",
                               severity_raw="medium", severity=Severity.MEDIUM,
                               verdict=Verdict.WARN, file="calc.py", line=2,
                               message="mutant survived", evidence="", gate=Gate.ALL)])
    ledger.append(Event(EventType.FINDING_RESOLVED, "gate", "2026-09-01T00:01:00+00:00",
                        finding_id=fid,
                        payload={"auto_resolved": "gap_addressed", "pending_retest": True}))


def test_an_aged_run_and_pending_rows_make_one_item_that_does_both(tmp_path):
    r, head = _repo(tmp_path)
    ledger = Ledger(r / ".aramid" / "ledger.db")
    try:
        _pending_survivor(ledger)
        _row(ledger, A, head)
        item = drain_mod._empty_queue_item(r, _cfg(), ledger, NOW)
        queued = [i for i in queue.materialize_queue(ledger.events()).values()
                  if i.state == queue.QUEUED]
    finally:
        ledger.close()
    assert len(queued) == 1 and queued[0].id == item.id
    assert (item.base, item.head) == (A, head), "the carried range, not an empty one"
    assert "carried: 1 commit(s) under the threshold, oldest 26 h (limit 24 h)" in item.reasons
    assert queue.is_pending_retest_item(item), "and the pending rows are still re-tested"


def test_a_young_run_leaves_the_re_test_item_as_it_was(tmp_path):
    r, head = _repo(tmp_path)
    ledger = Ledger(r / ".aramid" / "ledger.db")
    try:
        _pending_survivor(ledger)
        _row(ledger, A, head, at=YOUNG)
        item = drain_mod._empty_queue_item(r, _cfg(), ledger, NOW)
    finally:
        ledger.close()
    assert (item.base, item.head) == (head, head)
    assert queue.is_pending_retest_item(item) and len(item.reasons) == 1


def test_nothing_carried_and_nothing_pending_is_no_item(tmp_path):
    r, _head = _repo(tmp_path)
    ledger = Ledger(r / ".aramid" / "ledger.db")
    try:
        assert drain_mod._empty_queue_item(r, _cfg(), ledger, NOW) is None
    finally:
        ledger.close()


def test_a_failure_in_the_carry_step_does_not_cost_the_re_test_item(tmp_path, monkeypatch):
    r, head = _repo(tmp_path)

    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(drain_mod.triage, "queue_carried", broken)
    ledger = Ledger(r / ".aramid" / "ledger.db")
    try:
        _pending_survivor(ledger)
        item = drain_mod._empty_queue_item(r, _cfg(), ledger, NOW)
    finally:
        ledger.close()
    assert item is not None and queue.is_pending_retest_item(item)
