# Nested JS Gates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In a repository with no root `package.json`, run the npm/pnpm/yarn dependency audit and eslint in every subdirectory that holds a `package.json` with a lockfile beside it, with no configuration.

**Architecture:** One detector, `detectors.nested_js_dirs`, names the directories; it is computed once per gate and carried on `RunContext.js_dirs`. Both runners gain an additive nested path that leaves their root path untouched. Each runner task also switches on its own applicability and expected-tool names, so no commit has a runner that runs without being expected (revised after the 2026-11-29 audit: a Python repo already selects the deps runner, so a separate "switch on" task came too late for it).

**Tech Stack:** Python 3.14, pytest, the existing `run_subprocess` launcher. No new dependency.

**Spec:** `docs/superpowers/specs/2026-11-29-nested-js-gates-design.md`

## Global Constraints

- A repository with a root `package.json` behaves exactly as today: `nested_js_dirs` returns `[]` there and no root code path changes.
- A directory whose gate could not run is degraded, never clean. One non-OK directory degrades the whole tool for the run, and the reason names the directory.
- Report and degrade (operator decision 2026-11-29): a degraded dependency audit still reports the findings of the directories that did report. `pipeline.py:1184` parses every result whatever its state, so `deps.parse` decides this.
- eslint and deps run at pre-push and `--all` only (`GATE_RUNNER_KEYS`); nothing here runs at pre-commit.
- The discovery walk runs once per gate (0.44 s on this repo, measured 2026-11-29) and is shared by the directory list and the notices.
- No test may start a real package manager or reach the network: every test that builds a nested lockfile fixture and runs a gate fakes the launcher or puts a fake manager first on PATH.
- Finding paths are repo-relative posix: `<dir>/<lockfile>` for an audit; a root audit keeps the bare lockfile name.
- eslint runs in a nested directory only if its `package.json` names `eslint` in `dependencies` or `devDependencies`; an unreadable or malformed `package.json` counts as declaring it.
- Never fall back to a global eslint; each directory uses its own `node_modules/.bin/eslint`.
- No config key, no grandfathering, no opt-out, no fleet `dep-audit` change, nothing for `npm test`, JS mutation or Rust.
- Test-first; prove each new test fails before the code exists. Restore any perturbation by reverse edit, never `git checkout`.
- Run tests as `python -m pytest <path> -q -p no:cacheprovider` from the repo root. New test files need basenames unique across `tests/` (check `python -m pytest --co -q tests` collects without an import-mismatch error).
- Commit with `git commit -F <message file>`; never `--no-verify`; trailer `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. No push without the operator's go.
- Many source files are CRLF: keep each file's existing line endings.
- User-facing strings are asserted as full lines, rendered.

## Review Focus

1. A gated directory nested inside another (`bytes-website/` and `bytes-website/crm-api-worker/`): a file belongs to the deepest one only; each is audited once. (Tasks 2, 3)
2. A sibling whose name extends another's (`web/` and `web-old/`): prefix matching must be on a path boundary. (Task 3)
3. Two directories on different package managers where one manager is not installed: that tool is MISSING, the other still reports. (Task 2)
4. A push that holds no JS/TS file in a repo with nested JS: eslint returns OK without looking for any binary. (Task 3)
5. A lockfile that disappears between discovery and the audit: the tool is MISSING, not a crash. (Task 2)

## Known gaps (named, not built)

- `tsc` stays root-only; TypeScript in a subdirectory is not type-checked.
- pnpm and yarn in subdirectories are exercised against fakes only; Task 6's real run uses npm.
- Task 6's real run needs the npm registry and a dependency with a live advisory; if either is unavailable, say so in the report instead of substituting a fake.

---

### Task 1: The detector and the context field

**Files:**
- Modify: `src/aramid/detectors.py` (after `detect_unrooted_stacks`)
- Modify: `src/aramid/runners/base.py` (`RunContext`, field list near line 368 and its docstring)
- Modify: `src/aramid/pipeline.py` (`run_gate`, the `RunContext(...)` call near line 1138)
- Modify: `src/aramid/toolset.py` (`_build_ctx`)
- Test: `tests/unit/test_nested_js_dirs.py` (new)

**Interfaces:**
- Produces: `detectors.nested_js_dirs(root: Path, found: dict[str, list[str]] | None = None) -> list[str]` and `detectors.unrooted_stack_notices(root: Path, found: dict[str, list[str]] | None = None) -> list[str]`, where `found` is a `detect_unrooted_stacks(root)` result the caller already has (None: do the walk); `detectors.declares_eslint(directory: Path) -> bool`; `RunContext.js_dirs: tuple[str, ...] | None = None` (None means "not computed": a runner falls back to `detectors.nested_js_dirs(ctx.root)`, as `detected_tests` does).

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_nested_js_dirs.py`, using a `_js(tmp_path, rel, lock="package-lock.json", pkg="{}")` helper that writes `rel/package.json` and the lockfile:

```python
def test_a_rooted_repo_has_no_nested_js_dirs(tmp_path):
    (tmp_path / "package.json").write_text("{}", encoding="utf-8")
    _js(tmp_path, "web")
    assert nested_js_dirs(tmp_path) == []

def test_unrooted_dirs_are_sorted_posix_and_need_a_lockfile(tmp_path):
    _js(tmp_path, "web/worker"); _js(tmp_path, "api", lock="pnpm-lock.yaml")
    (tmp_path / "docs").mkdir(); (tmp_path / "docs" / "package.json").write_text("{}", encoding="utf-8")
    assert nested_js_dirs(tmp_path) == ["api", "web/worker"]

def test_vendored_and_dot_dirs_are_never_gated(tmp_path):
    _js(tmp_path, "node_modules/x"); _js(tmp_path, ".cache/y"); _js(tmp_path, "build/z")
    assert nested_js_dirs(tmp_path) == []

@pytest.mark.parametrize("pkg, want", [
    ('{"devDependencies": {"eslint": "^9"}}', True),
    ('{"dependencies": {"eslint": "^9"}}', True),
    ('{"devDependencies": {"eslint-plugin-x": "1"}}', False),
    ("{}", False),
    ("{not json", True),
    ('["a list"]', True),
])
def test_declares_eslint(tmp_path, pkg, want):
    (tmp_path / "package.json").write_text(pkg, encoding="utf-8")
    assert declares_eslint(tmp_path) is want

def test_declares_eslint_reads_utf8_not_the_locale_code_page(tmp_path):
    (tmp_path / "package.json").write_bytes('{"name": "café ☃", "devDependencies": {"eslint": "1"}}'.encode("utf-8"))
    assert declares_eslint(tmp_path) is True

def test_the_gate_and_the_toolset_carry_the_same_dirs(tmp_path):
    _js(tmp_path, "web")
    assert toolset._build_ctx(tmp_path, load_config(tmp_path)).js_dirs == ("web",)

def test_a_bare_run_context_has_no_computed_dirs(tmp_path):
    assert RunContext(root=tmp_path).js_dirs is None

def test_a_gate_walks_the_tree_for_unrooted_stacks_once(tmp_path, monkeypatch):
    # count detect_unrooted_stacks calls through a wrapper, run one
    # `run_gate(..., Gate.PRE_PUSH, mode="all")` with every runner faked
    _js(tmp_path, "web")
    assert walks == 1
```

- [ ] **Step 2: Run** `python -m pytest tests/unit/test_nested_js_dirs.py -q -p no:cacheprovider`. Expected: collection fails with `ImportError` on `nested_js_dirs`.

- [ ] **Step 3: Implement.** `nested_js_dirs` returns `[]` when `(root / "package.json").exists()`, else `detect_unrooted_stacks(root).get("js", [])`. `declares_eslint` reads `directory / "package.json"` as UTF-8; a missing file is `False`; `OSError`, `UnicodeDecodeError`, `ValueError` or a non-dict document is `True`; otherwise `"eslint"` is a key of `dependencies` or `devDependencies` (each read only if it is a dict). Add `js_dirs` to `RunContext` with a docstring paragraph in the existing style. In `run_gate`, call `found = detect_unrooted_stacks(root)` once, after `gate_deadline` is captured (like `detect_tests`), pass `js_dirs=tuple(nested_js_dirs(root, found))` in the `RunContext(...)` call and `unrooted_stack_notices(root, found)` where the notices are printed. `toolset._build_ctx` passes `js_dirs=tuple(nested_js_dirs(root))`. The js notice text is not changed in this task.

- [ ] **Step 4: Run** the file again (PASS), then `python -m pytest tests/unit/test_detectors.py tests/unit/test_pipeline.py tests/unit/test_toolset.py -q -p no:cacheprovider` (PASS, no change in count other than none).

- [ ] **Step 5: Commit** `feat(detectors): name the subdirectories that hold a JS project`.

---

### Task 2: Dependency audit per directory

