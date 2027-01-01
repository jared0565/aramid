"""scripts/promote_live.py -- promoting aramid must not silently move the
analyzers every other repo's verdict comes from (FN-26).

2026-10-02, promoting 0.19.4: `pip install --force-reinstall <wheel>`
re-resolved aramid's whole dependency tree to the newest allowed versions.
semgrep 1.179.0 had been published hours earlier with no Windows wheel, so pip
built it from the sdist without semgrep-core.exe; every semgrep run on the
machine exited 2 from 04:50Z to 06:46Z, and the script printed "OK. Consumers
now run 0.19.4." The release rehearsal push caught it, not the script.

Three guards, each pinned here: aramid itself is reinstalled with --no-deps;
any dependency version pip WOULD change is shown first and refused unless the
operator names it; and an analyzer that ran before promotion and does not
after fails it, as does a new `pip check` conflict.

The new seams are stubbed with `raising=False` so that, on the code before the
fix, these tests FAIL on behaviour rather than error on a missing attribute.
"""
import contextlib
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import venv
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "promote_live.py"
WHEEL_BYTES = b"not really a wheel"
DIGEST = hashlib.sha256(WHEEL_BYTES).hexdigest()
OK_TOOLS = {"semgrep": (True, "1.178.0"), "ruff": (True, "ruff 0.16.10"),
            "pip-audit": (True, "pip-audit 2.10.1")}


@pytest.fixture(scope="module")
def pl():
    spec = importlib.util.spec_from_file_location("promote_live", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cp(rc: int, stdout: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr="")


def _promote(pl, monkeypatch, tmp_path, argv, *, changes=(), tools=(OK_TOOLS, OK_TOOLS),
             conflicts=(set(), set()), drain_lock=None, digest=DIGEST,
             download_rc=0, wheel_bytes=WHEEL_BYTES, install_rc=0, live_after="0.5.1", located=None,
             destinations=()):
    """Run main() with the release, the download and every new seam faked.
    With `located`, the live install does not answer and `located()` says where it is.
    `destinations` are the locks of where pip can put the new install.
    Returns (rc, the argv of every `pip install` that was not a dry run)."""
    site = str(tmp_path / "site-packages" / "aramid" / "__init__.py")
    lives = iter([("0.5.0", site, False) if located is None else (None, None, None),
                  (live_after, site, False)])
    monkeypatch.setattr(pl, "_located", located or (lambda: 1 / 0), raising=False)
    monkeypatch.setattr(pl, "_destinations", lambda: list(destinations), raising=False)
    monkeypatch.setattr(sys, "argv", ["promote_live.py", "0.5.1", *argv])
    monkeypatch.setattr(pl, "_live", lambda: next(lives))
    monkeypatch.setattr(pl, "_release_digest", lambda tag, asset: digest)
    installs = []

    def _run(argv, **kw):
        if "download" in argv:
            if download_rc:
                return _cp(download_rc)
            out = Path(argv[argv.index("--dir") + 1])
            (out / pl.WHEEL_ASSET.format(version="0.5.1")).write_bytes(wheel_bytes)
        elif "pip" in argv and "install" in argv and "--dry-run" not in argv:
            installs.append(list(argv))
            return _cp(install_rc)
        return _cp(0)
    monkeypatch.setattr(pl, "_run", _run)
    monkeypatch.setattr(pl, "_dep_changes",
                        lambda wheel: None if changes is None else list(changes),
                        raising=False)
    tool_reads = iter(tools)
    monkeypatch.setattr(pl, "_probe_tools", lambda: next(tool_reads), raising=False)
    conflict_reads = iter(conflicts)
    monkeypatch.setattr(pl, "_pip_check", lambda: next(conflict_reads), raising=False)
    monkeypatch.setattr(pl, "_drain_lock", lambda: drain_lock or tmp_path / "no-drain.lock",
                        raising=False)
    return pl.main(), installs


# --- the install itself --------------------------------------------------------

def test_aramid_is_reinstalled_without_touching_its_dependencies(
        pl, monkeypatch, tmp_path, capsys):
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"])
    assert rc == 0, capsys.readouterr()
    assert installs, "nothing was installed"
    assert any("--force-reinstall" in a and "--no-deps" in a for a in installs), installs
    for argv in installs:
        assert "--force-reinstall" not in argv or "--no-deps" in argv, (
            f"a force-reinstall that re-resolves dependencies: {argv}")
        assert "--upgrade" not in argv and "-U" not in argv, argv
        assert argv[1:4] == ["-P", "-m", "pip"], f"-m pip from the repo root without -P: {argv}"


def test_a_release_without_a_sha256_is_refused_with_exit_3_and_installs_nothing(
        pl, monkeypatch, tmp_path, capsys):
    """Promotion installs a RELEASED artifact or nothing. Exit 3 exactly: it is
    the refusal code every other refusal in the script uses, and the mutation
    drain found `return 3 -> return 4` here survived the whole unit suite."""
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], digest=None)
    out = capsys.readouterr()
    assert rc == 3
    assert installs == []
    assert "refusing: no sha256 for aramid-0.5.1-py3-none-any.whl on release v0.5.1." in out.err
    assert "Consumers now run" not in out.out


