# The Session-Start Hook Reads the Event Log Once — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A session start in a repo with a large ledger pays for one read of the event log, not eight, and prints exactly what it printed before.

**Architecture:** `Ledger` gains a scoped block, `read_once()`. Inside it, `events()` on that ledger returns the events of the block's first read. The session-start hook builds its ledger lines inside that block. Nothing else changes: every other caller of `events()` reads the log each time, as today.

**Tech Stack:** Python standard library only; pytest.

**Spec:** `docs/superpowers/specs/2026-12-17-aramid-update-notice-design.md`, section 2 (decision 6), section 12 ("Before step 1") and section 18, item 5. This plan is built before the step 1 plan, which puts more work into the same hook.

## Measured before this plan was written

Installed aramid 0.21.9, this repo (15,860 events in its ledger), the store pointed at a fresh copy for every run so that nothing real was written and every run saw the same store.

**2026-12-17, the read patched to happen once, in the test process only** (`~/.claude/projects/F--Projects-aramid/update-spike-20261217/hook_reads_spike.py`), five runs of each arm, alternating:

| | As shipped | Log read once |
|---|---|---|
| Hook body, milliseconds | 1643 to 2269, median 1664 | 681 to 954, median 742 |
| Real reads of the log per run | 8 | 1 |
| `Ledger` instances the hook opens | 1 | 1 |
| What the hook printed | 875 characters | the same bytes in all ten runs |
| An event changed by a helper it was handed to | not measured | none (five of five) |

**2026-12-18, this plan's change itself, as throwaway code in a copy of the tree outside the repo.** Whole process (`python -P -m aramid agent-hook session-start`), seven runs of each arm, alternating:

| | Installed 0.21.9 | The copy with this change |
|---|---|---|
| Milliseconds | 2015 to 4310, median 2265 | 1037 to 1986, median 1068 |
| What the hook printed | 932 characters | the same bytes in all fourteen runs |

The hook's own budget is 2 seconds (`agent_hook.py:54`). In the same copy: every test in this plan was run and passes; each was seen to fail first, and each fails for the fault it is there for (ten deliberate faults in `read_once`, each caught by the test named for it); 757 existing ledger, hook and status tests and 133 handover tests pass unchanged.

Not measured: a repo with a small ledger (the saving shrinks with the log); Linux and macOS.

## Global Constraints

