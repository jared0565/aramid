"""Suite-wide fixtures.

`autolearn.load_state`/`save_state` default to `autolearn.state_path()`
(`Path.home() / ".aramid" / "autolearn_state.json"`). The llm-review
consumer READS it on every consume() and the drain WRITES it at rollup
time, so without isolation the suite would read/write real machine state
(the same concern tests/integration/conftest.py documents for the
registry). Autouse-patch the seam to a per-test tmp_path; individual tests
that seed state simply call autolearn.save_state(...) and hit the same
patched location.
"""
import functools
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import aramid
from aramid import autolearn, config, fleet, install, leftovers, registry, toolpath
from aramid.providers import spend


@pytest.fixture
def recent_iso() -> str:
    """An ISO-8601 timestamp an hour old, for anything a drain will see.

    `cmd_drain` runs `queue.expire_stale(..., item_expiry_days)` against the
    WALL CLOCK, so an item enqueued at a literal date ages out on a calendar
    the test does not control. Four integration tests hardcoded
    `2026-07-20T10:00:00+00:00`, passed for a month, then began failing on
    2026-08-20 with nothing but `aramid drain: 0 item(s) drained, 0 left` --
    and blocked every push, having never gone red in CI because the last run
    predated the expiry.

    An hour rather than `now`: far enough back that any "created before now"
    ordering holds, near enough that no expiry window can reach it.
    `tests/unit/test_queue_test_hygiene.py` keeps new drain tests off literal
    dates; `tests/unit/test_queue.py` is the model for testing the expiry
    boundary itself, which it does in offsets from a clock it owns."""
    return (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()


@pytest.fixture
def cp1252_locale(monkeypatch) -> None:
    """Make every `Path.read_text` and `Path.write_text` that names no
    encoding use cp1252, which is what Windows does with Python's UTF-8 mode
    off.

    A missing `encoding=` changes nothing on a UTF-8 locale, so without this
    a regression for it could fail only on a cp1252 host and would guard
    nothing on the Linux and macOS CI legs. Only those two `Path` methods
    are covered: a bare `open()` in text mode is not, and neither is a
    subprocess's text decoding. Write test inputs with `write_bytes`, which
    this leaves alone."""
    real_read, real_write = Path.read_text, Path.write_text

    def read_text(self, encoding=None, *args, **kwargs):
        return real_read(self, encoding or "cp1252", *args, **kwargs)

    def write_text(self, data, encoding=None, *args, **kwargs):
        return real_write(self, data, encoding or "cp1252", *args, **kwargs)
    monkeypatch.setattr(Path, "read_text", read_text)
    monkeypatch.setattr(Path, "write_text", write_text)


@pytest.fixture(autouse=True)
def _isolated_autolearn_state(tmp_path, monkeypatch):
    monkeypatch.setattr(autolearn, "state_path",
                        lambda: tmp_path / "autolearn_state.json")


@pytest.fixture(autouse=True)
def _isolated_registry(tmp_path, monkeypatch):
    """Keep `registry.registry_path()` off the real `~/.aramid/repos.toml`.

    Lived in tests/integration/conftest.py while only `cmd_init` (register)
    and `cmd_uninstall` (deregister) touched the registry -- a WRITE seam,
    guarding the developer's real file from the suite. `doctor` now READS it
    too: an editable live install fails doctor only when repos are
    registered, so a unit test calling `cmd_doctor` on a machine with real
    consumers and an editable install would see exit 2 while CI (empty home,
    editable checkout) sees 0. Same class as the three fixtures below: real
    machine state deciding a test. Repo-wide, like them. A later
    `monkeypatch.setattr(registry, "registry_path", ...)` in a test body
    still wins."""
    monkeypatch.setattr(registry, "registry_path", lambda: tmp_path / "repos.toml")
    # The drain runs THIS suite inside a consumer worktree, where every
    # subprocess carries the marker `registry.register` refuses on; the
    # registry tests would then refuse their own fixtures and the mutation
    # baseline would read failing. A test that wants the marker sets it.
    monkeypatch.delenv("ARAMID_CONSUMER_WORKTREE", raising=False)


@pytest.fixture(autouse=True)
def _isolated_temp_shells(tmp_path, monkeypatch):
    """Keep `leftovers.sweep` off the real temp dir. Every `cmd_drain`
    sweeps `leftovers.temp_root()` for dead `aramid-<kind>-*` shells; the
    first run of the drain suite after the sweep landed removed 34 of them
    from the developer machine for real -- correct on the machine, but
    machine state is not the suite's to change, and a test that plants a
    shell must see only its own. A test that wants the real dir sets
    `temp_root` back itself (none does)."""
    shells = tmp_path / "aramid-temp"
    shells.mkdir(exist_ok=True)
    monkeypatch.setattr(leftovers, "temp_root", lambda: shells)


@pytest.fixture(autouse=True)
def _isolated_git_template(tmp_path, monkeypatch):
    """Neutralize git's machine-global `init.templateDir`.

    The suite runs `git init` in ~49 places. A global template -- aramid's own
    (`aramid hooks install`), husky's, a corporate one -- seeds `.git/hooks`
    in every one of those repos, which silently invalidates every assertion
    about hook absence and makes `probe_interpreter` parse a shim that the
    test never installed.

    This is not hypothetical: installing aramid's own template turned 5 tests
    red across test_init, test_doctor and test_gates_end_to_end, and they were
    red for a reason that had nothing to do with the code under test. Worse,
    they stayed GREEN in CI (no global template there), so the suite's result
    depended on the developer's machine config.

    Point at an EMPTY DIRECTORY rather than the empty string. `GIT_TEMPLATE_DIR=""`
    looks like it should mean "no template" and does not: on Windows an empty
    env var is effectively unset, so git falls straight back to
    `init.templateDir`. Verified by probe -- `os.environ` showed `''` while
    `git init` still seeded pre-commit and pre-push. An existing empty
    directory is unambiguous on every platform."""
    empty = tmp_path / "empty-git-template"
    empty.mkdir(exist_ok=True)
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(empty))