**Files:**
- Modify: `src/aramid/runners/base.py` (`RunnerResult`: one new field)
- Modify: `src/aramid/runners/deps.py` (`run`, `parse`, the three JS parsers' file argument, new `run_js_nested`)
- Modify: `src/aramid/pipeline.py` (`_is_applicable`, the `deps` arm), `src/aramid/toolset.py` (`_expand_keys`, the `deps` arm)
- Test: `tests/unit/test_runner_deps_nested.py` (new)

**Interfaces:**
- Consumes: `RunContext.js_dirs`, `detectors.nested_js_dirs`, `detect_package_manager`.
- Produces:
  - `RunnerResult.parts: tuple[tuple[str, RunnerResult], ...] | None = None` — `(posix dir, that directory's result)` pairs, set only on a nested audit result.
  - `deps.nested_js_managers(root: Path, js_dirs) -> dict[str, list[str]]` — package manager → its directories, sorted; no directory is ever dropped: each is listed under the manager `detect_package_manager(dir)` names, or under the key `"deps-js"` when it names none or one not in `_JS_AUDIT_ARGV` (its lockfile went away after discovery). The `"deps-js"` group yields `RunnerResult("deps-js", ToolState.MISSING)`, the name the root path already uses.
  - `deps.run_js_nested(ctx) -> list[RunnerResult]` — one result per package manager, `tool` = the manager's name, `parts` set.
  - `deps.js_dirs_of(ctx) -> tuple[str, ...]` — `ctx.js_dirs` if not None, else `tuple(nested_js_dirs(ctx.root))`.

- [ ] **Step 0: Sweep for readers of a dependency finding's file.** Findings move from `package-lock.json` to `web/package-lock.json`. Before writing code, search each of `src/aramid/ledger.py`, `policy.py`, `reporter.py`, `normalizer.py`, `fingerprint.py`, `triage.py` and `yield_report.py` (one file per search) for `lock`, `_LOCKFILES` and `.name ==`, and read every hit. `triage.py:83` matches by substring and is fine (checked 2026-11-29). Any reader that compares a whole path or a basename gets a test in this task. Record what was found in the commit message, including "none".

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_runner_deps_nested.py`. Fake `run_subprocess` by monkeypatching `deps.run_subprocess` with a function recording `(argv, cwd, timeout_s)` and answering from a per-test dict `replies: {posix dir: RunnerResult}` (the pattern `tests/unit/test_runner_deps.py` already uses). Fixtures, each test stating its own `replies` in its body, never in a comment:
  - `repo`: `web/` (npm), `web/worker/` (npm), `api/` (pnpm); no root `package.json`.
  - `npm_only_repo`: `web/` (npm) only.
  - `_NPM_ONE`: an npm v7 report with one `vulnerabilities` entry (`via` url ending `GHSA-aaaa`, severity `high`); `_NPM_CLEAN`: `{"vulnerabilities": {}}`; `_PNPM_CLEAN`: `{"advisories": {}}`; `_EXIT_2`: returncode 2, empty stdout.

```python
def test_each_directory_is_audited_in_its_own_working_directory(repo, calls):
    # repo: web/ (npm), web/worker/ (npm), api/ (pnpm); no root package.json
    deps.run(_ctx(repo))
    assert sorted((argv[0], cwd.relative_to(repo).as_posix()) for argv, cwd in calls) == [
        ("npm", "web"), ("npm", "web/worker"), ("pnpm", "api")]

def test_directories_sharing_a_manager_report_as_one_tool(repo, calls):
    result = deps.run(_ctx(repo))
    assert sorted(r.tool for r in result.sub_results) == ["npm", "pnpm"]
    npm = next(r for r in result.sub_results if r.tool == "npm")
    assert [d for d, _ in npm.parts] == ["web", "web/worker"]

def test_a_single_manager_returns_that_result_not_a_bundle(npm_only_repo, calls):
    result = deps.run(_ctx(npm_only_repo))
    assert result.tool == "npm" and getattr(result, "sub_results", None) is None

def test_findings_name_the_directory_lockfile(npm_only_repo, calls):   # web/ returns _NPM_ONE
    ctx = _ctx(npm_only_repo)
    found = deps.parse(deps.run(ctx), ctx)
    assert [(f.tool, f.rule, f.file) for f in found] == [("npm", "GHSA-aaaa", "web/package-lock.json")]

def test_one_failing_directory_degrades_the_tool_and_the_others_still_report(repo, replies):
    replies.update({"web": _NPM_ONE, "web/worker": _EXIT_2, "api": _PNPM_CLEAN})
    ctx = _ctx(repo)
    npm = next(r for r in deps.run(ctx).sub_results if r.tool == "npm")
    assert npm.state is ToolState.CRASHED
    assert npm.reason == "web/worker: crashed"
    assert [(f.rule, f.file) for f in deps.parse(npm, ctx)] == [("GHSA-aaaa", "web/package-lock.json")]

def test_a_degraded_audit_is_not_in_the_gate_scope(repo, replies):
    # through run_gate with the other runners faked: the finding is reported,
    # "npm" is in result.degraded and NOT in result.tools_ran, so the ledger
    # resolves nothing for npm on this run
    ...

def test_an_audit_gets_no_more_time_than_the_gate_has_left(npm_only_repo, calls, replies):
    replies["web"] = _NPM_CLEAN
    deps.run(_ctx(npm_only_repo, gate_deadline=time.monotonic() + 20))
    assert 0 < calls[0][2] <= 20

def test_past_the_deadline_a_directory_is_a_timeout_and_nothing_is_launched(npm_only_repo, calls, replies):
    out = deps.run(_ctx(npm_only_repo, gate_deadline=time.monotonic() - 1))
    assert out.state is ToolState.TIMEOUT and calls == []

def test_the_deps_gate_applies_and_expects_each_manager(repo):
    ctx = toolset._build_ctx(repo, load_config(repo))
    assert pipeline._is_applicable("deps", ctx)
    assert {"npm", "pnpm"} <= toolset.expected_tool_names(repo, load_config(repo), Gate.PRE_PUSH)

def test_a_missing_manager_degrades_only_its_own_tool(repo, calls):     # pnpm -> MISSING
    by_tool = {r.tool: r.state for r in deps.run(_ctx(repo)).sub_results}
    assert by_tool == {"npm": ToolState.OK, "pnpm": ToolState.MISSING}

def test_a_lockfile_gone_before_the_audit_is_missing_not_a_crash(npm_only_repo, calls):
    ctx = _ctx(npm_only_repo)                    # js_dirs computed, then:
    (npm_only_repo / "web" / "package-lock.json").unlink()
    assert deps.run(ctx).state is ToolState.MISSING

def test_a_root_audit_is_untouched(tmp_path, calls):                     # root package.json + lock
    ctx = _ctx(tmp_path)
    found = deps.parse(deps.run(ctx), ctx)
    assert [cwd for _, cwd in calls] == [tmp_path]
    assert {f.file for f in found} <= {"package-lock.json"}

def test_nested_audits_join_python_and_cargo_in_one_bundle(npm_only_repo, calls):
    (npm_only_repo / "requirements.txt").write_text("x==1\n", encoding="utf-8")
    assert sorted(r.tool for r in deps.run(_ctx(npm_only_repo)).sub_results) == ["npm", "pip-audit"]

def test_each_directory_has_its_own_cache_entry_and_force_refresh_bypasses_it(repo, calls, replies):
    replies.update({"web": _NPM_ONE, "web/worker": _NPM_CLEAN, "api": _PNPM_CLEAN})   # all OK: a failure is never cached
    # the three lockfiles hold different bytes, since the cache is keyed by lockfile content
    deps.run(_ctx(repo)); n = len(calls)
    deps.run(_ctx(repo)); assert len(calls) == n            # served from cache
    deps.run(_ctx(repo, force_refresh=True)); assert len(calls) == 2 * n
```

- [ ] **Step 2: Run** `python -m pytest tests/unit/test_runner_deps_nested.py -q -p no:cacheprovider`. Expected: FAIL (`deps.run` returns `RunnerResult("deps", MISSING)` for the nested repos; no `parts`).

- [ ] **Step 3: Implement.**
  - Refactor `run_js(ctx)` into `_audit_dir(ctx, directory: Path, pm: str | None) -> RunnerResult` holding today's body with `directory` in place of `ctx.root` for the lockfile and working directory (the cache stays under `ctx.root / ".aramid" / "cache"`, keyed by lockfile bytes as now); `run_js(ctx)` becomes `_audit_dir(ctx, ctx.root, ctx.pkg_manager or detect_package_manager(ctx.root))`. Every existing `run_js` test must pass unchanged.
  - `run_js_nested`: for each manager from `nested_js_managers`, audit its directories in order with `_audit_dir`; the combined result is `RunnerResult(pm, state, raw, stderr, duration, returncode, parts=...)` where `state` is OK only if every part is OK, else the first non-OK part's state, with `reason` naming that directory (`f"{dir}: {state.value}"`; read `ToolState` for the exact value and make the test literal match it); `raw` is the parts' raw joined under `== <dir> ==` headers (it is what the run log shows); `duration_s` the sum.
  - `run`: build `applicable` as now, then extend the result list with `run_js_nested(ctx)`; one result in total is returned bare, more are bundled via the existing `sub_results` mechanism (`_run_combined` takes callables today: give it results or adapt it, keeping its `OK if any OK else MISSING` rule).
  - `parse`: a result with `parts` parses each OK part with the existing per-manager parser and rewrites each finding's `file` to `f"{dir}/{file}"`, whatever the combined state is (report and degrade). The `...` test body above is written out against the nearest existing `run_gate` test that fakes runners in `tests/unit/test_pipeline.py`; read that file's fixtures first and name the one used in the commit message.
  - Timeouts: `_audit_dir` passes `min(TIMEOUT_S, ctx.gate_deadline - time.monotonic())` when `ctx.gate_deadline` is set; at or below 0 it returns `RunnerResult(pm, ToolState.TIMEOUT)` without launching. The root path keeps `TIMEOUT_S` unchanged.
  - `pipeline._is_applicable("deps")`: today's rule `or bool(deps.js_dirs_of(ctx))`. `toolset._expand_keys`: also add every key of `deps.nested_js_managers(root, deps.js_dirs_of(ctx))` that is in `_JS_AUDIT_ARGV`.

- [ ] **Step 4: Run** the new file (PASS) and `python -m pytest tests/unit/test_runner_deps.py tests/unit/test_pipeline.py tests/unit/test_toolset.py tests/unit/test_health.py -q -p no:cacheprovider` (PASS). Before running, check that no existing test in the eight files that write a JS lockfile (`git grep -l -E "package-lock\.json|pnpm-lock\.yaml|yarn\.lock" -- tests`) builds one in a subdirectory with no root `package.json` and then runs a gate unfaked; any that does gets a fake launcher in this task.

- [ ] **Step 5: Commit** `feat(deps): audit the JS dependencies of each subdirectory project`.

---

### Task 3: eslint per directory

**Files:**
- Modify: `src/aramid/runners/eslint.py` (`run`; new `_groups`)
- Modify: `src/aramid/pipeline.py` (`_is_applicable`, the `eslint` arm: applicable iff `eslint.lint_dirs(ctx)` is non-empty)
- Test: `tests/unit/test_runner_eslint_nested.py` (new)

**Interfaces:**
- Consumes: `RunContext.js_dirs`, `detectors.declares_eslint`, `detectors.nested_js_dirs`.
- Produces: `eslint.lint_dirs(ctx) -> list[str]` — `["."]` when `"js" in ctx.stacks` (the root rule, unchanged), else the nested directories for which `declares_eslint` is true; `eslint._groups(ctx) -> list[tuple[Path, list[str]]]` — `(working directory, files relative to it)`, only groups with files.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_runner_eslint_nested.py` (fake `eslint.run_subprocess` recording `(argv, cwd)`, returning `[{"filePath": <abs>, "messages": []}]` per file passed; `_with_bin(dir)` creates that directory's `node_modules/.bin/eslint[.cmd]`):

```python
def test_files_go_to_the_deepest_declaring_directory(repo, calls):
    # web/ and web/worker/ declare eslint and have a binary; api/ declares nothing
    ctx = _ctx(repo, files=["web/a.js", "web/worker/b.ts", "api/c.js", "tools/d.js", "x.py"])
    out = eslint.run(ctx)
    assert sorted((cwd.relative_to(repo).as_posix(), argv[3:]) for argv, cwd in calls) == [
        ("web", ["a.js"]), ("web/worker", ["b.ts"])]
    assert argv_bins(calls) == {repo / "web" / "node_modules" / ".bin" / BIN,
                                repo / "web" / "worker" / "node_modules" / ".bin" / BIN}
    assert out.state is ToolState.OK
    assert out.examined == frozenset({"web/a.js", "web/worker/b.ts"})

def test_a_name_that_extends_another_is_a_different_directory(tmp_path, calls):
    # web/ declares eslint; web-old/ has no package.json
    ctx = _ctx(tmp_path, files=["web-old/a.js"])
    assert eslint.run(ctx).examined == frozenset() and calls == []

def test_a_declared_but_uninstalled_eslint_is_missing_and_vouches_for_nothing(repo, calls):
    remove_bin(repo / "web" / "worker")
    out = eslint.run(_ctx(repo, files=["web/a.js", "web/worker/b.ts"]))
    assert out.state is ToolState.MISSING and out.examined == frozenset()

def test_no_js_file_in_scope_is_ok_without_looking_for_a_binary(repo, calls):
    remove_bin(repo / "web"); remove_bin(repo / "web" / "worker")
    out = eslint.run(_ctx(repo, files=["x.py"]))
    assert out.state is ToolState.OK and out.examined == frozenset() and calls == []

def test_one_failing_directory_degrades_the_run(repo, calls):            # web/worker exits 2
    out = eslint.run(_ctx(repo, files=["web/a.js", "web/worker/b.ts"]))
    assert out.state is ToolState.CRASHED and out.examined == frozenset()

def test_findings_are_repo_relative(repo, calls):                         # b.ts reports no-unused-vars
    ctx = _ctx(repo, files=["web/worker/b.ts"])
    assert [(f.rule, f.file) for f in eslint.parse(eslint.run(ctx), ctx)] == [
        ("no-unused-vars", "web/worker/b.ts")]

def test_the_root_rule_is_untouched(tmp_path, calls):                     # root package.json, stacks={"js"}
    ctx = _ctx(tmp_path, files=["a.js", "sub/b.js"], stacks={"js"})
    eslint.run(ctx)
    assert [(cwd, argv[3:]) for argv, cwd in calls] == [(tmp_path, ["a.js", "sub/b.js"])]

def test_eslint_is_expected_only_where_a_directory_declares_it(tmp_path):
    _js(tmp_path, "api")                                                  # declares nothing
    assert "eslint" not in toolset.expected_tool_names(tmp_path, load_config(tmp_path), Gate.PRE_PUSH)
    _js(tmp_path, "web", pkg='{"devDependencies": {"eslint": "1"}}')      # perturb by ADDING a member
    assert "eslint" in toolset.expected_tool_names(tmp_path, load_config(tmp_path), Gate.PRE_PUSH)
```

Each test states which directories exit non-zero in its body (a `replies` dict as in Task 2), not in a comment.

- [ ] **Step 2: Run** `python -m pytest tests/unit/test_runner_eslint_nested.py -q -p no:cacheprovider`. Expected: FAIL (everything is launched from the root binary, which does not exist: MISSING).

- [ ] **Step 3: Implement.** `_groups` assigns each `_js_files(ctx)` entry to the longest `lint_dirs` entry `d` with `file == d or file.startswith(d + "/")` (`"."` matches everything), and rewrites the path relative to it. `run` loops the groups: the first group whose binary is absent returns MISSING with `examined=frozenset()`; each group is batched with its own binary's `_line_budget` and launched with the group directory as cwd; the first non-OK batch returns as today. All reports concatenate exactly as multi-batch output already does. `parse` and `_examined` are unchanged (eslint reports absolute paths; `relativize(..., ctx.root)` already makes them repo-relative).

- [ ] **Step 4: Run** the new file (PASS) and `python -m pytest tests/unit/test_runner_eslint.py -q -p no:cacheprovider` (PASS, unchanged).

- [ ] **Step 5: Commit** `feat(eslint): lint each subdirectory project with its own eslint`.

---

### Task 4: The notice, and the gate end to end

**Files:**
- Modify: `src/aramid/detectors.py` (`_ROOT_GATED_HELP`, `unrooted_stack_notices`; new `unlinted_js_notices`)
- Modify: `src/aramid/pipeline.py` (`run_gate`, where the notices are printed)
- Modify: `src/aramid/commands/init.py` (`_init_one`, which prints the same notices)
- Modify: `tests/unit/test_detectors_unrooted_notice.py` (the js test), `tests/unit/test_detectors.py` only where it pins the js notice
- Test: `tests/unit/test_nested_js_gate.py` (new)

**Interfaces:**
- Consumes: `detectors.nested_js_dirs`, `detectors.declares_eslint`, everything Tasks 1-3 produce.
- Produces: `detectors.unlinted_js_notices(root: Path, js_dirs) -> list[str]` — at most one line; `unrooted_stack_notices` no longer returns a line for `js`.

The notice, exact (directories shown as the existing notice shows them: at most 3, then ` (+N more)`):

```
aramid: js: eslint is NOT running under web/, api/ -- package.json there does not name eslint, so JS/TS files in it are not linted. A clean eslint result here means 'not checked', not 'no findings'. The dependency audit does run there.
```

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_nested_js_gate.py`:

```python
def test_the_notice_names_only_directories_that_do_not_declare_eslint(tmp_path):
    _js(tmp_path, "web", pkg='{"devDependencies": {"eslint": "1"}}'); _js(tmp_path, "api")
    assert unlinted_js_notices(tmp_path, ("api", "web")) == [
        "aramid: js: eslint is NOT running under api/ -- package.json there does not name "
        "eslint, so JS/TS files in it are not linted. A clean eslint result here means "
        "'not checked', not 'no findings'. The dependency audit does run there."]

def test_no_notice_when_every_directory_declares_eslint_or_there_is_none(tmp_path):
    assert unlinted_js_notices(tmp_path, ()) == []
    _js(tmp_path, "web", pkg='{"devDependencies": {"eslint": "1"}}')
    assert unlinted_js_notices(tmp_path, ("web",)) == []

def test_more_than_three_directories_are_counted_not_listed(tmp_path):
    for d in "abcde": _js(tmp_path, d)
    assert "under a/, b/, c/ (+2 more) --" in unlinted_js_notices(tmp_path, tuple("abcde"))[0]

def test_the_old_js_notice_is_gone_and_the_rust_one_stays(tmp_path):
    _js(tmp_path, "web"); (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    notices = unrooted_stack_notices(tmp_path)
    assert len(notices) == 1 and notices[0].startswith("aramid: rust: found Cargo.toml under backend/")

def test_a_gate_run_reports_a_nested_advisory_and_prints_the_notice(tmp_path, monkeypatch, capsys):
    # A git repo (init with an EMPTY --template so no aramid hook is inherited)
    # holding web/package.json + web/package-lock.json and one committed file.
    # `deps.run_subprocess` is monkeypatched to return _NPM_ONE for cwd web/;
    # gitleaks, semgrep, shadow and tests are taken out by monkeypatching
    # pipeline.GATE_RUNNER_KEYS[Gate.PRE_PUSH] to ["deps", "eslint"].
    result = pipeline.run_gate(tmp_path, Gate.PRE_PUSH, mode="all", record=False)
    assert [(f.tool, f.file) for f in result.findings] == [("npm", "web/package-lock.json")]
    assert "npm" in result.tools_ran and result.degraded == ()
    assert "aramid: js: eslint is NOT running under web/ --" in capsys.readouterr().err
```

Read `run_gate`'s real signature and an existing `run_gate` test in `tests/unit/test_pipeline.py` before writing the last one; if the keyword for "do not record" or the degraded field's empty value differs, use the real ones and say so in the commit message.

- [ ] **Step 2: Run** `python -m pytest tests/unit/test_nested_js_gate.py -q -p no:cacheprovider`. Expected: FAIL on `ImportError` for `unlinted_js_notices`.

- [ ] **Step 3: Implement.** Drop `"js"` from `_ROOT_GATED_HELP`; `unrooted_stack_notices` skips a stack with no help entry. `run_gate` prints `unlinted_js_notices(root, ctx.js_dirs)` with the other notices; `_init_one` prints it wherever it prints `unrooted_stack_notices`. Rewrite the js test in `test_detectors_unrooted_notice.py` to assert no js line. Update the comment block above `_ROOT_GATED_HELP`: one dated sentence on why js left it.

- [ ] **Step 4: Run** the new file, then every suite that exercises the gate: `python -m pytest tests/unit/test_pipeline.py tests/unit/test_toolset.py tests/unit/test_detectors.py tests/unit/test_detectors_unrooted_notice.py tests/unit/test_health.py tests/integration/test_gates_end_to_end.py tests/integration -q -p no:cacheprovider`. Expected: PASS. Watch the run for any `npm`, `pnpm` or `yarn` process (a real launch means a fixture escaped the Task 2 sweep).

- [ ] **Step 5: Commit** `feat(check): say where eslint is not running below the repository root`.

---

### Task 5: Doctor rows

**Files:**
- Modify: `src/aramid/commands/doctor.py` (`probe_stack_tools`)
- Test: `tests/unit/test_doctor_nested_js.py` (new)

**Interfaces:**
- Consumes: `detectors.nested_js_dirs`, `detectors.declares_eslint`, `detect_package_manager`, `eslint_runner._eslint_bin`, `toolpath.resolve`.
- Produces: per nested directory, `ToolStatus` rows named `js <dir>/` (audit) and `eslint <dir>/`.

- [ ] **Step 1: Write the failing tests** asserting each row's full rendered line through `_report_line` (read `_report_line` first for the exact prefix format; `<P>` below is the absolute path the row shows):

| Case | Row detail (exact) |
|---|---|
| npm resolves | `npm audit runs here at pre-push (<P of npm>)` |
| manager not on PATH | `pnpm not found on PATH -- this directory's dependencies are NOT being audited. At pre-push it shows as a degraded tool, and a --strict gate refuses the push` |
| eslint declared, installed | `<P of web/node_modules/.bin/eslint>` |
| eslint declared, not installed | `not found at <P> -- JS/TS lint is NOT being checked in this directory; the gate looks nowhere else, so install eslint there with npm. A pre-push that holds JS/TS files shows it as a degraded tool, and a --strict gate refuses that push` |
| eslint not declared | WARN: `not declared in web/package.json, so JS/TS files here are NOT linted` |

Also: a rooted repo produces exactly the rows it produces today (assert equality with the list captured before the change for one fixture); a failing probe in one directory does not remove another directory's rows.

- [ ] **Step 2: Run** `python -m pytest tests/unit/test_doctor_nested_js.py -q -p no:cacheprovider`. Expected: FAIL (no such rows).

- [ ] **Step 3: Implement** inside `probe_stack_tools`, after the existing root eslint row, each directory in its own `try` (the failure direction stated in that function's docstring). None of these rows feeds doctor's exit code. Extend the docstring with the nested rule.

- [ ] **Step 4: Run** the new file and `python -m pytest tests/unit/test_doctor_stack_tools.py tests/unit/test_doctor_probes.py tests/integration/test_doctor.py -q -p no:cacheprovider`. Expected: PASS.

- [ ] **Step 5: Commit** `feat(doctor): one row per gated JS subdirectory`.

---

### Task 6: Documents, a real run, and the full checks

**Files:**
- Modify: `src/aramid/data/ARAMID.md.tmpl` (the stack-detection paragraph near lines 186-198), `docs/user-guide.md`, `docs/knowledge-base.md`, `CHANGELOG.md` (`[Unreleased]`, **Changed**)
- Modify: `docs/superpowers/specs/2026-11-29-nested-js-gates-design.md` (status line → implemented, with the commits)

- [ ] **Step 1:** Run `grep -n "repository root" src/aramid/data/ARAMID.md.tmpl docs/user-guide.md docs/knowledge-base.md` and rewrite every sentence that says the JS gates need a root `package.json`. The rule to state: with no root `package.json`, the dependency audit runs in every subdirectory holding a `package.json` and a lockfile; eslint runs there only if that `package.json` names eslint; `npm test` and JS mutation still need `[tests].command` / a root project; a root `package.json` means only the root is gated. Check how the last commit that edited `ARAMID.md.tmpl` treated the managed-doc version (`git log -3 --format=%h -- src/aramid/data/ARAMID.md.tmpl`, then read those diffs) and do the same.

- [ ] **Step 2:** CHANGELOG **Changed** entry. First sentence, exact: `**JavaScript below the repository root is now gated, and the first push after upgrading can block on what that finds.**` Then: what is discovered, the eslint-declared rule, that findings name `<dir>/<lockfile>`, that a failed audit in one directory degrades the tool while the others still report, that the js "NOT running" notice is replaced by one naming the directories eslint does not run in, no opt-out, and `(interop round 333)`.

- [ ] **Step 3: A real run.** In the session scratchpad: `git init --template=<empty dir>` a scratch repo (never inside this repo; an inherited template installs aramid hooks), add `web/` with a real `package.json` + `package-lock.json` from `npm install --package-lock-only` of one dependency with a known advisory, and `api/` with a clean one. Run `aramid check --gate pre-push --all --no-record` **from source** (in-process `sys.path` insert of this repo's `src`, not `PYTHONPATH`, and never `pip install -e .`). Expected: a finding under `npm` at `web/package-lock.json`, none for `api/`, no js notice, exit as the severity dictates. Run `aramid doctor` the same way and read the rows. Run it a second time to see the cached path.

- [ ] **Step 4: Full checks, in this order.**
  - `python -m pytest --co -q tests` (no collection error from the new basenames).
  - The three CLI-surface pins are untouched (no new subcommand); confirm with `python -m pytest tests/unit/test_cli_surface.py tests/unit/test_cli_main.py -q -p no:cacheprovider`.
  - `python -m pytest tests/unit/test_ci_parity.py -q -p no:cacheprovider`.
  - The WSL ratchet on the committed tree (announce the WSL venv first): expected exactly the two known baseline failures and `latent mutants: 0 total`.
  - `aramid check --staged` before each commit; read `aramid ledger filter --status open` after.

- [ ] **Step 5: Commit** `docs: JavaScript below the root is gated`. Stop. Report to the operator; pushing needs their go, and no drain may be running when it happens.

- [ ] **Step 6: Survey before promotion (needs the operator's go; do not run it without one).** The change reaches a consumer only when a release is promoted on this machine, and from that moment a registered repo with nested JS gets new findings, and a red fleet row if its package manager is not on the hook's PATH or the registry is unreachable. Before the promotion line is handed over, ask the operator for a go to run a read-only survey from source: for each repo in aramid's registry, print `nested_js_dirs`, each directory's package manager and whether it resolves, and `declares_eslint`. It reads files and writes nothing, but it reads other repositories, which the standing rule forbids without a go. Report the table and let the operator decide whether to promote.

## Self-review

- Spec coverage: detector (Task 1), audit (2), eslint incl. declared-only and malformed `package.json` (1, 3), one predicate shared by gate / expected tools / doctor (1, 2, 3, 5), the js notice replaced by the eslint one (4), doctor rows (5), docs and CHANGELOG (6), rooted repos unchanged (a pinned test in each of 1-5), real scratch run (6). `aramid status` naming the directories (spec goal 4) is met through doctor only; status prints skip streaks by tool name, which now include the nested managers. That narrowing is stated to the operator.
- Review Focus lines 1-5 each have a named test in Task 2 or 3.
- Audited 2026-11-29 by the writer (not an independent review); eleven findings, all applied: report-and-degrade, the eslint notice kept at the gate, the fleet survey (Task 6 step 6), the finding-file reader sweep (Task 2 step 0), applicability moved into Tasks 2 and 3, the Task 4 end-to-end test written out, per-test `replies` instead of comments, the no-real-package-manager constraint, one walk per gate, "push" for "commit", and the deadline-bounded audit timeout.
