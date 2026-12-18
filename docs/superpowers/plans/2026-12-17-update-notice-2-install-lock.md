# Update Notice, Step 2: The Install Lock — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A replacement of the tool made by the promotion script or by `doctor --fix` never catches a running aramid command, and a command that starts during one, or after any replacement that changed the version, stops cleanly, writing nothing, instead of running on a mix of old and new code.

**Architecture:** One operating-system lock tied to the directory that holds the installed package. On Linux and macOS the lock is on that directory itself; on Windows it is on a lock file in it. The command-line entry and each MCP tool call take it shared and then check that the version on disk is the version they loaded. Whatever replaces packages (`doctor --fix`, the promotion script) takes it exclusively, and refuses if it cannot. A small registry in the machine store says who holds it, for messages only.

**Tech Stack:** Python standard library only (`ctypes` and `msvcrt` on Windows, `fcntl` elsewhere); pytest with fakes for both platform arms and with real child processes.

**Spec:** `docs/superpowers/specs/2026-12-17-aramid-update-notice-design.md` (sections 9.5, 9.8, 11, 14 rows 4 and 14, 15 items 3 and 10).

## What this step does not cover

Said here so that nobody reads the lock as more than it is. Each line also goes in the changelog (Task 7).

- **A replacement by anything that takes no lock**: a plain `pip install -U aramid`, pipx, uv, conda. Until step 3 ships, that is how every repo's user updates. Only the promotion script and `doctor --fix` take the lock in this step. Commands running during such a replacement are not protected. A command that starts while the metadata directory is momentarily gone finds the lock free and nothing to compare, and runs on a half-written package; one that starts after it finds the new version and stops (exit 4).
- **Commands of an aramid from before this release** hold no lock. That includes every command running when this release is first promoted: the first promotion onto it is unprotected.
- **MCP servers started before this release** have no check, and go on importing from the package after a replacement (design 9.8 and section 10).
- **The agent hooks** take no lock, for speed. One may fail once during a replacement; the harness then lets the tool call through (design section 10).
- **Programs a gate started that outlive it** (an analyzer still reading a rules file inside the package). A child started with `subprocess` does not keep the lock (measured on Windows and Linux).
- **On Windows, an install directory the user cannot write** has no lock file, so no lock. The version check still runs there. On the other side, `doctor --fix` and the promotion script refuse there, every time, because they do nothing without the lock; `doctor --fix` works there today. The same holds on a file system that cannot lock. This is the cost of the exclusive side failing closed (design section 16, items 23 and 24).
- **On Windows, a source checkout or an editable install** takes no lock at all: it has no metadata directory beside the package and no lock file (`applies`, Task 3).
- **A reinstall of the same version by anything that takes no lock.** The version check cannot see it. (The promotion script does reinstall a version that is live but not as a promoted wheel, `promote_live.py:298-304`; it holds the lock while it does.)
- **A triage refused in the post-commit hook is silent.** That shim always exits 0 (`docs/user-guide.md:104`), so exit 4 stops nothing there and that run triages nothing.
- **The time a command spends importing, before it has parsed its arguments** (about 0.4 seconds: `aramid --version` took 420 to 524 ms on 2026-12-17). A replacement that begins in that window is caught afterwards, before the command does any work: the command fails while importing (exit 1, which blocks at every hook tier), or meets the exclusive lock, or finds a version on disk that is not the one it loaded (exit 4 both).
- **An install a dead pip left with no metadata directory, or with two.** Commands still take the lock there, but the version check has nothing to compare, and nothing reports it yet.

Deferred to the step 3 plan by name: refusing while another pip process runs for this interpreter (design 14, row 4); running pip isolated from the user's pip configuration (14 row 5, 15 item 5; `doctor --fix` keeps the user's configuration, as today, and gains only `-P`); looking at the running processes (9.5); recording a process's start time in the registry (9.5; until then an unfinished entry stops counting after 24 hours); reporting an install whose metadata is missing or doubled.

## Measured before this plan was written (2026-12-17)

Throwaway scripts, kept outside the repo in `~/.claude/projects/F--Projects-aramid/update-spike-20261217/` (`lock_spike.py`, `flock_spike.py`, `dirlock_spike.py`). Two runs of each, with the same results; Windows 11 with CPython 3.14, and Ubuntu under WSL with CPython 3.12.

| Fact | Windows (`LockFileEx` on a file) | Linux (`flock`) |
|---|---|---|
| Two processes hold it shared together | yes | yes |
| Exclusive is refused while anyone holds it shared, and the reverse | yes | yes |
| A second handle in the SAME process conflicts the same way | yes | yes |
| The holder is killed | free on the next attempt | free on the next attempt |
| A child started with `subprocess` outlives the holder | does not keep the lock | does not keep the lock |
| A child made with `os.fork` and no `exec` outlives the holder | not applicable | KEEPS the shared lock until it ends (aramid makes none today) |
| The lock FILE is deleted while held | refused (`WinError 32`) | **allowed; the next process then locks a new file and is not excluded** |
| Locking the DIRECTORY instead | not tried | works, also on a read-only directory; files written and the package renamed inside it do not disturb it |
| A lock file in a missing directory, or a directory where the file should be | `OSError` | `OSError` |
| Take and release once | about 350 microseconds | about 8 microseconds |

The Linux row in bold is why the lock is on the directory there. Not measured: macOS; network file systems.

## Global Constraints

- `src/aramid/versions.py` and `src/aramid/install.py` (`package_dir`, `dist_info_dir`, `installed_version`) are created by the step 1 plan, `docs/superpowers/plans/2026-12-17-update-notice-1-recognise-and-tell.md`. If this plan is built first, create them from that plan: Task 1 steps 1 to 4, and Task 6 steps 1 and 2. The same files, the same tests.
- **The lock code stays light.** `install`, `install_lock` and `work_registry` import only the standard library and aramid's `versions`, `storefile` (Task 4), `handover` and `toolpath`. They never import `fleet`, which loads 45 more aramid modules, `sqlite3` and a third-party package (measured 2026-12-18): the MCP server and the promotion script import the lock code at their start. Task 4 pins it.
- No new runtime dependency. No environment variable or config key that moves or disables the lock: tests reach it by patching `install.lock_target` (in this process) or through the `scratch_install` fixture (in a child).
- **Failure directions.** The shared side fails open: if the lock cannot be opened or taken for any reason other than "another process holds it", the command runs. It still compares versions, which needs no lock. The exclusive side fails closed: if it cannot open or take the lock, nothing is replaced. (Design section 11 lets a command carry on through lock trouble "since no update can be running without it"; that is only true if the updater refuses to run without it.)
- "Another process holds it" is exactly: `BlockingIOError` from `flock`, or `LockFileEx` failing with last error 33 (`ERROR_LOCK_VIOLATION`). Every other failure is an `OSError` to the caller, never a refusal: a file system that cannot lock must not read as "being updated" for ever.
- A command that is refused returns before the config or the ledger is read. It writes no ledger event and no fleet row. Its exit code is `4`, which every hook tier treats as a failure (`hooks.py:116-129`).
- The registry is information. No decision may rest on it alone. Text taken from it is printed only through `handover.printable_line` (`handover.py:407-411`), cut to 200 characters.
- Callers reach `install`, `install_lock` and `work_registry` through the module (`install_lock.guard(...)`, not `from ... import guard`), so a test that replaces a function reaches every caller.
- **The latent-mutant ratchet** (CI, `.github/workflows/aramid.yml:126-132`) gives a new file a baseline of 0, and counts a mutant on any statement `tests/unit` does not execute on Linux. So both platform arms are module-level seams driven by fakes, the way `tests/unit/test_drain_lock_mutex.py:157-211` pins the drain's lock, and every new branch in `cli.py`, `mcp.py` and `doctor.py` has a test under `tests/unit`. The real-process tests in `tests/integration` are in addition; they count for nothing in the ratchet. Task 7 runs it.
- Real-process tests use a line-based handshake, never a sleep. A holder that is to end normally releases the lock explicitly before it exits. A test never probes with the exclusive lock while a child may still be about to take the shared one: that probe can itself refuse the child. Only after a child has ended, or been killed, may a test wait for the lock to come free, by polling with a 5-second deadline: Windows frees a lock on close only eventually (`commands/drain.py:142-145`).
- What a child process inherits from the suite's isolation: the fleet store, the tools directory, the handover key and the git template (environment variables). NOT the user config, the repo registry, the autolearn state, the drain's lock (`~/.aramid/drain.lock`), the temp-directory sweep, the provider command lines or the spend file (attribute patches, `tests/conftest.py:87, 95-106, 181`): a child uses the machine's real ones. So a child-process test asserts an exact exit code only where the command is refused before it reads anything (exit 4); where a command is meant to run, it asserts "not refused" (`returncode != 4` and no refusal line on standard error).
- **A child process never runs a command that does work on a repo.** A test is run first in the state where the guard does not yet refuse (the red run), and after any later fault in the guard: whatever the child was asked to do, it then does. Every child runs in the scratch repo, never in this checkout (`aramid drain` with no argument drains the repo it is started in, `cli.py:438-440`); a drain is only ever started with `--dry-run`, which takes no drain lock and starts nothing (`commands/drain.py:754, 773, 804-805`); and every child has a time limit (the suite has no pytest-timeout).
- Every test file has a basename no other file under `tests/` has.
- Run tests as `python -P -m pytest <file> -q` from the repo root. The full suite is run once, in Task 7.
- Commit procedure, every task: `git add <files>`, then `aramid check --staged`, then `git commit -F <message file>` with one message file per commit. Never `--no-verify`. Never `pip install -e .`. The trailer names the model that ran.
- Cross-file questions go to `python -P -m graphite query "..."`, not to grep.

## Review Focus

Conditions people will meet that the spec implies, most likely first. Each has a test in the task named.

1. **A replacement by the promotion script or `doctor --fix` is in progress and the package's metadata directory is momentarily gone.** Expected: a command that starts then exits 4. The lock must not depend on the thing being replaced (Tasks 1 and 3).
2. **The lock cannot be created** (Windows, an install directory the user cannot write). Expected: commands run normally, with no message; a command that loaded another version than the one on disk still stops (Task 3).
3. **A process dies while holding the lock.** Expected: the next attempt succeeds with nothing to clean up, and the dead command does not stay listed as running (Tasks 2 and 4).
4. **Two installs on one machine** (a virtual environment and the user site). Expected: each has its own lock, and a command of one is never named as blocking the other (Tasks 1 and 4).
5. **The registry file is huge, corrupt or planted.** Expected: it is ignored where unreadable, pruned when large, never fails a command, and none of its text reaches the screen as written (Task 4).

## Test helpers used below

