"""evidenced_close -- the proof behind `aramid ledger resolve --fixed` (FN-36).

An llm-review finding closes by itself only when its evidence quote leaves
its file (`review.auto_resolve_llm`). A fix that guards the path to the
quoted line, or lands in a caller, leaves the quote where it was, so the
finding stays open although it is fixed. This module runs the evidence
offered for such a fix: a test command that passes at HEAD and, when red
proof is asked for, fails once the fixing commit is backed out.

Nothing here reads or writes the ledger. `commands.ledger_cmd` decides
which finding may be closed and records the event; this module only answers
"does the command pass" and "does it fail without the fix", and raises
`Refused` with the operator's line when it cannot say yes.

RED PROOF, AND WHY IT HAS A CONTROL. The run without the fix happens in a
throwaway worktree, and a command can fail there for reasons that say
nothing about the fix: the test file is not committed, dependencies are not
installed in a fresh checkout, the selector matches nothing. Exit codes
cannot tell those apart across runners (pytest, vitest and go test each
number them differently). So the same worktree is used twice:

  1. checked out at HEAD, the command must exit 0 -- the control;
  2. the fixing commit is backed out (`git revert --no-commit`), and the
     command must now exit non-zero.

The only difference between the two runs is what that one commit changed,
so a failure in the second is a failure for want of the fix. Commits after
the fix stay. If one of them changed the fix's own lines again, git cannot
back the fix out of that file. In a file that stays at HEAD anyway (next
section) that is no obstacle: the conflict is undone with everything else
the back-out did to it. Anywhere else it leaves no tree to run the test
on, and the proof moves to the fix commit (last section).

WHAT STAYS AT HEAD WHEN THE FIX IS BACKED OUT, and why each:

  - test files the commit touched (`_is_test_path`) -- a test written with
    the fix has to exist to be run against the tree without it;
  - files the command names -- a test in a file no naming rule recognises
    is still the file under test. Except the finding's own file when the
    commit modified or deleted it (channel round 366): a checker run as
    `check.py .github/workflows/publish.yml` names the code it checks, and
    kept at HEAD that file held the fix in the tree "without" it;
  - files the commit ADDED -- taking one away fails the command when it is
    test support (a helper, a fixture), and that failure would read as red.
    The cost is a fix that lands as a new file (a migration a harness
    replays): the tree without the fix still holds it. So the default is
    the safe side of the trade, and `--back-out <path>` (through MCP,
    `back_out`) takes a file the commit added away all the same, by name,
    recorded on the event (interop round 340, item 2). A refusal that could
    have been answered that way names the added files that stayed.

HOOKS. `git worktree add` runs the repo's `post-checkout` hook, as it does
for every worktree aramid builds, and it runs before the control, so both
runs see whatever it did. Every other git call is made with an empty
directory as the hooks path (`_git`), so nothing but the back-out separates
the two runs in a worktree. That is more than the checkouts of paths. Measured
2026-10-11 with every hook name planted (git 2.53): `git revert
--no-commit` makes no commit and still runs `post-index-change` and
`reference-transaction`, between the two runs. (This section said it runs
no hook. The probe of 2026-10-10 had planted eight hook names, and these
two were not among them.) A close through MCP makes the worktree itself
with hooks off too (`_worktree`), so no git call of that route runs a hook
(`selected_command` says what that holds and what it does not).

WHAT IT STILL CANNOT TELL, two things:

  - test support that the fixing commit MODIFIED, outside every recognised
    test location and not named in the command, is backed out with the fix.
    A failure caused by that reads as red;
  - HEAD with one commit taken out is a tree nobody committed. When a later
    commit uses something the fix introduced, the command fails there
    because the tree no longer fits together, and that reads as red too. It
    shows the test needs the commit, which is less than showing it detects
    the bug.

WHEN THE FIX CAN NO LONGER BE BACKED OUT OF HEAD. `git revert` takes the
whole commit, so one later change that overlaps it in any backed-out file
stops the back-out, and a CHANGELOG or a guide counts there like source.
Red proof is then shown where the fix was made, in a second worktree:

  1. checked out at the fix commit, with the files the command names
     brought in as HEAD has them -- the test on offer is the one at HEAD,
     and it may have been written after the fix. The command must exit 0:
     the control;
  2. the paths that would have been backed out are put back as the
     commit's parent has them (`git checkout <parent> -- <paths>`: no
     merge, so nothing can conflict), and the command must exit non-zero.

That is a different claim, and the event says which one was shown
(`red_proof.at`, "head" or "commit"): the test caught the bug in the code
as it stood when the fix was made. It says nothing of the commits since;
that the test passes at HEAD is the other half, checked first either way.
A test that does not run against the older code -- it uses something a
later commit brought -- fails the control. When the fix commit holds the
named test files too, in another version, that version is then the control
and the test (channel round 352; operator decision 2026-11-25), and the
event says so (`red_proof.test_from`, "commit"). That is weaker again: the
test that was red without the fix is the one of that name as it was then,
and the one at HEAD is only known to pass. Without such a version, or when
it fails the control as well, the close is refused with the file in
conflict named. The first limit above holds here as well.
Replayed on this repo's own month-old case: refused at HEAD 2026-10-10,
closed at the fix commit 2026-10-11 (spec section 9).
"""
import contextlib
import os
import posixpath
import re
import shlex
import shutil
import sys
import tempfile
import tomllib
from pathlib import Path

from aramid import gitutil
from aramid.consumers import js_mutation
from aramid.runners import tests as tests_runner
from aramid.runners.base import RunnerResult, ToolState, run_subprocess, worktree_import_env

