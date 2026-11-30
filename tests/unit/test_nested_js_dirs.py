"""Which subdirectories aramid gates JavaScript in (spec
2026-11-29-nested-js-gates-design): `detectors.nested_js_dirs`,
`detectors.declares_eslint`, and the one place a gate computes them."""
import subprocess
from pathlib import Path

import pytest

from aramid import config, detectors, pipeline, toolset
from aramid.detectors import declares_eslint, nested_js_dirs
from aramid.ledger import Ledger
from aramid.models import Gate
from aramid.runners.base import RunContext, RunnerResult, ToolState


def _js(root: Path, rel: str, lock: str = "package-lock.json", pkg: str = "{}") -> Path:
    d = root / rel
    d.mkdir(parents=True, exist_ok=True)
    (d / "package.json").write_text(pkg, encoding="utf-8")
    (d / lock).write_text("{}", encoding="utf-8")
    return d


def _cfg(root, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_user_config_path", lambda: tmp_path / "no-user-config.toml")
    return config.load_config(root)


def test_a_rooted_repo_has_no_nested_js_dirs(tmp_path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    _js(tmp_path, "web")
    assert nested_js_dirs(tmp_path) == []


@pytest.mark.parametrize("lock", ["package-lock.json", "pnpm-lock.yaml", "yarn.lock"])
def test_a_js_lockfile_at_the_root_is_a_root_project_too(tmp_path, lock):
    """No package.json at the root, but a JS lockfile: the dependency audit
    already runs at the root there (`detect_package_manager`). Gating the
    directories below as well would give one run two results named after
    the same package manager, and the pipeline keys everything by that
    name. Gated at the root, as before."""
    (tmp_path / lock).write_text("{}", encoding="utf-8")
    _js(tmp_path, "web")
    assert nested_js_dirs(tmp_path) == []


def test_a_cargo_lockfile_at_the_root_is_not_a_js_project(tmp_path):
    (tmp_path / "Cargo.lock").write_text("", encoding="utf-8")
    _js(tmp_path, "web")
    assert nested_js_dirs(tmp_path) == ["web"]


def test_unrooted_dirs_are_sorted_posix_and_need_a_lockfile(tmp_path):
    _js(tmp_path, "web/worker")
    _js(tmp_path, "api", lock="pnpm-lock.yaml")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "package.json").write_text("{}", encoding="utf-8")
    assert nested_js_dirs(tmp_path) == ["api", "web/worker"]


def test_vendored_and_dot_dirs_are_never_gated(tmp_path):
    _js(tmp_path, "node_modules/x")
    _js(tmp_path, ".cache/y")
    _js(tmp_path, "build/z")
    assert nested_js_dirs(tmp_path) == []


def test_a_walk_the_caller_already_did_is_not_repeated(tmp_path, monkeypatch):
    _js(tmp_path, "web")
    found = detectors.detect_unrooted_stacks(tmp_path)
    monkeypatch.setattr(detectors, "detect_unrooted_stacks",
                        lambda root: pytest.fail("walked again"))
    assert nested_js_dirs(tmp_path, found) == ["web"]
    assert detectors.unrooted_stack_notices(tmp_path, {}) == []


@pytest.mark.parametrize("pkg, want", [
    ('{"devDependencies": {"eslint": "^9"}}', True),
    ('{"dependencies": {"eslint": "^9"}}', True),
    ('{"devDependencies": {"eslint-plugin-x": "1"}}', False),
    ('{"devDependencies": ["eslint"]}', False),
    ("{}", False),
    ("{not json", True),
    ('["a list"]', True),
])
def test_declares_eslint(tmp_path, pkg, want):
    (tmp_path / "package.json").write_text(pkg, encoding="utf-8")
    assert declares_eslint(tmp_path) is want


def test_declares_eslint_is_false_with_no_package_json(tmp_path):
    assert declares_eslint(tmp_path) is False


def test_declares_eslint_reads_utf8_not_the_locale_code_page(tmp_path):
    (tmp_path / "package.json").write_bytes(
        '{"name": "café ☃", "devDependencies": {"eslint": "1"}}'.encode("utf-8"))
    assert declares_eslint(tmp_path) is True


def test_a_package_json_that_is_not_utf8_counts_as_declaring(tmp_path):
    (tmp_path / "package.json").write_bytes(b'{"name": "caf\xe9"}')
    assert declares_eslint(tmp_path) is True


def test_the_toolset_carries_the_dirs(tmp_path, monkeypatch):
    _js(tmp_path, "web")
    assert toolset._build_ctx(tmp_path, _cfg(tmp_path, tmp_path, monkeypatch)).js_dirs == ("web",)


def test_a_bare_run_context_has_no_computed_dirs(tmp_path):
    assert RunContext(root=tmp_path).js_dirs is None


def _git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True)