# Every refusal and failure in main() returns 3, and the mutation drain fingerprints
# `return 3 -> return 4` by line CONTENT, so one unpinned refusal keeps the one
# finding open for all of them (ad415f34 moved from line 296 to 304 once 296 was
# pinned). Each path below is pinned to exit 3 exactly.

def test_a_failed_download_is_refused_with_exit_3_and_installs_nothing(
        pl, monkeypatch, tmp_path, capsys):
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], download_rc=1)
    out = capsys.readouterr()
    assert rc == 3
    assert installs == []
    assert "refusing: download failed" in out.err
    assert "Consumers now run" not in out.out


def test_a_wheel_that_does_not_match_the_release_digest_is_refused_with_exit_3(
        pl, monkeypatch, tmp_path, capsys):
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"],
                            wheel_bytes=b"not the released bytes")
    out = capsys.readouterr()
    assert rc == 3
    assert installs == [], "a mismatched wheel may never be installed"
    assert f"refusing: sha256 mismatch\n  release {DIGEST}\n" in out.err
    assert "Consumers now run" not in out.out


def test_a_failed_pip_install_fails_promotion_with_exit_3_and_stops_there(
        pl, monkeypatch, tmp_path, capsys):
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], install_rc=1)
    out = capsys.readouterr()
    assert rc == 3
    assert len(installs) == 1, f"the second install ran after the first failed: {installs}"
    assert "--force-reinstall" in installs[0]
    assert "\ninstall failed\n" in out.err
    assert "Consumers now run" not in out.out


def test_a_different_version_live_after_install_fails_promotion_with_exit_3(
        pl, monkeypatch, tmp_path, capsys):
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], live_after="0.5.0")
    out = capsys.readouterr()
    assert rc == 3
    assert "FAILED: expected 0.5.1, got 0.5.0" in out.err
    assert "Consumers now run" not in out.out


def test_a_successful_promotion_does_not_tell_the_operator_to_announce_it(
        pl, monkeypatch, tmp_path, capsys):
    """Operator rule, 2026-10-04: the agent channel takes only bug reports and
    improvement suggestions, so the closing advice may not send anyone to
    announce the release; consumers learn of it from the tool itself."""
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "Tell them" not in out
    assert out.endswith(
        "\nOK. Consumers now run 0.5.1.\n"
        "Do not announce it on the agent channel (RELEASING.md): consumers learn of\n"
        "a release from the tool itself -- the CHANGELOG, `aramid --version` and,\n"
        "when ARAMID.md or the agent block changed, `aramid doctor` / `aramid init`.\n")


# --- what pip would change ------------------------------------------------------

def test_a_dependency_change_is_refused_before_anything_is_installed(
        pl, monkeypatch, tmp_path, capsys):
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"],
                            changes=[("semgrep", "1.178.0", "1.179.0")])
    out = capsys.readouterr()
    assert rc == 3
    assert "semgrep 1.178.0 -> 1.179.0" in out.out
    assert "--allow-dep-change semgrep" in out.err, out.err
    assert installs == [], "refused, so nothing may be installed"
    assert "Consumers now run" not in out.out


def test_a_named_dependency_change_is_allowed(pl, monkeypatch, tmp_path, capsys):
    """Named the way PyPI spells it; matched the way pip normalizes it."""
    rc, installs = _promote(pl, monkeypatch, tmp_path,
                            ["--confirm", "--allow-dep-change", "PyJWT"],
                            changes=[("pyjwt", "2.13.0", "2.15.1")])
    out = capsys.readouterr().out
    assert rc == 0
    assert installs
    assert "pyjwt 2.13.0 -> 2.15.1" in out and "[allowed]" in out


