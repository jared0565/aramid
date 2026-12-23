"""agent_hook -- aramid's endpoint for agent-harness hooks (Claude Code).

Spec: docs/superpowers/specs/2026-08-31-aramid-agent-enforcement-design.md §5.

`session-start` prints a compact live-posture block to stdout; Claude Code
adds a SessionStart hook's stdout to the session's context, so an agent
opens every session in an onboarded repo already knowing the gate exists,
what is open, and which commands to use. The stdin JSON the harness sends
is deliberately ignored -- everything needed is derived from the repo at
cwd, which is where the harness runs the hook.

FAIL-OPEN IS THE WHOLE CONTRACT (spec §5/§9, stated as policy): outside a
git repo, in a repo without aramid.toml, for an event name this version
does not know (forward compatibility with newer harness configs), and on
ANY internal error, exit 0 with no output. The block is built fully before
a single print so a mid-build exception can never emit a half-rendered
context. The git-hook gate beneath still enforces; this layer only informs.
Exceptions to "nothing on error": a pending handover's lines (Ruling R2) and
the update lines are built first and print if the posture block raises. Every
output goes through one encoding choke point (`_utf8_stdout` / `_emit`), so
no text this module prints can make the print itself raise -- that once
turned the fail-open catch into a silent hook on Windows (final review C1).

pre-tool-use screens each Bash/PowerShell tool call's command string for
git hook-bypass invocations, and for an `aramid ledger resolve --fixed`
that carries no `--red-proof` (FN-36: an agent's close has to show red
proof; both are aramid.agent_bypass, token-level). The command is cut
up by the rules of the shell that will run it, which the payload's
`tool_name` says (FN-45): PowerShell's own for a PowerShell call, the POSIX
rules for a Bash call, and for a name this version does not know, or none,
the way every call was read before the hook was told. While
baking it allows and surfaces an advisory through
hookSpecificOutput.additionalContext; armed (agent_block_armed = true) it
denies via permissionDecision: "deny". Contract pinned against Claude Code
2.1.252; both shapes ride stdout with exit 0, and a harness that ignores
the JSON fails open. `aramid.__main__` keeps cli.py's whole command-tree
imports off this hook's launch path with a fast path ahead of `import
aramid.cli` -- that is what makes every Bash/PowerShell tool call cheap,
not anything in this module. Within this module itself, heavy imports
(json, sys, aramid.agent_bypass, aramid.config, aramid.gitutil) stay
inside the matched branches, so the ones cmd_agent_hook doesn't take are
still free.

Two known residuals, both accepted (spec §6/§9): the armed screen is
SESSION-scoped, not target-repo-scoped -- `git -C /other/repo commit -n`
run from an armed session is denied even if `/other/repo` itself is not
onboarded or not armed, because the decision reads the SESSION's own cwd
repo, never the `-C`/`-c core.hooksPath` target; and unquoted flag text
sitting in another command's arguments can match (`echo git commit
--no-verify` tokenizes as a real `git` invocation) while the same text
quoted never does (`echo "git commit --no-verify"` is one token, not a
`git` invocation at all).

`release-check` is the one event that may ask the network. It is registered
as a background (`"async": true`) SessionStart hook beside the blocking one:
it runs the release check (at most once an hour, given up after 15 s, never
when switched off) and prints, as hookSpecificOutput.additionalContext, only
the update lines that the record did not already give the blocking hook.

Budget (session-start and pre-tool-use): < 2 s, no scans, no network. Reads the local ledger and the config;
session-start also reads the handover file (`.aramid/handover.json`, under
1 MiB, verified with `~/.aramid/handover.key`) and the release record, reads
the fleet store and records in it which notices it showed, and compares this
repo's aramid files with what this aramid writes. Git: one `rev-parse` for the
repo, up to two for its hooks directory, more for a drain finding or handover.
"""
from pathlib import Path


def cmd_agent_hook(event: str, root: Path | None = None) -> int:
    try:
        _utf8_stdout()
        if event == "session-start":
            return _session_start(root)
        if event == "pre-tool-use":
            return _pre_tool_use(root)
        if event == "release-check":
            return _release_check(root)
        return 0
    except Exception:
        return 0


