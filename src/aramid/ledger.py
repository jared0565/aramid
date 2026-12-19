import contextlib
import json
import re
import sqlite3
from pathlib import Path

# Module scope, NOT a lazy import inside the one branch that uses it: an
# ImportError would then surface only on a ledger corrupt enough to make
# `resolve_departed` swallow something, i.e. exactly when the diagnostic is
# needed. Safe because `diagnostics` imports nothing but `sys` -- unlike
# `queue`, which imports Ledger from here and so must stay local (see
# `compact`).
from aramid import diagnostics, gitutil
# `departure` reads git (gitutil, toolpath, runners.base, proctree) and none of
# those import the ledger, so module scope is safe here too.
from aramid.departure import Departure
from aramid.models import Event, EventType, Finding

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events(
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  type TEXT NOT NULL, run_id TEXT NOT NULL, at TEXT NOT NULL,
  finding_id TEXT, payload TEXT NOT NULL DEFAULT '{}');
"""

# The on-disk shape of ledger.db, stamped in SQLite's `user_version` header
# (1.0 blocker API-4). 0 is every ledger written before 0.19.0: the same
# table, stamped 1 on its first open. A change to the table layout bumps it,
# and an aramid that meets a ledger stamped higher than it knows refuses it
# (LedgerTooNew) rather than read a layout it cannot parse or write rows the
# newer one cannot. A new EVENT KIND is not a layout change: a reader keeps a
# kind it does not know as an UnknownEventType (see `Ledger.events`), so a
# newer 1.x may add kinds -- provided an older reader that ignores them
# still errs toward caution. A kind that must not be ignored (one that
# revokes an override, reopens a finding or cancels a mark) bumps this
# instead: tests/unit/test_ledger_schema_version.py fails on every new
# EventType until one of the two is recorded there.
LEDGER_SCHEMA_VERSION = 1
# A literal, not a format: PRAGMA takes no bound parameter, and SQL built
# from values is the shape the SAST rules exist to flag. The version test
# reads the stamp back against LEDGER_SCHEMA_VERSION.
_STAMP_SQL = "PRAGMA user_version = 1"


class LedgerTooNew(RuntimeError):
    """ledger.db was stamped by an aramid newer than this one."""


class UnknownEventType(str):
    """An event kind this aramid does not know -- one a newer 1.x added.

    Kept IN `Ledger.events()`: autolearn's rollup cursor is a count of that
    list, so dropping the row would shift every position between versions.
    Matched by nothing -- neither `is` nor `==` any EventType member -- and
    its `.value` is its own raw text, which no member's value equals, so the
    materializers' `.value` comparisons pass over it."""

    @property
    def value(self) -> str:
        return str(self)


def _event_type(raw: str) -> EventType | UnknownEventType:
    try:
        return EventType(raw)
    except ValueError:
        return UnknownEventType(raw)


def _stamp(conn) -> None:
    conn.execute(_STAMP_SQL)
    conn.commit()


_SYNTHETIC_RE = re.compile(r"^<.*>$")


def _is_synthetic_path(file: str | None) -> bool:
    """True for a `<...>` label that stands in for a finding with no file.

    The tests runner reports every whole-suite finding against `<test-suite>`
    (runners/tests.py). It is not a path, so "does it still exist?" has no
    answer, and `_departed` must not invent one -- see the LANDMINE there.

    Matched by SHAPE, not by importing `_SUITE_FILE_MARKER`. Three reasons:
    `record_run` sees only a string and has no way to know which producer
    wrote it; a second synthetic marker inherits the guard rather than needing
    a second fix; and `ledger` importing a runner inverts the layering that
    `tests_gate` exists to respect ("no runner imports the ledger"). A real
    file honestly named `<x>` therefore never resolves via the departed route
    -- the safe direction, since it leaves the finding OPEN.
    `test_the_real_suite_marker_matches_the_synthetic_shape` pins the shape to
    the live constant so a rename cannot silently escape the guard.
    """
    return bool(file) and _SYNTHETIC_RE.match(file) is not None


def _resolved_root(root: Path | None) -> Path | None:
    """`root.resolve()`, or None if there is no root or it cannot be resolved.

    Split out so a caller checking many findings resolves the repo root ONCE.
    It was inside `_departed`, i.e. recomputed per finding, and on Windows
    `Path.resolve()` is a filesystem round trip -- measured at roughly half the
    0.8 ms each `_departed` call was costing. `resolve_departed` walks every
    open finding of a producer, so that was linear waste on every gate run.
    """
    if root is None:
        return None
    try:
        return root.resolve()
    except (OSError, ValueError):
        return None


def _departed(departure: Departure | None, file: str | None) -> bool:
    """True when `file` has left what the run certifies, by `departure`'s rule.

    FN-58 (channel round 325). Until 0.20.10 this asked the WORKING TREE
    (`(root / file).exists()`), so a file another branch added -- never in the
    checked-out tree -- read as departed, and pushing a sibling, or for
    runner rows committing on one, wrote every such row `fixed`. It now asks
    git: absent at every certified revision, and carried as its own content
    by no branch (`departure.Departure.gone`). An uncommitted deletion is
    therefore no departure either: what is not committed is not there.

    OPT-IN BY DESIGN: `departure` is None for every caller except the gate
    (which passes a root), so this returns False and behaviour is unchanged for
    them. That is not tidiness,
    it is a safety requirement -- `commands/init._scan_history` records
    HISTORICAL gitleaks findings from `git log --all`, whose paths are those of
    OLD commits and routinely do not exist at HEAD. Resolving on absence there
    would clear every historical secret the instant it was recorded.

    LANDMINE, and this docstring asserted the OPPOSITE until 2026-08-09. It
    claimed a path that "cannot even be tested (the `<test-suite>` marker is
    not a legal Windows filename) is reported as present, i.e. NOT departed",
    on the theory that the check would raise and hit the `except` below.
    MEASURED FALSE, and on both platforms:

        Path(r'F:\\Projects\\aramid') / '<test-suite>'   .resolve()  -> no raise
                                                          .exists()  -> False

    Non-strict `Path.resolve()` does not validate the name, and `.exists()`
    answers False for an illegal one rather than raising -- so this returned
    True and the marker read as DEPARTED. On Linux `<test-suite>` is simply a
    legal filename that does not exist: True again. The documented safety
    property held on no platform at all, and the consequence was live: whenever
    the tool clause let a suite finding through, `record_run` resolved it here
    -- BLOCK-tier -- without the `suite_completed` evidence that
    `tests_gate.auto_resolve_tests` requires before clearing one, and several
    steps before that resolver was consulted.

    MEASURED, not inferred. The two routes write different payloads, so
    aramid's own ledger can be asked directly: of 4 historical resolutions of
    whole-suite findings, 3 carry an EMPTY payload (this route) and 1 carries
    `auto_resolved: suite_completed_clean`. The single exception is the shape
    worth remembering -- it is a run where the tool clause DID stop
    `record_run`, leaving the finding open for the real resolver, which is
    exactly the protection this guard now provides unconditionally.

    Outcomes agreed with the correct ones only because `scope_tools` holds
    `Path(argv[0]).name` and aramid's own `[tests].command` makes that
    "python", so "the suite ran OK" and "python in scope_tools" are the same
    condition HERE; in a repo where those labels diverge, they are not.

    The property is now enforced rather than assumed, by `_is_synthetic_path`
    ahead of any other question. Do not replace that with a `try/except`
    around the lookup -- there is no exception to catch: git simply has no
    such path, which is the answer "absent".

    CONTAINMENT. A stored path that is absolute, on a drive, or climbs with
    `..` (`C:/Windows/win.ini`, `/etc/passwd`) names nothing in the repository,
    so git never has it and it would read as absent everywhere -- RESOLVING
    the finding. A path that was never inside the repository cannot have
    departed it: `departure.repo_path` refuses it first, the safe direction,
    and normalizes the rest (`src/../bad.py` IS `bad.py`, and is judged).
    Under the file-system rule this was a resolve()-and-contain check,
    measured on both forms above.

    A git that did not answer (`GitTimeout`, FN-17) is no answer either, and
    goes up: `record_run` reads it as "not departed", `resolve_departed`
    counts the row skipped, and the reader refuses every later question at
    once, so one timeout is paid per run.
    """
    if departure is None or not file or _is_synthetic_path(file):
        return False
    return departure.gone(file)