def test_a_dependency_that_is_new_rather_than_changed_is_named_as_new(
        pl, monkeypatch, tmp_path, capsys):
    rc, _ = _promote(pl, monkeypatch, tmp_path, [],
                     changes=[("tomli-w", None, "1.2.0")])
    assert "tomli-w (not installed) -> 1.2.0" in capsys.readouterr().out


def test_the_dry_run_shows_what_would_change_and_installs_nothing(
        pl, monkeypatch, tmp_path, capsys):
    rc, installs = _promote(pl, monkeypatch, tmp_path, [],
                            changes=[("semgrep", "1.178.0", "1.179.0")])
    out = capsys.readouterr().out
    assert rc == 0
    assert installs == []
    assert "semgrep 1.178.0 -> 1.179.0" in out
    assert "--confirm would refuse" in out


def test_the_dry_run_says_no_dependency_changes_only_when_there_are_none(
        pl, monkeypatch, tmp_path, capsys):
    """`if not changes` decides the one line that tells the operator nothing
    else moves; with it read the other way, a dry run that would change
    semgrep says nothing changes."""
    _promote(pl, monkeypatch, tmp_path, [])
    assert "deps     : no installed dependency version changes" in capsys.readouterr().out
    _promote(pl, monkeypatch, tmp_path, [], changes=[("semgrep", "1.178.0", "1.179.0")])
    assert "no installed dependency version changes" not in capsys.readouterr().out


def test_an_uncomputable_change_set_is_refused_not_guessed(
        pl, monkeypatch, tmp_path, capsys):
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], changes=None)
    assert rc == 3
    assert installs == []
    assert "could not work out" in capsys.readouterr().err


# --- do the analyzers still run? ------------------------------------------------

def test_an_analyzer_that_ran_before_and_not_after_fails_promotion(
        pl, monkeypatch, tmp_path, capsys):
    broken = {**OK_TOOLS, "semgrep": (False, "Failed to find semgrep-core.exe in PATH")}
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], tools=(OK_TOOLS, broken))
    out = capsys.readouterr()
    assert rc == 3
    assert "FAILED" in out.err and "semgrep" in out.err and "semgrep-core" in out.err, out.err
    assert "Consumers now run" not in out.out


def test_an_analyzer_already_broken_before_is_reported_not_blamed(
        pl, monkeypatch, tmp_path, capsys):
    broken = {**OK_TOOLS, "semgrep": (False, "exited 2")}
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], tools=(broken, broken))
    out = capsys.readouterr()
    assert rc == 0
    assert "WARNING: semgrep did not run before promotion either" in out.out, out.out


def test_an_analyzer_missing_after_install_fails_when_it_was_found_before(
        pl, monkeypatch, tmp_path, capsys):
    gone = {**OK_TOOLS, "ruff": (None, "not found")}
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], tools=(OK_TOOLS, gone))
    assert rc == 3
    assert "ruff" in capsys.readouterr().err


def test_an_analyzer_the_probe_did_not_report_counts_as_not_checked(
        pl, monkeypatch, tmp_path, capsys):
    """A probe answer that omits a tool is not evidence the tool runs. Found
    by the llm-review consumer on the first version of this check, which
    only looked at the tools the answer named."""
    partial = {k: v for k, v in OK_TOOLS.items() if k != "pip-audit"}
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], tools=(OK_TOOLS, partial))
    err = capsys.readouterr().err
    assert rc == 3
    assert "pip-audit: not reported by the probe" in err, err


def test_the_probe_and_the_check_name_the_same_tools(pl):
    """The probe source is a string; the check reads a tuple. One list feeds
    both, or a tool added to one is silently unchecked by the other."""
    for name in pl.PROBED_TOOLS:
        assert repr(name) in pl._TOOL_PROBE, name


def test_a_probe_that_cannot_run_after_install_fails_promotion(
        pl, monkeypatch, tmp_path, capsys):
    """An empty answer is not "every tool is fine"; it is "nothing was checked"."""
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], tools=(OK_TOOLS, {}))
    assert rc == 3
    assert "could not check" in capsys.readouterr().err


def test_a_new_pip_check_conflict_fails_promotion(pl, monkeypatch, tmp_path, capsys):
    new = "semgrep 1.179.0 has requirement pyjwt>=2.15.0, but you have pyjwt 2.13.0."
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], conflicts=(set(), {new}))
    out = capsys.readouterr()
    assert rc == 3
    assert new in out.err