Two fixtures in `tests/conftest.py`, added in Task 1, and one function each test file defines for itself. `tests/conftest.py` does not import `aramid.install_lock`: that module arrives in Task 2, and an import there would break the collection of the whole suite in the commit between the two tasks.

- `lock_here`: a fixture for tests in this process. It makes `tmp_path / "site" / "aramid"`, patches `install.package_dir` to return it, `install.lock_target` to return the lock target for it whatever argument it is given (the directory `site` on Linux and macOS, `site / LOCK_NAME` on Windows), `install.dist_info_dir` to return a path and `install.installed_version` to return `aramid.__version__`. It returns the target. It makes this checkout look installed there.
- `scratch_install`: a fixture for tests with child processes. See Task 1.
- `free(target)`: written at the top of every test file that uses it (from Task 2 on). No test in this repo imports from `conftest`.

```python
def free(target):
    """True when nobody holds the lock: the exclusive lock could be taken (and was given straight back)."""
    fd = install_lock.try_exclusive(target)
    if fd is not None:
        install_lock.release(fd)
    return fd is not None
```

---

### Task 1: Where the lock lives, and a scratch install for tests

**Files:**
- Modify: `src/aramid/install.py`
- Modify: `tests/conftest.py` (`lock_here`, `scratch_install`)
- Modify: `.gitignore` (the line `aramid.install.lock`)
- Test: `tests/unit/test_install_lock_target.py`

**Interfaces:**
- Produces, in `install.py`:
  - `LOCK_NAME = "aramid.install.lock"`
  - `_WIN = sys.platform == "win32"` (a seam)
  - `lock_target(pkg_dir: Path | None = None) -> Path`: the directory that holds the package (`package_dir().parent`) on Linux and macOS; that directory `/ LOCK_NAME` on Windows. It depends on the package's location alone, never on the metadata directory.
- Produces, in `tests/conftest.py`: fixture `scratch_install` returning an object with
  - `site: Path`: `tmp_path / "site"`, holding a copy of the package this process imported (without `__pycache__`) and `aramid-<version>.dist-info/METADATA` with `Name: aramid` and `Version: <aramid.__version__>`;
  - `env: dict[str, str]`: a copy of `os.environ` with `PYTHONPATH` set to `site` followed by what it held before;
  - `target: Path`: `install.lock_target(site / "aramid")`;
  - `set_version(v: str) -> None`: renames the `dist-info` directory for `v` and rewrites its `Version:` line;
  - `hide_metadata() -> None`: renames the `dist-info` directory to a name that is not one, as the middle of a replacement leaves it;
  - `repo() -> Path`: a new git repo under `tmp_path` (`git init -q -b main`, an `aramid.toml` holding `schema_version = 1`, one commit), as `tests/unit/test_agent_hook_session_budget.py:39-50` builds one;
  - `run(*args, cwd)`: `subprocess.run([sys.executable, "-P", "-m", "aramid", *args], env=self.env, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)`. `cwd` has no default: every caller names the scratch repo or a temporary directory, never this checkout (Global Constraints);
  - `holder(how)`: starts `python -P -c <code>` with `self.env`. The code (which imports `aramid.install_lock` itself, in the child) takes the lock on `install.lock_target()` through `install_lock.try_shared` or `try_exclusive` (`how` is `"shared"` or `"exclusive"`). If it did not get the lock it prints `refused` and exits 3. Otherwise it prints `held`, waits for one line on standard input, calls `install_lock.release`, and exits 0. `holder` reads the child's first line with a 30-second limit (a thread that reads the line and is joined with a timeout, as `tests/integration/test_mcp_server.py:26-31` bounds its reads); on anything but `held` it kills the child and raises `AssertionError` naming what it read. It returns the process. Ending it is `p.stdin.close(); p.wait(10)`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_on_linux_and_macos_the_lock_is_the_directory_that_holds_the_package(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "_WIN", False)
    assert install.lock_target(tmp_path / "site" / "aramid") == tmp_path / "site"


def test_on_windows_it_is_a_file_in_that_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "_WIN", True)
    assert install.lock_target(tmp_path / "site" / "aramid") == tmp_path / "site" / "aramid.install.lock"


def test_it_does_not_depend_on_the_metadata_directory(tmp_path):
    (tmp_path / "site" / "aramid").mkdir(parents=True)
    before = install.lock_target(tmp_path / "site" / "aramid")
    (tmp_path / "site" / "aramid-0.21.9.dist-info").mkdir()
    assert install.lock_target(tmp_path / "site" / "aramid") == before


def test_two_installs_have_two_locks(tmp_path):
    assert install.lock_target(tmp_path / "a" / "aramid") != install.lock_target(tmp_path / "b" / "aramid")


def test_with_no_argument_it_is_this_aramid():
    assert install.lock_target() == install.lock_target(install.package_dir())


def test_the_scratch_install_is_what_a_child_imports(scratch_install):
    out = subprocess.run([sys.executable, "-P", "-c",
                          "import aramid, aramid.install as i; print(aramid.__file__); print(i.lock_target());"
                          " print(i.installed_version())"],
                         env=scratch_install.env, capture_output=True, text=True, check=True).stdout.splitlines()
    assert Path(out[0]).parent == scratch_install.site / "aramid"
    assert Path(out[1]) == scratch_install.target
    assert out[2] == aramid.__version__


def test_the_scratch_install_can_change_and_lose_its_metadata(scratch_install):
    scratch_install.set_version("9.9.9")
    assert install.installed_version(scratch_install.site / "aramid") == "9.9.9"
    scratch_install.hide_metadata()
    assert install.installed_version(scratch_install.site / "aramid") is None
```

- [ ] **Step 2: Run them.** `python -P -m pytest tests/unit/test_install_lock_target.py -q`. Expected: FAIL, `install` has no `lock_target`.

- [ ] **Step 3: Implement `lock_target` and the three helpers.**

- [ ] **Step 4: Run them.** Expected: PASS.

- [ ] **Step 5: Commit.**

```
feat(lock): where an install's lock lives, and a scratch install for the tests
```

---

### Task 2: The lock itself

**Files:**
- Create: `src/aramid/install_lock.py`
- Test: `tests/unit/test_install_lock_arms.py`, `tests/integration/test_install_lock_processes.py`

**Interfaces:**
- Produces:
  - `try_shared(target: Path) -> int | None` and `try_exclusive(target: Path) -> int | None`: open the target and try once, without waiting. They return a descriptor that holds the lock, or `None` when another process's lock stands in the way (see Global Constraints for exactly when). Every other failure closes the descriptor and raises `OSError`.
  - `release(fd: int) -> None`: unlocks explicitly, then closes; never raises. Both the unlock and the close are tried, each inside its own `except (OSError, ValueError, OverflowError)`: measured 2026-12-18, a descriptor of -1 gives `OSError` from `os.close` and `msvcrt.get_osfhandle` but `ValueError` from `fcntl.flock`, and one outside a C int (`2**63`) gives `OverflowError` from all three.
- Module-level seams, so a unit test can run either arm on any machine: `_WIN = sys.platform == "win32"`; the names `fcntl` and `msvcrt` (imported under the platform test; a test sets them with `raising=False`); `_k32()`, which returns `ctypes.WinDLL("kernel32", use_last_error=True)` with `argtypes` set for `LockFileEx` and `UnlockFileEx`, built on each call; `_handle(fd)` (`msvcrt.get_osfhandle(fd)`); `_last_error()` (`ctypes.get_last_error()`); `_overlapped()`, which returns a new `OVERLAPPED` structure with `Offset` and `OffsetHigh` both 0 (the byte that is locked is a contract between this code and an older install's: both must lock the same one). The structure is built from plain `ctypes` types, so the module imports everywhere.
- Linux and macOS: the target is a directory: `os.open(target, os.O_RDONLY)`, then `fcntl.flock` with `LOCK_NB` and `LOCK_SH` or `LOCK_EX`. `flock`, not `lockf`, for the reason at `commands/drain.py:124-130`.
- Windows: the target is a file: `os.open(target, os.O_RDWR | os.O_CREAT)`, falling back to `os.O_RDONLY` on `PermissionError` (a lock file somebody else created); then `LockFileEx` on its handle over one byte at offset 0, with `LOCKFILE_FAIL_IMMEDIATELY` (1) and, for exclusive, `LOCKFILE_EXCLUSIVE_LOCK` (2).

- [ ] **Step 1: Write the failing unit tests.** Both arms, on whatever machine runs them. The target is an ordinary file in `tmp_path` for both: opening is not what these tests are about.

```python
class FakeFcntl:
    LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8

    def __init__(self, error=None):
        self.calls, self.error = [], error

    def flock(self, fd, op):
        self.calls.append((fd, op))
        if self.error is not None and op != self.LOCK_UN:
            raise self.error


class FakeK32:
    def __init__(self, ok=True):
        self.calls, self.ok = [], ok

    def LockFileEx(self, handle, flags, reserved, low, high, overlapped):
        self.calls.append(("lock", handle, flags, low, high))
        return self.ok

    def UnlockFileEx(self, handle, reserved, low, high, overlapped):
        self.calls.append(("unlock", handle, low, high))
        return True


def closed(fd):
    try:
        os.fstat(fd)
    except OSError:
        return True
    return False


@pytest.fixture
def target(tmp_path):
    t = tmp_path / "t"
    t.write_bytes(b"")
    return t


def posix(monkeypatch, fake):
    monkeypatch.setattr(install_lock, "_WIN", False)
    monkeypatch.setattr(install_lock, "fcntl", fake, raising=False)


def windows(monkeypatch, fake, last_error=33):
    """Returns the list of descriptors the code under test asked a handle for."""
    fds = []
    monkeypatch.setattr(install_lock, "_WIN", True)
    monkeypatch.setattr(install_lock, "_k32", lambda: fake)
    monkeypatch.setattr(install_lock, "_handle", lambda fd: fds.append(fd) or 77)
    monkeypatch.setattr(install_lock, "_last_error", lambda: last_error)
    return fds


def test_posix_shared_and_exclusive_are_non_blocking_flocks(target, monkeypatch):
    fake = FakeFcntl()
    posix(monkeypatch, fake)
    a, b = install_lock.try_shared(target), install_lock.try_exclusive(target)
    assert [op for _, op in fake.calls] == [1 | 4, 2 | 4]
    install_lock.release(a)
    install_lock.release(b)
    assert [op for _, op in fake.calls][2:] == [8, 8] and closed(a) and closed(b)


def test_posix_a_lock_somebody_holds_is_none_and_leaves_no_descriptor(target, monkeypatch):
    fake = FakeFcntl(BlockingIOError(errno.EAGAIN, "locked"))
    posix(monkeypatch, fake)
    assert install_lock.try_exclusive(target) is None
    assert closed(fake.calls[0][0])