def note_yield(ledger, run_id: str, at: str, *, resolver: str, tool: str,
               considered: int, resolved: int, declined: int | None = None) -> None:
    """Record what a resolver LOOKED AT, alongside what it cleared.

    A resolution writes itself into the ledger; a non-resolution writes
    nothing, so the ledger cannot distinguish a resolver that examined a
    hundred candidates and declined them all from one that was never called.
    Those two want opposite responses, and four times in this repo the second
    masqueraded as the first -- `gap_addressed` at zero lifetime fires with
    eleven open mutation findings, because `[hooks].pre_push_match_ci` runs
    the shim with `--all` and every range-scoped resolver sat behind
    `if mode == "range"`. Nothing detected it. Nothing could.

    `considered` is the candidate set the resolver ACTUALLY WALKED after its
    own filters, not the open set: a resolver is not idle for declining to
    look at another producer's findings. `tool` is the producer whose findings
    it clears, so a reader can join a zero against that producer's volume --
    which is the whole discriminator, because zero-of-zero is honest and
    zero-of-eleven is a defect.

    EVERY INVOCATION EMITS, INCLUDING THE EARLY RETURNS. `resolve_departed`
    with `root=None`, `resolve_repaired` with no claimed ids, and
    `auto_resolve_tests` on an incomplete suite all clear nothing by design
    and all still say so. That is deliberate and load-bearing: it is what
    reserves "no event" for "was never called", and that is the only shape
    that catches a resolver switched off by its caller rather than broken in
    itself. Emitting only when there is something to report would make the
    detector blind to the exact bug it was built for.

    NEVER RAISES. Every resolver instrumented here documents that it does not
    raise into `run_gate`, and bookkeeping must not quietly withdraw that
    guarantee -- a diagnostic that can fail a push is worse than no
    diagnostic. A yield event lost to a broken ledger reads downstream as
    "not called", which is the safe direction: it over-reports rather than
    conceals.

    `declined` counts candidates the resolver matched and then deliberately
    REFUSED -- `gap_addressed` keeping open a survivor no drain can re-test.
    Without it a refusal reads as "matched nothing". Written only when the
    caller supplies it, so the key's absence means "not asked", not zero.
    """
    try:
        payload = {"resolver": resolver, "tool": tool,
                   "considered": int(considered), "resolved": int(resolved)}
        if declined is not None:
            payload["declined"] = int(declined)
        ledger.append(Event(EventType.RESOLVER_YIELD, run_id, at, payload=payload))
    except Exception:
        diagnostics.note_skipped(f"{resolver}-yield", 1, noun="record")


