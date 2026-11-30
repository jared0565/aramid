import json
import os
from pathlib import Path

# Vendored/build trees that must never contribute a stack or test signal.
# Named explicitly (not dot-prefixed) so they need their own entry alongside
# the dot-directory rule in `_iter_files` below (`.venv`, `.git`, etc. are
# already caught by that rule). Kept local to this module: init.py's
# `--discover` skip-list serves a different walk (finding nested repos) and
# is not reused here.
#
# [MUST FIX 1, whole-branch review] Exactly the six names review B6
# mandated -- `node_modules`, `graph-out`, `venv`, `env`, `build`,
# `site-packages` -- not the three this module originally shipped with.
# `env` and `site-packages` are the two that matter most: `python -m venv
# env` is at least as common a convention as `venv`, and the dot-directory
# rule does not cover it, so a bare `env/` virtualenv was reopening the
# EXACT bug this whole module exists to fix (a TypeScript repo's vendored
# `conftest.py`/`test_*.py` under `env/Lib/site-packages/` made
# detect_stacks/detect_tests report "python"/"pytest", which then ran
# `pytest -q` at the repo root and blocked every push with exit 5) --
# reached by a different vector than the original bug report. `site-
# packages` is excluded independently of `env`/`venv` too, since some
# virtualenv tools and vendoring conventions place it directly under a
# differently-named (or no) wrapper directory. `graph-out/` mirrors
# `defaults.toml`'s own `ignore_paths` entry for aramid's graphite
# artifacts. DELIBERATE ACCEPTED TRADE-OFF: a real, non-virtualenv source
# directory that happens to be named exactly `env/` (or any of the other
# five names) is invisible to both walks below -- same as `venv`/`build`
# always were. Renaming such a directory, or adding a real pytest-shaped
# file elsewhere in the repo, are the two ways around it; this module does
# not attempt to distinguish "a directory named env that IS a virtualenv"
# from "a directory named env that ISN'T".
_EXCLUDED_DIRS = {"node_modules", "graph-out", "venv", "env", "build", "site-packages"}


def _iter_files(base: Path):
    """Yield every file under `base`, pruning `_EXCLUDED_DIRS` and any
    dot-directory in place so os.walk never descends into them.

    `base` itself is always walked regardless of its own name or its
    ancestors' names -- only child directories encountered *during* the walk
    are filtered, so a dot-directory somewhere above `base` (e.g. `base`
    living under `<tmp>/.local/src/repo`) cannot blank out the result.
    """
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in _EXCLUDED_DIRS and not d.startswith(".")]
        for name in filenames:
            yield Path(dirpath) / name


def _is_pytest_file(name: str) -> bool:
    """True for `conftest.py`, `test_*.py`, or `*_test.py` -- the three
    positive pytest signals (deliberate; a bare `tests/` directory is not
    one of them -- see detect_tests).

    [MUST FIX 5, whole-branch review / deferred #2] Matching is a plain
    string comparison, hence deliberately CASE-SENSITIVE on every platform
    -- `TEST_FOO.PY` / `Conftest.PY` / `BAR_TEST.PY` do not match. This is
    a decision, not an accidental narrowing: the code this module replaced
    used `Path.rglob("test_*.py")` / `Path.rglob("*.py")`, whose case
    sensitivity is platform-dependent (case-insensitive on Windows/macOS's
    default filesystems, case-sensitive on Linux) -- the OLD behaviour was
    already platform-divergent, not a stable contract this module is
    weakening. Uniform case-sensitivity matches CI (which runs on Linux)
    on every platform, including this one. Accepted trade-off: pytest
    itself WOULD collect `TEST_FOO.PY` on Windows (its own collection
    globbing normcases there), so this is a real, deliberate false
    negative on Windows for an all-caps filename -- traded for a detector
    that agrees with itself regardless of which OS aramid runs on."""
    if name == "conftest.py":
        return True
    if name.endswith("_test.py"):
        return True
    return name.startswith("test_") and name.endswith(".py")