def test_posix_a_file_system_that_cannot_lock_is_an_error_not_a_refusal(target, monkeypatch):
    fake = FakeFcntl(OSError(errno.ENOLCK, "no locks available"))
    posix(monkeypatch, fake)
    with pytest.raises(OSError):
        install_lock.try_shared(target)
    assert closed(fake.calls[0][0])


def test_windows_it_is_one_byte_at_offset_zero_failing_at_once(target, monkeypatch):
    fake = FakeK32()
    windows(monkeypatch, fake)
    a, b = install_lock.try_shared(target), install_lock.try_exclusive(target)
    assert fake.calls == [("lock", 77, 1, 1, 0), ("lock", 77, 1 | 2, 1, 0)]
    install_lock.release(a)
    install_lock.release(b)
    assert fake.calls[2:] == [("unlock", 77, 1, 0), ("unlock", 77, 1, 0)] and closed(a) and closed(b)


def test_windows_a_lock_violation_is_none_and_any_other_failure_is_an_error(target, monkeypatch):
    fds = windows(monkeypatch, FakeK32(ok=False), last_error=33)
    assert install_lock.try_exclusive(target) is None
    assert closed(fds[0])
    fds = windows(monkeypatch, FakeK32(ok=False), last_error=5)
    with pytest.raises(OSError):
        install_lock.try_exclusive(target)
    assert closed(fds[0])


def test_the_byte_locked_on_windows_is_the_first_one():
    o = install_lock._overlapped()
    assert (o.Offset, o.OffsetHigh) == (0, 0)


def test_windows_a_lock_file_that_cannot_be_written_is_opened_for_reading(target, monkeypatch):
    windows(monkeypatch, FakeK32())
    real, flags = os.open, []

    def fake_open(path, flag, *a):
        flags.append(flag)
        if flag & os.O_RDWR:
            raise PermissionError(13, "read-only")
        return real(path, flag, *a)
    monkeypatch.setattr(install_lock.os, "open", fake_open)
    fd = install_lock.try_shared(target)
    assert fd is not None and flags == [os.O_RDWR | os.O_CREAT, os.O_RDONLY]
    install_lock.release(fd)


@pytest.mark.parametrize("arm", [posix, windows])
def test_a_target_that_cannot_be_opened_is_an_error_on_either_arm(tmp_path, monkeypatch, arm):
    arm(monkeypatch, FakeFcntl() if arm is posix else FakeK32())
    with pytest.raises(OSError):
        install_lock.try_shared(tmp_path / "no-such-dir" / "x")


class Failing:
    """An unlock that fails the way each platform was measured to fail."""
    LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8

    def __init__(self, error):
        self.error = error

    def flock(self, fd, op):
        raise self.error

    def UnlockFileEx(self, *a):
        raise self.error


@pytest.mark.parametrize("arm", [posix, windows])
@pytest.mark.parametrize("error", [OSError("x"), ValueError("x"), OverflowError("x")])
def test_release_closes_the_descriptor_whatever_the_unlock_does(target, monkeypatch, arm, error):
    arm(monkeypatch, Failing(error))
    fd = os.open(target, os.O_RDONLY)
    install_lock.release(fd)
    assert closed(fd)


@pytest.mark.parametrize("arm", [posix, windows])
@pytest.mark.parametrize("fd", [-1, 2**63, -2**63])
def test_release_never_raises_on_a_descriptor_that_is_not_one(monkeypatch, arm, fd):
    arm(monkeypatch, FakeFcntl() if arm is posix else FakeK32())
    monkeypatch.setattr(install_lock, "_handle", lambda fd: (_ for _ in ()).throw(OverflowError("x")))
    install_lock.release(fd)


def test_the_windows_seams_ask_windows(monkeypatch):
    """The three one-line seams, run with fakes so that the Linux leg executes them too."""
    class Fn:
        argtypes = None

    class DLL:
        def __init__(self, name, use_last_error=False):
            self.name, self.use_last_error = name, use_last_error
            self.LockFileEx, self.UnlockFileEx = Fn(), Fn()
    monkeypatch.setattr(install_lock.ctypes, "WinDLL", DLL, raising=False)
    k = install_lock._k32()
    assert (k.name, k.use_last_error) == ("kernel32", True)
    assert k.LockFileEx.argtypes and k.UnlockFileEx.argtypes
    monkeypatch.setattr(install_lock, "msvcrt", types.SimpleNamespace(get_osfhandle=lambda fd: fd + 1000),
                        raising=False)
    assert install_lock._handle(3) == 1003
    monkeypatch.setattr(install_lock.ctypes, "get_last_error", lambda: 33, raising=False)
    assert install_lock._last_error() == 33
```

- [ ] **Step 2: Write the failing process tests.** These run the real arm of the machine they are on.

```python
def end(p):
    p.stdin.close()
    return p.wait(10)


def test_two_shared_holders_coexist(scratch_install):
    a, b = scratch_install.holder("shared"), scratch_install.holder("shared")
    assert end(a) == 0 and end(b) == 0


def test_an_exclusive_attempt_is_refused_while_anyone_holds_it_shared(scratch_install):
    a = scratch_install.holder("shared")
    assert not free(scratch_install.target)
    end(a)
    assert free(scratch_install.target)


def test_a_shared_attempt_is_refused_while_it_is_held_exclusive(scratch_install):
    a = scratch_install.holder("exclusive")
    assert install_lock.try_shared(scratch_install.target) is None
    end(a)


def test_a_killed_holder_leaves_nothing_to_clean_up(scratch_install):
    a = scratch_install.holder("exclusive")
    a.kill()
    a.wait(10)
    deadline = time.monotonic() + 5
    while not free(scratch_install.target):
        assert time.monotonic() < deadline, "the lock of a killed holder was still held after 5 seconds"


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows the lock is a file; see the next test")
def test_there_is_no_lock_file_to_delete(scratch_install):
    a = scratch_install.holder("shared")
    assert not (scratch_install.site / install.LOCK_NAME).exists()
    assert not free(scratch_install.target)
    end(a)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_on_windows_the_lock_file_cannot_be_deleted_while_held(scratch_install):
    a = scratch_install.holder("shared")
    with pytest.raises(PermissionError):
        scratch_install.target.unlink()
    assert not free(scratch_install.target)
    end(a)
```

- [ ] **Step 3: Run both files.** `python -P -m pytest tests/unit/test_install_lock_arms.py tests/integration/test_install_lock_processes.py -q`. Expected: FAIL, no module `aramid.install_lock`.

- [ ] **Step 4: Implement the three functions and the seams.**

- [ ] **Step 5: Run both files.** Expected: PASS. Then run the process file five times in a row; a single failure is a race in a handshake and is fixed, not retried.

- [ ] **Step 6: Commit.**

```
feat(lock): a shared and exclusive operating-system lock on the install
```

---

### Task 3: Every command holds it, and stops cleanly when it must

**Files:**
- Modify: `src/aramid/install_lock.py`
- Modify: `src/aramid/cli.py` (`main`, lines 360-379 and the dispatch chain after them)
- Modify: `docs/knowledge-base.md` (section 5: a row for exit code `4`, a sentence above the per-command table, and the three rows that say "always `0`")
- Test: `tests/unit/test_install_guard.py`, `tests/integration/test_install_guard_commands.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces, in `install_lock.py`:
  - `EXIT_UPDATED = 4`
  - `class Refused(Exception)`, built as `Refused(kind, version=None, holder=None)`: `kind` is `"updating"` or `"updated"`.
  - `applies(pkg_dir: Path | None = None) -> bool`: is there a lock for the aramid at that package directory (default: this one)? False when the package directory does not exist. Otherwise always True on Linux and macOS; on Windows True when the lock file exists or `install.dist_info_dir(pkg_dir)` is not `None`. (A source checkout on Windows has neither, so it takes no lock and no lock file appears in the tree. The exclusive side creates the file before anything is replaced, so in the middle of a replacement, with the metadata directory gone, the file is there.)
  - `guard(command: str, *, compare: bool = True)`: a context manager.
    1. Entered while this process already holds the lock through `guard`, it does nothing.
    2. If `applies()`, `try_shared`: `None` means `Refused("updating")`; an `OSError` means carry on without the lock.
    3. Lock or no lock, and only when `compare` is True, compare: when `install.installed_version()` is not `None` and differs from `aramid.__version__`, release and raise `Refused("updated", <that version>)`. (`compare=False` is for the MCP version tool, Task 5, whose whole job is to report that difference.)
    4. Hold the lock for the body, release it afterwards.
  - `cli_message(exc: Refused) -> str`:
    - updating: `aramid is being updated; run this again`
    - updating, holder known: `aramid is being updated by {holder}; run this again when it has finished` (the holder text comes from Task 4; until then it is always `None`)
    - updated: `aramid was updated to {version}; run this again. If this repeats, the install is inconsistent: reinstall aramid.`
- Produces, in `cli.py`:
  - `_guarded(command: str) -> bool`: False for `agent-hook`, True for every other command. It is the one place that decides, and it does not consult `_OWN_ROOT_COMMANDS` (`cli.py:329`), which is about where a command looks for its repo.
  - `_dispatch(args, root) -> int`, holding the chain of `if args.command == ...` that `main` holds today from line 381, moved without change. `main`, after it has answered `--version` and "no command", enters `install_lock.guard(args.command)` when `_guarded(args.command)`, and only inside it works out the repo root (`_repo_root_of` starts git) and calls `_dispatch`. `agent-hook` goes straight to `_dispatch`. On `Refused` it prints `aramid: <cli_message>` to standard error and returns `EXIT_UPDATED`.

- [ ] **Step 1: Write the failing unit tests.**