def resolve_departed(ledger, run_id: str, at: str, *, root, tool: str,
                     present_ids, revs: tuple[str, ...] = ("HEAD",),
                     pushed=()) -> list[str]:
    """Resolve one producer's open findings whose file has LEFT the repository.

    WHY PRODUCERS NEED THEIR OWN CALL. `record_run` already does this, but only
    after `rec["tool"] in scope_tools` -- and that set is
    `{r.tool for r in results if OK}`, i.e. runner labels taken from
    `Path(argv[0]).name`. The synchronous producers emit no RunnerResult at
    all, so `red-proof` and `tdd` can never appear there and the departed check
    was unreachable for them. Unlike a runner they have no second route either:
    `auto_resolve_red_proof` clears a finding only via `proven_red`, which
    requires a base-tree pytest run on a file that no longer exists to run it
    against. Their findings on a deleted file were IMMORTAL.

    Live instance in aramid's own ledger: `890d7493a3e3`, red-proof on
    `tests/unit/test_zz_ci_dump_rehearsal.py` -- committed in `2d7dfe51`,
    judged, then the push was blocked and the commit rewritten without that
    file. Open across every later run until it was closed by hand.

    OPT-IN, AND DELIBERATELY NOT A GLOBAL RULE IN `record_run`. Moving the
    check ahead of the tool gate would cover these two for free and was the
    first attempt; it also silently resolves every finding whose stored `file`
    is not a path -- `consumers/dast.py` writes `"GET /login"`, which does not
    exist, joins to `root/GET/login`, passes containment, and reads as gone.
    Opting in per producer keeps that impossible: a producer that does not call
    this keeps findings open, which is the safe direction.

    OPTED IN: `red-proof`, `tdd`, `mutation` -- see the tuple in
    `pipeline.run_gate`. A name qualifies only if its findings are anchored to
    a real repo-relative path, which is the whole admission criterion.

    NOT OPTED IN, and each for a reason worth re-checking rather than
    assuming:
      - `llm-review` needs nothing -- `auto_resolve_llm` fires when the stored
        evidence quote is gone by the same rule (FN-58), and deleting the file
        removes it.
      - `js-mutation` and `fuzz` now resolve through `resolve_repaired`
        instead, which was the right shape for them: they had no resolver of
        any kind, so a genuine FIX cleared nothing, and opting them in here
        would have fixed only the deletion half of that. They could still opt
        in -- both are anchored to real repo-relative paths -- but a departed
        file is a rare case next to a fixed one, and each addition here is a
        standing invitation to the `dast` mistake below.
      - `dast` must NEVER opt in: its `file` is a method+endpoint
        ("GET /login"), so departure is not a question that has an answer, and
        the string does not exist as a path -- it would read as departed and
        clear live security findings. It resolves via `resolve_repaired`, whose
        scope is endpoints that actually ANSWERED, which is a question its
        `file` can be asked.
      - `mutation-score` is synthesized at gate time from stored scores rather
        than persisted like the others; whether it holds resolvable open
        findings at all is unchecked, so it is deliberately uncharacterised
        rather than assumed safe.

    `present_ids` skips anything this run's producer re-fired, for the same
    reason `auto_resolve_red_proof` does: resolution runs after `record_run`,
    so a still-live finding is already re-detected and must not be resolved out
    from under itself. `root` None makes this a no-op, so a caller that has no
    repo to check cannot accidentally clear anything. Never raises.

    `revs` are the revisions the gate certifies (`pipeline._certified_revs`).
    Departure is asked of them and of the branches, never of the working tree
    (FN-58, channel round 325: a sibling branch's push cleared rows raised on
    another unmerged branch, whose file was never in the checked-out tree).

    COST, measured rather than assumed (Windows / CPython 3.14, red-proof rows,
    steady state with every file present at HEAD, five runs each, 2026-10-25).
    Two git processes per run that has a candidate -- `rev-parse`, then one
    `ls-tree` per certified revision -- and a set lookup per finding, so the
    size of the backlog hardly shows:

        10 open findings -> ~150 ms
      1000 open findings -> ~155 ms      (single runs up to ~680 ms: process start)

    Until FN-58 this asked the file system: 3.0 ms at 10, 120.5 ms at 1000.
    Content absent from every certified revision also costs the branch walk
    (`departure`'s docstring): 0.26 s for 10 deleted files with 50 stale
    branches, 11.7 s when those 50 are unmerged and inherit the files -- one
    `ls-tree` and one merge base per such tip, per call. Each resolver call
    builds its own reader, and a pre-push gate makes up to six: this one per
    opted-in producer (three), `auto_resolve_llm`, `line_departed`, and
    `record_run`'s departed clause; each walks only when it has such content.
    """
    base = _resolved_root(root)
    if base is None:
        note_yield(ledger, run_id, at, resolver="file_departed", tool=tool,
                   considered=0, resolved=0)
        return []                      # no repo to check -> clear nothing
    departure = Departure(base, revs, pushed)
    resolved: list[str] = []
    skipped = 0
    considered = 0
    for fid, rec in ledger.open_findings().items():
        if rec.get("tool") != tool or rec.get("status") not in RESOLVABLE_STATUSES \
           or fid in present_ids:
            continue
        considered += 1
        try:
            if _departed(departure, rec.get("file")):
                ledger.append(Event(EventType.FINDING_RESOLVED, run_id, at,
                                    finding_id=fid,
                                    payload=departed_payload(
                                        rec, {"auto_resolved": "file_departed"})))
                resolved.append(fid)
        except Exception:
            skipped += 1
            continue
    diagnostics.note_skipped(f"{tool}-departed-resolve", skipped)
    note_yield(ledger, run_id, at, resolver="file_departed", tool=tool,
               considered=considered, resolved=len(resolved))
    return resolved


def resolve_repaired(ledger, run_id: str, at: str, *, tool: str, reason: str,
                     ids, present_ids, examined=()) -> list[str]:
    """Resolve one producer's open findings that it has PROVED repaired.

    The counterpart to `resolve_departed`: a producer whose finding is
    genuinely fixed -- not deleted, fixed -- proving it directly. `record_run`
    cannot carry this (`scope_tools` holds runner labels from
    `Path(argv[0]).name`, and no consumer emits a RunnerResult), and
    `drain._consume_item` passes empty scopes on purpose.

    WHAT THIS IS *NOT*. `mutation_gate.auto_resolve_mutation` already resolves
    mutation findings at pre-push, and this does not replace it. That one is
    deliberately OPTIMISTIC -- it resolves on INTENT (the push touched the
    source, or added a test whose basename is `test_<module>.py`) so a dev who
    wrote the test is not blocked, and names the re-drain as its authoritative
    backstop. The backstop could only ever RE-REPORT; it had no way to confirm
    a repair. This is that missing half: resolution on PROOF, recorded as
    `mutant_killed` rather than `gap_addressed`.

    The gap between intent and proof is not theoretical. The module mapping
    matches only `test_<module>.py` / `<module>_test.py`, so tests added in any
    other file do not register -- `test_doctor_version_parsing.py`, closing two
    real gaps in `doctor._version_of`, resolved nothing. Proof does not care
    what the file is called.

    USED BY all four drain producers, each proving something different, and the
    differences are the interesting part:

      - `mutation` / `js-mutation` -- POSITIVE proof. The killed mutant's
        fingerprint IS the finding's id, so the claim needs no scope at all.
      - `fuzz` -- deterministic replay. `case_seed(file, func, i)` reruns
        exactly the corpus that found the crash, so for a function the driver
        actually CALLED, "no crash" is a re-examination. Scoped by the driver's
        `fuzzed` list, never by the targets it was asked to run.
      - `dast` -- complete re-scan. Every check family runs against one
        response, so absence means clean -- but only for endpoints that
        ANSWERED, which is why `probe_scoped` reports what it reached.

    The two shapes differ in where the evidence lives. Mutation names ids it
    disproved; fuzz and dast name ids inside a scope they completely
    re-examined and did not re-report. Both are honest, and both exclude
    anything re-fired this run -- in the consumer AND again through
    `present_ids` here, because a producer claiming repair for a finding it is
    reporting in the same breath is the worst failure available to it.

    POSITIVE ASSERTION, NOT INFERRED ABSENCE -- this is the whole reason it is
    safe where scope-based resolution is not. The drain refuses to resolve
    because it runs a narrow ruleset: semgrep's pack findings and its OWASP
    findings share a tool name, so "ran and didn't re-report" proves nothing.
    Here the producer hands over the exact fingerprints it RE-DERIVED and
    disproved. `consumers/mutation.py` re-mutates the same line with the same
    operator and computes the identical `compute_fingerprint(...)` the finding
    would carry (`_mutant_fp`, and `PIN_OCCURRENCE` makes both sides use
    occurrence 0); an id only appears in `killed_fps` when the suite actually
    failed on that mutant. Silence proves nothing here and is used for nothing.

    Consequently a producer that reports NOTHING resolves nothing -- the safe
    direction, and the same opt-in property `resolve_departed` has. The tool
    gate is redundant against the fingerprint, which already binds the tool
    name, but it is not redundant against a caller passing the wrong list.

    `present_ids` skips anything this run re-reported, for the reason
    `resolve_departed` documents: resolution runs after `record_run`, so a
    live finding has already been re-detected. Never raises; a malformed
    record is skipped and counted through `diagnostics`, not swallowed.
    """
    wanted = set(ids or ())
    # `examined` (consumers.base.Repaired.examined): what the producer READ
    # and could have proved -- the recorded survivors -- claimed or not. It
    # is counted, never resolved. Without it an empty claim yielded
    # `considered 0`, and a consumer's census could not tell a run that
    # looked and proved nothing from one that never ran (round 180).
    considered = len(wanted | set(examined or ()))
    if not wanted:
        note_yield(ledger, run_id, at, resolver=reason, tool=tool,
                   considered=considered, resolved=0)
        return []
    resolved: list[str] = []
    skipped = 0
    # Driven by the CLAIM, not by the ledger: a producer proves a bounded
    # handful of identities per run (mutation is capped at `max_mutants`)
    # while the open set is unbounded. Sorted so a run's resolution events
    # land in a stable order -- the ledger is append-only, and a diff of two
    # runs should show what changed, not how a dict happened to iterate.
    state = ledger.open_findings()
    for fid in sorted(wanted):
        if fid in present_ids:
            continue
        try:
            rec = state.get(fid)
            # `pending_retest` is the gate's optimistic resolve waiting for
            # exactly this proof; refusing it would make that state a dead end.
            if rec is None or rec.get("tool") != tool or rec.get("status") not in ("open", "pending_retest"):
                continue
            ledger.append(Event(EventType.FINDING_RESOLVED, run_id, at,
                                finding_id=fid,
                                payload={"auto_resolved": reason}))
            resolved.append(fid)
        except Exception:
            skipped += 1
            continue
    diagnostics.note_skipped(f"{tool}-repaired-resolve", skipped)
    # `wanted` plus `examined`, not the open set: this resolver is driven by
    # the producer's CLAIM (see above) over the recorded ids it READ, so what
    # it walked is what was claimed or examined. A claim that matches nothing
    # open is the interesting row -- a producer proving repairs the ledger has
    # no record of is as broken as one proving none.
    #
    # NOTE THE ASYMMETRY, because it changes who is at fault. Everywhere else
    # `considered` is counted AFTER the tool/status filter, so a low number
    # means the resolver saw little. Here it is counted BEFORE, so a high
    # `considered` with a zero `resolved` indicts the PRODUCER -- it proved
    # repairs for ids the ledger does not hold open, or examined survivors
    # and killed none -- not this function. The report grades that
    # combination as informational for exactly that reason.
    note_yield(ledger, run_id, at, resolver=reason, tool=tool,
               considered=considered, resolved=len(resolved))
    return resolved