# `git checkout <rev> -- <paths>` is given this many paths at a time: one
# call per path is slow on a wide commit, and one call for all of them can
# pass Windows' command-line limit.
_CHECKOUT_CHUNK = 100


# The punctuation a test selector may hold, besides ASCII letters and digits
# (`selected_command`). A backslash is let in for the path alone, where it is
# rewritten to a forward slash before anything else looks at it.
_SELECTOR_PUNCT = frozenset("_./\\[]:@+-")


class Refused(Exception):
    """The close cannot be recorded. `str(exc)` completes the sentence
    "aramid: ledger resolve: ..." and says what to do instead."""


class _Passes(Refused):
    """The test also passed without the fix. `red_proof` adds which files the
    fix added stayed at HEAD, and how to take one away (`--back-out`)."""


def split_command(test: str | None) -> list[str]:
    """`--test` as the argv the event records, split POSIX-style like a
    string `[tests].command` (`runners.tests._argv`): quotes group, and a
    Windows path wants forward slashes.

    It runs as ONE program with no shell, so an operator outside quotes is
    refused (interop round 340, operator decision 2026-11-22): `a && b` ran
    `a` with `&&` and `b` as its arguments -- vitest took them as file
    filters and ran the whole suite -- `b` never ran, and the event recorded
    the whole string as if it had. Inside quotes the same characters are the
    argument's own text (a vitest `-t` pattern is a regex)."""
    try:
        argv = shlex.split(test or "")
    except ValueError as exc:
        raise Refused(f"--test does not parse as a command ({exc})") from None
    if not argv:
        raise Refused("--test is required with --fixed -- the command that runs the "
                      "test proving the fix, e.g. --test \"python -m pytest "
                      "tests/test_x.py::test_y\"")
    op = tests_runner.unquoted_operator(test or "")
    if op is not None:
        raise Refused(f"--test runs one program without a shell, so `{op}` would reach "
                      f"it as an argument -- give one command, or put the steps in a "
                      f"script and name that")
    return argv


def run_timeout(cfg) -> float:
    """`[tests].timeout_s`, the bound on each run of the command. Read as
    the gate reads it (`pipeline` guards a `tests` that is not a table the
    same way; `runners.tests._timeout` applies the same default). A value
    the config loader has already called wrong -- text, a boolean, zero or
    less -- is the default, not a crash and not a run that cannot finish."""
    tests_cfg = cfg.tests if isinstance(cfg.tests, dict) else {}
    configured = tests_cfg.get("timeout_s")
    if isinstance(configured, bool) or not isinstance(configured, (int, float)) \
            or configured <= 0:
        return tests_runner.TIMEOUT_S
    return float(configured)


def _is_test_path(rel: str) -> bool:
    """Both shapes aramid already knows: pytest's (`gitutil.is_test_file`)
    and the JS one the js_mutation consumer uses (`*.test.*`, `*.spec.*`,
    `__tests__/`)."""
    return gitutil.is_test_file(rel) or js_mutation._is_test_file(rel)


def _is_test_support(rel: str) -> bool:
    """A test path, or a `conftest.py` anywhere -- pytest loads one from the
    repo root, which `_is_test_path` does not count. What `--back-out` must
    not take away (finding 49124609a4b7): red proof counts any non-zero exit
    as red, so a run that lost its conftest or helper fails on an import or
    fixture error and reads as the missing fix."""
    return _is_test_path(rel) or rel == "conftest.py" or rel.endswith("/conftest.py")


# pytest's exits for a run in which the test never ran (interop round 335
# item 3; operator decision 2026-11-23). Red proof reads any other non-zero
# exit as red, 2 included: a collection error -- the test imports what the
# fix added -- says the test needs the commit (the user guide's limits).
_PYTEST_DID_NOT_RUN = {4: "a test or file the command names was not found",
                       5: "no tests were collected"}
_PYTEST_NAMES = frozenset({"pytest", "py.test"})
# Launchers whose `run <program>` starts the program named after them.
_RUN_LAUNCHERS = frozenset({"uv", "poetry", "pipenv", "pdm", "hatch", "rye"})


def _program(token: str) -> str:
    return token.replace("\\", "/").split("/")[-1].lower().removesuffix(".exe")


def runs_pytest(argv) -> bool:
    """Whether the test command's program is pytest: `pytest` or `py.test`
    by any path, the same after `uv run` and its like, or `-m pytest`. The
    program is read, not any word: `vitest -t pytest` is not pytest."""
    if not argv:
        return False
    first = _program(argv[0])
    if first in _PYTEST_NAMES:
        return True
    if first in _RUN_LAUNCHERS and argv[1:2] == ["run"] and len(argv) > 2 \
            and _program(argv[2]) in _PYTEST_NAMES:
        return True
    if "-m" in argv:
        at = argv.index("-m")
        return argv[at + 1:at + 2] == ["pytest"]
    return False


def _refuse_if_it_did_not_run(argv: list[str], rc: int, commit: str, where: str) -> None:
    """Refuse a run without the fix that pytest says never ran the test:
    measured 2026-11-23, a test the fix added to a file it modified, outside
    every test location, selected with -k -- backed out with the fix, pytest
    collected nothing (exit 5), and that had read as red."""
    why = _PYTEST_DID_NOT_RUN.get(rc)
    if why and runs_pytest(argv):
        raise Refused(f"red proof could not be shown: {where} pytest exited {rc} ({why}) -- "
                      f"the test did not run there, so it proves nothing. If {commit[:12]} "
                      f"changed the file the test is in, name that file in the command: red "
                      f"proof then runs it as HEAD has it")


def _named_paths(argv: list[str]) -> set[str]:
    """Every argv token as the repo-relative path it would name: a pytest
    node id loses its `::test` part, a leading `./` goes, separators are
    forward. Most tokens name nothing; only an exact match with a path the
    commit changed is ever used."""
    return {token.split("::")[0].replace("\\", "/").removeprefix("./") for token in argv}