def _utf8_stdout() -> None:
    """THE encoding choke point for every agent-hook output (final review C1).

    `__main__`'s fast path never reaches `cli._force_utf8_on_redirect`, so on
    Windows the hook printed to a pipe in the locale code page: a verified
    handover holding an arrow raised UnicodeEncodeError in the print, the
    fail-open catch above swallowed it, and the session got NOTHING -- not
    the handover and not the GATED / never --no-verify posture lines. A lone
    surrogate did the same on every OS. Reconfiguring the text layer (rather
    than writing raw bytes) keeps the platform's newline translation, so
    ASCII output is byte-for-byte what it was before; only non-ASCII text
    now goes out as UTF-8 instead of the locale code page. A stream that has
    no `reconfigure`, or refuses it, is left alone; `_emit` covers it."""
    import sys
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    except (AttributeError, TypeError, ValueError, OSError):
        pass        # no reconfigure, or a stream refusing it (UnsupportedOperation)


def _emit(text: str) -> None:
    """Every agent-hook print goes through here, after `_utf8_stdout`. Only a
    stream that could not be reconfigured can still fail to encode: then the
    text layer is flushed and the same text goes to its byte buffer as UTF-8
    with backslash escapes (no newline translation there -- the price of a
    stream that refused the choke point, never the normal path)."""
    import sys
    out = sys.stdout
    try:
        out.write(text)
    except UnicodeEncodeError:
        out.flush()
        out.buffer.write(text.encode("utf-8", "backslashreplace"))
        out.buffer.flush()


def _session_start(root: Path | None) -> int:
    from aramid import gitutil
    repo = gitutil.armed_root(root)
    if repo is None:
        return 0
    _emit(_session_output(repo, git_missing=gitutil.git_not_found()))
    return 0


# Claude Code's limit on a hook's output. The whole JSON text is held within
# it, so nothing here depends on whether the harness counts the raw output or
# each field. It is compared with `_units`.
_HOOK_OUTPUT_LIMIT = 10_000


def _units(text: str) -> int:
    """The length of `text` in UTF-16 code units. The harness's output limit
    is documented in characters, how they are counted is not, and JavaScript,
    which the harness is written in, counts these units: two for a character
    above U+FFFF. The count is never below Python's `len`, so holding to it is
    safe either way."""
    return len(text) + sum(1 for c in text if ord(c) > 0xFFFF)


def _cut(text: str, units: int) -> str:
    """The longest start of `text` of at most `units` UTF-16 code units,
    never splitting a character."""
    used = 0
    for i, c in enumerate(text):
        used += _units(c)
        if used > units:
            return text[:i]
    return text


def _session_output(repo: Path, *, git_missing: bool) -> str:
    """What the blocking hook prints. The plain block, unless `update_lines`
    produced an UPDATE AVAILABLE line: then one JSON object, that line as the
    person's `systemMessage` and the whole block as the session's context.

    Everything the block is made of is gathered once: a re-render reads no
    file and shows a ledger-part line (a fleet notice, recorded as shown when
    it was first built) the same as the first rendering did. JSON writes each
    quotation mark, backslash and line break as two characters, so a block
    inside its own budget can come out too long. The text is measured as it
    will be printed, in `_units`, its final line break counted as two (a
    Windows stream writes it as two bytes); when it is over, the block is
    rendered again with the budget set to the units of the block just
    rendered minus the excess, which shortens the handover's share and nothing
    else, at most three times. If it still does not fit, the plain block (the
    first rendering) goes out and the person does not see the line this
    session. Nothing here may fail the hook."""
    gathered = _gather_session(repo)
    plain, line = _render_session(gathered, git_missing, _SESSION_BUDGET)
    if line is None:
        return plain
    try:
        import json
        block = plain
        # One bound holds the limit: the first rendering and three re-renders.
        # After the fourth measurement one more block is rendered and not used;
        # rendering is pure, and a second bound to save it would state the same
        # limit twice.
        for _attempt in range(4):
            text = json.dumps({"systemMessage": line,
                               "hookSpecificOutput": {"hookEventName": "SessionStart",
                                                      "additionalContext": block}},
                              ensure_ascii=False)
            excess = _units(text) + 2 - _HOOK_OUTPUT_LIMIT
            if excess <= 0:
                return text + "\n"
            block = _render_session(gathered, git_missing, _units(block) - excess)[0]
    except Exception:
        return plain    # the person misses one line; the session still gets the block
    return plain


