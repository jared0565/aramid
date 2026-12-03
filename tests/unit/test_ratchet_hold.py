"""The pre-push ratchet HOLDS a warning it refused a push for (channel round 360).

The ratchet escalates a new WARN finding to BLOCK so warning debt cannot
accumulate. "New" was `record_run`'s `new_ids` -- and the refused push's own
`record_run` is what recorded the finding, so an identical retry met it as
known and let it through. One refusal, then a pass, for the same input: a gate
that teaches agents to retry (Bytes-Web, 2026-12-01: a semgrep WARN refused a
push and the unchanged retry passed).

A refused push now records which escalated ids blocked it (`held` on its
RUN_FINISHED), and the ratchet treats a held id as new until the finding is
fixed, accepted (override, committed suppression) or rebaselined.

Harness: a scratch repo whose only pre-push runner is a fake, through
`cmd_check` -- the hold is written there, so a `run_gate`-only test cannot see
it. The first push of every test is clean, which writes the baseline, so the
fresh-ledger rule (which waves a first push's warnings through) is out of the
way unless a test asks for it.
"""
import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from aramid import config as config_mod
from aramid import pipeline, pushrefs
from aramid.commands.check import cmd_check
from aramid.models import Gate
from aramid.normalizer import RawFinding
from aramid.runners.base import RunnerResult, ToolState

ZERO = "0" * 40

_WARN = RawFinding(tool="eslint", rule="no-unused-vars", severity_raw="1",
                   file="a.py", line=1, message="unused var")


def _git(root, *a):
    return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True,
                          text=True).stdout.strip()


def _repo(tmp_path) -> Path:
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    (r / "aramid.toml").write_text("schema_version = 1\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "initial")
    return r


def _arm(tmp_path, monkeypatch):
    """A repo whose one pre-push runner reports whatever `raws` holds."""
    root = _repo(tmp_path)
    monkeypatch.setattr(config_mod, "_user_config_path",
                        lambda: tmp_path / "no-user-config.toml")
    raws: list[RawFinding] = []
    monkeypatch.setitem(pipeline.RUNNERS, "warn", SimpleNamespace(
        # Labelled as its findings are: the ledger resolves a finding only
        # when the tool that raised it is among the tools that ran.
        run=lambda ctx: RunnerResult(tool="eslint", state=ToolState.OK, returncode=0),
        parse=lambda result, ctx: list(raws)))
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["warn"])
    return root, raws


def _push(root, monkeypatch, capsys, **kw):
    """One pre-push through cmd_check, as the managed hook runs it (`--all`:
    every file is in scope, so a finding that stops appearing is resolved).
    (rc, json report)."""
    monkeypatch.setenv(pushrefs.HOOK_ENV, "pre-push")
    sha = _git(root, "rev-parse", "HEAD")
    monkeypatch.setattr("sys.stdin",
                        io.StringIO(f"refs/heads/main {sha} refs/heads/main {ZERO}\n"))
    capsys.readouterr()
    rc = cmd_check(root, Gate.PRE_PUSH, "all", as_json=True, **kw)
    return rc, json.loads(capsys.readouterr().out)


def _escalated(report):
    return [f["id"] for f in report["findings"] if f.get("escalated_by_ratchet")]


def _baselined(tmp_path, monkeypatch, capsys):
    root, raws = _arm(tmp_path, monkeypatch)
    rc, report = _push(root, monkeypatch, capsys)
    assert rc == 0 and report["fresh_ledger_baseline"] is True   # clean first push
    return root, raws


def test_an_identical_retry_of_a_push_the_ratchet_refused_is_refused_again(
        tmp_path, monkeypatch, capsys):
    root, raws = _baselined(tmp_path, monkeypatch, capsys)
    raws.append(_WARN)

    rc1, first = _push(root, monkeypatch, capsys)
    assert rc1 == 1                                  # control: the ratchet bites
    held = _escalated(first)
    assert len(held) == 1

    rc2, second = _push(root, monkeypatch, capsys)
    assert rc2 == 1, "an identical retry must not pass the warning the first push was refused for"
    assert _escalated(second) == held


def _refused(tmp_path, monkeypatch, capsys):
    """A baselined repo whose last push the ratchet refused. (root, raws, id)."""
    root, raws = _baselined(tmp_path, monkeypatch, capsys)
    raws.append(_WARN)
    rc, report = _push(root, monkeypatch, capsys)
    assert rc == 1
    (fid,) = _escalated(report)
    return root, raws, fid


def _held_now(root):
    from aramid.ledger import Ledger
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        return led.ratchet_held_ids()
    finally:
        led.close()


def _open_now(root):
    from aramid.ledger import Ledger
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        return {fid for fid, rec in led.open_findings().items() if rec.get("status") == "open"}
    finally:
        led.close()


def test_the_console_says_why_a_held_warning_still_blocks(tmp_path, monkeypatch, capsys):
    # On the retry the finding is no longer new, so it is listed under STILL
    # BLOCKING -- where nothing explained a [BLOCK] on a WARN-tier finding,
    # nor that a retry will not get past it (round 357's complaint, again).
    root, _, fid = _refused(tmp_path, monkeypatch, capsys)
    monkeypatch.setenv(pushrefs.HOOK_ENV, "pre-push")
    sha = _git(root, "rev-parse", "HEAD")
    monkeypatch.setattr("sys.stdin",
                        io.StringIO(f"refs/heads/main {sha} refs/heads/main {ZERO}\n"))
    capsys.readouterr()
    assert cmd_check(root, Gate.PRE_PUSH, "all") == 1
    out = capsys.readouterr().out.splitlines()

    expected = (
        f"  1 of these is WARN tier and still blocks because an earlier push was "
        f"refused for it (the pre-push ratchet holds a new warning until it is "
        f"fixed or accepted, so a retry is refused too): {fid}. Fix it, or accept "
        f"it with `aramid override <id> --reason \"...\"` (machine-local) or an "
        f"entry in .aramid-suppressions.toml (committed).")
    assert expected in out
    assert out.index(expected) > out.index(
        next(line for line in out if line.startswith("STILL BLOCKING")))


