"""Unit-scope twins of the pre-push hook-stdin contract in `cmd_check`
(tests/integration/test_check_push_drift.py has the full drift story).

They exist because the drain's mutation consumer confirms against
`pytest -q tests/unit` (this repo's `[mutation].test_command`), and the
18:00Z drain of 2026-09-04 reported three survivors on this code that the
integration suite kills and the unit suite did not:

- `return 3` -> `return 4` on the engine-error exit before the gate;
- `hook_text or ""` -> `hook_text and ""`, which turns every real push
  into "nothing to push" and skips the gate;
- `return 0` -> `return 1` on the empty-ref-list exit.
The 2026-09-10 worktree derivation of the pending re-tests added a
fourth, 9e7dc6eb: `exit_code in (2, 3)` -> `(3, 3)` on the --strict
remap, which lets a DEGRADED gate (one tool missing) pass CI's
`--all --strict` run; tests/integration/test_check.py pins it, the
unit suite did not.
The 10:00Z drain of 2026-09-10 (the first over 79113d8) reported two more
in the same function, and the suppression file had carried a third since
2026-09-07 -- all three killed by tests/integration and by nothing in
tests/unit:

- `if not record:` -> `if record:` (79d4ae8f), which prints the no-record
  notice on every recording run and never on a snapshot run;
- `gate is PRE_PUSH and not has_baseline()` -> `or` (177075af), which
  makes every pre-push fresh and every pre-commit write a baseline;
- `exit_code = 2 if result.degraded else 0` -> `else 1` (d05c1a697), which
  turns the fresh-ledger downgrade back into a block.

A worktree derivation of all 19 cmd_check mutants with those three
pinned found three more the unit suite did not kill:

- `exit_code == 1 and not _has_genuine_block(...)` -> `or`, which
  grandfathers a genuine secret on the first push of a fresh clone;
- `exit_code = 1` -> `= 2` on a ref that moved during the gate, which
  turns the failure into a DEGRADED the non-CI shim maps to 0;
- `return 3` -> `return 4` on the mid-run engine-error handler (the
  pre-gate handler was already pinned; the second one was not).

Same harness as the integration file: a scratch repo whose only pre-push
runner is a fake, so the whole pipeline runs in about a second.
"""
import io
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from aramid import config as config_mod
from aramid import fleet, pipeline, pushrefs
from aramid.commands.check import cmd_check
from aramid.ledger import Ledger
from aramid.models import EventType, Gate
from aramid.normalizer import RawFinding
from aramid.runners.base import RunnerResult, ToolState

ZERO = "0" * 40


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
    root = _repo(tmp_path)
    monkeypatch.setattr(config_mod, "_user_config_path",
                        lambda: tmp_path / "no-user-config.toml")
    calls = []

    def run(ctx):
        calls.append("ran")
        return RunnerResult(tool="fake", state=ToolState.OK, returncode=0)

    monkeypatch.setitem(pipeline.RUNNERS, "fake",
                        SimpleNamespace(run=run, parse=lambda result, ctx: []))
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["fake"])
    return root, _git(root, "rev-parse", "HEAD"), calls


def _hook_stdin(monkeypatch, sha, text=None):
    monkeypatch.setenv(pushrefs.HOOK_ENV, "pre-push")
    line = f"refs/heads/main {sha} refs/heads/main {ZERO}\n" if text is None else text
    monkeypatch.setattr("sys.stdin", io.StringIO(line))


def _events(root, kind):
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        return [e for e in led.events() if e.type is kind]
    finally:
        led.close()


def test_an_engine_error_before_the_gate_exits_three(tmp_path, monkeypatch, capsys):
    # A config that will not parse dies before any tool runs: exit 3, never
    # a silent 0 and never the strict-remapped 1 -- 3 is what the shim's
    # exit-code table and `drain --help` name as "engine error".
    root = _repo(tmp_path)
    monkeypatch.setattr(config_mod, "_user_config_path",
                        lambda: tmp_path / "no-user-config.toml")
    (root / "aramid.toml").write_text("schema_version = [\n", encoding="utf-8")

    rc = cmd_check(root, Gate.PRE_COMMIT, "staged")

    assert rc == 3
    assert "engine error" in capsys.readouterr().err
    # --strict remaps DEGRADED (2) to 1; an engine error is already a hard
    # failure (3 blocks in the pre-push shim and fails CI) and keeps its
    # own code so the two stay distinguishable. The docs used to promise
    # a 3 -> 1 remap that no path could reach (the handlers return 3
    # before the remap runs); the code was right, the docs were not.
    assert cmd_check(root, Gate.PRE_COMMIT, "staged", strict=True) == 3


