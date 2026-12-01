# Triage carry: under-threshold code changes still reach a drain

Status: APPROVED by the operator 2026-11-30 ("proceed with 1"; after the
audit below, "add it. And also go"). Revision 2, which folds in the audit. Released in 0.21.3.

## Why

Triage scores each commit by itself against its parent and enqueues it only
at or above `[triage].min_score` (default 40). A score under the threshold is
recorded and then forgotten. An ordinary fix to a file triage has seen
before, with no security path and no risky token, scores at most 25 (blast
radius alone), so a run of such fixes never reaches a drain however long it
gets. A second gap sits beside it: an under-threshold commit made while an
item is already queued does not join that item.

Measured 2026-11-30 in this repo's ledger: every commit after `d44089b`
scored under 40 and none was queued. Three source fixes shipped in 0.21.2
(`e9b9826`, `8ccf19c`, `54f26d3`, 25 each) with the push gate and CI but no
drain mutation run, LLM review or fuzz. Two of the unqueued commits
(`14d5a61`, `e9b9826`) were made while item `2d15994e` sat queued for twelve
hours, and it was drained without them.

## Goals

- Code changes that score under the threshold are carried, not forgotten,
  and reach a drain once enough have gathered, or a day has passed, or an
  item is queued anyway.
- The operator can queue what is carried on demand, so a release can be
  tagged with nothing carried.
- No new stored state: what is carried is read from the triage rows the
  ledger already holds, and survives compaction.
- The operator can see what is being carried.

## Non-goals

- No change to the six signals or their weights.
- No change to how a single commit's own score is recorded.
- No change to drain ordering, budgets or consumers.

## Anti-goals

- A drain item, by sum or by age, for work that holds only tests or prose.
- A range that crosses a history rewrite and drains commits no branch holds.
- A backlog flood: the first drain after the upgrade queuing weeks of old
  commits in every repo.
- Carried work outranking genuinely risky work in another repo.
- Slowing the post-commit hook. Reading rows adds no git call; one
  `is_ancestor` call is allowed, only when a carried run joins an item that
  is already queued and their bases differ.

## Approaches considered

1. **Carry and sum, with an age limit (picked).** Under-threshold rows are
   carried; their scores add up; at the threshold one item is queued for the
   whole carried range. Carried work also queues once it is a day old.
2. **Floor: every code change queues at once.** Simplest and strongest, and
   the most expensive: an item in every drain window for every active repo
   with a source commit, against a drain-wide budget that already defers
   items between repos.
3. **Ride along only.** Carried commits join the next item that queues by
   its own score. No extra drains and no guarantee.

The operator picked 1: it closes the measured gap without turning every
small fix into a 30-minute job in every repo.

## Design

### What is carried

The **carried run** is derived from `TRIAGE_RECORDED` rows. Rows are looked
up by commit id, taking the newest row for each head; position in the ledger
does not matter. (Measured on this repo's 887 rows: 17 times a parent's row
was not the adjacent one, 8 times one commit was triaged twice.)

- Start from the commit being triaged, or at a drain from the newest row for
  HEAD.
- Step to the newest row whose `head` is the current row's `base`.
- Stop when there is no such row, when that row has `queued: true`, when it
  is older than `[triage].carry_window_days`, or when a head repeats.

A rewrite or a branch switch ends the run with no git call, because the
parent has no row. The run's range is `oldest.base .. newest.head`.

The run **holds code** when any of its paths is neither a test file
(`gitutil.is_test_file`) nor prose (suffix `.md`, `.rst`, `.txt`). Builder's
call. The list is deliberately thin: a version bump or a template edit
counts as code, which costs an occasional extra item and never hides one.

### When it queues

In `triage.run_triage`, after scoring the commit:

1. Own score at or above `min_score`: enqueue as today, with the base pulled
   back to the start of the carried run behind it.
2. Otherwise, an item is already queued and the run including this commit
   holds code: the run joins that item. The drain will run anyway.
3. Otherwise, the run holds code and its scores sum to `min_score` or more:
   enqueue the run's range.
4. Otherwise: record only, as today.

A commit whose newest existing row is already `queued: true` is covered:
triaging it again never queues by rules 2 or 3.

At a drain, when the repo's queue is empty and before the pending-retest
item is considered: the run holds code and its oldest row is older than
`[triage].carry_max_age_hours`: enqueue the run's range.

On demand: `aramid triage --queue-carried` enqueues the run at HEAD whatever
it holds and whatever its sum or age, and prints the range and what it
covers, or `nothing carried`.

**Covering invariant.** A row is marked covered only when the item's range
really contains it, and joining never costs the item its own commits.
(Revised during the build, 2026-12-01.) Joining moves the item's head to the
run's, so:

