"""`commands.ledger_cmd`'s READ side at unit scope -- list, show, filter's two
exits, `_render_row`'s moved-tier marker and the two refuse-or-answer
helpers -- every printed line asserted whole.

The drain confirms a mutant against the unit suite alone; until this file
`cmd_ledger_list` and `cmd_ledger_show` were executed only by
tests/integration/test_ledger_cmd.py, which the drain never runs, and the
marker condition in `_render_row` (`verdict_now is not None and verdict_now
!= rec["verdict"]`) and both helpers' `return 3` sat on lines no unit test
reached. Twelve generator mutants, survivors by construction.

Seams: a real tmp ledger; the repo's own aramid.toml for the tier (a WARN
mutation row reads `[now: block]` once `mutation_block_armed` is set)."""
import json

from aramid.commands import ledger_cmd as lc
from aramid.commands.ledger_cmd import (
    _render_row,
    cmd_ledger_filter,
    cmd_ledger_list,
    cmd_ledger_show,
)
from aramid.ledger import Ledger
from aramid.models import Event, EventType, Finding, Gate, Severity, Status, Verdict


def _f(fid, tool="ruff", rule="F401", file="a.py", line=1, message="m", verdict=Verdict.WARN,
       severity=Severity.LOW):
    """ruff F401 at low severity classifies WARN under a default config, so
    the stored verdict and `verdict_now` agree and no `[now: ...]` marker
    appears unless a test moves the tier on purpose."""
    return Finding(fid, tool, rule, severity.value, severity, verdict, file, line, message, "e",
                   Gate.PRE_PUSH)


def _seed(root, *findings, at="2026-09-14T00:00:00+00:00", run="r1", files=None):
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        led.record_run(run, at, "pre-push", {f.tool for f in findings} or {"ruff"},
                       files if files is not None else {f.file for f in findings},
                       list(findings))
    finally:
        led.close()


# --------------------------------------------------------------- _render_row --

def test_render_row_marks_only_a_moved_tier():
    rec = {"status": "open", "tool": "ruff", "rule": "F401", "file": "a.py", "line": 7,
           "message": "m", "verdict": "warn"}
    plain = "[open] f1 ruff:F401 a.py:7 -- m"

    assert _render_row("f1", rec) == plain
    assert _render_row("f1", rec, "warn") == plain
    assert _render_row("f1", rec, "block") == plain + "  [now: block]"


# ---------------------------------------------------------------- helpers --

def test_config_or_error_refuses_an_unreadable_config(tmp_path, capsys):
    (tmp_path / "aramid.toml").write_text("this is not = valid = toml\n", encoding="utf-8")

    assert lc._config_or_error(tmp_path, "list") == (None, 3)
    err = capsys.readouterr().err
    assert err.startswith("aramid: ledger list: cannot read the config (")
    assert err.endswith(") -- refusing. Every row's verdict_now is computed from the config "
                        "in force, so being unable to read it is being unable to answer. "
                        "Fix aramid.toml and retry.\n")


def test_config_or_error_returns_the_config_when_it_reads(tmp_path, capsys):
    cfg, err = lc._config_or_error(tmp_path, "list")

    assert err is None and cfg is not None
    assert capsys.readouterr() == ("", "")


def test_vocab_or_error_refuses_a_value_outside_the_vocabulary(capsys):
    assert lc._vocab_or_error("Pending-Retest", Status, "--status") == ("pending_retest", None)
    assert lc._vocab_or_error(None, Status, "--status") == (None, None)

    assert lc._vocab_or_error("stale", Status, "--status") == (None, 3)
    assert capsys.readouterr() == (
        "", "aramid: ledger filter: unknown --status value 'stale' -- refusing rather than "
            "answering 'no matching findings' for a value no row can carry. Valid: open, "
            "fixed, overridden, historical, rotated, not_a_secret, unreachable, superseded, "
            "out_of_scope, pending_retest (hyphens and case are accepted).\n")


# ------------------------------------------------------------------- list --

def test_list_prints_one_row_per_finding_in_ledger_order(tmp_path, capsys):
    _seed(tmp_path, _f("f1"), _f("f2", file="b.py", line=3, message="second"))

    assert cmd_ledger_list(tmp_path) == 0
    assert capsys.readouterr() == (
        "[open] f1 ruff:F401 a.py:1 -- m\n"
        "[open] f2 ruff:F401 b.py:3 -- second\n", "")