def test_an_empty_ref_list_under_the_marker_exits_zero_and_runs_nothing(
        tmp_path, monkeypatch, capsys):
    root, sha, calls = _arm(tmp_path, monkeypatch)
    _hook_stdin(monkeypatch, sha, text="")

    rc = cmd_check(root, Gate.PRE_PUSH, "range")

    assert rc == 0
    assert calls == []
    assert "nothing to push" in capsys.readouterr().err
    assert _events(root, EventType.RUN_STARTED) == []


def test_refs_under_the_marker_reach_the_gate(tmp_path, monkeypatch):
    # The lines git hands the hook are the refs the gate certifies. A push
    # that ships something must RUN the gate; a bookkeeping slip that reads
    # those lines as empty would wave every real push through as "nothing
    # to push".
    root, sha, calls = _arm(tmp_path, monkeypatch)
    _hook_stdin(monkeypatch, sha)

    rc = cmd_check(root, Gate.PRE_PUSH, "range")

    assert rc == 0
    assert calls == ["ran"]
    started = _events(root, EventType.RUN_STARTED)[-1].payload
    assert started["hook"] is True
    assert started["refs"] and started["refs"][0]["local_sha"] == sha


def test_the_remote_the_hook_names_rides_on_every_certified_ref(tmp_path, monkeypatch):
    # git hands the pre-push hook the remote's name as $1 and the shim
    # exports it; each certified ref carries it to the departure reader,
    # which then judges against THAT remote (llm-review 6ddc2128b981).
    root, sha, calls = _arm(tmp_path, monkeypatch)
    certified = []
    certify = pushrefs.certify

    def spy(*a, **k):
        certified.append(certify(*a, **k))
        return certified[-1]
    monkeypatch.setattr(pushrefs, "certify", spy)
    _hook_stdin(monkeypatch, sha)
    monkeypatch.setenv(pushrefs.REMOTE_ENV, "fork")

    assert cmd_check(root, Gate.PRE_PUSH, "range") == 0
    assert calls == ["ran"]
    assert [(r.local_sha, r.remote) for r in certified[-1].refs] == [(sha, "fork")]


def test_strict_turns_a_degraded_gate_into_a_failure(tmp_path, monkeypatch):
    # A missing tool degrades the gate to exit 2; `--strict` (what CI runs)
    # must make that a 1, and a non-strict run must leave it a 2. Both arms
    # in one test: a remap that fires on the wrong code, or never, fails
    # one of them.
    root = _repo(tmp_path)
    monkeypatch.setattr(config_mod, "_user_config_path",
                        lambda: tmp_path / "no-user-config.toml")
    led = Ledger(root / ".aramid" / "ledger.db")   # pre-baselined: the
    led.write_baseline("seed", "2026-01-01T00:00:00+00:00", set())  # fresh-
    led.close()                                     # clone rule stays out
    monkeypatch.setitem(pipeline.RUNNERS, "fake", SimpleNamespace(
        run=lambda ctx: RunnerResult(tool="fake", state=ToolState.MISSING),
        parse=lambda result, ctx: []))
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_COMMIT, ["fake"])

    assert cmd_check(root, Gate.PRE_COMMIT, "staged", strict=False) == 2
    assert cmd_check(root, Gate.PRE_COMMIT, "staged", strict=True) == 1


def test_strict_leaves_a_clean_gate_at_zero(tmp_path, monkeypatch):
    # The remap fires on exactly the degraded code: a clean run under
    # --strict is still a 0 (a remap keyed on `!= 2` would fail every
    # green CI run).
    root, sha, calls = _arm(tmp_path, monkeypatch)
    led = Ledger(root / ".aramid" / "ledger.db")
    led.write_baseline("seed", "2026-01-01T00:00:00+00:00", set())
    led.close()
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_COMMIT, ["fake"])

    assert cmd_check(root, Gate.PRE_COMMIT, "staged", strict=True) == 0
    assert calls == ["ran"]