def detect_stacks(root: Path, scope: Path) -> set[str]:
    s = set()
    # `scope` (not `root`) bases the walk: it's the only path guaranteed to
    # prefix what the walk yields (init.py may pass a subdirectory here;
    # pipeline.py passes `root`). `or` short-circuits, so a `pyproject.toml`
    # at root skips the walk entirely. `.suffix == ".py"` is deliberately
    # case-sensitive, same decision and rationale as _is_pytest_file's own
    # docstring (MUST FIX 5, whole-branch review) -- a `BAR.PY` file is not
    # detected on any platform.
    if (root / "pyproject.toml").exists() or any(p.suffix == ".py" for p in _iter_files(scope)):
        s.add("python")
    if (root / "package.json").exists():
        s.add("js")
    if (root / "Cargo.toml").exists():
        s.add("rust")
    return s

def detect_package_manager(root: Path):
    for f, name in (("package-lock.json", "npm"), ("pnpm-lock.yaml", "pnpm"),
                     ("yarn.lock", "yarn"), ("Cargo.lock", "cargo")):
        if (root / f).exists():
            return name
    return None

def detect_tests(root: Path) -> set[str]:
    out = set()
    # A bare `tests/` directory is deliberately NOT a signal -- that was the
    # false-positive bug (a TS repo's tests/*.test.ts directory made this
    # true). Only a real Python test file counts.
    #
    # cargo/go are gated on their MANIFEST first so the extra filename checks
    # below cost nothing in a repo that is neither. Both are FILENAME-ONLY,
    # measured rather than assumed: sniffing `.rs` contents for
    # #[test]/#[cfg(test)] would also catch inline unit tests -- the commoner
    # Rust layout -- but cost 409 ms against 4 ms for the filename walk on 500
    # files / 2.5 MB, in a function that runs on every gate, in a module whose
    # history is a series of detector-walk regressions. An inline-only crate
    # falls through to pipeline's "no suite detected" WARN, which names
    # [tests].command -- an honest, loud degradation instead of silence.
    #
    # Keyed on the walk rather than a root-level glob so a workspace member
    # (crates/<name>/tests/*.rs) counts too.
    need_pytest = True
    need_cargo = (root / "Cargo.toml").exists()
    need_go = (root / "go.mod").exists()
    for p in _iter_files(root):
        if need_pytest and _is_pytest_file(p.name):
            out.add("pytest")
            need_pytest = False
        if need_cargo and p.suffix == ".rs" and p.parent.name == "tests":
            out.add("cargo")
            need_cargo = False
        if need_go and p.name.endswith("_test.go"):
            out.add("go")
            need_go = False
        # Early exit preserved exactly for the pytest-only case that had it:
        # with no Cargo.toml and no go.mod both flags start False, so this
        # breaks on the first pytest file just as `break` used to.
        if not (need_pytest or need_cargo or need_go):
            break
    pj = root / "package.json"
    if pj.exists():
        try:
            if "test" in json.loads(pj.read_text(encoding="utf-8")).get("scripts", {}):
                out.add("npm")
        except (ValueError, OSError):
            pass
    return out

# Stacks that are gated ONLY by a root marker file, mapped to that marker
# and to the sibling files (if any) required to believe a nested copy is a
# real project. Python is deliberately absent: it alone has a walk fallback
# in detect_stacks, so it cannot end up in the state this table describes.
#
# rust needs no corroborating file -- a nested Cargo.toml with no root
# manifest CANNOT be a workspace member, because a workspace is declared by
# the very root manifest whose absence puts us here. It is a standalone
# crate every time.
#
# js does, and this asymmetry is the whole point. A bare nested
# package.json is weak evidence: a docs site, a widget, or a test fixture
# legitimately carries one that nobody wants npm-audited, and telling an
# operator they have missing JS coverage there is the same false-positive
# class as running pytest against a TS repo (the bug _EXCLUDED_DIRS above
# exists to fix). A lockfile beside it is the "real installed project"
# signal detect_package_manager and runners/tests.py's C1 gate already use.
_ROOT_GATED_STACKS: dict[str, tuple[str, tuple[str, ...]]] = {
    "rust": ("Cargo.toml", ()),
    "js": ("package.json", ("package-lock.json", "pnpm-lock.yaml", "yarn.lock")),
}

