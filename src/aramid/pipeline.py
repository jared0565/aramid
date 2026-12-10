"""pipeline -- wires detectors, runners, normalizer, policy, config, ledger,
redact, and gitutil into a single gate run (`run_gate`).

Two ignore-path filter passes (spec section 8b -- graphite artifacts must
never be scanned/fingerprinted):
  1. the discovered file set is filtered via `config.filter_paths` BEFORE
     it is handed to any runner as `RunContext.files` -- file-scoped tools
     (ruff/eslint/tsc/mypy/semgrep) never see an ignored path;
  2. the parsed RawFindings are filtered AGAIN, by path, before
     `normalizer.normalize()` runs -- because gitleaks scans by git log
     range (`--log-opts <rng>` / `--staged`), not by `ctx.files`, it can
     surface a finding for a path that was never in the file set at all.
     Filtering only step 1 would leave such a finding to be fingerprinted;
     this second pass is what actually guarantees "never fingerprinted".

Runner selection is a monkeypatchable module-level registry (`RUNNERS`,
`GATE_RUNNER_KEYS`) precisely so tests can swap in fake runner doubles
without touching real tool binaries -- see tests/unit/test_pipeline.py.
"""
import functools
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from aramid import config as config_mod
from aramid import (gitutil, mutation_gate, mutation_score_gate, policy, red_proof, redact,
                    tdd, tests_gate, toolpath)
from aramid import progress as progress_mod
from aramid import pushrefs
from aramid import review as review_mod
from aramid.detectors import (detect_package_manager, detect_stacks, detect_tests,
                              detect_unrooted_stacks, nested_js_dirs,
                              unlinted_js_notices, unrooted_stack_notices)
from aramid.fingerprint import normalize_path
from aramid import ledger as ledger_mod
from aramid.ledger import Ledger
from aramid.models import Event, EventType, Finding, Gate, Verdict
from aramid.normalizer import RawFinding, normalize
from aramid.pack import RULES_REL_PATH
from aramid.policy import OverrideRecord
from aramid.runners import (clippy, deps, eslint, gitleaks, inline, ruff, semgrep, tests,
                            typecheck)
from aramid.runners import shadow  # noqa: F401  (registry member)
from aramid.runners.base import RunContext, RunnerResult, ToolState, apply_stall_window

# --------------------------------------------------------------- registry ----
# Monkeypatchable: tests replace entries/keys here to inject fake runner
# doubles instead of invoking real tool binaries.

RUNNERS: dict[str, object] = {
    "gitleaks": gitleaks,
    "ruff": ruff,
    "semgrep": semgrep,
    "eslint": eslint,
    "clippy": clippy,
    "typecheck": typecheck,
    "deps": deps,
    "tests": tests,
    "shadow": shadow,
}

GATE_RUNNER_KEYS: dict[Gate, list[str]] = {
    Gate.PRE_COMMIT: ["gitleaks", "ruff", "shadow"],
    # Every pre-commit runner runs here too (FN-32). The push is the last
    # local gate and a commit can skip the first one (`git commit
    # --no-verify`, a clone without the hooks, a commit made before `aramid
    # init`). ruff used to be pre-commit only, so such a commit's S105 reached
    # the remote with nothing local ever having linted it. Pinned by
    # test_every_runner_the_commit_gate_runs_also_runs_at_the_push_gate.
    Gate.PRE_PUSH: ["gitleaks", "ruff", "semgrep", "eslint", "clippy", "typecheck", "deps", "tests", "shadow"],
    # Gate.ALL isn't specified by the brief's runner-selection table. It
    # used to be the pre-push list under another name, which left it BLIND
    # to ruff, then pre-commit only: a consumer's `--gate pre-push --all`
    # read exit 0 while four ruff BLOCKs waited in the other tier (interop
    # round 126 s4b), and `rebaseline`, which runs this gate, never
    # baselined a ruff finding. It is the union of both tiers, pinned
    # mechanically by test_gate_all_runs_every_runner_either_tier_runs.
    Gate.ALL: ["gitleaks", "ruff", "semgrep", "eslint", "clippy", "typecheck", "deps", "tests", "shadow"],
}

# Tool keys whose degradation (MISSING/CRASHED/TIMEOUT) drives the pre-push
# degraded-BLOCK-tier escalation (brief's "CRITICAL correctness" note).
BLOCK_TIER_KEYS = frozenset({"gitleaks", "semgrep", "tests"})

_BUDGET_KEY = {Gate.PRE_COMMIT: "pre_commit", Gate.PRE_PUSH: "pre_push", Gate.ALL: "pre_push"}
_BAD_STATES = (ToolState.MISSING, ToolState.CRASHED, ToolState.TIMEOUT)


@dataclass
class GateResult:
    exit_code: int
    findings: list[Finding]
    degraded: list[str]
    new_ids: list[str]
    stale_overrides: list[OverrideRecord]
    run_id: str
    # Whether a BLOCK_TIER_KEYS tool (gitleaks/semgrep/tests) degraded
    # (MISSING/CRASHED/TIMEOUT) -- i.e. this run's own `degraded_block_tier`
    # local, exposed so callers (check.py's fresh-clone rule) can reuse the
    # EXACT value this function computed, rather than re-deriving it from
    # `degraded` (tool NAMES, from RunnerResult.tool) against BLOCK_TIER_KEYS
    # (registry KEYS) -- those two can diverge: e.g. the "tests" registry key
    # can produce a RunnerResult with `.tool == "pytest"` when the pytest
    # binary itself is missing (see runners/tests.py's `run_pytest` ->
    # `run_subprocess`), which would never name-match "tests" in
    # BLOCK_TIER_KEYS even though it IS the BLOCK-tier "tests" slot degrading.
    degraded_block_tier: bool = False
    # WHY each name in `degraded` could not vouch for anything this run:
    # {"gitleaks": "timeout after 120 s"}. The names alone were all the
    # console, the log and the run row carried, so a push refused on a
    # degraded BLOCK-tier tool had no surface saying which budget it blew
    # (2026-09-04). Same keys as `degraded`; see `_degraded_reasons`.
    degraded_reasons: dict = field(default_factory=dict)
    # Tools the stall watchdog killed (no CPU, no output); a subset of `degraded`.
    stalled: tuple = ()
    # The `--accept-degraded` / `ARAMID_ACCEPT_DEGRADED` reason when this run's
    # degradation was ACCEPTED: exit 0 with an `infrastructure_bypass` row.
    # None on every other run. On the result so the console and the JSON can
    # say a pass with a skipped tool is not a clean pass.
    accepted_reason: str | None = None
    # WHICH BINARY produced these findings, per runner key that actually ran:
    # {"ruff": {"path": "...", "dependency_copy": "..."}}. `dependency_copy`
    # appears ONLY when it differs from `path` -- i.e. when the tool aramid
    # declares as a dependency lost to a copy earlier on PATH, which is
    # intended resolution behaviour but changes what gets reported
    # (`toolpath.divergence` has the measured 1-vs-3-findings example).
    #
    # In the RUN's output rather than only in `doctor` because this is what
    # someone reads when CI and local disagree: two finding sets are only
    # comparable when the analyzers behind them are.
    tool_provenance: dict = field(default_factory=dict)
    # Certified refs that moved while the gate ran (`pushrefs.Moved`, pre-push
    # only). Non-empty voids the certification: `cmd_check` fails the gate.
    refs_moved: tuple = ()
    # Finding ids whose BLOCK verdict came from the no-new-warnings RATCHET
    # rather than from `policy.classify`. Recorded at the escalation site
    # below, where both the before and after values are in hand.
    #
    # Exists because `verdict: block` alone conflates two conditions that
    # demand opposite responses: an intrinsic BLOCK ("fix the security issue")
    # and a new WARN escalated so warning debt cannot accumulate ("you added a
    # warning; this stops escalating once the finding is no longer new"). A
    # consumer scripting `check --json` read the second as the first and nearly
    # reported that a deliberate WARN-tier rule decision had failed.
    #
    # `record_run` runs BEFORE the ratchet, so the ledger keeps the intrinsic
    # verdict while `--json` reports the effective one. Both are correct for
    # their own purpose and they are computed in the same run -- which is why
    # the disagreement shows at FIRST detection, where no staleness explanation
    # can reach it.
    ratchet_escalated: tuple = ()
    # Non-None when this run scanned MORE than the delta it was asked about
    # (see `_discover_files`). Carried on the result rather than logged in
    # passing because the reader who needs it is looking at a wall of findings
    # wondering what regressed -- and the answer is that nothing did, the scope
    # moved. A whole-tree scan and a delta scan that print identically is the
    # same defect class as a report that cannot tell absent from clean.
    scope_widened: str | None = None
    # WHAT ACTUALLY RAN, identical to the set `record_run` writes to
    # RUN_STARTED. Distinct from `tool_provenance` above, which answers "which
    # BINARY backed this key" and is deliberately limited to
    # `toolpath.PROVENANCE_TOOLS` -- the three runner keys that are also
    # executable names.
    #
    # Both exist because a consumer compared them and found `--json` reporting
    # two tools where the ledger recorded three: the provenance map has no
    # entry for the `tests` slot, since there is no `tests.exe` and probing the
    # key as a binary is the wrong question, not a slow one. The map was right;
    # its JSON name (`tools`) made an undercount read as a complete count, and
    # someone asking "did the suite run in this gate?" got the wrong answer.
    tools_ran: tuple = ()
    # Which gate tier ran: "pre-commit", "pre-push" or "all"; None on a
    # hand-built result. For the console, which has to say that a clean commit
    # gate ran neither semgrep nor the suite (interop round 357). `tools_ran`
    # cannot answer that: it holds tool NAMES of the runners that finished OK
    # (`gitleaks-inline`, `pytest`), not the tier's runner keys.
    gate: str | None = None
    # {tool: repo-relative log path} for the logs this run ACTUALLY wrote.
    #
    # Carried rather than derived at render time for two reasons. The reporter
    # is pure formatting -- it has no `root` and deliberately touches no
    # filesystem -- and, more importantly, only `_write_logs` knows which files
    # exist: consumer-produced findings (mutation, llm) have no RunnerResult
    # and so no log. A reporter guessing `.aramid/logs/{tool}-{run_id}.log`
    # would name a path that is sometimes absent, which is the same "points at
    # nothing" defect this exists to fix, one layer along.
    log_paths: dict = field(default_factory=dict)
    # The fresh-ledger rule (commands/check.py): the FIRST pre-push run on a
    # ledger with no baseline writes one and does not let the ratchet's own
    # WARN->BLOCK escalations block. `fresh_ledger_baseline` says the rule
    # applied; `grandfathered` names the ids it waved through. Carried so
    # the JSON can say so: a consumer's CI, where every checkout is a fresh
    # ledger, read `exit_code: 0` over 786 block-tier findings and had only
    # a stderr line to explain it (interop rounds 149 s3 / 150).
    fresh_ledger_baseline: bool = False
    grandfathered: tuple = ()
    # False when `check --no-record` ran this gate against a snapshot: the
    # report is real, the ledger has no run to match it against, and a saved
    # copy must be able to say so (interop round 155 s3).
    recorded: bool = True
    # Which language stacks this run detected (`detectors.detect_stacks`),
    # sorted. Carried for the fleet health row (aramid.health): "should
    # pip-audit have run here" is a question about the repo's stack, not
    # about which requirements files happen to exist -- a pyproject-only
    # Python repo is exactly the case that criterion exists to catch -- and
    # `ctx.stacks` is already computed, so re-walking the tree at push time
    # would spend the row's own budget on a fact the run had in hand.
    # Additive; the default keeps every construction site valid.
    stacks: tuple = ()
    # Whether this repo has anything for pip-audit to audit
    # (`deps.python_sources`, the predicate that selects the runner). False
    # makes the health row's `dep_audit_ran` n/a rather than red: a Python
    # repo with no requirements file and no `[project]` table has no audit
    # to miss, and `aramid doctor` already warns about it (FN-10). None on a
    # hand-built result, which keeps the criterion's older reading.
    pip_audit_applies: bool | None = None
    # Fleet notices pending on this machine when the report was rendered
    # (fleet-readiness spec section 8): 0 when none, None when the channel
    # could not be read. Set by commands/check.py, which owns the read; the
    # reporter stays pure formatting. `fleet_trailer` carries the operator's
    # `[notices].gate_trailer` policy the same way, so the console line can
    # be switched off without touching the JSON key, which is always present.
    fleet_notices_pending: int | None = None
    fleet_trailer: bool = False