def test_the_no_record_notice_belongs_to_a_no_record_run_only(tmp_path, monkeypatch, capsys):
    # `record=False` runs against a SNAPSHOT of the ledger and says so on
    # stderr. A recording run must not print that notice (a CI log would
    # read "nothing was written" beside a run that wrote everything), and a
    # snapshot run must leave the real ledger exactly as the recording run
    # left it. 79d4ae8f: `if not record` -> `if record` swaps the two.
    root, sha, calls = _arm(tmp_path, monkeypatch)
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_COMMIT, ["fake"])

    assert cmd_check(root, Gate.PRE_COMMIT, "staged") == 0
    assert "no-record" not in capsys.readouterr().err
    recorded = [e.run_id for e in _events(root, EventType.RUN_STARTED)]
    assert len(recorded) == 1

    assert cmd_check(root, Gate.PRE_COMMIT, "staged", record=False) == 0
    assert "no-record -- running against a snapshot of the ledger" in capsys.readouterr().err
    assert [e.run_id for e in _events(root, EventType.RUN_STARTED)] == recorded
    assert calls == ["ran", "ran"]


def test_only_a_pre_push_on_a_ledger_with_no_baseline_is_fresh(tmp_path, monkeypatch, capsys):
    # The fresh-ledger rule (write the baseline, grandfather legacy findings)
    # is the CONJUNCTION of two facts: the gate is pre-push AND the ledger
    # has no baseline yet. Either half alone must not fire it: a pre-commit
    # on a new ledger writes no snapshot (the first pre-push owns it), and a
    # pre-push on a baselined ledger neither rewrites the snapshot nor
    # reports itself fresh -- it would grandfather every ratchet escalation
    # on every push. 177075af: `and` -> `or` fires it on either half.
    root, sha, calls = _arm(tmp_path, monkeypatch)
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_COMMIT, ["fake"])

    assert cmd_check(root, Gate.PRE_COMMIT, "staged") == 0
    capsys.readouterr()
    assert _events(root, EventType.BASELINE_SNAPSHOT) == []

    _hook_stdin(monkeypatch, sha)
    assert cmd_check(root, Gate.PRE_PUSH, "range", as_json=True) == 0
    assert json.loads(capsys.readouterr().out)["fresh_ledger_baseline"] is True
    first = [e.run_id for e in _events(root, EventType.BASELINE_SNAPSHOT)]
    assert len(first) == 1

    _hook_stdin(monkeypatch, sha)
    assert cmd_check(root, Gate.PRE_PUSH, "range", as_json=True) == 0
    assert json.loads(capsys.readouterr().out)["fresh_ledger_baseline"] is False
    assert [e.run_id for e in _events(root, EventType.BASELINE_SNAPSHOT)] == first
    assert calls == ["ran", "ran", "ran"]


_LEGACY_WARN = RawFinding(tool="eslint", rule="no-unused-vars", severity_raw="1",
                          file="a.py", line=1, message="unused var")


def _warn_runner():
    # A WARN-tier finding that the pre-push ratchet escalates to BLOCK on a
    # ledger that has never seen it -- which on a brand-new ledger is every
    # finding, so the pipeline answers 1 for a repo whose only defect is a
    # lint warning that predates aramid.
    return SimpleNamespace(run=lambda ctx: RunnerResult(tool="warn", state=ToolState.OK),
                           parse=lambda result, ctx: [_LEGACY_WARN])


def test_a_fresh_ledger_grandfathers_a_ratchet_escalation_to_zero(tmp_path, monkeypatch, capsys):
    # Unit twin of tests/integration/test_check.py
    # ::test_fresh_ledger_downgrade_is_recorded_in_the_json_report. The
    # first pre-push writes the baseline and downgrades the escalated 1 to
    # the code the run earned without the escalation: 0 when every tool
    # ran. d05c1a697: `else 0` -> `else 1` blocks the very first push of
    # every fresh clone on legacy warnings.
    root, sha, calls = _arm(tmp_path, monkeypatch)
    monkeypatch.setitem(pipeline.RUNNERS, "warn", _warn_runner())
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["warn"])
    _hook_stdin(monkeypatch, sha)

    rc = cmd_check(root, Gate.PRE_PUSH, "range", as_json=True)
    report = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert report["exit_code"] == 0
    assert report["fresh_ledger_baseline"] is True
    escalated = [f["id"] for f in report["findings"] if f["escalated_by_ratchet"]]
    assert escalated, "the fixture must produce a ratchet-escalated finding"
    assert sorted(report["grandfathered"]) == sorted(escalated)
    assert report["degraded"] == []