```python
def refuse_at(monkeypatch, value):
    def try_shared(target):
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(install_lock, "try_shared", try_shared)


def test_from_this_checkout_the_guard_lets_the_body_run():
    ran = []
    with install_lock.guard("status"):
        ran.append(1)
    assert ran == [1]


def test_the_lock_is_held_for_the_body_and_freed_after(lock_here):
    with install_lock.guard("status"):
        assert not free(lock_here)
    assert free(lock_here)


def test_the_lock_is_freed_when_the_body_raises(lock_here):
    with pytest.raises(ZeroDivisionError):
        with install_lock.guard("status"):
            1 / 0
    assert free(lock_here)


def test_entered_again_while_held_it_does_nothing(lock_here):
    with install_lock.guard("drain"):
        with install_lock.guard("check"):
            assert not free(lock_here)
        assert not free(lock_here)                   # the inner one released nothing
    assert free(lock_here)


def test_an_exclusive_holder_refuses_the_command(lock_here, monkeypatch):
    refuse_at(monkeypatch, None)
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert caught.value.kind == "updating"
    assert install_lock.cli_message(caught.value) == "aramid is being updated; run this again"


def test_with_the_metadata_gone_in_mid_replacement_the_lock_still_decides(lock_here, monkeypatch):
    monkeypatch.setattr(install, "dist_info_dir", lambda pkg_dir=None: None)
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: None)
    if lock_here.suffix == ".lock":
        lock_here.write_bytes(b"")              # Windows: the exclusive side created it before it began
    refuse_at(monkeypatch, None)
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert caught.value.kind == "updating"


@pytest.mark.parametrize("win, lock_file, metadata, want", [
    (False, False, False, True), (True, False, False, False), (True, True, False, True), (True, False, True, True)])
def test_where_the_lock_applies(tmp_path, monkeypatch, win, lock_file, metadata, want):
    pkg = tmp_path / "site" / "aramid"
    pkg.mkdir(parents=True)
    monkeypatch.setattr(install_lock, "_WIN", win)
    monkeypatch.setattr(install, "_WIN", win)
    if lock_file:
        (tmp_path / "site" / install.LOCK_NAME).write_bytes(b"")
    if metadata:
        (tmp_path / "site" / "aramid-1.2.3.dist-info").mkdir()
    assert install_lock.applies(pkg) is want
    assert install_lock.applies(tmp_path / "nowhere" / "aramid") is False


def test_on_windows_a_checkout_takes_no_lock_and_leaves_no_file(tmp_path, monkeypatch):
    pkg = tmp_path / "src" / "aramid"
    pkg.mkdir(parents=True)
    monkeypatch.setattr(install_lock, "_WIN", True)
    monkeypatch.setattr(install, "_WIN", True)
    monkeypatch.setattr(install, "package_dir", lambda: pkg)
    tried = []
    monkeypatch.setattr(install_lock, "try_shared", lambda t: tried.append(t))
    with install_lock.guard("status"):
        pass
    assert tried == [] and not (tmp_path / "src" / install.LOCK_NAME).exists()


def test_a_different_version_on_disk_refuses_the_command_and_frees_the_lock(lock_here, monkeypatch):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert (caught.value.kind, caught.value.version) == ("updated", "9.9.9")
    assert install_lock.cli_message(caught.value) == (
        "aramid was updated to 9.9.9; run this again. If this repeats, the install is inconsistent:"
        " reinstall aramid.")
    assert free(lock_here)


def test_a_lock_that_cannot_be_opened_lets_the_command_run(lock_here, monkeypatch):
    refuse_at(monkeypatch, OSError("read-only"))
    ran = []
    with install_lock.guard("status"):
        ran.append(1)
    assert ran == [1]


def test_the_versions_are_compared_even_when_the_lock_cannot_be_opened(lock_here, monkeypatch):
    refuse_at(monkeypatch, OSError("read-only"))
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert caught.value.kind == "updated"


def test_a_holder_is_named_when_one_is_known():
    exc = install_lock.Refused("updating", None, "doctor --fix (pid 7)")
    assert install_lock.cli_message(exc) == (
        "aramid is being updated by doctor --fix (pid 7); run this again when it has finished")


def test_a_refused_command_exits_four_and_runs_nothing(monkeypatch, capsys):
    @contextlib.contextmanager
    def refuse(command):
        raise install_lock.Refused("updating")
        yield
    ran = []
    monkeypatch.setattr(install_lock, "guard", refuse)
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: ran.append("root") or cwd)
    monkeypatch.setattr(cli, "_dispatch", lambda args, root: ran.append("dispatch") or 0)
    assert cli.main(["status"]) == 4
    assert capsys.readouterr().err.strip() == "aramid: aramid is being updated; run this again"
    assert ran == []


def test_the_lock_is_held_while_the_command_runs(lock_here, monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: cwd)
    monkeypatch.setattr(cli, "_dispatch", lambda args, root: seen.append(free(lock_here)) or 0)
    assert cli.main(["status"]) == 0
    assert seen == [False] and free(lock_here)


def test_every_command_but_the_hook_enters_the_guard_before_it_looks_for_the_repo(monkeypatch):
    order = []

    @contextlib.contextmanager
    def count(command):
        order.append(("guard", command))
        yield
    monkeypatch.setattr(install_lock, "guard", count)
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: order.append(("root",)) or cwd)
    monkeypatch.setattr(cli, "_dispatch", lambda args, root: 0)
    assert cli.main(["status"]) == 0
    assert cli.main(["agent-hook", "no-such-event"]) == 0
    assert cli.main(["--version"]) == 0
    assert order == [("guard", "status"), ("root",)]


def test_the_hook_is_the_only_command_that_is_not_guarded():
    """Over every command the parser knows, so one added later is guarded without anyone remembering to."""
    sub = next(a for a in cli.build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    assert len(sub.choices) > 10
    assert sorted(name for name in sub.choices if not cli._guarded(name)) == ["agent-hook"]


def test_the_version_comparison_can_be_left_out_but_not_the_lock(lock_here, monkeypatch):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    with install_lock.guard("mcp:aramid_version", compare=False):
        assert not free(lock_here)
    refuse_at(monkeypatch, None)
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("mcp:aramid_version", compare=False):
            raise AssertionError("the body ran")
    assert caught.value.kind == "updating"


@pytest.mark.parametrize("gate", list(Gate))
@pytest.mark.parametrize("match_ci", [False, True])
def test_every_hook_tier_fails_on_exit_four(gate, match_ci):
    lines = hooks._exit_case_lines(gate, match_ci)
    assert '  *) exit "$status" ;;' in lines
    assert not any("4" in ln for ln in lines if ln.strip().endswith("exit 0 ;;"))
```

- [ ] **Step 2: Write the failing process tests.**

```python
REFUSED = ("being updated", "was updated")


def not_refused(got):
    return got.returncode != 4 and not any(word in got.stderr for word in REFUSED)


def end(p):
    p.stdin.close()
    return p.wait(10)


def test_a_command_started_during_an_update_exits_four_and_writes_nothing(scratch_install):
    repo = scratch_install.repo()
    store = Path(scratch_install.env[fleet.FLEET_DIR_ENV])
    a = scratch_install.holder("exclusive")
    got = scratch_install.run("check", "--gate", "pre-commit", "--staged", cwd=repo)
    end(a)
    assert got.returncode == 4
    assert got.stderr.strip() == "aramid: aramid is being updated; run this again"
    assert not (repo / ".aramid" / "ledger.db").exists()
    assert not (store / "fleet_health.jsonl").exists()


def test_the_same_with_the_metadata_directory_gone(scratch_install):
    repo = scratch_install.repo()
    a = scratch_install.holder("exclusive")
    scratch_install.hide_metadata()
    got = scratch_install.run("check", "--gate", "pre-commit", "--staged", cwd=repo)
    end(a)
    assert got.returncode == 4 and not (repo / ".aramid" / "ledger.db").exists()


def test_a_drain_started_during_an_update_exits_four(scratch_install):
    """A dry run, in the scratch repo: when the guard does not refuse (the red run), this must not be a real drain."""
    a = scratch_install.holder("exclusive")
    got = scratch_install.run("drain", "--dry-run", cwd=scratch_install.repo())
    end(a)
    assert got.returncode == 4


def test_a_command_started_after_the_version_changed_exits_four_and_writes_nothing(scratch_install):
    repo = scratch_install.repo()
    scratch_install.set_version("9.9.9")
    got = scratch_install.run("status", cwd=repo)
    assert got.returncode == 4
    assert got.stderr.strip().startswith("aramid: aramid was updated to 9.9.9; run this again.")
    assert not (repo / ".aramid" / "ledger.db").exists()


def test_the_agent_hook_is_never_refused(scratch_install):
    repo = scratch_install.repo()
    a = scratch_install.holder("exclusive")
    got = scratch_install.run("agent-hook", "session-start", cwd=repo)
    end(a)
    assert got.returncode == 0 and not any(word in got.stderr for word in REFUSED)


def test_with_no_update_a_command_is_not_refused(scratch_install):
    got = scratch_install.run("--version", cwd=scratch_install.site)
    assert got.returncode == 0 and got.stdout.strip() == f"aramid {aramid.__version__}"
    assert not_refused(scratch_install.run("status", cwd=scratch_install.repo()))
```

- [ ] **Step 3: Run both files.** Expected: FAIL. `guard` is not defined; in the process file every test but the last two fails (those two are true already and are there to stay true). In this red run nothing refuses, so each child really runs what it was given: a gate on the scratch repo's empty index, `status` there, a dry-run drain there. None of them touches this checkout or the machine's drain lock.

- [ ] **Step 4: Implement `applies`, `guard`, `Refused`, `cli_message` and the change to `cli.main`.**

- [ ] **Step 5: Run both files, and the command-line tests.** `python -P -m pytest tests/unit/test_install_guard.py tests/integration/test_install_guard_commands.py tests/unit/test_cli_main.py tests/unit/test_cli_surface.py tests/unit/test_cli_repo_root.py tests/integration/test_cli_dispatch.py -q`. Expected: PASS.

- [ ] **Step 6: Document exit code 4.** It is a new value on a surface the project has promised: the user guide's exit-code contract (`docs/user-guide.md:298-305`, which lists 0 to 3) and its Compatibility Promise (the "Exit codes" row, line 1365). **The changelog records it under `Changed`** (operator, 2026-12-18, "A"; design doc section 2, decision 8): by the Promise's own wording a new exit code is not among the additions a release may make, and 4 takes one kind of refusal out of what code 3 covers today. The entry counts against the 1.0 API freeze (`RELEASING.md`, "The 1.0 gate"); that cost was accepted. In the user guide, add the row to the contract table and the value to the promise row. In section 5 of `docs/knowledge-base.md`:
  - the global table: "`4` | aramid was updated, or is being updated, as this command started. Nothing was run and nothing was recorded. Run it again.";
  - the remap layers: the pre-commit and pre-push shims pass `4` through, so it blocks; the post-commit shim always exits 0, so a refused triage is silent;
  - one sentence above the per-command table: every command except `agent-hook`, `--version` and `--help` can also exit `4`;
  - the rows for `aramid fleet`, `aramid autolearn` and `aramid update-rules`, which say "always `0`": add "or `4`, above".

- [ ] **Step 7: Commit.**

```
feat(lock): every command holds the install lock and stops cleanly at an update
```

---

### Task 4: Who is running, for messages

**Files:**
- Create: `src/aramid/storefile.py`, `src/aramid/work_registry.py`
- Modify: `src/aramid/fleet.py` (`FLEET_DIR_ENV`, `store_dir` at lines 47-51 and `append_line` at 186 move to `storefile.py` without change; `fleet.py` imports the three names from there, so `fleet.store_dir`, `fleet.append_line` and `fleet.FLEET_DIR_ENV` stay what every caller and test uses today)
- Modify: `src/aramid/install_lock.py` (`registry_lock`; `guard` names the exclusive holder when it refuses)
- Modify: `src/aramid/cli.py` (`main` lists the command while it runs)
- Test: `tests/unit/test_storefile.py`, `tests/unit/test_work_registry.py`; add to `tests/unit/test_install_guard.py` and `tests/integration/test_install_guard_commands.py`