def test_a_conflict_that_was_already_there_is_not_blamed(pl, monkeypatch, tmp_path, capsys):
    old = "fastapi 0.128.8 has requirement starlette<1.0.0, but you have starlette 1.7.0."
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], conflicts=({old}, {old}))
    assert rc == 0, capsys.readouterr()


def test_a_pip_check_that_cannot_run_after_install_fails_promotion(
        pl, monkeypatch, tmp_path, capsys):
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], conflicts=(set(), None))
    assert rc == 3
    assert "pip check: could not run" in capsys.readouterr().err


# --- a running drain ---------------------------------------------------------------

def test_a_running_drain_refuses_promotion(pl, monkeypatch, tmp_path, capsys):
    """The drain runs the live tool; promotion would swap packages under it."""
    lock = tmp_path / "drain.lock"
    lock.write_text('{"pid": 1}', encoding="utf-8")
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], drain_lock=lock)
    assert rc == 3
    assert installs == []
    assert "a drain is running" in capsys.readouterr().err


def test_the_drain_lock_is_the_one_the_drain_writes(pl):
    """The script cannot import the live drain (it may be an older aramid),
    so it spells the path itself; this keeps the two spellings agreeing."""
    from aramid.commands import drain
    assert pl._drain_lock() == drain._lock_path()


# --- the seams, against faked subprocesses ----------------------------------------

def _report_run(report: dict, installed: dict, calls: list, rc: int = 0, write=None):
    """`write` defaults to "pip wrote its report iff it succeeded"; the two
    tests that pin each half of that guard set it the other way."""
    def _run(argv, **kw):
        calls.append(list(argv))
        if "--dry-run" in argv:
            if (rc == 0) if write is None else write:
                Path(argv[argv.index("--report") + 1]).write_text(json.dumps(report),
                                                                  encoding="utf-8")
            return _cp(rc)
        return _cp(0, json.dumps(installed) + "\n")
    return _run


def test_dep_changes_reads_pips_dry_run_report(pl, monkeypatch, tmp_path):
    report = {"install": [{"metadata": {"name": "aramid", "version": "0.5.1"}},
                          {"metadata": {"name": "semgrep", "version": "1.179.0"}},
                          {"metadata": {"name": "PyJWT", "version": "2.15.1"}}]}
    calls = []
    monkeypatch.setattr(pl, "_run", _report_run(
        report, {"semgrep": "1.178.0", "PyJWT": "2.13.0"}, calls))
    assert pl._dep_changes(tmp_path / "w.whl") == [
        ("semgrep", "1.178.0", "1.179.0"), ("PyJWT", "2.13.0", "2.15.1")]
    dry = [c for c in calls if "--dry-run" in c]
    assert len(dry) == 1
    assert "--force-reinstall" not in dry[0] and "--upgrade" not in dry[0], dry[0]
    assert dry[0][1:4] == ["-P", "-m", "pip"], dry[0]


