"""`doctor.probe_stack_tools` rows for JS projects in subdirectories (spec
2026-11-29-nested-js-gates-design). Every test asserts whole rendered lines.
The probe starts no process."""
import sys
from pathlib import Path

import pytest

from aramid import detectors, toolpath
from aramid.commands import doctor

BIN = "eslint.cmd" if sys.platform == "win32" else "eslint"
_DECLARES = '{"devDependencies": {"eslint": "^9"}}'
TAIL = "At pre-push it shows as a degraded tool, and a --strict gate refuses the push"
TAIL_JS = ("A pre-push that holds JS/TS files shows it as a degraded tool, and a --strict "
           "gate refuses that push")


def _js(root: Path, rel: str, pkg: str = "{}", lock: str = "package-lock.json",
        source: str | None = "index.js") -> Path:
    d = root / rel if rel != "." else root
    d.mkdir(parents=True, exist_ok=True)
    (d / "package.json").write_text(pkg, encoding="utf-8")
    (d / lock).write_text("{}", encoding="utf-8")
    if source:
        (d / source).write_text("export const a = 1;\n", encoding="utf-8")
    return d


def _with_bin(directory: Path) -> Path:
    binp = directory / "node_modules" / ".bin" / BIN
    binp.parent.mkdir(parents=True, exist_ok=True)
    binp.write_text("", encoding="utf-8")
    return binp


def _rows(root):
    return [doctor._report_line(s) for s in doctor.probe_stack_tools(root)]


@pytest.fixture
def managers(monkeypatch):
    """Which package managers resolve on PATH, as name -> path."""
    found = {"npm": "/fake/npm", "pnpm": "/fake/pnpm", "yarn": "/fake/yarn"}
    monkeypatch.setattr(toolpath, "resolve", lambda name: found.get(name))
    return found


def test_a_gated_directory_with_eslint_installed(tmp_path, managers):
    binp = _with_bin(_js(tmp_path, "web", _DECLARES))
    assert _rows(tmp_path) == [
        "  OK       js web/       (npm audit runs here at pre-push: /fake/npm)",
        f"  OK       eslint web/   ({binp})",
    ]


def test_a_package_manager_that_is_not_on_path(tmp_path, managers):
    del managers["pnpm"]
    _js(tmp_path, "api", lock="pnpm-lock.yaml", source=None)
    assert _rows(tmp_path) == [
        "  MISSING  js api/      pnpm not found on PATH -- this directory's dependencies "
        f"are NOT being audited. {TAIL}",
    ]


def test_eslint_declared_but_not_installed(tmp_path, managers):
    d = _js(tmp_path, "web", _DECLARES)
    binp = d / "node_modules" / ".bin" / BIN
    assert _rows(tmp_path)[1] == (
        f"  MISSING  eslint web/  not found at {binp} -- JS/TS lint is NOT being checked in "
        f"this directory; the gate looks nowhere else, so install eslint there with npm. "
        f"{TAIL_JS}")


def test_eslint_not_declared_is_a_warning_that_says_it_is_not_linted(tmp_path, managers):
    _js(tmp_path, "web")
    assert _rows(tmp_path)[1] == (
        "  WARN     eslint web/  not declared in web/package.json, so JS/TS files here "
        "are NOT linted")


def test_no_eslint_row_for_a_directory_with_nothing_eslint_lints(tmp_path, managers):
    _js(tmp_path, "web", _DECLARES, source=None)
    assert _rows(tmp_path) == [
        "  OK       js web/       (npm audit runs here at pre-push: /fake/npm)"]


def test_a_file_in_a_deeper_gated_directory_is_not_this_directory_s(tmp_path, managers):
    _js(tmp_path, "web", source=None)                  # no JS of its own
    _with_bin(_js(tmp_path, "web/worker", _DECLARES))  # the JS is the worker's
    rows = _rows(tmp_path)
    assert [r.split()[1:3] for r in rows] == [["js", "web/"], ["js", "web/worker/"],
                                              ["eslint", "web/worker/"]]


def test_a_rooted_repo_gets_no_directory_rows(tmp_path, managers):
    _js(tmp_path, ".")
    _js(tmp_path, "web", _DECLARES)
    assert not [r for r in _rows(tmp_path) if "web/" in r.split("(")[0].split("--")[0]]
    assert len(_rows(tmp_path)) == 1                   # the root eslint row, as before


def test_one_directory_s_failing_probe_leaves_the_others_rows(tmp_path, managers, monkeypatch):
    _js(tmp_path, "api", source=None)
    _js(tmp_path, "web", source=None)
    real = detectors.detect_package_manager

    def flaky(directory):
        if Path(directory).name == "api":
            raise OSError("unreadable")
        return real(directory)

    monkeypatch.setattr(detectors, "detect_package_manager", flaky)
    assert _rows(tmp_path) == [
        "  OK       js web/       (npm audit runs here at pre-push: /fake/npm)"]
