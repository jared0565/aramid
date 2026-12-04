"""The dependency audit in subdirectory JS projects (spec
2026-11-29-nested-js-gates-design): one audit per directory, one result per
package manager, and a failed directory degrades the tool while the others
still report."""
import json
import subprocess
import time
from pathlib import Path

import pytest

from aramid import config, pipeline, toolset
from aramid.detectors import nested_js_dirs
from aramid.ledger import Ledger
from aramid.models import Gate
from aramid.runners import deps
from aramid.runners.base import RunContext, RunnerResult, ToolState

_NPM_ONE = json.dumps({"vulnerabilities": {"lodash": {
    "severity": "high",
    "via": [{"title": "Prototype pollution",
             "url": "https://github.com/advisories/GHSA-aaaa"}]}}})
_NPM_CLEAN = json.dumps({"vulnerabilities": {}})
_PNPM_CLEAN = json.dumps({"advisories": {}})


def _ok(raw: str, returncode: int = 0):
    return lambda argv: RunnerResult(argv[0], ToolState.OK, raw=raw, returncode=returncode)


def _exit_2(argv):
    return RunnerResult(argv[0], ToolState.OK, raw="", stderr="npm error boom", returncode=2)


def _missing(argv):
    return RunnerResult(argv[0], ToolState.MISSING)


def _js(root: Path, rel: str, lock: str = "package-lock.json") -> Path:
    d = root / rel if rel != "." else root
    d.mkdir(parents=True, exist_ok=True)
    (d / "package.json").write_text("{}", encoding="utf-8")
    # Distinct bytes per directory: the audit cache is keyed by lockfile content.
    (d / lock).write_text(json.dumps({"name": rel}), encoding="utf-8")
    return d


@pytest.fixture
def repo(tmp_path):
    """web/ (npm), web/worker/ (npm), api/ (pnpm); no root package.json."""
    _js(tmp_path, "web")
    _js(tmp_path, "web/worker")
    _js(tmp_path, "api", lock="pnpm-lock.yaml")
    return tmp_path


@pytest.fixture
def npm_only_repo(tmp_path):
    """web/ (npm) only; no root package.json."""
    _js(tmp_path, "web")
    return tmp_path


@pytest.fixture
def replies():
    """posix directory (relative to the repo, "." for the root) -> a function
    of argv returning the launcher's RunnerResult. Each test fills its own."""
    return {}


@pytest.fixture
def calls(monkeypatch, replies, tmp_path):
    """Every launch the deps runner makes: (argv, cwd, timeout_s). No real
    package manager is ever started."""
    made = []

    def fake_run_subprocess(argv, cwd, timeout_s, env=None, **kw):
        made.append((list(argv), Path(cwd), timeout_s))
        rel = Path(cwd).relative_to(tmp_path).as_posix()
        return replies[rel](argv)

    monkeypatch.setattr(deps, "run_subprocess", fake_run_subprocess)
    return made


def _ctx(root: Path, **kw) -> RunContext:
    return RunContext(root=root, js_dirs=tuple(nested_js_dirs(root)), **kw)


def _all_clean(replies):
    replies.update({"web": _ok(_NPM_CLEAN), "web/worker": _ok(_NPM_CLEAN),
                    "api": _ok(_PNPM_CLEAN)})


def test_each_directory_is_audited_in_its_own_working_directory(repo, calls, replies):
    _all_clean(replies)
    deps.run(_ctx(repo))
    assert sorted((argv[0], cwd.relative_to(repo).as_posix()) for argv, cwd, _ in calls) == [
        ("npm", "web"), ("npm", "web/worker"), ("pnpm", "api")]


def test_directories_sharing_a_manager_report_as_one_tool(repo, calls, replies):
    _all_clean(replies)
    result = deps.run(_ctx(repo))
    assert sorted(r.tool for r in result.sub_results) == ["npm", "pnpm"]
    npm = next(r for r in result.sub_results if r.tool == "npm")
    assert [d for d, _ in npm.parts] == ["web", "web/worker"]
    assert npm.state is ToolState.OK


def test_a_single_manager_returns_that_result_not_a_bundle(npm_only_repo, calls, replies):
    replies["web"] = _ok(_NPM_CLEAN)
    result = deps.run(_ctx(npm_only_repo))
    assert result.tool == "npm"
    assert getattr(result, "sub_results", None) is None


def test_findings_name_the_directory_lockfile(npm_only_repo, calls, replies):
    replies["web"] = _ok(_NPM_ONE, returncode=1)
    ctx = _ctx(npm_only_repo)
    found = deps.parse(deps.run(ctx), ctx)
    assert [(f.tool, f.rule, f.file) for f in found] == [
        ("npm", "GHSA-aaaa", "web/package-lock.json")]


def test_one_failing_directory_degrades_the_tool_and_the_others_still_report(
        repo, calls, replies):
    replies.update({"web": _ok(_NPM_ONE, returncode=1), "web/worker": _exit_2,
                    "api": _ok(_PNPM_CLEAN)})
    ctx = _ctx(repo)
    npm = next(r for r in deps.run(ctx).sub_results if r.tool == "npm")
    assert npm.state is ToolState.CRASHED
    assert npm.reason.startswith("web/worker: crashed (exit 2)")
    assert [(f.rule, f.file) for f in deps.parse(npm, ctx)] == [
        ("GHSA-aaaa", "web/package-lock.json")]


def test_a_missing_manager_degrades_only_its_own_tool(repo, calls, replies):
    replies.update({"web": _ok(_NPM_CLEAN), "web/worker": _ok(_NPM_CLEAN), "api": _missing})
    by_tool = {r.tool: r.state for r in deps.run(_ctx(repo)).sub_results}
    assert by_tool == {"npm": ToolState.OK, "pnpm": ToolState.MISSING}


