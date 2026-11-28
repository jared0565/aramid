import json

from aramid import reporter
from aramid.ledger import Ledger
from aramid.models import Event, EventType, Finding, Gate, Severity, Verdict
from aramid.pipeline import GateResult
from aramid.policy import OverrideRecord


def _f(fid, tool="ruff", rule="S102", verdict=Verdict.WARN, file="a.py", line=1):
    return Finding(fid, tool, rule, "high", Severity.HIGH, verdict,
                    file, line, "m", "e", Gate.PRE_PUSH)


# ------------------------------------- how to suppress a semgrep finding ----
# A downstream repo wrote 20 `# nosemgrep: <id>` markers using the rule id
# aramid prints, and every one of them silently failed to match. semgrep
# namespaces rule ids by CONFIG PATH, and aramid's ruleset ships inside the
# installed package -- so the id semgrep matches against is
# `C.Users.<username>.AppData...owasp-top-ten.a03-injection.python-sqli...`,
# which is machine-specific and cannot be committed.
#
# aramid's own `_canonical_rule_id` strips that prefix so ids are stable across
# checkouts -- which is right, and is exactly what makes the printed id
# unusable in semgrep's own suppression syntax. Printing an id that looks
# copy-pasteable and is not is the failure here.


def test_a_semgrep_finding_says_how_to_actually_suppress_it(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(
        exit_code=1,
        findings=[_f("sg1", tool="semgrep",
                     rule="owasp-top-ten.a03-injection.python-sqli-string-concat",
                     verdict=Verdict.BLOCK)],
        degraded=[], new_ids=["sg1"], stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert ".aramid-suppressions.toml" in out, \
        "the portable, reviewable route has to be named"
    assert "# nosemgrep" in out, \
        "the route they will reach for first has to be addressed, not ignored"
    ledger.close()


def test_the_nosemgrep_hint_is_absent_when_no_semgrep_finding_fired(tmp_path):
    """Control. Without this the assertions above pass on a banner printed
    unconditionally, which would be noise on every ruff-only run."""
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(exit_code=1, findings=[_f("r1", verdict=Verdict.BLOCK)],
                         degraded=[], new_ids=["r1"], stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "# nosemgrep" not in out
    ledger.close()


# ---------------------------------------------- NEW-first + baseline collapse

def test_new_findings_render_before_collapsed_baseline(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    findings = [
        _f("base1", verdict=Verdict.WARN),
        _f("base2", verdict=Verdict.WARN, file="b.py"),
        _f("new1", verdict=Verdict.BLOCK, file="c.py"),
    ]
    result = GateResult(exit_code=1, findings=findings, degraded=[], new_ids=["new1"],
                         stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "new1" in out
    assert "(+2 baseline findings)" in out
    assert out.index("new1") < out.index("(+2 baseline findings)")
    ledger.close()


def test_blocking_baseline_finding_is_named_not_just_counted(tmp_path):
    """A BLOCK verdict is the REASON the gate fails, so it must be named even
    when it is not new.

    Before this, a blocking finding that was not first-seen-this-run got
    collapsed into `(+N baseline findings)`, so the gate exited 1 having
    printed nothing but a count -- `--json` was the only way to learn what
    blocked. Hit for real while pushing a release tag: the whole output was

        (+7 baseline findings)
        45 findings open in ledger
        error: failed to push some refs to '...'
    """
    ledger = Ledger(tmp_path / "l.db")
    findings = [
        _f("warn1", verdict=Verdict.WARN),
        _f("blk1", tool="tests", rule="tests-failed", verdict=Verdict.BLOCK,
           file="<test-suite>", line=0),
    ]
    result = GateResult(exit_code=1, findings=findings, degraded=[], new_ids=[],
                        stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "blk1" in out, f"the blocking finding was never named:\n{out}"
    assert "tests-failed" in out
    # the WARN one stays collapsed -- this is not a licence to print everything
    assert "warn1" not in out
    assert "(+1 baseline findings)" in out
    ledger.close()


def test_gate_that_blocks_never_renders_only_a_count(tmp_path):
    """The invariant behind the test above, stated directly: if anything in the
    result blocks, the rendered text must contain that finding's id. A future
    refactor that reintroduces the collapse fails here."""
    ledger = Ledger(tmp_path / "l.db")
    for new_ids in ([], ["blk1"]):          # blocking, new and not-new alike
        result = GateResult(exit_code=1, findings=[_f("blk1", verdict=Verdict.BLOCK)],
                            degraded=[], new_ids=new_ids, stale_overrides=[], run_id="r1")
        out = reporter.render_console(result, ledger)
        assert "blk1" in out, f"new_ids={new_ids} rendered no cause:\n{out}"
    ledger.close()


# ------------------------------------------------------- secret rotate line --

def test_secret_finding_shows_rotate_warning(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    findings = [_f("sec1", tool="gitleaks", rule="aws-key", verdict=Verdict.BLOCK)]
    result = GateResult(exit_code=1, findings=findings, degraded=[], new_ids=["sec1"],
                         stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "rotate the credential — deleting the line does not fix the leak" in out
    ledger.close()


def test_non_secret_finding_has_no_rotate_warning(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    findings = [_f("new1", tool="ruff", verdict=Verdict.BLOCK)]
    result = GateResult(exit_code=1, findings=findings, degraded=[], new_ids=["new1"],
                         stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "rotate the credential" not in out
    ledger.close()


# FN-35 (channel round 315): a history-scan secret still in the tree blocks a
# whole-tree scan whatever the user has marked it -- a ledger mark is local and
# never unblocks a gate, and CI has no ledger. The remedy printed under it must
# follow the mark: "rotate the credential" told a user who had judged it a public
# id, or had already rotated it, to do the one thing that does not help.

def _adjudicated(tmp_path, status, reason):
    ledger = Ledger(tmp_path / "l.db")
    ledger.record_run("r0", "t0", "historical-scan", {"gitleaks"}, set(), [
        Finding("sec1", "gitleaks", "generic-api-key", "high", Severity.HIGH, Verdict.BLOCK,
                "wrangler.toml", 17, "m", "e", Gate.ALL, historical=True)])
    kind = {"not_a_secret": EventType.FINDING_NOT_A_SECRET,
            "rotated": EventType.FINDING_ROTATED}.get(status)
    if kind is not None:
        ledger.append(Event(kind, "r1", "t1", finding_id="sec1", payload={"reason": reason}))
    return ledger


def _remedy_lines(tmp_path, status, reason="public client id"):
    ledger = _adjudicated(tmp_path, status, reason)
    result = GateResult(exit_code=1, findings=[_f("sec1", tool="gitleaks", rule="generic-api-key",
                                                  verdict=Verdict.BLOCK, file="wrangler.toml",
                                                  line=39)],
                        degraded=[], new_ids=[], stale_overrides=[], run_id="r2")
    lines = reporter.render_console(result, ledger).splitlines()
    ledger.close()
    i = next(n for n, line in enumerate(lines) if "sec1" in line)
    return lines[i + 1:i + 3]


def test_a_not_a_secret_finding_names_the_remedy_that_unblocks_it(tmp_path):
    assert _remedy_lines(tmp_path, "not_a_secret") == [
        "      marked not-a-secret in this ledger (public client id): a local, reporting-only "
        "mark that never unblocks a gate.",
        "      This gate found the value again; to stop it blocking here and in CI, add this "
        "id to .aramid-suppressions.toml with that reason.",
    ]


def test_a_not_a_secret_finding_with_no_recorded_reason_asks_for_one(tmp_path):
    assert _remedy_lines(tmp_path, "not_a_secret", reason="") == [
        "      marked not-a-secret in this ledger: a local, reporting-only mark that never "
        "unblocks a gate.",
        "      This gate found the value again; to stop it blocking here and in CI, add this "
        "id to .aramid-suppressions.toml with a reason.",
    ]


def test_a_rotated_finding_says_the_dead_value_can_go(tmp_path):
    assert _remedy_lines(tmp_path, "rotated") == [
        "      marked rotated in this ledger: the old value is dead, but this gate found it "
        "again, so it keeps blocking here and in CI.",
        "      Delete it from the file, or, if it must stay, add this id to "
        ".aramid-suppressions.toml with a reason.",
    ]


def test_a_suppressed_secret_gets_no_rotate_line(tmp_path):
    """INFO is what a committed .aramid-suppressions.toml entry (or a WARN
    override) makes of a finding: the team has judged it, and the gate is not
    failing on it. Measured on a fresh clone with the entry committed: rc 0,
    the finding printed as [INFO] -- under "rotate the credential"."""
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(exit_code=0, findings=[_f("sec1", tool="gitleaks", verdict=Verdict.INFO)],
                        degraded=[], new_ids=["sec1"], stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "sec1" in out
    assert "rotate the credential" not in out
    ledger.close()


def test_an_unmarked_history_finding_still_says_rotate(tmp_path):
    # Nobody has reviewed it: suggesting suppression here would invite
    # suppressing a real secret.
    assert _remedy_lines(tmp_path, "historical")[0] == (
        "      rotate the credential — deleting the line does not fix the leak")


# --------------------------------------------------------- stale overrides ---

def test_stale_override_renders_reaffirm_line(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    stale = [OverrideRecord(id="stale1", tool="ruff", rule="S102", path="a.py", reason="was fine")]
    result = GateResult(exit_code=0, findings=[], degraded=[], new_ids=[],
                         stale_overrides=stale, run_id="r1")

    out = reporter.render_console(result, ledger)

    # The tier tags this line used to carry -- "(WARN)" on the ledger route,
    # "(BLOCK)" on the file -- became wrong when the committed file went
    # tier-agnostic: the file is now the right answer at EITHER tier, and it
    # is the only one a teammate ever sees. The routes differ in reach, so
    # that is what the line names.
    assert ("stale override stale1 -- re-affirm it: `aramid override stale1 --reason` "
            "(WARN only, machine-local) or an entry in .aramid-suppressions.toml "
            "(any tier, committed)") in out
    ledger.close()


def test_no_stale_overrides_renders_no_reaffirm_line(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(exit_code=0, findings=[], degraded=[], new_ids=[],
                         stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "stale override" not in out
    ledger.close()


# -------------------------------------------------------------- degraded ----

def test_degraded_tools_listed_as_skips(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(exit_code=2, findings=[], degraded=["semgrep", "tests"], new_ids=[],
                         stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "semgrep" in out
    assert "tests" in out
    ledger.close()


# ---------------------------------------------------------------- aging -----

def test_open_count_line_reflects_ledger_state(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    ledger.record_run("r0", "t0", "pre-push", {"ruff"}, {"a.py", "b.py"},
                       [_f("id1"), _f("id2", file="b.py")])
    result = GateResult(exit_code=0, findings=[], degraded=[], new_ids=[],
                         stale_overrides=[], run_id="r1")

    out = reporter.render_console(result, ledger)

    assert "2 findings open" in out
    ledger.close()


# ------------------------------------------------------------- render_json --

def test_render_json_is_valid_and_shape_matches():
    findings = [_f("new1", tool="ruff", verdict=Verdict.BLOCK)]
    stale = [OverrideRecord(id="stale1", tool="ruff", rule="S102", path="a.py", reason="r")]
    result = GateResult(exit_code=1, findings=findings, degraded=["semgrep"], new_ids=["new1"],
                         stale_overrides=stale, run_id="r1")

    out = reporter.render_json(result)
    parsed = json.loads(out)

    assert parsed["exit_code"] == 1
    assert parsed["degraded"] == ["semgrep"]
    assert parsed["new_ids"] == ["new1"]
    assert len(parsed["findings"]) == 1
    assert parsed["findings"][0]["id"] == "new1"
    assert len(parsed["stale_overrides"]) == 1
    assert parsed["stale_overrides"][0]["id"] == "stale1"


def test_render_json_leads_with_its_schema_version():
    """1.0 API-3: every `--json` document says which shape it is, first,
    so a reader can refuse a shape it does not know instead of guessing."""
    out = reporter.render_json(GateResult(exit_code=0, findings=[], degraded=[],
                                          new_ids=[], stale_overrides=[], run_id="r1"))

    assert list(json.loads(out))[0] == "schema_version"
    assert json.loads(out)["schema_version"] == reporter.JSON_SCHEMA_VERSION == 1
    # Two-space indent, the form every other `--json` document prints.
    assert out == json.dumps(json.loads(out), indent=2)
    # The run it reports, so a saved copy can be matched to its ledger row.
    assert json.loads(out)["run_id"] == "r1"


def test_render_json_names_the_grandfathered_ids_sorted():
    """The fresh-ledger rule's waved-through ids reach the report, sorted --
    a CI checkout is a fresh ledger every run, so this list is the only
    place a reader learns the ratchet did not bite."""
    result = GateResult(exit_code=0, findings=[], degraded=[], new_ids=[],
                        stale_overrides=[], run_id="r1",
                        fresh_ledger_baseline=True, grandfathered=("b2", "a1"))

    parsed = json.loads(reporter.render_json(result))

    assert parsed["fresh_ledger_baseline"] is True
    assert parsed["grandfathered"] == ["a1", "b2"]


def test_render_json_never_contains_raw_secret():
    # Finding.evidence is already-redacted (normalizer's job) -- reporter must
    # not reintroduce raw material; simulate a redacted evidence string and
    # prove the literal raw secret it stood for is nowhere in the JSON.
    raw_secret = "AKIA1234567890AB"
    redacted_evidence = f"AK{chr(0x2026)}AB"
    findings = [Finding("sec1", "gitleaks", "aws-key", "high", Severity.HIGH, Verdict.BLOCK,
                         "a.py", 1, "found a key", redacted_evidence, Gate.PRE_COMMIT)]
    result = GateResult(exit_code=1, findings=findings, degraded=[], new_ids=["sec1"],
                         stale_overrides=[], run_id="r1")

    out = reporter.render_json(result)

    assert raw_secret not in out
    # json.dumps escapes non-ASCII by default (ensure_ascii=True), so the
    # redacted evidence's "…" appears as a \uXXXX escape in the raw text --
    # assert on the round-tripped value, not a literal substring of `out`.
    parsed = json.loads(out)
    assert parsed["findings"][0]["evidence"] == redacted_evidence


# ------------------------- intrinsic BLOCK vs ratchet-escalated WARN (R69) ---
# A consumer scripting `check --json` read `verdict: block` for a rule we
# deliberately shipped as WARN, and came within one step of reporting that the
# tier decision had failed. Neither value was wrong: `pipeline.run_gate` calls
# `record_run` BEFORE the no-new-warnings ratchet and the ratchet then rebinds
# `findings`, so the ledger holds the intrinsic verdict and `--json` reports the
# effective one for this push. Both computed in the same run -- which is why the
# consumer measured the disagreement at FIRST detection, where staleness cannot
# reach.
#
# The defect is that one word covers two conditions demanding opposite
# responses: an intrinsic BLOCK means fix the security issue; a ratchet
# escalation means you added a new warning, and it stops escalating once the
# finding is no longer new. aramid knew this -- it is written down in
# tests/integration/test_gates_end_to_end.py as "an artifact of the ratchet" --
# but only ever in a place no consumer would read.

def test_json_marks_a_ratchet_escalated_finding_as_such():
    findings = [_f("newwarn", verdict=Verdict.BLOCK)]
    result = GateResult(exit_code=1, findings=findings, degraded=[],
                         new_ids=["newwarn"], stale_overrides=[], run_id="r1",
                         ratchet_escalated=("newwarn",))

    parsed = json.loads(reporter.render_json(result))
    f = parsed["findings"][0]

    assert f["verdict"] == "block", "the effective verdict for this push is unchanged"
    assert f["escalated_by_ratchet"] is True
    assert f["verdict_before_ratchet"] == "warn", \
        "the intrinsic verdict must be recoverable without knowing the ratchet rule"


def test_json_does_not_mark_an_intrinsic_block():
    """The control, and the whole point. If every BLOCK were labelled, the
    label would carry no information -- a consumer still could not tell a
    security finding from a new-warning escalation."""
    findings = [_f("realblock", verdict=Verdict.BLOCK)]
    result = GateResult(exit_code=1, findings=findings, degraded=[],
                         new_ids=["realblock"], stale_overrides=[], run_id="r1",
                         ratchet_escalated=())

    f = json.loads(reporter.render_json(result))["findings"][0]

    assert f["verdict"] == "block"
    assert f["escalated_by_ratchet"] is False
    assert f["verdict_before_ratchet"] == "block"


def test_json_ratchet_field_is_present_even_when_nothing_escalated():
    """Absent-vs-empty, the distinction this whole exchange has been about. A
    missing key means an aramid too old to record it; `false` means it looked
    and this finding was not escalated."""
    result = GateResult(exit_code=0, findings=[_f("w", verdict=Verdict.WARN)],
                         degraded=[], new_ids=[], stale_overrides=[], run_id="r1")

    f = json.loads(reporter.render_json(result))["findings"][0]

    assert "escalated_by_ratchet" in f
    assert f["escalated_by_ratchet"] is False


# ---------------------------------- a finding whose location is a marker ----
# A downstream repo hit `[BLOCK] <id> python.exe:tests-failed <test-suite>:0`
# and had nowhere to go from it. Reported in interop round 92.
#
# Every component of that line is a constant for a repo: the tool, the rule,
# the synthetic `<test-suite>` path, line 0, and the fixed message. Which test
# failed is nowhere in it -- it is in `.aramid/logs/<tool>-<run_id>.log`, 15KB
# of pytest output, which the reporter never mentioned. The one line an
# operator is shown at the moment they are blocked carried no discriminating
# information and no pointer to any.
#
# The fingerprint staying stable is deliberate and is NOT what these pin: "the
# suite is failing" should stay one persistent item rather than churning a new
# id every run. What was wrong is that the output invited reading a constant
# identity as "this same failure recurred" while naming nothing to look at.


def test_a_finding_on_a_synthetic_marker_points_at_its_log(tmp_path):
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(
        exit_code=1,
        findings=[_f("suite1", tool="python.exe", rule="tests-failed",
                     verdict=Verdict.BLOCK, file="<test-suite>", line=0)],
        degraded=[], new_ids=[], stale_overrides=[], run_id="r1",
        log_paths={"python.exe": ".aramid/logs/python.exe-r1.log"})

    out = reporter.render_console(result, ledger)

    assert ".aramid/logs/python.exe-r1.log" in out, \
        "the only place the failing test name exists must be named"
    ledger.close()


def test_a_finding_with_a_real_path_is_not_cluttered_with_a_log_pointer(tmp_path):
    """The pointer is for findings whose location cannot discriminate. A ruff
    finding already says `a.py:1`; appending a log path to every one of those
    would be noise, and noise is what stops people reading the output at all.
    """
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(
        exit_code=1, findings=[_f("r1", tool="ruff", file="a.py", line=1)],
        degraded=[], new_ids=["r1"], stale_overrides=[], run_id="r1",
        log_paths={"ruff": ".aramid/logs/ruff-r1.log"})

    out = reporter.render_console(result, ledger)

    assert ".aramid/logs" not in out, out
    ledger.close()


def test_no_log_pointer_is_invented_when_no_log_was_written(tmp_path):
    """The defect being fixed is a line that points at nothing. Naming a path
    that does not exist would reintroduce it in a new costume, so the pointer
    is driven by the logs the run ACTUALLY wrote -- consumer-produced findings
    (mutation, llm) have no RunnerResult and therefore no log.
    """
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(
        exit_code=1,
        findings=[_f("m1", tool="mutation", rule="survived",
                     verdict=Verdict.BLOCK, file="<mutation>", line=0)],
        degraded=[], new_ids=[], stale_overrides=[], run_id="r1",
        log_paths={})

    out = reporter.render_console(result, ledger)

    assert ".aramid/logs" not in out, out
    ledger.close()


# ------------------------------------------- a degraded tool names its reason ----

def test_degraded_tools_render_their_reason(tmp_path):
    """`skipped (degraded tools): gitleaks` was the whole story of a refused
    push; the reason (a blown 120 s budget) was recorded nowhere. The console
    and the JSON both carry it now; a result built without one still lists."""
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(exit_code=2, findings=[], degraded=["gitleaks", "semgrep"], new_ids=[],
                        stale_overrides=[], run_id="r1",
                        degraded_reasons={"gitleaks": "timeout after 120 s"})

    out = reporter.render_console(result, ledger)

    assert "  - gitleaks (timeout after 120 s)\n" in out, out
    assert "  - semgrep\n" in out, out
    assert json.loads(reporter.render_json(result))["degraded_reasons"] == {
        "gitleaks": "timeout after 120 s"}
    ledger.close()


def test_an_accepted_degradation_says_so(tmp_path):
    """`--accept-degraded` / `ARAMID_ACCEPT_DEGRADED` turns a degraded run
    into a pass with a ledger-logged reason; the console and the JSON both
    carry the reason, so a pass with a skipped BLOCK-tier tool is never
    mistaken for a clean one."""
    ledger = Ledger(tmp_path / "l.db")
    result = GateResult(exit_code=0, findings=[], degraded=["gitleaks"], new_ids=[],
                        stale_overrides=[], run_id="r1",
                        degraded_reasons={"gitleaks": "timeout after 120 s"},
                        accepted_reason="fixed in a3f53c9, unreleased")

    out = reporter.render_console(result, ledger)

    assert "degraded, ACCEPTED: fixed in a3f53c9, unreleased" in out, out
    assert "infrastructure_bypass" in out, "the reader is told where the acceptance is recorded"
    assert json.loads(reporter.render_json(result))["accepted_reason"] == "fixed in a3f53c9, unreleased"
    ledger.close()


# ------------------------------------------- interop round 357 (2026-11-28) ---
# A consumer accepted a semgrep finding, edited the statement, and met three
# things in the console: a stale line whose command named the DEAD id, a
# `[BLOCK]` on a finding the ledger stored as `warn` with advice naming only
# the suppressions file, and -- on the commit before -- a bare `no findings`
# from a gate that had not run semgrep at all.

def _rendered(tmp_path, **kw):
    ledger = Ledger(tmp_path / "l.db")
    base = dict(exit_code=0, findings=[], degraded=[], new_ids=[], stale_overrides=[],
                run_id="r1")
    out = reporter.render_console(GateResult(**{**base, **kw}), ledger)
    ledger.close()
    return out.splitlines()


def test_a_stale_override_names_the_finding_that_replaced_it(tmp_path):
    # Breaks if the stale line goes back to printing `aramid override <old id>`
    # when this run holds the finding the edit produced: overriding a dead id
    # accepts nothing.
    stale = [OverrideRecord(id="old1", tool="semgrep", rule="r.fn", path="s/t.mjs",
                            reason="reads our own file")]
    new = _f("new1", tool="semgrep", rule="r.fn", verdict=Verdict.BLOCK, file="s/t.mjs", line=44)
    lines = _rendered(tmp_path, exit_code=1, findings=[new], new_ids=["new1"],
                      stale_overrides=stale)
    assert ("stale override old1 -- the line it accepted changed. This run's finding for "
            "the same rule in s/t.mjs is new1 (line 44): read it, then re-affirm with "
            "`aramid override new1 --reason` (WARN only, machine-local) or an entry in "
            ".aramid-suppressions.toml (any tier, committed)") in lines


def test_a_stale_override_with_two_candidates_names_both_and_no_command(tmp_path):
    # Breaks if the line picks one of two findings as "the" replacement: with
    # two, one may be a second use nobody accepted.
    stale = [OverrideRecord(id="old1", tool="semgrep", rule="r.fn", path="s/t.mjs", reason="x")]
    found = [_f("new1", tool="semgrep", rule="r.fn", file="s/t.mjs", line=44),
             _f("new2", tool="semgrep", rule="r.fn", file="s/t.mjs", line=60),
             _f("other", tool="semgrep", rule="r.fn", file="s/u.mjs", line=3)]
    lines = _rendered(tmp_path, findings=found, new_ids=["new1", "new2", "other"],
                      stale_overrides=stale)
    assert ("stale override old1 -- the line it accepted changed. This run has 2 findings "
            "for the same rule in s/t.mjs: new1 (line 44), new2 (line 60). Read each, then "
            "re-affirm the one it covered with `aramid override <id> --reason` (WARN only, "
            "machine-local) or an entry in .aramid-suppressions.toml (any tier, "
            "committed)") in lines


def test_a_ratchet_escalated_new_finding_is_named_as_warn_tier(tmp_path):
    # Breaks if the console prints an escalated WARN as a bare [BLOCK] again:
    # the reader cannot tell "fix the vulnerability" from "you added a warning".
    found = [_f("esc1", tool="semgrep", rule="r.fn", verdict=Verdict.BLOCK),
             _f("real1", tool="gitleaks", rule="k", verdict=Verdict.BLOCK)]
    lines = _rendered(tmp_path, exit_code=1, findings=found, new_ids=["esc1", "real1"],
                      ratchet_escalated=("esc1",))
    assert ("  1 of these is WARN tier and blocks only because it is new (the pre-push "
            "no-new-warnings ratchet): esc1. Fix it, or accept it with `aramid override "
            "<id> --reason \"...\"` (machine-local) or an entry in "
            ".aramid-suppressions.toml (committed).") in lines
    assert lines.index("NEW findings (2):") < next(
        i for i, ln in enumerate(lines) if ln.startswith("  1 of these is WARN tier"))


def test_two_escalated_findings_are_counted_in_the_plural(tmp_path):
    found = [_f("esc1", verdict=Verdict.BLOCK), _f("esc2", verdict=Verdict.BLOCK)]
    lines = _rendered(tmp_path, exit_code=1, findings=found, new_ids=["esc1", "esc2"],
                      ratchet_escalated=("esc1", "esc2"))
    assert any(ln.startswith("  2 of these are WARN tier and block only because they are "
                             "new (the pre-push no-new-warnings ratchet): esc1, esc2. Fix "
                             "them, or accept one with `aramid override <id>")
               for ln in lines), lines


def test_no_ratchet_note_without_an_escalation(tmp_path):
    # Breaks if an intrinsic BLOCK is told it can be overridden.
    lines = _rendered(tmp_path, exit_code=1, findings=[_f("real1", verdict=Verdict.BLOCK)],
                      new_ids=["real1"])
    assert not any("WARN tier" in ln for ln in lines), lines


def test_a_clean_commit_tier_run_says_what_it_did_not_run(tmp_path):
    # Breaks if `no findings` from the commit gate reads as a clean gate again:
    # semgrep and the suite run at pre-push, and that push was then refused.
    lines = _rendered(tmp_path, gate="pre-commit",
                      tools_ran=("gitleaks", "gitleaks-inline", "ruff", "shadow"))
    at = lines.index("no findings")
    assert lines[at + 1] == ("  (commit-tier checks only: semgrep and the test suite did "
                             "not run here; the pre-push gate runs them)")


def test_a_clean_push_tier_run_adds_nothing_to_no_findings(tmp_path):
    # Breaks if the note is printed for a gate that did run them.
    lines = _rendered(tmp_path, gate="pre-push", tools_ran=("gitleaks", "ruff", "semgrep"))
    assert "no findings" in lines and not any("commit-tier" in ln for ln in lines)


def test_a_run_that_names_no_gate_adds_nothing_to_no_findings(tmp_path):
    # Breaks if a result with no `gate` (an older caller, a hand-built result)
    # is read as "the commit tier".
    lines = _rendered(tmp_path)
    assert "no findings" in lines and not any("commit-tier" in ln for ln in lines)


def test_a_finding_the_fresh_ledger_waved_through_is_not_said_to_block(tmp_path):
    # Breaks if the ratchet note claims a block on a first push that passed:
    # the fresh-ledger rule grandfathers exactly the escalated findings.
    lines = _rendered(tmp_path, findings=[_f("esc1", verdict=Verdict.BLOCK)],
                      new_ids=["esc1"], ratchet_escalated=("esc1",),
                      fresh_ledger_baseline=True, grandfathered=("esc1",))
    assert not any("WARN tier" in ln for ln in lines), lines