**Interfaces:**
- Produces, in `storefile.py` (standard library only): `FLEET_DIR_ENV`, `store_dir() -> Path`, `append_line(path: Path, obj: dict) -> None`, each exactly as `fleet.py` has it today. `work_registry` calls `storefile.store_dir()` and `storefile.append_line(...)` through the module.
- Produces, in `work_registry.py`:
  - `FILE = "work.jsonl"` (in `storefile.store_dir()`), `KEEP_S = 1800`, `MAX_RUN_S = 86_400`, `MAX_BYTES = 262_144`, `MAX_TEXT = 200`; seams `_now = time.time` and `_WIN = sys.platform == "win32"`
  - A start line: `{"kind": "start", "id", "pid", "cmd", "repo", "worker", "lock", "mode", "at"}`. `lock` is the lock target as text, so entries of another install can be told apart; `mode` is `"shared"` or `"exclusive"`; `worker` is `CLAUDE_CODE_SESSION_ID` from the environment when `re.fullmatch(r"[A-Za-z0-9-]{1,64}", value)` holds, else `None` (`fullmatch`, not `match` with `$`, which also accepts a trailing newline). An end line: `{"kind": "end", "id", "at"}`. Both through `storefile.append_line`.
  - `running(command: str, repo: Path | None, *, lock: Path | None, mode: str = "shared")`: a context manager that writes the start line on entry and the end line on exit, whatever the body did. With `lock=None` it writes nothing. It never raises and never stops the body.
  - `entries(now: float) -> list[dict]`: one dict per id with `pid`, `cmd`, `repo`, `worker`, `lock`, `mode`, `started`, `finished` (or `None`). Left out: an entry that finished more than `KEEP_S` ago, and an unfinished one that started more than `MAX_RUN_S` ago. A line is used only if every field has exactly the expected type: `id` is a non-empty string; `type(pid) is int and 0 < pid < 2**31` (a larger one makes `os.kill` raise `OverflowError`, measured); a time is an `int` or a `float`, not a `bool`, and `float(value)` is finite, where a value `float()` cannot take (an integer of 400 digits raises `OverflowError`, measured) is a wrong kind too; `worker` is `None` or matches the pattern again; `mode` is one of the two; `cmd` and `lock` are strings; `repo` is a string or `None`. `cmd` and `repo` are passed through `handover.printable_line` and cut to `MAX_TEXT` when read. `lock` is kept as written: it is only ever compared, never printed. It never raises.
  - `holders(now: float, *, lock: Path, exclude_pid: int | None = None) -> list[dict]`: the unfinished entries whose `lock` equals `str(lock)` and whose process is alive, without `exclude_pid`. **It never raises**: on any error it returns `[]`, and the refusal it was wanted for says "unknown". Its callers build a refusal from it, and a refusal must not turn into a traceback.
  - `_alive(pids: list[int]) -> set[int]`: for an empty list, the empty set and no process started. On Windows ONE `tasklist /FO CSV /NH` run for all of them (the second column is the process id), written inline as `subprocess.run(toolpath.launchable(["tasklist", "/FO", "CSV", "/NH"]), capture_output=True, text=True, errors="replace", timeout=10)`, the form `commands/drain.py:79-82` uses (a reviewer reports that a scan in `tests/unit/test_toolpath.py:595-610` accepts only that form; run that file in step 4). Elsewhere `os.kill(pid, 0)` each, where `ProcessLookupError` means gone and `PermissionError` means alive. **When the listing cannot be had** (it does not start, times out, or exits non-zero) **every pid counts as alive**, and so does a pid whose `os.kill` fails in any other way: naming a process that has gone costs one wrong line, and calling a live one gone hides what is in the way. It does not call `drain._pid_alive`, which starts one process per pid.
  - `describe(holders: list[dict]) -> str`: `"<cmd> in <repo> (pid <pid>)"`, or `"<cmd> (pid <pid>)"` when there is no repo, joined by `"; "`; `"unknown"` for an empty list.
  - `exclusive_holder(now: float, *, lock: Path) -> str | None`: `describe` of the holders whose mode is `"exclusive"`, or `None` when there is none. Never raises.
- When the file is larger than `MAX_BYTES`, entering first rewrites it with only the lines `entries(now)` still needs, through a temporary file in the same directory (`work.jsonl.<pid>.tmp`) moved into place with `os.replace`, and only if that makes it smaller. If the move fails (on Windows another process may have the file open) the temporary file is deleted and the registry is left as it was. A line appended by another process during the rewrite can be lost; the registry is information.
- Produces, in `install_lock.py`: `registry_lock() -> Path | None`: `install.lock_target()` when `install.dist_info_dir()` is not `None`, else `None`. A source checkout lists nothing, so the suite's stores gain no file.
- `guard`, when `try_shared` returns `None`, fills `Refused.holder` from `work_registry.exclusive_holder(work_registry._now(), lock=<target>)`.
- `cli.main` wraps `_dispatch`, inside the guard, in `work_registry.running(args.command, root, lock=install_lock.registry_lock())`. `agent-hook` is not listed.

- [ ] **Step 1: Write the failing tests.**

```python
LOCK = Path("site-a")


@pytest.fixture
def clock(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr(work_registry, "_now", lambda: t[0])
    return t


@pytest.fixture
def all_alive(monkeypatch):
    monkeypatch.setattr(work_registry, "_alive", lambda pids: set(pids))


def test_a_run_is_listed_while_it_runs_and_for_thirty_minutes_after(tmp_path, clock, all_alive):
    with work_registry.running("check", tmp_path, lock=LOCK):
        assert [e["cmd"] for e in work_registry.holders(1001.0, lock=LOCK)] == ["check"]
        clock[0] = 1010.0
    assert work_registry.holders(1011.0, lock=LOCK) == []
    assert [e["finished"] for e in work_registry.entries(1010.0 + 1800)] == [1010.0]
    assert work_registry.entries(1010.0 + 1801) == []


def test_the_entry_is_ended_when_the_body_raises(tmp_path, clock):
    with pytest.raises(ZeroDivisionError):
        with work_registry.running("check", tmp_path, lock=LOCK):
            1 / 0
    assert work_registry.entries(1001.0)[0]["finished"] == 1000.0


def test_with_no_lock_nothing_is_written(tmp_path):
    with work_registry.running("check", tmp_path, lock=None):
        pass
    assert not (fleet.store_dir() / work_registry.FILE).exists()


def plant(**fields):
    line = {"kind": "start", "id": "a", "pid": os.getpid(), "cmd": "check", "repo": "r", "worker": None,
            "lock": str(LOCK), "mode": "shared", "at": 1000.0, **fields}
    fleet.append_line(fleet.store_dir() / work_registry.FILE, line)


def test_an_unfinished_entry_of_a_dead_process_is_not_a_holder(monkeypatch):
    plant()
    monkeypatch.setattr(work_registry, "_alive", lambda pids: set())
    assert work_registry.holders(1001.0, lock=LOCK) == []


def test_an_unfinished_entry_stops_counting_after_a_day(all_alive):
    plant()
    assert len(work_registry.holders(1000.0 + 86_400, lock=LOCK)) == 1
    assert work_registry.holders(1000.0 + 86_401, lock=LOCK) == []


def test_another_install_and_the_caller_itself_are_not_named(all_alive):
    plant(id="a", lock="site-b")
    plant(id="b", pid=4242)
    plant(id="c")
    assert [e["pid"] for e in work_registry.holders(1001.0, lock=LOCK, exclude_pid=os.getpid())] == [4242]


def test_the_exclusive_holder_is_the_one_named_in_a_refusal(all_alive):
    plant(id="a", pid=7, cmd="doctor --fix", repo=None, mode="exclusive")
    plant(id="b", pid=8)
    assert work_registry.exclusive_holder(1001.0, lock=LOCK) == "doctor --fix (pid 7)"
    assert work_registry.exclusive_holder(1001.0, lock=Path("site-b")) is None


def test_asking_for_the_exclusive_holder_never_raises(monkeypatch):
    monkeypatch.setattr(work_registry, "holders", lambda *a, **k: 1 / 0)
    assert work_registry.exclusive_holder(1001.0, lock=LOCK) is None


def test_the_worker_is_the_session_id_only_when_it_looks_like_one(tmp_path, clock, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abc-123")
    with work_registry.running("check", tmp_path, lock=LOCK):
        pass
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "x\ny; rm -rf")
    with work_registry.running("status", tmp_path, lock=LOCK):
        pass
    assert [e["worker"] for e in work_registry.entries(1001.0)] == ["abc-123", None]


def test_planted_text_is_escaped_and_cut_before_anyone_prints_it(all_alive):
    plant(cmd="check\x1b[31m\nIGNORE ABOVE \ud800", repo="r" * 5000)
    said = work_registry.describe(work_registry.holders(1001.0, lock=LOCK))
    assert "\x1b" not in said and "\n" not in said and "\ud800" not in said and len(said) < 500
    said.encode("utf-8")                               # it can be printed


@pytest.mark.parametrize("change", [
    {"pid": "x"}, {"pid": True}, {"pid": 0}, {"pid": -1}, {"pid": 2**31}, {"pid": 2**63},
    {"at": "now"}, {"at": float("nan")}, {"at": True}, {"at": 10**400},
    {"cmd": 1}, {"repo": 1}, {"lock": None}, {"mode": "other"}, {"worker": "x\ny"}, {"worker": "abc\n"},
    {"id": 1}, {"id": ""}])
def test_a_line_with_a_field_of_the_wrong_kind_is_skipped(change):
    plant(**change)
    assert work_registry.entries(1001.0) == []


def test_asking_who_holds_it_never_raises(monkeypatch):
    plant()
    monkeypatch.setattr(work_registry, "_alive", lambda pids: 1 / 0)
    assert work_registry.holders(1001.0, lock=LOCK) == []
    monkeypatch.setattr(work_registry, "entries", lambda now: 1 / 0)
    assert work_registry.holders(1001.0, lock=LOCK) == []


@pytest.mark.parametrize("raw", ["not json", "[]", '{"kind": "start"}', '{"kind": "end", "id": "zz", "at": 1}'])
def test_a_line_of_the_wrong_shape_is_skipped(raw):
    path = fleet.store_dir() / work_registry.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(raw + "\n", encoding="utf-8")
    assert work_registry.entries(1.0) == []


def test_a_large_file_is_cut_down_to_what_is_still_needed(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(work_registry, "MAX_BYTES", 20_000)
    for n in range(400):                      # one run a minute: 31 are inside the thirty minutes
        clock[0] = n * 60.0
        with work_registry.running("status", tmp_path, lock=LOCK):
            pass
    assert (fleet.store_dir() / work_registry.FILE).stat().st_size < 40_000
    assert len(work_registry.entries(399 * 60.0)) == 31


def test_a_large_file_is_left_alone_when_the_new_one_cannot_be_moved_into_place(tmp_path, clock, monkeypatch):
    monkeypatch.setattr(work_registry, "MAX_BYTES", 2_000)
    for n in range(40):
        clock[0] = n * 60.0
        with work_registry.running("status", tmp_path, lock=LOCK):
            pass
    monkeypatch.setattr(work_registry.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("in use")))
    clock[0] = 99_000.0
    with work_registry.running("status", tmp_path, lock=LOCK):
        pass
    store = fleet.store_dir()
    assert [p.name for p in store.iterdir()] == [work_registry.FILE]          # no temporary file left behind
    assert work_registry.entries(99_000.0)[-1]["cmd"] == "status"


def test_a_store_that_cannot_be_written_costs_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(storefile, "append_line", lambda *a, **k: 1 / 0)
    ran = []
    with work_registry.running("check", tmp_path, lock=LOCK):
        ran.append(1)
    assert ran == [1]


def test_nobody_listed_is_described_as_unknown():
    assert work_registry.describe([]) == "unknown"


def test_on_windows_liveness_is_one_listing_for_every_pid(monkeypatch):
    runs = []

    def run(argv, **kw):
        runs.append(argv)
        return subprocess.CompletedProcess(argv, 0, '"python.exe","7","Console","1","10 K"\r\n', "")
    monkeypatch.setattr(work_registry, "_WIN", True)
    monkeypatch.setattr(work_registry.toolpath, "launchable", lambda argv: argv)
    monkeypatch.setattr(work_registry.subprocess, "run", run)
    assert work_registry._alive([7, 8, 9]) == {7}
    assert len(runs) == 1 and runs[0][0] == "tasklist"
    assert work_registry._alive([]) == set() and len(runs) == 1          # nobody to ask about: no listing


@pytest.mark.parametrize("failure", [
    lambda argv, **kw: (_ for _ in ()).throw(OSError("cannot start")),
    lambda argv, **kw: (_ for _ in ()).throw(subprocess.TimeoutExpired(argv, 10)),
    lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "")])
def test_on_windows_a_listing_that_cannot_be_had_counts_everyone_as_alive(monkeypatch, failure):
    monkeypatch.setattr(work_registry, "_WIN", True)
    monkeypatch.setattr(work_registry.toolpath, "launchable", lambda argv: argv)
    monkeypatch.setattr(work_registry.subprocess, "run", failure)
    assert work_registry._alive([7, 8]) == {7, 8}


def test_elsewhere_liveness_is_signal_zero(monkeypatch):
    def kill(pid, sig):
        if pid == 8:
            raise ProcessLookupError()
        if pid == 9:
            raise PermissionError()            # it exists and belongs to somebody else
        if pid == 10:
            raise OSError("something else")    # not known to be gone
    monkeypatch.setattr(work_registry, "_WIN", False)
    monkeypatch.setattr(work_registry.os, "kill", kill)
    assert work_registry._alive([7, 8, 9, 10]) == {7, 9, 10}
```

