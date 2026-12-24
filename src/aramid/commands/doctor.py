"""doctor -- probe the tool toolchain and the git hook shim's baked
interpreter; `--fix` installs the owned pip toolchain into the CURRENT
interpreter and downloads a pinned gitleaks release binary into
`~/.aramid/tools/` (sha256-verified before ever being trusted/executed).

BLOCK-tier gate (spec §3/§8): `doctor` -- and later `init`, refusing to arm
hooks -- treat gitleaks and semgrep as tools that MUST be present; WARN-tier
tools (ruff, pip-audit; eslint, tsc and mypy where the gate selects them,
`probe_stack_tools`) degrade at runtime and are reported but never fail
doctor's own exit code.

Probing quirk this module exists to get right: aramid's "owned" pip tools
(ruff, semgrep, pip-audit) are dependencies of the aramid package itself,
installed into the CURRENT interpreter -- but pip's console-script
directory for that interpreter is not guaranteed to be on PATH, and isn't
even always the same directory `sysconfig`'s default scheme reports
(observed on this exact host: aramid is installed into the PER-USER site,
so its console scripts live under the "user" sysconfig scheme's Scripts
dir, e.g. ".../AppData/Roaming/Python/Python3XX/Scripts" -- both absent
from PATH and different from the default-scheme Scripts dir). `probe_tool`
therefore checks PATH, the default-scheme scripts dir, AND the per-user
scheme's scripts dir. Separately, semgrep's `semgrep.exe` wrapper shells
out to a sibling `pysemgrep.exe` by bare name -- if the wrapper's own
directory isn't on PATH, semgrep's `--version` fails even when the file
exists two inches away; the probe subprocess call works around this by
prepending the resolved executable's own directory to the child's PATH.
"""
import contextlib
import hashlib
import io
import json
import os
import platform
import re
import subprocess
import sys
import time
import urllib.request
import zipfile
from dataclasses import dataclass, replace
from pathlib import Path

from aramid import install_lock, toolpath, work_registry
from aramid.runners import clippy as clippy_runner
from aramid.runners import deps as deps_runner
from aramid.runners import eslint as eslint_runner
from aramid.runners import typecheck

# T-2: `doctor` also probes the repo's TEST toolchain (`probe_tests` below).
# `tests` is BLOCK-tier in the gate (pipeline.BLOCK_TIER_KEYS), but neither
# BLOCK_TIER nor ALL_TOOLS above has ever covered it -- so doctor could print
# "all BLOCK-tier tools present" and exit 0 on a repo whose test tool is
# absent, and the very next push would be blocked by a degraded BLOCK-tier
# `tests` runner doctor never warned about. Deliberately kept OUT of
# BLOCK_TIER/ALL_TOOLS (see probe_tests' own docstring): those two tuples
# drive the unconditional probe loop and `--fix`, and test tools are
# repo-dependent, not aramid-owned -- `--fix` must never try to install them.
# probe_tests' own MISSING verdicts fold into cmd_doctor's exit code via a
# separate `missing_tests` list, parallel to `missing_block` but never
# merged with it.

# BLOCK-tier tools per spec §3/§8 -- doctor's own pass/fail gate. `init`
# (Task 6.2) refuses to arm hooks until both are present; this module only
# owns the probe-and-report/repair behavior, not that refusal.
BLOCK_TIER = ("gitleaks", "semgrep")

# Tools aramid owns as pip dependencies of itself (see pyproject.toml
# `[project.dependencies]`) -- `--fix` pip-installs these into the CURRENT
# interpreter, never a different one. gitleaks is a standalone Go binary,
# not pip-installable, handled separately below.
OWNED_PIP_TOOLCHAIN = ("ruff", "semgrep", "pip-audit")

ALL_TOOLS = ("gitleaks", "semgrep", "ruff", "pip-audit")

# Pinned gitleaks release. Real values sourced from the project's published
# `gitleaks_<ver>_checksums.txt` (github.com/gitleaks/gitleaks release
# assets for GITLEAKS_VERSION), not placeholders -- verified via sha256
# before a downloaded binary is ever trusted/extracted/executed.
# `_fix_gitleaks`'s download/checksum/extract path is covered offline via a
# synthetic archive + injected checksum
# (tests/integration/test_doctor_fix_gitleaks.py); the real network fetch
# itself is never exercised in tests.
#
# CI installs the same version (`.github/workflows/aramid.yml`), and
# tests/unit/test_gitleaks_version_parity.py fails when the two part: the
# rule id is in a finding's id, and gitleaks moves hits between rules from
# release to release (FN-5). Move the version, the five hashes and the
# workflow input together, and sweep the prose that names the version (user
# guide, knowledge base, CONTRIBUTING.md). When 8.30.1 was pinned, each of the five assets
# was downloaded and hashed against the published file, and the archive
# member `_fix_gitleaks` extracts was checked in each.
GITLEAKS_VERSION = "8.30.1"
# NOTE: no "windows_x32" entry -- `_gitleaks_platform_key` below can never
# return that key (32-bit Windows falls to the `None` branch), so a pinned
# checksum for it would be unreachable dead weight. Dropped rather than
# wired up: 32-bit Windows is not a supported target.
GITLEAKS_SHA256 = {
    "windows_x64": "d29144deff3a68aa93ced33dddf84b7fdc26070add4aa0f4513094c8332afc4e",
    "linux_x64": "551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb",
    "linux_arm64": "e4a487ee7ccd7d3a7f7ec08657610aa3606637dab924210b3aee62570fb4b080",
    "darwin_x64": "dfe101a4db2255fc85120ac7f3d25e4342c3c20cf749f2c20a18081af1952709",
    "darwin_arm64": "b40ab0ae55c505963e365f271a8d3846efbc170aa17f2607f13df610a9aeb6a5",
}
GITLEAKS_RELEASE_URL = (
    f"https://github.com/gitleaks/gitleaks/releases/download/v{GITLEAKS_VERSION}/{{asset}}"
)
# The same assets through GitHub's REST API (interop round 335): on
# 2026-11-08 `releases/download/` answered 504, 502 and timeouts for about
# three hours while this endpoint served the same file. The release JSON
# gives the asset's id; the bytes come from the asset URL built from it.
GITLEAKS_RELEASE_API_URL = (
    f"https://api.github.com/repos/gitleaks/gitleaks/releases/tags/v{GITLEAKS_VERSION}"
)
GITLEAKS_ASSET_API_URL = "https://api.github.com/repos/gitleaks/gitleaks/releases/assets/{asset_id}"
_FETCH_TRIES = 3
_FETCH_BACKOFF_S = (2.0, 8.0)   # before the 2nd and the 3rd try
_sleep = time.sleep             # rebound by the tests


@dataclass
class ToolStatus:
    name: str
    present: bool
    version: str = ""
    detail: str = ""
    # Third state, deliberately not a `present` flip. "Nothing to probe" is
    # neither present nor missing: flipping `present` would fold it into
    # `missing_tests` and fail doctor with "test toolchain broken", inventing
    # a failure the gate would never produce. Report, do not block -- same
    # rule as probe_deps' cargo-audit.
    warn: bool = False
    # The binary a probe found and ran. Only `probe_tool` sets it, so a
    # status built anywhere else -- every test's fake probe among them -- is
    # never taken for aramid's own gitleaks (`_own_gitleaks_off_pin`).
    path: Path | None = None


def _tools_dir() -> Path:
    """Download DESTINATION for `_fix_gitleaks`. Delegates to `toolpath` so
    there is one definition; kept as a named function because the fix tests
    monkeypatch it to avoid writing to the real ~/.aramid/tools."""
    return toolpath.tools_dir()


def _exe_name(name: str) -> str:
    return toolpath.exe_name(name)


def _scripts_dirs() -> list[Path]:
    return toolpath.scripts_dirs()


# Both locators now delegate to the SAME resolver the runners use. They used
# to duplicate its search order, and the duplicate drifted: doctor looked in
# ~/.aramid/tools while `run_subprocess` used bare `shutil.which`, so
# `doctor --fix` could install gitleaks, report "OK", and leave the gate
# skipping it as MISSING. One resolver is what makes doctor's verdict true.
def _locate_owned_tool(name: str) -> Path | None:
    return toolpath.resolve(name)


def _locate_gitleaks() -> Path | None:
    return toolpath.resolve("gitleaks")


