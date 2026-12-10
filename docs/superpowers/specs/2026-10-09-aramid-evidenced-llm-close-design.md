# Evidenced close for a fixed LLM finding (FN-36) — design

Status: BUILT 2026-10-10 as a command-line close, and on 2026-10-11 as an MCP
tool too (section 9; the three questions of 8.6 were answered that day, and
those that three security reviews left are answered in 9.7). Shape chosen by
the operator ("go with your recommendations": shape 2 of FN-36). The four
questions in section 5 were answered by the operator on 2026-10-10; sections
2 and 4 below are amended to match, and each amendment says so. **Section 8
records what was built and holds where it disagrees with an earlier
section**: red proof backs out the one commit and has a control (8.2), and
`ledger show` had to be taught to print the evidence (8.4).

## 1. The problem, re-measured

An llm-review finding closes only when its whitespace-stripped evidence
quote is gone from its own file at HEAD (`review.auto_resolve_llm`). A fix
that guards the path to the quoted line, re-reads after it, or moves the
check to a caller leaves the quote byte-identical. The finding then stays
`open`. pawscout-worker has nine such findings, all fixed and tested (channel
round 316).

The only exit today is `aramid override <id> --reason "fixed in <sha>"`.
FN-36's report objects to it for two reasons:

- an override records a fix as an accepted risk;
- editing the quoted line just to make the quote vanish edits a finding away.

**Verified 2026-10-09: the safety net the docstring promises does not exist
on the override path.** `auto_resolve_llm`'s docstring says that after an
override "the next drain re-reviews the file and either re-raises the
finding, meaning the fix was incomplete, or does not". Read at HEAD:

- The llm-review consumer drops a candidate whose id the ledger holds as
  `open`, `overridden` or `historical` before it records anything (the
  pre-refute dedupe, `consumers/llm_review.py` ~326-345).
- `Ledger.record_run` writes a new `finding_detected` only for an id that is
  absent, or whose status is `fixed`, `unreachable`, `superseded`,
  `out_of_scope` or `pending_retest` (`ledger.py` ~706).
- The consumer writes no `finding_resolved` at all.

So an overridden finding that a later drain raises again stays `overridden`
with no event and no signal. The docstring's "re-raises ... meaning the fix
was incomplete" cannot happen. Fixing that docstring is part of this work
whatever else is decided.

**The same facts give this design its main property.** A finding closed as
`fixed` IS re-opened when a drain raises it again: it passes the dedupe, and
`record_run` writes a fresh detection. The evidenced close therefore writes
`fixed`, not a new status, and inherits the safety net that override cannot
have.

## 2. The command

```
aramid ledger resolve <id> --fixed <commit> --test "<test command>" --reason "..." [--red-proof]
```

`--red-proof` (decided 2026-10-10, section 5 questions 1 to 3) also runs the
test against the tree before the fix and requires it to FAIL there. It is:

- optional at the command line for an ordinary finding;
- required for a confirmed-critical finding, at the command line and through
  MCP alike;
- always applied to a close made through the MCP tool, for every finding.

How the pre-fix run is built (a throwaway worktree at `<commit>^`, and what
happens to a test file that did not exist there) follows the existing
`[red_proof]` machinery and is settled when the build is planned.

`--test` takes the command that runs the test, for example
`npx vitest run src/orders.test.ts -t "routes CN"` or
`python -m pytest tests/test_x.py::test_y`. aramid splits it with
`shlex.split`, runs it with no shell from the repo root, and records the
argv verbatim.

The reason for this shape: the report that created FN-36 (round 316) came
from pawscout-worker, a TypeScript repo whose nine fixes are vitest tests.
A pytest node id could never have accepted any of them. Each runner names a
single test differently, so the command, not aramid, says how.

Refusals each exit 3 with a message naming what to do instead. The command
refuses when:

1. the id is unknown, or its status is not `open`;
2. the finding's tool is not `llm-review`. Mutation survivors have a verified
   re-test, and deterministic tools re-run every gate, so neither needs a
   manual close;
3. the finding is confirmed-critical (`review.is_confirmed_critical_llm`,
   armed or not) and red proof was not run, or the test did not fail before
   the fix. *Amended 2026-10-10 (section 5, question 1):* the draft refused
   every confirmed critical, mirroring `override`. A confirmed critical now
   closes, but only with red proof;
4. `<commit>` is not an ancestor of HEAD. It is also refused when it is an
   ancestor of the `head` the finding was raised at (recorded on its
   detection), because a fix cannot predate the finding. The commit need NOT
   touch the finding's file: one of round 316's nine fixes (82d77aaa) landed
   only in a caller;
5. the command's executable cannot be resolved (the same `toolpath.resolve`
   the runners use);
6. the command does not exit 0 at HEAD within `[tests].timeout_s`. A
   timeout or crash is a refusal, not a pass;
7. `--reason` is empty.

On success it appends one `finding_resolved` event with this payload:

```
{"auto_resolved": "evidenced_close", "commit": "<full sha>",
 "test_argv": ["..."], "test_rc": 0, "reason": "...", "head": "<HEAD sha>"}
```

*Amended 2026-10-10:* the payload also records whether red proof ran and
what the pre-fix run returned, so a reviewer can tell a close that showed
the test failing from one that did not (section 5, question 2). The field
names are fixed when the build is planned.

The status fold already maps a plain `finding_resolved` to `fixed`. No new
status and no fold change are needed. `ledger show` prints the payload, so
the evidence sits on the event.

## 3. Why not the other shapes

- **Re-review on touch** (shape 1): every commit touching the finding's file
  would cost a refute-or-confirm call. Tokens per touch, for every open
  finding, forever. It is also non-deterministic: the same fix can be
  refuted once and confirmed the next time.