@pytest.fixture(autouse=True)
def _isolated_tools_dir(tmp_path, monkeypatch):
    """Keep `toolpath.resolve` off the real `~/.aramid/tools`.

    `resolve()` falls back to aramid's managed binaries, so on a machine where
    someone ran `aramid doctor --fix` the suite would find a real gitleaks that
    CI does not have -- and a test simulating "BLOCK-tier tool missing" would
    quietly stop simulating anything. Same class as the template above: real
    machine state leaking into test outcomes. Tests that want the managed dir
    patch this themselves; a later monkeypatch wins.

    Set via ENV VAR rather than by patching the function, because several
    tests drive a real `git commit` through an installed hook and the gate
    then runs in a SPAWNED process (git -> sh shim -> interpreter ->
    `aramid check`). A monkeypatch in the pytest process cannot reach that
    child: it would resolve the real ~/.aramid/tools and the test's
    PATH-scrubbing would stop simulating a missing tool. That is exactly how
    test_windows_hooks' fail-open assertion broke. An env var is inherited
    all the way down the chain."""
    monkeypatch.setenv(toolpath.TOOLS_DIR_ENV, str(tmp_path / "aramid-tools"))


@pytest.fixture(autouse=True)
def _isolated_user_config(tmp_path, monkeypatch):
    """Keep `config.load_config` off the real `~/.aramid/config.toml`.

    `load_config` layers `_user_config_path()` (`Path.home() / ".aramid" /
    "config.toml"`) over the packaged defaults before the repo's own
    aramid.toml. Same class as the three fixtures above: a developer machine
    that happens to have a real ~/.aramid/config.toml (e.g. one that sets
    `[tests]`/`test_command` for unrelated reasons) would silently change
    what every `load_config(...)`-calling test sees, while CI -- which has
    no such file -- would keep reporting green. `doctor` (T-2) is the first
    caller of `load_config` these doctor tests exercise, but every other
    `cmd_*` entry point already calls it too, so this protects the whole
    suite, not just the new tests, exactly like the tools-dir fixture
    protects more than just the tests that added it.

    Point at a path that does not exist (matching `probe_tool`'s own
    "not found" contract) rather than an empty file -- `load_config` already
    treats a missing user config as "no override", so this reproduces
    today's typical clean-machine behavior instead of inventing a new one.

    Also empties `config._WARNED`, the set of config warnings this process
    has already printed, so a test sees its own warnings and no other's."""
    monkeypatch.setattr(config, "_user_config_path",
                        lambda: tmp_path / "no-such-user-config.toml")
    monkeypatch.setattr(config, "_WARNED", set())