def test_a_lockfile_gone_before_the_audit_is_missing_not_a_crash(npm_only_repo, calls):
    ctx = _ctx(npm_only_repo)          # the directory is discovered, then:
    (npm_only_repo / "web" / "package-lock.json").unlink()
    out = deps.run(ctx)
    assert (out.tool, out.state) == ("deps-js", ToolState.MISSING)
    assert calls == []


def test_a_root_audit_is_untouched(tmp_path, calls, replies):
    _js(tmp_path, ".")
    _js(tmp_path, "web")               # below a rooted repo: not gated
    replies["."] = _ok(_NPM_ONE, returncode=1)
    ctx = _ctx(tmp_path, pkg_manager="npm")
    result = deps.run(ctx)
    assert [(argv[0], cwd, t) for argv, cwd, t in calls] == [("npm", tmp_path, deps.TIMEOUT_S)]
    assert result.parts is None
    assert [f.file for f in deps.parse(result, ctx)] == ["package-lock.json"]


def test_nested_audits_join_python_in_one_bundle(npm_only_repo, calls, replies, monkeypatch):
    (npm_only_repo / "requirements.txt").write_text("x==1\n", encoding="utf-8")
    monkeypatch.setattr(deps, "run_python",
                        lambda ctx: RunnerResult(deps.NAME_PIP_AUDIT, ToolState.OK, raw="{}"))
    replies["web"] = _ok(_NPM_ONE, returncode=1)
    ctx = _ctx(npm_only_repo)
    result = deps.run(ctx)
    assert sorted(r.tool for r in result.sub_results) == ["npm", "pip-audit"]
    assert [f.file for f in deps.parse(result, ctx)] == ["web/package-lock.json"]


def test_each_directory_has_its_own_cache_entry_and_force_refresh_bypasses_it(
        repo, calls, replies):
    _all_clean(replies)                # all OK: a failure is never cached
    deps.run(_ctx(repo))
    n = len(calls)
    assert n == 3
    deps.run(_ctx(repo))
    assert len(calls) == n             # served from the cache
    deps.run(_ctx(repo, force_refresh=True))
    assert len(calls) == 2 * n


def test_an_audit_gets_no_more_time_than_the_gate_has_left(npm_only_repo, calls, replies):
    replies["web"] = _ok(_NPM_CLEAN)
    deps.run(_ctx(npm_only_repo, gate_deadline=time.monotonic() + 20))
    # + 1e-6: `(now + 20) - now` can round one step above 20 when the
    # runner reads the same monotonic tick as the test (Windows).
    assert 0 < calls[0][2] <= 20 + 1e-6


def test_an_audit_with_time_to_spare_gets_all_of_it(npm_only_repo, calls, replies):
    """Not capped at `deps.TIMEOUT_S` any more (operator decision
    2026-12-03): the gate's budget is the only bound inside a gate."""
    replies["web"] = _ok(_NPM_CLEAN)
    deps.run(_ctx(npm_only_repo, gate_deadline=time.monotonic() + 10_000))
    assert deps.TIMEOUT_S < calls[0][2] <= 10_000 + 1e-6


def test_past_the_deadline_a_directory_is_a_timeout_and_nothing_is_launched(
        npm_only_repo, calls):
    out = deps.run(_ctx(npm_only_repo, gate_deadline=time.monotonic() - 1))
    assert out.state is ToolState.TIMEOUT
    assert calls == []


def _cfg(root, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_user_config_path", lambda: tmp_path / "no-user-config.toml")
    return config.load_config(root)


def test_the_deps_gate_applies_and_expects_each_manager(repo, tmp_path, monkeypatch):
    cfg = _cfg(repo, tmp_path, monkeypatch)
    assert pipeline._is_applicable("deps", toolset._build_ctx(repo, cfg))
    assert {"npm", "pnpm"} <= toolset.expected_tool_names(repo, cfg, Gate.PRE_PUSH)


def test_a_repo_with_no_js_expects_no_package_manager(tmp_path, monkeypatch):
    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    cfg = _cfg(tmp_path, tmp_path, monkeypatch)
    assert not pipeline._is_applicable("deps", toolset._build_ctx(tmp_path, cfg))
    assert not toolset.expected_tool_names(tmp_path, cfg, Gate.PRE_PUSH) & {
        "npm", "pnpm", "yarn", "deps-js"}


def _git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True)


def test_a_degraded_audit_reports_its_findings_and_is_not_in_the_gate_scope(
        tmp_path, monkeypatch, replies):
    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "t@t")
    _git(root, "config", "user.name", "t")
    _js(root, "web")
    _js(root, "web/worker")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial")
    cfg = _cfg(root, tmp_path, monkeypatch)

    def fake_run_subprocess(argv, cwd, timeout_s, env=None, **kw):
        rel = Path(cwd).relative_to(root).as_posix()
        return {"web": _ok(_NPM_ONE, returncode=1), "web/worker": _exit_2}[rel](argv)

    monkeypatch.setattr(deps, "run_subprocess", fake_run_subprocess)
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["deps"])

    result = pipeline.run_gate(root, Gate.PRE_PUSH, "all", cfg,
                               Ledger(tmp_path / "ledger.db"), run_id="run-degraded")

    assert [(f.tool, f.file) for f in result.findings] == [("npm", "web/package-lock.json")]
    assert result.degraded == ["npm"]
    assert "npm" not in result.tools_ran
    assert result.degraded_reasons["npm"].startswith("web/worker: crashed (exit 2)")