def test_dep_changes_with_only_aramid_planned_is_empty(pl, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(pl, "_run", _report_run(
        {"install": [{"metadata": {"name": "aramid", "version": "0.5.1"}}]}, {}, calls))
    assert pl._dep_changes(tmp_path / "w.whl") == []
    assert all("--dry-run" in c for c in calls), "no version probe for an empty plan"


def test_dep_changes_refuses_to_guess_when_pip_fails(pl, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "_run", _report_run({}, {}, [], rc=1))
    assert pl._dep_changes(tmp_path / "w.whl") is None


def test_dep_changes_refuses_a_report_from_a_pip_that_failed(pl, monkeypatch, tmp_path):
    """pip exited non-zero but left a report behind: a half-finished
    resolution is not an answer. (Kills `or -> and` in the guard.)"""
    report = {"install": [{"metadata": {"name": "semgrep", "version": "1.179.0"}}]}
    monkeypatch.setattr(pl, "_run", _report_run(report, {"semgrep": "1.178.0"}, [],
                                                rc=1, write=True))
    assert pl._dep_changes(tmp_path / "w.whl") is None


def test_dep_changes_refuses_a_pip_that_succeeded_without_a_report(pl, monkeypatch, tmp_path):
    monkeypatch.setattr(pl, "_run", _report_run({}, {}, [], rc=0, write=False))
    assert pl._dep_changes(tmp_path / "w.whl") is None


def test_probe_tools_reads_the_live_probe(pl, monkeypatch):
    monkeypatch.setattr(pl, "_run", lambda argv, **kw: _cp(
        0, '{"semgrep": [false, "exited 2"], "ruff": [null, "not found"]}\n'))
    assert pl._probe_tools() == {"semgrep": (False, "exited 2"), "ruff": (None, "not found")}


def test_probe_tools_distrusts_a_failed_probe(pl, monkeypatch):
    monkeypatch.setattr(pl, "_run", lambda argv, **kw: _cp(1, '{"semgrep": [true, "x"]}'))
    assert pl._probe_tools() == {}


def test_the_real_tool_probe_answers_in_shape(pl):
    """Unmocked: the probe source is a string run in a clean interpreter, so
    nothing else here would notice it failing to import or to parse."""
    tools = pl._probe_tools()
    assert set(tools) == {"semgrep", "ruff", "pip-audit"}, tools
    for name, (ok, detail) in tools.items():
        assert ok in (True, False, None) and isinstance(detail, str), (name, ok, detail)


def test_pip_check_reports_conflict_lines(pl, monkeypatch):
    monkeypatch.setattr(pl, "_run", lambda argv, **kw: _cp(
        1, "a 1.0 has requirement b<2, but you have b 2.0.\n"))
    assert pl._pip_check() == {"a 1.0 has requirement b<2, but you have b 2.0."}


def test_pip_check_clean_is_empty(pl, monkeypatch):
    monkeypatch.setattr(pl, "_run", lambda argv, **kw: _cp(0, "No broken requirements found.\n"))
    assert pl._pip_check() == set()


# --- the install lock ----------------------------------------------------------

def installed(tmp_path):
    site = tmp_path / "site-packages"
    (site / "aramid").mkdir(parents=True)
    (site / "aramid-0.5.0.dist-info").mkdir()
    return site


def marked(log, name, values):
    for value in values:
        log.append(name)
        yield value


def recording(pl, monkeypatch, log, error=None):
    @contextlib.contextmanager
    def exclusive_at(target, what):
        if error is not None:
            raise error
        log.append(("enter", target, what))
        try:
            yield
        finally:
            log.append("leave")
    monkeypatch.setattr(pl.install_lock, "exclusive_at", exclusive_at)


def probes(log):
    return {"tools": marked(log, "tools", (OK_TOOLS, OK_TOOLS)), "conflicts": marked(log, "pip-check", (set(), set()))}


def test_a_promotion_holds_the_lock_from_before_its_first_probe_to_after_its_last(pl, monkeypatch, tmp_path):
    site, log = installed(tmp_path), []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], **probes(log))
    assert rc == 0 and len(installs) == 2
    assert log[0] == ("enter", pl.install.lock_target(site / "aramid"), "promotion")
    assert log[-1] == "leave" and sorted(log[1:-1]) == ["pip-check", "pip-check", "tools", "tools"]


def test_a_rehearsal_takes_no_lock(pl, monkeypatch, tmp_path):
    installed(tmp_path)
    log = []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, [], **probes(log))
    assert (rc, installs, log) == (0, [], [])


def test_the_lock_is_let_go_when_the_install_fails(pl, monkeypatch, tmp_path):
    installed(tmp_path)
    log = []
    recording(pl, monkeypatch, log)
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], install_rc=1, **probes(log))
    assert rc == 3 and log[-1] == "leave"


@pytest.mark.parametrize("error, said", [
    (lambda pl: pl.install_lock.Busy([{"cmd": "check", "repo": "r", "pid": 7}]),
     "refusing: aramid is running: check in r (pid 7)"),
    (lambda pl: pl.install_lock.Unlockable(Path("x"), PermissionError("no")),
     "refusing: an install directory cannot be locked")])
def test_a_promotion_that_cannot_have_the_lock_installs_nothing(pl, monkeypatch, tmp_path, capsys, error, said):
    installed(tmp_path)
    log = []
    recording(pl, monkeypatch, log, error=error(pl))
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], **probes(log))
    assert (rc, installs, log) == (3, [], []) and said in capsys.readouterr().err


