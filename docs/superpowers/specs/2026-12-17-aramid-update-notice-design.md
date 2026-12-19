# aramid update notice and consented update — design

Date: 2026-12-17. Nothing is built.

Status: reviewed twice (a builder check, then a deep audit by three independent
reviewers, section 17). The operator gave the go for the implementation plan on
2026-12-17 ("we can nnow proceed to the implementation plan"). The audit's
corrections were written into this document after that go, so every call in
section 16 is still the operator's to overturn.

## 1. Intent

Today a release reaches the repos that use aramid only when someone remembers
to promote it on the machine and to re-run `aramid init` in each repo
(`RELEASING.md`, "Promoting a release to the live tool"). The operator wants
aramid to notice a newer release by itself, tell the user, and update only
after the user says yes, without disturbing work that is in progress.

The operator's words (2026-12-17):

- "Make the update automatically recognize upon opening a new session on thet
  repo. We can use MCP to check what vresion is running during mid-session or
  version is always verified when xreating new session of that repo. On both,
  the user must be notified of the update then asked before proceed updating."
- "We have to make sure that the upgrading process does not break any running
  tasks and must recognise whether native or agentic implementation is used."
- On what "native or agentic" means: "When we have a series of tasks, sometimes
  we use several agents to generate the code."
- "before going further, are we considering possible conflicts with other tools
  during the design process and some other possible security issues?"
  (sections 14 and 15).

## 2. Decisions the operator made

| # | Decision | Operator's answer |
|---|---|---|
| 1 | What a "yes" updates | "yes on option a": install the new release for the machine, then re-run `aramid init` in this repo. Other repos are offered their own file refresh when a session opens there. |
| 2 | A new version is noticed while several agents are mid-series | "option A": hold. The user is told at once that a version exists and is held; the update is offered only when no agent is working, no gate is running and the tree is clean. |
| 3 | How strictly the update command insists on a human | "let's do option A": fail closed. The command runs only when it can tell a person is there; anywhere else it refuses. The operator was told the cost: a `!` line typed into a session is refused too. |
| 4 | An aramid from before this release reads a settings file that carries the new session-start hook entry as tampered, and its `doctor` exits 2 (section 11) | "A": accept it, and say in the changelog that machines sharing a repo upgrade together. The other choices offered: also make this release tolerant of entries from future versions; or add no settings entry and check only from the drain and the MCP tool. |
| 5 | Whether the release check is on by default, for every user of the public package | "A": on by default. The README and the changelog say which commands contact the network (the drain, the `aramid_version` tool, the background check) and how to switch it off. The other choice offered: off until someone sets `[update] check = true`. |
| 6 | The session-start hook is already at its 2-second budget in this repo, before this feature adds anything (section 18, item 5) | "A": fix it first, as its own small change before step 1: the hook reads the event log once per run instead of eight times. The blocking hook then has room for the whole file comparison at every session start. The other choice offered: leave it, with only the three cheap comparisons in the blocking hook. |
| 7 | The eighteen calls I added in the two plan audits (section 16, items 19 to 36) | "go" (2026-12-18), in answer to "Do you approve all 18 calls in section 16 (items 19–36) as written, or do you want any changed?". Read as: approved as written. It was said after being told that items 23 and 24 mean `doctor --fix` refuses where the install cannot be locked. It does not cover the exit-code question at the end of section 16, or how the plans are executed. |
| 8 | Exit code 4 (a command refused because aramid was updated as it started) is a new value on the promised exit-code surface. How the changelog records it | "A" (2026-12-18): as `Changed`. By the Compatibility Promise's own wording a new exit code is not among the additions a release may make, and 4 takes one kind of refusal out of what code 3 covers today. The Promise's exit-code row gains 4. The operator was told the cost: the release that carries the lock counts against the API freeze, so 1.0 needs two later releases with no such entry (`RELEASING.md`, "The 1.0 gate"). The other choice offered: `Added`, with a sentence in the Promise allowing new exit codes later. |
| 9 | How the plans are built | "A" (2026-12-18): mixed. The hook plan (two tasks) is built in the session, with one fresh reviewer at the end. Step 1 and the lock plan are built one task at a time by a fresh agent, each task checked by a fresh reviewer before the next starts. The proofs plan needs the operator at the keyboard whichever way. The same answer allowed the start: a feature branch off `main`, this document and the four plans committed to it, then the hook plan's two tasks, one commit each, through the gate. Nothing is pushed. The other choices offered: everything built in the session; a fresh agent and reviewer per task for everything. |

Approach A in section 6 was my stated working choice, not objected to.

## 3. Goals

1. **Recognise.** When a session opens in a repo that uses aramid, the session
   learns whether a newer aramid release exists than the one installed, and
   whether this repo's aramid files are behind the installed tool.
2. **Check mid-session.** An MCP tool reports the version the server is
   running, the version installed, the newest release, the state of this
   repo's files, whether an update can be offered now, and the one next step.
3. **Notify, then ask.** The user is told about the update. Nothing is
   installed and no repo file is rewritten until the user has said yes. The
   yes, and the no, come from the human and not from an agent deciding for
   them, as far as aramid can tell the two apart (section 10).
4. **Do not break running work.** An update never runs while any aramid
   command is working anywhere on the machine. It either completes or leaves
   the previously installed version working.
5. **Recognise how code is being written.** aramid tells apart one session
   writing code directly ("native") from several agents working through a
   series of tasks ("agentic"), says which it found and on what evidence, and
   holds the update while an agentic series is in progress.

## 4. Non-goals

- No silent or scheduled install. Detection is automatic; installing never is.
- One repo's session never rewrites another repo's files.
- No change to a consumer's CI pin of aramid.
- No commit: files refreshed by `aramid init` are left uncommitted.
- No dependency change beyond the exact set named in the question.
- No downgrade, no pre-release, no update of an editable install.
- No network access from any gate, from `aramid status`, or from the MCP
  server's start.

## 5. Anti-goals (it has failed if any of these happens, even if it "works")

- An update leaves aramid half-installed with gates passing.
- The question never reaches a human, or a subagent runs the update.
- Session start gets slower or waits on the network.
- A user who said no is asked again for the same version.
- A gate's verdict comes from a mix of two versions.
- A gate refused because of an update is recorded as a failed or skipped run.

## 6. Approaches

**A. Notice plus an update command, with the yes checked twice (chosen).**
Something other than the blocking session-start hook checks for a release and
keeps a small record; that hook only reads it. A new `aramid update` command
does the work. In a Claude Code session aramid's PreToolUse hook makes the
harness put a permission prompt in front of the user; the command itself
refuses unless it finds either that prompt's approval or a person at a
terminal. A read-only MCP tool answers the mid-session question.

**B. Everything through the MCP server.** The server checks at start and the
update is an MCP tool. Rejected: consent would rest on the MCP tool
permission, which is commonly set to "always allow"; the server would be
replacing itself; sessions without the server get nothing.

**C. The blocking session-start hook asks PyPI itself.** Fewest parts.
Rejected: that hook's contract is under 2 seconds and no network
(`src/aramid/commands/agent_hook.py:54-59`), and every session in every repo
would wait on the network.

A hook alone guarantees nothing: aramid's hook is silent on its own errors,
reads commands on a best-effort basis, exists only in Claude Code, and the
harness lets the call through when a hook times out or crashes (section 8.3).
That is why the command checks for itself (decision 3).

## 7. What exists today (read 2026-12-17 at `eb5ccdf`; each line re-read after the reviews)