def _said(cp) -> str:
    """The first line git printed when it refused, short enough to quote."""
    lines = (cp.stderr or "").strip().splitlines()
    return lines[0][:200] if lines else ""


def _git(cwd: Path, no_hooks: Path, *args):
    """git in `cwd` with `no_hooks`, an empty directory, as its hooks path:
    the call runs no hook of the repo (see HOOKS in the module docstring)."""
    return gitutil._run(cwd, "-c", f"core.hooksPath={no_hooks}", *args)


def _within(base: Path, file: Path) -> Path | None:
    """`file` as a path from `base` when it lies under that directory, None
    when it does not. Asked of the file system, not of the two spellings:
    each directory above the file is asked whether it IS `base`
    (`samefile`). Case, a short name, a `\\\\?\\` prefix or a link above
    `base` then make no difference, and no link below `base` is followed
    that `file` does not already name."""
    for parent in file.parents:
        with contextlib.suppress(OSError):
            if os.path.samefile(parent, base):
                return file.relative_to(parent)
    return None


def _name_at_head(root: Path, spelled: str, started: str, held: set[str]) -> str | None:
    """The file of `held` that a program taken from the repo stands for, or
    None when HEAD holds none. Asked by every name the command's spelling
    can start: the spelling itself (`tools/../tools/run` is `tools/run`, and
    so is `Tools/Run`, because Windows and macOS open that file under
    either) and, on Windows, the spelling with each extension of PATHEXT.
    All of them, not only the one that was found: with HEAD's `tools/run.cmd`
    missing from a checkout, an untracked `tools/run.bat` in the working
    tree is the file found, and it is found before `.cmd` (the review of
    536ae03). And asked by the file that would be started, wherever a link
    in the working tree leads to it."""
    written = posixpath.normpath(spelled.replace("\\", "/"))
    names = {(written + ext).casefold()
             for ext in ("", *tests_runner._program_extensions())}
    inside = _within(root, Path(started).resolve())
    if inside is not None:
        names.add(inside.as_posix().casefold())
    return next((name for name in sorted(held) if name.casefold() in names), None)


def _from_the_root(argv: list[str], root: Path) -> list[str]:
    """`argv` with a program that is named by a whole path INTO the repo
    named from its root instead (`./tools/run`), so that it is anchored like
    any other program of the repo. Any other argv is returned as it is.

    The path is read as it is written, before any link in it is followed.
    A directory of the working tree may be a link somebody made there, and
    followed, the path reads as one that leaves the repo and is started as
    written (the review of 536ae03). Every path with a drive or a root is
    read this way, not only what pathlib calls absolute: on Windows
    `\\dir\\repo\\tools\\run` has no drive and is not absolute, and joined to
    a checkout on the same drive it names the working tree's file. A path
    that only a link brings into the repo is read by where it leads."""
    written = Path(argv[0])
    if not written.anchor:
        return argv
    inside = _within(root, written) or _within(root, written.resolve())
    if inside is None:
        return argv
    return ["./" + inside.as_posix(), *argv[1:]]


def _run(argv: list[str], root: Path, cwd: Path, timeout_s: float, env=None,
         held: set[str] | None = None):
    """One run of the command. A program it names by a relative path is
    anchored against the REPO root, not the cwd, so `.venv/Scripts/python`
    names the same interpreter in the worktree as in the repo (a worktree
    has no virtualenv). A relative path that names no file there is not
    found: handed on, it would be looked up from the directory aramid's own
    process was started in, which is nothing the command said.

    A close through MCP gives `held`, the files HEAD holds. That route does
    not ask for a clean tree, so at the repo root a tracked `tools/test.sh`
    may hold an edit nobody committed, and anchored there it would run as
    its caller left it (the review of 3697181). With `held` the checkout is
    asked first, and its answer counts only when the file found lies inside
    the checkout: a link out of it, or a path that joined to the checkout
    names a file elsewhere, is not the checkout's own. The repo root is
    asked only for a file HEAD does not hold. A file HEAD holds that the
    checkout lacks is refused, never filled in from the working tree
    (`_name_at_head`). A whole path into the repo is the same file named
    another way, and is read as the path from the root (`_from_the_root`).
    At the command line the tree is clean, so the program at the repo root
    is the one HEAD holds."""
    try:
        if held is not None:
            argv = _from_the_root(argv, root)
        program = tests_runner._argv(argv, root)
        if held is not None:
            own = tests_runner._argv(argv, cwd)
            if own[0] != argv[0] and _within(cwd, Path(own[0])) is not None:
                program = own
            elif program[0] != argv[0]:
                name = _name_at_head(root, argv[0], program[0], held)
                if name is not None:
                    raise Refused(f"the command starts `{argv[0]}`, which HEAD holds as "
                                  f"{name}, and the checkout this run is in does not hold "
                                  f"it under the name the command uses -- through MCP a "
                                  f"committed program is run from a checkout, never from "
                                  f"the working tree. Write it in [tests].select_command "
                                  f"as HEAD holds it, or close at the command line with "
                                  f"--test")
        head = program[0]
        if Path(head).name != head and not Path(head).is_absolute():
            return RunnerResult(Path(head).name, ToolState.MISSING)
        return run_subprocess(program, cwd, timeout_s, env=env)
    except OSError as exc:
        raise Refused(f"`{argv[0]}` could not be started ({exc})") from None


def _unfinished(res, timeout_s: float) -> str:
    if res.state is ToolState.TIMEOUT:
        return f"it did not finish within {timeout_s:g} s"
    return (res.stderr or "").strip() or "it could not be run"