def _tool_provenance(selected) -> dict:
    """Which binary backed each runner key this run selected.

    Keyed on the REGISTRY KEY rather than `RunnerResult.tool`, deliberately:
    those two diverge (the "tests" slot reports `.tool == "pytest"`), and the
    key is what a reader matches against config and against another run.

    Cheap by construction -- `toolpath.resolve` is a `shutil.which` plus at
    most a few `exists()` calls, and NO `--version` subprocess. Versions are
    doctor's job; paying a process launch per tool on every commit to enrich
    an informational field would be a bad trade.

    Tolerant of filesystem weirdness, NOT of programming errors. `OSError`
    only, deliberately: the first version of this caught bare `Exception`,
    and when `toolpath` turned out not to be imported here the resulting
    NameError was swallowed into an empty dict on every run -- a feature that
    silently did nothing, with green tests either side of it. `resolve` and
    `divergence` already absorb their own OSErrors, so this layer is for a
    path vanishing between the two calls and nothing else."""
    out: dict = {}
    for key in selected:
        if key not in toolpath.PROVENANCE_TOOLS:
            continue
        try:
            resolved = toolpath.resolve(key)
            if resolved is None:
                continue
            entry = {"path": str(resolved)}
            div = toolpath.divergence(key, resolved=resolved)
            if div is not None:
                entry["dependency_copy"] = str(div.dependency_copy)
            out[key] = entry
        except OSError:
            continue
    return out


def _default_clock() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------- file set ------

# Sentinel `RunContext.rng` value meaning "range mode, but there is no
# @{u}/origin/HEAD to diff against yet -- scan EVERYTHING reachable from
# HEAD" (spec §3: "no remote refs at all -- first push of a new repo --
# scan every commit reachable from HEAD. Never exit 3 merely because a
# branch is new."). Deliberately distinct from `None` (which every range-
# mode consumer -- `newest_commit_touching`, `gitleaks._build_argv` --
# already treats as "not range-based" / "staged"): using the same `None`
# for both "genuinely staged mode" and "range mode with nothing to diff
# against" is exactly the bug this sentinel fixes (`gitleaks._build_argv`
# fell back to `protect --staged`, silently scanning nothing, instead of a
# full-history scan). Empty string is itself a valid `--log-opts` value for
# gitleaks' `git log` passthrough -- `git log` with no revision argument
# defaults to walking every commit reachable from HEAD, which IS "every
# commit reachable from HEAD."
FULL_HISTORY_RNG = ""


def _budget_key(gate, mode: str) -> str:
    """Which `[timeouts]` key this run is entitled to.

    THE BUDGET FOLLOWS THE WORK, NOT ONLY THE GATE TIER. `--all` scans the
    whole tracked tree, which cannot fit the interactive pre-commit budget --
    5 s by default, because a commit hook has to feel instant. Measured: a
    full-tree gitleaks scan of this repo takes 9.4 s, so `aramid check --all`
    (whose gate DEFAULTS to pre-commit) degraded the BLOCK-tier secret
    scanner on every run and printed "skipped (degraded tools): gitleaks".

    `_BUDGET_KEY` already carried the intent -- `Gate.ALL` maps to "pre_push"
    -- but `Gate.ALL` is unreachable from the CLI, so the mode never got
    there. Keyed on MODE rather than gate so the ordinary staged pre-commit
    path, the one that runs on every commit, keeps its tight budget.
    """
    if mode == "all":
        return "pre_push"
    return _BUDGET_KEY.get(gate, "pre_push")


def _discover_files(root: Path, mode: str,
                    left_out: list[str] | None = None) -> tuple[list[str], str | None, str | None]:
    """(files, rng, widened_reason). `left_out` collects the names the
    listing could not hand any tool (`gitutil._readable`); `run_gate` counts
    them as unscanned (`UNREADABLE_NAMES`).

    `widened_reason` is non-None only when this run scanned MORE than the
    delta it was asked about, and it exists because the widening is otherwise
    invisible. A downstream repo pushed a branch (0 blocking), then pushed a
    tag thirteen minutes later off the same tree and was blocked by 20
    pre-existing findings. Nothing in the output distinguished a whole-tree
    scan from a delta scan, so it read as a regression mid-release, at the one
    moment a tag cannot be amended.
    """
    if mode == "staged":
        return gitutil.staged_files(root, left_out=left_out), None, None
    if mode == "range":
        rng = gitutil.resolve_range(root)
        if rng is None:
            # `changed_files(root, None)` would diff the working tree against
            # bare "HEAD", which is empty on a clean tree -- effectively
            # scanning nothing. Fall back to the full tracked set, and signal
            # gitleaks to scan full history via FULL_HISTORY_RNG (see above).
            #
            # The comment here used to say "brand-new repo, first push", which
            # is the case this was BUILT for and only one of the cases that
            # reach it. `resolve_range` also returns None for a detached HEAD,
            # a tag checkout and any branch with no upstream configured -- all
            # ordinary release shapes. The fallback stays (under-scanning is
            # the worse failure); what changes is that it now says so.
            # The CAUSE only. The count belongs to the caller, which is the
            # only place that knows how many files survive the ignore-path
            # filter -- quoting the pre-filter total here would overstate
            # coverage in exactly the report a reader uses to decide whether an
            # absent finding means clean or unscanned.
            return gitutil.all_tracked_files(root, left_out=left_out), FULL_HISTORY_RNG, (
                "no upstream and no remote-tracking ref to diff against (a "
                "brand-new repo's first push, or a checkout with no remote "
                "refs). Pre-existing findings anywhere in the repo apply here")
        return gitutil.changed_files(root, rng, left_out=left_out), rng, None
    if mode == "all":
        # Deliberately silent: `--all` IS the request to scan everything, so
        # announcing it tells the operator what they just typed. The field
        # exists for the scope the operator did NOT ask for.
        return gitutil.all_tracked_files(root, left_out=left_out), None, None
    raise ValueError(f"unknown mode: {mode!r}")


def _resolution_scope(root: Path, mode: str, rng: str | None,
                      scope_files) -> set[str]:
    """The push's GENUINE delta, for auto-resolvers only -- never the set of
    files that happened to be scanned.

    `--all` widens what is SCANNED on purpose (a finding in a file this push
    did not touch is worth catching locally rather than on CI). It must not
    widen what is RESOLVED: resolution appends FINDING_RESOLVED, which cannot
    be un-appended, so a resolver handed the whole tracked tree clears every
    open finding on it -- permanently, on one push.

    Under mode "range" with a real range, the scan scope already IS the delta;
    reuse it rather than shelling out to git a second time. Otherwise ask git
    directly, and treat "there is no upstream" as EMPTY rather than falling
    back. That last clause is the load-bearing one: `gitutil.changed_files`
    maps a falsy range to `HEAD`, which would diff against the root commit and
    hand back most of the repo, so the check must happen here and not there.
    """
    if mode == "range":
        # Falsy rng is FULL_HISTORY_RNG (""): no upstream, and _discover_files
        # returned the whole tracked tree rather than a delta.
        return set(scope_files) if rng else set()
    resolve_rng = gitutil.resolve_range(root)
    if not resolve_rng:
        return set()
    try:
        return set(gitutil.changed_files(root, resolve_rng))
    except Exception:
        return set()


def _changed_since(root: Path) -> Callable[[str], set | None]:
    """For auto_resolve_mutation: the files changed between a finding's graded
    head and HEAD, memoised per head (one drain grades many findings at one
    head). None -- keep the liberal rule -- when the head is not an ancestor
    of HEAD (rebased away, or a branch never merged) or git cannot answer."""
    head = gitutil.rev_sha(root, "HEAD")
    cache: dict[str, set | None] = {}

    def since(graded: str) -> set | None:
        if graded not in cache:
            delta = None
            try:
                if head is not None and gitutil.is_ancestor(root, graded, head):
                    delta = set(gitutil.diff_paths(root, graded, head))
            except Exception:
                delta = None
            cache[graded] = delta
        return cache[graded]
    return since


def _ref_for_builder(mode: str, root: Path, rng: str | None) -> Callable[[str], str]:
    if mode == "staged":
        return lambda f: ":"
    if mode == "range":
        return lambda f: gitutil.newest_commit_touching(root, rng, f)
    return lambda f: "HEAD"  # mode == "all"


# ------------------------------------------------------------- execution -----