def probe_tool(name: str) -> ToolStatus:
    """Probe one tool via `<exe> --version`. Never raises -- a missing
    binary, a timeout, or a non-zero/garbled --version all collapse to
    "missing" (doctor's job is to report honestly, not to guess)."""
    exe = _locate_gitleaks() if name == "gitleaks" else _locate_owned_tool(name)
    if exe is None:
        return ToolStatus(name, False, detail="not found on PATH or in aramid's managed locations")

    # Prepend the resolved exe's own directory to PATH: pip's console-script
    # dir is frequently absent from PATH, and semgrep's wrapper shells out to
    # a sibling executable by bare name -- both need this to succeed.
    env = {**os.environ, "PATH": str(exe.parent) + os.pathsep + os.environ.get("PATH", "")}
    try:
        # S603 justification: `exe` is not attacker-controlled -- it
        # is the Path this function itself just resolved via
        # `_locate_gitleaks`/`_locate_owned_tool` (`toolpath`'s lookup or a
        # fixed, known scripts dir), and `name` comes from the hardcoded ALL_TOOLS
        # tuple above, never external input. Probing "<tool> --version" is
        # doctor's whole job.
        cp = subprocess.run([str(exe), "--version"], capture_output=True, text=True,  # noqa: S603
                             encoding="utf-8", errors="replace",
                             timeout=15, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ToolStatus(name, False, detail=str(exc))

    output = (cp.stdout or cp.stderr).strip()
    version = output.splitlines()[0] if output else ""
    if cp.returncode != 0:
        return ToolStatus(name, False, version, detail=f"--version exited {cp.returncode}")
    return ToolStatus(name, True, version, path=exe)


_SEMVER = re.compile(r"\d+\.\d+\.\d+")


def _own_gitleaks_off_pin(status: ToolStatus) -> bool:
    """FN-5: the gitleaks the gate runs is aramid's OWN copy, and its version
    is not GITLEAKS_VERSION.

    `--fix` installed gitleaks only when it was absent, so a machine that ran
    it once kept that version through every later pin change. Own means the
    probed binary sits in the tools dir `_fix_gitleaks` writes to. A gitleaks
    the user put on PATH is theirs, whatever its version: doctor never
    replaces it. An unreadable version proves no drift, and is not one:
    replacing on it would replace the pinned copy itself on every `--fix`,
    should a release word its version differently."""
    if not status.present or status.path is None:
        return False
    try:
        here = os.path.normcase(str(status.path.resolve().parent))
        tools = os.path.normcase(str(_tools_dir().resolve()))
    except OSError:
        return False
    found = _SEMVER.search(status.version or "")
    return here == tools and found is not None and found.group(0) != GITLEAKS_VERSION


def _version_of(exe: Path) -> str:
    """`<exe> --version`, first line, or "" if it will not answer. Same
    PATH-prepend as probe_tool for the same reason (semgrep's wrapper shells
    out to a sibling by bare name). Never raises: this feeds an advisory
    notice, and a notice must not be able to fail a doctor run."""
    env = {**os.environ, "PATH": str(exe.parent) + os.pathsep + os.environ.get("PATH", "")}
    try:
        cp = subprocess.run([str(exe), "--version"], capture_output=True, text=True,  # noqa: S603
                             encoding="utf-8", errors="replace", timeout=15, env=env)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    out = (cp.stdout or cp.stderr).strip()
    return out.splitlines()[0] if out else ""


def _installed_direct_url() -> str | None:
    """The INSTALLED aramid distribution's `direct_url.json`, or None.

    Deliberately reads the distribution metadata rather than anything about
    the running process: doctor may well be running from the working tree (a
    developer with `PYTHONPATH` set, or this repo's own suite) while the
    installed copy that every other repo resolves is something else entirely.
    Those are different questions and only the second one matters here.

    Never raises: an absent distribution (running straight from a checkout
    with nothing installed) is a legitimate state, not an error.

    ENUMERATES rather than calling `distribution("aramid")`, and the reason is
    a false negative this had on its first outing. With this repo's `src/` on
    `sys.path`, `distribution("aramid")` resolves to a stale
    `src/aramid.egg-info` in the working tree instead of the dist-info in
    site-packages. That directory carries no `direct_url.json`, so the lookup
    returned None and the check went SILENT -- and it would have been equally
    silent with a live editable install, which is the one thing it exists to
    catch. A guard whose failure mode is silence has to be provoked, not
    trusted.

    An editable entry anywhere wins over a wheel entry, because the question
    is "is ANY installed aramid live-linked to a tree", not "which one would
    this process import".
    """
    try:
        import importlib.metadata as importlib_metadata

        found: list[str] = []
        for dist in importlib_metadata.distributions():
            name = (dist.metadata["Name"] or "").lower().replace("_", "-")
            if name != "aramid":
                continue
            text = dist.read_text("direct_url.json")
            if text:
                found.append(text)
        for text in found:
            try:
                if json.loads(text).get("dir_info", {}).get("editable"):
                    return text
            except (ValueError, TypeError):
                continue
        return found[0] if found else None
    except Exception:
        return None


def install_mode_lines(direct_url: str | None) -> list[str]:
    """Report when aramid ITSELF is installed editable, i.e. live-linked to a
    working tree.

    THE SEPARATION THIS GUARDS. Other repos on a machine run the promoted
    wheel out of site-packages; aramid's own checkout is edited freely. One
    `pip install -e .` in that checkout collapses the two, and every consumer
    silently begins running uncommitted edits with nothing in their output
    saying so. Not hypothetical: a downstream repo ran an editable install of
    this tree for days, and the remedy was for THEM to pin a wheel -- a
    counterparty paying for a change made over here.

    Keyed on the installed distribution's `direct_url.json`, NOT on
    `aramid.__file__`. `__file__` reports whichever copy the current process
    imported, and this repo's own suite imports the tree deliberately
    (`pyproject.toml`'s `pythonpath = ["src"]`), so a `__file__` check would
    fire on every legitimate local run -- and a notice that fires when nothing
    is wrong is one the reader learns to skip, exactly when it finally means
    something. What matters is what OTHER processes resolve, which is the
    installed distribution.

    Silent for a wheel install (the promoted state), for an index install (no
    `direct_url.json` at all), and for a non-editable local install, which
    copies rather than links. `editable` is the discriminating key, not the
    presence of `dir_info`.

    Advisory ON ITS OWN, matching `divergence_lines` below: an operator
    running an editable install on a machine with no consumers is doing
    something legitimate. What they should not have to do is guess that every
    other repo is now running their working tree -- and once any repo IS
    registered that guess is a fact, and doctor fails: see
    `editable_consumers_lines`, the half of this check that exits 2.
    """
    source = _editable_source(direct_url)
    if source is None:
        return []
    return [
        f"  EDITABLE aramid is installed editable from {source}",
        "           every repo on this machine runs that working tree, including "
        "uncommitted edits",
        "           promote a built wheel instead (see RELEASING.md, "
        "\"Promoting a release to the live tool\")",
    ]


def _editable_source(direct_url: str | None) -> str | None:
    """The `url` an EDITABLE install is live-linked to, else None.

    Shared by the advisory notice and the consumer-gated failure so the two
    cannot disagree about what "editable" means. Silence can only
    UNDER-report here -- the case being detected has a positive marker
    rather than being the default -- so an odd or unparseable packaging
    file reads as "not editable": doctor reports, it does not crash because
    a packaging file is odd."""
    if not direct_url:
        return None
    try:
        data = json.loads(direct_url)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict) or not data.get("dir_info", {}).get("editable"):
        return None
    return data.get("url") or "an unknown location"


def editable_consumers_lines(direct_url: str | None, registered: list[dict]) -> list[str]:
    """The failure half of `install_mode_lines`: the stderr line, and the
    exit 2, for an editable live install on a machine that has consumers.

    Every registered repo's hooks run `python -P -m aramid`, which resolves
    to the LIVE install. When that install is editable, every one of those
    gates executes this working tree -- uncommitted edits included -- and a
    `doctor` that answers 0 is the same false green light the `unenforced`
    branch already refuses to give. Ledger 53073121 / 02e89b6e, which
    argued (correctly) that `promote_live.py` refusing the state at
    promotion time protects nothing against a later `pip install -e .`.

    The repo being doctored counts: its own hooks are consumers too. An
    unreadable registry reads as empty, and `load_registry` says so on
    stderr -- the direction it takes everywhere, kept here rather than
    inventing a stricter one for a file that is loud about being broken.
    """
    if _editable_source(direct_url) is None or not registered:
        return []
    n = len(registered)
    return [
        f"aramid: doctor: aramid is installed EDITABLE while {n} registered "
        "repo(s) run it -- every one of their hooks executes this working "
        "tree, uncommitted edits included. Promote a built wheel: "
        "`python scripts/promote_live.py <version>` (RELEASING.md, "
        '"Promoting a release to the live tool").',
    ]


def divergence_lines() -> list[str]:
    """Report every declared dependency whose resolved copy is not the one pip
    installed beside aramid. Empty -- and therefore silent -- in the ordinary
    case, including the common one where a user installed the analyzers
    themselves and has no venv copy at all; a notice on every run is a notice
    nobody reads.

    Both ABSOLUTE PATHS and both versions are printed. Naming only the tool
    would leave the reader unable to tell which analyzer produced a finding
    set, which is the entire question this answers.

    Advisory, never a failure: PATH-first is intended behaviour
    (`toolpath.divergence`), and an operator pinning their own toolchain is
    doing something legitimate. What they should not have to do is guess that
    it happened."""
    lines = []
    for d in toolpath.divergences():
        raw_rv, raw_dv = _version_of(d.resolved), _version_of(d.dependency_copy)
        # Two different FILES of the same VERSION cannot report differently,
        # so saying so trains the reader to skip this block. Found by looking
        # at the real output, not by a test: on a machine with both a
        # user-scheme and a venv pip-audit 2.10.1 the first version of this
        # printed DRIFT for it. UNKNOWN is not agreement -- if either copy
        # will not answer `--version`, report, because the silent case would
        # be the one where the unreadable binary is the broken one.
        if raw_rv and raw_dv and raw_rv == raw_dv:
            continue
        rv = raw_rv or "version unknown"
        dv = raw_dv or "version unknown"
        lines.append(f"  DRIFT    {d.tool:<12} running {rv}")
        lines.append(f"                        {d.resolved}")
        lines.append(f"           aramid's own dependency is {dv}")
        lines.append(f"                        {d.dependency_copy}")
    if lines:
        lines.append("  findings are only comparable across machines when these agree; "
                     "PATH wins by design (see toolpath.divergence)")
    return lines


def relative_path_lines() -> list[str]:
    """One WARN row for each relative PATH entry (FN-48). aramid runs in the
    repo it is judging, so such an entry names a directory of that repo, and
    a file there can stand in for any program aramid looks up but its own
    tools, which a relative entry never supplies (`toolpath._aramids_own`).
    An absolute entry inside the repo, an activated venv's, is the user's own
    statement and is not reported. Advice, never a failure.

    An entry holding a character that is not printable -- LF, CR, TAB, ESC,
    U+2028 -- gets its own row instead, absolute or not, naming the first
    such character and where it is (interop round 347, operator 2026-11-24):
    bytesTTS's `C:` + LF + `\\Users\\...` was called relative, "make it
    absolute" sent the reader the wrong way, and the raw LF split the row in
    two. Rows follow PATH's order, once per entry, each entry escaped onto
    one line (`handover.printable_line`). Lookups are unchanged."""
    from aramid.handover import printable_line
    relative = set(toolpath.relative_path_entries())
    rows, seen = [], set()
    for entry in toolpath._path_dirs():
        if entry in seen:
            continue
        seen.add(entry)
        odd = next(((i, c) for i, c in enumerate(entry, 1) if not c.isprintable()), None)
        if odd is not None:
            # Interop round 347: checked FIRST, and instead of "relative" --
            # `C:` + LF + `\Users\...` is drive-relative only by accident, and
            # "make it absolute" sent the reader the wrong way.
            i, c = odd
            name = _CONTROL_NAMES.get(c, f"U+{ord(c):04X}")
            rows.append(f"  WARN     PATH         entry `{printable_line(entry)}` holds a control"
                        f" character ({name} at character {i}): a terminal started before PATH"
                        " was changed keeps its old PATH -- open a new terminal, or remove the"
                        " entry")
        elif entry in relative:
            rows.append(f"  WARN     PATH         relative entry `{printable_line(entry)}`: it"
                        " names a directory of the repo aramid is judging, which can supply any"
                        " program but aramid's own tools -- make it absolute or remove it")
    return rows


