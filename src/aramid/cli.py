"""cli -- top-level argparse dispatch tree. Each subcommand maps 1:1 to a
`aramid.commands.<name>.cmd_<name>` function; this module's only job is
argv parsing and translating parsed args into that function's positional/
keyword arguments, then returning its int exit code unchanged.

Any argparse parse failure -- unknown subcommand, missing required
argument, bad flag -- normally raises `SystemExit(2)`; that is intercepted
here and remapped to exit code 3 (design doc section 3's "engine or config
error" tier), so `python -m aramid bogus-command` and a genuinely crashed
engine report the same code, never a bare argparse 2. `-h`/`--help`
(`SystemExit(0)`) and `--version` are the only paths that exit 0 without
dispatching to a subcommand.

Every subcommand but `agent-hook` runs under the install lock. When aramid is
being updated, or was updated after this process loaded its code, the
subcommand is not run and the exit code is 4 (`install_lock.EXIT_UPDATED`).
"""
import argparse
import sys
from pathlib import Path

from aramid import __version__, install_lock, work_registry
from aramid.commands.agent_hook import cmd_agent_hook
from aramid.commands.autolearn_cmd import cmd_autolearn
from aramid.commands.arm import cmd_arm
from aramid.commands.check import cmd_check
from aramid.commands.doctor import cmd_doctor
from aramid.commands.drain import cmd_drain
from aramid.commands.fleet_cmd import cmd_fleet, cmd_fleet_deregister, cmd_notices
from aramid.commands.init import cmd_init
from aramid.commands.ledger_cmd import (
    cmd_ledger_consumers,
    cmd_ledger_filter,
    cmd_ledger_list,
    cmd_ledger_mark_not_a_secret,
    cmd_ledger_mark_rotated,
    cmd_ledger_mark_unreachable,
    cmd_ledger_reopen,
    cmd_ledger_resolve_args,
    cmd_ledger_show,
)
from aramid.commands.mutation_score import cmd_mutation_score
from aramid.commands.override import cmd_override
from aramid.commands.pack_cmd import cmd_pack_add, cmd_pack_compile, cmd_pack_list
from aramid.commands.rebaseline import cmd_rebaseline
from aramid.commands.resolvers import cmd_resolvers
from aramid.commands.schedule import cmd_schedule
from aramid.commands.status import cmd_status
from aramid.commands.triage_cmd import cmd_triage
from aramid.commands.uninstall import cmd_uninstall
from aramid.commands.update_rules import cmd_update_rules
from aramid.models import Gate


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aramid")
    p.add_argument("--version", action="store_true")
    sub = p.add_subparsers(dest="command")

    p_init = sub.add_parser("init", help="onboard a repo (write config, install hooks, baseline)")
    p_init.add_argument("path", nargs="?", default=".")
    p_init.add_argument("--discover", action="store_true",
                        help="onboard each git repository found up to 3 levels below path "
                             "(a directory that holds .git), each as its own repo")

    p_check = sub.add_parser("check", help="run the gate pipeline")
    # "all" runs every runner of both tiers (interop round 126 s4b, when ruff
    # ran only at pre-commit and so neither hook gate saw both halves; since
    # FN-32 pre-push runs ruff too). It skips the pre-push gate's own checks
    # (ratchet, TDD scan, red-first proof, ledger gates): it never ratchets,
    # and no shim invokes it.
    p_check.add_argument("--gate", choices=["pre-commit", "pre-push", "all"], default="pre-commit")
    mode = p_check.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true")
    mode.add_argument("--range", action="store_true")
    mode.add_argument("--all", action="store_true")
    p_check.add_argument("--strict", action="store_true",
                         help="CI mode: exit 1 where the run would exit 2 (a tool "
                              "degraded); 3 already fails and passes through")
    p_check.add_argument("--json", action="store_true")
    p_check.add_argument("--accept-degraded", action="store_true")
    p_check.add_argument("--no-record", action="store_true", dest="no_record",
                         help="run against a snapshot of the ledger; write nothing to .aramid/ledger.db")
    p_check.add_argument("--reason", default=None)

    p_doctor = sub.add_parser("doctor", help="probe/repair the toolchain")
    p_doctor.add_argument("--fix", action="store_true")

    sub.add_parser("status", help="report ledger/config state")

    p_res = sub.add_parser("resolvers",
                           help="grade each auto-resolver on what it SAW, not "
                                "only on what it cleared (finds resolvers that "
                                "silently stopped firing)")
    p_res.add_argument("--json", action="store_true")

    p_fleet = sub.add_parser("fleet",
                             help="fleet health across every registered repo and the "
                                  "1.0 readiness verdict (machine-level); "
                                  "`fleet deregister <path|name>` removes one repo from it")
    p_fleet.add_argument("--json", action="store_true")
    fleet_sub = p_fleet.add_subparsers(dest="fleet_command")
    p_fleet_dereg = fleet_sub.add_parser(
        "deregister",
        help="remove one repo from ~/.aramid/repos.toml (keeps a backup; its hooks, "
             "aramid.toml and ledger are untouched; works on a path that no longer exists)")
    p_fleet_dereg.add_argument("target", help="the repo's path, or its name as `aramid fleet` prints it")

    p_notices = sub.add_parser("notices",
                               help="aramid's own notices: list (default), show <id>, "
                                    "ack <id> (an ack anywhere silences it everywhere)")
    notices_sub = p_notices.add_subparsers(dest="notices_command")
    notices_sub.add_parser("list")
    p_nshow = notices_sub.add_parser("show")
    p_nshow.add_argument("id")
    p_nack = notices_sub.add_parser("ack")
    p_nack.add_argument("id")

    p_handover = sub.add_parser("handover",
                                help="session handover for restarts: write (stdin or --file),"
                                     " show, done (archives it)")
    handover_sub = p_handover.add_subparsers(dest="handover_command")
    p_hw = handover_sub.add_parser("write")
    p_hw.add_argument("--file", default=None, help="read the body from FILE ('-' = stdin)")
    p_hw.add_argument("--author", default=None)
    p_hw.add_argument("--replace", action="store_true",
                      help="archive a pending handover and write this one")
    handover_sub.add_parser("show")
    handover_sub.add_parser("done")

    p_ms = sub.add_parser("mutation-score",
                          help="advisory per-function mutation-score + regression report")
    p_ms.add_argument("--json", action="store_true")

    p_triage = sub.add_parser("triage", help="score a commit (or range) and enqueue if risky")
    p_triage.add_argument("rev", nargs="?", default="HEAD")
    p_triage.add_argument("--budget", type=float, default=None,
                          help="wall-clock watchdog in seconds; on expiry triage "
                               "self-kills with exit 3 (used by the post-commit shim)")
    p_triage.add_argument("--queue-carried", action="store_true",
                          help="queue the under-threshold commits carried at HEAD now, "
                               "without scoring anything (before a release tag)")

    p_drain = sub.add_parser(
        "drain", help="sweep registered repos, pop queued items, consume",
        description=("Sweep the registered repos for new commits, pop one queued item per "
                     "repo (most-deferred first, then highest score) and run every consumer "
                     "on it, under one drain-wide wall-clock budget checked between items. "
                     "An item left behind on the budget is recorded as deferred in its own "
                     "repo's ledger and opened first next time. Every drain except --dry-run, queue or no "
                     "queue, ends by recomputing the machine-level 1.0 readiness verdict "
                     "from the rows that exist, so `drain --repo .` on an empty queue is "
                     "how a repo turns green in `status` before the scheduled run."),
        # Round 177 asked what exit 2 meant because this said nothing.
        epilog=("exit codes: 0 every popped item fully consumed; 2 a consumer degraded or "
                "raised, or a repo could not be probed (the rest completed); 3 engine "
                "error -- another drain holds the lock, the registry is unusable, or "
                "[drain].cpu_cores is set and cannot be applied; 4 aramid was updated, "
                "or is being updated, as the drain started: nothing was drained, run it "
                "again."))
    drain_scope = p_drain.add_mutually_exclusive_group()
    drain_scope.add_argument("--all", action="store_true", help="drain every registered repo")
    drain_scope.add_argument("--repo", default=None, help="drain a single repo (default: .)")
    p_drain.add_argument("--dry-run", action="store_true")
    p_drain.add_argument("--max-items", type=int, default=None)

    p_ledger = sub.add_parser("ledger", help="query the findings ledger")
    ledger_sub = p_ledger.add_subparsers(dest="ledger_command")
    ledger_sub.add_parser("list")
    p_show = ledger_sub.add_parser("show")
    p_show.add_argument("id")
    p_filter = ledger_sub.add_parser("filter")
    p_filter.add_argument("--tool")
    p_filter.add_argument("--rule")
    p_filter.add_argument("--status",
                          help="ledger status; hyphens and case accepted (e.g. "
                               "pending-retest); an unknown value is refused")
    p_filter.add_argument("--severity",
                          help="info, low, medium, high or critical; case accepted")
    p_filter.add_argument("--json", action="store_true")
    p_consumers = ledger_sub.add_parser(
        "consumers", help="the drain's consumer runs, newest first")
    p_consumers.add_argument("--consumer", help="exact consumer name, e.g. js_mutation")
    p_consumers.add_argument("--last", type=int, help="keep only the newest N rows")
    p_consumers.add_argument("--json", action="store_true")
    p_rotated = ledger_sub.add_parser("mark-rotated")
    p_rotated.add_argument("id")
    p_rotated.add_argument("--reason", required=True)
    p_nas = ledger_sub.add_parser("mark-not-a-secret")
    p_nas.add_argument("id")
    p_nas.add_argument("--reason", required=True)
    p_unreachable = ledger_sub.add_parser("mark-unreachable")
    p_unreachable.add_argument("id")
    p_unreachable.add_argument("--reason", required=True)
    p_reopen = ledger_sub.add_parser(
        "reopen", help="take back a `resolve --fixed` close made without red proof")
    p_reopen.add_argument("id", help="the finding id")
    p_reopen.add_argument("--reason", required=True)
    p_resolve = ledger_sub.add_parser("resolve")
    p_resolve.add_argument("id", nargs="+", help="one or more finding ids")
    p_resolve.add_argument("--out-of-scope", action="store_true", dest="out_of_scope",
                           help="the finding's runner still runs here but no longer "
                                "examines this path (its file scope narrowed)")
    p_resolve.add_argument("--fixed", metavar="COMMIT",
                           help="close ONE open llm-review finding as fixed by this "
                                "commit; needs --test")
    p_resolve.add_argument("--test", metavar="COMMAND",
                           help="with --fixed: the command that runs the test proving "
                                "the fix; it must exit 0 at HEAD")
    p_resolve.add_argument("--red-proof", action="store_true", dest="red_proof",
                           help="with --fixed: also back the commit out in a throwaway "
                                "worktree and require the test to fail there")
    p_resolve.add_argument("--back-out", metavar="PATH", action="append", dest="back_out",
                           help="with --red-proof: a file the fix commit ADDED that is "
                                "the fix (a migration, a new module), taken away with "
                                "it -- added files stay otherwise; repeatable")
    p_resolve.add_argument("--reason", required=True)

    p_override = sub.add_parser("override", help="suppress a WARN finding (ledger-logged)")
    p_override.add_argument("id")
    p_override.add_argument("--reason", required=True)

    p_pack = sub.add_parser("pack", help="manage the regression attack pack")
    pack_sub = p_pack.add_subparsers(dest="pack_command")
    pack_sub.add_parser("list")
    p_pack_add = pack_sub.add_parser("add")
    p_pack_add.add_argument("id")
    pack_sub.add_parser("compile")

    p_autolearn = sub.add_parser("autolearn",
                                 help="learned model-selection report (--rebuild: replay registry ledgers)")
    p_autolearn.add_argument("--rebuild", action="store_true")

    p_arm = sub.add_parser("arm", help="end a WARN-only bake (semgrep default, --llm for the LLM reviewer, --autolearn for learned uplift, --tdd for code-without-test findings, --mutation for surviving-mutant findings, --mutation-score for score-regression transitions, --red-proof for never-red test findings, --shadow for a repo-root file that hijacks `python -m aramid`, --agent for the agent pre-tool-use bypass rejector)")
    arm_which = p_arm.add_mutually_exclusive_group()
    arm_which.add_argument("--llm", action="store_true")
    arm_which.add_argument("--autolearn", action="store_true")
    arm_which.add_argument("--tdd", action="store_true")
    arm_which.add_argument("--mutation", action="store_true")
    arm_which.add_argument("--mutation-score", action="store_true")
    arm_which.add_argument("--red-proof", action="store_true")
    arm_which.add_argument("--shadow", action="store_true")
    arm_which.add_argument("--agent", action="store_true")
    sub.add_parser("update-rules", help="refresh the vendored semgrep ruleset")

    p_uninstall = sub.add_parser("uninstall", help="reverse init")
    p_uninstall.add_argument("path", nargs="?", default=".")

    p_schedule = sub.add_parser("schedule",
                                help="register/remove/query the scheduled drain job (a Task "
                                     "Scheduler task on Windows, a marked crontab line elsewhere)")
    p_schedule.add_argument("action", choices=["install", "remove", "status"])

    p_hooks = sub.add_parser("hooks",
                             help="manage the machine-wide git hook template (seeds NEW clones/inits; "
                                  "the shims no-op in repos without an aramid.toml)")
    p_hooks.add_argument("action", choices=["install", "remove", "status"])

    p_rebaseline = sub.add_parser("rebaseline",
                                  help="re-snapshot current findings as the ratchet baseline (after a fingerprint-affecting upgrade)")
    p_rebaseline.add_argument("path", nargs="?", default=".")
    p_rebaseline.add_argument("--yes", action="store_true",
                              help="required: confirms discarding current ratchet grandfathering")

    p_agent_hook = sub.add_parser(
        "agent-hook",
        help="agent-harness hook endpoint (Claude Code): session-start "
             "prints live gate posture for the session's context; "
             "pre-tool-use screens git commands for hook-bypass flags "
             "(advisory while baking, deny when armed); release-check "
             "looks for a newer release in the background when a session "
             "opens and prints a line only if there is news; any other "
             "event is a silent no-op")
    # Deliberately NOT choices=[...]: an event name from a newer template
    # must no-op (exit 0), never die in argparse -- fail-open.
    p_agent_hook.add_argument("event")
    # Tolerate (and ignore) trailing args: an OLDER deployed aramid must
    # no-op on a NEWER template's command line, never die in argparse --
    # fail-open one token past the event name too. nargs="*" only absorbs
    # trailing positionals -- argparse still rejects an unrecognized
    # OPTION string (e.g. `--future-flag`) regardless, so REMAINDER is
    # used instead: it swallows every token after `event`, flags included.
    p_agent_hook.add_argument("rest", nargs=argparse.REMAINDER)

    return p