def test_list_on_an_empty_ledger_says_so_and_exits_0(tmp_path, capsys):
    assert cmd_ledger_list(tmp_path) == 0
    assert capsys.readouterr() == ("aramid: ledger: no findings recorded\n", "")


def test_list_refuses_an_unreadable_config(tmp_path, capsys):
    (tmp_path / "aramid.toml").write_text("this is not = valid = toml\n", encoding="utf-8")
    _seed(tmp_path, _f("f1"))

    assert cmd_ledger_list(tmp_path) == 3
    assert "aramid: ledger list: cannot read the config" in capsys.readouterr().err


def test_list_flags_a_row_whose_tier_moved(tmp_path, capsys):
    (tmp_path / "aramid.toml").write_text("[mutation]\nmutation_block_armed = true\n",
                                          encoding="utf-8")
    _seed(tmp_path, _f("m1", tool="mutation", rule="survived", file="src/pay.py", line=7,
                       message="surviving mutant"))

    assert cmd_ledger_list(tmp_path) == 0
    assert capsys.readouterr().out == (
        "[open] m1 mutation:survived src/pay.py:7 -- surviving mutant  [now: block]\n")


# ------------------------------------------------------------------- show --

def test_show_prints_the_stored_keys_then_verdict_now_then_only_this_findings_events(
        tmp_path, capsys):
    _seed(tmp_path, _f("f1"), _f("f2", file="b.py"))
    # a second run examines b.py and reports nothing: f2 resolves, f1 is untouched
    _seed(tmp_path, at="2026-09-14T01:00:00+00:00", run="r2", files={"b.py"})

    assert cmd_ledger_show(tmp_path, "f2") == 0
    assert capsys.readouterr() == (
        "id:       f2\n"
        "tool: ruff\n"
        "rule: F401\n"
        "file: b.py\n"
        "line: 1\n"
        "severity: low\n"
        "verdict: warn\n"
        "message: m\n"
        "evidence: e\n"
        "historical: False\n"
        "status: fixed\n"
        "reason: None\n"
        "verdict_now: warn\n"
        "events:\n"
        "  2026-09-14T00:00:00+00:00  finding_detected  run=r1\n"
        "  2026-09-14T01:00:00+00:00  finding_resolved  run=r2\n", "")


def test_show_unknown_id(tmp_path, capsys):
    _seed(tmp_path, _f("f1"))

    assert cmd_ledger_show(tmp_path, "nope") == 3
    assert capsys.readouterr() == ("", "aramid: ledger show: unknown finding id nope -- give the full id from `aramid ledger filter`, or at least its first 8 characters\n")


def test_show_refuses_an_unreadable_config(tmp_path, capsys):
    (tmp_path / "aramid.toml").write_text("this is not = valid = toml\n", encoding="utf-8")

    assert cmd_ledger_show(tmp_path, "f1") == 3
    assert "aramid: ledger show: cannot read the config" in capsys.readouterr().err


# ----------------------------------------------------------------- filter --

def test_filter_text_rows_exit_0(tmp_path, capsys):
    _seed(tmp_path, _f("f1"), _f("f2", tool="semgrep", rule="r", file="b.py"))

    assert cmd_ledger_filter(tmp_path, tool="semgrep") == 0
    assert capsys.readouterr() == ("[open] f2 semgrep:r b.py:1 -- m\n", "")


def test_filter_marks_a_committed_suppression_in_both_output_shapes(tmp_path, capsys):
    """The marker comes from `load_suppressions(root)[0]` -- the records, not
    the second member of the pair (`[0] -> [1]` was a latent survivor: no
    unit test had a suppressions file beside the ledger)."""
    _seed(tmp_path, _f("adjudicated"), _f("unexamined", file="b.py"))
    (tmp_path / ".aramid-suppressions.toml").write_text(
        '[[suppress]]\nid = "adjudicated"\ntool = "ruff"\nrule = "F401"\npath = "a.py"\n'
        'reason = "reviewed: fixture import"\n', encoding="utf-8")

    assert cmd_ledger_filter(tmp_path, status="open") == 0
    assert capsys.readouterr().out == (
        "[open] adjudicated ruff:F401 a.py:1 -- m  [suppressed: reviewed: fixture import]\n"
        "[open] unexamined ruff:F401 b.py:1 -- m\n")

    assert cmd_ledger_filter(tmp_path, status="open", as_json=True) == 0
    rows = {r["id"]: (r["suppressed"], r["suppressed_reason"])
            for r in json.loads(capsys.readouterr().out)["findings"]}
    assert rows == {"adjudicated": (True, "reviewed: fixture import"),
                    "unexamined": (False, None)}