def test_with_nothing_installed_there_is_nothing_to_lock(pl, monkeypatch, tmp_path, capsys):
    log = []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], **probes(log))
    assert rc == 0 and len(installs) == 2 and not any(isinstance(entry, tuple) for entry in log)
    assert "no installed aramid to lock; continuing" in capsys.readouterr().out


@pytest.mark.parametrize("install_rc, want", [(0, 0), (1, 3)])
def test_the_real_lock_is_held_for_the_install_and_free_after(pl, monkeypatch, tmp_path, install_rc, want):
    target = pl.install.lock_target(installed(tmp_path) / "aramid")
    held = []

    def tools():
        while True:
            held.append(pl.install_lock.try_shared(target) is None)
            yield OK_TOOLS
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], tools=tools(), install_rc=install_rc)
    assert rc == want and held and all(held)
    fd = pl.install_lock.try_exclusive(target)
    assert fd is not None
    pl.install_lock.release(fd)


def test_a_live_install_that_cannot_be_looked_at_is_refused(pl, monkeypatch, tmp_path, capsys):
    """`Path.is_dir` and `Path.exists` raise PermissionError before Python 3.14."""
    def applies(pkg_dir):
        raise PermissionError("no access")
    target = pl.install.lock_target(installed(tmp_path) / "aramid")
    monkeypatch.setattr(pl.install_lock, "applies", applies)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"])
    assert (rc, installs) == (3, [])
    assert f"refusing: an install directory cannot be locked ({target}): no access" in capsys.readouterr().err


@pytest.mark.parametrize("refusal", [{"changes": [("semgrep", "1.178.0", "1.179.0")]}, {"drain_lock": SCRIPT}])
def test_a_promotion_refused_for_another_reason_takes_no_lock(pl, monkeypatch, tmp_path, refusal):
    installed(tmp_path)
    log = []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], **refusal, **probes(log))
    assert (rc, installs, log) == (3, [], [])


def test_an_install_reached_through_a_link_is_locked_where_it_is(pl, tmp_path):
    """The live commands resolve their own path (`install.package_dir`); one lock needs one name."""
    site = installed(tmp_path)
    link = tmp_path / "link"
    try:
        link.symlink_to(site, target_is_directory=True)
    except OSError:
        pytest.skip("this user cannot make links")
    want = pl.install.lock_target(site.resolve() / "aramid")
    assert pl._lock_target(str(link / "aramid" / "__init__.py")) == want


def test_an_install_that_is_there_but_has_no_lock_is_not_called_absent(pl, monkeypatch, tmp_path, capsys):
    """An editable one on Windows."""
    installed(tmp_path)
    monkeypatch.setattr(pl.install_lock, "applies", lambda pkg_dir: False)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"])
    out = capsys.readouterr().out
    assert rc == 0 and len(installs) == 2
    assert "no lock applies to the live install; continuing" in out and "no installed aramid" not in out


# The new install may land somewhere else than the live one is: over an editable
# install, over none, or where pip falls back to the user's own directory.

def destination(pl, tmp_path, name="destination"):
    (tmp_path / name).mkdir()
    return pl.install.lock_target(tmp_path / name / "aramid")


@pytest.mark.parametrize("live", [True, False])
def test_where_the_new_install_lands_is_locked_from_before_it_is_there_to_the_last_check(
        pl, monkeypatch, tmp_path, live):
    if live:
        installed(tmp_path)
    target, held = destination(pl, tmp_path), []

    def tools():
        while True:
            fd = pl.install_lock.try_shared(target)
            held.append(fd is None)
            if fd is not None:
                pl.install_lock.release(fd)
            yield OK_TOOLS
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], tools=tools(), destinations=[target])
    assert (rc, len(installs), held) == (0, 2, [True, True])
    fd = pl.install_lock.try_exclusive(target)
    assert fd is not None
    pl.install_lock.release(fd)


def test_one_lock_is_not_taken_twice(pl, monkeypatch, tmp_path):
    """It would refuse itself: the live install's own place is usually where pip installs, too."""
    live, other = pl.install.lock_target(installed(tmp_path) / "aramid"), destination(pl, tmp_path)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], destinations=[live, other])
    assert rc == 0 and len(installs) == 2


def test_a_command_running_where_the_new_install_lands_refuses_the_promotion(
        pl, monkeypatch, tmp_path, capsys):
    installed(tmp_path)
    target = destination(pl, tmp_path)
    fd = pl.install_lock.try_shared(target)
    try:
        rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], destinations=[target])
    finally:
        pl.install_lock.release(fd)
    assert (rc, installs) == (3, [])
    assert "refusing: aramid is running: cannot tell which" in capsys.readouterr().err