- Only `src/aramid/ledger.py` and `src/aramid/commands/agent_hook.py` change, plus tests and the changelog.
- `events()` outside a block behaves exactly as it does today. Nothing is cached outside a block: the log is not append-only (`Ledger.compact` deletes rows, `ledger.py:1077-1081`), and a cache without a scope would hand a long-lived ledger events that are no longer true. The graph lists 187 callers of `events`; none of them changes.
- `append` is the only place a row is inserted and `compact` the only place one is deleted; nothing outside `ledger.py` uses the connection (checked 2026-12-18).
- The hook's printed block is byte for byte what it was.
- No new dependency, no new command, no new config key.
- Every new statement is executed by `tests/unit` (CI's latent-mutant ratchet, `.github/workflows/aramid.yml:126-132`).
- Every test file has a basename no other file under `tests/` has.
- Run tests as `python -P -m pytest ...` from the repo root.
- Commit procedure, every task: `git add <files>`, then `aramid check --staged`, then `git commit -F <message file>` with one message file per commit. Never `--no-verify`. Never `pip install -e .`. The trailer names the model that ran.
- Cross-file questions go to `python -P -m graphite query "..."`, not to grep.

## Review Focus

What could go wrong that the goal sentence does not mention, most likely first. Each has a test in the task named.

1. **Something writes through the same ledger inside the block.** Expected: the next read sees it. A block must never hide this process's own writes (Task 1).
2. **Another process appends while the block is open** (a gate finishing in the same repo). Expected: not seen inside the block, which is one picture of the log for one hook run; seen as soon as the block ends, and by the next block (Task 1).
3. **A compaction inside a block.** `compact` reads the log twice, and the second read decides which queued items to keep. Expected: it never uses the block's held events, or it deletes an item another process queued after the block's read. Seen by running, 2026-12-18: with the held events the queue came back empty (Task 1).
4. **A helper changes the list it was handed** (sorts it, pops from it). Expected: the next caller is unaffected, because each call gets its own list (Task 1). The events in the lists are shared: Task 2 pins that the hook's helpers leave them as they were read.
5. **The body raises, or a block is opened inside a block.** Expected: the block ends and the next block reads again; the inner block changes nothing (Task 1).

---

### Task 1: `Ledger.read_once()`

**Files:**
- Modify: `src/aramid/ledger.py` (`__init__` at 620, `append` at 652-657, `events` at 659-662, `compact`: its `full_events = self.events()` at 1033 and the delete at 1077-1081)
- Test: `tests/unit/test_ledger_read_once.py`

**Interfaces:**
- Produces:
  - `Ledger._read_events(self) -> list[Event]`: today's body of `events()`, moved without change.
  - `Ledger.read_once(self)`: a context manager. While at least one block is open on this ledger, `events()` returns `list(held)`, where `held` is what `_read_events()` returned at the first `events()` call since the block opened or since the last write through this ledger. When the outermost block ends, `held` is dropped, also when the body raised. A block opened inside a block adds nothing.
  - `events()` outside any block: `self._read_events()`.
  - `append` drops `held` (the block stays open): the next `events()` reads again.
  - `compact` reads with `self._read_events()` where it reads `self.events()` today, never the held events, and drops `held` when it deleted anything.

- [ ] **Step 1: Write the failing tests.** The whole file:

```python
import pytest

from aramid import queue
from aramid.ledger import Ledger
from aramid.models import Event, EventType


def make(tmp_path):
    return Ledger(tmp_path / "ledger.db")


def ev(n):
    return Event(EventType.RUN_STARTED, f"run-{n}", f"2026-01-01T00:00:0{n}+00:00", payload={"n": n})


def ids(events):
    return [e.run_id for e in events]


@pytest.fixture
def reads(monkeypatch):
    """One entry for each time the log was really read."""
    count = []
    real = Ledger._read_events
    monkeypatch.setattr(Ledger, "_read_events", lambda self: count.append(1) or real(self))
    return count


def test_outside_a_block_every_call_reads_the_log(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    assert ids(led.events()) == ids(led.events()) == ["run-1"]
    assert len(reads) == 2


def test_inside_a_block_the_log_is_read_one_time(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        assert ids(led.events()) == ids(led.events()) == ["run-1"]
        led.open_findings()                # it reads through events() too
    assert len(reads) == 1


def test_each_call_gets_its_own_list(tmp_path):
    led = make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        led.events().clear()
        assert ids(led.events()) == ["run-1"]


def test_a_write_through_this_ledger_is_seen_by_the_next_read(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        assert ids(led.events()) == ["run-1"]
        led.append(ev(2))
        assert ids(led.events()) == ["run-1", "run-2"]
        assert ids(led.events()) == ["run-1", "run-2"]
    assert len(reads) == 2


def test_another_writer_is_not_seen_until_the_block_ends(tmp_path):
    led, other = make(tmp_path), make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        assert ids(led.events()) == ["run-1"]
        other.append(ev(2))
        assert ids(led.events()) == ["run-1"]
    assert ids(led.events()) == ["run-1", "run-2"]


def test_the_block_ends_when_the_body_raises(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    with pytest.raises(ZeroDivisionError):
        with led.read_once():
            led.events()
            1 / 0
    led.events()
    led.events()
    assert len(reads) == 3


def test_a_block_inside_a_block_changes_nothing(tmp_path, reads):
    led = make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        led.events()
        with led.read_once():
            led.events()
        led.events()                       # the inner block's end did not drop what the outer one holds
    assert len(reads) == 1


def test_a_later_block_reads_again(tmp_path):
    led, other = make(tmp_path), make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        assert ids(led.events()) == ["run-1"]
    other.append(ev(2))
    with led.read_once():
        assert ids(led.events()) == ["run-1", "run-2"]


def test_a_block_after_one_that_raised_reads_again(tmp_path):
    led, other = make(tmp_path), make(tmp_path)
    led.append(ev(1))
    with pytest.raises(ZeroDivisionError):
        with led.read_once():
            led.events()
            1 / 0
    other.append(ev(2))
    with led.read_once():
        assert ids(led.events()) == ["run-1", "run-2"]


def test_a_compaction_inside_a_block_is_seen(tmp_path):
    led = make(tmp_path)
    led.append(ev(1))                      # compact() keeps no run_started row
    with led.read_once():
        assert ids(led.events()) == ["run-1"]
        assert led.compact() == 1
        assert led.events() == []


def test_a_compaction_inside_a_block_keeps_what_another_writer_queued(tmp_path):
    led, other = make(tmp_path), make(tmp_path)
    led.append(ev(1))
    with led.read_once():
        led.events()                       # the hold is taken before the other writer queues
        item = queue.enqueue(other, "2026-07-13T11:00:00+00:00", "aaa", "bbb", 55, ["r1"])
        led.compact()
    assert item.id in queue.materialize_queue(other.events())
```

- [ ] **Step 2: Run them.** `python -P -m pytest tests/unit/test_ledger_read_once.py -q`. Expected: every test fails or errors, on `Ledger` having no `_read_events` or no `read_once` (seen 2026-12-18 on the first eight: 3 failed, 5 errors).

- [ ] **Step 3: Implement.** A counter of open blocks and the held list, both on the instance, set in `__init__`. `contextlib` is already imported in `ledger.py`.

- [ ] **Step 4: Run them and every ledger test.** `python -P -m pytest tests/unit -q -k ledger`. Expected: PASS, the eleven new tests included, with no change to an existing test. (`-k ledger` also selects tests elsewhere whose names hold the word; that is fine.)

- [ ] **Step 5: Commit.**

```
perf(ledger): read_once, a block in which the event log is read one time
```

---

### Task 2: The session-start hook uses it

**Files:**
- Modify: `src/aramid/commands/agent_hook.py` (`_posture_context`, lines 349-386; the module docstring, lines 54-59)
- Modify: `CHANGELOG.md` (under `[Unreleased]`, in the file's existing form)
- Test: `tests/unit/test_agent_hook_reads_once.py`

**Interfaces:**
- Consumes: `Ledger.read_once()` and `Ledger._read_events` (Task 1).
- Produces: `_posture_context` builds its lines inside `with ledger.read_once():`, from the first `open_findings()` to the `return`, inside the existing `try` whose `finally` closes the ledger. Its text is unchanged.

- [ ] **Step 1: Write the failing tests.** The whole file. `_repo` is a copy of `tests/unit/test_agent_hook_session_budget.py:39-50`; `reads` is a copy of the fixture in Task 1's test file (a fixture in one test file is not visible in another).

```python
import contextlib
import subprocess

import pytest

from aramid.commands import agent_hook as ah
from aramid.ledger import Ledger
from aramid.models import Event, EventType, Finding, Gate, Severity, Verdict


def _repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
              ["config", "user.name", "t"]):
        subprocess.run(["git", *a], cwd=r, check=True, capture_output=True)
    (r / "aramid.toml").write_text("schema_version = 1\n", encoding="utf-8")
    (r / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=r, check=True,
                   capture_output=True)
    return r


def _f(fid, file="a.py"):
    return Finding(fid, "ruff", "S102", "high", Severity.HIGH, Verdict.WARN,
                   file, 1, "m", "e", Gate.PRE_PUSH)


@pytest.fixture
def reads(monkeypatch):
    """One entry for each time the log was really read."""
    count = []
    real = Ledger._read_events
    monkeypatch.setattr(Ledger, "_read_events", lambda self: count.append(1) or real(self))
    return count


def seeded(tmp_path):
    """A repo whose ledger holds two runs (one finding found, then gone) and
    one event of each other kind the hook's helpers read a payload from."""
    r = _repo(tmp_path)
    led = Ledger(r / ".aramid" / "ledger.db")
    led.record_run("r1", "2026-01-01T00:00:01+00:00", "pre-push", {"ruff"}, {"app.py"}, [_f("id1", file="app.py")])
    led.record_run("r2", "2026-01-01T00:00:02+00:00", "pre-push", {"ruff"}, {"app.py"}, [])
    led.append(Event(EventType.CONSUMER_RUN_FINISHED, "c1", "2026-01-01T00:00:03+00:00",
                     payload={"consumer": "llm-review", "state": "ok", "note": "", "duration_s": 1.5}))
    led.append(Event(EventType.RESOLVER_YIELD, "y1", "2026-01-01T00:00:04+00:00",
                     payload={"resolver": "r", "tool": "ruff", "considered": 2, "resolved": 1}))
    led.close()
    return r


def as_shipped(monkeypatch):
    """The hook without the block: `read_once` does nothing."""
    monkeypatch.setattr(Ledger, "read_once", contextlib.nullcontext)


def test_a_session_start_reads_the_log_one_time(tmp_path, reads):
    r = seeded(tmp_path)
    reads.clear()                          # the seeding reads the log too
    ah._posture_context(r)
    assert len(reads) == 1


def test_without_the_block_it_reads_more_than_once(tmp_path, reads, monkeypatch):
    """The control: the count can be above one, so the test above can fail."""
    as_shipped(monkeypatch)
    r = seeded(tmp_path)
    reads.clear()
    ah._posture_context(r)
    assert len(reads) > 1


def test_the_block_prints_what_was_printed_without_it(tmp_path, monkeypatch):
    r = seeded(tmp_path)
    with_block = ah._posture_context(r)
    as_shipped(monkeypatch)
    assert ah._posture_context(r) == with_block
    assert "aramid: open findings: " in with_block


def test_no_helper_changes_an_event_it_was_handed(tmp_path, monkeypatch):
    r = seeded(tmp_path)
    handed = []
    real = Ledger._read_events
    with monkeypatch.context() as m:       # never monkeypatch.undo(): it would also undo the suite's isolation
        m.setattr(Ledger, "_read_events", lambda self: handed.append(real(self)) or handed[-1])
        ah._posture_context(r)
    led = Ledger(r / ".aramid" / "ledger.db")
    try:
        fresh = led.events()
    finally:
        led.close()
    flat = lambda es: [(e.type, e.run_id, e.at, e.finding_id, e.payload) for e in es]   # noqa: E731
    assert len(handed) == 1 and flat(handed[0]) == flat(fresh)
```

- [ ] **Step 2: Run them.** `python -P -m pytest tests/unit/test_agent_hook_reads_once.py -q`. Expected (seen 2026-12-18): 2 failed, 2 passed. `test_a_session_start_reads_the_log_one_time` fails on a count of 8, and `test_no_helper_changes_an_event_it_was_handed` fails because `handed` holds 8 reads. The other two pass already; they are there to stay true. The count is 8 whatever the ledger holds: each of the eight reads is made without condition.

- [ ] **Step 3: Wrap the body of `_posture_context` in the block.** A block that ends before the last helper leaves the first test failing (seen: with the block closed before the skip streaks, the same two tests fail).
Then replace the module docstring's budget paragraph (lines 54 to 59) with these six lines, so that every later line of the file keeps its number:

```
Budget: < 2 s. Reads only the local ledger, the config and, for
session-start, the handover file (`.aramid/handover.json`, verified with
the machine key `~/.aramid/handover.key`; capped at 1 MiB) -- no scans, no
network. Git: one `rev-parse` to find the repo, and more only when an open
drain finding names a commit or a handover is pending. Heavy imports stay
inside functions so the non-matching paths stay cheap.
```

  The old text said "no subprocesses beyond a single `git rev-parse`". That holds only when no open drain finding names a commit (`status.py:123-131`) and no handover is pending (`handover.py:168, 187`); this repo's hook started three git processes on 2026-12-17.

- [ ] **Step 4: Run them and everything that drives the hook or the ledger.** `python -P -m pytest tests/unit tests/integration -q -k "agent_hook or ledger or status or handover"`. Expected: PASS with no change to an existing test. It takes about a quarter of an hour (a like set took 12 min 36 s for 757 tests on 2026-12-18).

- [ ] **Step 5: See it on this repo's real ledger.** With `ARAMID_FLEET_DIR` pointing at a fresh copy of the store for each run (a session start records which notices it showed, and that must not land in the real store), run `python -P -m aramid agent-hook session-start` in this repo seven times with the installed tool and seven times with `PYTHONPATH=src`, alternating, saving every output. First confirm what each arm imports: `python -P -c "import aramid.ledger as l; print(l.__file__, hasattr(l.Ledger, 'read_once'))"` prints `False` for the installed tool and, with `PYTHONPATH=src`, a path under `src` and `True`.
Expected: the median with `PYTHONPATH=src` is at least 500 ms lower (measured above: 1197 ms lower), and all fourteen outputs are the same bytes.
A failing result: a median less than 500 ms lower (the block is not around every helper), an output that differs, or an arm that imported the other arm's code.

- [ ] **Step 6: Changelog, then the ratchet.** The entry, under Fixed: the session-start hook read the ledger's whole event log once for each line it builds (eight times); it now reads it once, which in a repo with 15,860 events takes about a second off every session start. Then the ratchet as CI runs it (`.github/workflows/aramid.yml:128, 132`), in the Linux environment that mirrors CI (WSL, the environment under `~/.cache/aramid-wsl`) if it is there, else here: `python -m pytest -q tests/unit -p no:cacheprovider --cov=aramid --cov-report=json:<scratch>/cov-unit.json`, then `python -P scripts/latent_mutants.py check <scratch>/cov-unit.json --baseline tests/latent_mutants_baseline.json --verbose`. Expected: exit 0 and no line naming `ledger.py` or `agent_hook.py`.

- [ ] **Step 7: Commit.**

```
perf(hook): the session-start hook reads the event log once
```

## Not in this plan

- `aramid status` builds its report from the same helpers and very likely repeats the same reads; it has no time budget and was not measured. Giving it the block is one line, and a separate decision.
- The step 1 plan adds to what the hook reads and starts; it corrects the same docstring paragraph again for what it adds (its Task 5).