@pytest.fixture(autouse=True)
def _isolated_fleet_store(tmp_path, monkeypatch):
    """Keep every fleet write (`fleet.store_dir()`) off the real `~/.aramid`.

    `cmd_check` appends a fleet health row on every recording run and
    `cmd_drain` writes the verdict and notices; without this, every gate a
    test runs -- hundreds per suite -- would land in the developer's real
    store and the drain tests would judge a fleet that includes tmp repos.
    Set via ENV VAR, like the tools dir above, because several tests drive
    the gate through a real git hook in a spawned process that a monkeypatch
    cannot reach. A later `monkeypatch.setenv` in a test body still wins."""
    monkeypatch.setenv(fleet.FLEET_DIR_ENV, str(tmp_path / "aramid-fleet"))


@pytest.fixture(autouse=True)
def _no_release_check_network(monkeypatch):
    """No test reaches PyPI or GitHub. The environment variable switches the
    check off in this process and in every child (a child inherits it). The
    patched opener covers this process only, for a test that switches the
    check back on. The check swallows a fetch that raises, by design, so the
    raise below proves nothing: the attempt is counted and asserted after
    the test."""
    from aramid import release_fetch
    attempts = []

    def _refuse(*a, **k):
        attempts.append(1)
        raise AssertionError("a test tried to reach the network through release_fetch")
    monkeypatch.setenv("ARAMID_UPDATE_CHECK", "0")
    monkeypatch.setattr(release_fetch, "_opener", _refuse)
    yield
    assert not attempts, "a test tried to reach the network through release_fetch"


@pytest.fixture(autouse=True)
def _isolated_handover_key(tmp_path, monkeypatch):
    """Keep the session-handover signing key (`handover.key_path()`) off the
    real `~/.aramid`. A test that created or rotated the real key would make
    a pending handover on the operator's machine silently unverifiable.
    Set via ENV VAR, like the fleet store above, so a spawned child sees it
    too: tests/integration/test_agent_hook_cli.py runs the SessionStart hook
    in a real `python -m aramid` child, which must verify a handover the test
    wrote in-process with the same key. (The one test that spawns `aramid
    handover write` gives it an empty body, which it refuses.) A later
    `monkeypatch.setenv` still wins."""
    monkeypatch.setenv("ARAMID_HANDOVER_KEY_FILE", str(tmp_path / "handover.key"))


_PROVIDER_CLIS = frozenset({"codex", "claude"})


@pytest.fixture(autouse=True)
def _no_reachable_providers(tmp_path, monkeypatch):
    """Make every test machine look like CI to the LLM providers (FN-33).

    A provider counts as installed when `codex` / `claude` is on PATH
    (`shutil.which`) or `OPENROUTER_API_KEY` / `OLLAMA_API_KEY` is set. CI has
    none of the four, so a test that drains through the llm-review consumer
    degrades quietly there; on a developer machine that has them, the same
    test made real provider calls (measured 2026-10-08: two drain tests in
    test_mutation_consumer.py each called codex and claude) and every call
    appended to the real `~/.aramid/llm_spend.jsonl`.

    Hides the two CLI names from `shutil.which` and delegates every other
    name, because the runners, toolpath and doctor find git and the analyzers
    through it. Deletes the two keys from os.environ, which a spawned child
    inherits; the `which` filter and the spend redirect are in-process only
    (no test spawns a consumer-running drain: the one `drain` child is
    `--help`). A later monkeypatch in a test body still wins, which is how the
    provider unit tests stub a binary or a key of their own.

    `toolpath.which` asks `shutil.which` first, so it is covered by the same
    filter. Its second look, `toolpath._on_path`, walks PATH by itself and is
    hidden from the two names as well (FN-46)."""
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    real_which, real_on_path = shutil.which, toolpath._on_path

    def provider(cmd) -> bool:
        return os.path.splitext(os.path.basename(os.fspath(cmd)))[0].lower() in _PROVIDER_CLIS

    def which(cmd, *args, **kwargs):
        if provider(cmd):
            return None
        return real_which(cmd, *args, **kwargs)

    def on_path(name, **kwargs):
        return None if provider(name) else real_on_path(name, **kwargs)

    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(toolpath, "_on_path", on_path)
    monkeypatch.setattr(spend, "spend_path", lambda: tmp_path / "llm_spend.jsonl")