def _check_mode(args: argparse.Namespace) -> str:
    if args.all:
        return "all"
    if args.range:
        return "range"
    if args.staged:
        return "staged"
    if args.gate == "all":
        return "all"                # a gate that exists to see everything scans everything
    return "staged" if args.gate == "pre-commit" else "range"


def _force_utf8_on_redirect() -> None:
    """Make REDIRECTED output valid UTF-8 regardless of the locale encoding.

    Windows picks the ANSI code page (cp1252 here, measured) for a stdout that
    is a pipe or a file rather than a console. Any non-ASCII character then
    goes out as a legacy single byte -- U+2014 as 0x97 -- which is not valid
    UTF-8 in any position, so a consumer doing the obvious `decode("utf-8")`
    gets an exception or replacement characters. That is how round 64 item 5b
    reached us: a downstream repo's audit script mis-parsed a redirected
    `ledger filter`.

    Findings carry tool-authored text -- semgrep messages, code snippets, file
    paths -- so non-ASCII arrives from outside this codebase and cannot be
    fixed by keeping our own strings ASCII. The encoding of the STREAM is the
    only place to fix it once.

    Deliberately only when the stream is NOT a tty: a console already renders
    correctly through its own code page, and reconfiguring it can break that.
    An explicit PYTHONIOENCODING is overridden on purpose -- redirected output
    is machine-facing, and a stable UTF-8 contract is worth more than honouring
    a setting whose only reachable effect here is to emit undecodable bytes.

    Never raises: a stream that has been replaced (pytest capture, a
    non-TextIOWrapper) simply keeps whatever encoding it has.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError, OSError):
            pass


# Commands that do not take the cwd as their repo: a path argument (`init`,
# `uninstall`, `rebaseline`), a rule of their own (`handover` and
# `agent-hook` resolve `gitutil.armed_root`, and a hook's stderr is not the
# place for the line below), or no repo at all (`fleet`, `hooks`).
_OWN_ROOT_COMMANDS = frozenset({"init", "uninstall", "rebaseline", "handover",
                                "agent-hook", "fleet", "hooks"})


def _repo_root_of(cwd: Path) -> Path:
    """The repository root when `cwd` is below an armed one, else `cwd`
    (interop round 333, operator 2026-11-24). Run from bytes-web's
    `crm-api-worker/`, `aramid doctor` read no `aramid.toml`, so the
    BLOCK-tier tests gate had nothing to run, and the run kept a second,
    disagreeing ledger there. It says so on stderr, naming a config or
    ledger of the subdirectory's own that is now left unused."""
    from aramid import gitutil
    top = gitutil.gated_top(cwd)
    if top is None:
        return cwd
    from aramid.handover import printable_line

    def shown(p: Path) -> str:
        return printable_line(str(p))  # one line; backslashes kept

    own =[name for name, there in (("aramid.toml", (cwd / "aramid.toml").is_file()),
                                    (".aramid/", (cwd / ".aramid").is_dir())) if there]
    line = (f"aramid: working on the repository root {shown(top)}, not {shown(cwd)}:"
            " a repository has one aramid config and one ledger, at its root")
    if own:
        line += (f"; this directory's own {' and '.join(own)}"
                 f" {'are' if len(own) > 1 else 'is'} not used")
    print(line, file=sys.stderr)
    return top