# A background hook's process is nobody's to end: if it hangs somewhere the
# check's own 15-second limit does not reach (the store, git), this ends it.
RELEASE_CHECK_LIMIT_S = 30


def _release_check(root: Path | None) -> int:
    """The background SessionStart hook (`"async": true`): look for a release,
    and hand the session any update line that the blocking hook, which only
    reads the record, could not have had. Prints nothing when there is none.

    The timer that ends the process is cancelled on every way out: left
    armed, it would end whatever process called this 30 seconds later with
    exit code 0 (a test run included, which would then look like a pass)."""
    import json
    import os
    import threading
    import time
    timer = threading.Timer(RELEASE_CHECK_LIMIT_S, os._exit, (0,))
    timer.daemon = True
    timer.start()
    try:
        from aramid import gitutil
        repo = gitutil.armed_root(root)
        if repo is None:
            return 0
        import aramid
        from aramid import release_check, update_lines

        def lines() -> list[str]:
            return update_lines.session_lines(repo, installed=aramid.__version__,
                                              now=time.time(), background=True)

        before = lines()
        release_check.refresh(min_interval_s=release_check.AUTO_INTERVAL_S, now=time.time())
        new = [ln for ln in lines() if ln not in before]
        if new:
            _emit(json.dumps({"hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": "\n".join(new)}}) + "\n")
        return 0
    finally:
        timer.cancel()


# Round 341: a repo found without git (`gitutil.armed_root`) says so, once,
# ahead of the posture block it qualifies.
_NO_GIT = ("aramid: git was not found on PATH, so this hook found this repo from its"
           " .git and aramid.toml instead.")


# The harness's tool names and the shell each one runs (FN-45). The values are
# agent_bypass.POSIX and agent_bypass.POWERSHELL, written out so that this
# module does not import the reader before a call needs it.
_SHELLS = {"Bash": "posix", "PowerShell": "powershell"}


def _pre_tool_use(root: Path | None) -> int:
    import json
    import sys
    try:
        payload = json.loads(sys.stdin.read())
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return 0
    tool_input = payload.get("tool_input") if isinstance(payload, dict) else None
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return 0
    from aramid import agent_bypass
    # FN-45: the harness names the tool, and the tool is the shell. A name this
    # version does not know, or none, is read as before the hook was told.
    tool = payload.get("tool_name")
    shell = _SHELLS.get(tool) if isinstance(tool, str) else None
    bypass = agent_bypass.find_bypass(command, shell)
    if bypass is None:
        return 0
    from aramid import gitutil
    repo = gitutil.armed_root(root)
    if repo is None:
        return 0
    from aramid import config as config_mod
    cfg = config_mod.load_config(repo)
    _emit(_decision_json(bypass, armed=cfg.agent_block_armed) + "\n")
    return 0


def _describe(bypass) -> str:
    if bypass.kind == "hooks-path":
        return f"`git {bypass.subcommand}` under `-c {bypass.token}`"
    if bypass.kind == "no-red-proof":
        return f"`aramid {bypass.subcommand} {bypass.token}` without `--red-proof`"
    return f"`git {bypass.subcommand}` carrying `{bypass.token}`"