def test_a_fresh_ledger_grandfathers_a_ratchet_escalation_to_two_when_a_tool_is_missing(
        tmp_path, monkeypatch, capsys):
    # Same downgrade, degraded run: a missing WARN-tier tool beside the
    # escalated finding must come out as 2, not 0 (the operator still has
    # to see the degradation) and not 1 (the escalation is still
    # grandfathered). The missing tool is deliberately NOT a block-tier key
    # -- that would be a genuine block and no downgrade at all.
    root, sha, calls = _arm(tmp_path, monkeypatch)
    monkeypatch.setitem(pipeline.RUNNERS, "warn", _warn_runner())
    monkeypatch.setitem(pipeline.RUNNERS, "absent", SimpleNamespace(
        run=lambda ctx: RunnerResult(tool="absent", state=ToolState.MISSING),
        parse=lambda result, ctx: []))
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["warn", "absent"])
    _hook_stdin(monkeypatch, sha)

    rc = cmd_check(root, Gate.PRE_PUSH, "range", as_json=True)
    report = json.loads(capsys.readouterr().out)

    assert rc == 2
    assert report["exit_code"] == 2
    assert report["fresh_ledger_baseline"] is True
    assert report["degraded"] == ["absent"]
    assert report["grandfathered"], "the escalation must still be grandfathered"


def test_a_fresh_ledger_never_grandfathers_a_genuine_block(tmp_path, monkeypatch, capsys):
    # Unit twin of tests/integration/test_check.py
    # ::test_fresh_ledger_prepush_genuine_secret_still_blocks. The downgrade
    # is for the ratchet escalation ONLY -- exit 1 AND no genuine block. A
    # real secret on the first push of a fresh clone blocks; the baseline is
    # still written, nothing is grandfathered and the downgrade notice stays
    # silent. `and` -> `or` on that condition waves the secret through
    # (derived 2026-09-10 in a worktree: unkilled by the full unit suite).
    root, sha, calls = _arm(tmp_path, monkeypatch)
    secret = RawFinding(tool="gitleaks", rule="generic-api-key", severity_raw="high",
                        file="a.py", line=1, message="found a key", secret="AKIA1234567890AB")
    monkeypatch.setitem(pipeline.RUNNERS, "gitleaks", SimpleNamespace(
        run=lambda ctx: RunnerResult(tool="gitleaks", state=ToolState.OK),
        parse=lambda result, ctx: [secret]))
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["gitleaks"])
    _hook_stdin(monkeypatch, sha)

    rc = cmd_check(root, Gate.PRE_PUSH, "range", as_json=True)
    out, err = capsys.readouterr()
    report = json.loads(out)

    assert rc == 1
    assert report["exit_code"] == 1
    assert report["fresh_ledger_baseline"] is True
    assert report["grandfathered"] == []
    assert "legacy findings do not block" not in err


def test_a_ref_that_moves_during_the_gate_fails_the_push(tmp_path, monkeypatch, capsys):
    # Unit twin of tests/integration/test_check_push_drift.py
    # ::test_a_commit_during_the_gate_fails_it_and_is_recorded. A certified
    # ref that moved while the gate ran voids the certification, and git
    # will not say so (over smart HTTP it ships the moved tip). That is a
    # FAILURE, 1: a 2 would read as DEGRADED, which the non-CI shim maps to
    # 0 and lets the uncertified tip ship (derived 2026-09-10 in a
    # worktree: `= 1` -> `= 2` unkilled by the full unit suite).
    root, sha, calls = _arm(tmp_path, monkeypatch)

    def run(ctx):
        calls.append("ran")
        (ctx.root / "b.py").write_text("y = 2\n", encoding="utf-8")
        _git(ctx.root, "add", "b.py")
        _git(ctx.root, "commit", "-q", "-m", "landed while the gate ran")
        return RunnerResult(tool="fake", state=ToolState.OK, returncode=0)

    monkeypatch.setitem(pipeline.RUNNERS, "fake",
                        SimpleNamespace(run=run, parse=lambda result, ctx: []))
    _hook_stdin(monkeypatch, sha)

    rc = cmd_check(root, Gate.PRE_PUSH, "range", as_json=True)
    out, err = capsys.readouterr()
    report = json.loads(out)
    new = _git(root, "rev-parse", "HEAD")

    assert rc == 1
    assert report["exit_code"] == 1
    assert report["refs_moved"] == [{"ref": "refs/heads/main", "before": sha, "after": new}]
    assert f"main moved during the gate: {sha[:7]} -> {new[:7]}" in err
    assert calls == ["ran"]


