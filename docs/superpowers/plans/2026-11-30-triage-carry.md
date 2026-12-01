# Triage Carry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Under-threshold code commits are carried from the triage rows the ledger already holds and reach a drain by sum, by age, by joining a queued item, or on request.

**Architecture:** A new pure module `src/aramid/carry.py` derives the carried run from `TRIAGE_RECORDED` events (lookup by commit id, no git). `triage.run_triage` applies the queue rules; the drain applies the age rule; `aramid triage --queue-carried` applies it on request. Compaction keeps the rows the run can still read.

**Tech Stack:** Python 3.14, pytest, the existing event-sourced `Ledger` and `queue` modules.

**Spec:** `docs/superpowers/specs/2026-11-30-triage-carry-design.md`

## Global Constraints

- Defaults: `[triage].carry = true`, `carry_max_age_hours = 24`, `carry_window_days = 7`, `min_score = 40`. `carry = false` restores today's behaviour exactly.
- Prose suffixes are exactly `.md`, `.rst`, `.txt`; tests are `gitutil.is_test_file`.
- An item's score is the highest single score in the run, and at least `min_score`. The sum only decides whether to queue; it is capped at 100.
- No git call is added to the hook path except one `gitutil.is_ancestor`, only when a run joins an already-queued item whose base and head both differ from the run's base.
- A row is marked `queued: true` only when the item's range contains it.
- Nothing in the hook path may raise: a malformed row is skipped.
- User-facing strings are asserted as whole lines.
- Files are CRLF in places: edit through the Edit tool, never a heredoc. Tests run as `/c/Python314/python.exe -m pytest <path> -q -p no:cacheprovider`.
- New test files need basenames no other test file has.
- Commits: `git commit -F <file>`, one message file per commit, chain inside `if ...; then ... fi`, `aramid check --staged` first, never `--no-verify`. Trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. No push without the operator's go.

## Review Focus

1. HEAD has no triage row (fresh repo, bootstrap): `--queue-carried` and `status` say nothing is carried and do not fail. (Task 4, Task 5)
2. A triage row with no `base` (root commit), no `paths` or no `score` (older rows): the run ends or skips it; never an exception. (Task 1)
3. `carry_window_days = 0` or negative: nothing is carried, by any rule. (Task 1)
4. `--queue-carried` while an item is already queued: the run joins that item, one item remains. (Task 4)
5. A run whose base was rewritten away so it is not an ancestor of the queued item's base: the item is left as it is and the rows stay carried. (Task 2)

---

### Task 1: The carried run

**Files:**
- Create: `src/aramid/carry.py`
- Test: `tests/unit/test_carry_run.py`

