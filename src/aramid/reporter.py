"""reporter -- pure formatting of a `GateResult` into console text and JSON.

No side effects and no re-running of tools: everything rendered here comes
from the `GateResult` passed in (already produced by `pipeline.run_gate`)
and from read-only `Ledger` queries. In particular this module never reads
the wall clock -- see `_open_count_line` below for why the "aging" line is
a simple open-finding count rather than an "open > 30 days" figure.
"""
import dataclasses
import json

from aramid import pipeline
from aramid.fingerprint import normalize_path
from aramid.ledger import Ledger, _is_synthetic_path
from aramid.models import Finding, Gate, Verdict
from aramid.pipeline import GateResult

ROTATE_WARNING = "rotate the credential — deleting the line does not fix the leak"


def _secret_remedy(status: str | None, reason: str) -> list[str]:
    """What to do about a gitleaks finding, by what its ledger already says.

    A history-scan secret still in the tree blocks every whole-tree scan
    whatever the user has marked it: the mark lives in the gitignored ledger,
    never unblocks a gate, and CI has no ledger at all. "rotate the credential"
    under a finding the user judged a public id, or had already rotated, named
    the one step that does not help (FN-35, channel round 315). An unmarked
    finding keeps it: nobody has reviewed that one, and suggesting suppression
    there invites suppressing a real secret."""
    if status == "not_a_secret":
        why = f" ({reason})" if reason else ""
        which = "that reason" if reason else "a reason"
        return [f"marked not-a-secret in this ledger{why}: a local, reporting-only mark "
                "that never unblocks a gate.",
                "This gate found the value again; to stop it blocking here and in CI, add "
                f"this id to .aramid-suppressions.toml with {which}."]
    if status == "rotated":
        return ["marked rotated in this ledger: the old value is dead, but this gate found "
                "it again, so it keeps blocking here and in CI.",
                "Delete it from the file, or, if it must stay, add this id to "
                ".aramid-suppressions.toml with a reason."]
    return [ROTATE_WARNING]


def _render_finding(f: Finding, log_paths: dict | None = None, state: dict | None = None) -> str:
    # ASCII `--`, for the reason `ledger_cmd._render_row` is: a literal U+2014
    # goes out as the single byte 0x97 under a redirected stdout on Windows,
    # which is not valid UTF-8. `cli.main` now reconfigures the stream so this
    # is belt-and-braces rather than the fix, but there is no reason for a
    # separator to be non-ASCII and every other rendered line here already
    # uses `--`.
    line = f"  [{f.verdict.value.upper()}] {f.id} {f.tool}:{f.rule} {f.file}:{f.line} -- {f.message}"
    # INFO is what a committed suppression (or a WARN override) makes of a
    # finding: the team has judged it, and nothing is failing on it.
    if f.tool == "gitleaks" and f.verdict is not Verdict.INFO:
        rec = (state or {}).get(f.id) or {}
        for text in _secret_remedy(rec.get("status"), rec.get("reason") or ""):
            line += f"\n      {text}"
    # A `<...>` marker is not a location -- it is a label standing in for a
    # finding that has no file (`ledger._is_synthetic_path`, reused rather than
    # re-matched because its own docstring asks new consumers to inherit the
    # guard so a second marker never needs a second fix). For those, every
    # component of the printed line is a constant for the repo, so the line
    # discriminates nothing: which test failed lives only in the run log.
    #
    # Gated on a log this run actually wrote, never on a constructed path.
    # Consumer-produced findings (mutation, llm) have no RunnerResult and no
    # log, and naming a file that is not there would be the same defect this
    # fixes wearing a different costume.
    log = (log_paths or {}).get(f.tool)
    if log and _is_synthetic_path(f.file):
        line += f"\n      full output: {log}"
    return line


def _open_count_line(ledger: Ledger) -> str:
    # "Aging" per the brief would ideally be "N findings open > 30 days",
    # but that needs a detection timestamp compared against the current
    # wall clock. `Ledger.open_findings()` materializes finding state
    # (status, tool, file, ...) but does not carry the original
    # `finding_detected` event's `at` -- and `render_console` is deliberately
    # not handed a clock (pure formatting, spec-mandated no side effects).
    # Rather than reach for `datetime.now()` inside a module that must stay
    # deterministic given fixed inputs, we fall back to the brief's
    # documented alternative: a simple open-finding count.
    open_count = sum(1 for rec in ledger.open_findings().values() if rec.get("status") == "open")
    return f"{open_count} findings open in ledger"