**Hooks**

- Session start: `agent_hook._session_start`. Under 2 s, no network. On any
  internal error it prints nothing, with one exception: a pending handover's
  lines still print (`agent_hook.py:12-19`). The block is held to 9,500
  characters (`_SESSION_BUDGET`), and only the handover is ever cut
  (`agent_hook.py:340-346`). The JSON the harness sends on stdin is ignored
  today (`agent_hook.py:8-10`).
- A failure to import aramid at all happens outside that boundary: the
  harness shows a hook error (`commands/doctor.py:1044-1048`).
- PreToolUse: reads only `command` and `tool_name`, acts only on a command it
  recognises as a bypass, denies only where the repo is armed
  (`agent_hook.py:133-158`). Its reader is best effort; commands built by
  shell variables, `eval`, aliases or `python -c` are named misses
  (`agent_bypass.py:14-30, 101-103`). It is matched to `Bash|PowerShell` only
  (`agent_settings.py:38`).
- Only Claude Code has these hooks. The aramid instructions also go into
  `AGENTS.md` for other agent tools (`agent_files.py:22`).

**Why the existing notices are not used.** A notice is shown at most once per
24 hours per repo (`fleet.py:76, 967-981`). Its line prints a stored title
verbatim and invites the reader to acknowledge it (`notices.py:154-156`). The
count of pending notices rides every gate report (`commands/check.py:364`),
and `aramid status` shows only notices that are due (`commands/status.py:654`).
None of that fits "tell every new session until the human answers".

**Commands and processes**

- Every command except the agent hook goes through `cli.main`, which imports
  the whole command tree first, about 315 ms (`__main__.py:3-18`,
  `cli.py:19-48`). The console script is `aramid = aramid.cli:main`.
- A gate is `pipeline.run_gate`. It has three callers outside the tests:
  `cmd_check`, `init._init_one` and `cmd_rebaseline` (code graph, decision
  grade).
- The MCP server imports two modules at start (`mcp.py:55-56`); each tool
  imports its command on first use (for example `mcp_tools.py:147`). Its check
  tool always runs unrecorded (`mcp_tools.py:96-98`).
- Runners' child processes are started detached and can outlive the gate
  (`pipeline.py:703-708`). semgrep is pointed at a rules file inside the
  installed package (`runners/semgrep.py:32, 128`). Only the drain holds its
  children in a kill-on-close job (`drain_job.py:1-19`).
- The drain has an operating-system lock on a file in the store
  (`commands/drain.py:124-136`). A second drain exits 3 with "another drain
  is running" and writes nothing (`drain.py:772-777`).

**Exit codes and records**

- The pre-commit shim passes on exit 2 and 3; the pre-push shim passes on 2;
  the CI-parity shim softens nothing (`hooks.py:116-129`).
- A gate that starts with no importable package fails at import: exit 1,
  blocked. A gate already running that dies inside `cmd_check` (a lazy
  import, or a data file read from the package, `config.py:118-120`) exits 3
  (`check.py:378-385`): the pre-commit tier lets the commit through, and an
  engine-error fleet row is written whose criteria are red
  (`health.py:376-379`), which ends the fleet streak (`fleet.py:472-480`).
- An empty run row starts a skip streak (`health.py:104-112`,
  `check.py:228-235`).

**Updaters today**

- `scripts/promote_live.py`, not in the wheel. It reads the release digest
  through `gh release view` (lines 256-275), installs aramid forced with
  `--no-deps`, then runs a second, plain `pip install <wheel>` that adds
  missing dependencies, with only `PYTHONPATH` removed from the environment
  (113-123, 383-384). It refuses unnamed dependency changes, probes the
  analyzers, and refuses when the drain's lock file exists (373). It does not
  detect a running gate (370-372).
- `aramid doctor --fix` also runs pip: `pip install --upgrade ruff semgrep
  pip-audit`, without `-P` and with no lock (`doctor.py:1089-1099`).

**Per-repo files**

- `doctor` compares the aramid block, the agent hook entries, the MCP entry
  and the git hook shims with the current templates. It does not compare
  `ARAMID.md`, which `init` rewrites on every run (`commands/init.py:534`).
- `aramid init` also re-installs the hook shims with the interpreter that ran
  it (`init.py:541-542`) and runs a full-history secrets scan every time,
  recorded as a run (`init.py:353-372, 425, 556`). `ARAMID.md:356-358`
  already tells readers to re-run `init` after upgrading.

**Interpreters.** A repo's shim runs the interpreter that ran `init`, else
`py -3` (`hooks.py:206-211`). The agent hooks and the MCP entry run `python`
from PATH (`agent_settings.py:33-34`). The scheduled drain runs the
interpreter that ran `schedule install` (`commands/schedule.py:428`).

**The machine store** is `~/.aramid`, moved by `ARAMID_FLEET_DIR`
(`fleet.py:40-51`). `fleet.py` states "No network, ever" (`fleet.py:8-9`). The
README calls the gate "fully offline-capable" (`README.md:7-8`).

**Packaging.** Runtime dependencies are `tomli-w`, `pip-audit`, `ruff` and
`semgrep`; `packaging` is a dev extra only (installed metadata, read
2026-12-17). Releases go to PyPI as `aramid` since 0.2.0 and to a GitHub
release carrying the same files (`RELEASING.md`). The repository is public.
Fleet readiness wants at least two versions inside a streak (`fleet.py:75`),
so updating does not count against it.

**Nothing in the package looks for a newer aramid release.**

## 8. Evidence

### 8.1 Measured: replacing an installed package (throwaway, 2026-12-17)

A toy package of 123 modules in a scratch virtual environment; Windows 11,
CPython 3.14.5, pip 26.1.1. Scripts and raw results are kept outside the repo
(machine-local): `~/.claude/projects/F--Projects-aramid/update-spike-20261217/`.

| Condition during `pip install` of the newer wheel | Trials | Result |
|---|---|---|
| Nothing else touches the package | 3 | Succeeds in about 3.6 s. The package is incomplete on disk for about 140 ms. |
| A process imported it earlier and idles | 3 | Undisturbed. A lazy import after the swap loads the NEW file into the OLD process. `importlib.metadata.version()` read fresh in that process returns the new version. |
| Fresh interpreters keep importing it | 6 | Succeeds. 2 to 4 of about 68 starts per trial fail with an import error. |
| Another process has one package file open | 6 | pip exits 1 with `[WinError 32]` every time and leaves the package broken: neither version imports. A later `--force-reinstall` of the old wheel repaired it, AFTER the file had been released. |
| The package's own console script is running | 1 | Succeeds; the running script finishes on the old code; stash directories named `~...` are left behind. |

What this cannot carry: it is a toy, on one machine, with few trials and no
on-access scanner. The 140 ms figure is not a bound. Repair while the file is
still held was not measured. Section 12 lists what must be measured on the
real wheel before a mechanism is chosen.

### 8.2 Measured: what a session's shell command sees (2026-12-17)

`tty_probe.py`, kept beside the scripts above, run from this Claude Code
session's PowerShell tool and Bash tool on Windows. Both gave the same answer.

| Probe | Result |
|---|---|
| `sys.stdin.isatty()` | **True** (it is the null device) |
| `GetConsoleMode` on standard input | fails: not a console |
| Standard output and error | files, not a console |
| A console window | none |
| Opening `CONIN$` and `CONOUT$` | **succeeds** |
| Reading standard input | end of input at once |
| Environment | `CLAUDECODE`, `CLAUDE_CODE_SESSION_ID`, `CLAUDE_PID` are set |