def test_a_gate_walks_the_tree_for_unrooted_stacks_once_and_carries_the_dirs(tmp_path, monkeypatch):
    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "t@t")
    _git(root, "config", "user.name", "t")
    _js(root, "web")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial")
    cfg = _cfg(root, tmp_path, monkeypatch)

    seen = []

    def run(ctx):
        seen.append(ctx.js_dirs)
        return RunnerResult("fake", ToolState.OK)

    from types import SimpleNamespace
    monkeypatch.setitem(pipeline.RUNNERS, "fake",
                        SimpleNamespace(run=run, parse=lambda result, ctx: []))
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_COMMIT, ["fake"])

    walks = []
    real = detectors.detect_unrooted_stacks

    def counted(r):
        walks.append(r)
        return real(r)

    monkeypatch.setattr(detectors, "detect_unrooted_stacks", counted)
    monkeypatch.setattr(pipeline, "detect_unrooted_stacks", counted, raising=False)

    pipeline.run_gate(root, Gate.PRE_COMMIT, "staged", cfg, Ledger(tmp_path / "ledger.db"),
                      run_id="run-walk")

    assert seen == [("web",)]
    assert len(walks) == 1


# Only what git tracks is gated. Bytes-Web, 2026-11-30 survey: an untracked,
# un-ignored copy of the site under output/release-check/<sha>/ would have
# been audited at every push, reporting findings against lockfiles that are
# not in the repository and doubling whatever the real directories report.
# The gate scopes everything else to tracked files; the walk did not.

def _repo_with(tmp_path, tracked, untracked=(), staged=()):
    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "t@t")
    _git(root, "config", "user.name", "t")
    for rel in tracked:
        _js(root, rel)
    _git(root, "add", "-A")
    _git(root, "commit", "--allow-empty", "-m", "initial")
    for rel in staged:
        _js(root, rel)
        _git(root, "add", "-A")
    for rel in untracked:
        _js(root, rel)
    return root


def test_a_directory_git_does_not_track_is_not_gated(tmp_path):
    root = _repo_with(tmp_path, ["web"], untracked=["output/release-check/abc/web"])
    assert nested_js_dirs(root) == ["web"]


def test_a_staged_package_json_counts_as_tracked(tmp_path):
    root = _repo_with(tmp_path, [], staged=["api"], untracked=["copy"])
    assert nested_js_dirs(root) == ["api"]


def test_a_tracked_lockfile_beside_an_untracked_package_json_is_not_enough(tmp_path):
    root = _repo_with(tmp_path, ["web"])
    d = root / "copy"
    d.mkdir()
    (d / "package-lock.json").write_text("{}", encoding="utf-8")
    _git(root, "add", "-A")
    (d / "package.json").write_text("{}", encoding="utf-8")
    assert nested_js_dirs(root) == ["web"]


def test_a_bracketed_directory_name_is_asked_about_literally(tmp_path):
    """`app/[id]` unmarked is a pattern that also names `app/i` (FN-42)."""
    root = _repo_with(tmp_path, ["app/i"], untracked=["app/[id]"])
    assert nested_js_dirs(root) == ["app/i"]


def test_outside_a_git_repository_every_directory_is_gated(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    _js(tmp_path, "web")
    assert nested_js_dirs(tmp_path) == ["web"]


def test_a_git_that_does_not_answer_gates_every_directory(tmp_path, monkeypatch):
    """Direction of the failure: gating a stray copy is noise; gating nothing
    is a dependency audit that silently stopped."""
    from aramid import gitutil
    root = _repo_with(tmp_path, ["web"], untracked=["copy"])

    def hung(*a, **k):
        raise gitutil.GitTimeout("git ls-files did not answer")

    monkeypatch.setattr(gitutil, "_run", hung)
    assert nested_js_dirs(root) == ["copy", "web"]


def test_no_git_is_asked_when_nothing_was_found(tmp_path, monkeypatch):
    from aramid import gitutil
    monkeypatch.setattr(gitutil, "_run", lambda *a, **k: pytest.fail("asked git"))
    assert nested_js_dirs(tmp_path) == []