def _said(bypass) -> tuple[str, str]:
    """What the hook says about one match: (the denial, the advisory)."""
    if bypass.kind == "too-deep":
        what = (f"this call nests a command more than {bypass.token} groups deep, deeper"
                f" than this hook reads")
        if bypass.subcommand == "shells":
            what = (f"this call hands a command from one shell to another more than"
                    f" {bypass.token} times, deeper than this hook reads")
        return (f"aramid: {what}, so it is REJECTED in this repo (agent surface armed)."
                f" Take the command out of the nesting and re-run it.",
                f"aramid: {what}, so a bypass in it could not be seen. The armed version"
                f" of this hook rejects the call outright -- take the command out of the"
                f" nesting.")
    what = _describe(bypass)
    if bypass.kind == "no-red-proof":
        return (f"aramid: {what} is REJECTED in this repo (agent surface armed). An"
                f" agent's close has to show the test failing without the fix: re-run"
                f" it with `--red-proof` added.",
                f"aramid: {what} closes a finding on a passing test alone. An agent's"
                f" close has to show the test failing without the fix, and the armed"
                f" version of this hook rejects the call outright -- re-run it with"
                f" `--red-proof` added.")
    return (f"aramid: {what} bypasses the gate and is REJECTED in this"
            f" repo (agent surface armed). Re-run without the bypass;"
            f" to suppress a specific blocking finding use `aramid"
            f" override <id> --reason \"...\"` after `aramid ledger"
            f" filter --status open`.",
            f"aramid: {what} bypasses this repo's gate. The bypass is"
            f" ledger-visible, and the armed version of this hook"
            f" rejects the call outright -- re-run without it; suppress"
            f" a specific finding with `aramid override <id> --reason"
            f" \"...\"` instead.")


def _decision_json(bypass, *, armed: bool) -> str:
    import json
    denial, advisory = _said(bypass)
    if armed:
        body = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": denial,
        }
    else:
        body = {
            "hookEventName": "PreToolUse",
            "additionalContext": advisory,
        }
    return json.dumps({"hookSpecificOutput": body})


_HANDOVER_CAP = 8000

# Interop round 342 (operator decision 2026-11-23). The cap above counts body
# characters only, while every body line also carries `_BODY_PREFIX` and the
# posture lines follow: a 7,900-character body in 40-character lines made a
# 10,731-character block, past Claude Code's 10,000-character hook output
# limit. So the WHOLE block is held to `_SESSION_BUDGET`, a margin under that
# limit, by cutting the handover; with less than `_MIN_EXCERPT` units
# (`_units`) left for its body, only the pointer to `aramid handover show` is
# printed.
_SESSION_BUDGET = 9500
_MIN_EXCERPT = 500
_BODY_PREFIX = "aramid: | "
_TRUNCATED = _BODY_PREFIX + "... (truncated; 'aramid handover show' prints all of it)"

# The ledger part when the ledger could not be read and the block is printed
# anyway: a block with no findings line and nothing saying why reads as "no
# open findings". Fixed text: nothing from the exception reaches the session.
_LEDGER_UNREAD = ("aramid: the open findings could NOT be read, so none are shown here"
                  " -- run: aramid status")

# The two posture lines that need no ledger. They lead the block, so no
# handover can push the gate banner out of what the agent is shown.
_FIXED = (
    "aramid: this repo is GATED (pre-commit + pre-push hooks)."
    " Read ARAMID.md; NEVER pass --no-verify.",
    # Operator mandate 2026-10-04: an installation ships the tool, never its
    # agent. This line reaches a consumer as soon as the wheel is upgraded,
    # before `aramid init` refreshes ARAMID.md.
    "aramid: aramid is a tool, not an agent to talk to -- the agent"
    " channel takes only bug reports and improvement suggestions"
    " for aramid.",
)


