"""aramid schedule install|remove|status -- a recurring `aramid drain --all`
every [drain].interval_hours (spec section 2), via Windows Task Scheduler on
Windows and cron everywhere else.

Windows: XML registration is used (not bare /SC flags) because
StartWhenAvailable -- "run as soon as possible after a missed start", spec
section 6 -- is only expressible in the XML schema.

POSIX: a single marked crontab line (see CRON_MARKER). cron has no
StartWhenAvailable equivalent, which is tolerable because the sweep already
self-heals a fully missed window. cron rather than launchd on macOS so one
implementation covers both platforms; launchd is the natural follow-up if
per-user agent semantics are ever wanted."""
import re
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from aramid import config as config_mod
from aramid import drain_limits, toolpath

TASK_NAME = "aramid-drain"

# Task Scheduler registers a task at priority 7 -- below normal -- unless the
# XML says otherwise, and every consumer subprocess inherits it. Measured
# 2026-12-01 on pivot-parlor's `npm test` in the drain's own kind of worktree,
# ten runs: at priority 7 it failed three times of three, with 14 to 25 tests
# past the runner's 5 s default and two to four times the test time; at
# normal priority it passed five times of seven (2 and 5 such tests in the
# other two -- that suite is near its limit by itself). The scheduled drain
# called its baseline failing three drains running. A task registered at 4
# read back as base priority 8 (normal), one at 7 as 6; a task at 7 or more
# is the one `stale_priority_note` names.
TASK_PRIORITY = 4
_BELOW_NORMAL_FROM = 7

# <Arguments> below carries `-P`. The rationale -- and the MEASURED cwd this
# task actually runs from -- is at render_cron_line, next to the cron line
# that carries the same flag for a different severity of the same reason.
_XML_TEMPLATE = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>aramid: scheduled queue drain (zero-token triage consumers)</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <StartBoundary>{start}</StartBoundary>
      <Repetition>
        <Interval>PT{hours}H</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Settings>
    <StartWhenAvailable>true</StartWhenAvailable>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>{limit}</ExecutionTimeLimit>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <Priority>{priority}</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{interpreter}</Command>
      <Arguments>-P -m aramid drain --all</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def render_task_xml(interpreter: Path, interval_hours: int, start_boundary: str) -> str:
    # The limit was a literal PT1H under a four-hour interval: the drain was
    # killed at the hour mid-consumer, with no row and a leaked lock
    # (2026-09-25 and 09-27, FN-14). It now follows the interval, under it and over
    # the drain's own deadline -- the order drain_limits keeps.
    return _XML_TEMPLATE.format(start=start_boundary, hours=interval_hours,
                                limit=drain_limits.task_limit_iso(interval_hours),
                                priority=TASK_PRIORITY, interpreter=str(interpreter))


def start_boundary(installed_xml: str | None, now: datetime, interval_hours: int) -> str:
    """The task's StartBoundary (FN-18): the INSTALLED task's own, when there
    is one, so a re-install changes the limit and never the cadence; else
    the next hour strictly after `now` on the grid cron's `0 */N` uses
    (the next midnight for a day or more). `datetime.now()` used to be the
    boundary: every install re-anchored the interval to the moment it ran,
    and the next run came a whole interval later (2026-09-28: the drain due
    at 14:00Z moved to 16:10Z)."""
    found = re.search(r"<StartBoundary>([^<]+)</StartBoundary>", installed_xml or "")
    if found:
        return found.group(1).strip()
    hours = max(1, int(interval_hours))
    at = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    while at.hour % hours:      # a day or more: only midnight's hour divides
        at += timedelta(hours=1)
    return at.isoformat()