def test_filter_clauses_are_conjoined_and_each_one_is_its_own_gate(tmp_path, capsys):
    """Four rows differing in exactly one field each; every clause alone
    selects its row, two clauses together select their intersection."""
    _seed(tmp_path,
          _f("base"),
          _f("tool", tool="semgrep"),
          _f("rule", rule="E501"),
          _f("sev", severity=Severity.HIGH))
    led = Ledger(tmp_path / ".aramid" / "ledger.db")
    try:
        led.append(Event(EventType.FINDING_OVERRIDDEN, "r2", "2026-09-14T01:00:00+00:00",
                         finding_id="rule", payload={"reason": "ok"}))
    finally:
        led.close()

    def ids(**kw):
        assert cmd_ledger_filter(tmp_path, as_json=True, **kw) == 0
        return [r["id"] for r in json.loads(capsys.readouterr().out)["findings"]]

    assert ids() == ["base", "tool", "rule", "sev"]
    assert ids(tool="semgrep") == ["tool"]
    assert ids(rule="E501") == ["rule"]
    assert ids(status="overridden") == ["rule"]
    assert ids(status="OPEN") == ["base", "tool", "sev"]
    assert ids(severity="High") == ["sev"]
    assert ids(tool="ruff", status="open") == ["base", "sev"]
    assert ids(tool="semgrep", rule="E501") == []


def test_filter_json_exits_0_with_every_promised_key(tmp_path, capsys):
    _seed(tmp_path, _f("f1", message="SQL built by concat"))

    assert cmd_ledger_filter(tmp_path, as_json=True) == 0
    out = capsys.readouterr().out
    rows = [{
        "id": "f1", "tool": "ruff", "rule": "F401", "file": "a.py", "line": 1,
        "severity": "low", "verdict": "warn", "message": "SQL built by concat",
        "evidence": "e", "historical": False, "status": "open", "reason": None,
        "verdict_now": "warn", "suppressed": False, "suppressed_reason": None,
        "resolved_by": None}]
    doc = {"schema_version": 1, "findings": rows}
    assert json.loads(out) == doc
    # pretty-printed at two spaces, key order as promised: a human reads this
    # in a terminal as often as a script parses it
    assert out == json.dumps(doc, indent=2) + "\n"


def test_filter_text_with_no_match_says_so_and_exits_0(tmp_path, capsys):
    _seed(tmp_path, _f("f1"))

    assert cmd_ledger_filter(tmp_path, tool="eslint") == 0
    assert capsys.readouterr() == ("aramid: ledger filter: no matching findings\n", "")


def test_filter_json_with_no_match_is_an_empty_findings_list_and_exit_0(tmp_path, capsys):
    _seed(tmp_path, _f("f1"))

    assert cmd_ledger_filter(tmp_path, tool="eslint", as_json=True) == 0
    assert capsys.readouterr() == (
        json.dumps({"schema_version": 1, "findings": []}, indent=2) + "\n", "")


def test_filter_refuses_a_bad_status_before_opening_the_ledger(tmp_path, capsys):
    assert cmd_ledger_filter(tmp_path, status="stale") == 3
    assert "unknown --status value 'stale'" in capsys.readouterr().err
    assert not (tmp_path / ".aramid" / "ledger.db").exists()


# ------------------------------------------- an evidenced close (FN-36) --

def _evidenced_close(fid, red_proof=None, via="cli"):
    return Event(EventType.FINDING_RESOLVED, "r2", "2026-09-14T01:00:00+00:00",
                 finding_id=fid,
                 payload={"auto_resolved": "evidenced_close", "commit": "c" * 40,
                          "test_argv": ["npx", "vitest", "run", "src/orders.test.ts",
                                        "-t", "routes CN"],
                          "test_rc": 0, "reason": "guard added in route()",
                          "head": "d" * 40, "red_proof": red_proof, "via": via})


def _append(root, *events):
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        for event in events:
            led.append(event)
    finally:
        led.close()