@pytest.fixture(autouse=True)
def _stub_agent_interpreter_probe(request, monkeypatch):
    """doctor.agent_interpreter_lines spawns a real subprocess against
    PATH's python -- machine state, not repo state. Stubbed suite-wide so
    doctor-reaching tests are hermetic; the probe's own tests opt out with
    @pytest.mark.real_interpreter_probe and stub the subprocess instead."""
    if "real_interpreter_probe" in request.keywords:
        yield
        return
    from aramid.commands import doctor
    monkeypatch.setattr(doctor, "agent_interpreter_lines", lambda: [])
    yield


@pytest.fixture(autouse=True)
def _stub_installed_task_limit(request, monkeypatch):
    """`cmd_drain` reads the installed Windows task's time limit (FN-14:
    its deadline sits under it) through `schtasks` -- machine state, and a
    real scheduler query in every drain test. Stubbed suite-wide to "no
    task"; the reader's own tests opt out with
    @pytest.mark.real_task_limit_probe and stub the subprocess instead."""
    if "real_task_limit_probe" in request.keywords:
        yield
        return
    from aramid.commands import schedule
    monkeypatch.setattr(schedule, "installed_task_limit_minutes", lambda: None)
    yield


@pytest.fixture(autouse=True)
def _stub_drain_job(request, monkeypatch):
    """On Windows `cmd_drain` holds its process in a kill-on-close Job object
    for the rest of its life (aramid.drain_job). In-process that process is
    the pytest worker: every drain test would nest it one job deeper and
    hand every later child the worker starts to the job. Stubbed suite-wide
    to "not joined"; drain_job's own tests opt out with
    @pytest.mark.real_drain_job and fake kernel32 instead, and the real job
    is proven in a child process (tests/integration/test_drain_deadline.py)."""
    if "real_drain_job" in request.keywords:
        yield
        return
    from aramid import drain_job
    monkeypatch.setattr(drain_job, "join", lambda: drain_job.Outcome(None, False))
    yield


@pytest.fixture
def checkout_env() -> dict[str, str]:
    """`os.environ` with the aramid THIS process imported first on PYTHONPATH.

    For any test that spawns `python -m aramid`, or anything that reaches it
    (a git hook, a shim). `pythonpath = ["src"]` in pyproject is a pytest ini
    setting: it shapes this process's `sys.path`, and a child inherits none of
    it. On a machine running the two-aramid separation (RELEASING.md, "Two
    aramids share this machine") a bare child therefore resolves the INSTALLED
    WHEEL -- a different program from the one under test. Measured 2026-08-26:
    the parent had imported `src/aramid`; the child printed
    `site-packages/aramid`. CI never sees this, because CI installs `-e` and
    a bare child finds the checkout by accident of the install mode. The
    local pre-push gate, which runs this suite, is exactly where it lands.

    Derived from `aramid.__file__` rather than a hardcoded `src` so the child
    is bound to whatever the parent actually imported (test_version.py's
    rationale: a perturbation run pointed at a scratch tree stays honest).
    PREPENDED, not assigned: the product's own `run_subprocess` prepends for
    the same reason -- assigning would drop whatever the developer's
    environment needed (tests/unit/test_worktree_import_env.py).

    Returned as a NEW dict. Editing os.environ in place would bind every later
    child in the session, including the product's own gate subprocesses,
    whose tests assert what THEY prepend. Binding is explicit, per call site.
    Guarded by tests/unit/test_checkout_env.py.
    """
    src_root = Path(aramid.__file__).resolve().parent.parent
    env = dict(os.environ)
    prior = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(src_root) + (os.pathsep + prior if prior else "")
    return env