_CONTROL_NAMES = {"\n": "LF", "\r": "CR", "\t": "TAB"}


def _sh_path_to_win(interp_sh: str) -> Path | None:
    """Reverse of `hooks.win_sh_path`: `/c/x/y` -> `C:/x/y`."""
    if len(interp_sh) >= 3 and interp_sh[0] == "/" and interp_sh[2] == "/":
        return Path(f"{interp_sh[1].upper()}:{interp_sh[2:]}")
    return Path(interp_sh) if interp_sh else None


def _baked_interpreter(shim: bytes) -> str | None:
    """The `INTERP="..."` value `render_shim` bakes into a shim, or None
    when the bytes carry no such line (a foreign hook, or not a shim)."""
    text = shim.decode("utf-8", errors="replace")
    for line in text.splitlines():
        line = line.strip()
        if line.startswith('INTERP="') and line.endswith('"'):
            return line[len('INTERP="'):-1]
    return None


def probe_interpreter(root: Path) -> ToolStatus:
    """Probe the interpreter baked into the installed pre-commit shim, if
    any -- parses the `INTERP="..."` line `render_shim` writes. Falls back
    to reporting the interpreter doctor itself is running under when no
    shim is installed yet (nothing recorded to check)."""
    from aramid.hooks import hooks_dir

    shim = hooks_dir(root) / "pre-commit"
    if not shim.exists():
        return ToolStatus("interpreter", True, sys.executable,
                           detail="no shim installed yet -- reporting the current interpreter")

    interp_sh = _baked_interpreter(shim.read_bytes())

    if interp_sh is None:
        return ToolStatus("interpreter", False, detail="could not parse the installed shim")

    win_path = _sh_path_to_win(interp_sh)
    exists = win_path is not None and win_path.exists()
    detail = "" if exists else "baked interpreter path no longer exists -- run `aramid init` or `aramid doctor --fix`"
    return ToolStatus("interpreter", exists, interp_sh, detail=detail)


def probe_toolchain(root: Path) -> dict[str, ToolStatus]:
    """Probe every owned tool plus the recorded shim interpreter. This is
    the seam tests monkeypatch (`doctor.probe_toolchain`) to simulate a
    missing tool without touching the real machine's PATH/Scripts dir."""
    statuses = {name: probe_tool(name) for name in ALL_TOOLS}
    statuses["interpreter"] = probe_interpreter(root)
    return statuses


def probe_deps(root: Path) -> list[ToolStatus]:
    """Probe the repo's dependency-audit toolchain for stacks whose audit
    tool is NOT in `ALL_TOOLS`. Today that means cargo-audit.

    Why this exists (graphite, round 14, 2026-07-31): `ALL_TOOLS` covers
    gitleaks/semgrep/ruff/pip-audit, so on a Cargo workspace cargo-audit
    could be selected by the gate, MISSING at run time, and doctor still
    print a clean bill of health -- the only supply-chain gate on that repo
    absent while the health command says all is well. Structurally the same
    "control that looks like coverage and is not" failure as the flat
    cargo-audit severity constant.

    Two deliberate boundaries, both mirroring `probe_tests`:
      - Kept OUT of `ALL_TOOLS`/`BLOCK_TIER`: those drive the unconditional
        probe loop and `--fix`, and cargo-audit is a cargo subcommand plugin
        (`cargo install cargo-audit`), not an aramid-owned pip dependency --
        `--fix` must never try to install it.
      - Conditional on the lockfile that SELECTS the tool, so a Python or JS
        repo never sees a spurious "cargo-audit missing".
    Unlike `probe_tests`, these statuses must NOT feed doctor's exit code:
    `deps` is not in `pipeline.BLOCK_TIER_KEYS`, so a missing cargo-audit
    does not fail the default gate, and doctor inventing a failure that
    gate would not produce is its own kind of lie. Report, do not block.
    (This said "can never fail a gate", and the rows said "non-blocking",
    until 2026-11-26: a `--strict` gate refuses a degraded tool, so the
    rows now end with `_STACK_TOOL_COST`.)
    """
    statuses: list[ToolStatus] = []
    # PRESENT is not RUNNING (interop round 149 s2): the deps runner audits
    # requirements*.txt at the repo root, else a pyproject.toml with a
    # `[project]` table (deps.python_sources, the one predicate). A Python
    # repo with neither -- a tool-only pyproject -- selects pip-audit in no
    # gate, and `OK  pip-audit` above was once read as a dependency audit
    # that never happened -- on two machines. Reported as WARN, never folded
    # into the exit code: `deps` is not BLOCK-tier and the gate would never
    # fail on it.
    try:
        from aramid.detectors import detect_stacks
        python_stack = "python" in detect_stacks(root, root)
    except Exception:
        python_stack = False
    if python_stack and not deps_runner.python_sources(root):
        statuses.append(ToolStatus(
            deps_runner.NAME_PIP_AUDIT, True, warn=True,
            detail="audits requirements*.txt at the repo root or a pyproject.toml "
                   "with a [project] table, and this repo has neither, so the "
                   "Python dependency audit does NOT run in any gate (a tool-only "
                   "pyproject declares no dependencies)"))
    if (root / "Cargo.lock").exists():
        resolved = toolpath.resolve(deps_runner.NAME_CARGO_AUDIT)
        statuses.append(
            ToolStatus(deps_runner.NAME_CARGO_AUDIT, True, detail=str(resolved))
            if resolved is not None else
            ToolStatus(
                deps_runner.NAME_CARGO_AUDIT, False,
                detail="not installed -- Rust dependency advisories are NOT being "
                       "checked on this repo; `cargo install cargo-audit` to enable. "
                       + _STACK_TOOL_COST))
    # clippy keys off Cargo.toml, not Cargo.lock: the runner analyses the
    # crate, which exists whether or not a lockfile has been generated.
    if (root / "Cargo.toml").exists():
        resolved = toolpath.resolve(clippy_runner.CLIPPY_BIN)
        statuses.append(
            ToolStatus(clippy_runner.NAME, True, detail=str(resolved))
            if resolved is not None else
            ToolStatus(
                clippy_runner.NAME, False,
                detail="not installed -- Rust lint is NOT being checked on this "
                       "repo; `rustup component add clippy` to enable. "
                       + _STACK_TOOL_COST))
    return statuses


# What a missing stack tool costs, measured 2026-11-26. In a scratch JS repo
# with a tsconfig.json and no node_modules, `check --gate pre-push --all`
# exits 2 with eslint and tsc degraded ("not found"), and with `--strict`
# it exits 1. A scratch crate with ~/.cargo/bin off PATH gave the same two
# exits for cargo-audit and clippy. So no row says "non-blocking".
_STACK_TOOL_COST = ("At pre-push it shows as a degraded tool, and a --strict gate "
                    "refuses the push")
_JS_PACKAGE_MANAGERS = ("npm", "pnpm", "yarn")


def _cost_when_handed(files: str) -> str:
    """`_STACK_TOOL_COST` for a tool that is handed files. eslint and mypy
    return OK without looking for their binary when a push holds no file of
    theirs (`eslint.run`, `typecheck.run_mypy`), so only a push that does
    hold one is degraded; the unconditional sentence over-claimed for every
    other push (independent review, 2026-11-26). tsc and the Rust tools
    check the project whatever the push holds, and keep `_STACK_TOOL_COST`."""
    return (f"A pre-push that holds {files} shows it as a degraded tool, and a --strict "
            f"gate refuses that push")


def _nested_js_rows(root: Path) -> list[ToolStatus]:
    """Rows for each JS project the gate audits below the root
    (`detectors.nested_js_dirs`; spec 2026-11-29-nested-js-gates-design). None
    in a repo with package.json at the root: its rows are the root's.

    Per directory, a `js <dir>/` row for the dependency audit -- the package
    manager its lockfile names and whether that resolves on PATH, which is
    how the runner starts it -- and an `eslint <dir>/` row, only where the
    directory itself holds a file eslint lints (the root row's rule): found,
    named in package.json but not installed, or not named, which is a WARN
    because nothing lints those files and only this row and the gate's
    notice say so. A file inside a deeper gated directory is that
    directory's, as it is for the runner.

    Reported only, never the exit code, and nothing is started: `deps` and
    eslint are not BLOCK-tier. One directory's failing probe costs its own
    rows and no other's."""
    try:
        from aramid import detectors
        dirs = detectors.nested_js_dirs(root)
    except Exception:
        return []
    statuses: list[ToolStatus] = []
    for d in dirs:
        manager, rows = _probed(lambda d=d: _js_audit_row(root, d), (None, []))
        statuses.extend(rows)
        statuses.extend(_probed(lambda d=d, m=manager: _js_eslint_row(root, d, dirs, m), []))
    return statuses


def _probed(probe, on_failure):
    """`probe()`, or `on_failure` when it cannot read the repo: a probe that
    fails reports nothing for its own rows (`probe_stack_tools`' rule)."""
    try:
        return probe()
    except Exception:
        return on_failure


def _js_audit_row(root: Path, d: str) -> tuple[str | None, list[ToolStatus]]:
    from aramid import detectors
    manager = detectors.detect_package_manager(root / d)
    if manager not in _JS_PACKAGE_MANAGERS:
        return manager, []
    resolved = toolpath.resolve(manager)
    if resolved is not None:
        return manager, [ToolStatus(
            f"js {d}/", True, detail=f"{manager} audit runs here at pre-push: {resolved}")]
    return manager, [ToolStatus(
        f"js {d}/", False,
        detail=f"{manager} not found on PATH -- this directory's dependencies are NOT "
               f"being audited. {_STACK_TOOL_COST}")]


def _js_eslint_row(root: Path, d: str, dirs: list[str], manager: str | None) -> list[ToolStatus]:
    from aramid import detectors
    directory = root / d
    deeper = [o for o in dirs if o.startswith(d + "/")]
    own_js = any(
        eslint_runner.lints(p.name)
        and not any(p.relative_to(root).as_posix().startswith(o + "/") for o in deeper)
        for p in detectors._iter_files(directory))
    if not own_js:
        return []
    if not detectors.declares_eslint(directory):
        return [ToolStatus(
            f"eslint {d}/", True, warn=True,
            detail=f"not declared in {d}/package.json, so JS/TS files here are NOT linted")]
    binp = eslint_runner._eslint_bin(directory)
    if binp.exists():
        return [ToolStatus(f"eslint {d}/", True, detail=str(binp))]
    pm = manager if manager in _JS_PACKAGE_MANAGERS else "your package manager"
    return [ToolStatus(
        f"eslint {d}/", False,
        detail=f"not found at {binp} -- JS/TS lint is NOT being checked in this "
               f"directory; the gate looks nowhere else, so install eslint there with "
               f"{pm}. {_cost_when_handed('JS/TS files')}")]