# How far a rewritten line may have moved and still be the same site. The
# reporting case (round 135 s3) was 369 -> 383; a rewrite that grows a call
# into a `with` block moves the flagged line by the lines it added, not by
# hundreds. Same tool/rule/file alone is NOT enough: one site genuinely
# fixed and an unrelated one introduced elsewhere in the same file would
# otherwise read as a rewrite, which is the opposite lie.
_REWRITE_WINDOW = 40

# The statuses a run that examined a row's file and no longer found it
# resolves. `overridden` since channel round 363 (operator decision
# 2026-12-10): an acceptance is a judgement about specific code (ruling
# 2026-11-29), so once that code is gone the row closes by the same rule as
# an open one, and the identical line coming back is detected `open` again
# instead of returning silently accepted. Still-present overridden rows stay
# overridden (spec section 10 item 3).
RESOLVABLE_STATUSES = ("open", "overridden")


def departed_payload(rec: dict, payload: dict) -> dict:
    """`payload` for a resolution because the code is gone, marked
    `was: overridden` when the row was an accepted one (round 363), so the
    log tells a closed acceptance from a closed open finding. Every resolver
    of that kind uses it; the ones that close on proof do not widen."""
    if rec.get("status") == "overridden":
        return {**payload, "was": "overridden"}
    return payload


def _successors(state: dict, present: set[str], findings: list, new_ids: list[str]) -> dict[str, str]:
    """Map each open finding that vanished this run to the NEW finding that
    rewrote it: same tool, rule and file, within `_REWRITE_WINDOW` lines of
    its last recorded line, nearest first, each sibling claiming at most
    one. Ids hash content, so a rewrite always arrives as a new id beside
    an absent old one; without this pairing the old one is written `fixed`
    at exactly the moment the call is being rewritten."""
    fresh = [f for f in findings if f.id in set(new_ids)]
    vanished = [(fid, rec) for fid, rec in state.items()
                if rec.get("status") in RESOLVABLE_STATUSES and fid not in present]
    pairs = []
    for fid, rec in vanished:
        for f in fresh:
            if (f.tool, f.rule, f.file) != (rec.get("tool"), rec.get("rule"), rec.get("file")):
                continue
            old_line = rec.get("line")
            if not isinstance(old_line, int) or f.line is None:
                continue
            distance = abs(f.line - old_line)
            if distance <= _REWRITE_WINDOW:
                pairs.append((distance, fid, f.id))
    out: dict[str, str] = {}
    claimed: set[str] = set()
    for _, fid, new in sorted(pairs):
        if fid in out or new in claimed:
            continue
        out[fid] = new
        claimed.add(new)
    return out


def _detect_payload(f: Finding) -> dict:
    return {"tool": f.tool, "file": f.file, "rule": f.rule, "verdict": str(f.verdict),
            "severity": str(f.severity), "line": f.line, "message": f.message,
            "evidence": f.evidence, "historical": f.historical,
            "source": str(f.source), "confirmed": f.confirmed,
            "refuted": f.refuted}