- **A new `fixed_by_evidence` status**: round 316 asked for one, "so it is
  never mistaken for an automatic clear". This design departs from that
  request on purpose, and the operator may overrule it (section 5, question
  4). A new status would lose the re-open path in section 1, unless
  `record_run`'s re-open list and the consumer's dedupe both learned it.
  That is two more places to keep in step. The event's `auto_resolved:
  evidenced_close` already tells this close from an automatic one in
  `ledger show`, and `ledger filter --json` can expose it as a field.
- **Loosening the quote match**: this is how a confirmed critical gets
  resolved away. The resolver's docstring rules it out, and that reasoning
  still holds.

## 4. What it does not do

- Without `--red-proof` it does not prove that the command tests the finding
  at all. A command that runs no test (`true`) satisfies rule 6. The recorded
  argv and the reason are the human evidence, and both sit on the event for
  review. Red proof is the stronger check: optional for a person closing an
  ordinary finding, and never optional for a confirmed critical or for a
  close made through MCP (section 5).
- It does not cover `historical` or `overridden` rows. An already-overridden
  fixed finding stays as it is; its owner can leave it.

## 5. Questions for the operator (all decided 2026-10-10)

1. **Confirmed-critical findings.** The draft's rule 3 refused them, as
   `override` does. But a fixed critical then has no exit except editing the
   quoted line or a `.aramid-suppressions.toml` entry, which asserts
   "acceptable", not "fixed". Option: allow it only when the test also FAILS
   at `<commit>^` (question 2), which is the evidence a critical deserves.

   **Decided: allowed, red proof required.** At the command line and through
   MCP alike.
2. **Red proof (optional flag `--red-proof`).** Run the test at `<commit>^`
   in a throwaway worktree and require it to fail there. This proves the test
   detects what the commit fixed. It costs a worktree and a second test run,
   and aramid already has the machinery (`[red_proof]`). Proposed: optional
   for ordinary findings, required for confirmed-critical ones if question 1
   is answered yes.

   **Decided: an optional flag for an ordinary finding.** The event records
   whether it ran.
3. **MCP.** Should the tool be exposed as `aramid_ledger_resolve`? An agent
   could then close its own findings, with the same rules. Proposed: yes;
   the rules are the guard, and `override` is already exposed. Given the
   `true` case in section 4, an agent's close could require `--red-proof`.

   **Decided: yes, and a close through MCP always requires red proof**, for
   an ordinary finding too. A person at the command line keeps it optional
   (question 2).
4. **Its own status, as round 316 asked?** Proposed: no; `fixed` plus the
   payload (section 3) keeps the re-open path. Say yes if a filterable
   status matters more than that path, and the re-open list and the dedupe
   gain it too.

   **Decided: no new status.** The close writes `fixed` with the evidence on
   the event; `ledger show` prints it and `ledger filter --json` exposes the
   close kind as a field.

## 6. Tests (to write first)

- Each refusal, one test apiece, with the exit code and message asserted
  whole.
- Success writes exactly one event with the payload above, and status reads
  `fixed`.
- **The safety net, end to end:** a resolved finding that the llm-review
  consumer raises again (faked provider) is `open` again after `record_run`.
  The control: an OVERRIDDEN finding raised again stays `overridden`. That
  pins the asymmetry this design rests on.
- A command that fails, times out, or cannot be resolved at HEAD each
  refuses, and each writes nothing.
- A commit that touches only another file (the caller case) is accepted; a
  commit that predates the finding's detection head is refused.
- The argv is recorded exactly as split, for a pytest command and for an
  npx command alike.

## 7. Docs

- user guide, section 5 *An LLM finding you fixed that stays open anyway*:
  the new exit, before `override`;
- section 12's *An LLM finding can stay open after a real fix*;
- KB section 4 command reference;
- `review.auto_resolve_llm`'s docstring: correct the "re-raises" claim
  (section 1);
- CHANGELOG `Added`.

## 8. As built (2026-10-10)

Read from the code and tried in scratch repositories before anything was
written in the tree. This section settles what sections 2 and 5 left open
and corrects what they got wrong. Where it disagrees with an earlier
section, this one holds.

### 8.1 The subcommand already existed

`aramid ledger resolve <id>... --out-of-scope --reason R` shipped in 0.6.1.
It retires a RUNNER finding whose path left its runner's scope, and it
refuses every producer finding, llm-review included. The evidenced close is
a second mode of the same subcommand:

- `--fixed <commit>` selects it, and `--test` and `--red-proof` belong to it;
- `--fixed` together with `--out-of-scope` is refused, and so is `--test` or
  `--red-proof` without `--fixed`;
- `--fixed` takes exactly one id, because each finding needs the test that
  proves its own fix. `--out-of-scope` still takes several.

### 8.2 Red proof backs out one commit, and has a control

Section 2 said the pre-fix run "follows the existing `[red_proof]`
machinery". That machinery runs `python -m pytest` and reads pytest's exit
codes. It cannot serve a vitest command, and vitest is the case FN-36 was
filed for. A command can also fail in a fresh worktree for reasons that say
nothing about the fix: the test file is not committed, dependencies are not
installed there, the selector matches nothing. Exit codes do not tell those
apart across runners.

So one throwaway worktree of HEAD is used twice:

1. As checked out, the command must exit 0. This is the control. The repo's
   `node_modules` is linked in when it has one, the way the js_mutation
   consumer does it.
2. The fixing commit is backed out with `git revert --no-commit` (`-m 1` for
   a merge commit). The command must then exit non-zero.

Only that commit is backed out, so commits after it stay and the proof reads
"fails without `<commit>`". Three kinds of path the commit changed are put
back to their content at HEAD after the back-out:

- its test files, by the two naming rules aramid already has (pytest's and
  the js_mutation consumer's). A test added with the fix has to exist to be
  run against the tree without it;
- any file the command names. A test in a file no naming rule recognises is
  still the file under test. Amended 2026-12-10 (channel round 366): not
  the finding's own file when the commit modified or deleted it. A checker
  run as `check.py .github/workflows/publish.yml` names the code it checks;
  kept, that file held the fix in the tree "without" it, and a fix to a
  workflow file could not be proven at all. It is backed out (and left out
  of the files brought in at the fix commit), recorded as
  `red_proof.finding_file`;
- every file the commit added. Taking one away fails the command when it is
  test support, and that failure would read as red.

HEAD decides what "put back" means for each, not what the commit did to the
path: a kept path that HEAD holds is checked out from it, and one HEAD does
not hold is removed. The checkout is given literal pathspecs.

Refused, each with nothing recorded:

- a `<commit>` with no parent;
- a `<commit>` that changes no existing source file (only tests, or only new
  files): nothing is left to back out;
- a control run that does not exit 0;
- a `<commit>` git can no longer back out, because a later commit changed
  the same lines of a path that has to be backed out. The refusal names the
  path (the first by name, and how many more). A guess at the tree without
  the commit would prove nothing. A conflict in a kept path is not a
  refusal: that path is put back as HEAD has it whatever the back-out did;
- a back-out that fails and leaves no conflict git can list. The refusal
  quotes git;
- a run without the fix that exits 0, times out or cannot start.

**The first design was wrong, and a prototype showed it.** It put every
non-test path that differs between `<commit>^` and HEAD back to its content
at `<commit>^`. Two faults:

- it proved "fails without everything since `<commit>^`", not "fails without
  `<commit>`";
- a helper or a test in an unrecognised location, added by any later commit,
  went missing with the rest, and the command then failed for that reason.
  That is a false red.

Tried in scratch repositories, nine shapes: plain, with CRLF files under
`core.autocrlf`, a later commit in another file, a later commit in another
hunk of the fixed file (with and without autocrlf), a later commit on the
fix's own lines (refused), a fix that adds a helper outside `tests/`, a fix
made only of new files (refused), and a test in an unrecognised file named
in the command. Each came out as intended, the repo's own tree was untouched
and no worktree was left behind.

Hooks, measured: `git worktree add` runs the repo's `post-checkout` hook, as
it does for every worktree aramid builds. It runs before the control, so
both runs see what it did. Putting the kept paths back is a `git checkout`
too and would run the hook between the two runs; that call is made with
hooks off. `git revert --no-commit` runs no hook.

What red proof still cannot tell, two things:

- test support that the fixing commit MODIFIED, outside every recognised
  test location and not named in the command, is backed out with the fix. A
  failure caused by that reads as red;
- HEAD with one commit taken out is a tree nobody ever committed. When a
  later commit uses something the fix introduced (a function, a
  parameter), the command fails there because the tree no longer fits
  together, and that also reads as red. It shows the test needs the commit,
  which is less than showing it detects the bug. Seen while reviewing the
  build, not measured.

**Replayed on real state, and what it found (2026-10-10 18:15Z).** This
repo has one finding of FN-36's kind: `ea21b2a8`, an llm-review finding
raised 2026-09-07 at `mutation.py:88`, fixed the next day in `5eba4d3` in
the resolver, not at the quoted line, and open ever since under a
suppression entry. Fourteen later commits touch the two files that fix
changed. The built command was run from the committed tree
(`c6a1589`) in a scratch clone, against a copy of this repo's ledger file
(the main database file only, without its write-ahead log; the real ledger's
path was never opened by the command):

- with `--red-proof`: **refused**. "`5eba4d3d1e8f` can no longer be backed
  out of HEAD ... a later commit changed the same lines". Nothing recorded.
  Tried by hand in the same clone: `git revert --no-commit 5eba4d3`
  conflicts in six of the eight files the commit changed. Both source files
  with later edits are among them, and so are `CHANGELOG.md` and the user
  guide, which a later release rewrites whatever the fix was;
- without it: closed. The named unit test passes at HEAD, `ledger show`
  prints the three evidence lines with `red proof: not run`, and
  `ledger filter --json` gives `resolved_by: evidenced_close`.

The refusal is the command doing what it says. It is also a limit that
matters, found on the first real case tried: **once the lines a fix
changed have been edited again, red proof cannot be shown, and this repo's
one real case, a month old, is in that state.** How common that is has not
been measured beyond this one case. Two consequences for decisions already
made:

- A confirmed critical closes only with red proof (section 5, question 1).
  One whose fix was edited later has no exit again, which is the gap that
  decision was meant to close.
- "A close through MCP always requires red proof" (question 3) would refuse
  every finding in that state that an agent tries to close.

A way out exists and is not built, because it changes what the proof
claims: when the commit cannot be backed out of HEAD, show red at the fix
itself. Check out `<commit>`, bring in the named test as it is at HEAD,
require the control to pass there, back the commit out (always clean, it is
the tip) and require the test to fail. That proves "the test passes with
the fix and fails without it, as the code stood when the fix was made",
not "at HEAD". The source in both runs is a state that was committed
(`<commit>` and its parent), so the second limit above does not apply to
it; its own limit is a test that no longer runs against the old code, which
the control would refuse. It is a question for
the operator (8.6). (Decided 2026-10-11 and built, with two changes to this
sketch: section 9.1.)

**Second pass, the same evening: four defects in the committed back-out,
fixed before any push.** The replay's six conflicts included two test files,
which are kept at HEAD whatever the back-out does to them. That was the
first defect, and measuring git for it in a throwaway repository showed
three more. Each is now a test:

- A conflict in a kept path refused the proof. Measured: a `git revert
  --no-commit` that conflicts still backs out every path it can, and `git
  checkout <head> -- <path>` puts an unmerged kept path back. So only a
  conflict in a path that has to be backed out is a refusal, and it names
  the path.
- A file the fix added that a later commit deleted refused the proof with
  "git could not put the test files back": `git checkout` refuses a path
  its tree does not hold. Measured.
- A test the fix deleted that a later commit brought back unchanged was
  removed again, because the rule looked at what the commit did to the path.
  Measured: that back-out is clean and leaves the file in place; the old
  rule then deleted it. A command that needs the file fails for a missing
  file, and that reads as red. This one was a false red, not a refusal.
- A kept path named `app/[id]/page.test.ts` is a pattern to `git checkout`.
  Measured: checking out that one path also restored `app/i/page.test.ts`.
  Had the fix changed that neighbour, it would have come back and the test
  would have passed without the fix, a wrong refusal.

The rule now is the one stated above: HEAD decides which kept paths come
back, and the pathspecs are literal.

The replay was run again with that code (imported from the working tree,
acting on a fresh scratch clone of `c6a1589` and a fresh copy of the ledger
file): still **refused**, now as "`5eba4d3d1e8f` can no longer be backed out
of HEAD -- it conflicts with later changes to CHANGELOG.md and 3 more
file(s)". The four are `CHANGELOG.md`, the user guide and the two source
files; the two test files no longer count. So the limit stood as written,
and the question for the operator with it. Section 9.1 is the answer.

### 8.3 The event

```
{"auto_resolved": "evidenced_close", "commit": "<full sha>",
 "test_argv": ["..."], "test_rc": 0, "reason": "...", "head": "<HEAD sha>",
 "red_proof": null,
 "via": "cli"}
