# aramid

A red/blue-team security & quality oversight engine for application development. The
foundation is a **deterministic gate**: git-hook enforcement that runs industry-standard
tools — gitleaks (secrets), semgrep (SAST), ruff/eslint (lint), pip-audit (dependency
CVEs), and the project's own test suite — at `pre-commit` and `pre-push`. Findings are
severity-tiered: **security blocks, quality warns.** The gate itself makes **zero LLM
calls and burns zero tokens**. The dependency audit at `pre-push` looks your dependencies
up online (see **Network** below). Riding on top of the gate is a token-economical **red
team**: a scheduled, budgeted drain that spends LLM quota only on the small, novel,
high-risk slice of commits, never on every push (see the roadmap below).

## Install

```bash
pip install aramid
```

Published on [PyPI](https://pypi.org/project/aramid/) from 0.2.0 onward. Every
release is also attached to a [GitHub Release](https://github.com/jared0565/aramid/releases)
as a wheel and an sdist — the *same bytes*, verified by sha256 across both
indexes — so pinning a file works too:

```bash
pip install https://github.com/jared0565/aramid/releases/download/vX.Y.Z/aramid-X.Y.Z-py3-none-any.whl
```

Or straight from git, if you would rather pin a ref than a file:

```bash
pip install "git+https://github.com/jared0565/aramid@vX.Y.Z"
```

Replace `X.Y.Z` with the release you want to pin; the newest is on
[PyPI](https://pypi.org/project/aramid/) and the
[Releases page](https://github.com/jared0565/aramid/releases).

To work on aramid itself, install it editable from a checkout — this is a
development install, not the way to deploy it:

```bash
pip install -e ".[dev]"
```

Any of these pulls in `ruff`, `semgrep`, and `pip-audit` as aramid's own dependencies. Secret
scanning additionally requires a `gitleaks` binary: on `PATH`, or the pinned release that
`aramid doctor --fix` downloads into `~/.aramid/tools`, where aramid also looks.
The vendored OWASP semgrep ruleset ships inside the wheel; `aramid update-rules` reports
its pinned source and install path (refreshing it is a re-vendor + rebuild, offline by
design — not a runtime fetch).

**Network.** The release check is the one kind of request the update notice
adds. It never runs from a gate (`aramid check`, the git hooks), from
`aramid status` or from the blocking session-start hook. The scheduled drain,
the `aramid_version` tool and, as a session opens in an onboarded repo, a
background session-start hook (at most once an hour) run it: they ask PyPI and
GitHub, about aramid's own releases and nothing else, whether a newer release
exists. The release check is separate from the network use aramid already had,
for example the dependency audit at the push gate (pip-audit asks PyPI about
each dependency), the drain's LLM review (it sends its evidence to a provider)
and `aramid doctor --fix` (it downloads the pinned gitleaks). To switch the
release check off, set `check = false` under `[update]` in
`~/.aramid/config.toml`, or set the environment variable `ARAMID_UPDATE_CHECK=0`
(it can only switch the check off). Neither switch changes aramid's other
network use.

## Quickstart

```bash
aramid init <repo>       # onboard a repo: writes aramid.toml, installs git hooks, baselines
aramid doctor             # probe the toolchain (gitleaks/semgrep/ruff/pip-audit + the repo's test runner) and offer repair
aramid check --gate all   # run both tiers on demand over the whole tree (also: --gate pre-commit|pre-push, --staged, --range, --all)
aramid status              # report ledger and config state
```

Once installed, `git commit` and `git push` trigger the gate automatically via the
installed hooks. Local hooks are convenience, not enforcement — `--no-verify` exists.
The authoritative backstop is CI running both tiers over the whole tree, as two steps:
`aramid check --all --strict --json` (pre-commit tier: gitleaks, ruff) and
`aramid check --gate pre-push --all --strict --json` (pre-push tier: the same,
plus semgrep, the tests and the rest). The first alone misses semgrep and the
tests; the second covers the first, but an older aramid's pre-push gate skips
ruff, so keep both; see the user guide's [CI Integration](https://github.com/jared0565/aramid/blob/main/docs/user-guide.md#10-ci-integration).

The pre-push gate runs the repo's own test suite, which on a large tree can take
many minutes. While it runs, the hook keeps one line current on the terminal the
push was typed in:

```
aramid: tests 1407/2539 (55%) 23m31s elapsed
```

The line reads `aramid: tests collecting 0m45s` until pytest prints its first
progress marker (the end of its first line of dots), and its elapsed time ticks
every 5 seconds even while the count stands still, so a long-running test never
reads as a hang. A push with nothing new to send does
not run the gate at all (`nothing to push -- git handed the hook an empty ref
list`). In a log or CI step the same line is written afresh at most every
30 seconds instead of updating in place.

## Documentation

- **[User Guide](https://github.com/jared0565/aramid/blob/main/docs/user-guide.md)** — task-oriented walkthrough: install, onboarding, the gate, running checks, the red-team drain, and each consumer.
- **[Known limitations](https://github.com/jared0565/aramid/blob/main/docs/user-guide.md#12-known-limitations)** — what aramid does not do, or does imperfectly, and what to do about each.
- **[Compatibility promise](https://github.com/jared0565/aramid/blob/main/docs/user-guide.md#13-compatibility-promise)** — what scripts, CI jobs and agents can rely on across releases, before 1.0 and from 1.0, and which of those promises a test enforces.
- **[Knowledge Base](https://github.com/jared0565/aramid/blob/main/docs/knowledge-base.md)** — reference: concepts glossary, full configuration reference, consumer reference, CLI commands, and exit codes.
- **Design specs & implementation plans** — `docs/superpowers/specs/` and `docs/superpowers/plans/`.
- **[Security policy](https://github.com/jared0565/aramid/blob/main/SECURITY.md)** — how to report a vulnerability privately, what is in and out of scope, supported versions, and how to verify a release.
- **[Contributing](https://github.com/jared0565/aramid/blob/main/CONTRIBUTING.md)** — development setup, the test tiers, the gate rules every commit must clear, and the pull-request flow.
- **[Maintainers](https://github.com/jared0565/aramid/blob/main/MAINTAINERS.md)** — who maintains aramid and what a successor needs to keep releasing it.

## Exit-code contract

| Code | Meaning |
|---|---|
| 0 | pass |
| 1 | blocking verdict — real findings, or (pre-push only) degraded BLOCK-tier tooling |
| 2 | pass-but-degraded — a WARN-tier tool was skipped or timed out |
| 3 | engine or config error |
| 4 | not run: aramid was updated, or is being updated, as the command started — run it again |

`--strict` (CI mode) remaps 2 onto 1, so a run that "couldn't tell" fails the build
the same as a run that found something; 3 is already a failure and keeps its own
code. The engine never exits 0 silently on its own failure.

## Scope & roadmap

The **deterministic gate** covers the mechanical slice of OWASP: secrets, SAST,
dependency CVEs, and lint. It deliberately does **not** try to reason about access
control, security misconfiguration, or authentication logic in a regex — that
adversarial, judgment-based slice is the red team's job (Phase 2b), run at drain time
under a budget rather than on every commit. Four phases:

1. **Phase 1 — done:** deterministic blue-team gate engine.
2. **Phase 2 — red team**, staged into three:
   - **2a — done:** zero-token watcher chassis — commit triage → risk-scored review
     queue → budgeted scheduled drain → pluggable consumers, plus the regression attack pack.
   - **2b — done:** the LLM reviewer — evidence-bound adversarial review over a provider
     chain, cross-provider refute (self-refute fallback on single-provider installs), bake-then-arm blocking (detailed below).
   - **2c — done for 1.0:** the heavy adversarial tier, each a new drain consumer —
     mutation (2c-1), JS/TS mutation (2c-1b), fuzz/property harness (2c-2), and
     DAST passive web-hygiene probing (2c-3). **Deferred past 1.0:** an
     explicit-config app auto-start runtime, nuclei enrichment, and armed-BLOCK
     wiring for DAST — DAST stays advisory (WARN-only) throughout 1.x.
3. **Phase 3 — shipped as the agent surfaces:** mid-development early warning inside
   an agent's own session — `SessionStart`/`PreToolUse` hooks (`aramid agent-hook`,
   with `aramid arm --agent` to turn the bypass warning into a refusal) and an MCP
   server (`python -P -m aramid.mcp`) that every MCP-capable agent can call.
4. **Phase 4 — shipped in part:** metering & governance — a monthly OpenRouter spend
   cap with its spend ledger (`aramid status`), the regression attack pack compiled
   from resolved findings, mutation-score regression findings, and fleet health with
   notices (`aramid fleet`, `aramid notices`). Anything further is post-1.0.

Full design specs and implementation plans: `docs/superpowers/specs/` and
`docs/superpowers/plans/`.

## Upgrading / re-baselining

A finding's identity is `sha256(tool + rule + normalized-path + sha256(normalized-line) + occurrence-index)`. Rule-id and path normalization feed that hash, so an aramid upgrade that changes them re-fingerprints already-accepted findings — the ratchet then sees them as new and can escalate them to BLOCK. After such an upgrade, run:

    aramid rebaseline --yes

to re-snapshot the current findings as the accepted baseline. This discards prior ratchet grandfathering (that is the point), so review the gate output first. Without `--yes` the command only reports what it would discard and exits non-zero.

## Phase 2a: watcher chassis

Phase 2 starts with a zero-token chassis — the code has landed, and this repo
carries its config (`aramid.toml`). The triage hook and scheduled drain are a
per-clone local step (`.git/hooks` is not version-controlled): run `aramid init .`
to install the post-commit triage shim and `aramid schedule install` to register
the drain job.
Once installed, every commit is scored at zero cost by a post-commit hook
(security-surface paths, risky content, novelty, graphite blast radius). Commits
scoring >= 40 join a review queue drained on a schedule (`aramid drain`, installed by
`aramid schedule install` as the Task Scheduler task `aramid-drain` on Windows
or a crontab line elsewhere).
The post-commit hook self-kills after 15s (`--budget`), so a wedged triage can
never hang `git commit`; shims installed before this feature pick it up on the
next `aramid init` (idempotent shim regeneration).
The regression attack pack (`.aramid-rules/regression.yml`) replays rules
compiled from resolved findings — `aramid pack compile` writes it, and an
adopting repo commits it (this repo has none yet: no findings resolved). It
reintroduces a rotated secret or banned dependency as a pre-push block.
`aramid status` shows queue depth and drain history; `aramid pack list|add|compile`
manages rules.

```bash
aramid triage HEAD                # score a commit (or range) and enqueue if risky
aramid drain --repo . --dry-run   # preview what a drain would consume
aramid schedule install           # schedule the drain (Task Scheduler on Windows, cron elsewhere)
aramid pack list                  # show compiled regression rules
```

Still deterministic, still zero LLM calls — 2a is the chassis (triage → queue →
drain) that Phase 2b (LLM adversarial review, shipped) and Phase 2c ride as
drain-time consumers. 2c-1 (shipped) adds the mutation consumer: diff-touched
functions are mutated in a throwaway worktree and mutants the full test suite
cannot kill are recorded as WARN-tier test-gap findings (`[mutation]` config:
budgets, two-stage targeted/confirm execution; Python repos with pytest).
2c-1b (shipped) extends mutation to JavaScript/TypeScript: an owned token-level
mutator (no AST) mutates the diff-touched lines inside a throwaway worktree with
the repo's own `node_modules` junctioned in, running the project's `<pm> test`
once per mutant; survivors the suite cannot kill are WARN-tier test-gap findings
(`[js_mutation]` config: budgets; JS/TS repos with an npm/pnpm/yarn test script).
2c-2 (shipped) adds the fuzz consumer: diff-touched type-hinted functions are
called with deterministic seeded inputs in a throwaway worktree, and deep-crash
exceptions (IndexError, KeyError, …) are recorded as WARN-tier findings — the
seed is the repro (`[fuzz]` config: budgets, a scary-name skip-list; Python
repos with type hints, no test suite required). Repro caveat: the seed
reproduces a crash only for targets that are deterministic in their arguments —
functions depending on external state (files, network, globals, time) may not
replay from the recorded seed.
2c-3 (shipped) adds the DAST consumer: an owned stdlib passive web-hygiene prober
scans a user-declared `base_url` (never auto-started) with bounded one-shot HTTP
requests, reporting missing security headers, insecure cookie flags, plaintext
transport, exposed sensitive paths (`.git/config`, `.env`, …), and server version
banners as WARN-tier findings. Evidence is metadata only — never response bodies
or secret values. It OK-skips when no target is configured (a non-web repo never
pins the queue) and gives up after repeated unreachable/erroring drains
(`[dast]` config: `base_url`, `paths`, `timeout_s`; off by default until a target
is set).

### `aramid mutation-score`: advisory drift report

`aramid mutation-score` (add `--json` for machine-readable output) is a
**read-only, advisory** report over the mutation consumer's ledger history —
it surfaces per-function mutation-score drift and flags regressions, but it
is not a gate: it never blocks, never arms, and never writes to the ledger,
though it creates an empty one where the repo has none (exit 0 on a readable
ledger, 3 on engine error, 4 when aramid was updated, or is being updated, as
it started). Two signals, both computed
from the mutation consumer's existing per-run taxonomy: a per-mutant
**transition** (a mutant killed in the most-recent-prior fully-mutated run
now confirmed-surviving on a line whose content hasn't changed — precise,
truncation-proof) and a per-function **rate-delta** (stage-1 kill-rate
dropped against that same baseline — richer but noisier, compared only
between `fully_mutated` runs).

```bash
aramid mutation-score          # human-readable per-function scores + regressions
aramid mutation-score --json   # machine-readable: {"schema_version": 1, "targets": [...], "regressions": [...]}
```

Four documented limitations (it measures drift, it doesn't enforce anything
— read the numbers, don't trust the silence):
1. **Code-change-triggered:** only re-mutated (diff-touched) functions are
   measured, so test-weakening against unchanged code is invisible to this
   metric.
2. **Rate-delta is a narrow-oracle self-delta:** it is silent on any
   function whose mutants were budget-dropped, timed out, or errored
   (`fully_mutated == False`) — such a function never gets a fresh rate to
   compare against its baseline.
3. **Function-key baseline is lost on rename:** the baseline key is
   `"<rel>::<func>"`; renaming a function or its file drops the prior
   baseline, missing one signal at the rename boundary (normal again on the
   next drain).
4. **Transition recall is bounded by `confirm_cap`:** an unconfirmed
   (cap-truncated) stage-1 survivor isn't counted yet, so a regression it
   represents fires on a later drain once it's confirmed — not the first.

#### 2b: regression teeth at pre-push

Every `pre-push` gate recomputes the regressions above straight from drain
history — nothing is stored, so no stale record can be wrongly resolved and
only a re-drain that re-measures the function truly clears a regression.

- **Transition regressions** (a previously-killed mutant now survives) are
  findings under tool `mutation-score`, rule `transition`, severity high.
  They WARN during the bake and BLOCK once the repo opts in with
  `aramid arm --mutation-score` (sets `[mutation].score_block_armed = true`).
- **Rate regressions** (stage-1 kill-rate dropped between fully-measured
  runs) are permanent WARN, rule `rate`, severity low. They never block;
  arming rate needs real-drain evidence: today's trigger is a bare
  `current.rate < baseline.rate` with no minimum sample size or delta
  threshold, over mutant batches regenerated from the function's current
  source each drain — not a fixed population between the runs being
  compared. Arming on that alone risks blocking on sampling noise instead
  of proven test-weakening; a calibrated threshold is what real-drain
  history would provide.
- **The only escape valve is ephemeral, and it's transition-only:** rate
  regressions are permanent WARN and never block (above), so there is
  nothing for them to escape. A push whose range adds or modifies the
  module-mapped test (`test_<module>.py` / `<module>_test.py`) suppresses
  the transition for that gate run only. Touching the source file does
  not suppress — that is exactly the optimistic-resolution hole the
  surviving-mutant gate has and this gate closes.

Additional limitations beyond the advisory ones above:

1. Two same-operator mutants on one identical line share a fingerprint, so
   an armed transition may conflate them (the killing test for one kills
   the class).
2. Regression findings are derived per-gate and never persisted: they do
   not appear in `aramid status` and cannot be overridden via
   `aramid override` — the escape hatches are the mapped test or disarming.
3. A function rewritten without its mapped test keeps blocking on the old
   measurement until a re-drain re-measures it. Because a disabled engine
   could then never clear it, `[mutation].enabled = false` disables this
   gate entirely; use `score_block_armed = false` to drop only the teeth.
4. Detection reads only the stage-1 killed/survived counts, the
   fully-mutated flag, and mutant fingerprints — never the under-counted
   errors/timeouts buckets, so noisy timeout/error runs cannot fake a
   regression.

### Red-first proof (TDD gate, sub-project 3)

At every `pre-push`, changed test files are examined — but only if at least
one of their changed lines is itself a test **definition** line (`def`/`async
def` whose name starts with `test`, found by walking the real `ast`, never by
matching text against the diff — limitation 8). A qualifying file's head
version is then run — against a throwaway worktree at the range's *base*. A
file whose tests all pass on the pre-change tree was never red, so it proves
nothing about the change: one finding per such file (tool `red-proof`, rule
`test-not-red`, severity medium). Collection errors count as red — a test
importing a brand-new module *is* red on the base tree.

Findings WARN during the bake and BLOCK once the repo opts in with
`aramid arm --red-proof` (sets `[red_proof].red_proof_block_armed = true`).
Disarmed WARNs never auto-escalate, `aramid override` works as the standard
escape hatch, and only files changed in the push are ever examined, so
arming can never wall-block pre-existing repo state. `[red_proof]` also
carries `wall_budget_s` / `test_timeout_s` caps for the per-file test runs
(the one-time worktree setup and git reads sit outside the budget, like
every other git call in the gate); when the budget runs out, remaining
files are skipped silently.

Limitations:

1. The verdict is per test *file*: an old test in a changed file failing on
   base masks a never-red new test (a missed signal). Before the content
   gate (limitation 8) existed, this whole-file design also produced
   genuine false alarms: any changed line in a test file triggered a full
   base rerun regardless of what changed, so a fixture repair, a comment,
   or any other non-test-adding edit to an already-green file could be
   flagged as never-red — this is why the gate exists. It closes that
   specific class, but one masking residue survives it: once a file passes
   the gate and a finding fires, the whole-file verdict still can't say
   *which* test definition in the file was the one that never went red, if
   the file holds more than one.
2. Any import failure on base counts as red, including files trivially
   broken on base for unrelated reasons.
3. Only the changed test files themselves are materialized at head — a new
   test depending on head changes to non-test files it imports (a root
   `conftest.py`, a new fixture module) usually collection-errors, which
   counts as red.
4. Range mode only: first pushes and `--all`/`--staged` runs skip silently.
5. Tests run once, no flake retries — bake before arming.
6. The base run inherits the repo's own pytest config: an `addopts` gate
   (coverage threshold, warnings-as-errors) can force any single-file base
   run non-zero — read as red. As a detector it still never raises a false
   alarm, but a *persistent* gate costs recall the way limitation 1 costs
   it for one file: every base run reads red, so no genuine never-red
   violation is ever flagged. And as a resolver it is not harmless: it
   durably resolves any existing open red-proof finding on the file and
   cannot self-correct,
   since a gated base run can never come back green to re-open it. This
   already happens during the bake, not only once armed.
7. The base run's import path is forced to the base worktree
   (`<wt>/src`, then `<wt>`, then the inherited `PYTHONPATH`). Without
   this the base run imports whatever is *installed*, which under a pip
   editable install is the live source the push is changing — so a
   src-layout package resolved to head code, every genuinely red-first
   test passed on "base", and the producer raised a false alarm for every
   changed test file. That inverted the guarantee in limitations 1 and 2,
   and it is fixed. Two residues remain: a PEP 660 **strict** editable
   install hooks a `MetaPathFinder` rather than adding a `sys.path` entry,
   and nothing on `PYTHONPATH` outranks that; and a package installed
   non-editably still shadows the worktree unless its layout puts the
   source under `<wt>/src` or `<wt>`.
8. A subject is only examined if at least one of its changed lines is itself
   a test **definition** line — `def`/`async def` whose name starts with
   `test`, found by walking the real `ast`, never by matching text against
   the diff (a string literal or docstring that merely *contains*
   `def test_x():`-shaped text does not count, nor does a line added inside
   an existing test's body). "Changed" includes a pure modification of an
   already-existing def line (a reformat, a rename), not only a freshly
   added one — that is not a distinct false-positive class, it is limitation
   1's whole-file behavior under the same name, since the base run still
   proves nothing more than "the whole file passed". This closes the
   false-alarm class in limitation 1 for edits that touch no test
   definition at all, at a deliberate recall cost: a new
   `@pytest.mark.parametrize` case added to an existing test function, or a
   strengthened assertion in an existing test's body, is not scanned at all.
   That is not an oversight — this producer's contract is recall loss only,
   never a false positive, and this trades one false-positive class (any
   edit to an already-green test file) for a symmetric false-negative class
   (an edit that only touches an existing test's body) one layer earlier,
   before a subprocess is even spent on it. One resolution-side consequence
   follows: such an edit can no longer prove a file's open red-proof finding
   red either, so it can no longer auto-resolve that finding — only a push
   that changes a test-definition line can. A BOM-prefixed file's otherwise-
   qualifying change is invisible to this gate too: the BOM makes `ast.parse`
   raise a `SyntaxError`, so the file is silently never scanned — correct
   fail-open behavior, but a real recall cost. The name check is hard-coded
   to `test`; a repo that configures pytest's `python_functions` to
   something else has its differently-named tests invisible to this gate
   regardless of that setting.

### Phase 2b: the LLM reviewer

The `llm-review` drain-time consumer covers exactly the OWASP slice 2a's
deterministic tools can't: broken access control (A01), security
misconfiguration (A05), authentication failures (A07), and business-logic
flaws — adversarial, judgment-based review that a regex or an AST rule
cannot do. Every queued item's diff and touched files are assembled into a
redacted, byte-capped packet and sent down a provider chain
(selected by risk tier — low to high: `ollama-cloud` → `codex-cli` → `claude-cli`, degrading to nearest available); every
finding must cite a verbatim evidence quote that is mechanically verified
against the packet and the file's HEAD content before it's trusted, and
every fresh CRITICAL gets one cross-provider refute call before it can be
marked `confirmed` (when only one provider is installed the refute falls
back to the same provider — flagged `self_refute` in selection telemetry
and `self-refute:` in the finding record). Findings land in the ledger as
WARN — same bake
discipline as semgrep's: they surface at `pre-push` without blocking until
the operator explicitly ends the bake with `aramid arm --llm`, after which
`confirmed`-and-`critical` LLM findings BLOCK. A finding whose evidence quote
no longer appears in the file is auto-resolved before the block check runs,
so a fix is never held hostage by a stale finding.

The reviewer arm is selected deterministically by a risk-tiered ladder based
on the item's triage score: low-risk items (score 40–59) use ollama-cloud
(cheap tier), mid-risk (60–79) use codex-cli, and high-risk (80+) use
claude-cli (frontier tier). OpenRouter is available for opt-in use only —
not part of the default provider chain per the model-source policy; to enable
it, add `"openrouter"` to `[llm].provider_order` in `aramid.toml` and define an
`openrouter` arm in `[[llm.ladder]]` (with a model and min_score band).

**Auto-learn (learned uplift).** The deterministic ladder is a *floor*, not
the final answer: the auto-learn engine measures each arm's real-world miss
rate with **audit sampling** (1 in N below-frontier reviews is double-reviewed
by the frontier arm and the finding sets diffed — audit findings are filed for
real) and applies an escalate-only Thompson **uplift**: an item may be served
by a *higher* tier than its triage score suggests, never a lower one. It ships
shadow-first (bake-then-arm): with the default `[llm.autolearn] enabled = true,
armed = false` it records telemetry, shadow decisions, and audits but never
changes selection; `aramid arm --autolearn` arms it per-repo once
`aramid autolearn` shows a shadow record you trust. A **cascade** re-review
escalates one tier mid-drain (armed only) when a served review shows danger
signs (a verified CRITICAL, heavy hallucination rejections, a truncated
packet). Learning state is machine-global (`~/.aramid/autolearn_state.json`),
derived entirely from per-repo ledgers, and rebuildable at any time with
`aramid autolearn --rebuild`. Cold start, missing state, and any policy error
all degrade to exactly the deterministic ladder.

Setup: install the `claude` and/or `codex` CLI on `PATH` (`aramid doctor`
reports what it sees, informationally — LLM tooling never gates BLOCK-tier
status). Set `OLLAMA_API_KEY` in the environment to enable ollama-cloud.
OpenRouter is opt-in: set `OPENROUTER_API_KEY` and optionally cap spend via
`aramid.toml`'s `[llm].openrouter_monthly_cap_usd` (default `$5.00`/month,
checked against a local spend log before every call). All 2b knobs — provider
order, per-model overrides, timeouts, packet size cap, items-per-drain budget,
and the `llm_block_armed` bake flag itself — live under `[llm]` in `aramid.toml`.
