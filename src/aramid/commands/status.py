"""status -- read-only ledger/config report: last run, open counts,
NEW-since-baseline, aging (>30d), per-tool skip streaks, unrotated
historical secrets, and -- while unarmed -- the WARN-only bake's day count
plus per-rule semgrep hit counts (design doc section 8: this is the bake's
whole functional purpose -- letting the operator spot and demote noisy
rules in `aramid.toml` before `aramid arm`). Pure reporting: never mutates
the ledger, never runs a gate.
"""
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

from aramid import config as config_mod
from aramid import carry, cpu_cap, gitutil, triage
from aramid import health
from aramid import review
from aramid import toolpath
from aramid import toolset
from aramid.ledger import Ledger
from aramid.models import EventType

_AGING_DAYS = 30


def _parse_at(at: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(at)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _last_run_line(ledger: Ledger) -> str:
    events = ledger.events()
    runs = [e for e in events if e.type is EventType.RUN_FINISHED]
    if not runs:
        return "last run: none"
    last = runs[-1]
    # Name the gate: the newest run is whatever ran last, and after `aramid
    # init` that is the full-history scan, not a gate -- read without the
    # label, its line looked like a gate's (interop round 172 s3). The gate
    # sits on the run's RUN_STARTED payload; a ledger without it keeps the
    # old shape rather than inventing one.
    gate = next((e.payload.get("gate") for e in events
                 if e.type is EventType.RUN_STARTED and e.run_id == last.run_id), None)
    label = f"{gate} run {last.run_id}" if gate else f"run {last.run_id}"
    line = f"last run: {last.at} ({label}, {last.payload.get('blocking', 0)} blocking"
    # `finished_at` is newer than `at`; a ledger written before it has none,
    # and that reads as unknown rather than as zero seconds.
    finished = last.payload.get("finished_at")
    if finished:
        try:
            took = (datetime.fromisoformat(finished) - datetime.fromisoformat(last.at)).total_seconds()
            line += f", took {took:.0f}s"
        except (TypeError, ValueError):
            pass
    stalled = last.payload.get("stalled")
    if stalled:
        line += ", stalled: " + ", ".join(stalled)
    return line + ")"


def _open_counts_line(state: dict) -> str:
    counts = Counter(rec.get("status") for rec in state.values())
    return (f"open findings: {counts.get('open', 0)} "
            f"(historical: {counts.get('historical', 0)}, "
            f"not-a-secret: {counts.get('not_a_secret', 0)}, "
            f"overridden: {counts.get('overridden', 0)}, "
            f"unreachable: {counts.get('unreachable', 0)}, "
            f"fixed: {counts.get('fixed', 0)}, "
            f"superseded: {counts.get('superseded', 0)}, "
            f"out-of-scope: {counts.get('out_of_scope', 0)}, "
            f"pending-retest: {counts.get('pending_retest', 0)}, "
            f"rotated: {counts.get('rotated', 0)})")


def _new_since_baseline_line(ledger: Ledger, state: dict) -> str:
    baseline = ledger.baseline_ids()
    new_ids = [fid for fid, rec in state.items()
               if rec.get("status") == "open" and fid not in baseline]
    return f"NEW since baseline: {len(new_ids)}"


_MESSAGE_CHARS = 100
# How many `aramid status` names; the session-start block names fewer
# (`agent_hook`), inside its 9,500-character budget.
_STATUS_UNMERGED = 10
SESSION_UNMERGED = 3


_NO_MESSAGES_NOTE = ("  (their messages are model-written and not shown here: aramid ledger"
                     " filter --status open)")


def _unmerged_drain_lines(root: Path, ledger: Ledger, state: dict, limit: int, *,
                          messages: bool = True) -> list[str]:
    """The open findings a DRAIN found on a commit the remote default branch
    does not have yet, newest detection first, at most `limit` of them and a
    count of the rest (interop round 336; operator 2026-11-24). graphite
    merged a defect a drain's llm-review had recorded 2 h 45 m before: the
    finding was one more count here, and nothing put it in front of the
    merge. A finding's commit is the `head` its newest drain detection
    carries -- the one that opened it, or reopened it: `record_run` writes
    no detection for a finding re-reported while open. Positive evidence
    only: no remote default branch, or a commit git does not know (another
    clone's, gc'd), names nothing.

    `messages=False` (the session-start block): no message text, one note
    saying where to read it. The message is model-written, from code that
    may not be trusted, and that block reaches the agent under the prefix
    aramid's own instructions use (finding 2a595860, operator 2026-11-24)."""
    events = ledger.events()
    drain_runs = {e.run_id for e in events
                  if e.type is EventType.RUN_STARTED and e.payload.get("gate") == "drain"}
    newest: dict[str, tuple[str, str]] = {}
    for e in events:
        if (e.type is EventType.FINDING_DETECTED and e.run_id in drain_runs
                and e.payload.get("head")):
            newest[e.finding_id] = (e.at, e.payload["head"])
    found = [(at, fid, head) for fid, (at, head) in newest.items()
             if state.get(fid, {}).get("status") == "open"]
    # The ledger first: with no open drain finding (the usual case) the
    # session-start hook spawns no git at all.
    if not found:
        return []
    line = gitutil.remote_default_branch(root)
    if line is None:
        return []
    branch, tip = line
    unmerged = gitutil.unreached_by(root, {head for _at, _fid, head in found}, tip)
    rows = [(at, fid) for at, fid, head in found if head in unmerged]
    if not rows:
        return []
    # The message is model-written and the path comes from the repo, and
    # both reach a terminal and the agent's session-start context: escaped
    # as the handover lines are, then cut, so the cut counts what prints.
    from aramid.handover import printable
    rows.sort(reverse=True)
    out = [f"drain findings open on commits {branch} does not have: {len(rows)}"]
    for _at, fid in rows[:limit]:
        rec = state[fid]
        where = (f"  {fid[:12]} {printable(str(rec.get('tool')))} "
                 f"{printable(str(rec.get('file')))}:{rec.get('line')}")
        if not messages:
            out.append(where)
            continue
        msg = printable((str(rec.get("message") or "").splitlines() or [""])[0])
        if len(msg) > _MESSAGE_CHARS:
            msg = msg[:_MESSAGE_CHARS - 3] + "..."
        out.append(f"{where} -- {msg}")
    if len(rows) > limit:
        out.append(f"  ... {len(rows) - limit} more: aramid ledger filter --status open")
    if not messages:
        out.append(_NO_MESSAGES_NOTE)
    return out


def _detected_at(ledger: Ledger) -> dict[str, str]:
    """Earliest `finding_detected` timestamp per finding id. Ledger's public
    `open_findings()` materialization deliberately doesn't carry this (see
    aramid.reporter's own note on why the console report keeps aging as a
    plain open-count) -- status derives it directly from the raw event
    stream since it, unlike reporter, is allowed to read the wall clock."""
    detected: dict[str, str] = {}
    for e in ledger.events():
        if e.type is EventType.FINDING_DETECTED and e.finding_id and e.finding_id not in detected:
            detected[e.finding_id] = e.at
    return detected


def _suppressed_ids(root: Path) -> set[str]:
    """The ids `.aramid-suppressions.toml` adjudicates -- the file `ledger
    filter` tags rows from. Unreadable or missing reads empty, so the aging
    count stays conservative rather than the command failing."""
    try:
        return {rec.id for rec in config_mod.load_suppressions(root)[0]}
    except Exception:
        return set()


def _aging_line(ledger: Ledger, state: dict, suppressed: set[str] = frozenset()) -> str:
    """Open findings past the window, less the ones a suppression entry
    adjudicates: a reviewed reason is a decision, not a wait, and counting
    them left this repo reading `aging: 3` for a month with nothing to do.
    They are set aside and counted in a tail, never hidden."""
    detected = _detected_at(ledger)
    now = datetime.now(timezone.utc)
    aged = 0
    set_aside = 0
    for fid, rec in state.items():
        if rec.get("status") != "open":
            continue
        parsed = _parse_at(detected[fid]) if fid in detected else None
        if parsed is not None and (now - parsed).days > _AGING_DAYS:
            if fid in suppressed:
                set_aside += 1
            else:
                aged += 1
    line = f"aging: {aged} finding(s) open > {_AGING_DAYS}d"
    if set_aside:
        line += f", {set_aside} suppressed"
    return line


def _inline_markers_line(state: dict, suppressed: set[str]) -> str | None:
    """FN-38: how many BLOCK-tier hits the repo's own markers hide, by label,
    with the ones a reasoned suppression entry accepts counted apart -- the
    same set-aside rule as the aging line. None when there are none, so a
    repo with no markers gets no line."""
    from aramid.runners import inline
    open_by_label: dict[str, int] = {}
    accepted = 0
    for fid, rec in state.items():
        if (rec.get("status") != "open" or rec.get("rule") != inline.RULE
                or rec.get("tool") not in inline.TOOLS):
            continue
        if fid in suppressed:
            accepted += 1
        else:
            open_by_label[rec["tool"]] = open_by_label.get(rec["tool"], 0) + 1
    if not open_by_label and not accepted:
        return None
    per_label = ", ".join(f"{label} {n}" for label, n in sorted(open_by_label.items()))
    line = (f"inline markers: {sum(open_by_label.values())} open finding(s) where a "
            f"tool's own marker hides a BLOCK rule")
    if per_label:
        line += f" ({per_label})"
    if accepted:
        line += f", {accepted} accepted in .aramid-suppressions.toml"
    return line


def _skip_streak_lines(ledger: Ledger) -> list[str]:
    """Rendered from `health.snapshot`; the streak rule and its history live
    in aramid.health.skip_streaks."""
    return health.skip_streak_lines(health.snapshot(None, ledger))


def _unrotated_historical_lines(state: dict) -> list[str]:
    lines = []
    for fid, rec in state.items():
        if rec.get("historical") and rec.get("status") == "historical":
            lines.append(
                f"  {fid} {rec.get('tool')}:{rec.get('rule')} {rec.get('file')} -- "
                f"real leak? rotate the credential, then "
                f"`aramid ledger mark-rotated {fid} --reason ...`. "
                f"false positive? `aramid ledger mark-not-a-secret {fid} --reason ...`")
    return lines


def _unreachable_candidate_lines(root: Path, cfg, state: dict) -> list[str]:
    """Auto-DETECTED ghost candidates (T-8 section 9 item 2 -- the user's
    chosen auto-detect + manual-retire design): an open finding whose tool
    is in the retireable universe but not currently selected. Mirrors
    _unrotated_historical_lines's shape: one line per candidate, naming the
    exact command. Without this the operator must already suspect a finding
    is a ghost, reproducing the exact discoverability defect T-9 fixed."""
    selected = toolset.selected_tool_names(root, cfg)
    candidates = toolset.ghost_candidates(state, selected)
    return [
        f"  {fid} {rec.get('tool')}:{rec.get('rule')} {rec.get('file')} -- "
        f"tool no longer runs in this repo? "
        f"`aramid ledger mark-unreachable {fid} --reason ...`"
        for fid, rec in candidates.items()
    ]


def _out_of_scope_candidate_lines(root: Path, cfg, state: dict) -> list[str]:
    """The other stranded shape: an open finding whose tool is still selected
    (so it is not a ghost) but whose path that tool's runner will never
    examine again (so no run can resolve it). Interop round 144: two
    `mypy:syntax` rows on `ci.yml`/`README.md` after the runner was scoped
    to .py/.pyi. One line per candidate, naming the exact command."""
    selected = toolset.selected_tool_names(root, cfg)
    candidates = toolset.out_of_scope_candidates(state, selected, root=root)
    return [
        f"  {fid} {rec.get('tool')}:{rec.get('rule')} {rec.get('file')} -- "
        f"{rec.get('tool')} no longer examines this path? "
        f"`aramid ledger resolve {fid} --out-of-scope --reason ...`"
        for fid, rec in candidates.items()
    ]


def _bake_lines(cfg: config_mod.Config, state: dict) -> list[str]:
    if cfg.semgrep_block_armed:
        return []

    lines = []
    if cfg.bake_started:
        try:
            started = date.fromisoformat(cfg.bake_started)
            lines.append(f"bake in progress, day {(date.today() - started).days + 1}")
        except ValueError:
            lines.append("bake in progress, day ? (unparseable bake_started in aramid.toml)")
    else:
        lines.append("bake in progress, day ? (bake_started not set in aramid.toml)")

    hits: Counter = Counter()
    for rec in state.values():
        if rec.get("tool") == "semgrep":
            hits[rec.get("rule", "")] += 1
    if hits:
        lines.append("semgrep per-rule hit counts (demote noisy rules before `aramid arm`):")
        for rule, count in sorted(hits.items(), key=lambda kv: (-kv[1], kv[0])):
            lines.append(f"  {rule}: {count}")
    return lines


def _autolearn_line(cfg: config_mod.Config) -> str:
    """One line (autolearn spec section 12): off | armed | shadow with the
    shadow/audit record. Never raises -- status stays read-only-safe."""
    al = cfg.llm.get("autolearn", {})
    if not isinstance(al, dict) or not al.get("enabled", True):
        return "autolearn: off"
    if al.get("armed", False):
        return "autolearn: armed"
    try:
        from aramid import autolearn as al_mod
        st = al_mod.load_state()
        sh, au = st.get("shadow", {}), st.get("audits", {})
        return (f"autolearn: shadow (would-uplift {sh.get('would_uplift', 0)}"
                f"/{sh.get('decisions', 0)}, audits {au.get('performed', 0)}, "
                f"misses {au.get('missed_criticals', 0)})")
    except Exception:
        return "autolearn: shadow (state unreadable)"


def _agent_surfaces_line(root: Path, cfg: config_mod.Config) -> str:
    from aramid import agent_files, agent_mcp, agent_settings
    states = agent_files.agent_block_states(root)
    ok = sum(1 for _, s in states if s == "ok")
    posture = "armed" if cfg.agent_block_armed else "baking"
    # Round 339: a planted program the hooks' and the MCP entry's bare
    # `python` would start instead, named only when there is one.
    shadows = toolpath.cwd_shadows(root, "python")
    shadowed = f", launch shadowed by {', '.join(shadows)}" if shadows else ""
    return (f"agent surfaces: blocks {ok}/{len(states)}, "
            f"hooks {agent_settings.settings_state(root)}, "
            f"mcp {agent_mcp.mcp_state(root)}{shadowed} | {posture}")


def _llm_lines(cfg: config_mod.Config, state: dict) -> list[str]:
    """LLM review status: open count, confirmed critical count, armed state,
    and monthly OpenRouter spend (spec section 7, Phase 2b)."""
    recs = [r for r in state.values()
            if r.get("source") == "llm" and r.get("status") == "open"]
    confirmed = sum(1 for r in recs if review.is_confirmed_critical_llm(r))
    armed = bool(cfg.llm.get("llm_block_armed", False))
    lines = [f"llm: {len(recs)} open ({confirmed} confirmed critical) | "
             f"{'armed' if armed else 'baking'}"]
    try:
        from aramid.providers import spend as spend_mod
        cap = float(cfg.llm.get("openrouter_monthly_cap_usd", 5.0))
        month = spend_mod.month_spend_usd("openrouter",
                                          datetime.now(timezone.utc).isoformat())
        if month is None:
            lines.append("llm spend (openrouter, this month): "
                         "unreadable -- openrouter disabled")
        else:
            lines.append(f"llm spend (openrouter, this month): "
                         f"${month:.2f} / ${cap:.2f}")
    except Exception:
        lines.append("llm spend (openrouter, this month): unknown")
    ladder = cfg.llm.get("ladder", [])
    arms = [a for a in ladder if isinstance(a, dict)]
    if arms:
        tiers = " -> ".join(f"{a.get('tier')}:{a.get('provider')}" for a in arms)
        lines.append(f"llm ladder: {tiers}")
    lines.append(_autolearn_line(cfg))
    return lines


# --- Phase 2a: queue / drain / registry / schedule (spec section 2) ---

def _carrying_segment(root, cfg, ledger: Ledger, *, now_iso: str | None = None) -> str | None:
    """What triage is carrying at HEAD toward `[triage].min_score`: commits
    scored under it that nothing has queued yet (`aramid.carry`). None when
    nothing holding code is carried -- and when it cannot be read: this is
    one segment of one line, and `status` must still print the rest."""
    try:
        head = gitutil.rev_sha(root, "HEAD")
        if head is None:
            return None
        now_iso = now_iso or datetime.now(timezone.utc).isoformat()
        run = triage.current_run(cfg, ledger, head, now_iso)
        if run is None or not run.holds_code:
            return None
        return (f"carrying {len(run.rows)} commit(s), score {run.total} of "
                f"{int(cfg.triage.get('min_score', 40))}, "
                f"oldest {carry.age_hours(run, now_iso)}h")
    except Exception:
        return None


def _queue_lines(ledger: Ledger, carrying: str | None = None) -> list[str]:
    from aramid import queue as queue_mod

    items = queue_mod.materialize_queue(ledger.events())
    queued = [i for i in items.values() if i.state == queue_mod.QUEUED]
    drained_n = sum(1 for i in items.values() if i.state == queue_mod.DRAINED)
    expired_n = sum(1 for i in items.values() if i.state == queue_mod.EXPIRED)
    carried = f"{carrying} | " if carrying else ""

    if not queued:
        if drained_n or expired_n or carrying:
            return [f"queue: empty | {carried}{drained_n} drained | {expired_n} expired"]
        return ["queue: empty"]

    q = queued[0]
    age_h = int((datetime.now(timezone.utc)
                 - datetime.fromisoformat(q.created_at)).total_seconds() // 3600)
    # Why the last drain did not open it, when it did not (round 177): a
    # starved repo's `status` used to read like one nothing had looked at.
    deferral = (f", deferred {q.deferred}x: {q.deferred_reason}"
                if q.deferred else "")
    lines = [f"queue: {len(queued)} queued (score {q.score}, {age_h}h old{deferral}) | "
             f"{carried}{drained_n} drained | {expired_n} expired"]
    lines.extend(f"  {reason}" for reason in q.reasons)
    return lines


def _unfittable_retest_lines(root: Path, cfg, ledger: Ledger) -> list[str]:
    """Mutation survivors no drain item can re-test: more occurrences at HEAD
    than min(max_mutants, confirm_cap). The gate keeps them open rather than
    parking them in `pending_retest` (`mutation_gate.reopen_unretestable`),
    so without this line they would sit open with no way out named. There
    are two. The re-test names every knob it takes: each occurrence is one
    stage-1 run AND one full-suite confirm, and the wall clock starts before
    the baseline, which is one more full-suite run. The override, with the
    full id so it pastes, is for an operator who has verified every kill by
    hand -- the one judgement the drain cannot make for them."""
    from aramid.consumers import mutation as mutation_consumer

    stuck = mutation_consumer.unretestable_survivors(ledger, root, cfg)
    if not stuck:
        return []
    budget = mutation_consumer.empty_queue_retest_budget(cfg)
    room = mutation_consumer.empty_queue_retest_room(cfg)
    lines = [f"  mutation re-test impossible: {len(stuck)} survivor(s) have more "
             f"occurrences than one drain item can test (min(max_mutants "
             f"{budget['mutants']}, confirm_cap {budget['confirms']}) = {room}):"]
    for fid, rel, need, status in stuck:
        lines.append(f"    {fid[:8]} {rel} ({status}): {need} occurrences -- a re-test "
                     f"needs [mutation].max_mutants and confirm_cap both >= {need} and "
                     f"wall_budget_s for {need + 1} full-suite runs (the baseline and "
                     f"one confirm per occurrence)")
        lines.append("      or, once every occurrence's kill is verified by hand: "
                     f'aramid override {fid} --reason "..."')
    return lines


def _last_drain_line(ledger: Ledger) -> str:
    """The newest of a consumer's run and the drain's own visit row: an
    idle drain writes only the visit, so the line moves every drain and a
    dead scheduler reads as old, not as idle."""
    last = None
    for e in ledger.events():
        if e.type in (EventType.CONSUMER_RUN_FINISHED, EventType.DRAIN_VISITED):
            last = e
    if last is None:
        return "last drain: never"
    if last.type is EventType.DRAIN_VISITED:
        queued = last.payload.get("queued")
        what = (f"item {queued[:8]} queued, not yet consumed" if queued
                else "idle: nothing to drain")
        return f"last drain: {last.at} ({what})"
    return (f"last drain: {last.at} "
            f"({last.payload.get('consumer')}, "
            f"{last.payload.get('finding_count', 0)} finding(s))")


def _registry_line(root: Path) -> str:
    from aramid import registry as registry_mod
    from aramid.fingerprint import normalize_path

    try:
        this_repo = normalize_path(str(root.resolve()))
        registered = any(normalize_path(e["path"]) == this_repo
                          for e in registry_mod.load_registry())
    except Exception:
        registered = False
    return ("registry: registered" if registered
            else "registry: NOT registered (aramid init to register)")


def _scheduled_drain_line() -> str:
    """Probe whichever scheduler backend this platform actually uses.

    This queried schtasks unconditionally. Once the drain became installable
    via cron on Linux/macOS that turned into a lie by omission: schtasks does
    not exist there, the spawn raises, the except arm swallows it, and a user
    who had just installed the cron entry successfully was told "unknown".
    """
    try:
        import subprocess
        import sys

        from aramid.commands import schedule as schedule_mod

        note = None
        disabled_hint = None
        if sys.platform == "win32":
            # S603 justification: argv comes from schedule._query_xml_argv(),
            # a fixed literal list -- no external input reaches it.
            cp = subprocess.run(  # noqa: S603
                toolpath.launchable(schedule_mod._query_xml_argv()),
                capture_output=True, text=True, errors="replace")
            installed = cp.returncode == 0
            if installed:
                task_xml = getattr(cp, "stdout", "") or ""
                # FN-14: a task installed before the time-limit fix is killed
                # at the hour until re-installed; say so where it is seen.
                # 2026-12-01: so is one installed before the priority was
                # set, which runs every consumer's tests below normal.
                note = "; ".join(n for n in (schedule_mod.stale_limit_note(task_xml),
                                             schedule_mod.stale_priority_note(task_xml))
                                 if n) or None
                # 2026-11-20: a disabled task read `installed` for 12 hours
                # while three drains did not run. A query that succeeds
                # says the task exists, not that it will fire.
                if schedule_mod.task_disabled(task_xml):
                    disabled_hint = schedule_mod.ENABLE_HINT
        else:
            state = schedule_mod.cron_state(schedule_mod._read_crontab())
            installed = state is not None
            if state == "disabled":
                disabled_hint = schedule_mod.CRON_ENABLE_HINT
        if not installed:
            return "scheduled drain: not installed"
        tail = f" -- {note}" if note else ""
        if disabled_hint:
            return ("scheduled drain: installed but DISABLED -- no drain runs until it "
                    f"is re-enabled; {disabled_hint}{tail}")
        return "scheduled drain: installed" + tail
    except Exception:
        return "scheduled drain: unknown"


def _consumer_health_lines(ledger: Ledger) -> list[str]:
    return health.degraded_consumer_lines(health.snapshot(None, ledger))


def _stood_down_lines(ledger: Ledger) -> list[str]:
    return health.stood_down_lines(health.snapshot(None, ledger))


def _no_work_lines(ledger: Ledger) -> list[str]:
    return health.no_work_lines(health.snapshot(None, ledger))


def _resolver_defect_lines(ledger: Ledger) -> list[str]:
    return health.resolver_defect_lines(health.snapshot(None, ledger))


def _handover_line(root: Path, now) -> str | None:
    """A pending handover, right after the header. Fixed text by kind, never
    anything from the file; never raises (status must not crash on it)."""
    from aramid import handover
    try:
        p = handover.read(root)
    except handover.Unreadable as exc:
        what = handover.describe(exc)
        if exc.pending is not None:
            return (f"  handover: present but NOT VERIFIED ({what})"
                    " -- do not act on it without the operator; the operator can"
                    " inspect it with 'aramid handover show'")
        return (f"  handover: present but unreadable ({what}) -- 'aramid handover show'"
                " says why; " + handover.remedy(exc.kind))
    except Exception as exc:  # noqa: BLE001
        return f"  handover: check failed ({type(exc).__name__})"
    if p is None:
        return None
    return (f"  handover: PENDING, written {handover.age(p.written_at, now)} ago"
            " -- 'aramid handover show'")


def _engine_error(exc: Exception, handover_line: str | None) -> int:
    """The error path still carries a pending handover (Ruling R2 for the
    non-Claude path: `aramid_status` is how every MCP agent finds one, and a
    locked or corrupt ledger after a crash is exactly when it matters)."""
    if handover_line:
        print("aramid status:\n" + handover_line)
    print(f"aramid: status: engine error: {exc}", file=sys.stderr)
    return 3


def cmd_status(root) -> int:
    root = Path(root)
    # computed BEFORE anything that can fail (config, ledger, open_findings)
    handover_line = _handover_line(root, datetime.now(timezone.utc))
    try:
        cfg = config_mod.load_config(root)
        ledger = Ledger(root / ".aramid" / "ledger.db")
    except Exception as exc:
        return _engine_error(exc, handover_line)

    try:
        state = ledger.open_findings()
        suppressed = _suppressed_ids(root)
        inline_line = _inline_markers_line(state, suppressed)

        lines = [
            "aramid status:",
            *([handover_line] if handover_line else []),
            f"  {_last_run_line(ledger)}",
            f"  {_open_counts_line(state)}",
            f"  {_new_since_baseline_line(ledger, state)}",
            *(f"  {ln}" for ln in _unmerged_drain_lines(root, ledger, state, _STATUS_UNMERGED)),
            f"  {_aging_line(ledger, state, suppressed)}",
            *([f"  {inline_line}"] if inline_line else []),
        ]

        h = health.snapshot(cfg, ledger)
        lines.extend(health.resolver_defect_lines(h))
        lines.extend(health.degraded_consumer_lines(h))
        lines.extend(health.stood_down_lines(h))
        lines.extend(health.no_work_lines(h))

        streaks = health.skip_streak_lines(h)
        if streaks:
            lines.append("  per-tool skip streaks:")
            lines.extend(streaks)

        historical = _unrotated_historical_lines(state)
        if historical:
            lines.append("  unrotated historical secrets:")
            lines.extend(historical)

        unreachable_candidates = _unreachable_candidate_lines(root, cfg, state)
        if unreachable_candidates:
            lines.append("  unreachable candidates:")
            lines.extend(unreachable_candidates)
        out_of_scope_candidates = _out_of_scope_candidate_lines(root, cfg, state)
        if out_of_scope_candidates:
            lines.append("  out-of-scope candidates:")
            lines.extend(out_of_scope_candidates)

        lines.extend(_bake_lines(cfg, state))
        lines.append(_agent_surfaces_line(root, cfg))

        # --- Phase 2b: LLM review status (spec section 7) ---
        lines.extend(_llm_lines(cfg, state))

        # --- Phase 2a: queue / drain / registry / schedule (spec section 2) ---
        lines.extend(_queue_lines(ledger, _carrying_segment(root, cfg, ledger)))
        lines.extend(_unfittable_retest_lines(root, cfg, ledger))
        lines.append(_last_drain_line(ledger))
        lines.append(_registry_line(root))
        lines.append(_scheduled_drain_line() + cpu_cap.status_suffix())

        # --- fleet health (fleet-readiness spec section 8) ---
        from aramid import fleet
        lines.extend(fleet.delivery_lines(root, surface="status",
                                          now=datetime.now(timezone.utc).isoformat()))

        # --- update notice: reads the stored record, never checks; never raises ---
        import time

        import aramid
        from aramid import update_lines
        lines.extend(update_lines.status_lines(root, installed=aramid.__version__,
                                               now=time.time()))

        print("\n".join(lines))
        return 0
    except Exception as exc:
        return _engine_error(exc, handover_line)
    finally:
        ledger.close()