def probe_stack_tools(root: Path) -> list[ToolStatus]:
    """Rows for eslint, tsc and mypy, each only where the gate selects it
    (spec 2026-11-26-doctor-stack-tool-rows; operator decision 2026-11-25).

    Until this, doctor was silent about all three: the first sign of a
    missing one was a degraded tool at pre-push and a skip streak in
    `status`. Like `probe_deps`' Rust rows, these are the repo's own tools,
    so they stay out of `ALL_TOOLS` (never `--fix`ed) and out of the exit
    code (the default gate passes without them).

    What a row claims, and no more:
      - found: the binary is where the gate looks, and the row shows that
        path. Nothing is started, so a missing eslint config or a broken
        tsconfig.json is not seen here. Present is not running;
      - not found: the path the gate looks at, what is unchecked, and
        `_STACK_TOOL_COST` (tsc) or `_cost_when_handed` (eslint, mypy).
    Selection is the gate's own: eslint on the `js` stack
    (`pipeline._is_applicable`) where the tree holds a file the runner
    lints (`eslint.lints`), and for the typecheck slot whichever ONE
    tool `typecheck.dispatched` names. A mypy config beside a root
    tsconfig.json is never run, and gets a WARN row that says so.

    Failure direction: a probe that cannot read the repo reports nothing
    for its tool, as `probe_deps` does. Each lookup has its own `try`, so
    one failing does not take the other's rows with it."""
    statuses: list[ToolStatus] = []
    try:
        from aramid import detectors
        # The `js` stack is a package.json, which a Python repo may keep for
        # its tooling alone. The runner is handed files and returns OK
        # without looking for eslint when none is its own, so with no such
        # file in the tree there is nothing a missing eslint leaves unchecked.
        js_stack = ("js" in detectors.detect_stacks(root, root)
                    and any(eslint_runner.lints(p.name) for p in detectors._iter_files(root)))
        manager = detectors.detect_package_manager(root)
    except Exception:
        js_stack, manager = False, None
    pm = manager if manager in _JS_PACKAGE_MANAGERS else "your package manager"
    if js_stack:
        binp = eslint_runner._eslint_bin(root)
        statuses.append(
            ToolStatus(eslint_runner.NAME, True, detail=str(binp)) if binp.exists() else
            ToolStatus(
                eslint_runner.NAME, False,
                detail=f"not found at {binp} -- JS/TS lint is NOT being checked on this "
                       f"repo; the gate looks nowhere else, so install eslint in this "
                       f"repo with {pm}. {_cost_when_handed('JS/TS files')}"))
    statuses.extend(_nested_js_rows(root))
    try:
        tool = typecheck.dispatched(root)
        starved = tool == typecheck.NAME_TSC and typecheck.has_mypy_config(root)
    except Exception:
        tool, starved = None, False
    if tool == typecheck.NAME_TSC:
        binp = typecheck._tsc_bin(root)
        statuses.append(
            ToolStatus(typecheck.NAME_TSC, True, detail=str(binp)) if binp.exists() else
            ToolStatus(
                typecheck.NAME_TSC, False,
                detail=f"not found at {binp} -- TypeScript is NOT being type-checked on "
                       f"this repo; the gate looks nowhere else, so install typescript "
                       f"in this repo with {pm}. {_STACK_TOOL_COST}"))
    if starved:
        statuses.append(ToolStatus(
            typecheck.NAME_MYPY, True, warn=True,
            detail="configured, but it does NOT run in any gate: tsconfig.json is at "
                   "the repo root, and the typecheck runner runs tsc alone"))
    if tool == typecheck.NAME_MYPY:
        # `run_subprocess` resolves the runner's bare `mypy` the same way:
        # PATH, then aramid's managed locations, so the row names both.
        resolved = toolpath.resolve(typecheck.NAME_MYPY)
        statuses.append(
            ToolStatus(typecheck.NAME_MYPY, True, detail=str(resolved))
            if resolved is not None else
            ToolStatus(
                typecheck.NAME_MYPY, False,
                detail="not found on PATH or in aramid's managed locations -- Python is "
                       "NOT being type-checked on this repo although a mypy config is "
                       "present; install mypy where "
                       "aramid's hooks can find it. "
                       + _cost_when_handed("Python files in mypy's scope")))
    return statuses


def _tests_section(cfg) -> dict:
    """`cfg.tests` if it is actually a dict -- a hand-edited aramid.toml
    could set `tests` to any TOML type (e.g. a bare string or number), and
    that must degrade to "no section" rather than blow up the `.get()`
    calls below. Mirrors aramid.pipeline.run_gate's own `tests_cfg =
    cfg.tests if isinstance(cfg.tests, dict) else {}` guard at the
    RunContext construction site -- same rule, so doctor and the real gate
    can never disagree about what counts as "no [tests] section"."""
    return cfg.tests if isinstance(cfg.tests, dict) else {}


def _tests_enabled(cfg) -> bool:
    return bool(_tests_section(cfg).get("enabled", True))


def _effective_test_command(cfg):
    """The SAME precedence aramid.pipeline.run_gate resolves onto
    RunContext.test_command: `[tests].command` wins over the legacy
    top-level `test_command` (schema v1's key, shipped documented but with
    no read site anywhere until now -- see pipeline.py's own comment at
    that call site). Falsy (None/""/[]) means "not configured" either
    way -- matching `runners.tests.run()`'s own `if command:` check, so a
    RunContext built from this same Config would make the identical
    branch decision doctor just reported."""
    from aramid import config as config_mod
    return config_mod.effective_test_command(cfg)


def _configured_argv0(command, root: Path | None = None) -> tuple[str | None, str | None]:
    """Parse a configured `[tests].command` down to just its argv[0] -- the
    only thing doctor may look at (see `probe_tests`' docstring for why it
    must never reach `probe_tool` here). Reuses `runners.tests._argv` -- the
    exact parsing rule `run_custom` applies to this same config value at
    gate time -- rather than a second, independent implementation that
    could quietly drift from it (the same one-true-resolver argument
    `toolpath.py`'s own docstring makes about tool-path resolution).

    `_argv` itself has no try/except: it is only ever called one step away
    from a subprocess boundary, inside a gate runner. doctor has no such
    boundary, and its own contract (`probe_tool`'s docstring) is that it
    never raises -- so this wraps the call and turns any TOML value
    `_argv` cannot parse (an int, a float, a bool, a table/dict -- anything
    that is not a list/tuple/str) into a plain reported reason instead of
    a propagating exception. Also rejects an argv that parses but is empty,
    or whose first element is itself an empty string (`shlex.split('"" -q')`
    -> `['', '-q']`) -- `Path("")` / `toolpath.resolve("")` would otherwise
    resolve to the cwd rather than visibly failing.

    Returns (argv0, None) on success, or (None, reason) -- reason is always
    a human-readable string, never an exception -- when `command` doesn't
    yield a usable argv[0]."""
    from aramid.runners.tests import _argv, shell_operator_problem
    problem = shell_operator_problem("[tests].command", command)
    if problem is not None:
        # The gate refuses to run such a command (`run_custom`), so the
        # toolchain row fails with the reason rather than vouching for it.
        return None, (f"{problem}; until then the tests gate is degraded and every "
                      f"push is refused")
    try:
        # `root` so a repo-relative argv[0] is judged the way the gate and
        # the drain judge it (anchored to the repo), not against doctor's cwd.
        argv = _argv(command, root)
    except (TypeError, ValueError, AttributeError) as exc:
        return None, f"[tests].command is set but not a valid command ({exc})"
    if not argv or not argv[0]:
        return None, "[tests].command is set but parses to an empty command"
    return argv[0], None


def _in_the_repo_root(root: Path, argv0: str) -> str | None:
    """The file in the repo root that the bare `argv0` would name there
    (`runtests` is `runtests.cmd` on Windows), or None. For a hint only:
    nothing here is started or resolved."""
    if os.path.dirname(argv0):
        return None
    from aramid.runners.tests import _under
    found = _under(Path(root), argv0)
    # resolve(): the name as the file has it, not in the case PATHEXT spells
    # its extension (`runtests.cmd`, not `runtests.CMD`).
    return found.resolve().name if found is not None else None