```

With red proof, `red_proof` is
`{"at": "head", "base": "<sha of the commit's first parent>", "control_rc": 0, "pre_fix_rc": N, "backed_out": K}`,
where K is the number of the commit's paths that were backed out. `at` was
added with the second build; a proof shown at the fix commit records
`"at": "commit"` and two more keys (9.1). `via` is `cli`; `mcp` is reserved
for 8.6.

### 8.4 `ledger show` and `ledger filter --json`

Sections 2 and 5 said `ledger show` prints the event's payload. It did not
[V, 2026-10-10: it printed each event's time, type and run id]. The build
adds three lines under an evidenced close: the commit with who closed it and
why, the test command with the HEAD it passed at, and the red proof or "red
proof: not run".

`ledger filter --json` gains `resolved_by` on every row. It is the resolver
named on the row's last resolution, and `evidenced_close` for this command.
It is null on a row that is not resolved, and on one its own tool resolved
by no longer reporting it, since that route names no resolver.

### 8.5 Rules settled from the code

- `<commit>` may be any rev git resolves. The event records the full sha.
- A finding whose detection recorded no `head` (detections before
  2026-09-06) skips the "a fix cannot predate its finding" check. Refusing
  would strand every older finding.
- No tracked file may have uncommitted changes. The event records the commit
  the test passed at, and an edited tracked file makes the tree something
  else. Untracked files do not count.
- The finding's status is read again after the test ran. A test can run for
  minutes, and a gate or an override may have changed the row meanwhile.
- Each run is bounded by `[tests].timeout_s`: one at HEAD, and two more with
  red proof, or three more when the proof moves to the fix commit (9.1: the
  control at HEAD has run by then, and the fix commit needs its own). A value the config loader has already called wrong (text, a
  boolean, zero or less, or a `tests` that is not a table) is read as the
  default, 300 s.
- `--test` is split POSIX-style, like a string `[tests].command`. On Windows
  a path in it wants forward slashes.
- Rule 5 of section 2, as built: the command goes through
  `runners.tests._argv` and `run_subprocess`, as a `[tests].command` does. A
  relative path to a program is anchored at the repo root, so it names the
  same program in the worktree, and a program that cannot be found is a
  refusal.

### 8.6 The MCP tool is not built: three questions for the operator

(All three were answered on 2026-10-11. Section 9 has the answers and what
was built from each.)

Section 5, question 3 was decided: expose `aramid_ledger_resolve`, and always
require red proof through it. Found while planning the build: `--test` is a
command line. Through MCP that makes aramid's server run whatever program
the caller names. No MCP tool does that today: `aramid_check` runs only the
repo's own test suite, which is the command its tracked config declares or
the suite aramid detects. An agent host that allows aramid's tools without
asking, but asks before a shell command, would be bypassed by it.

The command-line close does not have this problem: whoever can type it can
already run the program. So the command-line close is built, and the MCP
tool waits for the operator to choose its shape:

1. test selectors only: the caller names tests, and aramid appends them to
   a command the repo declares in tracked config;
2. any command, as at the command line;
3. no MCP tool.

A second point for the same decision: an agent with a shell can run the
command-line close without `--red-proof`. If "an agent's close always shows
red proof" is meant for those agents too, the agent hook is where it would
be enforced. The hook today looks at git commands only (`--no-verify`, a
changed hooks path); it does not read an `aramid` command line, so that
would be a new kind of rule for it.

A third question came out of the replay in 8.2: whether red proof should
fall back to the fix commit itself when the commit can no longer be backed
out of HEAD. Without it, "always red proof" for MCP and for a confirmed
critical refuses every fix whose lines were edited afterwards.

Waiting on the first two answers: the `ARAMID.md` template. Its command list
is where an agent in a consumer repo learns what exists, and it does not
name the close yet, because the line to write depends on both answers (an
MCP tool name or the command line, and whether red proof is required).
Changing the template also makes every consumer's `ARAMID.md` stale until
`aramid init` is run again there, so it is done once, not twice.

### 8.7 Tests, as written

`tests/unit/test_ledger_resolve_fixed.py` holds the command's tests at unit
scope, because the drain confirms a mutant against the unit suite alone.

- A small real git repository is built once for the module. Tests that only
  read it share it; a test that commits, edits a file or builds a real
  worktree gets a private copy.
- Five tests build a real worktree and really run the checks, because what
  they pin is the tree git leaves: what is backed out, what stays, what a
  later rewrite of the fix does (since 9.1: the proof at the fix commit,
  with a check written after the fix brought in from HEAD), what later
  changes to the kept paths do, that a kept path with brackets in its name
  brings back only itself, and that no hook runs between the two runs.
- The rest decide nothing about the tree, so `git worktree`, `git revert`
  and `git checkout` answer without acting and the runs are scripted.

The safety net of section 6 is in `tests/unit/test_llm_consumer.py`: a
finding closed on evidence that a review raises again is `open` again, and
an overridden one is not raised and stays `overridden`.

## 9. Second build: the operator's decisions of 2026-10-11

The three questions of 8.6, and one from the plan, were asked one at a time.
Each answer was the recommended option.

| # | Question | Decision |
|---|----------|----------|
| 1 | Shape of the MCP tool (8.6) | Test selectors only, appended to a command the repo declares in tracked config. |
| 2 | Red proof when the fix cannot be backed out of HEAD (8.2) | Show it at the fix commit instead; the event says which proof it was. |
| 3 | An agent's command-line close without `--red-proof` (8.6) | The agent hook refuses it. |
| 4 | FN-41, the `claude -p` reviewer | Restrict it and prove the restriction with one or two real calls. Plan item FN-41, not this spec. |

### 9.1 Red proof at the fix commit (built 2026-10-11)

When the back-out of HEAD conflicts in a path that has to be backed out, the
proof is no longer refused. HEAD's worktree is removed and a second one is
checked out at `<commit>`:

1. The files the command names that HEAD holds are brought in as HEAD has
   them (`git checkout <head> -- <paths>`, literal pathspecs, hooks off).
   The test on offer is the one at HEAD. It may have been written after the
   fix, and then `<commit>` does not have it.
2. The command must exit 0 there. That is the control. If it does not, the
   close is refused: "`<commit>` can no longer be backed out of HEAD -- it
   conflicts with later changes to `<file>` [and N more file(s)] -- and at
   `<commit>` itself the test exits N: as it is at HEAD it does not run
   against the code as it stood when the fix was made".
3. The paths that would have been backed out at HEAD are put back as the
   commit's first parent has them (`git checkout <parent> -- <paths>`).
   Each of them was modified or deleted by the commit, so the parent holds
   it. The commit's tests, the files it added and the files the command
   names stay, by the rule of 8.2.
4. The command must exit non-zero.

Two things in the sketch of 8.2 and in the first draft of this section were
dropped before the build:

- "Run the commit's own copy of the test first, and bring HEAD's in only if
  that fails." That is two controls, and which of them passed would decide
  which test the proof is about. One rule instead: the test on offer is
  HEAD's, always.
- "Back the commit out with `git revert`; always clean, because it is the
  tip." It is not clean once HEAD's copy of a test is in the tree and the
  commit touched that file too: git refuses to revert over the local change
  [V, 2026-10-11, throwaway repository]. A checkout of the parent's copy of
  each path needs no merge.

What it proves: the test, as it is at HEAD, passes with the fix and fails
without it, in the code as it stood when the fix was made. With the first
check of every close (the command exits 0 at HEAD) that is the evidence
offered. It does not prove "fails without the fix at HEAD", and the event
says which was shown:

    "red_proof": {"at": "commit", "base": "<parent sha>", "control_rc": 0,
                  "pre_fix_rc": N, "backed_out": K,
                  "head_conflicts": M, "brought": B}

M is the number of paths in conflict at HEAD among those that had to be
backed out, B the number of files brought in from HEAD. The ordinary proof
records `"at": "head"` and the four keys of 8.3. The line the command prints
ends "failed (exit N) without the fix as the code stood at `<commit>`", and
`ledger show` prints "red proof at the fix commit (it can no longer be backed
out of HEAD: M file(s) in conflict): exit N with it backed out against
`<parent>` -- K of its path(s); B test file(s) brought in from HEAD".

Not moved to the fix commit: a commit with nothing to back out, a control
that fails at HEAD, a test that passes without the fix at HEAD, and a
back-out that git refuses without leaving a conflict it can list. Those say
something about the test, the commit or git, not about later edits.

A confirmed critical closes on either proof. The question was asked because
such a finding had lost its exit (8.2), and a proof at the fix commit gives
it back.

Limits:

- The first of 8.2 holds here too: test support the commit modified goes
  back with the fix.
- The second does not arise in the form 8.2 gives it, because no later
  commit is in this tree. The tree without the fix is still one nobody
  committed: the parent's source, with the commit's own tests and added
  files, and HEAD's copy of the named test.
- A new one. Nothing here shows that `<commit>` is what makes the test pass
  at HEAD. A later commit may have replaced the fix with another; the test
  passing at HEAD then shows the bug gone, but not by the commit named. The
  proof at HEAD does not have that gap.

**Replay 3 (2026-10-11 07:37Z).** The case of 8.2 again: the working tree's
code, acting on a fresh scratch clone at `7a016ca` and a fresh copy of the
ledger file. **Closed.** `5eba4d3` changed eight paths. Three are tests and
stay. Five are backed out, and four of those conflict at HEAD, 231 commits
later: the two source files with later edits, `CHANGELOG.md` and the user
guide. The named test is in `tests/unit/test_mutation_gate.py`, a file that
commit itself wrote to. HEAD's copy of it was brought in, the test passed at
`5eba4d3`, and it failed (exit 1) with the five paths put back to `5e445c6`.
The real ledger file's hash was the same before and after.

Tests: the real-worktree test of a later rewrite now ends in a close at the
fix commit, with a check that only HEAD holds. Twelve scripted tests pin the
order of git's calls there, what is brought in, both refusals of the
control, both refusals of the run without the fix, each git failure, that
each worktree gets and loses its own `node_modules` link, and that a
confirmed critical closes on this proof. Every limb was perturbed in a
scratch copy of the tree and seen to fail its test.

### 9.2 The MCP tool: `aramid_ledger_resolve` (built 2026-10-11)

Arguments: `id`, `commit`, `tests` (one or more selectors), `reason`. All
four are required.

- The command is `[tests].select_command` from the `aramid.toml` that HEAD
  holds (read with `git show HEAD:aramid.toml`, so neither the user-level
  config nor an uncommitted edit can supply it), with the selectors appended.
  A repo that declares none is refused, naming the key.
- A selector is `<path>`, or `<path>::<rest>` when the declared command is
  pytest. `<path>` must be a file HEAD holds, and a selector may not start
  with `-`. So a selector is only ever a positional argument that names
  committed test code: never an option, never a file outside the repository.
- A selector is also held to a set of plain characters. On Windows a
  declared command such as `npx vitest run` starts a `.cmd` shim, and
  cmd.exe reads `&`, `|`, `<`, `>`, `^`, `%` and a double quote in an
  argument as syntax.
- Red proof is always run. The event records `"via": "mcp"`.
- The checks on the finding and on the commit are those of the
  command-line close, and so is the event. Where the test is run is not:
  see 9.4.

As built (`evidenced_close.selected_command`, `ledger_cmd.
cmd_ledger_resolve_selected`, `mcp_tools._ledger_resolve`):

- **The key is new: `[tests].select_command`**, a string (split
  POSIX-style) or a list of strings. It is in `config_keys.OPTIONAL`, so
  the config check knows it, and nothing but this tool reads it. The gate
  runs `[tests].command`, which names its own paths and could not take
  selectors.
- **A selector must also be a test file by aramid's rules**: under `tests/`
  or `__tests__/`, or named `test_*.py`, `*_test.py`, `*.test.*`,
  `*.spec.*`. This was added during the build. pytest imports any file it
  is handed, so "a file HEAD holds" alone would let a committed script be
  run by calling it a test.
- **The characters**: ASCII letters and digits (ASCII since 9.4), and
  `_ . / [ ] : @ + -`. No space,
  no parentheses, none of `= , ; & | < > ^ % " ' ! $` or a backtick. A
  backslash is let in for the path only and rewritten to `/`. A test on
  Windows starts a real `.cmd` shim and shows that
  `tests/[id]/+page@x-y_z.test.js` arrives as one argument.