def test_show_prints_what_an_evidenced_close_rests_on(tmp_path, capsys):
    """The commit, who closed it and why, the test and the HEAD it passed
    at, and the red proof -- under the event that carries them, and under no
    other event."""
    _seed(tmp_path, _f("f1", tool="llm-review", rule="llm/logic"))
    _append(tmp_path, _evidenced_close(
        "f1", via="mcp",
        red_proof={"at": "head", "base": "b" * 40, "control_rc": 0, "pre_fix_rc": 1,
                   "backed_out": 3}))

    assert cmd_ledger_show(tmp_path, "f1") == 0
    out = capsys.readouterr().out
    assert out[out.index("status: "):] == (
        "status: fixed\n"
        "reason: None\n"
        "verdict_now: warn\n"
        "events:\n"
        "  2026-09-14T00:00:00+00:00  finding_detected  run=r1\n"
        "  2026-09-14T01:00:00+00:00  finding_resolved  run=r2\n"
        f"      closed as fixed in {'c' * 40} (mcp): guard added in route()\n"
        f"      test: npx vitest run src/orders.test.ts -t 'routes CN' -- exit 0 at "
        f"{'d' * 40}\n"
        f"      red proof: exit 1 with that commit backed out against {'b' * 40} -- 3 of "
        f"its path(s); its tests, the files it added and the files the command names "
        f"stayed\n")


def test_show_says_so_when_a_close_carried_no_red_proof(tmp_path, capsys):
    """A reviewer has to be able to tell the two kinds of close apart, so
    the missing proof is a line, not an absence."""
    _seed(tmp_path, _f("f1", tool="llm-review", rule="llm/logic"))
    _append(tmp_path, _evidenced_close("f1"))

    assert cmd_ledger_show(tmp_path, "f1") == 0
    assert capsys.readouterr().out.splitlines()[-3:] == [
        f"      closed as fixed in {'c' * 40} (cli): guard added in route()",
        f"      test: npx vitest run src/orders.test.ts -t 'routes CN' -- exit 0 at {'d' * 40}",
        "      red proof: not run"]


def test_show_says_when_the_red_proof_was_shown_at_the_fix_commit(tmp_path, capsys):
    """A different claim from a proof at HEAD: the test caught the bug as the
    code stood when it was fixed. The line says so, and why."""
    _seed(tmp_path, _f("f1", tool="llm-review", rule="llm/logic"))
    _append(tmp_path, _evidenced_close("f1", red_proof={
        "at": "commit", "base": "b" * 40, "control_rc": 0, "pre_fix_rc": 1,
        "backed_out": 2, "head_conflicts": 4, "brought": 1}))

    assert cmd_ledger_show(tmp_path, "f1") == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        f"      red proof at the fix commit (it can no longer be backed out of HEAD: 4 "
        f"file(s) in conflict): exit 1 with it backed out against {'b' * 40} -- 2 of its "
        f"path(s); 1 test file(s) brought in from HEAD")


def test_show_prints_red_proof_added_after_the_close(tmp_path, capsys):
    """Interop round 335 item 2 (operator decision 2026-11-23): the close
    keeps its "red proof: not run" -- history stays as it was -- and the
    event that added the proof prints what it rests on, under itself."""
    _seed(tmp_path, _f("f1", tool="llm-review", rule="llm/logic"))
    _append(tmp_path, _evidenced_close("f1"), Event(
        EventType("finding_red_proof_added"), "r3", "2026-09-14T02:00:00+00:00",
        finding_id="f1",
        payload={"commit": "c" * 40,
                 "test_argv": ["npx", "vitest", "run", "src/orders.test.ts", "-t", "routes CN"],
                 "test_rc": 0, "head": "e" * 40, "via": "cli", "reason": "proved later",
                 "red_proof": {"at": "head", "base": "b" * 40, "control_rc": 0,
                               "pre_fix_rc": 1, "backed_out": 3}}))

    assert cmd_ledger_show(tmp_path, "f1") == 0
    assert capsys.readouterr().out.splitlines()[-8:] == [
        "  2026-09-14T01:00:00+00:00  finding_resolved  run=r2",
        f"      closed as fixed in {'c' * 40} (cli): guard added in route()",
        f"      test: npx vitest run src/orders.test.ts -t 'routes CN' -- exit 0 at {'d' * 40}",
        "      red proof: not run",
        "  2026-09-14T02:00:00+00:00  finding_red_proof_added  run=r3",
        f"      red proof added to the close in {'c' * 40} (cli): proved later",
        f"      test: npx vitest run src/orders.test.ts -t 'routes CN' -- exit 0 at {'e' * 40}",
        f"      red proof: exit 1 with that commit backed out against {'b' * 40} -- 3 of its "
        f"path(s); its tests, the files it added and the files the command names stayed"]


