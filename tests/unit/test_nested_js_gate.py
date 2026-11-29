"""The gate on a repo whose JavaScript lives below the root (spec
2026-11-29-nested-js-gates-design): the notice that names where eslint does
not run, and one run end to end. Every notice line is asserted whole."""
import json
import subprocess
from pathlib import Path

from aramid import config, pipeline
from aramid.detectors import unlinted_js_notices, unrooted_stack_notices
from aramid.ledger import Ledger
from aramid.models import Gate
from aramid.runners import deps
from aramid.runners.base import RunnerResult, ToolState

_DECLARES = '{"devDependencies": {"eslint": "^9"}}'
_NPM_ONE = json.dumps({"vulnerabilities": {"lodash": {
    "severity": "high",
    "via": [{"title": "Prototype pollution",
             "url": "https://github.com/advisories/GHSA-aaaa"}]}}})


def _js(root: Path, rel: str, pkg: str = "{}") -> Path:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "package.json").write_text(pkg, encoding="utf-8")
    (d / "package-lock.json").write_text(json.dumps({"name": rel}), encoding="utf-8")
    return d


def test_the_notice_names_only_directories_that_do_not_declare_eslint(tmp_path):
    _js(tmp_path, "web", _DECLARES)
    _js(tmp_path, "api")
    assert unlinted_js_notices(tmp_path, ("api", "web")) == [
        "aramid: js: eslint is NOT running under api/ -- package.json there does not name "
        "eslint, so JS/TS files in it are not linted. A clean eslint result here means "
        "'not checked', not 'no findings'. The dependency audit does run there."]


def test_no_notice_when_every_directory_declares_eslint_or_there_is_none(tmp_path):
    assert unlinted_js_notices(tmp_path, ()) == []
    _js(tmp_path, "web", _DECLARES)
    assert unlinted_js_notices(tmp_path, ("web",)) == []


def test_more_than_three_directories_are_counted_not_listed(tmp_path):
    for d in "abcde":
        _js(tmp_path, d)
    assert unlinted_js_notices(tmp_path, tuple("abcde")) == [
        "aramid: js: eslint is NOT running under a/, b/, c/ (+2 more) -- package.json "
        "there does not name eslint, so JS/TS files in it are not linted. A clean eslint "
        "result here means 'not checked', not 'no findings'. The dependency audit does "
        "run there."]


def test_the_old_js_notice_is_gone_and_the_rust_one_stays(tmp_path):
    _js(tmp_path, "web")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    assert unrooted_stack_notices(tmp_path) == [
        "aramid: rust: found Cargo.toml under backend/ but none at the repository root -- "
        "aramid's rust gates (clippy, cargo-audit) are NOT running for this repo, because "
        "they execute from the root. A clean rust result here means 'not checked', not 'no "
        "findings'. Add a root Cargo.toml declaring a [workspace] over these crates."]


def _git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True)


def test_a_gate_run_reports_a_nested_advisory_and_prints_the_notice(
        tmp_path, monkeypatch, capsys):
    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "t@t")
    _git(root, "config", "user.name", "t")
    _js(root, "web")
    (root / "web" / "index.js").write_text("export const a = 1;\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial")
    monkeypatch.setattr(config, "_user_config_path", lambda: tmp_path / "no-user-config.toml")
    cfg = config.load_config(root)

    launched = []

    def fake_run_subprocess(argv, cwd, timeout_s, env=None, **kw):
        launched.append((argv[0], Path(cwd).relative_to(root).as_posix()))
        return RunnerResult(argv[0], ToolState.OK, raw=_NPM_ONE, returncode=1)

    monkeypatch.setattr(deps, "run_subprocess", fake_run_subprocess)
    # eslint is in the list and must not be selected: web/ does not declare it.
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["deps", "eslint"])

    result = pipeline.run_gate(root, Gate.PRE_PUSH, "all", cfg,
                               Ledger(tmp_path / "ledger.db"), run_id="run-nested")

    assert launched == [("npm", "web")]
    assert [(f.tool, f.file) for f in result.findings] == [("npm", "web/package-lock.json")]
    assert "npm" in result.tools_ran
    assert "eslint" not in result.tools_ran
    assert result.degraded == []
    err = capsys.readouterr().err
    assert ("aramid: js: eslint is NOT running under web/ -- package.json there does not "
            "name eslint, so JS/TS files in it are not linted.") in err
    assert "aramid's js gates" not in err