**Interfaces:**
- Produces:
  - `Row(base: str | None, head: str, score: int, at: str, paths: tuple[str, ...], queued: bool)` frozen dataclass.
  - `Run(rows: tuple[Row, ...])` frozen dataclass, rows newest first, never empty; properties `base` (oldest row's base), `head` (newest row's head), `total` (sum of scores, capped 100), `top` (highest score), `paths` (sorted union), `holds_code: bool`, `oldest_at: str`, `scores` (oldest first).
  - `holds_code(paths) -> bool`.
  - `carried_run(events, *, head: str, now_iso: str, window_days: int, pending: Row | None = None) -> Run | None`. With `pending` (the commit being triaged, not yet recorded) the run starts at it; without, at the newest row for `head`. Returns `None` when the start row is missing, or the newest recorded row for the start head is `queued`.
  - `reason(run: Run, *, why: str, max_age_hours: int = 0, now_iso: str = "") -> str` with `why` in `"sum"`, `"age"`, `"request"`, `"joined"`, `"own"`.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_carry_run.py`. Build events with `Event(EventType.TRIAGE_RECORDED, "r", at, payload={...})`. Tests:
  - `test_a_run_follows_parents_by_commit_id_not_ledger_position`: rows `a..b`(25), unrelated `x..y`(10), `b..c`(25); `carried_run(head="c")` has heads `("c", "b")`, `base == "a"`, `total == 50`, `top == 25`.
  - `test_a_commit_triaged_twice_is_counted_once`: two rows `a..b`, then `b..c`; total is 50, not 75.
  - `test_a_queued_parent_ends_the_run`, `test_a_parent_with_no_row_ends_the_run`, `test_a_row_past_the_window_ends_the_run` (row 8 days before `now_iso`, `window_days=7`), `test_a_repeated_head_ends_the_run` (rows `a..b`, `b..a`).
  - `test_the_newest_row_for_a_head_decides_whether_it_is_covered`: unqueued `b..c` then queued `a..c`; `carried_run(head="c")` is `None`; and with `pending=Row("c","d",...)` the run is `d` alone.
  - `test_pending_starts_the_run_before_it_is_recorded`.
  - `test_holds_code`: `["tests/unit/test_x.py", "docs/a.md", "NOTES.rst", "x.txt"]` is False; adding `"src/a.py"` is True; `["src/aramid/data/ARAMID.md.tmpl"]` is True.
  - `test_total_is_capped_at_100`.
  - Review Focus 2: `test_rows_missing_base_paths_or_score_never_raise` (payloads `{"head": "b"}`, `{"base": "b", "head": "c", "queued": False}`); result is a run of the readable rows.
  - Review Focus 3: `test_a_zero_or_negative_window_carries_nothing` returns `None` for `window_days` 0 and -1.
  - `test_reason_strings`, whole strings:
    - sum: `carried: 2 commit(s) under the threshold since aaaaaaaaaaaa (scores 25 + 25)`
    - age: `carried: 1 commit(s) under the threshold, oldest 26 h (limit 24 h)`
    - request: `carried: 3 commit(s) under the threshold, queued on request`
    - joined: `carried: 1 commit(s) under the threshold, joined the queued item`
    - own: `carried: 2 commit(s) under the threshold since aaaaaaaaaaaa, queued with this commit`

- [ ] **Step 2: Run** `pytest tests/unit/test_carry_run.py -q -p no:cacheprovider`. Expected: collection error, no module `aramid.carry`.

- [ ] **Step 3: Implement `src/aramid/carry.py`.** Index rows by head keeping the newest; walk `base -> row whose head is that base`. A row is unreadable (skipped while indexing) when it has no `head`. An `at` that does not parse counts as past the window. `since` in the reason is the run's base, first 12 characters.

- [ ] **Step 4: Run** the same command. Expected: all pass.

- [ ] **Step 5: Commit** `feat(carry): the carried run, read from the triage rows`.

### Task 2: `run_triage` queues carried work

**Files:**
- Modify: `src/aramid/queue.py` (`enqueue`, `record_triage`)
- Modify: `src/aramid/triage.py` (`run_triage`)
- Test: `tests/unit/test_triage_carry_rules.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `queue.enqueue(ledger, at, base, head, score, reasons, *, pull_base: str | None = None)`: on a coalesce, `pull_base` replaces the kept base; ignored for a new item.
  - `triage.carry_settings(cfg) -> tuple[bool, int, int]` = `(carry, carry_max_age_hours, carry_window_days)`.
  - `triage.current_run(cfg, ledger, head, now_iso, pending=None) -> carry.Run | None` (returns `None` when `carry` is off).
  - `run_triage` keeps its signature and return type.

- [ ] **Step 1: Write the failing tests.** Reuse the `_fake_git` and cfg shape from `tests/unit/test_triage.py` (copy the helper; scores come from a temp `graph-out/graph.json` or by monkeypatching `triage.score` to return a `TriageResult` with a chosen score and paths, which is simpler). Tests:
  - `test_the_second_code_commit_queues_both`: `a..b` 25 `src/x.py`, `b..c` 25 `src/y.py`: first returns `queued False`; second `True`; item `base == "a"`, `head == "c"`, `score == 40`; reasons include the whole `sum` string; the `c` row has `queued: true`.
  - `test_a_run_of_tests_and_prose_never_queues_by_sum`: 20 + 20 + 20 over `tests/unit/test_a.py`, `docs/a.md`: no item.
  - `test_a_commit_queued_on_its_own_score_takes_the_run_with_it`: 25 then 70: item `base == "a"`, `score == 70`, reason `own`.
  - `test_an_under_threshold_code_commit_joins_a_queued_item`: item for `a..b` (70), then `b..c` 10 `src/z.py`: one item, `head == "c"`, `base == "a"`, `score == 70`, `c` row `queued: true`, reason `joined`; `gitutil.is_ancestor` not called (monkeypatch it to raise).
  - `test_joining_pulls_an_item_base_back_when_the_run_starts_before_it`: a carried row `a..b` (10, `src/x.py`); an item enqueued directly with `queue.enqueue` for the empty range `k..k`; then `run_triage` for `b..c` (10, `src/y.py`) with `gitutil.is_ancestor(root, "a", "k")` patched to True: the item's base becomes `"a"` and its head `"c"`.
  - Review Focus 5: same shape with `is_ancestor` False: item unchanged, the `c` row has `queued: false`, `run_triage` returns `queued False`.
  - `test_triaging_a_covered_commit_again_queues_nothing_new`: after the sum queued and the item was drained (`queue.mark_drained`), `run_triage` for `b..c` again leaves no queued item.
  - `test_after_a_carried_enqueue_the_next_commit_starts_a_new_run`: third commit 25 alone is not queued.
  - `test_carry_off_is_todays_behaviour`: `carry: False`, 25 + 25: no item.
  - Existing `tests/unit/test_triage.py` must stay green unchanged.