- **What that costs**: a vitest name filter (`-t 'routes CN'`) cannot be
  passed, and a parametrized pytest id with characters outside the set
  cannot be named. Both are refused with "close this one at the command
  line with --test". The file can always be selected whole.
- **`::` is read only for pytest** (`runners.tests._is_pytest_argv` on the
  declared command). For any other runner the whole selector is the path, so
  `a.test.js::x` names no file HEAD holds and is refused.
- **Order of the checks**: the list of selectors is well-formed; HEAD names
  a commit; the committed `aramid.toml` declares a command; each selector.
  Then `cmd_ledger_resolve_fixed` runs with the argv as built and
  `via="mcp"`, and the route is what makes red proof unconditional (9.4).
  A refusal comes back as an MCP result with `isError`
  true and the same sentence the command line prints.
- **The handler reads four arguments and no others.** A `test`, a `command`
  or a `red_proof` that a caller adds is not looked at.
- Tests: `tests/unit/test_ledger_resolve_selected.py` (84 after 9.4),
  `tests/unit/test_mcp_tools.py` (the tool's schema, its argument checks,
  and one refusal end to end), `tests/integration/test_mcp_server.py` (the
  tool list a client is served).

### 9.3 The agent hook rule (built 2026-10-11)

The pre-tool-use hook also reads an `aramid ledger resolve` command line:
`--fixed` without `--red-proof` is an advisory while the agent surface
bakes and a denial once it is armed, like a hook bypass. Token-level, like
the git rules: the values of `--test`, `--reason` and `--fixed` are skipped,
so text inside them cannot match, and the abbreviations argparse accepts
(`--fix`, `--red`) are read as the flags they stand for. The table of flags
is checked by a test against the real parser, so a flag added to `ledger
resolve` later cannot go unread.