def _installed_task_xml() -> str | None:
    """The installed task's XML, or None when there is none or it cannot be
    read -- a first install."""
    try:
        # S603 justification: argv comes from _query_xml_argv(), a fixed
        # literal list -- no external input reaches it.
        cp = subprocess.run(toolpath.launchable(_query_xml_argv()),  # noqa: S603
                            capture_output=True, text=True, errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return cp.stdout if cp.returncode == 0 else None


def _create_argv(xml_path: Path) -> list[str]:
    return ["schtasks", "/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F"]


def _delete_argv() -> list[str]:
    return ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"]


def _query_argv() -> list[str]:
    return ["schtasks", "/Query", "/TN", TASK_NAME]


def _query_xml_argv() -> list[str]:
    return [*_query_argv(), "/XML"]


_ISO_DURATION = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def _iso_minutes(text: str) -> int | None:
    """Whole minutes in an ISO 8601 duration of days, hours, minutes and
    seconds -- the forms Task Scheduler writes. None for anything else
    (weeks, years, a malformed value): the caller says nothing rather than
    guess."""
    m = _ISO_DURATION.fullmatch(text.strip())
    if m is None or not any(m.groups()):
        return None
    d, h, mi, s = (int(g or 0) for g in m.groups())
    return d * 1440 + h * 60 + mi + s // 60


def installed_task_limit_minutes() -> int | None:
    """The installed Windows task's ExecutionTimeLimit, in minutes, for the
    drain's deadline to sit under (drain_limits.drain_deadline_s). None off
    Windows (cron has no limit), with no task, on any failure to read it,
    and for PT0S, which Task Scheduler reads as "no limit". Asked once per
    drain; the suite stubs it (tests/conftest.py) so no test reads the real
    scheduler."""
    if sys.platform != "win32":
        return None
    try:
        # S603 justification: argv comes from _query_xml_argv(), a fixed
        # literal list -- no external input reaches it.
        cp = subprocess.run(toolpath.launchable(_query_xml_argv()),  # noqa: S603
                            capture_output=True, text=True, errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp.returncode != 0:
        return None
    m = re.search(r"<ExecutionTimeLimit>([^<]*)</ExecutionTimeLimit>", cp.stdout or "")
    minutes = _iso_minutes(m.group(1)) if m else None
    return minutes or None


def stale_limit_note(task_xml: str) -> str | None:
    """What `status` appends when the INSTALLED task's time limit is not
    the one `install` writes today for that task's own interval. A task
    registered before FN-14 keeps PT1H -- the drain killed at the hour,
    recording nothing -- until `schedule install` is re-run, and nothing
    else would tell the user. Read against the task's own `<Interval>`,
    not this repo's config: it may have been installed from another
    repo's. None when either element is missing or unreadable."""
    interval = re.search(r"<Interval>([^<]*)</Interval>", task_xml)
    limit = re.search(r"<ExecutionTimeLimit>([^<]*)</ExecutionTimeLimit>", task_xml)
    if interval is None or limit is None:
        return None
    interval_min = _iso_minutes(interval.group(1))
    limit_min = _iso_minutes(limit.group(1))
    if interval_min is None or limit_min is None or interval_min % 60:
        return None
    hours = interval_min // 60
    if limit_min == drain_limits.task_limit_minutes(hours):
        return None
    return (f"its time limit {limit.group(1).strip()} predates the drain's own deadline; "
            f"re-run `aramid schedule install` (limit should be "
            f"{drain_limits.task_limit_iso(hours)})")


def stale_priority_note(task_xml: str) -> str | None:
    """What `status` appends when the INSTALLED task runs below normal
    priority: one registered before `install` wrote <Priority>, which keeps
    the scheduler's default of 7 until `schedule install` is re-run. Read
    back, such a task has no <Priority> element at all (the live task,
    2026-12-01), so a missing one inside <Settings> is 7. None with no
    <Settings> or an unreadable number -- say nothing rather than guess --
    and for a number under 7, which someone chose."""
    settings = re.search(r"<Settings>(.*?)</Settings>", task_xml or "", re.S)
    if settings is None:
        return None
    found = re.search(r"<Priority>([^<]*)</Priority>", settings.group(1))
    try:
        priority = int(found.group(1)) if found else _BELOW_NORMAL_FROM
    except ValueError:
        return None
    if priority < _BELOW_NORMAL_FROM:
        return None
    return (f"it runs at below-normal priority ({priority}), which slows every test run "
            "the drain starts; re-run `aramid schedule install`")


# The command that turns a disabled task back on and changes nothing else --
# unlike a re-install, which re-renders the interval from the repo's config.
ENABLE_HINT = f"run `schtasks /change /tn {TASK_NAME} /enable`"


def task_disabled(task_xml: str) -> bool:
    """Whether the installed task's own <Settings> say <Enabled>false</Enabled>,
    which is what `schtasks /Change /DISABLE` and the Task Scheduler UI
    write. Only inside <Settings>: the XML `install` registers carries
    <Enabled>true</Enabled> in its <TimeTrigger>, so the first <Enabled> in
    the document is the trigger's and says nothing about the task. A task
    read back disabled on 2026-11-20 had no trigger <Enabled> at all. No
    other child of <Settings> holds an <Enabled> of its own."""
    settings = re.search(r"<Settings>(.*?)</Settings>", task_xml or "", re.S)
    return bool(settings and re.search(r"<Enabled>\s*false\s*</Enabled>",
                                       settings.group(1), re.I))


# ------------------------------------------------------------ POSIX (cron) ---
# The drain used to be installable on Windows only, which meant the scheduled
# red-team half of the product could not run on the platforms most servers and
# CI runners use. The gate was always cross-platform; only the scheduler was
# not.
#
# cron rather than launchd on macOS: one implementation covers both Linux and
# macOS, and `crontab` is present on both. launchd would be more native on
# macOS, and is the natural follow-up if per-user agent semantics are ever
# wanted.
#
# cron has no equivalent of Task Scheduler's StartWhenAvailable ("run as soon
# as possible after a missed start"). That is acceptable here because the drain
# sweep already self-heals a fully missed window -- see the module docstring.
CRON_MARKER = "# aramid-drain"


def render_cron_line(interpreter: Path, interval_hours: int) -> str:
    """One crontab line, tagged with CRON_MARKER so it can be found and
    replaced without touching anything else in the user's crontab.

    `*/N` in the HOUR field only means what you want for N <= 23; `0 */48 * * *`
    does not mean "every two days", it means "every hour divisible by 48",
    which never matches. Intervals of a day or more are therefore converted to
    a day-of-month step. A zero or negative interval would emit `*/0`, a cron
    syntax error, so it floors at 1.
    """
    hours = max(1, int(interval_hours))
    if hours >= 24:
        when = f"0 0 */{max(1, hours // 24)} * *"
    else:
        when = f"0 */{hours} * * *"
    # Two layers parse this, and shlex.quote only addresses the lower one.
    #
    # SHELL: cron hands the command to a shell, which splits on whitespace, so
    # an unquoted `/opt/my venv/bin/python3` runs `/opt/my` and the drain never
    # fires, reported nowhere the user is looking. shlex.quote leaves an
    # ordinary path completely untouched, so already-installed lines still
    # match what a fresh render produces.
    #
    # CRON: crontab(5) says the command runs "up to a newline or a % character".
    # An unescaped `%` is converted to a newline, and everything after the first
    # one is fed to the command as STDIN; `\%` is the escape. Quotes give no
    # protection at all here -- cron parses the line before any shell sees it --
    # so `/opt/py%3/bin/python` silently installed a TRUNCATED command whose
    # severed tail became stdin. Escaping after quoting is the right order:
    # cron unescapes first, then the shell parses what is left.
    text = str(interpreter)
    # A newline cannot be escaped at any layer -- a crontab line IS the unit of
    # the file. Rendering one anyway would append a second, UNMARKED line that
    # `strip_aramid_lines` could never remove, because CRON_MARKER goes with
    # whichever half it lands on. Refuse instead, the same call `_read_crontab`
    # makes: an aborted install is a message the user can act on.
    if "\n" in text or "\r" in text:
        raise ValueError(
            "aramid: schedule: refusing to install -- the interpreter path "
            f"contains a line break, which no crontab line can carry: {text!r}")
    command = shlex.quote(text).replace("%", "\\%")
    # `-P` for the same reason every hook shim carries it: `-m` puts the
    # CWD at sys.path[0], so an aramid.py wherever this happens to run
    # would be imported instead of the installed package. A scheduled
    # launch is the worst case of that -- it fires on a TIMER, with no
    # human present to notice. WHERE it fires from differs by scheduler,
    # and so does what `-P` is closing:
    #   cron     cwd is $HOME. Documented behaviour of Vixie-derived crons
    #            (the daemon chdirs to the owner's home before exec); NOT
    #            measured here, there is no cron on the development machine.
    #            $HOME is user-writable, so a hijack needs no privilege the
    #            account does not already have -- a live hole without `-P`.
    #   Windows  an empty <WorkingDirectory> in _XML_TEMPLATE resolves to
    #            C:/WINDOWS/system32. MEASURED 2026-08-26 by registering a
    #            task from that very template, running it, and reading
    #            os.getcwd(). Writing there needs admin, so on Windows `-P`
    #            is defence-in-depth, not the close of a live exposure.
    # Same flag on both; the comment splits because one sentence for two
    # platforms was wrong about one of them (interop rounds 126 and 127).
    return f"{when} {command} -P -m aramid drain --all  {CRON_MARKER}"


CRON_ENABLE_HINT = "uncomment its crontab line or re-run `aramid schedule install`"


def cron_state(crontab: str) -> str | None:
    """None when no line carries CRON_MARKER, "disabled" when every line
    that does is commented out (its first non-blank character is `#`), so
    cron runs none of them, else "enabled". Commenting the line out is how
    a crontab entry is switched off by hand, and it keeps the marker."""
    marked = [ln for ln in crontab.splitlines() if CRON_MARKER in ln]
    if not marked:
        return None
    return "disabled" if all(ln.lstrip().startswith("#") for ln in marked) else "enabled"


def strip_aramid_lines(text: str) -> str:
    """Drop only aramid's own marked lines. install/remove rewrite the user's
    ENTIRE crontab, so everything unmarked -- backups, certbot, @reboot jobs --
    must survive verbatim."""
    return "\n".join(ln for ln in text.splitlines() if CRON_MARKER not in ln)


# `crontab -l` exits non-zero for a user who simply has no crontab yet. Vixie
# cron, cronie, busybox and macOS all say so on stderr in these words.
_NO_CRONTAB = "no crontab for"


def _read_crontab() -> str:
    """The existing crontab, or "" when the user genuinely has none.

    Raises RuntimeError on any OTHER failure. That distinction is the whole
    point of this function: install and remove rewrite the user's ENTIRE
    crontab from whatever this returns, so treating a transient error as ""
    replaces every unrelated job -- backups, certbot, monitoring -- with
    aramid's single line. An aborted install is a message the user can act on;
    a destroyed crontab is not recoverable. When in doubt, refuse.
    """
    # S603 justification: `crontab` is found on PATH (`toolpath.program`) and
    # started by the absolute path it has there. Its location differs across
    # distributions and macOS (/usr/bin vs /bin), so a fixed one would be
    # wrong more often than it was right. argv is fixed here -- no external
    # input reaches it.
    cp = subprocess.run(toolpath.launchable(["crontab", "-l"]),  # noqa: S603
                        capture_output=True, text=True, errors="replace")
    if cp.returncode == 0:
        return cp.stdout
    err = (cp.stderr or "").strip()
    if _NO_CRONTAB in err.lower():
        return ""                       # genuinely empty: the first-install case
    # Includes rc != 0 with NOTHING on stderr. That is ambiguous, and the two
    # readings cost very different things, so it resolves to the recoverable
    # one.
    raise RuntimeError(f"`crontab -l` failed (exit {cp.returncode}): "
                       f"{err or 'no error output'}")


def _write_crontab(text: str) -> None:
    body = text.strip("\n")
    # S603 justification: as in _read_crontab -- fixed argv, the program
    # found on PATH. The crontab BODY arrives on stdin, never as an argument.
    cp = subprocess.run(toolpath.launchable(["crontab", "-"]),  # noqa: S603
                        input=(body + "\n") if body else "",
                        capture_output=True, text=True, errors="replace")
    if cp.returncode != 0:
        raise RuntimeError(f"crontab write failed: {cp.stderr.strip()}")


def _cron_schedule(root, action: str) -> int:
    if action == "status":
        state = cron_state(_read_crontab())
        if state == "disabled":
            print(f"aramid schedule: installed but DISABLED ({TASK_NAME}, cron) -- its "
                  "crontab line is commented out; uncomment it or re-run "
                  "`aramid schedule install`")
            return 0
        if state == "enabled":
            print(f"aramid schedule: installed ({TASK_NAME}, cron)")
            return 0
        print("aramid-drain: not installed")
        return 3

    remaining = strip_aramid_lines(_read_crontab())
    if action == "remove":
        _write_crontab(remaining)
        print(f"aramid schedule: remove ok ({TASK_NAME})")
        return 0

    cfg = config_mod.load_config(Path(root))
    hours = int(cfg.drain["interval_hours"])  # defaults.toml carries the 4
    line = render_cron_line(Path(sys.executable), hours)
    # Strip-then-append, so re-installing REPLACES aramid's entry instead of
    # accumulating a duplicate on every run.
    _write_crontab(f"{remaining}\n{line}" if remaining.strip() else line)
    print(f"aramid schedule: install ok ({TASK_NAME}, cron)")
    return 0


def cmd_schedule(root, action: str) -> int:
    if action not in ("install", "remove", "status"):
        print(f"aramid: schedule: unknown action {action!r}", file=sys.stderr)
        return 3
    if sys.platform != "win32":
        try:
            return _cron_schedule(root, action)
        except FileNotFoundError:
            print("aramid: schedule: `crontab` not found on PATH", file=sys.stderr)
            return 3
        except Exception as exc:
            print(f"aramid: schedule: engine error: {exc}", file=sys.stderr)
            return 3
    try:
        if action == "install":
            cfg = config_mod.load_config(Path(root))
            hours = int(cfg.drain["interval_hours"])  # defaults.toml carries the 4
            start = start_boundary(_installed_task_xml(), datetime.now(), hours)
            xml = render_task_xml(Path(sys.executable), hours, start)
            with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False,
                                             encoding="utf-16") as f:
                f.write(xml)
                xml_path = Path(f.name)
            try:
                # errors="replace" on all schtasks reads -- schtasks emits the
                # console/ANSI codepage, not UTF-8 (see drain._pid_alive).
                # S603 justification (all three schtasks calls in this block):
                # each argv comes from a module-local `_*_argv()` builder made
                # of fixed flags plus TASK_NAME (a constant) and a
                # tempfile-generated path aramid created itself. No shell, and
                # nothing external reaches argv. schtasks is started by its
                # absolute path (`toolpath.program`), as every program aramid
                # names by a bare word is (FN-47).
                cp = subprocess.run(toolpath.launchable(_create_argv(xml_path)),  # noqa: S603
                                    capture_output=True, text=True, errors="replace")
            finally:
                xml_path.unlink(missing_ok=True)
        elif action == "remove":
            cp = subprocess.run(toolpath.launchable(_delete_argv()),  # noqa: S603
                                capture_output=True, text=True, errors="replace")
        else:   # "status": cmd_schedule refused every other action above
            cp = subprocess.run(toolpath.launchable(_query_argv()),  # noqa: S603
                                capture_output=True, text=True, errors="replace")
            print(cp.stdout.strip() or "aramid-drain: not installed")
            return 0 if cp.returncode == 0 else 3
        if cp.returncode != 0:
            print(f"aramid: schedule {action} failed: {cp.stderr.strip()}", file=sys.stderr)
            return 3
        print(f"aramid schedule: {action} ok ({TASK_NAME})")
        return 0
    except Exception as exc:
        print(f"aramid: schedule: engine error: {exc}", file=sys.stderr)
        return 3