# Per-runner gate+stack applicability (Important #1 fix). A runner that
# isn't applicable to this repo is simply never selected -- it must NOT
# surface as a MISSING/degraded tool (that was the bug: `tests` used to be
# selected at every pre-push regardless of whether the repo had any test
# setup, so a repo with none forced exit_code=1 on every push). gitleaks
# and semgrep have no stack condition (cross-language secrets/SAST) and
# ruff/eslint/typecheck/deps/tests keep their existing GATE_RUNNER_KEYS gate
# assignment -- this only narrows *within* that gate, it never adds a gate.
def _is_applicable(key: str, ctx: RunContext) -> bool:
    if key == "ruff":
        return "python" in ctx.stacks
    if key == "eslint":
        # The `js` stack, or a subdirectory JS project that names eslint.
        return bool(eslint.lint_dirs(ctx))
    if key == "clippy":
        return "rust" in ctx.stacks
    if key == "typecheck":
        return typecheck.has_tsconfig(ctx.root) or typecheck.has_mypy_config(ctx.root)
    if key == "deps":
        # ...or a JS project in a subdirectory (`detectors.nested_js_dirs`):
        # the audit runs in each one.
        return (ctx.pkg_manager is not None or bool(deps.python_sources(ctx.root))
                or bool(deps.js_dirs_of(ctx)))
    if key == "tests":
        # `[tests].enabled = false` removes the gate rather than degrading
        # it: a runner that is never selected cannot surface as
        # MISSING/degraded, which for a BLOCK_TIER_KEYS member would block
        # every push -- exactly what disabling it is meant to avoid.
        # run_gate prints a notice whenever this suppresses a real suite.
        if not ctx.tests_enabled:
            return False
        # A configured command IS the repo's test setup, so it makes the
        # gate applicable on its own. Without this, pointing `[tests].command`
        # at a `make test` wrapper (or a suite the pytest/npm heuristics
        # don't recognize) would silently do nothing at all.
        return bool(ctx.test_command) or bool(_detected_tests(ctx))
    # gitleaks, semgrep, and any unrecognized key (e.g. test doubles): always applicable.
    return True


def _detected_tests(ctx: RunContext) -> set[str]:
    """`detect_tests(ctx.root)`, cached on `ctx.detected_tests` when
    aramid.pipeline.run_gate precomputed it (Task 4, review M6+B7) -- see
    RunContext.detected_tests's own docstring for why that field defaults
    to `None`, never `set()`. Every reader in this module goes through
    here (rather than calling `detect_tests` directly) so a gate run walks
    the tree once, not once per reader."""
    return ctx.detected_tests if ctx.detected_tests is not None else detect_tests(ctx.root)


def _plausible_test_setup(root: Path) -> bool:
    """[review I3 + B1] A repo-level signal that SOME kind of test setup
    exists, independent of whether detect_tests() recognizes it. Task 1
    tightened detect_tests() to require a real pytest-shaped file name
    (test_*.py / *_test.py / conftest.py) or a package.json test script --
    correctly closing a false-positive bug (a bare tests/*.test.ts
    directory used to count on its own) -- but that same tightening
    creates real false negatives this notice exists to surface: a custom
    `python_files` pytest.ini pattern, unittest-style `testfoo.py` naming,
    or a doctest-only suite all leave detect_tests() empty even though a
    real suite is right there. Literal signals, deliberately -- this only
    decides whether to print an informational notice, never gate/policy
    behavior, so a loose match costs one stderr line, never a false BLOCK."""
    if (root / "tests").is_dir() or (root / "test").is_dir():
        return True
    if (root / "pytest.ini").exists() or (root / "tox.ini").exists():
        return True
    pyproject = root / "pyproject.toml"
    if pyproject.exists():
        try:
            return "[tool.pytest.ini_options]" in pyproject.read_text(encoding="utf-8")
        except OSError:
            return False
    return False


def _no_suite_notice(ctx: RunContext) -> str:
    """The BLOCK-tier test gate has nothing to run -- and the gate will still
    exit 0.

    MEASURED on synthetic Rust and Go repos, both with a real, working suite:
    `check --gate pre-push --all --strict` returned **0**, completing only the
    language-agnostic runners, because `detect_tests` recognizes exactly two
    kinds -- a pytest-shaped file, or an npm `test` script. `cargo test` and
    `go test` are neither.

    This used to be reported only when `_plausible_test_setup` was true, which
    keys on Python-flavoured markers (tests/, pytest.ini, tox.ini). Rust trips
    it by convention and got a message written entirely in pytest vocabulary;
    Go, whose `main_test.go` sits beside the source with no tests/ directory,
    got **total silence**. Both variants now say the same three things: the
    gate ran nothing, what IS recognized, and how to fix or opt out.

    Deliberately not gated on the stack being known: an unrecognized stack is
    when a reader most needs to be told coverage is thin.
    """
    if _plausible_test_setup(ctx.root):
        found = ("a tests/, test/, pytest.ini, tox.ini or "
                 "[tool.pytest.ini_options] setup was found, but aramid "
                 "recognized no suite in it")
    else:
        found = "no test suite was detected"
    stacks = ", ".join(sorted(ctx.stacks or ())) or "none recognized"
    return (
        f"aramid: tests: {found} -- the BLOCK-tier test gate ran NOTHING on "
        f"this run, so a pass here says nothing about your tests. Detected "
        f"stack(s): {stacks}. aramid detects pytest (test_*.py, "
        f"*_test.py, conftest.py), an npm `test` script, cargo (a "
        f"tests/*.rs file) and go (a *_test.go file) -- a Rust crate whose "
        f"tests are all inline #[cfg(test)] is the known gap. Set "
        f"[tests].command to point aramid at your suite, or "
        f"[tests].enabled = false to declare this repo has none.")


def _tests_config_notices(gate: Gate, ctx: RunContext, budget_s: float) -> list[str]:
    """Loud, per-run notices for `[tests]` config that would otherwise
    silently weaken or neuter the BLOCK-tier test gate. Every case below is
    the same failure class this engine exists to prevent: a check that
    reports nothing for a reason indistinguishable from "clean".

    [review I5] These ACCUMULATE: multiple independent conditions can be
    true in the same run (e.g. a false-negative test setup AND an
    over-budget timeout_s), and each gets its own notice. The first version
    of this function `return`ed at the first matching branch, which would
    have silently hidden every notice after it -- collect into a list and
    return once, at the end, instead."""
    if "tests" not in GATE_RUNNER_KEYS.get(gate, []):
        return []          # this gate never runs tests -- nothing to suppress
    notices: list[str] = []
    if not ctx.tests_enabled:
        # Only worth saying when a suite actually exists to be skipped.
        # Nothing else below is reachable once the gate is off outright --
        # every other notice here is about a suite that WOULD run.
        if _detected_tests(ctx) or ctx.test_command:
            notices.append(
                "aramid: [tests].enabled = false -- the BLOCK-tier test "
                "gate is DISABLED for this repo; nothing here runs your "
                "suite.")
        return notices

    # [review I3 + B1] "suite present but not running": only meaningful
    # when nothing already tells the gate exactly what to run -- an
    # explicit `[tests].command` IS the repo's answer and short-circuits
    # detection entirely (runners.tests.run()'s own first check), so
    # neither case below can be silently dropping anything while one is set.
    if not ctx.test_command:
        kinds = _detected_tests(ctx)
        if not kinds:
            notices.append(_no_suite_notice(ctx))
        elif len(kinds) >= 2:
            # [review I3 + B1, MANDATORY case] Both kinds detected, but the
            # C1 lockfile gate (runners/tests.py) means npm only actually
            # runs when a JS package-manager lockfile backs it up. Resolved
            # the same way _dual_stack_run does (ctx.pkg_manager first, a
            # fresh detect_package_manager(root) only as fallback) so this
            # check and the real runner never disagree about which repos
            # get promoted to a dual run.
            effective = set(kinds)
            if "pytest" in kinds and "npm" in kinds:
                pkg_manager = ctx.pkg_manager or detect_package_manager(ctx.root)
            else:
                pkg_manager = "n/a"     # gate does not apply to this pairing
            if pkg_manager is None:
                effective.discard("npm")
                notices.append(
                    "aramid: tests: both a Python test suite and a "
                    "package.json test script were detected, but no JS "
                    "lockfile (package-lock.json / pnpm-lock.yaml / "
                    "yarn.lock) was found -- the npm suite is being "
                    "skipped this run (pytest still runs). Run `npm "
                    "install` (or pnpm/yarn), or set [tests].command to "
                    "run it explicitly.")
            if len(effective) >= 2:
                # [review B5] Informational only -- Task 3's shared
                # ctx.gate_deadline is what actually keeps a dual-suite run
                # inside budget_s; this only explains a run that had to
                # share it. Deliberately NOT `2 * effective > budget_s`
                # (rev 1's rule): stock timeout_s/pre_push are both 300, so
                # that form fires on every push for every dual-stack repo.
                # A SINGLE effective timeout already exceeding the WHOLE
                # shared budget is a narrower, still-exact signal: it
                # guarantees runners.tests._run_one_within_deadline's
                # `min(_timeout(ctx), remaining)` caps whichever suite runs
                # second below its nominal timeout on EVERY invocation,
                # regardless of how fast either suite actually runs (even a
                # zero-duration first suite leaves only budget_s <
                # effective_timeout for the second) -- a guarantee, not a
                # hypothetical "might". Uses `ctx.test_timeout_s or
                # tests.TIMEOUT_S`, NOT the `if ctx.test_timeout_s and ...`
                # shape of the single-suite notice below -- that guard
                # would skip this comparison entirely whenever timeout_s is
                # unset, exactly the case this notice must still cover
                # (e.g. a repo that only lowers [timeouts].pre_push).
                #
                # [MUST FIX 3, whole-branch review] KNOWN, ACCEPTED GAP --
                # strict `>`, not `>=`, means this notice is PROVABLY INERT
                # at stock defaults: timeout_s and timeouts.pre_push both
                # default to 300 (defaults.toml), so `effective_timeout >
                # budget_s` is `300 > 300` = False and nothing prints. Yet
                # runners.tests._run_one_within_deadline's `min(_timeout(ctx),
                # remaining)` still truncates the SECOND suite below 300s the
                # moment the first suite consumes any wall-clock time at all
                # -- which is every real run. So a stock dual-stack repo
                # whose two suites' true durations sum past 300s can still
                # block with a bare "npm timeout: test suite failed" and NO
                # notice at all explaining that the shared budget, not the
                # suite, ran out. Switching to `>=` was considered and
                # rejected: at stock defaults EVERY dual-stack repo has
                # effective_timeout == budget_s, so `>=` fires on every
                # single push for every such repo regardless of how fast its
                # suites actually run -- reintroducing the exact always-
                # fires false-positive rev 1's `2 * effective > budget_s`
                # rule caused and review B5 forbade (see above). Closing this
                # honestly requires a POST-RUN notice (something that can
                # see whether `_run_one_within_deadline` actually had to
                # truncate a suite, which this call site -- two lines before
                # `_run_selected` even runs, see run_gate below -- cannot);
                # that is a separate, out-of-scope sub-project, not a
                # same-round fix. Tracked as a follow-up, not fixed here.
                effective_timeout = ctx.test_timeout_s or tests.TIMEOUT_S
                if effective_timeout > budget_s:
                    key = _BUDGET_KEY.get(gate, "pre_push")
                    notices.append(
                        f"aramid: tests: this repo runs "
                        f"{len(effective)} suites "
                        f"({', '.join(sorted(effective))}) sequentially, "
                        f"sharing ONE "
                        f"[timeouts].{key} budget of {budget_s:g}s -- the "
                        f"effective per-suite timeout "
                        f"({effective_timeout:g}s) already exceeds that "
                        f"shared budget on its own, so the second suite is "
                        f"guaranteed a reduced (or zero) allotment. Raise "
                        f"[timeouts].{key}, or lower [tests].timeout_s.")

    if ctx.test_timeout_s and ctx.test_timeout_s > budget_s:
        key = _BUDGET_KEY.get(gate, "pre_push")
        notices.append(f"aramid: [tests].timeout_s = {ctx.test_timeout_s:g}s exceeds the "
                        f"[timeouts].{key} budget of {budget_s:g}s -- the gate abandons "
                        f"the runner at {budget_s:g}s, so the larger timeout can never "
                        f"be reached. Raise both, or lower timeout_s.")
    return notices