def probe_tests(root: Path, cfg) -> list[ToolStatus]:
    """Probe the repo's TEST toolchain -- the BLOCK-tier `tests` runner
    (pipeline.BLOCK_TIER_KEYS) that BLOCK_TIER/ALL_TOOLS above have never
    covered (see this module's docstring). Mirrors `runners.tests.run()`'s
    own dispatch order exactly -- `[tests].enabled`, then a configured
    command, then detection -- so what doctor reports is always what the
    gate would actually try to do:

      0. `[tests].enabled = false`: `pipeline._is_applicable` removes the
         tests runner from selection entirely -- a runner that is never
         selected cannot surface as MISSING/degraded, so a missing tool
         behind a disabled gate is not a broken toolchain. Reported, never
         counted as broken -- the same "legitimate state" logic as case 3
         below, just gated on config instead of detection.
      1. `[tests].command` (or the legacy top-level `test_command`) is
         set: the configured command short-circuits detection entirely,
         so pytest/npm are irrelevant. SECURITY: this value is EXTERNAL
         INPUT -- `aramid.toml` ships with a cloned repo -- so it is never
         passed to `probe_tool`, which executes `<name> --version` under a
         S603 justification that assumes `name` is always a hardcoded
         literal, never external input. `toolpath.resolve` is pure lookup
         and executes nothing, so it -- and only it -- is used here.
         Resolving argv[0] proves the binary exists, NOT that the suite
         runs or that its selector matches anything -- the wording below
         says so.
      2. No command, but `detect_tests` finds pytest and/or npm: probe
         each with the existing hardcoded-name `probe_tool` path, exactly
         as the four ALL_TOOLS tools are probed -- "pytest"/"npm" here are
         hardcoded string literals in this function, never external input,
         so `probe_tool`'s S603 justification holds for these calls too.
      3. Neither: no test suite exists in this repo. A legitimate,
         non-broken state -- reported as present=True so it can never
         contribute a MISSING/exit-2 verdict; a repo with no tests must
         not be told its toolchain is broken.

    Returns one ToolStatus per probed tool (0, 1, or 2 entries depending on
    the case) -- never raises, matching `probe_tool`'s own contract: a
    malformed `[tests].command` degrades to a report via
    `_configured_argv0` above, same as a missing/garbled tool degrades to
    "missing"."""
    if not _tests_enabled(cfg):
        return [ToolStatus(
            "tests", True,
            detail="[tests].enabled = false -- the BLOCK-tier test gate is "
                   "disabled for this repo; toolchain not probed")]

    command = _effective_test_command(cfg)
    if command:
        argv0, reason = _configured_argv0(command, root)
        if reason is not None:
            return [ToolStatus("tests", False, detail=reason)]
        located = toolpath.resolve(argv0)
        if located is None:
            detail = (f"[tests].command is configured (argv[0] '{argv0}') "
                      f"but '{argv0}' was not found on PATH or in "
                      f"aramid's managed locations")
            beside = _in_the_repo_root(root, argv0)
            if beside:
                # FN-46: a bare name used to find this file, on Windows and
                # through `resolve`'s path fallback. Say what to write now.
                detail += (f". The repo root holds `{beside}`: a bare name is looked "
                           f"for on PATH only, so name the file by its path "
                           f"(`./{argv0}`)")
            return [ToolStatus("tests", False, detail=detail)]
        return [ToolStatus(
            "tests", True, str(located),
            detail=(f"custom [tests].command configured -- argv[0] "
                    f"'{argv0}' resolves; this does not verify the suite "
                    f"runs or that its selector matches anything"))]

    from aramid.detectors import detect_tests
    kinds = detect_tests(root)
    if not kinds:
        return [ToolStatus(
            "tests", True, warn=True,
            detail="no test suite detected -- the BLOCK-tier test gate will "
                   "run NOTHING, so a green gate will not mean your tests "
                   "passed. aramid detects pytest (test_*.py, *_test.py, "
                   "conftest.py), an npm `test` script, cargo (a tests/*.rs "
                   "file) and go (a *_test.go file) -- a Rust crate whose "
                   "tests are all inline #[cfg(test)] is the known gap. Set "
                   "[tests].command to point aramid at your suite, or "
                   "[tests].enabled = false to declare this repo has none")]

    out = []
    if "pytest" in kinds:
        s = probe_tool("pytest")
        out.append(ToolStatus("tests-pytest", s.present, s.version, s.detail))
    if "npm" in kinds:
        s = probe_tool("npm")
        out.append(ToolStatus("tests-npm", s.present, s.version, s.detail))
    # Same rule as the two above: probed because detect_tests found the
    # SUITE, so a missing binary is a BLOCK-tier gate that cannot run --
    # exactly what this probe exists to catch before the next push does.
    if "cargo" in kinds:
        s = probe_tool("cargo")
        out.append(ToolStatus("tests-cargo", s.present, s.version, s.detail))
    if "go" in kinds:
        s = probe_tool("go")
        out.append(ToolStatus("tests-go", s.present, s.version, s.detail))
    return out


def _report_line(status: ToolStatus) -> str:
    if status.warn:
        return f"  WARN     {status.name:<12} {status.detail}".rstrip()
    if status.present:
        # One space between the version and "(detail)", and none added when
        # there is no version: an eslint row read "eslint        (path)",
        # one space wider than every other column (review 2026-11-26).
        body = " ".join(p for p in (status.version, f"({status.detail})" if status.detail else "")
                        if p)
        return f"  OK       {status.name:<12} {body}".rstrip()
    return f"  MISSING  {status.name:<12} {status.detail}".rstrip()


_AGENT_FILE_DETAIL = {
    "ok": "ok: managed aramid block present",
    "stale": "stale: aramid block differs from the current template"
             " -- re-run `aramid init`",
    "absent": "absent: no managed aramid block -- run `aramid init`",
    "damaged": "damaged: aramid fence is damaged (unterminated or"
               " duplicated begin marker) -- repair or delete the fence,"
               " then re-run `aramid init`",
    "unreadable": "unreadable: file could not be read (not valid UTF-8, or"
                  " an I/O error) -- fix the file, then run `aramid init`",
}


def agent_files_lines(root: Path) -> list[str]:
    """Advisory only, by design (spec section 8): a missing or stale block
    means agents are under-informed, not that the gate is off -- the git
    hooks still run. Doctor reports; `aramid init` is the fix. Never
    contributes to doctor's exit code."""
    from aramid import agent_files
    lines = []
    for name, state in agent_files.agent_block_states(root):
        tag = "OK  " if state == "ok" else "WARN"
        lines.append(f"  {tag} {name:<10} {_AGENT_FILE_DETAIL[state]}")
    return lines


_AGENT_SETTINGS_DETAIL = {
    "ok": "ok: aramid agent hooks registered (SessionStart + PreToolUse,"
          " .claude/settings.json)",
    "absent": "absent: no aramid hook entry in .claude/settings.json --"
              " run `aramid init`",
    "stale": "stale: aramid's hook entries are known but not current (an"
             " older template, or a missing event) -- re-run `aramid"
             " init`",
    "tampered": "tampered: an aramid-named hook entry differs from the"
                " template for its event -- treat as tampering; re-run"
                " `aramid init` to rewrite it and investigate how it"
                " changed",
    "unparseable": "unparseable: .claude/settings.json could not be parsed"
                   " -- fix the JSON, then run `aramid init`",
}


def agent_settings_lines(root: Path) -> list[str]:
    """One line; tampered is the only state that moves doctor's exit code
    (handled in cmd_doctor -- this renderer stays pure)."""
    from aramid import agent_settings
    state = agent_settings.settings_state(root)
    tag = "OK  " if state == "ok" else "WARN"
    return [f"  {tag} {'settings':<10} {_AGENT_SETTINGS_DETAIL[state]}"]


_AGENT_MCP_DETAIL = {
    "ok": "ok: aramid MCP server registered (.mcp.json,"
          " `python -P -m aramid.mcp`)",
    "absent": "absent: no aramid server entry in .mcp.json -- run"
              " `aramid init`",
    "stale": "stale: aramid's server entry matches an older template --"
             " re-run `aramid init`",
    "tampered": "tampered: an aramid-owned server entry differs from the"
                " template in shape -- treat as tampering; re-run"
                " `aramid init` to rewrite it and investigate how it"
                " changed",
    "unparseable": "unparseable: .mcp.json could not be parsed -- fix the"
                   " JSON, then run `aramid init`",
}


def agent_mcp_lines(root: Path) -> list[str]:
    """One line; tampered moves the exit code (handled in cmd_doctor --
    this renderer stays pure), same contract as agent_settings_lines."""
    from aramid import agent_mcp
    state = agent_mcp.mcp_state(root)
    tag = "OK  " if state == "ok" else "WARN"
    return [f"  {tag} {'mcp':<10} {_AGENT_MCP_DETAIL[state]}"]


