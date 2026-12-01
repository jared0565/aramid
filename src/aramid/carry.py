"""carry -- the under-threshold triage rows a later item must still cover.

Triage scores each commit by itself and forgets a score under
`[triage].min_score`, so a run of ordinary fixes never reached a drain
however long it got (2026-11-30: three source fixes shipped in 0.21.2 at 25
each, none queued). The rows are still in the ledger. This module reads them
back as a RUN: the commit in hand, then the row whose head is its base, and
so on, until a row that was queued, a parent with no row, or a row older
than the window.

Pure: events in, a run out. No git and no ledger writes -- it runs inside
the post-commit hook. Rows are looked up by commit id, newest row per head;
position in the ledger means nothing (other branches interleave, and one
commit can be triaged twice). Nothing here raises on a row it cannot read:
such a row ends the run or is left out.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable

from aramid import gitutil
from aramid.models import EventType

PROSE_SUFFIXES = (".md", ".rst", ".txt")


@dataclass(frozen=True)
class Row:
    base: str | None
    head: str
    score: int
    at: str
    paths: tuple[str, ...]
    queued: bool


def holds_code(paths: Iterable[str]) -> bool:
    """Any path that is neither a test nor prose. Deliberately thin: a
    version bump or a template counts as code, which costs an occasional
    extra item and never hides one."""
    return any(not gitutil.is_test_file(p) and not str(p).lower().endswith(PROSE_SUFFIXES)
               for p in paths)


@dataclass(frozen=True)
class Run:
    rows: tuple[Row, ...]            # newest first, never empty

    @property
    def base(self) -> str | None:
        return self.rows[-1].base

    @property
    def head(self) -> str:
        return self.rows[0].head

    @property
    def scores(self) -> tuple[int, ...]:
        """Oldest first, the order the commits were made in."""
        return tuple(r.score for r in reversed(self.rows))

    @property
    def total(self) -> int:
        return min(sum(self.scores), 100)

    @property
    def top(self) -> int:
        return max(self.scores)

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(sorted({p for r in self.rows for p in r.paths}))

    @property
    def holds_code(self) -> bool:
        return holds_code(self.paths)

    @property
    def oldest_at(self) -> str:
        return self.rows[-1].at


def _row_of(event) -> Row | None:
    payload = event.payload if isinstance(event.payload, dict) else {}
    head = payload.get("head")
    if not head or not isinstance(head, str):
        return None
    try:
        score = int(payload.get("score", 0))
    except (TypeError, ValueError):
        score = 0
    paths = payload.get("paths")
    paths = tuple(str(p) for p in paths) if isinstance(paths, (list, tuple)) else ()
    base = payload.get("base")
    return Row(base=base if isinstance(base, str) and base else None, head=head,
               score=score, at=str(event.at), paths=paths,
               queued=bool(payload.get("queued")))


def _parse(at: str) -> datetime | None:
    try:
        return datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return None


def _within(at: str, now: datetime, window: timedelta) -> bool:
    then = _parse(at)
    if then is None:
        return False
    try:
        return now - then <= window
    except TypeError:               # one aware, one naive: unreadable
        return False


def carried_run(events, *, head: str, now_iso: str, window_days: int,
                pending: Row | None = None) -> Run | None:
    """The run ending at `head`, or None when nothing is carried there.

    `pending` is the commit being triaged, whose row is not written yet;
    without it the run starts at the newest row for `head`. None when
    there is no start row, when the newest RECORDED row for the start's
    head is queued (the commit is already covered), or when the window is
    not positive."""
    now = _parse(now_iso)
    if now is None or window_days <= 0:
        return None
    window = timedelta(days=window_days)
    by_head: dict[str, Row] = {}
    for event in events:
        if event.type is EventType.TRIAGE_RECORDED:
            row = _row_of(event)
            if row is not None:
                by_head[row.head] = row         # later rows win: newest per head
    recorded = by_head.get(head)
    if recorded is not None and recorded.queued:
        return None
    start = pending if pending is not None else recorded
    if start is None or not _within(start.at, now, window):
        return None
    rows, seen, cur = [start], {start.head}, start
    while cur.base is not None:
        parent = by_head.get(cur.base)
        if parent is None or parent.queued or parent.head in seen \
           or not _within(parent.at, now, window):
            break
        rows.append(parent)
        seen.add(parent.head)
        cur = parent
    return Run(rows=tuple(rows))


def age_hours(run: Run, now_iso: str) -> int:
    """Whole hours since the run's oldest row was written; 0 when either
    time cannot be read."""
    now, then = _parse(now_iso), _parse(run.oldest_at)
    if now is None or then is None:
        return 0
    try:
        return max(int((now - then).total_seconds() // 3600), 0)
    except TypeError:
        return 0


def reason(run: Run, *, why: str, max_age_hours: int = 0, now_iso: str = "") -> str:
    """The one reason an item covering `run` carries. `why`: "sum" (the
    scores reached the threshold), "age" (the drain's limit), "request"
    (`aramid triage --queue-carried`), "joined" (an item was already
    queued), "own" (the commit after the run queued on its own score)."""
    lead = f"carried: {len(run.rows)} commit(s) under the threshold"
    since = f" since {run.base[:12]}" if run.base else ""
    if why == "sum":
        return f"{lead}{since} (scores {' + '.join(str(s) for s in run.scores)})"
    if why == "age":
        return f"{lead}, oldest {age_hours(run, now_iso)} h (limit {max_age_hours} h)"
    if why == "request":
        return f"{lead}, queued on request"
    if why == "joined":
        return f"{lead}, joined the queued item"
    return f"{lead}{since}, queued with this commit"