- [ ] **Step 2: Run** the new file. Expected: failures (second commit not queued).

- [ ] **Step 3: Implement.** In `run_triage`, after `score`: build `pending = carry.Row(base, head, result.score, at, result.paths, False)` and `run = current_run(...)`, then the four rules of the spec in order. Rule 2 and a rule-3 enqueue into an existing item share one helper deciding the base: fast paths `run.base in (item.base, item.head)` need no git; otherwise `gitutil.is_ancestor(root, run.base, item.base)` True pulls the base back, False leaves the run carried. Wrap the carry part so any exception falls back to today's behaviour for this commit.

- [ ] **Step 4: Run** `pytest tests/unit/test_triage_carry_rules.py tests/unit/test_triage.py tests/unit/test_carry_run.py -q -p no:cacheprovider`. Expected: all pass.

- [ ] **Step 5: Commit** `feat(triage): under-threshold code commits are carried and queued`.

### Task 3: The drain's age rule

**Files:**
- Modify: `src/aramid/triage.py` (add `queue_carried`)
- Modify: `src/aramid/commands/drain.py` (probing loop, before `_pending_retest_item`)
- Test: `tests/unit/test_drain_carry_age.py`

**Interfaces:**
- Produces: `triage.queue_carried(root, cfg, ledger, at, *, why: str) -> queue.QueueItem | None`. Reads HEAD with `gitutil.rev_sha`, takes `current_run` with no `pending`; `why="age"` requires `holds_code` and `oldest_at` older than `carry_max_age_hours` (0 = never); `why="request"` requires only a run. Enqueues `run.base..run.head` at `max(run.top, min_score)` with the matching reason (joining rules as Task 2), then writes the marker row `record_triage(base=run.base, head=run.head, score=run.total, queued=True, paths=run.paths)`.

- [ ] **Step 1: Write the failing tests** (ledger in `tmp_path`, `gitutil.rev_sha` patched to return the head):
  - `test_an_aged_run_holding_code_queues_and_writes_the_marker_row`: row 26 h old: item `a..b`, score 40, whole `age` reason; `carry.carried_run` afterwards is `None`.
  - `test_a_young_run_does_not_queue`, `test_an_aged_run_of_tests_only_does_not_queue`, `test_a_zero_age_limit_turns_the_rule_off`.
  - `test_the_drain_asks_for_the_carried_run_before_the_retest_item`: call the probing through `cmd_drain` in the style of `tests/unit/test_drain_pending_retest.py` (read that file first and reuse its fixtures): an aged run plus pending rows yields ONE item whose reasons hold the `age` reason, and the `DRAIN_VISITED` payload names it.

- [ ] **Step 2: Run.** Expected: `AttributeError: queue_carried`.

- [ ] **Step 3: Implement.** In `cmd_drain`'s probing loop: `if item is None: item = triage.queue_carried(root, cfg, ledger, clock(), why="age")`, placed before the `_pending_retest_item` line.

- [ ] **Step 4: Run** the new file plus `tests/unit/test_drain_pending_retest.py` and `tests/integration/test_drain.py`. Expected: all pass.

- [ ] **Step 5: Commit** `feat(drain): a carried run a day old is queued`.

### Task 4: `--queue-carried` and what `triage` prints

**Files:**
- Modify: `src/aramid/cli.py:131-134,431-432`, `src/aramid/commands/triage_cmd.py`
- Test: `tests/unit/test_triage_cmd_carry.py`; update the CLI pins (`tests/unit/test_cli_surface.py`, `tests/unit/test_cli_main.py`, `docs/knowledge-base.md` section 4) as they fail.

**Interfaces:**
- Produces: `cmd_triage(root, rev="HEAD", budget=None, queue_carried=False) -> int`.

- [ ] **Step 1: Write the failing tests** (real temp git repo created with `git init --template=<empty dir>`, as `tests/integration/test_triage_cmd.py` does; assert whole stdout lines with `capsys`):
  - below threshold with a run holding code: `aramid triage: <sha7> score 25 (below threshold; carrying 25 of 40 over 1 commit(s)); <reasons>`.
  - below threshold, prose only: line unchanged from today.
  - `--queue-carried` with a run: `aramid triage: queued <base12>..<head12>: 2 commit(s) carried, score 40` and exit 0; the item exists.
  - `--queue-carried` on a test-only run queues it.
  - Review Focus 1: `--queue-carried` in a repo whose HEAD has no triage row prints `aramid triage: nothing carried`, exit 0.
  - Review Focus 4: `--queue-carried` with an item already queued leaves exactly one queued item covering the run.

- [ ] **Step 2: Run.** Expected: argparse rejects `--queue-carried`.

- [ ] **Step 3: Implement.** `--queue-carried` is a `store_true` flag; with it `cmd_triage` skips scoring and calls `triage.queue_carried(..., why="request")`. Same watchdog and error tier as today.

