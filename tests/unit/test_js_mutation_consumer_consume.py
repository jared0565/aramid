"""`consumers.js_mutation.consume` at unit scope: every knob default, skip,
give-up, budget cut, verdict, counter, note and claim, one exact assertion
each.

The drain confirms a mutant against the unit suite alone, and until this
file nothing in it reached `consume` -- the 49 mutants the generator emits
for its body were held by tests/integration/test_js_mutation_consumer.py,
which the drain never runs. The harness is that file's seams and nothing
more: a real tmp git repo (the worktree `consume` cuts is real), a real
ledger, the node_modules link and `<pm> test` resolution faked, and
`run_subprocess` replaced by an ORACLE that reads which mutant the
worktree's calc.js holds and answers a script. The fixture module has one
`&&` per function, so `jsmutate` emits exactly one mutant per function and
an outcome is scripted by function name. `time` is a fixed clock (or a
scripted sequence) so the budget arithmetic is exact."""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
import pytest

from aramid import health
from aramid import jsmutate
from aramid import toolpath
from aramid.consumers import js_mutation as jsc
from aramid.consumers import mutation as pymut
from aramid.consumers.base import DrainContext
from aramid.ledger import Ledger
from aramid.models import Event, EventType, Finding, Gate, Severity, Verdict
from aramid.queue import QueueItem
from aramid.runners.base import RunnerResult, ToolState


def _git(root, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a],
                   cwd=root, check=True, capture_output=True, text=True)


def _sha(root):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, check=True,
                          capture_output=True, text=True).stdout.strip()


def _module(n):
    # distinct operands per function: a mutation id is the LINE CONTENT, so
    # identical `return a && b;` lines would share one id
    body = "".join(f"function f{i}(a{i}, b{i}) {{\n  return a{i} && b{i};\n}}\n"
                   for i in range(1, n + 1))
    return body + "module.exports = { " + ", ".join(f"f{i}" for i in range(1, n + 1)) + " };\n"


def _labels(src):
    """mutant source -> function name, for a module `_module` wrote."""
    lines = src.splitlines()
    out = {}
    for m in jsmutate.generate_mutants(src, set(range(1, len(lines) + 1))):
        out[m.source] = lines[m.line - 2].split("(")[0].replace("function ", "")
    return out


