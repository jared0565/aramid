"""The lines a session start and `aramid status` show about a newer aramid
release and about this repo's aramid files.

Offline: they read the release record the check left in the machine store and
compare this repo's files; they never ask PyPI or GitHub, and nothing here
imports `release_fetch`. Every function is looked up through its module when
it runs, so a test can replace what is called.

Nothing from the store is printed as written: the record holds versions that
`versions.parse` accepted, formatted back here, and a problem from a fixed list.
"""
from __future__ import annotations

from pathlib import Path

from aramid import agent_mcp, release_check, repo_files, versions

# The problems that mean the last attempt got no answer, and what status says.
_FAILED = {
    "pypi-unreadable": "could not read PyPI",
    "pypi-shape": "PyPI listed no releases",
    "github-unreadable": "could not read GitHub",
    "timeout": "the check took too long",
}

# The opening words of the update line. The session-start hook picks that line
# out of what `session_lines` returned by these words, so it builds from here.
UPDATE_AVAILABLE = "aramid: UPDATE AVAILABLE "

_CALL_TOOL = "; call the aramid_version tool to check now."


def age(seconds: float) -> str:
    """Minutes below an hour, hours below two days, days above. A time in the
    future (a clock that moved) reads as no time at all, never negative."""
    seconds = max(0.0, seconds)
    if seconds < 3600:
        return f"{int(seconds // 60)} min"
    if seconds < 2 * 86400:
        return f"{int(seconds // 3600)} h"
    return f"{int(seconds // 86400)} d"


def tool_there(root: Path) -> bool:
    """Whether this repo's `.mcp.json` gives the session aramid's tools. A
    session is told to call a tool only where the tool is known to be there,
    so a state that cannot be read counts as not there."""
    try:
        return agent_mcp.mcp_state(root) in ("ok", "stale")
    except Exception:
        return False


def _stale_line(root: Path, record: release_check.Record | None, now: float,
                background: bool) -> str | None:
    if record is not None and record.problem in _FAILED:
        # Said without asking for a call: a check that is failing would fail
        # again, at every session start.
        return "aramid: the release check is failing; `aramid status` says why."
    if background:
        # The background session-start hook is checking already; the session
        # is not asked to check too.
        return None
    end = _CALL_TOOL if tool_there(root) else "."
    if record is None or record.checked_at is None:
        return "aramid: no release check has run yet" + end
    return f"aramid: the release check is {age(now - record.checked_at)} old" + end


def session_lines(root: Path, *, installed: str, now: float,
                  background: bool = False) -> list[str]:
    """At most two lines for the session-start block, each starting `aramid: `.
    With `background` (this repo's settings hold the background check) a stale
    or missing record is not mentioned; a failing check still is."""
    lines = []
    newest = None
    if release_check.enabled():
        record = release_check.read_record()
        newest = release_check.available(installed, record)
        if newest is not None:
            lines.append(f"{UPDATE_AVAILABLE}{newest} (installed {installed})."
                         " Tell the operator; do not update for them.")
        stale = (_stale_line(root, record, now, background)
                 if release_check.is_stale(record, now) else None)
        if stale:
            lines.append(stale)
    if newest is None:
        # With an update to make, the files are compared again after it.
        behind = repo_files.behind(root)
        if behind:
            lines.append("aramid: this repo's aramid files differ from what the installed"
                         f" aramid writes ({', '.join(behind)}). Ask the operator before"
                         " re-running `aramid init`.")
    return lines


def _release_lines(installed: str, now: float) -> list[str]:
    if not release_check.enabled():
        return ["update: release check is switched off"]
    if versions.parse(installed) is None:
        return [f"update: not offered for this build ({installed})"]
    record = release_check.read_record()
    if record is None or record.checked_at is None:
        line = "update: not checked yet"
    else:
        checked = f"checked {age(now - record.checked_at)} ago"
        newest = release_check.available(installed, record)
        if newest is not None:
            line = f"update: {newest} available (installed {installed}); {checked}"
        else:
            line = f"update: none newer than {installed}; {checked}"
    problem = record.problem if record is not None else None
    if problem in _FAILED:
        line += f"; last attempt {age(now - record.attempted_at)} ago failed: {_FAILED[problem]}"
    lines = [line]
    if problem == "digest-mismatch":
        lines.append("update: a newer release on PyPI does not match GitHub's record of it;"
                     " it is not offered")
    elif problem == "none-verified":
        lines.append("update: the newest releases on PyPI have no matching GitHub release yet")
    return lines


def status_lines(root: Path, *, installed: str, now: float) -> list[str]:
    """One `update:` line, the lines that qualify it, and a `files:` line when
    this repo's aramid files differ. Never raises: `aramid status` builds
    every line inside one `try` whose failure is an engine error."""
    try:
        lines = _release_lines(installed, now)
        behind = repo_files.behind(root)
        if behind:
            lines.append(f"files: differ from what the installed aramid writes"
                         f" ({', '.join(behind)}) -- re-run `aramid init`")
        return lines
    except Exception:
        return ["update: could not be read"]