def passes_at_head(root: Path, argv: list[str], timeout_s: float) -> None:
    """The command exits 0 from the repo root, and the tree it ran on IS
    HEAD as far as tracked files go: the event records the commit the test
    passed at, and an uncommitted edit would make that a different tree."""
    cp = gitutil._run(root, "status", "--porcelain", "--untracked-files=no")
    if cp.returncode != 0:
        raise Refused(f"git could not read the working tree's state: {_said(cp)}")
    dirty = [line for line in cp.stdout.splitlines() if line.strip()]
    if dirty:
        raise Refused(f"{len(dirty)} tracked file(s) have uncommitted changes -- the "
                      f"close records the commit the test passed at, so commit or "
                      f"stash them first")
    res = _run(argv, root, root, timeout_s)
    if res.state is ToolState.MISSING:
        raise Refused(f"`{argv[0]}` was not found -- --test must start with a program "
                      f"that can be run from the repo root")
    if res.state is not ToolState.OK:
        raise Refused(f"the test did not pass at HEAD: {_unfinished(res, timeout_s)} -- "
                      f"a run that did not finish is not a pass")
    if res.returncode != 0:
        raise Refused(f"the test exits {res.returncode} at HEAD -- it must pass (exit 0) "
                      f"on the tree that carries the fix")


def _changed(root: Path, base: str, commit: str) -> list[tuple[str, str]]:
    """(status letter, path) for every path the commit changed. A rename is
    reported as a delete and an add, so each path has one rule."""
    cp = gitutil._run(root, "diff", "--name-status", "--no-renames", "-z", base, commit)
    if cp.returncode != 0:
        raise Refused(f"git could not read what {commit[:12]} changed: {_said(cp)}")
    fields = [f for f in cp.stdout.split("\0") if f]
    return list(zip(fields[0::2], fields[1::2]))


def _held(root: Path, head: str, doing: str = "red proof could not be run") -> set[str]:
    """Every path `head` holds. `doing` opens the refusal when git cannot say."""
    cp = gitutil._run(root, "ls-tree", "-r", "-z", "--name-only", head)
    if cp.returncode != 0:
        raise Refused(f"{doing}: git could not list the files of HEAD ({_said(cp)})")
    return {f for f in cp.stdout.split("\0") if f}


def _declared(root: Path, head: str) -> list[str]:
    """`[tests].select_command` as the `aramid.toml` that `head` holds declares
    it, as an argv. The committed file and no other: not the working tree's
    copy, and not the user-level config that `load_config` merges in. Either
    of those could be written by whoever is asking for the run."""
    text = gitutil.blob_at(root, head, "aramid.toml")
    if text is None:
        raise Refused("HEAD holds no aramid.toml -- through MCP the close runs only a "
                      "command the repo has committed ([tests].select_command); commit "
                      "the file, or close at the command line with --test")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise Refused(f"the aramid.toml at HEAD does not parse ({exc})") from None
    tests = data.get("tests")
    command = tests.get("select_command") if isinstance(tests, dict) else None
    if command is None or command == "" or command == []:
        raise Refused("the aramid.toml at HEAD declares no [tests].select_command -- "
                      "through MCP the close runs only a command the repo has committed, "
                      "with the test selectors appended. Declare one, for example "
                      "select_command = \"python -m pytest -q\", commit it and call again; "
                      "or close at the command line with --test")
    if isinstance(command, str):
        problem = tests_runner.shell_operator_problem("[tests].select_command", command)
        if problem is not None:
            raise Refused(problem)
        try:
            return shlex.split(command)
        except ValueError as exc:
            raise Refused(f"[tests].select_command at HEAD does not parse as a command "
                          f"({exc})") from None
    if isinstance(command, list) and all(isinstance(part, str) for part in command):
        return list(command)
    raise Refused(f"[tests].select_command at HEAD should be a string or a list of "
                  f"strings, got {command!r}")


def _selector(selector: str, held: set[str], node_ids: bool) -> str:
    """One test selector as the argument the command is given.

    A selector can only be a committed test file, and for pytest (`node_ids`)
    a test in it. Each rule closes one way of turning "name a test" into
    "run something else":

      - no leading `-`, so it is never an option of the command;
      - plain characters only. A declared command such as `npx vitest run`
        starts a `.cmd` shim on Windows, and cmd.exe reads `& | < > ^ % "`
        in an argument as syntax whatever quoting was applied. ASCII letters
        and digits, not `str.isalnum`: U+02BA is a letter to Python, and
        Windows turns it into a double quote for a program that reads its
        command line in the ANSI code page;
      - a file HEAD holds, so nothing outside the repository and nothing
        uncommitted;
      - a test file by aramid's own rules. pytest imports any file it is
        handed, so a committed script named as a "test" would be run."""
    if selector.startswith("-"):
        raise Refused(f"test selector {selector!r} starts with `-` -- a selector names a "
                      f"test file, it is never an option of the command")
    bad = [ch for ch in dict.fromkeys(selector)
           if not (ch.isascii() and ch.isalnum() or ch in _SELECTOR_PUNCT)]
    if bad:
        raise Refused(f"test selector {selector!r} holds {' '.join(map(repr, bad))} -- "
                      f"through MCP a selector is made of ASCII letters, digits and "
                      f"`_ . / [ ] : @ + -` only; close this one at the command line "
                      f"with --test")
    path, sep, rest = selector.partition("::") if node_ids else (selector, "", "")
    if "\\" in rest:
        raise Refused(f"test selector {selector!r} holds a backslash after the file name "
                      f"-- only the path may be written with one")
    path = path.replace("\\", "/").removeprefix("./")
    if path not in held:
        raise Refused(f"test selector {selector!r} names no file that HEAD holds ({path}) "
                      f"-- a selector is a committed test file, and for pytest it may go "
                      f"on with `::` and a test in that file")
    if not _is_test_path(path):
        raise Refused(f"test selector {selector!r} is not a test file by aramid's rules "
                      f"(under tests/ or __tests__/, test_*.py, *_test.py, *.test.*, "
                      f"*.spec.*) -- through MCP only such a file is run; close this one "
                      f"at the command line with --test")
    return path + sep + rest


