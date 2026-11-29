"""eslint in subdirectory JS projects (spec
2026-11-29-nested-js-gates-design): each declaring directory is linted by
its own eslint, from its own working directory."""
import json
import sys
from pathlib import Path

import pytest

from aramid import config, toolset
from aramid.detectors import nested_js_dirs
from aramid.models import Gate
from aramid.runners import eslint
from aramid.runners.base import RunContext, RunnerResult, ToolState

BIN = "eslint.cmd" if sys.platform == "win32" else "eslint"
_DECLARES = '{"devDependencies": {"eslint": "^9"}}'
_UNUSED = {"ruleId": "no-unused-vars", "severity": 2, "message": "unused", "line": 1, "column": 1}


def _js(root: Path, rel: str, pkg: str = "{}") -> Path:
    d = root / rel if rel != "." else root
    d.mkdir(parents=True, exist_ok=True)
    (d / "package.json").write_text(pkg, encoding="utf-8")
    (d / "package-lock.json").write_text("{}", encoding="utf-8")
    return d


def _with_bin(directory: Path) -> Path:
    binp = directory / "node_modules" / ".bin" / BIN
    binp.parent.mkdir(parents=True, exist_ok=True)
    binp.write_text("", encoding="utf-8")
    return binp


@pytest.fixture
def repo(tmp_path):
    """web/ and web/worker/ declare eslint and have its binary; api/ is a JS
    project that declares nothing. No root package.json."""
    _with_bin(_js(tmp_path, "web", _DECLARES))
    _with_bin(_js(tmp_path, "web/worker", _DECLARES))
    _js(tmp_path, "api")
    return tmp_path


@pytest.fixture
def replies():
    """posix working directory -> (messages per file name, returncode).
    A directory not listed lints clean with exit 0."""
    return {}


@pytest.fixture
def calls(monkeypatch, replies, tmp_path):
    made = []

    def fake_run_subprocess(argv, cwd, timeout_s, env=None, **kw):
        made.append((list(argv), Path(cwd)))
        rel = Path(cwd).relative_to(tmp_path).as_posix()
        by_file, returncode = replies.get(rel, ({}, 0))
        if returncode == 2:
            return RunnerResult("eslint", ToolState.OK, raw="", stderr="boom", returncode=2)
        report = [{"filePath": str(Path(cwd) / f), "messages": by_file.get(f, [])}
                  for f in argv[3:]]
        return RunnerResult("eslint", ToolState.OK, raw=json.dumps(report),
                            returncode=returncode)

    monkeypatch.setattr(eslint, "run_subprocess", fake_run_subprocess)
    return made


def _ctx(root: Path, files, stacks=()) -> RunContext:
    return RunContext(root=root, files=list(files), stacks=set(stacks),
                      js_dirs=tuple(nested_js_dirs(root)))


def test_files_go_to_the_deepest_declaring_directory(repo, calls):
    ctx = _ctx(repo, ["web/a.js", "web/worker/b.ts", "api/c.js", "tools/d.js", "x.py"])
    out = eslint.run(ctx)
    assert sorted((cwd.relative_to(repo).as_posix(), argv[3:]) for argv, cwd in calls) == [
        ("web", ["a.js"]), ("web/worker", ["b.ts"])]
    assert {Path(argv[0]) for argv, _ in calls} == {
        repo / "web" / "node_modules" / ".bin" / BIN,
        repo / "web" / "worker" / "node_modules" / ".bin" / BIN}
    assert out.state is ToolState.OK
    assert out.examined == frozenset({"web/a.js", "web/worker/b.ts"})


def test_a_name_that_extends_another_is_a_different_directory(tmp_path, calls):
    _with_bin(_js(tmp_path, "web", _DECLARES))
    (tmp_path / "web-old").mkdir()
    out = eslint.run(_ctx(tmp_path, ["web-old/a.js"]))
    assert out.state is ToolState.OK
    assert out.examined == frozenset()
    assert calls == []


def test_a_declared_but_uninstalled_eslint_is_missing_and_vouches_for_nothing(repo, calls):
    (repo / "web" / "worker" / "node_modules" / ".bin" / BIN).unlink()
    out = eslint.run(_ctx(repo, ["web/a.js", "web/worker/b.ts"]))
    assert out.state is ToolState.MISSING
    assert out.examined == frozenset()


def test_no_js_file_in_scope_is_ok_without_looking_for_a_binary(repo, calls):
    (repo / "web" / "node_modules" / ".bin" / BIN).unlink()
    (repo / "web" / "worker" / "node_modules" / ".bin" / BIN).unlink()
    out = eslint.run(_ctx(repo, ["x.py"]))
    assert out.state is ToolState.OK
    assert out.examined == frozenset()
    assert calls == []


def test_only_files_outside_every_declaring_directory_is_ok_and_launches_nothing(repo, calls):
    (repo / "web" / "node_modules" / ".bin" / BIN).unlink()
    out = eslint.run(_ctx(repo, ["api/c.js", "tools/d.js"]))
    assert out.state is ToolState.OK
    assert out.examined == frozenset()
    assert calls == []


def test_one_failing_directory_degrades_the_run(repo, calls, replies):
    replies["web/worker"] = ({}, 2)
    out = eslint.run(_ctx(repo, ["web/a.js", "web/worker/b.ts"]))
    assert out.state is ToolState.CRASHED
    assert out.examined == frozenset()


def test_findings_are_repo_relative(repo, calls, replies):
    replies["web/worker"] = ({"b.ts": [_UNUSED]}, 1)
    ctx = _ctx(repo, ["web/worker/b.ts"])
    assert [(f.rule, f.file) for f in eslint.parse(eslint.run(ctx), ctx)] == [
        ("no-unused-vars", "web/worker/b.ts")]


def test_the_root_rule_is_untouched(tmp_path, calls):
    _with_bin(_js(tmp_path, "."))            # root package.json; declares nothing
    _with_bin(_js(tmp_path, "sub", _DECLARES))
    eslint.run(_ctx(tmp_path, ["a.js", "sub/b.js"], stacks={"js"}))
    assert [(Path(argv[0]), cwd, argv[3:]) for argv, cwd in calls] == [
        (tmp_path / "node_modules" / ".bin" / BIN, tmp_path, ["a.js", "sub/b.js"])]


def _cfg(root, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_user_config_path", lambda: tmp_path / "no-user-config.toml")
    return config.load_config(root)


def test_eslint_is_expected_only_where_a_directory_declares_it(tmp_path, monkeypatch):
    _js(tmp_path, "api")                     # declares nothing
    cfg = _cfg(tmp_path, tmp_path, monkeypatch)
    assert "eslint" not in toolset.expected_tool_names(tmp_path, cfg, Gate.PRE_PUSH)
    _js(tmp_path, "web", _DECLARES)          # perturb by ADDING a member
    assert "eslint" in toolset.expected_tool_names(tmp_path, cfg, Gate.PRE_PUSH)


def test_lint_dirs_is_the_root_for_a_rooted_repo_and_the_declaring_dirs_otherwise(repo, tmp_path):
    assert eslint.lint_dirs(_ctx(repo, [])) == ["web", "web/worker"]
    assert eslint.lint_dirs(_ctx(repo, [], stacks={"js"})) == ["."]
    assert eslint.lint_dirs(RunContext(root=repo)) == ["web", "web/worker"]   # not computed: walks