@pytest.mark.parametrize("error", [PermissionError("no"), OSError("cannot lock")])
def test_a_place_pip_would_use_that_cannot_be_locked_refuses_the_promotion(
        pl, monkeypatch, tmp_path, capsys, error):
    installed(tmp_path)
    target, real = destination(pl, tmp_path), pl.install_lock.try_exclusive

    def try_exclusive(at):
        if at == target:
            raise error
        return real(at)
    monkeypatch.setattr(pl.install_lock, "try_exclusive", try_exclusive)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], destinations=[target])
    assert (rc, installs) == (3, [])
    assert f"refusing: an install directory cannot be locked ({target}): {error}" in capsys.readouterr().err


@pytest.fixture
def places(pl, monkeypatch, tmp_path):
    """The two directories pip chooses from, `pure` and `user`."""
    for name in ("pure", "user"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(pl.sysconfig, "get_path", lambda name: str(tmp_path / {"purelib": "pure"}[name]))
    monkeypatch.setattr(pl.site, "ENABLE_USER_SITE", True)
    monkeypatch.setattr(pl.site, "getusersitepackages", lambda: str(tmp_path / "user"))
    return tmp_path


@pytest.mark.parametrize("writable, user_site, want", [
    (True, True, ["pure"]), (True, False, ["pure"]), (False, True, ["user"]), (False, False, []), (False, None, [])])
def test_the_new_install_lands_in_site_packages_or_else_in_the_users_own(
        pl, monkeypatch, places, writable, user_site, want):
    asked = []
    monkeypatch.setattr(pl, "_writable", lambda d: asked.append(Path(d).name) or writable)
    monkeypatch.setattr(pl.site, "ENABLE_USER_SITE", user_site)
    assert pl._destinations() == [pl.install.lock_target(places.resolve() / name / "aramid") for name in want]
    assert asked == ["pure"]


def test_a_user_directory_that_is_not_there_yet_is_made_so_that_it_can_be_locked(pl, monkeypatch, places):
    """pip would make it, and install into it with nothing locked."""
    there = places / "user" / "Python" / "site-packages"
    monkeypatch.setattr(pl, "_writable", lambda d: False)
    monkeypatch.setattr(pl.site, "getusersitepackages", lambda: str(there))
    assert pl._destinations() == [pl.install.lock_target(there.resolve() / "aramid")]
    assert there.is_dir()


def test_a_user_directory_that_cannot_be_made_refuses_the_promotion(pl, monkeypatch, places):
    (places / "user").rmdir()
    (places / "user").write_bytes(b"a file, not a directory")
    monkeypatch.setattr(pl, "_writable", lambda d: False)
    with pytest.raises(pl.install_lock.Unlockable) as caught:
        pl._destinations()
    assert caught.value.target == pl.install.lock_target(places / "user" / "aramid")
    assert isinstance(caught.value.error, OSError)


def test_a_rehearsal_does_not_ask_where_pip_installs(pl, monkeypatch, tmp_path):
    """Asking makes a file, and can make a directory: only `--confirm` may."""
    class Asked(list):
        def __iter__(self):
            raise AssertionError("asked without --confirm")
    assert _promote(pl, monkeypatch, tmp_path, [], destinations=Asked()) == (0, [])


not_for_root = pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="permission bits, which root passes")


@not_for_root
def test_a_user_directory_that_may_not_be_looked_at_refuses_the_promotion(pl, monkeypatch, places):
    monkeypatch.setattr(pl, "_writable", lambda d: False)
    monkeypatch.setattr(pl.site, "getusersitepackages", lambda: str(places / "user" / "deep"))
    (places / "user").chmod(0)
    try:
        with pytest.raises(pl.install_lock.Unlockable) as caught:
            pl._destinations()
        assert isinstance(caught.value.error, PermissionError)
    finally:
        (places / "user").chmod(0o700)


def test_a_directory_is_writable_when_a_file_can_be_made_in_it_and_nothing_stays(pl, tmp_path):
    there = tmp_path / "there"
    there.mkdir()
    assert pl._writable(str(there)) is True and list(there.iterdir()) == []
    assert pl._writable(str(tmp_path / "nowhere")) is False