def _select_runners(gate: Gate, ctx: RunContext) -> dict[str, object]:
    keys = GATE_RUNNER_KEYS.get(gate, [])
    return {key: RUNNERS[key] for key in keys if _is_applicable(key, ctx)}


def _run_selected(selected: dict[str, object], ctx: RunContext,
                   budget_s: float) -> dict[str, RunnerResult]:
    """Run every applicable runner concurrently; abandon stragglers at
    `budget_s`.

    RAW DAEMON THREADS, NOT A ThreadPoolExecutor -- that is the point of this
    function, not a style choice. Important #2 fixed only half of it by
    dropping the executor's context manager, whose implicit
    `shutdown(wait=True)` joined every submitted thread and let one hung
    runner block run_gate past the budget. `shutdown(wait=False)` does make
    run_gate RETURN on time -- but a pool worker is not a daemon, so both
    `concurrent.futures._python_exit` and `threading._shutdown` join it during
    INTERPRETER SHUTDOWN. aramid printed its verdict and the process then sat
    there for as long as the straggler ran. Measured: a 12s hung runner
    returned in 0.22s and the process exited at 12.36s; 3s -> 3.42s.

    The gate runs inside a git hook, so that is `git push` HANGING after
    aramid has already decided -- and it is not bounded by `[timeouts]`,
    because `runners.base.run_subprocess` passes `timeout_s` to
    `communicate()`, which does not cover `subprocess.Popen`. A runner stuck
    in process creation hangs the hook with no ceiling at all (a test capped
    at 60s was measured running past 600s on this repo).

    Detaching the pool's threads from `concurrent.futures._threads_queues`
    looks like the one-line fix and is NOT one: measured at 10.21s against
    10.23s unfixed, because `threading._shutdown` joins non-daemon threads
    whatever the futures module thinks. `t.daemon = True` cannot be set after
    a thread has started, so getting daemons at all means owning them here.
    Daemon threads exit in 0.63s. Guarded by
    test_the_process_can_exit_while_an_abandoned_runner_is_still_running,
    which measures a CHILD process because interpreter shutdown is not
    observable from inside the interpreter doing it.

    THE TRADE, stated plainly: a daemon thread is killed at interpreter exit,
    so an abandoned runner's child process can outlive the gate. Its result
    was already discarded as TIMEOUT, and run_subprocess deliberately launches
    children detached (CREATE_NEW_PROCESS_GROUP / start_new_session) so they
    are not ours to reap either way. A short-lived orphan analyzer is strictly
    better than a hung push.
    """
    results: dict[str, RunnerResult] = {}
    if not selected:
        return results

    outcomes: dict[str, tuple[bool, object]] = {}
    lock = threading.Lock()
    all_done = threading.Event()
    pending = len(selected)

    def _work(key: str, module) -> None:
        nonlocal pending
        try:
            outcome = (True, module.run(ctx))
        except Exception as exc:  # a runner raising is a crash, not a pipeline failure
            outcome = (False, exc)
        with lock:
            outcomes[key] = outcome
            pending -= 1
            if pending == 0:
                all_done.set()

    for key, module in selected.items():
        threading.Thread(target=_work, args=(key, module), daemon=True,
                         name=f"aramid-runner-{key}").start()

    # Same duration measured from the same point as the wait() this replaces,
    # so run_gate's gate_deadline argument below is unaffected.
    all_done.wait(timeout=budget_s)

    with lock:
        finished = dict(outcomes)
    for key in selected:
        if key not in finished:
            results[key] = RunnerResult(
                key, ToolState.TIMEOUT,
                stderr=(f"aramid: {key} was still running when the gate's {budget_s:g} s "
                        f"budget expired; abandoned, its output discarded"))
            continue
        ok, value = finished[key]
        results[key] = value if ok else RunnerResult(key, ToolState.CRASHED,
                                                     stderr=str(value))
    return results


def _flatten(results: dict[str, RunnerResult]) -> list[RunnerResult]:
    """Expand deps.py's `.sub_results` (mixed py+js audits collapse into one
    top-level RunnerResult -- see aramid.runners.deps module docstring) so
    each real sub-tool gets its own degraded flag and log file."""
    flat: list[RunnerResult] = []
    for r in results.values():
        subs = getattr(r, "sub_results", None)
        flat.extend(subs) if subs else flat.append(r)
    return flat


# Tail of stdout kept per runner per run. Bounded because there is no log
# rotation: an unbounded copy of every semgrep JSON report would grow
# `.aramid/logs` without limit. The TAIL is the half worth keeping -- pytest
# prints its short summary last.
_LOG_STDOUT_CAP = 64 * 1024


# Runners whose stdout is NEVER persisted, whatever their exit code.
#
# gitleaks is the one runner whose output can quote secret material, and the
# scrubber cannot help exactly when it matters: `_write_logs` scrubs with the
# secrets recovered from THIS run's successfully PARSED gitleaks findings, so a
# gitleaks that crashed or timed out mid-scan parses nothing, hands the
# redactor an EMPTY list, and its stdout is written verbatim --
# `.github/scripts/dump_aramid_logs.py` then prints every log to a PUBLIC CI
# job log under `if: failure()`. GitHub masks registered `secrets.*` values,
# not secrets found in repository content.
#
# Nothing diagnostic is lost. runners/gitleaks.py passes `--report-format json
# --report-path <file>`, so findings go to a file `_log_body` never reads and
# stdout carries only a banner and a count; failures explain themselves on
# stderr, which is still persisted.
#
# The FN-38 second pass (`gitleaks-inline`) is the same tool with the same
# report: its OK result's raw is the leaks a `gitleaks:allow` comment hid,
# Secret fields included, and it exits 1 whenever there is one.
_NO_STDOUT_TOOLS = frozenset({"gitleaks", inline.GITLEAKS})


def _degraded_reasons(flat_results: list[RunnerResult]) -> dict[str, str]:
    """Tool name -> why it could not vouch for anything this run, for every
    result in a `_BAD_STATES` state. This is the ONE computation behind
    `GateResult.degraded` (its sorted keys), `degraded_reasons`, the console's
    `skipped (degraded tools)` list and the run row's `degraded` map, so the
    four cannot disagree about which tools degraded. `run_gate` merges an
    armed producer's git timeout (`_producer_hung`) into it before any of the
    four reads it.

    A TIMEOUT from `run_subprocess` carries the measured wall time; the bare
    one `_run_selected` builds for a runner abandoned at the gate's budget
    carries none, and says so rather than claiming 0 s. A wall-clock timeout
    whose tree had sat idle up to the deadline (`idle_s`) says that too: at
    the default stall window it is the only sign of a hang. Text only --
    `_stalled_tools` never reads `idle_s`."""
    reasons: dict[str, str] = {}
    for r in flat_results:
        if r.state is ToolState.TIMEOUT:
            if r.stalled_s is not None:
                reasons[r.tool] = (f"stalled: no CPU or output for {r.stalled_s:.0f} s "
                                   f"(killed after {r.duration_s:.0f} s)")
            elif r.idle_s is not None:
                reasons[r.tool] = (f"timeout after {r.duration_s:.0f} s "
                                   f"(no CPU or output for the last {r.idle_s:.0f} s)")
            else:
                reasons[r.tool] = (f"timeout after {r.duration_s:.0f} s" if r.duration_s
                                   else "timeout (gate budget expired)")
        elif r.state is ToolState.MISSING:
            reasons[r.tool] = "not found"
        elif r.state is ToolState.CRASHED:
            said = (r.stderr or "").strip()
            if r.reason:
                # The runner stated why (`RunnerResult.reason`, opt-in): a
                # pip-audit that wrote no report names its own error line.
                reasons[r.tool] = r.reason
            elif r.returncode == 0 and said.startswith("aramid: "):
                # aramid refused before any process exited (gitleaks' range
                # check, an inline pass that raised): its own sentence is the
                # reason, not an exit no program made (interop round 346).
                reasons[r.tool] = said.removeprefix("aramid: ").splitlines()[0]
            else:
                reasons[r.tool] = f"crashed (exit {r.returncode})"
    return reasons


# The `degraded` key for files no tool was handed because their name is not
# valid UTF-8 (operator decision 2026-11-22): a gap in what the run scanned,
# so the verdict, the run row and `--strict` see it. Not BLOCK-tier: the
# default hooks pass it with the gap shown, `--strict` refuses it, and
# `--accept-degraded` is the way through, as for any degraded tool.
UNREADABLE_NAMES = "non-utf8-names"
_NAMES_SHOWN = 5


def _left_out_reason(names: list[str]) -> str:
    """The `UNREADABLE_NAMES` reason: how many files, and the first few."""
    shown = ", ".join(gitutil.shown_name(n) for n in names[:_NAMES_SHOWN])
    more = len(names) - _NAMES_SHOWN
    files = "file" if len(names) == 1 else "files"
    return (f"{len(names)} {files} not handed to any tool: name not valid UTF-8: {shown}"
            + (f" and {more} more" if more > 0 else ""))


def _stalled_tools(flat_results: list[RunnerResult]) -> tuple[str, ...]:
    """The tools the stall watchdog killed this run, from the FIELD -- never
    from reason text, which a tool's own stderr could imitate."""
    return tuple(sorted({r.tool for r in flat_results
                         if r.state is ToolState.TIMEOUT and r.stalled_s is not None}))