def selected_command(root: Path, selectors) -> list[str]:
    """The command of a close made through MCP: what the repo's committed
    `aramid.toml` declares as `[tests].select_command`, with `selectors`
    appended. Raises `Refused` when the repo declares none or a selector is
    anything but a committed test file (`_selector`).

    At the command line `--test` is a command, and whoever can type it can
    run that program anyway. Through MCP the same argument would make
    aramid's server run whatever its caller names.

    What this bounds is the command line. What the command then loads is
    bounded by where it runs: a close through MCP makes no run in the
    working tree (`ledger_cmd.cmd_ledger_resolve_fixed`), only in clean
    checkouts made with hooks off, because a caller who may write files and
    not run programs could otherwise leave a `conftest.py` there, a
    `pytest.py` that `python -m pytest` imports in place of pytest, or a
    hook of the repo, and have it run. A program the command names by a path
    is the checkout's own when HEAD holds it (`_run`), and no git call of
    the close runs a hook (`_git`).

    NOT bounded, and so not a sandbox: what is installed for the repo is
    used as it stands. The repo's `node_modules` is linked into the
    checkout, and a program the command names by a path that HEAD does not
    hold is the one in the repo: a virtualenv, a tool that is ignored, the
    output of a build. All of these are files in the repository's directory
    that no commit holds, so the same caller can write there and have this
    tool run it. The interpreter's own packages are outside the repository.
    Whether an MCP caller of that kind is one aramid's tools have to hold is
    an open question for all of them (`aramid_check` at the pre-push tier
    runs the working tree's tests): FN-44.

    `.git/` is no boundary at all. Whoever can write files there can write
    the commit HEAD names, as loose objects and a branch file, with no git
    program started (measured 2026-10-11, spec 9.5). So "HEAD holds it"
    holds a caller who can write the working tree and not `.git/`. A
    `.git/config`, and a hook that fires when the command itself runs git,
    are in the same place."""
    if not isinstance(selectors, (list, tuple)) or not selectors \
            or not all(isinstance(s, str) and s.strip() for s in selectors):
        raise Refused("no test selector was given -- name at least one committed test "
                      "file")
    head = gitutil.rev_sha(root, "HEAD")
    if head is None:
        raise Refused("HEAD names no commit -- there is nothing to run a test on")
    argv = _declared(root, head)
    held = _held(root, head, "the test selectors could not be checked")
    node_ids = tests_runner._is_pytest_argv(argv)
    return argv + [_selector(s, held, node_ids) for s in selectors]


def _conflicts(wt: Path, no_hooks: Path) -> set[str]:
    """The paths a failed back-out left in conflict. Empty when it left none,
    and when git cannot say."""
    cp = _git(wt, no_hooks, "diff", "--name-only", "--diff-filter=U", "-z")
    if cp.returncode != 0:
        return set()
    return {f for f in cp.stdout.split("\0") if f}


class _Stuck(Exception):
    """`commit` cannot be backed out of HEAD: `paths`, which have to be
    backed out, are in conflict with later changes. Not a refusal yet: red
    proof is then tried at the fix commit itself (`_at_the_fix_commit`)."""

    def __init__(self, paths: list[str]):
        super().__init__(paths)
        self.paths = paths


def _checkout(wt: Path, rev: str, paths: list[str], no_hooks: Path):
    """`git checkout <rev> -- <paths>` in `wt`. Returns git's reply for the
    call that failed, or None when every call worked.

    The pathspecs are literal (`gitutil.literal_pathspec`): `app/[id]/page.test.ts`
    is a character class to git, and unmarked it also checks out `app/i/` and
    `app/d/` (measured 2026-10-10). `no_hooks` is an empty directory: with it as the hooks path
    the checkout cannot run the repo's `post-checkout` (see HOOKS in the
    module docstring)."""
    for i in range(0, len(paths), _CHECKOUT_CHUNK):
        cp = _git(wt, no_hooks, "checkout", rev,
                  *gitutil.literal_pathspec(paths[i:i + _CHECKOUT_CHUNK]))
        if cp.returncode != 0:
            return cp
    return None


def _keep_at_head(wt: Path, head: str, kept: list[str], held: set[str],
                  no_hooks: Path) -> None:
    """Put the paths that stay back as `head` has them, whatever the back-out
    did to them, a conflict included: a kept path that `head` holds (`held`)
    is checked out from it, any other is removed.

    `head` decides, and not what the commit did to the path. A later commit
    may have deleted a file the fix added, and `git checkout` refuses a path
    its tree does not hold; or brought back a test the fix deleted, and
    removing that one would fail the command for a missing file (both
    measured 2026-10-10)."""
    for rel in kept:
        if rel not in held:
            (wt / rel).unlink(missing_ok=True)
    failed = _checkout(wt, head, [rel for rel in kept if rel in held], no_hooks)
    if failed is not None:
        raise Refused(f"red proof could not be run: git could not put the test "
                      f"files back after backing the fix out ({_said(failed)})")


