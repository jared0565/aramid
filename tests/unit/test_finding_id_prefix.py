"""Shortened finding ids (interop round 358).

`aramid status` prints a finding as its first 12 characters (and a re-test
line as 8), and the commands that take an id refused exactly that:
`ledger resolve cdb31e79b3c7 ...` said "unknown finding id" for a finding
the ledger held. Every id-taking command now expands a unique prefix of at
least 8 characters to the full id BEFORE using it, so every event it
writes, every message it prints and every suppression snippet it builds
carries the full id; an ambiguous prefix is refused with its matches.

Seams: a real tmp ledger seeded by `record_run`; the CLI and MCP front
doors driven for real, since the reporter's repro was the CLI."""
import subprocess
from pathlib import Path

import pytest

from aramid import cli, mcp_tools
from aramid.commands.ledger_cmd import (
    cmd_ledger_mark_not_a_secret,
    cmd_ledger_mark_rotated,
    cmd_ledger_mark_unreachable,
    cmd_ledger_reopen,
    cmd_ledger_resolve,
    cmd_ledger_resolve_fixed,
    cmd_ledger_show,
)
from aramid.commands.override import cmd_override
from aramid.commands.pack_cmd import cmd_pack_add
from aramid.finding_ids import MIN_PREFIX, expand
from aramid.ledger import Ledger
from aramid.models import EventType, Finding, Gate, Severity, Verdict

FID = "cdb31e79b3c7" + "a" * 52      # what `aramid status` prints: cdb31e79b3c7
SIB = "cdb31e79b3c7" + "b" * 52      # shares those 12 characters
NEAR = "cdb31e79" + "0" * 56         # shares only the first 8
OTHER = "0123456789ab" + "c" * 52


def _unknown(given: str) -> str:
    return (f"unknown finding id {given} -- give the full id from `aramid ledger filter`, "
            f"or at least its first {MIN_PREFIX} characters")


def _f(fid, tool="ruff", rule="F401", historical=False):
    """A WARN-tier finding (F401 is not a curated BLOCK rule), so `override`
    accepts it."""
    return Finding(fid, tool, rule, "high", Severity.HIGH, Verdict.WARN, "a.py", 1, "m", "e",
                   Gate.PRE_PUSH, historical=historical)


def _seed(root: Path, *findings):
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        led.record_run("r1", "2026-12-03T00:00:00+00:00", "pre-push",
                       {f.tool for f in findings}, {f.file for f in findings}, list(findings))
    finally:
        led.close()


def _events(root: Path, kind):
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        return [e for e in led.events() if e.type is kind]
    finally:
        led.close()


def _repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=r, check=True,
                   capture_output=True)
    (r / "aramid.toml").write_text(
        "schema_version = 1\nsemgrep_block_armed = false\n"
        "agent_block_armed = false\n", encoding="utf-8")
    return r


# ------------------------------------------------------------------ expand --

def test_the_floor_is_the_shortest_id_aramid_prints():
    assert MIN_PREFIX == 8


def test_an_exact_id_is_returned_whatever_its_length():
    assert expand({"f1": {}, FID: {}}, "f1") == ("f1", "")
    assert expand({FID: {}}, FID) == (FID, "")


def test_an_exact_id_wins_over_a_longer_id_it_prefixes():
    assert expand({FID[:12]: {}, FID: {}}, FID[:12]) == (FID[:12], "")


def test_a_unique_prefix_of_eight_characters_expands_to_the_full_id():
    state = {FID: {}, OTHER: {}}
    assert expand(state, FID[:8]) == (FID, "")
    assert expand(state, FID[:12]) == (FID, "")


def test_a_unique_prefix_of_seven_characters_is_refused():
    assert expand({FID: {}, OTHER: {}}, FID[:7]) == (None, _unknown(FID[:7]))


def test_an_ambiguous_prefix_is_refused_with_every_match_listed():
    assert expand({SIB: {}, FID: {}, OTHER: {}}, FID[:12]) == (
        None, f"finding id {FID[:12]} is ambiguous -- 2 findings start with it: "
              f"{FID}, {SIB}; give more characters")


def test_more_characters_settle_what_eight_left_ambiguous():
    state = {FID: {}, NEAR: {}}
    assert expand(state, FID[:8])[0] is None
    assert expand(state, FID[:9]) == (FID, "")


def test_a_closed_finding_counts_toward_ambiguity():
    """`reopen` acts on fixed findings, so a prefix shared with one is not
    unique just because the other match is the only open one."""
    state = {FID: {"status": "open"}, SIB: {"status": "fixed"}}
    assert expand(state, FID[:12])[0] is None


@pytest.mark.parametrize("given", ["", " ", "nope", FID + "x", FID.upper()])
def test_anything_else_is_unknown_and_never_raises(given):
    assert expand({FID: {}}, given) == (None, _unknown(given))


# ---------------------------------------------------- every id command --

