import subprocess
from pathlib import Path

from aramid import cli
from aramid import config as config_mod
from aramid.commands.rebaseline import cmd_rebaseline
from aramid.ledger import Ledger
from aramid.models import EventType, Gate
from aramid.pipeline import run_gate


def _git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True)


def _repo(tmp_path, monkeypatch):
    monkeypatch.setattr(config_mod, "_user_config_path", lambda: tmp_path / "no-user.toml")
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    return r


def _baseline_snapshot_count(r):
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        return sum(1 for e in led.events() if e.type is EventType.BASELINE_SNAPSHOT)
    finally:
        led.close()


def test_rebaseline_without_yes_refuses_and_writes_nothing(tmp_path, monkeypatch, capsys):
    r = _repo(tmp_path, monkeypatch)
    rc = cmd_rebaseline(r, yes=False)
    assert rc == 3
    assert _baseline_snapshot_count(r) == 0
    out = capsys.readouterr().out.lower()
    assert "--yes" in out  # tells the user how to actually do it


def test_rebaseline_with_yes_writes_a_baseline_snapshot(tmp_path, monkeypatch):
    r = _repo(tmp_path, monkeypatch)
    rc = cmd_rebaseline(r, yes=True)
    assert rc == 0
    assert _baseline_snapshot_count(r) == 1


def test_rebaseline_with_yes_latest_snapshot_supersedes(tmp_path, monkeypatch):
    # Discriminating latest-wins test: the sandbox gate produces zero findings,
    # so control run_gate's finding set directly. Run 1 accepts {A, B}; run 2
    # accepts {B, C}. The baseline must be run 2's set ONLY -- not run 1's
    # ({A, B} = first-wins bug), not the union ({A, B, C} = appends-to bug).
    from types import SimpleNamespace

    from aramid.commands import rebaseline as rb
    r = _repo(tmp_path, monkeypatch)
    seq = [
        SimpleNamespace(run_id="r1", findings=[SimpleNamespace(id="A"),
                                               SimpleNamespace(id="B")]),
        SimpleNamespace(run_id="r2", findings=[SimpleNamespace(id="B"),
                                               SimpleNamespace(id="C")]),
    ]
    calls = {"n": 0}

    def fake_run_gate(root, gate, mode, cfg, ledger):
        res = seq[calls["n"]]
        calls["n"] += 1
        return res

    monkeypatch.setattr(rb, "run_gate", fake_run_gate)
    assert cmd_rebaseline(r, yes=True) == 0
    assert cmd_rebaseline(r, yes=True) == 0
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        assert _baseline_snapshot_count(r) == 2
        assert led.baseline_ids() == {"B", "C"}   # latest supersedes, not union
    finally:
        led.close()


# --- the default path (interop round 369) --------------------------------------
# ruff and eslint name files by their full path. Against the root "." such a path
# stays full, and the path is part of a finding's id: the baseline held ids that
# no later check could report, and every one of those findings was open twice.

def _repo_with_a_lint_finding(tmp_path, monkeypatch):
    r = _repo(tmp_path, monkeypatch)
    (r / "a.py").write_text("import os\n", encoding="utf-8")
    _git(r, "commit", "-aqm", "an unused import")
    monkeypatch.chdir(r)
    return r


def _lint(r):
    """(the baseline's ids, {id: file} of ruff's open findings)"""
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        return led.baseline_ids(), {i: f["file"] for i, f in led.open_findings().items()
                                    if (f["tool"], f["status"]) == ("ruff", "open")}
    finally:
        led.close()


def test_the_default_path_accepts_the_very_ids_a_check_reports(tmp_path, monkeypatch):
    r = _repo_with_a_lint_finding(tmp_path, monkeypatch)
    assert cli.main(["rebaseline", "--yes"]) == 0
    accepted, rows = _lint(r)
    assert set(rows.values()) == {"a.py"} and accepted == set(rows)

    cli.main(["check", "--gate", "pre-push", "--all"])
    assert _lint(r) == (accepted, rows)


def test_the_rows_that_a_relative_root_left_can_be_closed_by_hand(tmp_path, monkeypatch, capsys):
    """What 0.23.0 and earlier wrote with the default path. No run names such a
    file again, so none closes them, nor does one block; the changelog names
    the command used here."""
    r = _repo_with_a_lint_finding(tmp_path, monkeypatch)
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        run_gate(Path("."), Gate.ALL, "all", config_mod.load_config(r), led)
    finally:
        led.close()
    (double, file), = _lint(r)[1].items()
    assert file == (r / "a.py").as_posix()

    assert cli.main(["rebaseline", "--yes"]) == 0
    accepted, rows = _lint(r)
    assert sorted(rows.values()) == sorted([file, "a.py"]) and double not in accepted

    capsys.readouterr()
    cli.main(["status"])
    listed = capsys.readouterr().out
    assert f"aramid ledger resolve {double} --out-of-scope" in listed
    assert not any(f"aramid ledger resolve {right}" in listed for right in accepted)
    assert cli.main(["ledger", "resolve", double, "--out-of-scope", "--reason", "full path"]) == 0
    assert set(_lint(r)[1].values()) == {"a.py"}