def test_an_engine_error_mid_run_exits_three_and_records_a_red_row(tmp_path, monkeypatch, capsys):
    # Unit twin of tests/integration/test_check_fleet.py
    # ::test_an_engine_error_mid_run_records_a_red_row_and_still_exits_3.
    # cmd_check has TWO engine-error handlers: before the ledger opens
    # (pinned above) and around the gate itself. A gate that dies mid-run is
    # an engine error, 3 -- not 4, which no exit-code table names and the
    # pre-push shim would not block on (derived 2026-09-10 in a worktree:
    # `return 3` -> `return 4` unkilled by the full unit suite). The fleet
    # row says the gate died rather than passed.
    root, sha, calls = _arm(tmp_path, monkeypatch)
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_COMMIT, ["fake"])

    def boom(*a, **k):
        raise RuntimeError("injected")
    monkeypatch.setattr(pipeline, "run_gate", boom)

    rc = cmd_check(root, Gate.PRE_COMMIT, "staged")

    assert rc == 3
    assert "engine error: injected" in capsys.readouterr().err
    assert calls == []
    (row,) = fleet.read_rows()
    assert row["engine_error"] is True
    assert row["exit_code"] == 3


# ------------------------------------------- a ref that is not checked out ---

def _side(root) -> str:
    _git(root, "checkout", "-q", "-b", "side")
    (root / "b.py").write_text("y = 2\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "side work")
    sha = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "main")
    return sha


def test_a_push_of_a_branch_that_is_not_checked_out_is_refused_unexamined(
        tmp_path, monkeypatch, capsys):
    # Breaks if `git push origin other-branch` from a clean checkout passes
    # again: the gate reads the checked-out files, not the commit git names.
    root, _head, calls = _arm(tmp_path, monkeypatch)
    side = _side(root)
    _hook_stdin(monkeypatch, side,
                text=f"refs/heads/side {side} refs/heads/side {ZERO}\n")

    rc = cmd_check(root, Gate.PRE_PUSH, "range")

    assert rc == 1
    assert calls == []                                  # nothing ran on the wrong tree
    err = capsys.readouterr().err
    assert f"aramid: pre-push: refused -- side is at {side[:12]}" in err
    assert "`git switch side`" in err
    assert _events(root, EventType.RUN_STARTED) == []   # no row: no tool vouched


def test_the_refusal_is_not_softened_by_a_fresh_ledger(tmp_path, monkeypatch):
    # Breaks if the refusal moves below the fresh-ledger downgrade, which
    # waves a first push through.
    root, _head, _calls = _arm(tmp_path, monkeypatch)
    side = _side(root)
    assert not (root / ".aramid" / "ledger.db").exists()
    _hook_stdin(monkeypatch, side,
                text=f"refs/heads/side {side} refs/heads/side {ZERO}\n")
    assert cmd_check(root, Gate.PRE_PUSH, "range", strict=True) == 1


def test_a_push_of_the_checked_out_branch_still_runs_the_gate(tmp_path, monkeypatch):
    root, head, calls = _arm(tmp_path, monkeypatch)
    _side(root)
    _hook_stdin(monkeypatch, head)
    assert cmd_check(root, Gate.PRE_PUSH, "range") == 0
    assert calls == ["ran"]


# ------------------------------------ a linked worktree's first pre-push ---
# Measured 2026-11-28 on 0.21.0: a linked `git worktree` has its own empty
# `.aramid/`, so its first pre-push was "the first push of a fresh clone" and
# the fresh-ledger rule waved every new warning through, in a repo whose main
# checkout had been gating for months. A worktree is the same repo: its first
# push is judged against what the main checkout's ledger has already seen.

_NEW_WARN = RawFinding(tool="eslint", rule="no-undef", severity_raw="1",
                       file="a.py", line=1, message="undefined name")


def _runner(*raws):
    return SimpleNamespace(run=lambda ctx: RunnerResult(tool="warn", state=ToolState.OK),
                           parse=lambda result, ctx: list(raws))


def _worktree(root) -> tuple[Path, str]:
    wt = root.parent / "wt"
    _git(root, "worktree", "add", "-q", "-b", "wt", str(wt))
    return wt, _git(wt, "rev-parse", "HEAD")


def _push_from(monkeypatch, capsys, where, branch, sha, *raws):
    monkeypatch.setitem(pipeline.RUNNERS, "warn", _runner(*raws))
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["warn"])
    _hook_stdin(monkeypatch, sha,
                text=f"refs/heads/{branch} {sha} refs/heads/{branch} {ZERO}\n")
    capsys.readouterr()
    rc = cmd_check(where, Gate.PRE_PUSH, "range", as_json=True)
    out, err = capsys.readouterr()
    return rc, json.loads(out), err