def render_console(result: GateResult, ledger: Ledger) -> str:
    lines: list[str] = []

    # FIRST, above the findings. A reader who meets twenty blocking findings
    # before learning the scope changed spends that time hunting a regression
    # that did not happen -- which is exactly what it cost the repo that
    # reported this, mid-release, with the tag already cut.
    if getattr(result, "scope_widened", None):
        lines.append(f"note: {result.scope_widened}")

    new_findings = [f for f in result.findings if f.id in result.new_ids]
    baseline_findings = [f for f in result.findings if f.id not in result.new_ids]

    # A BLOCK verdict is the REASON the gate fails, so it is always named --
    # being un-new is not a reason to hide it. Collapsing these into
    # "(+N baseline findings)" meant a blocked push printed a count and
    # nothing else, leaving `--json` as the only way to learn the cause:
    #
    #     (+7 baseline findings)
    #     45 findings open in ledger
    #     error: failed to push some refs to '...'
    #
    # The WARN half stays collapsed; the point is the cause of the failure,
    # not printing everything.
    still_blocking = [f for f in baseline_findings if f.verdict is Verdict.BLOCK]
    quiet_baseline = [f for f in baseline_findings if f.verdict is not Verdict.BLOCK]

    # Read only when a secret is shown: what the user has marked it decides
    # the remedy printed under it (`_secret_remedy`).
    state = (ledger.open_findings()
             if any(f.tool == "gitleaks" for f in new_findings + still_blocking) else {})
    if new_findings:
        lines.append(f"NEW findings ({len(new_findings)}):")
        for f in new_findings:
            lines.append(_render_finding(f, result.log_paths, state))
        # WHY some of them block (interop round 357). The ratchet turns a new
        # WARN into a BLOCK after the ledger has stored it as `warn`, so the
        # console said [BLOCK] with nothing telling "fix the vulnerability"
        # from "you added a warning" -- and `aramid override`, which accepts
        # exactly these, was named nowhere. `--json` has said it since rounds
        # 149/150 (`escalated_by_ratchet`).
        escalated = set(getattr(result, "ratchet_escalated", ()) or ())
        # Not the ones a fresh ledger's first push waved through: they are
        # printed [BLOCK] and block nothing, and stderr has said why.
        escalated -= set(getattr(result, "grandfathered", ()) or ())
        raised = [f.id for f in new_findings if f.id in escalated]
        if raised:
            one = len(raised) == 1
            lines.append(
                f"  {len(raised)} of these {'is' if one else 'are'} WARN tier and "
                f"{'blocks' if one else 'block'} only because {'it is' if one else 'they are'} "
                f"new (the pre-push no-new-warnings ratchet): {', '.join(raised)}. "
                f"Fix {'it' if one else 'them'}, or accept {'it' if one else 'one'} with "
                "`aramid override <id> --reason \"...\"` (machine-local) or an entry in "
                ".aramid-suppressions.toml (committed).")
    if still_blocking:
        lines.append(f"STILL BLOCKING ({len(still_blocking)}) -- seen before, "
                     "and still failing this gate:")
        for f in still_blocking:
            lines.append(_render_finding(f, result.log_paths, state))
        # A HELD escalation (channel round 360): a WARN the ratchet refused an
        # earlier push for, held so an identical retry is refused too. Not new
        # any more, so it lands here -- where a bare [BLOCK] on a WARN-tier
        # finding would say neither why it blocks nor that retrying is futile.
        escalated = set(getattr(result, "ratchet_escalated", ()) or ())
        held = [f.id for f in still_blocking if f.id in escalated]
        if held:
            one = len(held) == 1
            lines.append(
                f"  {len(held)} of these {'is' if one else 'are'} WARN tier and still "
                f"{'blocks' if one else 'block'} because an earlier push was refused for "
                f"{'it' if one else 'them'} (the pre-push ratchet holds a new warning until "
                f"it is fixed or accepted, so a retry is refused too): {', '.join(held)}. "
                f"Fix {'it' if one else 'them'}, or accept {'it' if one else 'one'} with "
                "`aramid override <id> --reason \"...\"` (machine-local) or an entry in "
                ".aramid-suppressions.toml (committed).")
    if quiet_baseline:
        lines.append(f"(+{len(quiet_baseline)} baseline findings)")
    if not result.findings:
        lines.append("no findings")
        # A clean commit gate is not a clean gate: semgrep and the suite run
        # at pre-push only. Round 357: this line was reported as a clean gate
        # and the push was refused minutes later. On its own line, so the
        # first still reads `no findings` to anything matching it.
        commit_tier = set(pipeline.GATE_RUNNER_KEYS[Gate.PRE_COMMIT])
        if (getattr(result, "gate", None) == Gate.PRE_COMMIT
                and not commit_tier & {"semgrep", "tests"}):
            lines.append("  (commit-tier checks only: semgrep and the test suite did "
                         "not run here; the pre-push gate runs them)")

    if result.degraded:
        lines.append("skipped (degraded tools):")
        # The reason beside the name: `gitleaks (timeout after 120 s)`. A
        # name alone told a reader whose push was refused nothing about
        # which budget was blown, and the tool's log was empty too.
        reasons = getattr(result, "degraded_reasons", None) or {}
        for tool in result.degraded:
            why = reasons.get(tool)
            lines.append(f"  - {tool} ({why})" if why else f"  - {tool}")
        accepted = getattr(result, "accepted_reason", None)
        if accepted:
            # A pass with a skipped tool is not a clean pass: say who
            # accepted it, why, and where that is recorded.
            lines.append(f"degraded, ACCEPTED: {accepted} "
                         f"(recorded in the ledger as infrastructure_bypass)")

    # The rule id printed above is aramid's CANONICAL one -- deliberately
    # stripped of semgrep's config-path prefix so it is identical in every
    # checkout. That is what makes it safe to commit in block_rules.toml and a
    # suppressions file, and also what makes it useless to paste into
    # semgrep's own `# nosemgrep:`, which matches the un-stripped id. A repo
    # wrote 20 markers with the printed id and every one silently did nothing.
    if any(f.tool == "semgrep" for f in result.findings):
        lines.append(
            "to suppress a semgrep finding: add it to "
            ".aramid-suppressions.toml (reviewed, committed, binds by finding "
            "id, identical in every clone).")
        lines.append(
            "  `# nosemgrep: <the rule id above>` will NOT match -- semgrep "
            "namespaces ids by config path and this ruleset ships inside the "
            "installed package, so the id it matches contains an absolute "
            "path. A bare `# nosemgrep` does work, but silences every rule "
            "on that line.")

    lines.append(_open_count_line(ledger))

    for record in result.stale_overrides:
        # Named by REACH, not by tier. These used to read "(WARN)" and
        # "(BLOCK)", which stopped being true when the committed file went
        # tier-agnostic (design doc section 6 amendment, 2026-08-09) -- the
        # file is now the correct answer at either tier, and it is the only
        # one of the two a teammate ever sees.
        routes = ("(WARN only, machine-local) or an entry in .aramid-suppressions.toml "
                  "(any tier, committed)")
        # A record goes stale when the line it accepted is edited: the id is a
        # hash of that line, so the finding comes back under a new one. The
        # command has to name the NEW id -- overriding the dead one accepts
        # nothing (round 357 met `aramid override <old id>` here). With two
        # candidates none is named as the replacement: one may be a second
        # use nobody accepted.
        heirs = [f for f in result.findings
                 if f.tool == record.tool and f.rule == record.rule
                 and normalize_path(f.file) == normalize_path(record.path)]
        if len(heirs) == 1:
            lines.append(
                f"stale override {record.id} -- the line it accepted changed. This run's "
                f"finding for the same rule in {record.path} is {heirs[0].id} "
                f"(line {heirs[0].line}): read it, then re-affirm with "
                f"`aramid override {heirs[0].id} --reason` {routes}")
        elif heirs:
            named = ", ".join(f"{f.id} (line {f.line})" for f in heirs)
            lines.append(
                f"stale override {record.id} -- the line it accepted changed. This run has "
                f"{len(heirs)} findings for the same rule in {record.path}: {named}. Read "
                f"each, then re-affirm the one it covered with `aramid override <id> "
                f"--reason` {routes}")
        else:
            lines.append(
                f"stale override {record.id} -- re-affirm it: "
                f"`aramid override {record.id} --reason` {routes}")

    # A count only, never a `shown` event: the gate is the cheapest surface
    # and must stay so. The full lines live in the session-start hook and
    # `aramid status`.
    pending = getattr(result, "fleet_notices_pending", None)
    if getattr(result, "fleet_trailer", False) and pending:
        lines.append(f"aramid: {pending} fleet notice(s) pending -- see `aramid notices`")

    return "\n".join(lines)