- [ ] **Step 4: Run** the new file, `tests/integration/test_triage_cmd.py`, `tests/unit/test_triage_cmd_exits.py`, `tests/unit/test_cli_surface.py`, `tests/unit/test_cli_main.py`. Expected: all pass after the pins are updated.

- [ ] **Step 5: Commit** `feat(triage): --queue-carried queues what is carried on request`.

### Task 5: `status` shows what is carried

**Files:**
- Modify: `src/aramid/commands/status.py:376-399` (`_queue_lines` gains `root` and `cfg`; update its one caller)
- Test: `tests/unit/test_status_carry_line.py`

- [ ] **Step 1: Write the failing tests**, whole lines:
  - nothing queued, run of one code commit 3 h old: `queue: empty | carrying 1 commit(s), score 25 of 40, oldest 3h | 0 drained | 0 expired`.
  - an item queued and a run: the `carrying ...` segment sits between the `queued (...)` segment and `drained`.
  - nothing carried: both existing shapes unchanged (`queue: empty`, `queue: empty | 142 drained | 0 expired`).
  - Review Focus 1: HEAD unresolvable (`rev_sha` returns `None`): unchanged lines, no exception.

- [ ] **Step 2: Run.** Expected: assertion failures on the new segment.

- [ ] **Step 3: Implement.** Shown only when the run holds code. Any exception while reading the run leaves the line as today.

- [ ] **Step 4: Run** the new file plus the existing status tests (`pytest tests -q -p no:cacheprovider -k status`). Expected: all pass.

- [ ] **Step 5: Commit** `feat(status): the queue line names what is carried`.

### Task 6: Compaction keeps a live run

**Files:**
- Modify: `src/aramid/ledger.py:978-996`
- Test: `tests/unit/test_ledger_compact_carry.py`

- [ ] **Step 1: Write the failing tests:**
  - `test_compaction_keeps_the_unqueued_rows_after_the_newest_queued_one`: rows queued `a..b`, unqueued `b..c`, `c..d`; after `compact` the run at `d` still has two rows and `run_triage` for `d..e` (25) still queues `b..e`.
  - `test_compaction_still_drops_older_triage_rows`: unqueued rows before the newest queued row are gone (the newest triage row is always kept, as today).
  - `test_compaction_keeps_at_most_200_carried_rows`.
  - The existing `test_compact_keeps_queued_item_events_and_latest_triage` stays green.

- [ ] **Step 2: Run.** Expected: the first test fails (run has one row).

- [ ] **Step 3: Implement** in the Phase 2a block: keep triage rows whose `seq` is greater than the newest `queued: true` triage row's, newest 200 at most.

- [ ] **Step 4: Run** the new file and the existing compaction tests. Expected: all pass.

- [ ] **Step 5: Commit** `fix(ledger): compaction keeps the carried triage rows`.

### Task 7: Replay, docs, release rule

**Files:**
- Test: `tests/unit/test_carry_replay_2026_11_30.py`
- Modify: `CHANGELOG.md`, `docs/knowledge-base.md`, `docs/user-guide.md`, `RELEASING.md`, the Phase 2 triage spec's threshold paragraph (pointer), and any config reference that lists `[triage]` keys.

- [ ] **Step 1: Write the replay test.** Seed a ledger with item `2d15994e` queued for `29fbfb1..d44089b` (score 70), then call `run_triage` (score patched) for `14d5a61` 25 `src/aramid/commands/doctor.py`, `e9b9826` 25 `src/aramid/detectors.py`, mark the item drained at `e9b9826`, then `8ccf19c` 25, `54f26d3` 25, `96c5356` 25 `src/aramid/__init__.py`, `7513c67` 10 `tests/unit/test_pipeline.py`, with the real timestamps. Assert: the first two join the item; `54f26d3` queues `e9b9826..54f26d3` at score 40; after draining it, the run at `7513c67` totals 35 and is not queued; `queue_carried(why="request")` queues `54f26d3..7513c67`.

- [ ] **Step 2: Run.** Expected: pass (it exercises Tasks 1 to 4; a failure here is a defect in them).

- [ ] **Step 3: Write the docs.** `RELEASING.md` step before the tag: `aramid status` shows nothing carried and nothing queued; otherwise `aramid triage --queue-carried`, then let a drain finish it. Grep the process docs for sentences the new behaviour contradicts ("below threshold ... not queued", "min_score") and correct them.

- [ ] **Step 4: Full verification.** `pytest --co tests -q` (collection clean), then the full suite `-n 6` in the background with its own log and rc file under `.superpowers/sdd/`; then the WSL ratchet and `test_ci_parity` (a `src` change). Expected: suite green apart from the two known WSL-only failures.

- [ ] **Step 5: Commit** `docs: carried triage work, the flag and the release rule`.