As built (`agent_bypass._scan_one_aramid`, `agent_hook._said`):

- **aramid is recognised by shape, not from a list of launchers.** Any word
  of the command whose file name, lower-cased, is `aramid`, `aramid.exe`,
  `.cmd`, `.bat`, `.ps1` or `aramid.__main__` starts a scan, and so does
  `-maramid`. That covers a path to the executable, `python -m aramid`,
  `py -3.14 -m aramid`, `uv run aramid` and an environment prefix without
  naming any of them. The sketch above listed four launch forms; a list
  would have missed the next one.
- **Read as argparse reads it**, each point measured on the real parser:
  an unambiguous prefix is the flag; `--flag=value` carries its value; a
  value flag takes the next token; nothing after a bare `--` is an option.
  Options before the subcommand are stepped over one token each, and a
  test pins that no global option takes a value.
- **No early exit.** A token the table does not know is stepped over, and
  the scan goes on to the end of the command segment, so a flag is found
  wherever it stands.
- **The message** names the rule and what to do: re-run with `--red-proof`
  added. Armed, the call is denied; baking, the same sentence is advice.
- **Not seen, each pinned by a test as a known gap**: aramid started by an
  unquoted Windows path (the command is split as a POSIX shell splits it,
  so the backslashes go; the git rules have the same gap), and a close made
  inside another program (`python -c`). A close the parser would reject
  anyway gets the same advice. The list was looked at again in 9.4.
- **What the rule is not**: the guard on a confirmed critical. The command
  refuses that close without red proof for everyone. The rule adds that an
  agent shows red for every close.
- Tests: `tests/unit/test_agent_bypass_resolve.py`, four in
  `tests/unit/test_agent_hook_dispatch.py`, and one through the real hook
  process in `tests/integration/test_agent_hook_cli.py`.

