"""deps adapter -- dependency CVE audit for Python (pip-audit) and JS
(npm/pnpm/yarn), lockfile-keyed cache with a 24h TTL.

Python: `pip-audit -r <requirements*.txt> -f json` over every
requirements*.txt found at the repo root; with none, `pip-audit <root>
-f json` (project-path mode) when pyproject.toml carries a `[project]`
table, which is the dependency source pip-audit resolves there. Neither
-> MISSING. The two modes never combine (pip-audit refuses `-r` beside a
project path), so requirements files keep precedence -- the behaviour
every requirements-based repo already had. A tool-only pyproject (no
`[project]` table) is NOT a source: pip-audit exits 1 with empty stdout on
it, and 1 is in the OK set ("vulnerabilities found"), so asking would
read as a clean audit. `python_sources()` is the one predicate; pipeline
applicability, toolset expectation and doctor all call it rather than
globbing themselves. pip-audit against a repo venv is not implemented.
pip-audit's own JSON output carries no per-vulnerability severity field at
all (verified against pip_audit/_format/json.py upstream); per design doc §3
("advisories with no severity data default to WARN"), every pip-audit
finding uses a constant "low" severity_raw so policy.classify (task 5.1)
resolves it to WARN, never BLOCK.

JS: dispatched by lockfile presence -- `npm audit --json` / `pnpm audit
--json` / `yarn npm audit --json`. The three tools' JSON shapes are NOT
compatible with each other:
  - npm (v7+, "vulnerabilities" keyed by package name, each with a "via"
    array carrying severity/title/url) -- this shape is authoritative
    (widely documented, npm's own schema).
  - pnpm ({"report": {"advisories": {<id>: {...}}}}) -- reconstructed from
    documentation/community reports, not a live capture; flagged as an
    assumption to verify in integration.
  - yarn (Berry >=4.0.1) emits NDJSON, one JSON object per line, each
    shaped {"value": "<pkg>@<version>", "children": {"ID", "Issue",
    "Severity", "URL", ...}} -- confirmed via yarnpkg/berry#5892, but only
    for the >=4.0.1 wire format; older Yarn Berry/Classic emit a different
    single-JSON-document shape and are not handled here.

Cache: `.aramid/cache/deps-<sha256(lockfile bytes)>.json`, 24h TTL. "lockfile"
means the JS lockfile for the JS path, and the concatenated bytes of all
discovered requirements*.txt files for the Python path (pip has no lockfile
in the brief's scope). `ctx.force_refresh` (a RunContext field, default
False; `run_gate` sets it True for mode=="all") bypasses a fresh cache, so
`check --all` re-audits instead of serving a <=24h cache.

Mixed-stack repos (both requirements*.txt AND a JS lockfile -- a common
full-stack layout): `run()` runs BOTH `run_python()` and `run_js()` rather
than picking one and silently skipping the other. Since the Runner
protocol is one `run()` -> one RunnerResult, the two sub-results are
attached to the combined result via an ad-hoc `.sub_results` attribute
(not a declared RunnerResult field) instead
of being serialized/lossily merged into `.raw` -- each sub-result keeps its
own `.state`/`.tool`/`.returncode` intact. `parse()` checks for
`.sub_results` first and recurses into each. NOTE for Task 5.3: collapsing
two independent results into one top-level `.state` is inherently lossy --
the combined state is OK if *either* side is OK, so a caller that only
checks the combined `.state` can miss one side having CRASHED/TIMEOUT.
A consumer that needs to gate on "did BOTH audits succeed" must inspect
`.sub_results` directly (or call `run_python`/`run_js` independently, both
still exported for exactly this reason).
"""
import dataclasses
import hashlib
import json
import re
import time
import tomllib
from pathlib import Path

from aramid import toolpath
from aramid.detectors import detect_package_manager, nested_js_dirs
from aramid.normalizer import RawFinding
from aramid.runners.base import RunnerResult, ToolState, run_subprocess
from aramid.runners._util import json_or_crashed, relativize

NAME_PIP_AUDIT = "pip-audit"
PYPROJECT = "pyproject.toml"
NAME_CARGO_AUDIT = "cargo-audit"
# A DISTINCT tool name, not a rule namespace under NAME_CARGO_AUDIT: keeping
# it out of `policy._DEPS_TOOLS` is guarantee 1 of three (see
# `_parse_cargo_warnings`), and a separate tool also keeps these findings'
# fingerprints disjoint from the blocking advisory path, so a crate that is
# unmaintained today and CVE'd tomorrow produces two distinct findings rather
# than one mutating in place.
NAME_CARGO_AUDIT_WARNINGS = "cargo-audit-warnings"
# Only for an audit run outside a gate (a context with no `gate_deadline`).
# Inside one, every audit gets what is left of the gate's budget
# (`_time_left`, operator decision 2026-12-03): this fixed 180 s refused
# pushes under `--strict` while the gate had an hour left, because pip-audit
# queries PyPI once per dependency, one after another, and on a slow network
# that alone took 57 s for 84 dependencies (measured on this repo).
TIMEOUT_S = 180.0
CACHE_TTL_S = 24 * 3600

# pip-audit's JSON output never carries severity -- see module docstring.
_PIP_AUDIT_SEVERITY_RAW = "low"

# Documented exit-code contracts: 0 = clean, 1 = vulnerabilities/issues
# found. Anything else means the tool errored before producing a report
# (pip-audit and all three JS audit tools share this 0/1 convention).
_OK_RETURNCODES = frozenset({0, 1})

