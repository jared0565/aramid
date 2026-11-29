"""The notice for a js or rust project below the root gives no advice that
fails.

FN-52 (channel round 320): it said "onboard it as its own repo with `aramid
init <dir>`", and `init` resolves a subdirectory to the repository root and
re-runs the root's init: exit 0, "done", nothing changed (bytes-web, aramid
0.20.8). It then said to run the gate from the subdirectory by hand, and
round 333 (bytes-web, 0.20.11) measured what that did: the run read no
`aramid.toml`, so the root's `[tests].command` was gone, and it kept a second
ledger. Every command now works on the repository root from any
subdirectory (operator 2026-11-24), so neither notice offers a subdirectory
run. Every line is asserted whole."""
import subprocess

import pytest

from aramid import cli, config, detectors, pipeline
from aramid.ledger import Ledger
from aramid.models import Gate
from aramid.runners.base import RunnerResult, ToolState

# Since 2026-11-29 a JS project below the root is gated where it is (spec
# 2026-11-29-nested-js-gates-design), so the "js gates are NOT running" line
# is gone. What is left to say is where eslint does not run.
JS_LINE = (
    "aramid: js: eslint is NOT running under app/ -- package.json there does not name "
    "eslint, so JS/TS files in it are not linted. A clean eslint result here means "
    "'not checked', not 'no findings'. The dependency audit does run there.")

RUST_LINE = (
    "aramid: rust: found Cargo.toml under crate/ but none at the repository root -- "
    "aramid's rust gates (clippy, cargo-audit) are NOT running for this repo, because "
    "they execute from the root. A clean rust result here means 'not checked', not 'no "
    "findings'. Add a root Cargo.toml declaring a [workspace] over these crates.")


def _git(r, *args):
    subprocess.run(["git", *args], cwd=r, check=True, capture_output=True)


def _repo(tmp_path):
    r = tmp_path / "r"
    (r / "app").mkdir(parents=True)
    (r / "app" / "package.json").write_text('{"name": "app", "version": "1.0.0"}\n')
    (r / "app" / "package-lock.json").write_text('{"lockfileVersion": 3, "packages": {}}\n')
    (r / "app" / "index.js").write_text("console.log(1);\n")
    for args in (("init", "-b", "main"), ("config", "user.email", "t@t"),
                 ("config", "user.name", "t"), ("add", "-A"), ("commit", "-m", "initial")):
        _git(r, *args)
    return r


def test_the_js_notice_says_where_eslint_does_not_run(tmp_path):
    r = _repo(tmp_path)
    assert detectors.unrooted_stack_notices(r) == []
    assert detectors.unlinted_js_notices(r, detectors.nested_js_dirs(r)) == [JS_LINE]


def test_the_rust_notice_offers_only_the_workspace(tmp_path):
    (tmp_path / "crate").mkdir()
    (tmp_path / "crate" / "Cargo.toml").write_text('[package]\nname = "c"\n')
    assert detectors.unrooted_stack_notices(tmp_path) == [RUST_LINE]


class _Recorder:
    """A js runner stand-in that records the root it was run from."""

    def __init__(self, label, seen):
        self.label, self.seen = label, seen

    def run(self, ctx):
        self.seen.append((self.label, ctx.root))
        return RunnerResult(self.label, ToolState.OK, raw="")

    def parse(self, result, ctx):
        return []


def test_the_pipeline_runs_the_js_gates_from_whatever_root_it_is_given(
        tmp_path, monkeypatch):
    """The CLI chooses the root the pipeline gets (`cli._repo_root_of`).
    From `app/` both js runners are chosen, as ever. From the repository
    root the dependency audit is chosen too, since 2026-11-29: `app/` is a
    JS project below the root (spec 2026-11-29-nested-js-gates-design).
    eslint is not, because `app/package.json` does not name it. Until then
    this test's control was "from the root, no js runner is chosen"."""
    r = _repo(tmp_path)
    monkeypatch.setattr(config, "_user_config_path", lambda: tmp_path / "no-user-config.toml")
    seen: list = []
    monkeypatch.setitem(pipeline.RUNNERS, "eslint", _Recorder("eslint", seen))
    monkeypatch.setitem(pipeline.RUNNERS, "deps", _Recorder("deps", seen))
    monkeypatch.setitem(pipeline.GATE_RUNNER_KEYS, Gate.PRE_PUSH, ["eslint", "deps"])

    for where in (r, r / "app"):
        pipeline.run_gate(where, Gate.PRE_PUSH, "all", config.load_config(where),
                          Ledger(tmp_path / f"{where.name}.db"), run_id=f"g-{where.name}")

    app = (r / "app").resolve()
    assert sorted((label, root.resolve()) for label, root in seen) == sorted([
        ("deps", r.resolve()), ("deps", app), ("eslint", app)])


def test_init_help_says_what_discover_does(capsys):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["init", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert ("--discover onboard each git repository found up to 3 levels below path "
            "(a directory that holds .git), each as its own repo") in out