def _ids(report, rule):
    return [f["id"] for f in report["findings"] if f["rule"] == rule]


def test_a_worktrees_first_push_blocks_a_warning_the_main_checkout_never_saw(
        tmp_path, monkeypatch, capsys):
    # Breaks if a new worktree is again treated as a fresh clone: the warning
    # is new to the whole repo and the ratchet exists to stop exactly that.
    root, sha, _calls = _arm(tmp_path, monkeypatch)
    assert _push_from(monkeypatch, capsys, root, "main", sha, _LEGACY_WARN)[0] == 0
    wt, wsha = _worktree(root)

    rc, report, err = _push_from(monkeypatch, capsys, wt, "wt", wsha, _LEGACY_WARN, _NEW_WARN)

    assert rc == 1
    assert report["exit_code"] == 1
    assert report["fresh_ledger_baseline"] is True
    assert report["grandfathered"] == _ids(report, "no-unused-vars")
    assert _ids(report, "no-undef")[0] not in report["grandfathered"]
    assert "legacy findings do not block" not in err
    assert ("aramid: check: linked worktree -- this is its first pre-push, judged against "
            "the main checkout's ledger: 1 warning new to the main checkout too still "
            "blocks; 1 it already knows does not") in err


def test_a_worktrees_first_push_passes_on_warnings_the_main_checkout_knows(
        tmp_path, monkeypatch, capsys):
    # The other limb: the worktree's empty ledger must not block a push for
    # the repo's whole legacy backlog.
    root, sha, _calls = _arm(tmp_path, monkeypatch)
    assert _push_from(monkeypatch, capsys, root, "main", sha, _LEGACY_WARN)[0] == 0
    wt, wsha = _worktree(root)

    rc, report, err = _push_from(monkeypatch, capsys, wt, "wt", wsha, _LEGACY_WARN)

    assert rc == 0
    assert report["grandfathered"] == _ids(report, "no-unused-vars")
    assert "legacy findings do not block the first pre-push run" in err


def test_a_worktree_of_a_main_checkout_with_no_baseline_is_an_ordinary_fresh_ledger(
        tmp_path, monkeypatch, capsys):
    # Nothing to judge against: the main checkout never pushed either.
    root, _sha, _calls = _arm(tmp_path, monkeypatch)
    wt, wsha = _worktree(root)

    rc, report, _err = _push_from(monkeypatch, capsys, wt, "wt", wsha, _NEW_WARN)

    assert rc == 0
    assert report["grandfathered"] == _ids(report, "no-undef")


def test_the_run_row_counts_only_the_warnings_that_still_block(tmp_path, monkeypatch, capsys):
    root, sha, _calls = _arm(tmp_path, monkeypatch)
    _push_from(monkeypatch, capsys, root, "main", sha, _LEGACY_WARN)
    wt, wsha = _worktree(root)

    _push_from(monkeypatch, capsys, wt, "wt", wsha, _LEGACY_WARN, _NEW_WARN)

    assert [e.payload["blocking"] for e in _events(wt, EventType.RUN_FINISHED)] == [1]


def test_a_main_ledger_that_cannot_be_read_waves_nothing_through(tmp_path, monkeypatch, capsys):
    # The failure direction is chosen: an unreadable main ledger is not "the
    # main checkout knows these". The warning blocks once and says why.
    root, sha, _calls = _arm(tmp_path, monkeypatch)
    _push_from(monkeypatch, capsys, root, "main", sha, _LEGACY_WARN)
    wt, wsha = _worktree(root)
    (root / ".aramid" / "ledger.db").write_bytes(b"not a database" * 64)

    rc, report, err = _push_from(monkeypatch, capsys, wt, "wt", wsha, _LEGACY_WARN)

    assert rc == 1
    assert report["grandfathered"] == []
    assert "the main checkout's ledger could not be read" in err


def test_the_worktree_rule_leaves_the_main_checkouts_ledger_untouched(
        tmp_path, monkeypatch, capsys):
    root, sha, _calls = _arm(tmp_path, monkeypatch)
    _push_from(monkeypatch, capsys, root, "main", sha, _LEGACY_WARN)
    before = (root / ".aramid" / "ledger.db").read_bytes()
    wt, wsha = _worktree(root)

    _push_from(monkeypatch, capsys, wt, "wt", wsha, _LEGACY_WARN, _NEW_WARN)

    assert (root / ".aramid" / "ledger.db").read_bytes() == before