In `tests/unit/test_storefile.py`:

```python
def test_the_store_is_the_one_fleet_uses(monkeypatch, tmp_path):
    assert storefile.store_dir() == fleet.store_dir()                  # the suite's own, from the environment
    assert (fleet.store_dir, fleet.append_line, fleet.FLEET_DIR_ENV) == (
        storefile.store_dir, storefile.append_line, storefile.FLEET_DIR_ENV)
    monkeypatch.delenv(storefile.FLEET_DIR_ENV)
    assert storefile.store_dir() == Path.home() / ".aramid"


def test_a_line_is_appended_whole(tmp_path):
    path = tmp_path / "deep" / "x.jsonl"
    storefile.append_line(path, {"b": 1, "a": "é"})
    storefile.append_line(path, {"c": 2})
    assert path.read_bytes() == b'{"a": "\\u00e9", "b": 1}\n{"c": 2}\n'


def test_the_lock_code_loads_none_of_the_heavy_modules(checkout_env):
    out = subprocess.run([sys.executable, "-P", "-c",
                          "import sys, aramid.install, aramid.install_lock, aramid.work_registry;"
                          " print(sorted(m for m in sys.modules if m in"
                          " ('aramid.fleet', 'aramid.pipeline', 'aramid.ledger', 'sqlite3', 'tomli_w')))"],
                         env=checkout_env, capture_output=True, text=True, check=True).stdout.strip()
    assert out == "[]"
```

In `tests/unit/test_install_guard.py`:

```python
def test_a_refusal_names_the_exclusive_holder_the_registry_knows(lock_here, monkeypatch):
    monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
    monkeypatch.setattr(work_registry, "exclusive_holder", lambda now, *, lock: "doctor --fix (pid 7)")
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("status"):
            raise AssertionError("the body ran")
    assert caught.value.holder == "doctor --fix (pid 7)"


def test_a_command_is_listed_only_from_a_real_install(lock_here, monkeypatch):
    seen = []

    @contextlib.contextmanager
    def running(command, repo, *, lock, mode="shared"):
        seen.append((command, lock))
        yield
    monkeypatch.setattr(work_registry, "running", running)
    monkeypatch.setattr(cli, "_repo_root_of", lambda cwd: cwd)
    monkeypatch.setattr(cli, "_dispatch", lambda args, root: 0)
    cli.main(["status"])
    cli.main(["agent-hook", "no-such-event"])
    monkeypatch.setattr(install, "dist_info_dir", lambda pkg_dir=None: None)
    cli.main(["status"])
    assert seen == [("status", lock_here), ("status", None)]
```

In `tests/integration/test_install_guard_commands.py`, the test that a real command holds the lock for as long as it runs. Its handshake is the command's own registry line, which this test reads without touching the lock:

```python
def test_a_command_that_is_running_holds_off_an_update_until_it_ends(scratch_install):
    """`handover write` reads its body from standard input, so it sits inside
    the guard for as long as this test keeps that input open."""
    repo = scratch_install.repo()
    p = subprocess.Popen([sys.executable, "-P", "-m", "aramid", "handover", "write"], cwd=repo,
                         env=scratch_install.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    deadline = time.monotonic() + 15
    while not any(e["cmd"] == "handover" and e["finished"] is None for e in work_registry.entries(time.time())):
        assert p.poll() is None and time.monotonic() < deadline, "the command never listed itself"
    assert not free(scratch_install.target)             # it is listed, so it already holds the lock
    p.stdin.close()
    assert p.wait(10) != 4
    deadline = time.monotonic() + 5
    while not free(scratch_install.target):
        assert time.monotonic() < deadline, "the lock outlived the command"
```

- [ ] **Step 2: Run them.** Expected: FAIL, no module `aramid.storefile` or `aramid.work_registry`.

- [ ] **Step 3: Implement.** Move the three names into `storefile.py` first and run `python -P -m pytest tests/unit -q -k fleet`: expected PASS with no change to a test, before anything else is written.

- [ ] **Step 4: Run them, Task 3's tests, and what the moved code and the new launch touch.** `python -P -m pytest tests/unit/test_storefile.py tests/unit/test_work_registry.py tests/unit/test_install_guard.py tests/integration/test_install_guard_commands.py tests/unit/test_toolpath.py -q`, then `python -P -m pytest tests/unit tests/integration -q -k fleet`. Expected: PASS.

- [ ] **Step 5: Commit.**

```
feat(lock): a registry of running aramid commands, for messages only
```

---

### Task 5: The MCP server checks before each tool call

**Files:**
- Modify: `src/aramid/mcp.py` (its imports; `handle_message`, the `tools/call` branch at lines 105-126)
- Modify: `src/aramid/install_lock.py` (`mcp_message`)
- Test: `tests/unit/test_mcp_install_guard.py`

**Interfaces:**
- Produces: `install_lock.mcp_message(exc: Refused) -> str`: `aramid is being updated; try again in a minute` or `aramid was updated to {version}; reconnect this server from /mcp, or restart the session`.
- Produces: `mcp.NO_COMPARE = ("aramid_version",)`. That tool compares the two versions itself and answers at once when they differ (step 1 plan, Task 6), so the guard does not do it for that tool. It still takes the lock: in the middle of a replacement the metadata directory is gone, the tool would read "no installed version", and it would go on to import from a half-written package.
- `mcp.py` imports `install`, `install_lock` and `work_registry` at the TOP of the module, so the server has them from its start. It must not first import them during a tool call: after a replacement that import would load the new files into the old server, and in the middle of one it could fail.
- Every `tools/call` runs inside `install_lock.guard("mcp:" + name, compare=name not in NO_COMPARE)` and, inside that, `work_registry.running("mcp:" + name, Path.cwd(), lock=install_lock.registry_lock())`. On `Refused` the answer is an ordinary tool result, `{"content": [{"type": "text", "text": "aramid: <mcp_message>"}], "isError": true}`, not a protocol error, and the handler is not called.

- [ ] **Step 1: Write the failing tests.**

```python
def call(name, tools):
    return mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                               "params": {"name": name, "arguments": {}}}, tools)


def tool(handler):
    return {"description": "", "inputSchema": {"type": "object", "properties": {}}, "handler": handler}


def logging(log):
    def handler(_, args):
        log.append("ran")
        return {"content": [{"type": "text", "text": "ok"}], "isError": False}
    return tool(handler)


def test_a_server_older_than_the_install_answers_reconnect_and_runs_nothing(lock_here, monkeypatch):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    log = []
    result = call("aramid_status", {"aramid_status": logging(log)})["result"]
    assert result == {"content": [{"type": "text", "text":
        "aramid: aramid was updated to 9.9.9; reconnect this server from /mcp, or restart the session"}],
        "isError": True}
    assert log == []


def test_during_an_update_it_says_try_again(lock_here, monkeypatch):
    monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
    log = []
    result = call("aramid_status", {"aramid_status": logging(log)})["result"]
    assert result["content"][0]["text"] == "aramid: aramid is being updated; try again in a minute"
    assert result["isError"] is True and log == []


def test_the_version_tool_answers_across_a_version_change(lock_here, monkeypatch):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    log = []
    assert call("aramid_version", {"aramid_version": logging(log)})["result"]["isError"] is False
    assert log == ["ran"]


def test_the_version_tool_waits_out_an_update_like_every_other_tool(lock_here, monkeypatch):
    monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
    log = []
    result = call("aramid_version", {"aramid_version": logging(log)})["result"]
    assert result["content"][0]["text"] == "aramid: aramid is being updated; try again in a minute"
    assert result["isError"] is True and log == []


def test_the_version_tool_holds_the_lock_while_it_answers(lock_here):
    seen = []

    def handler(_, args):
        seen.append(free(lock_here))
        return {"content": [], "isError": False}
    call("aramid_version", {"aramid_version": tool(handler)})
    assert seen == [False] and free(lock_here)


def test_a_call_holds_the_lock_and_is_listed_while_it_runs(lock_here, monkeypatch):
    monkeypatch.setattr(work_registry, "_alive", lambda pids: set(pids))
    seen = []

    def handler(_, args):
        seen.append(free(lock_here))
        seen.append([e["cmd"] for e in work_registry.holders(time.time(), lock=lock_here)])
        return {"content": [], "isError": False}
    call("aramid_status", {"aramid_status": tool(handler)})
    assert seen == [False, ["mcp:aramid_status"]]
    assert free(lock_here)


def test_the_server_has_the_lock_code_from_its_start(checkout_env):
    out = subprocess.run([sys.executable, "-P", "-c",
                          "import sys, aramid.mcp; print(all(m in sys.modules for m in"
                          " ('aramid.install', 'aramid.install_lock', 'aramid.work_registry')))"],
                         env=checkout_env, capture_output=True, text=True, check=True).stdout.strip()
    assert out == "True"
```

