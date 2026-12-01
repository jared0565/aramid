"""run_triage queues carried work: by sum, with a commit that queues on its
own score, or by joining an item already queued
(spec 2026-11-30-triage-carry-design, "When it queues")."""
from pathlib import Path

import pytest

from aramid import queue, triage
from aramid.ledger import Ledger
from aramid.models import EventType

A, B, C, D, K = ("a" * 40, "b" * 40, "c" * 40, "d" * 40, "k" * 40)
AT = "2026-11-30T09:00:00+00:00"
ROOT = Path("unused-root")


def _cfg(**triage_keys):
    return type("C", (), {"triage": {"min_score": 40, **triage_keys}, "ignore_paths": []})()


@pytest.fixture
def led(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    yield ledger
    ledger.close()


@pytest.fixture(autouse=True)
def _no_git(monkeypatch):
    """No test here may reach git unless it says so."""
    def boom(*a, **k):
        raise AssertionError("is_ancestor was called")
    monkeypatch.setattr(triage.gitutil, "is_ancestor", boom)


def _triage(monkeypatch, led, base, head, score, paths, *, at=AT, cfg=None):
    monkeypatch.setattr(
        triage, "score",
        lambda root, b, h, c, ledger, **kw: triage.TriageResult(
            score=score, reasons=(f"signal-{h[:1]}",), base=b, head=h, paths=tuple(paths)))
    return triage.run_triage(ROOT, cfg or _cfg(), led, base, head, at)


def _item(led):
    return queue.queued_item(queue.materialize_queue(led.events()))


def _newest_row(led, head):
    rows = [e.payload for e in led.events()
            if e.type is EventType.TRIAGE_RECORDED and e.payload["head"] == head]
    return rows[-1]


def test_the_second_code_commit_queues_both(monkeypatch, led):
    _result, queued = _triage(monkeypatch, led, A, B, 25, ["src/x.py"])
    assert queued is False and _item(led) is None
    _result, queued = _triage(monkeypatch, led, B, C, 25, ["src/y.py"])
    assert queued is True
    item = _item(led)
    assert (item.base, item.head, item.score) == (A, C, 40)
    assert ("carried: 2 commit(s) under the threshold since aaaaaaaaaaaa "
            "(scores 25 + 25)") in item.reasons
    assert "signal-c" in item.reasons
    assert _newest_row(led, C)["queued"] is True
    assert _newest_row(led, C)["score"] == 25          # the commit's own score


def test_the_item_score_is_the_highest_single_score_not_the_sum(monkeypatch, led):
    cfg = _cfg(min_score=60)
    _triage(monkeypatch, led, A, B, 45, ["src/x.py"], cfg=cfg)
    _triage(monkeypatch, led, B, C, 45, ["src/y.py"], cfg=cfg)
    assert _item(led).score == 60                      # at least min_score, never 90


def test_a_run_of_tests_and_prose_never_queues_by_sum(monkeypatch, led):
    _triage(monkeypatch, led, A, B, 20, ["tests/unit/test_a.py"])
    _triage(monkeypatch, led, B, C, 20, ["docs/a.md"])
    _result, queued = _triage(monkeypatch, led, C, D, 20, ["tests/unit/test_b.py"])
    assert queued is False and _item(led) is None


def test_a_commit_queued_on_its_own_score_takes_the_run_with_it(monkeypatch, led):
    _triage(monkeypatch, led, A, B, 25, ["src/x.py"])
    _result, queued = _triage(monkeypatch, led, B, C, 70, ["src/auth.py"])
    assert queued is True
    item = _item(led)
    assert (item.base, item.head, item.score) == (A, C, 70)
    assert ("carried: 1 commit(s) under the threshold since aaaaaaaaaaaa, "
            "queued with this commit") in item.reasons


def test_a_commit_queued_on_its_own_score_with_nothing_behind_is_as_before(monkeypatch, led):
    _triage(monkeypatch, led, A, B, 70, ["src/auth.py"])
    item = _item(led)
    assert (item.base, item.head, item.score, item.reasons) == (A, B, 70, ("signal-b",))


def test_an_under_threshold_code_commit_joins_a_queued_item(monkeypatch, led):
    _triage(monkeypatch, led, A, B, 70, ["src/auth.py"])
    _result, queued = _triage(monkeypatch, led, B, C, 10, ["src/z.py"])
    assert queued is True
    items = [i for i in queue.materialize_queue(led.events()).values()
             if i.state == queue.QUEUED]
    assert len(items) == 1
    item = items[0]
    assert (item.base, item.head, item.score) == (A, C, 70)
    assert "carried: 1 commit(s) under the threshold, joined the queued item" in item.reasons
    assert _newest_row(led, C)["queued"] is True


def test_an_under_threshold_prose_commit_does_not_join_a_queued_item(monkeypatch, led):
    _triage(monkeypatch, led, A, B, 70, ["src/auth.py"])
    _result, queued = _triage(monkeypatch, led, B, C, 20, ["docs/a.md"])
    assert queued is False and _item(led).head == B


def test_joining_pulls_an_item_base_back_when_the_run_starts_before_it(monkeypatch, led):
    _triage(monkeypatch, led, A, B, 10, ["src/x.py"])
    queue.enqueue(led, AT, K, K, 40, ["pending-retest: 1"])
    asked = []
    monkeypatch.setattr(triage.gitutil, "is_ancestor",
                        lambda root, anc, desc: asked.append((anc, desc)) or True)
    _result, queued = _triage(monkeypatch, led, B, C, 10, ["src/y.py"])
    assert queued is True and asked == [(K, C), (A, K)]
    item = _item(led)
    assert (item.base, item.head) == (A, C)


def test_joining_only_advances_the_head_when_the_run_does_not_start_before_the_item(
        monkeypatch, led):
    # `item.base..head` already holds every commit not reachable from the
    # item's base, which is what a coalesce has always relied on.
    _triage(monkeypatch, led, A, B, 10, ["src/x.py"])
    queue.enqueue(led, AT, K, K, 40, ["pending-retest: 1"])
    monkeypatch.setattr(triage.gitutil, "is_ancestor",
                        lambda root, anc, desc: (anc, desc) == (K, C))
    _result, queued = _triage(monkeypatch, led, B, C, 10, ["src/y.py"])
    assert queued is True
    item = _item(led)
    assert (item.base, item.head) == (K, C)


def test_a_commit_that_does_not_descend_from_the_queued_head_does_not_join(monkeypatch, led):
    # The item holds B, on a feature branch. D is committed on main, cut at
    # A. Advancing the item's head to D would make its range A..D, which no
    # longer holds B: the queued commit would leave the queue undrained.
    _triage(monkeypatch, led, A, B, 70, ["src/auth.py"])
    asked = []
    monkeypatch.setattr(triage.gitutil, "is_ancestor",
                        lambda root, anc, desc: asked.append((anc, desc)) or False)
    _result, queued = _triage(monkeypatch, led, A, D, 10, ["src/z.py"])
    assert queued is False and asked == [(B, D)]
    item = _item(led)
    assert (item.base, item.head) == (A, B)
    assert _newest_row(led, D)["queued"] is False


def test_a_run_that_reaches_the_threshold_beside_another_branchs_item_stays_carried(
        monkeypatch, led):
    _triage(monkeypatch, led, A, B, 70, ["src/auth.py"])
    monkeypatch.setattr(triage.gitutil, "is_ancestor", lambda root, anc, desc: False)
    _triage(monkeypatch, led, A, D, 25, ["src/z.py"])
    _result, queued = _triage(monkeypatch, led, D, K, 25, ["src/w.py"])
    assert queued is False and _item(led).head == B
    # Once the other branch's item is drained, the run queues by itself.
    queue.mark_drained(led, _item(led).id, "run", AT, head=B)
    _result, queued = _triage(monkeypatch, led, K, C, 5, ["src/v.py"])
    assert queued is True
    assert (_item(led).base, _item(led).head) == (A, C)


def test_a_run_that_passes_through_an_empty_range_item_takes_it_with_no_git(monkeypatch, led):
    # The drain's re-test item is K..K and writes no triage row, so K's own
    # row is still carried: the run reaches back through it, and the chain
    # itself proves the order.
    _triage(monkeypatch, led, A, K, 10, ["src/x.py"])
    queue.enqueue(led, AT, K, K, 40, ["pending-retest: 1"])
    _result, queued = _triage(monkeypatch, led, K, C, 10, ["src/y.py"])
    assert queued is True
    item = _item(led)
    assert (item.base, item.head) == (A, C)


def test_triaging_a_covered_commit_again_queues_nothing_new(monkeypatch, led):
    _triage(monkeypatch, led, A, B, 25, ["src/x.py"])
    _triage(monkeypatch, led, B, C, 25, ["src/y.py"])
    queue.mark_drained(led, _item(led).id, "run", AT, head=C)
    _result, queued = _triage(monkeypatch, led, B, C, 25, ["src/y.py"])
    assert queued is False and _item(led) is None


def test_after_a_carried_enqueue_the_next_commit_starts_a_new_run(monkeypatch, led):
    _triage(monkeypatch, led, A, B, 25, ["src/x.py"])
    _triage(monkeypatch, led, B, C, 25, ["src/y.py"])
    queue.mark_drained(led, _item(led).id, "run", AT, head=C)
    _result, queued = _triage(monkeypatch, led, C, D, 25, ["src/z.py"])
    assert queued is False and _item(led) is None


def test_carry_off_is_todays_behaviour(monkeypatch, led):
    cfg = _cfg(carry=False)
    _triage(monkeypatch, led, A, B, 25, ["src/x.py"], cfg=cfg)
    _result, queued = _triage(monkeypatch, led, B, C, 25, ["src/y.py"], cfg=cfg)
    assert queued is False and _item(led) is None
    _triage(monkeypatch, led, C, D, 70, ["src/auth.py"], cfg=cfg)
    assert _item(led).base == C


def test_a_failure_while_reading_the_run_falls_back_to_todays_behaviour(
        monkeypatch, led, capsys):
    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(triage.carry, "carried_run", broken)
    _result, queued = _triage(monkeypatch, led, A, B, 25, ["src/x.py"])
    assert queued is False
    assert capsys.readouterr().err.splitlines() == [
        "aramid: triage: carried run not read, commit queued on its own score only: "
        "RuntimeError: boom"]
    _result, queued = _triage(monkeypatch, led, B, C, 70, ["src/auth.py"])
    assert queued is True and _item(led).base == B
    assert _newest_row(led, C)["queued"] is True


def test_a_commit_that_is_only_carried_reads_the_ledger_once(monkeypatch, led):
    # The post-commit hook runs this on every commit, and one read of a
    # 15,000-event ledger costs about 0.16 s (measured 2026-12-01).
    _triage(monkeypatch, led, A, B, 10, ["src/x.py"])
    reads = []
    real = led.events
    monkeypatch.setattr(led, "events", lambda: reads.append(1) or real())
    _result, queued = _triage(monkeypatch, led, B, C, 10, ["src/y.py"])
    assert queued is False and len(reads) == 1


# --- the threshold itself. Two mutants survived the drain of 9a145a2..7962bcd
#     (2026-12-01, findings 89111482 and 25e5d18d): the default of 40 read as
#     41, and `>=` read as `>`. Every test above passes min_score explicitly
#     and none scores a commit at exactly the threshold.

def test_with_no_min_score_configured_the_threshold_is_40(monkeypatch, led):
    cfg = type("C", (), {"triage": {}, "ignore_paths": []})()
    _result, queued = _triage(monkeypatch, led, A, B, 40, ["src/auth.py"], cfg=cfg)
    assert queued is True
    assert (_item(led).base, _item(led).head, _item(led).score) == (A, B, 40)


def test_with_no_min_score_configured_39_is_under_the_threshold(monkeypatch, led):
    cfg = type("C", (), {"triage": {}, "ignore_paths": []})()
    _result, queued = _triage(monkeypatch, led, A, B, 39, ["docs/a.md"], cfg=cfg)
    assert queued is False and _item(led) is None


def test_a_score_exactly_at_the_threshold_queues_with_carry_off(monkeypatch, led):
    _result, queued = _triage(monkeypatch, led, A, B, 40, ["docs/a.md"],
                              cfg=_cfg(carry=False))
    assert queued is True and _item(led).score == 40
    assert _newest_row(led, B)["queued"] is True


def test_a_score_exactly_at_the_threshold_queues_with_nothing_carried_behind_it(
        monkeypatch, led):
    _result, queued = _triage(monkeypatch, led, A, B, 40, ["docs/a.md"])
    assert queued is True and _item(led).score == 40


def test_carry_settings_defaults_and_overrides():
    assert triage.carry_settings(_cfg()) == (True, 24, 7)
    assert triage.carry_settings(
        _cfg(carry=False, carry_max_age_hours=0, carry_window_days=3)) == (False, 0, 3)


def test_enqueue_pull_base_moves_a_queued_items_base(led):
    queue.enqueue(led, AT, K, K, 40, ["x"])
    queue.enqueue(led, AT, B, C, 10, ["y"], pull_base=A)
    item = _item(led)
    assert (item.base, item.head, item.score) == (A, C, 40)
    assert queue.enqueue(led, AT, C, D, 10, ["z"]).base == A     # kept without pull_base