COMMANDS = {
    "show": lambda r, p: cmd_ledger_show(r, p),
    "override": lambda r, p: cmd_override(r, p, "why"),
    "mark-rotated": lambda r, p: cmd_ledger_mark_rotated(r, p, "why"),
    "mark-not-a-secret": lambda r, p: cmd_ledger_mark_not_a_secret(r, p, "why"),
    "mark-unreachable": lambda r, p: cmd_ledger_mark_unreachable(r, p, "why"),
    "resolve --out-of-scope": lambda r, p: cmd_ledger_resolve(r, p, True, "why"),
    "resolve --fixed": lambda r, p: cmd_ledger_resolve_fixed(r, p, "HEAD", "true", "why"),
    "reopen": lambda r, p: cmd_ledger_reopen(r, p, "why"),
}


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_every_id_command_acts_on_the_full_id_a_printed_prefix_names(
        tmp_path, capsys, command):
    """Each command either succeeds or stops at a check made AFTER the
    lookup, and names the finding there: the full id in the output is the
    proof the prefix was expanded before anything used it."""
    _seed(tmp_path, _f(FID), _f(OTHER))

    COMMANDS[command](tmp_path, FID[:12])

    out, err = capsys.readouterr()
    assert "unknown finding id" not in err
    assert FID in out + err
    assert FID[:12] not in (out + err).replace(FID, "")


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_every_id_command_refuses_an_ambiguous_prefix_and_writes_nothing(
        tmp_path, capsys, command):
    _seed(tmp_path, _f(FID), _f(SIB))
    before = Ledger(tmp_path / ".aramid" / "ledger.db")
    try:
        n_before = len(before.events())
    finally:
        before.close()

    assert COMMANDS[command](tmp_path, FID[:12]) == 3

    _, err = capsys.readouterr()
    assert f"finding id {FID[:12]} is ambiguous -- 2 findings start with it: " in err
    after = Ledger(tmp_path / ".aramid" / "ledger.db")
    try:
        assert len(after.events()) == n_before
    finally:
        after.close()


def test_pack_add_compiles_the_finding_a_prefix_names(tmp_path, capsys):
    _seed(tmp_path, _f(FID), _f(OTHER))

    assert cmd_pack_add(tmp_path, FID[:12]) == 0

    out, err = capsys.readouterr()
    assert f".{FID[:8]})" in out
    assert err == ""


def test_pack_add_refuses_an_ambiguous_prefix(tmp_path, capsys):
    _seed(tmp_path, _f(FID), _f(SIB))

    assert cmd_pack_add(tmp_path, FID[:12]) == 3

    assert capsys.readouterr() == ("", f"aramid pack: finding id {FID[:12]} is ambiguous -- "
                                       f"2 findings start with it: {FID}, {SIB}; give more "
                                       "characters\n")


# ----------------------------------------- what is written carries the full id --

def test_an_override_by_prefix_records_the_full_id(tmp_path, capsys):
    _seed(tmp_path, _f(FID), _f(OTHER))

    assert cmd_override(tmp_path, FID[:12], "accepted") == 0

    assert [e.finding_id for e in _events(tmp_path, EventType.FINDING_OVERRIDDEN)] == [FID]
    assert capsys.readouterr().out == f"aramid: override: {FID} overridden (accepted)\n"


def test_a_mark_by_prefix_records_the_full_id(tmp_path, capsys):
    _seed(tmp_path, _f(FID, tool="gitleaks", rule="generic-api-key", historical=True),
          _f(OTHER))

    assert cmd_ledger_mark_rotated(tmp_path, FID[:12], "rotated in the vault") == 0

    assert [e.finding_id for e in _events(tmp_path, EventType.FINDING_ROTATED)] == [FID]


def test_a_block_tier_override_snippet_carries_the_full_id(tmp_path, capsys):
    """Suppressions bind by exact id: a snippet built from the prefix would
    paste an entry that binds nothing."""
    _seed(tmp_path, _f(FID, tool="gitleaks", rule="generic-api-key"), _f(OTHER))

    assert cmd_override(tmp_path, FID[:12], "why") == 3

    err = capsys.readouterr().err
    assert f'id = "{FID}"' in err
    assert f'id = "{FID[:12]}"' not in err


# ------------------------------------------------------------ front doors --

def test_the_cli_shows_a_finding_by_the_id_status_prints(tmp_path, capsys, monkeypatch):
    r = _repo(tmp_path)
    _seed(r, _f(FID), _f(OTHER))
    monkeypatch.chdir(r)

    assert cli.main(["ledger", "show", FID[:12]]) == 0

    assert capsys.readouterr().out.startswith(f"id:       {FID}\n")


def test_the_cli_refuses_an_unknown_id_naming_where_full_ids_are(tmp_path, capsys,
                                                                 monkeypatch):
    r = _repo(tmp_path)
    _seed(r, _f(OTHER))
    monkeypatch.chdir(r)

    assert cli.main(["ledger", "show", FID[:12]]) == 3

    assert capsys.readouterr().err == f"aramid: ledger show: {_unknown(FID[:12])}\n"


def test_the_mcp_override_tool_accepts_a_prefix_and_records_the_full_id(tmp_path,
                                                                        monkeypatch):
    r = _repo(tmp_path)
    _seed(r, _f(FID), _f(OTHER))
    monkeypatch.chdir(r)

    out = mcp_tools.TOOLS["aramid_override"]["handler"](
        None, {"id": FID[:12], "reason": "accepted"})

    assert out["isError"] is False
    assert [e.finding_id for e in _events(r, EventType.FINDING_OVERRIDDEN)] == [FID]