### 9.4 The security review of `9b37b81`, and what it changed (2026-10-11)

`9b37b81` carried 9.2 and 9.3. The security review that runs on each commit
reported two findings on it. Only their titles reached the session that
fixed them: code execution across a trust boundary in `evidenced_close.py`,
and a policy bypass through a parser differential in `agent_bypass.py`. The
text of the findings did not. So each was rebuilt by testing what its title
could mean, and this section records what those tests found, not what the
review said. `9b37b81` was not pushed before the fix was on top of it.

**Whose files a close through MCP runs.** The caller of an MCP tool may be
one who can write files in the working tree and cannot run a program.
Measured, each with a planted file that writes a marker when it is run:

- The first run of a close was at the repo root. An untracked `conftest.py`
  there was run by pytest, and an untracked `pytest.py` was imported by
  `python -m pytest` in place of pytest. The check for uncommitted changes
  looks at tracked files only, which is right at the command line.
- As fixed, a close through MCP makes no run in the working tree.
  `cmd_ledger_resolve_fixed` is told the route, leaves out the run at the
  repo root, and always shows red proof. The control of red proof, in a
  clean checkout of HEAD, is then the run that shows the test passing at
  HEAD. Two runs, or three at the fix commit. Uncommitted changes no longer
  stop a close through MCP, and they are not tested.
- git runs `post-checkout` when a worktree is made, and the hook is a file
  the same caller could write (`.githooks/` in a repo aramid gates). Through
  MCP both worktrees are made with an empty hooks path. At the command line
  the hook runs as before, in both worktrees; that run is the control.
- A selector is made of ASCII letters and digits. `str.isalnum` accepts
  U+02BA, and Windows turns that character into a double quote when it
  converts a command line to the ANSI code page (measured with
  `WideCharToMultiByte` for code pages 1252, 437, 850 and 1250; U+02B9
  becomes an apostrophe).
- Not closed, and said in the guide: what is installed. `node_modules` is
  linked into the worktree, a virtualenv the declared command names is the
  repo's own, and the interpreter's packages are what they are. The tool is
  not a sandbox. Nor does any of this help against a caller who can write
  `.git/config`: git then runs what that file names on the next git call,
  whoever makes it.
- `[tests].timeout_s` is still read from the working tree's config. It
  bounds a run. It does not choose what is run.

**How the hook reads a command.** The close rule is the one rule that
looks for a flag that is absent. So wherever the reader cuts a command up
differently from the shell, a close gets through: words the reader takes in
and the shell does not hand to aramid can supply `--red-proof`, and words
the shell does hand over, read as something else, hide `--fixed`. Each row
was measured against the reader `9b37b81` shipped:

| Command (shortened; `C` is a close without red proof) | `9b37b81` | Now |
|---|---|---|
| `C`, and `echo --red-proof` on the next line | let through | answered |
| `aramid ledger resolve id --reason issue#12 --fixed c --test t` | let through | answered |
| `aramid ledger resolve id >log --fixed c --test t --reason r` | let through | answered |
| `aramid ledger resolve id --reason ";" --fixed c --test t` | let through | answered |
| `aramid ledger resolve id --reason $(cat why) --fixed c --test t` | let through | answered |
| `aramid $(true) ledger resolve id --fixed c --test t --reason r` | let through | answered |
| `C`, and `echo 'oops` on the next line (a quote that never closes) | let through | answered |
| `... --fixed $(git rev-parse HEAD) --test t --reason r --red-proof` | answered, wrongly | let through |

The first two are what the review's title pointed at. The redirection came
from a second reading of the first fix. The rows with `$(true)` and with
the open quote came from running generated commands under bash (below).

As fixed (`agent_bypass._shell_text`, `_operators`, `_segments`), for every
rule:

- a newline outside quotes ends a command;
- `#` starts a comment only where a word starts, and the comment ends with
  its line;
- a backslash or a backtick before a newline continues the line;
- a redirection goes with the one word after it and with the number in
  front of it, and does not end the command;
- `( )` holds commands of its own, and the command around it goes on after
  the `)`. A process substitution is one word of the command around it;
- an operator character inside quotes, or escaped, is text. The lexer is
  handed a private-use stand-in for it and the word gets the character back;
- a quote that never closes ends the reading (`_tokens`). The words before
  it are read, the word it opened in and what follows are not. The spec of
  2026-08-31 (section 6) let such a command through whole, as a way to fail
  open. But bash runs a script line by line: a close on the first line has
  been made by the time an open quote on the third is a syntax error. And
  what does not pair up by the POSIX rule can run as written: a heredoc
  with an apostrophe in its text, a PowerShell string that ends in a
  backslash.

In the close rule a word that starts with `$` is stepped over between
`aramid`, `ledger` and `resolve`, since the shell may make nothing of it.
shlex still splits the words. Its own comment rule is switched off: it is
the rule that ends a line at `fix#12`.

The git rules read the same way, and that changes released behaviour. Five
misses are gone (`-m fix#12 --no-verify`, a flag after a redirection, a
flag after `$( )`, a flag after a quoted operator, a commit in front of an
open quote) and one false alarm (a `git push -n` on the line after a
commit). One command that runs in no shell is refused where it was let
through: `git commit -n "unclosed`. Measured against the reader of 0.20.7;
CHANGELOG, Fixed.

**A backtick is read twice.** The first version of this fix read a backtick
inside double quotes as PowerShell's escape, for every rule. In bash that
let ``--reason "by `whoami`" # --red-proof`` through, which `9b37b81` had
answered: bash ends that string at its quote, and the rest is a comment.
Read the POSIX way, PowerShell's ``--reason "see `"issue #12`" now" --fixed
c ...`` hides the close instead. Neither reading is right for both shells.
The close rule makes both and answers if either holds a close without red
proof. The cost is pinned by a test: a false alarm in PowerShell when a
reason has escaped quotes with a `#` or an operator between them. The git
rules keep the one reading they had.

Reading up to an open quote has a cost of the same kind, pinned by tests
too. Where the shell pairs quotes the POSIX rule does not, a `--red-proof`
after them is not read and the close is answered: in PowerShell a reason
that ends in a backslash or holds an odd number of escaped quotes, in bash
a reason written as `$'it\'s'`. With the flag in front of the reason all
three are read right, and ARAMID.md now says to put it there.

The two readings are not treated alike when one is cut off. The POSIX
reading counts as far as it gets, always: it is bash's own, and bash ran
what it shows. The reading with PowerShell's backtick counts when it gets
to the end, or when neither does. Cut off while the POSIX reading is whole
it is left out. Counting it there was tried first and measured: it answers
a proper bash close whose reason ends in backticks, ``--reason "by
`whoami`" --red-proof``, because the backtick before the last quote would
escape it. Leaving out a cut-off POSIX reading whenever the other is whole
was weighed too and not done: two lines of bash get a close past that (a
comment that holds one quote and the flag, then a line that only the
second reading can pair up). A test pins those two lines, and bash was
asked what it does with them.