- the run's head must descend from the item's head. A commit on another
  branch, or an amended replacement, does not: it stays carried, the item is
  left as it is, and the run queues by itself once that item is drained
  (the drain's existing re-pointing still handles an amended head);
- when the run starts before the item, the item's base moves back to the
  run's base; otherwise advancing the head is enough, because
  `item.base..head` holds every commit the item's base cannot reach.

The run's own rows answer both questions for the usual shapes (the commit
right after the queued head; a run passing through an empty-range re-test
item). Git is asked only for the rest: at most two `is_ancestor` calls, not
the one the first draft allowed.

**The item's score** is the highest single score in the run, and at least
`min_score`. The sum decides whether to queue, never the priority.

**Ending a run.** An enqueue from a commit marks that commit's triage row
`queued: true`. An enqueue with no new commit (the drain's age rule, the
flag) writes one more row for the same head with `queued: true`, the run's
range and the union of its paths. Either way the newest row for that head is
queued, so nothing is carried twice.

Each item that covers carried rows gains one reason, for example
`carried: 2 commit(s) under the threshold since 14d5a61959db (scores 25 + 25)`,
`carried: 1 commit(s) under the threshold, oldest 26 h (limit 24 h)` or
`carried: 3 commit(s) under the threshold, queued on request`.

### Compaction

`Ledger` compaction keeps only the newest triage row today. It must also
keep every triage row the run walk could still read: the unqueued rows newer
than the newest queued one, within the largest window the config allows.

### Configuration

`[triage]` gains three optional keys:

- `carry` (default `true`): `false` restores today's behaviour exactly.
- `carry_max_age_hours` (default `24`): `0` turns the age rule off.
- `carry_window_days` (default `7`): rows older than this are not carried.

### What the operator sees

- `aramid triage` prints `below threshold; carrying 25 of 40 over 1
  commit(s)` instead of `below threshold` when a run holding code exists.
- `aramid status` adds to the queue line, for example
  `queue: empty | carrying 1 commit(s), score 25 of 40, oldest 3h | 142
  drained | 0 expired`. Nothing is added when nothing is carried.

### Release rule

`RELEASING.md` gains a step before the tag: `aramid status` must show
nothing carried and nothing queued. If something is carried, run
`aramid triage --queue-carried`, then let a drain finish it.

### Rollout

- Ships in the next release, on by default: every gated repo will see
  somewhat more drain items.
- The window bounds the first drain after the upgrade to a week of rows.
- This repo's backlog needs no manual step: the rows from `14d5a61` to
  `7513c67` form one run holding code, so the first drain under the new
  version queues `d44089b..HEAD` once it is a day old.

### Replay of 2026-11-29/30 (worked from the real rows, not run)

`14d5a61` (25) joins item `2d15994e`, queued at the time (rule 2), and so
does `e9b9826`; the 07:00Z drain covers both. `8ccf19c` (25) is carried;
`54f26d3` (25) brings the sum to 50 and queues both at 03:58Z (rule 3).
`96c5356` (25) and `7513c67` (10) are carried at 35 until the release rule
or the age rule queues them. The implementation must reproduce this as a
test.

### Tests (test-first)

- the sum reaches the threshold on the second code commit: one item, range
  from the first commit's base, score the higher of the two and at least 40;
- a single under-threshold commit: recorded, not queued (today's test stays);
- test-only and prose-only runs never queue by sum or by age, and do queue
  with the flag;
- a commit queuing by its own score pulls the run into its base;
- an under-threshold code commit joins an item already queued; the covering
  invariant holds both ways (base moves back; or run stays carried);
- interleaved rows and a commit triaged twice do not break or double-count
  the run; triaging a covered commit again queues nothing;
- a parent with no row, a queued parent and a row past the window each end
  the run;
- after a carried enqueue the next under-threshold commit starts a new run;
- drain: an aged run holding code queues and writes the marker row; a young
  one does not; `carry = false`, `carry_max_age_hours = 0` and the window
  each do what they say;
- compaction keeps a live run and the run still queues afterwards;
- `--queue-carried`: queues, and says `nothing carried` when there is none;
- the `triage` and `status` lines, asserted as whole lines;
- the replay above.

### Docs

`CHANGELOG.md`, `docs/knowledge-base.md`, `docs/user-guide.md`,
`RELEASING.md`, and a pointer from the Phase 2 triage spec's threshold
paragraph.

## Audit of revision 1 (2026-11-30, by the writer)

Fixed in this revision: compaction dropped the carried rows; the run was
followed by ledger adjacency; the replay was wrong; no on-demand queue and
no release rule; an unbounded backlog at rollout; summed scores as
priority; commits beside a queued item still missed; the marker row was
unspecified. Kept as is, on purpose: the thin prose list.

## Left to the builder

- Where the run helper lives (`queue.py` beside `triaged_paths` is the
  natural place) and its signature.
- How a run meets a queued pending-retest item (an empty-range item the
  mutation consumer keys on by its reason): read that consumer first, and
  keep the covering invariant.
- Exact wording of the reason, `triage` and `status` strings, within the
  shapes above.
- The CLI pins a new flag touches (`test_cli_surface`, `test_cli_main`,
  knowledge-base section 4).