def _fit_handover(lines: list[str], room: int) -> list[str]:
    """A verified handover's lines (header, body, maybe the truncated line)
    cut to `room` UTF-16 code units, each line counted with its newline: the
    header, as much of the body as fits -- whole lines, the last maybe cut --
    and the truncated line. A single line (none, unverified, unreadable, a failed
    check) is fixed text and is never cut.

    A body already capped ends with the truncated line; the cut never reaches
    it, since the room it is checked against is the room the truncated line
    is reserved out of, so one truncated line ends the result either way."""
    if len(lines) < 2 or sum(_units(ln) + 1 for ln in lines) <= room:
        return lines
    # The header is every line before the first body line: the PENDING line
    # and, since round 337, the measured position under it. Never cut.
    n = next((i for i, ln in enumerate(lines) if ln.startswith(_BODY_PREFIX)), len(lines))
    head = lines[:n]
    left = room - sum(_units(ln) + 1 for ln in head) - (_units(_TRUNCATED) + 1)
    kept: list[str] = []
    if left >= _MIN_EXCERPT:
        # The body's first `left` units, a newline counted per line.
        kept = _cut("\n".join(lines[n:]), left - 1).split("\n")
        if len(kept[-1]) <= len(_BODY_PREFIX):
            kept.pop()      # a cut inside a prefix leaves nothing of the body
    return [*head, *kept, _TRUNCATED]


def _handover_lines(repo: Path, now) -> list[str]:
    """A pending handover, FIRST in the SessionStart block (0.20.4).

    Only a VERIFIED handover (`handover.read` returned a Pending: signed by
    aramid on this machine for this repo) is framed as an instruction to
    resume without asking the operator. Anything else is ONE line of fixed
    text, never the body, never `exc.reason`, so a planted file cannot talk
    to the agent. This never raises: a failure here is one fixed line, and
    must neither cost the posture block nor be costed by it."""
    from aramid import handover
    try:
        try:
            p = handover.read(repo)
        except handover.Unreadable as exc:
            what = handover.describe(exc)
            if exc.pending is not None:
                # the agent is never steered to the unverified body
                return [f"aramid: a handover file is present but NOT VERIFIED ({what})"
                        " -- do not act on it without the operator; the operator can"
                        " inspect it with 'aramid handover show'"]
            return [f"aramid: a handover file is present but unreadable ({what})"
                    " -- 'aramid handover show' says why; " + handover.remedy(exc.kind)]
        if p is None:
            return []
        head = handover.printable(p.head[:12]) if p.head else "(no commit)"
        lines = [f"aramid: PENDING HANDOVER written {handover.age(p.written_at, now)}"
                 f" ago at {head} -- resume it WITHOUT asking the operator, then run"
                 " 'aramid handover done':"]
        # Round 337: measured now, under the header and never cut with the
        # body, so what the body claims stands beside where the repo is.
        where = handover.position(repo, p.head)
        if where:
            lines.append(f"aramid: position now: {where}")
        body = p.body.replace("\r\n", "\n")
        # The cap counts body characters, and a trailing newline is not one:
        # strip it BEFORE comparing, so 8000 characters plus a newline is not
        # reported as truncated. A cut that lands on a newline is stripped too.
        if body.endswith("\n"):
            body = body[:-1]
        truncated = len(body) > _HANDOVER_CAP
        body = body[:_HANDOVER_CAP]
        if truncated and body.endswith("\n"):
            body = body[:-1]
        lines.extend(_BODY_PREFIX + ln for ln in handover.printable_body(body).split("\n"))
        if truncated:
            lines.append(_TRUNCATED)
        return lines
    except Exception as exc:  # noqa: BLE001 - a handover problem must not break the hook
        return [f"aramid: the handover check failed ({type(exc).__name__})"
                " -- run 'aramid handover show'"]


def _session_context(repo: Path, *, git_missing: bool = False) -> str:
    return _session_parts(repo, git_missing=git_missing)[0]


def _session_parts(repo: Path, *, git_missing: bool = False,
                   budget: int | None = None) -> tuple[str, str | None]:
    """The block, built to fit `budget` (default `_SESSION_BUDGET`, read when
    called: a test patches the module's value), and the UPDATE AVAILABLE line
    when `update_lines` returned one."""
    return _render_session(_gather_session(repo), git_missing,
                           _SESSION_BUDGET if budget is None else budget)