# (tool list, remedy) per stack. Named here rather than derived from the
# runner registry: detectors.py imports nothing from aramid (it is the bottom
# of the layering, which is why both pipeline.py and commands/init.py can
# share this text without a cycle), and these are display strings, not
# dispatch keys.
#
# The remedies differ because only one of them is honest advice. A root
# `[workspace]` manifest is the idiomatic way to own several crates, so
# suggesting it to a Rust operator costs them nothing they wouldn't want
# anyway. There is no equivalent for JS -- nobody should add a root
# package.json merely to satisfy a linter -- so that side only offers the
# remedy that is actually reasonable.
#
# The js remedy used to read "onboard it as its own repo with `aramid init
# <dir>`", and that cannot be followed: `init` resolves a subdirectory to the
# repository root and re-runs the root's init -- exit 0, "done", nothing
# changed (FN-52, channel round 320, bytes-web on 0.20.8). It then said to
# run the gate from the subdirectory by hand, and that run read no
# `aramid.toml` -- the root's `[tests].command` was lost, so the BLOCK-tier
# tests gate ran nothing -- and kept a second ledger (round 333, bytes-web
# on 0.20.11). Every command now works on the repository root from any
# subdirectory (`cli._repo_root_of`, operator 2026-11-24), so neither stack
# is offered a subdirectory run, and js was told plainly it is not gated.
#
# js left this table on 2026-11-29: a JS project below the root is gated
# where it is (`nested_js_dirs`), so "NOT running for this repo" is no
# longer true of it. What can still be unchecked there is eslint, and
# `unlinted_js_notices` says so. A stack with no entry here gets no notice.
_ROOT_GATED_HELP = {
    "rust": ("clippy, cargo-audit",
             "Add a root Cargo.toml declaring a [workspace] over these "
             "crates."),
}

_MAX_DIRS_SHOWN = 3


def detect_unrooted_stacks(root: Path) -> dict[str, list[str]]:
    """Stacks whose marker manifest exists BELOW `root` but not AT it --
    i.e. code aramid can see but structurally cannot gate.

    detect_stacks keys "rust" and "js" off a ROOT manifest, so a repo whose
    crate lives in `backend/` reports no rust stack, selects neither clippy
    nor cargo-audit, and produces a clean run indistinguishable from a repo
    with no Rust in it. That is the failure class this engine exists to
    prevent, so the state at least has to be nameable.

    Returns `{stack: [posix relative dirs]}`, sorted, empty when there is
    nothing to say. Costs one walk, and only when a root marker is actually
    missing -- a repo whose stacks are all rooted (the common case, and
    every Cargo workspace) short-circuits before `_iter_files` is touched.
    """
    wanted = {name: spec for name, spec in _ROOT_GATED_STACKS.items()
              if not (root / spec[0]).exists()}
    if not wanted:
        return {}
    by_marker = {spec[0]: (name, spec[1]) for name, spec in wanted.items()}
    found: dict[str, set[str]] = {}
    # Shares _iter_files, so node_modules/ and dot-directories are pruned --
    # a vendored manifest must never manufacture a phantom ungated stack.
    for p in _iter_files(root):
        entry = by_marker.get(p.name)
        if entry is None:
            continue
        name, required = entry
        if required and not any((p.parent / lock).exists() for lock in required):
            continue
        found.setdefault(name, set()).add(p.parent.relative_to(root).as_posix())
    return {name: sorted(dirs) for name, dirs in sorted(found.items())}


def nested_js_dirs(root: Path, found: dict[str, list[str]] | None = None) -> list[str]:
    """The subdirectories aramid gates JavaScript in: sorted posix paths
    relative to `root`, each holding a package.json with a lockfile beside
    it. THE predicate for the dependency audit and eslint below the root
    (spec 2026-11-29-nested-js-gates-design) -- the gate, the expected-tool
    names and doctor all read this one answer.

    Empty when package.json is at the root: that repo is gated at the root,
    exactly as before, whatever lies below it. Empty too when a JS lockfile
    is at the root with no package.json: `detect_package_manager` already
    selects the root audit there, and directories below would give the run a
    second result under the same package manager's name, which the pipeline
    keys logs, skip streaks and resolution by. `found` is a
    `detect_unrooted_stacks(root)` result the caller already has, so a gate
    walks the tree once for this and for the notices."""
    marker, lockfiles = _ROOT_GATED_STACKS["js"]
    if (root / marker).exists() or any((root / lock).exists() for lock in lockfiles):
        return []
    if found is None:
        found = detect_unrooted_stacks(root)
    return _tracked_only(root, list(found.get("js", [])), marker)