def _guarded(command: str) -> bool:
    """Does this command hold the install lock? The one place that decides, so
    a new command does without being added here. An agent hook does not: it runs
    before every tool call and must stay fast."""
    return command != "agent-hook"


def main(argv: list[str] | None = None) -> int:
    _force_utf8_on_redirect()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else 1
        return 0 if code == 0 else 3

    if args.version:
        print(f"aramid {__version__}")
        return 0

    if args.command is None:
        print("aramid: no command", file=sys.stderr)
        return 3

    if not _guarded(args.command):
        return _dispatch(args, Path.cwd())
    try:
        with install_lock.guard(args.command):
            root = Path.cwd()
            if args.command not in _OWN_ROOT_COMMANDS:
                root = _repo_root_of(root)
            with work_registry.running(args.command, root, lock=install_lock.registry_lock()):
                return _dispatch(args, root)
    except install_lock.Refused as exc:
        print(f"aramid: {install_lock.cli_message(exc)}", file=sys.stderr)
        return install_lock.EXIT_UPDATED


def _dispatch(args: argparse.Namespace, root: Path) -> int:
    if args.command == "init":
        return cmd_init(Path(args.path), discover=args.discover)

    if args.command == "check":
        gate = Gate(args.gate)
        accept_degraded = (args.reason or "no reason given") if args.accept_degraded else None
        # Passed only when asked, so every existing caller and test double of
        # `cmd_check` keeps its signature.
        extra = {"record": False} if getattr(args, "no_record", False) else {}
        return cmd_check(root, gate, _check_mode(args), strict=args.strict,
                          as_json=args.json, accept_degraded=accept_degraded, **extra)

    if args.command == "doctor":
        return cmd_doctor(root, fix=args.fix)

    if args.command == "status":
        return cmd_status(root)

    if args.command == "agent-hook":
        return cmd_agent_hook(args.event, root)

    if args.command == "resolvers":
        return cmd_resolvers(root, as_json=args.json)

    if args.command == "fleet":
        if getattr(args, "fleet_command", None) == "deregister":
            return cmd_fleet_deregister(args.target)
        return cmd_fleet(as_json=args.json)

    if args.command == "notices":
        return cmd_notices(args.notices_command or "list", getattr(args, "id", None), root)

    if args.command == "handover":
        from aramid import gitutil
        from aramid.commands.handover_cmd import cmd_handover
        # The root the SessionStart hook and MCP read, by the one rule all
        # three share (`gitutil.armed_root`, FN-30): the git root, and only
        # where `aramid init` ran. From a subdirectory a cwd root would write
        # a file nothing delivers, and in a repo aramid never gitignored it
        # would leave a committable `.aramid/handover.json`.
        repo = gitutil.armed_root(root)
        if repo is None:
            print("aramid: handover: not in an aramid-armed repo (run it inside a repo"
                  " where aramid init has run)", file=sys.stderr)
            return 2
        return cmd_handover(args.handover_command or "show", repo,
                            file=getattr(args, "file", None),
                            author=getattr(args, "author", None),
                            replace=getattr(args, "replace", False))

    if args.command == "mutation-score":
        return cmd_mutation_score(root, as_json=args.json)

    if args.command == "triage":
        return cmd_triage(root, args.rev, budget=args.budget,
                          queue_carried=args.queue_carried)

    if args.command == "drain":
        targets = [] if args.all else ([args.repo] if args.repo else [str(root)])
        return cmd_drain(targets, dry_run=args.dry_run, max_items=args.max_items)

    if args.command == "ledger":
        if args.ledger_command == "list":
            return cmd_ledger_list(root)
        if args.ledger_command == "show":
            return cmd_ledger_show(root, args.id)
        if args.ledger_command == "filter":
            return cmd_ledger_filter(root, tool=args.tool, rule=args.rule,
                                      status=args.status, severity=args.severity,
                                      as_json=args.json)
        if args.ledger_command == "consumers":
            return cmd_ledger_consumers(root, consumer=args.consumer, last=args.last,
                                         as_json=args.json)
        if args.ledger_command == "mark-rotated":
            return cmd_ledger_mark_rotated(root, args.id, args.reason)
        if args.ledger_command == "mark-not-a-secret":
            return cmd_ledger_mark_not_a_secret(root, args.id, args.reason)
        if args.ledger_command == "mark-unreachable":
            return cmd_ledger_mark_unreachable(root, args.id, args.reason)
        if args.ledger_command == "resolve":
            # Several ids per launch for --out-of-scope (interop round 155 s4:
            # 683 one-at-a-time took ~11 min). Every id is attempted -- a
            # refusal on one must not stop the rest -- and the exit is the
            # worst of them. --fixed takes one id (FN-36).
            return cmd_ledger_resolve_args(root, args.id, out_of_scope=args.out_of_scope,
                                           fixed=args.fixed, test=args.test,
                                           red_proof=args.red_proof, reason=args.reason,
                                           back_out=args.back_out)
        if args.ledger_command == "reopen":
            return cmd_ledger_reopen(root, args.id, args.reason)
        print("aramid: ledger: a subcommand is required "
              "(list|show|filter|consumers|mark-rotated|mark-not-a-secret|mark-unreachable|"
              "resolve|reopen)",
              file=sys.stderr)
        return 3

    if args.command == "override":
        return cmd_override(root, args.id, args.reason)

    if args.command == "pack":
        if args.pack_command == "list":
            return cmd_pack_list(root)
        if args.pack_command == "add":
            return cmd_pack_add(root, args.id)
        if args.pack_command == "compile":
            return cmd_pack_compile(root)
        print("aramid: pack: a subcommand is required (list|add|compile)",
              file=sys.stderr)
        return 3

    if args.command == "autolearn":
        return cmd_autolearn(root, rebuild=args.rebuild)

    if args.command == "arm":
        return cmd_arm(root, llm=args.llm, autolearn=args.autolearn,
                       tdd=args.tdd, mutation=args.mutation,
                       mutation_score=args.mutation_score,
                       red_proof=args.red_proof, shadow=args.shadow, agent=args.agent)

    if args.command == "update-rules":
        return cmd_update_rules(root)

    if args.command == "uninstall":
        return cmd_uninstall(Path(args.path))

    if args.command == "schedule":
        return cmd_schedule(root, args.action)

    if args.command == "hooks":
        from aramid.commands.hooks_template import cmd_hooks
        return cmd_hooks(args.action)

    if args.command == "rebaseline":
        return cmd_rebaseline(Path(args.path), yes=args.yes)

    print(f"aramid: unknown command: {args.command}", file=sys.stderr)
    return 3