def _materialize(events):
    state: dict[str, dict] = {}
    seen: set[str] = set()
    for e in events:
        if e.type.value == "finding_detected":
            seen.add(e.finding_id)
            state[e.finding_id] = {**e.payload,
                                   "status": "historical" if e.payload.get("historical") else "open"}
        elif e.type.value == "finding_resolved":
            if e.finding_id in state:
                successor = e.payload.get("superseded_by")
                if successor:
                    state[e.finding_id]["status"] = "superseded"
                    state[e.finding_id]["reason"] = f"rewritten -- superseded by {successor}"
                elif e.payload.get("pending_retest"):
                    # Written by the gate's optimistic resolve since the key
                    # existed; older `gap_addressed` events carry no key and
                    # keep reading `fixed` -- the log is append-only and those
                    # rows were never re-examined, which is exactly the fact
                    # this state exists to stop repeating.
                    state[e.finding_id]["status"] = "pending_retest"
                    state[e.finding_id]["reason"] = ("gap addressed by a push -- awaiting a "
                                                     "verified re-test")
                else:
                    state[e.finding_id]["status"] = "fixed"
                    # A resolution justifies itself by its own event
                    # (`auto_resolved` names the resolver; the log keeps
                    # it). The PREVIOUS transition's reason must not
                    # outlive it: "awaiting a verified re-test" beside
                    # `fixed` told a reader of the row alone that the
                    # re-test was still pending (interop round 206).
                    # Same rule as the override-invalidation branch
                    # below: removed, not left in place.
                    state[e.finding_id].pop("reason", None)
        elif e.type.value == "finding_overridden":
            if e.finding_id in state:
                state[e.finding_id]["status"] = "overridden"
                state[e.finding_id]["reason"] = e.payload.get("reason", "")
        elif e.type.value == "finding_rotated":
            if e.finding_id in state:
                state[e.finding_id]["status"] = "rotated"
        elif e.type.value == "finding_not_a_secret":
            if e.finding_id in state:
                state[e.finding_id]["status"] = "not_a_secret"
                state[e.finding_id]["reason"] = e.payload.get("reason", "")
        elif e.type.value == "finding_moved":
            # Line only. Never status, never tool/file/rule -- `file` and the
            # line's CONTENT are fingerprint ingredients, so a change to either
            # produces a different finding id and arrives here as a genuinely
            # new finding rather than as a move.
            if e.finding_id in state:
                state[e.finding_id]["line"] = e.payload.get("line")
        elif e.type.value == "finding_override_invalidated":
            # Back to open, for re-adjudication. `reason` is REMOVED rather
            # than left in place: it justified a suppression that no longer
            # binds, and a row reading status=open beside a live-looking
            # suppression reason invites every reader to conclude the
            # override still applies. Preserved under its own key so the
            # audit trail keeps it -- the ledger is append-only and the
            # original event is still there regardless.
            if e.finding_id in state:
                rec = state[e.finding_id]
                rec["status"] = "open"
                rec["invalidated_cause"] = e.payload.get("cause", "")
                if "reason" in rec:
                    rec["invalidated_override_reason"] = rec.pop("reason")
        elif e.type.value == "finding_unreachable":
            if e.finding_id in state:
                state[e.finding_id]["status"] = "unreachable"
                state[e.finding_id]["reason"] = e.payload.get("reason", "")
        elif e.type.value == "finding_out_of_scope":
            if e.finding_id in state:
                state[e.finding_id]["status"] = "out_of_scope"
                state[e.finding_id]["reason"] = e.payload.get("reason", "")
    return state, seen