**Compared with the shells themselves.** Reading shell syntax from memory
is what produced the differences above, so the reader was run against the
shells. A fake `aramid` and a fake `git` record their arguments and do
nothing else. Each command is run under the shell, the module's own flag
rules are applied to the arguments the shell built, and that answer is
compared with `find_bypass` on the command text. The two can differ only
where the reader and the shell cut the command differently.

- bash (Git Bash on Windows), 1406 commands: a fixed list of
  125 and 1281 generated ones, each a close or a
  `git commit --no-verify` with one to three fragments dropped between its
  words (redirections, comment signs, operators, newlines, substitutions,
  quoted operators, a lone quote). 1296 agree. Five are
  misses, of four kinds: a flag inside backticks (twice), a flag that `$( )` produces, `git $(true) commit`, and a flag after `$'it\'s'`. 105 are
  false alarms: in 87 bash runs neither program, because the command is a syntax error (an empty `( )`, a quote that never closes on the command's own line, a stray `&` or `|`) and the reader reads its words all the same; in 16 a `$( )` between `aramid`, `ledger` and `resolve` turns into a word, where the reader steps over it; one is a heredoc whose text is the line `git commit --no-verify`; and one is a `--red-proof` after `$'it\'s'`.
- PowerShell 7, 97 commands from a fixed list: 79 agree.
  Twelve are false alarms: five are a cost of reading PowerShell by POSIX rules, each a proper close that is answered (the two that the test above pins, and a `--red-proof` after a reason that ends in a backslash, after one that holds one escaped quote, and after a `<# #>` comment); three are commands PowerShell does not run as written; three hold a word that `$( )` or `$null` builds; one uses `--%`. Six are misses, all
  PowerShell quoting that the reader does not follow: a string that ends in a backslash with `--fixed`, or `--no-verify`, after it (two commands); one escaped quote in a `git commit` message with the flag after it; an escaped quote and a `#` in such a message (the git rules read a backtick one way); a backtick that escapes `;` outside quotes; and a `<# #>` comment. The
  fakes are PowerShell functions there, so this measures how PowerShell
  parses a command and not how it passes arguments to a native program.

**Perturbations**, each made in a scratch copy of the tree, each failing
the test named for it: 100 of the reader, 39 of the rule
and the hook, 81 of the MCP close.

**What is left**, each named in the guide under Agent surfaces: a close
made inside another program; a command that is built when it runs; aramid
started by an unquoted Windows path; the lines of a heredoc, read as
commands; and quoting that is not POSIX quoting (PowerShell's, and bash's
`$'...'`), where the reader can see a quote that never closes and reads
nothing after it. A reading of PowerShell by its own rules is recorded as
FN-45, with the misses above.

### 9.5 The security review of `3697181` (2026-10-11)

The review of the fix in 9.4 reported two more findings, again by title
only, both in `evidenced_close.py`: incomplete isolation, and code
execution through repository state that is not committed. They were
rebuilt by asking one question of the MCP route: what in the repository's
directory, other than what HEAD holds, takes part in a run?

- **The program the command names.** `_run` anchored a relative `argv[0]`
  at the repo root, for the runs in a worktree too, so that
  `.venv/Scripts/python` names the repo's interpreter there. A declared
  `tools/test.sh` was therefore the working tree's file, with whatever edit
  nobody committed, and through MCP an uncommitted edit no longer stops the
  close. Measured with a launcher that leaves a marker: it ran, in the
  worktree of HEAD and in the one at the fix commit. As fixed, a close
  through MCP hands `_run` the files HEAD holds. The checkout is asked
  first, and the repo root only for a file HEAD does not hold. At the fix
  commit the launcher is one of the files brought in from HEAD, since the
  command names it. When the command spells it another way than HEAD holds
  it (`tools/../tools/run`, another case) it is not brought in, that
  checkout lacks it, and the close is refused. It is never filled in from
  the working tree.

  The same file named another way is the same file, and three ways of
  naming it went past the first version of this fix:
  - On Windows `tools/run` starts `tools/run.cmd`. No file has the name the
    command uses, so nothing was anchored, in the checkout or at the root,
    and the name was looked up from the directory aramid's process runs in.
    For an MCP server that is the repo. Measured: the working tree's
    launcher ran. `runners.tests._argv` now tries the extensions of
    `PATHEXT`, in its order, after the name itself. That is the gate's and
    the drain's anchoring too, and there it mends
    `.venv/Scripts/python` for `python.exe`, which was found from the
    directory aramid was started in and so not by a drain started elsewhere.
  - An absolute path into the repo is read through MCP as the path from its
    root, and so is asked of the checkout like any other.
  - A relative path that names no file under the root is reported missing,
    on both routes. Handed on, it was looked up from the directory aramid's
    process runs in, which is nothing the command said.

  A bare name (`python`) is for PATH to find, whatever HEAD holds under
  that name.

  At the command line nothing else changes, and on purpose. The tree is
  clean there, so the program at the repo root is the one HEAD holds, and a
  launcher that finds what it needs from where it lies (a virtualenv beside
  it) goes on finding it. A test pins that every run starts it there.
- **The hooks git runs.** 9.4 turned the hooks off while a worktree is made
  and while paths are checked out, and the module said that `git revert
  --no-commit` runs no hook. That came from a probe on 2026-10-10 that
  planted eight hook names. With all 28 planted (git 2.53):

  | git call | hooks it ran |
  |----------|--------------|
  | `worktree add --detach` | `post-checkout`, `post-index-change`, `reference-transaction` |
  | `revert --no-commit` | `post-index-change`, `reference-transaction` |
  | `status --porcelain` | `post-index-change` |
  | `rev-parse`, `show`, `ls-tree`, `diff` of two commits | none |
  | `diff --name-only --diff-filter=U`, `worktree remove`, `prune` | none |
  | any of them with an empty directory as the hooks path | none |

  So a close through MCP ran two of the repo's hooks, and at the command
  line the same two ran BETWEEN the control and the run without the fix,
  which the two-run comparison rules out. As fixed, every git call after
  the worktree is made has the empty hooks path, on both routes (`_git`),
  whether or not it was seen to run a hook: which hook git runs for which
  call is git's business and changes with its version. Through MCP the
  `worktree add` has it too. At the command line each `worktree add` runs
  the repo's hooks as before, ahead of the first run in that worktree, and
  so does the `git status` that asks whether the tree is clean.
- **`node_modules`, and a program named by a path that HEAD does not
  hold.** Not fixed. A virtualenv is one such program; a tool that git
  ignores and the output of a build are others. All are files in the
  repository's directory that no commit holds. The worktree is given the
  first by a link and the others by the anchoring above, and a caller who
  can write there can have code run by the tool. 9.4 called this "what is
  installed", and its docstring said it was not a file of the working tree.
  That was wrong: it is not a *tracked* file. Without them a JavaScript
  test cannot run in a clean checkout at all, so closing this means
  refusing the MCP close to such a repo. That is the operator's decision,
  and the same one as FN-44 (`aramid_check` through MCP), where it is
  recorded.
- **`.git/`.** 9.4 called `.git/config` out of reach. The whole directory
  is. Measured here: a blob, a tree and a commit written as loose object
  files (zlib, no git program started for the writes) and the branch file
  rewritten are HEAD to git, with `fsck` clean, and `HEAD:aramid.toml` then
  declares whatever the writer likes. So "the file HEAD holds" holds a
  caller who can write the working tree and not `.git/`, and that is the
  caller this design is about. The hooks are under `.git/` by default, and
  then they are that caller's to write no more than the config is. A repo
  that sets `core.hooksPath` may keep them in the working tree (husky's
  `.husky`, graphite's `.githooks`, as in aramid's own repo), and there the
  empty hooks path is what holds this caller. At the command line the
  comparison of the two runs needs it either way. A hook still runs when
  the test command itself runs git: the close's own calls run none, and the
  command's are the command's.
- **`[tests].timeout_s`**, as in 9.4: it bounds a run and chooses nothing.

66 perturbations of this fix in a scratch copy, each failing a test
(147 over the whole MCP close, counting those). The user guide, the
knowledge base, the changelog and the docstring of `selected_command` now
say what is not bounded, in those words, and the guide says who the MCP
tools are for: an agent that would be let run the repository's tests
anyway.

### 9.6 The security review of `536ae03` (2026-10-11)

The review of the fix in 9.5 reported two findings, by title only, both in
`evidenced_close.py`: a parser differential, and a symlink bypass, each
ending in a program other than the committed one being run. They were
rebuilt from the code and measured against `536ae03` (Windows 11, Python
3.14.5): `_run` as a close through MCP calls it, every launcher printing
one word, so that each arm shows which file ran. The controls read the same
before and after.

| the declared program, and the state | what ran at `536ae03` | as fixed |
|-------------------------------------|-----------------------|----------|
| a path with a root and no drive into the repo (`\dir\repo\tools\run`); the checkout holds the launcher | the working tree's file | the checkout's |
| a whole path into the repo; the working tree's `tools` is a link to a directory elsewhere | the file elsewhere | the checkout's |
| `tools/run`; HEAD holds `tools/run.cmd`, the checkout lacks it, the working tree has an untracked `tools/run.bat` | the untracked file | refused |
| `tools/run`; the checkout's `tools` is a link into the working tree, HEAD holds the launcher | the working tree's file | refused |
| `tools/run`; the checkout lacks it, the working tree's `tools` is a link elsewhere, HEAD holds `tools/run.cmd` | the file elsewhere | refused |
| a `\\?\` path into the repo | the working tree's file, by that name (cmd.exe then failed on the path, exit 1) | the checkout's |

So two sentences of 9.5 were false as written: "an absolute path into the
repo is read through MCP as the path from its root", and "it is never
filled in from the working tree".

Who can bring each about. The third row needs one untracked file and a
launcher that was committed after the fix, which is the ordinary case of
the proof at the fix commit: it is inside the caller this design is about,
one who writes files and runs nothing. The first and the last depend on how
HEAD itself spells the command. The second, fourth and fifth need a link,
in the working tree or among what HEAD holds, and writing a file does not
make one.

What the rows share. Each time, something about names stood in for the
question "which file would start":

- `own[0] != argv[0]` stood for "the checkout has it". Joined to the
  checkout, a path with a root names a file on the checkout's drive and not
  in it, and a link in the checkout leads out of it.
- `.resolve()` and then `relative_to` stood for "into the repo". Following
  the link first made the path read as one that leaves it.
- `_name_at_head` asked about the spelling and about the one file found.
  HEAD's `run.cmd` stood behind a file that PATHEXT tries earlier.

As fixed, the question is asked of the file system:

- `_within(base, file)` says whether a file lies under a directory by
  asking each directory above it whether it IS that directory
  (`os.path.samefile`). Case, a short name, a `\\?\` prefix and a link
  above the directory make no difference to it.
- The checkout's answer counts only when the file found lies inside the
  checkout.
- A whole path, which is every path with a drive or a root, is read as it
  is written, and only then by where its links lead.
- A program taken from the repo is refused when HEAD holds the file that
  would start, or any name the spelling can start: the spelling, and on
  Windows the spelling with each extension of PATHEXT.

Unchanged, and each pinned by a test: an untracked program of the repo is
still run from the repo (the case 9.5 leaves open, with FN-44); a path that
leaves the repo is started as written; a bare name is for PATH to find,
also when aramid's own process runs in the repo's `tools`; the command line
does none of this.

Not measured: a drive-relative path (`F:tools\run`) with the checkout on
another drive, for want of a second drive to write on. pathlib joins it to
the checkout as `F:tools\run`, which Windows reads from the directory
aramid runs in on that drive; `_within` reads it by the same rule as the
rows above.

17 new perturbations of this fix and 11 rewritten ones on the lines it changed, each failing a test (164 over the whole MCP close).

For the operator's question on finding `02d70457`: 9.4, 9.5 and 9.6 are
three reviews, and every bypass of 9.5 and 9.6 is in one branch, the one
that starts a program named by a path. A declared command that may only
begin with a bare name would delete that branch. It would also end the MCP
close for a repo whose runner is a committed launcher (`./gradlew`,
`bin/rails`) or an interpreter named by its path.

### 9.7 The operator's decisions of 2026-10-11, evening

Three questions, asked one at a time. Each answer was the recommended one.

1. **The caller model (FN-44).** aramid's MCP tools do not have to hold a
   caller who can write files in the repository and cannot run a program.
   They run the repository's own code and are for an agent one would let run
   its tests. The docs say so plainly, and it is measured:
   `aramid_check` at `pre-push` runs an untracked `conftest.py`
   (`tests/integration/test_mcp_check_runs_the_working_tree.py`).
2. **Finding `02d70457`, and the branch for a program named by a path.** The
   branch stays as built and the finding is accepted, overridden with the
   reason: the command is read from `HEAD`, which that caller cannot write,
   and the caller may run the repository's tests. A fixed list of runners was
   offered and not taken, since `npm test` and `python -m pytest` run what
   the repo commits and a list bounds nothing.
3. **Reading a command up to a quote that never closes (9.4).** Confirmed.
   It reverses section 6 of the spec of 2026-08-31, which now carries a note.

What this changes in how 9.4 to 9.6 are to be read: the clean checkout of
`HEAD` is what makes red proof a proof of what is committed. The tests pass,
and fail with the fix backed out, on the code `HEAD` holds, whatever lies
beside it in the working tree. It is not a security boundary, and the guide
no longer gives it as one. The measured rows of 9.4 to 9.6 stand as they
are, each pinned by its test. A later review that finds another way to have
a file of the working tree started is a defect in the proof's correctness,
to fix as one. It is not a hole in something the tool promises to hold.