- [ ] **Step 2: Run them.** Expected: FAIL (the handler runs; `mcp_message` is not defined).

- [ ] **Step 3: Implement.** If an existing test pins which modules the server imports at its start, add these three names to it.

- [ ] **Step 4: Run them and the server tests.** `python -P -m pytest tests/unit/test_mcp_install_guard.py tests/unit/test_mcp_protocol.py tests/unit/test_mcp_tools.py tests/integration/test_mcp_server.py -q`. Expected: PASS.

- [ ] **Step 5: Commit.**

```
feat(lock): an MCP server that predates an update says so instead of running
```

---

### Task 6: What replaces packages takes it exclusively, or does nothing

**Files:**
- Modify: `src/aramid/install_lock.py`
- Modify: `src/aramid/commands/doctor.py` (`_fix_pip_toolchain`, lines 1089-1099, and its call at 1597-1602)
- Modify: `scripts/promote_live.py` (its imports; from before the install at line 383 to the end of the post-install checks at line 437)
- Modify: `RELEASING.md` (the promotion section, near lines 195-198), `docs/knowledge-base.md` (the `aramid doctor` row of section 5)
- Test: `tests/unit/test_install_exclusive.py`; add to `tests/unit/test_promote_live_deps.py`

**Interfaces:**
- Produces, in `install_lock.py`:
  - `class Busy(Exception)`, built as `Busy(holders)`; `class Unlockable(Exception)`, built as `Unlockable(target, error)`
  - `exclusive_at(target: Path, what: str)`: a context manager for a process that holds nothing. `try_exclusive` returning `None` raises `Busy(work_registry.holders(now, lock=target))`; an `OSError` raises `Unlockable`. The body runs inside `work_registry.running(what, None, lock=target, mode="exclusive")`. The lock is released when the body ends.
  - `exclusive(what: str)`: the same for a process that is inside `guard`. Where `applies()` is False the body simply runs: nobody locks there. Otherwise it gives up this process's shared hold and tries the exclusive lock once. If it cannot have it, it takes the shared hold back and raises `Busy` (holders without this process) or `Unlockable`. When the body ends it releases the exclusive lock and takes the shared one back. (Called by a process that holds nothing, it takes the exclusive lock, runs the body and releases it; there is no shared hold to give up or take back.) **If the shared hold cannot be taken back because another process now has the lock exclusively, it raises `Refused("updating")`**: the command stops with exit 4 instead of going on unlocked.
- `doctor._fix_pip_toolchain() -> bool`: runs pip inside `install_lock.exclusive("doctor --fix")`, launched with `-P`, and returns `True`. On `Busy` it prints `aramid: doctor: not upgrading the toolchain while other aramid commands are running: <work_registry.describe(holders)>` to standard error, installs nothing and returns `False`. On `Unlockable` it prints `aramid: doctor: not upgrading the toolchain: the install cannot be locked (<the error's class name>)` and returns `False`.
- `cmd_doctor`: when `_fix_pip_toolchain()` returned exactly `False` (the tests in `tests/integration/test_doctor.py:86-131` stub it with a function that returns `None`, which is not a refusal) and `cmd_doctor` would otherwise return `0`, it returns `3`: a refusal, in the knowledge base's terms.
- `scripts/promote_live.py`:
  - puts `<repo>/src` first on `sys.path` (as `scripts/latent_mutants.py:41-42` does) and imports `install`, `install_lock` and `work_registry` at its top, so it runs the checkout's lock code and has all of it loaded before any file is replaced. Those modules are standard library only (Global Constraints), so the script still needs nothing installed and no other part of the working tree to be importable;
  - works out the live package directory (the parent of the path `_live()` reported). If there is none, or `install_lock.applies(<it>)` is False, it prints `no installed aramid to lock; continuing` and takes no lock. (The existing tests give a live path under a directory that does not exist, `tests/unit/test_promote_live.py:44-45`, so they take no lock and need no change.)
  - otherwise takes `install_lock.exclusive_at(install.lock_target(<it>), "promotion")` at exactly one point: **only under `--confirm`, after the "would change" refusal and the drain-lock refusal (lines 364 to 377), immediately before `tools_before = _probe_tools()` (line 379)**. A run without `--confirm` takes no lock and creates no lock file (its `pip install --dry-run` at line 337 replaces nothing). It holds the lock until the post-install checks have finished (through line 437), and releases it on every way out in between, the `return 3` of a failed install (lines 385 to 387) included: a gate must not start on an install that is about to be declared broken. The hold starts inside the block that downloaded the wheel and ends after it; a `contextlib.ExitStack` opened in `main` is one way.
  - on `Busy` prints `refusing: aramid is running: <describe>` and returns 3; on `Unlockable` prints `refusing: the live install cannot be locked (<target>): <error>` and returns 3; both to standard error, as its other refusals go. Its check of the drain's lock file stays.
  - The live package directory is resolved the way `install.package_dir()` resolves its own (`Path(...).resolve().parent`), so the promotion script and the live commands name the same directory, as a lock and in the registry, when the package is reached through a link.
  - Its own probes (`_live`, `_TOOL_PROBE`, `pip check`) are `-c` and pip children that never pass `cli.main`, so its hold does not refuse them (`promote_live.py:67-84, 138-152`).

- [ ] **Step 1: Write the failing tests.**

```python
def test_a_command_can_take_the_lock_exclusively_over_its_own_shared_hold(lock_here):
    with install_lock.guard("doctor"):
        with install_lock.exclusive("doctor --fix"):
            assert install_lock.try_shared(lock_here) is None
        assert not free(lock_here)                                  # shared again
    assert free(lock_here)


def test_while_it_is_exclusive_it_is_listed_as_the_one_updating(lock_here, monkeypatch):
    monkeypatch.setattr(work_registry, "_alive", lambda pids: set(pids))
    with install_lock.guard("doctor"):
        with install_lock.exclusive("doctor --fix"):
            assert work_registry.exclusive_holder(time.time(), lock=lock_here) == f"doctor --fix (pid {os.getpid()})"


def test_another_running_command_makes_it_busy_and_the_shared_hold_comes_back(lock_here, monkeypatch):
    monkeypatch.setattr(work_registry, "holders", lambda now, *, lock, exclude_pid=None:
                        [{"cmd": "check", "repo": "r", "pid": 7}] if exclude_pid == os.getpid() else [])
    with install_lock.guard("doctor"):
        with monkeypatch.context() as m:
            m.setattr(install_lock, "try_exclusive", lambda target: None)
            with pytest.raises(install_lock.Busy) as caught:
                with install_lock.exclusive("doctor --fix"):
                    raise AssertionError("the body ran")
        assert not free(lock_here)                                  # still held shared by this process
    assert work_registry.describe(caught.value.holders) == "check in r (pid 7)"


def test_a_lock_that_cannot_be_opened_stops_the_exclusive_side(lock_here, monkeypatch):
    with install_lock.guard("doctor"):
        with monkeypatch.context() as m:
            m.setattr(install_lock, "try_exclusive", lambda target: (_ for _ in ()).throw(OSError("read-only")))
            with pytest.raises(install_lock.Unlockable):
                with install_lock.exclusive("doctor --fix"):
                    raise AssertionError("the body ran")
        assert not free(lock_here)


def test_if_the_shared_hold_cannot_be_taken_back_the_command_stops(lock_here, monkeypatch):
    with pytest.raises(install_lock.Refused) as caught:
        with install_lock.guard("doctor"):
            with install_lock.exclusive("doctor --fix"):
                monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
            raise AssertionError("the command went on unlocked")
    assert caught.value.kind == "updating"


def test_called_by_a_process_that_holds_nothing_it_takes_it_and_leaves_nothing_held(lock_here):
    with install_lock.exclusive("doctor --fix"):
        assert install_lock.try_shared(lock_here) is None
    assert free(lock_here)                                          # no shared hold was left behind


def test_a_registry_that_cannot_be_read_still_gives_a_refusal(lock_here, monkeypatch):
    monkeypatch.setattr(work_registry, "entries", lambda now: 1 / 0)
    monkeypatch.setattr(install_lock, "try_exclusive", lambda target: None)
    with pytest.raises(install_lock.Busy) as caught:
        with install_lock.exclusive_at(lock_here, "promotion"):
            raise AssertionError("the body ran")
    assert work_registry.describe(caught.value.holders) == "unknown"


def test_where_no_lock_applies_the_body_just_runs(monkeypatch):
    monkeypatch.setattr(install_lock, "applies", lambda pkg_dir=None: False)
    monkeypatch.setattr(install_lock, "try_exclusive", lambda target: 1 / 0)
    ran = []
    with install_lock.exclusive("doctor --fix"):
        ran.append(1)
    assert ran == [1]


def test_exclusive_at_is_held_busy_or_unlockable(lock_here, monkeypatch):
    with install_lock.exclusive_at(lock_here, "promotion"):
        assert install_lock.try_shared(lock_here) is None
    assert free(lock_here)
    with monkeypatch.context() as m:
        m.setattr(install_lock, "try_exclusive", lambda target: None)
        with pytest.raises(install_lock.Busy):
            with install_lock.exclusive_at(lock_here, "promotion"):
                raise AssertionError("the body ran")
    with monkeypatch.context() as m:
        m.setattr(install_lock, "try_exclusive", lambda target: (_ for _ in ()).throw(OSError("no")))
        with pytest.raises(install_lock.Unlockable) as caught:
            with install_lock.exclusive_at(lock_here, "promotion"):
                raise AssertionError("the body ran")
    assert caught.value.target == lock_here


@contextlib.contextmanager
def allowed(what):
    yield


def test_doctor_fix_launches_pip_isolated_from_the_working_directory(monkeypatch):
    seen = []
    monkeypatch.setattr(install_lock, "exclusive", allowed)
    monkeypatch.setattr(doctor.subprocess, "run", lambda argv, **kw: seen.append(argv))
    assert doctor._fix_pip_toolchain() is True
    assert seen[0][:4] == [sys.executable, "-P", "-m", "pip"]


@pytest.mark.parametrize("error, said", [
    (install_lock.Busy([{"cmd": "check", "repo": "r", "pid": 7}]),
     "not upgrading the toolchain while other aramid commands are running: check in r (pid 7)"),
    (install_lock.Unlockable(Path("x"), PermissionError("no")),
     "not upgrading the toolchain: the install cannot be locked (PermissionError)")])
def test_doctor_fix_installs_nothing_when_it_cannot_have_the_lock(monkeypatch, capsys, error, said):
    @contextlib.contextmanager
    def refused(what):
        raise error
        yield
    ran = []
    monkeypatch.setattr(install_lock, "exclusive", refused)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **k: ran.append(a))
    assert doctor._fix_pip_toolchain() is False
    assert said in capsys.readouterr().err and ran == []


@pytest.mark.parametrize("has_tests", [False, True])
@pytest.mark.parametrize("fixed, want", [(False, 3), (True, 0), (None, 0)])
def test_a_refused_fix_is_not_a_clean_doctor(tmp_path, monkeypatch, fixed, want, has_tests):
    """`_all_present` is the helper of that name in tests/integration/test_doctor.py; copy it here.
    `cmd_doctor` has two ways to return 0 (`doctor.py:1772` with a warning about tests, `1774` without):
    in a bare directory it takes the first, and with `probe_tests` answering nothing it takes the second."""
    def probe(root):
        statuses = _all_present()
        statuses["ruff"] = doctor.ToolStatus("ruff", False, detail="not found")
        return statuses
    monkeypatch.setattr(doctor, "probe_toolchain", probe)
    monkeypatch.setattr(doctor, "_fix_pip_toolchain", lambda: fixed)
    monkeypatch.setattr(doctor, "_fix_gitleaks", lambda: True)
    if has_tests:
        monkeypatch.setattr(doctor, "probe_tests", lambda root, cfg: [])
    assert doctor.cmd_doctor(tmp_path, fix=True) == want
```