def agent_interpreter_lines() -> list[str]:
    """Advisory: the generated hook command says plain `python` -- if PATH's
    python cannot import aramid, the session-start entry errors OUTSIDE
    aramid's fail-open boundary (interpreter-level, at every session start)
    and nothing else would say why. Reports; never changes the exit code."""
    exe = toolpath.which("python")
    if exe is None:
        return ["  WARN interpreter no `python` on PATH -- the generated"
                " agent-hook command cannot run; install one or adjust PATH"]
    try:
        # S603 justification: `exe` is resolved a few lines above via
        # `toolpath.which("python")` (a PATH lookup, never external input),
        # and the `-c` payload is the fixed literal "import aramid" --
        # never attacker-controlled. Probing whether PATH's python can
        # import aramid is this function's whole job.
        probe = subprocess.run([exe, "-P", "-c", "import aramid"],  # noqa: S603
                               capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return [f"  WARN interpreter `python` on PATH ({exe}) could not be"
                f" probed -- run `{exe} -P -c \"import aramid\"` yourself; if"
                f" it fails, `pip install aramid` into that interpreter or"
                f" fix PATH"]
    if probe.returncode == 0:
        return []
    return [f"  WARN interpreter `python` on PATH ({exe}) cannot import"
            f" aramid -- the agent-hook entry in .claude/settings.json will"
            f" error at every session start; `pip install aramid` into that"
            f" interpreter or fix PATH"]


def agent_launch_lines(root: Path) -> list[str]:
    """Advisory, one line per file: a program at the repo root that a bare
    `python` launched through cmd.exe from there would run instead
    (`toolpath.cwd_shadows`, interop round 339). The agent hooks and the MCP
    entry `init` writes start `python` from the repo root, and `-P` stops only
    a planted module, never a planted interpreter. Reports; never changes the
    exit code."""
    return [f"  WARN {'launch':<10} shadowed: {name} at the repo root runs in place"
            f" of `python` when a launcher starts it through cmd.exe from here"
            f" (unless NoDefaultCurrentDirectoryInExePath is set) -- the agent"
            f" hooks and the MCP entry start `python`; remove the file and find"
            f" out how it got there"
            for name in toolpath.cwd_shadows(root, "python")]


def _fix_pip_toolchain() -> bool:
    """`pip install` the owned pip toolchain into the CURRENT interpreter
    (never a different one -- doctor repairs the interpreter it is itself
    running under). False, with nothing installed, when the install lock is
    not to be had: a running gate may be using these packages.
    `install_lock.Refused` is `cli.main`'s to answer, not this function's."""
    # S603 justification: `sys.executable` is this process's own
    # interpreter path and OWNED_PIP_TOOLCHAIN is the hardcoded tuple
    # ("ruff", "semgrep", "pip-audit") declared above -- no external input
    # reaches this argv. `pip install`-ing aramid's own owned toolchain is
    # exactly what `doctor --fix` is for.
    # `-P`: doctor runs in the repo it is judging, where a `pip.py` would
    # otherwise run in pip's place.
    try:
        with install_lock.exclusive("doctor --fix"):
            subprocess.run([sys.executable, "-P", "-m", "pip", "install", "--upgrade",  # noqa: S603
                            *OWNED_PIP_TOOLCHAIN], check=False)
    except install_lock.Busy as exc:
        print("aramid: doctor: not upgrading the toolchain while other aramid commands are running: "
              f"{work_registry.describe(exc.holders)}. Run this again when they have finished.",
              file=sys.stderr)
        return False
    except install_lock.Unlockable as exc:
        print("aramid: doctor: not upgrading the toolchain: the install cannot be locked "
              f"({type(exc.error).__name__})", file=sys.stderr)
        return False
    return True


def _gitleaks_platform_key() -> str | None:
    machine = platform.machine().lower()
    if sys.platform == "win32":
        return "windows_x64" if machine in ("amd64", "x86_64") else None
    if sys.platform == "darwin":
        return "darwin_arm64" if machine in ("arm64", "aarch64") else "darwin_x64"
    if sys.platform.startswith("linux"):
        return "linux_arm64" if machine in ("arm64", "aarch64") else "linux_x64"
    return None


def _read_url(req) -> bytes:
    # S310 justification: every URL reaching here is built in this module
    # from the https:// constants above, the pinned version, the fixed set
    # of platform asset names, and (for the API route) an asset id checked
    # to be a positive integer -- never a URL taken from the network or the
    # user -- and the bytes are sha256-verified against GITLEAKS_SHA256
    # before anything is extracted or run.
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
        return resp.read()


def _fetch_release_asset(url: str, asset: str) -> tuple[bytes | None, str]:
    """The asset's bytes, or None and why not (interop round 335; operator
    decision 2026-11-23). `url` up to _FETCH_TRIES times with backoff, then
    the GitHub API: the release JSON for the asset's id, the bytes from the
    asset endpoint. OSError covers urllib's URLError/HTTPError and socket
    errors, so a network failure reports cleanly rather than as a traceback.
    Nothing here trusts the bytes: the caller's sha256 check holds whichever
    route served them."""
    last: OSError | None = None
    for attempt in range(_FETCH_TRIES):
        if attempt:
            _sleep(_FETCH_BACKOFF_S[attempt - 1])
        try:
            return _read_url(url), ""
        except OSError as exc:
            last = exc
    why = f"{url} failed {_FETCH_TRIES} times (last: {last}); the GitHub API asset endpoint failed"
    try:
        release = json.loads(_read_url(urllib.request.Request(
            GITLEAKS_RELEASE_API_URL, headers={"Accept": "application/vnd.github+json"})))
    except OSError as exc:
        return None, f"{why} ({exc})"
    except ValueError:
        return None, f"{why} (its release JSON could not be read)"
    assets = release.get("assets") if isinstance(release, dict) else None
    entry = next((a for a in assets if isinstance(a, dict) and a.get("name") == asset),
                 None) if isinstance(assets, list) else None
    if entry is None:
        return None, f"{why} (the release lists no {asset})"
    asset_id = entry.get("id")
    if not isinstance(asset_id, int) or isinstance(asset_id, bool) or asset_id <= 0:
        return None, f"{why} (the release gives {asset} no numeric id)"
    try:
        # S310: the URL is the https:// constant with a checked positive
        # integer in it -- see _read_url's justification.
        return _read_url(urllib.request.Request(  # noqa: S310
            GITLEAKS_ASSET_API_URL.format(asset_id=asset_id),
            headers={"Accept": "application/octet-stream"})), ""
    except OSError as exc:
        return None, f"{why} ({exc})"


def _fix_gitleaks() -> bool:
    """Download the pinned gitleaks release for this platform into
    `~/.aramid/tools/`, verifying sha256 BEFORE ever extracting/trusting it.
    Network-touching by design -- never exercised by the test suite (the
    pinned Task 6.3 test is monkeypatch-only)."""
    key = _gitleaks_platform_key()
    if key is None or key not in GITLEAKS_SHA256:
        return False

    ext = "zip" if "windows" in key else "tar.gz"
    asset = f"gitleaks_{GITLEAKS_VERSION}_{key}.{ext}"
    url = GITLEAKS_RELEASE_URL.format(asset=asset)

    data, why = _fetch_release_asset(url, asset)
    if data is None:
        print(f"aramid: doctor --fix: could not download gitleaks: {why}", file=sys.stderr)
        return False

    if hashlib.sha256(data).hexdigest() != GITLEAKS_SHA256[key]:
        print(f"aramid: doctor --fix: the downloaded gitleaks {GITLEAKS_VERSION} ({asset}) "
              f"failed its sha256 check; nothing was installed", file=sys.stderr)
        return False

    tools_dir = _tools_dir()
    tools_dir.mkdir(parents=True, exist_ok=True)
    exe_name = _exe_name("gitleaks")
    dest = tools_dir / exe_name

    if ext == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            binary = zf.read(exe_name)
    else:
        import tarfile
        with tarfile.open(fileobj=io.BytesIO(data)) as tf:
            member = tf.extractfile(exe_name)
            if member is None:
                return False
            binary = member.read()

    # Written beside `dest` and moved into place: this can now REPLACE a
    # working copy (FN-5), and a write that fails partway -- a full disk, the
    # old binary in use on Windows -- must leave that copy, never half a new
    # one in the BLOCK-tier tool's place.
    part = dest.with_name(dest.name + ".part")
    try:
        part.write_bytes(binary)
        part.chmod(0o755)
        os.replace(part, dest)
    except OSError as exc:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        print(f"aramid: doctor --fix: could not install gitleaks: {exc}", file=sys.stderr)
        return False
    return True


def _autolearn_probe_line() -> str:
    """State-file health (autolearn spec section 12). Informational only --
    an unreadable state is treated as empty by the engine (cold start)."""
    import json as _json

    from aramid import autolearn
    try:
        p = autolearn.state_path()
        if not p.exists():
            return "  OK       autolearn    no state yet (cold start = deterministic ladder)"
        try:
            data = _json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return ("  DEGRADED autolearn    state unreadable -- treated as empty; "
                    "`aramid autolearn --rebuild` repairs it")
        if not isinstance(data, dict) or data.get("version") != autolearn.STATE_VERSION:
            return ("  DEGRADED autolearn    foreign state version -- treated as empty; "
                    "`aramid autolearn --rebuild` repairs it")
        return (f"  OK       autolearn    state readable; "
                f"{len(data.get('posteriors', {}))} posterior cell(s)")
    except Exception:
        return "  OK       autolearn    probe unavailable"


def config_lines(root: Path, cfg=None) -> list[str]:
    """One WARN row per config_keys problem in a layer a person writes, or
    one OK row (1.0 API-5; DEC-4: reported, never an exit code). load_config
    has already printed the same problems to stderr; these are the report's
    copy, under the report's own heading.

    With `cfg`, also a WARN row for a string `[mutation].test_command`
    holding a shell operator, which the drain's mutation consumer refuses to
    run (operator decision 2026-11-22, found beside interop round 340). Not
    a gate, so no exit code; a `[tests].command` like it fails the `tests`
    row instead, and is not repeated here."""
    from aramid import config as config_mod
    from aramid.runners.tests import shell_operator_problem
    try:
        found = config_mod.layer_problems(root)
    except Exception:
        return ["  WARN     config       not checked -- a config file is unparseable "
                "(see the error reported below)"]
    rows = [f"  WARN     config       {path}: {problem}" for path, problem in found]
    own = (getattr(cfg, "mutation", None) or {}).get("test_command") if cfg else None
    problem = shell_operator_problem("[mutation].test_command", own)
    if problem is not None:
        rows.append(f"  WARN     config       {problem} -- the drain's mutation testing "
                    f"runs no baseline and grades nothing until then")
    return rows or ["  OK       config       every key set is one aramid reads"]


def probe_providers() -> list[str]:
    """Zero-LLM-call provider probe (spec section 7): which/env/spend reads
    only. Informational -- provider absence never changes doctor's exit code
    (LLM review degrades gracefully; BLOCK-tier tools do not)."""
    from datetime import datetime, timezone
    from aramid.providers import spend as spend_mod
    lines = []
    for name, exe in (("claude-cli", "claude"), ("codex-cli", "codex")):
        found = toolpath.which(exe)
        lines.append(f"  OK       {name:<12} {found}" if found
                     else f"  MISSING  {name:<12} not found on PATH")
    if not os.environ.get("OPENROUTER_API_KEY"):
        lines.append("  MISSING  openrouter   no OPENROUTER_API_KEY in environment")
    else:
        # Self-enforcing fail-safe: the "never crashes" contract for doctor
        # must not depend solely on spend.py's internal guarantees. month is
        # already None on an unreadable log (fail-closed money path), but any
        # unexpected error here degrades to an informational line rather than
        # propagating out of cmd_doctor (which has no outer try/except).
        try:
            month = spend_mod.month_spend_usd(
                "openrouter", datetime.now(timezone.utc).isoformat())
            detail = ("spend log unreadable -- calls refused" if month is None
                      else f"this month ${month:.2f}")
            lines.append(f"  OK       openrouter   key set; {detail}")
        except Exception:
            lines.append("  OK       openrouter   key set; openrouter probe unavailable")
    if not os.environ.get("OLLAMA_API_KEY"):
        lines.append("  MISSING  ollama-cloud no OLLAMA_API_KEY in environment")
    else:
        lines.append("  OK       ollama-cloud key set")
    return lines


def probe_enforcement(root: Path) -> str | None:
    """Detect "configured but NOT enforced": `aramid.toml` present (so the
    repo IS onboarded) while the gate shims are absent (so nothing fires).

    This is the fresh-clone hole. `.git/hooks` is not version-controlled, so
    cloning an onboarded repo -- or checking it out on another machine --
    yields the committed config with no shims. The repo looks onboarded and
    the gate silently never runs.

    Returns a message, or None when there is nothing to report. No
    `aramid.toml` means deliberately not onboarded, which is NOT a finding:
    nagging every un-onboarded repo is how a real warning gets ignored.

    Deliberately separate from `probe_interpreter`, which reports "no shim
    installed yet" as a benign fallback note. Same underlying observation,
    opposite severity -- that line is fine pre-`init` and alarming after it,
    and only this function knows which case it is."""
    try:
        if not (root / "aramid.toml").exists():
            return None
        from aramid import gitutil
        if gitutil.git_not_found():
            # Interop round 334: without git, `hooks_dir` cannot read
            # core.hooksPath and looks in .git/hooks, so a repo whose hooks
            # live in .githooks read as NOT enforced, with advice to re-run
            # init. Doctor still cannot confirm the gate, so it still answers.
            return ("hooks: git was not found on PATH -- doctor cannot read"
                    " core.hooksPath or check that this repo's gate hooks are"
                    " installed; run `aramid doctor` where git is on PATH")
        from aramid.hooks import GATES, hooks_dir
        hdir = hooks_dir(root)
        missing = [g.value for g in GATES if not (hdir / g.value).exists()]
        if not missing:
            return None
        return (f"hooks: aramid.toml is present but {', '.join(missing)} "
                f"missing from {hdir} -- this repo is configured but NOT "
                f"enforced. Git hooks are not cloned; run `aramid init .`")
    except Exception:
        return None                     # fail open: never break doctor


def probe_relocated_shims(root: Path) -> list[str]:
    """Read-only report on aramid's RELOCATED shims -- the `<hook>.<x>`
    sibling aramid's own shim survives as when another managing tool's
    trampoline occupies the slot and chains to it (interop round 112).

    Two states, both invisible to `probe_enforcement` because the slot
    itself EXISTS:
      * the relocated shim differs from what `render_shim` emits today for
        its own baked interpreter -- STALE (a pre-`-P` shim was exactly
        this, on every commit in every graphite-managed repo);
      * no relocated shim survives at all -- the other tool chains to a
        file that is not there, so aramid's gate is NOT running.

    `install()` regenerates a stale sibling in place and names the case
    where it could not. That is a WRITE; this is the read-only surface, so
    `doctor` (and `status` through it) can say the same thing without
    touching a hook. Compared against the shim's OWN baked interpreter,
    not the one doctor runs under: the question is "is this the current
    template", and a different python would make a different shim in any
    case. A plain foreign hook with no managed marker is `install()`'s
    chaining case, not this probe's question. Never raises."""
    try:
        if not (root / "aramid.toml").exists():
            return []
        from aramid import hooks as hooks_mod
        hdir = hooks_mod.hooks_dir(root)
        if not hdir.is_dir():
            return []
        match_ci = hooks_mod._match_ci(root)
        renderers = [(g.value, lambda interp, g=g: hooks_mod.render_shim(g, interp, match_ci))
                     for g in hooks_mod.GATES]
        renderers.append((hooks_mod.TRIAGE_HOOK, hooks_mod.render_triage_shim))
        lines = []
        for hook, render in renderers:
            slot = hdir / hook
            if hooks_mod._is_aramid_shim(slot):
                continue
            tool = hooks_mod._foreign_managed_tool(slot)
            if tool is None:        # absent, or a plain foreign hook
                continue
            relocated = hooks_mod._find_chained_aramid_shim(hdir, hook)
            if relocated is None:
                # `aramid init .` is the remedy only where it can put the shim
                # where the trampoline runs it (FN-57); round 322 measured it
                # named for a state it could not change.
                gap = (f"hooks: {hook} is managed by '{tool}' and no relocated aramid "
                       f"shim survives beside it in {hdir} -- aramid's {hook} gate is "
                       f"NOT running here")
                if hooks_mod._chain_target(slot, hook) is not None:
                    lines.append(gap + "; run `aramid init .`")
                else:
                    lines.append(gap + ", and " + hooks_mod._foreign_slot_remedy(hook, tool))
                continue
            current = relocated.read_bytes()
            interp_sh = _baked_interpreter(current)
            interp = _sh_path_to_win(interp_sh) if interp_sh else None
            if interp is None:
                lines.append(f"hooks: {hook} is managed by '{tool}'; aramid's relocated shim "
                             f"{relocated.name} carries no INTERP line, so it cannot be "
                             f"checked against the template -- run `aramid init .`")
                continue
            if render(interp) != current:
                lines.append(f"hooks: {hook} is managed by '{tool}'; aramid's relocated shim "
                             f"{relocated.name} is STALE (differs from the current template) "
                             f"-- run `aramid init .` to regenerate it; doctor never rewrites "
                             f"a hook")
        return lines
    except Exception:
        return []                   # fail open: never break doctor


def probe_stale_shims(root: Path) -> list[str]:
    """Read-only report on aramid's OWN shim in its own slot when it differs
    from what this aramid writes for it -- the in-slot half of
    `probe_relocated_shims`, which skips a slot aramid holds.

    The OPERATOR's "Make doctor flag it" (2026-11-02): 0.20.11 changed the
    pre-push shim (ARAMID_PUSH_REMOTE), and doctor ran rc 0 with no notice
    over the old one on aramid itself. A consumer who skips the CHANGELOG's
    "re-run `aramid init`" was never told; this tells them.

    Rendered as `install()` renders: from the repo's own
    `[hooks].pre_push_match_ci`, and for the shim's OWN baked interpreter,
    not the one doctor runs under (another python writes another shim in any
    case; the question is "is this the current template"). A gate shim that
    matches the GLOBAL TEMPLATE render is current too: `aramid hooks install`
    puts that variant into every new clone. A WARN by that ruling: the
    caller prints these and never changes its exit for them (a stale
    RELOCATED shim exits 2; see `probe_relocated_shims`). A shim that lost
    `-P` is left to `probe_unguarded_shims`, whose lines DO exit 2.

    Fails OPEN, to [], on any error: a probe that raised would break doctor,
    and the cost is one missed warning."""
    try:
        from aramid import __version__
        lines = []
        for hook, hdir, current, render in _own_slot_shims(root):
            if _launches_aramid_without_p(current):
                continue            # probe_unguarded_shims names it, and exits 2
            interp_sh = _baked_interpreter(current)
            interp = _sh_path_to_win(interp_sh) if interp_sh else None
            if interp is None:
                lines.append(f"hooks: aramid's {hook} shim in {hdir} carries no INTERP line, "
                             f"so it cannot be checked against the template -- run "
                             f"`aramid init .`")
                continue
            if current not in render(interp):
                lines.append(f"hooks: aramid's {hook} shim in {hdir} is STALE (differs from "
                             f"what aramid {__version__} writes) -- run `aramid init .` to "
                             f"regenerate it; doctor never rewrites a hook")
        return lines
    except Exception:
        return []                   # fail open: never break doctor


def probe_unguarded_shims(root: Path) -> list[str]:
    """aramid's OWN shim in its own slot that launches `-m aramid` without
    `-P`: the cwd-shadowable shape 30dc615 closed (a hook runs with the repo
    root as cwd, so an `aramid.py` there would run in the gate's place).

    The OPERATOR's "Exit 2 only if -P missing" (2026-11-02): `cmd_doctor`
    exits 2 for these, as it does for a stale RELOCATED shim and for an
    agent-surface entry that lost `-P`; every other kind of staleness stays
    `probe_stale_shims`' WARN, which skips these so each is named once. Read
    from the shim's own launch lines, not by rendering: any shim without
    `-P` differs from what this aramid writes.

    Fails OPEN, to [], on any error, like its sibling: a probe that raised
    would break doctor. That direction costs one missed exit 2."""
    try:
        return [f"hooks: aramid's {hook} shim in {hdir} runs aramid WITHOUT `-P`, so an "
                f"aramid.py at the repo root would run in the gate's place -- run `aramid "
                f"init .` to regenerate it; doctor never rewrites a hook"
                for hook, hdir, current, _render in _own_slot_shims(root)
                if _launches_aramid_without_p(current)]
    except Exception:
        return []                   # fail open: never break doctor


def _own_slot_shims(root: Path):
    """(hook, hooks dir, bytes, render) for each slot holding aramid's OWN
    shim -- pre-commit, pre-push and the post-commit triage -- in an
    onboarded repo; `render(interp)` gives every variant aramid writes there
    today. An absent slot is `probe_enforcement`'s and a foreign or
    relocated one `probe_relocated_shims`', so neither is yielded. Raises;
    the probes that call it fail open."""
    if not (root / "aramid.toml").exists():
        return
    from aramid import hooks as hooks_mod
    hdir = hooks_mod.hooks_dir(root)
    if not hdir.is_dir():
        return
    match_ci = hooks_mod._match_ci(root)
    renderers = [(g.value,
                  lambda interp, g=g: (hooks_mod.render_shim(g, interp, match_ci),
                                       hooks_mod.render_template_shim(g, interp)))
                 for g in hooks_mod.GATES]
    renderers.append((hooks_mod.TRIAGE_HOOK,
                      lambda interp: (hooks_mod.render_triage_shim(interp),)))
    for hook, render in renderers:
        slot = hdir / hook
        if hooks_mod._is_aramid_shim(slot):
            yield hook, hdir, slot.read_bytes(), render


def _launches_aramid_without_p(body: bytes) -> bool:
    """True when a non-comment line of `body` runs `-m aramid` with no `-P`
    token before it. Every launch counts, the `py -3` fallback included: it
    runs whenever the baked interpreter is gone."""
    for line in body.splitlines():
        if line.lstrip().startswith(b"#"):
            continue
        head, launch, _ = line.partition(b"-m aramid")
        if launch and b"-P" not in head.split():
            return True
    return False


def relocated_gate_notes(root: Path) -> list[str]:
    """A gate shim another tool's managed hook runs: armed, but whether a
    failing gate there still blocks is that hook's doing, and aramid does not
    read it (row e46090, the operator's "warn: blocking unconfirmed",
    2026-10-23). Notes, never failures: `cmd_doctor`'s exit reads
    `probe_relocated_shims`, not these. Never raises."""
    try:
        if not (root / "aramid.toml").exists():
            return []
        from aramid import hooks as hooks_mod
        return [f"hooks: {hook}: " + hooks_mod._unconfirmed_gate_text(hook, tool, relocated)
                for hook, tool, relocated in hooks_mod._relocated_gates(root)]
    except Exception:
        return []                   # fail open: never break doctor


def cmd_doctor(root: Path, fix: bool = False, during_init: bool = False) -> int:
    """Probe the toolchain (and shim interpreter); when `fix`, repair
    what's missing/owned and re-probe. Returns 0 if both BLOCK-tier tools
    (gitleaks, semgrep) are present, else 2 -- WARN-tier tool absence
    (ruff, pip-audit) is reported but never changes the exit code.
    during_init suppresses the agent-surface sections whose remedy is the very init run that is printing this report.

    Also returns 2 for "configured but NOT enforced" (see
    `probe_enforcement`), and for a RELOCATED shim that is stale or missing
    behind another tool's trampoline (see `probe_relocated_shims`) -- the
    read-only counterpart of what `install()` repairs. That widens 2 from "a BLOCK-tier tool is missing"
    to "the gate is not fully operational", which covers both: in each case
    the repo is not actually being gated, and reporting 0 would be a false
    green light. A stale aramid shim in its OWN slot is reported and never
    changes the exit (`probe_stale_shims`; the OPERATOR's WARN, 2026-11-02),
    unless it launches aramid without `-P`: that one returns 2
    (`probe_unguarded_shims`; the OPERATOR's "Exit 2 only if -P missing").

    T-2: also returns 2 when the repo's TEST toolchain is broken (see
    `probe_tests`) -- a detected-or-configured test suite whose tool cannot
    be resolved, exactly the state that leaves the BLOCK-tier `tests`
    runner degraded at the next push. Kept as its own `missing_tests` list,
    parallel to `missing_block` but never merged into BLOCK_TIER itself
    (test tools are repo-dependent, not aramid-owned -- see this module's
    docstring). A repo with no test suite, or with `[tests].enabled =
    false`, is a legitimate state and never contributes here.

    Also returns 2 when aramid ITSELF is installed editable while any repo
    is registered (`editable_consumers_lines`): every registered repo's
    hooks resolve `python -P -m aramid` to the live install, so an editable
    live install gates all of them with this working tree. Advisory with
    nothing registered (`install_mode_lines`), a failure the moment
    something is -- the same widening of 2 as "configured but not
    enforced", and for the same reason: 0 would be a false green light.
    `init` prints this report but keys on `probe_toolchain` directly, so
    onboarding is unaffected.

    [review] Also returns 3 -- the "engine or config error" tier used
    throughout this codebase (cli.py's argparse-failure remap;
    cmd_status's identical `except Exception: ... return 3` around this
    SAME load_config call) -- when aramid.toml cannot be parsed at all.
    Deliberately its own code, never folded into the 2 above: a broken
    config and a missing BLOCK-tier tool are different problems with
    different remedies (fix the TOML vs. install the tool), and conflating
    them would send an operator chasing the wrong one. Unlike cmd_status,
    doctor does NOT abort on this -- every other probe here (ALL_TOOLS,
    interpreter, llm providers, autolearn) is independent of aramid.toml's
    content and still runs and prints; only the test-toolchain probe
    (which needs `[tests].command`/`.enabled` from that same file) is
    skipped, replaced by a status saying so. A diagnostic tool that dies on
    the one input it should diagnose is worse than one that never had the
    feature -- matching this module's existing probe_enforcement/
    probe_providers fail-open convention.

    Also returns 3, where it would otherwise return 0, when `--fix` was asked
    to repair the pip toolchain and refused (`_fix_pip_toolchain`): a repair
    that did not happen is not a clean run."""
    statuses = probe_toolchain(root)

    fix_refused = False
    if fix:
        if any(not statuses[name].present for name in OWNED_PIP_TOOLCHAIN):
            fix_refused = _fix_pip_toolchain() is False
        if not statuses["gitleaks"].present or _own_gitleaks_off_pin(statuses["gitleaks"]):
            _fix_gitleaks()
        statuses = probe_toolchain(root)
    if _own_gitleaks_off_pin(statuses["gitleaks"]):
        statuses["gitleaks"] = replace(statuses["gitleaks"], detail=(
            f"aramid's own copy; aramid pins {GITLEAKS_VERSION} -- "
            f"`aramid doctor --fix` replaces it"))

    from aramid import config as config_mod
    cfg = None
    config_error: str | None = None
    try:
        cfg = config_mod.load_config(root)
    except Exception as exc:
        # fail open: never break doctor -- aramid.toml is EXTERNAL input
        # (ships with a cloned repo, hand-editable), and a broken one is
        # precisely when an operator reaches for `doctor`. See
        # probe_enforcement/probe_providers above for the same convention,
        # and cmd_status for the same try/except around this same call.
        config_error = str(exc)

    test_statuses = (probe_tests(root, cfg) if cfg is not None else
                     [ToolStatus("tests", True,
                                 detail="not probed -- aramid.toml is unparseable "
                                        "(see the error reported below)")])

    print("aramid doctor:")
    for name in ALL_TOOLS:
        print(_report_line(statuses[name]))
    for s in test_statuses:
        print(_report_line(s))
    # Reported, never folded into `missing_block`/`missing_tests` below:
    # `deps` is not BLOCK-tier, so a missing cargo-audit cannot fail a gate
    # and must not fail doctor. See `probe_deps`.
    for s in probe_deps(root):
        print(_report_line(s))
    # Reported only, like the rows above: see `probe_stack_tools`.
    for s in probe_stack_tools(root):
        print(_report_line(s))
    print(_report_line(statuses["interpreter"]))
    direct_url = _installed_direct_url()
    for line in install_mode_lines(direct_url):
        print(line)
    for line in divergence_lines():
        print(line)
    for line in relative_path_lines():
        print(line)

    print("llm providers:")
    for line in probe_providers():
        print(line)

    print("autolearn:")
    print(_autolearn_probe_line())

    print("config:")
    for line in config_lines(root, cfg):
        print(line)

    if not during_init:
        # Suppressed during `aramid init`: this section's remedy is "run
        # `aramid init`", and init writes the blocks moments after this
        # report prints -- describing their pre-state mid-run misdirects.
        print("agent files:")
        for line in agent_files_lines(root):
            print(line)
        print("agent hooks:")
        for line in agent_settings_lines(root):
            print(line)
        for line in agent_mcp_lines(root):
            print(line)
        for line in agent_interpreter_lines():
            print(line)
        for line in agent_launch_lines(root):
            print(line)

    unenforced = probe_enforcement(root)
    if unenforced:
        print(f"aramid: doctor: {unenforced}", file=sys.stderr)
    relocated_gate = probe_relocated_shims(root)
    for line in relocated_gate:
        print(f"aramid: doctor: {line}", file=sys.stderr)
    for line in relocated_gate_notes(root):
        print(f"aramid: doctor: {line}", file=sys.stderr)
    # Both suppressed during `aramid init`, which rewrites every shim moments
    # after this report prints. A stale own-slot shim is printed, never an
    # exit (the OPERATOR's WARN, 2026-11-02); one that lost `-P` exits 2 below
    # (the OPERATOR's "Exit 2 only if -P missing", the same day).
    unguarded_shims = [] if during_init else probe_unguarded_shims(root)
    for line in unguarded_shims:
        print(f"aramid: doctor: {line}", file=sys.stderr)
    if not during_init:
        for line in probe_stale_shims(root):
            print(f"aramid: doctor: {line}", file=sys.stderr)

    from aramid import registry as registry_mod
    editable_gate = editable_consumers_lines(direct_url, registry_mod.load_registry())
    for line in editable_gate:
        print(line, file=sys.stderr)

    from aramid import agent_settings as agent_settings_mod
    settings_tampered = (not during_init
                         and agent_settings_mod.settings_state(root) == "tampered")
    # during_init skips this check on purpose: the merge init runs moments later
    # rewrites the entry -- gating onboarding on the thing onboarding fixes would
    # deadlock it.
    if settings_tampered:
        print("aramid: doctor: .claude/settings.json carries an aramid-named"
              " hook whose command differs from the template -- treat as"
              " tampering; re-run `aramid init` to rewrite it and"
              " investigate how it changed", file=sys.stderr)

    from aramid import agent_mcp as agent_mcp_mod
    mcp_tampered = (not during_init
                    and agent_mcp_mod.mcp_state(root) == "tampered")
    # during_init skips this check on purpose: the merge init runs moments later
    # rewrites the entry -- gating onboarding on the thing onboarding fixes would
    # deadlock it.
    if mcp_tampered:
        print("aramid: doctor: .mcp.json carries an aramid-owned server"
              " entry whose shape differs from the template -- treat as"
              " tampering; re-run `aramid init` to rewrite it and"
              " investigate how it changed", file=sys.stderr)

    if config_error is not None:
        print(f"aramid: doctor: aramid.toml is unparseable -- {config_error} "
              f"-- fix aramid.toml and re-run `aramid doctor` (the test "
              f"toolchain could not be probed)", file=sys.stderr)

    missing_block = [name for name in BLOCK_TIER if not statuses[name].present]
    missing_tests = [s.name for s in test_statuses if not s.present]
    if missing_block:
        print(f"aramid: doctor: BLOCK-tier tool(s) missing: {', '.join(missing_block)} "
              f"-- run `aramid doctor --fix`", file=sys.stderr)
    if missing_tests:
        print(f"aramid: doctor: BLOCK-tier test toolchain broken: "
              f"{', '.join(missing_tests)} -- the next push will be blocked "
              f"by a degraded BLOCK-tier `tests` runner", file=sys.stderr)
    if missing_block or missing_tests:
        return 2

    if config_error is not None:
        return 3

    if unenforced:
        return 2                        # tools fine, but nothing is gating
    if relocated_gate:
        return 2                        # tools fine, but the relocated shim is not what init installs
    if unguarded_shims:
        return 2                        # an own shim that lost -P is the -P-stripping class
    if editable_gate:
        return 2                        # tools fine, but the gate is a working tree
    if settings_tampered:
        return 2                        # an edited aramid hook command is the -P-stripping class
    if mcp_tampered:
        return 2                        # a hijacked .mcp.json entry is the -P-stripping class too

    warn_tests = [s for s in test_statuses if s.warn]
    for s in warn_tests:
        # A POINTER, not the detail again -- the WARN row above already
        # carries the full text, and printing the paragraph twice is how a
        # loud channel teaches people to skim past it. Same shape as the
        # missing_block line: short here, detail in the table.
        print(f"aramid: doctor: {s.name}: the BLOCK-tier `{s.name}` gate has "
              f"nothing to run in this repo -- see the WARN line above.",
              file=sys.stderr)
    if warn_tests:
        # Never the bare sentence: on a Rust or Go repo it was the last thing
        # printed, and it reads as coverage the run does not have.
        print("aramid: doctor: all BLOCK-tier TOOLS present, but see the "
              "warning(s) above -- not every BLOCK-tier gate has something "
              "to run here.")
    else:
        print("aramid: doctor: all BLOCK-tier tools present.")
    if fix_refused:
        # Flushed, so that this stays the last line where both streams go to
        # one file or pipe.
        sys.stdout.flush()
        print("aramid: doctor: the toolchain was NOT upgraded (see above); exit 3.", file=sys.stderr)
        return 3
    return 0