def test_show_names_what_back_out_took_away_at_head(tmp_path, capsys):
    """Finding 49124609a4b7 (operator decision 2026-11-23): with --back-out
    the line said "the files it added ... stayed", untrue for the files named,
    and nothing said which went. Now it names them."""
    _seed(tmp_path, _f("f1", tool="llm-review", rule="llm/logic"))
    _append(tmp_path, _evidenced_close("f1", red_proof={
        "at": "head", "base": "b" * 40, "control_rc": 0, "pre_fix_rc": 1,
        "backed_out": 3, "back_out": ["migrations/053_guard.sql", "src/new_check.py"]}))

    assert cmd_ledger_show(tmp_path, "f1") == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        f"      red proof: exit 1 with that commit backed out against {'b' * 40} -- 3 of "
        f"its path(s), among them migrations/053_guard.sql, src/new_check.py, which it "
        f"added (--back-out); its tests, the other files it added and the files the "
        f"command names stayed")


def test_show_names_what_back_out_took_away_at_the_fix_commit(tmp_path, capsys):
    _seed(tmp_path, _f("f1", tool="llm-review", rule="llm/logic"))
    _append(tmp_path, _evidenced_close("f1", red_proof={
        "at": "commit", "base": "b" * 40, "control_rc": 0, "pre_fix_rc": 1,
        "backed_out": 2, "head_conflicts": 4, "brought": 1,
        "back_out": ["migrations/053_guard.sql"]}))

    assert cmd_ledger_show(tmp_path, "f1") == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        f"      red proof at the fix commit (it can no longer be backed out of HEAD: 4 "
        f"file(s) in conflict): exit 1 with it backed out against {'b' * 40} -- 2 of its "
        f"path(s), among them migrations/053_guard.sql, which it added (--back-out); 1 "
        f"test file(s) brought in from HEAD")


def test_show_adds_nothing_under_a_resolution_aramid_made_by_itself(tmp_path, capsys):
    _seed(tmp_path, _f("f1", tool="llm-review", rule="llm/logic"))
    _append(tmp_path, Event(EventType.FINDING_RESOLVED, "r2", "2026-09-14T01:00:00+00:00",
                            finding_id="f1", payload={"auto_resolved": "evidence_gone"}))

    assert cmd_ledger_show(tmp_path, "f1") == 0
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "  2026-09-14T00:00:00+00:00  finding_detected  run=r1",
        "  2026-09-14T01:00:00+00:00  finding_resolved  run=r2"]


def test_filter_json_names_the_resolver_on_a_resolved_row_and_null_elsewhere(tmp_path, capsys):
    """`fixed` reads the same whether aramid resolved the row or a person
    closed it on evidence; `resolved_by` tells them apart. A row its own tool
    stopped reporting names no resolver, so it reads null too."""
    _seed(tmp_path, _f("still_open"), _f("auto", file="b.py"),
          _f("closed", tool="llm-review", rule="llm/logic", file="c.py"),
          _f("closed_then_overridden", tool="llm-review", rule="llm/logic", file="d.py"),
          _f("closed_then_raised_again", tool="llm-review", rule="llm/logic", file="e.py"),
          _f("resolved_away", tool="llm-review", rule="llm/logic", file="f.py"))
    # a second run examines b.py and reports nothing: `auto` resolves
    _seed(tmp_path, at="2026-09-14T01:00:00+00:00", run="r2", files={"b.py"})
    _append(tmp_path,
            Event(EventType.FINDING_RESOLVED, "r2", "2026-09-14T01:00:00+00:00",
                  finding_id="resolved_away", payload={"auto_resolved": "evidence_gone"}),
            _evidenced_close("closed"),
            _evidenced_close("closed_then_overridden"),
            Event(EventType.FINDING_OVERRIDDEN, "r3", "2026-09-14T02:00:00+00:00",
                  finding_id="closed_then_overridden", payload={"reason": "ok"}),
            _evidenced_close("closed_then_raised_again"))
    _seed(tmp_path, _f("closed_then_raised_again", tool="llm-review", rule="llm/logic",
                       file="e.py"),
          at="2026-09-14T03:00:00+00:00", run="r4")

    assert cmd_ledger_filter(tmp_path, as_json=True) == 0
    rows = {r["id"]: (r["status"], r["resolved_by"])
            for r in json.loads(capsys.readouterr().out)["findings"]}
    assert rows == {
        "still_open": ("open", None),
        "auto": ("fixed", None),
        "resolved_away": ("fixed", "evidence_gone"),
        "closed": ("fixed", "evidenced_close"),
        "closed_then_overridden": ("overridden", None),
        "closed_then_raised_again": ("open", None)}