@contextlib.contextmanager
def _worktree(root: Path, wt: Path, rev: str, leaks: list[Path], no_hooks: Path,
              hooks: bool):
    """A detached worktree of `rev` at `wt`, the repo's `node_modules` linked
    in when it has one, the way the js_mutation consumer does it. Yields the
    environment for a run there. The worktree is removed on the way out,
    whatever happened; one that could not be removed is named and put in
    `leaks`, and the caller then leaves its directory alone.

    `hooks` says whether making the worktree runs the repo's hooks
    (`post-checkout`, and the two git runs beside it): at the command line
    yes, through MCP no. Taking it away runs none either way: `no_hooks` is
    an empty directory, and the hooks path of every other call."""
    linked = False
    try:
        add = ("worktree", "add", "--detach", str(wt), rev)
        cp = gitutil._run(root, *add) if hooks else _git(root, no_hooks, *add)
        if cp.returncode != 0:
            raise Refused(f"red proof could not be run: git worktree add failed "
                          f"({_said(cp)})")
        try:
            linked = js_mutation._link_node_modules(root, wt)
        except OSError as exc:
            raise Refused(f"red proof could not be run: node_modules could not be "
                          f"linked into the worktree ({exc})") from None
        yield worktree_import_env(wt)
    finally:
        try:
            if linked:
                # BEFORE the directory goes: removing through the link would
                # reach the repo's real node_modules (js_mutation invariant).
                js_mutation._unlink_node_modules(wt)
            _git(root, no_hooks, "worktree", "remove", "--force", str(wt))
            _git(root, no_hooks, "worktree", "prune")
        except Exception:
            leaks.append(wt)
            print(f"aramid: ledger resolve: worktree cleanup leaked at {wt}",
                  file=sys.stderr)


# What a refusal of a failed control run quotes of that run (`_last_lines`).
_TAIL_LINES = 20
_TAIL_WIDTH = 200
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def _last_lines(res) -> str:
    """How a refusal of a failed control run ends: that run's last lines,
    so the cause can be read instead of guessed (interop round 340, item 3;
    operator decision 2026-11-22). Both streams, stdout first, each line
    marked with its own; colour codes taken out, blank lines skipped, at
    most `_TAIL_LINES` lines of at most `_TAIL_WIDTH` characters. A run
    that printed nothing is said to have, rather than left unsaid."""
    lines = [(mark, _ANSI.sub("", line).rstrip()[:_TAIL_WIDTH])
             for mark, text in (("out", res.raw), ("err", res.stderr))
             for line in (text or "").splitlines()]
    lines = [(mark, line) for mark, line in lines if line.strip()][-_TAIL_LINES:]
    if not lines:
        return ". It printed nothing."
    return ". Its last lines:" + "".join(f"\n  {mark}| {line}" for mark, line in lines)


def _how(res, timeout_s: float) -> str:
    """What a control run did instead of passing."""
    if res.state is ToolState.OK:
        return f"exits {res.returncode}"
    return f"did not run ({_unfinished(res, timeout_s)})"


def _named(stuck: list[str]) -> str:
    """The paths in conflict, as a refusal names them: the first, and how
    many more. The one caller has at least one; an empty list is answered
    in words all the same, not with an IndexError."""
    if not stuck:
        return "no file"
    more = f" and {len(stuck) - 1} more file(s)" if len(stuck) > 1 else ""
    return f"{stuck[0]}{more}"


def _at_head(root: Path, wt: Path, commit: str, head: str, argv: list[str],
             timeout_s: float, kept: list[str], held: set[str], no_hooks: Path,
             leaks: list[Path], in_repo: bool) -> int:
    """The proof the module docstring describes first: a worktree of `head`,
    the control, `commit` backed out, the kept paths put back. Returns the
    exit code of the run without the fix; raises `_Stuck` when the back-out
    conflicts in a path that has to be backed out. `in_repo` says whether
    the command was first run in the repo itself. When it was not (a close
    through MCP) the worktree is made with hooks off, a program the command
    names by a path is the checkout's own (`_run`), and a failing control is
    refused in other words."""
    committed = None if in_repo else held
    with _worktree(root, wt, head, leaks, no_hooks, hooks=in_repo) as env:
        control = _run(argv, root, wt, timeout_s, env, committed)
        if control.state is not ToolState.OK or control.returncode != 0:
            if not in_repo:
                raise Refused(f"the test {_how(control, timeout_s)} in a clean checkout of "
                              f"HEAD -- through MCP every run is in one, never in the "
                              f"working tree, and it must pass (exit 0) there"
                              f"{_last_lines(control)}")
            raise Refused(f"red proof could not be run: the test passes in the repo but "
                          f"{_how(control, timeout_s)} in a clean checkout of HEAD -- it "
                          f"depends on something that is not committed (an untracked "
                          f"file, a build step, an install), so a failure without the "
                          f"fix would prove nothing{_last_lines(control)}")

        # A merge commit is backed out against its first parent: the branch
        # the fix was merged INTO.
        mainline = ("-m", "1") if gitutil.rev_sha(root, f"{commit}^2") else ()
        cp = _git(wt, no_hooks, "revert", "--no-commit", *mainline, commit)
        if cp.returncode != 0:
            # A back-out that conflicts has still backed out every path it
            # could (measured 2026-10-10). A conflict in a path that stays at
            # HEAD is undone below with the rest of what the back-out did to
            # that path. One anywhere else leaves no tree to run the test on.
            conflicts = _conflicts(wt, no_hooks)
            if not conflicts:
                raise Refused(f"red proof could not be run: git could not back "
                              f"{commit[:12]} out of HEAD ({_said(cp)})")
            stuck = sorted(conflicts - set(kept))
            if stuck:
                raise _Stuck(stuck)
        _keep_at_head(wt, head, kept, held, no_hooks)

        before = _run(argv, root, wt, timeout_s, env, committed)
        if before.state is not ToolState.OK:
            raise Refused(f"red proof could not be shown: with {commit[:12]} backed out "
                          f"the test did not finish ({_unfinished(before, timeout_s)}) "
                          f"-- that is not a failing test")
        if before.returncode == 0:
            raise _Passes(f"the test also passes with {commit[:12]} backed out -- it does "
                          f"not detect what that commit fixed, so it is not evidence "
                          f"that the finding is fixed")
        _refuse_if_it_did_not_run(argv, before.returncode, commit,
                                  f"with {commit[:12]} backed out")
        return before.returncode


