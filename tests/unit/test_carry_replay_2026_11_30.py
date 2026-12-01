"""The two days that showed the gap, replayed (spec
2026-11-30-triage-carry-design, "Replay"). Scores, paths and times are the
ones this repo's ledger recorded; under the rule of the day none of the six
commits after d44089b was queued, and three of them shipped in 0.21.2 with
no drain behind them."""
from pathlib import Path

from aramid import queue, triage
from aramid.ledger import Ledger


def _sha(prefix):
    return prefix + "0" * (40 - len(prefix))


OLD_BASE, D44 = _sha("29fbfb1"), _sha("d44089b")
C14, E9B, C8C, C54, C96, C75 = (_sha(p) for p in
                                ("14d5a61", "e9b9826", "8ccf19c", "54f26d3", "96c5356", "7513c67"))
CFG = type("C", (), {"triage": {"min_score": 40}, "ignore_paths": []})()
ROOT = Path("unused-root")


def _triage(monkeypatch, led, base, head, score, paths, at):
    monkeypatch.setattr(
        triage, "score",
        lambda root, b, h, c, ledger, **kw: triage.TriageResult(
            score=score, reasons=("blast-radius",), base=b, head=h, paths=tuple(paths)))
    return triage.run_triage(ROOT, CFG, led, base, head, at)[1]


def _item(led):
    return queue.queued_item(queue.materialize_queue(led.events()))


def test_the_commits_after_d44089b_all_reach_a_drain(tmp_path, monkeypatch):
    led = Ledger(tmp_path / "l.db")
    try:
        # 18:33Z: the item of the day, queued up to d44089b, waiting for a drain.
        queue.enqueue(led, "2026-11-29T18:33:05+00:00", OLD_BASE, D44, 70, ["blast-radius"])
        queue.record_triage(led, "2026-11-29T18:33:05+00:00", _sha("b8b7a3d"), D44, 45, True,
                            ["src/aramid/commands/doctor.py"])

        # Two under-threshold code commits made while it waited: they join it.
        assert _triage(monkeypatch, led, D44, C14, 25,
                       ["docs/user-guide.md", "src/aramid/commands/doctor.py"],
                       "2026-11-29T18:36:34+00:00") is True
        assert _triage(monkeypatch, led, C14, E9B, 25,
                       ["src/aramid/detectors.py", "tests/unit/test_nested_js_dirs.py"],
                       "2026-11-29T19:08:20+00:00") is True
        item = _item(led)
        assert (item.base, item.head, item.score) == (OLD_BASE, E9B, 70)
        queue.mark_drained(led, item.id, "drain-0700", "2026-11-30T07:30:21+00:00", head=E9B)

        # One fix alone is carried; the second brings the sum to 50.
        assert _triage(monkeypatch, led, E9B, C8C, 25,
                       ["src/aramid/consumers/js_mutation.py"],
                       "2026-11-30T00:37:27+00:00") is False
        assert _item(led) is None
        assert _triage(monkeypatch, led, C8C, C54, 25,
                       ["src/aramid/detectors.py", "src/aramid/data/ARAMID.md.tmpl"],
                       "2026-11-30T03:58:04+00:00") is True
        item = _item(led)
        assert (item.base, item.head, item.score) == (E9B, C54, 40)
        assert ("carried: 2 commit(s) under the threshold since e9b982600000 "
                "(scores 25 + 25)") in item.reasons
        queue.mark_drained(led, item.id, "drain-0700b", "2026-11-30T07:30:21+00:00", head=C54)

        # The release commit and a test-only commit: 35, carried.
        assert _triage(monkeypatch, led, C54, C96, 25, ["CHANGELOG.md", "src/aramid/__init__.py"],
                       "2026-11-30T09:23:09+00:00") is False
        assert _triage(monkeypatch, led, C96, C75, 10, ["tests/unit/test_pipeline.py"],
                       "2026-11-30T12:12:35+00:00") is False
        run = triage.current_run(CFG, led, C75, "2026-11-30T12:12:36+00:00")
        assert (run.total, len(run.rows), run.holds_code) == (35, 2, True)
        assert _item(led) is None

        # The release rule: queue what is carried before the tag.
        monkeypatch.setattr(triage.gitutil, "rev_sha", lambda root, rev: C75)
        item, run = triage.queue_carried(ROOT, CFG, led, "2026-11-30T12:13:00+00:00",
                                         why="request")
        assert (item.base, item.head, item.score, len(run.rows)) == (C54, C75, 40, 2)
    finally:
        led.close()
