"""Compaction keeps the triage rows a carried run can still read
(spec 2026-11-30-triage-carry-design, "Compaction")."""
from pathlib import Path

import pytest

from aramid import carry, queue, triage
from aramid.ledger import Ledger
from aramid.models import EventType

A, B, C, D, E = ("a" * 40, "b" * 40, "c" * 40, "d" * 40, "e" * 40)
AT = "2026-11-30T09:00:00+00:00"


@pytest.fixture
def led(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    yield ledger
    ledger.close()


def _triage_rows(led):
    return [(e.payload["base"], e.payload["head"]) for e in led.events()
            if e.type is EventType.TRIAGE_RECORDED]


def test_compaction_keeps_the_unqueued_rows_after_the_newest_queued_one(led, monkeypatch):
    queue.record_triage(led, AT, A, B, 70, True, ["src/auth.py"])
    queue.record_triage(led, AT, B, C, 10, False, ["src/x.py"])
    queue.record_triage(led, AT, C, D, 5, False, ["src/y.py"])

    led.compact()

    run = carry.carried_run(led.events(), head=D, now_iso=AT, window_days=7)
    assert tuple(r.head for r in run.rows) == (D, C)
    monkeypatch.setattr(
        triage, "score",
        lambda root, b, h, c, ledger, **kw: triage.TriageResult(
            score=25, reasons=("s",), base=b, head=h, paths=("src/z.py",)))
    cfg = type("C", (), {"triage": {"min_score": 40}, "ignore_paths": []})()
    _result, queued = triage.run_triage(Path("unused"), cfg, led, D, E, AT)
    assert queued is True
    item = queue.queued_item(queue.materialize_queue(led.events()))
    assert (item.base, item.head) == (B, E)


def test_compaction_still_drops_the_triage_rows_before_the_newest_queued_one(led):
    queue.record_triage(led, AT, "0" * 40, A, 5, False, ["src/old.py"])
    queue.record_triage(led, AT, A, B, 70, True, ["src/auth.py"])
    queue.record_triage(led, AT, B, C, 10, False, ["src/x.py"])

    led.compact()

    assert _triage_rows(led) == [(B, C)]


def test_with_no_queued_row_the_newest_triage_row_is_still_kept(led):
    queue.record_triage(led, AT, A, B, 70, True, ["src/auth.py"])
    led.compact()
    assert _triage_rows(led) == [(A, B)]


def test_compaction_keeps_at_most_200_carried_rows(led):
    heads = [f"{i:040x}" for i in range(260)]
    for i in range(259):
        queue.record_triage(led, AT, heads[i], heads[i + 1], 1, False, ["docs/a.md"])

    led.compact()

    rows = _triage_rows(led)
    assert len(rows) == 200
    assert rows[-1] == (heads[258], heads[259]) and rows[0] == (heads[59], heads[60])