# The shape version of `check --json` (1.0 blocker API-3).
# Bumped only by a change an existing reader could trip on -- a key removed,
# renamed or retyped; adding a key is not one. Each `--json` document is
# versioned on its own, so one command's change never moves another's.
JSON_SCHEMA_VERSION = 1


def render_json(result: GateResult) -> str:
    # Finding.evidence is already redacted by the normalizer -- this is pure
    # dataclass->dict serialization, nothing here adds raw material back in.
    # WHY a finding is BLOCK, not only that it is. The no-new-warnings ratchet
    # escalates a brand-new WARN to BLOCK, so `verdict` alone covers two
    # conditions with opposite remedies: an intrinsic BLOCK is a security
    # finding to fix, a ratchet escalation is a new warning, held by every
    # later push once one is refused for it (channel round 360) until it is
    # fixed, accepted or rebaselined. A consumer scripting this
    # output read the second as the first and nearly reported that a deliberate
    # WARN-tier rule decision had failed.
    #
    # `new_ids` was already here and is NOT sufficient to derive this: a
    # brand-new finding can be BLOCK on its own merits, and telling the two
    # apart otherwise means reimplementing the ratchet's exemption list.
    #
    # Both keys are always present. An absent key means an aramid too old to
    # record provenance; `false` means it looked -- the same absent-vs-empty
    # contract as `tools` below.
    escalated = set(getattr(result, "ratchet_escalated", ()) or ())

    def _finding(f) -> dict:
        d = dataclasses.asdict(f)
        was = f.id in escalated
        d["escalated_by_ratchet"] = was
        d["verdict_before_ratchet"] = "warn" if was else d.get("verdict")
        return d

    payload = {
        "schema_version": JSON_SCHEMA_VERSION,
        "exit_code": result.exit_code,
        "findings": [_finding(f) for f in result.findings],
        "degraded": list(result.degraded),
        # Why each degraded tool degraded, keyed like `degraded`. Always
        # present; empty means nothing degraded.
        "degraded_reasons": dict(getattr(result, "degraded_reasons", None) or {}),
        # Non-None when the run's degradation was ACCEPTED (exit 0 with an
        # `infrastructure_bypass` row): a CI reader must not take that 0
        # for a clean run.
        "accepted_reason": getattr(result, "accepted_reason", None),
        # Certified refs that moved while the gate ran (pre-push; interop
        # round 176). Always present: empty means the gate looked and nothing
        # moved, absent means an aramid too old to certify.
        "refs_moved": [dataclasses.asdict(m) for m in getattr(result, "refs_moved", ()) or ()],
        "new_ids": list(result.new_ids),
        "stale_overrides": [dataclasses.asdict(s) for s in result.stale_overrides],
        # Always present, even when empty: an ABSENT key means an aramid old
        # enough not to record provenance, an EMPTY one means it looked and
        # found nothing. A consumer diffing two runs has to tell those apart.
        "tools": dict(getattr(result, "tool_provenance", {}) or {}),
        # WHAT RAN, as opposed to `tools` above, which is WHICH BINARY backed
        # the keys that have one. They are not the same question and the
        # provenance map is not a superset: the `tests` slot has no executable
        # named `tests`, so it never appears there however well it ran.
        #
        # Added because a consumer read `tools` as the answer to "did the suite
        # run in this gate?", got two entries where the ledger recorded three,
        # and reasoned from an undercount. Additive on purpose -- renaming
        # `tools` would break anyone already reading the provenance map.
        "tools_ran": sorted(getattr(result, "tools_ran", ()) or ()),
        # null on an ordinary delta scan; a sentence when this run covered more
        # than the delta. A consumer diffing finding counts between two runs
        # cannot otherwise tell a regression from a scope change.
        "scope_widened": getattr(result, "scope_widened", None),
        # Both always present. `true` + a non-empty list means the fresh-ledger
        # rule downgraded this run's exit and these are the ratchet-escalated
        # ids it waved through; a CI checkout that gitignores `.aramid/` is a
        # fresh ledger EVERY run, so a step reading rc alone never sees the
        # ratchet bite (interop rounds 149 s3 / 150). Absent means an aramid
        # too old to record it.
        "fresh_ledger_baseline": bool(getattr(result, "fresh_ledger_baseline", False)),
        "grandfathered": sorted(getattr(result, "grandfathered", ()) or ()),
        # Both always present (interop round 155 s3). `run_id` matches the
        # ledger's `run_started` when `recorded` is true; when false the run
        # was `check --no-record` -- a real report against a snapshot, with
        # no ledger row, and this is the only place a saved copy can say so.
        "run_id": str(getattr(result, "run_id", "") or ""),
        "recorded": bool(getattr(result, "recorded", True)),
        # Always present: an int is a real count (0 = none pending), null
        # means the notices store could not be read. Absent means an aramid
        # too old to have a fleet.
        "fleet_notices_pending": getattr(result, "fleet_notices_pending", None),
    }
    return json.dumps(payload, indent=2)
