# Changelog

All notable changes to aramid are recorded here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Version numbers are
[PEP 440](https://peps.python.org/pep-0440/), not semver, as `RELEASING.md`
says; what a release may change is in the user guide's Compatibility Promise
(section 13).

`src/aramid/__init__.py`'s `__version__` is the single source of truth —
`pyproject.toml` derives its version from it, and the release workflow refuses
to publish a tag that disagrees with it.

## [Unreleased]

## [0.23.1] — 2027-01-02

Bug fixes only. No dependency changed, and nothing `aramid init` writes
changed since 0.23.0, so there is nothing to re-run if you come from there; from
an older version, read the 0.23.0 entry first. Anything measured against an
older version is a lead, not a fact.

### Fixed

- **`aramid rebaseline` without a path accepts what the next check reports.**
  With the default path, or any relative one, findings of a tool that names
  files by their full path (ruff and eslint do) were recorded under that path.
  So it said that the baseline was rewritten, while the next push was still
  refused on the same findings, and each of them was open twice. If that
  happened to you, run `aramid rebaseline --yes` once more with this version.
  The doubles stay open but block nothing; `aramid status` now lists them as
  `out-of-scope candidates`, each with the command that closes it, which used to
  refuse them. In 0.23.0 and earlier, give `rebaseline` the repository's full
  path.
- **`aramid doctor --fix` and `scripts/promote_live.py` refuse when they may not
  look at the install.** Where the directory that holds aramid could not be
  listed, or the lock in it not looked at, they took it for an install without a
  lock and replaced packages under whatever was running. Now nothing is
  installed, and the message says that the install cannot be locked. On Windows,
  once there is an `aramid.install.lock`, they take it without listing the
  directory. Other commands run there as before.
- **A named pipe in the place of aramid's `METADATA`, or of `work.jsonl`, no
  longer makes a command wait for ever.** On Linux and macOS, one in the place
  of the first, or one that took the place of `~/.aramid/work.jsonl` just as a
  command opened it, held that command up for good, and every `doctor --fix` and
  promotion with it. The other files in `~/.aramid` are still read without this
  check.
- **Cutting down `~/.aramid/work.jsonl` no longer writes through a link.** The
  new file had a name that could be guessed and was written even if something
  was already there, so a link put there first had the file it points to
  emptied. It now gets a name that cannot be guessed and is always made anew.
- **`scripts/promote_live.py` also holds off commands where the new install
  lands.** Over an editable install it locked only the checkout (on Windows,
  nothing), and with no aramid installed it locked nothing, so a command of the
  new version could start before the promotion had finished. It now also locks
  the directory pip installs into, and makes your user `site-packages` first if
  that is the place and it does not exist. `RELEASING.md` names what is left.

## [0.23.0] — 2026-12-26

No dependency changed. `ARAMID.md`, which `aramid init` writes, changed (it
explains the new exit code `4`), so re-run `aramid init` in each repo; until
then `aramid status` names the file on its `files:` line. The git hooks did not
change. When you upgrade to this release, let running aramid commands finish
first, and restart your agent sessions afterwards: what an older aramid started
has none of the protection below. Anything measured against an older version is
a lead, not a fact.

### Added

- **`aramid doctor --fix` and `scripts/promote_live.py` no longer replace
  packages under a running aramid command.** Each command, and each tool call
  over MCP, marks the installed aramid as in use while it runs, with a lock of
  the operating system that ends with the process, so nothing stale is left to
  clean up. Those two replace packages only while nobody else uses the install,
  and a command that starts meanwhile stops, with exit code `4` in all but the
  short moments named below, instead of running on half-replaced files.
  `doctor --fix` replaces the analyzers (ruff,
  semgrep, pip-audit), not aramid itself; `scripts/promote_live.py` is the
  maintainer's way to install a release. The marking costs a command less than
  10 ms (measured on Windows). **A plain `pip install --upgrade aramid`, pipx,
  uv and conda do not take part in this**; see *What this does not cover*.
- **A command that has loaded one version of aramid, and finds another on disk
  before it begins its work, stops too**, with the same exit code, also when
  pip, pipx, uv or conda made the update. It compares only when the version on
  disk is a plain `N.N.N`, not a release candidate or a development build.
- **An MCP server from before an update says so.** Its tools used to go on
  answering from the old version until the session ended. Now a tool called
  after an update runs nothing and answers `aramid: aramid was updated to
  <version>; reconnect this server from /mcp, or restart the session`.
  `aramid_version` still answers, with the same advice. A tool called while one
  of the two above is replacing packages answers `aramid: aramid is being
  updated; try again in a minute`.
- **Two files you may notice.** On Windows an empty `aramid.install.lock`
  appears beside the installed package. Leave it there; pip does not know it,
  so it stays behind when you uninstall aramid, and can be deleted then. In
  `~/.aramid`, `work.jsonl` lists the commands that are running or ran lately
  (name, the directory it was started in or that directory's repository, process
  id, start and end times, the path of the install's lock, and the session id in
  a Claude Code session), so that a refusal can name what is in the way. It
  stays on your machine and is kept small.

### Changed

- **Exit codes: there is a new one, `4`.** It means that aramid was updated, or
  is being updated, as the command started. Nothing was run and nothing was
  recorded: no ledger entry, no fleet row, and no report from `check --json`.
  (The one exception is `doctor --fix`, below.) Run the same command again. It
  comes with one line on stderr: `aramid: aramid is being updated by
  doctor --fix (pid 4242); run this again when it has finished` (or `aramid:
  aramid is being updated; run this again`), or `aramid: aramid was updated to
  <version>; run this again. If this repeats, the install is inconsistent:
  reinstall aramid.` Every command can answer it except
  `aramid agent-hook`, `--version` and `--help`, so also those documented until
  now as always exiting `0`. **Both hooks let it stop you**, the pre-commit hook
  included, which lets a commit through on exit `2` and `3`: the gate did not
  run, and running `git commit` or `git push` again is all it takes. If
  `aramid is being updated` does not go away, the update may be stuck: end the
  pip it started first (its child process, `-P -m pip install`), and the
  update usually ends by itself. End the process the message names only when
  that pip is gone: it frees the lock at once, and commands would run while pip
  is still replacing files. Then run the update again: a pip that was ended may
  leave files half replaced. If it finds nothing to do, that does not show the
  files are whole: reinstall the packages with pip's `--force-reinstall`.
  A script that treats every exit code it does not know as a failure needs no
  change.
- **`aramid doctor --fix` does not upgrade ruff, semgrep and pip-audit while
  another aramid command is running.** It upgrades them, as before, only when
  one is missing. If a command is in the way it installs none of the three,
  names the command if it can, and says to run it again later. It then exits
  `3` where it would have exited `0`; a tool that is still missing and
  blocks is still `2`. The gitleaks download is not held back. `--fix` gives up
  its own mark on the install for the upgrade, and exits `4` when an update has
  begun, or changed the version, by the time it takes the mark back; the three
  may have been upgraded by then, and running it again settles it.
- **`scripts/promote_live.py` refuses while a command of the live aramid is
  running**, in whichever repo, names it if it can, and installs nothing. Once it
  starts installing, no other command does any work until its last check has
  finished: a command exits `4`, or `1` with a Python import error while
  aramid's own files are being swapped. It also refuses when the live install
  has a lock that it cannot take, or when it cannot find out whether there is
  an install. `RELEASING.md` lists what it cannot see.

### Fixed

- **`aramid doctor --fix` no longer runs a `pip.py` from your repo.** It started
  pip as `python -m pip` in the repo it was checking, where Python prefers a
  file of that name to the real pip. It now passes `-P`.

### What this does not cover

- **An update by pip, pipx, uv or conda**, which is how most people update. It
  does not wait for running commands, and nothing holds other commands off
  while it works. A gate that is running then can fail, or go on with a mix of
  old and new files; a command that starts while the package is half written
  can do the same. The version is compared once, as a command starts: one that
  loaded the old version and finds the new one on disk before it begins its
  work stops with exit `4`, and one already at work does not. Update when no
  gate, drain or agent session is using aramid.
- **A reinstall of the same version** made that way. The version is all a
  command can compare, and it has not changed.
- **An update to a version that is not a plain `N.N.N`**, such as a release
  candidate or a development build. Commands and MCP servers do not compare such
  a version, so they do not notice that update.
- **Commands started by 0.22.0 or earlier**, which includes any that run while
  you upgrade to this release.
- **MCP servers started by 0.22.0 or earlier.** Only their `aramid_version`
  tool, where they have it, notices an update. The others go on answering,
  possibly partly from the new files, until the session is restarted.
- **The agent hooks**, so that they stay fast. One may fail once during an
  update, and the agent's tool call then goes through unscreened.
- **An analyzer that a gate started and that outlives it.** It does not count as
  a running command.
- **On Windows, an install directory your account cannot write**, as long as
  there is no `aramid.install.lock` beside the package yet, and on any system a
  file system that cannot lock. Commands run there as before and still compare
  the versions, but they take no lock, and `doctor --fix` and
  `scripts/promote_live.py` refuse to install any Python package. `doctor --fix`
  used to work there. Run it from an account that can write the directory, or,
  with no aramid command running, upgrade the tools yourself:
  `python -P -m pip install --upgrade ruff semgrep pip-audit`.
  In such a Windows directory, an updater run from an account that can write
  there does not see the commands that run without the lock. So first run an
  aramid command once from that account, for example `aramid hooks status`: it
  makes the file, and every command started afterwards takes the lock.
- **Another user who holds the lock on purpose.** Anyone who can open it (the
  file on Windows, the directory that holds the package elsewhere) can hold it,
  and so stop the commands of every user of that install. It is made for an
  install that one person uses.
- **On Windows, a source checkout or an editable install.** Neither takes the
  lock, so `doctor --fix` there, and `scripts/promote_live.py` when it replaces
  such an install, neither wait for its commands nor hold them off.
- **The post-commit triage.** Its hook always exits `0` and prints nothing, so a
  triage stopped by exit `4` says nothing. A drain scores the commit if it runs
  before a later commit is scored; after that the commit is passed over, unless
  you run `aramid triage <commit>`.
- **A command that Python cannot load, because files are being replaced.** That
  is one in its first moments, about 0.4 s, as `doctor --fix` or
  `scripts/promote_live.py` begins, or one that starts while
  `scripts/promote_live.py` is swapping aramid's own files. It does no work, but
  it may fail with a Python import error and exit `1`, which stops a commit or a
  push, instead of exit `4`. Run it again.
- **An install that an interrupted pip left without its `aramid-*.dist-info`
  directory, or with two.** There is no version to compare then, and nothing
  reports it yet.
- **Network file systems have not been tested.** macOS takes the same lock as
  Linux, and the test suite, the lock's own tests included, passes there; no
  timings were taken on macOS.

## [0.22.0] — 2026-12-23

No dependency changed. `aramid init` now writes a second session-start hook
in `.claude/settings.json` and a new section in `ARAMID.md`, so re-run
`aramid init` in each repo to pick them up. If machines share a repo, upgrade
aramid on all of them first (see Changed). Anything measured against an older
version is a lead, not a fact.

### Added
- **aramid tells a session, and you, when a newer release exists.** It installs
  nothing: you update as before, the way you installed it (for a pip install,
  `pip install --upgrade aramid`), then `aramid init` in each repo. A new
  session in an onboarded repo gets one line when a verified newer release
  exists: `aramid: UPDATE AVAILABLE <version> (installed <version>). Tell the
  operator; do not update for them.` When that line appears, the hook also
  prints its output as JSON so that Claude Code shows the line to you directly
  (as a `systemMessage`); in every other case the output stays plain text, as
  before, and in a repo with nothing to say it is exactly what it was. Two
  further lines can follow. When the record of the check is old or missing, the
  session is told so and, where the repo's `.mcp.json` gives it aramid's tools,
  asked to call `aramid_version` (it is not asked in a repo that has the
  background hook below, which is checking already). When the record is old
  (more than 6 hours) or missing and the last attempt failed, it is told in one
  line that the check is failing and that `aramid status` says why, and is not
  asked to call anything.
- **`aramid status` has an `update:` line**: the newest release, or `none newer
  than` your version, and how long ago it was checked, `not checked yet`, that
  the check is switched off, that the build is not offered an update (a dev
  build), or why the last attempt failed (could not read PyPI, PyPI listed no
  releases, could not read GitHub, took too long). Two more lines say when a
  newer release on PyPI is held back because GitHub's record of it does not
  match, or has no matching GitHub release yet. `status` reads the record and
  never asks the network.
- **A `files:` line, and a session line, when this repo's aramid files differ
  from what the installed aramid writes** (the `CLAUDE.md` and `AGENTS.md`
  blocks, the agent hooks, the MCP entry, the git hook shims, `ARAMID.md`). The
  line names a file that differs from what the installed aramid writes for it,
  a block or an `ARAMID.md` edited by hand included. A file that is missing,
  damaged, unreadable or unparseable, and a settings or MCP entry graded
  `tampered`, stay `aramid doctor`'s to report. The session line asks the agent to
  ask you before re-running `aramid init`; while an update is available, the
  session line waits, but `aramid status` still shows the `files:` line.
- **The twelfth MCP tool, `aramid_version`**: the version this server is
  running, the version installed, the newest release, whether this repo's
  aramid files differ, when and how the release was last checked, why a check
  failed, and one next step (`nothing to do`, `ask the operator`, `ask the
  operator before re-running aramid init`, to reconnect the server after an
  upgrade, or to call the tool again in a minute while aramid is being replaced
  on disk). It asks the network at most once a minute, and not at all when the
  check is switched off or when the running server and the installed aramid
  have different versions (it then says only what to do next). It installs
  nothing.
- **A background `SessionStart` hook** (`aramid agent-hook release-check`,
  registered with `"async": true`) checks for a release as a session opens, at
  most once an hour, shared with the scheduled drain, and prints a line only if
  there is news. Existing repos get it after their next `aramid init`.

### Changed

- **A repo that this release has refreshed reads as `tampered` to an older
  aramid.** An older aramid does not know the second hook or its `async` key.
  `aramid status` there says `hooks tampered` and `aramid doctor` exits 2.
  Machines that share a repo should upgrade aramid together before they re-run
  `aramid init`. A repo an older aramid wrote reads as `stale` to this release,
  and `aramid init` repairs it.
- **An extra key on aramid's own hook entry is graded strictly.** It must match
  the template in type and value, or the entry grades `tampered`.
- **The release check is the one kind of request this release adds.** It
  asks `pypi.org` and `api.github.com`, about aramid's own releases and nothing
  else, over https, following no redirects, through the machine's proxy
  settings. A release is offered only when PyPI and aramid's GitHub release
  agree on the wheel's digest. Three things run it: the scheduled drain (at
  most once an hour), the `aramid_version` tool, and the background hook above.
  The record is only as fresh as the last of them to run, so a machine with no
  scheduled drain learns of a release when the tool is called or a session
  opens in a repo that has the hook. The release check never runs from a gate
  (`aramid check`, the git hooks), from `aramid status` or from the blocking
  session-start hook. It is separate from the network use aramid already had,
  for example the dependency audit at the push gate (pip-audit asks PyPI), the
  drain's LLM review (it calls its provider) and `aramid doctor --fix` (it
  downloads the pinned gitleaks). The check is on by default. To switch the
  release check off, set `check = false` under `[update]` in
  `~/.aramid/config.toml`, or set `ARAMID_UPDATE_CHECK=0` (also `off`, `false`,
  `no`). Both can only switch it off; a repository's own `aramid.toml` cannot
  switch it either way. Neither changes aramid's other network use.

### Fixed

- **A session start reads the ledger's event log once, not eight times.** The
  helpers that build the session-start block each read the whole log, eight
  reads between them, which put the hook at its own 2-second budget in a repo
  with a long history. In a repo with 15,896 events a session start took a
  median of 1.83 s and now takes 0.88 s (seven runs each, measured
  2026-12-18), and it prints exactly what it printed before. A repo with a
  short history gains little. This fix changes nothing `aramid init` writes.
- **A session-start block printed while the ledger cannot be read now ends
  with one line saying the open findings could not be read.**
- **A handover with many emoji is now cut to fit the session-start limit.**
  Claude Code replaces a hook's output over 10,000 characters with a short
  preview. Its documentation does not say how it counts an emoji. aramid
  counted one and now counts two, as JavaScript does, so a handover full of
  them stays within the limit by either count.

## [0.21.9] — 2026-12-12

A dependency changed: upgrade aramid to pick up the new semgrep floor.
Nothing `aramid init` writes changed, so there is nothing to re-run.
Anything measured against an older version is a lead, not a fact.

### Changed

- **The semgrep floor is 1.189.0, up from 1.137.** A dependency changed:
  upgrade aramid to pick it up. Every semgrep up to 1.187.0 pins
  `opentelemetry-api`, `-sdk` and the OTLP exporter at `~=1.37.0`, under
  CVE-2026-114603 and CVE-2026-126360; semgrep 1.188.0 moved all three to
  `~=1.45.2`, clear of both. A fresh install already resolved the newest
  semgrep, so pip-audit's resolution of aramid does not change; what the floor
  removes is pip backtracking to the old pin on a resolver conflict, and an
  existing install keeping an older semgrep. 1.189.0 rather than 1.188.0
  because it is the release the full pre-push gate was measured on.
- **macOS on Intel:** semgrep has published no macOS x86_64 wheel since
  1.183.0 (1.182.1 was the last). A default `pip install` there already picks
  the newest semgrep and builds it from its sdist, so nothing changes for it;
  what the floor removes is falling back to an older release with
  `--prefer-binary` or `--only-binary`. No CI leg runs on Intel macOS.
- The daily `semgrep-mcp-watch` workflow no longer watches opentelemetry-api
  (it went red on 2026-12-03, when semgrep 1.188.0 admitted the fix). It still
  watches mcp (`mcp==1.29.0`) and wcmatch (`wcmatch~=8.3`).

## [0.21.8] — 2026-12-10

No dependency changed, and nothing `aramid init` writes changed, so there is
nothing to re-run. Anything measured against an older version is a lead, not
a fact. What changes for an existing repo:

- Fixed: **red proof can prove a fix to a file the test command names as
  its input** (channel round 366). `aramid ledger resolve --fixed
  --red-proof` keeps every file the test command names at HEAD, as the
  test. A checker run as `check.py .github/workflows/publish.yml` names the
  file it checks, so the fix stayed in the tree that should be without it:
  a fix to that file alone was refused as changing "no existing source
  file", and one that also touched a doc was refused as a test that "does
  not detect what that commit fixed", though the check failed on the
  parent's file. The finding's own file, when the fix commit modified or
  deleted it, is now backed out even when the command names it (and is not
  brought in from HEAD when the proof moves to the fix commit); the event
  records it as `red_proof.finding_file`. Every other named file still
  stays at HEAD. Both refusals now also name a file the commit changed that
  stayed only because the command names it.
- Changed: **an override no longer outlives the code it accepted** (channel
  round 363; operator decision 2026-12-10). Only `open` findings closed
  when their code went, so an overridden finding stayed `overridden` for
  good after its line was deleted, while an open one beside it closed by
  itself, and no command lifted it. If the identical line came back, it
  came back silently accepted. Now every resolver that closes a finding
  because its code is gone closes an overridden one by the same rule:
  absence in a run that examined the file, a departed file, an LLM
  finding's quote gone, a mutation survivor's line gone. The resolution is
  marked `was: overridden` in the log. A rewritten line is `superseded` and
  its successor is `open`. The identical line coming back is a new `open`
  finding to accept again. Closes on proof (a re-test, a test added, red
  proof) are unchanged, and an overridden finding that is still found stays
  overridden. A staged or range gitleaks scan now re-scans overridden rows
  before closing them, as it already did for open ones.

  What changes for an existing repo: overridden findings whose code is
  already gone close as `fixed` as later gate runs reach them (a tool's own
  absence closes only when a run examines that file), so `aramid status`
  moves them from `overridden` to `fixed`. Nothing
  is re-opened by this, and no finding blocks because of it.

## [0.21.7] — 2026-12-04

No dependency changed, and nothing `aramid init` writes changed, so there is
nothing to re-run. Anything measured against an older version is a lead, not
a fact. What changes for an existing repo:

- Fixed: **a slow dependency audit no longer refuses a push the gate had time for.**
  Each dependency audit (pip-audit, `npm`/`pnpm`/`yarn` audit, `cargo
  audit`) was cut off at 180 s whatever the gate's budget, and under the
  pre-push hook's `--strict` a timed-out audit refuses the push. pip-audit
  asks PyPI about each dependency in turn, so on a slow network it ran out:
  on this repo it timed out in two of four pushes on 2026-12-03 while the
  gate had more than an hour left, and run alone it took 75 to 166 s
  (57 s with no dependency resolution at all, about 0.7 s for each of 84
  dependencies). Inside a gate an audit now gets whatever is left of the
  gate's budget (`[timeouts].pre_push`, 300 s by default), and none is
  started once that has run out. The audits run beside the test suite, so
  a push takes no longer; an audit that hangs is now stopped at the gate's
  budget rather than at 180 s.

## [0.21.6] — 2026-12-03

`ARAMID.md`, which `aramid init` writes, changed (one paragraph on the
ratchet), so re-run `aramid init` to pick it up. No dependency changed.
Anything measured against an older version is a lead, not a fact. What
changes for an existing repo:

- Fixed: **retrying a push the no-new-warnings ratchet refused no longer
  gets the warning through.** The refused push's own run recorded the new
  finding, so the next push met it as seen before and let it pass: the same
  push was refused once and passed on an identical retry (reported by a
  consumer, channel round 360: a semgrep warning during the WARN-only bake).
  A refused push now records which warnings refused it (`held` on its
  `run_finished` ledger row), and every later push treats them as new: the
  retry is refused for the same finding, listed under `STILL BLOCKING` with
  a line saying it is held and how to clear it. A hold ends when the finding
  is fixed, accepted with `aramid override` or a `.aramid-suppressions.toml`
  entry, or rebaselined; a fixed finding that returns starts over. The
  warnings a fresh ledger's first push lets through are never held, so a
  fresh clone's second push is unaffected. Nothing is held retroactively:
  only pushes refused after the upgrade record holds, and an older aramid
  reading the ledger ignores the new key. Pushes that used to pass by
  retrying will now stop until the warning is fixed or accepted.

## [0.21.5] — 2026-12-03

No dependency changed, and nothing `aramid init` writes changed, so there is
nothing to re-run. Anything measured against an older version is a lead, not
a fact. What changes for an existing repo:

- Fixed: **the commands that take a finding id now accept the shortened ids `aramid status` prints.**
  `aramid status` and the session-start banner show a finding as its
  first 12 characters, and `ledger show`, `ledger resolve` and the
  others answered that id with `unknown finding id`, although the
  finding was in the ledger (reported by a consumer, channel round 358).
  A prefix of at least 8 characters that starts exactly one finding now
  stands for it, in `ledger show`, `ledger resolve` (both forms),
  `ledger reopen`, the three `ledger mark-*` commands, `override`,
  `pack add` and the MCP tools over them. The command acts on, records
  and prints the full id, including in the suppressions snippet
  `override` prints for a BLOCK-tier finding. A shared prefix is refused
  with the full ids listed, and the unknown-id refusal now says where
  full ids are (`aramid ledger filter`). `pack add`'s refusal reads like
  the others' (`unknown finding id`, not `no such finding`).
- Fixed: **two `aramid doctor` rows were worded or spaced wrongly.**
  The mypy row said `not found on PATH` when mypy was missing, but the
  lookup also searches aramid's managed locations; it now names both. An
  `OK` row with no version, such as eslint's or tsc's, printed two spaces
  before its `(path)`, one column wider than every other row; it now
  prints one. Nothing else in `doctor`'s output changed.

## [0.21.4] — 2026-12-02

No dependency changed, and nothing `aramid init` writes changed. On Windows,
re-run `aramid schedule install` once after upgrading (second entry below);
nothing else needs re-running. Anything measured against an older version is
a lead, not a fact. What changes for an existing repo:

- Fixed: **on macOS a process started as a timeout or the drain's deadline killed its tree could outlive the kill.**
  Off Windows the tree kill was one signal to the process group. Measured
  on a macOS runner, with a child starting a new process every 2 ms: one
  signal left a survivor in 26 of 800 trials; Linux in none of 800. The
  group is now signalled twice more, 20 ms and 50 ms later: 0 of 800 on
  both. It was found by the drain-deadline test failing once in CI, where
  it then failed 1 time in 160 on demand. Each tool timeout off Windows
  now takes up to 70 ms longer. Windows is not affected (it has held the
  drain in a kill-on-close job since 0.20.21).

- Fixed: **on Windows the scheduled drain ran every consumer at below-normal priority; re-run `aramid schedule install`.**
  Task Scheduler registers a task at priority 7 unless its XML says
  otherwise, and `schedule install` never said. Everything the drain
  starts inherits it. Measured on one consumer's `npm test`, in the
  drain's own kind of worktree, ten runs: from a priority-7 task it
  failed three times of three, with 14 to 25 tests past the test runner's
  5-second default and two to four times the test time; at normal
  priority it passed five times of seven, with 2 and 5 such tests in the
  other two, so that suite is also close to its limit by itself. The
  scheduled drain called its baseline failing at three drains running,
  exited 2 each time, then gave up on the item, which got no JS mutation
  coverage. `schedule install` now writes `<Priority>4</Priority>`
  (normal), read back from a real task as base priority 8 against 6. An
  installed task is not
  changed until you re-run `aramid schedule install` (the cadence is
  kept); until then `aramid status` says so on its `scheduled drain:`
  line. cron is not affected.

## [0.21.3] — 2026-12-01

No dependency changed, and nothing `aramid init` writes changed, so there is
nothing to re-run. Anything measured against an older version is a lead, not
a fact. What changes for an existing repo:

- Changed: **commits that score under `[triage].min_score` now reach a drain, so expect more drain items.**
  Triage scored each commit by itself and forgot a score under the
  threshold. An ordinary fix to a file it had seen before scores at most
  25, so a run of such fixes was never mutated, reviewed or fuzzed by a
  drain: three source fixes shipped in 0.21.2 that way, and two more were
  committed beside an item that sat queued for twelve hours and was
  drained without them. Under-threshold commits are now carried and
  queued together when a later commit queues on its own score, when an
  item is already queued, when their scores add up to the threshold, or
  when they are a day old (the drain does that one). The sum, the join
  and the age rule need the run to change code, not only tests and
  documentation. An item's priority is the highest single score, never
  the sum. `aramid status` and `aramid triage` say what is being carried.
  `[triage].carry = false` restores the old rule; `carry_max_age_hours`
  (24) and `carry_window_days` (7) tune it. Nothing is stored that was
  not stored before: the run is read from the triage rows in the ledger.
- Added: **`aramid triage --queue-carried`** queues what is carried now,
  whatever it holds, and prints the range or `nothing carried`.
  `RELEASING.md` now requires an empty queue with nothing carried before
  a tag.
- Fixed: `Ledger.compact()` kept only the newest triage row, which would
  have dropped a carried run. It has no caller, so nothing was lost.

## [0.21.2] — 2026-11-30

No dependency changed. `ARAMID.md` gained a section, so re-run `aramid init`
in each repo to get it; nothing else `init` writes changed. Anything measured
against an older version is a lead, not a fact. What changes for an existing
repo:

- Changed: **JavaScript below the repository root is now gated, and the first push after upgrading can block on what that finds.**
  Until now the JS gates ran only where a `package.json` sat at the
  repository root; a repo with its JavaScript in subdirectories got a
  notice and no dependency audit (interop round 333, Bytes-Web). Now,
  with no `package.json` at the root, aramid gates every subdirectory
  that holds a `package.json` git tracks, with a lockfile beside it
  (an untracked copy of a project is left alone). Nothing is
  configured. At pre-push `npm`/`pnpm`/`yarn audit` runs in each one and
  a finding names `<dir>/<lockfile>`. eslint runs in a directory only if
  its own `package.json` names `eslint`, with that directory's
  `node_modules/.bin/eslint`. **What to expect on upgrade:** such a repo
  gets the audit findings it never had. A critical advisory blocks, and
  a new warning blocks that one push, as any new warning does; fix it or
  accept it with `aramid override`. A package manager that is not on the
  hook's `PATH`, or an audit that cannot reach the registry, shows as a
  degraded tool and a skip streak. If one directory's audit fails, the
  tool is degraded with the directory named, and the other directories'
  findings are still reported and still block. The "js gates are NOT
  running for this repo" notice is replaced by one that names the gated
  directories eslint does not run in (`aramid: js: eslint is NOT running
  under <dir>/ ...`). `aramid doctor` prints a row per directory. There
  is no setting to leave a directory out. A repo with a `package.json`
  at the root is unchanged. Not covered below the root: `npm test`, JS
  mutation and `tsc`.

- Fixed: JS mutation timed every mutant out in a repo whose `test` script
  runs through Turborepo. The baseline run was answered from Turborepo's
  cache in about 2 s, so the mutant timeout was sized from a number that
  was not the suite's run time; each mutant edits a file, misses the
  cache and runs the suite for real. In the repo where this was found
  that takes about 140 s against the 120 s `mutant_timeout_s`: 5 of 5
  mutants timed out, the run certified nothing and the fleet row went
  red. The baseline run, and the confirming run before a finding is
  resolved, now set `TURBO_FORCE=true`, so both execute the suite. Cost:
  one uncached suite run per drained item in a Turborepo repo. Nothing
  changes for a repo that does not use Turborepo.
- Changed: the `no mutant reached a verdict` note from `js_mutation` gains
  a sentence when every mutant timed out and the baseline was under a
  tenth of the mutant timeout. That pattern is usually a task cache
  aramid cannot switch off, and the sentence says to raise
  `[js_mutation].mutant_timeout_s` above the suite's real time.

## [0.21.1] — 2026-11-29

- Changed: **a linked worktree's first pre-push is judged against its main
  checkout's ledger.** A `git worktree` has its own empty `.aramid/`, so
  its first push counted as the first push of a fresh clone and every new
  warning in it was let through, in a repo whose main checkout had been
  gating for months (measured on 0.21.0). Now, when the main checkout has
  a baseline, only the warnings its ledger already knows are let through;
  one that is new to the main checkout too blocks, with `aramid: check:
  linked worktree -- this is its first pre-push, judged against the main
  checkout's ledger: ...`. **What to do:** fix the warning or accept it
  (`aramid override`, or `.aramid-suppressions.toml`), as in the main
  checkout. The main ledger is read from a copy and never written. If it
  cannot be read, nothing is let through on that push and the message says
  so. A worktree whose main checkout has no baseline, a fresh clone and CI
  are unchanged. Overrides are still per checkout: one recorded in the
  main checkout does not apply in a worktree.

- Changed: **the pre-push hook refuses a push of a commit that is not
  checked out.** The gate reads the checked-out files, so `git push origin
  other-branch` from a clean checkout printed `no findings` for a branch
  nothing had looked at: semgrep, gitleaks, ruff and the tests all ran on
  the wrong tree. Measured on 0.21.0, and found in a consumer's records,
  where a push went out that way two minutes after a worktree had refused
  it. Now a pushed ref passes only when its commit is the checked-out one
  or an ancestor of it; anything else exits 1 before any tool runs, with
  `aramid: pre-push: refused -- <ref> is at <sha>, which is not the commit
  checked out here ...` and the `git switch` that fixes it. **What to do:**
  check the branch out and push from there. `git push --all` or `--tags`
  with a branch or tag off the checked-out history is refused the same
  way. A deletion, a tag on the checked-out commit or on one behind it,
  and `git push origin main` from a branch built on main still pass. A run
  by hand or in CI names no refs and is unchanged. An ancestor passes on
  the strength of the history holding it; its own files are still not the
  ones read.

Three changes to what the gate prints, from a consumer's report (interop
round 357). `check --json` is unchanged.

- Fixed: the `stale override` line named the wrong id. When the line an
  accepted finding sits on is edited, the finding comes back under a new
  id, and the gate told you to re-affirm with `aramid override <old id>`,
  which accepts nothing. It now names the finding that replaced it, its
  line, and the command with that id. With two candidates in the file it
  lists both and names neither as the replacement. An acceptance is still
  one decision per edit of the accepted line, by design; a line that only
  moves keeps its id and its acceptance.

- Changed: a new WARN finding that blocks a push only because it is new
  (the no-new-warnings ratchet) is now named as that under the `NEW
  findings` list, with the two ways to accept it. It still prints as
  `[BLOCK]`. Before, nothing in the console told it from a BLOCK-tier
  finding, and `aramid override`, which accepts it, was not mentioned.

- Changed: a clean commit-tier run prints a second line under `no
  findings`: `(commit-tier checks only: semgrep and the test suite did not
  run here; the pre-push gate runs them)`. The first line is unchanged.

- Docs: the user guide says what the triage blast-radius score reads from
  graphite (the graph file, not `graphite impact`) and that a missing graph
  scores 0 (interop round 310).

- Fixed: the daily clean-up of fleet rows keeps a main checkout's own
  newest row when a registered linked worktree of it has a newer one.
  In 0.21.0 the worktree's row stood in for it, so with both silent for
  more than 180 days the main checkout's last row was deleted and it
  read as a repo that had never run a gate.

## [0.21.0] — 2026-11-28

Nothing here touches the compatibility surface (user guide section 13): the
fleet verdict, the readiness line and `fleet.toml` are outside it. What
changes for an existing machine is how `aramid fleet` reads.

- Changed: a registered repo that has gone quiet no longer holds up the 1.0
  readiness verdict. A repo whose latest gate row is green and older than
  the freshness window (7 days) is **parked**: not counted, named on the
  readiness line (`parked: <name> (since <date>)`) and under its row in
  `aramid fleet`. Before, it read `stale`, the verdict was
  `insufficient-data` and the streak reset until someone ran a gate there
  or deregistered it, and deregistering also took it off the list the drain
  walks. A parked repo keeps its drain. Its next gate run counts it again
  and restarts the streak at that row; the verdict names the repo. A repo
  whose latest row is red never parks. A repo with no rows blocks for the
  window after `aramid init`, then is parked. `stale:` now means only a red
  row past the window.

- Changed: the readiness line counts active repos and says so: `5/6 active
  repos green` where it said `7/8 repos green`. Anything matching the old
  wording needs the new one. A verdict file written by an older aramid
  renders as before until the next drain rewrites it.

- Added: `[readiness].min_active_repos` in `~/.aramid/fleet.toml`, default
  3. Fewer active repos than this cannot read `ready`, so a fleet cannot
  shrink its way there. **A machine with one or two repos now reads `active
  repos N < 3` once everything else holds; set the key to lower the floor.**
  A fleet with no active repo is `insufficient-data` (`no active repos`).

- Added: a `repo-parked` notice when a repo parks. It clears itself when the
  repo gates again or is deregistered. `readiness-reached` names the active
  repos and lists the parked ones separately.
- Changed: the daily clean-up of fleet rows keeps each repo's newest row
  (and each worktree's) however old it is, and the judgement reads it.
  Before, a row older than 180 days was dropped, so a repo silent that
  long looked like one that had never run a gate. With parking, a repo
  whose last row was red could then have parked.

## [0.20.24] — 2026-11-27

No dependency changed, and nothing `aramid init` writes changed. Anything
measured against an older version is a lead, not a fact. What changes for an
existing repo:

- Fixed: on Windows, a whole-tree gate (`--all`, `--gate all`, `rebaseline`)
  over a large repo could not run semgrep at all. aramid hands semgrep every
  file in the gate's set on one command line, and Windows starts no program
  whose line is over 32,766 characters: a 937-file repo built one of about
  38,800, semgrep was never started, and the gate read `semgrep (crashed
  (exit 0))` with the BLOCK-tier scan degraded. semgrep and ruff now scan a
  list that long in several launches and report once, as eslint already did.
  A push that carries a few files was never affected.

- A program whose command line is over that limit is now refused before it
  is launched, and the tool's log says so: `not started: its command line is
  N characters, over the 32,766 Windows allows any program`. Before, the log
  held only `[WinError 206] The filename or extension is too long`. mypy
  still gets its Python files on one line, because it checks them as one
  program; a list that long reads as this refusal.

## [0.20.23] — 2026-11-26

No dependency changed, and nothing `aramid init` writes changed. Anything
measured against an older version is a lead, not a fact. What changes for an
existing repo:

- Fixed: `aramid doctor`'s `MISSING` rows for eslint and mypy claimed more
  than the gate does. Both tools are handed files, and a push that holds
  none of theirs passes without them, so the rows now say that a pre-push
  that holds JS/TS files (for mypy: Python files in mypy's scope) shows the
  tool as degraded and that a `--strict` gate refuses that push. A repo
  whose `package.json` is there for tooling alone, with no JS/TS file
  outside `node_modules`, no longer gets an eslint row at all: it used to
  read `MISSING` and tell the reader to install a linter with nothing to
  lint. The tsc, cargo-audit and clippy rows are unchanged.

## [0.20.22] — 2026-11-26

No dependency changed. `ARAMID.md` gained a section, so re-run `aramid init`
in each repo to get it; nothing else `init` writes changed. Anything measured
against an older version is a lead, not a fact. What changes for an existing
repo:

- `aramid doctor` now has a row for eslint, tsc and mypy in a repo where the
  gate selects them: eslint on a JS stack, and tsc or mypy, whichever the
  typecheck runner runs there. `OK` shows the path the gate uses. `MISSING`
  says the check is not being made, that it shows as a degraded tool at
  pre-push, and that a `--strict` gate refuses the push. A mypy config beside
  a root `tsconfig.json` gets a `WARN` row, because mypy never runs there.
  Doctor's exit code is unchanged, and `--fix` does not install these tools.
  The cargo-audit and clippy rows no longer call a missing tool
  "non-blocking": they end with the same sentence about a `--strict` gate.

- New: `aramid ledger reopen <id> --reason "..."` takes back a
  `resolve --fixed` close that carries no red proof, so the finding is open
  again. It refuses a close with red proof and a finding closed any other
  way. Before, such a close could not be undone.

- `aramid ledger resolve --fixed <commit> --test ... --red-proof` can prove a fix
  whose test was rewritten since. When the commit can no longer be backed out
  of HEAD and the test as it is at HEAD does not run against the code at the
  fix commit, aramid now runs the test files as that commit holds them. The
  close says so (`run as that commit holds the test`), and the event records
  `red_proof.test_from = "commit"`. Before, this was refused with exit 3 and
  the only close left was one without red proof.

- A mutation baseline that overruns its budget now says which attempt it
  was and what to change: `baseline timeout: ... -- attempt 1 of 3: raise
  [mutation].baseline_timeout_s, or point [mutation].test_command at a
  narrower suite` (`[js_mutation].baseline_timeout_s` for the JS consumer).
  Before, only the note after the third timeout named the key. The budget
  and the three-attempt limit are unchanged. ARAMID.md gains a "Mutation
  baseline timing out?" section; re-run `aramid init` to get it.

- Before the first fleet verdict exists, `aramid status`, `aramid fleet` and
  the session-start line say `no verdict yet -- the next `aramid drain`
  computes it`. They used to say "first drain after promotion", a word from
  aramid's own release process.

## [0.20.21] — 2026-11-25

No dependency changed, and nothing `aramid init` writes changed, so there is
no need to re-run it. What changes for an existing repo:

- A dependency audit that ends without a report is degraded instead of
  counting as a clean audit. That covers pip-audit, and npm, pnpm, yarn or
  cargo-audit exiting 1 with nothing on stdout, or npm's error reply. It is
  run once more first. The default hooks show it as a degraded tool and let
  the push through; a gate run with `--strict` (hooks with CI parity on, and
  the CI commands in ARAMID.md) refuses the push. Before, such a run passed,
  and could close earlier findings as gone.
- A push that changes a file holding an open fuzz crash is now queued for
  the drain, so its fuzz run can close the crash.
- On Windows, `aramid drain` runs inside a kill-on-close job. If Windows
  refuses one, the drain says so on stderr and runs as before.

### Fixed

- **On Windows, a process a consumer was starting as the drain's hard deadline stopped it could outlive the drain.** The deadline kills a consumer's process tree with `taskkill /T`, which lists the tree and then kills it: a process started in between was never listed and kept running, and `taskkill` still exited 0, so nothing showed it. Measured: 16 of 20 trials left one to four processes running. `aramid drain` now holds itself in a kill-on-close Job object before it starts anything, so every process it starts, at any depth, ends when the drain does: at the deadline, on a crash, or when something outside kills it. Measured: 0 of 48 trials, nested inside another job included, as under Task Scheduler. If Windows refuses the job, the drain says so on stderr (`aramid: drain: not held in a kill-on-close job (...)`) and runs as before. Gates, hooks and every other command are unchanged; Linux and macOS already kill a consumer's whole process group at once. Found while investigating a Windows CI failure of the deadline test.
- **A small fix to a fuzz crash never reached a drain, so the crash stayed open with its fix shipped.** A fuzz crash closes only when a drain's fuzz run replays the cases that found it and the crash is gone, and a drain runs only for a push that triage scores at `[triage].min_score` (40) or more. The commit that fixed one of aramid's own, in `cpu_cap.mask_of`, scored 18 and was never queued. Triage now adds 40 (`crash-retest: N file(s) with an open fuzz crash incl. <file>`) to a push that changes a file holding an open fuzz crash, as it already did for a recorded mutation survivor, so that push is drained and its fuzz run can close the crash.
- **A pip-audit run that failed before writing a report counted as a clean audit, and could close earlier pip-audit findings.** When pip-audit stops on an error it exits 1, the same code as "vulnerabilities found", and prints nothing on stdout; aramid read the empty output as an empty report. The run showed no findings, was not degraded, and counted pip-audit as having vouched for the files in scope, so open pip-audit findings there could be closed as gone. The empty report was also cached for 24 hours. Seen in one of aramid's own gate runs, where pip-audit could not upgrade pip inside its temporary venv. A pip-audit result now counts only when it is a report, which always carries a `dependencies` list, even for a requirements file with nothing in it. A run without one is run once more, and if that also has none it is degraded (`crashed (exit 1): no report after a retry -- <pip-audit's error line>`): it closes nothing and is not cached. A cached entry that is not a report is ignored, and the audit runs again. Under `--strict`, as in aramid's own pre-push hook and CI, a pip-audit that fails twice now refuses the push instead of passing it.
- **The same for the npm, pnpm, yarn and cargo-audit audits.** Each exits 1 when it finds vulnerabilities, so a run that exited 1 with nothing on stdout claimed findings and reported none, and aramid read it as a clean audit. A failing `npm audit --json` also exits 1 with an `{"error": {...}}` object on stdout (measured with npm 11.13.0), which aramid read as zero vulnerabilities and cached for 24 hours. Both are now run once more, and then degraded with the tool's own words as the reason (`crashed (exit 1): no report after a retry -- ENOLOCK: This command requires an existing lockfile.`); neither is cached or closes anything. A cached `{}` or error object is ignored and the audit runs again. Exit 0 with nothing on stdout still counts as clean, because aramid's yarn support treats empty output as a clean yarn audit; that has not been measured against a real yarn.

## [0.20.20] — 2026-11-24

Run `aramid init` to refresh ARAMID.md: its text changed, and nothing else
it writes did. No dependency changed. What changes for an existing repo:

- A string `[tests].command` holding a shell operator (`&&`, `||`, `;`,
  `|`, `&`, `<`, `>`) outside quotes now gets every push refused until it
  is fixed; before, only its first program ran. The fix is one line: write
  it as a list (`command = ["python", "-m", "pytest", "-q"]`) or name a
  script.
- The session-start block now leads with the gate banner, then any pending
  handover, then the ledger's lines.
- A command started in a subdirectory of an armed repository works on the
  repository root, with the root's config and ledger. Running the gate
  from a subdirectory no longer gets that subdirectory a config or ledger
  of its own.
- `aramid init` judges the fleet after registering a repo, and prints the
  readiness line.
- Gate runs in a `git worktree` count for the repo they belong to, and
  `aramid init` and `aramid doctor` work in a worktree.

### Added

- **`aramid ledger resolve --fixed ... --red-proof --back-out <path>` proves
  a fix that lands as a new file.** Red proof keeps every file the fix
  commit added (taking away a test helper would fake a failure), so a fix
  that IS a new file -- a migration a test harness replays -- was still in
  the backed-out tree, and the close was refused as "the test also passes
  with <commit> backed out" although the test detects the fix (interop
  round 340). `--back-out <path>`, repeatable, takes a file the commit
  added away with the fix, at HEAD and at the fix commit alike; it refuses
  a path the commit did not add or the test command names, and test
  support -- a test path or any `conftest.py` -- whose loss would fail the
  run on an import or fixture error that reads as red (finding
  49124609a4b7, raised on the first version of this flag). It needs
  `--red-proof`, is listed on the event as `red_proof.back_out`, and
  `ledger show` and the close message name the files it took. The
  MCP tool `aramid_ledger_resolve` takes the same as an optional
  `back_out` list. The default is unchanged. The "also passes" and
  "changes no existing source file" refusals now name the added files
  that stayed, outside the test locations and not named by the command.
- **`aramid doctor` and `aramid status` name a program planted at the
  repo root that the agent hooks' `python` would start instead.** The
  hooks and the MCP entry `aramid init` writes start a bare `python` from
  the repo root; `-P` stops a planted `aramid.py`, not a planted
  interpreter. cmd.exe looks in its current directory before PATH, so a
  `python.cmd` there runs in place of Python for any launcher that goes
  through cmd.exe without `NoDefaultCurrentDirectoryInExePath` set
  (measured: it did; with the variable set, or with no shell, the real
  Python ran; interop round 339). On Windows, doctor's `agent hooks:`
  section now prints `WARN launch shadowed: <file> at the repo root ...`
  for each such file (`python` with each PATHEXT extension), and the
  status `agent surfaces:` line adds `launch shadowed by <file>`. Advisory:
  no exit code changes, and nothing `init` writes changed.
- **`aramid status` and the session-start block name each open drain
  finding on a commit the default branch does not have yet.** graphite
  merged a defect a drain's LLM review had recorded about 2 h 45 m
  earlier: the finding was one more count in both places, and nothing put
  it in front of the merge (interop round 336). Now each such finding is
  listed newest first: in `status`, 10 of them by id, `file:line` and the
  first line of the message; in the session-start block (inside its size
  budget), 3 by id and `file:line` only, then `... N more`. The message
  is model-written, from code that may not be trusted, and that block
  reaches the agent under the prefix of aramid's own instructions, so it
  is left out there (the drain's review of this change, finding
  2a595860). Control characters in the message and the path are escaped,
  as in the handover lines, so neither can move the cursor or rewrite the
  terminal. The default branch is
  the one `refs/remotes/<remote>/HEAD` names (origin's, or else the only
  remote that has one). A repo with no such ref, a finding the push gate
  found (the push already printed it), and a commit git does not know
  list nothing. Nothing new blocks. With no open drain finding, no git is
  run; with some, the session-start block took about 0.4 s longer on
  aramid's own repo. ARAMID.md's summary of `aramid status` says so;
  `aramid init` writes the new text.
- **A pending handover is shown beside where the repo is now.** pawscout
  wrote one at HEAD 1ee6b49 whose body said `master = origin/master =
  3f48275`, an older commit. `handover show`, the MCP show tool and the
  session-start block printed the recorded head and compared it with
  nothing, and session-start said to resume it without asking (interop
  round 337). Now each prints, under the header, a `position now:` line:
  HEAD and its branch; whether it is the recorded commit, N commits after
  it, or not a descendant of it; and the branch's upstream, with how far
  HEAD is ahead or behind it. `aramid handover write` prints the same for
  the position it recorded. The body is not parsed: on aramid's own 259
  archived handovers, the rule the round proposed (a branch name next to
  a different sha) flagged 43, nearly all of them true notes about the
  remote. The resume offer is unchanged. It costs one git call when HEAD
  has not moved, two when it has, and only when a handover is pending.
- **`aramid fleet` says when its snapshot was computed, and `aramid init`
  re-judges the fleet.** bytesTTS registered at 16:07Z, and `aramid fleet`
  at about 16:10Z left it out: the snapshot was the 15:00Z drain's, and
  the text output showed no time until a snapshot was 12 hours old
  (interop round 347). Now the report's second line is `snapshot computed
  <time> (<age> ago)`. `aramid init` judges the fleet again after
  registering a repo, as `aramid fleet deregister` already did, and prints
  the readiness line, so the new repo is in the report and its counts at
  once, shown as `(no rows)` until its first gate run.
- **A drain can be held to fewer CPU cores.** bytesTTS's host hard-resets
  under sustained all-core load (13 Kernel-Power 41 events). The scheduled
  drain ran at whatever parallelism its consumers chose, and the task's
  below-normal priority does not limit load on an idle machine, so they
  disabled the task and ran drains by hand under `start /affinity`
  (interop round 351). Now `[drain].cpu_cores = N` in
  `~/.aramid/config.toml` makes `aramid drain` pin itself to its N lowest
  allowed cores before anything else, and every consumer, test run and
  tool it starts inherits that. It is a setting, not a change to the task,
  so `aramid schedule install` cannot undo it. The drain prints how many
  cores the OS kept, and `aramid status` shows the cap on its
  scheduled-drain line. Unset means no cap. Only the machine's file is
  read: a repo's `aramid.toml` that sets it gets a `config:` warning and
  is ignored. macOS has no affinity call, so there the cap is reported
  and not applied. A cap that is set and cannot be
  used -- not a whole number above 0, an unreadable machine config, or a
  pin the OS refuses -- stops the drain before it takes the lock: it
  exits 3 and says why, queued items stay queued, and `aramid status`
  says no drain runs until it is fixed. Running uncapped is the load the
  cap exists to prevent. The round's other note,
  that `aramid status` said `installed` for a disabled task, was fixed in
  0.20.14.

### Changed

- **A command started in a subdirectory of an armed repository works on
  the repository root.** Before, every command took the current directory
  as the repo. Bytes-Web followed aramid's own advice and ran the gate from
  a JavaScript subdirectory. That run read no `aramid.toml`, so the
  `[tests].command` set at the root was gone and the BLOCK-tier tests gate
  ran nothing. It also kept a second ledger there, which disagreed with the
  root's (interop round 333). Now, below a top level that holds an
  `aramid.toml` or an `.aramid/` directory, `check`, `doctor`, `status`,
  `ledger`, `override`, `drain` (with no `--repo`) and the other
  repository commands use that top level's config and ledger, as the MCP
  tools and `aramid handover` already did. Each says so in one stderr line,
  naming any `aramid.toml` or `.aramid/` of the subdirectory's own that is
  now not used; such a stray `.aramid/` can be deleted. Below a top level
  aramid never ran in, and outside git, the current directory is used as
  before. `init`, `uninstall` and `rebaseline` still take a path, and the
  agent hook keeps its own rule. **The subdirectory workaround stops
  working:** JavaScript or Rust code below the root is still not gated
  (no setting points those gates at a subdirectory), and the notice that
  says so no longer advises a run from there. For Rust, a root
  `Cargo.toml` declaring a `[workspace]` is still the way to gate it.

### Fixed

- **`aramid doctor` names a control character in a `PATH` entry instead
  of calling the entry relative.** bytesTTS had `C:` + LF +
  `    \Users\...\jdk-17\bin` on `PATH`, left by a terminal started before
  a registry fix. Doctor reported it as a relative entry ("make it
  absolute"), which sent the reader the wrong way, and the raw line feed
  split the row in two (interop round 347). Now such an entry, absolute or
  not, gets its own `WARN PATH` row: it names the character and its place,
  shows the entry escaped on one line, and says to open a new terminal or
  remove the entry. Every `PATH` row prints its entry on one line. Lookups
  are unchanged, and the row is advisory as before.
- **The agent hooks find the repo when git is not on their PATH.**
  `aramid agent-hook session-start` and `pre-tool-use` found the repo with
  `git rev-parse`, and read a git they could not start as "not an aramid
  repo". So with no git on the hook's PATH both exited 0 and printed
  nothing: no GATED banner, no pending-handover notice, no `--no-verify`
  warning -- the same empty output a clean allow gives. In a repo with the
  agent surface armed, a `git commit --no-verify` that named git by its
  full path was allowed. Measured on 0.20.19 (interop round 341). When git
  cannot be started, the repo is now the nearest directory holding a
  `.git` (a directory, or a file in a linked worktree), if it also holds
  `aramid.toml`, and the session block says so in one line. A git that
  runs and answers "not a repository" is still believed. The MCP tools and
  `aramid handover` find the repo the same way; without git, the MCP
  `aramid_check` tool now fails as an internal error instead of reporting
  the repo as not onboarded. This also fixes `aramid handover write`
  refusing such a repo as "not in an aramid-armed repo" (interop round
  334).
- **`aramid doctor` says git is missing instead of calling a gated repo
  "NOT enforced".** Without git on PATH, doctor could not read
  `core.hooksPath`, looked in `.git/hooks` instead, and told a repo whose
  hooks live in `.githooks` that it was "configured but NOT enforced" and
  should re-run `aramid init`. Measured on 0.20.19 (interop round 334).
  It now says `git was not found on PATH -- doctor cannot read
  core.hooksPath or check that this repo's gate hooks are installed`.
  Doctor still exits 2 there, because it cannot confirm the gate.
- **`aramid ledger resolve --fixed` refuses a `--test` holding a shell
  operator.** `--test` runs one program without a shell, so in
  `--test "a && b"` the `&&` and `b` reached `a` as arguments: vitest
  took them as file filters and ran the whole suite, `b` never ran, and
  the close recorded the whole string as if both had (interop round 340).
  A `&&`, `||`, `;`, `|`, `&` or redirect outside quotes is now refused
  (exit 3) before anything runs, with `give one command, or put the steps
  in a script and name that`. Quoted or escaped, the same characters are
  still the argument's own text (`-t 'a|b'`). ARAMID.md and the user
  guide now say `--test` runs without a shell.
- **A red-proof refusal for a test that fails in the clean checkout now
  shows what that run printed.** "the test passes in the repo but exits 1
  in a clean checkout of HEAD" said that the run failed and not why
  (interop round 340). That refusal, its MCP form and the matching one at
  the fix commit now end with the run's last lines -- up to 20, each
  marked `out|` or `err|`, colour codes removed -- or say it printed
  nothing. Known limit, now in the user guide: only the root
  `node_modules` is linked into the checkout, so a workspace's own
  `node_modules` in an npm-workspaces repo is not there.
- **A `[tests].command` string holding a shell operator no longer runs half
  the suite. On upgrade, such a repo has every push refused until the
  command is fixed.** The command runs as one program without a shell, so
  `command = "python -m pytest -q tests/unit && npm test"` ran pytest with
  `&&`, `npm` and `test` as its arguments: `npm test` never ran, at every
  pre-push, with no warning (measured; found beside interop round 340).
  The tests runner now refuses a string with `&&`, `||`, `;`, `|`, `&`,
  `<` or `>` outside quotes and comes back MISSING, so the BLOCK-tier slot
  degrades, prints why (`aramid: tests: [tests].command runs one program
  without a shell ...`), and the push is refused. `aramid doctor`'s `tests`
  row fails with the same reason, and the MCP close refuses a
  `[tests].select_command` string the same way. The fix is one line: write
  the command as a list (`command = ["python", "-m", "pytest", "-q"]`),
  or put the steps in a script and name that. A list is never read for
  operators, and a quoted operator (`-k 'a or b; c'`) is text.
- **The drain's mutation consumer no longer grades from half a suite.** Its
  baseline command (`[mutation].test_command`, or else the gate's
  `[tests].command`) is split the same way, so a string with `&&` ran the
  first program only and recorded survivors against code whose tests never
  ran (measured: 3 confirmed survivors from such a command). Now it runs no
  baseline and reports `degraded` naming the key and the operator, and
  after 3 such runs gives up (`ok`, "mutation giving up after 3 attempts:
  ...") until the command changes. `aramid doctor` warns of a string
  `[mutation].test_command` like it under `config:`; that row is new, and
  is advisory (no exit code), as every `config:` row is.
- **A repo with no tracked file no longer gets semgrep findings for its
  untracked files, and a repo with no commit no longer reports gitleaks as
  "crashed (exit 0)".** Handed an empty file set, semgrep got `--` and no
  target and scanned its working directory, so a freshly onboarded repo's
  `aramid check --gate pre-push` raised BLOCK findings in untracked files
  while saying "scanned all 0 tracked file(s)" (interop round 346; measured
  with zero commits and with one empty commit). It now does what ruff,
  eslint and typecheck already did: a clean no-op that examined nothing. In
  a repo with no commit and no ref, gitleaks' range scan is a clean no-op
  too ("no commits to scan"); the first commit's staged scan still runs,
  and an unborn HEAD beside other refs (an orphan branch) is still refused.
  A CRASHED result that aramid itself refused to start -- that range check,
  an inline pass that raised -- now gives its own reason in `skipped
  (degraded tools)` and `degraded_reasons` instead of "crashed (exit 0)".
- **The SessionStart block leads with the gate banner and stays under
  Claude Code's 10,000-character hook limit, however long the pending
  handover.** The handover used to come first, and its 8,000-character cap
  counted body characters only, while each line also carries the
  `aramid: | ` prefix and the posture lines follow: a 7,900-character
  handover in 40-character lines made a 10,731-character block with the
  GATED / "NEVER pass --no-verify" banner starting at character 10,020
  (interop round 342). Now the two fixed lines (GATED, and "aramid is a
  tool") print first -- also when the ledger cannot be read -- then the
  handover, then the ledger's lines, and the handover is cut so the whole
  block is at most 9,500 characters, ending with the existing "truncated;
  'aramid handover show' prints all of it" line. With fewer than 500
  characters of room left, that line is all of the handover shown.
- **Gate runs in a `git worktree` count for the repo it belongs to, and
  `aramid init` and `aramid doctor` work in a worktree.** A gate run in a
  linked worktree wrote its fleet row under the worktree's own path, which
  no registry entry names, so the judge dropped it: a repo worked on
  through a worktree read red and stale while every commit was gated
  (interop round 343). A worktree's row now also names its main checkout
  (`worktree_of`), and the judge counts it as that registered repo's row,
  the newest winning; `aramid fleet` names the worktree a repo's latest
  row came from. Rows written before this release carry no `worktree_of`
  and still count for nothing. Measuring it showed that aramid looked for
  hooks at `<checkout>/.git/hooks`, and in a worktree `.git` is a file:
  `aramid init` there crashed (FileExistsError), and `aramid doctor`
  failed with "pre-commit, pre-push missing" although the worktree's
  commits ran the main repo's hooks. aramid now asks git where the hooks
  are (`git rev-parse --git-path hooks`; `core.hooksPath` still wins), and
  `init` in a worktree registers the main checkout.
- **Red proof keeps a `conftest.py` the fix commit changed at HEAD, as it
  keeps the commit's tests.** A root `conftest.py` is no test path, so a
  fix commit that also changed one (a fixture its new test uses) had it
  backed out with the fix, and the run failed for want of the fixture --
  a red that proved nothing, the same as the `--back-out` hole above but
  with no flag at all. Every `conftest.py` now stays at HEAD.
- **`[semgrep] jobs` and `max_memory` bound semgrep on a big machine.**
  semgrep picks its own job count, about one per core (10 on a 12-core
  machine), and sets no memory limit; there semgrep-core could be killed
  for memory, which degrades semgrep and refuses the push, and no repo
  could lower either (interop round 326). Set in `aramid.toml`, `jobs`
  is passed as `-j` and `max_memory` (MiB) as `--max-memory`, to
  semgrep's own run and its inline pass. Unset, semgrep keeps its
  defaults, so nothing changes for a repo that does not set them; a value
  that is not a whole number above 0 passes nothing, and `aramid doctor`
  names it.
- **`doctor --fix` retries the gitleaks download, then fetches it through
  GitHub's API.** On 2026-11-08 GitHub's `releases/download/` path
  answered 504, 502 and timeouts for about three hours while its REST API
  served the same file; with one attempt at one URL, gitleaks stayed
  missing and a consumer's CI security job failed seven times (interop
  round 335). The release URL is now tried up to 3 times, about 2 s and
  then 8 s apart, then the asset is fetched from the API asset endpoint by
  the id the release's JSON gives it. The sha256 check holds whichever
  route served the bytes, and a failure names each route it tried. The
  API route is unauthenticated, so GitHub's limit of 60 requests an hour
  per address applies to it.
- **A close made without red proof can take it afterwards.** The agent
  hook, unarmed, lets `ledger resolve --fixed` without `--red-proof`
  through and advises re-running it with `--red-proof` added; the re-run
  was then refused as not open, so the row read "red proof not run" for
  good (interop round 335). Re-running the same close, with the same
  commit and test, adding `--red-proof`, now runs the red proof and, when
  the test fails without the fix, records it as a new
  `finding_red_proof_added` event: the finding stays `fixed`, and `ledger
  show` prints the proof under that event. A test that does not fail
  without the fix records nothing. Refused, as before: a different commit
  or test, a close that already carries red proof, and a finding closed any
  other way. An older aramid skips the new event kind, and then shows the
  close as unproven.
- **Red proof no longer reads "pytest never ran the test" as red.** A test
  the fix added to a file it modified, outside every test location aramid
  recognises (pytest found it through `python_files`), selected with `-k`
  by a command that named no file, was backed out with the fix; pytest
  then collected nothing (exit 5), and red proof accepted that as the test
  failing (measured 2026-11-23; interop round 335). For a pytest command,
  exit 4 (a named test or file not found) and exit 5 (nothing collected)
  without the fix are now refused, and the refusal says to name the test's
  file in the command, which keeps it as HEAD has it. Exit 2, a collection
  error such as an import of what the fix added, still counts as red;
  other test runners are unchanged. A test the fix commit added was never
  affected: red proof keeps every file the commit added at HEAD.
- **The drain's mutation consumer grades only code its suite ran.** A test
  command that runs the suite in the main checkout instead of aramid's
  throwaway worktree (graphite's ran a dev venv whose editable install
  named its own clone) tested none of the mutants aramid wrote, and every
  one was recorded as a survivor (interop round 327; measured: 2 survivors
  from such a command, on a file whose tests kill nothing only because
  they never saw it). The baseline run now writes the bytecode of what it
  imports into a fresh directory beside the worktree (`PYTHONPYCACHEPREFIX`,
  for that run only; nothing lands in the worktree). A changed file the
  suite imported from somewhere else is graded in no pass, so it gets no
  survivor and no kill claim, and nothing reaches the ledger. The
  consumer's note names it and where it came from (`N file(s) not graded,
  their mutants were not the code under test: <file> (imported from
  <path>)`), and the run's `not_exercised` count says how many. If nothing
  ran from the worktree at all, every changed file is named. That covers
  a wrapper that starts its suite with an environment of its own, the
  reported shape: the wrapper's own imports show it. A file the suite ran
  from the worktree but never imported is an untested module, graded as
  before. When no Python process at all inherits aramid's environment
  (`python -I` or `-E` as the command, or a non-Python launcher that
  replaces the environment), the run is graded as before and the note says
  the check saw nothing (`imports_unobserved`). A recorded survivor's
  re-test in such a file is held: the run records what it could not grade
  (`not_graded`, with its head and test command), and the drain cuts no
  re-test item for those rows while HEAD and the command are unchanged,
  since the item would pay a baseline to withhold them again on every
  idle drain (measured with the first version of this fix: two such items
  in a row, one baseline each, the row unchanged). A new commit or a
  changed command tries again. The note says how many re-tests are held,
  and `aramid drain --dry-run` shows `held_not_graded=N`. Cost: the
  baseline compiles what it imports afresh, about 9 s more on aramid's
  own 5,600-test suite.
- **A survivor re-test the wall budget dropped is named in the note.** A
  drain's note read `re-tested 0 of 1 open survivor(s), 0 killed` and
  nothing else when the item's clock ran out before the re-test's turn
  (interop round 329). The row was already owed and re-tested by the next
  drain that finds the queue empty (FN-43, 0.20.9), but nothing said so.
  The note now adds `N survivor(s) not re-tested: the wall budget ran out
  first, owed to the next drain with an empty queue`. A re-test that a
  spent `retest_cap` or `max_mutants` ruled out is not reported that way,
  even when the clock also ran out later.

## [0.20.19] — 2026-11-22

No `aramid init` needed: nothing it writes changed, and neither did any
dependency. Only Linux is affected, and only a repo holding a file whose
name is not valid UTF-8: a secret gitleaks found in it no longer drops out
of the ledger between commits.

### Fixed

- **A secret found in a file whose name is not valid UTF-8 stays open
  while the file is left out.** On Linux, gitleaks' commit scan reads git
  itself, so it still catches a secret in such a file (`caf\xe9.py`), and
  aramid records it under the name gitleaks reports: one U+FFFD for each
  byte that is not UTF-8. No commit holds that name, so the next run whose
  gitleaks did not see the file, such as `check --all`, which leaves such
  a file out, read it as deleted and closed the row. It printed "no
  findings" and 0 open while the secret was still staged; the next commit
  was refused again and the row reopened. Measured on 0.20.18. A run now
  resolves nothing recorded under a file it left out. The row closes
  normally once the file is renamed or removed.

## [0.20.18] — 2026-11-22

No `aramid init` needed: nothing it writes changed, and neither did any
dependency. Only Linux is affected, and only a repo holding a file whose
name is not valid UTF-8: its runs now exit 2, and `--strict` (CI's check)
fails, until the file is renamed or the gap accepted with
`--accept-degraded "<reason>"`.

### Changed

- **A file left out because its name is not valid UTF-8 now counts as a
  gap in the run, not only a line on stderr.** Since 0.20.16, on Linux,
  such a file (`caf\xe9.py`, named in Latin-1) is not handed to any tool,
  and only a stderr line said so. The run's verdict, its ledger row and
  `--strict` all read it as fully scanned. So anyone authoring a change
  could keep a file from ruff and the other tools aramid hands a file list
  by giving its name one such byte, with nothing on record. (semgrep skips
  such a file by itself, measured on Linux, whatever aramid does.) Found by the drain's
  LLM review and by the security review of the 0.20.16 change. The gate
  now reports it as degraded under `non-utf8-names`, naming the first five
  files and counting the rest. It appears in the `skipped (degraded
  tools)` list and in the JSON report's `degraded` and `degraded_reasons`,
  and the run row records it. The run exits 2, as for any degraded tool:
  the default hooks let it through with the gap shown, `--strict` (CI, and
  the pre-push hook under `[hooks].pre_push_match_ci`) refuses it, and
  `--accept-degraded "<reason>"` lets it through on record. Renaming the
  file closes the gap. A name under an ignored path is no gap. gitleaks'
  commit scan reads git itself and still checks such a file.

## [0.20.17] — 2026-11-22

No `aramid init` needed: nothing it writes changed, and neither did any
dependency. Upgrade from 0.20.16: its fix for `++ ` lines could hide a
changed line from the drain's checks, in the case the first entry below
describes.

### Fixed

- **A form feed, a U+2028 or a lone carriage return inside a changed line
  no longer hides other files' changes from the mutation, fuzz, `tdd` and
  red-proof checks.** This was a regression in 0.20.16. Its fix for `++ `
  lines counts each hunk's lines, but aramid split git's output with
  Python's `splitlines()`, which also breaks a line at a form feed or
  U+2028, and read it through a text-mode pipe, which turns a lone `\r`
  into a line break. One changed line such as `z<form feed>@@ -1,0 +1,50 @@`
  then counted as two. The second half read as a hunk header, and the 50
  lines it claimed swallowed the changes after it: another file's changed
  line dropped out of those checks' scope. 0.20.15 read the same line as
  50 extra changed lines in its own file and dropped nothing. aramid now
  reads the patch with git's line endings untouched and splits it only at
  `\n`, which is how git ends a patch line. Found by the drain's LLM review
  of 0.20.16 and reproduced on the published 0.20.16.
- **On Linux, a file whose name holds a carriage return reaches the tools
  under its real name.** The file listings end each name with a NUL byte,
  but the same text-mode pipe turned a `\r` inside a name into `\n`, so
  the tools were handed a file that does not exist. The listings now take
  git's output as it is. Windows cannot create such a name.

## [0.20.16] — 2026-11-21

No `aramid init` needed: nothing it writes changed, and neither did any
dependency. The mutation, fuzz, `tdd` and red-proof checks may report
findings on changed lines they skipped before (the first entry below). On Linux, a
gate in a repo with a file whose name is not valid UTF-8 prints a line
naming that file on stderr (the second entry).

### Fixed

- **A changed line whose text starts with `++ ` no longer hides the rest
  of its file from the mutation, fuzz, `tdd` and red-proof checks.** Those
  checks scope themselves to the lines a commit changed, which aramid
  reads from `git diff --unified=0`. In that output an added line reading
  `++ two` (two pluses and a space) is printed `+++ two`, the spelling of
  a file header, and aramid read it as one. The file's later hunks were
  credited to a path named `two`, so the checks skipped those changed
  lines. A removed `-- x` followed by an added `++ y` did the same. aramid
  now skips each hunk's body by the line counts its header gives. The bug
  was in the parser since 0.1.0. The drain's LLM review found it while
  reviewing 0.20.15's own change to that parser.
- **On Linux, a file whose name is not valid UTF-8 is left out of the
  tools' file lists, and the run says so.** Linux lets a file be named in
  Latin-1: `café.py` with `é` stored as the single byte 0xE9. aramid
  decoded such a name with a replacement character, so it handed its tools
  a file that does not exist. ruff reported a false `No such file` warning
  for it, and `check --all` missed a secret in it without a word. Handed
  the real bytes, ruff and gitleaks report the file under a different
  name, and semgrep skips it silently, so no tool aramid runs can check it
  either way. Such a name is now left out, and stderr says so once per
  run: `aramid: git: caf\xe9.py is not handed to the tools: its name is
  not valid UTF-8`. The commit-time secret scan still caught a token in
  such a file, because gitleaks reads staged changes from git itself.
  Windows and macOS cannot create such names. Measured in WSL Ubuntu.

## [0.20.15] — 2026-11-21

No `aramid init` needed: nothing it writes changed, and neither did any
dependency. In a repo with a tracked file whose name is not ASCII, the
first gate run under this version may report findings in that file for
the first time, because the tools now see it. Check `aramid ledger filter
--status open` after it.

### Fixed

- **`aramid check --all` no longer misses a secret in a file whose name is
  not ASCII, and such a file no longer stops semgrep for the whole repo.**
  aramid read git's file listings (`ls-files`, `diff --name-only`)
  line by line. In those listings git escapes a name holding a byte above
  0x7F, a quote, a backslash or a control character: `pronounced-aːramid.js`
  comes out as `"pronounced-a\313\220ramid.js"`, quotes included. git does
  this by default (`core.quotePath`). So the gate's file list, the LLM
  review packet, queue triage and the regression pack all named a file
  that does not exist. Under `--all`, gitleaks scans a copy of the listed
  files, and the copy left that file out without saying so. A secret in it
  was not reported, and `init`'s baseline did not hold it. semgrep exited
  2 when such a name was in its file list, so it was skipped for the whole
  repo and reported as degraded. Both were measured under `--all`. The commit
  and push scans of gitleaks were never affected, because they read git
  themselves. Found by installing 0.20.14 from PyPI into a clean
  environment with a fresh repo, and measured against a control: the same
  repo with the file renamed to ASCII. The listings now use `-z`, which
  gives names as they are on disk. The changed-line map used by the `tdd`,
  red-proof, mutation and fuzz checks reads names from patch headers,
  which have no `-z` form, so it now decodes git's escaping there. A
  secret gitleaks had already found under such a name keeps its id. Other
  tools' findings in such a file can appear for the first time, because
  those tools never saw it before.

## [0.20.14] — 2026-11-20

Re-run `aramid init` after upgrading. One line of the `ARAMID.md` it
writes changed: the pre-commit budget's stated default, now 10 s. `init`
regenerates the file and says that it changed. Nothing else tells you:
`aramid doctor` checks the agent blocks and hooks, not `ARAMID.md`. No
hook or agent-block file changed.

On Windows, a few findings may get a new id once. Two entries under
Fixed say which: gitleaks findings on non-ASCII file paths, and findings
on lines with non-ASCII text. Check `aramid ledger filter --status open`
after the first gate run under this version.

### Changed

- **The pre-commit gate's default budget is 10 s, up from 5 s.**
  `[timeouts] pre_commit` defaults to 10. At pre-commit gitleaks runs its
  main pass and then its inline-marker pass. On the maintainer's machine
  the two took about 2 s together when idle, and about 3.4 s while a test
  suite ran on six workers. Under that load the whole check took 3.9 to
  5.3 s, and 1 commit in 25 dropped the inline pass with `gitleaks-inline:
  timeout (gate budget expired)`. The fleet saw the same: pre-commit rows
  that skipped a gitleaks pass while another gate was running, which
  turned `no_skip_streak` red. The budget is a ceiling, not a wait: an
  idle commit still finishes in about 3 seconds. A repo that sets its own
  `pre_commit` value keeps it. `ARAMID.md` states the new default after
  the next `aramid init`.

### Fixed

- **A `pyproject.toml` holding certain UTF-8 characters no longer stops
  `aramid check` on Windows.** The mypy detection read the file in the
  locale code page (cp1252 on a Western-locale Windows with Python's UTF-8
  mode off), and cp1252 leaves 0x81, 0x8D, 0x8F, 0x90 and 0x9D undefined.
  Other locales' code pages fail on other characters. Any character whose
  UTF-8 form holds one of those bytes, such as `ː` (U+02D0, `CB 90`), made
  the read raise `UnicodeDecodeError`. Its handler caught only TOML and OS
  errors, so the gate stopped before any check ran, with `engine error:
  'charmap' codec can't decode byte 0x90`. That is exit 3: every push in
  the repo was refused, and every commit went through unchecked, because
  the pre-commit hook lets an engine error through by design. The file is
  now read as UTF-8, which TOML requires and aramid's other reads of
  `pyproject.toml` already did. Reported from bytesTTS (round 348). A
  `pyproject.toml` that is not valid UTF-8 at all is not valid TOML either,
  and it still stops the gate with an engine error.
- **A `package.json` holding one of those characters no longer hides its
  npm test suite on Windows.** Test detection also read the file in the
  locale code page. There the `UnicodeDecodeError` is a `ValueError`, which
  the detector takes for unparseable JSON, so it reported no npm suite and
  said nothing. The gate and the JavaScript mutation consumer skipped the
  npm suite. In a repo whose only suite is npm, the BLOCK-tier test gate
  ran nothing and `aramid doctor` said no test suite was detected. The file
  is now read as UTF-8, so such a repo runs its npm `test` script on
  Windows as it already did everywhere else.
- **`aramid status` no longer calls a disabled drain installed.** On
  Windows the line asked only whether `schtasks /Query` succeeded. So a
  task disabled in Task Scheduler, or with `schtasks /Change /DISABLE`,
  still read `scheduled drain: installed` while no drain ran. On
  2026-11-20, three scheduled drains in a row were missed that way. The
  line now reads the task's own `<Settings>` and says
  `installed but DISABLED -- no drain runs until it is re-enabled; run
  `schtasks /change /tn aramid-drain /enable``. That command changes
  nothing else about the task. On Linux and macOS, a crontab line commented
  out to stop the drain still carried its `# aramid-drain` marker, and both
  `aramid status` and `aramid schedule status` called it installed. Both
  now say it is disabled, and that uncommenting the line or re-running
  `aramid schedule install` turns it back on. `aramid schedule status`
  still exits 0 in that case, as it does for a disabled task on Windows.
- **The fuzz and DAST resolvers no longer read `NEVER RAN` while they
  run.** A fuzz run or DAST probe that completed but cleared nothing
  reported no claim at all. So the drain recorded no run of
  `crash_not_reproduced` (fuzz) or `endpoint_reprobed` (DAST), and
  `aramid resolvers` graded the resolver `NEVER RAN` once its producer had
  any open finding. That turned the repo's fleet row red on
  `resolvers_ok`, and after three rows posted a fleet-defect notice. Both
  consumers now report every open finding they read on every completed
  run, claimed or not, as the two mutation consumers already did. A run
  that clears nothing then grades `no clears yet`, an outcome rather than
  a defect. That includes an open finding the run did not reach (a
  function not fuzzed this time, an endpoint that did not answer), which
  would otherwise grade `BLIND`. Runs that time out, fail or are skipped
  still record nothing, because they did not look. Reported from bytesTTS
  (round 350). It takes effect on the first completed fuzz or DAST run
  under the new version.
- **gitleaks' report is read as UTF-8, so a non-ASCII file name no longer
  crashes the secret scan on Windows.** gitleaks writes its JSON report in
  UTF-8 without escaping non-ASCII characters. aramid read it, and the
  inline-marker pass's report, in the locale code page. On cp1252 a path
  holding an undecodable byte made the read raise: measured on a staged
  `pronounced-aːramid.py` with the real gitleaks binary, 0.20.13 stopped
  with `UnicodeDecodeError`, so the BLOCK-tier secret scan crashed and the
  push was refused. A path that did decode came out garbled.
  **One-time effect on Windows, for findings whose file path has non-ASCII
  characters:** a finding's id is built from its path, so such a finding
  appears once as a NEW blocking row under its real path. The old row,
  recorded under the garbled path, closes as `fixed`. That `fixed` is this
  encoding change, not a rotation: the secret is still there, and the new
  row blocks until it is marked again (`aramid ledger mark-not-a-secret`,
  `mark-rotated`, or a `.aramid-suppressions.toml` entry). Paths that are
  all ASCII keep their ids.
- **The dependency-audit cache is written and read as UTF-8.** npm, pnpm,
  yarn and cargo-audit write JSON with raw non-ASCII characters. The
  24-hour audit cache under `.aramid/cache/` was written in the locale code
  page, so on Windows an advisory holding a character cp1252 cannot store
  raised `UnicodeEncodeError` and crashed the dependency audit. pip-audit's
  output is all ASCII and was never affected. A cache file that does not
  decode as UTF-8, such as one written by an earlier version, now counts
  as a cache miss, and the audit simply runs again.
- **Finding ids no longer depend on the platform for lines with non-ASCII
  text.** Part of a finding's id is the text of the line it is on. ruff and
  semgrep findings, and the untracked-file fallback for every other tool,
  read that line in the locale code page. On Windows a line holding `ï`
  was hashed as `Ã¯`, so the same finding had one id on Windows and
  another on Linux and macOS. A `.aramid-suppressions.toml` entry is keyed
  by that id and is committed, so an entry written on one platform did
  not suppress the finding on the other. The line is now read as UTF-8
  everywhere, the way git's copy of a tracked file already was.
  **One-time effect on Windows, only for findings on a line with non-ASCII
  text:** each one gets the id Linux and macOS already give it. An open
  one is closed as `superseded` by its new id, which opens in its place.
  An overridden one comes back once as a new open finding, because an
  override names its id; override it again. A suppression entry written
  on Windows for such a finding stops matching and must be re-pasted with
  the new id, and one written on Linux or macOS starts matching. Findings
  on all-ASCII lines keep their ids.
- **Three commands no longer crash on a non-ASCII path or a localized
  Windows message.** They read a program's output in the locale code
  page, strictly, and on Windows a byte that code page leaves undefined
  raised `UnicodeDecodeError` instead of the error each command handles.
  - `aramid hooks template` read and wrote git's global `init.templateDir`
    this way, so a template directory under a profile such as `aːron`
    crashed it, and one that decoded came back garbled, so `remove` did
    not recognise the directory as aramid's.
  - `aramid handover write` asked git for HEAD this way, and crashed when
    git's reply named such a path.
  - The js-mutation consumer's `mklink /J` crashed on cmd's own messages,
    which arrive in the console code page. A German `Verknüpfung` was
    enough, so the run crashed instead of reporting the link failure.
  git's output is now read as UTF-8, which is what git writes. cmd's
  output keeps the code page, with undecodable bytes replaced.

## [0.20.13] — 2026-11-16

Nothing `aramid init` writes changed in this release, so there is no need
to re-run it.

### Added

- **The two mutation survivors in 0.20.12's code are pinned at unit
  scope.** Triage scored four of 0.20.12's five code commits at 25, so no
  drain ever queued them, and the fifth was drained truncated. Their 208
  generator mutants were therefore run by hand against the unit suite, the
  way a drain runs them. 206 were killed: `fleet._post_defects` 6 of 7,
  `consumers/base.note_count_any_item` 5 of 5, `doctor` 22 of 23,
  `js_mutation.consume` 56 of 56 and the mutation consumer 117 of 117.
  `notices.uncleared` gives the generator nothing to mutate. Two survived:
  - `fleet._post_defects` names a fleet-defect notice
    `seq[-1].get("name") or registered[repo]`, and `or` -> `and` passed
    every unit test, because every fixture row's name equals its
    registered one. A test now covers a row with no name: the title uses
    the registered name, never `None`.
  - `doctor.probe_tests`' `if not kinds:` -> `if kinds:` passed every
    behaviour test in `tests/unit`, because only `tests/integration`
    covered that branch and the drain never runs it. On this repo the
    drain's stage-2 confirm would still count it killed:
    `test_toolpath`'s bare-launch scan fails on any re-rendered
    `doctor.py`, whatever the mutation. Two tests in
    `tests/unit/test_doctor_probes.py` now cover the warning when no suite
    is detected, and the probe of the suite that is.

- **A sweep of all of `commands/doctor.py` found four branches that only
  `tests/integration` covered; each is now pinned at unit scope.** With
  the splice fix below, the drain's stage-2 confirm can report a
  `doctor.py` survivor again, so all 91 of the module's generator mutants
  were run the way a drain runs them: stage 1 against its five
  `test_doctor_*.py` files, then each survivor against `tests/unit`. 78
  were killed at stage 1. Of the 13 survivors, 6 were killed by unit
  tests of doctor's rendered output (`test_toolpath_divergence.py`,
  `test_agent_files.py`, `test_agent_settings.py`, `test_agent_mcp.py`),
  none of which reads source text, and 3 change a subprocess probe's
  `timeout=15` to `16`, which no test can tell apart. The other 4 passed
  all 5,321 unit tests and are covered only in
  `tests/integration/test_doctor.py`, which the drain never runs:
  - `editable_consumers_lines`, `or` -> `and`: doctor would fail a wheel
    install that has consumers, calling it EDITABLE, and an editable
    install that has none;
  - `probe_deps`, `and` -> `or`: doctor would warn that pip-audit does
    not run on a repo that is not Python, or that has a `[project]` table;
  - `probe_providers`, either API-key branch inverted: a set key would be
    reported MISSING and an unset one as set.

  Three tests in `tests/unit/test_doctor_probes.py` now cover them.

### Fixed

- **A mutant now changes only its mutated expression, so a test that reads
  source text no longer kills every mutant of the files it reads.** A
  mutant used to be the whole module re-rendered by `ast.unparse`, with
  comments dropped and quotes normalized: `commands/doctor.py` went from
  1,453 lines to 1,046. A test that compares source text failed on every
  such rendering, whatever the mutation, so it counted every mutant of the
  files it read as killed and hid real survivors. On aramid itself that
  was `test_toolpath`'s bare-launch scan: since 2026-10-11 the drain's
  stage-2 confirm counted every `doctor.py` mutant that survived stage 1
  as killed. Re-rendering
  all 104 changeable modules with no mutation fails exactly that one unit
  test. A repo whose tests read its own source (snapshots, grep the source,
  docstring checks) was exposed the same way.

  The mutated expression's text is now spliced into the original source,
  in parentheses unless it is a literal, and padded so every later line
  keeps its number. Every other line, comment and quote stays as written.
  A splice that does not parse back to the mutated program is never used:
  that mutant falls back to the whole-module rendering. All 4,188 mutants
  of aramid's own source are the same programs as before, each keeps its
  file's line count, and none fell back (measured on Python 3.14). Mutant
  identity, the op set and their order are unchanged, so recorded
  survivors keep their ids.

- **`aramid doctor`'s "no test suite detected" warning now lists every kind
  of suite aramid detects.** Since 0.2.0 it said that aramid "recognizes
  only pytest (test_*.py, *_test.py, conftest.py) and an npm `test` script;
  cargo and go suites are not detected". aramid has detected cargo (a `.rs`
  file in a `tests/` directory) and go (a `*_test.go` file) since 0.2.0 too,
  and the gate's own notice already said so, so a Rust or Go user was told
  that adding test files would not help. The warning still appears in
  exactly the same repos, since doctor decides with the same detection; only
  its explanation changes. Its list of what aramid detects now matches the
  gate's notice word for word, including the gap that remains: a Rust crate
  whose tests are all inline `#[cfg(test)]`. A test keeps the two in step.

## [0.20.12] — 2026-11-08

Nothing `aramid init` writes changed in this release, so there is no need
to re-run it.

### Added

- **`aramid doctor` says when one of aramid's git hooks is out of date.** It
  compares each of aramid's own hooks in their own slots (pre-commit,
  pre-push and the post-commit triage hook) with what the installed aramid
  writes for it, from the repo's own `[hooks].pre_push_match_ci` and the
  hook's own interpreter, and names each one that differs (`hooks: aramid's
  pre-push shim in <dir> is STALE (differs from what aramid X.Y.Z writes)`),
  with `aramid init .` as the remedy. It is a warning:
  doctor's exit code is unchanged, and doctor never rewrites a hook. The one
  exception exits 2: a hook that starts aramid with `python -m aramid` but
  without `-P`, which doctor names as running aramid WITHOUT -P. Hooks run
  from the repository root, so without `-P` an `aramid.py` there would run in
  the gate's place. Every release since 0.1.0 writes `-P`, so only a hook
  from before the first release, or one edited by hand, is affected. A stale
  hook relocated behind another tool's already exited 2. Until
  now only a hook relocated behind another tool's was checked, so a repo
  that skipped a release's "re-run `aramid init`" kept the old hook with no
  notice; on 0.20.11 that is a pre-push hook that does not pass the remote's
  name. A hook git copied in from the template directory
  (`aramid hooks install`) is current when it matches the current template.

### Fixed

- **Acknowledging a fleet-defect notice no longer silences that defect for
  good.** A `fleet-defect` notice clears when the defect is gone from the
  repo's latest gate row, and only a cleared notice is ever posted again.
  But only notices still pending were cleared, so one acknowledged with
  `aramid notices ack` never cleared: the same defect on the same repo could
  go away and come back and raise no notice again. Now an acknowledged
  notice clears like a pending one once the defect is gone from the latest
  row, and the defect coming back posts it again, under the same id. While
  the defect is still on the latest row the acknowledgement holds and
  nothing is posted again, as before. On graphite, the mutation notice
  acknowledged on 2026-11-03 stayed uncleared although graphite's fleet rows
  carried no defect from 2026-11-05 through 2026-11-08. A notice
  acknowledged before this release clears on the first drain after it that
  finds the defect gone from the repo's latest row. One case is left as it
  was: a defect that went away and came back while its notice was
  acknowledged, and is on the latest row now, stays silent until it next
  goes away, because the clear is judged on the latest row only.
- **Mutation testing no longer stands down for good over occasional slow
  baselines.** The give-up `mutation giving up: <suite> does not fit the Ns
  baseline budget after 3 attempts` counted every baseline timeout in the
  repository's history, so three timeouts weeks apart stopped mutation
  testing permanently, even with green baselines between them. On graphite,
  timeouts on 10-17, 10-28 and 10-29, with 22 green baselines between them,
  stood mutation down on 10-29, and every graphite fleet row for the next
  week (79 of them) was red on `consumers_healthy`. Now only timeouts since the
  consumer's last baseline that finished green count. The same applies to
  `baseline command not found` and to the JavaScript consumer's timeout
  give-up. Nothing else resets the count: not a give-up, not an item with
  nothing to test, not a red baseline, and not another consumer's run. So
  three timeouts with no green baseline between them still stand down
  across new commits and new queue items, as before. A repo stood down this
  way resumes the next time a drain has Python for mutation to test, if a
  green baseline followed its earlier timeouts; otherwise raise
  `baseline_timeout_s` as before. js_mutation now
  records `baseline_s`, the baseline's measured time, as mutation already
  did; `aramid ledger consumers --json` shows it under `extra`.

## [0.20.11] — 2026-11-02

### Added

- **A failed reviewer call says why.** Each llm-review attempt (served,
  cascade and audit) and each refute keeps a `detail`: the HTTP status or exit
  code, then one line of what the provider said, 200 characters at most. The
  provider keys in the environment, and the secret shapes the review packet
  masks, are masked before the line is cut. codex's reason is read from its
  JSON events first, then stderr; claude's from an envelope that says
  `is_error`, never from one that holds a review. When every arm fails, the
  degraded note names each provider with its status or code
  (`all providers unavailable -- ollama-cloud: HTTP 410; codex-cli: exit 1`),
  which `aramid status` shows; the line itself is in
  `aramid ledger consumers --consumer llm-review --json`. Only the head goes
  in the note: `status` reads the note for "giving up" and the no-work marks,
  and what a provider printed must not be able to say either. Until now each
  failure was a bare `error`, which is how two retired models read as a
  four-day outage. openrouter keeps an HTTP error's status as well; its error
  code is unchanged.

### Fixed

- **An amended commit is drained as amended.** When a queued commit was
  amended (or rebased, or reset away) before the drain, the drain still
  consumed the old commit: the replacement's triage often scored under
  `min_score`, because the old commit's triage had already counted its paths
  as seen, so it was never queued and never merged into the item. Mutation,
  review and fuzz then ran on code that no branch contained, and the commit
  on the branch went unchecked. Seen in this repo on 2026-11-01: a 38-minute
  mutation run on the pre-amend commit. The drain now checks, before taking
  an item, whether any branch, tag or remote-tracking branch still contains
  its head. If none does, it drains the tip of the one local branch whose
  own reflog recorded the head -- where the amend, rebase or reset left the
  work -- keeps the item's base, and records why (`rewritten: <sha> is on no
  branch or tag; drained at <branch>`). It does not take HEAD: an amend
  followed by a checkout of another branch would drain the wrong range, or
  an empty one. Nor does it take a branch whose tip is at or behind the
  item's base: a reset back to the base, with the work re-committed on a new
  branch, leaves that branch holding nothing the item queued. Of several
  branches, the one with commits past the base is taken. When no branch
  qualifies, or several do, the item is drained as queued, as before, with
  a reason saying so. HEAD's own
  reflog and remote-tracking reflogs are not read, so an amend followed by a
  force-push still has one answer. A queued commit still on a branch is
  drained where it is, even with HEAD on another branch, and when git
  cannot say the item is left alone.
- **The shipped reviewer models answer again.** Two of the three default
  `[[llm.ladder]]` models had retired: Ollama answers `deepseek-v4-flash` with
  HTTP 410 ("retired on September 25, 2026"), and `gpt-5.5` is absent from
  codex 0.166.0's model catalog on a ChatGPT login (exit 1). Each failure was
  recorded as a bare `error` (see Added), so when the claude arm failed as well (its
  cause unknown; it answers again) every one of aramid's own drains from
  2026-10-26 read "all providers unavailable". The defaults are now
  `minimax-m3.1-flash` (ollama-cloud), `gpt-6.1-sol` (codex-cli) and
  `claude-opus-5-5` (claude-cli, pinned in place of the `opus` alias); each
  answered through 0.20.10's own command line on 2026-10-30. A ladder you set
  in `~/.aramid/config.toml` or `aramid.toml` replaces the shipped one whole,
  so it is unaffected.
- **A reviewer call is never started with a timeout it cannot keep.**
  `[llm].call_timeout_s = inf` is valid TOML and loaded as it stood. Given it,
  or a number as large as `1e300`, the claude-cli and codex-cli providers
  started the CLI and raised OverflowError 0.02 s later, without stopping it:
  the CLI ran on with nothing reading its answer (measured 2026-10-30 with a
  stand-in child). ollama-cloud raised the same error. Found by aramid's own
  fuzz drain on 2026-10-30. Every provider now refuses a timeout that is not
  a number, or is not above 0 and at most 86400 seconds, before it starts or
  sends anything; the attempt is an `error` whose `detail` begins
  `bad timeout`, and the ladder moves on. A config layer that sets
  `call_timeout_s` outside that range is named on stderr and by `doctor`, as
  any other config problem is; the value is still loaded as written, so it
  is the providers that refuse it.
- **A registered repo that has left the disk is named, rows or none.** Two
  scratch repos registered on 2026-10-21 each wrote one fleet row and were
  then deleted with their temp directory. Every scheduled drain from then on
  exited 2, skipping both, and said so only on the stderr the scheduled task
  discards. `aramid fleet` listed both as all `ok`, the verdict called them
  `stale (9.3d)`, and while such a repo's rows are fresh it counted as green
  and could hold a streak. The `missing path: <name> (aramid fleet
  deregister <name>)` reason, which was given only to a vanished repo that had
  never recorded a row, now covers one with rows as well. It also appears in
  the readiness line `aramid status` and the hooks print (FN-1's own case
  read `no rows:` there), and `aramid fleet` shows `(missing path)` in place of
  the old cells. Such a repo is never counted green and holds no streak, so
  the verdict stays insufficient-data until it is deregistered. `aramid
  drain --dry-run` now exits 2 when it cannot probe a repo, as the drain
  does; it returned 0 after skipping both.
- **A finding is cleared as gone only when what the push certifies has lost
  it and no other branch still carries it (FN-58, channel round 325).** Four
  resolvers judged that a file, a quoted line or a mutated line had gone by
  looking at the wrong thing: `file_departed` (red-proof, tdd and mutation
  rows) and the departed check for runner rows looked at the working tree,
  `evidence_gone` (llm-review) at HEAD, and `line_departed` at the pushed
  revisions but at no other branch. So pushing a sibling branch wrote
  `fixed` on every row raised on the other, unmerged branch; for runner rows
  such as gitleaks's, merely committing on the sibling did. Pushing a branch
  from a checkout of another did the same to all but the mutated-line rows
  of the pushed branch. All four now read committed content at the
  revisions the push certifies (HEAD at pre-commit), never the disk, and
  keep a row open while a branch whose own commits carry the content still
  holds it; a copy a branch merely inherited from shared history (a merged
  branch kept, a dependabot branch) does not count. A branch's own commits
  are told apart against the remote default branch as the push leaves it
  (the branch `<remote>/HEAD` names, or the commit the push hands it), so
  pushing a branch cut from another, unmerged one does not clear the other's
  rows. Content that default branch still holds keeps its rows open whatever
  branch is pushed: a branch that drops it fixes nothing the default branch
  ships yet, and pushing one no longer clears the rows raised on it.
  The remote-tracking refs a fast-forward replaces are left out; a
  force-push's old commit still counts until the force-push lands, since the
  server may refuse it. A file deleted, or a line edited, and not committed
  no longer clears anything. A file no certified revision tracks keeps its
  rows open while the working tree still has the content, and a path inside
  a submodule is never cleared.
- **The pre-push hook tells the gate which remote it pushes to.** git hands
  a pre-push hook the remote's name as its first argument; the shim
  `aramid init` writes, and the global template shim, now pass it on as
  `ARAMID_PUSH_REMOTE`, and the gate above judges against that remote's
  default branch and replaces that remote's tracking refs. A hook written
  by an earlier aramid does not pass it: the gate then guesses origin (else
  the only remote with a default branch), so a push to another remote is
  read as a push to origin and origin's tracking ref for the branch is left
  out. Re-run `aramid init` to regenerate the hook; until you do, `aramid
  doctor` reports a relocated pre-push shim (one another tool's hook runs)
  as stale. The pre-commit shim is unchanged.
- **Where the gate above stays open longer, and where it does not.** With
  no remote HEAD at all (a remote added by hand whose HEAD was never fetched
  or set; `git remote set-head origin --auto` sets one), each pushed
  revision stands in for the default branch, and a stacked branch's push
  still clears its parent's rows. A remote the push goes to that has no
  HEAD is judged against origin's default branch as it stands. A remote
  HEAD left naming an old branch (after a master-to-main rename) keeps rows
  open until it is set again; at pre-commit the default branch is the
  remote's as it stands, so content a local commit on main drops, and what
  unpushed merges on main brought, keep their rows open until main is
  pushed; and an orphan branch (a gh-pages) that holds the same path keeps
  its rows open while it exists. Rows the old rule cleared are not reopened
  by this release; a run that detects them again reopens them, as before.
  Content absent from everything certified costs up to two git processes,
  plus one per pushed branch, to find the default branch, one `ls-tree` of
  it, then one `ls-tree` and one merge base per unmerged branch tip, in each
  resolver that meets it.
- **A secret on a line a commit or push leaves alone keeps its finding
  open.** The commit and push secret scans read a patch: `gitleaks git
  --staged` and `gitleaks git --log-opts <range>` report only the lines
  added. So a secret elsewhere in a file the change touched went unreported,
  and the gate wrote its open finding `fixed` while the secret was still in
  the file (measured on 0.20.10, and on the commit before this fix in both
  scan modes, for gitleaks's own findings and for the `gitleaks-inline`
  findings of a hit that a `gitleaks:allow` comment, a `.gitleaksignore`
  entry or the repo's `.gitleaks.toml` hid). Such a finding now closes only
  when a scan of those files whole, as committed (the staged content at
  pre-commit, each revision the push certifies at pre-push, never the working
  tree), no longer finds it; one it still finds stays open and blocks
  nothing, as before. That scan runs only when such a finding exists. If it
  cannot run, or its second pass is skipped for lack of budget, the findings
  it could not vouch for stay open, and gitleaks is not reported degraded.
  Findings the old rule closed are not reopened by this release; `aramid
  check --all` reopens one whose secret is still there.
- **`scripts/promote_live.py` says when `gh` failed, instead of calling the
  release unpublished.** Promoting 0.20.10 from a shell with `gh` but no
  `git` on PATH, `gh release view` exited 1 ("unable to find git executable
  in PATH") and the script refused with "no sha256 ... cut and publish the
  release first" for a release that was published; with no `gh` on PATH it
  stopped on a traceback. Both now refuse (exit 3) naming the gh failure and
  gh's own last line. A release that really has no digest for the wheel is
  refused as before.

## [0.20.10] — 2026-10-24

### Security

- **The agent hook reads a PowerShell command by PowerShell's rules
  (FN-45).** It read every command as a POSIX shell cuts it up. In
  PowerShell that let a `--no-verify` through after a string that ends in a
  backslash (`-m "C:\src\"`), after an escaped quote, behind a `<# #>`
  comment, inside a here-string, after a value in front of the subcommand
  (`git $u.y commit -n`), and up to a NUL (``--no-verify`0``). It also
  warned about proper closes such as
  ``--reason "see `"issue #12`" now" --red-proof``. Claude Code names the
  tool that makes a call. A PowerShell call is now cut into the words
  PowerShell hands the program, and a Bash call is read by POSIX rules
  alone. A call from a tool the hook does not know is still read as before.
- **A program name written with a quote or a backslash in it is seen
  (FN-50).** `g"i"t commit --no-verify` runs git in bash and was not
  answered: a cheap test in front of the reader looked for the letters `git`
  in the text as written. The test now takes the quotes, the backslash and a
  line end out first, so the name is found however it is spelled. This also
  covers a call from a tool the hook does not name.
- **bash's ANSI-C quoting, `$'...'`, is read as bash makes it (FN-55).**
  `$'\x67it' commit -n` and `git commit $'--no-verify'` commit in bash, and
  the hook let them through, as it did `bash -c $'git commit -n'`. Each
  escape is now read the way Git Bash was measured to read it, a `\0` that
  cuts the rest of the quote off included (`$'--no-verify\0x'`), so these are
  refused. A reason written `--reason $'it\'s' --red-proof` no longer draws a
  warning.
- **bash's locale quoting, `$"..."`, is read too (FN-55).** `$"git" commit -n`
  and `git commit $"--no-verify"` commit in bash, and the hook let them
  through, as it did `c$"m"d //c 'g^it commit -n'`. With no translation
  installed bash hands on what `"..."` would, as Git Bash was measured, and
  that is how it is read now. A string bash translates is not read.
- **A command piped into cmd is read (FN-55).** `echo 'git commit -n' | cmd`
  commits, from Git Bash and from PowerShell, and the hook let it through.
  cmd reads its input a line at a time unless it is handed a `/c` or `/r`
  switch, and each line is now read as cmd reads a `/c` string. Git Bash
  makes a lone `/c` a path, and cmd then reads its input; that is read too. A
  last line with no line end, which cmd does not run, is read all the same.
- **A PowerShell pipe of several items is read a line per item (FN-55).**
  `'echo a','git commit -n' | cmd` commits, and so does the same list piped
  into `bash` or `pwsh -`: PowerShell sends each item as a line of its own,
  as it was measured to. The hook let a list, an `echo` of several words and
  a `( )` or `@( )` of them through; each is now read a line per item, an
  echo's word that is not quoted and a list inside its argument
  (`echo x,'git commit -n'`) included, and so is a lone comma in front of a
  string (`,'git commit -n' | bash`). Not read: a group that also runs a
  command, and what a `$( )` sends.
- **A word that starts with `$` in front of git's subcommand is stepped
  over.** `git $(true) commit -n` commits, and in a Bash or PowerShell call
  it is now refused (finding 4ce6a085).
- **The `codex-cli` reviewer is started with no tools, none of your codex
  setup and no web search, and a reply that came after a tool ran is thrown
  away (FN-49).** It reads the same packet as `claude-cli`, and the ladder
  moves to it whenever `claude-cli` is unavailable. Measured with one real
  call on codex 0.162.0: under `--sandbox read-only` it read a file outside
  its directory through its shell (the sandbox stops writes, not reads), it
  had a web tool, and it carried your codex skills and instructions. It is
  now started with `--ignore-user-config`, `--ignore-rules`, `--ephemeral`,
  one `--disable` for each feature that hands it a tool (the shell, image
  viewing, apps and plugins, image generation, the browsers, computer use,
  sub-agents, hooks, the offers to install tools) and
  `-c web_search=disabled`, in an empty temporary directory of its own.
  Measured again with a second real call: one item in its stream, the
  reply; the file not read; 16,224 tokens in where the first call took
  51,126.

  codex accepts `--disable unified_exec` and leaves it on, so a switch can
  be taken and not applied. The provider therefore also reads codex's event
  stream: any item but a reply, reasoning, a plan or an error means a tool
  ran, and the reply is thrown away with one line on stderr. A `codex` that
  does not take the command line is not run without it: one line on stderr,
  counted as unavailable, and the ladder moves on. **If your codex is too
  old for these options, `codex-cli` reviews stop until you upgrade it.**
- **A relative `PATH` entry never supplies one of aramid's own tools, and
  `aramid doctor` names every relative entry (FN-48).** aramid runs in the
  repo it is judging, so an entry such as `bin`, `./bin` or `.` names a
  directory of that repo. Measured on 0.20.9: with a relative `bin` first on
  `PATH` every lookup took the repo's file, and with it last `gitleaks` still
  did, because aramid keeps gitleaks in its own tools directory and asks
  `PATH` first. Now a tool in `~/.aramid/tools`, and ruff, semgrep and
  pip-audit where the scripts directory holds them, are looked for on the
  absolute entries of `PATH` only, then in aramid's own directories. For
  these tools this narrows 0.20.8's rule that `.` on `PATH` is your own
  choice. Other programs (python, pytest, git, a provider CLI) are found as
  before, and an absolute entry inside the repo, such as an activated venv,
  is left alone. `aramid doctor` prints a `WARN PATH` row for each relative
  entry, and its exit code does not change.
- **`GITLEAKS_CONFIG` and `GITLEAKS_CONFIG_TOML` no longer reach gitleaks
  (FN-53).** gitleaks reads its config from either one before the repo's own
  file. Measured on 0.20.9: either, naming a config with rules of its own,
  hid a secret from every scan mode while the gate reported a clean scan,
  and the agent hook let `GITLEAKS_CONFIG=... git commit` through. aramid now
  starts gitleaks without both; a repo's own `.gitleaks.toml` still applies.
  **If you set either variable to give gitleaks rules of your own, put them
  in the repo's `.gitleaks.toml` instead.**
- **A secret the repo's `.gitleaksignore` or `.gitleaks.toml` hides is
  reported (FN-40).** gitleaks honours both files on its own, untracked as
  well as tracked. Measured on 0.20.9, either one hid a secret from the
  commit and push scans with nothing reported, and a `.gitleaks.toml`
  without `useDefault` replaced every rule. When the repo root holds either
  file, gitleaks now runs once more, with only its own rules, from a
  directory that holds neither, and each hit only that run finds is a `WARN`
  `gitleaks-inline` finding naming the file, as for a `gitleaks:allow`
  comment. Nothing new blocks, and both files keep working.
- **A git message during the secret scan fails the scan instead of passing
  it (FN-56).** gitleaks drops its commit or push scan whenever its git run
  writes something to stderr that gitleaks does not expect, then reports no
  leaks and exits 0. Measured with gitleaks 8.30.1 through the runner as it
  stood before this change: a pushed range whose base did not resolve, a
  blob missing from the object store, a warning that a ref name is
  ambiguous, `GIT_TRACE=1` in the environment, and a broken ref under
  `init`'s history scan each hid a secret while the scan read clean. aramid
  now checks before the scan that the range resolves and that the index git
  named exists, and reads gitleaks' log after it. Either failure lists
  gitleaks as degraded (`crashed (exit 0)`, with the cause in its log under
  `.aramid/logs/`), which refuses a push; a commit still goes through, as
  for any degraded tool. **If you set `GIT_TRACE` to debug git, unset it
  before you push.**
- **A PowerShell call nested too deep for the agent hook to read is
  refused.** The hook's PowerShell reader stops at forty
  groups one within another, and the call went through unread, while
  PowerShell runs the command thousands of groups deep: `git commit
  --no-verify` wrapped 41 deep was let through, 39 deep refused. Such a call
  is now refused, or answered with an advisory while the agent surface is
  not armed, whatever it names: no real command nests that deep, and a
  name built when the call runs (`& ("g" + "it")` is git) is out of any
  reading's reach. An open quote or comment, which PowerShell runs none
  of, is read as before.
- **A git command handed to another shell as a string is read (FN-55).**
  `bash -c "git commit --no-verify"`, the same with `sh` or `zsh`, and
  `pwsh -c "..."` or `powershell -Command "..."` went through unread,
  from a Bash call and from a PowerShell call. The string is now read by
  the rules of the shell it is handed to, as a command of its own: bash's
  options in front of `-c` (`-lc`, `-o pipefail`), any start of
  PowerShell's `-Command`, and the words after it joined into one
  command, each as measured with real shells and real git. pwsh and
  Windows PowerShell also take an en dash, an em dash or a horizontal bar
  for the dash of their own switches, one or two of a kind (`pwsh –Command
  'git commit -n'` commits), and these are read too. What pwsh runs nothing
  for is no longer read as a switch: more dashes (`---Command`), two kinds
  (`–-Command`, `/-c`), and in front of standard input a lone `--` or `/`,
  where only a lone `-` reads it. A command
  handed on through more than eight shells is refused. Not read: an
  encoded command, and an argument the string is given when it runs.
  In a call from a tool the hook does not know, a string handed on, and a
  command piped into a shell, are read as Git Bash would hand them on and
  as PowerShell would: they were read the Git Bash way alone, so
  `'git commit -n' | bash` from such a tool went through.
- **A program a PowerShell call starts with `Start-Process` is read
  (FN-55).** `Start-Process git -ArgumentList 'commit -n'`, and the same
  with `saps` or `start`, a list of arguments, `-FilePath`, or the
  parameters in any order, went through unread. Measured with PowerShell 7
  and real git: Start-Process binds its named parameters first and then the
  program and its arguments, joins a list of arguments with single spaces
  and quotes none of them, and the program reads that one line by its own
  rules, git by the C runtime's. The hook now reads the line so, and a
  shell started this way (`Start-Process cmd '/c git commit -n'`) as one
  handed a string. A POSIX shell's line is read as Git Bash's runtime makes
  its words, measured word by word (a backslash outside quotes stays, and a
  quote after it still opens: `Start-Process bash '-c \''git commit -n'''`
  commits), and the POSIX way as well. The cmdlet's name and the program's
  are read as PowerShell builds them (`& "St`u{61}rt-Process" git 'commit
  -n'`, `saps "g`u{69}t" 'commit -n'`), and so is a call from a tool that
  names no shell. A parameter's dash is read as PowerShell takes it: `-`,
  an en dash, an em dash or a horizontal bar (`Start-Process –ArgumentList
  'commit -n' git` commits). Not read: a program or an argument that comes
  from a variable or an expression (`Start-Process git $a`). A call that starts
  nothing, such as one with a parameter PowerShell does not know, or
  `-WhatIf:$true`, is read as if it ran.

  A string handed to `cmd /c` is read as well (`/k` and `/r` too, in any
  case, with `/d`, `/s` or `/v:on` in front, and `cmd //c` from Git Bash).
  It is read in the steps that run it, each as measured with the real
  cmd.exe and real git. Git Bash or PowerShell builds one command line for
  cmd from the words of the command, and it is not a join with a space:
  `cmd /c git commit -m 'a & b' -n` is a bypass that a join misses, and
  `cmd /c git commit -m 'x & git push --no-verify'` is none that a join
  flags. cmd scans that line for its switch, reads the string (quotes,
  carets, `&` `&&` `||` `|`, parentheses, redirections, `rem` and labels, a
  line that ends at a newline), and git reads what is left by the C
  runtime's rules. Not read: a name cmd puts together from `%VAR%`, a `;`,
  `,`, `=` or `@` that cmd skips after an `if` or a `do`, and `for /f`. A lone `/c` from Git Bash, which Git Bash
  makes a path so that cmd runs nothing, is read as the switch.

### Fixed

- **A path with brackets in its name, such as `app/[id]/page.test.ts`, names
  that file alone (FN-42).** aramid handed git repo paths unmarked, and git
  read `[id]` as a pattern that also matches `app/i/page.test.ts`. Measured
  with git 2.53: the newest commit to touch a file could be a sibling's, a
  review packet scoped to the files the filter kept could carry a sibling it
  had dropped, and an untracked file could read as tracked, so aramid took
  its text as empty. Every path aramid hands git is now marked literal. The
  tracked-file check also ends its options with `--`, so an untracked file
  named `-x.py` is no longer read as `git ls-files`' `-x` option. A git run
  with `--literal-pathspecs` passes `GIT_LITERAL_PATHSPECS` to the hooks it
  starts, and with it set a marked path names nothing, so aramid leaves that
  variable out of its own git calls. A read of a file at a revision
  (`git show <rev>:<path>`) now ends with `--` as well: for an untracked
  `lib/[ab]/u.ts`, git read the whole spec as a pattern and answered with a
  commit's text in place of the file's, or read a missing file as an empty
  one (git 2.53 here, and 2.55 in CI).
- **A finding for a suppression entry with no reason clears once the entry
  has one, or is removed (FN-39).** aramid reports such an entry in
  `.aramid-suppressions.toml` as a finding of its own (`tool = "aramid"`,
  rule `suppression-without-reason`). Nothing ever resolved it: a finding
  clears through the runner that reported it, and no runner is `aramid`.
  Measured through the gate: still open after the entry gained a reason, and
  after the file was deleted. Each gate run now resolves it
  (`reasonless_entry_gone`) once the file no longer reports it, and `aramid
  resolvers` grades the new resolver.
- **The notice for a js project below the repository root gives advice that
  works (FN-52).** It said to onboard the folder with `aramid init <dir>`,
  and `init` run on a folder inside a repo re-runs the root's init: it
  reported done and changed nothing. It now says that the commit and push
  hooks, which run from the root, never check that folder, and to run
  `aramid check --gate pre-push --all` from it by hand. Running the js gates
  in such folders from the hooks is not part of this change. `aramid init
  --help` now describes `--discover`. Reported by a consumer on 0.20.8.
- **Installed after a tool that already manages `post-commit`, such as
  graphite, aramid's post-commit triage is installed (FN-57).** aramid
  refuses to chain another tool's managed hook, which would run both tools'
  gates twice, so with graphite installed first its triage was installed
  nowhere. `aramid init` printed `hooks armed: NO` and exited 0, and `aramid
  doctor` said to run `aramid init .`, which changed nothing. When the other
  tool's hook names exactly one file beside it (graphite's names
  `post-commit.local`, and runs it), aramid now puts its triage there, so the
  end state is the same whichever tool came first; `aramid uninstall` removes
  it again. aramid takes that name from the hook's text, from its lines
  that are not comments (a comment line is one whose first character other
  than a space or a tab is `#`), and does not check that the hook runs it:
  a name in an `echo`, a trailing comment or a branch that never runs still
  counts.
  A pre-commit or pre-push gate is never put in another tool's chain: a
  trampoline may run that file and ignore its exit, as graphite's runs
  `post-commit.local` (`|| true`), and a gate there would never block.
  When aramid cannot install a hook, `init` exits 3, and `doctor`
  names what does work: for post-commit, install aramid before the other
  tool (move its hook aside, run `aramid init .`, then re-run its
  installer). Reported by a consumer on 0.20.9 (channel round 322).
  **If `aramid init` printed `hooks armed: NO` in a repo where another tool
  manages `post-commit`, re-run `aramid init .` after upgrading.**
- **A pre-commit or pre-push gate that another tool's hook runs is called
  armed, but its blocking unconfirmed.** When another managing tool holds a
  gate's slot and runs aramid's shim from a file beside it, the hook
  install, `aramid init` and `aramid doctor` called the gate armed, whatever
  that tool's hook does with the gate's exit. aramid does not read the
  other tool's hook (graphite runs its `post-commit.local` with `|| true`),
  so each now says the gate runs there with its blocking unconfirmed and
  names the hook to check: `init` prints a warning and `hooks armed: yes,
  blocking unconfirmed`, `doctor` a note. A warning: no exit code changes.
  The post-commit triage, which blocks nothing, is unchanged.

## [0.20.9] — 2026-10-12

### Fixed

- **A recorded mutation survivor gets a re-test it can count on (FN-43).**
  Two ways a survivor whose killing test already existed was never closed,
  both reproduced in a scratch repo before the fix:
  - *The clock.* A survivor id is its mutation's kind and its line's
    content, so it names every such mutant on that line and on every line
    like it, and a claim needs every occurrence killed, each kill confirmed
    by a full-suite run. `wall_budget_s` covers the whole item from before
    the baseline, so a survivor with three occurrences could fit the item's slots and not its
    clock: every drain killed two, stopped before the third, threw both kills
    away and claimed nothing (this repo's 4307f4ee, about 47 minutes a drain
    at 2500 s). The kills a cut re-test gets are now kept on the consumer
    row (`retest_partial`), keyed on the head and the configured suite, and
    the next re-test under the same key runs only what is left and claims
    when every occurrence has a kill.
  - *The open survivor nobody names.* An item that changed a test re-tests
    every recorded survivor in its last pass, on what its own mutants left,
    and the drain's empty-queue item re-tested `pending_retest` rows only. A
    push that changes source and tests together could spend the budget first,
    and the open row then waited for a quieter push. What such an item does
    not settle is now owed (`retest_owed` on its row), and the empty-queue
    item re-tests the owed rows too, open ones included, until each has a
    verdict.
- **A re-test the wall clock cut between occurrences says so.** It set only
  `truncated`, and in the last pass `retest_truncated` stayed false, so the
  note read "re-tested 1 of 1 open survivor(s), 0 killed" -- a finished
  re-test that killed nothing -- when two of three had died and the third
  never ran. It now sets `retest_truncated`, and the note names what was kept.
- **A survivor skipped for want of slots is told apart from one too big for
  them.** "occurrences exceed the remaining re-test budget" was said of a
  one-occurrence survivor behind a range that had used every slot. The note
  now reads `no re-test slot was left for them` or `more occurrences than the
  re-test slots left`.

## [0.20.8] — 2026-10-11

### Added

- **An LLM finding that is fixed, though its quoted line never changed, can
  be closed on evidence (FN-36).** An `llm-review` finding closes by itself
  when the line it quotes leaves the file. A fix that guards the path to that
  line, or lands in a caller, leaves the quote where it was, and the finding
  stayed open for good. The only exit was `aramid override`, which records an
  accepted risk, refuses a confirmed critical, and is never re-opened. Now:

  ```
  aramid ledger resolve <id> --fixed <commit> --test "<command>" --reason "..." [--red-proof]
  ```

  It is a second mode of the existing `ledger resolve`; `--out-of-scope`
  works as before. It takes one id, and records the close only when the
  finding is an open `llm-review` finding, the commit is in HEAD's history
  and was not already there when the finding was raised, no tracked file has
  uncommitted changes, and the test command exits 0 from the repo root.
  `--test` is one string, split like a string `[tests].command`; each run is
  bounded by `[tests].timeout_s`.

  `--red-proof` adds two runs in a throwaway worktree of HEAD: a control,
  which must pass there, and one with the commit backed out (`git revert
  --no-commit`; later commits stay), which must fail. The commit's test
  files, the files it added and any file the command names are kept as at
  HEAD. It is refused when the commit changes no existing source file, when
  the control fails, and when the test passes or does not finish without the
  fix. The repo's git hooks run when a worktree is made, before the first
  run in it, and not between the two runs, so nothing but the back-out
  separates them. **A confirmed critical closes only with `--red-proof`.**

  An old fix often cannot be backed out of HEAD: git backs out the whole
  commit, so a later change that overlaps it anywhere outside the kept
  files, a `CHANGELOG` included, stops the back-out. Red is then shown where
  the fix was made, in a second worktree checked out at the commit: the
  files the command names are brought in as HEAD has them and the command
  must pass (the control); the files that would have been backed out are put
  back as the commit's parent has them and it must fail. That is a different
  claim, "the test caught the bug as the code stood when the fix was made",
  and the event, the printed line and `ledger show` each say which one was
  shown. Either one closes a confirmed critical. If the test at HEAD does
  not run against the older code, the close is refused and the file in
  conflict is named. The test then runs four times in all, not three, each
  bounded by `[tests].timeout_s`. Tried on this repo's own month-old case,
  231 commits behind HEAD with four files in conflict: it closed. The user
  guide lists the three things red proof cannot tell.

  The close writes `fixed`, with the commit, the command, the HEAD it passed
  at, the reason and the red proof on the event, so a later review that
  raises the finding again re-opens it. `ledger show <id>` prints that
  evidence under the event, and says `red proof: not run` when there was
  none. `ledger filter --json` gains a `resolved_by` key on every row: the
  resolver a resolved row's last resolution names (`evidenced_close` for
  this command), `null` otherwise. Adding a key does not change
  `schema_version`.

  Three refusal messages changed with it. `ledger resolve` without either
  mode now names both. `resolve --out-of-scope` and `mark-unreachable` on a
  producer finding no longer say "never by hand", and both point an
  `llm-review` finding at `--fixed`.

- **The close through MCP: `aramid_ledger_resolve` (FN-36).** An eleventh
  MCP tool, with `id`, `commit`, `tests` and `reason`, all required. It
  takes test selectors and never a command: a `--test` argument through MCP
  would have aramid's server run whatever its caller names. The command is
  the new `[tests].select_command`, read from the `aramid.toml` that HEAD
  holds and from nowhere else (not an uncommitted edit, not
  `~/.aramid/config.toml`), with the selectors appended:

  ```toml
  [tests]
  select_command = "python -m pytest -q"   # or "npx vitest run"
  ```

  A selector is a test file HEAD holds (under `tests/` or `__tests__/`, or
  named `test_*.py`, `*_test.py`, `*.test.*`, `*.spec.*`); when the declared
  command is pytest it may go on with `::` and a test in that file. It is
  made of ASCII letters, digits and `_ . / [ ] : @ + -`, and does not start
  with `-`: on Windows `npx` starts through cmd.exe, which reads `&`, `|`,
  `%` and quotes in an argument as syntax. A repo that has committed no
  `select_command` is refused, and the refusal names the key. Nothing else
  reads the key: the gate still runs `[tests].command`.

  Every run of a close through MCP is in a clean checkout of HEAD, never
  in the working tree, and no git call of the close runs a hook of the
  repo. Whoever calls the tool may be able to write files in the
  repository and not to run a program, and a run in the working tree would
  load an untracked `conftest.py`, or a `pytest.py` beside the code, for
  them. So the run the command line makes first, at the repo root, is left
  out; red proof always runs, and its control is what shows the test
  passing at HEAD. The test runs twice, or three times at the fix commit.
  Uncommitted changes do not stop the close and are not tested. A program
  the declared command names by a path is started from the checkout when
  HEAD holds it, so it runs as committed, however the path is written:
  without the extension Windows adds to it, as a whole path into the
  repository, or through a directory that is a link. Where the checkout
  has no file of its own for a program HEAD holds, the close is refused.
  Nothing of the working tree is run in its place: not its copy of that
  file, and not another file there that the same name would start (an
  untracked `tools/run.bat` beside a committed `tools/run.cmd`). The
  event records `"via": "mcp"`.

  The tool is not a sandbox. What is installed is used as it stands and is
  not checked, and part of it lies in the repository's own directory:
  `node_modules` is linked into the checkout, and a program the declared
  command names by a path HEAD does not hold (a virtualenv, a tool git
  ignores, the output of a build) is the one in the repo. No commit holds
  these, so whoever can write files there can still have code run by the
  tool. Whoever can write files under `.git` is not held at all: they can
  write the commit HEAD names. Give aramid's MCP tools only to an agent
  you would let run the repository's tests.

- **The agent hook asks for red proof on an agent's close (FN-36).** The
  `pre-tool-use` hook now also reads an `aramid ledger resolve` command
  line. `--fixed` without `--red-proof` gets a warning while the agent
  surface bakes and is rejected once `aramid arm --agent` is set, like a
  hook bypass. Flags are read as the command's parser reads them
  (`--fix`, `--fixed=<commit>`, `--red`), and the values of `--fixed`,
  `--test` and `--reason` are skipped, so text inside them is not a flag.
  aramid is recognised by the name of the file that is started, whatever
  the path or launcher. A person at a terminal is not touched.

  The rule looks for a flag that is missing, so the hook now cuts a command
  up as the shell does (see Fixed, below): a `--red-proof` on the next
  line, in a comment, behind `;` or `|`, inside `$( )` or standing where a
  redirection goes does not count, and a redirection, a comment sign in the
  middle of a word or a `$( )` cannot hide `--fixed`. Inside double quotes
  a backtick is read both ways, as PowerShell's escape and as a plain
  character, and either reading that holds a close without red proof is
  answered. What it does not see: a close made inside another program
  (`python -c`, `sh -c`), a command built when it runs (backticks, a
  variable, `eval`), aramid started by an unquoted Windows path, and
  whatever follows a quote that does not close by the POSIX rule (a
  PowerShell string that ends in a backslash reads as one). The user guide
  lists these under Agent surfaces.

  `ARAMID.md` gains a section, "Closing an LLM finding you fixed", and the
  tool in its MCP list. A repo's copy changes when `aramid init` is run
  again after upgrading.

### Security

- **aramid never takes a program from the repository it is judging (FN-46,
  FN-47).** A program named by a bare word is found by the system, and
  Windows looks in the current directory before `PATH`. aramid's current
  directory is the repo. So a `gitleaks.bat`, a `ruff.cmd` or a
  `python.cmd` in a repo's root was run in place of the tool, and a
  `git.exe`, a `taskkill.exe`, a `cmd.exe` or a `schtasks.exe` there in
  place of the system's own (measured). Committed, such a file stands
  in for the secret scanner, or for git itself, on the machine of everyone
  who runs the gate in that repo. On other systems an empty `PATH` entry did
  the same, and on every system a bare name was taken as a file of the
  current directory when one of that name lay there. Now:
  - a tool is looked for on `PATH`, in pip's script directories and in
    `~/.aramid/tools`, and nowhere else. The current directory counts only
    where `PATH` names it;
  - git and the system's programs are started by the absolute path they
    have: in System32 and then along `PATH` on Windows, along `PATH`
    elsewhere;
  - **what changes for you:** a `[tests].command` that names a file of the
    repo's root by a bare word (`command = ["runtests"]`) no longer finds
    it. Write `./runtests`. `aramid doctor` reports such a command and says
    so. A repo that has `.` on `PATH` keeps what it had.

  What a program aramid starts does when it starts programs of its own
  (git and its hooks, npm, your test suite) is that program's lookup, not
  aramid's.
- **The `claude-cli` reviewer is started with no tools, no MCP servers and
  none of your Claude Code setup (FN-41).** The reviewer reads a packet
  built from a diff, so part of its prompt is written by whoever wrote the
  commit. Until now `claude -p` was started with nothing held back, in the
  directory the drain was started in; on 2026-10-10 its process was seen
  with two MCP servers as children. It is now started with `--tools ""`,
  `--strict-mcp-config`, `--safe-mode`, `--restricted`,
  `--no-session-persistence` and `--permission-prompts none`, in an empty
  temporary directory of its own. Measured with two real calls on Claude
  Code 2.1.296, with a packet that asks for a tool: with the settings files
  still loaded the reviewer named one tool, switched on by a user setting;
  with `--restricted` added it had none. The subscription login still
  works.

  A `claude` that does not take these options is not run without them: the
  provider prints one line that quotes what the CLI said and counts as
  unavailable, so the ladder moves on. **If your Claude Code is older than
  the options, `claude-cli` reviews stop until you upgrade it.**
- **What aramid's MCP tools run, said plainly (FN-44).** The tools are not a
  sandbox. They do not hold a caller who can write files in the repository
  and cannot start a program, and they are not meant to (the operator's
  decision, 2026-10-11). `aramid_check` at `pre-push` or `all` runs the
  repository's test suite in the working tree: an untracked `conftest.py`
  is run (measured, and pinned by a test). `aramid_ledger_resolve` runs the
  committed tests in a clean checkout of `HEAD`, with what is installed in
  the repository (`node_modules`, a virtualenv). The checkout is what makes
  its proof a proof of what is committed; it is not a boundary. No tool
  changed what it does. The description of `aramid_check`, `ARAMID.md` and
  the guide now say it. **Give aramid's MCP tools only to an agent you
  would let run the repository's tests.**

### Fixed

- **On Windows a test command's program is found from the repo root
  without its extension.** `[tests].command = [".venv/Scripts/python", ...]`
  names `python.exe`, and `tools/run` names `run.cmd`. A program named by a
  relative path was anchored at the repo root only when a file had exactly
  that name. Such a name was looked up from the directory aramid was
  started in instead, which is the repo for a gate and need not be for the
  drain. The extensions of `PATHEXT` are tried now, in its order, after the
  name itself.
- **Red proof does not look for the test's program outside the repo.** A
  relative path in the command that names no file under the repo root is
  reported as missing. It was looked up from the directory aramid was
  started in.
- **The agent hook cuts a command up as the shell does.** Found while
  fixing the new close rule, and the git rules read the same way, so five
  things change for `git commit` and `git push` in an armed session:
  - a `#` in the middle of a word is no longer a comment: `git commit -m
    fix#12 --no-verify` was let through and is now refused;
  - a redirection no longer ends the command: `git commit -m x >/dev/null
    --no-verify` and `... 2>&1 --no-verify` were let through and are now
    refused, and so is a flag that follows `$( )`;
  - a newline ends a command: `git commit -m x` with `git push -n` on the
    next line was refused as a commit with `-n`, and is now let through
    (`push -n` is a dry run);
  - an operator character inside quotes is text: `git commit -m "|"
    --no-verify` was let through and is now refused;
  - a quote that never closes no longer lets the whole call through. bash
    runs a script line by line, so `git commit --no-verify` with an open
    quote on a later line was let through and is now refused; so is one in
    front of a heredoc whose text holds an apostrophe, and PowerShell's
    `git commit --no-verify -m "C:\src\"`. What follows the open quote
    is still not read.

## [0.20.7] — 2026-10-10

### Added

- **A tool's own marker that hides a BLOCK-tier hit is reported (FN-38).**
  aramid runs ruff, gitleaks and semgrep with the repo's own markers in
  force. A committed `# noqa: S105`, a ruff `per-file-ignores` entry, a
  `gitleaks:allow` comment or a `# nosemgrep` therefore removed a BLOCK
  finding with no `.aramid-suppressions.toml` entry, no reason and no ledger
  row. Each of the three now also asks what its markers hid, and reports
  every hidden hit that would have blocked as a WARN finding, rule
  `inline-suppressed-block`, under the tool's inline label: `ruff-inline`,
  `gitleaks-inline` or `semgrep-inline`. How each asks: ruff runs a second
  pass with `--isolated --ignore-noqa`, selecting the resolved BLOCK rules,
  over the files its first run examined; gitleaks runs a second pass with
  `--ignore-gitleaks-allow` on the same scan path; semgrep runs a second
  pass with `--disable-nosem` over the files its first run examined that
  mention `nosem`. Each keeps the hits its first run did not report. The
  marker still silences its own tool,
  so nothing that passed before fails now. The finding never blocks and the
  push ratchet never escalates it. Accept a marker with a reasoned
  `.aramid-suppressions.toml` entry for the finding's id; like any entry, it
  goes stale when the line changes. `aramid status` prints an `inline
  markers:` count. A marker on a WARN-tier rule reports nothing, and neither
  does a `# nosemgrep` while semgrep bakes, since neither hit would have
  blocked. **Day one:** every marker a repo already carries is reported on
  the first run after upgrading, as WARNs. aramid's own tree has 27, all
  ruff: 25 behind its `tests/**` `per-file-ignores` and 2 `# noqa`.
  **Output:** `tools_ran`, the run row's `tools` and `expected` gain the
  three labels. A second pass is a runner result of its own: if it fails, or
  the gate's budget is too short to start it, it is reported degraded under
  its label (exit 2, which `--strict` refuses), its open findings stay open,
  and the tool's own result is untouched. One still running a second before
  the budget runs out is abandoned rather than waited for, so the tool's own
  result is always returned in time to count. **Cost:** ruff and gitleaks
  each scan twice, inside the same gate budget; semgrep scans again only
  the files that mention `nosem`, and starts no second process when none
  does. A gitleaks
  too old to know `--ignore-gitleaks-allow` exits 126 on it, so
  `gitleaks-inline` reports `crashed (exit 126)`. Not covered: eslint and clippy
  markers, and gitleaks' file-level `.gitleaksignore` and `.gitleaks.toml`
  allowlist.

### Changed

- **The pre-push gate runs ruff.** ruff ran only at pre-commit, over the
  staged files. A commit that skipped that hook (`git commit --no-verify`,
  a commit made in a clone without aramid's hooks, a commit made before
  `aramid init`) reached the remote with nothing local ever having linted
  it: the pre-push gate's runner list had no ruff in it, and `check --gate
  pre-push --all --strict --json` read exit 0 over a committed hard-coded
  password (S105). The pre-push gate now runs every runner the pre-commit
  gate runs, ruff included, over the pushed range (the whole tree under
  `[hooks].pre_push_match_ci`). A test fails if a future pre-commit runner
  is left out of pre-push. **The cost:** a ruff finding first seen at the
  push is held to the push's standard. A curated BLOCK-tier rule (`S102`,
  `S105`, `S106`, `S107`, `S608`, `S301`, `S302`) refuses the push when ruff
  runs, unless the repo silences the rule itself: a `# noqa` on the line or
  a `per-file-ignores` entry for the file does, at every gate and in CI, as
  `# gitleaks:allow` and `# nosemgrep` do for their own tools (user guide,
  *Known Limitations*). The no-new-warnings ratchet escalates any other new
  ruff WARN to BLOCK, as it does clippy's. A WARN the pre-commit gate
  already recorded is not new and stays a WARN, so the same finding is
  stricter at the push when its commit skipped the hook. A repo onboarded
  before 0.7.0 that sets `pre_push_match_ci` can meet ruff WARNs in files
  nothing has re-scanned since; `aramid rebaseline` records them. A ruff
  that is missing, crashes or
  times out at the push is now a degraded run there: exit 2, which the default pre-push
  hook lets through and `--strict` (CI, `pre_push_match_ci`) refuses. The two
  CI steps the docs give are unchanged: the second now covers the first,
  and both stay because a CI job may install an older aramid.

- **gitleaks is pinned at 8.30.1, for `doctor --fix` and for aramid's own
  CI (FN-5).** `doctor --fix` installed 8.21.2 while the CI workflow
  installed 8.28.0. gitleaks moves hits between rules from release to
  release, and the rule id is part of a finding's id, so one line had one
  id on a developer's machine and another in CI. Both now pin 8.30.1, and a
  test fails if they part. **What to do:** run `aramid doctor`. If its
  gitleaks line names aramid's own copy as off the pin, `aramid doctor
  --fix` replaces it (see *Fixed*). A gitleaks on PATH is yours and stays as
  it is. If your own CI installs gitleaks, pin the same release there.
  **What changes when the binary does:** that copy serves every repo on the
  machine, so each is scanned by the new release from its next gate on. A
  hit the new release files under another rule gets a new finding id. A
  `.aramid-suppressions.toml` entry, an override or a `mark-not-a-secret`
  made against the old id does not bind the new one, and gitleaks is
  BLOCK-tier: the line blocks the next time it is scanned (a commit or push
  that includes it, or a whole-tree scan such as CI's) until it is set
  aside again under its new id. Entries for the old ids can go once no
  machine or CI job runs the old release. Measured on aramid's own tree and
  history, 8.21.2 against 8.30.1: two `aws-access-token` hits became
  `generic-api-key`, one `private-key` hit was no longer reported, and the
  other eight were unchanged. Findings recorded under 8.21.2 are a lead
  after the upgrade, not a fact. No `aramid init` re-run is needed.

### Fixed

- **`aramid doctor --fix` now updates aramid's own gitleaks (FN-5, the
  version-neutral half).** `--fix` installed gitleaks only when none was
  found, so a machine that ran it once kept that release through every
  later pin change. It now also replaces the copy in `~/.aramid/tools/`
  when that copy's version is not the pinned one, and plain `aramid doctor`
  names such a copy on its gitleaks line (`aramid's own copy; aramid pins
  <version> -- aramid doctor --fix replaces it`). The exit code is
  unchanged. A gitleaks on PATH is the user's and is never replaced,
  whatever its version, and an unreadable version is never read as a
  mismatch. The new binary is written beside the old one and moved into
  place, so a download or write that fails leaves the working copy, and
  says why; a download that fails its sha256 check used to return with no
  message at all. The pin itself moves in this release: see *Changed*.

- **A commit that only adds a test now reaches the drain that re-tests a
  mutation survivor.** Triage queued a survivor re-test only when a changed
  test's file name mapped to the survivor's module (`test_<module>.py` and
  its variants). An ordinary name such as `test_runner_eslint.py`, for
  `runners/eslint.py`, maps to nothing. The commit adding the test that
  kills a survivor therefore scored too low to be queued, and the survivor
  stayed open until an unrelated source change queued a drain. Now any
  changed test file scores the survivor signal (+40) while an open survivor
  is not set aside in `.aramid-suppressions.toml`; the drain's re-test
  already ran every open survivor for such an item. **The cost:** one drain
  item per test-only push while a real survivor is open.
- **`status` prints the fleet streak one way.** The readiness line printed
  the streak in whole days next to its own blocker in tenths, so one line
  read "streak 1d, ... streak 0.7d < 14d". Every surface now prints it to
  one decimal (`streak 0.0d`), truncated rather than rounded: rounding
  would print a 13.96-day streak as "14.0d < 14d", at the bar it has not
  reached.

## [0.20.6] — 2026-10-08

### Fixed

- **The user guide now covers the commands and checks it left out.** Four
  parts of aramid had no user-guide coverage, and each section was written
  from the code. Section 2 has a subsection on `aramid hooks
  install|remove|status`, which seeds the gate hooks into repos created
  later through git's template directory. It says what the template shim's
  guard checks: a regular `aramid.toml` file at the top of the working
  tree, and without one the shim exits 0 and runs nothing (measured in a
  scratch repo). It also says that `aramid init` rewrites a template shim
  as its own rather than chaining it. Section 8 has a subsection on `aramid
  mutation-score`: what a kill rate counts, what `(partial)` and `not
  measured` mean, what a baseline is, the two kinds of regression, and how
  the pre-push gate reports them. Section 3 now says what the `shadow`,
  `tdd` and `red-proof` checks look for, when each runs, the findings it
  raises, how arming and the ratchet treat them, and how a finding
  resolves. Section 4 has one table of every `check --json` key with its
  type and meaning, written from a rendered report. It replaces a prose
  list that named 14 of the 17 top-level keys, and
  `tests/unit/test_user_guide_check_json_keys.py` fails when the table and
  the report disagree in either direction. Section 9's `[shadow]` row now
  names `graphite` as well as `aramid`. Docs and one test; no behaviour
  changed. Four older statements were wrong and are fixed:
  - Section 3 said the ratchet exempts only the dependency audit's
    shape-drift rule. It also exempts `cargo-audit-warnings`, `tdd` and
    `red-proof`, and the LLM and mutation gates' findings arrive after it
    has run.
  - Section 3 said only OWASP-semgrep and LLM findings have an arming flag.
  - Section 12 said a fresh clone has no hooks until `aramid init`, which
    is not so where `aramid hooks install` has run.
  - Section 12 treated a `mutation-score` finding as one you can override.
    It is never written to the ledger, so `aramid override` refuses its id;
    a `.aramid-suppressions.toml` entry sets one aside.
- **A secret you have already judged no longer tells you to rotate it.**
  When a gitleaks finding blocks, the gate printed "rotate the credential
  -- deleting the line does not fix the leak" under it, whatever its
  ledger said. A history-scan secret whose value is still in a tracked
  file blocks every whole-tree scan (`--all`, and CI) even after
  `ledger mark-not-a-secret` or `ledger mark-rotated`. That is by design:
  a ledger mark is local and never unblocks a gate, and CI has no ledger.
  Reported by a consumer on 0.20.3, whose not-a-secret client id blocked
  their first whole-tree scan; reproduced here. The gate now names the
  mark and the remedy that works: a committed `.aramid-suppressions.toml`
  entry for a value that is not a secret (measured: the whole-tree scan
  then passes, on a fresh clone too), or deleting a rotated value. A
  finding that a suppression or override has already set aside prints no
  remedy at all. `mark-not-a-secret` and `mark-rotated` add a note when
  the finding's file is still in the tree. The user guide's example for
  `mark-not-a-secret` (a client id in `wrangler.toml`) and the `ARAMID.md`
  template now say the mark alone is not enough while the value is in a
  tracked file; a consumer's `ARAMID.md` picks that up on its next
  `aramid init` after a release. An unmarked historical secret keeps
  "rotate the credential".
- **On Windows, eslint no longer reads as a clean lint when cmd.exe
  refuses its command line.** eslint is launched through npm's
  `eslint.cmd` shim, so its command line goes through cmd.exe, which
  refuses anything over 8,191 characters: it prints "The command line is
  too long." and exits 1. Exit 1 is also eslint's own "problems reported"
  code, so a whole-tree run (`--all`) over a large JS/TS repo was recorded
  as an OK eslint run with zero findings, not degraded, and passed even
  under `--strict`. Reported by a consumer on 0.20.3 and reproduced here.
  eslint now lints a long file list in batches that fit the limit and
  merges the reports; an exit 1 whose report has no error is treated as a
  crash, so it degrades the run instead of passing it; and aramid's
  launcher refuses to start any `.cmd` / `.bat` program whose command line
  is longer than cmd.exe accepts, saying why. cmd.exe counts its own
  `%COMSPEC% /c ` against the 8,191, and counts in UTF-16 units, so on a
  standard install the most a batch file's command line can carry is 8,160
  characters, measured.
- **The test suite no longer reaches real LLM providers.** On a machine
  with `codex` or `claude` on PATH, or `OPENROUTER_API_KEY` /
  `OLLAMA_API_KEY` set, a test that drained through the llm-review consumer
  made real provider calls, and each call appended to the real
  `~/.aramid/llm_spend.jsonl`. CI has none of the four, so it never showed
  there. Measured with logging stand-ins for the two CLIs: two drain tests
  in `test_mutation_consumer.py` each called codex and claude. A suite-wide
  autouse fixture in `tests/conftest.py` now hides the two CLI names from
  `shutil.which`, removes the two keys from the environment and points the
  spend log into the test's own temp directory.
  `tests/unit/test_suite_provider_isolation.py` plants its own `codex` and
  `claude` on PATH and checks they stay hidden. Tests only; no behaviour
  changed.
- **The user guide now says in one place what aramid does not do.** What
  aramid knowingly leaves undone was spread across code comments, the
  release plan and a few user-guide paragraphs, and some of it was nowhere
  a user would read. The new section 12, *Known Limitations*, lists each
  one with its consequence and what to do about it, and the README links
  to it. Each entry was checked against the code before it was written.
  Docs only; no behaviour changed.
- **The compatibility promise is declared where users read it.** Which parts
  of aramid scripts and CI jobs may rely on was listed only in `RELEASING.md`
  (five parts) and the release plan (the rest, written before the three MCP
  handover tools existed). The
  user guide's new section 13, *Compatibility Promise*, declares each part
  (the CLI, exit codes, `check --json`, ledger statuses, `aramid.toml` keys,
  the MCP tools and their parameters, three environment variables, the
  `.aramid-suppressions.toml` format and the finding fingerprint, and that
  there is no Python API), says what holds before 1.0 and what holds from
  1.0.0, and names the test that pins each part or says that none does yet.
  `RELEASING.md`'s 1.0 gate now points at it, and the README links to it.
  Docs only; no behaviour changed.
- **The documented CI backstop now runs both tiers.** The docs gave four
  different CI commands, and each one missed a tier. `aramid check --strict
  --json` (the `ARAMID.md` template, the user guide's CI flags) scans the
  staged files, and a CI checkout has nothing staged. `aramid check --all
  --strict --json` (the README, `SECURITY.md`) runs only the pre-commit tier,
  gitleaks and ruff, so it never runs semgrep or the tests. `aramid check
  --gate pre-push --all --strict --json` (the user guide's CI section and
  known limitations) runs only the pre-push tier, so it never runs ruff. The
  docs now give the two steps aramid's own CI runs, `aramid check --all
  --strict --json` and `aramid check --gate pre-push --all --strict --json`,
  and say what fails a CI step while a gate is still baking. They also say
  why `aramid check --gate all --all --strict --json` is not a substitute:
  it runs both tiers' runners but skips what the pre-push gate adds on top
  of them (the TDD test-gap check, the ratchet, the LLM and mutation ledger
  gates). In a repo that has armed the TDD gate and tracks no test file, a
  test-gap BLOCK fails the pre-push step and passes the one step. The
  template's test-detection paragraph, which said aramid recognizes pytest
  files and an npm `test` script "and nothing more", now also names the
  cargo and go suites it has detected since 0.2.0, and it now says the
  no-suite notice comes from any gate that runs the tests, not only
  pre-push, matching the code (`pipeline.py`, `_tests_config_notices`). A
  consumer's `ARAMID.md` picks up these corrections on its next `aramid
  init` after a release. Docs and template text only; no behaviour changed.
- **The limitations and compatibility sections, corrected after review.**
  The compatibility promise now lets a 1.x release add only optional flags,
  options, positionals and MCP parameters (a new required one waits for
  2.0), tells a reader to ignore a key, status or choice it does not know,
  says `check --json`'s `schema_version` does not change within 1.x, and no
  longer says the exit codes are tested command by command. The known
  limitations now say which mutation survivors a push leaves open, that
  cargo and go suites are detected only with a `Cargo.toml` or `go.mod` at
  the repository root, and that DAST is WARN-only today rather than
  promised for all of 1.x. Five older user-guide passages that contradicted
  them are fixed: test detection named only pytest and npm; `js-mutation`
  and `fuzz` were said to have no resolver; the fuzz consumer was said never
  to degrade and to have no give-up valve (the knowledge base said the same);
  and the LLM override advice left out that `override` refuses a
  confirmed-critical finding. The knowledge base's `aramid doctor` exit-code
  row now lists every code `doctor` returns, in the order it checks them.
  This file's header now says versions are PEP 440, as `RELEASING.md` does.
  Docs only; no behaviour changed.

## [0.20.5] — 2026-10-07

### Fixed

- **The fuzz consumer no longer runs its targets against the machine's real
  home.** The fuzz driver calls each changed top-level function it can feed,
  and it ran with the drain's own home and temp dir, so a fuzzed function
  that writes machine state wrote the real one: on 2026-10-07 the 02Z drain
  fuzzed `handover._load_key(create=True)` and created
  `~/.aramid/handover.key`. The driver now runs with `HOME`, `USERPROFILE`,
  `TMP`, `TEMP` and `TMPDIR` pointed at a sandbox inside its own
  `aramid-fuzz-*` temp shell, which is removed with the shell, and with
  `ARAMID_HANDOVER_KEY_FILE`, `ARAMID_FLEET_DIR` and `ARAMID_TOOLS_DIR` set
  inside that sandbox. `PYTHONUSERBASE` keeps the parent's user site.
  `APPDATA`, `LOCALAPPDATA` and the `XDG_*` directories are not moved;
  aramid keeps no state there. Mutation and red-proof runs are unchanged:
  they run the consumed repo's own test suite, which isolates itself.

## [0.20.4] — 2026-10-07

### Added

- **A child that has stopped working is killed after a stall window, not
  after its whole budget.** `run_subprocess` now drains both pipes on
  threads for every caller and, every 15 s, compares the child tree's CPU
  time and the bytes of output read so far, so a child printing progress
  with no newline still counts as active. A tree with neither moving for
  the window is killed and reported as `aramid: <tool> stalled: no CPU in
  any of its <n> processes and no output for <s> s; killed after <s> s. A
  child blocked on a full pipe or on a read with no timeout looks like
  this; a slow one does not.` It is still `ToolState.TIMEOUT`, so no
  caller's control flow changes; `RunnerResult.stalled_s` carries the idle
  time. Anything the watchdog cannot observe counts as activity: a tree
  that cannot be measured, and a stretch in which it did not run (a wake
  more than two sample intervals late, or a sample that itself took that
  long -- a suspended or starved machine) restarts the quiet clock instead
  of counting as idle. The worst case is today's wall-clock timeout.
- **`[timeouts].stall_s` sets the stall window (default 300, `0` = off).**
  The tree is sampled every 15 s, so the kill comes after between `stall_s`
  and `stall_s` + 15 s of idleness -- never earlier than about 315 s from
  launch at the default. A negative value turns the watchdog off, like `0`;
  a non-numeric value, a bool, or a `timeouts` that is not a table falls
  back to 300. The window is applied at the start of every gate run
  (`check`, `init`, `rebaseline`) and, in the drain, per repo just before
  that repo's consumers run.
- **A stall is named wherever a timeout is reported.** The gate's degraded
  reason (`stalled: no CPU or output for <s> s (killed after <s> s)`),
  `GateResult.stalled`, the ledger run row (`stalled`), `aramid status`,
  health and fleet (`stalled_tools`, `tool (stalled)` in the red detail)
  carry it. At the default window the watchdog cannot decide before any
  gate runner's budget (ruff 30 s up to the tests runner and the pre-push
  gate at 300 s), so a stall verdict proper comes from the long-budget
  callers (the mutation and js_mutation baselines, the drain's consumers)
  or from a lowered `stall_s`.
- **A wall-clock timeout says how long the tool had been idle.** In 0.20.3
  a hung tool in a gate read as a plain `timeout after 180 s`, the same as
  a slow one. When the budget kills a child whose whole process tree had
  shown no CPU and no output for at least one sample interval, the runner's
  message now ends `-- no CPU or output for the last <s> s, which looks
  hung, not slow`, and the degraded reason reads `timeout after <s> s (no
  CPU or output for the last <s> s)`. This is reporting only: the run is
  killed at its budget exactly as before, and it is not counted as stalled
  anywhere (`stalled`, status, health, fleet, or the mutation baseline
  notes), so a baseline that hit its budget still counts toward the budget
  give-up.
- **A stalled mutation baseline is its own note, with its own give-up.**
  The mutation and js_mutation baseline note for a stall reads `baseline
  stalled (last seen @ <sha>): no CPU or output for <s> s -- ...`, outside
  the `timeout_note_prefix` family, so a hung child never feeds the budget
  give-up counter or advises raising the budget. Three such notes for one
  queue item at one head make the consumer stand down with `ok` and
  `mutation giving up: baseline persistently stalls (last seen @ <sha>) --
  fix the hang, or raise [timeouts].stall_s if the suite legitimately
  idles that long` (`js mutation giving up: ...` for js_mutation). The
  count is per head, like the failing-baseline one: a stall can be a race
  rather than a property of the suite, and a new commit gets a fresh count.
- **`aramid.proctree.sample(pid)` measures a child process tree.** It
  returns each live member's creation time and CPU time, using only the
  standard library (`/proc`, `ps`, or Win32 through ctypes), and returns
  `None` when the tree cannot be measured, never raising. It is the
  measurement the stall watchdog compares between two wakes.
- **Why it exists: the pip-audit hang of 2026-10-06.** pip-audit 2.10.1's
  `_subprocess.run()` opens `Popen(bufsize=0, stdout=PIPE, stderr=PIPE)` and
  reads stdout to EOF before it reads stderr. An inner pip that writes more
  than the Windows pipe buffer to stderr blocks on it while pip-audit waits
  for stdout, and both sit at zero CPU. The threshold was measured at 4096
  bytes (1000 and 4000 bytes returned; 4200 and more hung). Such a run sat
  for 97 minutes at zero CPU, which only a no-progress check can tell from a
  slow audit. The pip-audit defect has not been reported upstream.

- **A per-repo session handover: an agent records where it is, and the next
  session resumes it without asking the operator.** The file is
  `.aramid/handover.json` (`init` already gitignores `.aramid/`, so it is
  never committed), written by `aramid handover write` or the
  `aramid_handover_write` MCP tool before a restart or a long pause.
  - **Store (`aramid.handover`).** Writes are atomic. A second write refuses
    while one is pending unless it replaces, which archives the old one first;
    `done` archives the pending one under `.aramid/handovers/` and never
    deletes it, and a second `done` reports none pending. A symlink, a
    non-regular or oversized file (1 MiB read cap, which a write also refuses
    to exceed), and a symlinked or planted-over `.aramid` or archive directory
    are refused rather than followed. A corrupt or deeply nested file, or one
    whose fields are the wrong type, reads as unreadable with a fixed `kind`,
    and `done` still archives it. `done` names an archive after the file's
    `written_at` only when its signature verified; anything else is archived
    as `unverified.json` (`unverified-2.json`, ...), so no unverified field
    names a file. `done` refuses (exit `2`) rather than archive through a
    link or into something that is not a directory: a symlinked handover
    file (or one behind a symlinked `.aramid`), whose remedy every surface
    names as removing the link by hand, and an archive directory that is a
    symlink or a planted-over file, which `done` names in its refusal. A
    symlinked `.aramid` with nothing behind it is simply no handover.
  - **Provenance.** A handover is signed (HMAC-SHA256) with a key that lives
    on this machine only (`~/.aramid/handover.key`), bound to the repo's real
    path, and is delivered as an instruction only when the signature verifies,
    so a file planted by a clone, a zip or a copy is never mistaken for one
    aramid wrote. Anything else is unverified. Renaming or moving the repo
    makes its pending handover read as written for another repo until it is
    archived with `done` or replaced.
  - **CLI.** `aramid handover write` takes the body from stdin or `--file`
    (`--author`, `--replace`); `show` prints the pending one; `done` archives
    it. Every subcommand acts on the root of the git repository it runs in,
    from any subdirectory, and refuses (exit `2`) unless that root holds
    `aramid.toml`, so the file is always where the hook and the MCP tools
    read it. `aramid init` adds `.aramid/` to `.gitignore`; the guard checks
    for `aramid.toml`, not for that line, so a repo that has the config but
    lost the ignore line can still show the file as untracked.
    Exit `2` is a refusal (including a body or author holding a lone
    surrogate: it is not valid Unicode text, so it is never signed; a body
    from stdin or `--file` cannot carry one, because both are decoded as
    strict UTF-8, but `--author`, MCP and a direct call can), `3` is a
    pending file that cannot be delivered as verified. `show` prints a file
    that parsed but could not be verified only under a `NOT VERIFIED`
    header, each body line prefixed `| `; anything unparseable is named in
    fixed text and never printed. Bodies, authors and commits are printed
    with control characters and lone surrogates escaped, so no file on disk
    can forge a line, or make the hook or redirected output raise. `show`
    to a terminal whose encoding cannot represent a character in the body
    still raises; redirect it, or set `PYTHONIOENCODING=utf-8`. A body is
    stored with CRLF line endings turned into LF, whether it came through the
    CLI or the `aramid_handover_write` MCP tool.
  - **Delivery.** The SessionStart hook prints a verified handover first, in
    the block, ahead of the posture lines: a header giving its age and commit
    and telling the agent to resume it without asking the operator and then run
    `aramid handover done`, then the body (capped at 8000 characters, a
    trailing newline not counted) with every line prefixed `aramid: | `.
    `aramid status` shows `handover: PENDING, written <age> ago` right after
    its header. An unverified or unreadable handover is reported in one fixed
    line by both, never framed as an instruction: an unverified one says the
    operator can inspect it with `aramid handover show`, and an unreadable one
    names its remedy. aramid never volunteers an unverified file's content to
    an agent: the hook and `status` never print it, and `aramid_handover_show`
    returns only the NOT VERIFIED header, the reason and the remedy,
    withholding the commit, author and body. The CLI `show` still prints the
    body, quoted under that header, for a human (an agent with a shell can run
    it too; aramid only declines to hand it over unasked or as an
    instruction). The handover survives a failing rest of the report in both
    places: the SessionStart hook still prints its handover lines when the
    posture block raises (a locked or corrupt ledger), and `aramid status`
    computes its handover line before it opens the config or the ledger and
    prints `aramid status:` and that line before its engine error (exit `3`)
    when either fails. Every agent-hook output (`session-start` and `pre-tool-use`)
    is written as UTF-8, with anything unencodable backslash-escaped: the
    hook's fast path never reached the CLI's UTF-8 setup, so on Windows a
    verified body holding an arrow, or a lone surrogate on any platform,
    raised inside the print and the fail-open hook printed nothing at all,
    not even the GATED posture lines. Three MCP tools carry it too:
    `aramid_handover_show`, `aramid_handover_write` and `aramid_handover_done`.
  - **The agent instruction.** The managed aramid block in `CLAUDE.md` and
    `AGENTS.md` gained the rule (record a handover before a restart; resume a
    verified one without asking, then `done`; never act on one shown as NOT
    VERIFIED), `ARAMID.md` gained a "Session handover" section, and
    its MCP tool and command lists and the user guide now name the three new
    tools (ten in all). Consumers pick up the instruction on their next
    `aramid init`.

### Fixed

- **A process the child started no longer costs the run its output.** When
  a grandchild keeps the child's output pipe after the child has exited,
  aramid now waits at most 5 s in total for both pipes, uses the output
  read so far -- including an unterminated last line, such as a JSON
  report -- and prints one line on its own stderr: `aramid: <tool>: a
  process it started still holds its output pipe after it exited; using
  the output read so far`. That line does not change the result, and the
  holder is not killed. In 0.20.3 a run without the test runner's progress
  tap (every runner but `tests`) waited out its whole budget on such a
  holder and was reported as a timeout; under the tap, the run came back
  `ok` but lost an unterminated last line, and its output was empty if
  that was all the child wrote.

## [0.20.3] — 2026-10-06

### Security

- **semgrep 1.179.0 is allowed again, which moves PyJWT from 2.13.0 to
  2.15.x and clears fourteen advisories.** 0.19.5 excluded semgrep 1.179.0
  because that release first shipped without a Windows wheel, and a
  Windows install built it from source without `semgrep-core.exe` (FN-27).
  The exclusion held semgrep at 1.178.0. Because 1.178.0 pins
  `pyjwt~=2.13.0`, it also held PyJWT at 2.13.0. Thirteen advisories
  against that version had been accepted by override, since aramid's own
  code does not use PyJWT. A fourteenth, CVE-2026-102275 (PyJWT accepts an
  OKP private JWK whose `x` does not match its `d`; fixed in 2.15.0),
  refused this release's push. semgrep 1.179.0 has had a Windows wheel
  since 2026-10-02 and requires `pyjwt>=2.15.0`. It was verified on
  Windows before the exclusion was lifted: installed from its wheel only,
  it ran a scan that found its control rule's match, and the four semgrep
  integration test files that failed on Windows under the wheel-less
  release passed. pip-audit over aramid's dependencies now resolves semgrep
  1.179.0 and PyJWT 2.15.1 with no advisories, against fourteen before.
  Fresh installs get the new versions. An existing install keeps its
  semgrep and PyJWT until it upgrades them.

### Changed

- **A mutation survivor that no drain can re-test now stays open instead of
  moving to `pending_retest`.** A push that touches a survivor's module, or
  adds a test mapped to it, moves the survivor to `pending_retest`, out of
  the open count. That move relies on a later drain re-test to verify it,
  and a re-test must kill every occurrence of the survivor's fingerprint
  within one drain item's room: min(`max_mutants`, `confirm_cap`), 3 by
  default. A survivor with more occurrences can never be re-tested. In
  0.20.2 the drain stopped cutting an item for such a survivor, but the
  survivor stayed `pending_retest` with nothing to verify it. A test gap
  left the counts permanently because a push touched its file (llm-review
  88b420f9, on `scripts/promote_live.py`'s eleven identical `return 3`
  lines). The pre-push gate now refuses that move when the survivor's
  occurrence count at HEAD is known to exceed the room. It counts each
  refusal as `declined` in the `gap_addressed` yield event. The gate also
  reopens a `pending_retest` survivor already in this state. The reopen is a
  `FINDING_DETECTED` that repeats the survivor's last detection, with its
  current line, and names the cause (`reopened: "unretestable"`, the
  occurrence count and the room). The survivor counts as open again,
  including in `aramid status`'s `NEW since baseline` when the baseline
  predates it.
  `aramid status` lists such survivors, open or pending, with both ways
  out. One is to raise both knobs to the occurrence count and
  `wall_budget_s` to that many full-suite runs plus one. The other is
  `aramid override <id> --reason "..."` once every occurrence's kill has
  been verified by hand. **The cost:** a push touching the file, even a
  test-only push, no longer clears such a finding; only those two ways do.
  In a repo with `[mutation].mutation_block_armed = true`, a reopened
  survivor is a BLOCK, so the first push after upgrading can stop on a
  finding that had been `pending_retest`. A survivor whose occurrences
  cannot be counted keeps the old behaviour, for example when git cannot
  read its file at HEAD.

## [0.20.2] — 2026-10-05

### Fixed

- **A pending mutation survivor that no drain can re-test no longer costs a
  drain every four hours, and `aramid status` now names it.** A mutant's
  fingerprint is shared by identical lines, and a re-test must kill every
  occurrence before it can close the finding, so the consumer starts one
  only when all its occurrences fit the item's budget. The drain's
  empty-queue re-test item has room for min(`max_mutants`, `confirm_cap`)
  occurrences, 3 by default. A `pending_retest` survivor with more never
  fits, but the drain kept cutting an item for it whenever the queue was
  empty; the consumer then ran the baseline suite and skipped it. On this
  repo that was 13 minutes per drain for `scripts/promote_live.py`'s eleven
  identical `return 3` lines (2026-10-05), with the finding left
  `pending_retest`, outside the open count, for good. The drain now counts
  each pending survivor's occurrences at HEAD and cuts no item for one that
  cannot fit. `aramid status` adds a `mutation re-test impossible` line with
  the id, the occurrence count, and what would make it re-testable: both
  knobs at least that count, and a wall budget for one full-suite run per
  occurrence plus the baseline.

### Changed

- **`[js_mutation].mutant_timeout_s` is now a floor: each JS mutant gets at
  least 1.5 times the measured baseline.** JS mutation is single-stage, so
  every mutant runs the whole suite, and the baseline has just timed it. A
  fixed 120-second default against a slower suite timed every mutant out:
  pawscout-worker's suite took 427 seconds, both of its mutants timed out,
  nothing was certified, and the repo went red on `consumers_healthy`. Each
  mutant now gets max(`mutant_timeout_s`, 1.5 x the baseline) -- 640.5
  seconds there. The cost: a slow suite's drain now spends that long per mutant
  instead of giving up at 120 seconds, and `wall_budget_s` still decides how
  many mutants start. The "no mutant reached a verdict" note now names the
  raised timeout as well as the knob.

## [0.20.1] — 2026-10-05

### Fixed

- **A fuzz target that prints no longer breaks the whole fuzz batch.** The
  fuzz driver reports its verdict as one JSON object on stdout, and the
  functions it fuzzes run in the same process. Anything a target printed, or
  any child process it started, landed in front of the verdict, and the drain
  recorded "fuzz driver broken: no parseable output". After three of those at
  one head, the fuzz consumer stood down, and `aramid status` showed it stood
  down until the next head. The driver now points stdout at stderr, at the
  file-descriptor level so child processes follow, while targets run. The
  verdict is unchanged, so a mixed-version driver and consumer still agree.
  Measured on aramid itself: `scripts/promote_live.py`'s `main()` broke three
  drains on 2026-10-02 and 03.
- **The fuzzer no longer calls functions that take no parameters.** There is
  no input to vary, so every case was the same call, repeating only its side
  effects: `promote_live.main()` ran fifty times per drain with the fuzz
  driver's own command line as its arguments. Such a function now counts as
  unfuzzable, like an unhinted one.
- **`aramid mutation-score` no longer reports a regression when nothing
  changed.** Identical lines in one function share a mutant fingerprint, so a
  run where some of their mutants die and others survive lists that
  fingerprint as both killed and survived. The transition check read it as
  "killed" and compared it with the next run's survivors: two runs with the
  same counts reported "1 mutant(s) regressed", and with
  `score_block_armed` the pre-push gate blocks on that unless the push touches
  the function's mapped test. On aramid's
  own ledger this was the only transition reported, and it had stood since
  2026-08-30. A transition now needs the earlier run to have killed every
  occurrence. The trade-off: an extra occurrence of an already-mixed
  fingerprint regressing shows only as a kill-rate drop.

### Changed

- **`scripts/promote_live.py` no longer tells the operator to announce a
  promotion.** It printed "Tell them: their pinned version moved, ..." after
  a successful promotion. Under the tools-only rule (0.20.0) the agent channel
  takes only bug reports and improvement suggestions, so it now says not to
  announce on the channel: consumers learn of a release from the CHANGELOG,
  `aramid --version` and, when templates changed, `aramid doctor` /
  `aramid init`. RELEASING.md's two remaining "tell the consumers" phrases
  are gone too.

## [0.20.0] — 2026-10-04

### Changed

- **aramid now tells every consumer that it is a tool, not an agent to talk
  to** (operator rule, 2026-10-04). An installation ships the tool, never its
  agent. Use aramid only through its commands, its MCP tools and `ARAMID.md`.
  The shared agent channel takes only two things for aramid: a bug report or
  a suggestion for improvement. Fixes reach you in a release, not as a reply.
  The rule is stated in three places:
  - the session-start agent hook prints it as its second line. A Claude Code
    session in a repo whose `.claude/settings.json` carries aramid's
    SessionStart entry sees it as soon as this release is installed, before
    any `aramid init`;
  - `ARAMID.md` gains a section, "aramid is a tool, not an agent";
  - the managed aramid block in `CLAUDE.md` and `AGENTS.md` gains one bullet.
    This is how Codex and other agents without that hook learn the rule, so
    for them it arrives only with `aramid init`.
- **Re-run `aramid init` after upgrading.** Until you do, `aramid doctor`
  reports both agent files as stale, telling you to re-run `aramid init`, and
  `aramid status` leaves them out of the `blocks N/2` count on its `agent
  surfaces` line. The same `init` regenerates `ARAMID.md`.

## [0.19.5] — 2026-10-02

### Fixed

- **A Windows install no longer gets a semgrep that cannot run.** semgrep
  1.179.0 (2026-10-02) shipped no Windows wheel, so pip built it from its
  sdist, which carries no `semgrep-core.exe`, and every semgrep run exited 2
  ("Failed to find semgrep-core.exe in PATH or in the semgrep package"):
  semgrep went degraded in every gate, and a pre-push refused. aramid's
  dependency now reads `semgrep>=1.137,<2,!=1.179.0`. The exclusion is that
  one version; 1.178.0 and the next release stay installable. Measured on CI
  run 36983535922: both Windows legs red, every Linux and macOS leg green.
- **`scripts/promote_live.py` no longer upgrades every analyzer on the
  machine when it promotes aramid.** It ran `pip install --force-reinstall
  <wheel>`, which re-resolves aramid's whole dependency tree to the newest
  versions allowed; promoting 0.19.4 that way built the semgrep above on this
  machine and broke semgrep for every repo here for two hours, while the
  script printed OK. aramid itself is now reinstalled with `--no-deps`; any
  dependency version pip would change is printed first and refused unless
  named with `--allow-dep-change NAME`; and the promotion fails if an
  analyzer (semgrep, ruff, pip-audit, resolved the way the gate resolves
  them) ran before it and does not after, or if `pip check` reports a
  conflict that was not there before. It also refuses while a drain is
  running, and every `-m pip` it launches carries `-P`, so a `pip.py` at the
  repo root cannot run in pip's place.

## [0.19.4] — 2026-10-01

### Fixed

- **A push refused by a new warning recorded 0 blocking findings.** At
  pre-push a warning that is new since the last push refuses the push, but
  the run's record counted its blocking findings before that happened --
  and before the LLM and mutation gates added theirs -- so `aramid status`
  printed `last run: ... 0 blocking` beside a refused push. The record is
  now written once the exit code is final and counts the findings that
  refused it: an escalated warning, an armed LLM or mutation block, and
  none when a fresh ledger waves the first push through. A refusal that no
  finding caused (a branch that moved while the gate ran, a degraded tool
  under `--strict`) still counts 0, and the record says why. Only the count
  changes: an accepted warning is still stored as a warning.
- **An armed tdd or red-proof check whose git hung let the push through.**
  Both checks read any error as "no finding", so with `tdd_block_armed` or
  `[red_proof].red_proof_block_armed` set, a git that did not answer within
  600 seconds let the push through unchecked by that check. That case is
  now a degraded check, the way a scanner that timed out already is: the
  pre-push gate refuses the push, naming the check and "git did not
  answer", unless `--accept-degraded` is given with a reason, and the fleet
  row grades the run `no_self_inflicted_block: false`. Unarmed, during the
  bake, it is still no finding.

## [0.19.3] — 2026-09-30

### Fixed

- **A mutation run whose every mutant timed out read as a pass.** Both
  mutation consumers count a mutant as tested before running it, and a
  timeout is not a verdict, so a run in which no mutant finished reported
  `ok` with "0 survivor(s) of 2 mutant(s) tested". Nothing said nothing had
  been certified: every `ok` js_mutation run a downstream repo recorded
  from 20 to 29 September was one of these, its suite (about 390 seconds,
  by its own figures) outlasting the 120-second mutant timeout. A run
  that tests mutants and reaches no verdict now says so -- "no mutant
  reached a verdict: 2 tested, 2 timed out, 0 errored -- the baseline took
  390s; [js_mutation].mutant_timeout_s is 120s" -- and `aramid status` lists
  it under "consumers doing no work". The run stays `ok`, so its queue item
  still drains, but the fleet row grades it `consumers_healthy: false`: a
  repo where this is every run reads red until a mutant reaches a verdict.
  `js_mutation` also gains the "no mutants tested" note the Python consumer
  already had, for a baseline that uses up the whole wall budget.
- **Moving a file resolved its LLM review findings.** A finding clears when
  its quoted evidence is no longer in its file, and a file that is no longer
  there read as empty, so `git mv` cleared every finding on it -- a
  confirmed critical included, which unblocks a push when LLM blocking is
  armed -- until a later drain reviewed the new path. A finding whose file
  has gone now clears only when the quote is in no tracked file at all; a
  deleted file still clears its findings.

## [0.19.2] — 2026-09-29

### Fixed

- **A repo's `aramid.toml` could loosen the operator's dependency BLOCK
  threshold.** The floor that stops a repo's own config from removing
  BLOCK-tier rules restored list entries only, and
  `[block_rules.deps].block_severity` is a single value: an operator who
  tightened it to `high` in `~/.aramid/config.toml` was undone by any repo
  that set `critical`, and high-severity dependency findings stopped
  blocking its pushes. A repo may now lower the threshold, never raise it
  above what the layers beneath set; an attempt keeps the operator's value
  and says so on stderr. Values compare as severities, so an unrecognised
  word counts as `medium`, as it does when findings are classified. A repo
  that put a value where the whole `deps` table was, dropping the key and
  leaving the loosest default, is held the same way.
- **A second drain could start beside a live one, and delete its lock.**
  `~/.aramid/drain.lock` was treated as stale once it was older than 1200
  seconds (twice a fixed 600 s probe, whatever the drain's own deadline),
  so a manual `aramid drain` 20 minutes into a 90-minute scheduled one
  broke the lock and ran beside it. The first of the two to finish then
  removed the lock with no check of whose it was.
  - The lock now records the deadline its drain is armed with
    (`deadline_s`), and moves it when the candidates' configs set a longer
    one. It is held while its process lives and it is younger than that
    deadline plus five minutes.
  - A drain removes the lock only if the lock names its own process.
  - A lock written by 0.19.1 or older has no `deadline_s`, and reads as
    the default 90 minutes.
  - A lock with no process id or no start time is unreadable, so stale.
    It used to be checked as process `-1`, which on Linux and macOS
    `os.kill` reads as every process the user can signal -- so a lock
    missing its process id counted as held.
- **An item that could not finish inside the drain's deadline came first
  at every drain.** The deadline's exit skipped the drain's own deferral
  step, so the items it never reached got no `deferred` mark and the
  killed item kept first place; and no consumer counted the deadline's
  row towards giving up. So one item could be stopped at the deadline at
  every drain while every other repo's item waited to expiry.
  - At the deadline, every item the drain had not opened is marked
    deferred (`drain deadline` in `aramid status`), so the next drain
    opens those before the item that ran into the deadline.
  - A consumer stopped at the deadline three times on one item, at one
    commit and one `[drain].hard_deadline_s`, gives up on it the way the
    other give-ups do: `ok`, with a note saying so, and `aramid status`
    lists it as stood down. A new commit or a changed deadline gives it
    a fresh try.
  - The deadline's row now names the deadline and the commit:
    `stopped at the drain's hard deadline ([drain].hard_deadline_s = N)
    (last seen @ <commit>), ...`.
- **Re-running `aramid schedule install` on Windows moved the drain's
  hours.** The task's start was the moment of the install, so every
  re-install re-anchored the interval there and the next drain came a
  whole interval later -- 0.19.1 asks every Windows user to re-install,
  and on the machine that shipped it the drain due at 14:00 UTC moved to
  16:10 UTC. A re-install now keeps the installed task's start time, so
  it changes the time limit and never the cadence. A first install starts
  at the next local hour divisible by the interval, so for an interval
  that divides 24 the drain runs at the hours cron's `0 */N` does.
  A task an earlier re-install already moved keeps its hours; run
  `aramid schedule remove`, then `install`, to put it back on the grid.
- **A hung git hung whatever asked, and outlived the drain's deadline.**
  Every git call aramid makes had no timeout and was invisible to the
  deadline's kill, so a git in flight at the deadline kept running after
  the drain exited, and a git that never answered held a commit or push
  gate open indefinitely.
  - git calls now stop after 10 minutes and are stopped by the drain's
    deadline like every other child. A git stopped either way raises
    instead of answering, so it is never read as "nothing changed".
  - Where a stopped git would have been read as a verdict, it now fails
    the step instead: the LLM review no longer resolves a finding as
    fixed, rejects a finding as unsupported, or reviews with a file
    missing because git did not answer. The gate reports an engine error;
    the drain keeps the item queued for the next drain.
  - The drain's leftover sweep no longer removes a worktree shell a
    consumer still holds locked when git cannot list the worktrees; it
    skips the sweep and says so.
- **Two drains started at the same moment could both run.** Taking the
  drain lock was a check followed by a write: two drains that both found
  no lock -- or both judged the same one stale -- both wrote one and both
  ran. Releasing it was the same shape, so a drain finishing just as a
  newer one replaced its stale lock could delete the newer drain's lock.
  Taking, releasing and re-dating the lock now each happen under a short
  operating-system lock on `~/.aramid/drain.lock.mutex` (a new file that
  is never removed), so exactly one drain gets the lock. A drain that
  cannot get that lock within 30 seconds does not start.

- **The knowledge base now documents every command, flag and config key,
  and a test fails when one is missing.** Each entry was read against the
  code first:
  - `resolvers`, `notices`, `mutation-score`, `hooks` and `agent-hook` had
    no reference entry; `ledger consumers`, `ledger filter --json` and
    `check --gate all` were absent, and `check --no-record` sat under
    `ledger`.
  - `[tdd]`, `[red_proof]`, `[shadow]`, `[deps]` and `[hooks]` had no
    section, and `tdd_block_armed`, `agent_block_armed`,
    `[mutation].test_command` and both `baseline_timeout_s` keys had no
    row. A blank line split the `[mutation]` table in two, so its two
    arming flags rendered as loose text.
  - The exit-code table had no row for `check` or `status`. `status` exits
    `3` when the config or the ledger cannot be loaded.
  - `block_rules` was described as not user-tunable. Both config layers
    merge over it as `[block_rules.<tool>]`; a repo's own `aramid.toml`
    may only add to its lists.
  - The user guide listed `red_proof` among the drain's consumers and left
    out `regression_pack`. `ledger consumers --consumer` takes `llm-review`,
    with a hyphen.

## [0.19.1] — 2026-09-28

### Added

- **`[drain].hard_deadline_s`** (default `5400`, 90 minutes): how long a
  drain may run before it stops itself. Capped fifteen minutes under
  `[drain].interval_hours`, and on Windows five minutes under the installed
  task's own time limit; a value of zero, a negative or a non-number reads
  as the default, and anything under 60 s reads as 60. With several repos
  queued, the largest value among them applies (the same rule as
  `wall_clock_budget_s`).

### Fixed

- **A scheduled drain that overran was killed with no record.** The
  Windows task carried a fixed one-hour time limit under a four-hour
  interval. Task Scheduler's kill runs no cleanup. On 2026-09-27 a drain
  died at the hour inside a mutation run and left no
  `consumer_run_finished` row, so consumer health, built from those rows,
  read green. An earlier one (2026-09-25) left its lock behind for a day.
  - The drain now stops itself at `[drain].hard_deadline_s`, inside the
    process. It writes a `degraded` row for the consumer it stopped, kills
    that consumer's child processes -- and starts no new ones, so a
    consumer that runs one test process after another cannot leave the
    next one running -- releases the lock and exits `2`. The item stays
    queued.
  - The deadline also sits under the time limit of the task that is
    installed, so it applies before you re-install: with the old one-hour
    task it is 55 minutes.
  - On Linux and macOS, where cron has no time limit, this deadline is the
    only one; before, an overrunning drain ran on until it finished.
  - The task's time limit now follows the interval: five minutes under it
    (3 h 55 min at the default 4 h), above the drain's own deadline.
  - `aramid status` names a task installed with the old limit.
  - **Re-run `aramid schedule install` on Windows** to pick up the new
    limit; the task you already have keeps the old one until you do.

## [0.19.0] — 2026-09-27

### Added

- **`.aramid/ledger.db` and `~/.aramid/repos.toml` record the version of
  their layout.** Before this, an aramid had no way to tell a ledger or
  registry written by a newer aramid from a corrupt one.
  - The ledger is stamped in SQLite's `user_version` on its first open,
    and the tables are unchanged.
  - An aramid that meets a ledger stamped higher than it knows refuses
    it: `check` exits `3` with "was written by a newer aramid ... upgrade
    aramid to use it".
  - A registry from a newer aramid reads as empty and is never rewritten:
    `register` refuses and `uninstall` exits `3` having done everything
    else.
  - An event kind a newer aramid adds no longer crashes an older reader.
    It is kept in place and matched by nothing.
  - 0.18.0 was rehearsed reading both stamped files and ignores the
    stamps, so this release can be rolled back. A later one that changes a
    layout will not be.

- **`aramid fleet deregister <path|name>`** takes one repo out of the
  fleet. Until now the registry had no removal command short of `aramid
  uninstall`, which needs the repo on disk (exit 3 on a vanished path) and
  strips its hooks as well. So a repo that left the disk held the 1.0
  readiness verdict at `insufficient-data` for good, and
  `~/.aramid/repos.toml` was edited by a hand-run Python call at least five
  times. The command matches a path, or the name `aramid fleet` prints
  (case-insensitive), and works on a path that no longer exists. It
  touches only the registry: hooks, `aramid.toml` and the ledger stay. It
  keeps the file it rewrote as `repos.toml.bak-<UTC>-deregister` and
  re-judges at once. An ambiguous or unknown target exits `3` with nothing
  written. The verdict now names a registered repo whose path is gone and
  that never recorded a row as `missing path: <name>`, followed by the
  command that removes it, where it used to say `no rows:`.

- **aramid warns about config keys it does not read.** Every command that
  loads the config checks `~/.aramid/config.toml` and the repo's
  `aramid.toml` against the keys aramid reads, and prints each problem to
  stderr once, as `aramid: config: <file>: <problem>`:
  - an unknown key or table;
  - a key in the wrong table ("`max_mutants` is not read there -- it
    belongs in [mutation] or [js_mutation]");
  - a value of the wrong type;
  - a key aramid wrote or documented and never read ("does nothing ...
    delete it").

  `aramid doctor` reports the same under a new `config:` section. These
  are warnings only: what aramid loads, and every exit code, are
  unchanged.

### Changed

- **`aramid hooks install` exits `3`, not `2`, when it refuses.** It
  refuses when git's `init.templateDir` already points at a directory that
  is not aramid's, since git allows only one. Everywhere else in aramid `2`
  means "a tool degraded" (`--strict` turns it into `1`, the pre-push
  shim into `0`) and `3` means "refused", so a script could not tell a
  refused install from a degraded one. A direct call with an unknown action
  also returns `3` now: that is what the CLI already gave for it, because
  argparse rejects the action first. The knowledge base's exit-code table
  now also covers `hooks`, `fleet`, `fleet deregister`, `notices`,
  `resolvers`, `mutation-score` and `agent-hook`, and states that
  `ledger resolve` with several ids exits with the worst of them.
- **Every `--json` document now carries `schema_version`, and the three
  that were bare lists are objects.** A reader can now tell which shape it
  is holding and refuse one it does not know.
  - `ledger filter --json` prints `{"schema_version": 1, "findings": [...]}`.
  - `resolvers --json` prints `{"schema_version": 1, "resolvers": [...]}`.
  - `ledger consumers --json` prints `{"schema_version": 1, "runs": [...]}`,
    and each row now has one shape: `at`, `run_id`, the seven keys the
    drain writes on every run (null when an old row lacks one), and
    `extra` for everything else the consumer recorded. The row used to be
    the payload as written, so its keys depended on which consumer ran, and
    a consumer key named `at` or `run_id` overwrote the event's own.
  - `check --json` and `mutation-score --json` were already objects and
    gain the key without losing any.
  - `fleet --json` is unchanged: the verdict already carries its own
    `schema_version`, and `null` still means no verdict yet.

  **A script that indexed the bare list needs one change:** read
  `["findings"]`, `["resolvers"]` or `["runs"]` first. The version
  changes only when a key is removed, renamed or retyped. The MCP tools are
  unaffected: they call these commands in text mode. The user guide's new
  *Machine-readable output* section lists all six documents.

- **`aramid init` run in a subdirectory onboards the whole repository,
  and says so.** It used to write `scope_subpath` to `aramid.toml`, print
  `scan scope: <subdir>`, and detect the stack from the subdirectory
  alone, while the hooks and the gate always scanned the whole
  repository. The summary now reads `scan scope: whole repository (init
  ran in <subdir>)`, and the stack is detected from the root, as the gate
  does. A stub written by an older init keeps its `scope_subpath`, which
  now warns; delete the line.

### Removed

- **`[llm].model_openrouter`.** Nothing read it: an openrouter arm in
  `[[llm.ladder]]` names its own model, and the comment above the key said
  the provider read it. `openrouter_monthly_cap_usd` stays -- the provider
  and `aramid status` both read it. A repo that sets the key now gets a
  warning naming it (it never did anything).
- **`[dast].block_armed`.** A reserved default that nothing read: dast
  findings are WARN-only, so setting it armed nothing. Setting it now
  warns. It also leaves the arming state recorded with overrides and fleet
  rows; a flag that was `false` going absent is not a disarm, so no
  readiness streak restarts.
- **`scope_subpath`.** See *Changed*: nothing ever read it.

### Fixed

- **The mutation drain consumer honours the legacy top-level
  `test_command`.** A repo that set schema v1's top-level `test_command`,
  and neither `[mutation].test_command` nor `[tests].command`, had that
  command run by the gate but not by the drain, which fell back to a bare
  `pytest -q` -- a suite the repo never configured. The consumer now tries
  `[mutation].test_command` first and then asks the same resolver the gate
  asks (`config.effective_test_command`, also used by `toolset` and
  `doctor`). An explicitly empty `[tests].command` therefore blocks the
  legacy key at the drain exactly as it does at the gate. A repo configured
  this way sees the drain run its configured suite for the first time; if
  that suite fails there, the mutation consumer reports
  `baseline failing`.

- **The fleet's `dep_audit_ran` criterion no longer reads red for a Python
  repo with nothing to audit.** A repo with no `requirements*.txt` and no
  `pyproject.toml` `[project]` table never selects pip-audit, so every
  pre-push row read the audit as missed and the repo could never turn
  green. It now reads n/a, as the readiness spec always said for an audit
  that is not expected; `aramid doctor` still warns that the Python
  dependency audit does not run there.
- **The fuzz budget is spent on functions the fuzzer can call.**
  `[fuzz].max_functions` was charged on every candidate the consumer
  found, before the driver knew which ones had usable type hints, so a
  range whose first ten candidates were unhinted fuzzed nothing and read
  as truncated (a real row: `functions_fuzzed 0, skipped_unhinted 10,
  truncated True`). The driver now charges the budget, a skipped function
  costs nothing, and the note says `N skipped (unhinted)`.
- **An unreadable `~/.aramid/repos.toml` is no longer overwritten.**
  `aramid init` in any repo replaced a corrupt or half-written registry
  with a one-repo fleet, silently, and `aramid uninstall` replaced it
  with an empty one; the fleet verdict then graded what was left. Both now
  leave the file untouched and say so: `init` reports the repo as not
  registered, and `uninstall` exits `3` after every other step. Repair
  the file, or delete it to start the fleet over.
- **`aramid drain` exits `3` when it cannot read the registry.** Its
  docstring, `drain --help`, the user guide and the knowledge base all
  said so. The code instead read an unreadable `repos.toml` as an empty
  fleet and exited `0`, so a scheduled drain would do nothing on every run
  from then on without a failing exit. An empty registry still exits `0`:
  a machine with nothing to drain is not an error.
- **Three texts that ship in the wheel said things the code does not do.**
  - `aramid check --help` described `--strict` as "treat 2/3 as failure".
    It turns exit 2 (a tool degraded) into 1; exit 3 already fails and
    passes through.
  - `aramid --help` called `schedule` "the Windows Task Scheduler drain
    job". It has installed a marked crontab line on Linux and macOS since
    the scheduler went cross-platform.
  - The `ARAMID.md` that `aramid init` writes told every repo "a two-week
    WARN-only bake is in effect" -- nothing enforces two weeks, and an
    armed repo was told the same. It now says the bake lasts until
    `aramid arm` and points at `aramid status`, which says whether it is
    still running. It also called the regression pack "committed" in a
    repo that has none (the file appears once `aramid pack` has a resolved
    finding to compile) and named only the Windows scheduler. **Re-run
    `aramid init` to pick up the new `ARAMID.md`.**
- **The docs now describe the code on the points a user acts on.** Each
  statement was checked against the source before it was rewritten:
  - The user guide's hook table showed `"$INTERP" -m aramid ...`, a shim
    the guide itself would grade as tampered. The shims `aramid init` writes
    carry `-P` (the repo root cannot shadow the installed aramid) and
    `ARAMID_HOOK=<gate>` (the gate may read git's ref lines). Both are now
    shown and explained.
  - The arming inventory listed 4 flags in the knowledge base and 5 in the
    user guide, and said `[mutation]` has none. There are ten:
    `tdd_block_armed`, `[mutation].mutation_block_armed` and
    `score_block_armed`, `[red_proof].red_proof_block_armed`,
    `[shadow].shadow_block_armed` and `agent_block_armed` were missing.
    `aramid arm`'s eight variants are all mutually exclusive, not just two.
  - `--strict` remaps `2` to `1` only. The README and two knowledge-base
    lines still said "2 and 3" after the user guide was corrected.
  - `aramid schedule` is not Windows-only. On Linux and macOS it installs
    one marked crontab line, and every action exits `3` on failure.
  - `aramid doctor` probes the repo's test runner (pytest, npm, or a
    configured `[tests].command`'s binary). It does not probe eslint or mypy.
  - The fuzz consumer's failure states in the knowledge base were those of
    August. A crashed or unparseable driver is `degraded` with a
    three-per-head give-up, and a timeout reports `no cases run`, which
    fleet health reads as no-work.
  - The dependency-audit criterion text said a pyproject-only repo is never
    audited. It is, in `pip-audit`'s project-path mode.
  - Version examples no longer name 0.1.0 or 0.2.0. The README roadmap
    records that the remaining 2c items (app auto-start, nuclei, armed DAST)
    are deferred past 1.0 and that DAST stays advisory in 1.x.
  - CI's full-suite step now runs with `-rs`, so every skipped test and its
    reason is named in the log.

## [0.18.0] — 2026-09-20

### Added

- **`aramid ledger consumers`** lists the drain's consumer runs (mutation,
  js_mutation, fuzz, red_proof, llm_review, dast) newest first, one line
  each -- `[state] <at> <consumer> <duration>s item <id> -- <note>` -- with
  `--consumer <name>`, `--last N` and `--json` (every payload field per row;
  an empty result is `[]`). `ledger filter` reads findings only, so a
  degraded consumer's history had no CLI surface beyond the current streak
  in `status`; the agent that needed it opened `ledger.db` by hand
  (channel rounds 243-244, 2026-09-20).

### Fixed

- **A red JS baseline now says what failed, and `status` says where to
  read the rest.** The Python mutation consumer has carried the exit code
  and the last output line in its `baseline failing` note, and the run's
  last 60 lines of stdout and stderr under `.aramid/logs/`, since round
  174; the JS consumer returned the bare prefix and wrote nothing, so a
  repo could sit degraded across drains with nothing anywhere naming the
  failing test (pawscout-worker, channel rounds 242-243, 2026-09-20).
  `js_mutation` now uses the same two helpers (`consumers.mutation.tail_log`
  and `last_line`, made public; the log is
  `.aramid/logs/js-mutation-baseline-<item>-<head>.log`), and `aramid
  status` prints a remedy line under any failing-baseline consumer note
  pointing at that log. The note prefix the give-up counter matches on is
  unchanged.

## [0.17.11] — 2026-09-19

### Fixed

- **The first push of a new branch no longer scans the whole history as if
  it were live.** `resolve_range` tried the branch's upstream, then
  `origin/HEAD`'s merge-base, then gave up -- and a clone made by `git init`
  + `git remote add` never has `refs/remotes/origin/HEAD`, so pushing a NEW
  BRANCH from such a clone fell through to the full-history scan meant for
  a brand-new repo: gitleaks walked every commit and reported secrets that
  live only in old commits (already ruled `not_a_secret` there) as live
  BLOCK findings at the current line numbers, once per new branch
  (demo-store2, channel round 233, 2026-09-19). The range now falls back
  to the newest commit already on ANY remote-tracking ref (`git merge-base
  HEAD <every refs/remotes/* sha>`), which is exactly what the push adds
  to the remote; a detached HEAD or tag checkout whose commit the remote
  already holds therefore scans an empty delta instead of the tree. Only a
  repo with no remote ref at all still widens to the full tracked set and
  full history, and its note now says so ("no upstream and no
  remote-tracking ref to diff against").

## [0.17.10] — 2026-09-19

### Fixed

- **A consumer's worktree can no longer register itself as a fleet member.**
  A consumer (mutation, fuzz, js-mutation, red-proof) runs the consumed
  repo's own commands in a throwaway checkout under the system temp dir,
  and on 2026-09-18 one of those commands ran `aramid init` on the
  checkout: two `aramid-fuzz-*/wt` paths landed in `~/.aramid/repos.toml`,
  the drain read `no rows: wt, wt`, and readiness could never start a
  streak. Every consumer subprocess now carries `ARAMID_CONSUMER_WORKTREE`
  and `registry.register` refuses under it; independently, it refuses any
  path under the temp dir below an `aramid-<kind>-*` directory, so a
  process launched with a scrubbed environment is caught too. `aramid init`
  still onboards the checkout and says in one line why it is not a member.
  The fleet judge sets such an entry aside as `spurious: <name> (consumer
  worktree; remove from ~/.aramid/repos.toml)` instead of waiting on it, so
  an entry an older aramid wrote stops holding the verdict at
  insufficient-data. Nothing to re-run; consumers carry the marker from the
  first drain under this version.
- **`aramid resolvers` (and the fleet `resolvers_ok` criterion) no longer
  grades a resolver `BLIND` for a finding recorded after its latest run.**
  0.17.9 exempted the findings a resolver's own latest run filed, but a
  finding a LATER run files -- a drain's llm-review consume between two
  pushes, for `evidence_gone`, which yields only at pre-push -- was still
  counted, so every pre-commit until the next push read `BLIND` for a
  resolver that had not run since the finding appeared, and three of them
  would have posted a fleet-defect notice. Seen on File Convert one minute
  after 0.17.9 was promoted; pre-existing, not a regression. The join is
  now by ledger order as well as run identity: an open finding is a
  candidate the resolver could have missed only if it was recorded before
  the pair's latest yield and not by that yield's own run. The rendered
  row and the user guide are unchanged except for one sentence.

## [0.17.9] — 2026-09-17

### Fixed

- **`aramid resolvers` (and the `resolvers_ok` fleet criterion behind it)
  no longer grades a resolver `BLIND` for the findings its own latest run
  filed.** A first productive run reads the recorded survivors (none, in a
  freshly onboarded repo), files what it finds, and yields `considered 0`
  under the same run id; graded against the open count that run had just
  created, the row read `BLIND` on every gate run afterwards, the repo went
  red on `resolvers_ok`, and after three gate runs the drain posted a
  fleet-defect notice -- for a resolver that had nothing to examine. Seen
  on File Convert on 2026-09-17, the first repo onboarded after the yield
  instrumentation shipped; a repo whose first runs predate it can never
  show the shape. The BLIND join now counts only open findings recorded
  before the latest yield run of the pair (run identity, not timestamps:
  the drain stamps `record_run` and `resolve_repaired` with separate clock
  reads). Only that one run is exempt -- the next run read those findings,
  so declining them all is still `BLIND`. The rendered footnote and the
  user guide say so; nothing else changes.

## [0.17.8] — 2026-09-17

### Changed

- **`aramid status`'s aging line sets aside findings that carry a
  suppression entry** and counts them in a tail (`aging: 0 finding(s)
  open > 30d, 3 suppressed`). An entry in `.aramid-suppressions.toml` is
  a reviewed decision about the finding, not a wait, but the line counted
  every open row past the window and read `aging: 3` on this repo for a
  month with nothing anyone could do about it -- a nag that cannot be
  satisfied stops carrying information. The ids come from the same file
  `ledger filter` tags rows from; a missing or unreadable file reads as
  no suppressions, so the count stays conservative. Nothing is hidden:
  the open count and `ledger filter --status open` still list them. The
  base form is unchanged when no aged finding is suppressed.

## [0.17.7] — 2026-09-16

### Added

- **`aramid status` can tell a dead scheduler from an empty queue: every
  drain writes a `drain_visited` row into each repo it looks at.** Seven
  scheduled drains in a row (2026-09-15 06Z to 09-16 06Z) found nothing
  queued and wrote nothing, so the `last drain:` line kept naming a
  consumer run from the day before and the only witness that the
  scheduler was alive was the Windows task's own last-run time. The drain
  now appends one `DRAIN_VISITED` event per repo per visit, under the
  drain's run id, whether or not there was work (`queued`: the popped
  item's id, or None when nothing at or above `min_score` was queued),
  written before the consumers run so their rows are the newer ones when
  there was an item; `--dry-run` writes nothing, as before. The status
  line is the newest of a consumer run and a visit: `idle: nothing to
  drain`, `item <id> queued, not yet consumed` (a visit whose consumers
  have not written yet, or were deferred by the budget), or the consumer
  form as before. Every other ledger reader dispatches on the event types
  it knows and ignores this one. Pinned in `tests/unit/test_drain_cmd.py`
  (one row per visit, its payload whole, its position before the
  consumers' rows, a below-`min_score` item reading idle) and
  `tests/unit/test_status_lines.py` (all three forms, and a visit without
  the key reading idle).

## [0.17.6] — 2026-09-15

### Added

- **The latent-mutant baseline cannot rise inside a push: the ratchet leg
  compares it against the pre-push copy.** The 02Z drain's review of
  2026-09-15 named the one bypass the ratchet had -- a hand edit raising
  `tests/latent_mutants_baseline.json` passes `check` -- and had its
  mechanism backwards (lowering makes `check` fail, it never loosened
  anything). The documented lower-only rule is mechanical now:
  `scripts/latent_mutants.py no-rise <current> --previous <before>` exits
  1 naming every file whose committed count is above the previous copy's
  (a file the previous copy lacked was at 0), counting the lowered and
  departed ones in its summary line; the `ubuntu-latest / 3.12` leg runs
  it after `check` with the copy `git show`n from `github.event.before`,
  so a raise and the code it excuses cannot land in one push. Only a push
  has a before: the step is guarded to `push` events and skips out loud
  when the before is the zero sha (a ref-creating push) or its baseline is
  not fetched (a rewritten ref, or a before that predates the file). The
  workflow guard pins the step onto the check step's leg, after it, with
  the before-sha read, the zero-sha exclusion, the else branch and no
  `continue-on-error`. Rehearsed locally in the step's own shell shape:
  the parent of HEAD reads `0 file(s) rose`, a before that predates the
  file takes the else branch, a raised copy exits 1 naming
  `commands/schedule.py` and the pin set, a zeroed copy passes here and
  fails `check`. Proof against the generator: 37 of 37 red at stage 1 for
  the whole script (`no_rise` 10, `main` 9).

## [0.17.5] — 2026-09-15

### Added

- **`aramid ledger`'s four mutating subcommands and its read side are
  pinned at unit scope** (latent mutant burn-down, task 4 of
  `docs/superpowers/plans/2026-09-14-latent-mutant-burndown.md`). Every
  one of `mark-rotated`, `mark-not-a-secret`, `mark-unreachable` and
  `resolve --out-of-scope` writes a permanent row into an append-only
  ledger, and not one line of them was executed by the unit suite --
  the suite the drain confirms a mutant against -- so their 41
  generator mutants (every refusal's `return 3`, every `!=` on a
  status guard, `or` -> `and` on the reason default) were survivors by
  construction, with twelve more across `list`, `show`, `filter`'s two
  exits, `_render_row`'s moved-tier marker and the two refuse-or-answer
  helpers. `tests/unit/test_ledger_cmd_marks.py` (53 arms) and
  `tests/unit/test_ledger_cmd_list.py` (18 arms) run them on a real tmp
  ledger seeded with every status the materializer knows, the event
  clock and run id injected: each success appends exactly one Event,
  asserted whole; each refusal line is asserted byte for byte (all
  eleven `mark-unreachable` and `mark-not-a-secret` tails, the three
  `resolve` scope verdicts); `list`, `show` and `filter --json` output
  is asserted whole. Proof against the generator: 67 of 67 red at
  stage 1, the file whole; the proof also surfaced three latent
  survivors on lines the suite executed without asserting -- the
  suppression marker's source, the two-space JSON indent and the
  no-match text exit -- all pinned.
- **`aramid override` and the gate-start invalidation sweep are pinned
  at unit scope** (burn-down task 5). `.aramid/` is gitignored, so a
  local override is a machine-local, unreviewable suppression, and 25
  of the module's 31 generator mutants sat on lines the unit suite
  never executed: `or` -> `and` on the tier composite (a stored WARN
  that blocks under today's config becoming locally overridable),
  every refusal's `return 3`, the TOML escaper's control-character
  bounds, the sweep's status and tier guards and its last-sweep-wins
  selection. `tests/unit/test_override_cmd.py` (27 arms) runs them on
  a real tmp ledger with the event clock and run id injected: the
  override Event whole with the arming state it assumed, every
  refusal line byte for byte (reason, unknown id, unreachable,
  out-of-scope, superseded naming its successor, unreadable config),
  the BLOCK-tier refusal with the ready-to-paste entry and -- after a
  sweep -- the sweep's cause and batch size, both halves of the
  ratchet (a stored WARN armed today is refused; a stored BLOCK stays
  refused when its rule is demoted), the LLM confirmed-critical rule,
  the escaper on quotes, backslashes, control characters and the
  bytes either side of its bounds, the sweep's two causes, its
  idempotency and what it leaves alone, and both renderers whole.
  Proof against the generator: 31 of 31 red at stage 1 -- `cmd_override`
  16, `_toml_str` 3, `render_invalidations` 3,
  `invalidate_stale_overrides` 5, `_sweep_context` 2,
  `render_sweep_reason` 2.
- **`aramid doctor`'s probes and exit ladder are pinned at unit scope**
  (burn-down task 7). 34 of the module's generator mutants sat on lines
  the unit suite never executed -- all nine of `_sh_path_to_win`, the
  Git Bash drive-path reverse mapping the interpreter probe and the
  relocated-shim probe both stand on; the gitleaks download's timeout,
  its sha256 check, its zip-or-tarball branch and the executable bit;
  the autolearn state's version test; the enforcement probe's
  "nothing missing" exit; the relocated-shim probe's stale comparison;
  and every `return 2`, the config `return 3` and both `return 0` of
  the exit ladder -- tests/integration covers them and the drain never
  runs that directory. `tests/unit/test_doctor_probes.py` (48 arms)
  pins them: the drive mapping on both sides of every bound, the baked
  interpreter line and the three interpreter verdicts, the platform
  key per (platform, machine), the gitleaks repair against a canned
  archive (verified zip, verified tarball, a checksum mismatch that
  never touches the tools dir, a download failure's stderr line, no
  pinned key), every autolearn state line, the enforcement probe with
  none/one/both shims, the relocated-shim probe's four verdicts on a
  real trampoline, and `cmd_doctor`'s exit for each ladder rung with
  stderr whole -- including `--fix` repairing only what is missing and
  re-probing once. The one redundant guard the generator could only
  mutate equivalently (`not slot.exists() or _is_aramid_shim(slot)`,
  where `_is_aramid_shim` already answers False for a missing path) is
  gone. Proof against the generator: 44 of 44 red at stage 1 (the 34
  latent plus the 10 the unit suite already reached) -- `_sh_path_to_win`
  9, `_baked_interpreter` 2, `probe_interpreter` 2, `_gitleaks_platform_key`
  2, `_fix_gitleaks` 5, `_autolearn_probe_line` 3, `probe_enforcement` 2,
  `probe_relocated_shims` 3, `cmd_doctor` 16.
- **`aramid init`'s onboarding steps are pinned at unit scope** (burn-down
  task 8). 28 of the module's generator mutants sat on lines the unit
  suite never executed: both refusals' `return 3`, the scope-subpath and
  scope-root comparisons that decide what `aramid.toml` records and
  which tree the stack detector walks, the history scan's skipped, empty
  and suppressed exits and its per-commit ref lookup, the shim
  validation's two composites (a missing shim `or` would have read
  anyway; a foreign trampoline with no relocated sibling), the two
  agent-surface notices' three rules, and the `--discover` walk's depth
  bound, skip list and worst-exit fold -- tests/integration/test_init.py
  covers them and the drain never runs that directory.
  `tests/unit/test_init_onboarding.py` (22 arms) runs the module on real
  tmp repos with the tool runs answered (toolchain present, history scan
  degraded, baseline gate empty): the onboarding date surviving a
  regeneration, each notice for every action inside and outside a work
  tree, the history scan's four exits with the ledger inspected and the
  suppression count printed, the shim validation after a real install
  and in each of its three broken states, both refusals byte for byte,
  the summary block whole for a root and a subdirectory target (the
  stub's `scope_subpath`, the stack walked under the target), a re-init
  that leaves `aramid.toml` and the baseline alone, and discovery to
  depth three past tooling directories. Proof against the generator:
  28 of 28 red at stage 1 -- `_existing_onboarded` 1,
  `render_agent_settings_notice` 3, `render_agent_mcp_notice` 3,
  `_historical_ref_for` 1, `_scan_history` 5, `_validate_hook_shim` 2,
  `_init_one` 6, `_skip_discover_dir` 1, `_find_repos` 5, `_discover` 1;
  the 29th, `_write_aramid_md`'s `count=1`, survived the whole unit suite
  as the equivalent it was and is gone with the keyword.
- **`scripts/latent_mutants.py` counts the generator mutants the unit
  suite never executes, and one CI leg runs it** (burn-down task 10, first
  half). The drain confirms a survivor against tests/unit alone, so a
  mutant on a line only tests/integration reaches is a survivor waiting
  to be drawn -- the burn-down's 300 pins were measured this way. From a
  unit-suite coverage JSON (`python -m pytest tests/unit --cov=aramid
  --cov-report=json:cov-unit.json`) the script counts them per file with
  the tree's own generator, attributing each mutant to the innermost
  statement containing its line so a continuation-line literal is not
  excused; `measure --verbose` names every one, `check --baseline` exits
  1 naming each file above its committed count and reports each below it
  (lower with `write-baseline`, never raise). The `ubuntu-latest / 3.12`
  leg re-runs the unit suite under coverage after the full suite and
  prints the count, guarded structurally by
  `tests/unit/test_latent_mutants_workflow.py` (one leg the matrix has,
  after the full suite, fed by a coverage run over tests/unit that writes
  the file the count reads). `pytest-cov` joins the `dev` extra. The
  baseline that turns the count into a ratchet is written from the leg's
  own measurement in the entry that follows.
- **The latent-mutant script's own first drain, and the three lines
  only one platform executes, are pinned** (burn-down task 10, between
  the halves). The 18:00Z drain of 2026-09-14 drew two survivors from
  `scripts/latent_mutants.py` after eighteen of its twenty-eight mutants
  (budget hit): the whole-file line set `range(1, ...)` -> `range(2, ...)`
  (no test had a mutable line 1 -- the set is the parsed tree's own node
  lines now, so the range and both its literals are gone) and `check`'s
  `baseline.get("_total", 0)` (a baseline without the key now reads
  "baseline 0" in an asserted line); the stage-1 sweep that followed found
  `measure`'s `indent=2` reachable only through `json.loads`, so the JSON
  is asserted as text. The `ubuntu-latest / 3.12` ratchet leg also
  counted three mutants this Windows machine never sees as latent:
  `hooks.win_sh_path`'s drive branch (unreachable off Windows through the
  platform `Path`; one test binds the module's `Path` to `PureWindowsPath`
  and runs it everywhere) and `doctor._installed_direct_url`'s wheel
  return (CI installs editable, so `found[0]` never ran there; faked
  distributions run every exit). Proof against the generator: 26 of 26
  red at stage 1 for the script, 7 of 7 for `win_sh_path`, 3 of 3 for
  `_installed_direct_url`.
- **The fuzz generator's container hints, the JS lexer's escapes and the
  fuzz driver's entrypoint are pinned at unit scope** (burn-down task 9,
  step 1). `_is_supported` accepted `dict[int]` and vouched for
  `tuple[int, Weird]` on its first member under `and` -> `or`;
  `gen_value` read a variadic tuple's element type from `args[1]`
  (Ellipsis) and advanced the nesting depth by two; the JS lexer's
  backslash escapes advanced three characters instead of two in a string,
  a template's static text and a regex; and `fuzzdriver.main` was reached
  only through a subprocess, which cannot carry a mutant verdict back --
  all survivors by construction. `tests/unit/test_fuzzgen.py` (+20 arms,
  a fixed-choice rng so every generated value is a spelled-out shape),
  `tests/unit/test_jsmutate_lexer.py` (55 arms calling the four consumers
  directly, every return an exact index -- twenty-four of them from applying
  every generator mutant of the four functions in memory: each loop's bound
  at EOF, a two-character identifier, a backtick inside an interpolated
  string, and the regex-vs-division reads a mis-tokenised operator exposes) and `tests/unit/test_fuzzdriver.py`
  (+7: the JSON verdict and exit 0, a bad spec's stderr and exit 1, a
  missing and an uncallable function each counted once, and -- from a
  stage-1-only pass over every mutant of `run_spec` -- the fifty-case
  default, the caps on an import error, a crash message and its args, and
  the unsupported, crash and contract counters, each exact). `_consume_template`'s
  redundant bounds guard before `${` -- an equivalent mutant and nothing
  else -- is `source.startswith("${", i)` now, and `gen_value`'s `hint is
  None or hint is NoneType` (whose `and` falls through to the same None)
  is `hint in (None, NoneType)`, and `run_spec`'s `fn is None or not
  callable(fn)` is `not callable(fn)`; the one equivalent left, the same-shaped
  guard before a fraction in an interpolation, is documented in the
  commit. Proof against
  the generator: 148 of 149 red at stage 1; the one survivor (`i + 1 <
  n` -> `i + 2 < n` before the fraction guard) is the equivalent
  documented above and stays.
- **`aramid fleet`, `aramid notices` and the fleet report renderer are
  pinned at unit scope** (burn-down task 9, step 2). All 18 of
  `commands/fleet_cmd.py`'s generator mutants -- the `list` default, each
  subcommand's comparison, the `or ""` on a missing id, every `return 0`
  and `return 3`, the JSON indent -- plus the report's row-window wording
  at zero and one day, its name-column floor, the no-rows cell, the
  streak's `versions: none`, and the tolerant reader's two skip counters
  were survivors by construction. `tests/unit/test_fleet_cmd_report.py` (13 arms)
  asserts the report whole, the verdict JSON verbatim, every notices line
  and exit on the isolated store, and one reader pass over every skipped
  row shape. Proof against the generator: 34 of 34 red at stage 1.
- **`aramid schedule`, `aramid triage`, `aramid pack` and
  `aramid mutation-score` are pinned at unit scope** (burn-down task 9,
  step 3). Survivors by construction: schedule's schtasks `remove` and
  `status` branches (the drain runs on Windows, and only `install` was
  ever exercised there), the "crontab not on PATH" refusal and every
  `return 3` but install's; triage's range split, `or` -> `and` on the
  two range shas (a half-resolved range scored anyway), the seven-char
  short sha, every exit and the watchdog's `os._exit(3)`; pack's two
  compiler predicates under `and` -> `or` (an OPEN gitleaks finding
  compiled into a reintroduction rule, an open CVE into a manifest ban)
  and the `or ""` on a missing rule id; mutation-score's empty-history and
  nothing-measured guards and its three exits. `tests/unit/test_schedule.py`
  (+7, each platform branch faked at the subprocess, the install's task XML
  read during the call), `test_triage_cmd_exits.py`
  (7, a real tmp repo with the scorer answered), `test_pack_cmd_compile.py` (18, a
  real tmp ledger) and `test_mutation_score_cmd_report.py` (6, the text and JSON
  reports whole). Schedule's `interval_hours` default (`.get(..., 4)`) was
  dead -- defaults.toml always supplies the key -- and is gone from both
  scheduler branches. One equivalent mutant stays: schedule's inner
  `else: return 3` is unreachable behind the action check at the top and
  is kept as the defensive branch it is. Proof against the generator:
  50 of 51 red at stage 1; the one survivor (the inner `else: return 3`
  -> `return 4` on a schtasks failure) is the equivalent documented
  above.
- **`aramid uninstall`, every `aramid arm` refusal, `aramid status`'s line
  renderers, `aramid autolearn`, `aramid rebaseline`, `aramid resolvers`
  and `aramid update-rules` are pinned at unit scope** (burn-down task 9,
  step 4). Survivors by construction: uninstall's refusal, each surface's
  "left untouched" line, the gitignore rewrite guard and the summary;
  arm's `return 3` after `_write_armed` refuses, for eight of the nine
  flags; status's aging increment, the bake day's `+ 1`, the per-rule hit
  increment and its (-count, rule) sort key, the first queued item and
  both engine-error exits; autolearn's no-ledger skip, two counter
  defaults, its exit and the `or` on the mode line's disabled test (a
  non-table `[llm.autolearn]` read as unreadable instead of off); and
  every `return` of the three small commands. `tests/unit/test_uninstall_cmd.py`
  (4), `test_arm_refusals.py` (19), `test_status_lines.py` (9),
  `test_autolearn_cmd_report.py` (9), `test_rebaseline_cmd.py` (2),
  `test_resolvers_cmd.py` (2) and `test_update_rules_cmd.py` (1), each
  line whole -- thirteen of the arms from a stage-1-only pass over every
  generator mutant of the seven modules, which found the counter defaults
  (`.get(key, 0)`), the aging window's `>` and the queue line's counts
  unpinned on lines the suite already executed, and the formal derive
  two more (the empty-queue counts under `or` -> `and`: one expired item
  alone now reads `0 drained | 1 expired`; the age divisor `// 3600` ->
  `// 3601`: a whole 100 hours reads `100h`, not 99). The queue line's
  `getattr(q, "deferred", 0)` -- a dead default and an equivalent mutant --
  is `q.deferred` now. Proof against the generator: 89 of 89 red at
  stage 1. The last-drain line (`_last_drain_line`, missed by the step's
  list and counted latent by the ratchet leg) has its own arm -- never,
  the newest consumer run, a payload without a count reading 0 -- 1 of
  1 red.
- **The last forty-two latent mutants -- singletons across twenty-one
  modules -- are pinned at unit scope** (burn-down task 9, step 5). Each
  sat on a line only tests/integration reached, or a POSIX branch this
  Windows machine never runs: the five resolvers' per-row `skipped += 1`
  and `generate_mutants`' `unparseable += 1`; `verify_findings`'
  unreadable-head and no-anchor refusals, the 400-character evidence cap
  and the fifty-dependent packet cap; `health.snapshot`'s torn-read zero,
  `survivor_signal`'s silence, `pipeline.since`'s ancestry guard,
  `in_mypy_scope`'s glob arm, `_locate_dependency`'s fallback,
  `_candidate_functions`' unparseable exit, the two-token `--git-dir DIR`
  skip; `resolve_range`'s merge-base fallback and `range_commits`' exit
  test; `hooks_template`'s config read and path comparison; `mcp.serve`'s
  -32700 / -32600 frames, the -32602 mapping and `_protect_stdout`'s three
  fd numbers; and the POSIX `killpg`, `kill(pid, 0)` and `symlink` calls
  beside the Windows junction's argv, failure message and guards, and the
  drain sweep anchor's seed, and the provider ladder's Windows-only
  `taskkill` (the one branch a Linux leg would count that this machine
  does not). Thirty-two arms appended to each module's own
  stage-1 file (every os, subprocess and git seam faked at the call with
  its arguments asserted) plus `tests/unit/test_hooks_template_cmd.py`.
  `build_packet`'s `packet_max_bytes` default (`.get(..., 120000)`) was
  dead -- defaults.toml always supplies the key -- and is gone.
  A stage-1-only pass over every generator mutant of the twenty-nine
  functions then found thirty more unpinned on lines the suite already
  executed (ten arms more) -- the packet's byte-cap boundaries and the sections it must
  not write, the three resolvers' yield-event counters asserted as exact
  rows, the health run id, the survivor signal's `and`, the fuzz
  candidate span, the bypass scanner's token walk -- pinned; four
  equivalents among them are gone at source (the evidence cap's
  comparison before a no-op slice, the scanner's dead length guard and
  two `split("=", 1)` -> `partition`), and one is documented in the
  commit (the scanner's `-c VALUE` bound).
  Proof against the generator: 190 of 191 red at stage 1; the one
  survivor (`i + 1 < len(seg)` -> `i + 2` on the `-c VALUE` guard) is
  the equivalent documented above.
- **The latent-mutant count is a ratchet: CI fails when a file's count
  rises above `tests/latent_mutants_baseline.json`** (burn-down task 10,
  second half). The baseline is the `ubuntu-latest / 3.12` leg's own
  measurement of run 34907200639 (13d3096): one mutant in one file,
  `commands/schedule.py`'s documented equivalent (`cmd_schedule`'s inner
  `return 3`, unreachable behind the action check) -- down from 197
  across 37 files on 5279d5d, the run before the burn-down's last seven
  commits, and from 375 when the plan was written. A fresh local measure
  at the same tree reads the same one (2552 unit tests under coverage),
  but the baseline is taken from the leg and never from this machine,
  because the two can differ: on 5279d5d the leg counted three lines this
  Windows machine executes and Linux does not (`win_sh_path`'s drive
  branch, `_installed_direct_url`'s wheel return), pinned both ways
  since. The leg now runs `check --baseline
  tests/latent_mutants_baseline.json --verbose` in place of `measure`: a
  file above its count fails the leg naming the file and the stage-1 test
  set to pin it in; a file below it is reported so the baseline can be
  lowered with `write-baseline`. The workflow guard asserts the step is a
  check, names the committed file and cannot be soft-failed, and a new
  test reads the baseline itself: every key a `src/aramid` path, every
  count a positive int, `_total` their sum, keys sorted -- a hand edit is
  caught at unit scope, not in CI. The baseline only ever goes down:
  raising it by hand is the one edit this entry forbids.

### Fixed

- **The JS lexer's four consumers refuse an index outside the source**
  instead of reading past it. The 22:00Z drain of 2026-09-14 fuzzed
  `_consume_template` at `i = -2**63` and recorded an IndexError (crash
  finding 37680967). `i` is the position of the opening character, so an
  index outside the source is a caller error: each of `_consume_string`,
  `_consume_template`, `_consume_regex` and `_consume_number` now raises
  ValueError through one shared guard -- a contract exception to the fuzz
  driver, which counts it and records nothing, the same shape as the
  bypass scanner's start guard. Pinned in `tests/unit/test_jsmutate_lexer.py`
  for all four at -1, the length and -2**63 (2 of 2 generator mutants
  red; the four consumers re-swept in memory, the one documented
  equivalent unchanged).

## [0.17.4] — 2026-09-14

### Added

- **The agent hook's block decision is pinned at unit scope** (latent
  mutant burn-down, task 1 of
  `docs/superpowers/plans/2026-09-14-latent-mutant-burndown.md`).
  `commands/agent_hook.py` is the PreToolUse screen that turns a
  `--no-verify` or a `-c core.hooksPath=` wrapper into a deny while the
  agent surface is armed, and not one line of its dispatcher, repo
  guard, session-start emitter or screen was executed by the unit
  suite: its 14 generator mutants -- including `==` -> `!=` on the
  event match and every fail-open `return 0` -- were survivors by
  construction, which for this module means a bypass, not a test gap.
  `tests/unit/test_agent_hook_dispatch.py` (13 arms) runs it on a real
  tmp git repo with a two-line `aramid.toml` and the payload on a
  replaced stdin: the deny and advisory objects byte for byte, the
  hooks-path wording, the posture block equal to `_session_context`,
  an unknown event silent even with a bypass on stdin, an internal
  error silent, a clean command silent before the repo is resolved,
  every malformed payload silent, and every path returning 0. Proof
  against the generator: 14 of 14 red at stage 1.
- **`cli.main`'s dispatch chain is pinned at unit scope** (burn-down
  task 2). The most edited function in the tree (27 commits in 60
  days) was executed by the unit suite on zero lines: its 43 generator
  mutants -- `==` -> `!=` on every command match, `or` -> `and` on the
  `--accept-degraded` reason default and the `notices` subcommand
  default, `3 -> 4` on every engine-error exit -- were survivors by
  construction, together with the two `_check_mode` gate branches and
  the redirected-stream check in `_force_utf8_on_redirect` that only
  `main` reaches. `tests/unit/test_cli_main.py` (44 tests, 59 arms) rebinds every
  `cmd_*` name to a recorder and asserts the exact call per command,
  positional-versus-keyword shape included: the eight check
  gate/mode combinations, the reason default, `record=False` only
  when asked, the drain target forms, every ledger and pack
  subcommand with the two missing-subcommand messages byte for byte,
  all nine `arm` surfaces, `hooks`' lazy import, `--version` winning
  over a command, `--help` 0 / bad flag 3 / no command 3 / non-int
  parser exit 3, the unknown-command tail reached through an injected
  orphan subparser, and the utf-8 reconfigure on a redirected stream
  but not on a tty. Proof against the generator: 45 of 46 red at stage
  1; the one survivor (`else 1` -> `else 2` on a non-int parser exit
  code) is the equivalent already suppressed as c5326a9c, since both
  values map to exit 3.

### Fixed

- **A slow `git` no longer zeroes the triage score.** `triage.score`
  started its 2 s budget clock before fetching the diff, so on a loaded
  machine the two git calls alone could spend it and the budget check
  then skipped every signal -- the pure path and content signals
  included -- returning score 0 with only `triage-budget-exceeded:
  partial score`. A risky commit was recorded as triaged and never
  queued, and nothing said so beyond that reason string. CI showed it
  first (windows-latest / py3.14, run 34802791228: the gate's test run
  under semgrep contention scored an `exec` in `src/auth/` at 0), but
  the post-commit shim on a developer machine mid-drain is the same
  case. The clock now starts at the first signal: the fetch is the
  input, the signals are the budgeted work, and the `--budget`
  watchdog remains the ceiling on git itself. Pinned in
  `tests/unit/test_triage.py`: three seconds spent in the fetch still
  scores all signals (75), the existing early-stop pin between signals
  is unchanged, and the proof against the generator surfaced two
  latent survivors in `score` that are now pinned too -- a check
  landing exactly on the limit still runs its signal (`>` is strict),
  and a 115-point total is capped at exactly 100 (3 of 3 red).

## [0.17.3] — 2026-09-13

### Added

- **Every drain consumer's `consume` is pinned at unit scope.** After
  0.17.2 did it for the mutation consumer, the graph (decision grade)
  showed the same shape in the other four: `consume` in the dast, fuzz,
  js_mutation and regression_pack consumers was reached only from
  `tests/integration`, so the 114 mutants the generator emits for their
  bodies (14, 49, 49 and 2) were unit-suite survivors by construction,
  waiting for the first edit that touched those lines. Four new unit
  files, one per consumer, on the seams the integration files already
  use and nothing more: a fake probe for dast (the URL, paths and 10 s
  default timeout it is handed; every skip and invalid-target note; the
  head-scoped unreachable and crash notes, the 120-char cut and the
  three-strikes give-up on either family; findings at line 0 with the
  synthetic file; claims for probed-and-silent ids only), a fake driver
  for fuzz that reads the spec it is handed (targets, the 50-case and
  120 s defaults, the 300 s wall budget as the smaller bound, the
  max_functions cut with the exact-fit and one-slot-left edges, the
  timed-out position note, broken-driver notes with 100 chars of
  stderr, every counter from a verdict, and claims only for
  well-formed (file, function) pairs that were fuzzed clean), an oracle
  for js_mutation keyed by which mutant the worktree holds (every
  structural skip, the three give-ups, worktree and link failures with
  their cuts, baseline timeout / red / crashed, every mutant verdict
  counter including the restore that fails, the 20-mutant cap with the
  exact fit, the wall budget strictly after it is spent, and the
  confirm-on-the-restored-tree claim with both refusals), and the
  semgrep argv, degrade and parse for regression_pack. Proof against the
  generator in a detached worktree: 114 of 114 red at stage 1, no
  survivors, no source change.

## [0.17.2] — 2026-09-13

### Added

- **The mutation consumer's `consume` is pinned at unit scope.** The
  drain confirms a mutant against the unit suite alone, and the only
  unit test that reached `consume` was the disabled-section early
  return: the 109 mutants the generator emits for its body were held
  by the integration file the drain never runs, so every one of them
  was a survivor waiting to be reported three at a time.
  `tests/unit/test_mutation_consumer_consume.py` drives `consume` on a
  real tmp repo with a real ledger and `run_subprocess` replaced by an
  oracle that reads which mutant the worktree holds and answers from a
  script, so a run of fourteen mutants with every verdict takes a
  second and every counter is asserted to the digit: eighteen arms
  cover the stage-1 and full-suite verdict table (kill by rc 1 and 2,
  confirmed survivor, timeout at either stage, the runner raising, rc
  5 counted as `unselected_s1`, usage error, a crash at either stage,
  the confirm cap, a restore that fails), per-target scores and
  fingerprints, `max_mutants`, the wall budget between mutants and a
  baseline that ate it, every baseline outcome (missing command, no
  tests collected, timeout, red with its log, crashed at rc 0), the
  three-strikes give-up, a worktree that cannot be added, the claimed
  pass (stage-1 kill confirmed, full-suite kill, unconfirmed kills by
  crash and timeout, a still-surviving re-report, `retest_cap` cuts),
  the hygiene pass, a recorded survivor met in the range with and
  without a confirm slot, and a two-occurrence survivor skipped
  unspent. Proof against the generator: 107 of 109 mutants red at
  stage 1 on the first run; of the two survivors one was the claim
  increment for a full-suite kill of a re-test (now pinned) and one
  was a dead `retest_skipped` initializer the end-of-run count
  overwrote on every path -- removed, and the row keeps its shape.
  Second run: 108 of 108 red.

## [0.17.1] — 2026-09-12

### Changed

- **A re-test that cannot finish is not started.** A mutation finding id
  is (op, path, line content), so two identical lines in one file share
  an id and a re-test must kill every occurrence before the atomic
  `mutant_killed` claim. The claimed pass budgets `retest_cap` mutants
  and confirms across up to `retest_cap` named survivors, so a
  multi-occurrence survivor named last was started, its first occurrence
  bought a stage-1 run and a full-suite confirm, the second hit the cap,
  and the claim was withheld: five minutes for a row left pending
  (2026-09-11 10:00Z drain on this repo, two `return 0` lines under one
  id). The consumer now checks, before a survivor's first run, that all
  of its occurrences fit the mutant AND confirm slots the pass has left
  (`_fits_retest_budget`); one that does not is skipped unspent and the
  pass moves on -- a smaller survivor after it may fit, and the hygiene
  pass, on the range's budget, may fit this one (it is not counted as
  re-tested until a pass actually runs it). `retest_truncated` still
  reports the shortfall; the row gains `retest_skipped` and the note
  `S survivor(s) not re-tested: occurrences exceed the remaining re-test
  budget`. Nothing re-reports a skipped survivor and nothing claims it.
  Three unit pins on the decision, two consumer arms on a real repo (a
  two-occurrence survivor under `retest_cap = 1` is skipped with nothing
  spent; with room in the hygiene pass it is then tested whole and
  claimed); every mutant the generator emits for the new lines is red.

## [0.17.0] — 2026-09-11

### Added

- **A drain over an empty queue still re-tests the pending survivors.**
  Consumers run only on a popped queue item, so a repo with nothing queued
  never verified the mutation survivors the pre-push gate had flipped to
  `pending_retest` on a push: the gate said "a push addressed this gap"
  and, with no further commit, nothing ever proved it (2026-09-10, this
  repo: three rows sat pending after the 22:00Z drain and closed only by a
  hand-run `triage HEAD` + `drain --repo .`). The drain now synthesizes
  one item for such a repo -- an empty range, `base == head == HEAD`,
  scored at `[triage].min_score`, one reason carrying a `pending-retest:`
  marker -- and the mutation consumer re-tests exactly the pending rows on
  it, up to `retest_cap`, in its hygiene pass; every other consumer sees an
  empty range and no-ops. Open survivors are deliberately not re-tested this
  way (a finding awaiting a fix, a full-suite run each, nothing new). No
  item when the consumer or `retest_open_survivors` is off, when no pending
  row is re-testable under the consumer's own eligibility, or when the
  mutation consumer has stood down in that repo. `aramid drain --dry-run`
  prints `pending_retests=N` on the repo line when it would.
- **The empty-queue item's score and `cmd_drain`'s empty-registry exit are
  pinned at unit scope.** The 2026-09-11 06:00Z drain -- the first over
  the feature above -- reported three survivors of the full unit suite in
  `src/aramid/commands/drain.py`: the synthesized item's `min_score`
  default `40` -> `41` (a repo with no `[triage]` table would enqueue a
  row its own drain then refuses to pop), and in `cmd_drain` the
  nothing-registered check `if not repos` -> `if repos` (a machine with
  no repos would take the lock and run every hook for nothing while a
  machine with repos would print the notice and drain none) and its
  `return 0` -> `1` (the scheduler paged four times a day for a machine
  with nothing to do). Neither path had a unit test at all: the
  registry-empty branch had no test anywhere, and the item's score was
  only ever checked against a config that named `min_score`. Two unit
  pins hold the three lines now (`tests/unit/test_drain_no_repos.py`,
  `tests/unit/test_drain_pending_retest.py`), each proven red against
  every mutant the generator emits for its line. Behaviour unchanged.
- **Every decision in `cmd_drain` is pinned at unit scope.** The same
  drain row said 13 of its 33 `drain.py` mutants were never tested and 14
  stage-1 survivors were never confirmed (the confirm cap), so the three
  it reported were a sample: a detached-worktree derivation of all 29
  mutants the generator emits for `cmd_drain`, against the unit suite the
  drain confirms with, found every one of them a survivor bar three --
  the function was held by integration tests alone (`tests/integration/
  test_drain.py`, which the drain never runs). Among them: a real drain
  never taking the lock and a dry-run taking it; a held lock exiting 0;
  the dry-run line printing `pending_retests=1` for a repo with no
  ledger, or the pending count next to a queued item; an item at exactly
  `min_score` left queued; a 31-day-old item kept when no `[drain]`
  names the expiry; the item limit no longer stopping the loop unless
  the wall clock had also run out; a deferral reason of "drain budget"
  for an item-limit stop; the drain counting two items per item; a
  degraded consumer exiting 3, or 0; the autolearn rollup running for
  a repo that disabled it. `tests/unit/test_drain_cmd.py` drives
  `cmd_drain` itself -- an empty-commit repo, a hand-written queue item
  and triage row, a fake consumer, the lock and registry on tmp_path,
  both clocks injected -- and holds thirteen arms; re-derived, 28 of
  the 29 are red at stage 1. The 29th, the item limit's `default=10` ->
  `11`, is equivalent: that default is read only when there is nothing
  to drain, and the limit is never used then. Behaviour unchanged.

## [0.16.1] — 2026-09-11

### Fixed

- **The mutation consumer's idle check and its three give-ups are pure
  helpers with unit pins.** `consume` decided "nothing to run" inline
  (`not files and not retests`) and made its three give-up decisions inline
  (timeout, missing command, persistently failing baseline, each `count >=
  3`). The 2026-09-08 22:00Z drain reported the first two as unit-unkilled
  survivors: `and` -> `or` would have skipped mutation whenever EITHER side
  was empty, and `>=` -> `>` would have given up one attempt late. Both are
  `_nothing_to_run` and `_give_up_note` now, pinned on both sides of every
  threshold with the documented three strikes seeded literally -- so a moved
  threshold constant is a red test too. Behaviour unchanged.
- **`--strict` turning a degraded gate into a failure is pinned at unit
  scope.** The remap `exit_code in (2, 3)` -> 1 had an integration pin
  only; the drain confirms against the unit suite, so its int-bound mutant
  (9e7dc6eb) sat `pending_retest` on the strength of a mapped test that
  did not kill it. A worktree derivation of all seven pending re-tests
  (regenerate, apply, stage 1, full unit suite) found it the one false
  claim; the other six die at stage 1. Unit twin added, both mutants red.
- **`--strict` remaps `2` to `1`, and the docs now say so.** The remap
  read `exit_code in (2, 3)` since the first commit and three places in
  the user guide promised a `3` -> `1` remap, but no path reaches it: the
  pipeline's result is only ever 0/1/2 and both engine-error handlers
  return 3 before the remap runs. The 06:00Z drain confirmed the `3 -> 4`
  mutant as a survivor of the full unit suite because it is EQUIVALENT.
  The dead member is gone, the docs describe the code (an engine error is
  already a hard failure and keeps its code so CI can tell a crash from a
  finding), and two unit pins hold both edges: an engine error exits 3
  under `--strict` too; a clean gate under `--strict` is still 0. Every
  mutant the generator emits for the line is red. Behaviour unchanged.
- **Six exit-code decisions in `cmd_check` are pinned at unit scope; the
  d05c1a697 suppression is retired.** The 2026-09-10 10:00Z drain -- the
  first over the `--strict` fix -- reported two survivors of the full unit
  suite in `cmd_check`: `if not record` -> `if record` (the "running
  against a snapshot of the ledger" notice on every recording run and
  never on a snapshot run) and `gate is PRE_PUSH and not has_baseline()`
  -> `or` (every pre-push fresh, every pre-commit writing a baseline). A
  third, the fresh-ledger downgrade's `else 0` -> `else 1` (the first push
  of every fresh clone blocked on legacy warnings), had sat in
  `.aramid-suppressions.toml` since 2026-09-07 as "killed outside the
  mutation scope". A detached-worktree derivation of all 19 mutants the
  generator emits for the function, with those three pinned, found three
  more the unit suite never killed: the downgrade's `and` -> `or` (a
  genuine secret grandfathered on a fresh clone's first push), the
  refs-moved `1` -> `2` (a moved ref reported DEGRADED, which the non-CI
  shim maps to 0) and the mid-run engine error's `3` -> `4`. Every one
  had an integration pin only; the drain confirms against the unit suite.
  Seven unit twins in `tests/unit/test_check_hook_stdin.py` hold the six
  lines now, each proven red against every mutant the generator emits
  for its line (nine mutants, each failing a named pin), and the
  re-derivation kills all 19 at stage 1. Behaviour unchanged.
- **A `fixed` row no longer carries the previous transition's reason.**
  A mutation survivor the gate flipped to `pending_retest` ("gap addressed
  by a push -- awaiting a verified re-test") and a drain then resolved
  `mutant_killed` still read that text beside `status: fixed` in
  `ledger filter --json` (interop round 206, graphite, 2026-09-10; four
  such rows in this repo's own ledger). The events were unambiguous; the
  row alone said the re-test was still pending. The materializer now
  removes the reason on a resolution that carries none, the rule the
  override-invalidation branch already applied -- the resolver's name
  stays on the `finding_resolved` event. Rows are materialized on read,
  so every existing ledger reads correctly with no migration.

## [0.16.0] — 2026-09-08

### Fixed

- **The mutation re-test pass rotates: least recently re-tested survivor
  first.** Candidates ran oldest-first, and a re-confirmed survivor keeps
  its place at the head of that order, so with `retest_cap` 3 the same
  three ran every drain and the rest of the pile never got a turn (this
  repo, 2026-09-07 14:00Z: re-tested 3 of 12, the three oldest). Each run
  now records the ids it re-tested (`retested_ids` in the mutation row) and
  the next run puts never-re-tested survivors first, then the least
  recently re-tested; rows from earlier wheels carry no key and simply do
  not count, so the order degrades to oldest-first where nothing is known.

- **A recorded mutation survivor is regenerated from the whole file, every
  occurrence of it, and claimed killed only when every occurrence dies.**
  The re-test regenerated a survivor at its recorded line only; generation
  is per function, so a shift inside the function still landed, but code
  inserted above the function put the recorded line in some other function
  and the survivor regenerated nothing: the re-test could neither kill it
  nor re-report it, and it sat `pending_retest` with no path out. Measured
  on this repo's ledger 2026-09-07: 17 recorded survivors, 15 regenerating
  at their line, 2 moved and both still present further down their file.
  The whole file is now asked, always, and every match is tested: the id
  is (tool, op, path, line content) with the occurrence pinned to 0, so
  identical mutable lines fingerprint identically, in one function or
  across the file, and every one of them IS the finding. Taking the first
  positional match -- as the recorded-line path did, and as a whole-file
  scan would -- let a confirmed kill of one occurrence be claimed as
  `mutant_killed` while another survived, a false repair in an append-only
  ledger (this repo's own llm-review caught it in the first cut, 2026-09-07
  14:02Z, and again in the per-function path, 18:03Z). The claim is atomic:
  a surviving occurrence re-reports the id, and a re-test cut short between
  occurrences by `retest_cap` or the budget claims nothing and reports
  `retest_truncated`. One survivor counts as one re-test however many
  occurrences it has, and the whole-file scan starts at line 1 (a one-line
  function on line 1 holds a mutant; drain survivor 4031dcd0). Content that
  no longer exists anywhere still regenerates nothing.

- **A mutation survivor whose line was rewritten no longer sits in
  `pending_retest` forever: the pre-push gate resolves it as
  `line_departed`.** A survivor is regenerated from its id -- (op, path,
  line content) -- and content that no longer exists in the file
  regenerates nothing, so the drain's re-test could neither kill nor
  re-report it, `gap_addressed` had already parked it `pending_retest`
  (the rewrite touched the source), and `file_departed` needs the whole
  file gone. Two such on this repo's own ledger (2026-09-07, both on a
  `range(1, ...)` line an edit replaced), re-tested to nothing every
  drain. The gate now reads each open or `pending_retest` survivor's file
  at every revision it certifies -- the pushed refs as git handed them to
  the hook, plus HEAD, through git, never the working tree -- and writes
  `fixed` when no line in any of them fingerprints to the id (HEAD alone
  is only the common case of a push, and a hand-run gate reads just that).
  Two reviews of the first cut shaped that sentence. It read the working
  tree, so a survivor's line rewritten on disk and never committed cleared
  a blocking finding for good (a gate bypass with `mutation_block_armed`:
  edit, push, revert); at HEAD, what is not committed is not there, an
  untracked file is never read, and a committed rewrite later reverted is
  re-detected under the same content-keyed id by the drain over the
  revert. And it asked the regeneration function, which swallows a
  SyntaxError and returns nothing, so a file that did not parse --
  conflict markers, a mid-edit save -- read as departed and every survivor
  in it was written `fixed` at once; departure is now decided by the line
  hashes alone, which need no parse, and a line that is present but cannot
  be regenerated is left alone. An absent, untracked, or escaping path is
  skipped (an absent file is `file_departed`'s case), and git failing to
  answer is never read as an empty file.
  A survivor recorded under an op the mutator cannot emit is never a
  candidate: the id is hashed with the op NAME, so a renamed or retired op
  can be regenerated by nobody, and clearing on it would write `fixed`
  for every survivor of the old name at the next push -- `mutation.OPS`
  now names every op in one place, and generation refuses a name outside
  it, so the list cannot lag the code silently. `aramid resolvers` grades
  the new resolver like the others.

- **Regenerating a survivor hashes for its line before generating
  anything.** Generation deep-copies and unparses the whole module per
  mutant (37 ms each; 169 mutants, 6.3 s for this repo's largest module),
  and the whole-file scan above paid for every mutant to keep the few that
  match. The id is a hash of the op and the line's content, and the record
  carries the op, so the candidate lines are now found from the hashes
  alone and only their functions are generated -- a rewritten line, the
  gate's common answer, costs 6 ms instead of 6 s. Same result as the full
  scan; a record with no op still gets it.

- **The mutation consumer's knobs have one source of defaults.** `consume`
  read every knob as `mcfg.get(<knob>, <literal>)`, duplicating the packaged
  default in a literal production could never reach (every production
  config comes through `load_config`, which merges `defaults.toml` first),
  and each literal surfaced as an `int-bound` survivor whenever the
  function was edited -- three of them suppressed as dead fallbacks with
  "retire by removing the literal". Retired: one reader falls back to the
  packaged table itself, so a hand-built config gets the same defaults as
  everyone else and there is nothing left to mutate. The three suppression
  entries stay until the resolver above clears their findings, after which
  the stale-suppression report names them for deletion.

- **The mutation consumer's three range decisions are pinned.** Which
  changed files are mutated (python sources, never tests), whether a
  re-test pass runs at all (only with the knob on AND a test in the range),
  and which survivors a changed test names (by their module path) were
  inline in `consume` and driven only by the integration suite; once the
  knob literals stopped absorbing the drain's budget ahead of them, all
  three surfaced as survivors. Each is a pure function of the range now,
  with a unit pin that kills the drain's mutant.

- **A mutant never runs the previous mutant's bytecode.** Python validates
  a cached `.pyc` by the source's mtime in whole seconds and its size. Two
  mutants of one file differ by one operator, so they are the same size,
  and a fast machine writes them within one second: the second mutant
  imported the first one's bytecode and was "killed" by a test that never
  saw it. Latent since the consumer's first mutant; surfaced by the
  every-occurrence re-test above, which runs two same-size mutants back to
  back, on the five fast CI legs (the two slow ones passed). Every
  subprocess that exercises a worktree -- a mutant, a red-proof base
  checkout, a fuzz target -- now runs with bytecode writing disabled, so a
  worktree that starts without a `__pycache__` never gains one.

- **A spent phase budget in the mutation consumer ends that phase, not the
  run.** The claimed re-test pass (survivors a changed test names) runs on
  its own `retest_cap` budget precisely so the range keeps `max_mutants`
  for itself, but exhausting either budget set one run-wide stop: a claimed
  survivor with two occurrences and `retest_cap` 1 silenced every fresh
  mutant of the push that named it. Exposed by the every-occurrence change
  above and pinned with it; before it a claimed survivor was always one
  mutant and the stop was never reached from that pass.

## [0.15.0] — 2026-09-07

### Added

- **Mutation counts the stage-1 runs that selected nothing.** pytest exit
  5 at stage 1 (no test collected for the module's keyword inside the
  configured scope) is booked as a putative survivor so the full suite
  decides, and the confirm's verdict is what the score reads -- but at item
  level it counted as "passed stage 1" when no test ran, so a module with
  no test file in scope read exactly like one whose tests are weak
  (graphite, interop round 199). New `unselected_s1` in the run's extra,
  and a note clause `stage 1 selected no test for N mutant(s)`; the fix
  such a note points at is a `tests/.../test_<stem>.py`.
- **A stage-1 kill dropped at the confirm cap is counted.** A stage-1 kill
  of a recorded survivor needs a full-suite confirmation before it can be
  claimed as a repair; when `confirm_cap` was already spent, the kill was
  rightly left unclaimed but its only trace was `truncated`, a flag shared
  with the wall budget and the survivor-side cap. A `pending_retest`
  finding then sat unclaimed with nothing saying the cap held it rather
  than the suite. The mutation record now carries `capped_kills`, and the
  note ends with `; N kill(s) of a recorded survivor unconfirmed at
  confirm_cap=N` so the knob that frees it is named. The score is
  unchanged: the kill still counts as `killed_s1`.

### Changed

- **The `aramid` CI workflow skips its matrix on `rehearsal-*` tags and
  asserts what the tag relies on instead.** RELEASING.md's post-promotion
  rehearsal pushes a throwaway annotated tag to prove the live hook
  certifies that shape, and every such push started a second 30-minute
  matrix on a commit main had already proven. The trigger still fires for
  every pushed ref (the Actions log is the record CI exists to keep); the
  `ci` job is skipped when the ref is a `rehearsal-*` tag, and a new
  `rehearsal-guard` job runs only there, fetching `origin/main` and failing
  unless the tagged commit is an ancestor of it. A first cut filtered the
  tag out of the trigger with `tags-ignore`; the drain's LLM review
  (3c2491dc) pointed out that left `rehearsal-*` the one namespace with no
  run at all, for a name anyone can choose, so a commit pushed around the
  hook under such a tag would be installable with nothing in the log to
  notice. Proven on throwaway tags: one on main (matrix skipped, guard
  green), one on a commit off main (guard red).

### Fixed

- **Mutation stage 1's `-k <stem>` fallback stays inside the configured
  suite's scope.** Direct hits (`test_<stem>*.py`) were scoped to the path
  arguments of `[mutation].test_command` in 0.14.0; the keyword fallback
  was not, and ran a bare `pytest -q -k <stem>` over the whole tree. For
  `commands/drain.py`, which has no `test_drain*.py` under `tests/unit`,
  that selected 54 tests, 39 of them integration drains, and ran for over
  170 s against the 120 s mutant budget: all five of its mutants in the
  2026-09-06 22:00Z drain timed out, none was graded, and none ever would
  have been. Scoped (`pytest -q tests/unit -k drain`) the same keyword
  selects 15 tests in 4 s. Surveyed over every module in this repo after
  the fix, the largest stage-1 selection is 128 tests; a module whose
  keyword selects nothing in scope exits 5 and goes straight to the
  full-suite confirm, the verdict stage 2 would give anyway. The scope is
  now DIRECTORIES only, for both branches: a command that names a launcher
  script (`python scripts/mutation_tests.py`) had, since 0.14.0, a file for
  a scope, which silently dropped every direct hit (no test file is
  relative to a file) and sent every module to `-k`; handed to the scoped
  fallback it would have been collected by pytest as a test module. A
  command with no directory argument means the whole tree, as a bare
  `pytest -q` does.

- **A mutation survivor whose module a changed test names is re-tested
  FIRST, on its own budget.** Every re-test of a recorded survivor ran after
  the range's own mutants, so a push that edited any function big enough to
  fill `max_mutants` re-tested nothing -- including the one survivor the
  push existed to kill, whose test the operator had just written (2026-09-06
  14:00Z drain: `re-tested 0 of N`, survivor open until a quieter push). The
  consumer now partitions the candidates: a survivor whose module a changed
  test in the range maps to (the same stem rule `gap_addressed` uses) runs
  ahead of the fresh mutants with its own confirm budget (`retest_cap`,
  one confirm per re-test), and does not spend the range's `max_mutants`.
  Every other open survivor still waits for the hygiene pass, last, so the
  range keeps its cap. New `claimed` / `claimed_retested` counts in the
  run's extra, and a note clause `N of M survivor(s) named by a changed
  test re-tested first` when there were any. A survivor whose function the
  range ALSO edits is tested twice (once as a re-test, once for the range's
  score) but reported once: a second finding under the same id would have
  been a second detect row in the ledger.

- **A manual `aramid triage` of an old range no longer rewinds the drain's
  catch-up sweep.** The sweep anchored on the last triage row's head, so a
  hand-run triage of an older commit made the next drain re-triage
  everything since that commit and coalesce it into the queued item; the
  consumer then spent its mutant budget on the first changed file in the
  widened range instead of the one the triage was for (2026-09-06 14:58Z).
  The anchor is now the newest triaged head in history: a row whose head is
  an ancestor of an already-triaged head moves nothing.

- **The gate no longer resolves a mutation survivor on a change the drain
  had already graded against.** A drain grades an item at its head and now
  records that head on every finding it detects. `gap_addressed` used to
  credit any test edit in the push, so a push carrying the very commit a
  drain had graded resolved that drain's survivors two seconds into the
  gate, on a test edit the drain had run against (2026-09-06 14:29Z, three
  findings). Only files changed between the graded head and HEAD count now;
  a finding with no recorded head, or a head that is no longer an ancestor
  of HEAD, keeps the liberal rule. Mutation findings never block, so the
  only effect is that a survivor stays visible in `ledger filter --status
  open` until something actually addresses it.

- **A commit that lands while a drain is running is no longer marked
  drained with it.** The drain pops an item at its head and runs for
  twenty minutes or more; a commit made meanwhile coalesces into the same
  item (base kept, head advanced), and the drained mark at the end used to
  cover the whole item -- the absorbed range was never graded, and the
  catch-up sweep, anchored past it, never re-triaged it. The drained event
  now names the head the drain consumed, and whatever coalesced beyond it
  stays queued as its own remainder for the next drain. Rows without a
  head (earlier versions) still drain the whole item.

## [0.14.0] — 2026-09-06

### Added

- **The test-suite progress line ticks.** pytest prints its `[ N/M]` marker
  only at the end of a 72-dot line, so on a slow stretch (this repo's
  integration tests: up to six minutes between markers) the line sat
  unchanged and read as a hang. A heartbeat now re-emits the current line
  with a fresh elapsed every 5 s, from `aramid: tests collecting 0m45s`
  onwards, so the clock moves even while the count stands still. The
  timer is a daemon thread stopped when the suite returns or times out;
  the tap and the timer write through one lock so a terminal never sees
  two half lines; a sink that raises is reported once and never called
  again. Log-mode output is unchanged: the reporter still lands at most
  one line per 30 s.

### Fixed

- **Mutation stage 1 no longer runs `pytest -k <stem>` for a stem that
  names a test directory, and finds `test_<stem>_*.py`.** Under pytest 8+
  a directory is a collector whose name is a keyword of every item beneath
  it, so `-k tests` (the fallback for `src/aramid/runners/tests.py`, which
  has no `test_tests.py`) selected the whole tree: 2544 of 2544 tests, a
  19-minute run inside the 120 s mutant budget. Every mutant of that file
  timed out, and a timeout is not a finding, so two drains (2026-09-05
  18:00Z, 2026-09-06 02:00Z) graded nineteen mutants of it as nothing at
  all. Now the suffix form `test_<stem>_*.py` counts as a direct hit, a
  stem that names a directory under `tests/` uses the configured suite
  instead of `-k`, and direct hits stay inside the configured suite's
  scope (without that, the suffix rule would have sent
  `consumers/mutation.py` and its four integration files into the same
  timeout).

### Changed

- RELEASING.md's post-promotion rehearsal step deletes the throwaway tag
  through the API after a 90 s grace (deleting before the CI checkout
  leaves a red run; a deletion push would also work, since the hook skips
  the gate for a push that only deletes), and documents the route a hook-fixing release uses to push its own
  tag: `PYTHONPATH=<checkout>/src` makes the candidate tree certify it,
  because the managed shim's `python -P` keeps `PYTHONPATH`.

## [0.13.0] — 2026-09-05

### Added

- **The gate reports test-suite progress while the suite runs.** A push on
  a repo whose suite takes minutes used to show nothing until the hook
  exited (this repo: ~19 min of silence). The tests runner now taps the
  suite's stdout as it arrives and, for a pytest-shaped command, asks
  pytest for `console_output_style=count` and turns each `[ N/M]` marker
  into one line on stderr -- `aramid: tests 1234/2394 (52%) 9m12s elapsed`
  -- which git relays live to the terminal the push was typed in. On a
  terminal the line overwrites itself in place; in a log or CI step it is
  written at most every 30 s, and the last state always lands. A
  configured `[tests].command` that already sets `console_output_style`
  is left alone, and a non-pytest suite (npm, cargo, go) prints nothing.
  Under the hood `run_subprocess` gained an opt-in `on_stdout_line` tap
  (default off: the plain path is unchanged) and `RunContext` a
  `progress` sink, provided only by `run_gate` -- the drain's consumers
  build their own context and stay silent.

### Changed

- `aramid drain --help` says that every drain except `--dry-run` ends by
  recomputing the machine-level readiness verdict, queue or no queue, so
  `drain --repo .` on an empty queue is how a repo turns green in `status`
  before the scheduled run (interop round 192 asked whether that was
  intended; it is). The `[fuzz]` example in the generated ARAMID.md no
  longer labels `"main", "_run"` as "this repo's additions" -- the file is
  rendered from a template, not from the repo's config -- and RELEASING.md
  gains the rehearsal step the 0.12.0 tag-push defect showed was missing:
  push and delete a throwaway annotated tag right after promoting, since a
  release's own tag is certified by the previous release's hook.

### Fixed

- **The pre-push certification refused every annotated-tag push.** git's
  pre-push stdin carries each ref's OBJECT id -- for an annotated tag the
  tag object, not the commit it peels to -- and that is also what
  `send-pack` ships at hook exit. The exit-time re-resolution asked git
  for `<ref>^{commit}`, so an annotated tag compared unequal to itself and
  the gate failed with `v1.0.1 moved during the gate: <tag object> ->
  <commit>; re-run the push` after an otherwise green run (interop round
  193, graphite-agent, on graphite's 1.0.1 tag; aramid's own v0.12.0 tag
  went out under the 0.11.0 shim, before the certification existed).
  Certified refs are now re-resolved UNPEELED (`git rev-parse <ref>`), like
  with like: a branch still compares commit to commit, an annotated tag
  compares tag object to tag object, and a tag re-created on the same
  commit during the gate is still reported moved, because a different tag
  object is what would ship. `HEAD` at start and exit is still the commit.

## [0.12.0] — 2026-09-04

### Added

- **The drain sweeps what killed consumers left in the temp dir.** Every
  worktree consumer and the red-proof gate step create
  `<tempdir>/aramid-<kind>-<random>/wt` and remove it in a `finally` that
  a kill never reaches; on Windows an open file held by a grandchild leaves
  a few-KB shell behind, and a stale `.git/worktrees` registration survives
  `git worktree prune` while the directory exists (measured: 34 shells over
  six weeks, one or two per scheduled drain, plus one dangling red-proof
  registration). `aramid.leftovers.sweep` now runs for every repo a drain
  probes: shells older than six hours go, with their registrations; a
  registration git reports as locked is live whatever its age; only the
  `aramid-mut-`/`-red-`/`-fuzz-`/`-jsmut-` prefixes are ever considered.
  The drain prints `removed N leftover worktree dir(s)`, `--dry-run`
  appends `leftovers=N`, a dir that will not go is named on stderr, and
  nothing here degrades the drain or reaches the ledger. The test suite
  isolates the sweep to a per-test temp dir (a first run of the drain
  suite swept the developer machine for real). Rounds 178/181/183.
- **The pre-push gate certifies the refs git handed it, and fails when one
  moved while it ran.** The gate now reads the `<local ref> <local sha>
  <remote ref> <remote sha>` lines git writes to the hook's stdin (only
  under `ARAMID_HOOK=pre-push`, which the managed shim exports -- re-run
  `aramid init` to get it into an existing shim), pins them plus `HEAD`
  before anything runs, and re-resolves them after the last runner returns.
  A moved ref fails the push with `aramid: pre-push: main moved during the
  gate: 12a1d68 -> 673c804; re-run the push`. The run row records both sides
  (`refs`, `head_at_start`, `hook` on `run_started`; `refs_moved`,
  `head_at_exit` on `run_finished`) and `check --json` carries `refs_moved`.
  Run by hand or in CI, `HEAD` at start is certified against `HEAD` at exit.
  An empty ref list under the marker (git's `Everything up-to-date`, or a
  delete-only push) ships nothing: the gate returns 0 without running the
  tools and without a run row (interop round 176).
- **A degraded tool says why.** `skipped (degraded tools):` lists
  `gitleaks (timeout after 120 s)`, `semgrep (not found)` or
  `ruff (crashed (exit 2))` instead of the bare name; `check --json` carries
  the map as `degraded_reasons`; the run's `run_finished` row carries it as
  `degraded` (empty when every selected tool ran, absent on rows from an
  older aramid); and a timed-out tool's log now holds the line
  `aramid: <tool> timed out after <N> s and was killed` instead of being a
  0-byte file. Until now a push refused on a degraded BLOCK-tier tool left
  no surface anywhere naming the budget it blew.
- **An item the drain leaves behind is deferred, shown, and opened first
  next time.** `drain --all` pops one item per repo under ONE drain-wide
  wall-clock budget checked only between items, so an active repo's item
  could spend the whole drain and a tied, quieter repo's item was left
  queued with the line saying so on a stdout the scheduler discards -- and
  the same order repeated at every drain (interop round 177). When the loop
  stops on the budget or the item limit, every candidate left behind gets a
  `queue_item_deferred` row in its own repo's ledger (`reason`, the repos
  the drain did open, elapsed and budget); `QueueItem.deferred` replays it;
  candidates sort most-deferred first, then by score; `drain --dry-run`
  prints `deferred=1 (drain budget)`; `status`'s queue line reads
  `deferred 1x: drain budget`; and `drain --help` names the exit codes
  (0 / 2 a consumer degraded or a repo could not be probed / 3 lock held or
  registry unusable). The budget stays drain-wide and a running item is
  never preempted.

### Changed

- **`aramid status`'s `last run:` line names the run's gate**, e.g.
  `last run: <at> (pre-push run <id>, 0 blocking, took 570s)` or
  `(historical-scan run <id>, ...)`. The newest run is whatever ran last,
  and after `aramid init` that is the full-history scan rather than a gate;
  without the label its line read like a gate's (interop round 172). A
  ledger whose run carries no gate keeps the old `(run <id>, ...)` shape.

### Fixed

- **A stage-1 kill of a `pending_retest` survivor is confirmed and claimed.**
  The mutation consumer confirmed (full suite) and claimed a stage-1 kill
  only when the fingerprint was among its OPEN findings; a survivor the
  gate had already moved to `pending_retest` (`gap_addressed`, waiting for
  exactly this re-test) was the one state a re-test could not claim. The
  row read `killed_s1 1` beside `retest_killed 0`, the note said `0
  killed`, no `mutant_killed` yield was written and the finding stayed
  `pending_retest` (interop round 188, graphite row 5207, the tightened
  test in the stage-1 file). The load-bearing set is now the recorded
  survivors -- open or `pending_retest` -- the same set `Repaired.examined`
  reports; `resolve_repaired` already accepted a `pending_retest` id. A
  parametrized test runs the stage-1 killer against both statuses; the
  `open` arm always passed.
- **The fuzz driver sees the worktree's own package.** The driver loads each
  target file by path, but the file's own imports resolve through
  `sys.path`, and `python -m` put only the worktree ROOT there -- so a
  src-layout package came from the installed distribution (worktree code
  fuzzed against installed dependencies) or, for a module the commit added,
  from nowhere: interop round 187 read `import_failures 1` on graphite's
  cache commit. The consumer now launches the driver with
  `worktree_import_env(wt)` (`<wt>/src`, `<wt>` first), the inversion
  red-proof and mutation each had once. The row also names what failed and
  why: `import_failed` maps each file to `<ExcType>: <message>`, where the
  count alone sent a reader guessing. The fuzz consumer tests had been
  exercising the INSTALLED wheel's driver (a bare child resolves
  site-packages); they now bind the checkout's `src` on the child's
  PYTHONPATH per test, so a driver change can fail a test again.
- **An accepted degradation passes -- under `--strict` and the CI-parity
  shim too.** `--accept-degraded` / `ARAMID_ACCEPT_DEGRADED` returned exit
  2 (pre-push BLOCK tier only); the plain shim mapped that to 0, but under
  `[hooks].pre_push_match_ci` the shim runs `--strict`, which remapped it to
  1 AFTER the `infrastructure_bypass` row was written, so the documented
  escape hatch refused the push with its acceptance on record. The gate now
  exits 0 on an accepted run, for any gate and any tier (a WARN-tier
  degradation was never covered), prints `degraded, ACCEPTED: <reason>
  (recorded in the ledger as infrastructure_bypass)` and carries
  `accepted_reason` in `check --json`. A genuine BLOCK finding still exits 1.
- **A completed mutation run records what it examined, so `mutant_killed`
  stops reading NEVER RAN.** The drain handed the ledger a repair claim only
  when it had ids, so a run that killed no recorded survivor wrote no
  `mutant_killed` yield row and the resolver census graded the pair NEVER
  RAN forever -- a consumer whose only survivor is overridden could never
  flip it (interop round 180). `Repaired` gains `examined` (the open /
  pending_retest survivors the run read); both mutation consumers report it
  on every completed run, kills or none; `resolve_repaired` counts
  `considered = |ids ∪ examined|` and yields on an empty claim. The census
  grades that NO OPPORTUNITY / NO CLEARS -- an outcome, not a defect.
- **llm-review falls through on a length-capped answer instead of degrading
  the item.** ollama-cloud's `done_reason: "length"` (the model ran to its
  output cap; one review produced 65,536 tokens in 166 s and no JSON) was
  read as the reviewer's malformed VERDICT. The provider now returns
  `error: truncated`, the arm loop falls through to the next arm on it, and
  when every arm is capped the item degrades under the `malformed response
  from <provider> (output cap hit)` note -- the family the three-strike
  give-up counts. The request also carries `options.num_predict = 16384`,
  bounding a runaway generation at the cap (interop rounds 179/180).
- **`ARAMID.md` documents `[fuzz].skip_name_patterns`.** The key was in the
  user guide and the packaged defaults but not in what `aramid init` writes,
  so a consumer read the installed wheel's source for its semantics; the
  template now shows the twelve packaged globs and states that a repo's
  list REPLACES them (interop round 180).
- **`check --all` no longer times gitleaks out on a big gitignored cache.**
  `--all` pointed `gitleaks dir` at the repo root, and `dir` walks
  everything under its one path with no exclude option (a global-allowlist
  `paths` entry stops the regexes, not the walk: measured 65.6 s with one
  against 67.7 s without). On aramid's own checkout the gitignored
  `.cache/` (15,388 files, 418 MB) cost 63 s of a 68 s scan against the
  runner's 120 s budget; a concurrent drain pushed it over, the pre-push
  gate degraded gitleaks, and `--strict` refused two pushes whose gates had
  nothing blocking. gitleaks now scans a temporary copy holding exactly the
  tracked files (`--all`'s definition, and the only files a push can ship),
  with each reported path rewritten back to the repo -- 381 files in 2.6 s
  here. Regular files only: a submodule, a deleted path or a symlink in
  `git ls-files` is skipped, never an error.
- **`aramid status` no longer reports the init history scan's secrets as
  "blocking".** `record_run` counted a run's `blocking` by verdict alone, and
  a secret's verdict is BLOCK, so after `aramid init` the `last run:` line
  read `3 blocking` beside a green gate -- the three were history hits the
  ledger records as historical and non-blocking by contract, and in that
  consumer's case already adjudicated `not-a-secret` (interop round 172).
  Historical findings are now excluded from the count; the hits are still
  reported where they belong, in the unrotated-historical-secrets section.
- **A repo-relative `[tests].command` now resolves in the drain.** A
  relative argv[0] that contains a path separator is anchored to the repo
  root and launched absolute, by the gate, the mutation consumer and
  `doctor` alike (one parsing rule, `runners.tests._argv`). It used to be
  resolved against the current process's cwd: the gate's happens to be the
  repo root, the scheduled drain's is whatever the scheduler gave it, so
  the same command ran at the gate and was `MISSING` in the drain -- 43
  `baseline failing` rows over three weeks, none of which ran a test
  (interop round 174). `toolpath.resolve` now always returns an absolute
  path; a relative hit used to come back relative and then be launched
  from a different cwd.
- **A baseline command that does not resolve is named as such.** A new
  note family, `baseline command not found: <argv0> (resolved from <cwd>;
  set ...)`, replaces `baseline failing` for the MISSING case; it is
  repo-scoped like the timeout family (three strikes on any items, released
  when the command changes) because no commit fixes a path. A genuinely
  red baseline keeps its head-scoped note byte-for-byte and now appends
  `-- rc N: <last output line>`; the last 60 lines of stdout and stderr go
  to `.aramid/logs/mutation-baseline-<item>-<head12>.log` (interop round
  174).
- **`mutation-score` no longer counts a confirm without a verdict as a
  survivor.** The per-target `survived_s1` was never undone when the
  full-suite confirm timed out, errored, was skipped by `confirm_cap`, or
  KILLED the mutant, so those read as survivors (and a full-suite kill as
  both killed and survived). Two additive per-target keys, `killed_s2` and
  `unconfirmed`, take the moved mutants; `survived_s1` now means "survived
  stage 1 and the full suite passed on it"; `rate` is kills of either stage
  over mutants with a verdict and `fully_mutated` compares that sum to
  `generated`. Rows written by earlier versions parse unchanged and to the
  same rate they always had (interop round 174).
- **A commit made while the pre-push gate ran no longer ships ungated over
  HTTPS.** git runs the pre-push hook first and, over smart HTTP, has
  `send-pack` resolve the refspec by name at hook exit, so the gate certified
  one tip and git shipped another while printing the pre-hook range
  (reproduced on git 2.53; a consumer's 18-minute gate certified `12a1d68`
  and GitHub received `673c804`). The gate's range was `@{u}..HEAD` resolved
  at start and it never read the hook's stdin. See Added above (interop
  round 176).

## [0.11.0] — 2026-09-04

### Added

- **Fleet readiness now needs fresh rows, not just green ones.** A new
  `[readiness].max_row_age_days` policy key (default 7; `0` disables) makes a
  registered repo whose latest fleet-health row is older than the window
  read `stale`: the verdict is `insufficient-data`, the streak resets, and
  the readiness line and `aramid fleet` name the repo, its row age and the
  window (`stale: graphite (9.3d) -- window 7d`). Before this, "held for 14
  days" was satisfied by two green rows and 14 idle days. `fleet_verdict.json`
  gains additive keys (`repos.<key>.stale`, `repos.<key>.age_days`,
  `fleet.stale_repos`, `policy.max_row_age_days`); no schema bump. Spec
  amendment A1.

## [0.10.0] — 2026-09-03

### Changed

- **pip-audit now audits pyproject-only Python repos.** With no
  `requirements*.txt` at the root, the deps runner hands pip-audit the repo
  itself (project-path mode) when `pyproject.toml` carries a `[project]`
  table, so the declared dependencies and their transitive closure are
  audited at pre-push (about 40 s; WARN tier, never BLOCK). Requirements
  files keep precedence when both exist -- pip-audit refuses to combine the
  two -- so requirements-based repos are unchanged. A tool-only pyproject
  (no `[project]` table) is still not a dependency source: pip-audit exits 1
  with empty output on it, and 1 is the "vulnerabilities found" code, so
  the runner never asks. One predicate (`runners.deps.python_sources`) now
  answers applicability for the pipeline, the expected-tools expansion that
  feeds skip streaks, and `doctor`, whose pip-audit WARN survives only for
  the tool-only case. Fleet criterion 5 (`dep_audit_ran`) can read green on
  such repos once this is promoted; it was the standing red on aramid's
  own repo since 0.9.0.
- The fleet verdict's arming blocker now reads `no repo is armed` instead of
  `no repo has an armed consumer`. The criterion never changed -- spec
  section 4, criterion 6: any `*_armed` flag true on some repo's latest row,
  so a semgrep or pack arm counts -- but the old wording read as "a drain
  consumer must be armed", and a consumer took it that way (channel round
  165). RELEASING.md's 1.0 gate says the same in words now.

### Fixed

- **The semgrep floor is 1.137, up from 1.100.** semgrep 1.136.0 and below
  pin `opentelemetry-instrumentation-requests ~=0.46b0`, whose
  `dependencies.py` imports `pkg_resources`; Python 3.13 ships no
  setuptools, so semgrep crashes on import and every semgrep-backed gate
  fails with it -- BLOCK tier, on every push. opentelemetry-instrumentation
  0.49b0 (2024-11-05) moved to `importlib.metadata`, and 1.137.0 is the
  first semgrep pinning that generation. This was not hypothetical: on
  2026-09-03 pip on one CI runner backtracked from 1.176.0 down to 1.136.0
  during an opentelemetry conflict and 13 tests failed on
  `ModuleNotFoundError: pkg_resources`, while the twin run on the same
  commit resolved 1.176.0 and passed. With the floor, that backtrack fails
  the install loudly instead of installing a gate that crashes.

## [0.9.0] — 2026-09-03

### Added

- **Fleet health and the 1.0 readiness verdict.** Every recording gate run
  appends one row for its own repo to `~/.aramid/fleet_health.jsonl` (skip
  streaks, consumer streaks, resolver defects, self-inflicted blocks,
  whether pip-audit ran, every `*_armed` flag); the drain judges every
  registered repo's rows into `~/.aramid/fleet_verdict.json` (`ready`
  only after every repo is green for 14 days across 2 aramid versions with
  an armed consumer somewhere) and posts `readiness-reached`,
  `readiness-broken` and `fleet-defect` notices to aramid's own channel,
  `~/.aramid/notices.jsonl`. New commands `aramid fleet [--json]` and
  `aramid notices [list|show <id>|ack <id>]`; the session-start hook and
  `aramid status` print the verdict and any notice due in the current repo;
  a gate run ends with a one-line pending count and `check --json` carries
  `fleet_notices_pending`. Policy in `~/.aramid/fleet.toml`. Everything is
  fail-open and offline; nothing is written into any repo and no process
  reads another repo's ledger. `RELEASING.md` gains "The 1.0 gate".
- `check --json` carries `stacks` on the result internally; no JSON change.

### Changed

- `aramid status`'s skip-streak, consumer and resolver-defect lines are now
  rendered from one `Health` snapshot (`aramid.health`) shared with the
  fleet row, so the two surfaces cannot disagree. Output is unchanged.

## [0.8.1] — 2026-09-02

### Added

- **The release workflow refuses to publish a commit CI has not passed.** A
  new first job, `verify-ci`, queries the Actions API for the `aramid`
  workflow's runs on the exact tagged commit and exits non-zero unless one is
  completed with conclusion `success`; `release`, `publish-testpypi` and
  `publish-pypi` all depend on it. A matrix still running is waited for
  (75-minute budget); every run finished and none green fails at once, naming
  the runs and the remedy. RELEASING.md step 4 ("wait for CI to be green")
  was a human step until now: the v0.8.0 tag's own CI run was red (a macOS
  runner was never acquired) and the release proceeded, saved only by the
  same commit having been green on main. Logic in
  `.github/scripts/require_green_ci.py`, every branch pinned by
  `tests/unit/test_require_green_ci.py`, wiring pinned too.
- `SECURITY.md` (private vulnerability reporting through GitHub security
  advisories, response targets, supported-versions policy, what is in and out
  of scope, how to verify a release), `CONTRIBUTING.md` (setup, test tiers,
  the gate rules, PR flow) and `MAINTAINERS.md` (the single-maintainer risk
  stated, and exactly what a successor needs to keep releasing). Dependabot
  now watches the SHA-pinned actions, the one dependency class here that never
  moves on its own. Private vulnerability reporting and dependency
  vulnerability alerts are enabled on the repository.

### Changed

- The release workflow's artifact actions moved to `upload-artifact` 7.0.1 and
  `download-artifact` 8.0.1 (Dependabot, the first PRs it opened here). Both
  are major bumps that CI never exercises, so the upload/download round-trip
  was rehearsed on a throwaway branch before this release: same pinned SHAs,
  name and globs, both files byte-identical at `dist/<file>`.

### Fixed

- **`ledger filter --status` accepts the spelling `status` prints and refuses
  unknown values.** `aramid status` reports `pending-retest: 2`; `ledger
  filter --status pending-retest` answered "no matching findings", because the
  ledger stores `pending_retest` and the comparison was raw -- an empty answer
  indistinguishable from a real absence, on the surface the release checklist
  reads. Hyphens and case are now normalised for `--status` and `--severity`,
  and a value outside the vocabulary exits 3 with the vocabulary listed
  instead of an empty match (`--json` included, which printed `[]`).

## [0.8.0] — 2026-09-01

### Added

- **`aramid init` writes a managed instruction block into CLAUDE.md and
  AGENTS.md.** The block is fence-scoped (`<!-- aramid:begin -->` /
  `<!-- aramid:end -->`) so a re-run refreshes only what it owns and
  leaves the rest of the file untouched; a file whose fence structure
  isn't trustworthy (an unterminated or doubled begin marker) or that
  can't be decoded as UTF-8 is left alone entirely and reported rather
  than written. `aramid uninstall` removes the block the same
  fence-scoped way, and `aramid doctor` reports each file's block state
  (`ok`/`stale`/`absent`/`damaged`/`unreadable`) advisory-only -- it never
  changes doctor's exit code.
- **`aramid init` registers a session-start agent hook, and `aramid
  agent-hook session-start` renders live gate posture.** The hook entry in
  `.claude/settings.json` is merged own-entry-by-marker (foreign tools'
  entries preserved; an unparseable file refused and reported), and the
  subcommand prints open findings, skip streaks, and bake posture for the
  agent session's context -- fail-open in every path, so a session can
  never be broken by it. `aramid doctor` grades the entry
  (`ok`/`absent`/`stale`/`tampered`/`unparseable`); a tampered entry --
  an aramid-named hook whose command differs from the template -- exits
  doctor `2`. `aramid status` gains an `agent surfaces:` line.
- `aramid agent-hook pre-tool-use`: token-level screening of agent tool
  calls for git hook-bypass invocations (`--no-verify` or `-n` on commit,
  `--no-verify` on push, `-c core.hooksPath=...` on either) -- advisory
  while baking, denied once armed via `aramid arm --agent` (new root
  config key `agent_block_armed`, default false).
- `python -P -m aramid.mcp`: a dependency-free stdio MCP server exposing
  the full loop (`aramid_check` as a read-only snapshot, `aramid_status`,
  `aramid_ledger_filter`, `aramid_resolvers`, and reason-required
  suppression tools with the CLI's authority and audit trail); `aramid
  init` registers it in `.mcp.json` (foreign servers preserved; doctor
  grades the entry, tampered exits 2).

### Changed

- `.claude/settings.json` template now registers a PreToolUse entry beside
  SessionStart, and grading is event-bound and whitespace-normalized: an
  aramid entry moved to a foreign event or edited grades tampered (doctor
  exit 2); a sub-2-era file with only the SessionStart entry grades stale
  -- re-run `aramid init`. The managed CLAUDE.md/AGENTS.md block gained
  "Armed repos reject the call outright." (existing blocks go stale until
  re-init; by design).

## [0.7.2] — 2026-08-30

### Fixed

- **`status` no longer reports the tests slot as skipped on every push.**
  `expected_tool_names` shared `_expand_keys` with `selected_tool_names`,
  which adds the literal registry key `tests` beside the suite's label (so
  mark-unreachable refuses while a test setup is still configured); the key
  therefore sat in `expected`, no run ever records it in `tools`, and the
  skip streak counted every pre-push run -- `tests: skipped last 210
  pre-push run(s)` on a consumer, 191 on aramid's own ledger, since the
  `expected` set was first recorded (interop round 155 s1). Dropped at that
  decision point; `selected` keeps it. The streak reads the newest run that
  recorded `expected`, so one pre-push run under this version clears it.
- **A fuzz driver that times out says which function it was in, and
  `status` reports the streak.** The driver printed its verdict once, at
  the end, so a target that never returns took the whole batch with it when
  the budget killed the process, and the consumer recorded `ok` with
  `cases_run=0` -- five drains, ~10 minutes, and no line anywhere (round
  155 s2). The driver now writes its position before every call; the
  consumer's note names the function (`driver timed out in src/x.py:serve
  (function 1 of 15)`), carries `hung_in` in the payload and names the
  remedy (`[fuzz].skip_name_patterns`); `status` lists the run under
  `consumers doing no work`, as it does mutation's. Still `ok`: `degraded`
  would pin the queue item.

### Added

- **`check --json` carries `run_id` and `recorded`** (both always present).
  `recorded: false` is a `--no-record` run -- a real report against a
  snapshot with no ledger row to match, which a saved copy could not
  previously say (round 155 s3).
- **`aramid ledger resolve` takes several ids per launch.** Every id is
  attempted (a refusal on one does not stop the rest) and the exit is the
  worst of them; 683 one-at-a-time retirements took ~11 minutes (round 155
  s4).

## [0.7.1] — 2026-08-30

### Fixed

- **The typecheck slot honours mypy's own `files`/`exclude`.** It handed
  mypy every `.py`/`.pyi` in range, so a repo whose `[tool.mypy] files =
  ["src/pkg"]` deliberately leaves tests/ and scripts/ untyped got 786
  block-tier findings from one whole-tree run (interop round 149 b).
  `run_mypy` now filters by `typecheck.mypy_scope(root)` (pyproject or
  mypy.ini; list or comma-string `files`; `exclude` as the regex mypy reads)
  and vouches only for what its scope let it see; `examines_path("mypy",
  path, root=…)` consults the same helper, so `resolve --out-of-scope` and
  `status`'s candidates agree with the runner and rows on untyped files can
  be retired with their reason. No `files` setting means everything in
  range, as before.
- **A real mypy run now vouches only for the files it was handed.** The
  no-op branch stamped `examined` as the empty set (0.6.1), but a run that
  actually invoked mypy came back with `examined=None`, which resolution
  reads as "could not report" and falls back to the gate's whole file
  scope -- so a `mypy:syntax` row recorded against `ci.yml` resolved as
  `fixed` off a push that carried `.py` files beside it, credited to a
  runner that never opened the file (interop round 149 s1; two rows on a
  consumer's ledger). The real run stamps exactly its argv's paths, as
  ruff does; a non-Python row can never resolve off a mypy run again.

### Added

- **`aramid check --no-record`** runs the gate against a snapshot of the
  ledger and writes nothing to `.aramid/ledger.db`. A consumer took a
  whole-tree `--all` measurement and it wrote 683 rows into their ledger
  (interop round 149 c); every `check` recorded, and there was no way to
  look without leaving a mark. The report is the real report: the
  snapshot carries the history the ratchet, `new_ids` and the fresh-ledger
  rule read. Runner logs are still written.
- **The `--json` report says when the fresh-ledger rule downgraded the
  exit.** `fresh_ledger_baseline: true` and `grandfathered: [ids]` (both
  keys always present; `false`/`[]` otherwise). A consumer's CI read
  `exit_code: 0` over 786 ratchet-escalated block-tier findings, on 0.6.1
  and again on 0.7.0, with only a stderr line to explain it (interop
  rounds 149 s3 / 150): `.aramid/` is gitignored, so every CI checkout is a
  fresh ledger, every CI run is "the first pre-push run", and the ratchet
  can never fail a CI step by rc alone. Designed, now visible where a CI
  step reads. The user guide and knowledge base say so.
- **`doctor` says when pip-audit is present but does not run.** The deps
  runner audits `requirements*.txt` at the repo root and nothing else, so
  on a pyproject-only Python repo pip-audit is selected by nobody and runs
  in no gate -- while `doctor` printed `OK  pip-audit` (interop round 149
  s2, two machines). Now a WARN line under the table; never the exit code,
  since `deps` is not BLOCK-tier and the gate would never fail on it.

### Changed

- **The mutation gate's optimistic resolve records `pending_retest`, not
  `fixed`.** `gap_addressed` resolves an open survivor when the push touches
  its module or a test named for it, so a dev who added a test is not
  blocked -- and promised that "the async re-drain is the authoritative
  backstop". Measured on aramid's own ledger: 21 such resolves, 20 never
  re-examined. The backstop was structurally void: range-mode mutation
  regenerates only mutants on changed lines and the id is content-keyed, so
  an old id can only return through the survivor re-test, which read `open`
  rows only; and the test-only push carrying the evidence scored 20 against
  a `min_score` of 40 and was never queued. Now: the resolve carries
  `pending_retest` (a new status that does not gate; older events keep
  reading `fixed`), the re-test considers pending rows and a confirmed kill
  closes them, a re-detect re-opens them, `status` counts the bucket, and
  triage's new `survivor-retest` signal (+40) queues a push whose changed
  test maps to a recorded survivor's module or whose changed source holds
  one. The gate also skips survivors bound by the tracked suppressions file
  -- an adjudicated equivalent mutant has no gap to address (one was written
  `fixed` twice).

## [0.7.0] — 2026-08-29

### Added

- **`aramid check --gate all` sees both tiers.** `ruff` runs only at
  pre-commit and `semgrep`/`tests` only at pre-push, so no hook gate could
  show both halves of one edit: annotating a line for one tool re-keyed
  the other tool's committed suppression id on that same line, and
  `--gate pre-push --all` read exit 0 while four ruff BLOCKs waited in the
  other tier (interop round 126 s4b). `Gate.ALL` was the pre-push list
  under another name -- so `rebaseline`, which runs it, never baselined a
  ruff finding either -- and was unreachable from the CLI. It is now the
  union of both tiers, pinned by a test that fails when a runner added to
  either tier is left out, and `--gate all` is accepted, defaulting to the
  whole tree. Informational: it never ratchets and no shim invokes it.
  The user guide's claim that `--all` "runs the full pre-push runner set
  regardless of gate" was false and is corrected: `--all` widens the FILE
  set only.

- **`aramid ledger resolve <id> --out-of-scope --reason …`** retires a
  finding whose tool still runs here but whose runner will never examine
  that path again. The case (interop rounds 139/144/145): once the
  typecheck runner was scoped to `.py`/`.pyi`, `mypy:syntax` rows recorded
  against `ci.yml` and `README.md` could neither re-report nor resolve,
  and `mark-unreachable` rightly refused because mypy was still selected.
  It records `finding_out_of_scope` -- its own event kind, chosen by the
  consumer so the ledger can tell "the tool left" from "the path left the
  tool's scope" without reading payloads -- and the row reads
  `out_of_scope` with the reason. Refuses while the runner can still
  examine the path (each runner's own suffix rule, read from the runner,
  never copied), refuses outright for a tool with no suffix scope, and
  redirects to `mark-unreachable` when the tool is not selected. `status`
  lists "out-of-scope candidates" with the exact command and counts the
  new bucket; `override` refuses the status; a re-detect re-opens it.

- **`doctor` reports a stale or missing relocated shim, read-only.** When
  another managing tool's trampoline occupies a hook slot, aramid's own
  shim survives relocated beside it; `install()` regenerates that sibling
  in place (interop round 112) but is a write, and no read-only surface
  said anything -- `probe_enforcement` is quiet because the slot itself
  exists. `probe_relocated_shims` compares the sibling against the
  current template rendered for its OWN baked interpreter and names it
  STALE, or names the gate as NOT running when no sibling survives at
  all; either exits `2` with `aramid init .` as the remedy. `doctor` still
  never rewrites a hook.

- **A rewritten line resolves as `superseded`, not `fixed`.** Ids hash
  content, so rewriting a flagged call re-keys its row: the old id vanished
  and a new one opened on the same call in the same run, and the ledger
  wrote `fixed` for the old one -- at exactly the moment the call was being
  rewritten, which is when the finding most needs re-reading (interop
  round 135 s3; `rebaseline` had documented the shape as expected).
  `record_run` now pairs each vanished open finding with the nearest NEW
  finding of the same tool, rule and file within 40 lines, each sibling
  claiming at most one; the resolve event carries `superseded_by`, the row
  reads `[superseded]` with `reason: rewritten -- superseded by <id>`, and
  `status` gains a `superseded:` bucket. Same tool/rule/file alone is not
  enough -- a site genuinely fixed while an unrelated one appears 300 lines
  away stays `fixed`. A superseded id re-detects if a revert brings its
  content back; `override` and `mark-unreachable` refuse it and name the
  successor, since that is the row that needs the decision.

- **`run_finished` now says when the run finished.** Every event in a
  run carries the run's `at`, which is its identity stamp -- so the
  ledger could not tell a ten-minute gate from a one-second one, and a
  consumer reading its own gate's history had to establish the wall clock
  from a push log's mtimes (interop round 130 s3). `record_run` takes a
  keyword-only `finished_at`, the gate passes a second clock read once
  every runner has returned, and `aramid status`'s last-run line adds
  `took Ns`. Written only when supplied and never copied from `at`: an
  older ledger reads as unknown, not as zero seconds.

## [0.6.1] — 2026-08-29

### Fixed

- **The typecheck runner hands mypy only Python files.** It passed the
  gate's whole file set, and mypy tokenises any explicit path as Python: a
  push whose only change was `.github/workflows/ci.yml` blocked on a
  BLOCK-tier `mypy:syntax` ("Leading zeros in decimal integer literals"),
  while two non-Python files in range made mypy bail on a duplicate
  `__main__` before parsing and the push passed -- the same edit
  false-failing or false-passing on what else was in the range. Reported
  with logs by the graphite agent (interop round 139). Now scoped to
  `.py`/`.pyi` like the ruff runner; with no Python in range it is a clean
  no-op that invokes nothing and vouches for nothing (`examined` is the empty
  set), so no finding resolves off a run that never looked. A mypy finding
  already recorded against a non-Python file stays open under its
  suppression -- this runner will never examine that file again -- which is
  a named follow-up, not a silent close.

- **Docs: `doctor` exits 2 on every CI checkout.** Hooks are not cloned, so
  a runner's checkout is "configured but NOT enforced" by construction, and
  GitHub's default `pwsh` step wrapper reports that 2 as 1 unless the script
  ends with `exit $LASTEXITCODE`. Reported as a crash in interop round 139,
  measured to be this in round 141; the user guide and knowledge base now
  say so, so the next reader skips the detour.

## [0.6.0] — 2026-08-29

### Added

- **The mutation consumer re-tests recorded survivors when a test changes.**
  A survivor recorded at one head was re-tested only when its own module
  changed again, so the ordinary way a survivor dies -- someone writes the
  test, in a test file, on a module the range never touches -- reached no
  resolver: `mutant_killed` never got a run, and the gate's `gap_addressed`
  needs a test-stem mapping plain names do not satisfy (`test_runner_shadow.py`
  never maps to `runners/shadow.py`; that survivor was killed by perturbation
  on 2026-08-28 and could not close). Now, when the item's range changes any
  test file, open mutation survivors are regenerated from their fingerprints
  and put through the identical stage-1 / full-suite confirmation path, and a
  confirmed kill is claimed as `mutant_killed` -- the proof stage 2 already
  makes, on the suite that defined the finding. Runs after the range's own
  mutants, skips survivors bound by `.aramid-suppressions.toml` (an
  equivalent-mutant entry says unkillable), leaves the range's mutation scores
  untouched, and is bounded by `[mutation].retest_cap` (3) inside the item's
  budget; `retest_open_survivors = false` switches it off. The note reads
  `re-tested N of M open survivor(s), K killed`.

### Changed

- **`aramid doctor` exits 2 when aramid itself is installed editable while
  any repo is registered.** Every registered repo's hooks resolve
  `python -P -m aramid` to the live install, so an editable live install
  gates all of them with a working tree, uncommitted edits included -- the
  state this project's own history calls a hazard. The `EDITABLE` notice was
  advisory because an editable install on a machine with no consumers is
  legitimate; it still is, and stays advisory with nothing registered. With
  consumers it now fails, the same widening of exit 2 as "configured but not
  enforced" and for the same reason: 0 was a false green light. The stderr
  line names the registered count and the remedy (`scripts/promote_live.py`).
  `init` prints doctor's report but keys on the toolchain probe directly, so
  onboarding is unchanged. Raised by the llm-review consumer twice (ledger
  53073121, then 02e89b6e disputing the suppression of the first); the
  suppression is retired with this change.

### Fixed

- **The mutation consumer's baseline no longer depends on which wheel is
  promoted.** `tests/unit/test_version.py::test_installed_metadata_matches_dunder_version`
  compared the tree's `__version__` with whatever distribution
  `importlib.metadata` answered for. In the checkout that is the regenerated
  egg-info; in a fresh drain worktree there is none, so the promoted wheel
  answered and the suite went red at every promotion for every queued item
  whose head predated it -- three drains on 2026-08-28 reported "baseline
  failing" over 1452 passing tests and one machine-shaped comparison, and
  three at one head trips the consumer's give-up. The guard now skips, naming
  both paths, unless the answering distribution describes the imported tree
  (metadata beside the package, or an editable install of this tree -- the
  CI shape, pinned hermetically); the artifact assertion moved to
  `tests/e2e/test_wheel_packaging.py`, where the wheel is compared with the
  tree it was built from (perturbation-proven: a static `version = "9.9.9"`
  fails it).

- **`aramid resolvers` graded the python `mutant_killed` resolver nowhere,
  and now cannot lose a resolver that way again.** `consumers/mutation.py`
  claims `Repaired(tool="mutation", reason="mutant_killed")` and
  `resolve_repaired` records the yield under that pair, but the report's
  registry knew `mutant_killed` only for `js-mutation`; `collect` walked the
  registry and dropped every observed pair it lacked, so this repo's own
  ledger -- three such yields since 2026-08-12, three resolutions -- rendered
  as "no resolver defects (11 resolvers graded)". A twelfth row now exists,
  and an observed pair the registry never learned is rendered as an
  `UNREGISTERED` defect row with its real numbers instead of vanishing.
  Found by reading the events table directly after a handover repeated the
  report's silence as fact. `status`'s "resolver defects: N" counts the new
  row like any other.

## [0.5.1] — 2026-08-28

### Fixed

- **`aramid arm` accepts every spelling TOML accepts -- and refuses, rather
  than corrupts, when it cannot.** The section and key patterns matched only
  the canonical column-0 form. An indented header (`  [shadow]`), a trailing
  comment on a header (`[shadow]  # bake started ...`), whitespace inside the
  brackets (`[ shadow ]`) or an indented key were all legal TOML that the
  loader read and `arm` could not see, so it appended a SECOND header or key,
  `tomllib` refused the result ("Cannot declare ('shadow',) twice"), and `arm`
  had already printed its success line and returned 0. The next `aramid check`
  then crashed in `load_config` -- on a file aramid itself had broken.
  Reported by the llm-review consumer against the 0.5.0 arm fix; reproduced on
  four shapes, not the one reported. Two layers: the patterns now accept
  indentation, inner whitespace and header comments, and re-emit a key's
  indentation; and every rewrite is parsed with the loader's own parser before
  it is written, with the key required to read `true` where the loader reads
  it. A spelling no line pattern can see (a dotted key, a quoted header) now
  ends in a refusal that names the key and leaves the file byte-for-byte
  unchanged, exit 3, instead of a success line over a broken config. A file
  that does not parse before `arm` runs is refused the same way.

- **`scripts/promote_live.py` no longer accepts an editable install as
  "already live" because its version matches.** The pre-check returned 0 on
  version equality alone. The one time anyone runs this script -- to undo an
  accidental `pip install -e .` right after a release -- is exactly when the
  checkout's `__version__` equals the version being promoted, so it printed
  "Nothing to do." and left every consumer on the working tree. The probe now
  also reports whether the installed distribution is editable
  (`direct_url.json`, the key `aramid doctor` reads), and one predicate decides
  both the pre-check and the post-install check: resolving inside the checkout,
  an editable distribution, or no distribution metadata at all is "not
  promoted", and the released wheel is reinstalled over it. Reported by the
  llm-review consumer. The script had no tests; it now has.

### Tests

- Four surviving mutants killed, each proven by applying the mutant and
  watching its test fail: `_misplaced_lines`'s empty-span sentinel (a key on
  line 1 with no section was silently exempt from the NOTE), the shadow
  runner's `line=1`, and both `_live()` branches in `promote_live.py`.
- Three llm-review notes that the code already answers at the cited line are
  suppressed in `.aramid-suppressions.toml`, each with the design it argues
  against and the alternative it proposes, so the open set is the set that
  needs reading. A fourth (the cli.py:210 mutant) was already suppressed as an
  equivalent mutant; `ledger list` shows it `[open]` because the tracked file
  is applied on read -- `ledger filter` is the view that answers "what is
  actually open".
- `test_version.py` binds its subprocess through the `checkout_env` fixture
  like every other subprocess test, with `-P`.

## [0.5.0] — 2026-08-27

### Added

- **`aramid arm --shadow`.** `shadow` was the only armable consumer with no CLI
  path: the key `[shadow].shadow_block_armed` was read by `policy.classify` from
  the moment the runner shipped, but `aramid arm --help` listed
  `--llm/--autolearn/--tdd/--mutation/--mutation-score/--red-proof` and nothing
  for it, so an operator reaching for the command that exists to arm things
  concluded it could not be armed. Reported by a consumer (interop round 126
  section 4a). The gap was the surface, not the mechanism.

  **Its message deliberately does not mirror its siblings.** Every other arm
  flag reports "now BLOCK at pre-push", because every other armable runner is
  pre-push only. `shadow` is in `pipeline._GATE_TOOLS` for `PRE_COMMIT`,
  `PRE_PUSH` and `ALL`, so arming it changes what happens at COMMIT time as
  well, and it says so. An operator told "pre-push" would not expect the next
  commit to be refused.

### Fixed

- **The suite's subprocess tests graded the installed wheel, not the
  checkout.** `pythonpath = ["src"]` is a pytest ini setting: it shapes the
  pytest process's `sys.path`, and a child process inherits none of it. So
  every test that spawned `python -m aramid` -- the CLI exit-code tests, the
  ledger encoding test, the triage dispatch test, and the six e2e commits that
  fire a real shim -- resolved whatever aramid the machine had INSTALLED. On a
  machine running the two-aramid separation that is the promoted wheel, a
  different program from the one under test, and the suite had run that way
  since the separation was built. Measured: with `aramid arm --shadow --llm`
  the wheel answered "unrecognized arguments: --shadow", the checkout answered
  "--llm: not allowed with argument --shadow", and both exited 3 -- so a
  mutual-exclusion test for a new flag passed against the wrong program for the
  wrong reason. CI never saw it: CI installs `-e`, and a bare child finds the
  checkout by accident of the install mode. The local pre-push gate, which runs
  this suite, is exactly where it landed. `tests/unit/test_version.py` had
  already solved this for itself, in isolation, and said why.

  Now a suite-wide `checkout_env` fixture (`tests/conftest.py`) prepends the
  parent's own `src/` to PYTHONPATH -- derived from `aramid.__file__`, so a
  perturbation run pointed at a scratch tree stays honest; prepended rather
  than assigned, the product's own `run_subprocess` rule -- and every launch
  site binds explicitly, with `-P`. Nothing mutates `os.environ`: that would
  silently re-bind the product's own gate subprocesses, whose tests assert what
  THEY prepend. Guarded by `tests/unit/test_checkout_env.py`, whose control
  measures whether a bare child on the running machine is a different program
  and SKIPS BY NAME where it is not (an editable install), so a vacuous
  identity test is reported rather than counted as a pass.

- **The launch guard flagged prose that cites the hazard as the hazard.**
  `tests/unit/test_launch_shadowing.py` (0.4.1) excluded docstrings and nothing
  else, so the first runtime string to *mention* `python -m aramid` -- the
  `arm --shadow` help text and its confirmation message -- was reported as an
  unguarded launch and blocked a correct commit. The discriminator is now
  mechanical rather than a list of exemptions: in `sh` a backtick is command
  substitution, so no real launch template can wrap its own command in a pair
  of them, and every prose mention does. Measured before relying on it (zero
  of the real templates contain one; three of three prose mentions do),
  applied per occurrence so a line that cites AND launches is still checked,
  and it fails closed on an unbalanced count. Because this *relaxes* a
  security guard, all three real launch shapes were perturbed back to
  unguarded and each was still caught.

- **`aramid arm` could rewrite a same-named key in the wrong place, report
  success, and arm nothing.** Every sectioned rewrite (`--llm`, `--mutation`,
  `--mutation-score`, `--red-proof`, and the new `--shadow`) searched the whole
  file for its key, so a stray `shadow_block_armed = false` at the TOP LEVEL --
  an easy mistake, because `semgrep_block_armed` and `tdd_block_armed`
  genuinely live there -- was rewritten to `true`, the command printed "now
  BLOCKS at every gate" and returned 0, and `[shadow].shadow_block_armed`, the
  only key `policy.classify` reads, stayed unset. The two root rewrites had the
  mirror hole: a twin inside some `[table]` would be rewritten while the loader
  reads the top level. Reported by the llm-review consumer on the commit that
  added `--shadow`, reproduced before anything was tagged, and the tag was held
  for it.

  Every rewrite is now scoped to the span the loader reads from -- the shape
  `--autolearn` already had -- through one shared pair of helpers. A same-named
  key outside that span is never the target: it is left exactly as written
  (it is the operator's text, not aramid's to delete) and named on stderr with
  its line number. The old docstrings justified the missing scope with "the
  key name is globally unique"; uniqueness across sections was never the risk,
  placement was.

## [0.4.1] — 2026-08-26

### Security

- **Two generated launches reached `python -m aramid` without `-P`, and both
  fire by themselves.** `aramid schedule install` rendered a Windows Scheduled
  Task `<Arguments>-m aramid drain --all</Arguments>` and a crontab line of the
  same shape. `-m` puts the current directory on `sys.path[0]`, so an
  `aramid.py` at whatever directory the launch happens to run from is imported
  instead of the installed package.

  Worse than a hook, for two reasons. These fire on a **timer**, so there is no
  human present to notice anything odd. And **cron's default working directory
  is `$HOME`** — user-writable, and not a repo root, so the `shadow` runner
  added in 0.4.0 does not scan it.

  ⚠️ **Upgrading does not fix an already-installed task or crontab line.**
  The generator is fixed; the artifact it wrote earlier is not. Re-run
  `aramid schedule install` **after upgrading** to regenerate it —
  `schtasks /Create` passes `/F` and the cron path replaces by marker, so both
  overwrite cleanly. Re-running it on 0.4.0 or earlier reinstalls the old,
  unguarded form.

- **aramid's own CI gate ran `python -m aramid` from the checkout root.**
  `.github/workflows/aramid.yml` invoked the gate twice with no `-P`, and
  GitHub Actions runs steps from the workspace root. A commit — or a fork
  pull request — adding `aramid.py` at the repo root would be imported
  instead of the installed package **in the job whose purpose is to detect that
  file**. The `shadow` runner cannot cover this: the hijack happens at import,
  before the gate that would have run the detector.

- **The guard against exactly this could not see either of them, and said it
  could.** `tests/unit/test_hook_shim_shadowing.py` read only `hooks.py`, and
  its non-vacuity check asserted `len(shims) == 2 * len(GATES) + 1` — both
  sides derived from the same hand-maintained list, so it proved the list was
  internally consistent, never that it was complete. Measured: adding a fourth
  renderer emitting `-m aramid` with no `-P` left all twelve of those tests
  green. Its docstring claimed that count was what would catch such a renderer;
  that claim is corrected rather than left standing.

  `tests/unit/test_launch_shadowing.py` replaces enumeration with **discovery**
  — it walks every string literal in the package by AST and asserts each one
  reaching `-m aramid` is preceded by `-P`, with a separate scan of
  `.github/workflows/`. Nothing to keep current, and nothing to escape by
  naming a renderer differently. Docstrings are excluded deliberately:
  `runners/shadow.py` documents this very attack, and flagging the description
  of a hazard as the hazard is how a guard accumulates exemptions until it
  means nothing.

### Fixed

- **`aramid override` refused a BLOCK-tier finding without ever saying that a
  gate-start sweep was why it was back.** Meeting a run of these on an
  unrelated push, "a local override is not permitted" answers a question the
  operator did not ask. The refusal now reads the ledger and — **only when a
  sweep actually revoked an earlier override of that finding** — names the
  sweep, its cause in the same words the gate-start notice uses, and how many
  findings that same sweep reopened, so a batch reads as one re-adjudication
  rather than N unrelated denials. A finding that is BLOCK-tier on first
  detection was never swept and is told nothing, because a fabricated causal
  claim is worse than no explanation.

- **`init` wrote or appended to `.gitignore` and said nothing about it.** The
  last of the three artifacts a fresh onboard leaves in a consumer's tree
  (`aramid.toml` was already announced; `ARAMID.md` was fixed in 0.4.0). It now
  names the file, distinguishes creating it from appending to it, and lists the
  entries it **actually** added rather than all of them — naming a line that
  was already there sends a teammate looking for it in a diff that does not
  contain it. Silent on re-init, by construction: only missing entries are ever
  written.

## [0.4.0] — 2026-08-26

### Added

- **`shadow` runner — a file at the repo root that hijacks `python -m` is now a
  gate finding.** `python -m <name>` puts the current directory on
  `sys.path[0]`, so `aramid.py` (or `aramid/__init__.py`) at a repo root is
  imported *instead of* the installed tool by every `-m` launch from that root:
  git hooks, agent hooks, MCP servers, editor tasks. Hooks discard output, so a
  hijack is silent. Requested by the operator via interop round 117.

  **It is a runner and deliberately not a self-check.** The obvious fix — a
  guard inside aramid that refuses when `aramid.__file__` is not the installed
  location — *cannot fire in the case it exists to catch*: when the shadow
  wins, the real package is never imported, so nothing inside it runs. Measured
  from a directory holding a hostile `aramid.py`, control firing:

  ```
  python -m aramid --version     -> *** SHADOW aramid.py EXECUTED ***  rc=0
  python -P -m aramid --version  -> aramid 0.3.1
  aramid --version (via PATH)    -> aramid 0.3.1
  ```

  A self-check would pass every test anyone could write for it and protect
  nothing. Detection has to be a claim about the *file*, made by a process that
  is not the one being hijacked — which is why `-P` (or a console script) is a
  **precondition** for this check rather than an alternative to it.

  The predicate excludes a measured false positive:

  ```
  <name>.py          at the root   -> HAZARD
  <name>/__init__.py at the root   -> HAZARD
  <name>/ without __init__.py      -> NOT a hazard, not reported
  ```

  A bare directory is only a PEP 420 namespace portion, and a namespace portion
  loses to a regular package wherever it sits on `sys.path`.

  Runs on **every** gate including pre-commit — the hazard fires on every
  commit, and the check is a handful of `stat` calls with no subprocess, so it
  can never be MISSING or TIMEOUT.

  **Ships disarmed.** The predicate is exact, but `graphite` is also a real
  distribution name and a repo may legitimately vendor one at its root; a new
  BLOCK-by-default would hand those repos an unattended red on upgrade. The
  reporting is the new capability — nothing reported this before. Arm with
  `[shadow] shadow_block_armed = true`; this repo arms it.

### Fixed

- **`aramid init` regenerated its own tracked `ARAMID.md` and said nothing about
  it.** The file is aramid-owned and ALWAYS regenerated, so a template change
  leaves a consumer's tree dirty with a file they did not write, no line of
  output naming it, and nothing that mentions it again. In one consumer it sat
  uncommitted long enough that a *different* repo's agent raised it as an open
  item — the tool making its own housekeeping somebody else's chore.

  `init` now names it and gives the command, on stderr, before the summary:

  ```
  aramid: init: ARAMID.md is not tracked yet -- aramid owns and regenerates it,
  aramid: init:   and other machines and agents read it from the repo:
  aramid: init:       git add ARAMID.md && git commit -m "chore: sync ARAMID.md"
  ```

  Silent when the committed copy already matches — a line on every re-init is
  noise that trains people to skip the summary — and silent when git cannot
  answer, because telling someone to commit a file in a directory git does not
  manage is worse than saying nothing.

  **Deliberately a notice and not an auto-commit.** Committing inside a
  consumer's repo picks their branch, author and signing policy for them, and
  would need `--no-verify` to stop `init` re-entering aramid's own pre-commit
  gate — shipping a hook bypass in the tool whose whole purpose is that the
  hook runs. Auto-commit is strictly more intrusive than a BLOCK verdict, and
  the `shadow` runner in this same release ships disarmed for exactly that
  reason. Known adjacent gap, unfixed: `_update_gitignore` is still silent
  about the `.gitignore` it creates or appends to.

- **Four integration tests were time bombs that armed on 2026-08-20 and
  blocked every push.** `cmd_drain` runs `queue.expire_stale(...)` against the
  wall clock with a 30-day default, and the tests enqueued at a hardcoded
  `2026-07-20T10:00:00+00:00`. Thirty-one days later the item aged out, drain
  found nothing, and four assertions failed with no clue why:

  ```
  aramid drain: 0 item(s) drained, 0 left
  E  AssertionError: drain must have run the mutation consumer
  ```

  They failed in 5s instead of the 35s they take when they do real work — the
  suite had gone vacuous before it went red. CI never caught it: the last run
  was 2026-08-15, four days before the expiry, so the tests were green in
  every run that ever executed them.

  Fixed by enqueueing relative to now (a shared `recent_iso` fixture) rather
  than at a literal date. `tests/unit/test_queue.py` already tested the expiry
  boundary correctly, in offsets from a clock it owns; that is the model.

  A new guard, `tests/unit/test_queue_test_hygiene.py`, keeps drain tests off
  literal enqueue dates. It is scoped to files that actually call `cmd_drain`,
  not to literal dates in general — `test_status.py` deliberately enqueues at a
  fixed date and asserts on that exact string in rendered output, which is
  correct. The hazard is the combination, so the guard names the combination,
  and it carries its own anti-vacuity test because a sweep that matches no
  files would pass while proving nothing.

- **A hook shim relocated by another tool could never receive a template fix,
  so the round-57 `-P` guard never reached it — on a hook that fires on every
  commit and swallows all output.** When another managed tool (graphite) owns
  `post-commit`, aramid's own shim survives beside it as `post-commit.local`
  and keeps running via that tool's chain. `install()` refused the *slot* —
  correctly, since chaining a managed hook double-runs both tools' gates — but
  the refusal was slot-level, so aramid's own relocated sibling was skipped
  too, permanently. Found by the graphite agent running `aramid init` and
  watching it fix two slots out of three (interop rounds 112/114).

  The artifact this left behind, in every graphite-managed repo that also runs
  aramid:

  ```
  "$INTERP" -m aramid triage HEAD --budget 15 >/dev/null 2>&1 || true
  ```

  `python -m aramid` with the repo root as `sys.path[0]`, no `-P`, on every
  commit, with all output discarded — so a shadowing `aramid.py` at the repo
  root would execute silently. Latent rather than live wherever no such file
  exists, but nothing reported it and re-running `init` did not fix it.

  `install()` now regenerates aramid's own relocated shim in place. Refusing
  the foreign slot and refreshing our own sibling were always different
  decisions; only the first was intended.

  It never rewrites `<hook>.aramid-chained` — that path is what a shim *execs*,
  so writing a shim into it would make it exec itself, an unbounded loop on
  every commit. It matches the same `startswith(hook)` + marker test as a real
  relocation, so the exclusion is explicit and pinned by its own test.

- **The notice for that slot asserted a staleness result from an arming
  check.** It read "not stale, nothing to resolve" whenever a relocated shim
  existed — but the check that produced it only established the shim was still
  *armed*, never that it was *current*. Those are different questions, and
  answering the second with the first is what kept a pre-`-P` shim invisible.
  The notice now reports what actually happened: regenerated, already current,
  or **stale and not regenerated**.

  That third state exists because regeneration is best-effort — a read-only or
  locked file must not fail the whole install — and "we could not rewrite it"
  is not "it did not need rewriting". The first draft of this fix collapsed
  those two into one boolean and so reported an unrepaired stale shim as
  current, reintroducing the same lie one layer down.


## [0.3.1] — 2026-08-15

### Fixed

- **The release workflow could not publish if the operator took more than a day
  to approve.** `gated-dist` was uploaded with `retention-days: 1`, while
  `publish-pypi` sits behind a required-reviewer gate that has no time limit.
  The two contradicted each other and the contradiction was invisible until the
  worst possible moment. Measured on the v0.3.0 run:

  ```
  artifact created   2026-08-12T07:33:40Z
  artifact expired   2026-08-13T07:33:40Z
  reviewer approved  2026-08-14T14:54:40Z    <- ~31h after the window shut
  ```

  ```
  ##[error]Unable to download artifact(s): Artifact not found for name: gated-dist
  ```

  The publish step then *skipped*, so nothing was published and the run went
  red — the operator having just authorised an irreversible upload. Now
  `retention-days: 90`, the public-repo ceiling; the correct bound is "longer
  than any human approval delay" and no smaller number expresses it.

  **What did not catch this is the interesting part.** The TestPyPI rehearsal
  exists to exercise "the gated-dist upload/download round-trip" before
  production, and it passed every time — because it runs immediately after the
  build, always inside the artifact's lifetime. A rehearsal that always runs
  inside the window cannot detect a window that closes. The gate being
  rehearsed was never the gate that failed.

  Recovery also needed the GitHub Release deleted first: `publish-testpypi`
  already anticipated re-runs with `skip-existing: true`, but `gh release
  create --verify-tag` collides with its own earlier output. Half the workflow
  was re-run aware and half was not, and nothing said so.

- **`RELEASING.md` told you to run the one command it also forbids.** Step 2
  read "Re-run `pip install -e .`", while the same document's "Never `pip
  install -e .` in this repo" section explains that doing so collapses the
  two-aramid separation and puts the uncommitted working tree in front of every
  consumer repo on the machine. The step predated the separation and was never
  revisited. Following the release process literally would have compromised the
  machine, with `aramid doctor` then reporting it. Step 2 now regenerates the
  gitignored `src/aramid.egg-info` in place, which writes nothing to
  `site-packages`.

- **`test_version_flag_prints_the_real_version` was comparing two different
  aramids.** It spawns `python -m aramid --version` as a subprocess, and a
  child inherits none of pytest's `pythonpath = ["src"]` ini setting — so it
  resolved the INSTALLED wheel and compared that to the checkout's
  `__version__`. The assertion passed only while the two happened to agree, and
  went red on the first version bump after the separation existed. It now pins
  `PYTHONPATH` for the child, derived from `aramid.__file__`. Both halves were
  live at the time, which is what made it legible:

  ```
  bare subprocess   ->  aramid 0.3.0   (the installed wheel)
  PYTHONPATH=src    ->  aramid 0.3.1   (the checkout under test)
  ```

  The recurring rule: a seam that must reach a subprocess has to be an
  environment variable. An ini setting, a monkeypatch or a `sys.path` edit stops
  at the process boundary.

- **`injection-dataflow.python-query-built-then-executed` flagged code where
  the interpolated string never reaches the database.** The rule's sequential
  patterns pair on the *name* `$Q`, and semgrep's `...` spans the statement
  that rebinds it — so building a query, replacing it with a constant, and
  running a parameterized execute was reported as injection. Reported by a
  downstream repo with a three-line repro, reproduced here before any fix.

  They also killed the obvious hypothesis before reporting it. A probe form —
  interpolate into an unused name, then execute a *different*, wholly constant
  query — is **not** flagged, so the pairing is not scope-level, and the rule's
  genuine catches were not earned by the same looseness that produced the false
  positive.

  **The fix requires the replacement to be the very next statement, and that
  adjacency is load-bearing.** The first version allowed `...` between the two
  assignments and was measured to drop a true positive: with `...` there, an
  intervening `if` matches too, so a rebind on only *one* branch reads as
  unconditional and the still-vulnerable else path stops being reported. A
  precision fix that costs a true positive is not a precision fix; both
  directions are now pinned.

  Recall was the explicit constraint — the reporter said they did not want it
  traded for this — so it was measured rather than assumed, on seven arms
  (five from the round-69 fixture plus the two forms this rule catches on the
  new one). All seven survive. The reported repro used an f-string; the defect
  was never specific to one, so the fix covers all five build forms for both
  `execute` and `executemany` — the concatenation variant was found here, not
  reported.

- **`aramid override` could suppress a finding that is BLOCK-tier right now**,
  because it read the ledger's *stored* verdict instead of computing the
  current one. `policy.classify` computes a verdict when a finding is detected
  and the ledger is append-only, so the row never moves again. Every armable
  tool therefore stores `warn` for anything drained while its `*_block_armed`
  flag was false — and arming is retroactive by design, so those findings are
  BLOCK-tier afterwards while the row still reads `warn`.

  Measured, not reasoned: with `mutation_block_armed = true` and
  `policy.classify` returning BLOCK for the finding, `aramid override`
  returned 0 and wrote the suppression.

  **For mutation this is terminal rather than merely misleading.**
  `mutation_gate.mutation_gate_findings` skips any record whose status is not
  `open`, so once the override flips the status the armed BLOCK never surfaces
  again — permanently, silently, through a gitignored file with no reviewable
  artifact. That is the exact defeat the LLM branch of this command was added
  to prevent; LLM findings got a dedicated `is_confirmed_critical_llm` guard
  *because* their stored verdict is always `warn`, and mutation, tdd and
  red-proof have no such guard while the stored value is their only signal.

  The new check is **ORed with the stored verdict, never a replacement**, so it
  can only refuse more. Recomputing alone would also *widen* the command —
  dropping a rule from `block_rules` would make its already-stored BLOCK
  findings locally overridable — and widening what a gitignored file may hide
  is the one direction this command must never move.

  **Failure refuses.** The first cut of this fix caught every exception and
  answered "not BLOCK-tier", justified in its own docstring as degrading to
  today's behaviour. It degraded to today's *bug*, on a path the person wanting
  the override controls: `aramid.toml` is an ordinary writable repo file, so one
  malformed line made `load_config` raise and handed the decision straight back
  to the frozen `warn` — a documented switch for turning this fix off. An
  unreadable config now refuses with its own message naming the config rather
  than the suppressions file, because "I could not answer the question" is not
  "you used the wrong channel".

  Note `[pack].pack_block_armed` defaults to **true**, unlike every other
  arming flag, so a pack-prefixed rule is BLOCK-tier even with no `aramid.toml`
  present. A pack finding stored `warn` is therefore one detected while pack
  was explicitly disarmed — exactly the case this fix is for, not a regression.

  **This left one residual, and it is CLOSED in this same release** by the
  gate-start invalidation sweep described below: an override recorded while a
  tool was *disarmed* used to survive arming. The paragraphs below are kept
  because the measurement in them was wrong in a way worth recording.

  That residual was **not theoretical, and this repo was an instance**. As
  originally measured on aramid's own ledger:

  ```
  aramid ledger filter --status overridden --tool <t> --json
    mutation   2      tdd  1      red-proof  6
  ```

  **That count — nine — was wrong, and the error was one of omission.** It
  enumerated three tools and silently dropped `llm-review`, which holds **ten**
  more. The real population is **19**, re-measured from the ledger rather than
  recalled:

  ```
  finding_overridden events                     22
  distinct findings, materialized "overridden"  19
    llm-review 10   red-proof 6   mutation 2   tdd 1
  ```

  The nine figure had already travelled: it was quoted to a downstream repo,
  who reasoned from it when arguing the migration policy for legacy rows. Their
  argument survived the correction — 19 is still bounded and still countable in
  advance — but the number did not, and nothing in either process would have
  caught it. A count enumerated tool-by-tool is only as complete as the list of
  tools you thought to type.

  All 19 store `verdict: "warn"` and all four tools are currently disarmed, so
  nothing was being defeated — they are legitimate bake-time suppressions. But
  arming any of those tools silently promotes the findings underneath them, and
  the two mutation rows would become permanently invisible to the gate, because
  `mutation_gate_findings` filters on `status == "open"` *before*
  `policy.apply_overrides` ever sees them. Note the asymmetry that makes
  mutation the severe case: freshly-scanned findings do reach `apply_overrides`,
  which re-checks the **current** verdict and refuses to downgrade a BLOCK
  (`test_override_does_not_downgrade_block_finding`), so for
  ruff/semgrep/tdd/red-proof a stale override is misleading rather than
  load-bearing.

  Fixing the existing rows was therefore a *different* change from refusing new
  ones: refusing future overrides does nothing about the 19 already recorded.
  What closes it had to decide what an override recorded under one arming state
  means under another — at the gate, not at the CLI. That is exactly what the
  sweep below does.

### Added

- **Arming now revokes an override that was granted while the class was
  disarmed.** An operator who suppressed a WARN was never asked whether they
  would suppress a BLOCK; arming asks a question their override never answered,
  so the override stops binding and the finding returns to `open` for
  re-adjudication. This closes the residual named under the `aramid override`
  fix above.

  **Recorded as an event, never computed from config at read time.** Computed,
  disarming would silently restore the suppression — the predicate just flips
  back, and a security decision would be undone by editing a TOML key with no
  record it ever applied. As an event, the append-only log makes revocation
  one-way for free: nothing about disarming emits a counter-event, so
  re-suppressing costs a new decision that leaves an artifact.

  **Emitted from a sweep at gate start, never from the detection path.** Every
  armed tool's gate skips records whose status is not `open` — mutation's is
  the sharpest — so an invalidation waiting for the finding to re-fire would be
  eaten by the very filter that makes a defeated block permanent: suppressed,
  therefore never re-detected, therefore never re-opened.

  The sweep reuses the *same* composite `aramid override` refuses on rather
  than mapping tools to their `*_block_armed` flags. Two implementations of one
  question drift, and a flag-keyed map gets the LLM case wrong:
  `policy.classify("llm-review", ...)` always returns WARN, so `llm_block_armed`
  promotes only confirmed-CRITICAL findings — a tool-keyed sweep would revoke
  overrides arming never touched, which is 10 of this repo's own 19 rows.

  Each invalidation records a **cause** — `recorded_disarmed` when the override
  carries the arming state it assumed, `arming_state_unrecorded` for rows
  written before that field existed — and the report gives the count broken
  down by cause rather than summed. "9 override(s) invalidated by arming:
  arming state was not recorded when they were made" is a different message
  from a bare notice, and it is the difference between an operator
  re-adjudicating and an operator hunting for a bug.

  `aramid override` now records the arming state in force when it grants a
  suppression, collected by *walking* the config for `*_armed` rather than from
  a literal list of today's six flags — a list is correct the day it is written
  and silently wrong the day someone adds the seventh.

  **Known and stated rather than discovered later:** this repo cannot dogfood
  the mechanism. Its blast radius here is a measured zero, because all four
  tools holding overrides are disarmed and no `llm-review` row is
  confirmed-critical. The first real firing will be on a consumer's machine.

- **`ledger list`, `show` and `filter` now report the tier a finding has NOW,
  not only the one frozen at detection.** The stored `verdict` is a snapshot
  `policy.classify` computed when the finding was detected, and the ledger is
  append-only so it never moves again — while arming is retroactive and rules
  get demoted. A row could read `warn` while the finding blocked today, with
  nothing on it saying so.

  `verdict` stays frozen deliberately: an auditor still needs "what would this
  be if the suppression were withdrawn". `verdict_now` is the missing other
  half, and it appears on **every** `--json` row, including those whose tier
  has not moved — a field present on some rows and absent on others invites the
  reader to infer meaning from the absence, and that inference is unverifiable
  from the row. Which value you are reading is therefore answered structurally
  rather than by a provenance flag nobody can check.

  The text surface is the deliberate exception: `[now: block]` appears only
  when the tier actually moved. That row never printed `verdict` at all, so
  there is no pair to disambiguate and an unconditional marker would be noise.

  An unreadable config now **refuses** these queries (exit 3) rather than
  emitting rows with a null tier, mirroring `aramid override`: being unable to
  read the config is being unable to answer. This deliberately differs from the
  suppressions handling in the same command, where a malformed file leaves the
  per-row marker absent — that is a marker whose absence carries meaning, this
  is a value promised on every row.

  The computation lives in a new `aramid.tier` module, shared with
  `override._is_block_tier_now`. What is *not* shared is the ratchet:
  `verdict_now` reports truth and may answer WARN for a row stored `block`,
  while `override` ORs with the stored verdict so it can only ever refuse more.
  Widening what a gitignored local suppression may hide is the one direction
  that command must never move, and a test pins it — proven to bite against a
  scratch copy with the composite collapsed.

- **The SQL blind-spot fixture is now an executable contract.** 14 forms in
  which every hazardous shape is paired with a safe twin that looks almost
  identical, so a matcher keying on syntax rather than flow is caught
  over-firing rather than rewarded for it — most sharply the `+=`-in-a-loop
  pair, where the *correct* variable-length-clause idiom differs from the
  injection by very little.

  **Four of the seven real hazards are not reported by this rule** —
  cross-function assembly, attribute targets, container-built-then-iterated,
  and `+=` in a loop.

  Three of the four are also missed by the reporter's independent taint oracle,
  which is the failure mode two independent implementations are meant to rule
  out: they fail together because they fail for the same structural reason,
  both reasoning within one scope about one name. Any recall figure derived by
  comparing them is uninformative on that class.

  **That cross-tool count is recorded here as attribution, not as a
  measurement, and the tests deliberately no longer state it.** It was four
  when first written and three under two hours later — fixing an unrelated
  defect in that oracle moved one form into its claimed set. It describes a
  tool in another repository that cannot be run or read from here, so it is
  inherited by construction and free to go stale silently, which it did, inside
  a comment that read like something measured. The tests now assert only what
  they can observe about this rule; the cross-tool status lives in the channel
  record where it is dated and attributed.

  Those four are marked `xfail`, **not** asserted absent. Asserting them absent
  would encode four defects as expected behaviour and hand a red "regression"
  to whoever eventually fixes one; a fix should flip them to XPASS. The fixture
  is a probe, not a benchmark — every shape in it came from a *published*
  blind-spot list, so it holds the gaps both sides already knew about and
  structurally cannot hold the ones they do not.

- **`ledger filter` now says which open findings anyone has actually looked
  at.** A committed suppression lives in `.aramid-suppressions.toml` and never
  reaches a ledger row, so an adjudicated finding and one nobody has ever
  examined were shape-identical: both `status: open`, both `verdict: block`,
  both `reason: null`. `check` distinguishes them (a suppressed finding renders
  INFO); `ledger filter` is the surface a reader uses to ask *what is
  outstanding*, and it did not.

  Reported from a downstream repo, where it hid a real never-adjudicated `S105`
  among nineteen reviewed rows — a finding that had been open for weeks because
  a range-scoped gate had never had that file in scope.

  `--json` gains `suppressed` and `suppressed_reason`; the text row gains a
  `[suppressed: <reason>]` marker. **`verdict` is deliberately left alone** —
  it is the finding's own tier, a suppression is a separate decision about it,
  and collapsing the two would lose the ability to ask what this would be if
  the suppression were withdrawn. Additive, so existing readers are unaffected.

  Replayed against aramid's own ledger before shipping, which immediately
  corrected a misreading of it: of four open findings, two are adjudicated. The
  session that added this had described all four as outstanding.

### Fixed

- **Three defects in this release's own fingerprint fix, found by aramid's own
  reviewer reviewing it.** The drain reviewed the commits above and raised
  three findings against them. All three were real.

  1. **The semgrep adapter resolved a tool-reported path against the wrong
     root.** `file=` was relativized with `ctx.root` while the line-content
     read got the raw `item["path"]` and a bare `Path(...)`, i.e. the aramid
     process's cwd. semgrep runs with `cwd=ctx.root` and reports
     invocation-relative paths, so whenever the process cwd differs the read
     either fails — silently reverting to the ref lookup the fix exists to
     avoid — or finds a **same-named file elsewhere and succeeds**,
     fingerprinting a line from an unrelated file. `scanned_line_reader` now
     takes the root as a required argument and resolves relative paths against
     it.

  2. **A failed read silently reverted to the skewed ref lookup.** The reader
     returned `None` on an unreadable file or an out-of-range row, and `None`
     already meant "this runner does not participate" — so the rare failure
     path quietly reinstated the exact hazard, with nothing in the output
     saying which source an id came from. A converted runner now always makes a
     positive statement: failures yield `CONTENT_UNREADABLE`, a value that
     cannot occur in source and therefore cannot collide with an adjudicated
     finding's id.

  3. **The widened-scope note quoted the pre-filter file count.** `len(files)`
     was interpolated inside `_discover_files`, before `run_gate` applies the
     ignore-path filter, so the note claimed coverage of files the runners were
     never handed — in the one report a reader uses to decide whether an absent
     finding means clean or unscanned. `_discover_files` now returns the cause
     and `run_gate` composes the note with the filtered count. Measured: 4
     tracked files, `vendor/**` ignored, note reads "scanned all 3".

  Known, not fixed here: running `check` from a **subdirectory** degrades
  semgrep and gitleaks entirely. Found while trying to exercise (1) end to end,
  which is why (1) is pinned by unit tests against `scanned_line_reader` rather
  than through the CLI.

- **`_skip_streak_lines`' docstring still specified the rule that was removed
  for a security reason.** `06e7f46` replaced "a gate's eligible set is the
  tools that have actually appeared at it" with a recorded `expected` set,
  because the old rule cannot see a scanner that never started. The inline
  comment explaining that landed; the docstring six lines above it kept
  presenting the old rule as the design — including its rationale ("no runner
  table to keep in sync"), which is the argument for reintroducing the blind
  spot.

  Found by not dismissing a stale-looking finding. aramid's own LLM reviewer
  had flagged this and the finding was still open; the reasonable-sounding read
  was "the code is fixed, so the finding is stale and `auto_resolve_llm` has a
  gap." Neither half was true. The reviewer had quoted the **docstring**, the
  docstring was still wrong, and the resolver was right not to fire — it
  resolves on the quote disappearing, and the quote was still there.

  This is the third recorded instance of `auto_resolve_llm`'s documented
  known limitation (a fix that does not move the quoted line leaves the finding
  open), and the first where the finding was still saying something true. The
  docstring now states what the code does and says plainly not to reintroduce
  the old rule.

- **A push could silently scan the whole repository instead of its own
  changes.** A downstream repo pushed a branch (0 blocking), then pushed a tag
  off the same tree thirteen minutes later and was blocked by 20 pre-existing
  findings in files its commits never touched — mid-release, with the tag
  already cut and a force push off the table. Nothing in the output
  distinguished a whole-tree scan from a delta scan, so it read as a
  regression.

  `_discover_files` falls back to the entire tracked tree whenever
  `gitutil.resolve_range()` returns `None`, and that fallback is correct: the
  alternative diffs against a bare `HEAD` and scans nothing, which is the worse
  failure. The defect is that the comment describing it said "brand-new repo,
  first push" while the actual trigger is "no upstream resolvable" — which also
  covers **a detached HEAD, a tag checkout, and any branch without an
  upstream**. Measured: a branch with an upstream resolves `@{u}..HEAD` and
  scans its delta; the same repo detached at a tag scans every tracked file.

  The fallback stays. What changes is that it announces itself, first, above
  the findings:

  ```
  note: scanned all 2 tracked file(s), not this push's changes: no upstream to
  diff against (detached HEAD, a tag checkout, or a first push). Pre-existing
  findings anywhere in the repo apply here
  ```

  Also on `GateResult.scope_widened` and in `--json`, so a consumer diffing
  finding counts between two runs can tell a regression from a scope change.
  `--all` stays silent — that widening is the operator's own request.

- **`# nosemgrep: <the rule id aramid prints>` could never match.** semgrep
  namespaces rule ids by config path, and this ruleset ships inside the
  installed package — so the id semgrep matches against contains an absolute
  path (including the username under a wheel install), while the id aramid
  prints is the canonical one, deliberately stripped so it is identical in
  every clone. That stripping is what makes ids safe to commit in
  `block_rules.toml` and a suppressions file, and it is exactly what makes the
  printed id useless in semgrep's own suppression syntax. A repo wrote 20
  markers with the printed id; every one silently did nothing.

  A semgrep finding now says how to suppress it: `.aramid-suppressions.toml`
  (portable, reviewed, binds by finding id), that `# nosemgrep: <rule>` will
  not match and why, and that a bare `# nosemgrep` works but silences every
  rule on the line. Shown only when a semgrep finding actually fired.

- **A suppression could be inherited by a line nobody adjudicated.** Reported
  from a downstream repo as "suppression ids bind to position, so a cosmetic
  edit un-suppresses". The premise was right and the mechanism was not, and the
  real one is a security defect rather than an ergonomic one.

  `compute_fingerprint` has no line number in it, and a *staged* comment
  insertion is perfectly stable — measured, as a control. What is not stable is
  the pair of sources `normalizer.normalize` was reading from: the line
  **number** came from the scanner, which read the **working tree**, while the
  line **content** came from a blob chosen by `_ref_for_builder` — the
  **index** at pre-commit. Those agree until anyone has an unstaged edit, and
  then `lines[raw.line - 1]` is a different line of code than the one that was
  flagged.

  Measured consequence, with a firing control (same suppression bound
  correctly when nothing was skewed):

  ```
  [select]      8c148186f0b3  S608 app.py:2  verdict=block   <- baseline
  [suppressed]  8c148186f0b3  S608 app.py:2  verdict=info    <- control
  [skew]        8c148186f0b3  S608 app.py:2  verdict=info    <- the DELETE line
  ```

  The index held a reviewed `"SELECT * FROM " + table`; the working tree held a
  never-reviewed `"DELETE FROM " + table`. The DELETE was reported under the
  SELECT's id and downgraded to INFO. **A decision made about one statement
  silently covered a different one** — the direction a security tool may not
  fail in. The reported symptom (adjudicated findings resurfacing) is the same
  bug pointing the other way.

  Fix: the runner already read the line, so it now carries it.
  `RawFinding.line_content` is optional and additive; `normalize` fingerprints
  it when present and falls back to today's ref lookup when absent.

  **Converted: `ruff` and `semgrep`** — both scan the working tree, and both
  produced this. **Not converted: `gitleaks`**, deliberately. Its history scan
  reports lines out of *old commits*, where the working tree is the wrong place
  to look and the existing `commit`/`ref_for` path is correct. Consumers are
  unchanged. Naming which runners moved matters: a half-restored invariant that
  reads as a whole one is the defect class this release keeps finding.

  **Id churn is limited to findings that were already skewed.** A fully-staged
  repo fingerprints identically before and after — the cross-mode stability
  test (pre-commit / pre-push / --all) still passes unchanged. Nobody needs to
  re-adjudicate a suppression that was binding correctly.

### Changed

- **One grammar down the `status` column: every head-scoped consumer note now
  reads `(last seen @ <sha>)` instead of a bare `@ <sha>`.** Requested by a
  downstream consumer, whose argument was about the column rather than any one
  note: the timeout family already said `(last seen @ ...)`, these sat directly
  beneath it, and *a reader learns the grammar from whichever note they meet
  first*. A bare `@ <sha>` teaches them to read the sha as a causal claim —
  precisely the misreading the timeout reword removed.

  The sha itself was never wrong here. A red baseline really was red at that
  head, and head-scoping is deliberate: a new commit can fix a red suite, so it
  deserves a fresh attempt. Only the wording moved.

  Six sites, five note families, three consumers — `mutation`, `js_mutation`
  and `dast`. The consumer only reported the first; the other four came from
  asking the code graph who else calls `prior_note_count`, which found `dast`'s
  pair after a string search for the two known literals had already come back
  "complete". Fixing three of five would have left the column bilingual and
  achieved nothing the request was about.

  These strings are load-bearing — the give-up counters match live ledger rows
  by prefix — so `mutation.failing_note_prefix()` and
  `js_mutation.link_note_prefix()` are now the single definition each counter
  and each emit site calls, making a half-applied reword unrepresentable.
  (`dast` already bound both prefixes to locals used at both ends.)

  **Deliberate one-time cost:** notes already in a ledger keep the old spelling
  and no longer satisfy the counters, so any item mid-streak restarts at zero
  and takes up to 3 more DEGRADED retries before standing down. Bounded,
  per-item, and pinned by a test so the next reader meets it as a decision
  rather than as a latch that looks broken.

  Also pinned: one test asserting the literal wording of all three families.
  Every other assertion here compares `res.note` to `failing_note_prefix(head)`
  — both sides from one function, which proves the producer is deterministic
  and would hold just as well if it returned `"potato"`. Verified against a
  perturbed copy of the source: the literal pin went red naming the change; the
  equality assertions passed.

### Fixed

- **`aramid status` could not report a scanner that never ran**, which is the
  case a missing security control actually looks like. Found by aramid's own
  LLM reviewer, in the diff that fixed the *opposite* bug — the 0.3.0 change
  that stopped a tier-absent tool being wrongly reported as skipped derived
  each gate's eligible set from tools that had **previously appeared** in that
  gate's runs. Misconfigure semgrep, rename it, or have it fail before it ever
  records, and it never enters the universe and is never reported at all.

  Pre-existing rather than introduced — the original built its tool set the
  same way — but it is the same *absent-renders-as-healthy* class as the rest
  of this work, left standing in the function being edited.

  Neither existing source could answer it. `toolset.selected_tool_names` unions
  across **every** gate (deliberately: ruff findings must count as selected
  when checking a pre-commit finding), and `GATE_RUNNER_KEYS` is gate-scoped
  but holds registry **keys**, which are not what runs record — the tests slot
  records `pytest`, never `tests`, so comparing keys to labels would report a
  healthy suite as skipped forever. Turning a blind spot into a false alarm is
  the worse trade.

  `RUN_STARTED` now records a gate-scoped `expected` set, computed in
  `run_gate` because that is the only place holding the gate and the config at
  once — `status` reads a historical event and can re-derive neither. New
  `toolset.expected_tool_names(root, cfg, gate)` shares the key→label expansion
  with `selected_tool_names` via `_expand_keys`, so the two cannot drift.

  Absent-vs-empty is load-bearing here too: a ledger with no `expected` key
  falls back to the old observed-universe rule, while an empty one is a
  positive claim that the gate expects nothing.

  Interim advice given to the consumer repo while this was outstanding, and
  still worth stating: **absence of a skip line was not presence of a
  scanner** — read `RUN_STARTED.tools` directly.

- **`check --json` undercounted which tools ran, and read like a complete
  count.** A consumer compared two of aramid's own surfaces for one run and got
  `['gitleaks', 'semgrep']` from `--json` against
  `['gitleaks', 'pytest', 'semgrep']` from the ledger.

  `_tool_provenance` is correct: `toolpath.PROVENANCE_TOOLS` holds only the
  three runner keys that are also executable names, and `tests` is excluded on
  purpose because there is no `tests.exe`. The **JSON name** was wrong — called
  `tools`, the provenance map reads as "the tools that ran", so anyone asking
  "did the suite run in this gate?" reasoned from an undercount.

  Fixed additively: `tools_ran` carries the same value `record_run` writes to
  `RUN_STARTED` — not a re-derivation, since the two disagreeing is the defect.
  Renaming `tools` would break anyone reading provenance, and provenance is not
  a superset of what ran, so one key cannot serve both questions.

  The consumer's framing of the class is better than the one in 0.3.0's notes
  and is adopted here: not only *what does a report print when it has nothing*,
  but **what does it print when it has only part of something.**

## [0.3.0] — 2026-08-12

Cut so a downstream consumer can pin to an immutable artifact instead of running
an editable install of this repo's working tree. Everything below came out of
interop rounds 64–69 with that consumer, which ran the gate against a real
2900-test repo for several days and reported what it saw.

**The whole release is one defect class**, found nine times: *a report that
cannot distinguish "absent" from "bad".* A timeout reported as a failing test. A
give-up recorded as success. `kill-rate n/a (0/0)` rendered like a low score. A
line number frozen while the code moved. `skipped` covering three different
states. A run that generated 18 mutants, tested none, and reported `ok`. Each
one sent a reader toward the opposite of the correct remedy.

### ⚠ Downgrading from 0.3.0 is one-way

`Ledger.events()` constructs `EventType(value)` strictly, so **an aramid that
does not know an event type raises on every read** — `status`, `check`, all of
it. 0.3.0 writes two event types 0.2.0 has never seen (`finding_moved`,
`resolver_yield`), so once a 0.3.0 gate has run, that repo's `.aramid/ledger.db`
can no longer be read by 0.2.0.

Verified, not inferred: `EventType('some_future_event')` raises `ValueError`.

Nothing is lost — the ledger is intact and 0.3.0 reads it fine — but a rollback
needs the ledger moved aside. Deliberately **not** "fixed" by making unknown
events skippable: silently ignoring an event a future version considered
important (a resolution, a suppression) is a worse failure than a loud one, in
an append-only audit trail. Flagged rather than papered over.

### Added

- `aramid ledger filter --json`, and `--gate`-free structured output generally:
  the one-line text row put id, `tool:rule`, `file:line` and a free-text message
  on one line, which silently mis-tagged a consumer's batch of 26 overrides.
- `[mutation].baseline_timeout_s` / `[js_mutation].baseline_timeout_s`.
- `finding_moved` ledger event, so a finding's reported line follows the code.
- `injection-dataflow.python-query-built-then-executed` — WARN-tier SQLi rule
  covering build-then-execute, which the existing call-site-only rule was blind
  to (measured 3/3 inline caught, 0/4 assigned).
- `aramid status`: `consumers stood down:` and `consumers doing no work:`.
- `check --json`: `escalated_by_ratchet` and `verdict_before_ratchet` per
  finding.

### Fixed

- **`check --json` reported `block` for findings the ledger recorded as `warn`,
  with no way to tell why.** Reported by a consumer that came within one step of
  concluding a deliberate WARN-tier rule decision had failed.

  Diagnosed first as staleness and **that diagnosis was wrong** — the consumer
  measured the disagreement at *first detection*, where staleness cannot reach.
  The real mechanism: `run_gate` calls `record_run` **before** the
  no-new-warnings ratchet, and the ratchet then rebinds `findings`. Both values
  are computed in the same run and both are correct for their own purpose — the
  ledger holds the intrinsic verdict, `--json` the effective one for this push.

  So `verdict: block` was covering two conditions with opposite remedies: fix
  the security issue, versus you added a new warning and it stops escalating
  once the finding is no longer new. `new_ids` was already in the payload and is
  **not** sufficient to derive this, since a brand-new finding can be BLOCK on
  its own merits. Now stated explicitly.

  aramid already knew: it is written down in
  `tests/integration/test_gates_end_to_end.py` as "an artifact of the ratchet" —
  in a place no consumer would ever read.

- Three more emitted strings carrying a literal U+2014, which a redirected
  Windows stdout writes as the invalid byte `0x97`.

- **A new vendored rule namespace was not registered, so its findings carried a
  machine-dependent id.** Introduced by the SQLi rule in `6c86ec9` and caught by
  the consumer repo that verified it (interop round 66): they queried the rule
  id we documented and got a clean, confident `[]`.

  `_canonical_rule_id` strips semgrep's config-path prefix by looking for a
  known namespace in `VENDORED_RULE_PREFIXES`. `injection-dataflow.` was never
  added, so live check_ids kept the prefix —
  `F.Projects.aramid.src.aramid.rules.injection-dataflow.…`, the absolute path
  of whoever's checkout produced them. `semgrep.py` documents this requirement
  in a comment directly above the tuple; the rule was added without it.

  Worse than the wrong report: **`compute_fingerprint` takes `rule` as an
  ingredient**, so the finding *id* was machine-dependent too, and a suppression
  or override written on one checkout would have bound nothing on another.

  The existing guard could not catch it — it iterated `VENDORED_RULE_PREFIXES`
  and checked those entries, validating the list against itself. The new test
  derives namespaces from the shipped `owasp.yml` and fails until each is
  registered, so the next new namespace cannot repeat this.

- **A mutation run that generated mutants and tested none reported `ok`.** The
  third instance of this round's defect class, and one that only appeared *after*
  the first two were fixed: with `baseline_timeout_s` raised, the baseline
  succeeds, the wall budget — whose clock starts before the baseline — is then
  already spent, and the run ends `state: ok`, `finding_count: 0`, note
  `0 confirmed survivor(s) of 0 mutant(s) tested`. Measured downstream at 18
  mutants generated, 0 tested, 690 s per drain, with neither a degraded streak
  nor a stand-down in `status`.

  **This is why raising the default budget alone would have been the wrong
  move**: it converts a loud stand-down into a silent success. The note now says
  `no mutants tested: N generated, 0 certified`, names `wall_budget_s` and the
  baseline's measured cost, and `status` gained a `consumers doing no work:`
  section — a streak, self-clearing, with the recurring cost stated.

  The drain state stays `ok` deliberately. `degraded` would stop the item being
  marked drained; the reporting repo measured a queue item stuck for **61 hours**
  from exactly that. Drain state and report answer different questions, and
  conflating them is what produced this bug and the give-up bug both.

- **A finding's recorded line froze at first detection while the code moved
  around it.** Reported from a consumer repo (interop round 64 item 6) auditing
  26 findings: the ledger named `storage.py:892` while the site had moved to
  905, so auditing by the recorded number reads the *wrong code*. They matched
  all 26 by content, by hand.

  The identity was never at fault — `compute_fingerprint` hashes the line's
  **content**, not its number, which is exactly why those findings survived the
  move and stayed matched. Only the reported number was stale, because
  `record_run` appends `finding_detected` solely for findings that are new or
  resurrecting, and `_materialize` copies the payload only from that event.

  New `FINDING_MOVED` event, emitted when a re-detected finding's line differs,
  applied by `_materialize` to `line` and nothing else. **Re-issuing
  `finding_detected` would have been the obvious fix and is wrong**:
  `_materialize` rebuilds a finding's whole record from that payload and resets
  `status` to open, so a move would silently un-override every triaged finding —
  which for the reporting repo would have quietly re-armed all 26 they had just
  audited. Guarded on an actual change, since this runs for every open finding
  on every gate run and the unguarded version trades a stale number for a ledger
  that grows a row per finding per run.

- **`mutation-score` rendered an absent measurement identically to a bad one.**
  Round 64 item 4's remainder. `kill-rate n/a (0/0) (partial)` for essentially
  every function reads as "coverage is poor" when it actually means nothing was
  measured at all — in the reporting repo, because the mutation baseline could
  never finish. Unmeasured targets now render `not measured (0 mutants tested)`,
  and when *no* target has a measurement the report says so once at the top and
  points at `aramid status`, where the degraded or stood-down consumer explains
  why. A genuine `0.00` — mutants tested, none killed — is deliberately left
  loud, and a test pins that it is not softened.

- **`status` called a tool "skipped" when it simply belongs to another gate's
  tier.** Round 64 item 8, reported as a puzzle rather than a bug: a persistent
  `ruff: skipped last 1 run(s)` whose `ruff check .` passed by hand.

  Nothing was broken. `GATE_RUNNER_KEYS` puts ruff at pre-commit only and
  semgrep/tests at pre-push only, and `_skip_streak_lines` counted absence from
  `RUN_STARTED.tools` across *all* runs — so every pre-push run read as a ruff
  skip. One word was carrying both "ran and failed" (a hole in the gate) and
  "not part of this gate" (the gate working as designed).

  The tool universe is now scoped **per gate**, derived from what has actually
  appeared in that gate's runs — so no runner table to keep in sync, and the
  tests-runner alias (`tests` the key, `python` the recorded label) needs no
  special case. The line names the gate. Confirmed on aramid's own `status`,
  which was reporting the identical false `ruff: skipped last 2 run(s)` and now
  reports nothing.

- **A mutation baseline TIMEOUT was reported as a baseline FAILURE**, so
  mutation testing was dead for three days in a consumer repo while `status`
  told the reader to go looking for a broken test. Reported from that repo
  (interop round 64) with the evidence that made it obvious in hindsight: 11
  consecutive baseline runs between 482.8 s and 486.6 s — **under 1 % spread,
  which is the shape of a budget, not of a failing suite** — against a suite
  that passes standalone in 985 s.

  `consumers/mutation.py` tested `base_res.state is not ToolState.OK or
  returncode != 0`, which swallowed `ToolState.TIMEOUT` into the
  failing-baseline branch. The two states demand opposite responses — fix a
  test, versus raise a budget — so one note for both is the whole defect.
  Fixing only the wording would have left mutation dead; fixing only the
  budget would have left the next timeout equally illegible.

  - The timeout branch is split out and names the budget it exceeded. The
    **elapsed time is deliberately not reported**: the process is killed *at*
    the budget, so "elapsed" there restates a number you already set. The real
    measurement is now recorded on runs that finish, as `extra["baseline_s"]`.
  - New `[mutation].baseline_timeout_s` (and `[js_mutation].baseline_timeout_s`),
    defaulting to the previous `mutant_timeout_s * 4`. A per-mutant timeout
    pressed into service as a whole-suite budget is a guess, and a repo whose
    suite legitimately exceeds it needs a setting it can point at. An
    auto-derived budget was considered and rejected: a suite that times out
    never yields a measurement to derive from.
  - **`consumers/js_mutation.py` carried the identical merged branch** and was
    fixed with it. Only the Python path was exercised downstream, so fixing one
    would have shipped the same bug alive on the other with nothing to find it.

- **The give-up path never latched, so a dead consumer kept running forever.**
  Same report. `consumers/base.prior_note_count` filters on `item_id`, and the
  mutation give-up prefix embedded `item.head[:12]`, giving the counter **two
  independent reset paths**: an advancing head changed the prefix, and a
  give-up returning `ok` let the drain drain the item so the next drain arrived
  with a fresh id and a count of zero. Downstream that produced exactly one
  give-up event, after which the same ~8-minute run resumed every 4 hours.

  A timeout give-up is now **repo-scoped** via the new
  `base.note_count_any_item`, because "this suite does not fit this budget" is
  a property of the repo and no commit changes it. The failing-baseline give-up
  stays head-scoped, because new code genuinely can fix a red suite.

  Repo-scoped means permanent, so the note is **keyed on (suite command,
  budget)** — the two things an operator can change. Raising the budget or
  narrowing the command stops the prefix matching and mutation retries. Without
  that release valve this would be a one-way door.

  The give-up deliberately still returns **`ok`, not `degraded`**: the drain
  refuses to mark an item drained while any consumer is degraded, so degrading
  here would pin the queue item and re-run every other consumer on it forever,
  trading a wasteful loop for a total stall.

- **A consumer that gave up reported as healthy.** Because a give-up returns
  `ok`, it ends the degraded streak `status` reports — so the moment a consumer
  permanently stopped, it started looking exactly like a working one. Making
  the latch above actually hold turns that from a rare accident into the steady
  state, so `aramid status` gained a `consumers stood down:` section, shipped in
  the same change. It states the cost (`stood down after N run(s), Xs spent`)
  and carries the note, which names the setting that clears it. Self-clearing,
  like the degraded streak beside it.

- **`aramid ledger list`/`filter` emitted invalid UTF-8 on redirect.**
  `_render_row` used a literal `—` (U+2014); Windows selects the ANSI code page
  for a redirected stdout, which writes it as the bare byte `0x97` — not valid
  UTF-8 in any position. A consumer repo's audit script got mojibake off a
  redirected `ledger filter`. Fixed at both levels: the separator is now ASCII
  `--`, matching every other rendered line in the codebase, and `cli.main`
  forces UTF-8 on non-tty streams so tool-authored text (semgrep messages,
  paths, snippets) cannot reintroduce the class.

- **`aramid ledger filter --json`**, which `mutation-score` already had. The
  one-line text row puts id, `tool:rule`, `file:line` and a free-text message on
  a single line, so a consumer splitting on whitespace swallows the message into
  the file field — that silently mis-tagged a downstream repo's first batch of
  26 overrides. An empty result prints `[]`, not prose, because a caller forced
  to special-case "no matching findings" is a caller that starts guessing.

### Security

- **aramid's own vendored SQL-injection rule missed the most common shape.**
  Reported as an upstream issue; it is not — the rule ships in
  `src/aramid/rules/owasp.yml`. All six of its patterns require the string
  operation to be visible **at the call site**, so it sees `execute(f"...")`
  and is blind to `q = f"..."` followed by `execute(q)`. Measured against a
  7-form fixture: **3/3 inline caught, 0/4 assign-then-execute caught.**

  New rule `injection-dataflow.python-query-built-then-executed` closes the
  assign-then-execute class; coverage on that fixture goes 3/7 → 6/7, with zero
  hits across five safe forms (parameterized queries, and an f-string that
  never reaches `execute`).

  It is **WARN tier, and its id is a tier decision**: `block_rules.toml`'s
  `[semgrep].block` list is fnmatch and contains the substring glob `*sqli*`,
  so the obvious name would have made a deliberately-broader rule blocking
  everywhere `semgrep_block_armed` is on. The repo that reported this had
  audited all 26 hits of the narrow rule and found 26 false positives, so a
  wider net at blocking tier would stop pushes on correct code — and a blocking
  rule people cannot satisfy is one they turn off, taking the true positives
  with it. `tests/unit/test_policy.py` pins the WARN classification **with
  blocking armed**, so a well-meaning rename cannot promote it silently.

  Remaining gap, stated rather than implied: a query assembled via
  `"".join(parts)` or through more than one intermediate variable is still
  missed. Closing it needs taint mode, which also re-reports every inline case
  and cannot tell a constant table name from a request parameter.

- **`check --all` did not scan for secrets, and marked secrets already found
  as fixed.** The most serious defect found so far, in the BLOCK tier, and
  found only by running the published wheel against a throwaway repo.

  `pipeline._discover_files` returns `rng = None` for `mode == "all"`, and
  `rng` overloaded `None` to mean **both** "staged" and "not range-based" —
  so gitleaks fell through to `git --staged`, met an empty index, scanned
  **nothing**, and reported `ToolState.OK`.

  Reporting `OK` is what made it dangerous rather than merely useless. `OK`
  puts gitleaks in `scope_tools`, and `record_run` then resolves any open
  gitleaks finding whose file is in scope — which under `--all` is the whole
  tracked tree. Measured end to end on 0.2.0: two committed secrets that
  gitleaks finds when run directly, `check --all` reporting "no findings",
  and both prior BLOCK findings written `finding_resolved` while the secrets
  sat untouched in the files. **Committing a leak is what marked it fixed**,
  permanently, into an append-only audit trail. Language-independent — the
  `.py` file was missed the same way. `--all` is the CI-parity mode
  `[hooks].pre_push_match_ci` runs on every push.

  Three changes, each forced by measuring the previous one:

  - `RunContext.full_tree` (set for `mode == "all"`) routes gitleaks to
    `gitleaks dir`, its working-tree scan. Range mode still wins, because
    only a history scan can attribute a leak to the commit that introduced
    it.
  - **Scan wide, report narrow.** `gitleaks dir` takes a single path and
    walks everything under it, *including files git ignores*: 24 hits here,
    of which 14 were in `.superpowers/` local review artifacts and
    `__pycache__/`. `--all` means all **tracked** files, and a finding in a
    path that can never be committed is one nobody can ever fix or retire.
    Filtered in `parse` rather than by narrowing the scan because passing a
    file list to `gitleaks dir` is silently ignored and it rescans the whole
    tree — confirmed rather than assumed.
  - **The budget follows the work, not only the gate tier.** A full-tree scan
    takes 9.4 s here and the pre-commit budget is **5 s**, because a commit
    hook has to feel instant — so `aramid check --all`, whose gate *defaults*
    to pre-commit, degraded the secret scanner on every run. `_BUDGET_KEY`
    already carried the intent (`Gate.ALL` → `pre_push`) but `Gate.ALL` is
    unreachable from the CLI. Now keyed on mode, so the ordinary staged
    pre-commit path keeps its tight budget.

  Verified on this repo: `degraded: []`, 10 findings reported (not 24), and
  on the throwaway repo the wrongly-resolved finding comes back as "STILL
  BLOCKING — seen before, and still failing this gate".

  **This shipped once, reverted, and came back — the revert is the
  interesting part.** The first attempt was verified only on the machine that
  wrote it, where the ledger holds weeks of triage and already carried every
  fixture hit as `not_a_secret`. CI clones fresh: `.aramid/` is gitignored, so
  there is no ledger, no baseline, and all of them are new BLOCK findings
  under `--strict`. Seven legs red. That is the same mistake this fix exists
  to expose, made one level up — the artifact was tested as a stranger to
  *find* the bug, then the fix was tested as its author.

  Two things the redo needed, neither of them guessable from the code:

  - **Two suppression entries, not ten.** Seven of the nine ids CI reported
    already matched `.aramid-suppressions.toml` unchanged. Only two moved,
    and only because gitleaks classifies that fixture differently by version:
    `aws-access-token` on 8.21.2 (which `doctor --fix` pins) and
    `generic-api-key` on 8.28.0 (which CI pins). The rule name is an
    ingredient of the fingerprint, so one fixture legitimately has two ids.
    `toolpath` resolves PATH-first and users run whichever gitleaks they
    have, so both are covered rather than forcing the versions to agree.
  - **Verification against the version CI actually runs.** gitleaks 8.28.0
    was downloaded and pointed at through a faked home directory — the first
    attempt at that used `PATH`, which silently did nothing, because
    `~/.aramid/tools/` wins over `PATH` for this tool. Confirmed by printing
    the resolved binary path rather than trusting the override. Both versions
    now measure `0` BLOCK findings and `0` stale suppressions.

  A third thing found on the way: the suppressions file **blocked on itself**
  the moment a fixture's literal key was quoted in an explanatory comment.
  Caught by the very scan being added.

### Fixed

- **A broken fuzz driver no longer reports itself healthy, and no longer eats
  the queue item.** Both driver-failure paths in `consumers/fuzz.py` returned
  `state="ok"` — one for a non-zero exit, one for output it could not parse.
  Measured on this repo's own ledger: **8 of 49 fuzz runs (16%) recorded `ok`
  having produced nothing parseable**, while every run reported zero findings
  and nothing anywhere distinguished that from clean code.

  The cost was not cosmetic. The drain marks a queue item drained *only* when
  every consumer finished cleanly, so `ok` from a broken driver consumed the
  item, dropped it, and never retried — the fuzzing opportunity was gone.
  `degraded` is the state the drain already understands (`ok = False`, item
  stays queued) and the state `dast` and `mutation` already use for exactly
  this. Fuzz was the sole outlier: a sweep of all six consumers found every
  other `state="ok"` to be a genuine skip (`no pack file`, `no js files in
  range`, `no dast target configured`) rather than a swallowed failure.

  Degrading alone would have traded a silent failure for a jammed queue, so
  the give-up comes with it: three broken attempts **at the same head** and
  the run reports `ok` with a permanent-skip note. Head-scoped, not
  item-scoped, because queue coalescing advances `item.head` under a stable
  `item.id` — counting per item would let new commits inherit an old head's
  verdict and never be fuzzed at all. This mirrors `mutation._BASELINE_GIVE_UP`
  and `dast`'s crash prefix down to the shape.

  A driver **timeout** is deliberately left `ok` and now pinned by a test: the
  wall budget doing its job is not a fault, and degrading it would put every
  budget-limited repo into a permanent retry loop.

- **`aramid status` shows consumers stuck in `degraded`.** The state was
  load-bearing and invisible — `last drain:` prints one consumer's name and
  finding count, and nothing printed state at all, so this repo's 38 degraded
  mutation runs appeared in no report. Reported as a streak of consecutive
  most-recent failures, mirroring the per-tool skip streaks directly above it:
  a lifetime count of a fault that has since been fixed is a line that never
  goes away, and a line that never goes away is one nobody reads. Carries the
  run's note, so the reader learns what broke without leaving `status`.

  Related, and checked rather than assumed: fuzz's zero findings across 3450
  cases is **honest**. Its 672 "contract exceptions" are the deliberate
  deep-crash oracle at work — only `IndexError`, `KeyError`,
  `ZeroDivisionError`, `AttributeError`, `UnboundLocalError`, `RecursionError`,
  `UnicodeError` and `OverflowError` count as crashes, and a `TypeError` or
  `ValueError` raised at fuzzed garbage is a function behaving correctly.

### Added

- **`aramid resolvers` — the gate now audits its own auto-resolvers.** Four
  times in this repo a resolver has been alive by every test and dead in
  production, and each was found by hand, once, by someone who happened to
  count. The largest: `gap_addressed` at **zero lifetime fires with eleven
  open mutation findings**, because `[hooks].pre_push_match_ci` runs the shim
  with `--all`, `--all` means mode `"all"`, and every range-scoped resolver
  sat behind `if mode == "range"`. Auto-resolution was entirely off for weeks
  and nothing reported it.

  Nothing *could*. **A resolution writes itself into the ledger; a
  non-resolution writes nothing**, so a resolver that examined a hundred
  candidates and declined them all leaves the same trace as one that was
  never called — none. `ledger.note_yield` records the missing half:
  `considered` alongside `resolved`, at the moment of looking, because
  opportunity cannot be reconstructed from the event log afterwards. All
  seven resolvers emit it.

  **The grading is the product, not the counting.** Two rows in this repo's
  real ledger both read zero — `mutant_killed` because no js-mutation
  findings exist here, `gap_addressed` because eleven candidates walked past
  it. Rendered identically they are noise, the report gets muted, and the
  detector for silent no-ops becomes one. So each row is graded against what
  was *available* to it: `live` / `no data` / `no opportunity` /
  `no clears yet` / `not instrumented` are healthy states, and only
  `NEVER RAN` and `BLIND` are defects. `aramid status` prints a pointer when
  any row is a defect, because a report that has to be remembered repeats the
  original failure one level up.

  **Only mechanism faults are defects, and that boundary was moved by
  measurement.** A first draft also flagged "saw candidates, cleared none".
  The first instrumented gate run in this repo returned two such rows, neither
  a fault: `evidence_gone/llm-review` (2 considered, 0 resolved — two ordinary
  WARN advisories nobody has fixed) and `file_departed/mutation` (2, 0). The
  second is the decisive one, because it is **near-permanent**: that resolver
  clears a finding only when its file has left the repository, so in a healthy
  repo it walks the open set every run and correctly resolves nothing, for
  ever. Flagging it brands a resolver broken for doing a rare job right.
  "Nothing cleared" is overwhelmingly "nothing was fixed", and a grade cannot
  tell those apart. That grade is now informational; `NEVER RAN` and `BLIND`
  survive because both say the resolver *could not* have worked.

  A correction worth recording, since it was shipped for one commit: the
  paragraph above previously argued the same conclusion from the two
  suppressed mutation findings, on the theory that a suppression binds by id
  without flipping ledger status and so its target can never resolve. **The
  first real run refuted that** — both resolved through `gap_addressed`,
  because the push touched their source file. The claim came from a replay
  that had *hard-coded* `resolved=0` rather than deriving what the resolver
  would do: asserting the input instead of computing it, which is the mistake
  the replay technique exists to prevent.

  Two distinctions a first draft would have merged. **`BLIND` is not
  redundant with counting clears**: a filter that matches nothing never
  produces a candidate to decline, so `resolved == 0` is never reached — a
  resolver keyed on tool `"llm"` against findings labelled `"llm-review"`
  would run forever and look healthy. That exact mistake is one commit away
  in this repo's history. And **`NEVER RAN` joins lifetime volume while
  `BLIND` joins the open count**: lifetime for BLIND would flag every
  producer whose findings were legitimately fixed, and the open count for
  NEVER RAN would miss a resolver dead for months whose backlog someone has
  since cleared.

  **Verified against the bug it exists to catch, end to end.** Two arms of a
  synthetic repo with a real upstream, a real delta and a seeded mutation
  finding, each running an actual `aramid check --gate pre-push --all`: at
  HEAD `gap_addressed` grades `live` (1 considered, 1 resolved, unflagged);
  with `if mode == "range"` restored in `pipeline.py` it grades `NEVER RAN`
  and flags. A detector never shown going red on its target is not a check.

  One thing the first live run got wrong and now handles: on a ledger older
  than the instrumentation, **eight rows graded `NEVER RAN` — including
  `evidence_gone`, which that same ledger records firing twelve times.** The
  grades were right about the events and wrong about the world. Zero yield
  events of *any* kind now grades `not instrumented` instead, which is safe
  only because the instrumentation is all-or-nothing: one gate run emits
  several, from resolvers that do not know about each other. The amnesty ends
  at the first gate run, so it forgives an un-instrumented *ledger*, never an
  un-instrumented *resolver*.

  Not on the blocking path, deliberately. A dead resolver is a fault in the
  gate's own machinery rather than a verdict on the code being pushed, and a
  diagnostic that can fail a push gets deleted rather than fixed.

- **`js-mutation`, `fuzz` and `dast` can now prove a repair.** All three had no
  resolver of *any* kind — nothing matched their tool names, `record_run`
  cannot reach them (it keys on runner labels), and `drain._consume_item`
  passes empty scopes deliberately. Their findings never resolved for any
  reason, so fixing the defect changed nothing. Each proves it differently, and
  the differences are the design:

  - **`js-mutation` — positive proof.** Single-stage is an advantage here:
    `<pm> test` *is* the full suite, so a non-zero exit is already a full-suite
    verdict and needs no second stage. The killed mutant's fingerprint is the
    finding's id, so no scope is involved. The residual risk is the
    *environment* — if the node_modules junction or node dies mid-run, every
    remaining mutant exits non-zero and reads as killed, mass false repair from
    one broken link. A confirming clean-tree baseline settles it, and is only
    paid for when a kill actually matches something open.
  - **`fuzz` — deterministic replay.** `fuzzgen.case_seed(file, func, i)`
    replays exactly the corpus that found the crash, so for a function that was
    really *called*, "no crash" is a re-examination rather than a coverage gap.
    The driver now reports `fuzzed` — what it actually called — because a
    function whose type hints were removed is skipped in silence and produces
    the same evidence as a clean run: nothing. Scoping by requested targets
    would have resolved findings in code that stopped being *checkable*.
  - **`dast` — complete re-scan.** Every check family runs against one
    response, so absence means clean — but only for endpoints that **answered**.
    `_check_exposed` silently `continue`s past a path it cannot reach, so
    `probe_scoped` now reports what it actually reached. A 404 counts (that is
    an answer); an unreachable route does not. Without this a target that
    merely went **down** would clear its own security findings, which is the one
    direction this tool may not fail in.

  Scope is matched on the function named in the crash *message*, not on the line
  number: lines move when a file is edited, which is exactly the situation a
  repair arises in, and a shifted line can land inside a different function's
  span.

- **`[mutation].test_command`**, falling back to `[tests].command`. The two
  answer different questions and had to stop sharing one knob — see below.

### Added

- **Three CI-only checks moved into the suite**, so they run on every push
  instead of costing a matrix round-trip. All three are
  environment-independent, which is exactly why they had no business being
  CI-only — unlike the seven-leg matrix, nothing about them needs another
  machine to discover.

  - **ruff over every tracked file.** `ruff` is PRE_COMMIT-tier only
    (`GATE_RUNNER_KEYS[PRE_PUSH]` has no ruff) and the local pre-commit hook
    sees the *staged* scope, so a finding in an untouched file surfaced only in
    CI. Teeth-checked by planting an `S110`: **untracked it passed vacuously,
    tracked it went red** — a live reminder that repo-wide guards only see what
    git tracks.
  - **Semgrep is in the pre-push tier and selected.** CI asserts post-hoc that
    the run actually completed semgrep; a test cannot inspect its own enclosing
    run, so this asserts the property that makes that assertion meaningful.
    Honest about strength: measured, `selected_tool_names` returns semgrep even
    for a JS-only repo, so the *tier membership* half is the discriminating one.
  - **Wheel build + packaged-data.** Expected files are derived from
    `pyproject`'s own globs rather than CI's three literals, so a new data file
    joins the expectation automatically. `build` is now in the `[dev]` extra so
    the test can never degrade into a skip.

  **A measured finding about the CI step this replaces:** it is weaker than it
  reads. Three perturbations — dropping `rules/*.yml` from package-data,
  reducing the globs to `data/*.toml`, and setting `include-package-data =
  false` alongside — each *verified to have actually landed* before building,
  and `owasp.yml` shipped every time. Under this backend every file under
  `src/aramid/` is packaged regardless of configuration, so that step cannot
  fail via the config it appears to guard. The test is kept for the regressions
  that would really bite (a data file moved or renamed out of the package
  directory, a build-backend change), with its limits written down.

  Not attempted, and not claimed: the matrix. Interpreter and platform
  differences cannot be reproduced on one machine, so CI stays the authority
  and a green local run is a filter rather than a proof.

### Changed

- **The pre-push gate now runs CI's whole test tree**, not `tests/unit`.
  `[tests].command` is the same command CI's test step runs, so what passes
  locally passes there; the ~370 integration and e2e tests it used to skip are
  the ones most likely to break on another machine. `[tests].timeout_s` and
  `[timeouts].pre_push` are raised to match — a per-runner cap above the
  whole-gate cap is a cap that never fires. Full parity is still not possible
  and is not claimed: CI runs seven legs (3 OS × 4 pythons) and a local push
  runs one, so platform-specific failures can still only surface there.

  **Mutation keeps its own bounded baseline** (`[mutation].test_command` =
  `tests/unit`). Its baseline runs inside `mutant_timeout_s * 4`; aiming that at
  a ~19-minute tree reproduces the original defect exactly — 44 drains, zero
  findings, every one reporting "baseline failing" when the truth was that it
  never finished. `test_this_repos_mutation_baseline_is_not_the_whole_tree`
  fails if the two ever converge again.

### Fixed

- **Turning on CI parity silently turned OFF every range-scoped auto-resolver.**
  `[hooks].pre_push_match_ci = true` runs the pre-push shim as
  `check --gate pre-push --all --strict`; `--all` resolves to `mode == "all"`;
  and mutation, tdd and red-proof resolution all sat behind
  `if mode == "range"`. So the flag was an off-switch for auto-resolution, with
  no output anywhere saying so, for as long as it was set.

  **This is the root cause of the two zero-yield resolvers reported below, and
  it supersedes them.** The mapped-test rule really was too narrow — that was
  measured by replay and is fixed — but fixing it changed nothing observable,
  because the call site was unreachable. Two locks on one door; the mapping was
  the second.

  How it was caught: `gap_addressed` and `test_added` had fired **zero** times
  across 182 `FINDING_RESOLVED` events, while `evidence_gone` (12),
  `red_proven` (3) and `suite_completed_clean` (2) — the resolvers that derive
  no range — had all fired. Then a prediction failed: a push whose delta
  contained `tests/unit/test_mutation_gate.py` should have cleared the three
  findings on `mutation_gate.py` and did not, while replaying the same resolver
  over a ledger copy cleared all three. Replay disagreeing with reality is what
  pointed at the call site rather than the function.

  **The guard is moved, not removed.** It existed for a real hazard: under
  `all`/`staged`, `scope_files` is the whole tracked tree, and resolving on it
  durably clears every open finding — `FINDING_RESOLVED` is appended and cannot
  be un-appended. `pipeline._resolution_scope` now computes the push's genuine
  delta from git independently of the scan mode, so `--all` still widens what
  is scanned and no longer widens what is resolved. No upstream yields the
  **empty set** rather than a fallback, which is load-bearing:
  `gitutil.changed_files` maps a falsy range to `HEAD`, so the check has to
  happen at this layer.

  Three tests, and the middle one is the only one that discriminates: mapped
  test *in* the delta resolves; mapped test tracked but *outside* the delta
  does not (an implementation that passes `scope_files` through passes the
  first test and fails this one); no upstream resolves nothing.

  The flag's own docstring documented the ratchet consequence and not this one.
  **That asymmetry is the lesson worth keeping — when one flag feeds two
  subsystems, an undocumented consequence is indistinguishable from an
  unintended one.** It now names both.

- **A mutation survivor now names the suite it survived.** `[mutation]
  .test_command` is `pytest -q tests/unit`, deliberately bounded — the whole
  tree (~1141 s) does not fit the `mutant_timeout_s * 4` baseline budget, and
  inheriting it recreated the "44 drains, zero findings" defect. The
  consequence was never written down: **any code whose only coverage is an
  integration or e2e test reports survivors forever**, and the message
  "mutant survived" reads as *you have a test gap* when it can equally mean
  *the engine never ran your test*.

  Proven, not inferred: two mutants in `pipeline._resolution_scope` were
  reported as survivors, and applying each by line number makes
  `tests/integration/test_resolution_scope.py` fail — including the
  no-upstream case that exists for exactly that inversion. The findings were
  true for the run and false as a claim about coverage.

  Messages now read `mutant survived: <op> (unkilled by: pytest -q tests/unit)`.
  The interpreter path is dropped: it is absolute, differs per machine, and
  inside a mutation worktree is a temp dir, so leaving it in would make one
  finding read as several. Asserted on the whole rendered string rather than a
  substring — a substring check confirms only what the author already believed
  about their own format.

  The two findings are suppressed in `.aramid-suppressions.toml` with the proof
  in the reason. **They are that file's first non-BLOCK entries and the first
  to reach a ledger-synthesized producer at all** — until yesterday it could
  not bind a mutation finding whatever it said. Suppressed rather than left
  open because a finding proven false is precisely the noise that teaches an
  operator to stop reading the tool; the correct way to retire them is to widen
  the mutation suite, and if `_resolution_scope` changes, both ids change and
  aramid reports the entries stale.

- **`prior_note_count` had no direct test, and `probe_tool`'s PATH prepend had
  none at all.** Found by re-probing the two modules whose findings were still
  open, rather than by waiting for a drain — mutation only mutates files inside
  a queue item's diff range, so a function stops being re-probed the moment
  pushes stop touching it. **Absence of a finding is not evidence of coverage.**

  `prior_note_count` is the give-up counter four consumers read (`dast`,
  `js_mutation`, `mutation`, and `llm_review._malformed_attempts`) to decide
  whether they have already failed enough times on a queue item to stop trying.
  All nine mutants against it survived its own mapped test file: each conjunct
  of the four-part filter, both comparisons, the `startswith`, the counter's
  init and increment, and the event-type guard inverted. Count too high and a
  consumer abandons healthy work; too low and it retries a poisoned item
  forever.

  **Stated precisely, because the first version of this claim was too strong:**
  its coverage was *incidental*, not absent. The wider suite does kill the
  inverted guard — four caller integration tests fail. That is a weaker
  guarantee than it sounds: the contract is asserted nowhere, so editing a
  consumer can silently narrow or widen it. Three direct tests now pin it, and
  kill all nine.

  `doctor.py` gave up two more: `.strip()` dropped (a tool whose `--version`
  opens with a blank line reports *no* version, since `splitlines()[0]` is then
  `""`), and PATH prepend → append.

  **The PATH one nearly hid twice.** That env line is written **twice** in
  `doctor.py` — `probe_tool` at 147 and `_version_of` at 173 — and a by-text
  probe using `replace(old, new, 1)` rewrites the *first*, so a mutant reported
  against `_version_of` was really applied to `probe_tool`. The test looked
  wrong when it was the probe that was. **Mutate by line number when a codebase
  spells the same contract more than once.** Isolating the two lines showed the
  `_version_of` mutant dying and the `probe_tool` one surviving all 31 tests in
  both doctor files — a genuine second gap, on the prepend whose stated purpose
  is that semgrep's launcher shells out to a sibling *by bare name*. Same
  family as the earlier scoping miss, where a call-graph query could not see a
  duplicated implementation.

- **The `skipped` counter in `auto_resolve_mutation` is pinned on its rendered
  output.** `skipped = 0 -> 1` and `skipped += 1 -> 2` both survived every test
  and were deferred once as "diagnostics only". That was the wrong reading:
  `diagnostics.note_skipped` is silent at zero and prints to stderr otherwise,
  so the first mutant makes **every clean run** tell the operator their ledger
  holds a malformed record when it does not. A security tool inventing a
  complaint about the user's own data is the noise that trains people to stop
  reading its output.

  Asserted on the stderr text, not the counter — the counter is not the
  contract, the message is the only part anyone sees. Needed a record that
  genuinely raises inside the `try` (`file` non-str and truthy, so
  `normalize_path` raises); a `None` file is caught by `if not path: continue`
  first and counts no skip, which is why the pre-existing "skips malformed rec"
  test could never have pinned this.

- **`auto_resolve_mutation`'s tool/status filter could be inverted without
  failing a single test.** `or -> and` on
  `if rec.get("tool") != TOOL or rec.get("status") != "open"` survived all 18
  tests over that function. Under the mutant the skip fires only when the tool
  is wrong *and* the status is not open — so **any open finding of any tool**
  is processed, and is resolved when the push touches its file. A mutation
  resolver would clear gitleaks and semgrep findings on sight, and the
  re-drain backstop this resolver leans on does not cover that: it re-reports
  mutants, not secrets.

  Reported by aramid's own drain against code committed minutes earlier, and
  confirmed by hand before being believed — the mutant was applied and all 36
  tests still passed. Two tests now reject it: another tool's open finding on a
  touched file, and an overridden mutation finding on a touched file.

  **Third instance in one day of a single shape** — after
  `consumers/base.py::open_findings_for`'s two filters: *a compound filter is
  only tested by data it is supposed to reject.* Every test seeded exactly one
  record of the right tool in the right status, so the rejecting branch was
  never executed. Worth treating as a review checklist item rather than three
  coincidences.

- **`auto_resolve_tdd` carried a fourth, inline copy of the mapped-test rule,
  and the fix below missed it.** `tdd.py` spelled
  `{f"test_{module}", f"{module}_test"}` in place rather than calling the
  shared helper, so widening `_module_tests` repaired
  `auto_resolve_mutation` and `mutation_score_gate_findings` and left this one
  exactly as broken. The scoping error is worth naming: the change was scoped
  by a call-graph query (*callers of `_module_tests`*, `decision_grade`), and a
  **duplicated implementation is invisible to that question** — it calls
  nothing. Scope by behaviour, not by call edges, when the thing being changed
  is a convention.

  Found by yield, not by reading: `test_added` had fired **zero** times across
  182 `FINDING_RESOLVED` events in aramid's own ledger, while `evidence_gone`
  (12), `red_proven` (3) and `suite_completed_clean` (2) had all fired. The
  pre-existing fire test could not have told anyone — it resolves `a.py` from
  `tests/test_a.py`, an input built to satisfy the rule, and so proves the
  mechanism works in principle while it never once worked in practice.

  **The generalisable signal, measured before being believed: opportunities
  without resolutions.** Per resolver, compare findings ever detected for its
  tool against times its reason fired. Run over this ledger it marks
  `gap_addressed` (9 detected / 0 fired) and `test_added` (1 / 0) as suspect,
  leaves the three working resolvers quiet, and correctly separates *never had
  an opportunity* (`fuzz`, `dast`: 0 / 0) from *had nine and never took one*.
  Both flags are real defects; one of them is this entry. Not yet a shipped
  diagnostic — recorded here because it is the cheapest known detector for the
  silent-no-op class that has produced four defects in a single day.

- **A mutation finding could not be resolved by the test that kills it, unless
  that test was named `test_<module>.py`.** `_module_tests` returned exactly
  `{test_<stem>, <stem>_test}`, so a module inside a subpackage was
  unreachable: nothing mapped `test_consumers_base.py` back to
  `consumers/base.py`, or `test_doctor_version_parsing.py` back to
  `commands/doctor.py`.

  Not theoretical — measured 2026-08-10 against aramid's own ledger. **Four of
  its five open findings were mutants the repo's own tests provably kill**;
  applying each mutant by hand turns the mapped test file red. They had been
  open for hours with the fix already committed, because a resolver that cannot
  see the fix leaves a finding immortal until someone happens to touch the
  source file again. That is the state that teaches an operator to ignore a
  security tool, and it was self-inflicted.

  `_maps_to_module(test_stem, module_path)` replaces it with three anchored
  forms: the original pair, `test_<parent>_<module>` for a subpackage, and
  prefix-anchored `test_<module>_<aspect>`.

  **The anchoring is the design, not a detail.** The obvious wider rule — "the
  module name appears as a token of the test name" — resolves
  `consumers/base.py` from `test_runners_base.py`, because `base` is a stem
  three source files share here (`consumers/`, `providers/`, `runners/`; a
  stem-frequency count over all 79 modules found `base` ×3, `mutation` ×2,
  `mutation_score` ×2). Qualifying on the module's own parent directory keeps
  them apart. Two of the four new tests are that boundary, and they are the
  ones that fail under the over-wide rule rather than under the old one.

  Applied to **both** call sites. `mutation_score_gate_findings` uses the same
  mapping as an ephemeral escape valve for a transition regression, and it was
  broken in exactly the same way — a developer who changed
  `test_consumers_base.py` and hit an armed BLOCK regression on
  `consumers/base.py` had no valve at all. Leaving one site strict would have
  kept a known-broken valve and split "the module-mapped test" into two
  different notions. `_stage1_argv` is deliberately untouched: it reaches these
  files already via its `-k <module>` fallback, and changing which tests run
  per mutant would change kill detection itself.

  Verified by replaying the real `auto_resolve_mutation` against a **copy** of
  the live ledger with the two test paths as `changed_files`: 4 of 4 map, where
  0 of 4 did before. The findings are not cleared by hand — the next push that
  touches those tests clears them legitimately, and until then the count
  honestly stays at 5.

- **`.aramid-suppressions.toml` now reaches the ledger-synthesized findings —
  and reports itself stale when it doesn't.** Carried as a known defect earlier
  the same day; the deferral reason was that fixing it changes a security-gate
  semantic, so it got its own increment. Measured 2026-08-10 against a real
  `mutation` finding, three parts:

  1. `policy.apply_overrides` *would* downgrade it to INFO — the entry is
     correctly formed and the mechanism works when handed the finding.
  2. It is never handed the finding. `apply_overrides` runs at
     `pipeline.py:755`; `mutation_gate.mutation_gate_findings`,
     `mutation_score_gate.…` and `review.llm_gate_findings` are appended at
     ~`:925`, *after*. Nothing re-applies overrides to them.
  3. Staleness cannot catch it either: a record is reported stale only on a
     **near miss** (same tool+rule+path present in that same finding list).
     No `mutation` finding is in the list at `:755`, so there is no near miss
     and no warning. The file's own docstring promises the opposite — "this
     entry stops matching, and aramid reports it as a stale suppression rather
     than silently covering nothing" — which holds for gitleaks fixtures and
     not for this class.

  The consequence inverts design doc section 6. For these three producers the
  *machine-local* `aramid override` is the only channel that works (it flips
  the ledger status, and the synthesizers require `status == "open"`), while
  the tracked, reviewed, tier-agnostic file — the one section 6 calls strictly
  more capable — binds nothing. Same silent-no-op class as the pre-2026-08-09
  BLOCK-only bug, one layer further out.

  **The tool strings are `llm-review`, `mutation`, `mutation-score`.** The
  version of this entry written before the fix said "llm", which is not a tool
  aramid emits — anyone acting on it would have written a second silent no-op.
  Binding is by **id**, so a wrong `tool` here does not break the suppression;
  it breaks the *stale report*, which is the only thing that would have said
  so. Same NAME≠TOOL trap as `consumers.base.Repaired` (`js_mutation` emits
  `tool="js-mutation"`).

  **The repair:** the three synthesized producers get their own
  `apply_overrides` pass, and `stale` is then recomputed over **both** lists
  (`policy.stale_records`, split out for it) so `matched_ids` is the union.
  That second pass is what finally makes part 3 above reportable: a suppression
  whose id has rotted now near-misses the synthesized finding and is announced,
  where before it stayed silent forever. Report-only today (`reporter.py` is
  its sole consumer; no exit code reads it).

  **The two channels are judged against different pools, and the first cut of
  this got it wrong.** `701b6bd` pooled everything, and the very next push
  reported aramid's own *working* override on
  `doctor.py:176 mutation/int-bound` as stale — because a different surviving
  mutant at line 180 shares its tool, rule and path. It would have fired on
  every push forever, and the remedy it printed ("re-affirm it") would have
  minted a second override for a dead id.

  The mechanism is the asymmetry: a **suppression** binds by ID while the
  finding is still in the list, so its target is present and absence really
  does mean the record is dead. An **override** binds by flipping the ledger
  *status*, and both synthesizers skip a record whose status is not `"open"` —
  so an override's target is absent from the synthesized list *exactly when it
  is working*. Absence is unambiguous for one channel and meaningless for the
  other. Suppressions are now judged against both pools; overrides against the
  runner findings alone, as they always were.

  Accepted limit: a genuinely dead override on one of these three producers
  stays unreported. Pre-existing behaviour, not a regression — nothing at this
  layer can tell it from a working one, and a guess is worse than the silence.

  **Correcting a second overclaim made while writing this**: the pooled
  composition was first justified as preventing a *false* stale report for
  suppressions, on the reasoning that a record binding a synthesized finding
  near-misses in the first list. It does not. The reason is structural — a
  near miss requires TOOL equality, and no runner emits `mutation`,
  `mutation-score` or `llm-review`, so no record can near-miss in one list and
  match in the other. Pooling is kept for being correct by construction rather
  than by that coincidence.

  Precision about what was actually measured, since the first version of this
  paragraph said "leaves every test green" and that was never run: swapping the
  pool for a plain concatenation was measured against the three tests then in
  `test_suppress_synthesized_findings.py`, before the channel-scoping change
  above, and left all three green. It has not been re-run against the full
  suite or against the scoped design. The claim above rests on the structural
  argument, not on that measurement.

  **What this newly permits, stated rather than slipped in:** a tracked
  suppression can now downgrade an armed, confirmed-critical **LLM BLOCK**.
  Deliberate — section 6 gives the committed file *any* tier, which it already
  exercised over gitleaks and semgrep BLOCKs. What is **not** widened is the
  other channel: `apply_overrides` keeps its `elif f.verdict is Verdict.WARN`
  branch, so a machine-local `.aramid/` override still cannot hide a BLOCK
  (`test_override_does_not_downgrade_block_finding` remains the guard). The
  ledger-override channel never reached these three anyway — both synthesizers
  skip a record whose `status` is not `"open"`, and `commands/override.py`
  refuses a confirmed-critical LLM finding at the CLI, armed or not.

  Covered by `tests/integration/test_suppress_synthesized_findings.py` (five
  tests, all red first — the three binding ones assert the armed BLOCK *before*
  suppressing it, so none can pass against a gate that never blocked; the
  fourth pins the stale report, and fails pre-fix with an empty
  `stale_overrides`, which is the silence itself; the fifth is the working
  override above, and came from dogfooding rather than from reasoning about the
  design). `mutation-score`
  findings are ephemeral — no ledger write, id recomputed every run — so two
  tests in `test_mutation_score_gate.py` pin that the id does not move with the
  score or the changed-file scope; without that, a suppression against one
  would be valid the day it was written and dead the next. The score half was
  teeth-checked by perturbation; the scope half stays green under that same
  perturbation and is a forward guard only, which its docstring records.

- **A producer could not prove a repair — only guess at one.**
  `mutation_gate.auto_resolve_mutation` already clears mutation findings at
  pre-push, and deliberately does so on **intent**: the push touched the
  source, or added a test whose basename is `test_<module>.py`. That is right
  for the gate — a dev who wrote the test should not be blocked — and its own
  docstring names the async re-drain as the authoritative backstop. But the
  backstop could only ever *re-report* a finding; nothing in the product could
  **confirm** a repair, so the ledger recorded `gap_addressed` (a guess) and
  never `mutant_killed` (a proof).

  The distance between the two is not theoretical: the mapping matches only
  `test_<module>.py` / `<module>_test.py`. Measured here — mutation reported
  three survivors in `doctor._version_of`, two were real test gaps, and the
  tests were written in `test_doctor_version_parsing.py`, which the mapping
  does not match. Nothing resolved. **A resolver keyed on a filename
  convention misses every fix that does not follow it**; proof does not care
  what the file is called.

  `record_run` cannot carry this (`scope_tools` holds *runner labels* from
  `Path(argv[0]).name`, and no consumer emits a `RunnerResult`), and
  `drain._consume_item` passes empty scopes deliberately — the drain runs a
  narrow ruleset, and semgrep's pack findings share a tool name with its OWASP
  findings, so "ran and didn't re-report" proves nothing there.

  `js-mutation`, `fuzz` and `dast` still have **no** resolver of any kind
  (only `mutation`, `red-proof`, `tdd`, `llm-review` and `tests` do). They are
  why this landed as a general mechanism rather than another bespoke one;
  wiring each needs that consumer to re-derive its own identities.

  `ConsumerResult.repaired` is a **positive assertion**, which is why it is
  safe where scope-based resolution is not: the producer hands back the exact
  fingerprints it *re-derived and disproved*, and nothing is inferred from
  silence. Mutation re-mutates the same line with the same operator and the
  suite kills it — `killed_fps` was already computed and thrown away. A
  producer that claims nothing resolves nothing, so the mechanism stays opt-in
  per producer, like `resolve_departed`.

  **A kill is not a repair until the full suite says so.** Stage 2 already
  existed so narrow stage-1 selection "can never manufacture a false test-gap
  finding" — it guards *survival*. Nothing guarded the *kill* direction,
  because until repair claims existed a false kill was free: it only meant no
  finding was emitted. It does not take a flake to fire — `s1.returncode in
  (1, 2)` counts **2 = collection error** as a kill, and stage 1 selects
  exactly one file by module name, so a test file that merely fails to
  *import* reads as "the suite killed this" for every mutant in that module.
  A kill is now confirmed by a full-suite run before it may be claimed, and
  only when it matches an id that is actually open — which is almost never, so
  the common case pays nothing. Pinned on the CALLS, since an outcome-level
  assertion cannot tell a skipped confirmation from a cheap one.

  Two traps worth recording. The claim carries its **tool** explicitly rather
  than reusing the consumer's `NAME`: `js_mutation`'s NAME is `js_mutation`
  while its findings are `tool="js-mutation"`, and inferring it would have made
  that consumer's claims a silent no-op. And the identity that makes cross-run
  matching work — `_mutant_fp` computing the same `compute_fingerprint` as
  `normalize` — is pinned by the **drain** test, not by the fingerprint-
  stability test whose name sounds like it: perturbing `_mutant_fp` leaves the
  latter green, because both sides shift together. Measured, and both
  docstrings now say which property they actually hold.

- **Two mutants that survived a real mutation run in `doctor._version_of`.**
  `(cp.stdout or cp.stderr)` — a tool answering `--version` on stderr read as
  *version unknown*; and `out.splitlines()[0]` — a notice line read as the
  version. 1598 tests missed both because every caller-level test in
  `test_toolpath_divergence.py` monkeypatches `_version_of` itself; measured,
  not assumed, by re-applying each mutant alone and watching all four stay
  green. The user-visible consequence is now pinned too: under the `or → and`
  mutant, `doctor` cries DRIFT over two copies of the **same** version — the
  exact notice the existing (vacuous) guard exists to prevent. The third
  survivor, `timeout 15 → 16`, is an equivalent mutant and deliberately gets no
  test; what is pinned instead is the docstring's load-bearing promise that
  `_version_of` never raises.

- **Mutation testing had never once run.** 44 attempts on this repo, **zero
  findings**, `degraded` on 38 of them, every time reporting
  `"baseline failing @ <sha>"`. The suite was never red — the baseline never
  *finished*. Three defects, each measured rather than argued:

  1. `_full_argv()` hardcoded a bare `pytest -q`, ignoring `[tests].command`
     outright, so the baseline ran the whole 1595-test tree — **1141 s** — inside
     `mutant_timeout_s × 4` = **480 s**. Honouring the configured command brings
     it to **305 s**. The note is why this survived 44 runs: *"baseline failing"*
     reads as *your tests are red*, not *we never let them finish*.
  2. None of the three worktree subprocesses passed `env=`, so under a pip
     editable install they imported the **live** source rather than the mutated
     worktree — every mutant would have been reported **survived**. This is
     `f462d27`, fixed for `red_proof` on 2026-07-25 and never propagated: the
     helper was a private `_base_import_env` with one caller and **no tests**,
     which is exactly how mutation came to miss it. Now
     `runners.base.worktree_import_env`, shared, with its first tests.
  3. Per-site budgets are not interchangeable. Stage-2 confirm runs the *same*
     whole command as the baseline; a 305 s command inside 120 s times out, and
     a stage-2 timeout is counted unattributable and emits **no finding**.
     Mutation would have flipped from `degraded` to `ok` with permanently zero
     findings — healthy-looking and silent, strictly worse than the bug. And
     `wall_budget_s` (600, clock starting *before* the baseline) left 295 s,
     under a single confirm; `aramid.toml` now states a measured 1800 s.

  **Why 1598 tests never caught it:** the mutation fixtures build a *flat*-layout
  repo with a `conftest.py` that inserts the root on `sys.path`, while aramid is
  *src*-layout and installed editable. The fixture cannot express the bug. The
  new tests therefore assert on the **calls**, not the outcome, and their teeth
  were proved separately and do not overlap — reverting the command handling
  reddens the argv and budget tests only; reverting import isolation reddens the
  isolation test only.

  **Verified end to end by a real drain, not by the tests alone:** first working
  run reported `ok`, **20 mutants tested, 3 confirmed survivors**, 1331 s (over
  the old 600 s ceiling, inside the new one). Triaged: `timeout=15→16` is an
  equivalent mutant — the WARN-tier noise this design accepts — while
  `cp.stdout or cp.stderr → and` and `splitlines()[0] → [1]` are **genuine test
  gaps** in `doctor._version_of`, a function added the previous day that had
  passed the full suite, review and seven-leg CI. Graphite confirms
  (`decision_grade`) it has one caller and no direct test.

- **A BLOCK-tier whole-suite finding could resolve on a run that never ran the
  suite.** `ledger._departed` decided whether a finding's file had left the
  repo by asking the filesystem — and the `tests` runner reports every
  whole-suite finding against the synthetic marker `<test-suite>`, which is not
  a path. No file of that name exists, so the marker read as **departed** and
  `record_run` resolved the finding, several steps before
  `tests_gate.auto_resolve_tests` — the resolver that exists to demand
  `suite_completed` evidence first — was ever consulted.

  `_departed`'s own docstring asserted the opposite, claiming the marker "is
  reported as present" because it is not a legal Windows filename and the check
  would raise. Measured false on both platforms: non-strict `Path.resolve()`
  does not validate the name and `.exists()` answers `False` rather than
  raising, while on Linux the marker is simply a legal name that does not
  exist. **The documented safety property held on no platform at all**, and the
  test pinning it passed only because it omitted the `root=` argument that the
  gate — the sole caller that reaches this path — always passes.

  Outcomes coincided with the correct ones by accident: `scope_tools` holds
  `Path(argv[0]).name`, and aramid's own `[tests].command` makes that
  `"python"`, so *"the suite ran OK"* and *"python is in scope_tools"* happen to
  be the same condition here. A repo whose labels diverge got a suite finding
  cleared on a run whose suite never executed.

  Measured in aramid's own ledger, which distinguishes the two routes by
  payload: of **4** historical resolutions of whole-suite findings, **3** carry
  an empty payload — `record_run` — and only **1** carries
  `auto_resolved: suite_completed_clean`. The resolver written to be the only
  thing that can clear these was beaten to it three times out of four, because
  `record_run` runs first and leaves nothing `open` behind.

  `_departed` now refuses synthetic `<...>` markers outright, matched by shape
  so a second marker inherits the guard; a tripwire test pins the shape to the
  live `_SUITE_FILE_MARKER` so a rename cannot escape it.

- **Findings from `red-proof` and `tdd` on a deleted file were immortal.** The
  departed-file resolution added in 0.1.0 sits *behind*
  `if rec["tool"] not in scope_tools: continue`, and `scope_tools` is
  `{r.tool for r in results if OK}` — runner labels. The synchronous producers
  emit no `RunnerResult`, so their names can never appear there, and unlike the
  runners they have no fallback resolver: `auto_resolve_red_proof` clears only
  via `proven_red`, which requires a base-tree pytest run on a file that no
  longer exists.

  Live instance in aramid's own ledger: `890d7493a3e3`, red-proof on
  `tests/unit/test_zz_ci_dump_rehearsal.py` — committed, judged, then the push
  was blocked and the commit rewritten without that file. It stayed open across
  every subsequent run and had to be closed by hand.

  Fixed with a new `ledger.resolve_departed`, which each producer **opts into**
  by name. The one-line alternative — moving the departed check ahead of the
  tool gate — was implemented, measured, and **reverted**: `_departed` answers
  "gone" for anything that does not exist, and not every producer stores a
  path. `consumers/dast.py` writes `file=f"{f.method} {f.path}"`, so
  `"GET /login"` joins to `root/GET/login`, passes the containment check, and
  reads as departed. That change would have written every open DAST finding
  `fixed` — a false repair, of security findings, into an append-only audit
  trail, which is the exact class the tool clause exists to prevent.

  So a producer that never opts in keeps its findings open: fail-safe by
  default, rather than a denylist of shapes each new consumer must remember to
  join. `llm-review` needs nothing, since `auto_resolve_llm` already fires when
  the stored evidence quote leaves `HEAD`. `dast` must never opt in.

  **`mutation` opted in too.** It writes `tool="mutation"` against real
  repo-relative paths (`consumers/mutation.py`), exactly the shape
  `resolve_departed` takes, and its own resolver cannot see deletions — it
  fires only when the push touches the file, and discovery filters
  `--diff-filter=ACMR`. It is further out of reach than the other two, since
  the **drain** records it and passes no `root` at all. Resolution here is also
  strictly more conservative than the resolver it already has, which is liberal
  by design (a wrong resolve re-fires on the next drain).

  That needed one fixture change worth recording, because the test suite had
  been relying on the bug: `test_pipeline._seed_mut` seeded on a deliberately
  **absent** `src/pkg/ghost.py`, which the opt-in resolved before the
  assertions ran. The fixture now writes a **present-but-untracked**
  `ghost.py` — present so `_departed` is False, untracked so it stays out of
  `ctx.files` and `auto_resolve_mutation` stays quiet too. Landing the fixture
  change alone, before the opt-in, confirmed it was behaviour-neutral.

  Still **not** opted in:

  - `js-mutation` and `fuzz` turn out to have **no resolver at all**, which is
    a strictly larger defect found while checking this one. No `auto_resolve_*`
    matches those tool names; `record_run` cannot reach them because it keys on
    runner labels and these are consumers; and `commands/drain._consume_item`
    passes empty tool/file scopes on purpose ("record detections but resolve
    NOTHING", so a narrow pack ruleset cannot clear a full-gate finding). Their
    findings are therefore immortal outright — not only after a deletion, but
    after a genuine fix. `dast` is in the same position. Reported, not fixed
    here: the right resolution rule for a fuzz crash is a design question, not
    a one-line opt-in.

    **SUPERSEDED, same release** — all three now resolve, via
    `ledger.resolve_repaired` rather than by opting into departed-file
    resolution (see "give js-mutation, fuzz and dast their own resolvers"
    above). The design question above is what took the work: the answer turned
    out to be different for each of them, and `dast` in particular must never
    opt in *here*, because its `file` is an endpoint rather than a path.

- **A whole-project runner could record findings as `fixed` in files the gate
  never scoped.** `ledger.record_run` **replaced** the gate's `scope_files`
  with the runner's examined set rather than **intersecting** them, so the
  moment a runner reported anything, the gate's own scope stopped constraining
  resolution.

  Both the 0.1.0 changelog and the module contract say *"resolution intersects
  against that."* The code did not — this is the same false-repair class the
  examined-set mechanism was introduced to close, reintroduced from the
  too-**wide** side.

  It bites runners that report more than the gate scoped: clippy's examined set
  is every `.rs` file cargo compiled in the crate; tsc's `--listFiles` is the
  whole program. A `range`-mode push touching one file compiles the crate, and
  because cargo replays no diagnostic for files it did not recompile, every
  open finding in an **untouched** file was written `fixed` into an append-only
  audit trail — indistinguishable from a real repair.

  `ruff` never exposed it, which is why the existing tests did not catch it: it
  is handed an explicit file list, so its examined set cannot exceed the scope.
  The new regression test is modelled on clippy for that reason. The
  departed-file clause is unchanged and still runs ahead of the check.

  Reported by `llm-review`, and correct in both premise *and* mechanism —
  including the exact one-line fix. Worth recording, since the previous four
  findings from the same producer were a duplicate, a refutation, and two
  already-fixed.

### Added

- **The CI log dump's disclosure argument is now enforced instead of asserted.**
  `dump_aramid_logs.py` prints every persisted runner log to a **public** job
  log on `if: failure()`, and its docstring justifies that tool by tool. That
  justification is prose: it does not fail when a runner is added, so a new
  scanner would start publishing with nobody re-reading the paragraph.

  A tripwire now compares `pipeline.GATE_RUNNER_KEYS` against a review record
  naming each runner and why its output is safe, and goes red when they
  disagree **in either direction** — a stale entry is also a defect, because it
  makes the record read as more thorough than it is. Red-proofed both ways.

  **Deliberately a tripwire and not an allowlist.** Withholding an unreviewed
  body would make the script go silent on exactly the leg that flakes, which is
  the intermittent it was written to diagnose. Keep printing; force a human to
  re-check when the set changes.

  Three findings closed against this file, and the review is most of what
  changed: the reported vector — "a failing pytest whose assertion diff carries
  credentials" — adds **zero** incremental disclosure, because
  `Run test suite` already runs `python -m pytest -q` unconditionally and that
  output is public regardless. The script is also **not packaged in the wheel**
  (verified against the built artifact), so the blast radius is aramid's own CI
  and never a consumer's. One of the three was a duplicate of another; a third
  claimed `sys.stdout.reconfigure` "may fail on older Pythons" when
  `requires-python` is `>=3.11` and every supported interpreter has it.

- **`aramid doctor` now reports `DRIFT` when it is about to run a different
  copy of an analyzer than the one shipped as aramid's dependency, and every
  gate run records which binary produced its findings.** Found by installing
  the published 0.2.0 wheel into a clean venv and driving it at a JS repo the
  way a first-time user would — `doctor` cheerfully reported `ruff 0.15.18`
  while `ruff 0.16.2` sat unused in the venv beside aramid.

  Measured on that pair, same input file: **0.15.18 reported one finding
  (`F401`); 0.16.2 reported three (`F401`, `I001`, `PLW1510`).** Same aramid,
  same code, different verdicts. Two consequences, both silent:

  - **The ratchet.** A finding that exists under one analyzer version and not
    the other is *new* to whichever side sees it first, so CI can block a push
    for something the developer's own gate never showed — precisely the
    local-vs-CI divergence `[hooks].pre_push_match_ci` exists to close,
    defeated one layer underneath it.
  - **Fingerprints.** A different rule id is a different finding id, so
    baselines and `.aramid-suppressions.toml` entries stop matching.

  **Resolution order is deliberately unchanged.** PATH-first is intended
  ("the operator's own toolchain always wins"), and a per-tool exception would
  restore the two-resolution-path arrangement `toolpath` exists to collapse.
  Venv-first would not buy determinism either — `ruff>=0.6,<0.17` still
  resolves differently on machines that installed aramid months apart. The
  defect was the *silence*, so that is what changed.

  `doctor` is quiet when both copies are the same version, and when there is
  no second copy at all — a notice on every run is a notice nobody reads. That
  case was found by **rendering the real output**, not by a test: `pip-audit`
  diverged by path at an identical 2.10.1 and the first version printed it as
  DRIFT. Unknown is still not treated as agreement: if either copy will not
  answer `--version`, it reports.

  `aramid check --json` gains a `tools` key — resolved path per runner, plus
  `dependency_copy` only when it differs. Always present, even when empty: an
  absent key means an aramid too old to record provenance, an empty one means
  it looked and found nothing.

  The tool list is checked against the installed package metadata by a test,
  because a hand-maintained "tools we depend on" set is exactly what goes
  stale in silence. `gitleaks` is deliberately excluded — it is a binary
  aramid downloads, and PATH beating it is the documented intent.

  **The first version of the provenance lookup added 1,146 ms to every gate
  invocation**, including the latency-sensitive pre-commit path — measured
  only because it was asked for, having shipped unmeasured in `d6167f8`. Two
  causes, and the larger one was a correctness bug wearing a performance
  costume:

  - It resolved **every selected runner key as a binary name**. `tests`,
    `deps`, `typecheck`, `eslint` and `clippy` are registry keys, not
    executables — there is no `tests.exe`; that slot runs pytest, npm, cargo
    or go depending on stack. Each was ~110 ms of `shutil.which` across a
    72-entry Windows `PATH` to discover nothing, and no entry was ever
    produced. Probing a name that cannot exist is a wrong question, not a slow
    success, so `PROVENANCE_TOOLS` now names only the keys that *are* the
    binary. Naming the others' real commands would mean duplicating each
    runner's own command construction — the second resolution path `toolpath`
    exists to prevent.
  - `divergence()` re-resolved internally, so every dependency tool was looked
    up twice per run for a value the caller already held. It now accepts
    `resolved=`.

  1,146 ms → **288 ms** at pre-push, **187 ms** at pre-commit.

### Fixed

- **The README told everyone `pip install aramid` does not work.** It opened
  with "aramid is not on PyPI" and pointed at hard-coded `v0.1.0` wheel URLs —
  false the moment 0.2.0 published, and on the most public page in the project.
  `RELEASING.md` led with the same sentence.

- **`RELEASING.md` and `release.yml` sent maintainers to the wrong PyPI page.**
  Both said *Your projects → Publishing*, which is where you attach a publisher
  to a project that **already exists**. Before the first upload there is nothing
  there; the pending-publisher form lives on the account-level page
  (`/manage/account/publishing/`). Also recorded: PyPI labels `Environment name`
  *optional* and renders a greyed placeholder that reads as pre-filled, and
  leaving it blank fails authorization at publish time with nothing naming the
  cause.

- `twine check`'s row in the gate table credited the missing-description fix to
  0.1.0. It landed in the 0.2.0 metadata work. Tag/undo examples now use
  `vX.Y.Z` rather than a concrete version that goes stale and invites pasting a
  tag that already exists.

### Added

- **Documented that the `pypi` environment carries a required reviewer**, so a
  tagged release halts after the TestPyPI rehearsal until a human approves it —
  live behaviour since 2026-08-09, previously described as an optional extra.
  Two findings from configuring it are recorded with it: the GitHub environment
  must exist *before* a reviewer can be attached, and the API accepts a
  `required_reviewers` rule with an **empty** reviewer list that reads back as
  `protection_rules=1` — a gate that looks configured and enforces nothing.

- `RELEASING.md` now states the three-way sha256 match as a **verified property**
  of the pipeline rather than an intention, with the 0.2.0 figures, and says
  plainly not to reintroduce a build step in a publish job.

## [0.2.0] — 2026-08-09

First release published to PyPI. 0.1.0 exists as a GitHub Release only, so
`pip install aramid` starts here.

### Fixed

- **The secret scanner's stdout is no longer persisted at all, so publishing
  `.aramid/logs` cannot depend on how gitleaks chooses to behave.** `_log_body`
  persists stdout whenever a runner degraded or exited non-zero, and
  `_write_logs` scrubs it with `raw_secrets` — the strings recovered from
  *this run's successfully parsed* gitleaks findings. Those two conditions come
  apart exactly where it matters: a gitleaks that crashed or timed out mid-scan
  parses nothing, so the redactor gets an **empty list** and has nothing to
  match on, while `state is not OK` means its stdout is written verbatim — and
  the `if: failure()` CI step prints every log to a **public** job log.

  Reported by `llm-review`. Its stated mechanism was **wrong** and the
  distinction matters: gitleaks writes findings to `--report-format json
  --report-path <file>`, never to stdout, and runs without `-v`, so no secret
  material was reaching that stream. The claim that the workflow justified
  publication on "it gets scrubbed" was also wrong — the comment already said
  the opposite in as many words.

  The **premise** was right anyway, and that is what got fixed. The existing
  guard (`test_gitleaks_never_prints_findings_to_a_stream_we_publish`) asserts
  on *aramid's argv* — that we do not ask for verbose output. It cannot show
  that a future gitleaks won't print matches by default, or on an error path.
  An external tool's output behaviour is not ours to guarantee, so
  `pipeline._NO_STDOUT_TOOLS` now drops that stream before it is ever written.
  Nothing diagnostic is lost: findings go to a report file this code never
  reads, and failures explain themselves on stderr, which is still persisted.

  Written test-first: the new guard fails against the old code with a crashed
  gitleaks and an **empty** secret list — deliberately empty, because seeding
  it with the secret would only prove the scrubber works when it already knows
  the answer.

- **PyPI would have received bytes that none of the release gates inspected.**
  The `release` job runs four integrity gates against specific files in
  `dist/` — `twine check`, the packaged-data-file check, a clean-venv wheel
  smoke test and a clean-venv sdist smoke test. `publish-pypi` then did a fresh
  `actions/checkout` and `python -m build`, discarding every inspected artifact
  and uploading newly produced bytes. `needs: release` ordered the jobs and
  proved nothing about what actually reached PyPI.

  The rationale in the workflow was mine, and it had this backwards: *"an
  artifact round-trip is one more place the bytes could differ … and the build
  is deterministic from the tag."* An artifact transfers the **exact** inspected
  bytes; a rebuild manufactures new ones no gate ever saw. Determinism was an
  assumption, not an enforced control — a different `setuptools`/`build`
  resolution at the second job's own `pip install build` is enough to diverge.

  It also meant **the GitHub Release and PyPI could carry different artifacts
  under the same version**, on two public channels, with PyPI unable to be
  re-uploaded once a version is taken. Caught by aramid's own `llm-review`
  consumer before the first publish, which is the one release where it would
  have been unrecoverable.

  `release` now uploads the gated distribution (`if-no-files-found: error`, so
  an empty upload fails instead of becoming a silent no-op publish), and
  `publish-pypi` downloads and publishes exactly those files — no checkout, no
  `setup-python`, no build. It also prints `sha256sum dist/*` before handing
  over, so the hashes we sent can be compared against the publish action's own
  `print-hash` output.

  New `tests/unit/test_release_workflow.py` pins the property structurally
  (not a digest, which would fail on every legitimate edit): publish must not
  rebuild, the upload and download artifact names must match, and the upload
  must fail on no files. Kill-checked — reintroducing a build step and
  mistyping the artifact name each turn the guard red with a named cause.

- **aramid could print its verdict and then refuse to exit — a hung `git push`
  after the gate had already decided.** Important #2 fixed only half of this.
  Dropping the executor's context manager made `run_gate` *return* at the
  budget, but a `ThreadPoolExecutor` worker is not a daemon, so both
  `concurrent.futures._python_exit` and `threading._shutdown` join it during
  **interpreter shutdown**. The verdict was printed on time and the process
  then sat there for as long as the abandoned runner ran:

  | hung runner | `run_gate` returned | **process exited** |
  |---|---|---|
  | 3s | 0.24s | **3.42s** |
  | 12s | 0.22s | **12.36s** |

  Exit time tracks the straggler exactly. The gate runs inside a git hook, so
  this is the push hanging — and it has **no ceiling**, because
  `run_subprocess` passes `timeout_s` to `communicate()`, which does not cover
  `subprocess.Popen`. A runner stuck in process creation hangs the hook
  indefinitely; that is not hypothetical, since a test whose subprocess was
  capped at 60s was measured running past 600s on this repo.

  The obvious one-line fix does not work, and was measured rather than
  assumed: detaching the pool's threads from
  `concurrent.futures._threads_queues` gave **10.21s against 10.23s unfixed**,
  because `threading._shutdown` joins non-daemon threads regardless of what
  the futures module thinks. `t.daemon = True` cannot be set after a thread
  starts, so getting daemon threads at all means owning them — `_run_selected`
  now uses raw daemon threads with an `Event`-based budget wait. Exit drops to
  **0.63s**.

  Written test-first: the guard failed at **45.4s against a 15s bound** with
  `RETURNED` already in stdout — proving the verdict was produced and the
  process then hung — and passes in 1.75s after. It measures a **child**
  process, because interpreter shutdown is not observable from inside the
  interpreter performing it. The existing `test_hung_runner_does_not_block_past_gate_budget`
  could never have caught this: it measures `run_gate`'s return, which was
  always fine.

  **The trade, stated rather than buried:** a daemon thread is killed at
  interpreter exit, so an abandoned runner's child process can outlive the
  gate. Its result was already discarded as `TIMEOUT`, and `run_subprocess`
  deliberately launches children detached
  (`CREATE_NEW_PROCESS_GROUP`/`start_new_session`) so they were never ours to
  reap. A short-lived orphan analyzer beats a hung push.

- **`tests/unit/test_toolpath.py` no longer writes and executes four fresh
  interpreter copies, which had twice made aramid's own pre-push gate
  unusable.** `_fake_tool` did `shutil.copy(sys.executable, …)` into each
  test's `tmp_path` and the tests then *executed* those brand-new ~104 KB
  binaries. On Windows that is the shape most likely to draw a real-time scan
  of an unknown executable, and this file has twice been measured taking
  minutes instead of seconds — 2026-08-05, and again 2026-08-08 where a
  **single test exceeded 600s**, against ~2.5s on a quiet machine.

  Not cosmetic: `[tests].command` runs `pytest -q tests/unit` under a 600s
  budget, so when this file stalls the BLOCK-tier test gate times out,
  degrades, and **blocks every push** on aramid's own repo.

  Now one real copy per session (a `session`-scoped fixture), hard-linked into
  each test's tools dir thereafter — so materialising a fake tool writes no new
  executable bytes at all. The source is created under `tmp_path_factory`'s
  root rather than as a direct copy of the interpreter, deliberately: that puts
  it on the **same volume** as every `tmp_path`. On CI's Windows runner
  `sys.executable` is on `C:` (hostedtoolcache) while the temp root is on `D:`,
  so linking straight from the interpreter would raise `EXDEV` and fall back to
  copying on the one platform that needs this most. `shutil.copy` remains as a
  fallback for filesystems without hard links.

  Verified: `os.link` measured taking `st_nlink` 1 → 2 with the link executing
  cleanly (`rc 0`, `Python 3.14.5`); the file runs 7 passed in 1.30s; and the
  three tests that pin the managed-dir fallback still fail when
  `toolpath.resolve` is mutated to drop it.

  A new test guards the fix itself, because nothing else can: every existing
  assertion passes just as well with four copies, so a revert would be
  invisible. It asserts the deterministic properties — the source is a real
  runnable executable, and materialising a tool adds a hard link rather than
  new content — rather than a wall-clock threshold, which is precisely what
  made the hung-runner guard below flaky.

  **aramid's own `red-proof` consumer then flagged that new test, correctly.**
  Its first version branched on `after == before` and asserted only a size
  match in that branch, so it passed whether a link *or* a copy happened — it
  could not fail, making it the very defect it was written to prevent.
  Hard-link support is now established by an **independent probe** on the same
  filesystem rather than inferred from the outcome under test, so the fallback
  and the regression are no longer the same observation. The discriminator is
  measured: `shutil.copy` leaves `st_nlink` at 1 while `os.link` takes it to 2,
  so the assertion provably separates them. Noted because it is the session's
  own lesson landing on its own work — and because the gate caught it, not me.

  **Honestly graded:** the stall is intermittent and concurrent foreign
  `pytest tests -q` runs were observed in this working tree while measuring, so
  this is not proof the stall is eliminated — it removes three of the four
  copy-and-execute cycles, which is the exposure, and is verifiable
  independently of machine mood.

- **The `windows-latest / py3.14` CI flake: a wall-clock assertion that CPU
  contention could close, not a product defect.**
  `test_hung_runner_does_not_block_past_gate_budget` asserted `elapsed < 1.0`
  against a `time.sleep(2.0)` and a 0.2s budget. `run_gate`'s own overhead on
  that path is not free — a real `git` spawn in `_discover_files`,
  `_write_logs`' filesystem writes, salt creation, ledger IO — so the 0.8s
  window between "returned at budget" and "joined the hung worker" was doing
  the discriminating.

  | | idle | 2× CPU oversubscription |
  |---|---|---|
  | `run_gate` overhead on this path | ~0.4s | **2.4 – 3.0s** |
  | failures in 10 runs | 0/6 | **9/10** (elapsed 1.63 – 4.11s) |

  **The production code is innocent, and that was measured rather than
  assumed.** A hang-duration sweep held everything else fixed and varied only
  the hang: elapsed stayed ~2.4s whether the runner hung for 0.5s, 2.0s or
  6.0s. Flat in the hang is exactly what *abandoned, not joined* looks like; a
  regression would have tracked it.

  Why this test, on this leg: CI step 8 runs `pytest -q tests/unit` **inside**
  the pre-push gate, concurrently with gitleaks, semgrep, ruff and pip-audit
  on a small Windows runner, while step 6 runs the same tests with the box to
  itself. Step 6 has never failed; step 8 did. Same commit, same runner, eight
  minutes apart — a strict subset failing while the superset passed.

  The fix is not a bigger sleep. A `threading.Event`, released the instant the
  measurement is taken, replaces the 0.8s judgement call with a gap nothing
  can bridge: ~0.4 – 3s correct against a full 30s wait if `run_gate` ever
  joins again. Verified both ways — the guard still turns red under a mutated
  `shutdown(wait=True)` (`assert 30.12 < 10.0`), and the same 24-hog load that
  produced 9/10 failures now produces none. Releasing on **every** path
  (`try/finally`) is load-bearing: `shutdown(cancel_futures=True)` does not
  cancel an already-running future, so an unreleased worker would stall
  interpreter exit for the full timeout.

  Honestly graded: the `.aramid/logs` from the original run are gone and the
  log-dump step postdates it, so this is strong circumstantial evidence, not a
  confirmed identification of that specific failure. The dump step now names
  the failing test on any recurrence, which will confirm or refute it.

  Scope checked, not assumed: the other absolute-time assertions in
  `tests/unit` were inventoried. `test_runner_base.py` allows `< 10` against a
  5s sleep, and `test_shared_budget_caps_the_second_suites_timeout` — despite
  a 50ms `pytest.approx` margin — survived 10/10 under the same load, so both
  were left alone rather than pre-emptively widened.

- **A repo whose test suite aramid cannot detect is now told so, instead of
  reading as covered.** `tests` is BLOCK-tier, but `detect_tests` recognises
  exactly two kinds — a pytest-shaped file, or an npm `test` script. `cargo
  test` and `go test` are neither. Measured on synthetic Rust and Go repos,
  each carrying a real working suite:

  | | before |
  |---|---|
  | `check --gate pre-push --all --strict` | **exit 0**, zero findings, nothing degraded |
  | runners that actually ran (Rust) | gitleaks, semgrep, clippy, cargo-audit — **no tests** |
  | runners that actually ran (Go) | gitleaks, semgrep — **no tests** |
  | stderr (Go) | **nothing at all** |
  | `doctor` | `OK tests (no test suite detected)`, then `all BLOCK-tier tools present.` |

  `--strict` does not catch it, because strict remaps *degraded* and *engine
  error* — and nothing here is degraded. It is reported as a clean run. That
  is the failure class this engine exists to prevent: a pass indistinguishable
  from a tier that never executed.

  The old notice was gated behind a Python-flavoured marker check (`tests/`,
  `pytest.ini`, `tox.ini`), so **Rust tripped it only by convention** — and
  got a message written entirely in pytest vocabulary that never mentions
  cargo — while **Go, whose `main_test.go` sits beside the source, got total
  silence**. The notice now fires whenever the gate has nothing to run, names
  the detected stack, names the two kinds that *are* recognised, and names
  both the remedy (`[tests].command`) and the opt-out (`[tests].enabled =
  false`). `doctor` grew a third state: the row renders `WARN`, not `OK`, and
  the summary no longer ends on the bare sentence `all BLOCK-tier tools
  present.`

  **Report, do not block** — the same rule `probe_deps` already applies to
  cargo-audit. Exit codes are unchanged and pinned by a test: a docs or config
  repo legitimately has no suite, and inventing a failure the gate would never
  produce would break `doctor` in exactly the repos most likely to run it
  first. A repo that genuinely has no tests declares it with `[tests].enabled
  = false`, which silences both surfaces.

  This does **not** add `cargo test` / `go test` support; it makes their
  absence impossible to mistake for a pass.
- **A semgrep run that produced no report no longer resolves every open
  semgrep finding.** `json_or_crashed(..., empty="{}")` substitutes `{}` for
  empty stdout while keeping `ToolState.OK`. `{}` has no `paths`, so
  `_examined` took its missing-`paths` fallback and returned `None` — "cannot
  vouch" — which keeps semgrep out of `pipeline._examined_by_tool` and lets
  `ledger.record_run` credit it with `scope_files`, the gate's **entire** file
  set. Every open semgrep finding was then written **`fixed`** into an
  append-only ledger by a run that analysed nothing it could name: a false
  repair, the exact defect class the `examined` work exists to close, for the
  one tool whose verdicts newly stop a push since semgrep was armed. eslint,
  clippy and tsc all return the empty set for their equivalent
  no-usable-output case; semgrep was the lone hold-out.

  The missing-`paths` fallback is still there and still reachable — it exists
  for a semgrep old enough not to emit the key, and blocking those users'
  resolution forever would be the worse answer. **The two cases needed no
  policy choice to separate:** an old semgrep still emits a real JSON report,
  it just omits `paths`, whereas `{}` is only ever aramid's own placeholder
  for no output at all. `run()` screens on the pre-normalisation `raw`, so no
  version probe is involved. Both directions are pinned: deleting the screen
  turns the new test red, and making it unconditional turns the old-semgrep
  fallback test red.

  Found by aramid's own `llm-review` against its own repository.
- **An ignored file no longer manufactures a finding, and could no longer
  block a push.** eslint reports an explicitly-passed ignored file as a
  warning with a **null** `ruleId` ("File ignored because of a matching
  ignore pattern"), and the adapter mapped `ruleId or "eslint-parse-error"` —
  so every such file produced a WARN finding named `eslint-parse-error`,
  pointing at a file eslint had deliberately declined to lint. It fingerprints
  and enters the ledger like any real finding, so on pre-push it is a **new
  id**, and new ids are what the ratchet escalates to BLOCK: adding a path to
  `ignores` and touching a file under it could fail the push, citing a parse
  error in a file that parses fine.

  File-level notices are now told apart from findings by **shape** — no rule
  id, not fatal, no position — never by message text. A genuine parse error
  also carries a null `ruleId`; what distinguishes it is `fatal: true` plus a
  line and column, and it is still reported. Shape is also what keeps this
  working across eslint majors, which is why the adapter does not simply pass
  eslint 9's `--no-warn-ignored`: that option does not exist in eslint 8,
  where an unrecognised flag exits 2 and takes the runner to CRASHED.
- **`eslint` reports what it examined, so `ignores` can no longer forge a
  fix.** This is the same hole 0.1.0 closed for ruff, via eslint's own
  equivalent of `--force-exclude`: eslint exits cleanly having never opened an
  ignored file, so resolution recorded every open finding in it as **`fixed`**
  in the append-only ledger. Files eslint declined to lint, and files it could
  not parse, are both excluded from the vouched set — a file that fails to
  parse was analysed too, so leaving it in would mean a syntax error silently
  resolved every other open finding in that file.

  Unlike ruff this costs **no extra subprocess**: eslint's JSON formatter
  already emits one entry per file it processed, clean ones included. (ruff's
  JSON names only files *with* findings, which is why that adapter has to run
  `--show-files` separately.) The no-JS-files no-op now vouches for nothing
  rather than falling back to the gate's whole file set — narrow but real, as
  a repo whose eslint config lints `.vue`/`.svelte`/`.astro` has those paths
  in gate scope while the adapter's own suffix list does not name them.
- **`semgrep` reports what it examined.** A file semgrep cannot parse is
  listed under `paths.scanned`, produces no findings, and semgrep still exits
  **0** — so introducing a syntax error recorded every open semgrep finding in
  that file as `fixed`. Those files are now subtracted from the vouched set.
  (`PartialParsing` means semgrep parsed *part* of the file; partial analysis
  is still not analysis it can be held to.) Free, like eslint's: `paths.scanned`
  is already in the output.

  **Two mechanisms were measured and are NOT holes**, contrary to what the
  0.1.0 scope note implied: `.semgrepignore` is bypassed for explicitly-passed
  paths (an ignored file was scanned and did report a finding), and so is the
  default 1MB `--max-target-bytes` limit (a 1,224,024-byte file was scanned and
  did report a finding). What `paths.scanned` *does* legitimately narrow is
  file types — the adapter passes `ctx.files` unfiltered, with no suffix screen
  of its own, so `.md`, `.bin` and images reach semgrep and never come back.

  On a semgrep old enough not to emit `paths`, the adapter reports "cannot
  vouch" and falls back rather than blocking every semgrep resolution forever.
- **`clippy` reports what it examined, so a file that stops being compiled no
  longer resolves its own findings.** Delete a `mod foo;` and leave `foo.rs`
  in the tree and cargo never compiles it again — clippy exits 0 having never
  looked at it, and every open finding in it was recorded `fixed`.

  The JSON stream cannot answer this on its own: `compiler-artifact` records
  name only crate roots (`target.src_path`), so modules reached through `mod`
  never appear. The dep-info file cargo writes beside each artifact does, and
  is exact. Two measured properties shape how they are used — a fully cached
  re-run still emits every artifact record, so the artifact set is always
  available; but cached runs do **not** rewrite depfiles, so freshness cannot
  be established by timestamp. Since depfiles are never garbage-collected, a
  directory accumulates one per feature/profile combination ever built, and
  they are matched **structurally** instead: a depfile counts only if one of
  its own target lines is an artifact filename *this run* reported.

  Dependency paths resolve against the **package** root, not the repo root —
  rustc runs with cwd set to the package — so workspace members are handled
  correctly rather than quietly vouching for paths one directory level off.

  **Cost, measured:** 464 ms against a synthetic `deps/` holding 1001
  depfiles (the scale of a crate with a large dependency tree), where all
  1000 unrelated ones were rejected. Negligible against clippy's 240 s budget,
  though it is a visible fraction of a warm cached run.

- **The scheduled drain survives an interpreter path containing `%`, and
  refuses one containing a line break.** 0.1.0 quoted the path for the shell;
  that addressed the lower of the two layers that parse a crontab line.
  crontab(5) says the command runs "up to a newline or a `%` character": an
  unescaped `%` becomes a newline, and everything after the first one is fed
  to the command as **stdin**. Quotes give no protection, because cron parses
  the line before any shell sees it — so `/opt/py%3/bin/python` installed a
  **truncated** command whose severed tail became stdin, and the drain never
  ran. `%` is now escaped as `\%`, after quoting, since cron unescapes first
  and the shell parses what is left.

  A line break cannot be escaped at any layer — a crontab line *is* the unit
  of the file — so the install is refused instead. Rendering it anyway would
  append a second, **unmarked** line that `strip_aramid_lines` could never
  remove, because the marker goes with whichever half it lands on. Same call
  `_read_crontab` already makes: an aborted install is a message you can act
  on, a corrupted crontab is not.

  Reachability is limited — the only call site passes `Path(sys.executable)` —
  so this is hardening rather than a reported failure. Ordinary paths render
  byte-identically, so already-installed entries still match a fresh render.

- **A blocking gate now says WHY, not just THAT.** When the BLOCK-tier
  `tests` runner failed, aramid reported `python exited 1: test suite failed`
  and wrote an **empty** log file — because `_write_logs` persisted only
  `stderr`, and a failing pytest returns `state=OK, returncode=1` with **zero**
  bytes of stderr and its entire report, the only thing naming the failing
  test, on stdout. Nothing aramid offered could tell you which test failed.

  That is not theoretical: a `windows-latest / py3.14` CI leg failed at exactly
  this step, passed on re-run with no code change, and the flake could not be
  identified from any artifact — the string that would have named it was
  collected, held in `RunnerResult.raw`, and discarded.

  stdout is now persisted alongside stderr, scrubbed through the same redactor
  (an assertion diff is precisely where a real secret surfaces, and this file
  goes to disk). Written **only** when the runner degraded or exited non-zero:
  a clean ruff or semgrep puts its whole JSON report on stdout, already
  surfaced as findings, and copying that on every green run would grow
  `.aramid/logs` for nothing — there is no rotation. Capped at 64 KB keeping
  the **tail**, since pytest prints its summary last. With no stdout to add,
  the file is byte-identical to its previous format.

- **`tsc` reports what it examined, closing the last of the resolution
  holes.** This runner type-checks the **project**, not `ctx.files`, so a
  source file left out of tsconfig's `include`/`files` is never checked at
  all — tsc exits 0, says nothing about it, and every open finding in it was
  recorded `fixed`. Narrowing `include` forged repairs, exactly as adding a
  `[tool.ruff] exclude` entry did.

  The adapter now passes `--listFiles`. Measured on TypeScript 7.0.2, that is
  **free in time** — 0.93 s against 0.98 s for a bare `--noEmit`, since tsc
  already reads every one of those files — but not free in *output*: with only
  `typescript` and `@types/node` installed it emitted 65 path lines to 1
  diagnostic, 63 of them lib/`node_modules` `.d.ts`, and a real application
  project emits thousands. Rather than accept that in the logs, or pay a
  second `--listFilesOnly` parse of the whole program, the path lines are
  **consumed** into `examined`; `raw` still holds exactly the diagnostics it
  held before.

  Paths outside the repository are dropped — tsc lists its own bundled
  `lib.es*.d.ts` from wherever TypeScript is installed, real inputs that
  cannot hold a repo finding. Unrecognised output is kept, so a message like
  `error TS5083: Cannot read file …` is never silently eaten.

  The **mypy** arm still reports "cannot vouch": it has no `--listFiles`
  equivalent, and reporting the empty set would block every mypy resolution
  outright rather than fall back.

### Added

- **`aramid override`'s BLOCK refusal now prints the ready-to-paste
  `[[suppress]]` entry.** It always named `.aramid-suppressions.toml` as the
  correct channel and then left the operator to hand-assemble the entry from
  `aramid ledger list` output — including `id`, an opaque content fingerprint
  and the one field nobody can retype. Both ways of getting it wrong are
  quiet ones: a missing `reason` makes the loader **drop** the entry entirely,
  and a wrong `id` reads as a stale near-miss.

  The emitted TOML is escaped, because `--reason` is free user text — a quote
  or a Windows path's backslash would otherwise produce a snippet that fails to
  parse, or parses into something other than what was typed. Both guards assert
  by **round-trip** rather than substring: the emitted text is written to a real
  `.aramid-suppressions.toml`, loaded through the real `load_suppressions`, and
  required to yield a record matching the finding.

- A `.aramid-suppressions.toml` section in the user guide. The file was
  referenced four times as the thing to use and its format appeared nowhere.

- **PyPI publishing is wired up, and the package metadata that makes it worth
  doing.** `[project]` carried name, version, `requires-python` and
  dependencies — and nothing else. `twine check` said `long_description
  missing`: publishing would have produced a package page with **no
  description at all**, and nothing in the repo would have objected. The wheel
  was verified to contain its data files; what it said *about itself* was never
  checked. Now filled in from README.md and LICENSE rather than written fresh,
  so page and repo cannot drift: `description`, `readme`, SPDX `license`,
  `authors` (name only — putting a personal address on a public page is the
  maintainer's call, not a default), `keywords`, 11 classifiers, and
  `[project.urls]`.

  Three things that surfaced only by building and looking, not by reasoning:

  - **`Typing :: Typed` would have been a false claim** — there is no
    `src/aramid/py.typed`. Dropped rather than papered over by adding the
    marker, which would assert a level of type coverage nothing here verifies.
  - **Two README links were repo-relative** (`docs/user-guide.md`,
    `docs/knowledge-base.md`). Correct on GitHub, 404 on PyPI, which serves the
    README detached from the repository. Now absolute.
  - **PEP 639 makes a `License ::` classifier an error, not a warning**
    alongside an SPDX `license` expression — it broke the build outright, and
    the syntax also raises the `setuptools` floor to 77.

  `release.yml` gains `twine check`, a **clean-venv sdist smoke test**, and a
  separate `publish-pypi` job. The sdist was previously built and published but
  never installed: the wheel and the sdist are produced by different code
  paths, and any consumer whose platform or policy forces a source build gets
  that artifact. Publishing is its own job — gated on the `pypi` environment,
  `needs: release` so it cannot run unless every gate passed, and using
  **Trusted Publishing** (OIDC), so there is no API token or repository secret.
  `skip-existing: false` deliberately: a silent no-op on a release tag is the
  "green for a reason indistinguishable from success" shape this repo exists to
  prevent.

  `tests/unit/test_packaging_metadata.py` pins all of it — page-would-be-blank,
  relative links, the PEP 639 conflict, the unbacked `Typing` claim and the
  backend floor — each verified to fail against a deliberately reintroduced
  defect.

  **Not done, deliberately:** no version bump, no tag, no upload. Publishing
  needs a one-time *pending publisher* on pypi.org (and a separate one on
  test.pypi.org), which is an account-level action; and cutting a release is a
  "is this ready to ship?" judgement. Both are documented in `RELEASING.md`.
- **`[hooks].pre_push_match_ci` — make the pre-push shim run what CI runs.**
  The generated shim calls `aramid check --gate pre-push` with no scope flag,
  which `cli._check_mode` resolves to `range`: changed files only. CI runs
  `--all --strict`. So a finding in a file the push did not touch is invisible
  locally and caught on the seven-leg matrix — the main source of "green on
  push, red in CI" here. With the option on, the shim emits the argv CI step 8
  uses verbatim, and stops mapping exit 2 to 0.

  **Off by default, and that is load-bearing rather than timidity.** Moving a
  repo from `range` to `--all` surfaces every previously-unscanned finding at
  once; the ledger has never seen those ids, so the ratchet reads them as
  **new** and escalates them to BLOCK. The next push would be blocked by
  findings the developer did not introduce. Pair it with `aramid rebaseline`.
  The shim is generated, so the setting only takes effect on `aramid init`.
  `_match_ci` fails **closed**: an unparseable config yields the narrow shim,
  never the wider one.

  Scoped to pre-push. The pre-commit shim still maps both 2 and 3 to 0 — it is
  the fast local filter, and CI parity is a claim about the pre-push gate.
  `render_template_shim` (git's global `init.templateDir`) is deliberately
  untouched: it is written once, machine-wide, with no repo config in view.

  **A correction to how this gap was previously described.** The `2) exit 0`
  mapping is a much smaller divergence than it appears: `policy.
  escalate_degraded` already returns **1** at pre-push whenever a BLOCK-tier
  tool (gitleaks/semgrep/tests) degrades, so exit 2 only ever meant a
  *WARN*-tier tool degraded. Verified by running the gate against a Go repo
  with no Go toolchain — exit **1 without `--strict`**. The scope difference,
  not the exit-code mapping, is what this option is actually for.

  Enabled for aramid's own repo, where it is safe specifically because this
  ledger has been scanned with `--all` many times already.
- **`cargo test` and `go test` are detected and run.** `tests` is BLOCK-tier,
  but `detect_tests` recognised exactly two kinds — a pytest-shaped file, or
  an npm `test` script — so on a Rust or Go repo the gate exited 0 having
  never run the suite. Rust was the sharper case: `detect_stacks` already
  claims `rust` and clippy + cargo-audit already run there, so a test gate
  that could not run was an inconsistency with a promise already made.
  Measured on the same synthetic repos, after:

  | | runners that completed |
  |---|---|
  | Rust (cargo present) | gitleaks, semgrep, clippy, cargo-audit, **cargo-test** |
  | Go (toolchain absent) | exit **1**, `degraded: ['go-test']`, and `doctor` predicts it: `MISSING tests-go` |

  **Go is added as a test *kind*, not as a linted *stack*.** `detect_stacks`
  still does not claim Go — shipping `go test` without vet/staticcheck and
  calling Go "supported" would be a coverage claim aramid cannot honour.

  **Detection is filename-only, and that is a measured trade-off, not an
  oversight.** Sniffing `.rs` contents for `#[test]`/`#[cfg(test)]` would also
  catch inline unit tests — the commoner Rust layout — but cost **409 ms
  against 4 ms** for the filename walk on 500 files / 2.5 MB, in a function
  that runs on every gate, in a module whose history is a series of
  detector-walk regressions. A crate whose tests are all inline instead falls
  through to the "no suite detected" WARN added above, which names
  `[tests].command`. That is a known, loud gap rather than a silent one, and
  a test pins it so any future content-sniffing is a deliberate change.
  Detection keys on the walk rather than a root-level glob, so Cargo
  workspace members (`crates/<name>/tests/*.rs`) count.

  The runner's hardcoded pytest+npm pair is generalised to N suites sharing
  one deadline, preserving `[review M2]` worst-wins and the `.sub_results`
  order exactly — `tests/unit/test_runner_tests.py` passed **unmodified** as
  the regression gate. Before this, two detected kinds where neither was the
  npm half meant one ran and the other was dropped silently, which is the
  bug class that module exists to prevent. The npm lockfile gate is
  deliberately left scoped to the pytest+npm pairing: widening it would make
  its own notice ("running pytest only this run") false on an npm+cargo repo.

  cargo/go results are restamped to `cargo-test` / `go-test`. `run_subprocess`
  names a result `Path(argv[0]).name` — plain `cargo`, the same name clippy
  and cargo-audit derive before *they* restamp — and `_write_logs` keys its
  filename on `.tool`, so two runners sharing a name silently overwrite one
  another's diagnostic log.
- **A blocking gate in CI now says which test failed.** When the gate blocks,
  its reason lives in `.aramid/logs/<tool>-<run_id>.log` and nowhere else —
  the finding's `evidence` is a verbatim echo of its `message` (`"python
  exited 1: test suite failed"`), and the directory is gitignored and was
  never uploaded. One `windows-latest / py3.14` leg blocked on `tests-failed`
  minutes after the same job had run the whole suite green, and a re-run with
  no code change went green; nothing aramid emitted named the test. A new step
  runs `.github/scripts/dump_aramid_logs.py` under `if: failure()`, which
  fires for any earlier failed step even though the steps between it were
  skipped — so one step placed after both gate tiers covers both.

  It is a committed file rather than an inline `shell: python` block because
  it **always exits 0**: a dump that silently prints nothing is
  indistinguishable from one that correctly found nothing, which is the exact
  failure mode it exists to correct. Every branch is pinned by
  `tests/unit/test_ci_log_dump.py`, which runs it as a subprocess from a temp
  cwd, and five deliberate mutations of the script were each confirmed to turn
  the matching test red before it shipped.

  Three hardenings that measurement, not reasoning, asked for. UTF-8 is forced
  on stdout — a redirected pipe on Windows hands Python the locale encoding,
  and one box-drawing character out of pytest would raise
  `UnicodeEncodeError`, killing the dump on the very leg that flakes. A
  leading `::` in a log body is neutralised, because a body is untrusted text
  and `::add-mask::x` would make GitHub redact `x` from all later output —
  a failing test could suppress the diagnostic this step exists to print.
  Bodies are capped at the 40 newest **and the cap is announced**:
  `.aramid/logs` is never rotated, and a real dev checkout measured 477 files.

  Verified end to end rather than asserted: on a throwaway branch carrying a
  test rigged to fail only under the gate, step 6 stayed green, step 8 went
  red, step 9 was skipped, and the dump ran and printed the failing test's
  name — on all seven matrix legs, including `windows-latest / py3.14`.

  **Why publishing these logs is acceptable is narrower than "they get
  scrubbed",** and aramid's own llm-review was right to press on it.
  `redact.scrub` is fed only the secrets recovered from *successfully parsed*
  findings, so a crashed scanner would be redacted against an empty list; the
  scrub is a second line of defence, not the first. The first is that gitleaks
  writes its report to `--report-path` — a temp file that never reaches
  `.aramid/logs` — and runs without `-v`, so it prints no finding to any
  stream that is persisted. A real body, read back from a CI run, is 250 bytes
  of banner plus `INF … no leaks found`. Both halves are now pinned by a test
  rather than left as a comment asserting them.

### Changed

- **`.aramid-suppressions.toml` is now tier-agnostic: it accepts a reasoned
  WARN entry as readily as a BLOCK one.** The committed file was BLOCK-only,
  and the ledger (`aramid override`) WARN-only, as a strict partition. That
  made a WARN id in the committed file a **silent no-op** — measured, not
  inferred: it matched neither branch of `policy.apply_overrides`, *and* it was
  not reported stale either, because its id **is** among the findings, so the
  stale loop's `continue` skipped it. No effect and no diagnostic, which is the
  exact failure shape this tool exists to catch.

  The file could authorize the *dangerous* suppression (silencing a BLOCK) but
  not the *safe* one. Design doc section 6 never asked for that: "a BLOCK
  **requires** the committed file" is a floor on what BLOCK needs, and it was
  implemented as a ceiling on what the file may carry. The section now carries
  a dated amendment saying so.

  **"It's only a warning" was never a defence, which is what makes this worth
  fixing rather than noting.** A brand-new WARN is escalated to BLOCK by the
  pre-push ratchet on first sighting, so a teammate's fresh clone *blocks* on a
  finding the team had already reviewed and thought they had recorded. The
  new end-to-end test drives `run_gate` twice against a second, empty ledger —
  keeping the finding NEW, the only state in which the ratchet has teeth — and
  its red-proof against the old code returns **BLOCK**, not WARN.
  `apply_overrides` running before the ratchet is what makes the suppression
  work, and that ordering is now pinned.

  The ledger stays WARN-only, and `aramid override` still refuses BLOCK-tier
  findings — `.aramid/` is gitignored, so a BLOCK hidden there is an
  unreviewable decision. The resulting rule: **ledger override** = "quiet this
  for me, on this machine"; **suppressions file** = "the team decided this,
  reviewably", any tier.

  The two branches are deliberately *not* collapsed into
  `if f.id in suppress_ids or f.id in override_ids` — that one-line
  simplification would let a machine-local ledger entry hide a BLOCK finding,
  re-granting one layer down exactly what the CLI refuses.
  `test_override_does_not_downgrade_block_finding` was verified to fail against
  that shape before the real fix went in, and a second test pins the mixed case
  where one id sits in each channel.

  Stale detection needed no change and was pinned rather than edited:
  `matched_ids` was always tier-blind. `init._scan_history` is likewise
  unaffected — it filters on the id set directly and never calls
  `apply_overrides`.

- **The 20 remaining `S`-family findings in `src/` are triaged and
  documented.** Each was assessed individually and each turned out to be a
  false positive at its call site, so each carries a per-line suppression
  naming the specific reason rather than a blanket per-file ignore:
  - **S603/S607 (14)** — `git config`, `schtasks`, `taskkill`, `cmd /c mklink`
    and the provider-CLI launcher. All fixed argv lists with no shell, taking
    only constants and paths aramid built itself. Resolution by PATH is
    deliberate where the binary's location varies by platform, and `mklink` is
    a `cmd.exe` builtin with no path to name at all.
  - **S310 (4)** — the two LLM provider endpoints. Both URLs are module-level
    **https literals**, never config- or response-derived, so no `file:` or
    custom scheme can reach `urlopen`; and urllib's own redirect handler
    rejects any redirect target outside http/https/ftp (verified on 3.14), so
    a hostile redirect cannot introduce one either.
  - **S311 (2)** — the auto-learn and fuzz seeds, where non-cryptographic is
    the *requirement*: both are seeded deterministically so a choice is
    reproducible in tests and a failing fuzz case is replayable from its
    report.

  Verified none of the suppressions is over-broad — with the `S` family and
  `RUF100` both enabled, ruff reports no unused directive among them.

- **The `src/` lint guard now runs ruff with `--ignore-noqa`, and its
  threat model is corrected.** Suppressing those 20 findings broke the guard
  that proves the `S` family is still armed for shipped code: it worked by
  finding a live `S` finding in a real `src/` file, and after the triage no
  such file existed. Ignoring noqa asks the question that actually matters —
  with documented per-site suppressions set aside, does the family still fire?

  The guard also claimed it would fail "if a blanket ignore is added at the
  top level". **Measured, that is not the threat:** a top-level
  `ignore = ["S603", "S607"]` changes nothing, because the runner passes
  `--extend-select S` on the command line and CLI selection outranks config
  `ignore` — 6 findings before, 6 after. The vector that genuinely disarms is
  `per-file-ignores`; `"src/**" = ["S603", "S607"]` takes the same file to 0.
  The guard is now teeth-checked against that one.

### Notes

- **Where `examined` reporting stands.** Every runner that analyses a file set
  now reports it: `ruff` (0.1.0), `eslint`, `semgrep`, `clippy` and `tsc`.
  That closes every hole named in the 0.1.0 scope paragraph and the one this
  release opened up in its place.

  Two adapters still report "cannot vouch", both for stated reasons rather
  than oversight. **mypy** has no `--listFiles` equivalent — and note this was
  not verified first-hand, because mypy is not installed on this machine, so
  it is a claim about the tool's documented surface only. **gitleaks**,
  **deps** and **tests** are a different shape entirely: they scan history,
  manifests, and a pass/fail suite rather than a file set.

- **A `noqa`-suppressed finding is recorded as `fixed`, not `overridden`.**
  Triaging the 20 `S` findings above moved the ledger from 27 open to 6, and
  every one of those 21 reads as `fixed` — but what changed for 20 of them is
  a documented justification, not the behaviour. aramid observes tool output;
  a suppression makes the tool silent, and nothing in that silence says
  whether the risk was removed or reviewed and accepted.

  This is worth stating plainly given the rest of this release is about
  `fixed` records that did not mean what they said. It is a narrower problem
  than those were — the decision is recorded, in-repo, next to the code, and
  reviewable in the diff, rather than invented by the gate — but a reader
  auditing the ledger alone cannot tell the two apart, and the `overridden`
  state that exists for this distinction is not reached by this path.

## [0.1.0] — 2026-08-06

First packaged release. Everything below already existed in the repository;
what is new is that it can be installed without a source checkout.

### Fixed

- **A runner can no longer resolve findings in files it never examined.**
  Resolution required only that the tool exited `OK` and that the file was in
  the *gate's* file set — but every selective runner examines a subset of
  that. `ruff` passes `--force-exclude`, so it honours the repo's own
  `exclude` config even for explicitly-passed paths and still exits 0 with
  zero findings. Adding a path to `[tool.ruff] exclude` therefore recorded
  every open finding in it as **`fixed`** — a false repair written into an
  append-only audit trail, indistinguishable from a real one. Runners now
  report what they actually analyzed (`RunnerResult.examined`), and
  resolution intersects against that.

  **Scope, stated plainly:** the mechanism is general but only `ruff` reports
  today, via `ruff check --show-files` (measured cost: 0.19s on a 197-file
  repo). Every other runner reports `None`, which falls back to the previous
  behaviour — so the equivalent hole via `.eslintignore` or clippy exclusions
  is still open. `None` means "cannot vouch" and is deliberately *not* the
  same as the empty set, which is a positive claim that nothing was examined.
- **Git hook shims pass `python -P`, so a repo-local `aramid.py` cannot hijack
  the gate.** `python -m aramid` puts the working directory on `sys.path[0]`
  and git runs hooks from the top of the tree, so an `aramid.py` file — or an
  `aramid/` directory — at a repo root beat the installed package. Measured:
  a package-shaped shadow produced a **full hijack exiting 0**, meaning the
  pre-commit gate was skipped and the commit proceeded with nothing scanned,
  indistinguishable from a clean run. All three generators are fixed
  (`render_shim`, `render_template_shim`, `render_triage_shim`), on both the
  `$INTERP` and `py -3` arms.

  **Already-installed hooks do not update themselves**, and two separate
  commands write them: `aramid hooks install` regenerates the global git
  template (`init.templateDir`, which seeds new clones), and `aramid init`
  regenerates a repo's own `.githooks/`. Both are needed, and nothing gates
  either on a version bump.
- **Third-party GitHub Actions are pinned to commit SHAs.** `actions/checkout`,
  `actions/setup-python` and `gacts/gitleaks` were referenced by mutable major
  tag. CI is part of aramid's enforcement boundary — the dogfood steps are what
  prove the gate works — so a moved tag upstream would change what runs, and
  therefore what gets reported, with no diff in this repository. Readable
  versions stay in trailing comments, and `tests/unit/test_workflow_pinning.py`
  fails if either half regresses.
- **The release workflow names its artifacts instead of globbing `dist/*`**,
  so a stray file in the build directory cannot be published under a release.
  A missing expected artifact now fails the step rather than releasing a subset.
- **The fail-safe handlers say when they swallow something.** Eleven
  `except Exception: continue` guards across the gate and the drain skipped
  bad input silently. Skipping is correct — a malformed ledger record must
  never crash a gate, and a provider whose probe raises must never crash the
  drain — but a silent skip made a corrupt ledger produce output identical to
  a clean run. The highest-stakes one is `llm_gate_findings`, where a skipped
  record is a confirmed critical that never reaches the BLOCK gate. Behaviour
  is unchanged; each site now reports via the new `aramid.diagnostics`, one
  line per loop rather than one per record, and nothing at all on a clean run.
  Named individually where the identity is the message: which provider failed
  to load, which file was dropped from a review packet.
- **`aramid schedule install` can no longer destroy a crontab.** `crontab -l`
  exits non-zero both for a user who has no crontab and for a user whose
  crontab could not be read; the POSIX backend treated every non-zero exit as
  "empty" and then wrote that result back, so a transient read failure
  replaced every unrelated job — backups, certbot, monitoring — with aramid's
  single line. Only the literal "no crontab for" case now reads as empty;
  anything else aborts the install without writing.
- **The scheduled drain survives an interpreter path containing spaces.** cron
  hands the command to a shell, so an unquoted `/opt/my venv/bin/python3` ran
  `/opt/my` and the drain silently never fired.
- **A finding whose path escapes the repository is no longer auto-resolved.**
  `root / file` does not keep you inside `root` — an absolute path discards
  `root` outright and `..` is never normalized away. The check then landed on
  an unrelated path that did not exist, reported the file as departed, and
  silently resolved the finding. Escapes are now treated as "not departed",
  which leaves the finding open.
- **`aramid schedule` works on Linux and macOS**, not only Windows. It was
  Windows-only, so the scheduled red-team drain could not run on the platforms
  most servers use. POSIX installs a single marked crontab line; every unmarked
  line in your crontab is preserved, and re-installing replaces aramid's entry
  rather than adding another. `aramid status` learned to probe the right
  backend, so a successful cron install no longer reports "unknown".
- **The full-history secrets scan honours `.aramid-suppressions.toml`.** It
  applied only the path-level ignore filter, so the one reviewable, committed
  way to record "this history hit is a test fixture" was bypassed on exactly
  the path that produces those findings — leaving the machine-local
  `ledger mark-not-a-secret` as the only remedy. The suppressed count is
  printed, never silently dropped.
- **Analyzer dependencies carry upper bounds.** ruff 0.16.1 widened its default
  rule set and turned all seven CI legs red against a commit that was clean on
  0.15.18. Bounds are set where each project signals breaking change.

### Added

- **Deterministic gate** at `pre-commit` and `pre-push`, running industry
  standard tools — gitleaks (secrets), semgrep (SAST, with a vendored OWASP
  ruleset), ruff (lint + the bandit-derived `S` family), pip-audit /
  cargo-audit (dependency CVEs), eslint, tsc/mypy, clippy, and the project's
  own test suite. The gate makes **zero LLM calls**.
- **Findings ledger** — an append-only event store with fingerprint-stable
  finding ids, a ratchet baseline, and scope-aware resolution.
- **Budgeted red team** — a scheduled drain that spends LLM quota only on the
  small, novel, high-risk slice of commits, with a spend cap and a
  cheap→mid→frontier model ladder.
- **TDD-enforcement gates** — code-without-test detection, surviving-mutant
  findings, mutation-score regression, and red-first proof, each behind its
  own arming flag.
- **Release plumbing** — tag-triggered workflow that builds the wheel, refuses
  a tag that disagrees with `__version__`, asserts the vendored ruleset is
  packaged, smoke-tests the built wheel in a clean virtualenv, and attaches
  the artifacts to a GitHub Release.

### Known limitations

Stated plainly because each one changes how you should deploy this:

- **The findings ledger is machine-local.** `aramid init` adds `.aramid/` to
  `.gitignore`, so `aramid override` decisions and the ratchet baseline do not
  travel between developers or reach CI. The shareable path is a committed
  `.aramid-suppressions.toml`, which BLOCK-tier suppression already requires
  and which the full-history secrets scan now honours — but WARN-tier
  overrides remain local to whoever ran them.
- **Analyzer version bounds reduce drift, they do not eliminate it.** ruff,
  semgrep and pip-audit now carry upper bounds, so a breaking upstream release
  cannot silently change your verdicts. A patch release still can. If you need
  byte-identical results across machines, pin them yourself in a lockfile.
- **`Gate.ALL` is unreachable from the CLI.** `--all` widens the *file* set,
  not the *runner* set; `--gate` accepts only `pre-commit` and `pre-push`.
- **semgrep ships unarmed.** A WARN-only bake is in effect per repo until
  `aramid arm` is run, so semgrep findings report but do not block. The same
  applies to the LLM, mutation, mutation-score and red-proof gates.
- **PyPI publishing is not set up.** Install from a GitHub Release artifact or
  from git; `pip install aramid` does not work.

[Unreleased]: https://github.com/jared0565/aramid/compare/v0.23.1...HEAD
[0.23.1]: https://github.com/jared0565/aramid/releases/tag/v0.23.1
[0.23.0]: https://github.com/jared0565/aramid/releases/tag/v0.23.0
[0.22.0]: https://github.com/jared0565/aramid/releases/tag/v0.22.0
[0.21.9]: https://github.com/jared0565/aramid/releases/tag/v0.21.9
[0.21.8]: https://github.com/jared0565/aramid/releases/tag/v0.21.8
[0.21.7]: https://github.com/jared0565/aramid/releases/tag/v0.21.7
[0.21.6]: https://github.com/jared0565/aramid/releases/tag/v0.21.6
[0.21.5]: https://github.com/jared0565/aramid/releases/tag/v0.21.5
[0.21.4]: https://github.com/jared0565/aramid/releases/tag/v0.21.4
[0.21.3]: https://github.com/jared0565/aramid/releases/tag/v0.21.3
[0.21.2]: https://github.com/jared0565/aramid/releases/tag/v0.21.2
[0.21.1]: https://github.com/jared0565/aramid/releases/tag/v0.21.1
[0.21.0]: https://github.com/jared0565/aramid/releases/tag/v0.21.0
[0.20.24]: https://github.com/jared0565/aramid/releases/tag/v0.20.24
[0.20.23]: https://github.com/jared0565/aramid/releases/tag/v0.20.23
[0.20.22]: https://github.com/jared0565/aramid/releases/tag/v0.20.22
[0.20.21]: https://github.com/jared0565/aramid/releases/tag/v0.20.21
[0.20.20]: https://github.com/jared0565/aramid/releases/tag/v0.20.20
[0.20.19]: https://github.com/jared0565/aramid/releases/tag/v0.20.19
[0.20.18]: https://github.com/jared0565/aramid/releases/tag/v0.20.18
[0.20.17]: https://github.com/jared0565/aramid/releases/tag/v0.20.17
[0.20.16]: https://github.com/jared0565/aramid/releases/tag/v0.20.16
[0.20.15]: https://github.com/jared0565/aramid/releases/tag/v0.20.15
[0.20.14]: https://github.com/jared0565/aramid/releases/tag/v0.20.14
[0.20.13]: https://github.com/jared0565/aramid/releases/tag/v0.20.13
[0.20.12]: https://github.com/jared0565/aramid/releases/tag/v0.20.12
[0.20.11]: https://github.com/jared0565/aramid/releases/tag/v0.20.11
[0.20.10]: https://github.com/jared0565/aramid/releases/tag/v0.20.10
[0.20.9]: https://github.com/jared0565/aramid/releases/tag/v0.20.9
[0.20.8]: https://github.com/jared0565/aramid/releases/tag/v0.20.8
[0.20.7]: https://github.com/jared0565/aramid/releases/tag/v0.20.7
[0.20.6]: https://github.com/jared0565/aramid/releases/tag/v0.20.6
[0.20.5]: https://github.com/jared0565/aramid/releases/tag/v0.20.5
[0.20.4]: https://github.com/jared0565/aramid/releases/tag/v0.20.4
[0.20.3]: https://github.com/jared0565/aramid/releases/tag/v0.20.3
[0.20.2]: https://github.com/jared0565/aramid/releases/tag/v0.20.2
[0.20.1]: https://github.com/jared0565/aramid/releases/tag/v0.20.1
[0.20.0]: https://github.com/jared0565/aramid/releases/tag/v0.20.0
[0.19.5]: https://github.com/jared0565/aramid/releases/tag/v0.19.5
[0.19.4]: https://github.com/jared0565/aramid/releases/tag/v0.19.4
[0.19.3]: https://github.com/jared0565/aramid/releases/tag/v0.19.3
[0.19.2]: https://github.com/jared0565/aramid/releases/tag/v0.19.2
[0.19.1]: https://github.com/jared0565/aramid/releases/tag/v0.19.1
[0.19.0]: https://github.com/jared0565/aramid/releases/tag/v0.19.0
[0.18.0]: https://github.com/jared0565/aramid/releases/tag/v0.18.0
[0.17.11]: https://github.com/jared0565/aramid/releases/tag/v0.17.11
[0.17.10]: https://github.com/jared0565/aramid/releases/tag/v0.17.10
[0.17.9]: https://github.com/jared0565/aramid/releases/tag/v0.17.9
[0.17.8]: https://github.com/jared0565/aramid/releases/tag/v0.17.8
[0.17.7]: https://github.com/jared0565/aramid/releases/tag/v0.17.7
[0.17.6]: https://github.com/jared0565/aramid/releases/tag/v0.17.6
[0.17.5]: https://github.com/jared0565/aramid/releases/tag/v0.17.5
[0.17.4]: https://github.com/jared0565/aramid/releases/tag/v0.17.4
[0.17.3]: https://github.com/jared0565/aramid/releases/tag/v0.17.3
[0.17.2]: https://github.com/jared0565/aramid/releases/tag/v0.17.2
[0.17.1]: https://github.com/jared0565/aramid/releases/tag/v0.17.1
[0.17.0]: https://github.com/jared0565/aramid/releases/tag/v0.17.0
[0.16.1]: https://github.com/jared0565/aramid/releases/tag/v0.16.1
[0.16.0]: https://github.com/jared0565/aramid/releases/tag/v0.16.0
[0.15.0]: https://github.com/jared0565/aramid/releases/tag/v0.15.0
[0.14.0]: https://github.com/jared0565/aramid/releases/tag/v0.14.0
[0.13.0]: https://github.com/jared0565/aramid/releases/tag/v0.13.0
[0.12.0]: https://github.com/jared0565/aramid/releases/tag/v0.12.0
[0.11.0]: https://github.com/jared0565/aramid/releases/tag/v0.11.0
[0.10.0]: https://github.com/jared0565/aramid/releases/tag/v0.10.0
[0.9.0]: https://github.com/jared0565/aramid/releases/tag/v0.9.0
[0.8.1]: https://github.com/jared0565/aramid/releases/tag/v0.8.1
[0.8.0]: https://github.com/jared0565/aramid/releases/tag/v0.8.0
[0.7.2]: https://github.com/jared0565/aramid/releases/tag/v0.7.2
[0.7.1]: https://github.com/jared0565/aramid/releases/tag/v0.7.1
[0.7.0]: https://github.com/jared0565/aramid/releases/tag/v0.7.0
[0.6.1]: https://github.com/jared0565/aramid/releases/tag/v0.6.1
[0.6.0]: https://github.com/jared0565/aramid/releases/tag/v0.6.0
[0.5.1]: https://github.com/jared0565/aramid/releases/tag/v0.5.1
[0.5.0]: https://github.com/jared0565/aramid/releases/tag/v0.5.0
[0.4.1]: https://github.com/jared0565/aramid/releases/tag/v0.4.1
[0.4.0]: https://github.com/jared0565/aramid/releases/tag/v0.4.0
[0.3.1]: https://github.com/jared0565/aramid/releases/tag/v0.3.1
[0.3.0]: https://github.com/jared0565/aramid/releases/tag/v0.3.0
[0.2.0]: https://github.com/jared0565/aramid/releases/tag/v0.2.0
[0.1.0]: https://github.com/jared0565/aramid/releases/tag/v0.1.0