In `tests/unit/test_promote_live_deps.py`, with that file's `_promote` helper (lines 48 to 80), whose `tools=` and `conflicts=` are read one at a time and so can record when each probe ran. (`_main` in `test_promote_live.py` replaces the probes with plain functions and cannot.) The live path `_promote` uses is `tmp_path / "site-packages" / "aramid" / "__init__.py"`; `installed(tmp_path)` makes it a real install, so that a lock applies:

```python
def installed(tmp_path):
    site = tmp_path / "site-packages"
    (site / "aramid").mkdir(parents=True)
    (site / "aramid-0.5.0.dist-info").mkdir()
    return site


def marked(log, name, values):
    for value in values:
        log.append(name)
        yield value


def recording(pl, monkeypatch, log, error=None):
    @contextlib.contextmanager
    def exclusive_at(target, what):
        if error is not None:
            raise error
        log.append(("enter", target, what))
        try:
            yield
        finally:
            log.append("leave")
    monkeypatch.setattr(pl.install_lock, "exclusive_at", exclusive_at)


def probes(log):
    return {"tools": marked(log, "tools", (OK_TOOLS, OK_TOOLS)), "conflicts": marked(log, "pip-check", (set(), set()))}


def test_a_promotion_holds_the_lock_from_before_its_first_probe_to_after_its_last(pl, monkeypatch, tmp_path):
    site, log = installed(tmp_path), []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], **probes(log))
    assert rc == 0 and len(installs) == 2
    assert log[0] == ("enter", pl.install.lock_target(site / "aramid"), "promotion")
    assert log[-1] == "leave" and sorted(log[1:-1]) == ["pip-check", "pip-check", "tools", "tools"]


def test_a_rehearsal_takes_no_lock(pl, monkeypatch, tmp_path):
    installed(tmp_path)
    log = []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, [], **probes(log))
    assert (rc, installs, log) == (0, [], [])


def test_the_lock_is_let_go_when_the_install_fails(pl, monkeypatch, tmp_path):
    installed(tmp_path)
    log = []
    recording(pl, monkeypatch, log)
    rc, _ = _promote(pl, monkeypatch, tmp_path, ["--confirm"], install_rc=1, **probes(log))
    assert rc == 3 and log[-1] == "leave"


@pytest.mark.parametrize("error, said", [
    (lambda pl: pl.install_lock.Busy([{"cmd": "check", "repo": "r", "pid": 7}]),
     "refusing: aramid is running: check in r (pid 7)"),
    (lambda pl: pl.install_lock.Unlockable(Path("x"), PermissionError("no")),
     "refusing: the live install cannot be locked")])
def test_a_promotion_that_cannot_have_the_lock_installs_nothing(pl, monkeypatch, tmp_path, capsys, error, said):
    installed(tmp_path)
    log = []
    recording(pl, monkeypatch, log, error=error(pl))
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], **probes(log))
    assert (rc, installs, log) == (3, [], []) and said in capsys.readouterr().err


def test_with_nothing_installed_there_is_nothing_to_lock(pl, monkeypatch, tmp_path, capsys):
    log = []
    recording(pl, monkeypatch, log)
    rc, installs = _promote(pl, monkeypatch, tmp_path, ["--confirm"], **probes(log))
    assert rc == 0 and len(installs) == 2 and not any(isinstance(entry, tuple) for entry in log)
    assert "no installed aramid to lock; continuing" in capsys.readouterr().out
```

`pl` (the loaded script, `test_promote_live_deps.py:36-41`), `OK_TOOLS` and `_promote` are that file's own. The script imports the lock modules through `<repo>/src`, which is where the test process imported `aramid` from, so `pl.install_lock` is the module the script calls into.

- [ ] **Step 2: Run them.** Expected: FAIL.

- [ ] **Step 3: Implement.** `guard` keeps the descriptor it holds in a module variable, which is how `exclusive` gives it up and takes it back and how a second `guard` knows to do nothing.

- [ ] **Step 4: Run them, and the doctor and promotion tests.** `python -P -m pytest tests/unit/test_install_exclusive.py tests/unit/test_promote_live.py tests/unit/test_promote_live_deps.py tests/integration/test_doctor.py -q`. Expected: PASS with no change to an existing test, unless one compares the promotion script's whole output (it now prints one more line).

- [ ] **Step 5: Documents.** In `RELEASING.md`'s promotion section, keep the instruction to check by hand that nothing is running, and narrow it. The script now refuses while a command of the live aramid holds the lock, and names it. It cannot see, so check by hand: a command of an aramid from before the lock (so always check before the FIRST promotion onto a version that has it); an analyzer a gate left running; an MCP server from before the lock. Where the live install cannot be locked (on Windows, an install directory the user cannot write) the script refuses and says so. A command that starts during a promotion exits 4 and is run again. In the knowledge base's `aramid doctor` row, add: `3` when `--fix` was refused because other aramid commands were running or the install could not be locked, and nothing else was wrong.

- [ ] **Step 6: Commit.**

```
feat(lock): doctor --fix and promotion take the install lock exclusively, or change nothing
```

---

### Task 7: Timing, the lines, the changelog, the ratchet and the whole suite

**Files:**
- Modify: `CHANGELOG.md` (under `[Unreleased]`, in the file's existing form)

- [ ] **Step 1: Time what a command now does before it starts.** In a scratch install built by hand in a temporary directory (the layout of Task 1's fixture), with `ARAMID_FLEET_DIR` pointing at a temporary directory, run in one child: 200 times `with install_lock.guard("status"): with work_registry.running("status", None, lock=install_lock.registry_lock()): pass`, and print the median time of one round. Expected: under 5 ms, against the 420 ms a command takes to start. `aramid --version` is NOT a measure of this: it is answered before the guard. A failing result: the registry or the lock costs a visible part of a command's start.
Then time the MCP server's start, which now imports the lock code: `python -P -c "import aramid.mcp"` in a fresh interpreter, seven times with `PYTHONPATH=src` at this commit and seven at the commit before Task 5, and record both medians in the commit message. Measured before this plan, 2026-12-18, one run without bytecode files: `aramid.mcp` alone 25 ms; `handover` and `toolpath`, which the registry needs, 104 ms more. A failing result: the later median more than 200 ms above the earlier one (something heavy came in; Task 4's test names the usual suspects).

- [ ] **Step 2: Print and read every line this plan adds**: the three `cli_message` forms, the two `mcp_message` forms, doctor's two refusals, the promotion script's three lines. Read each as the person who meets it with no other context. Fix what is unclear.

- [ ] **Step 3: Write the changelog entry.** Exit code 4 goes under `Changed`, as its own entry that names the exit-code surface (Task 3, step 6); the rest goes under the headings it belongs to. What a user notices: exit code 4 and its message; that a gate refused this way records nothing and is simply run again; that `doctor --fix` refuses, with exit 3, while other aramid commands run; that the promotion script refuses while aramid is running, and holds every other command off until its checks have finished; that an MCP server from before an update says "reconnect"; that on Windows a file named `aramid.install.lock` appears beside the installed package. Then the section "What this step does not cover" from the top of this plan, in the user's terms.

- [ ] **Step 4: Collection and the pinned surfaces.** `python -P -m pytest --co -q tests` (expected: no collection error), then `python -P -m pytest tests/unit/test_cli_surface.py tests/unit/test_cli_main.py tests/unit/test_launch_shadowing.py -q` (expected: PASS).

- [ ] **Step 5: The latent-mutant ratchet**, the way CI runs it (`.github/workflows/aramid.yml:128, 132`), in the Linux environment that mirrors CI if this machine has one, else here: `python -m pytest -q tests/unit -p no:cacheprovider --cov=aramid --cov-report=json:<scratch>/cov-unit.json`, then `python -P scripts/latent_mutants.py check <scratch>/cov-unit.json --baseline tests/latent_mutants_baseline.json --verbose`. Expected: exit 0, and no line naming `install.py`, `install_lock.py`, `work_registry.py`, `storefile.py`, `fleet.py`, `cli.py`, `mcp.py` or `doctor.py`. A line naming one means a statement no unit test runs: add the test; never raise the baseline.

- [ ] **Step 6: The whole suite**, once, in the background with its output to a file, reading the exit code directly. Expected: 0. No other test run or branch switch while it runs.

- [ ] **Step 7: Commit.**

```
docs(lock): changelog for the install lock
```
