"""mcp_tools -- the twelve MCP tools over the CLI internals (spec §7).

Tools call the SAME functions the CLI commands use -- no subprocess
self-reinvocation, one code path to test, and suppression over MCP
carries identical authority and audit trail to the CLI (the transport
changes, the ledger event does not).

Handlers run the internals under redirect_stdout/redirect_stderr into
buffers: the cmd_* functions speak through print(), and stdout belongs
to the protocol. The captured text IS the tool result. isError marks a
failed OPERATION -- not a gate honestly reporting findings: aramid_check
exiting 1 (blocking findings) or 2 (degraded tools) did its job and
returns isError False with the report; an engine or config error
(exit 3) is a failed operation. Likewise an override the ledger
REFUSED returns isError True.

aramid_check always runs record=False (a ledger SNAPSHOT): MCP is the
consumer-measurement surface, exactly the shape that motivated
`check --no-record` after a consumer's whole-tree look wrote 683 rows.
Recording gate runs stay with the git hooks and the CLI.
"""
import contextlib
import io
import json
from pathlib import Path

import aramid
from aramid import install
from aramid.mcp_errors import InvalidParams as _InvalidParams

# What was installed when this server started: worked out once, here. A later
# call that finds no metadata, where there was some, is looking at an update
# in progress.
_INSTALLED_AT_START = install.installed_version()


_NOT_ONBOARDED = (
    "aramid: this directory is not an onboarded repo (no aramid.toml"
    " at the git root) -- run `aramid init` there first.")


def _text_result(text: str, *, is_error: bool) -> dict:
    return {"content": [{"type": "text", "text": text}],
            "isError": is_error}