def _older(root: Path, commit: str, head: str, brought: list[str], no_hooks: Path) -> bool:
    """Whether the fix commit holds every file brought in from HEAD, and at
    least one of them in another version. Only then is there an older test
    to run in HEAD's place: a file the commit lacks was written later, and
    the same blob twice would be the same run twice."""
    differs = False
    for rel in brought:
        then = _git(root, no_hooks, "rev-parse", "--verify", "--quiet", f"{commit}:{rel}")
        now = _git(root, no_hooks, "rev-parse", "--verify", "--quiet", f"{head}:{rel}")
        if then.returncode != 0 or now.returncode != 0:
            return False
        differs = differs or then.stdout.strip() != now.stdout.strip()
    return differs


def _at_the_fix_commit(root: Path, wt: Path, commit: str, head: str, base: str,
                       argv: list[str], timeout_s: float, backed: list[str],
                       brought: list[str], stuck: list[str], held: set[str],
                       no_hooks: Path, leaks: list[Path], in_repo: bool,
                       removed: list[str] = ()) -> tuple[int, bool]:
    """The proof for a fix that can no longer be backed out of HEAD (see the
    module docstring): a worktree of `commit`, the files the command names
    brought in from `head`, the control, then the paths that have to be
    backed out (`backed`) put back to `base`, and the files the commit added
    that `--back-out` names (`removed`) deleted: `base` has none of them to
    put back. Returns the exit code of the run without the fix, and whether
    the test ran as the commit holds it (`_older`; channel round 352): HEAD's
    version is tried first and has to fail the control for that. `in_repo` as
    for `_at_head`: through MCP the hooks are off, and a program the command
    names by a path is the checkout's own. That is HEAD's when the command
    names it as HEAD holds it, since it is then one of the files brought
    in."""
    c = commit[:12]
    committed = None if in_repo else held
    with _worktree(root, wt, commit, leaks, no_hooks, hooks=in_repo) as env:
        failed = _checkout(wt, head, brought, no_hooks)
        if failed is not None:
            raise Refused(f"red proof could not be run: git could not bring the test in "
                          f"from HEAD ({_said(failed)})")
        control = _run(argv, root, wt, timeout_s, env, committed)
        own = False
        if control.state is not ToolState.OK or control.returncode != 0:
            cannot = (f"red proof could not be run: {c} can no longer be backed out "
                      f"of HEAD -- it conflicts with later changes to {_named(stuck)} "
                      f"-- and at {c} itself the test {_how(control, timeout_s)}")
            if not _older(root, commit, head, brought, no_hooks):
                raise Refused(f"{cannot}: as it is at HEAD it does not run against the "
                              f"code as it stood when the fix was made"
                              f"{_last_lines(control)}")
            # The test was rewritten since the fix, and the commit holds the
            # one that went with it: that one is the control instead.
            failed = _checkout(wt, commit, brought, no_hooks)
            if failed is not None:
                raise Refused(f"red proof could not be run: git could not put the test "
                              f"back as {c} holds it ({_said(failed)})")
            again = _run(argv, root, wt, timeout_s, env, committed)
            if again.state is not ToolState.OK or again.returncode != 0:
                raise Refused(f"{cannot} as it is at HEAD and {_how(again, timeout_s)} as "
                              f"that commit holds it: neither runs against the code as it "
                              f"stood when the fix was made{_last_lines(again)}")
            own = True
        # No merge here, and so no `git revert`: every path in `backed` was
        # modified or deleted by the commit, so its parent holds it. A revert
        # would refuse once the test from HEAD is in the tree and the commit
        # touched that file too (measured 2026-10-11).
        failed = _checkout(wt, base, backed, no_hooks)
        if failed is not None:
            raise Refused(f"red proof could not be run: git could not put {c}'s files "
                          f"back to its parent ({_said(failed)})")
        for rel in removed:
            try:
                (wt / rel).unlink()
            except OSError as exc:
                raise Refused(f"red proof could not be run: {rel}, which {c} added, could "
                              f"not be taken out of the checkout ({exc})") from None
        before = _run(argv, root, wt, timeout_s, env, committed)
        if before.state is not ToolState.OK:
            raise Refused(f"red proof could not be shown: at {c}, with that commit backed "
                          f"out, the test did not finish ({_unfinished(before, timeout_s)}) "
                          f"-- that is not a failing test")
        if before.returncode == 0:
            raise _Passes(f"the test also passes at {c} with that commit backed out -- it "
                          f"does not detect what that commit fixed, so it is not evidence "
                          f"that the finding is fixed")
        _refuse_if_it_did_not_run(argv, before.returncode, commit,
                                  f"at {c}, with that commit backed out,")
        return before.returncode, own


def _as_repo_path(root: Path, given: str) -> str:
    """A path the caller gave, as git names it in the repo: forward slashes,
    no leading `./`, and a whole path inside the repo read from its root."""
    rel = given.replace("\\", "/").removeprefix("./")
    if Path(given).is_absolute():
        with contextlib.suppress(ValueError, OSError):
            rel = Path(given).resolve().relative_to(Path(root).resolve()).as_posix()
    return rel