So `isatty()` cannot tell a person from an agent's command on Windows, and a
command that read its confirmation from the console device would reach the
window the session itself runs in. Not measured: a `!` line, a Git Bash
window, any other agent tool.

### 8.3 From the Claude Code documentation, NOT yet proven by a run

Read 2026-12-17 through a fetch tool that renders each page; the quotes it
returned are close reproductions, not the raw text. Pages:
`code.claude.com/docs/en/hooks`, `/permissions`, `/permission-modes`,
`/sub-agents`, `/mcp`, `/env-vars`.

| Point | What the documentation says |
|---|---|
| PreToolUse decisions | `allow`, `deny`, `ask`, `defer`. "`ask` prompts the user to confirm"; the prompt names the hook's source. |
| Several hooks disagree | Precedence is deny, then defer, then ask, then allow. |
| "ask" in auto mode | Goes to the permission prompt; the classifier does not decide it. |
| "ask" in `dontAsk` | Every call that would prompt is denied. |
| "ask" in `bypassPermissions`, `default`, `acceptEdits`, `plan` | Not documented for hooks. |
| "ask" against a matching allow rule | Not documented. Deny and ask RULES are evaluated whatever the hook returns. |
| "ask" in a `-p` run | A call that would prompt is denied unless something approves it. |
| A hook rewrites the command (`updatedInput`) | Allowed; with "ask" the modified input is shown to the user. |
| A hook times out or crashes | The tool call proceeds. |
| Hook input | `session_id`, `cwd`, `permission_mode`, `tool_use_id`; `agent_id` and `agent_type` inside a subagent or teammate. |
| Environment | `CLAUDE_CODE_SESSION_ID` matches the hook's `session_id` for shell tools and hooks; `CLAUDE_PID` is Claude Code's process id; `CLAUDECODE=1`. |
| Settings hooks inside subagents | Fire the same way as in the main conversation. Teammates: not documented. |
| `SubagentStart` / `SubagentStop` | Exist, with `agent_id`. Forked agents: not documented. |
| `SessionEnd` | Exists; its hooks share 1.5 seconds. |
| `systemMessage` | "Warning message shown to the user." With added context on SessionStart: not documented. |
| Background hooks (`"async": true`) | Command hooks only; SessionStart is allowed; the result reaches Claude on the next turn and is not shown to the user. |
| Hook output cap | 10,000 characters. |
| Edited hook settings | Normally picked up by the file watcher. |
| `!` lines | Whether hooks or permission rules apply: not documented. |
| MCP | A server can be reconnected from `/mcp`. |

**The first step of the build ran the rows it relies on in real sessions on
2026-12-19. The results, the gates the later plans read, and the points where
the harness differs from this table (`dontAsk` among them) are in
`2026-12-17-aramid-update-notice-proofs.md`. Each row still has its stated
fallback.**

## 9. Design

### 9.1 Recognising a newer release

- **What "newer" means.** The highest version on PyPI that (a) is written
  exactly `N.N.N`, (b) is greater than the installed one, (c) is not yanked,
  and (d) whose wheel sha256 on PyPI equals the digest GitHub records for the
  same file on the release of that version. Without (d) a release that exists
  on PyPI alone would be announced in every session, never install, and hide
  the real releases below it. Versions are compared as three integers; no
  parsing library is added.
- **The release check** is its own module. `fleet.py` stays free of network
  code. It runs from:
  1. a background session-start hook (8.3), so a release is looked for every
     time a session opens without that session waiting. Its result reaches
     the session on the next turn;
  2. the scheduled drain, once per run;
  3. the MCP tool and `aramid update`, on demand.
  It does not run from a gate, from `aramid status`, or from the MCP server's
  start.
- **Limits.** One shared minimum interval between checks: an hour for the
  hook and the drain, a minute for the on-demand callers (my calls). Short
  timeouts, and one time limit for a whole check: a timeout on each read
  alone does not bound a slow answer, and neither does a deadline looked at
  between reads (a name lookup, a connection and a handshake each block
  outside it). So the requests run in a thread and the caller stops waiting
  after 15 seconds; a check given up that way is remembered as timed out and
  can never write the record later (my call, plan audit round 2). Requests go
  through the machine's proxy settings, as every other program's do: a
  machine behind a proxy can reach neither host without them, the two hosts'
  certificates are still checked, and a release is offered only when the two
  hosts agree (my call, round 2). A failed check keeps what was known and
  records that it was attempted and why it failed, as one of a fixed list of
  reasons. The interval counts attempts, so a machine that cannot reach PyPI
  does not ask again at every session start. A session hears of a failing
  check only once the record is stale; `aramid status` says why (my call,
  changed in the plan audit: this said "is silent").
- **Off switch.** One setting in the machine config and one environment
  variable turn the automatic checks off; `aramid update` run by hand still
  checks. The variable can only switch them off: a repo can set environment
  variables for its own hooks, and must not be able to switch on what the
  machine's owner switched off. The README says which commands contact the
  network and that a gate never does.
- **The record** is one file in the store: the newest verified version, when
  a check last answered, when one was last attempted, and why the last
  attempt failed if it did. It states the newest release whoever asked, not
  "the newest above my version": two installs on one machine share the store,
  and whether the release is an update is worked out when a line is shown. A
  release whose two digests differ is recorded as a problem and never
  offered. The record is read as untrusted input every time.
- **Fallback if background hooks are not proven:** the blocking hook reads
  the record and, when the record is older than six hours (my call), adds one
  line telling the session to call the MCP tool.

### 9.2 Recognising that this repo's files are behind