def _producer_hung(degraded: dict[str, str], tool: str, rule: str,
                   exc: gitutil.GitTimeout, gate: Gate, cfg) -> None:
    """FN-21: a pre-push producer whose git did not answer checked nothing.
    Armed -- `policy.classify` would BLOCK its finding, the question the
    override refusal asks too -- it is a BLOCK-tier tool that could not vouch,
    so it joins `degraded`: the push is refused unless the operator accepts
    the degradation with a reason. Disarmed (the bake) it stays what it always
    was, no finding: a bake producer cannot refuse a push by finding
    something, so it must not refuse one by failing to look."""
    if policy.classify(tool, rule, "medium", gate, cfg)[1] is Verdict.BLOCK:
        degraded[tool] = f"git did not answer: {exc}"


def gating_blocks(findings) -> list[Finding]:
    """The findings that refuse a gate on their own: every BLOCK but the
    `tests-tool-missing` explanation of a degradation (step 8 of `run_gate`
    says why that one is excluded, and why by tool AND rule). `cmd_check`
    counts them onto the run's row (FN-24), so the count and the exit code
    share this one predicate rather than two copies of it."""
    return [f for f in findings
            if f.verdict is Verdict.BLOCK
            and not (f.tool == "tests" and f.rule == tests.TOOL_MISSING_RULE)]


def _log_body(r: RunnerResult) -> str:
    """What to persist for one runner: stderr, plus stdout when the run had a
    problem -- except for `_NO_STDOUT_TOOLS` above, whose stdout is never kept.

    stderr alone was not enough, and the gap was worst exactly where it hurt
    most. Measured 2026-08-07: a failing `[tests]` command returns
    `state=OK, returncode=1` with **zero** bytes of stderr and its whole
    pytest report -- the only thing naming the failing test -- on stdout. So
    the BLOCK-tier gate that stops a push wrote an EMPTY log and reported
    `python exited 1: test suite failed`, with no surface anywhere that could
    say which test. A `windows-latest / py3.14` leg hit precisely that, passed
    on re-run, and the flake could not be identified.

    stdout is written only when `state` is not OK or the exit code is
    non-zero. A clean ruff or semgrep puts its entire JSON report on stdout
    and it is ALREADY surfaced as findings; copying it on every green run
    would grow the log directory for nothing.

    When there is no stdout to add, the body is byte-identical to the
    pre-2026-08-07 format -- no headers, no blank lines -- so nothing that
    reads these files sees a gratuitous change.
    """
    err = r.stderr or ""
    out = r.raw or ""
    if (not out or r.tool in _NO_STDOUT_TOOLS
            or (r.state is ToolState.OK and r.returncode == 0)):
        return err
    if len(out) > _LOG_STDOUT_CAP:
        out = (f"[{len(out) - _LOG_STDOUT_CAP} earlier bytes truncated]\n"
               f"{out[-_LOG_STDOUT_CAP:]}")
    body = f"--- stdout ---\n{out}"
    return f"{body}\n--- stderr ---\n{err}" if err else body


def _examined_by_tool(flat_results: list[RunnerResult]) -> dict[str, set[str]]:
    """What each runner can VOUCH for having analyzed, keyed by tool name.

    `state is OK` alone conflates "ran and found nothing" with "ran over
    nothing" -- ruff exits 0 with zero findings both for a clean file and for
    one the repo's own `exclude` config skips -- so resolution keyed on
    scope_files credited runners for files they never opened, recording false
    repairs. A runner reporting None is absent from this map and falls back
    (ledger.record_run); a runner reporting the empty set is present and
    blocks resolution outright.

    The KEY here is `RunnerResult.tool`, and `ledger.record_run` looks it up
    by the tool stamped on each Finding. Those two must agree or the lookup
    misses, `tool_scope` comes back None, and resolution SILENTLY falls back
    to the pre-fix behaviour -- the hole reopens with nothing to show for it.
    They only agree because every adapter restamps: `run_subprocess` names a
    result after `Path(argv[0]).name`, which is "tsc.cmd" on win32, "cargo"
    for clippy and "python" for the tests runner. `tests/unit/
    test_examined_tool_keys_match_findings.py` pins that agreement.
    """
    return {r.tool: set(r.examined) for r in flat_results
            if r.state is ToolState.OK and r.examined is not None}


def _write_logs(root: Path, run_id: str, flat_results: list[RunnerResult],
                 raw_secrets: list[str]) -> dict[str, str]:
    """Write each runner's captured output, and RETURN what was written.

    The return value is what lets the reporter point a reader at the full
    output for a finding whose location is a `<...>` marker and therefore
    discriminates nothing. It is built from the files this function actually
    wrote rather than reconstructed downstream from `{tool}-{run_id}.log`,
    because only here is it known which runners produced a result at all --
    consumer findings (mutation, llm) never reach this function.
    """
    logs_dir = root / ".aramid" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    for r in flat_results:
        scrubbed = redact.scrub(_log_body(r), raw_secrets)
        (logs_dir / f"{r.tool}-{run_id}.log").write_text(scrubbed, encoding="utf-8")
        # Repo-relative with forward slashes: this is printed for a human to
        # paste, and a backslashed absolute path is both machine-specific and
        # awkward to quote in a shell.
        written[r.tool] = f".aramid/logs/{r.tool}-{run_id}.log"
    return written


# --------------------------------------------------------------- overrides ---

def _overrides_from_ledger(ledger: Ledger) -> list[OverrideRecord]:
    records = []
    for finding_id, rec in ledger.open_findings().items():
        if rec.get("status") == "overridden":
            records.append(OverrideRecord(
                id=finding_id, tool=rec.get("tool", ""), rule=rec.get("rule", ""),
                path=normalize_path(rec.get("file", "")), reason=rec.get("reason", "")))
    return records


# -------------------------------------------------------------------- run ----

def _certified_revs(certified) -> tuple[str, ...]:
    """The revisions a pre-push gate run certifies, for resolvers that read
    file content: every pushed ref's local sha as git handed it to the
    hook, then HEAD as pinned at the start -- deduplicated, in that order.
    HEAD alone when there is no certification (a hand-run gate)."""
    if certified is None:
        return ("HEAD",)
    revs = [r.local_sha for r in certified.refs if r.local_sha]
    if certified.head_at_start:
        revs.append(certified.head_at_start)
    return tuple(dict.fromkeys(revs)) or ("HEAD",)


def _certified_pushes(certified) -> tuple:
    """The refs git handed the pre-push hook, each with what the remote had
    there: where departure finds the remote default branch as the push leaves
    it, and the tracking refs the push replaces (llm-review 8cdf845ab278).
    Empty without a certification."""
    return certified.refs if certified is not None else ()


# The labels a gitleaks row can carry: the tool's own, and FN-38's inline
# label for a hit a marker or a repo file hid.
_GITLEAKS_LABELS = (gitleaks.NAME, inline.GITLEAKS)


def _rescan_before_closing(root: Path, mode: str, certified, ledger: Ledger,
                           findings: list[Finding], scope_tools: set[str],
                           scope_files: set[str], ref_for, salt: bytes, gate: Gate,
                           classify, gate_deadline: float | None) -> frozenset[str]:
    """The ids of open gitleaks rows a scan of the whole file still finds
    (OPERATOR 2026-10-25, "Re-scan before closing"), for `record_run`.

    A staged or range gitleaks scan reads a patch: `git --staged` and `git
    --log-opts` report only the lines the commit or push ADDS. A secret on a
    line the change leaves alone was therefore never reported, and
    `record_run` wrote its open row `fixed` because its file was in scope: a
    false repair of a BLOCK-tier secret (measured 2026-10-25 at 142ec17, in
    both modes, under all four labels a row can come from). So the rows it
    would close are re-scanned whole, as committed -- the index at
    pre-commit, every certified revision at pre-push -- and only what that
    scan no longer finds may close. Ids only: a vouched row is present, never
    detected, so it blocks nothing the patch scan did not.

    Only when such a row exists, and never for `--all`, which scans whole
    files already. A label the re-scan cannot vouch for, and a re-scan that
    fails outright, keep their rows open: no answer is not "gone". Neither
    degrades gitleaks, whose own scan ran: whether a row may close is not
    what blocks a commit."""
    if mode not in ("staged", "range"):
        return frozenset()
    present = {f.id for f in findings}
    rows = {fid: rec for fid, rec in ledger.open_findings().items()
            # Every status `record_run` would close (round 363: overridden too).
            if rec.get("status") in ledger_mod.RESOLVABLE_STATUSES and fid not in present
            and rec.get("tool") in _GITLEAKS_LABELS and rec.get("tool") in scope_tools
            and rec.get("file") in scope_files}
    if not rows:
        return frozenset()
    files = sorted({rec["file"] for rec in rows.values()})
    found: set[str] = set()
    vouched = set(_GITLEAKS_LABELS)
    try:
        for rev in ((":",) if mode == "staged" else _certified_revs(certified)):
            raws, ok = gitleaks.rescan(root, files, rev, gate_deadline)
            found |= {f.id for f in normalize(raws, root, ref_for, salt, gate, classify)}
            vouched &= ok
    except Exception as exc:
        print(f"aramid: gitleaks could not re-scan {len(files)} file(s) before closing "
              f"their rows ({type(exc).__name__}); {len(rows)} row(s) stay open",
              file=sys.stderr)
        return frozenset(rows)
    return frozenset(fid for fid, rec in rows.items()
                     if fid in found or rec["tool"] not in vouched)