class Ledger:
    def __init__(self, db_path: Path):
        # FN-24: when set, `record_run` holds each run's RUN_FINISHED back
        # for `finish_run` (or `finish_pending`) to write. Set by the one
        # caller that decides an exit code after recording -- `cmd_check`,
        # whose pre-push ratchet, ledger gates and fresh-ledger rule all run
        # after record_run and change what blocked. Every other ledger keeps
        # the row written at once.
        self.defer_finish = False
        self._unfinished: dict[str, tuple[str, dict]] = {}
        # `read_once`: how many of its blocks are open on this ledger, and
        # what the block's one read of the log returned (None: not read yet,
        # or dropped by a write through this ledger).
        self._read_once_open = 0
        self._held: list[Event] | None = None
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._c = sqlite3.connect(str(db_path))
        try:
            found = self._c.execute("PRAGMA user_version").fetchone()[0]
            if found > LEDGER_SCHEMA_VERSION:
                raise LedgerTooNew(
                    f"{db_path} was written by a newer aramid (ledger schema {found}; "
                    f"this one reads up to {LEDGER_SCHEMA_VERSION}) -- upgrade aramid "
                    f"to use it")
            self._c.execute("PRAGMA journal_mode=WAL")
            self._c.executescript(_SCHEMA)
            self._c.commit()
            if found < LEDGER_SCHEMA_VERSION:
                # The one write an open makes, once per ledger. Gates and
                # drains overlap, so a locked database here must not fail an
                # open that never used to write: the unstamped ledger reads
                # as schema 0 over identical tables, and the next open stamps.
                with contextlib.suppress(sqlite3.OperationalError):
                    _stamp(self._c)
        except BaseException:
            self._c.close()
            raise

    def append(self, event: Event) -> None:
        self._c.execute(
            "INSERT INTO events(type,run_id,at,finding_id,payload) VALUES(?,?,?,?,?)",
            (str(event.type), event.run_id, event.at, event.finding_id,
             json.dumps(event.payload)))
        self._c.commit()
        self._held = None       # a `read_once` block never hides this ledger's own write

    def events(self) -> list[Event]:
        if not self._read_once_open:
            return self._read_events()
        if self._held is None:
            self._held = self._read_events()
        return list(self._held)     # each caller its own list: one may sort or empty it

    def _read_events(self) -> list[Event]:
        rows = self._c.execute(
            "SELECT type,run_id,at,finding_id,payload FROM events ORDER BY seq").fetchall()
        return [Event(_event_type(t), r, a, fid, json.loads(p)) for t, r, a, fid, p in rows]

    @contextlib.contextmanager
    def read_once(self):
        """A block in which `events()` on this ledger reads the log one time.

        Every `events()` call in the block returns the events of its first
        read, each call in a list of its own. It is one picture of the log
        for one piece of work (the session-start hook's helpers ask for the
        log eight times): a row another process appends meanwhile is not seen
        until the block ends. A write through THIS ledger is never hidden:
        `append` and `compact` drop the picture, and the next call reads
        again. The events themselves are shared between the lists, so a
        caller treats them as read-only.

        Outside a block nothing is kept: the log is not append-only
        (`compact` deletes rows), and a picture with no end would hand a
        long-lived ledger events that are no longer true. A block inside a
        block adds nothing; the outermost one ends the picture, also when
        its body raises."""
        self._read_once_open += 1
        try:
            yield
        finally:
            self._read_once_open -= 1
            if not self._read_once_open:
                self._held = None

    def close(self): self._c.close()

    def open_findings(self) -> dict:
        state, _ = _materialize(self.events())
        return state

    def record_run(self, run_id, at, gate, scope_tools, scope_files, findings, *,
                   selected_tools: set[str] | None = None,
                   expected_tools: set[str] | None = None,
                   root: Path | None = None,
                   examined_by_tool: dict[str, set[str]] | None = None,
                   finished_at: str | None = None,
                   certified=None, refs_moved=None, head_at_exit: str | None = None,
                   degraded: dict[str, str] | None = None,
                   stalled: list[str] | None = None,
                   head: str | None = None,
                   revs: tuple[str, ...] | None = None, pushed=(),
                   still_found: frozenset[str] = frozenset(),
                   unvouched_files: frozenset[str] = frozenset()):
        state, seen = _materialize(self.events())
        present = {f.id for f in findings}
        payload = {"gate": gate, "tools": sorted(scope_tools)}
        if head is not None:
            # The commit these findings were derived AT -- a drain's item
            # head. Stamped on each detection too, so an open record can say
            # which changes postdate it: mutation_gate.auto_resolve_mutation
            # resolves only on changes after this head (2026-09-06: a push
            # carrying the very commit a drain had graded resolved that
            # drain's survivors on a test edit it had already run against).
            payload["head"] = head
        if selected_tools is not None:
            payload["selected"] = sorted(selected_tools)
        if certified is not None:
            # WHAT this pre-push run certified: the refs git handed the hook
            # (local ref + the sha git resolved BEFORE the hook), HEAD at
            # start, and whether the refs came from git's stdin at all.
            # Written only when supplied -- absent on older rows and on every
            # other gate -- because a reader must not confuse "not recorded"
            # with "certified nothing" (interop round 176; pushrefs).
            from aramid import pushrefs
            payload["refs"] = pushrefs.payload_refs(certified)
            payload["head_at_start"] = certified.head_at_start
            payload["hook"] = bool(certified.hook)
        if expected_tools is not None:
            # What THIS GATE should have run, as opposed to `selected` (the
            # union across every gate) and `tools` (what actually ran). The
            # three are genuinely different questions and the skip report needs
            # all of them: without `expected` it can only notice a tool that
            # ran once and stopped, never one that never started.
            #
            # Written only when the caller supplies it, so the key stays absent
            # rather than empty on any path that cannot compute it -- `status`
            # reads absent as "too old to record" and falls back, and empty as
            # a positive claim that nothing was expected.
            payload["expected"] = sorted(expected_tools)
        self.append(Event(EventType.RUN_STARTED, run_id, at, payload=payload))
        new_ids = []
        for f in findings:
            if f.id not in state or state[f.id]["status"] in ("fixed", "unreachable", "superseded", "out_of_scope", "pending_retest"):
                detect = _detect_payload(f)
                if head is not None:
                    detect["head"] = head
                self.append(Event(EventType.FINDING_DETECTED, run_id, at,
                                  finding_id=f.id, payload=detect))
            elif state[f.id].get("line") != f.line:
                # RE-ANCHOR. A finding that is merely still present gets no
                # detect event -- correct, since re-detecting would reset its
                # status -- so its recorded line was frozen at first sight and
                # drifted as the file changed around it. A consumer repo
                # auditing 26 findings had to match every one by content
                # because the numbers pointed at the wrong code.
                #
                # Guarded on an actual change, not emitted unconditionally:
                # this runs for every open finding on every gate run, so the
                # unguarded version trades a stale number for a ledger that
                # grows one row per finding per run.
                self.append(Event(EventType.FINDING_MOVED, run_id, at,
                                  finding_id=f.id, payload={"line": f.line}))
            if f.id not in seen:
                new_ids.append(f.id)
        successors = _successors(state, present, findings, new_ids)
        # The reader asks git nothing until a row needs it, so one per run costs
        # nothing up front (FN-58).
        departure = Departure(root, revs or ("HEAD",), pushed) if root is not None else None
        for fid, rec in state.items():
            # `still_found`: ids a scan of the whole file still finds where this
            # run's own scan read only a patch (pipeline._rescan_before_closing).
            # Present, so never resolved, and never detected, so they block
            # nothing the patch scan did not.
            if rec["status"] not in RESOLVABLE_STATUSES or fid in present or fid in still_found:
                continue
            # `unvouched_files`: files this run could hand no tool, by the name
            # a finding about one was recorded under (pipeline: a name that is
            # not valid UTF-8). No tool here looked, and no revision holds that
            # name, so the departed check below would read the file as gone and
            # close a secret that is still staged. Measured 2026-11-22.
            if rec.get("file") in unvouched_files:
                continue
            # THE TOOL GATE STAYS AHEAD OF THE DEPARTED CHECK. Considered
            # moving it (2026-08-09) so that producers absent from scope_tools
            # -- red-proof, tdd -- could resolve findings on deleted files, and
            # REVERTED before shipping. Doing so exposes every finding whose
            # stored `file` is not a repo-relative path at all, because
            # `_departed` answers "gone" for anything that does not exist (since
            # FN-58: anything git has at no certified revision and on no branch):
            #
            #     consumers/dast.py writes  file=f"{f.method} {f.path}"
            #     _departed(<a reader>, "GET /login")  ->  True
            #
            # It passes containment (it names root/GET/login) and every open
            # DAST finding would be written `fixed` on the next gate run -- a
            # false repair, of security findings, into an append-only audit
            # trail. That is the exact class this block exists to prevent.
            # `<test-suite>` was merely the instance we already knew about.
            #
            # A global departure rule is wrong in PRINCIPLE for such producers:
            # "has this file left the repo" is not a question you can ask about
            # an HTTP endpoint. So departure is opt-in per producer, via
            # `resolve_departed` below, and a producer that never opts in keeps
            # the safe behaviour by default. Fail-safe, rather than a denylist
            # of shapes that a new consumer must remember to join.
            if rec.get("tool") not in scope_tools:
                continue
            # `file in <what the tool examined>` is the ordinary route. The
            # second clause exists because every discovery path filters
            # `--diff-filter=ACMR` (gitutil) -- Deleted is excluded, since a
            # gone file cannot be linted -- so a deleted file is NEVER in
            # scope_files and its findings could never resolve. `git rm` a
            # file and its findings stayed open forever; repos accumulated one
            # immortal entry per file they ever deleted. It has to stay ahead
            # of the examination check too: nothing can examine a file that no
            # longer exists, so requiring examination would re-create exactly
            # that bug.
            #
            # EXAMINATION, not mere presence in the run's file set. A runner
            # reports `examined` for the files it can vouch for; absent from
            # the map means "could not report" and falls back to scope_files,
            # which is the pre-2026-08-06 behaviour. An EMPTY set is a
            # positive claim that nothing was looked at, and resolves nothing.
            # Without this, a runner whose own config excluded a file still
            # exited 0, landed in scope_tools, and its findings there were
            # recorded as FIXED -- a false repair written into an append-only
            # audit trail. Measured on ruff `--force-exclude`; the same shape
            # applies to .eslintignore and clippy exclusions.
            # INTERSECT, never replace. This read
            #     `rec["file"] in scope_files if tool_scope is None
            #      else rec["file"] in tool_scope`
            # so the moment a runner reported anything, the gate's own scope
            # stopped constraining resolution -- the same false-repair class
            # this block exists to prevent, reintroduced from the too-WIDE
            # side. Both this module's contract and the 0.1.0 changelog say
            # "resolution intersects against that"; the code did not.
            #
            # It bites WHOLE-PROJECT runners, which report far more than the
            # gate scoped: clippy's examined set is every `.rs` file cargo
            # compiled in the crate, tsc's `--listFiles` is the whole program.
            # A `range`-mode push touching one file compiles the crate, and
            # because cargo replays no diagnostic for files it did not
            # recompile, every open finding in an UNTOUCHED file was written
            # `fixed`. ruff never exposed it -- it is handed an explicit file
            # list, so its examined set cannot exceed the scope.
            tool_scope = (examined_by_tool or {}).get(rec.get("tool"))
            in_scope = (rec.get("file") in scope_files
                        and (tool_scope is None or rec.get("file") in tool_scope))
            # DEPARTED is asked of git, not the disk (FN-58): at pre-commit
            # `revs` is None and HEAD is what there is; at pre-push the
            # certified revisions. A plain commit on a sibling branch used to
            # clear the other branch's rows here, gitleaks's included.
            try:
                departed = not in_scope and _departed(departure, rec.get("file"))
            except gitutil.GitTimeout:
                departed = False           # no answer is not "gone" (FN-17)
            if in_scope or departed:
                payload = {}
                if fid in successors:
                    payload = {"auto_resolved": "rewritten", "superseded_by": successors[fid]}
                self.append(Event(EventType.FINDING_RESOLVED, run_id, at, finding_id=fid,
                                  payload=departed_payload(rec, payload)))
        # `at` is the run's IDENTITY stamp and every event in the run carries
        # it, so on its own RUN_FINISHED could not tell a ten-minute gate from
        # a one-second one (interop round 130 s3 -- the consumer had to read
        # a push log's mtimes instead). `finished_at` is a second clock read,
        # taken by the caller when the run's findings were recorded. Written
        # only when supplied, never copied from `at`: absent means 'too old
        # to have recorded it', which a reader must not confuse with zero.
        # A historical finding is non-blocking by this ledger's own contract
        # (init's full-history scan records secrets that never touch an exit
        # code), so it does not count here even though a secret's verdict is
        # BLOCK: `status` printed a consumer's three adjudicated history hits
        # as `3 blocking` beside a green gate (interop round 172 s3).
        finished = {"blocking": sum(1 for f in findings
                                    if str(f.verdict) == "block" and not f.historical)}
        if finished_at is not None:
            finished["finished_at"] = finished_at
        if refs_moved is not None:
            # Every certified ref re-resolved at exit; empty means none moved.
            # Same absent-vs-empty rule as `refs` on RUN_STARTED.
            from aramid import pushrefs
            finished["refs_moved"] = pushrefs.payload_moved(refs_moved)
        if head_at_exit is not None:
            finished["head_at_exit"] = head_at_exit
        if degraded is not None:
            # Which tools could not vouch for anything, and why:
            # {"gitleaks": "timeout after 120 s"}. `tools` on RUN_STARTED
            # lists only the tools that RAN, so a degraded one was simply
            # absent from the row and a reader could not tell "not selected"
            # from "selected and blew its budget" (2026-09-04, a refused
            # push). Empty means every selected tool ran; absent means an
            # aramid too old to record it.
            finished["degraded"] = dict(degraded)
        if stalled is not None:
            # The degraded tools the stall watchdog killed (0.20.4): no CPU
            # and no output for [timeouts].stall_s. Empty = none stalled;
            # absent = an aramid too old to know.
            finished["stalled"] = sorted(stalled)
        if self.defer_finish:
            self._unfinished[run_id] = (at, finished)
        else:
            self.append(Event(EventType.RUN_FINISHED, run_id, at, payload=finished))
        return new_ids

    def finish_run(self, run_id: str, *, blocking: int | None = None,
                   held: set[str] | frozenset[str] = frozenset()) -> bool:
        """Write a deferred run's RUN_FINISHED, with `blocking` replaced by
        the caller's count when given -- the findings that actually blocked,
        which record_run cannot know (FN-24). False, and nothing written,
        for a run that is not pending: never recorded, or already finished.

        `held`: the ids the pre-push ratchet escalated in a push it REFUSED
        (channel round 360; see `ratchet_held_ids`). Written only when there
        are some, so an absent key means "held nothing" -- every row an older
        aramid wrote reads that way, which is what it did."""
        pending = self._unfinished.pop(run_id, None)
        if pending is None:
            return False
        at, finished = pending
        if blocking is not None:
            finished = {**finished, "blocking": blocking}
        if held:
            finished = {**finished, "held": sorted(held)}
        self.append(Event(EventType.RUN_FINISHED, run_id, at, payload=finished))
        return True

    def ratchet_held_ids(self) -> set[str]:
        """The ids a refused pre-push held, that the ratchet still treats as
        new (channel round 360).

        `new_ids` alone made the ratchet one-shot: the refused push's own
        `record_run` recorded the finding, so an identical retry met it as
        known and let it through. A hold lasts until the finding is fixed and
        detected afresh (a later FINDING_DETECTED starts it over as a finding
        the ratchet judges by `new_ids` again) or a baseline accepts it
        (`rebaseline`). Accepting it with an override or a committed
        suppression needs nothing here: either makes the finding INFO, and the
        ratchet escalates WARN only.

        Ordered by event sequence, never by `at`: every event of a run carries
        the run's one `at`, and a linked worktree's first push writes its
        baseline BEFORE its RUN_FINISHED in the same run."""
        held: set[str] = set()
        for e in self.events():
            if e.type == EventType.FINDING_DETECTED and e.finding_id:
                held.discard(e.finding_id)
            elif e.type == EventType.BASELINE_SNAPSHOT:
                held -= set(e.payload.get("ids", []))
            elif e.type == EventType.RUN_FINISHED:
                held |= set(e.payload.get("held", []))
        return held

    def finish_pending(self) -> int:
        """Write every deferred run still pending, counted as record_run
        counted it. The crash path: a gate that dies between record_run and
        finish_run keeps the row it always had."""
        run_ids = list(self._unfinished)
        for run_id in run_ids:
            self.finish_run(run_id)
        return len(run_ids)

    def has_baseline(self) -> bool:
        return any(e.type == EventType.BASELINE_SNAPSHOT for e in self.events())

    def write_baseline(self, run_id, at, fingerprints: set[str]) -> None:
        self.append(Event(EventType.BASELINE_SNAPSHOT, run_id, at,
                          payload={"ids": sorted(fingerprints)}))

    def baseline_ids(self) -> set[str]:
        ids: set[str] = set()
        for e in self.events():
            if e.type == EventType.BASELINE_SNAPSHOT:
                ids = set(e.payload.get("ids", []))
        return ids

    def known_ids(self) -> set[str]:
        """Every finding id this ledger has ever recorded or baselined:
        the complement of `is_new`, taken once for a whole set."""
        _, seen = _materialize(self.events())
        return set(seen) | self.baseline_ids()

    def is_new(self, finding_id: str) -> bool:
        _, seen = _materialize(self.events())
        return finding_id not in self.baseline_ids() and finding_id not in seen

    def compact(self) -> int:
        # LANDMINE -- compact() is currently DEAD CODE (no src/ call sites).
        # Wiring it into a command must still coordinate one integration:
        # (1) autolearn.rollup cursors are event COUNTS: compacting shrinks
        #     the list below a stored cursor. rollup now SKIPS the fold on a
        #     shrunk ledger (no double-count) -- but its posteriors are then
        #     stale, so any wiring must rebuild the autolearn state
        #     (`aramid autolearn --rebuild`, cross-repo) in the same operation.
        # (2) give-up history is now preserved: every per-(consumer,item)
        #     CONSUMER_RUN_FINISHED row is kept (below), so
        #     consumers.base.prior_note_count (llm malformed / mutation
        #     baseline-failing counters) survives a compaction intact.
        # (3) the carried run is preserved too: the unqueued triage rows
        #     after the newest queued one are kept (below). Rows BEFORE it
        #     are dropped, which also resets triage's novelty signal
        #     (`queue.triaged_paths`) -- that was already so.
        # (4) ratchet holds ride RUN_FINISHED payloads (`held`, channel round
        #     360), and only the NEWEST RUN_FINISHED is kept (below): wiring
        #     this as it stands releases every hold, and the next identical
        #     retry of a refused push passes. Keep every RUN_FINISHED that
        #     carries a `held` id `ratchet_held_ids` still returns.
        rows = self._c.execute(
            "SELECT seq,type,finding_id,payload FROM events ORDER BY seq").fetchall()

        # Latest FINDING_DETECTED seq per finding — carries the tool/file/payload
        # that _materialize needs to resurrect the finding.
        last_detect: dict[str, int] = {}
        for seq, type_, finding_id, _payload in rows:
            if type_ == EventType.FINDING_DETECTED.value and finding_id:
                last_detect[finding_id] = seq

        # Latest terminal transition per finding, but only one that occurred
        # AFTER that finding's latest detect — anything before it would have
        # been overwritten by the re-detect and is redundant.
        terminal_types = {EventType.FINDING_RESOLVED.value,
                           EventType.FINDING_OVERRIDDEN.value,
                           EventType.FINDING_ROTATED.value,
                           EventType.FINDING_NOT_A_SECRET.value,
                           EventType.FINDING_UNREACHABLE.value}
        last_terminal: dict[str, int] = {}
        for seq, type_, finding_id, _payload in rows:
            if type_ in terminal_types and finding_id and finding_id in last_detect \
               and seq > last_detect[finding_id]:
                if finding_id not in last_terminal or seq > last_terminal[finding_id]:
                    last_terminal[finding_id] = seq

        # Latest FINDING_MOVED per finding, and only one after that finding's
        # latest detect -- a detect carries its own line, so any move before it
        # is already superseded. Keeping just the newest is sufficient because
        # the event is absolute (the current line), not a delta.
        last_moved: dict[str, int] = {}
        for seq, type_, finding_id, _payload in rows:
            if type_ == EventType.FINDING_MOVED.value and finding_id \
               and finding_id in last_detect and seq > last_detect[finding_id]:
                last_moved[finding_id] = seq

        keep = set(last_detect.values()) | set(last_terminal.values()) \
            | set(last_moved.values())
        for seq, type_, finding_id, _payload in rows:
            if type_ == EventType.BASELINE_SNAPSHOT.value:
                keep.add(seq)

        # --- Phase 2a events (spec section 4). Local import: queue.py already
        # imports Ledger from this module; importing at module scope would be
        # circular.
        from aramid.queue import QUEUED, materialize_queue

        # Read from the log, never from a `read_once` block's picture: an item
        # another process queued after that picture was taken would not be
        # in `queued_ids`, and its rows would be deleted below.
        full_events = self._read_events()
        queued_ids = {item.id for item in materialize_queue(full_events).values()
                      if item.state == QUEUED}
        queue_types = {EventType.QUEUE_ITEM_ADDED.value,
                       EventType.QUEUE_ITEM_COALESCED.value,
                       EventType.QUEUE_ITEM_DEFERRED.value,
                       EventType.QUEUE_ITEM_DRAINED.value,
                       EventType.QUEUE_ITEM_EXPIRED.value}
        latest_singleton: dict[str, int] = {}  # type -> newest seq
        # The carried run (aramid.carry) is read back from triage rows: the
        # commit in hand, then the row whose head is its base, until a row
        # that was queued. Every row after the newest queued one can still
        # be part of a run, so those are kept -- the newest 200, which is
        # far past any run the carry window allows.
        carried: list[int] = []
        for seq, type_, finding_id, _payload in rows:
            if type_ == EventType.TRIAGE_RECORDED.value:
                try:
                    was_queued = bool(json.loads(_payload).get("queued"))
                except (ValueError, TypeError, AttributeError):
                    was_queued = False
                if was_queued:
                    carried = []
                else:
                    carried.append(seq)
            if type_ in queue_types and finding_id in queued_ids:
                keep.add(seq)
            if type_ in (EventType.TRIAGE_RECORDED.value,
                         EventType.CONSUMER_RUN_FINISHED.value,
                         EventType.RUN_FINISHED.value):
                latest_singleton[type_] = seq
            if type_ == EventType.CONSUMER_RUN_FINISHED.value:
                # Give-up counters (consumers.base.prior_note_count) read every
                # per-(consumer,item) row, not just the newest -- preserve them
                # all, else llm/mutation give-up history silently resets.
                try:
                    pl = json.loads(_payload)
                except (ValueError, TypeError):
                    pl = {}
                if pl.get("consumer") and pl.get("item_id"):
                    keep.add(seq)
        keep.update(latest_singleton.values())
        keep.update(carried[-200:])

        to_delete = [seq for seq, _, _, _ in rows if seq not in keep]
        if to_delete:
            self._c.executemany("DELETE FROM events WHERE seq=?", [(s,) for s in to_delete])
            self._c.commit()
            self._held = None       # as in `append`: this ledger's own write is never hidden
        return len(to_delete)