Computed locally, per repo: doctor's four existing template comparisons, plus
a new comparison of `ARAMID.md` with what the installed version would write
for the stack and package manager the file itself records (my call, plan
audit round 2). The stack is not detected again: detecting walks the whole
tree when there is no root `pyproject.toml`, which a blocking hook cannot
afford, and it depends on what is on one machine's disk, so two machines
would disagree for ever about the same tracked file. A stale shim in a hooks
directory that another tool moved counts as well (doctor's second shim
probe).
The blocking hook makes the whole comparison at every session start, the hook
shims and `ARAMID.md` included, so a session hears of files that differ
whatever step 0 finds about background hooks. Measured 2026-12-17 with the
installed tool, it costs about 150 ms: 62 to 85 ms of imports, about 1 ms for
`ARAMID.md`, 72 to 82 ms for the shim probe. There is room for it because the
hook is first made to read the ledger's event log once (decision 6). `aramid
status` and the MCP tool make the same comparison. No per-repo cache is kept
(my call, in the plan audit). Only a file that differs from
what the installed tool writes counts. A file that is missing or damaged is
`doctor`'s to report: a line at every session start about a file somebody
removed would never go away.

### 9.3 What the session and the user see

The blocking session-start hook adds at most three lines, at every session
start until the version is installed or declined. They are built apart from
the ledger's lines, so a locked ledger does not cost them, and they count
against the handover's room like every other line. Sketch:

```
aramid: UPDATE AVAILABLE 0.21.10 (installed 0.21.9). Tell the operator; do not update or decline for them.
aramid: run `aramid update` (it changes nothing) and tell them whether it can be installed now or is held.
aramid: this repo's aramid files are behind the installed tool (CLAUDE.md block, pre-push shim).
```

- The hook cannot work out the full hold inside its budget, so it never says
  "can be installed now". The full answer comes from `aramid update` without
  `--confirm`, from `aramid status` (which gets its own line; it does not use
  the notices) and from the MCP tool.
- If `systemMessage` is proven, the first line is also shown to the user
  directly. If not, the user learns of the update only through the session
  relaying it and through `aramid status` (section 10). The output is then
  JSON, and the whole of it is kept within the harness's 10,000 characters
  (JSON writes each quotation mark and line break as two): the handover's
  share shrinks to make room, and if that is not enough the plain block is
  printed and the user-facing line is given up for that session (my call,
  round 2).
- A session is told to call the version tool only where this repo's
  `.mcp.json` registers aramid's server. Elsewhere the same line ends before
  that clause (my call, round 2).
- Every value printed is one aramid validated: a version that matched
  `N.N.N`, a repo name taken from the registry with control characters
  removed and its length capped, a reason from a fixed list. No text from
  PyPI, GitHub or a store file is printed as written.
- Sessions in other agent tools have no session-start line. They see the
  update through `aramid status` and the MCP tool.

### 9.4 Asking: the yes, and the no

- `aramid update` changes nothing. It prints the two versions, the exact set
  of dependency changes (9.7), which other installed packages use each
  changed dependency, whether the update is held and on what evidence (9.6),
  and the exact line that would perform it.
- `aramid update --confirm <version>` performs it. **It fails closed**
  (decision 3): it runs only on one of two proofs.

**Proof 1: a person at a terminal.** All of:
- standard input and standard output are both a real console. On Windows that
  is `GetConsoleMode` succeeding on both standard handles, never `isatty()`
  (8.2); elsewhere both are a tty;
- no known agent tool is found in the environment (`CLAUDECODE` and the
  markers of each agent tool the plan names, measured in step 0);
- the person types the new version number when asked. A flag cannot stand in
  for the typing.

**Proof 2: the harness permission prompt** (Claude Code, if step 0 proves it).
- aramid's PreToolUse hook recognises one spelling only: the exact line that
  `aramid update` printed.
- It answers "ask" only in the main session (no `agent_id`) and only in a
  permission mode where step 0 has shown that a prompt appears. Everywhere
  else, including inside a subagent, it answers "deny" and says why.
- When it answers "ask", it records an approval in the store bound to: the
  session id, the repo, the command, the version and its wheel sha256, the
  exact dependency set, and any `--despite` reasons.
- The command runs only if it finds an approval that matches all of those,
  recomputed at that moment, for its own `CLAUDE_CODE_SESSION_ID`. An
  approval is used once.
- **A refused prompt must not leave anything usable.** The acceptance test,
  in a real session: after the user refuses, the same session cannot
  complete the update by a rephrased command, a script file or another tool.
  Mechanisms open to the builder: the approval is void on that session's next
  hook call; the hook adds a one-time code to the command the user is shown,
  and the store keeps only its hash. An approval also lapses after ten
  minutes (my call: time to read the question).
- **If the test cannot be passed, or an allow rule turns out to beat "ask",
  proof 2 does not ship** and every update is confirmed at a terminal.

Anywhere else the command refuses, changes nothing, and prints the line to
run in a terminal. That includes a `!` line.

**The no is the human's too.** `aramid update --decline <version>` takes the
same two proofs. After it, the session-start lines stop for that version in
every repo; `aramid status` and the MCP tool still show it, marked declined.

**Re-running `aramid init`** in a repo that is already onboarded gets the
permission prompt in a Claude Code session, and a denial inside a subagent
(my call; it reverses an earlier one, see section 17). `init` itself is not
made to fail closed: terminals, scripts and first onboarding work as today.

**No MCP tool installs, declines or re-runs `init`.**

### 9.5 Not breaking running work: one lock

**One operating-system lock, tied to the install being replaced**, not to
the store (the store can be moved). On Linux and macOS it is taken on the
directory that holds the package; on Windows on a lock file in that
directory. Measured 2026-12-17: on Linux a lock file can be deleted while it
is held, and the next process then locks a new file and is excluded by
nobody, while a lock on the directory has no file to delete; on Windows a
held lock file cannot be deleted or renamed. Where the lock lives never
depends on the package's metadata directory, which a replacement removes and
writes again.

- Every aramid command except the agent hook holds it **shared** for its
  whole run. It is taken in the command-line entry, before the config or the
  ledger is read, and by each MCP tool call for the length of that call.
- Having taken it, the process checks that the version installed now is the
  version it loaded. If not, it stops with "aramid was updated, run this
  again". The check needs no lock, so it is made even where the lock could
  not be taken.
- The update, and every other pip run aramid makes (`doctor --fix`
  included), holds it **exclusive**. If it cannot have it at once, it
  refuses. If it cannot open or take the lock at all, it also refuses: the
  shared side may carry on through lock trouble only because the exclusive
  side never runs without the lock.
- The operating system releases the lock when a process ends, so there is no
  stale lock to clean up and a planted file locks nothing.

**What a refused command does** (a gate, a drain, anything):
- it returns before the ledger is opened and writes no ledger event and no
  fleet row;
- its exit code is neither 2 nor 3, so the pre-commit and pre-push tiers
  treat it as a failure, and the MCP server reports it as "updated,
  reconnect", not as findings. The code is 4. It is a new value on a surface
  the user guide promises (codes 0 to 3), and the changelog records it as
  `Changed` (decision 8). The post-commit tier always exits 0, so a triage
  refused there is silent;
- a drain gets the same refusal and exit code, and the next scheduled one
  runs as usual (my call: one missed drain is harmless).

**Processes the lock cannot cover**, and what stands in for it:
- A replacement by anything that takes no lock: a plain `pip install -U
  aramid`, pipx, uv, conda. Until step 3 ships that is how every other repo's
  user updates. Commands running during it are not protected. One that starts
  after it finds a new version and stops (found in plan audit round 2: the
  step 2 plan's goal claimed more than it delivers, and now says this).
- An install that cannot be locked (on Windows, a directory the user cannot
  write; a file system without locks): the shared side carries on, and the
  exclusive side refuses every time. `doctor --fix` works there today and
  will not (the cost of calls 23 and 24 in section 16).
- Processes from before this feature, and detached children still reading
  files from the package: before it starts, the update looks at the running
  processes for any aramid command, or an analyzer aramid started. It names
  them and refuses, except idle MCP servers, which it lists as needing a
  reconnect.
- A process that starts in the middle of the switch: the switch is built so
  that such a process finds the old package, the new one, or none (9.7).
- The agent hooks: they are not lock-aware, for speed. One may fail once
  during a switch (section 10).

**A registry in the store, for information only.** Each lock holder writes
who it is: process id, start time where the platform gives one, command,
repo, worker id (`CLAUDE_CODE_SESSION_ID` when present), started and
finished. Entries are kept for the activity window in 9.6, then pruned. The
registry explains a refusal and feeds 9.6. It is never the guard: anything
can write to it. Each entry also names the install it belongs to and whether
it holds the lock shared or exclusive, so a refusal can name who is updating
and a command of another install is not named as a blocker. Step 2 records
no start time: until step 3 looks at running processes, an unfinished entry
stops counting after 24 hours.

### 9.6 Holding for work in progress: native or agentic

Past the lock, the update is **held** while implementation work looks to be
in progress anywhere on the machine, because the install is shared. aramid
cannot know when a series of tasks ends. It uses three signals, shows the
evidence in the question, and lets the human set a named reason aside.

- **Subagents alive**, in any session, the asking one included. Counted by
  `SubagentStart` and `SubagentStop` hooks if step 0 proves them. A marker
  whose Claude Code process (`CLAUDE_PID`) is gone is ignored, and so is one
  older than 24 hours.
- **Another worker's activity in the last 30 minutes** (my call;
  configurable): a registry entry or a subagent marker. For a session with a
  worker id, anything with a different id, or none, is another worker's. For
  a terminal, which has no id, entries without an id are its own and entries
  with one are another worker's.
- **A linked git worktree of a registered repo with uncommitted changes**,
  leaving out the worktrees aramid makes for itself.

| What aramid finds | Label | Tool install | This repo's file refresh |
|---|---|---|---|
| None of the three | native | offered | offered if this repo's tree is clean |
| None of the three; this repo's tree has uncommitted changes | native | offered | held until clean, then offered |
| The asker's own gate runs or finished subagents, nothing else | native | offered | as the two rows above |
| A session is open in another repo, with no activity in the window | native | offered | as above |
| Another worker's activity in another repo | work elsewhere | held | held |
| Subagents alive anywhere | agentic | held | held |
| Another worker's activity in this repo, or a linked worktree with uncommitted changes | agentic | held | held |

- "Clean" leaves out aramid's own managed files, so one refresh does not hold
  the next.
- `aramid update --confirm <version> --despite <reason>` sets one named
  reason aside. It takes the same proof as any update. The lock in 9.5 can
  never be set aside.
- **Departure from decision 2, for the operator to check (my call):** the
  operator's words make a clean tree a condition for offering the update. I
  apply it to the file refresh, which is the part that touches the tree. The
  tool install does not wait for it, because one repo's uncommitted work is
  not broken by a new version of the tool.
- **Fallback if subagent events are not proven:** only the second and third
  signals remain. A single session driving subagents without worktrees then
  reads as native, and the shipped document says so.

### 9.7 The update itself

**Order.**
1. Fetch both digests fresh and compare (section 15, item 1). Never trust a
   hash from the record.
2. Work out the exact dependency set and compare it with the question that
   was answered.
3. Take the exclusive lock; look at the running processes (9.5).
4. Stage the new version; switch; verify from a fresh interpreter.
5. Release the lock.
6. Run `aramid init` for this repo in a fresh process on the new version, if
   the tree is clean (9.6). It is an ordinary command: it includes the
   full-history scan and takes the shared lock.
7. Print what changed, which files `init` rewrote and that they are
   uncommitted, and that open sessions must reconnect the aramid server
   (`/mcp`) or restart. Append one line to an update log in the store: when,
   from and to, who asked, any `--despite`, the dependency changes, the
   outcome. `aramid status` shows the last one.

**The invariant for aramid's own files.** For every failure the update
process survives, either the new version is installed and verified, or the
previously installed version still works. The old files are moved aside, not
deleted, until the new ones are verified. If the process is killed in the
middle of the switch, the outcome must be "aramid does not start" (every gate
blocks), never a mix, and one documented pip command repairs it.

The mechanism is the builder's, chosen after the measurements in section 12.
The acceptance tests are fixed, on real processes:

- a file held open by another process, in the package, in the metadata
  directory and the console script in turn: the command exits non-zero and
  the old version still imports and runs, while the file is still held;
- a failure injected partway through: the same;
- interpreters started continuously across a switch: each one runs the old
  version, runs the new version, or fails with a code that is neither 0, 2
  nor 3;
- on success: a clean interpreter reports the new version, the analyzers the
  old install could run still run, `pip check` has gained no conflict, and
  pip can still show, upgrade and uninstall aramid;
- nothing is left behind after success or failure: no stash directories, no
  orphaned launcher;
- the process doing the switch imports everything it needs first, or runs
  from a copy outside the package, and every later step runs in a fresh
  interpreter.

**Dependency changes** (only when the new release needs a different version
of something, as 0.21.9 did for semgrep).
- The set comes from a pip dry run with a report: each package, its old and
  new version, and the sha256 of the file pip would install.
- That exact set is what the user is asked about, what the approval records,
  and what is installed: from PyPI only, isolated from the user's pip
  configuration and environment, binary wheels only, each file pinned by
  hash, with no dependency resolution at install time. `promote_live.py`'s
  second, plain install is not carried over.
- The files of the versions being replaced are fetched and checked first, so
  they can be put back.
- **The guarantee here is weaker and is stated as such:** a dependency that
  cannot be replaced because a running program holds it is restored if
  possible; if not, aramid names the broken package and the command that
  repairs it, and gates block in the meantime (a degraded blocking tool
  already fails the gate, `hooks.py:119-127`).

**Which Python and which installer.** The update applies to the interpreter
that runs it and says which one. It stops, changing nothing, when:
- this repo's shim, PATH's `python` or the scheduled drain use a different
  interpreter (my call for the first version). Other repos' shims that do are
  listed as untouched;
- aramid was not installed by pip, pip is not available, the environment is
  externally managed, the install is editable, or the location is not
  writable. It then prints the command for the tool that manages that
  install.

### 9.8 After an update

- Commands start on the new version.
- An MCP server keeps the old code. Each of its tool calls takes the shared
  lock and compares versions (9.5); on a difference it answers only "aramid
  was updated to X; reconnect this server from `/mcp`, or restart the
  session". The version tool takes the lock as well, and in the middle of a
  replacement it answers "being updated; try again" like every other tool:
  the metadata directory is gone then, and a tool that read that as "no
  installed version" would go on to import from a half-written package
  (round 2). Only the version comparison is left to the tool itself. When
  the server's version differs from the installed one, it answers with the
  two versions and "reconnect" and does nothing else, not even looking for
  the repo: a module the old server loaded at that moment would be the new
  one. Where no lock applies, metadata that was there when the server
  started and is gone now is answered as "being updated".
- A server started before this feature has no such check; the update names
  those in its summary.

### 9.9 The MCP tool

`aramid_version`, read-only. It returns: running, installed, newest (checked
now, or the record's value with its age when the check fails or is switched
off), this repo's files (current, or the list that is behind), the label and
evidence from 9.6, and one next step: nothing to do; ask the operator; ask
the operator before re-running `aramid init`; wait for the named work;
reconnect. Outside an onboarded repo it still answers, without the files
comparison (round 2).

### 9.10 This repo's own release flow

- The logic lives once, in the package. `scripts/promote_live.py` keeps its
  place in `RELEASING.md` and calls it from the checkout.
- It follows the same human rule, so promotion is no longer a `!` line (my
  call). In a session it goes through the permission prompt; otherwise it is
  typed in a terminal.
- After a release is on PyPI, a yes in any repo performs the promotion. When
  the registry holds aramid's own source repo, the command ends by naming the
  `RELEASING.md` step that follows a promotion.

## 10. What it cannot do

Stated plainly, because "fail closed" could be read as more than it is.

- **It stops an over-eager agent, not a deliberate one.** Everything in the
  store can be written by any program running as the user, an approval
  included. A program can also drive a console. The checks refuse everything
  that is not recognisably a person or the user's own prompt; they are not
  proof that a person is there.
- **An agent tool aramid does not know, with a terminal it can type into,
  passes proof 1.** Known tools are refused by their environment markers.
- **Forged store files** can hold an update, hide the session-start lines, or
  show a false "nothing newer". They cannot install anything: an install
  needs both digests fetched fresh.
- **Both digests have one root.** The same maintainer account and the same
  workflow publish to PyPI and to GitHub. The rule stops a file that exists
  on one of them only. It does not stop a compromised account or build.
- **The hold is a judgement.** A series that pauses for longer than the
  window looks finished. The question shows what was seen and when.
- **Hooks during a switch.** A hook in another session may fail once in the
  seconds of a switch, and a session that starts in those seconds may show a
  hook error. The harness lets the tool call proceed.
- **The first release with this feature cannot announce itself**, and MCP
  servers started before it have no version check.
- **Notification depends on the session relaying it** unless `systemMessage`
  is proven. `aramid status` always shows it.
- **Other agent tools** get no session-start line and no subagent signal.

## 11. Constraints the builder must hold

- The blocking session-start hook stays under 2 seconds and offline; its
  output stays within 9,500 characters. Measured in the plan audit: in this
  repo the hook as shipped already takes 1.8 to 2.25 seconds. It is first
  made to read the event log once (decision 6; measured, its body falls from
  about 1.7 to about 0.75 seconds). Step 1 may then add no more than 250 ms.
- No network from a gate, from `aramid status`, from `fleet.py` or from the
  MCP server's start. No new runtime dependency: the standard library only.
- Taking the lock costs a command well under a millisecond (measured: about
  350 microseconds on Windows, 8 on Linux) and never fails one for a reason
  of its own: trouble taking the shared lock means carry on. That is safe
  only because the exclusive side refuses to run when it cannot take the
  lock.
- CI's latent-mutant ratchet counts every statement of a new module that the
  unit suite does not execute on Linux. Platform-specific code therefore
  sits behind seams that fakes can drive, and tests with real processes are
  in addition to unit tests, never instead of them.
- A new subcommand and a new MCP tool each move pinned surfaces (the CLI
  surface tests and the knowledge-base section listing commands).
- New hook entries reach a repo only when `aramid init` is re-run there.
  Until then that repo has no background check and no subagent signal.
- A settings file that carries a new hook entry reads as tampered to an
  aramid from before that entry, and that aramid's `doctor` exits 2
  (`agent_settings.py:159, 310-314`; `doctor.py:1701-1710`). The hook
  template has not changed since it was written, so this is the first time
  it matters. It affects a repo shared with a machine on an older aramid.
  Found in the plan audit; accepted by the operator (decision 4): nothing is
  built to soften it, and the changelog says that machines sharing a repo
  upgrade together.
- Tests use real processes for the lock, the switch and the held-file cases;
  a patched function cannot reach a child process. They run in scratch
  environments with the store isolated, and never touch the machine's
  install. The slow ones are few and bounded: the push gate runs the suite.
- Every user-facing line is rendered and read before it ships.

## 12. Build order

Each step can be released by itself.

- **Step 0: proofs, before any product code.**
  - In a scratch repo with a real Claude Code session: every row of 8.3 the
    design relies on. In particular: "ask" in each permission mode; "ask"
    against an allow rule and beside a second hook; the refused-prompt test
    of 9.4; subagent events for each kind of subagent; `systemMessage` at
    session start; a background session-start hook; whether hooks fire for a
    `!` line.
  - The terminal probe from a `!` line, a Git Bash window and each agent tool
    the plan names.
  - On the real wheel in a scratch copy of the real layout: exit codes of
    gates started across a switch; a held file in the package, the metadata
    directory and the console script; a dependency whose native program is
    running; a rename with an open handle; restoring while the file is held.
  - That the release digest can be read from GitHub without a login.
- **Before step 1: the session-start hook reads the event log once.** A fix
  to the tool as it ships (section 18, item 5; decision 6), with its own
  plan. It needs nothing from step 0 and can be built first.
- **Step 1: recognise and tell.** The release check, the record, the session
  lines, the `status` line, the MCP tool, the off switch. No new command and
  nothing installs. Until step 3 ships, the first session line ends "do not
  update for them" and the line naming `aramid update` is not printed. The
  decline needs the human check, so it ships with step 3.
- **Step 2: the lock.** The shared lock and version check in every command,
  the registry, the refusal path. `promote_live.py` and `doctor --fix` take
  the exclusive lock. This protects a promotion done by hand as soon as it
  ships.
- **Step 3: the update command.** Consent, the decline, the hold, the switch,
  dependency changes, the `init` step, the log. Its plan is written after
  step 0's results are recorded, because its mechanisms depend on them.

Plans: `docs/superpowers/plans/2026-12-17-update-notice-0-proofs.md`,
`...-1-recognise-and-tell.md`, `...-2-install-lock.md`, and
`docs/superpowers/plans/2026-12-17-session-hook-reads-the-log-once.md`. Results of step 0:
`docs/superpowers/specs/2026-12-17-aramid-update-notice-proofs.md`.

## 13. Left to the builder

- The mechanism behind the invariant in 9.7, after step 0's measurements.
- How the lock is taken on each platform, and where its file lives when the
  install location is not writable.
- How running processes are looked at on each platform.
- The mechanism that makes a refused prompt leave nothing usable (9.4).
- The exact wording of every line, within the sketches.
- Whether per-repo staleness is computed in the hook or read from a cache.
- The layout of the record, the registry, the markers and the log.
- The exit code for "updated, run this again", within 9.5.
- Linux and macOS behaviour of the switch, measured.

## 14. Conflicts with other tools

Each row is a requirement on the build. "Checked" means read or measured in
this repo on 2026-12-17; everything else is proven in step 0.

| # | Other tool or surface | The conflict | What the build must do |
|---|---|---|---|
| 1 | graphite's hook | Both tools' PreToolUse hooks fire on every shell call (checked: this repo's `.claude/settings.json`). | Documented precedence puts "ask" above "allow" (8.3). Proven with a second hook present. |
| 2 | The user's permission rules and mode | The user's default mode is `auto` (checked). An allow rule against "ask", and most modes, are undocumented. | The hook asks only in modes proven to prompt and denies elsewhere. If an allow rule beats "ask", proof 2 does not ship. |
| 3 | Everything else in the same Python environment | aramid, graphite and their dependencies share one `site-packages`. On 2026-10-02 a promotion broke semgrep machine-wide by re-resolving dependencies. | 9.7: an exact, hash-pinned set and nothing else. `pip check` gains no conflict. The question names the other packages that use each changed dependency. |
| 4 | Another pip, and `doctor --fix` | Two pip runs in one environment can corrupt it. `doctor --fix` runs pip with no lock and without `-P` (checked). | Every pip run aramid makes holds the exclusive lock and is launched with `-P`. Refuse while another pip process runs for this interpreter. |
| 5 | The user's pip configuration | `pip.conf` and `PIP_*` can add indexes. | pip runs isolated from both; PyPI only. |
| 6 | Other installers | pipx, uv, conda and system-managed Pythons each own their installs. | Refuse and print that tool's command (9.7). |
| 7 | aramid's own worktrees | Mutation, fuzz and red-proof runs create linked worktrees in the temp directory, and a killed run leaves one registered (`leftovers.py`). | These never count as agentic work. |
| 8 | aramid's own reviewer sessions | The drain launches `claude -p` and codex as reviewers. | Nothing to change, pinned by a test: the Claude reviewer runs with no tools, no settings file and no MCP (checked: `providers/claude_cli.py:41`). |
| 9 | Other session-start hooks | graphite, the handover loader and plugins all add text. | At most three lines; no dependence on order. |
| 10 | Agent tools with a terminal | aramid's instructions reach them through `AGENTS.md` with no hook (checked), and some give the agent a terminal it can type into. | Proof 1 refuses when a known agent tool's marker is present; each is measured in step 0. |
| 11 | Git Bash windows | A native Python there may not see a console even with a person typing. | Measured in step 0. If so, the refusal says to use PowerShell, Windows Terminal or cmd. |
| 12 | This machine's release flow | 9.10. | 9.10. |
| 13 | Editors, antivirus, indexers | Any of them can hold a package file open (8.1). | The invariant in 9.7. |
| 14 | Fleet readiness | A refused gate must not look like a red or skipped run (section 7). | 9.5: no ledger event, no fleet row. |
| 15 | Consumers' CI pins, Dependabot | Out of scope (section 4). | Nothing. |

## 15. Security

1. **What the update trusts.** The wheel's sha256 must match both PyPI's
   digest and the GitHub release's digest for that version, fetched at the
   moment of the update. If either cannot be read, refuse. A download
   address is built from constants in the code; where an index supplies one,
   it is used only if it is https on a fixed list of hosts. Section 10 says
   what this does not stop.
2. **Nothing an outsider wrote is shown as written**, to an agent or in the
   prompt (9.3). This covers network answers and every file in the store.
3. **The store is not trusted.** The record, the registry, the markers and
   the log are read as untrusted input. None of them is a guard: the lock is
   the operating system's, the digests are fetched fresh, and the approval is
   recomputed against the live state.
4. **Never a downgrade, a pre-release or a yanked release.**
5. **How pip is launched.** By the running interpreter with `-P`, from a
   working directory that is not a repo root, isolated from the user's pip
   configuration and environment, binary wheels only, every file pinned by
   hash.
6. **Consent.** 9.4, with its limits in section 10.
7. **An impostor notice.** Anything can print a line that looks like
   aramid's. The real line names only `aramid update`, which changes nothing
   by itself, and `ARAMID.md` will say that an aramid update is never done
   with pip directly.
8. **No elevation.**
9. **Egress and privacy.** New requests: one to PyPI per check, limited as in
   9.1; at an update, PyPI's file host, GitHub's API without a login, and any
   dependency files. Each carries the package name and a generic client name,
   nothing about the user or the repo. The off switch stops the automatic
   ones.
10. **Each failure has a stated direction.** Detection fails without
    disturbing a session: a failed check is remembered and `aramid status`
    shows it. The update, the decline and a command that meets an update
    fail closed. Trouble taking the shared lock fails open; trouble taking
    the exclusive lock fails closed.

## 16. My calls, for the operator to check

**Calls that depart from your words or change your routine**

1. A clean tree is required for this repo's file refresh, not for the tool
   install (9.6).
2. A release is looked for live at every session start by a background hook,
   and the session hears on its next turn. If that cannot be proven, the
   session start reads a record and says when it is stale (9.1).
3. `scripts/promote_live.py` follows the same human rule, so promotion is no
   longer a `!` line (9.10).
4. Re-running `aramid init` in an onboarded repo gets the permission prompt
   in a Claude Code session (9.4).
5. Declining takes the same human check as updating (9.4).

**The rest**

6. A decline silences that version in every repo; `status` still shows it.
7. Dependency changes are an exact, hash-pinned set; the yes covers exactly
   that set (9.7).
8. Refreshed files are left uncommitted.
9. Work in any registered repo holds the update (9.6).
10. Thirty minutes without another worker's activity counts as quiet (9.6).
11. A human may set a named hold reason aside; never the lock.
12. A command that meets an update stops with "run this again"; a drain that
    does is simply missed (9.5).
13. One interpreter per machine is the supported shape (9.7).
14. An approval lapses after ten minutes (9.4).
15. Check intervals: an hour automatic, a minute on demand; a record older
    than six hours is called stale (9.1).
16. The update state is not a fleet notice (section 7).
17. The build order in section 12, with proofs before product code.
18. Everything in sections 14 and 15.

**Added in the plan audit** (items 19 to 36 approved by the operator on
2026-12-18, decision 7)

19. A failed check is remembered, with a reason from a fixed list, and
    `aramid status` shows it. This document first said a failed check "is
    silent" (9.1).
20. The record states the newest verified release whoever asked (9.1).
21. The environment variable can only switch the check off (9.1).
22. Only a file that differs counts as behind; a missing or damaged one is
    left to `doctor`. No per-repo cache (9.2). (The "no cache" half is now
    the operator's decision 6, not a call of mine.)
23. The lock is on the directory on Linux and macOS and on a file on
    Windows, and the exclusive side refuses when it cannot take it (9.5).
24. `doctor --fix` that is refused the lock exits 3 when nothing else is
    wrong (step 2 plan, Task 6).
25. The registry records no start time until step 3 (9.5).
26. A command's first 0.4 seconds, while it imports, are outside the lock; a
    replacement that begins then is caught before the command does any work
    (step 2 plan, "What this step does not cover").

**Added in plan audit round 2 (2026-12-18)**

27. A whole release check is given up after 15 seconds and remembered as
    timed out (9.1).
28. The release check goes through the machine's proxy settings (9.1).
29. `ARAMID.md` is compared with the text for the stack the file itself
    records, not for a stack detected again (9.2).
30. The new text in `ARAMID.md` is a section of its own. The section "aramid
    is a tool, not an agent" is left word for word as it is: a test pins it
    on the operator's mandate of 2026-10-04.
31. A session is told to call the version tool only where this repo's
    `.mcp.json` registers aramid's server (9.3).
32. The version tool takes the lock like every other tool, answers "being
    updated" in the middle of a replacement, and answers outside an onboarded
    repo too (9.8, 9.9).
33. When the list of running processes cannot be had, every listed process
    counts as alive: naming one that has gone costs a wrong line, and calling
    a live one gone hides what is in the way (step 2 plan, Task 4).
34. The hook's JSON output is kept within 10,000 characters; when it cannot
    be, the plain block is printed and the line shown to the user is given up
    for that session (9.3).
35. The lock code imports only the standard library and four small aramid
    modules, so the three names it needs from `fleet.py` move to a small
    module that `fleet.py` imports back (step 2 plan, Task 4). The MCP server
    and the promotion script load the lock code at their start; through
    `fleet` that was 45 more modules, measured.
36. The step 2 plan's goal says what it delivers: it protects against a
    replacement made by the promotion script or `doctor --fix`, not against a
    plain `pip install -U` (9.5).

**Was open, now decided**

- Exit code 4 is a new value on the promised exit-code surface. The
  changelog records it as `Changed` (operator, 2026-12-18, decision 8). (9.5)

## 17. Review record

**Builder check (2026-12-17).** A reviewer with no part in the conversation
read the first draft as a builder. Six questions and two wrong statements
about the code. One question went to the operator (decision 3).

**Deep audit (2026-12-17), at the operator's request.** Three independent
reviewers, plus my own pass. Every cited line was re-read before this
document was changed.

- *Security review.* A refused prompt left a usable approval, bound only to a
  version (fixed in 9.4). An agent tool with a terminal passes the terminal
  proof (9.4, section 10). A release on PyPI alone would be announced and
  would hide real ones (9.1). My reason for leaving `init` unprompted was
  false: it also rewrites the hook shims, which `git diff` does not show
  (reversed in 9.4). An agent could give the "no" (9.4). Store text reached
  the agent (9.3, section 15). Egress had no limits or off switch (9.1).
- *Running-work review.* A lock file checked by the package being replaced
  protects nothing in the middle of a switch; an operating-system lock held
  by every command does (9.5). Gates were not the only long-running work.
  `doctor --fix` is a second pip writer. A refusal placed inside the gate
  would have written a red fleet row and ended the streak (9.5). Two rows of
  the hold table could not be computed without a worker id (9.6). The
  rollback claim leaned on a measurement taken after the file was released
  (8.1, 9.7). The update process runs code from the package it replaces
  (9.7).
- *Documentation check.* Section 8.3.
- *My own pass.* `isatty()` is true for an agent's command on Windows (8.2).
  The existing notices are throttled to once a day and invite an
  acknowledgement (section 7). `init` runs a full-history scan every time.
  The README's offline promise. My departure from decision 2 (9.6).

**Plan audit (2026-12-17), at the operator's request.** One independent
reviewer per plan, my own pass, and three lock experiments run twice (Windows
and Linux). Every line a reviewer cited was re-read before a plan was
changed. All three plans were rewritten.

- *Step 0.* Its evidence was a model's own report of what it saw; it is now
  the kit's records and the session transcript. Each proof has a control that
  must fire. Added: the rewritten command is the one that runs, a deny inside
  a subagent, a large context arriving whole, and the two origins' wheel
  bytes compared.
- *Step 1.* Its tests could not fail in several places (a fake that raises
  inside code that swallows exceptions). Hand-built test repos read every
  surface as absent, which the first draft counted as behind, so a line would
  have appeared in every existing hook test. A failed check was never
  remembered, so an offline machine asked again at every session start. A
  socket timeout did not bound a check. The record was relative to whoever
  wrote it. The version tool could load new code into an old server. CI's
  ratchet, and the pinned config-key and `ARAMID.md` surfaces, were not
  accounted for.
- *Step 2.* The lock's location depended on the metadata directory, which a
  replacement removes, so the guard switched itself off in mid-replacement.
  The exclusive side had no stated failure direction. A lock error that was
  not a conflict could have read as "being updated" for ever. An environment
  variable could move or disable the lock. The promotion script would have
  imported the lock code from the package it replaces, and released the lock
  before its checks. A test probed with the exclusive lock while a child was
  about to take the shared one. On Linux a lock file can be deleted while
  held (measured), so the lock moved to the directory.
- *A statement of mine that was wrong, and corrected before it reached a
  plan:* that the suite would read this machine's installed version. It reads
  the checkout's own metadata.

**Plan audit round 2 (2026-12-18), at the operator's request ("perform an
audit pass first").** One fresh reviewer per plan, four in all, none of whom
had seen the conversation. Every line a reviewer cited was re-read before a
plan was changed, and what could be run was run. All four plans were changed.

- *The hook plan (reads the log once).* Its tests were wrong in a way that
  running them showed: the count of reads included the reads made while the
  test repo was being set up. It would have shipped a fault: a compaction
  inside a read-once block worked from the held events and deleted an item
  another writer had queued in between (reproduced, then fixed by having
  compaction read the log itself). Nothing caught a hold that was never
  dropped. Run in a throwaway copy of the repo: the plan's two test files as
  written, each failing before the change and passing after; ten deliberate
  faults, each caught by the test meant for it; 757 and 133 existing tests
  against the change, all passing; and the real change timed (section 18,
  item 5).
- *Step 0.* The kit's self-test wrote into the proof log, so one proof would
  have failed falsely. Two proofs had controls that could not fail. Hook
  calls that ran at the same moment could lose each other's records (now one
  file per call). The rewritten command replaced the whole tool input with
  one field. Nothing handled the trust dialog, and nothing put the machine
  back afterwards.
- *Step 1.* A 30-second timer that ends the process was never cancelled: run
  in the test process it would have stopped the whole test run half a minute
  later, reporting success. The 15-second limit on a check was not real (the
  read it relied on waits for a full buffer, and a connection blocks outside
  it). Detecting the stack inside the blocking hook could walk a whole tree
  and made the answer depend on the machine. The rule "the hook does not
  import `urllib`" could not be met: `doctor.py` imports it. The version tool
  imported a module before comparing versions. Four pinned surfaces were not
  named, one of them the operator's own tool-only wording, which the plan had
  told the builder to reword.
- *Step 2.* One test would have run a real drain of this repo, in the red
  run the plan itself orders, taking the machine's drain lock. The version
  tool was left outside the lock. The lock code pulled 45 modules into the
  MCP server's start (measured). The goal claimed protection the step does
  not give (a plain `pip install -U`). The unlock could raise three kinds of
  error where one was caught (measured on Windows and Linux). The promotion
  tests were prose, written for a helper that cannot observe the order.
- *Read, not run:* the Claude Code hooks documentation (fetched 2026-12-18),
  and the reviewer's measurement that a response's `read(n)` waits for all n
  bytes where `read1(n)` does not.
- *Mine, and wrong:* the hook plan's read-count tests and its compaction
  fault, above; "three git processes", which was this repo's state and not
  the hook's rule; in step 1, the uncancelled timer and the unreal time
  limit; in step 2, the drain test and the line that said a same-version
  reinstall is already refused (the promotion script reinstalls one).
- *Suspected and cleared:* that the step 2 doctor test expected the wrong
  exit code with a tool still missing after the fix. Run against the source:
  it returns 0 on both of its final paths, as the test says.

Statements about the code that were wrong and are corrected in section 7:
"no output on any error"; "a gate that dies on a half-replaced package lets
the commit through" (true only for a gate already running); "installs with
`--no-deps`" (a plain install follows); "the only updater"; and that
`ARAMID.md` already says how an update is done.

## 18. Found on the way, in the tool as it ships today

Not part of this feature. Read, not exploited.

1. The release workflow installs its build tool unpinned
   (`.github/workflows/release.yml:139`). A tampered build tool would reach
   both PyPI and the GitHub release.
2. A notice's stored title is printed verbatim into every session's opening
   context (`notices.py:154-156`), and any program running as the user can
   append a notice to the store.
3. `aramid doctor --fix` launches pip without `-P` (`doctor.py:1098`), so a
   `pip.py` at the repo root it is run from would be imported. Step 2 of this
   work changes that launch anyway.
4. The pre-commit tier passes on an engine error (exit 3). It is a stated
   policy; this feature takes care not to add ways to reach it.
5. The session-start hook is at its own 2-second budget
   (`agent_hook.py:54`) in a repo with a large ledger. Measured 2026-12-17 in
   this repo, installed 0.21.9, quiet machine: 1.8 to 2.25 seconds a run
   over seventeen runs (five against a copy of the real store, twelve against
   an empty one, so the real store was never written). It reads the whole event
   log eight times in one run (15,860 events each time), which is about two
   thirds of the time. For comparison, working out what `ARAMID.md` should
   hold takes about 1 ms and the hook-shim probe 72 to 119 ms. Measured the
   same day with the read patched to happen once, in the test process only:
   the hook's body fell from a median of 1664 ms to 742 ms, and it printed
   the same bytes in all ten runs. The operator chose to fix this first
   (decision 6); the plan is
   `docs/superpowers/plans/2026-12-17-session-hook-reads-the-log-once.md`.
   Measured again 2026-12-18 with the real change, in a throwaway copy of the
   repo, whole process, seven alternating pairs, a fresh copy of the store
   for each run: the installed 0.21.9 took a median of 2265 ms and the
   changed source 1068 ms; all fourteen runs printed the same 932 characters.