def run_gate(root: Path, gate: Gate, mode: str, cfg: config_mod.Config, ledger: Ledger,
             accept_degraded: str | None = None, *,
             clock: Callable[[], str] = _default_clock,
             run_id: str | None = None,
             certified=None) -> GateResult:
    """`certified` (a `pushrefs.Certification`, pre-push only): the refs
    git handed the hook, pinned by `commands.check` BEFORE this call. They
    are re-resolved after the last runner returns; a ref that moved is
    carried on `GateResult.refs_moved` and on the run row, and `cmd_check`
    fails the gate on it (interop round 176: over smart HTTP git ships the
    tip as of hook EXIT, so a commit made during the gate ships ungated)."""
    # The one gate-side source of the launcher's stall window: check, init and
    # rebaseline all reach runners through here. Before anything can launch.
    apply_stall_window(cfg)
    run_id = run_id if run_id is not None else uuid.uuid4().hex
    at = clock()

    # 1. file set for mode, then the always-on ignore-path filter (spec §8b).
    left_out: list[str] = []
    raw_files, rng, widened_cause = _discover_files(root, mode, left_out)
    files = config_mod.filter_paths(raw_files, cfg)
    # A name the ignore-path filter would have dropped anyway is no gap.
    unreadable = config_mod.filter_paths(left_out, cfg)
    # What this run cannot vouch for, under the name a finding about it was
    # recorded with: gitleaks' commit scan reads git itself and still catches
    # a secret in such a file, so its row must not close here (record_run).
    unvouched = frozenset(gitutil.reported_name(n) for n in left_out)
    # Composed AFTER the filter so the count is what the runners were actually
    # handed. `_discover_files` returns the cause; only here is the number real.
    scope_widened = (f"scanned all {len(files)} tracked file(s), not this "
                     f"push's changes: {widened_cause}") if widened_cause else None

    # 2. build the shared RunContext (stack detection feeds runner
    #    applicability), then select applicable runners for this gate.
    # Regression pack replay (Task 15, spec §5): the committed pack, if
    # present and not disabled via aramid.toml's [pack].enabled, rides along
    # as an extra semgrep --config so a reintroduction is caught by the
    # NORMAL gates (pre-commit/pre-push), not merely at the next drain.
    pack_file = root / RULES_REL_PATH
    extra_configs = ((str(pack_file),)
                     if cfg.pack.get("enabled", True) and pack_file.exists() else ())
    # `[tests]` (schema v1's top-level `test_command` shipped documented but
    # with no read site anywhere; it is consumed as a fallback rather than
    # orphaned beside a new key doing the same job -- `[tests].command` wins).
    tests_cfg = cfg.tests if isinstance(cfg.tests, dict) else {}
    # Computed here (not after ctx construction, as before) so it can ride
    # onto RunContext.gate_deadline as an ABSOLUTE instant, captured BEFORE
    # _select_runners/detect_tests() or any other pre-flight filesystem
    # work below runs: runners.tests's dual pytest+npm path needs to
    # measure "time left" against the SAME origin _run_selected's own
    # budget wait (`all_done.wait(timeout=budget_s)`) effectively uses, not a
    # fresh clock restarted after its own detect_tests() walk -- two
    # differently-anchored clocks is what let a completed suite's real
    # result be silently replaced by a bare pipeline-level TIMEOUT (review
    # B2 follow-up). See RunContext.gate_deadline's docstring for the
    # single-origin argument in full, including why leaving
    # _run_selected's own wait() as a duration (rather than also
    # recomputing it from this deadline) is still safe: every step between
    # this line and _run_selected's wait() call below (_select_runners
    # included) can only ADD time before wait() starts counting, never
    # subtract it, so wait()'s effective cutoff is provably >= this
    # deadline -- never earlier.
    # THE BUDGET FOLLOWS THE WORK, NOT ONLY THE GATE TIER. `--all` scans the
    # whole tracked tree, which cannot fit the interactive pre-commit budget
    # -- 5 s by default, because a commit hook has to feel instant. Measured:
    # a full-tree gitleaks scan of this repo takes 9.4 s, so `aramid check
    # --all` (whose gate DEFAULTS to pre-commit) degraded the BLOCK-tier
    # secret scanner every time, and reported it as "skipped (degraded)".
    #
    # `_BUDGET_KEY` already carries this intent -- `Gate.ALL` maps to
    # "pre_push" -- but `Gate.ALL` is unreachable from the CLI, so the mode
    # never reached it. Keyed on mode rather than gate so the ORDINARY
    # pre-commit path (staged, a handful of files) keeps its tight budget:
    # that is the one that runs on every commit.
    budget_s = cfg.timeouts.get(_budget_key(gate, mode), 60.0)
    gate_deadline = time.monotonic() + budget_s
    # detect_tests() is a filesystem walk -- cached on RunContext (Task 4,
    # review M6+B7) so _is_applicable, _tests_config_notices, and
    # runners.tests.run() each read the SAME result instead of each
    # repeating the walk. Computed here, AFTER gate_deadline's own origin
    # is captured, for the identical single-origin reason gate_deadline's
    # docstring gives for detect_package_manager/detect_stacks below: this
    # walk must count against the budget, never be free relative to it.
    detected_tests = detect_tests(root)
    # One walk for both the JS directories gated below the root and the
    # "not gated" notices, after the deadline's origin for the same reason.
    unrooted = detect_unrooted_stacks(root)
    ctx = RunContext(root=root, files=files, rng=rng,
                      js_dirs=tuple(nested_js_dirs(root, unrooted)),
                      pkg_manager=detect_package_manager(root),
                      stacks=detect_stacks(root, root),
                      extra_semgrep_configs=extra_configs,
                      force_refresh=(mode == "all"),
                      full_tree=(mode == "all"),
                      test_command=config_mod.effective_test_command(cfg),
                      test_timeout_s=tests_cfg.get("timeout_s"),
                      tests_enabled=tests_cfg.get("enabled", True),
                      gate_deadline=gate_deadline,
                      detected_tests=detected_tests,
                      cargo_audit_warnings=(cfg.deps or {}).get(
                          "cargo_audit_warnings", False),
                      # The one place a sink is provided: a runner that can
                      # read progress off its child (tests) reports through
                      # it to stderr, which git relays live to the terminal a
                      # push was typed in. Consumers build their own ctx and
                      # get the default None -- the drain stays silent.
                      progress=progress_mod.StderrReporter(),
                      # Interop round 326: what `[semgrep]` bounds semgrep to.
                      semgrep_limits=semgrep.limit_args(getattr(cfg, "semgrep", None)),
                      # FN-38: the gate, and only the gate, asks ruff, gitleaks
                      # and semgrep what the repo's own markers hid. The
                      # RESOLVED list, so a repo's additions are asked about
                      # too (runners/inline.py).
                      inline_pass=True,
                      ruff_block_rules=tuple(
                          (cfg.block_rules or {}).get("ruff", {}).get("block", ())))
    selected = _select_runners(gate, ctx)

    # 3. run concurrently under the gate's wall-clock budget.
    # Both notice sources answer the same question -- "is this gate reporting
    # nothing because there is nothing, or because it never ran?" -- so they
    # print together, before any runner does. The walk behind
    # unrooted_stack_notices was done above, AFTER gate_deadline is captured
    # for the same single-origin reason detect_tests is: it must count
    # against the budget.
    for notice in (_tests_config_notices(gate, ctx, budget_s)
                   + unrooted_stack_notices(root, unrooted)
                   + unlinted_js_notices(root, ctx.js_dirs)):
        print(notice, file=sys.stderr)
    results = _run_selected(selected, ctx, budget_s)
    flat_results = _flatten(results)

    # 4/5. parse every result -> RawFindings (deps.parse recurses into its
    # own sub_results already, so top-level results are enough here).
    all_raws: list[RawFinding] = []
    for key, result in results.items():
        all_raws.extend(selected[key].parse(result, ctx))
    # FN-38: a hit a repo's own marker hid counts only if it would have BLOCKED
    # here. Before normalize, so a dropped one never gets an id or a row.
    all_raws = inline.block_tier_only(
        all_raws, lambda tool, rule, sev: policy.classify(tool, rule, sev, gate, cfg)[1])

    # TDD gate (1a): synchronous git-fact code-without-test producer. PRE_PUSH
    # only; joins the raw stream so classify/fingerprint/ratchet/overrides all
    # apply. Fail-open inside tdd.scan for every error but a git that did not
    # answer, which comes up here and is decided by arming (FN-21).
    rp_proven_red: set[str] = set()
    producer_degraded: dict[str, str] = {}
    if gate is Gate.PRE_PUSH:
        try:
            all_raws.extend(tdd.scan(ctx, cfg))
        except gitutil.GitTimeout as exc:
            _producer_hung(producer_degraded, tdd._TOOL, tdd.RULE, exc, gate, cfg)
        # Red-first proof (sub-project 3): the range's changed test files run
        # against the range base -- rc 0 there means the test was never red.
        # Same pre-normalize seam as tdd.scan, and the same one exception to
        # its fail-open; a hung red-proof proves nothing red.
        # ctx.rng falsy (first push / staged / all) makes it a silent no-op.
        try:
            rp_raws, rp_proven_red = red_proof.scan_scoped(ctx, cfg)
            all_raws.extend(rp_raws)
        except gitutil.GitTimeout as exc:
            _producer_hung(producer_degraded, red_proof._TOOL, red_proof.RULE, exc, gate, cfg)

    # secrets never land in logs, raw -- collected before writing them out.
    raw_secrets = [r.secret for r in all_raws if r.secret]
    log_paths = _write_logs(root, run_id, flat_results, raw_secrets)

    # second ignore-path pass: drop any raw finding for an ignored path
    # BEFORE fingerprinting, regardless of whether it ever went through
    # ctx.files (gitleaks scans by git-log range, not by file list).
    raws_in_scope = [r for r in all_raws if not config_mod.is_ignored(r.file, cfg.ignore_paths)]

    salt = redact.load_or_create_salt(root / ".aramid")
    ref_for = _ref_for_builder(mode, root, rng)
    classify = functools.partial(policy.classify, cfg=cfg)
    findings = normalize(raws_in_scope, root, ref_for, salt, gate, classify)

    # 6. overrides (ledger-recorded WARN overrides) + suppressions (BLOCK
    # suppressions + reasonless-suppression synthetic WARN findings).
    overrides = _overrides_from_ledger(ledger)
    suppress_records, suppress_warnings = config_mod.load_suppressions(root)
    findings = findings + suppress_warnings
    findings, stale = policy.apply_overrides(findings, overrides, suppress_records)

    # 7. record this run; enforce the pre-push no-new-warnings ratchet.
    scope_tools = {r.tool for r in flat_results if r.state is ToolState.OK}
    degraded_reasons = {**_degraded_reasons(flat_results), **producer_degraded}
    if unreadable:
        degraded_reasons[UNREADABLE_NAMES] = _left_out_reason(unreadable)
    stalled = _stalled_tools(flat_results)
    scope_files = set(files)
    # What each runner can VOUCH for having analyzed. `state is OK` alone
    # conflates "ran and found nothing" with "ran over nothing" -- ruff exits
    # 0 with zero findings both for a clean file and for one the repo's own
    # `exclude` config skips -- so resolution keyed on scope_files credited a
    # runner for files it never opened, recording false repairs. A runner that
    # reports None is absent here and falls back (ledger.record_run).
    examined_by_tool = _examined_by_tool(flat_results)
    # Local import: toolset.py imports this module at module scope (and reads
    # GATE_RUNNER_KEYS/_is_applicable through it at call time), so importing
    # it here at module scope would be circular (mirrors ledger.compact()'s
    # identical fix for the queue.py/ledger.py cycle, ledger.py:155).
    from aramid import toolset
    selected_tools = toolset.selected_tool_names(root, cfg, ctx.js_dirs)
    # `root=` opts this run into resolving findings whose file has LEFT the
    # repo. Deliberately passed here and nowhere else: init._scan_history
    # records historical gitleaks findings whose paths belong to old commits
    # and usually do not exist at HEAD, so the same flag there would clear
    # every historical secret on sight (see ledger._departed).
    # Computed HERE because this is the only place that holds the gate and the
    # config at the same time. `status` cannot re-derive it later: it reads a
    # historical event and has neither the gate's runner list as it was, nor
    # the config as it was. Never raises -- a diagnostic that takes down the
    # gate is worse than one that degrades to the older, blinder rule.
    try:
        expected_tools = toolset.expected_tool_names(root, cfg, gate, ctx.js_dirs)
    except Exception:
        expected_tools = None
    # Drift: every certified ref re-resolved AFTER the last runner returned
    # and BEFORE the row is written, so the row says what the gate saw at
    # exit. Nothing here can raise (pushrefs fails closed by returning a
    # moved ref with `after=None`, never an exception).
    still_found = _rescan_before_closing(root, mode, certified, ledger, findings, scope_tools,
                                         scope_files, ref_for, salt, gate, classify,
                                         gate_deadline)
    moved = pushrefs.drift(root, certified) if certified is not None else None
    head_at_exit = pushrefs.head(root) if certified is not None else None
    new_ids = ledger.record_run(run_id, at, str(gate), scope_tools, scope_files, findings,
                                selected_tools=selected_tools,
                                expected_tools=expected_tools, root=root,
                                examined_by_tool=examined_by_tool,
                                # Every runner has returned by here; this is
                                # the wall clock the ledger could not carry
                                # while `at` was its only timestamp.
                                finished_at=clock(),
                                certified=certified, refs_moved=moved,
                                head_at_exit=head_at_exit,
                                degraded=degraded_reasons,
                                stalled=list(stalled),
                                # What departure is asked of (FN-58): the
                                # certified revisions, HEAD at pre-commit.
                                revs=_certified_revs(certified),
                                pushed=_certified_pushes(certified),
                                still_found=still_found,
                                unvouched_files=unvouched)

    # record_run above can NEVER resolve a whole-suite finding: those carry the
    # synthetic `<test-suite>` marker, which is not a path and so is never in
    # scope_files. Without this call they are immortal -- one failed or
    # timed-out suite leaves a BLOCK-tier finding open through every later
    # green run (seen in aramid's own ledger: detected 2026-07-12, still open
    # weeks and thousands of passing tests later).
    #
    # Gated on the REGISTRY KEY, not on a result's `.tool` label: those two
    # diverge for exactly this slot, as the BLOCK_TIER_KEYS comment above
    # already documents (`.tool` is Path(argv[0]).name -- "pytest", "npm", or
    # "python" under a configured [tests].command). Deliberately outside the
    # PRE_PUSH block so `check --all` clears stale suite findings too;
    # pre-commit never runs tests, so the slot is absent and this no-ops.
    _tests_result = results.get("tests")
    tests_gate.auto_resolve_tests(
        ledger, run_id, at, {f.id for f in findings},
        suite_completed=(_tests_result is not None
                         and _tests_result.state is ToolState.OK))
    # Nor a finding for a suppression entry with no reason: its tool,
    # `aramid`, is no runner's label (FN-39).
    config_mod.resolve_reasonless(ledger, run_id, at, {f.id for f in suppress_warnings})

    # Bound for EVERY path, not only the pre-push one: pre-commit never
    # ratchets, and a name defined only inside the branch below would raise on
    # any other gate the moment the return statement reads it.
    ratchet_escalated: tuple = ()

    if gate is Gate.PRE_PUSH:
        # ---- THE RATCHET, AND THE ONE RULE THAT GOVERNS ITS EXEMPTION LIST --
        # A new WARN escalates to BLOCK so warning debt cannot accumulate. The
        # governing principle for the exemptions, settled by the maintainer's
        # delegation in interop round 38 (round 21 declined to take it, round
        # 38 granted it):
        #
        #   A new WARN finding is ratchet-exempt if and only if the push's
        #   author cannot make it go away by changing what they are pushing.
        #
        # One falsifiable question per candidate, deliberately phrased as a
        # single test rather than the two-clause "not caused by this push AND
        # no remedy but suppression". The two-clause form is ambiguous on
        # exactly the entry that discriminates: a push that upgrades pnpm DOES
        # cause DEPS_SHAPE_DRIFT_RULE (the audit tool's output shape changed),
        # so "not caused by this push" fails -- yet the author still cannot fix
        # it, because the fix belongs to aramid's parser. The one-question form
        # admits it cleanly and for the right reason.
        #
        # Admitted under the principle:
        #   DEPS_SHAPE_DRIFT_RULE      -- aramid cannot parse the audit output;
        #                                 the remedy is a change to aramid.
        #   NAME_CARGO_AUDIT_WARNINGS  -- an upstream RUSTSEC informational
        #                                 advisory is a publication event,
        #                                 usually with no fix available. This is
        #                                 guarantee 3 of three from round 20 (a
        #                                 MAINTAINER decision; do not reverse it
        #                                 here). Round 21 asked that it arrive
        #                                 under a principle rather than as a
        #                                 fourth ad-hoc entry -- it now does.
        #
        # DOCUMENTED EXCEPTION -- admitted by a different, named mechanism:
        #   tdd, red-proof   -- these FAIL the principle (the author caused them
        #                       and can fix them: write the test, make it red
        #                       first). They are exempt only because an operator
        #                       DELIBERATELY DISARMED the producer; `aramid arm`
        #                       ends that. Kept in this list by tool name rather
        #                       than moved, because the post-ratchet region below
        #                       is regression-pinned by shape.
        #   the LLM + mutation gates -- the SAME disarm mechanism, implemented
        #                       structurally by being appended after this block.
        #                       Stated here so the third mechanism is explicit
        #                       rather than an accident of ordering.
        #   inline markers (FN-38, runners/inline.py) -- also FAIL the principle:
        #                       the author can remove the marker, or accept it
        #                       with a reasoned suppressions entry. Exempt
        #                       because the producer ships DISARMED (WARN-only
        #                       until arming is decided), and for the reason
        #                       that makes disarming necessary: on the first
        #                       push after upgrading, every marker the repo
        #                       already carries is a NEW id, so escalating
        #                       would refuse that push for markers nobody added
        #                       in it. Matched on label AND rule, never on rule
        #                       alone.
        #
        # NOT exempt, decided under the principle (round 38):
        #   semgrep's WARN-only bake -- the bake exists to absorb the EXISTING
        #                       backlog, and it still does: baselined findings
        #                       are not in `new_ids`, so the ratchet never
        #                       touches them. Holding NEW code to the standard
        #                       is the ratchet working, not the bake failing.
        #   clippy           -- a lint the author wrote and can fix.
        #   ruff             -- the same (FN-32). A ruff WARN recorded at
        #                       pre-commit is already seen and stays a WARN; one
        #                       first seen here came from a commit that skipped
        #                       the hook, and is held to the push's standard.
        #
        # NEW means new to this ledger OR held by a push the ratchet refused
        # (channel round 360). The refused push's own record_run is what made
        # the finding known, so `new_ids` alone let an identical retry through.
        # check.py writes the hold; `Ledger.ratchet_held_ids` says when it ends.
        held = ledger.ratchet_held_ids()

        def _escalates(f) -> bool:
            return ((f.id in new_ids or f.id in held) and f.verdict is Verdict.WARN
                    and f.rule != deps.DEPS_SHAPE_DRIFT_RULE
                    and f.tool not in ("tdd", "red-proof",
                                       deps.NAME_CARGO_AUDIT_WARNINGS)
                    and not (f.tool in inline.TOOLS and f.rule == inline.RULE))

        # Captured here, not re-derived downstream: this is the only place that
        # holds both the pre- and post-ratchet verdict. A reader given only the
        # post-ratchet findings cannot tell an escalated WARN from an intrinsic
        # BLOCK -- `f.id in new_ids` is not sufficient, since a brand-new
        # finding can be BLOCK on its own merits.
        ratchet_escalated = tuple(f.id for f in findings if _escalates(f))
        findings = [
            replace(f, verdict=Verdict.BLOCK) if _escalates(f) else f
            for f in findings
        ]

    # Phase 2b (spec section 5) + 1b: the pre-push LLM and mutation ledger
    # gates -- zero tokens, DB reads. Auto-resolve runs FIRST so fixed findings
    # never block. The gate producers are appended AFTER the ratchet above, so
    # a disarmed (WARN) finding is ratchet-exempt and never auto-escalates.
    if gate is Gate.PRE_PUSH:
        review_mod.auto_resolve_llm(root, ledger, run_id, at, revs=_certified_revs(certified),
                                    pushed=_certified_pushes(certified))
        # Departed-file resolution. Sits HERE and not in the `mode == "range"`
        # nest below for the same reason auto_resolve_llm does: the guards
        # there protect resolvers that read scope_files, and this one derives
        # nothing from the range -- it asks only whether a file is still in a
        # certified revision or on a branch as its own (FN-58), which is true
        # or false identically under "all", "staged", and a rangeless "range".
        #
        # No listed producer's own rule can clear a finding whose FILE is gone:
        # red-proof needs a base-tree pytest run on it; tdd and mutation need
        # the push to have touched it, and a deleted path is never in
        # scope_files (discovery filters --diff-filter=ACMR). record_run cannot
        # either -- it gates on `tool in scope_tools`, which holds runner
        # labels, and none of these emit a RunnerResult. mutation is further
        # out of reach because the DRAIN records it, passing no root at all.
        #
        # OPT-IN, ONE NAME AT A TIME, and the list is a whitelist on purpose.
        # Relaxing record_run's tool gate instead would cover every producer in
        # one line and silently resolve those whose stored `file` is not a path
        # -- dast writes "GET /login", which does not exist, joins to
        # root/GET/login, passes containment, and reads as departed. A name
        # belongs here only if its findings are anchored to a real
        # repo-relative path. See ledger.resolve_departed for who is still out
        # and why.
        _departed_present = {f.id for f in findings}
        for _producer in ("red-proof", "tdd", "mutation"):
            ledger_mod.resolve_departed(ledger, run_id, at, root=root,
                                        tool=_producer,
                                        present_ids=_departed_present,
                                        revs=_certified_revs(certified),
                                        pushed=_certified_pushes(certified))
        # Departed-LINE resolution, mutation only, and here for the same
        # reason: whether a survivor's line is still in its file does not
        # depend on the push delta. A survivor is regenerated from (op,
        # path, line content); once the line is rewritten the drain's
        # re-test regenerates nothing and can neither kill nor re-report
        # it, gap_addressed has already parked it `pending_retest` (the
        # rewrite touched the source), and file_departed needs the whole
        # file gone -- so it sat there forever. The gate reads the file at
        # every revision it certifies -- the pushed refs and HEAD, from the
        # same pins the drift check uses -- and asks the re-test's own
        # question. See the resolver's docstring.
        mutation_gate.auto_resolve_line_departed(
            ledger, run_id, at, root=root, revs=_certified_revs(certified),
            pushed=_certified_pushes(certified))
        # ...and undo the parking no re-test can ever verify: a pending
        # survivor with more occurrences at HEAD than one drain item has room
        # for goes back to open (llm-review 88b420f9). After departed-line, so
        # a survivor whose line is gone resolves rather than reopens; before
        # gap_addressed, which now refuses to park it again. Ranges nothing,
        # so it sits outside the resolve_scope guard below.
        mutation_gate.reopen_unretestable(ledger, run_id, at, root=root, cfg=cfg)
        # RESOLUTION SCOPE IS NOT SCAN SCOPE. These resolvers need the push's
        # genuine delta; `scope_files` is whatever was SCANNED, and the two
        # coincide only under mode "range" with an upstream.
        #
        # This used to read `if mode == "range": if rng:`, which answered the
        # hazard by refusing to run -- and that made `[hooks].pre_push_match_ci`
        # a silent off-switch for every resolver here, because it runs the shim
        # with `--all` and `--all` means mode "all". Measured on aramid's own
        # ledger: `gap_addressed` and `test_added` had fired ZERO times in the
        # repo's history while the resolvers that derive no range had all
        # fired. Findings whose fixes were committed could never clear.
        #
        # That measurement was made BY HAND, once. It is now automatic:
        # `ledger.note_yield` records what each resolver considered as well as
        # what it cleared, and `aramid resolvers` grades the pair -- this
        # regression would surface as `NEVER RAN` on the next gate run rather
        # than after weeks. The report is verified against exactly this bug.
        #
        # The hazard is real and is NOT removed, only answered properly: under
        # "all"/"staged" `scope_files` is the whole tracked tree, and resolving
        # on that durably clears every open finding on tracked source --
        # FINDING_RESOLVED is appended and cannot be un-appended. So the delta
        # is recomputed from git instead of inferred from the scan, and the
        # no-upstream case yields the empty set rather than a fallback.
        # auto_resolve_llm above needs none of this: it resolves on whether the
        # evidence quote still exists at HEAD, deriving no range at all.
        resolve_scope = _resolution_scope(root, mode, rng, scope_files)
        if resolve_scope:
            # Imported here: the consumer registers itself on import.
            from aramid.consumers import mutation as _mutation_consumer
            mutation_gate.auto_resolve_mutation(
                ledger, run_id, at, resolve_scope,
                # An adjudicated equivalent mutant has no gap to address.
                suppressed={r.id for r in suppress_records},
                # ...and a change the drain already graded against cannot
                # address the gap it reported (see the resolver's docstring).
                changed_since=_changed_since(root),
                # ...and a survivor no drain item can re-test is never parked
                # on a promise nothing will keep (see the resolver's docstring).
                unretestable=_mutation_consumer.unretestable_check(root, cfg))
            # 1a-F2: the two synchronous producers resolve too. present_ids
            # skips anything re-fired THIS run (these producers, unlike the
            # drain's, fire in the run being resolved).
            present_ids = {f.id for f in findings}
            if getattr(cfg, "tdd", {}).get("enabled", True):
                tdd.auto_resolve_tdd(ledger, run_id, at, resolve_scope, present_ids)
            red_proof.auto_resolve_red_proof(ledger, run_id, at,
                                             rp_proven_red, present_ids)
        synthesized = [
            *review_mod.llm_gate_findings(cfg, ledger, gate),
            *mutation_gate.mutation_gate_findings(cfg, ledger, gate),
            # 2b: derived mutation-score regressions. changed_files
            # only for a GENUINE push delta, which needs both halves
            # of the resolver guard above: under "all"/"staged" --
            # and equally under "range" with no upstream --
            # scope_files is the whole tree / staged set, so every
            # module-mapped test looks "just changed" and the
            # test-mapped suppression silences every regression.
            # Ephemeral only (no ledger write), so unlike its two
            # siblings this costs one quiet run, not a durable
            # false resolve -- still wrong, just recoverable.
            *mutation_score_gate.mutation_score_gate_findings(
                cfg, ledger, gate,
                scope_files if (mode == "range" and rng) else None)]
        # SECOND override pass, for these three only. They are materialized
        # from ledger state rather than parsed from a RunnerResult, so they do
        # not exist yet at step 6 where `apply_overrides` ran -- and they must
        # stay out of `record_run` above, being a derived VIEW of the ledger
        # rather than a fresh detection. The consequence was that a tracked,
        # reviewed, reason-bearing `.aramid-suppressions.toml` entry naming
        # tool `llm-review`, `mutation` or `mutation-score` bound NOTHING, and
        # was not reported stale either -- stale detection only ever saw the
        # list apply_overrides was handed. Silent in both directions.
        #
        # Scope of what this newly permits: the tracked file can now downgrade
        # an armed confirmed-critical LLM BLOCK. Deliberate -- section 6 gives
        # the committed file ANY tier, as it already had over gitleaks and
        # semgrep BLOCKs. The machine-local ledger-override channel is NOT
        # widened: apply_overrides keeps its `elif f.verdict is Verdict.WARN`
        # branch, so an unreviewable `.aramid/` entry still cannot hide a
        # BLOCK. (It could not reach these three anyway -- both synthesizers
        # skip a record whose status is not "open".)
        synthesized, _ = policy.apply_overrides(synthesized, overrides,
                                                suppress_records)
        # Recomputed with the synthesized list passed SEPARATELY, not merged:
        # `stale_records` judges the suppression channel against both pools and
        # the override channel against the runner findings alone, because an
        # override binds by flipping ledger status and so is absent from
        # `synthesized` exactly when it is working. Merging the lists here
        # reports every working override on these three producers as stale,
        # forever, whenever any sibling finding shares its tool/rule/path --
        # measured against aramid's own ledger. See policy.stale_records.
        #
        # This second pass is also what finally makes a genuinely dead
        # SUPPRESSION for these three reportable: before it, no mutation or
        # llm-review finding was ever in the list stale detection saw, so an
        # entry whose id had rotted stayed silent forever.
        stale = policy.stale_records(findings, overrides, suppress_records,
                                     synthesized)
        findings = [*findings, *synthesized]

    # 8. exit code.
    degraded_tools = sorted(degraded_reasons)
    degraded_block_tier = any(
        key in results and results[key].state in _BAD_STATES for key in BLOCK_TIER_KEYS
    ) or bool(producer_degraded)        # only an ARMED producer is ever in it
    # [MUST FIX 2, whole-branch review] `gating_block_findings` -- the BLOCK
    # findings that must hard-gate BEFORE accept_degraded is ever consulted
    # -- deliberately excludes `tool == "tests"` findings carrying the
    # `tests-tool-missing` rule (runners/tests.py's dual-suite aggregate: a
    # detected sub-suite whose own tool binary could not be resolved at
    # all). That rule exists to EXPLAIN a degradation already carried by
    # `degraded_block_tier` above; it is not an independent test failure, so
    # it must not defeat the documented `--accept-degraded` escape hatch the
    # SAME way a top-level single-suite MISSING result already doesn't
    # (that path never reaches this variable at all: parse() returns [] for
    # it, so there is no BLOCK finding to trip over -- see
    # runners/tests.py's TOOL_MISSING_RULE docstring).
    #
    # [Closer 1, re-review round 2] MUST match BOTH tool AND rule, not rule
    # alone -- a repo's own `.gitleaks.toml` can name a custom rule anything,
    # including literally "tests-tool-missing". `policy.classify` dispatches
    # on TOOL FIRST (its `if tool == "gitleaks": return ... Verdict.BLOCK`
    # is the very first branch, unconditional on rule; classify never even
    # reaches the rule-based `tests-tool-missing` branch for a gitleaks
    # finding) -- so classify is already effectively tool-scoped for
    # gitleaks/tdd/mutation/mutation-score/red-proof/semgrep via that early
    # per-tool dispatch, while this `any()` was rule-only. That asymmetry is
    # exactly what the `f.tool == "tests"` conjunct below closes: without
    # it, a `RawFinding(tool="gitleaks", rule="tests-tool-missing")` -- a
    # real secret, reported by a repo's own custom-named gitleaks rule --
    # would classify BLOCK (via the gitleaks branch, correctly) and then be
    # silently excluded from gating and bypassed by `--accept-degraded`
    # anyway, exit 2 instead of 1. Scoped to this ONE tool+rule pair,
    # deliberately -- every OTHER BLOCK-tier finding (gitleaks secret, armed
    # semgrep, a genuine tests-failed, a critical CVE, ...) must still gate
    # HERE, before accept_degraded is ever reached; broadening this
    # exclusion to Verdict.BLOCK in general would make every block
    # bypassable, which is not the fix.
    gating_block_findings = bool(gating_blocks(findings))

    accepted_reason = None
    if gating_block_findings:
        exit_code = 1
    elif accept_degraded and degraded_tools:
        # ACCEPTED: the operator said, with a reason, that this run's
        # degradation does not block. The bypass row is the record, and the
        # exit is a PASS -- 0, not 2. It used to return 2 (for the pre-push
        # BLOCK tier only): the non-CI shim mapped that to 0, but under
        # `[hooks].pre_push_match_ci` the shim runs `--strict`, which
        # remapped 2 to 1 AFTER the row was written, so the documented
        # escape hatch refused the push with its acceptance on record
        # (2026-09-04, three pushes refused on a degraded gitleaks). Any
        # gate and any tier now: a WARN-tier degradation was never covered
        # and exited 2 without a row.
        ledger.append(Event(
            EventType.INFRASTRUCTURE_BYPASS, run_id, at,
            payload={"reason": accept_degraded, "gate": str(gate), "degraded": degraded_tools}))
        exit_code = 0
        accepted_reason = accept_degraded
    else:
        exit_code = policy.escalate_degraded(0, degraded_block_tier, gate)
        if exit_code == 0 and degraded_tools:
            exit_code = 2

    return GateResult(exit_code=exit_code, findings=findings, degraded=degraded_tools,
                       new_ids=new_ids, stale_overrides=stale, run_id=run_id,
                       degraded_block_tier=degraded_block_tier,
                       degraded_reasons=degraded_reasons,
                       stalled=stalled,
                       accepted_reason=accepted_reason,
                       tool_provenance=_tool_provenance(selected),
                       ratchet_escalated=ratchet_escalated,
                       scope_widened=scope_widened,
                       log_paths=log_paths,
                       # The SAME value record_run wrote to RUN_STARTED, not a
                       # re-derivation: the two surfaces disagreeing about what
                       # ran is the defect this closes.
                       tools_ran=tuple(sorted(scope_tools)),
                       gate=str(gate),
                       stacks=tuple(sorted(ctx.stacks)),
                       pip_audit_applies=bool(deps.python_sources(ctx.root)),
                       refs_moved=tuple(moved or ()))
