# JS gates in subdirectories: design

Date: 2026-11-29. Status: approved by the operator 2026-11-29 and implemented on branch `feat/nested-js-gates` (`640287b`, `17f6c76`, `a860cdf`, `b8b7a3d`, `d44089b`); on `main` since `e9b9826`, released in 0.21.2. Source: interop round
333 part (a), bytes-web on 0.20.11. Parts (b) and (c) of that round shipped
earlier (commands work on the repository root from any subdirectory; the
notice no longer advises a subdirectory run).

## Intent

A repository whose JavaScript lives only in subdirectories gets no
dependency audit and no eslint from aramid today. The gate says so in a
notice, but a notice is not coverage: a vulnerable npm dependency in such a
repo is never reported. aramid should gate the JavaScript where it is.

## How it works today

- `detectors.detect_stacks` adds `js` only when `package.json` is at the
  repository root. `detect_package_manager` looks for a lockfile at the root
  only.
- `pipeline._is_applicable`: eslint needs `"js" in ctx.stacks`; deps needs
  `ctx.pkg_manager` or Python sources.
- `runners/eslint.py` resolves `<root>/node_modules/.bin/eslint` and runs it
  with the root as working directory. `runners/deps.py::run_js` runs
  `npm|pnpm|yarn audit` in the root and reports findings against the bare
  lockfile name (`package-lock.json`).
- `detectors.detect_unrooted_stacks` already finds every directory below the
  root holding a `package.json` with a lockfile beside it (pruning
  `node_modules`, dot-directories and the other `_EXCLUDED_DIRS`), but only
  to print the "NOT running for this repo" notice.
- `toolset.expected_tool_names` and `doctor.probe_stack_tools` /
  `probe_deps` repeat the applicability rules, so skip streaks and doctor
  rows agree with the gate.

## Goals

1. In a repository with no root `package.json`, the dependency audit and
   eslint run in every discovered JS directory, with no configuration.
2. Findings name the real file, repo-relative
   (`bytes-website/package-lock.json`, `chatbot-api/src/x.js`).
3. A directory whose gate could not run is degraded, never clean.
4. `aramid doctor` and `aramid status` name the directories being gated.
5. A repository with a root `package.json` behaves exactly as it does now.

## Non-goals

- `npm test` and JS mutation per directory. `[tests].command` already covers
  tests.
- Rust. A root `[workspace]` manifest remains the answer.
- The fleet `dep-audit` column. It grades pip-audit only and stays that way;
  a JS audit that fails to run shows up as a skip streak, which the fleet
  row already grades.
- A config key. The operator chose discovery over a listed setting.

## Anti-goals

- A directory that reads as clean because nothing ran there.
- Two computations of "which directories are gated" that can disagree
  (gate, expected-tools, doctor).
- Gating vendored or generated trees.

## Approaches considered

- **A. Listed directories** (`[js].dirs` in `aramid.toml`). Opt-in, no
  change on upgrade. Rejected by the operator: a new JS directory stays
  ungated until someone lists it.
- **B. Discovery (chosen).** Gate every directory the existing walk finds.
  No setup. Cost, accepted: on upgrade a repo with nested JS starts getting
  findings it never had, and new warnings block the next push once.
- **C. Discovery plus `[js].exclude`.** Rejected: keeps the upgrade cost and
  adds a key.

## Design

### One predicate

A new `detectors.nested_js_dirs(root) -> list[str]` is THE answer to "which
subdirectories does aramid gate JavaScript in", returned as sorted posix
paths relative to the root:

- root `package.json` exists: `[]`, whatever lies below (today's behaviour,
  unchanged);
- otherwise: the directories `detect_unrooted_stacks` reports for `js`
  (a `package.json` with a lockfile beside it). Amended 2026-11-30 after
  the pre-promotion survey: the `package.json` must be one git tracks.
  Bytes-Web held an untracked copy of its site under
  `output/release-check/<sha>/`, which would have been audited at every
  push. Every directory is kept when git gives no answer.

The nested gates are purely additive: the root code paths in both runners
are not touched, so nothing a rooted repo does today can move. (Revised
2026-11-29 while planning; the first draft returned `["."]` for a rooted
repo and routed the root through the new path.)

It is computed once per gate run, after the gate deadline is captured (the
walk counts against the budget, as `detect_tests` does), and carried on
`RunContext` as `js_dirs`. `pipeline._is_applicable`,
`toolset._build_ctx` / `expected_tool_names`, `doctor` and both runners read
that one value. `ctx.stacks` and `ctx.pkg_manager` keep their present
meaning, so the tests runner and JS mutation are untouched.

### Dependency audit

- Applicable when `js_dirs` is non-empty (or, as now, Python/Cargo sources
  exist).
- One audit per directory, each with that directory's own package manager
  (`detect_package_manager(dir)`), its own lockfile, and the directory as
  working directory. The existing cache, retry and no-report rules apply per
  directory unchanged.
- Each finding's file is `<dir>/<lockfile>`; a root audit keeps the bare
  lockfile name, so no existing fingerprint moves.
- Directories sharing a package manager report as ONE result under that
  tool name, because the pipeline keys logs, skip streaks and `examined` by
  tool name. Different package managers are bundled as `sub_results`, as
  the python+js+cargo combination already is.
