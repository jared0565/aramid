"""A dependency audit runs until the gate's own deadline, not a fixed 180 s
(operator decision 2026-12-03).

pip-audit timed out at 180 s in two of four pre-push gates on 2026-12-03 and,
under `--strict`, refused the push, while the gate's own budget had more
than an hour left. The cost was measured as serial per-dependency PyPI
lookups times network latency (84 dependencies at ~0.7 s each), so no cache
removes it. Every audit now gets whatever is left of the gate's budget;
with no deadline (a context built outside a gate) the old fixed timeout
stays, and past the deadline nothing is launched."""
import time

import pytest

from aramid.runners import deps
from aramid.runners.base import RunContext, RunnerResult, ToolState

_PIP_REPORT = '{"dependencies": [], "fixes": []}'
_NPM_CLEAN = '{"vulnerabilities": {}}'
_CARGO_CLEAN = '{"vulnerabilities": {"list": []}, "warnings": {}}'


@pytest.fixture
def launches(monkeypatch):
    """Every launch: (argv[0], timeout_s). Each answers with a clean report."""
    made = []

    def fake_run_subprocess(argv, cwd, timeout_s, env=None, **kw):
        made.append((argv[0], timeout_s))
        raw = {"pip-audit": _PIP_REPORT, "npm": _NPM_CLEAN, "cargo": _CARGO_CLEAN}[argv[0]]
        return RunnerResult(argv[0], ToolState.OK, raw=raw)

    monkeypatch.setattr(deps, "run_subprocess", fake_run_subprocess)
    monkeypatch.setattr(deps.toolpath, "resolve", lambda name: f"/fake/{name}")
    return made


def _python_repo(root):
    (root / "requirements.txt").write_text("a==1\n", encoding="utf-8")


def _npm_repo(root):
    (root / "package-lock.json").write_text("{}", encoding="utf-8")


def _cargo_repo(root):
    (root / "Cargo.lock").write_text('[[package]]\nname = "x"\n', encoding="utf-8")


_AUDITS = {
    "pip-audit": (_python_repo, lambda ctx: deps.run_python(ctx), {}),
    "npm": (_npm_repo, lambda ctx: deps.run_js(ctx), {"pkg_manager": "npm"}),
    "cargo": (_cargo_repo, lambda ctx: deps.run_cargo(ctx), {}),
}


@pytest.mark.parametrize("name", sorted(_AUDITS))
def test_an_audit_gets_the_time_the_gate_has_left(tmp_path, launches, name):
    make, run, extra = _AUDITS[name]
    make(tmp_path)
    left = deps.TIMEOUT_S + 1000
    run(RunContext(root=tmp_path, force_refresh=True,
                   gate_deadline=time.monotonic() + left, **extra))
    [(launched, timeout_s)] = launches
    assert launched == name
    assert deps.TIMEOUT_S < timeout_s <= left + _ROUNDING


@pytest.mark.parametrize("name", sorted(_AUDITS))
def test_an_audit_with_little_time_left_gets_only_that(tmp_path, launches, name):
    make, run, extra = _AUDITS[name]
    make(tmp_path)
    run(RunContext(root=tmp_path, force_refresh=True,
                   gate_deadline=time.monotonic() + 20, **extra))
    [(_, timeout_s)] = launches
    assert 0 < timeout_s <= 20 + _ROUNDING


@pytest.mark.parametrize("name", sorted(_AUDITS))
def test_past_the_deadline_an_audit_is_a_timeout_and_nothing_is_launched(
        tmp_path, launches, name):
    make, run, extra = _AUDITS[name]
    make(tmp_path)
    result = run(RunContext(root=tmp_path, force_refresh=True,
                            gate_deadline=time.monotonic() - 1, **extra))
    assert result.state is ToolState.TIMEOUT
    assert launches == []


@pytest.mark.parametrize("name", sorted(_AUDITS))
def test_outside_a_gate_an_audit_keeps_the_fixed_timeout(tmp_path, launches, name):
    make, run, extra = _AUDITS[name]
    make(tmp_path)
    run(RunContext(root=tmp_path, force_refresh=True, **extra))
    assert launches == [(name, deps.TIMEOUT_S)]


def test_a_retried_audit_is_launched_again_with_the_time_left_then(tmp_path, monkeypatch):
    """A crashed audit runs once more (`_retried`); the second launch must
    not reuse the first launch's timeout, or it would run past the gate.
    Real clock, real sleeps: patching `time.monotonic` would patch it for
    every thread in the process."""
    _python_repo(tmp_path)
    timeouts = []

    def crash_after_a_while(argv, cwd, timeout_s, env=None, **kw):
        timeouts.append(timeout_s)
        time.sleep(_SPENT_S)
        return RunnerResult("pip-audit", ToolState.OK, raw="", stderr="boom", returncode=2)

    monkeypatch.setattr(deps, "run_subprocess", crash_after_a_while)
    deps.run_python(RunContext(root=tmp_path, force_refresh=True,
                               gate_deadline=time.monotonic() + 500))
    first, second = timeouts
    assert 499 < first <= 500 + _ROUNDING
    assert second <= first - _SPENT_S + _CLOCK_SLACK_S


def test_a_mixed_repo_runs_its_audits_in_turn_each_on_what_is_left(tmp_path, monkeypatch):
    """`deps.run` audits Python, then JS, then Rust one after another in one
    runner, so the later audits get what the earlier ones left."""
    _python_repo(tmp_path)
    _npm_repo(tmp_path)
    seen = []

    def take_a_while(argv, cwd, timeout_s, env=None, **kw):
        seen.append((argv[0], timeout_s))
        time.sleep(_SPENT_S)
        raw = {"pip-audit": _PIP_REPORT, "npm": _NPM_CLEAN}[argv[0]]
        return RunnerResult(argv[0], ToolState.OK, raw=raw)

    monkeypatch.setattr(deps, "run_subprocess", take_a_while)
    deps.run(RunContext(root=tmp_path, pkg_manager="npm", force_refresh=True,
                        gate_deadline=time.monotonic() + 1000))
    [(py, py_t), (js, js_t)] = seen
    assert (py, js) == ("pip-audit", "npm")
    assert 999 < py_t <= 1000 + _ROUNDING
    assert js_t <= py_t - _SPENT_S + _CLOCK_SLACK_S


# The fake launch sleeps this long; the clock may read up to the slack short
# of it (Windows' monotonic ticks in ~16 ms steps).
_SPENT_S = 0.2
_CLOCK_SLACK_S = 0.05

# `(now + left) - now` can come out one rounding step above `left`: on
# Windows `time.monotonic()` advances in ~16 ms ticks, so the test's reading
# and the runner's are often equal, and the float sum does not round-trip
# (CI, windows py3.12, 2026-12-04: `assert 1180.0000000000002 <= 1180.0`).
_ROUNDING = 1e-6