def _repo(tmp_path, n=3, *, node_modules=True, lock=False, test_script=True, extra=None):
    """calc.js is new at head (every line in range); package.json is at base."""
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    pkg = {"name": "x", "scripts": {"test": "node test.js"}} if test_script else {"name": "x"}
    (r / "package.json").write_text(json.dumps(pkg) + "\n", encoding="utf-8")
    (r / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    if lock:
        (r / "package-lock.json").write_text("{}\n", encoding="utf-8")
    if node_modules:
        (r / "node_modules").mkdir()
        (r / "node_modules" / ".marker").write_text("deps", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    base = _sha(r)
    (r / "calc.js").write_text(_module(n), encoding="utf-8")
    for rel, body in (extra or {}).items():
        (r / rel).parent.mkdir(parents=True, exist_ok=True)
        (r / rel).write_text(body, encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "head")
    return r, base, _sha(r)


PASS = RunnerResult(tool="npm", state=ToolState.OK, returncode=0)
FAIL = RunnerResult(tool="npm", state=ToolState.OK, returncode=1)
TIMEOUT = RunnerResult(tool="npm", state=ToolState.TIMEOUT)
CRASHED = RunnerResult(tool="npm", state=ToolState.CRASHED, returncode=0)


class Oracle:
    """`run_subprocess` for `npm test` in the worktree: labels calc.js (BASE,
    f<n>, or ?), answers `outcomes[label]` -- a RunnerResult, a list of them
    consumed in order (the baseline and the final confirm are both BASE),
    or a callable(wt) for a side effect or a raise -- and records
    (label, timeout_s, argv)."""

    def __init__(self, original, outcomes, default=FAIL):
        self.labels = _labels(original)
        self.original = original
        self.outcomes = {k: (list(v) if isinstance(v, list) else v) for k, v in outcomes.items()}
        self.default = default
        self.calls = []
        self.envs = []

    def __call__(self, argv, cwd, timeout_s, env=None):
        p = Path(cwd) / "calc.js"
        try:
            src = p.read_text(encoding="utf-8")
            label = "BASE" if src == self.original else self.labels.get(src, "?")
        except OSError:
            label = "DIR"
        self.calls.append((label, timeout_s, list(argv)))
        self.envs.append((Path(cwd), env))
        spec = self.outcomes.get(label, PASS if label == "BASE" else self.default)
        if isinstance(spec, list):
            spec = spec.pop(0)
        if callable(spec):
            spec = spec(Path(cwd))
        return spec


def _run(r, base, head, monkeypatch, cfg, outcomes=None, *, default=FAIL, clock=(100.0,),
         item_id="q1", link=True):
    original = (r / "calc.js").read_text(encoding="utf-8") if (r / "calc.js").exists() else ""
    oracle = Oracle(original, outcomes or {}, default)
    monkeypatch.setattr(jsc, "run_subprocess", oracle)
    monkeypatch.setattr(jsc, "_pm_test_argv", lambda pm: [pm, "test"] if pm == "npm" else None)
    if link is True:
        monkeypatch.setattr(jsc, "_link_node_modules", lambda src, wt: True)
    else:
        monkeypatch.setattr(jsc, "_link_node_modules", link)
    monkeypatch.setattr(jsc, "_unlink_node_modules", lambda wt: None)
    seq = list(clock)

    def monotonic():
        return seq.pop(0) if len(seq) > 1 else seq[0]
    monkeypatch.setattr(jsc, "time", SimpleNamespace(monotonic=monotonic))
    led = Ledger(r / ".aramid" / "ledger.db")
    item = QueueItem(id=item_id, base=base, head=head, score=55, reasons=("t",),
                     state="queued", created_at="t", updated_at="t")
    try:
        res = jsc.consume(item, DrainContext(root=r, cfg=SimpleNamespace(js_mutation=cfg,
                                                                         ignore_paths=[]),
                                             ledger=led, clock=lambda: "t"))
    finally:
        led.close()
    return res, oracle


ZERO = {"generated": 0, "tested": 0, "killed": 0, "survived": 0, "timeouts": 0, "errors": 0,
        "unconfirmed_kills": 0, "killed_fps": [], "truncated": False, "baseline_s": 0.0}


def _stats(res, **expect):
    want = {**ZERO, **expect}
    assert res.extra == want, {k: (res.extra.get(k), want[k]) for k in want
                               if res.extra.get(k) != want[k]}


def fp(r, func, rel="calc.js"):
    lines = (r / rel).read_text(encoding="utf-8").splitlines()
    line = next(i for i, ln in enumerate(lines) if ln.startswith(f"function {func}(")) + 2
    return jsc._mutant_fp(rel, "logical-swap", line, lines)


def _seed_open(r, fid):
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        led.record_run("seed", "2026-08-10T00:00:00+00:00", "drain", set(), set(),
                       [Finding(id=fid, tool="js-mutation", rule="logical-swap",
                                severity_raw="medium", severity=Severity.MEDIUM,
                                verdict=Verdict.WARN, file="calc.js", line=2,
                                message="mutant survived", evidence="", gate=Gate.ALL)])
    finally:
        led.close()


def _seed_notes(r, n, note, item_id="q1"):
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        for k in range(n):
            led.append(Event(EventType.CONSUMER_RUN_FINISHED, f"d{k}",
                             f"2026-08-10T0{k}:00:00+00:00",
                             payload={"consumer": "js_mutation", "item_id": item_id,
                                      "state": "degraded", "note": note, "duration_s": 1.0}))
    finally:
        led.close()


def _no_worktrees(r):
    out = subprocess.run(["git", "worktree", "list"], cwd=r, check=True,
                         capture_output=True, text=True).stdout
    return len([ln for ln in out.splitlines() if ln.strip()]) == 1


# --------------------------------------------------------------- skips --

def test_disabled_says_so_before_git_is_asked(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    monkeypatch.setattr(jsc.gitutil, "diff_new_lines",
                        lambda *a: (_ for _ in ()).throw(AssertionError("git was asked")))

    res, oracle = _run(r, base, head, monkeypatch, {"enabled": False})

    assert (res.state, res.note) == ("ok", "disabled") and oracle.calls == []


def test_a_range_of_only_tests_and_non_js_files_is_an_ok_skip(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 0, extra={"calc.test.js": _module(2),
                                              "__tests__/x.js": _module(1),
                                              "a.spec.ts": _module(1), "calc.py": "a >= 1\n"})
    (r / "calc.js").unlink()
    _git(r, "commit", "-q", "-a", "-m", "drop calc")
    head = _sha(r)

    res, oracle = _run(r, base, head, monkeypatch, None)

    assert (res.state, res.note) == ("ok", "no js files in range") and oracle.calls == []


def test_a_repo_without_an_npm_test_script_is_an_ok_skip(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, test_script=False)

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert (res.state, res.note) == ("ok", "no js test stack (mutation skipped)")
    assert oracle.calls == []


def test_a_package_manager_that_is_not_on_path_is_an_ok_skip(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    (r / "pnpm-lock.yaml").write_text("", encoding="utf-8")

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert (res.state, res.note) == ("ok", "js package manager not found (mutation skipped)")
    assert oracle.calls == []


def test_missing_node_modules_is_an_ok_skip(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, node_modules=False)

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert (res.state, res.note) == ("ok", "node_modules not installed (js mutation skipped)")
    assert oracle.calls == []


# ------------------------------------------------------------- give-ups --

def test_three_baseline_timeouts_on_any_item_give_up_with_the_budget_named(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    _seed_notes(r, 3, pymut.timeout_note_prefix(480.0, "npm test") + " (last seen @ x)",
                item_id="older")

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert (res.state, res.note) == (
        "ok", "js mutation giving up: npm test does not fit the 480s baseline budget after"
              " 3 attempts -- raise [js_mutation].baseline_timeout_s")
    assert oracle.calls == []


def _seed_green(r, item_id="older"):
    """One finished run whose baseline went green, as `consume` records it."""
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        led.append(Event(EventType.CONSUMER_RUN_FINISHED, "g", "2026-08-10T05:00:00+00:00",
                         payload={"consumer": "js_mutation", "item_id": item_id,
                                  "state": "ok", "note": "0 survivor(s) of 2 mutant(s) tested",
                                  "duration_s": 900.0, "baseline_s": 412.5}))
    finally:
        led.close()


def test_a_green_baseline_after_the_timeouts_releases_the_give_up(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    timeout = pymut.timeout_note_prefix(480.0, "npm test") + " (last seen @ x)"
    _seed_notes(r, 2, timeout, item_id="older")
    _seed_green(r)
    _seed_notes(r, 1, timeout, item_id="newer")

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert res.state == "ok" and "giving up" not in res.note, res.note
    assert len(oracle.calls) == 4, "baseline + 3 mutants"


def test_a_completed_run_records_the_baseline_it_measured(tmp_path, monkeypatch):
    """The marker the timeout give-up resets on, and the number an operator
    sizes `baseline_timeout_s` against -- the Python consumer's `baseline_s`."""
    r, base, head = _repo(tmp_path, 1)
    measured = RunnerResult(tool="npm", state=ToolState.OK, returncode=0, duration_s=412.5)

    res, _oracle = _run(r, base, head, monkeypatch, {}, {"BASE": measured})

    assert res.extra.get("baseline_s") == 412.5


def test_three_failing_baselines_at_this_item_give_up(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    _seed_notes(r, 3, pymut.failing_note_prefix(head))

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert (res.state, res.note) == ("ok", "js mutation giving up: baseline persistently failing")
    assert oracle.calls == []


def test_three_stalled_baselines_at_this_item_and_head_give_up(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    _seed_notes(r, 3, pymut.stalled_note(301.0, head))

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert (res.state, res.note) == (
        "ok", f"js mutation giving up: baseline persistently stalls (last seen @ {head[:12]})"
              " -- fix the hang, or raise [timeouts].stall_s if the suite legitimately idles"
              " that long")
    assert oracle.calls == []


def test_three_stalled_baselines_at_another_head_do_not_give_up(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    _seed_notes(r, 3, pymut.stalled_note(301.0, "f" * 40))

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert res.state == "ok" and "giving up" not in res.note
    assert len(oracle.calls) == 4, "baseline + 3 mutants"


def test_three_link_failures_at_this_item_give_up(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    _seed_notes(r, 3, jsc.link_note_prefix(head) + ": mklink /J failed")

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert (res.state, res.note) == (
        "ok", "js mutation giving up: node_modules link persistently failing")
    assert oracle.calls == []


def test_two_of_each_do_not_give_up(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    _seed_notes(r, 2, pymut.timeout_note_prefix(480.0, "npm test"), item_id="older")
    _seed_notes(r, 2, pymut.failing_note_prefix(head))
    _seed_notes(r, 2, jsc.link_note_prefix(head))
    _seed_notes(r, 2, pymut.stalled_note(301.0, head))

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert res.state == "ok" and len(oracle.calls) == 4, "baseline + 3 mutants"


def test_every_worktree_subprocess_carries_the_consumer_marker(tmp_path, monkeypatch):
    """The Python consumers get the marker from `worktree_import_env`; this
    one builds its own env for `npm test`, so it has to carry it itself --
    or a `package.json` script that runs `aramid init` registers the
    checkout as a fleet member (the fuzz consumer's shape, 2026-09-18)."""
    r, base, head = _repo(tmp_path)

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert res.state == "ok" and len(oracle.envs) == 4, "baseline + 3 mutants"
    for cwd, env in oracle.envs:
        assert (env or {}).get("ARAMID_CONSUMER_WORKTREE") == str(cwd)


# ------------------------------------------------- worktree and baseline --

def test_a_worktree_that_cannot_be_added_degrades_with_200_chars_of_stderr(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    real = jsc.gitutil._run

    def failing(root, *args, **kw):
        if args[:2] == ("worktree", "add"):
            return subprocess.CompletedProcess(args, 1, stdout="", stderr=" " + "x" * 250)
        return real(root, *args, **kw)
    monkeypatch.setattr(jsc.gitutil, "_run", failing)

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert (res.state, res.note) == ("degraded", "worktree add failed: " + "x" * 200)
    assert oracle.calls == []


def test_a_worktree_failure_with_no_stderr_still_reads(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    real = jsc.gitutil._run

    def failing(root, *args, **kw):
        if args[:2] == ("worktree", "add"):
            return subprocess.CompletedProcess(args, 128, stdout="", stderr=None)
        return real(root, *args, **kw)
    monkeypatch.setattr(jsc.gitutil, "_run", failing)

    res, _ = _run(r, base, head, monkeypatch, {})

    assert res.note == "worktree add failed: "


def test_a_link_failure_degrades_with_150_chars_of_the_error(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)

    def boom(src, wt):
        raise OSError("m" * 200)

    res, oracle = _run(r, base, head, monkeypatch, {}, link=boom)

    assert (res.state, res.note) == ("degraded", jsc.link_note_prefix(head) + ": " + "m" * 150)
    assert oracle.calls == [] and _no_worktrees(r)


def test_a_baseline_timeout_degrades_with_the_budget_the_suite_and_the_head(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)

    res, oracle = _run(r, base, head, monkeypatch, {}, {"BASE": TIMEOUT})

    assert res.state == "degraded"
    assert res.note == (f"{pymut.timeout_note_prefix(480.0, 'npm test')} (last seen @ "
                        f"{head[:12]}) -- attempt 1 of 3: raise [js_mutation].baseline_timeout_s")
    assert oracle.calls == [("BASE", 480.0, ["npm", "test"])], "mutant_timeout_s x 4"
    assert _no_worktrees(r)


def test_a_baseline_timeout_counts_the_timeouts_before_it_toward_the_give_up(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    _seed_notes(r, 2, pymut.timeout_note_prefix(480.0, "npm test") + " (last seen @ x)")

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": TIMEOUT})

    assert res.note == (f"{pymut.timeout_note_prefix(480.0, 'npm test')} (last seen @ "
                        f"{head[:12]}) -- attempt 3 of 3: raise [js_mutation].baseline_timeout_s")


def test_a_baseline_idle_at_its_budget_stays_in_the_budget_give_up_family(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    idle = RunnerResult(tool="npm", state=ToolState.TIMEOUT, idle_s=470.0, duration_s=480.0)

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": idle})

    assert (res.state, res.note) == (
        "degraded", f"{pymut.timeout_note_prefix(480.0, 'npm test')} (last seen @ {head[:12]})"
                    " -- attempt 1 of 3: raise [js_mutation].baseline_timeout_s")


def test_a_stalled_baseline_degrades_outside_the_budget_give_up_family(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)
    stalled = RunnerResult(tool="npm", state=ToolState.TIMEOUT, stalled_s=301.0,
                           duration_s=312.0)

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": stalled})

    assert res.state == "degraded"
    assert res.note == (f"baseline stalled (last seen @ {head[:12]}): no CPU or output for"
                        " 301 s -- a hung child, not a slow suite; raise [timeouts].stall_s"
                        " only if the suite legitimately idles that long")
    assert not res.note.startswith(pymut.timeout_note_prefix(480.0, "npm test"))
    assert res.note.startswith(pymut.stalled_note_prefix(head))


def test_a_red_baseline_degrades_with_the_shared_prefix(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)

    res, oracle = _run(r, base, head, monkeypatch, {}, {"BASE": FAIL})

    assert (res.state, res.note) == (
        "degraded", f"{pymut.failing_note_prefix(head)} -- rc 1: (no output)")
    assert len(oracle.calls) == 1


def test_a_baseline_that_crashed_at_rc_0_is_failing_too(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": CRASHED})

    assert (res.state, res.note) == (
        "degraded", f"{pymut.failing_note_prefix(head)} -- rc 0: (no output)")


def test_a_red_baseline_is_degraded_with_the_rc_and_the_last_line_and_a_log(
        tmp_path, monkeypatch):
    """Mirror of the Python consumer's contract: the prefix stays byte-identical
    (the give-up counter matches on it), the suffix says what the counter never
    needed -- the exit code and the last line -- and the output tails land under
    .aramid/logs beside the gate's own logs, named by item and head. Round 243:
    two degraded drains on pawscout-worker with nothing in the repo saying
    which test failed."""
    r, base, head = _repo(tmp_path)
    red = RunnerResult(tool="npm", state=ToolState.OK, returncode=1,
                       raw="RUN v1\n x calc.test.js > adds\n Tests 1 failed | 4 passed\n")

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": red})

    assert res.state == "degraded"
    assert res.note == (f"{pymut.failing_note_prefix(head)} -- rc 1: "
                        f"Tests 1 failed | 4 passed")
    log = r / ".aramid" / "logs" / f"js-mutation-baseline-q1-{head[:12]}.log"
    assert log.is_file(), sorted(p.name for p in (r / ".aramid" / "logs").glob("*")) \
        if (r / ".aramid" / "logs").exists() else "no logs dir"
    assert "calc.test.js > adds" in log.read_text(encoding="utf-8")


def test_a_red_baseline_prefers_stderr_for_its_last_line(tmp_path, monkeypatch):
    """A crash before the runner prints its summary puts the traceback on
    stderr; that is the line worth reading, so stderr wins when it has one."""
    r, base, head = _repo(tmp_path)
    red = RunnerResult(tool="npm", state=ToolState.OK, returncode=2,
                       raw="RUN v1\n", stderr="Error: Cannot find module 'vitest'\n")

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": red})

    assert res.note == (f"{pymut.failing_note_prefix(head)} -- rc 2: "
                        f"Error: Cannot find module 'vitest'")
    log = r / ".aramid" / "logs" / f"js-mutation-baseline-q1-{head[:12]}.log"
    assert "Error: Cannot find module 'vitest'" in log.read_text(encoding="utf-8")


def test_a_red_baseline_cuts_its_last_line_at_160_characters(tmp_path, monkeypatch):
    """The note is one ledger column; a vitest stack line can run to
    thousands of characters. The cut is 160, and the log keeps the whole line."""
    r, base, head = _repo(tmp_path)
    long = "x" * 200
    red = RunnerResult(tool="npm", state=ToolState.OK, returncode=1, raw=f"RUN v1\n{long}\n")

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": red})

    assert res.note == f"{pymut.failing_note_prefix(head)} -- rc 1: {'x' * 160}"
    log = r / ".aramid" / "logs" / f"js-mutation-baseline-q1-{head[:12]}.log"
    assert long in log.read_text(encoding="utf-8")


def test_the_configured_baseline_budget_wins_over_the_multiple(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path)

    _, oracle = _run(r, base, head, monkeypatch, {"mutant_timeout_s": 10, "baseline_timeout_s": 7})

    assert [t for _, t, _ in oracle.calls] == [7.0, 10.0, 10.0, 10.0]


# -------------------------------------------------------------- verdicts --

def test_every_mutant_verdict_lands_in_its_own_counter(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 6, extra={"other.js": _module(1)})

    def dir_trick(wt):
        p = wt / "calc.js"
        p.unlink()
        p.mkdir()
        return FAIL

    def boom(wt):
        raise RuntimeError("runner blew up")
    res, oracle = _run(r, base, head, monkeypatch, {},
                       {"f1": PASS, "f2": FAIL, "f3": TIMEOUT, "f4": CRASHED, "f5": boom,
                        "f6": dir_trick})

    assert res.state == "ok", res.note
    # f6's restore left calc.js a directory: one error, and other.js's mutant
    # then runs against a tree the oracle labels DIR and fails (a kill)
    _stats(res, generated=7, tested=7, killed=3, survived=1, timeouts=1, errors=3,
           killed_fps=[fp(r, "f2"), fp(r, "f6"), fp(r, "f1", "other.js")])
    assert res.note == "1 survivor(s) of 7 mutant(s) tested"
    assert [(f.tool, f.rule, f.file, f.line, f.message) for f in res.findings] == [
        ("js-mutation", "logical-swap", "calc.js", 2, "mutant survived: && -> ||")]
    assert res.cost == 0.0
    assert res.repaired is not None
    assert (res.repaired.tool, res.repaired.reason, res.repaired.ids, res.repaired.examined) == (
        "js-mutation", "mutant_killed", (), ())
    assert [lab for lab, _, _ in oracle.calls] == ["BASE", "f1", "f2", "f3", "f4", "f5", "f6", "DIR"]
    assert {t for lab, t, _ in oracle.calls if lab != "BASE"} == {120.0}, "mutant_timeout_s"
    assert _no_worktrees(r)


def test_an_unreadable_file_and_a_generator_that_throws_are_errors_not_stops(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 1, extra={"bad.js": "x\n", "zed.js": _module(1)})
    real = jsc.jsmutate.generate_mutants

    def gen(source, lines):
        if source == "x\n":
            raise ValueError("cannot parse")
        return real(source, lines)
    monkeypatch.setattr(jsc.jsmutate, "generate_mutants", gen)

    def swap(wt):
        p = wt / "zed.js"
        p.unlink()
        p.mkdir()
        return PASS

    res, oracle = _run(r, base, head, monkeypatch, {}, {"BASE": [swap, PASS]})

    _stats(res, generated=1, tested=1, killed=1, errors=2, killed_fps=[fp(r, "f1")])
    assert [lab for lab, _, _ in oracle.calls] == ["BASE", "f1"]


# --------------------------------------------------------------- budgets --

def test_max_mutants_defaults_to_20_and_the_21st_is_dropped_with_a_note(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 21)

    res, oracle = _run(r, base, head, monkeypatch, {})

    _stats(res, generated=21, tested=20, killed=20, truncated=True,
           killed_fps=[fp(r, f"f{i}") for i in range(1, 21)])
    assert res.note == "0 survivor(s) of 20 mutant(s) tested (truncated: budget/cap hit, remainder dropped)"
    assert len(oracle.calls) == 21


def test_an_exact_fit_is_not_a_truncation(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)

    res, _ = _run(r, base, head, monkeypatch, {"max_mutants": 2})

    _stats(res, generated=2, tested=2, killed=2, killed_fps=[fp(r, "f1"), fp(r, "f2")])
    assert res.note == "0 survivor(s) of 2 mutant(s) tested"


def test_the_wall_budget_stops_between_mutants_strictly_after_it_is_spent(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 3)
    # started, then one check per mutant: at exactly the (default 600 s)
    # budget the next mutant still runs; past it the rest are dropped
    res, oracle = _run(r, base, head, monkeypatch, {}, clock=(0.0, 600.0, 600.001, 600.001))

    _stats(res, generated=3, tested=1, killed=1, truncated=True, killed_fps=[fp(r, "f1")])
    assert res.duration_s == 600.001


# ---------------------------------------------------------------- claims --

def test_a_recorded_survivor_killed_and_confirmed_on_the_restored_tree_is_claimed(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)
    _seed_open(r, fp(r, "f1"))

    res, oracle = _run(r, base, head, monkeypatch, {}, {"BASE": [PASS, PASS]})

    _stats(res, generated=2, tested=2, killed=2, killed_fps=[fp(r, "f1"), fp(r, "f2")])
    assert res.repaired is not None
    assert (res.repaired.ids, res.repaired.examined) == ((fp(r, "f1"),), (fp(r, "f1"),))
    assert [(lab, t) for lab, t, _ in oracle.calls] == [
        ("BASE", 480.0), ("f1", 120.0), ("f2", 120.0), ("BASE", 480.0)], "one confirm, x4"


def test_a_confirm_that_fails_withholds_the_claim_and_counts_it(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)
    _seed_open(r, fp(r, "f1"))
    _seed_open(r, fp(r, "f2"))

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": [PASS, FAIL]})

    _stats(res, generated=2, tested=2, killed=2, unconfirmed_kills=2,
           killed_fps=[fp(r, "f1"), fp(r, "f2")])
    assert res.repaired is not None and res.repaired.ids == ()
    assert res.repaired.examined == tuple(sorted((fp(r, "f1"), fp(r, "f2"))))


def test_a_confirm_that_crashed_at_rc_0_withholds_too(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 1)
    _seed_open(r, fp(r, "f1"))

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": [PASS, CRASHED]})

    _stats(res, generated=1, tested=1, killed=1, unconfirmed_kills=1, killed_fps=[fp(r, "f1")])
    assert res.repaired is not None and res.repaired.ids == ()


def test_a_kill_of_an_unrecorded_id_buys_no_confirm(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 1)

    res, oracle = _run(r, base, head, monkeypatch, {})

    assert [lab for lab, _, _ in oracle.calls] == ["BASE", "f1"]
    assert res.repaired is not None and res.repaired.ids == () and res.repaired.examined == ()


def test_a_recorded_survivor_that_survives_again_is_re_reported_not_claimed(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 1)
    _seed_open(r, fp(r, "f1"))

    res, oracle = _run(r, base, head, monkeypatch, {}, {"f1": PASS})

    _stats(res, generated=1, tested=1, survived=1)
    assert [f.file for f in res.findings] == ["calc.js"]
    assert res.repaired is not None and res.repaired.ids == ()
    assert [lab for lab, _, _ in oracle.calls] == ["BASE", "f1"]


# --- the node_modules link, both platform branches faked at the os call ---
#
# The drain confirms a mutant against the unit suite alone; the consumer
# tests above rebind `_link_node_modules` whole, so its six generator mutants
# -- the "no node_modules" exit, the platform test, the junction's return
# code, the `or ''` and the 200-character cap on its error, the symlink call
# -- and the unlink guard's `and` were never executed at unit scope.

class _CP:
    def __init__(self, returncode=0, stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, "", stderr


def test_link_node_modules_is_false_without_a_source_tree(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "wt").mkdir()
    assert jsc._link_node_modules(tmp_path / "src", tmp_path / "wt") is False
    assert not (tmp_path / "wt" / "node_modules").exists()


def test_link_node_modules_on_windows_makes_a_junction_and_reports_its_failure(tmp_path,
                                                                                monkeypatch):
    src, wt = tmp_path / "src", tmp_path / "wt"
    (src / "node_modules").mkdir(parents=True)
    wt.mkdir()
    monkeypatch.setattr(jsc.sys, "platform", "win32")
    calls = []
    monkeypatch.setattr(jsc.subprocess, "run", lambda argv, **kw: calls.append(argv) or _CP(0))
    assert jsc._link_node_modules(src, wt) is True
    assert calls == [toolpath.launchable(["cmd", "/c", "mklink", "/J", str(wt / "node_modules"),
                                          str(src / "node_modules")])]

    monkeypatch.setattr(jsc.subprocess, "run",
                        lambda argv, **kw: _CP(1, "  Access is denied.\n" + "x" * 300))
    with pytest.raises(OSError) as exc:
        jsc._link_node_modules(src, wt)
    assert str(exc.value) == "mklink /J failed: " + ("Access is denied.\n" + "x" * 300)[:200]

    monkeypatch.setattr(jsc.subprocess, "run", lambda argv, **kw: _CP(1, None))
    with pytest.raises(OSError, match=r"^mklink /J failed: $"):
        jsc._link_node_modules(src, wt)


def test_a_localized_mklink_refusal_is_a_link_failure_not_a_decode_crash(tmp_path,
                                                                        monkeypatch):
    """cmd.exe answers in the console's OEM code page, and text=True decodes
    in the ANSI one: a German `Verknüpfung` arrives as byte 0x81 (cp850),
    which cp1252 leaves undefined. Strictly decoded, UnicodeDecodeError
    escaped `_link_node_modules` in place of the OSError its caller handles,
    and the js-mutation run crashed. The text only feeds the error message,
    so an undecodable byte is replaced and the failure reported."""
    src, wt = tmp_path / "src", tmp_path / "wt"
    (src / "node_modules").mkdir(parents=True)
    wt.mkdir()
    monkeypatch.setattr(jsc.sys, "platform", "win32")

    def run(argv, **kw):
        enc, err = kw.get("encoding") or "cp1252", kw.get("errors") or "strict"
        said = b"Die Verkn\x81pfung konnte nicht erstellt werden.\r\n"
        return _CP(1, said.decode(enc, err))
    monkeypatch.setattr(jsc.subprocess, "run", run)

    with pytest.raises(OSError) as exc:
        jsc._link_node_modules(src, wt)
    assert str(exc.value) == ("mklink /J failed: Die Verkn" + chr(0xFFFD)
                              + "pfung konnte nicht erstellt werden.")


def test_link_node_modules_on_windows_bounds_mklink(tmp_path, monkeypatch):
    """FN-17: `mklink` is a one-shot cmd builtin, so it is bounded rather than
    registered; a hung one reads as the link failure the caller already
    handles, never as a drain that waits on it."""
    src, wt = tmp_path / "src", tmp_path / "wt"
    (src / "node_modules").mkdir(parents=True)
    wt.mkdir()
    monkeypatch.setattr(jsc.sys, "platform", "win32")
    seen = {}

    def hang(argv, **kw):
        seen.update(kw)
        raise subprocess.TimeoutExpired(argv, kw.get("timeout"))
    monkeypatch.setattr(jsc.subprocess, "run", hang)

    with pytest.raises(OSError, match=r"^mklink /J timed out after 60 s$"):
        jsc._link_node_modules(src, wt)
    assert seen["timeout"] == 60


def test_link_node_modules_off_windows_symlinks_the_directory(tmp_path, monkeypatch):
    src, wt = tmp_path / "src", tmp_path / "wt"
    (src / "node_modules").mkdir(parents=True)
    wt.mkdir()
    monkeypatch.setattr(jsc.sys, "platform", "linux")
    calls = []
    monkeypatch.setattr(jsc.os, "symlink",
                        lambda s, d, target_is_directory=False:
                        calls.append((s, d, target_is_directory)))
    monkeypatch.setattr(jsc.subprocess, "run",
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("no mklink")))
    assert jsc._link_node_modules(src, wt) is True
    assert calls == [(src / "node_modules", wt / "node_modules", True)]


def test_unlink_node_modules_removes_only_a_present_link_and_never_raises(tmp_path):
    wt = tmp_path / "wt"
    wt.mkdir()
    jsc._unlink_node_modules(wt)                        # nothing there: nothing to do
    assert not (wt / "node_modules").exists()

    (wt / "node_modules").mkdir()                       # a reparse point on Windows, a dir here
    jsc._unlink_node_modules(wt)
    assert not (wt / "node_modules").exists()

    (wt / "node_modules").write_text("a file, oddly\n", encoding="utf-8")
    jsc._unlink_node_modules(wt)
    assert not (wt / "node_modules").exists()


# ------------------------------------------------- FN-23: certified nothing --
# A run with no verdict stays `ok` (a degraded row would pin the queue item)
# but says so in the words `status` reads as "doing no work": before FN-23 a
# run whose every mutant timed out read "0 survivor(s) of 2 mutant(s) tested"
# -- a pass -- and pawscout-worker's js_mutation certified nothing on every
# drain for ten days with nothing anywhere saying so (rounds 280/281/285).

def test_a_run_whose_every_mutant_timed_out_certifies_nothing_and_says_so(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)
    baseline = RunnerResult(tool="npm", state=ToolState.OK, returncode=0, duration_s=390.4)

    res, oracle = _run(r, base, head, monkeypatch, {}, {"BASE": baseline}, default=TIMEOUT)

    assert res.state == "ok"
    _stats(res, generated=2, tested=2, timeouts=2, baseline_s=390.4)
    assert res.note == ("no mutant reached a verdict: 2 tested, 2 timed out, 0 errored -- the"
                        " baseline took 390s; [js_mutation].mutant_timeout_s is 120s,"
                        " raised to 586s for this suite")
    assert health._certified_nothing(res.note)
    assert res.findings == []
    assert [lab for lab, _, _ in oracle.calls] == ["BASE", "f1", "f2"]


# Every mutant runs the WHOLE suite (single stage), so a per-mutant timeout
# below the suite's own time times every mutant out. pawscout-worker,
# 2026-10-02: baseline 427s, `mutant_timeout_s` 120s, 2 of 2 timed out and the
# repo went red on consumers_healthy. The baseline has just measured the
# suite, so each mutant now gets at least 1.5x that; the knob is a floor.

def test_a_mutant_gets_one_and_a_half_times_a_baseline_longer_than_the_knob(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)
    baseline = RunnerResult(tool="npm", state=ToolState.OK, returncode=0, duration_s=427.0)

    res, oracle = _run(r, base, head, monkeypatch, {}, {"BASE": baseline})

    assert [(lab, t) for lab, t, _ in oracle.calls] == [
        ("BASE", 480.0), ("f1", 640.5), ("f2", 640.5)]
    _stats(res, generated=2, tested=2, killed=2,
           killed_fps=[fp(r, "f1"), fp(r, "f2")], baseline_s=427.0)


def test_the_configured_mutant_timeout_is_a_floor_for_a_fast_suite(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 1)
    baseline = RunnerResult(tool="npm", state=ToolState.OK, returncode=0, duration_s=10.0)

    _, oracle = _run(r, base, head, monkeypatch, {"mutant_timeout_s": 90}, {"BASE": baseline})

    assert [(lab, t) for lab, t, _ in oracle.calls] == [("BASE", 360.0), ("f1", 90.0)]


def test_a_run_of_only_errors_certifies_nothing_and_names_the_configured_timeout(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 1)

    res, _ = _run(r, base, head, monkeypatch, {"mutant_timeout_s": 300}, {"f1": CRASHED})

    _stats(res, generated=1, tested=1, errors=1)
    assert res.note == ("no mutant reached a verdict: 1 tested, 0 timed out, 1 errored -- the"
                        " baseline took 0s; [js_mutation].mutant_timeout_s is 300s")
    assert health._certified_nothing(res.note)


def test_one_kill_among_timeouts_is_work(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 3)

    res, _ = _run(r, base, head, monkeypatch, {}, {"f1": TIMEOUT, "f2": FAIL, "f3": TIMEOUT})

    _stats(res, generated=3, tested=3, killed=1, timeouts=2, killed_fps=[fp(r, "f2")])
    assert res.note == "0 survivor(s) of 3 mutant(s) tested"
    assert not health._certified_nothing(res.note)


def test_one_survivor_among_timeouts_is_work(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)

    res, _ = _run(r, base, head, monkeypatch, {}, {"f1": TIMEOUT, "f2": PASS})

    _stats(res, generated=2, tested=2, survived=1, timeouts=1)
    assert res.note == "1 survivor(s) of 2 mutant(s) tested"
    assert not health._certified_nothing(res.note)


def test_a_baseline_that_ate_the_whole_budget_certifies_nothing_and_says_so(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 3)
    baseline = RunnerResult(tool="npm", state=ToolState.OK, returncode=0, duration_s=449.6)

    res, oracle = _run(r, base, head, monkeypatch, {"wall_budget_s": 450},
                       {"BASE": baseline}, clock=(0.0, 450.5))

    assert res.state == "ok"
    _stats(res, generated=3, tested=0, truncated=True, baseline_s=449.6)
    assert res.note == ("no mutants tested: 3 generated, 0 certified -- the 450s wall budget"
                        " covers the whole item and the baseline alone took 450s. Raise"
                        " [js_mutation].wall_budget_s.")
    assert health._certified_nothing(res.note)
    assert [lab for lab, _, _ in oracle.calls] == ["BASE"]


def test_a_range_with_nothing_to_mutate_is_not_no_work(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 0)

    res, _ = _run(r, base, head, monkeypatch, {})

    _stats(res)
    assert res.note == "0 survivor(s) of 0 mutant(s) tested"
    assert not health._certified_nothing(res.note)


# The baseline has to be a RUN of the suite, not a task cache's replay of one.
# pivot-parlor, 2026-11-29 07:00Z: `npm test` is `turbo run test`, the push
# gate had already run it at that head, and the drain's baseline replayed the
# cache in 2 s. A mutant edits a file, misses the cache and runs the suite:
# about 140 s there, measured that night. So 1.5x the baseline was 3 s, every
# mutant ran under the 120 s knob, 5 of 5 timed out, the run certified
# nothing and the repo's fleet row went red. `TURBO_FORCE=true` re-executes
# every task (measured: "Cached: 0 cached, 11 total", 183 s), so the baseline
# measures the suite. The confirming run on the restored tree is forced too:
# a replayed pass says nothing about whether the environment still works.
# Mutant runs are left to the cache: the edit is what misses it, and a
# survivor replayed from an earlier identical mutant is the same verdict.

def test_the_baseline_and_the_confirm_run_with_the_task_cache_off_and_mutants_do_not(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)
    _seed_open(r, fp(r, "f1"))

    res, oracle = _run(r, base, head, monkeypatch, {}, {"BASE": [PASS, PASS]})

    assert [lab for lab, _, _ in oracle.calls] == ["BASE", "f1", "f2", "BASE"]
    forced = [(env or {}).get("TURBO_FORCE") for _, env in oracle.envs]
    assert forced == ["true", None, None, "true"]
    for cwd, env in oracle.envs:
        assert env.get("ARAMID_CONSUMER_WORKTREE") == str(cwd), "the marker stays on every run"


# A cache aramid does not know how to switch off (nx, a jest or vitest cache)
# leaves the same trap, so the note says what a baseline that short means.

def test_a_no_verdict_note_says_when_the_baseline_looks_replayed_from_a_cache(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)
    baseline = RunnerResult(tool="npm", state=ToolState.OK, returncode=0, duration_s=2.2)

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": baseline}, default=TIMEOUT)

    assert res.note == (
        "no mutant reached a verdict: 2 tested, 2 timed out, 0 errored -- the baseline took "
        "2s; [js_mutation].mutant_timeout_s is 120s. A baseline that short beside mutants "
        "that all time out is usually a task cache replaying the suite: a mutant misses the "
        "cache and runs it. Raise [js_mutation].mutant_timeout_s above the suite's real time")
    assert health._certified_nothing(res.note)


def test_the_cache_sentence_is_not_added_when_the_baseline_was_a_real_run(
        tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)
    baseline = RunnerResult(tool="npm", state=ToolState.OK, returncode=0, duration_s=40.0)

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": baseline}, default=TIMEOUT)

    assert res.note == ("no mutant reached a verdict: 2 tested, 2 timed out, 0 errored -- the "
                        "baseline took 40s; [js_mutation].mutant_timeout_s is 120s")


def test_the_cache_sentence_needs_every_tested_mutant_to_have_timed_out(tmp_path, monkeypatch):
    r, base, head = _repo(tmp_path, 2)
    baseline = RunnerResult(tool="npm", state=ToolState.OK, returncode=0, duration_s=2.0)
    crashed = RunnerResult(tool="npm", state=ToolState.CRASHED, returncode=1)

    res, _ = _run(r, base, head, monkeypatch, {}, {"BASE": baseline, "f1": TIMEOUT},
                  default=crashed)

    assert "task cache" not in res.note
    assert res.note.startswith("no mutant reached a verdict: 2 tested, 1 timed out, 1 errored")