@not_for_root
def test_a_readable_directory_is_not_a_writable_one(pl, tmp_path):
    """Locking needs only to read it there, so the lock cannot tell."""
    tmp_path.chmod(0o500)
    try:
        assert pl._writable(str(tmp_path)) is False
    finally:
        tmp_path.chmod(0o700)


def test_a_directory_that_refuses_the_file_is_not_writable(pl, monkeypatch, tmp_path):
    """`os.access` answers True for such a directory on Windows."""
    def denied(*args, **kwargs):
        raise PermissionError(13, "no access")
    monkeypatch.setattr(pl.os, "open", denied)
    assert pl._writable(str(tmp_path)) is False


# When the live install does not answer, where it is decides, and not that it is silent.

def test_a_broken_install_is_repaired_under_its_lock(pl, monkeypatch, tmp_path):
    site, log = installed(tmp_path), []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], **probes(log),
                            located=lambda: str(site / "aramid" / "__init__.py"))
    assert rc == 0 and len(installs) == 2
    assert log[0] == ("enter", pl.install.lock_target(site / "aramid"), "promotion") and log[-1] == "leave"


def test_with_no_install_found_there_is_nothing_to_lock(pl, monkeypatch, tmp_path, capsys):
    log = []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], located=lambda: None, **probes(log))
    assert rc == 0 and len(installs) == 2 and not any(isinstance(entry, tuple) for entry in log)
    assert "no installed aramid to lock; continuing" in capsys.readouterr().out


def test_not_knowing_whether_there_is_an_install_is_a_refusal(pl, monkeypatch, tmp_path, capsys):
    def located():
        raise pl.LocateFailed
    log = []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], located=located, **probes(log))
    assert (rc, installs, log) == (3, [], [])
    assert ("refusing: could not find out whether an aramid is installed; without that nothing can be locked"
            in capsys.readouterr().err)


@pytest.mark.parametrize("answer", [_cp(1, "null"), _cp(0, ""), _cp(0, "a warning\nnull"), _cp(0, "[1]")])
def test_a_probe_that_did_not_answer_is_not_an_absent_install(pl, monkeypatch, answer):
    monkeypatch.setattr(pl, "_run", lambda argv, **kw: answer)
    with pytest.raises(pl.LocateFailed):
        pl._located()


@pytest.fixture
def bare_python(pl, tmp_path, monkeypatch):
    """The script's children run in an interpreter with nothing installed; the
    directory returned is on their path."""
    venv.create(tmp_path / "venv", with_pip=False)
    exe = tmp_path / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site = tmp_path / "site"
    site.mkdir()
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(pl, "_clean_env", lambda: {**os.environ, "PYTHONPATH": str(site)})
    return site


@pytest.mark.parametrize("source", ["__version__ = '0.5.0'\n", "raise RuntimeError('half written')\n"])
def test_the_real_probe_finds_a_package_without_importing_it(pl, bare_python, source):
    (bare_python / "aramid").mkdir()
    init = bare_python / "aramid" / "__init__.py"
    init.write_text(source, encoding="utf-8")
    assert (pl._live()[1] is None) is source.startswith("raise")
    assert Path(pl._located()).resolve() == init.resolve()


def test_the_real_probe_finds_an_install_whose_package_directory_is_gone(pl, bare_python):
    meta = bare_python / "aramid-0.5.0.dist-info"
    meta.mkdir()
    (meta / "METADATA").write_text("Name: aramid\nVersion: 0.5.0\n", encoding="utf-8")
    assert Path(pl._located()).resolve() == (bare_python / "aramid" / "__init__.py").resolve()


def test_the_real_probe_finds_nothing_where_nothing_is(pl, bare_python):
    assert pl._located() is None


def test_the_script_runs_the_lock_code_of_its_own_checkout(tmp_path):
    """In a child, because pytest supplies `src` here. `-S` leaves out
    site-packages, where an editable install would supply it too."""
    load = ("import importlib.util, sys\n"
            "spec = importlib.util.spec_from_file_location('promote_live', sys.argv[1])\n"
            "mod = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(mod)\n"
            "print(mod.install_lock.__file__)\n")
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    got = subprocess.run([sys.executable, "-P", "-S", "-c", load, str(SCRIPT)], cwd=tmp_path, env=env,
                         capture_output=True, text=True, timeout=60)
    assert got.returncode == 0, got.stderr
    assert REPO / "src" in Path(got.stdout.strip()).resolve().parents
