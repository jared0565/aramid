"""The carried run: under-threshold triage rows, followed parent by parent
through commit ids (spec 2026-11-30-triage-carry-design)."""
from aramid import carry
from aramid.models import Event, EventType

NOW = "2026-11-30T12:00:00+00:00"
A = "a" * 40
B = "b" * 40
C = "c" * 40
D = "d" * 40


def _row(base, head, score=25, *, at="2026-11-30T09:00:00+00:00", paths=("src/x.py",),
         queued=False):
    return Event(EventType.TRIAGE_RECORDED, "r", at,
                 payload={"base": base, "head": head, "score": score,
                          "queued": queued, "paths": list(paths)})


def _run(events, head, **kw):
    kw.setdefault("now_iso", NOW)
    kw.setdefault("window_days", 7)
    return carry.carried_run(events, head=head, **kw)


def test_a_run_follows_parents_by_commit_id_not_ledger_position():
    events = [_row(A, B), _row("x" * 40, "y" * 40, 10), _row(B, C)]
    run = _run(events, C)
    assert tuple(r.head for r in run.rows) == (C, B)
    assert (run.base, run.head, run.total, run.top) == (A, C, 50, 25)
    assert run.scores == (25, 25)


def test_a_commit_triaged_twice_is_counted_once():
    run = _run([_row(A, B), _row(A, B), _row(B, C)], C)
    assert run.total == 50 and len(run.rows) == 2


def test_a_queued_parent_ends_the_run():
    run = _run([_row(A, B, queued=True), _row(B, C)], C)
    assert tuple(r.head for r in run.rows) == (C,) and run.base == B


def test_a_parent_with_no_row_ends_the_run():
    run = _run([_row(B, C)], C)
    assert tuple(r.head for r in run.rows) == (C,)


def test_a_row_past_the_window_ends_the_run():
    old = _row(A, B, at="2026-11-22T11:00:00+00:00")       # 8 days and an hour
    run = _run([old, _row(B, C)], C)
    assert tuple(r.head for r in run.rows) == (C,)


def test_a_row_whose_time_cannot_be_read_ends_the_run():
    run = _run([_row(A, B, at="not a time"), _row(B, C)], C)
    assert tuple(r.head for r in run.rows) == (C,)


def test_a_repeated_head_ends_the_run():
    run = _run([_row(A, B), _row(B, A)], A)
    assert tuple(r.head for r in run.rows) == (A, B)


def test_no_row_for_the_head_is_no_run():
    assert _run([_row(A, B)], C) is None
    assert _run([], C) is None


def test_the_newest_row_for_a_head_decides_whether_it_is_covered():
    events = [_row(B, C), _row(A, C, queued=True)]
    assert _run(events, C) is None
    pending = carry.Row(base=C, head=D, score=25, at=NOW, paths=("src/y.py",), queued=False)
    run = _run(events, D, pending=pending)
    assert tuple(r.head for r in run.rows) == (D,)


def test_pending_starts_the_run_before_it_is_recorded():
    pending = carry.Row(base=B, head=C, score=10, at=NOW, paths=("src/y.py",), queued=False)
    run = _run([_row(A, B)], C, pending=pending)
    assert tuple(r.head for r in run.rows) == (C, B)
    assert run.total == 35 and run.top == 25
    assert run.paths == ("src/x.py", "src/y.py")
    assert run.oldest_at == "2026-11-30T09:00:00+00:00"


def test_a_pending_commit_whose_newest_row_is_queued_is_covered():
    pending = carry.Row(base=B, head=C, score=10, at=NOW, paths=("src/y.py",), queued=False)
    assert _run([_row(B, C, queued=True)], C, pending=pending) is None


def test_holds_code():
    prose_and_tests = ["tests/unit/test_x.py", "docs/a.md", "NOTES.rst", "x.txt"]
    assert carry.holds_code(prose_and_tests) is False
    assert carry.holds_code(prose_and_tests + ["src/a.py"]) is True
    assert carry.holds_code(["src/aramid/data/ARAMID.md.tmpl"]) is True
    assert carry.holds_code([]) is False


def test_a_run_holds_code_when_any_row_does():
    run = _run([_row(A, B, paths=("docs/a.md",)), _row(B, C, paths=("src/a.py",))], C)
    assert run.holds_code is True
    assert _run([_row(A, B, paths=("docs/a.md",))], B).holds_code is False


def test_total_is_capped_at_100():
    heads = [chr(ord("a") + i) * 40 for i in range(6)]
    events = [_row(heads[i], heads[i + 1], 25) for i in range(5)]
    run = _run(events, heads[5])
    assert len(run.rows) == 5 and run.total == 100 and run.top == 25


def test_rows_missing_base_paths_or_score_never_raise():
    events = [Event(EventType.TRIAGE_RECORDED, "r", NOW, payload={"head": B}),
              Event(EventType.TRIAGE_RECORDED, "r", NOW, payload={"no": "head"}),
              Event(EventType.TRIAGE_RECORDED, "r", NOW,
                    payload={"base": B, "head": C, "queued": False, "score": "x"})]
    run = _run(events, C)
    assert tuple(r.head for r in run.rows) == (C, B)
    assert run.total == 0 and run.base is None and run.holds_code is False


def test_a_zero_or_negative_window_carries_nothing():
    events = [_row(A, B), _row(B, C)]
    assert _run(events, C, window_days=0) is None
    assert _run(events, C, window_days=-1) is None


def test_reason_strings():
    two = _run([_row(A, B), _row(B, C)], C)
    one = _run([_row(A, B, at="2026-11-29T10:00:00+00:00")], B)
    three = _run([_row(A, B), _row(B, C), _row(C, D)], D)
    assert carry.reason(two, why="sum") == \
        "carried: 2 commit(s) under the threshold since aaaaaaaaaaaa (scores 25 + 25)"
    assert carry.reason(one, why="age", max_age_hours=24, now_iso=NOW) == \
        "carried: 1 commit(s) under the threshold, oldest 26 h (limit 24 h)"
    assert carry.reason(three, why="request") == \
        "carried: 3 commit(s) under the threshold, queued on request"
    assert carry.reason(one, why="joined") == \
        "carried: 1 commit(s) under the threshold, joined the queued item"
    assert carry.reason(two, why="own") == \
        "carried: 2 commit(s) under the threshold since aaaaaaaaaaaa, queued with this commit"


def test_age_hours():
    one = _run([_row(A, B, at="2026-11-29T10:00:00+00:00")], B)
    assert carry.age_hours(one, NOW) == 26


def _run_at(at):
    return carry.Run(rows=(carry.Row(base=A, head=B, score=25, at=at,
                                     paths=("src/x.py",), queued=False),))


def test_age_is_zero_when_a_time_cannot_be_read():
    # Zero, so an unreadable row can never look a day old to the drain.
    assert carry.age_hours(_run_at("not a time"), NOW) == 0
    assert carry.age_hours(_run_at("2026-11-29T10:00:00+00:00"), "not a time") == 0


def test_age_is_zero_when_one_time_has_a_zone_and_the_other_has_none():
    assert carry.age_hours(_run_at("2026-11-29T10:00:00"), NOW) == 0


def test_age_is_never_negative():
    assert carry.age_hours(_run_at("2026-12-05T10:00:00+00:00"), NOW) == 0
