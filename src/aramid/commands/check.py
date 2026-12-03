"""check -- thin wrapper over aramid.pipeline.run_gate: load config, open the
ledger, run the gate, render, and translate the result into a process exit
code. This is what the installed git hook shims invoke directly
(`<interp> -m aramid check --gate <gate>`) and what CI calls over the whole
tree, as the two steps the user guide's section 10 gives: `--all --strict
--json`, then `--gate pre-push --all --strict --json`. (The bare `--strict
--json` scans the STAGED files, and a CI checkout has none: FN-32.)

Fresh-clone rule (design doc section 3, "Fresh clone / empty ledger"): the
no-new-warnings ratchet (aramid.pipeline's PRE_PUSH-only WARN->BLOCK
escalation, `run_gate`'s `if gate is Gate.PRE_PUSH: findings = [...]` step)
keys off `Ledger.record_run`'s "seen before" set, which -- on a literal
empty ledger -- is empty for every single finding, so EVERY WARN finding
looks "new" and gets escalated to BLOCK on the very first run. Unhandled,
that would block the first push of any freshly cloned repo on legacy
findings it never introduced. This module is where that gap-closing DECISION
lives (aramid.pipeline, an already-built/tested M5 module, stays behavior-
neutral here -- it only gained one additive, read-only `GateResult` field,
`degraded_block_tier`, so this module could reuse its own computation
verbatim instead of re-deriving a divergent copy; see (b) below): when
`not ledger.has_baseline()` at gate=pre-push, this writes a baseline from
the findings just computed and, if the ONLY reason `exit_code` came back 1
is the ratchet's own escalation, downgrades to 0/2.

`run_gate` has TWO independent routes to `exit_code == 1` (pipeline.py's
`block_findings` branch vs. its `policy.escalate_degraded` branch), so
"the ratchet's own escalation was the only reason" requires checking BOTH:
  (a) a genuine BLOCK-tier finding (gitleaks secret, armed semgrep, failing
      tests, critical CVE, armed+confirmed+critical LLM finding) --
      `_has_genuine_block` re-derives each still-BLOCK finding's pre-ratchet
      verdict via `policy.classify`, the same pure classifier `run_gate`
      itself uses -- EXCEPT source=LLM findings, which are genuine-by-source
      directly, bypassing classify (which always returns WARN for
      "llm-review" by design, so it structurally can't see an LLM BLOCK;
      see `_has_genuine_block`'s own docstring, task-13b).
  (b) a degraded BLOCK-tier tool (gitleaks/semgrep/tests -- `run_gate`'s own
      `degraded_block_tier` local, now exposed on `GateResult` and read back
      here verbatim via `result.degraded_block_tier`) at pre-push. This
      route USUALLY produces zero Finding objects (the tool never ran, so
      it never emitted anything to classify) -- it would be invisible to a
      findings-only check on its own. [Updated, MUST FIX 2 whole-branch
      review] Not always, though: a dual-suite `tests-tool-missing`
      finding (runners/tests.py) CAN reach exit_code==1 via this same
      route despite being a real Finding, because `run_gate`'s BLOCK-
      gating check excludes that one rule by name (it only ever explains
      a degradation `degraded_block_tier` already carries). Harmless
      either way for the logic below: (a) above's own `classify()`
      re-check independently also calls that finding genuine (policy.py's
      dedicated `tests-tool-missing` branch is an unconditional BLOCK), so
      (a) and (b) agree on the outcome even in the case where both are
      technically true at once. Deliberately NOT re-derived from
      `result.degraded` (tool NAMES, from `RunnerResult.tool`) intersected
      against `pipeline.BLOCK_TIER_KEYS` (registry KEYS): those two can
      diverge -- e.g. the "tests" registry key can produce a RunnerResult
      with `.tool == "pytest"` when the pytest binary itself is missing
      (runners/tests.py's `run_pytest` -> `run_subprocess`), which would
      never name-match "tests" in BLOCK_TIER_KEYS even though it IS the
      BLOCK-tier "tests" slot degrading -- reading the already-computed
      boolean straight off `GateResult` sidesteps that divergence entirely.
      It can only have produced exit_code==1 without `accept_degraded`,
      because `run_gate` takes its `accept_degraded` branch instead whenever
      `accept_degraded` is supplied (that branch never returns 1) -- so no
      separate accept_degraded check is needed here.
EITHER (a) or (b) is treated as a genuine block and is NEVER downgraded --
only suppresses the ratchet's own WARN->BLOCK contribution.

Deliberately scoped to gate=pre-push only, matching the design doc's own
wording ("the first PRE-PUSH run auto-baselines"): pre-commit has no
ratchet escalation at all (only PRE_PUSH triggers it in run_gate), so a
fresh ledger's pre-commit exit code is already correct as computed by
run_gate -- and writing a narrow staged-only baseline from a pre-commit run
would corrupt the LATER pre-push's own fresh-clone handling (that pre-push
scan would then see its own legacy findings as "not in that narrow
baseline" and re-trigger a false block).
"""
import contextlib
import dataclasses
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from aramid import __version__
from aramid import config as config_mod
from aramid import fleet
from aramid import gitutil
from aramid import pipeline
from aramid import policy
from aramid import pushrefs
from aramid import reporter
from aramid.commands import override as override_cmd
from aramid.ledger import Ledger
from aramid.models import Gate, Source, Verdict


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _has_genuine_block(result, cfg) -> bool:
    """True iff `exit_code == 1` was NOT solely the ratchet's own doing --
    i.e. at least one of `run_gate`'s two independent routes to exit_code 1
    fired for a reason other than the fresh-ledger ratchet:
      (a) a still-BLOCK finding that is BLOCK independent of the ratchet's
          own WARN->BLOCK escalation (`policy.classify`, the same pure,
          ratchet-agnostic classifier `run_gate` itself calls). A finding
          already downgraded to INFO by an override/suppression is excluded
          by the `f.verdict is Verdict.BLOCK` check (apply_overrides runs
          before the ratchet in run_gate, so a suppressed BLOCK is never
          still BLOCK by the time findings reach here).
          Exception: an LLM finding (`f.source is Source.LLM`) is treated as
          genuine directly, WITHOUT going through `policy.classify` -- by
          deliberate Task 3 design, `policy.classify("llm-review", ...)`
          ALWAYS returns WARN (the real BLOCK verdict for an LLM finding is
          computed only in `review.llm_gate_findings`, from ledger state +
          [llm].llm_block_armed, never in policy.classify), so classify
          structurally can never see an LLM finding as genuine. An LLM
          finding only ever carries `verdict is Verdict.BLOCK` when it is
          armed + confirmed + critical (llm_gate_findings sets BLOCK only in
          that case) -- a deliberate, refute-confirmed, armed block, not
          legacy onboarding debt (arming is meant to be retroactive) -- so
          it must never be downgraded on a fresh ledger (task-13b-review.md
          HIGH: this gap silently defeated the LLM gate on any fresh clone /
          CI runner / reset ledger, since `.aramid/` is gitignored).
      (b) `result.degraded_block_tier` -- `run_gate`'s own already-computed
          BLOCK-tier-degradation flag, read back verbatim (see module
          docstring for why this must NOT be re-derived from `result.degraded`
          tool names against `pipeline.BLOCK_TIER_KEYS` registry keys).
    """
    genuine_finding = any(
        f.verdict is Verdict.BLOCK
        and (f.source is Source.LLM
             or policy.classify(f.tool, f.rule, f.severity_raw, f.gate, cfg)[1] is Verdict.BLOCK)
        for f in result.findings
    )
    return genuine_finding or result.degraded_block_tier