# ---- what ends a hold -------------------------------------------------------

def test_an_override_releases_the_hold(tmp_path, monkeypatch, capsys):
    from aramid.commands.override import cmd_override
    root, _, fid = _refused(tmp_path, monkeypatch, capsys)
    assert cmd_override(root, fid, "a test harness may build a function at run time") == 0

    rc, report = _push(root, monkeypatch, capsys)
    assert rc == 0
    assert _escalated(report) == []


def test_a_committed_suppression_releases_the_hold(tmp_path, monkeypatch, capsys):
    root, _, fid = _refused(tmp_path, monkeypatch, capsys)
    (root / ".aramid-suppressions.toml").write_text(
        "[[suppress]]\n"
        f'id = "{fid}"\n'
        'tool = "eslint"\n'
        'rule = "no-unused-vars"\n'
        'path = "a.py"\n'
        'reason = "kept for the public API"\n',
        encoding="utf-8")

    rc, report = _push(root, monkeypatch, capsys)
    assert rc == 0
    assert _escalated(report) == []


def test_a_fix_ends_the_hold_and_a_reintroduction_is_judged_afresh(tmp_path, monkeypatch, capsys):
    # A fix resolves the finding; bringing the same line back re-detects it,
    # and a re-detection starts the finding over: the ratchet judges it by
    # `new_ids` as it always has (a known id is not new), not by the old hold.
    root, raws, fid = _refused(tmp_path, monkeypatch, capsys)
    raws.clear()
    assert _push(root, monkeypatch, capsys)[0] == 0
    assert fid not in _open_now(root)                        # control: it IS fixed
    raws.append(_WARN)

    rc, report = _push(root, monkeypatch, capsys)
    assert rc == 0
    assert fid not in _held_now(root)


def test_a_rebaseline_releases_the_hold(tmp_path, monkeypatch, capsys):
    from aramid.commands.rebaseline import cmd_rebaseline
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.ALL, ["warn"])
    root, _, fid = _refused(tmp_path, monkeypatch, capsys)
    assert cmd_rebaseline(root, yes=True) == 0
    capsys.readouterr()

    rc, report = _push(root, monkeypatch, capsys)
    assert rc == 0
    assert fid not in _held_now(root)


# ---- what never holds ---------------------------------------------------------

def test_a_fresh_clones_waved_warnings_are_not_held(tmp_path, monkeypatch, capsys):
    # The fresh-ledger rule waves a first push's legacy warnings through. If
    # they were held, the clone's SECOND push would be refused for warnings
    # nobody added: an unattended red on every fresh clone in the fleet.
    root, raws = _arm(tmp_path, monkeypatch)
    raws.append(_WARN)
    rc1, first = _push(root, monkeypatch, capsys)
    assert rc1 == 0 and first["fresh_ledger_baseline"] is True
    assert first["grandfathered"]                       # control: it WAS escalated

    rc2, second = _push(root, monkeypatch, capsys)
    assert rc2 == 0
    assert _held_now(root) == set()


def test_a_no_record_push_holds_nothing(tmp_path, monkeypatch, capsys):
    # `--no-record` runs against a snapshot; its refusal must leave the real
    # ledger exactly as it was, holds included.
    root, raws = _baselined(tmp_path, monkeypatch, capsys)
    raws.append(_WARN)
    rc, _ = _push(root, monkeypatch, capsys, record=False)
    assert rc == 1
    assert _held_now(root) == set()


# ---- the ledger's ordering rule -----------------------------------------------

def _ledger_with(tmp_path, *steps):
    from aramid.ledger import Ledger
    from aramid.models import Event, EventType
    led = Ledger(tmp_path / "l.db")
    for kind, payload, fid in steps:
        led.append(Event(EventType(kind), "run", "2026-12-03T00:00:00Z",
                         finding_id=fid, payload=payload))
    return led


def test_a_hold_written_after_a_baseline_holding_the_id_still_holds(tmp_path):
    # A linked worktree's first push writes its baseline (every finding,
    # held ones included) BEFORE its RUN_FINISHED, under the same `at`.
    led = _ledger_with(tmp_path,
                       ("finding_detected", {}, "f1"),
                       ("baseline_snapshot", {"ids": ["f1"]}, None),
                       ("run_finished", {"blocking": 1, "held": ["f1"]}, None))
    try:
        assert led.ratchet_held_ids() == {"f1"}
    finally:
        led.close()


def test_a_baseline_after_the_hold_releases_it(tmp_path):
    led = _ledger_with(tmp_path,
                       ("finding_detected", {}, "f1"),
                       ("run_finished", {"blocking": 1, "held": ["f1"]}, None),
                       ("baseline_snapshot", {"ids": ["f1"]}, None))
    try:
        assert led.ratchet_held_ids() == set()
    finally:
        led.close()


def test_a_run_that_held_nothing_writes_no_held_key(tmp_path):
    from aramid.ledger import Ledger
    from aramid.models import EventType
    led = Ledger(tmp_path / "l.db")
    try:
        led.defer_finish = True
        led.record_run("r1", "2026-12-03T00:00:00Z", "pre-push", set(), set(), [])
        assert led.finish_run("r1", blocking=0, held=set())
        (fin,) = [e for e in led.events() if e.type == EventType.RUN_FINISHED]
        assert "held" not in fin.payload
    finally:
        led.close()