def red_proof(root: Path, commit: str, head: str, argv: list[str],
              timeout_s: float, *, in_repo: bool = True, back_out=(),
              finding_file: str | None = None) -> dict:
    """Show that the command FAILS without `commit`: backed out of `head`,
    or, when later commits make that impossible, at `commit` itself. Both
    are full shas, `head` the one the caller records on the event. Returns
    what the event records, `at` saying which of the two was shown; raises
    `Refused` when red cannot be shown.

    The first thing either way is the control: the command must pass in a
    clean checkout of `head`. A caller that made no run in the repo
    (`in_repo=False`, a close through MCP) rests "the test passes at HEAD"
    on that run alone.

    `back_out` names files the commit ADDED that go with the fix all the
    same (interop round 340, item 2; operator decision 2026-11-22): a fix
    that lands as a new file -- a migration a harness replays -- is still in
    a tree that keeps every added file. Only a file the commit added is
    taken, never one the command names, and the event lists them. Without
    it a refusal that the test also passes, or that nothing could be taken
    away, names the added files that stayed.

    `finding_file` is the file the finding is about (channel round 366). A
    file the command names stays at HEAD as the test -- except this one:
    when the commit modified or deleted it, it is where the fix is, and a
    command that names it (`check.py .github/workflows/publish.yml`) names
    the code under test, not the test. It is backed out with the fix, and
    the event records it (`finding_file`) when the command named it -- the
    one case where that changed what was backed out. Test support is never
    taken."""
    base = gitutil.first_parent(root, commit)
    if base is None:
        raise Refused(f"red proof backs the fix out, and {commit[:12]} has no parent "
                      f"commit to go back to")
    changed = _changed(root, base, commit)
    subject = (_as_repo_path(root, finding_file)
               if isinstance(finding_file, str) and finding_file else None)
    if subject is not None and (_is_test_support(subject) or not any(
            rel == subject and status != "A" for status, rel in changed)):
        subject = None
    named = _named_paths(argv)
    # Recorded only where it changed what was backed out: named, it would
    # have stayed.
    taken_though_named = subject is not None and subject in named
    named -= {subject}
    flag = "--back-out" if in_repo else "back_out"
    added = {rel for status, rel in changed if status == "A"}
    out = set()
    for given in back_out:
        rel = _as_repo_path(root, given)
        if rel not in added:
            raise Refused(f"{flag} {rel}: {commit[:12]} did not add it -- {flag} names a "
                          f"file the fix commit added, which red proof would otherwise "
                          f"keep at HEAD")
        if rel in named:
            raise Refused(f"{flag} {rel}: the test command names it -- it has to stay to "
                          f"be run")
        if _is_test_support(rel):
            raise Refused(f"{flag} {rel}: it is test support -- taken away, the test would "
                          f"fail for want of it rather than of the fix, and that would read "
                          f"as red; {flag} names a file the fix is in")
        out.add(rel)
    # Test support stays at HEAD (2026-11-23): a conftest.py the fix commit
    # also changed, backed out with it, failed the run for a missing fixture.
    kept = [rel for status, rel in changed if rel not in out
            and (status == "A" or _is_test_support(rel) or rel in named)]
    staying = set(kept)
    backed = [rel for _status, rel in changed if rel not in staying]
    spare = sorted(rel for rel in added & staying
                   if not _is_test_support(rel) and rel not in named)
    how = "name it with --back-out <path>" if in_repo else "name it in `back_out`"
    hint = (f" -- {commit[:12]} added {_named(spare)}, which red proof keeps at HEAD: "
            f"if the fix is in one of them, {how}") if spare else ""
    # Round 366 item 2: a file the fix changed that stayed only because the
    # command names it is the other way the fix can stay in the tree.
    as_test = sorted(rel for status, rel in changed
                     if status != "A" and rel in named and not _is_test_support(rel))
    if as_test:
        hint += (f" -- the test command names {_named(as_test)}, which {commit[:12]} "
                 f"changed: red proof keeps a file the command names at HEAD, as the "
                 f"test, unless it is the finding's own file")
    if not backed:
        raise Refused(f"{commit[:12]} changes no existing source file -- only tests, or "
                      f"only new files. Red proof backs the commit out and reruns the "
                      f"test, so there is nothing it could take away{hint}")
    held = _held(root, head)

    tmp = Path(tempfile.mkdtemp(prefix="aramid-close-"))
    no_hooks = tmp / "no-hooks"
    no_hooks.mkdir()
    leaks: list[Path] = []
    try:
        proof = {"base": base, "control_rc": 0, "backed_out": len(backed)}
        if out:
            proof["back_out"] = sorted(out)
        if taken_though_named:
            proof["finding_file"] = subject
        try:
            try:
                rc = _at_head(root, tmp / "wt", commit, head, argv, timeout_s, kept, held,
                              no_hooks, leaks, in_repo)
                return {"at": "head", **proof, "pre_fix_rc": rc}
            except _Stuck as stuck:
                brought = sorted(named & held)
                rc, own = _at_the_fix_commit(
                    root, tmp / "wt-fix", commit, head, base, argv, timeout_s,
                    [rel for rel in backed if rel not in out], brought, stuck.paths, held,
                    no_hooks, leaks, in_repo, removed=sorted(out))
                at_commit = {"at": "commit", **proof, "pre_fix_rc": rc,
                             "head_conflicts": len(stuck.paths)}
                if own:
                    # Nothing of HEAD's is left in that tree, and the event
                    # says whose test it was.
                    return {**at_commit, "brought": 0, "test_from": "commit"}
                return {**at_commit, "brought": len(brought)}
        except _Passes as exc:
            raise Refused(f"{exc}{hint}") from None
    finally:
        if not leaks:
            shutil.rmtree(tmp, ignore_errors=True)