_LOCKFILES = {"npm": "package-lock.json", "pnpm": "pnpm-lock.yaml", "yarn": "yarn.lock",
              # Not a package-manager key like the three above (cargo the
              # package manager and cargo-audit the security tool are
              # different names, unlike npm/pnpm/yarn where the audit
              # subcommand shares its package manager's name) -- present
              # here only so _shape_drift_finding(NAME_CARGO_AUDIT) resolves
              # the right lockfile path, not for _lockfile_path's
              # package-manager-keyed JS dispatch.
              NAME_CARGO_AUDIT: "Cargo.lock"}
_JS_AUDIT_ARGV = {
    "npm": ["npm", "audit", "--json"],
    "pnpm": ["pnpm", "audit", "--json"],
    "yarn": ["yarn", "npm", "audit", "--json"],
}
_CARGO_LOCKFILE = "Cargo.lock"


# ---------------------------------------------------------------- cache ----

def _cache_path(root: Path, key_bytes: bytes) -> Path:
    digest = hashlib.sha256(key_bytes).hexdigest()
    return root / ".aramid" / "cache" / f"deps-{digest}.json"


def _read_cache(path: Path) -> str | None:
    if not path.exists():
        return None
    if time.time() - path.stat().st_mtime > CACHE_TTL_S:
        return None
    # UTF-8 both ways, never the locale code page: the content is a tool's
    # output that run_subprocess already decoded as UTF-8, and npm, pnpm,
    # yarn and cargo-audit do not escape non-ASCII. On cp1252 a character it
    # cannot hold raised UnicodeEncodeError at the write, which crashed the
    # deps runner. A file that will not decode -- one written in the code
    # page before this, or a corrupt one -- is a miss, and the audit re-runs.
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _write_cache(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


# --------------------------------------------------------------- python ----

def _find_requirements(root: Path) -> list[Path]:
    return sorted(p for p in root.glob("requirements*.txt") if p.is_file())


def _pyproject_with_project_table(root: Path) -> Path | None:
    """pyproject.toml when it parses and declares a `[project]` table --
    the only shape pip-audit's project-path mode accepts. A file that is
    missing, unreadable, malformed or tool-only reads as no source."""
    path = root / PYPROJECT
    if not path.is_file():
        return None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    return path if isinstance(data.get("project"), dict) else None


def python_sources(root: Path) -> list[Path]:
    """The files pip-audit would audit here: every requirements*.txt at the
    root, else the pyproject.toml with a `[project]` table, else nothing.
    THE predicate for "does the Python dependency audit apply" -- shared by
    run_python, pipeline._is_applicable, toolset.expected_tool_names and
    doctor.probe_deps so the four cannot drift."""
    reqs = _find_requirements(root)
    if reqs:
        return reqs
    pyproject = _pyproject_with_project_table(root)
    return [pyproject] if pyproject is not None else []


def _locate_dependency(root: Path, pkg_name: str) -> tuple[str, int]:
    """Best-effort: the source line naming pkg_name -- a requirements*.txt
    line, or the `[project]` dependency entry in pyproject.toml (project
    mode). Falls back to line 1 of the first source."""
    sources = python_sources(root)
    want = pkg_name.lower().replace("_", "-")
    for src in sources:
        try:
            lines = src.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            continue
        for i, line in enumerate(lines, start=1):
            if line.strip().strip("'\",").lower().replace("_", "-").startswith(want):
                return relativize(str(src), root), i
    if sources:
        return relativize(str(sources[0]), root), 1
    return "requirements.txt", 1


def run_python(ctx) -> RunnerResult:
    sources = python_sources(ctx.root)
    if not sources:
        return RunnerResult(NAME_PIP_AUDIT, ToolState.MISSING)
    reqs = [s for s in sources if s.name != PYPROJECT]

    key_bytes = b"\x00".join(s.read_bytes() for s in sources)
    cache_path = _cache_path(ctx.root, key_bytes)
    if not getattr(ctx, "force_refresh", False):
        cached = _read_cache(cache_path)
        # A cached entry that is not a report (a `{}` written before the
        # shape check) is a miss, not 24 hours of clean audits.
        if cached is not None and _is_pip_audit_report(cached):
            return RunnerResult(NAME_PIP_AUDIT, ToolState.OK, raw=cached)

    argv = ["pip-audit"]
    if reqs:
        for r in reqs:
            argv += ["-r", str(r)]
    else:
        argv.append(str(ctx.root))  # project-path mode: the [project] table
    argv += ["-f", "json"]

    result = _retried(lambda: _within_deadline(
        ctx, NAME_PIP_AUDIT, lambda timeout_s: _audit_once(argv, ctx.root, timeout_s)))
    if result.state is ToolState.CRASHED:
        return _no_report(result, _pip_audit_said(result.stderr))
    if result.state is ToolState.OK:
        _write_cache(cache_path, result.raw)
    return result


def _retried(once) -> RunnerResult:
    """`once()`, and once more when it CRASHED (operator decision
    2026-11-25): the pip-audit seen failed to upgrade pip inside its
    temporary venv, a one-off, and under `--strict` a crashed audit refuses
    the push. Not for TIMEOUT or MISSING: a second run would double a
    timeout, and a missing tool stays missing. The durations add up."""
    result = once()
    if result.state is ToolState.CRASHED:
        first = result
        result = once()
        result = dataclasses.replace(result, duration_s=first.duration_s + result.duration_s)
    return result


def _time_left(ctx) -> float:
    """How long the next audit launch may run: what is left of the gate's
    budget, or `TIMEOUT_S` for a context built outside a gate. The runners
    of a gate run side by side under that one budget, and the audits of a
    mixed repo run one after another in this runner, so each launch asks
    afresh. Zero or less means no time is left."""
    deadline = getattr(ctx, "gate_deadline", None)
    return TIMEOUT_S if deadline is None else deadline - time.monotonic()


def _within_deadline(ctx, tool: str, launch) -> RunnerResult:
    """`launch(timeout_s)` with the time left, or a TIMEOUT without
    launching anything once none is: the gate has already given up on this
    runner, and a process started then would only outlive it."""
    timeout_s = _time_left(ctx)
    if timeout_s <= 0:
        return RunnerResult(tool, ToolState.TIMEOUT)
    return launch(timeout_s)


def _no_report(result: RunnerResult, said: str) -> RunnerResult:
    """A CRASHED audit's degraded reason, in the tool's own words."""
    return dataclasses.replace(
        result, reason=f"crashed (exit {result.returncode}): no report after a retry -- {said}")


def _audit_once(argv: list[str], root: Path, timeout_s: float = TIMEOUT_S) -> RunnerResult:
    """One pip-audit run, judged: OK only with a report on stdout. Calls the
    module's own `run_subprocess` binding, so a test's patch reaches it."""
    ran = run_subprocess(argv, root, timeout_s)
    judged = json_or_crashed(NAME_PIP_AUDIT, ran, _OK_RETURNCODES, empty="{}")
    if judged.state is ToolState.OK and not _is_pip_audit_report(judged.raw):
        # What pip-audit printed, not the "{}" json_or_crashed read empty
        # stdout as: the log shows the run as it was.
        return RunnerResult(NAME_PIP_AUDIT, ToolState.CRASHED, ran.raw, ran.stderr,
                            ran.duration_s, ran.returncode)
    return judged


def _is_pip_audit_report(raw: str | None) -> bool:
    """Is this pip-audit's JSON report? An object whose `dependencies` is a
    list, present even with nothing to audit: pip-audit 2.10.1 reports an
    empty requirements file as `{"dependencies": [], "fixes": []}` (measured
    2026-11-25). Its `_fatal` path exits 1 -- the code for "vulnerabilities
    found", so in `_OK_RETURNCODES` -- with nothing on stdout, and
    `json_or_crashed` reads empty stdout as "{}". Without this check that run
    was a clean audit and in the run's scope, so earlier pip-audit rows could
    close as gone (seen 2026-11-24: a gate test's baseline audit)."""
    try:
        data = json.loads(raw or "")
    except ValueError:
        return False
    return isinstance(data, dict) and isinstance(data.get("dependencies"), list)


_SAID_CAP = 300
_LOGGED_ERROR = re.compile(r"^ERROR:(?:pip_audit[\w.]*:)?")


def _pip_audit_said(stderr: str | None) -> str:
    """What pip-audit said about a run with no report: its first logged
    ERROR line without the `ERROR:pip_audit._cli:` prefix (after a connection
    error `_fatal` logs two lines, and the first names the error), else its
    last line, such as a traceback's exception. Capped at `_SAID_CAP`."""
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    errors = [ln for ln in lines if ln.startswith("ERROR:")]
    if errors:
        said = _LOGGED_ERROR.sub("", errors[0]).strip()   # anchored: one match at most
    elif lines:
        said = lines[-1]
    else:
        said = "nothing on stderr"
    return said[:_SAID_CAP]


def parse_pip_audit(result: RunnerResult, ctx) -> list[RawFinding]:
    if result.state is not ToolState.OK:
        return []
    data = json.loads(result.raw or "{}")
    findings = []
    for dep in data.get("dependencies", []):
        if dep.get("skip_reason"):
            continue
        for vuln in dep.get("vulns", []):
            file_, line = _locate_dependency(ctx.root, dep["name"])
            desc = vuln.get("description") or vuln["id"]
            findings.append(RawFinding(
                tool=NAME_PIP_AUDIT,
                rule=vuln["id"],
                severity_raw=_PIP_AUDIT_SEVERITY_RAW,
                file=file_,
                line=line,
                message=f"{dep['name']} {dep['version']}: {desc}",
            ))
    return findings


# -------------------------------------------------------------------- js ----

def _lockfile_path(root: Path, pm: str) -> Path | None:
    name = _LOCKFILES.get(pm)
    if not name:
        return None
    p = root / name
    return p if p.exists() else None


def run_js(ctx) -> RunnerResult:
    """The audit of a JS project at the repository root."""
    return _audit_dir(ctx, ctx.root, ctx.pkg_manager or detect_package_manager(ctx.root))


def _audit_dir(ctx, directory: Path, pm: str | None) -> RunnerResult:
    """One JS project's audit: `directory` holds the lockfile and is the
    working directory; the cache stays under the repository's `.aramid/`.

    The launch gets the time the gate has left and none past its deadline
    (`_within_deadline`). Several subdirectory projects are audited one
    after another, so a fixed timeout would let the third slow one run on
    while the gate had already abandoned the runner."""
    if not pm or pm not in _JS_AUDIT_ARGV:
        return RunnerResult(_NO_MANAGER, ToolState.MISSING)
    lockfile = _lockfile_path(directory, pm)
    if lockfile is None:
        return RunnerResult(pm, ToolState.MISSING)

    cache_path = _cache_path(ctx.root, lockfile.read_bytes())
    if not getattr(ctx, "force_refresh", False):
        cached = _read_cache(cache_path)
        # yarn's clean audit is empty NDJSON, so only the JSON tools' cache
        # can hold a placeholder.
        if cached is not None and (pm == "yarn" or not _cached_placeholder(cached)):
            # A cached payload is still shape-checked at parse time (parse runs
            # on every result, fresh or cached), so an unrecognized shape can't
            # hide behind the cache -- it surfaces as an advisory WARN either way.
            return RunnerResult(pm, ToolState.OK, raw=cached)

    result = _retried(lambda: _within_deadline(
        ctx, pm, lambda timeout_s: _js_audit_once(pm, directory, timeout_s)))
    if result.state is ToolState.CRASHED:
        return _no_report(result, _audit_said(result.raw, result.stderr))
    if result.state is ToolState.OK:
        _write_cache(cache_path, result.raw)
    return result


# The result name of a JS project with no package manager aramid can audit.
_NO_MANAGER = "deps-js"


def js_dirs_of(ctx) -> tuple[str, ...]:
    """The subdirectory JS projects of this run: what the gate computed, or
    a fresh walk for a context built without it (`RunContext.js_dirs`)."""
    dirs = getattr(ctx, "js_dirs", None)
    return tuple(nested_js_dirs(ctx.root)) if dirs is None else tuple(dirs)


def nested_js_managers(root: Path, js_dirs) -> dict[str, list[str]]:
    """Package manager -> the subdirectory projects it audits, each sorted.
    No directory is dropped: one whose manager cannot be named any more (its
    lockfile went after discovery) is listed under `_NO_MANAGER`, which
    audits nothing and reports MISSING."""
    out: dict[str, list[str]] = {}
    for d in sorted(js_dirs):
        pm = detect_package_manager(root / d)
        out.setdefault(pm if pm in _JS_AUDIT_ARGV else _NO_MANAGER, []).append(d)
    return out


def run_js_nested(ctx) -> list[RunnerResult]:
    """The audits of every subdirectory JS project, one result per package
    manager. The pipeline keys logs, skip streaks and `examined` by tool
    name, so two directories on npm are ONE `npm` result carrying `parts`."""
    results = []
    for pm, dirs in sorted(nested_js_managers(ctx.root, js_dirs_of(ctx)).items()):
        if pm == _NO_MANAGER:
            parts = tuple((d, RunnerResult(_NO_MANAGER, ToolState.MISSING)) for d in dirs)
        else:
            parts = tuple((d, _audit_dir(ctx, ctx.root / d, pm)) for d in dirs)
        results.append(_combined_parts(pm, parts))
    return results


def _combined_parts(tool: str, parts) -> RunnerResult:
    """Report and degrade (operator decision 2026-11-29): the state is the
    first directory's that is not OK, so one failed directory degrades the
    tool and nothing is resolved on its word -- and `parse` still reads the
    directories that did report, because a degraded tool does not block a
    default push and a crash in one directory must not hide a critical
    advisory in another. The reason names the directory."""
    bad = next(((d, r) for d, r in parts if r.state is not ToolState.OK), None)
    reason = None
    if bad is not None:
        d, r = bad
        why = r.reason or (f"crashed (exit {r.returncode})"
                           if r.state is ToolState.CRASHED else r.state.value)
        reason = f"{d}: {why}"
    return RunnerResult(
        tool, bad[1].state if bad is not None else ToolState.OK,
        raw="\n".join(f"== {d} ==\n{r.raw}" for d, r in parts),
        stderr="\n".join(f"== {d} ==\n{r.stderr}" for d, r in parts if r.stderr),
        duration_s=sum(r.duration_s for _, r in parts),
        returncode=max((r.returncode for _, r in parts), default=0),
        reason=reason, parts=parts)


def _js_audit_once(pm: str, root: Path, timeout_s: float = TIMEOUT_S) -> RunnerResult:
    """One npm/pnpm/yarn audit, judged (see `_unless_no_report`)."""
    ran = run_subprocess(_JS_AUDIT_ARGV[pm], root, timeout_s)
    if pm == "yarn":
        return _unless_no_report(pm, ran, _ndjson_or_crashed(pm, ran, _OK_RETURNCODES),
                                 json_report=False)
    return _unless_no_report(pm, ran, json_or_crashed(pm, ran, _OK_RETURNCODES, empty="{}"),
                             json_report=True)


def _unless_no_report(tool: str, ran: RunnerResult, judged: RunnerResult, *,
                      json_report: bool) -> RunnerResult:
    """`judged`, or CRASHED when the run reported nothing (operator decision
    2026-11-25, "no-report rule, all four"). npm, pnpm, yarn and cargo-audit
    exit 1 for "vulnerabilities found", so exit 1 with nothing on stdout
    claimed findings and reported none -- and `json_or_crashed` read the
    empty stdout as "{}", a clean audit in the run's scope and in the cache.
    A JSON tool's object carrying `error` is a failure reply, never a report:
    npm 11.13.0 exits 1 with `{"error": {"code", "summary", "detail"}}`
    (measured, ENOLOCK). Exit 0 with nothing on stdout stays clean: yarn's
    clean audit prints nothing. The CRASHED result keeps what the tool
    printed, not the "{}" placeholder."""
    if judged.state is not ToolState.OK:
        return judged
    silent = ran.returncode == 1 and not (ran.raw or "").strip()
    if silent or (json_report and _error_reply(ran.raw) is not None):
        return RunnerResult(tool, ToolState.CRASHED, ran.raw, ran.stderr, ran.duration_s,
                            ran.returncode)
    return judged


def _error_reply(raw: str | None) -> dict | None:
    """The parsed object when `raw` is a JSON object carrying `error`."""
    try:
        data = json.loads(raw or "")
    except ValueError:
        return None
    return data if isinstance(data, dict) and "error" in data else None


def _cached_placeholder(cached: str) -> bool:
    """A JSON audit's cache entry that is not a report: `{}`, which before
    the no-report rule was aramid's own stand-in for nothing on stdout (npm,
    pnpm and cargo-audit write a report even when clean), or an error reply.
    A miss, so the audit runs again rather than reading as clean for 24 h."""
    return cached.strip() == "{}" or _error_reply(cached) is not None


def _audit_said(raw: str | None, stderr: str | None) -> str:
    """What an npm/pnpm/yarn/cargo-audit run with no report said: its error
    reply's `code: summary` (or `message`, `detail`), else the first stderr
    line naming an error, else the last stderr line. Capped at `_SAID_CAP`."""
    reply = _error_reply(raw)
    if reply is not None:
        error = reply["error"]
        if isinstance(error, dict):
            text = error.get("summary") or error.get("message") or error.get("detail")
            parts = [str(p).strip().splitlines()[0] for p in (error.get("code"), text)
                     if p and str(p).strip()]
            if parts:
                return ": ".join(parts)[:_SAID_CAP]
        elif isinstance(error, str) and error.strip():
            return error.strip().splitlines()[0][:_SAID_CAP]
    lines = [ln.strip() for ln in (stderr or "").splitlines() if ln.strip()]
    errors = [ln for ln in lines if "error" in ln.lower()]
    said = errors[0] if errors else (lines[-1] if lines else "nothing on stderr")
    return said[:_SAID_CAP]


def _ndjson_or_crashed(tool: str, result: RunnerResult, ok_returncodes: set[int]) -> RunnerResult:
    # Restamps MISSING/TIMEOUT rather than returning them unchanged, for the
    # reason `_util.json_or_crashed` documents at length: run_subprocess names
    # results after argv[0], which is not the runner's name whenever the two
    # differ. Kept in step with that helper deliberately -- yarn taking this
    # branch while npm/pnpm take the JSON one must not mean the two disagree
    # about what a degraded result is called.
    if result.state in (ToolState.MISSING, ToolState.TIMEOUT):
        return dataclasses.replace(result, tool=tool)
    if result.returncode not in ok_returncodes:
        return RunnerResult(tool, ToolState.CRASHED, result.raw, result.stderr,
                             result.duration_s, result.returncode)
    lines = [line for line in (result.raw or "").splitlines() if line.strip()]
    try:
        for line in lines:
            json.loads(line)
    except json.JSONDecodeError:
        return RunnerResult(tool, ToolState.CRASHED, result.raw, result.stderr,
                             result.duration_s, result.returncode)
    return RunnerResult(tool, ToolState.OK, result.raw, result.stderr,
                         result.duration_s, result.returncode)


def parse_npm(result: RunnerResult, ctx) -> list[RawFinding]:
    if result.state is not ToolState.OK:
        return []
    data = json.loads(result.raw or "{}")
    vulns = data.get("vulnerabilities")
    if vulns is None:
        return _parse_advisories_dict("npm", data.get("advisories", {}))
    findings = []
    for name, entry in vulns.items():
        via = next((v for v in (entry.get("via") or []) if isinstance(v, dict)), {})
        rule = via.get("url", "").rsplit("/", 1)[-1] or name
        findings.append(RawFinding(
            tool="npm",
            rule=rule,
            severity_raw=entry.get("severity", "low"),
            file=_LOCKFILES["npm"],
            line=1,
            message=via.get("title") or f"{name}: vulnerable dependency",
        ))
    return findings


def _parse_advisories_dict(tool: str, advisories: dict) -> list[RawFinding]:
    findings = []
    for adv_id, adv in advisories.items():
        findings.append(RawFinding(
            tool=tool,
            rule=str(adv.get("id", adv_id)),
            severity_raw=adv.get("severity", "low"),
            file=_LOCKFILES.get(tool, "package.json"),
            line=1,
            message=adv.get("title") or adv.get("overview") or f"advisory {adv_id}",
        ))
    return findings


def parse_pnpm(result: RunnerResult, ctx) -> list[RawFinding]:
    if result.state is not ToolState.OK:
        return []
    if not _pnpm_shape_recognized(result.raw):
        # Unrecognized-but-present shape (incl. a non-dict advisories that would
        # crash _parse_advisories_dict): surface an advisory WARN instead.
        return [_shape_drift_finding("pnpm")]
    data = json.loads(result.raw or "{}")
    advisories = data.get("report", {}).get("advisories") or data.get("advisories", {})
    return _parse_advisories_dict("pnpm", advisories)


def parse_yarn(result: RunnerResult, ctx) -> list[RawFinding]:
    if result.state is not ToolState.OK:
        return []
    if not _yarn_shape_recognized(result.raw):
        # Parseable NDJSON lines but none carry `children` -> format drift.
        return [_shape_drift_finding("yarn")]
    findings = []
    for line in (result.raw or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        children = obj.get("children")
        if not isinstance(children, dict):
            continue
        findings.append(RawFinding(
            tool="yarn",
            rule=str(children.get("ID", obj.get("value", "yarn-advisory"))),
            severity_raw=str(children.get("Severity", "low")),
            file=_LOCKFILES["yarn"],
            line=1,
            message=children.get("Issue") or obj.get("value", "vulnerable dependency"),
        ))
    return findings


def _pnpm_shape_recognized(raw: str) -> bool:
    """A clean pnpm audit carries an empty-but-PRESENT advisories DICT
    (report.advisories or a top-level advisories key); an unrecognized shape
    (wire-format drift) has neither. We require the container to be a dict, not
    merely present: `parse_pnpm` -> _parse_advisories_dict calls `.items()` on
    it, so a present-but-non-dict advisories (e.g. a string/list) would raise
    uncaught out of parse -- treating it as unrecognized makes parse_pnpm
    early-return the advisory-WARN drift finding instead. Non-JSON / empty /
    non-dict payload is not our concern here (json_or_crashed handled non-JSON)
    -> recognized."""
    try:
        data = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return True
    if not isinstance(data, dict) or not data:
        return True
    report = data.get("report")
    report = report if isinstance(report, dict) else {}
    return isinstance(report.get("advisories"), dict) or isinstance(data.get("advisories"), dict)


DEPS_SHAPE_DRIFT_RULE = "deps-audit-shape-unrecognized"


def _shape_drift_finding(pm: str) -> RawFinding:
    """A non-blocking advisory (medium severity -> WARN, below the deps critical
    block threshold) emitted when a pnpm/yarn audit's shape is unrecognized.
    Fail toward VISIBILITY without a hard CI failure on a possible false
    positive: the hand-authored shape fixtures are unverified (see module
    docstring), so a genuinely clean-but-drifted shape must not exit-2 the gate.
    The reviewer/operator still sees it and can verify the audit manually."""
    return RawFinding(
        tool=pm,
        rule=DEPS_SHAPE_DRIFT_RULE,
        severity_raw="medium",
        file=_LOCKFILES.get(pm, "package.json"),
        line=1,
        message=(f"{pm} audit output shape was not recognized (possible tool "
                 "version drift); findings may be incomplete -- verify the audit "
                 "manually"),
    )


def _yarn_shape_recognized(raw: str) -> bool:
    """Yarn Berry audit is NDJSON of advisory objects each carrying a
    `children` dict. If there are parseable object lines but NONE carry
    `children`, the wire format drifted (return False). No parseable lines
    (a clean audit emits nothing) -> recognized."""
    saw_line = saw_recognized = False
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        saw_line = True
        if isinstance(obj, dict) and isinstance(obj.get("children"), dict):
            saw_recognized = True
    return saw_recognized or not saw_line


# ------------------------------------------------------------------ cargo ----

def run_cargo(ctx) -> RunnerResult:
    lockfile = ctx.root / _CARGO_LOCKFILE
    if not lockfile.exists():
        return RunnerResult(NAME_CARGO_AUDIT, ToolState.MISSING)

    # `cargo` resolving is NOT evidence that `cargo audit` works. cargo-audit
    # is a separately-installed subcommand plugin (`cargo install
    # cargo-audit`), shipped as a `cargo-audit` binary that cargo dispatches
    # to. Without it, `cargo audit --json` exits 101 with "no such command:
    # audit" and no JSON -- which json_or_crashed reads as CRASHED, i.e.
    # "this tool broke" for what is really "this tool isn't installed"
    # (measured against a live Rust repo, 2026-07-31). Probe the plugin
    # directly and report MISSING, the same signal run_subprocess gives for
    # any other unresolvable binary. Resolved via toolpath, not shutil.which,
    # for the reason run_subprocess documents: the two must agree or `doctor`
    # becomes a false green light.
    if toolpath.resolve(NAME_CARGO_AUDIT) is None:
        return RunnerResult(NAME_CARGO_AUDIT, ToolState.MISSING)

    cache_path = _cache_path(ctx.root, lockfile.read_bytes())
    if not getattr(ctx, "force_refresh", False):
        cached = _read_cache(cache_path)
        if cached is not None and not _cached_placeholder(cached):
            return RunnerResult(NAME_CARGO_AUDIT, ToolState.OK, raw=cached)

    result = _retried(lambda: _within_deadline(
        ctx, NAME_CARGO_AUDIT, lambda timeout_s: _cargo_audit_once(ctx.root, timeout_s)))
    if result.state is ToolState.CRASHED:
        return _no_report(result, _audit_said(result.raw, result.stderr))
    if result.state is ToolState.OK:
        _write_cache(cache_path, result.raw)
    return result


def _cargo_audit_once(root: Path, timeout_s: float = TIMEOUT_S) -> RunnerResult:
    """One cargo-audit run, judged (see `_unless_no_report`). Its own fatal
    error exits 2 (measured, 0.22.2), already CRASHED by json_or_crashed."""
    ran = run_subprocess(["cargo", "audit", "--json"], root, timeout_s)
    return _unless_no_report(NAME_CARGO_AUDIT, ran,
                             json_or_crashed(NAME_CARGO_AUDIT, ran, _OK_RETURNCODES, empty="{}"),
                             json_report=True)


def _cargo_shape_recognized(raw: str) -> bool:
    """cargo-audit's `--json` report has a long-stable, documented top-level
    shape: `{"vulnerabilities": {"found": bool, "count": int, "list": [...]}}`.
    First built from documentation, when the `cargo-audit` plugin was not
    installed here (2026-07-31); since CAPTURED, 2026-11-25 with cargo-audit
    0.22.2 against a one-package Cargo.lock: the clean report carries
    `"vulnerabilities": {"found": false, "count": 0, "list": []}` beside
    `database`, `lockfile`, `settings` and `warnings`. A report WITH findings
    has not been captured. Requires the container shape parse_cargo
    actually reads (a dict `vulnerabilities` with a list `list`) to be
    present; anything else degrades to the shape-drift advisory rather than
    a crash or a silently empty result."""
    try:
        data = json.loads(raw or "{}")
    except (ValueError, TypeError):
        return True
    if not isinstance(data, dict) or not data:
        return True
    vulns = data.get("vulnerabilities")
    return isinstance(vulns, dict) and isinstance(vulns.get("list"), list)


# Fallback severity for an advisory with no usable CVSS vector. "medium"
# (rather than pip-audit's "low") reflects that a RUSTSEC id is already a
# curated, confirmed advisory, not a broad unconfirmed scan hit. This is also
# the FLOOR: `_cvss_severity` never returns anything below it, so parsing a
# vector can only raise the severity, never quietly lower it.
#
# This constant used to be applied unconditionally, on the stated premise
# that "many RUSTSEC advisories carry no CVSS score at all". That premise was
# falsified the first time real `cargo audit --json` output was captured
# (2026-07-31): both advisories in `tests/fixtures/cargo-audit-cvss.json`
# carry full CVSS v3.1 vectors. The bug that hid behind it was not cosmetic
# -- `deps.block_severity` defaults to "critical", so a flat "medium" meant a
# network-reachable, no-privileges-required total-compromise advisory
# (RUSTSEC-2021-0003, AV:N/AC:L/PR:N/UI:N/C:H/I:H/A:H) was reported as a WARN
# and could never block a push, while the equivalent npm advisory does.
_CARGO_AUDIT_SEVERITY_RAW = "medium"

# Informational warnings are stamped "info", but the severity is NOT what
# keeps them out of the block path -- `block_rules.deps.block_severity` is
# operator-tunable, so a severity constant is a preference, not a guarantee.
# See `_parse_cargo_warnings` for the three mechanisms that are the guarantee.
_CARGO_AUDIT_WARNING_SEVERITY_RAW = "info"

# CVSS v3.1 metric bands -> the five severity names policy._SEVERITY_ALIASES
# accepts. Deliberately NOT a base-score calculation: the real formula is
# exploitability/impact sub-scores with specific rounding, there is no oracle
# for it in this repo, and a subtly wrong score is worse than a coarse band
# because it looks authoritative. This reads only the metrics that decide the
# band -- impact (C/I/A), reachability (AV) and friction (AC/PR/UI) -- plus
# scope (S), where a changed scope escalates because CVSS treats it as
# breaking out of the vulnerable component.
def _cvss_severity(vector):
    """Band a CVSS v3.1 vector string, or None when there is nothing usable
    to band (absent, non-string, non-v3, or no High impact metric). Returning
    None means "fall back to the constant" -- never a downgrade. Verified
    against the only two real vectors available: the smallvec one bands
    critical, the time one (local, availability-only) does not."""
    if not isinstance(vector, str) or not vector.startswith("CVSS:3"):
        return None
    metrics = {}
    for part in vector.split("/")[1:]:
        key, _, value = part.partition(":")
        if value:
            metrics[key] = value
    high = sum(1 for m in ("C", "I", "A") if metrics.get(m) == "H")
    if high == 0:
        # Only Low/None impacts: nothing here justifies exceeding the floor.
        return None
    reachable = metrics.get("AV") in ("N", "A")
    unimpeded = (metrics.get("AC") == "L" and metrics.get("PR") == "N"
                 and metrics.get("UI") == "N")
    if reachable and unimpeded:
        if high >= 2 or metrics.get("S") == "C":
            return "critical"
        return "high"
    return "medium"


def parse_cargo(result: RunnerResult, ctx) -> list[RawFinding]:
    if result.state is not ToolState.OK:
        return []
    if not _cargo_shape_recognized(result.raw):
        return [_shape_drift_finding(NAME_CARGO_AUDIT)]
    data = json.loads(result.raw or "{}")
    findings = []
    for entry in data.get("vulnerabilities", {}).get("list", []):
        advisory = entry.get("advisory") or {}
        package = entry.get("package") or {}
        adv_id = str(advisory.get("id") or "cargo-audit-advisory")
        pkg_name = package.get("name", "unknown")
        pkg_version = package.get("version", "")
        title = advisory.get("title") or adv_id
        severity = _cvss_severity(advisory.get("cvss")) or _CARGO_AUDIT_SEVERITY_RAW
        findings.append(RawFinding(
            tool=NAME_CARGO_AUDIT,
            rule=adv_id,
            severity_raw=severity,
            file=_CARGO_LOCKFILE,
            line=1,
            message=f"{pkg_name} {pkg_version}: {title}".strip(),
        ))
    findings.extend(_parse_cargo_warnings(data, ctx))
    return findings


def _parse_cargo_warnings(data: dict, ctx) -> list[RawFinding]:
    """RUSTSEC's informational `warnings` -- unmaintained, unsound and yanked
    crates -- as WARN-tier findings, opt-in via `[deps].cargo_audit_warnings`.

    Requested by Operation Firewall (interop round 20) whose threat model
    names supply-chain compromise: an unmaintained transitive crate is closer
    to a live risk there than to hygiene. Off by default everywhere else,
    because most of these have no fix -- an unmaintained crate stays
    unmaintained -- so they would be a permanent, unactionable finding.

    THREE separate things keep this out of the block path, and all three are
    load-bearing rather than defence in depth (round 20's analysis):

      1. `NAME_CARGO_AUDIT_WARNINGS` is deliberately NOT in
         `policy._DEPS_TOOLS`, so the operator-tunable
         `block_rules.deps.block_severity` comparison cannot reach it. A
         severity constant alone would NOT do: lowering that threshold to
         catch more real CVEs would start blocking on these too.
      2. `policy.classify` returns WARN for this tool unconditionally, ahead
         of every promotion path including `block_rules`.
      3. It is exempt from the pre-push no-new-warnings ratchet. Without
         this, 1 and 2 give a feature that is warn-tier by classification and
         BLOCKING in practice on first appearance -- and first appearance is
         the only appearance that matters, since after that it is baselined.
         An upstream RUSTSEC publication event, on a repo that changed
         nothing, would fail a push with no fix available and no exit but a
         suppression.

    The precedent for 3 is `DEPS_SHAPE_DRIFT_RULE`, already exempt from that
    same list for the same reason.

    Wire format from a verbatim capture (`tests/fixtures/cargo-audit-
    warnings.json`, cargo-audit 0.22.2): `warnings` is an object keyed by
    KIND ("unmaintained", "unsound", "yanked"), each value a LIST -- not a
    flat list, and not keyed by advisory id. `advisory` is nullable: a yanked
    crate has no RUSTSEC advisory behind it, so the kind is the only id
    available and the rule falls back to it.
    """
    if not getattr(ctx, "cargo_audit_warnings", False):
        return []
    findings = []
    warnings = data.get("warnings")
    if not isinstance(warnings, dict):
        return []
    for kind, entries in sorted(warnings.items()):
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            advisory = entry.get("advisory") or {}
            package = entry.get("package") or {}
            pkg_name = package.get("name", "unknown")
            pkg_version = package.get("version", "")
            adv_id = advisory.get("id")
            # Namespaced by kind so a repo can target one class of warning
            # (`unmaintained` vs `yanked`) in triage/overrides without
            # matching real advisory ids, which share the RUSTSEC-* space
            # with the blocking vulnerability path.
            rule = f"{kind}/{adv_id}" if adv_id else str(kind)
            title = advisory.get("title") or f"{pkg_name} is {kind}"
            findings.append(RawFinding(
                tool=NAME_CARGO_AUDIT_WARNINGS,
                rule=rule,
                severity_raw=_CARGO_AUDIT_WARNING_SEVERITY_RAW,
                file=_CARGO_LOCKFILE,
                line=1,
                message=f"{pkg_name} {pkg_version}: {title}".strip(),
            ))
    return findings


# --------------------------------------------------------------- dispatch ----

def _run_combined(ctx, runners: list) -> RunnerResult:
    """Two or more of {python, js, cargo} are applicable: run every one and
    bundle results (see module docstring for why `.sub_results` rather than
    serializing into `.raw`). Generalizes the former python+js-only
    `_run_mixed` to any combination, now that a third ecosystem exists."""
    return _bundle([fn(ctx) for fn in runners])


def _bundle(results: list[RunnerResult]) -> RunnerResult:
    ok = any(r.state is ToolState.OK for r in results)
    combined = RunnerResult("deps", ToolState.OK if ok else ToolState.MISSING)
    combined.sub_results = results
    return combined


def run(ctx) -> RunnerResult:
    py_sources = python_sources(ctx.root)
    pm = ctx.pkg_manager or detect_package_manager(ctx.root)
    has_js = pm is not None and _lockfile_path(ctx.root, pm) is not None
    has_cargo = (ctx.root / _CARGO_LOCKFILE).exists()

    applicable = []
    if py_sources:
        applicable.append(run_python)
    if has_js:
        applicable.append(run_js)
    if has_cargo:
        applicable.append(run_cargo)

    # Subdirectory JS projects are additive: nothing above changes for a
    # repo that has none (`js_dirs_of` is empty wherever package.json is at
    # the root).
    if js_dirs_of(ctx):
        results = [fn(ctx) for fn in applicable] + run_js_nested(ctx)
        return results[0] if len(results) == 1 else _bundle(results)

    if len(applicable) > 1:
        return _run_combined(ctx, applicable)
    if applicable:
        return applicable[0](ctx)
    return RunnerResult("deps", ToolState.MISSING)


def parse(result: RunnerResult, ctx) -> list[RawFinding]:
    parts = getattr(result, "parts", None)
    if parts is not None:
        # Whatever the combined state: a directory that reported is read
        # even when another failed (`_combined_parts`). A part that did not
        # report parses to nothing, as any non-OK result does.
        return [dataclasses.replace(f, file=f"{d}/{f.file}")
                for d, part in parts for f in parse(part, ctx)]
    sub_results = getattr(result, "sub_results", None)
    if sub_results is not None:
        findings: list[RawFinding] = []
        for sub in sub_results:
            findings.extend(parse(sub, ctx))
        return findings
    if result.tool == NAME_PIP_AUDIT:
        return parse_pip_audit(result, ctx)
    if result.tool == "npm":
        return parse_npm(result, ctx)
    if result.tool == "pnpm":
        return parse_pnpm(result, ctx)
    if result.tool == "yarn":
        return parse_yarn(result, ctx)
    if result.tool == NAME_CARGO_AUDIT:
        return parse_cargo(result, ctx)
    return []