def _tracked_only(root: Path, dirs: list[str], marker: str) -> list[str]:
    """`dirs` without those whose `marker` file git does not track (the
    index counts, so a staged one is tracked). A build or review copy of a
    project left under the repo, neither tracked nor ignored, is not part of
    it: its findings would name lockfiles the repository does not hold and
    repeat the real directories' (Bytes-Web, 2026-11-30:
    `output/release-check/<sha>/...`). The gate scopes everything else to
    what git tracks.

    Every directory is kept when git gives no answer -- `root` is not in a
    repository, or git timed out. That direction is chosen: a stray copy
    gated is noise, a tracked directory dropped is an audit that stopped
    without saying so."""
    if not dirs:
        return dirs
    from aramid import gitutil   # deferred: gitutil imports the runners
    try:
        cp = gitutil._run(root, "ls-files", "-z",
                          *gitutil.literal_pathspec(f"{d}/{marker}" for d in dirs))
    except gitutil.GitTimeout:
        return dirs
    if cp.returncode != 0:
        return dirs
    tracked = set((cp.stdout or "").split("\0"))
    return [d for d in dirs if f"{d}/{marker}" in tracked]


def declares_eslint(directory: Path) -> bool:
    """Whether `directory`/package.json names eslint in `dependencies` or
    `devDependencies` -- the rule for linting a subdirectory project.

    Failure direction, chosen: a package.json that cannot be read or parsed
    counts as DECLARING it. The directory is then expected to have an eslint,
    so the fault shows as a missing or failing tool; reading it as "not
    declared" would leave the directory quietly unlinted. No package.json at
    all is not a JS project and declares nothing."""
    path = directory / "package.json"
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):   # UnicodeDecodeError is a ValueError
        return True
    if not isinstance(data, dict):
        return True
    for key in ("dependencies", "devDependencies"):
        section = data.get(key)
        if isinstance(section, dict) and "eslint" in section:
            return True
    return False


def unrooted_stack_notices(root: Path,
                           found: dict[str, list[str]] | None = None) -> list[str]:
    """One operator-facing line per ungated stack. Phrased as what aramid is
    NOT doing, never as an accusation that the layout is wrong -- a
    subdirectory crate is a perfectly ordinary way to organize a repo, and
    the actionable fact is simply that these gates are not covering it.

    `found`: a `detect_unrooted_stacks(root)` result the caller already has
    (see `nested_js_dirs`); None walks."""
    notices = []
    if found is None:
        found = detect_unrooted_stacks(root)
    for stack, dirs in found.items():
        if stack not in _ROOT_GATED_HELP:
            continue
        shown = _shown(dirs)
        marker = _ROOT_GATED_STACKS[stack][0]
        tools, remedy = _ROOT_GATED_HELP[stack]
        notices.append(
            f"aramid: {stack}: found {marker} under {shown} but none at the "
            f"repository root -- aramid's {stack} gates ({tools}) are NOT "
            f"running for this repo, because they execute from the root. A "
            f"clean {stack} result here means 'not checked', not 'no "
            f"findings'. {remedy}")
    return notices


def _shown(dirs) -> str:
    shown = ", ".join(f"{d}/" for d in dirs[:_MAX_DIRS_SHOWN])
    if len(dirs) > _MAX_DIRS_SHOWN:
        shown += f" (+{len(dirs) - _MAX_DIRS_SHOWN} more)"
    return shown


def unlinted_js_notices(root: Path, js_dirs) -> list[str]:
    """At most one line: the gated JS directories eslint does NOT run in,
    because their package.json does not name it (`declares_eslint`).

    The line that replaced the js "NOT running for this repo" notice. The
    dependency audit covers these directories now; eslint covers only the
    ones that chose it, and a gate that said nothing about the rest would
    read as "no findings" where it means "not checked" -- the failure the
    old notice existed to prevent. `js_dirs` is `nested_js_dirs(root)`, as
    the caller already has it."""
    quiet = [d for d in js_dirs if not declares_eslint(root / d)]
    if not quiet:
        return []
    return [f"aramid: js: eslint is NOT running under {_shown(quiet)} -- package.json "
            f"there does not name eslint, so JS/TS files in it are not linted. A clean "
            f"eslint result here means 'not checked', not 'no findings'. The dependency "
            f"audit does run there."]


def nested_git_dirs(root: Path) -> list[Path]:
    return [p.parent for p in root.rglob(".git")
            if p.parent.resolve() != root.resolve() and "node_modules" not in p.parts]