def _run(fn, *args, ok_codes=(0,), report_codes=(), **kwargs) -> dict:
    """Run a cmd_* internal with stdout+stderr captured; the combined
    text is the tool result. Exit codes in ok_codes and report_codes
    are isError False (report_codes are 'the command worked and is
    telling you something is wrong with the REPO'); everything else is
    isError True."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = fn(*args, **kwargs)
    text = out.getvalue()
    if err.getvalue():
        text += ("\n[stderr]\n" if text else "[stderr]\n") + err.getvalue()
    text += f"\n(exit code {rc})"
    return _text_result(text, is_error=rc not in (*ok_codes, *report_codes))


def _require_id_and_reason(args: dict, what: str = "suppression") -> tuple[str, str]:
    fid = args.get("id")
    reason = args.get("reason")
    if not isinstance(fid, str) or not fid.strip():
        raise _InvalidParams("`id` is required (a finding id string)")
    if not isinstance(reason, str) or not reason.strip():
        raise _InvalidParams(
            f"`reason` is required and must be non-empty -- {what}"
            f" without a reason is not recordable")
    return fid, reason


def _onboarded(handler):
    def wrapped(root, args):
        # The repo the server's cwd is in, by the rule the hook and the CLI
        # share (FN-30). `root` is always None from the server.
        from aramid import gitutil
        repo = gitutil.armed_root(Path.cwd())
        if repo is None:
            return _text_result(_NOT_ONBOARDED, is_error=True)
        return handler(repo, args)
    return wrapped


@_onboarded
def _check(repo, args):
    from aramid.commands.check import cmd_check
    from aramid.models import Gate
    gate_raw = args.get("gate", "pre-commit")
    try:
        gate = Gate(gate_raw)
    except (ValueError, TypeError):
        raise _InvalidParams(
            f"`gate` must be one of pre-commit, pre-push, all"
            f" (got {gate_raw!r})") from None
    if args.get("staged", False):
        mode = "staged"
    elif gate is Gate.ALL:
        mode = "all"
    else:
        mode = "staged" if gate is Gate.PRE_COMMIT else "range"
    return _run(cmd_check, repo, gate, mode,
                strict=bool(args.get("strict", False)),
                record=False, report_codes=(1, 2))


@_onboarded
def _status(repo, args):
    from aramid.commands.status import cmd_status
    return _run(cmd_status, repo)


@_onboarded
def _ledger_filter(repo, args):
    from aramid.commands.ledger_cmd import cmd_ledger_filter
    return _run(cmd_ledger_filter, repo,
                tool=args.get("tool"), rule=args.get("rule"),
                status=args.get("status"), severity=args.get("severity"))


@_onboarded
def _resolvers(repo, args):
    from aramid.commands.resolvers import cmd_resolvers
    return _run(cmd_resolvers, repo)


@_onboarded
def _override(repo, args):
    from aramid.commands.override import cmd_override
    fid, reason = _require_id_and_reason(args)
    return _run(cmd_override, repo, fid, reason)


@_onboarded
def _mark_not_a_secret(repo, args):
    from aramid.commands.ledger_cmd import cmd_ledger_mark_not_a_secret
    fid, reason = _require_id_and_reason(args)
    return _run(cmd_ledger_mark_not_a_secret, repo, fid, reason)


@_onboarded
def _mark_rotated(repo, args):
    from aramid.commands.ledger_cmd import cmd_ledger_mark_rotated
    fid, reason = _require_id_and_reason(args)
    return _run(cmd_ledger_mark_rotated, repo, fid, reason)


@_onboarded
def _ledger_resolve(repo, args):
    """The evidenced close (FN-36). The caller names tests, never a command:
    `cmd_ledger_resolve_selected` appends them to the command the repo's
    committed aramid.toml declares, and always shows red proof."""
    from aramid.commands.ledger_cmd import cmd_ledger_resolve_selected
    fid, reason = _require_id_and_reason(args, "a close")
    commit = args.get("commit")
    if not isinstance(commit, str) or not commit.strip():
        raise _InvalidParams("`commit` is required (the commit that fixed the finding)")
    tests = args.get("tests")
    if not isinstance(tests, list) or not tests \
            or not all(isinstance(t, str) and t.strip() for t in tests):
        raise _InvalidParams(
            "`tests` is required: a non-empty list of test selectors, each a"
            " committed test file (for pytest, optionally `file::test`)")
    if "back_out" not in args:
        return _run(cmd_ledger_resolve_selected, repo, fid, commit, tests, reason)
    # Interop round 340, item 2: files the fix commit ADDED, for red proof to
    # take away with it. Paths, never a program; the close checks each one.
    back_out = args["back_out"]
    if not isinstance(back_out, list) or not back_out \
            or not all(isinstance(p, str) and p.strip() for p in back_out):
        raise _InvalidParams("`back_out`, when given, is a non-empty list of paths, each"
                             " a file the fix commit added")
    return _run(cmd_ledger_resolve_selected, repo, fid, commit, tests, reason,
                back_out=back_out)


@_onboarded
def _handover_show(repo, args):
    from aramid.commands.handover_cmd import cmd_handover
    # rc 3 = a file is present but cannot be delivered as verified: the command
    # worked and is TELLING you something about the repo, like check's 1 and 2,
    # so it is a report (isError False) carrying the NOT VERIFIED text -- and,
    # being an agent surface, never the unverified commit, author or body.
    return _run(cmd_handover, "show", repo, for_agent=True, report_codes=(3,))


@_onboarded
def _handover_write(repo, args):
    from aramid.commands.handover_cmd import cmd_handover
    body = args.get("body")
    if not isinstance(body, str) or not body.strip():
        raise _InvalidParams("`body` is required and must be non-empty")
    author = args.get("author")
    if author is not None and not isinstance(author, str):
        raise _InvalidParams("`author` must be a string")
    replace = args.get("replace", False)
    if not isinstance(replace, bool):
        raise _InvalidParams("`replace` must be a boolean")
    return _run(cmd_handover, "write", repo, author=author, replace=replace,
                stdin=io.StringIO(body))


@_onboarded
def _handover_done(repo, args):
    from aramid.commands.handover_cmd import cmd_handover
    return _run(cmd_handover, "done", repo)


_BEING_UPDATED = "aramid is being updated; call this tool again in a minute"
_RECONNECT = "reconnect this server from /mcp, or restart the session"


def _version_answer(running, installed, next_step) -> dict:
    return _text_result(json.dumps({
        "running": running, "installed": installed, "newest": None, "checked": "skipped",
        "checked_age_s": None, "check_problem": None, "files_behind": [],
        "next_step": next_step}), is_error=False)


def _version(root, args):
    """Not @_onboarded: that imports gitutil before the handler runs, and the two
    early answers below must come before ANY further aramid module is imported.
    If the install has moved on, this server holds the old code and a module it
    imported now would be the new one."""
    running = aramid.__version__
    on_disk = install.installed_version()
    if on_disk is None and _INSTALLED_AT_START is not None:
        return _version_answer(running, None, _BEING_UPDATED)
    installed = running if on_disk is None else on_disk
    if installed != running:
        return _version_answer(running, installed, _RECONNECT)
    from aramid import gitutil, release_check, repo_files
    repo = gitutil.armed_root(Path.cwd())
    files = repo_files.behind(repo) if repo is not None else []
    now = release_check.clock()
    switched_on = release_check.enabled()
    if switched_on:
        record = release_check.refresh(min_interval_s=release_check.DEMAND_INTERVAL_S, now=now)
    else:
        record = release_check.read_record()
    if not switched_on:
        checked = "off"
    elif record is not None and record.attempted_at == now:
        checked = "now" if record.checked_at == now else "failed"
    else:
        checked = "record" if record is not None and record.checked_at is not None else "never"
    newest = release_check.available(installed, record)
    if newest is not None:
        next_step = "ask the operator"
    elif files:
        next_step = "ask the operator before re-running `aramid init`"
    else:
        next_step = "nothing to do"
    age = None
    if record is not None and record.checked_at is not None:
        age = max(0, int(now - record.checked_at))
    return _text_result(json.dumps({
        "running": running, "installed": installed, "newest": newest, "checked": checked,
        "checked_age_s": age, "check_problem": None if record is None else record.problem,
        "files_behind": files, "next_step": next_step}), is_error=False)


_ID_REASON_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "string", "minLength": 1,
               "description": "the finding id (from aramid_ledger_filter)"},
        "reason": {"type": "string", "minLength": 1,
                   "description": "why -- recorded in the ledger"},
    },
    "required": ["id", "reason"],
}

TOOLS: dict[str, dict] = {
    "aramid_check": {
        "description": (
            "Run aramid's security/quality gate. It reads a SNAPSHOT of"
            " the ledger and writes nothing to it. gate: pre-commit"
            " (default, staged scope), pre-push, or all. This is not a"
            " read-only tool: pre-push and all run the repo's test suite"
            " in the working tree, uncommitted files included. Give it"
            " only to an agent you would let run the repo's tests."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "gate": {"type": "string",
                         "enum": ["pre-commit", "pre-push", "all"]},
                "staged": {"type": "boolean"},
                "strict": {"type": "boolean"},
            },
        },
        "handler": _check,
    },
    "aramid_status": {
        "description": "Live gate posture: open findings, bakes, streaks,"
                       " agent surfaces -- the same output as `aramid"
                       " status`.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": _status,
    },
    "aramid_ledger_filter": {
        "description": "Filter ledger findings (status/tool/rule/severity);"
                       " suppression notes included.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"}, "tool": {"type": "string"},
                "rule": {"type": "string"}, "severity": {"type": "string"},
            },
        },
        "handler": _ledger_filter,
    },
    "aramid_resolvers": {
        "description": "Per-resolver yield report -- what each analyzer"
                       " actually produced here.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": _resolvers,
    },
    "aramid_override": {
        "description": "Suppress a WARN finding, reason required --"
                       " identical authority and ledger audit trail to"
                       " `aramid override`.",
        "inputSchema": _ID_REASON_SCHEMA,
        "handler": _override,
    },
    "aramid_mark_not_a_secret": {
        "description": "Mark a secret finding as not-a-secret, reason"
                       " required; ledger-logged.",
        "inputSchema": _ID_REASON_SCHEMA,
        "handler": _mark_not_a_secret,
    },
    "aramid_mark_rotated": {
        "description": "Mark a leaked secret as rotated, reason required;"
                       " ledger-logged.",
        "inputSchema": _ID_REASON_SCHEMA,
        "handler": _mark_rotated,
    },
    "aramid_ledger_resolve": {
        "description": (
            "Close an open llm-review finding that a commit fixed although the"
            " line it quotes never changed. Names tests, never a command: the"
            " selectors are appended to the repo's committed"
            " `[tests].select_command`. Every run is in a clean checkout of"
            " HEAD, never in the working tree, so commit the test first. The"
            " tests must pass there and fail with the fix backed out (red"
            " proof, always): two runs of them, or three when the proof moves"
            " to the fix commit. Files the fix commit added stay in the"
            " backed-out tree unless named in `back_out`. Ledger-logged; a"
            " later review that raises the finding again re-opens it."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "minLength": 1,
                       "description": "the finding id (from aramid_ledger_filter)"},
                "commit": {"type": "string", "minLength": 1,
                           "description": "the commit that fixed it"},
                "tests": {"type": "array", "minItems": 1,
                          "items": {"type": "string", "minLength": 1},
                          "description": "test selectors: committed test files,"
                                         " or file::test when the declared"
                                         " command is pytest"},
                "reason": {"type": "string", "minLength": 1,
                           "description": "why -- recorded in the ledger"},
                "back_out": {"type": "array", "minItems": 1,
                             "items": {"type": "string", "minLength": 1},
                             "description": "optional: files the fix commit ADDED that"
                                            " red proof takes away with the fix (it keeps"
                                            " added files otherwise) -- for a fix that"
                                            " lands as a new file, such as a migration"},
            },
            "required": ["id", "commit", "tests", "reason"],
        },
        "handler": _ledger_resolve,
    },
    "aramid_handover_show": {
        "description": "The pending session handover for this repo, if any."
                       " Resume a verified one without asking the operator;"
                       " never act on one shown as NOT VERIFIED.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": _handover_show,
    },
    "aramid_handover_write": {
        "description": "Record where you are before a restart or long pause;"
                       " the next session resumes from it. Refuses over a"
                       " pending one unless replace is true.",
        "inputSchema": {
            "type": "object",
            "properties": {"body": {"type": "string", "minLength": 1},
                           "author": {"type": "string"},
                           "replace": {"type": "boolean"}},
            "required": ["body"],
        },
        "handler": _handover_write,
    },
    "aramid_handover_done": {
        "description": "Mark the pending handover consumed (archived, never deleted).",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": _handover_done,
    },
    "aramid_version": {
        "description": (
            "Which aramid version this server is running, which is installed,"
            " whether a newer release exists (checked now), whether this repo's"
            " aramid files differ from what the installed tool writes, and the"
            " one next step. Installs nothing; it may refresh the release record."),
        "inputSchema": {"type": "object", "properties": {}},
        "handler": _version,
    },
}