def _ledger_snapshot(root: Path) -> Ledger:
    """A throwaway copy of the repo's ledger, so a `--no-record` run answers
    exactly as a recording run would -- the ratchet, `new_ids` and the
    fresh-ledger rule all read history -- while nothing it appends reaches
    `.aramid/ledger.db`. Copied through sqlite's backup API rather than the
    file: the ledger runs in WAL mode, and a plain file copy can miss the
    write-ahead log. A repo with no ledger yet gets an empty snapshot and
    still ends the run with no ledger."""
    import shutil
    import sqlite3
    import tempfile
    tmp_dir = Path(tempfile.mkdtemp(prefix="aramid-no-record-"))
    dst = tmp_dir / "ledger.db"
    src_path = root / ".aramid" / "ledger.db"
    if src_path.exists():
        src = sqlite3.connect(str(src_path))
        try:
            dst_conn = sqlite3.connect(str(dst))
            try:
                src.backup(dst_conn)
            finally:
                dst_conn.close()
        finally:
            src.close()
    ledger = Ledger(dst)
    ledger._no_record_dir = tmp_dir           # reaped in cmd_check's finally
    ledger._no_record_rmtree = shutil.rmtree
    return ledger


def _main_checkout_known(root: Path) -> set[str] | None:
    """What the main checkout's ledger already knows, when `root` is a linked
    `git worktree` of a checkout that has a baseline; else None.

    A linked worktree has its own `.aramid/`, so its first pre-push met the
    fresh-ledger rule and every new warning was waved through, in a repo
    whose main checkout had been gating for months (measured on 0.21.0,
    2026-11-28). A worktree is the same repo, so that push is judged
    against the ids the main checkout has seen. Read from a COPY (sqlite
    backup, as `--no-record` does): opening the main ledger in place could
    migrate or lock a file another gate is writing.

    None -- the ordinary fresh-ledger rule applies -- when this is not a
    linked worktree, or its main checkout has no ledger or no baseline:
    then there is nothing to judge against. A main ledger that is there
    and cannot be read RAISES; the caller waves nothing through."""
    main = gitutil.main_checkout(root)
    if main is None or not (main / ".aramid" / "ledger.db").exists():
        return None
    copy = _ledger_snapshot(main)
    try:
        return copy.known_ids() if copy.has_baseline() else None
    finally:
        copy.close()
        copy._no_record_rmtree(copy._no_record_dir, ignore_errors=True)