@pytest.fixture
def lock_here(tmp_path, monkeypatch) -> Path:
    """Make this checkout look installed in `tmp_path / "site"`, for tests of
    the install lock in this process. Returns the lock target there."""
    site = tmp_path / "site"
    pkg = site / "aramid"
    pkg.mkdir(parents=True)
    target = install.lock_target(pkg)       # before it is patched
    meta = site / f"aramid-{aramid.__version__}.dist-info"
    monkeypatch.setattr(install, "package_dir", lambda: pkg)
    monkeypatch.setattr(install, "lock_target", lambda *a, **k: target)
    monkeypatch.setattr(install, "dist_info_dir", lambda *a, **k: meta)
    monkeypatch.setattr(install, "installed_version", lambda *a, **k: aramid.__version__)
    return target


# Takes the lock the way a command (shared) or an updater (exclusive) does, and
# keeps it until a line or end of input arrives. The child imports
# aramid.install_lock itself: this file must not.
_HOLDER = """
import sys
from aramid import install, install_lock
fd = install_lock.try_{how}(install.lock_target())
if fd is None:
    print("refused", flush=True)
    sys.exit(3)
print("held", flush=True)
sys.stdin.readline()
install_lock.release(fd)
"""


class _ScratchInstall:
    """A copy of aramid that a child process imports as an installed one."""

    def __init__(self, root: Path):
        self._root = root
        self._repos = 0
        self.holders: list[subprocess.Popen] = []
        self.site = root / "site"
        source = Path(aramid.__file__).resolve().parent
        shutil.copytree(source, self.site / "aramid", ignore=shutil.ignore_patterns("__pycache__"))
        self._meta = self.site / f"aramid-{aramid.__version__}.dist-info"
        self._meta.mkdir()
        self._write_metadata(aramid.__version__)
        self.env = dict(os.environ)
        prior = self.env.get("PYTHONPATH")
        self.env["PYTHONPATH"] = str(self.site) + (os.pathsep + prior if prior else "")
        self.target = install.lock_target(self.site / "aramid")

    def _write_metadata(self, version: str) -> None:
        (self._meta / "METADATA").write_text(f"Name: aramid\nVersion: {version}\n", encoding="utf-8")

    def set_version(self, v: str) -> None:
        self._meta = self._meta.rename(self.site / f"aramid-{v}.dist-info")
        self._write_metadata(v)

    def hide_metadata(self) -> None:
        # pip's own name for a directory it is replacing
        self._meta = self._meta.rename(self.site / ("~" + self._meta.name[1:]))

    def repo(self) -> Path:
        self._repos += 1
        r = self._root / f"scratch-repo-{self._repos}"
        r.mkdir()
        for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
                  ["config", "user.name", "t"]):
            subprocess.run(["git", *a], cwd=r, check=True, capture_output=True, timeout=60)
        (r / "aramid.toml").write_text("schema_version = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True, timeout=60)
        subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=r, check=True, capture_output=True,
                       timeout=60)
        return r

    def run(self, *args: str, cwd: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-P", "-m", "aramid", *args], env=self.env, cwd=cwd,
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=120)

    def holder(self, how: str) -> subprocess.Popen:
        """A child that holds the lock, `how` being "shared" or "exclusive".
        End it with `p.stdin.close(); p.wait(10)`."""
        p = subprocess.Popen([sys.executable, "-P", "-c", _HOLDER.format(how=how)], env=self.env,
                             cwd=self._root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             text=True, encoding="utf-8", errors="replace")
        self.holders.append(p)
        first: list[str] = []
        reader = threading.Thread(target=lambda: first.append(p.stdout.readline()), daemon=True)
        reader.start()
        reader.join(30)
        said = first[0].strip() if first else None
        if said != "held":
            p.kill()
            p.wait(10)
            reader.join(10)
            raise AssertionError(f"the {how} holder did not get the lock; it said {said!r}")
        return p


@pytest.fixture
def scratch_install(tmp_path):
    """For tests with child processes: `site` holds a copy of the package and
    its metadata, `env` makes a child import it, `target` is its lock target."""
    scratch = _ScratchInstall(tmp_path)
    yield scratch
    # A test that failed part way must not leave a child waiting on its input.
    # Every step is tried whatever the others did, all the kills first, and the
    # first failure is raised at the end.
    failures = []
    steps = [p.kill for p in scratch.holders]
    for p in scratch.holders:
        steps += [functools.partial(p.wait, 10), p.stdin.close, p.stdout.close]
    for step in steps:
        try:
            step()
        except (OSError, subprocess.TimeoutExpired) as e:
            failures.append(e)
    if failures:
        raise failures[0]