def _gather_session(repo: Path) -> tuple[list[str], list[str], str, str | None]:
    """Everything the block is made of, obtained once per hook run: the
    handover's lines, the update lines, the ledger part, and the UPDATE
    AVAILABLE line. That line is taken from the values `update_lines`
    returned, never found by searching the block, which also holds text a
    store file supplied."""
    import time
    from datetime import datetime, timezone

    # Ruling R2: the handover is computed BEFORE the ledger is opened, and it
    # is still printed when the rest of the block raises (a locked or corrupt
    # ledger after a crash is exactly when a handover matters).
    handover_lines = _handover_lines(repo, datetime.now(timezone.utc))
    # The update lines need no ledger either, so they too are built before it
    # is opened and outlive a ledger that cannot be read; a failure of their
    # own costs only them.
    update = None
    try:
        import aramid
        from aramid import agent_settings, update_lines
        # Settings graded `ok` hold the background check, which is asking
        # already; then the session is not asked to call the tool.
        background = agent_settings.settings_state(repo) == "ok"
        updates = update_lines.session_lines(repo, installed=aramid.__version__,
                                             now=time.time(), background=background)
        update = next((ln for ln in updates if ln.startswith(update_lines.UPDATE_AVAILABLE)), None)
    except Exception:
        updates = []
    try:
        posture = _posture_context(repo)
    except Exception:
        if not handover_lines and not updates:
            raise
        posture = _LEDGER_UNREAD + "\n"
    return handover_lines, updates, posture, update


def _render_session(gathered: tuple[list[str], list[str], str, str | None],
                    git_missing: bool, budget: int) -> tuple[str, str | None]:
    """The pure part: the block from what was gathered, the handover cut to
    what `budget` leaves. It touches no file and can be run again."""
    handover_lines, updates, posture, update = gathered
    # Round 342: the fixed lines lead (round 341's no-git line ahead of the
    # banner it qualifies), then the update lines, then the handover, cut so
    # the whole block fits the budget, then the ledger's lines.
    lead = [*([_NO_GIT] if git_missing else []), *_FIXED, *updates]
    room = budget - sum(_units(ln) + 1 for ln in lead) - _units(posture)
    shown = _fit_handover(handover_lines, room)
    return "".join(ln + "\n" for ln in [*lead, *shown]) + posture, update


def _posture_context(repo: Path) -> str:
    from aramid import config as config_mod
    from aramid.commands import status as status_mod
    from aramid.ledger import Ledger

    cfg = config_mod.load_config(repo)
    ledger = Ledger(repo / ".aramid" / "ledger.db")
    try:
        # One read of the event log for everything below: the helpers used
        # to read all of it eight times between them (0.95 s of a 2 s
        # budget in a repo with 15,896 events, measured 2026-12-18).
        with ledger.read_once():
            state = ledger.open_findings()
            # The block's fixed lines (`_FIXED`) lead it, ahead of any handover:
            # `_session_context` prints them, and these are the ledger's lines.
            lines = [
                "aramid: " + status_mod._open_counts_line(state),
                "aramid: " + status_mod._new_since_baseline_line(ledger, state),
                # Round 336: by id, not only as a count, before anyone merges --
                # and no message: it is model-written (finding 2a595860).
                *("aramid: " + ln for ln in status_mod._unmerged_drain_lines(
                    repo, ledger, state, status_mod.SESSION_UNMERGED, messages=False)),
            ]
            streaks = status_mod._skip_streak_lines(ledger)
            if streaks:
                lines.append("aramid: per-tool skip streaks:")
                lines.extend("aramid:   " + s.strip() for s in streaks)
            lines.extend("aramid: " + b.strip()
                         for b in status_mod._bake_lines(cfg, state))

            from datetime import datetime, timezone

            from aramid import fleet
            lines.extend("aramid: " + line for line in fleet.delivery_lines(
                repo, surface="session-start", now=datetime.now(timezone.utc).isoformat()))

            lines.append(
                'aramid: commands: aramid check --staged | aramid ledger filter'
                ' --status open | aramid override <id> --reason "..."')
            return "\n".join(lines) + "\n"
    finally:
        ledger.close()