def cmd_check(root, gate: Gate, mode: str, strict: bool = False, as_json: bool = False,
              accept_degraded: str | None = None, record: bool = True) -> int:
    root = Path(root)

    try:
        cfg = config_mod.load_config(root)
        # `record=False` (interop round 149 c): a whole-tree measurement used
        # to write every finding it saw into the ledger -- 683 rows for one
        # consumer's look. The gate now runs against a snapshot instead.
        ledger = Ledger(root / ".aramid" / "ledger.db") if record else _ledger_snapshot(root)
        if not record:
            print("aramid: check: no-record -- running against a snapshot of the ledger; "
                  "nothing from this run is written to .aramid/ledger.db", file=sys.stderr)
    except Exception as exc:  # engine/config error -> exit 3, never a silent 0.
        print(f"aramid: check: engine error: {exc}", file=sys.stderr)
        return 3

    try:
        if accept_degraded is None:
            accept_degraded = os.environ.get("ARAMID_ACCEPT_DEGRADED")

        fresh = gate is Gate.PRE_PUSH and not ledger.has_baseline()

        # What this run certifies (pre-push only; interop round 176). Over
        # smart HTTP git ships the tip as of hook EXIT, so the refs git named
        # on the hook's stdin are pinned here, BEFORE anything runs, and
        # re-resolved by run_gate after the last runner returns.
        certified = None
        if gate is Gate.PRE_PUSH:
            hook_text = pushrefs.read_hook_stdin()      # None unless ARAMID_HOOK is set
            refs = pushrefs.parse_push_lines(hook_text or "", pushrefs.read_hook_remote())
            if hook_text is not None and not refs:
                # git's "Everything up-to-date", or a push that only deletes:
                # nothing ships, so there is nothing to certify -- and no run
                # row, because a row with no tools reads as a skip and would
                # start a skip streak for a push that shipped nothing.
                print("aramid: pre-push: nothing to push -- git handed the hook an "
                      "empty ref list; gate not run", file=sys.stderr)
                return 0
            certified = pushrefs.certify(root, refs, hook=hook_text is not None)
            off_tree = pushrefs.unexamined(root, certified)
            if off_tree:
                # The runners read the checked-out files; these commits are
                # not in the checked-out history, so a pass would certify
                # code nothing looked at. Refused BEFORE anything runs, and
                # above the fresh-ledger downgrade, which waves a first push
                # through. No run row: no tool vouched for anything.
                for line in pushrefs.render_unexamined(off_tree, certified).splitlines():
                    print("aramid: pre-push: " + line, file=sys.stderr)
                return 1

        # Gate START, before anything detects. Deliberately not on the
        # detection path: every armed tool's gate skips records whose status
        # is not "open" (mutation's is the sharpest), so an invalidation that
        # waited for the finding to re-fire would be eaten by the very filter
        # that makes a defeated block permanent -- suppressed, therefore never
        # re-detected, therefore never re-opened.
        invalidated = override_cmd.invalidate_stale_overrides(
            ledger, cfg, run_id=uuid.uuid4().hex, at=_now())
        if invalidated:
            print(override_cmd.render_invalidations(invalidated), file=sys.stderr)

        # The run's RUN_FINISHED waits for the exit code (FN-24): its
        # `blocking` count used to be taken inside record_run, before the
        # pre-push ratchet escalated a new WARN, before the ledger gates
        # appended their BLOCKs and before the fresh-ledger rule below waved
        # any through -- so a push refused by an escalated WARN read
        # `0 blocking` in `status`. Written below, once nothing can change
        # what blocked; flushed in `finally` if the gate dies first.
        ledger.defer_finish = True
        result = pipeline.run_gate(root, gate, mode, cfg, ledger, accept_degraded=accept_degraded,
                                   certified=certified)
        result = dataclasses.replace(result, recorded=record)

        exit_code = result.exit_code
        grandfathered = False
        if fresh:
            ledger.write_baseline(result.run_id, _now(), {f.id for f in result.findings})
            result = dataclasses.replace(result, fresh_ledger_baseline=True)
            if exit_code == 1 and not _has_genuine_block(result, cfg):
                # Said in the JSON as well as on stderr: a CI step reads the
                # report, and `exit_code: 0` beside block-tier findings has to
                # explain itself there (interop rounds 149 s3 / 150).
                escalated = tuple(getattr(result, "ratchet_escalated", ()) or ())
                # A linked worktree is not a fresh clone: only what its main
                # checkout already knows is legacy (see _main_checkout_known).
                unreadable = False
                try:
                    known = _main_checkout_known(root)
                except Exception:
                    # Fail closed: unreadable is not "already known". The
                    # cost is one refused push; the warnings are recorded
                    # here now, so the next push does not meet them as new.
                    known, unreadable = set(), True
                waved = escalated if known is None else tuple(
                    i for i in escalated if i in known)
                held = len(escalated) - len(waved)
                result = dataclasses.replace(result, grandfathered=waved)
                if held:
                    why = ("the main checkout's ledger could not be read, so nothing is "
                           "taken as already known: " if unreadable else "")
                    print("aramid: check: linked worktree -- this is its first pre-push, "
                          f"judged against the main checkout's ledger: {why}{held} "
                          f"warning{'' if held == 1 else 's'} new to the main checkout too "
                          f"still block{'s' if held == 1 else ''}; {len(waved)} it already "
                          f"knows do{'es' if len(waved) == 1 else ''} not", file=sys.stderr)
                else:
                    grandfathered = True
                    print("aramid: check: fresh ledger -- baseline written; legacy findings "
                          "do not block the first pre-push run", file=sys.stderr)
                    exit_code = 2 if result.degraded else 0

        if result.refs_moved:
            # A certified ref moved while the gate ran: the certification is
            # void and git will not say so (over smart HTTP it ships the
            # moved tip while printing the pre-hook range). Fail, not warn --
            # and AFTER the fresh-ledger downgrade above, which grandfathers
            # legacy findings, never a moved branch.
            print("aramid: pre-push: " + pushrefs.render(result.refs_moved), file=sys.stderr)
            exit_code = 1

        if strict and exit_code == 2:
            # --strict: no soft states. DEGRADED becomes a failure. An
            # engine error never reaches here -- both handlers return 3
            # directly, above and below -- and is already a hard failure
            # (3 blocks in the pre-push shim and fails CI), so it keeps its
            # own code. This read `(2, 3)` from the first commit; the `3`
            # was unreachable and surfaced as an equivalent mutant.
            exit_code = 1

        # Render the FINAL exit code (post fresh-clone downgrade, post
        # --strict remap), not the pipeline's original `result.exit_code` --
        # otherwise the JSON body's "exit_code" field can disagree with the
        # process's actual return code (Important-1, task-7-review.md).
        if exit_code != result.exit_code:
            result = dataclasses.replace(result, exit_code=exit_code)

        # What blocked, by the exit code's own predicate: nothing once the
        # fresh-ledger rule waved the run through. A refusal no finding
        # caused -- a ref that moved, a --strict degradation -- counts 0 and
        # its row says why (`refs_moved`, `degraded`). Only the COUNT moves:
        # each finding's stored verdict stays as classified, because an
        # overridden row stored as "block" is re-opened at every gate start.
        waved_ids = set(result.grandfathered)
        # The ratchet's escalations that refused this push are HELD: the next
        # push treats them as new again, so an identical retry is refused too
        # (channel round 360). Not the ones the fresh-ledger rule waved: a
        # fresh clone's legacy warnings must not refuse its SECOND push.
        # No exit-code guard is needed, or testable: an escalation is a BLOCK,
        # so run_gate answers 1 (pipeline.py, "8. exit code"), and the only
        # rule here that lowers it -- the fresh ledger's -- waves every
        # escalation it lowers it for. What is left after `- waved_ids` is
        # exactly what refused the push.
        # Residual, accepted: a gate that dies after the ratchet is finished
        # by `finish_pending`, which holds nothing, so that one retry passes.
        held_ids = set(getattr(result, "ratchet_escalated", ()) or ()) - waved_ids
        ledger.finish_run(result.run_id, blocking=0 if grandfathered else sum(
            1 for f in pipeline.gating_blocks(result.findings)
            if not f.historical and f.id not in waved_ids), held=held_ids)

        # The notice COUNT rides the report (fleet-readiness spec section 8);
        # read here, not in the reporter, which touches no filesystem.
        from aramid import notices as notices_mod
        try:
            trailer = fleet.load_policy().gate_trailer
        except Exception:  # fail-open: policy trouble never changes the gate's answer
            trailer = fleet.Policy().gate_trailer
        result = dataclasses.replace(result, fleet_notices_pending=notices_mod.pending_count(),
                                     fleet_trailer=trailer)

        output = reporter.render_json(result) if as_json else reporter.render_console(result, ledger)
        print(output)
        # Fleet health row (fleet-readiness spec section 5): this repo's own
        # signals, appended to the machine-level store AFTER the report is
        # printed, so a slow or broken store can never delay or hide the
        # verdict. Fail-open inside `record_health`. A `--no-record` run is a
        # snapshot, not evidence, and writes nothing.
        if record:
            fleet.record_health(root, cfg, ledger, result, gate=gate,
                                aramid_version=__version__, now=_now())
        return exit_code
    except Exception as exc:  # engine error mid-run -> exit 3, never a silent 0.
        print(f"aramid: check: engine error: {exc}", file=sys.stderr)
        # The row says the gate died: criteria all red, audit unknown. The
        # ledger may be the thing that broke; `record_health` tolerates that.
        if record:
            fleet.record_health(root, cfg, ledger, None, gate=gate,
                                aramid_version=__version__, now=_now(), engine_error=True)
        return 3
    finally:
        # A gate that died after record_run keeps the row it always had,
        # counted as recorded. Suppressed: an error raised here would
        # replace the exit code already being returned.
        with contextlib.suppress(Exception):
            ledger.finish_pending()
        ledger.close()
        tmp_dir = getattr(ledger, "_no_record_dir", None)
        if tmp_dir is not None:
            ledger._no_record_rmtree(tmp_dir, ignore_errors=True)