- If any directory's audit is not OK, the tool it ran under is degraded for
  the run and the degraded reason names the directory. Findings from the
  directories that DID report are still reported and still block
  (operator decision 2026-11-29, "report and degrade"): the first draft
  reported nothing, which let a crash in one directory hide a critical
  advisory in another, and a degraded tool does not block a default push.
  A degraded tool resolves nothing in the ledger (`scope_tools` holds OK
  tools only), so a finding fixed in a healthy directory stays open until
  every directory audits cleanly once.
- Each audit's timeout is the smaller of the runner's own and the time left
  to the gate deadline, so several slow directories cannot run the gate
  past its budget unnoticed.

### eslint

- A directory is linted only if its `package.json` names `eslint` in
  `dependencies` or `devDependencies`. (My call; see "Calls for the
  operator".) A `package.json` that cannot be read or parsed counts as
  declaring it: the failure then shows as a missing or failing eslint, not
  as a quietly unlinted directory.
- The gate's JS/TS files are split by the deepest gated directory that
  contains them. Each group is linted by that directory's own
  `node_modules/.bin/eslint`, with the directory as working directory, so
  the directory's own eslint config applies. Batching and the cmd.exe line
  budget apply per group.
- A directory that names eslint but has no binary installed: MISSING, as at
  the root today. One degraded group degrades the run and vouches for
  nothing.
- JS/TS files outside every eslint-declaring directory are not handed to
  eslint and are not in `examined`.
- Reported paths are made repo-relative against the root, as now.

### Notices, doctor, status

- The js "NOT running for this repo" notice is replaced by a narrower one,
  printed at the gate only when a gated directory does not declare eslint:
  it names those directories and says JS/TS files there are not linted. A
  gate that is silent about unlinted code reads as "no findings" when it
  means "not checked". The rust notice is unchanged.
- The discovery walk is done once per gate and shared by the directory list
  and the notices.
- A nested `package.json` with no lockfile stays silent, as today.
- `aramid doctor` gains one row per gated JS directory: package manager,
  whether the audit can run, and eslint as `declared and installed`,
  `declared, not installed` or `not declared (not linted)`.
- `ARAMID.md.tmpl` and `docs/user-guide.md` replace "the js stack is a
  root `package.json`" with the rule above. `docs/knowledge-base.md` and
  `CHANGELOG.md` (a **Changed** entry that states the upgrade cost in its
  first sentence) follow.

### Escape

No new key. The discovery walk prunes `node_modules`, `build`, dot
directories and the rest of `_EXCLUDED_DIRS`; a lockfile is required. A
directory the operator does not want audited has no opt-out in this design.

## Calls for the operator to check

1. **eslint only where the directory declares it.** The root rule today is
   "JS stack, no eslint binary: MISSING", which is a skip streak and a red
   fleet row. Applied to discovered directories, Bytes-Web (no eslint
   anywhere) would go red on upgrade and restart the 14-day streak, for a
   tool it never chose. Declared-only avoids that; the cost is that a JS
   directory with no eslint is unlinted, and doctor is the only place that
   says so.
2. **No grandfathering on upgrade.** Findings in a newly gated directory are
   new findings: critical advisories block, and new warnings block the next
   push once under the existing ratchet. This is the cost named when
   discovery was chosen.
3. **Rooted repos are unchanged.** A repo with a root `package.json` and
   further lockfiles below it (a hand-rolled monorepo) still gates only the
   root. Widening that is a separate change.
4. **No opt-out.** See "Escape".

## Known gaps, left open

- `tsc` is also root-only (`typecheck.has_tsconfig(root)`); TypeScript in a
  subdirectory stays un-type-checked. Round 333 did not ask for it.
- A discovered directory whose package manager is not on the hook's PATH,
  or whose audit cannot reach the registry, degrades the tool: a skip
  streak and a red fleet row. Rooted repos have this exposure today;
  discovered ones gain it on upgrade. Which fleet repos are affected is
  surveyed before promotion (plan, Task 6).
- pnpm and yarn in subdirectories are tested against fakes only.

## Left to the builder

- How a sub-result carries its directory to `parse` (a field on
  `RunnerResult`, or a wrapper).
- Whether two directories using the same package manager need distinct
  handling anywhere that keys results by tool name (`tools_ran`,
  `examined_by_tool`, `expected`): verify with a test before relying on it.
- The doctor row wording, rendered and asserted full-line.
- Whether the managed-doc template version moves with the `ARAMID.md.tmpl`
  edit, following the repo's existing convention.

## Testing

Test-first, each proven able to fail:

- `js_dirs`: rooted, unrooted with one and several directories, lockfile
  required, vendored and dot directories pruned.
- Audit: two directories with different package managers; the same package
  manager twice; one directory failing degrades the tool; finding file is
  `<dir>/<lockfile>`; root finding file unchanged.
- eslint: files split by deepest directory; working directory and binary are
  the directory's own; undeclared directory is not linted and not examined;
  declared-but-missing is MISSING.
- Gate, expected-tools and doctor agree on one fixture (perturb by adding a
  directory).
- A real run on a scratch repo with two JS directories, `--no-record`,
  before any push. Every gate fixture that builds a `RunContext` still
  passes.
- The pins a behaviour change touches: `callers run_gate` tests, the WSL
  ratchet, and `test_ci_parity` before the push.
