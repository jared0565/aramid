# aramid update notice: the step-0 proofs record

Run on 2026-12-19, from the plan
`docs/superpowers/plans/2026-12-17-update-notice-0-proofs.md`, for the design
`2026-12-17-aramid-update-notice-design.md` (sections 8.3, 9.4, 9.7, 12, 14).
Nothing under `src/` or `tests/` changed.

- Claude Code 2.1.353 on Windows 11 (10.0.26300), Python 3.14.5. Each session's
  header read "Fable 5.2 with xhigh effort".
- The evidence is outside the repo, in
  `KIT = C:/Users/fbmac/.claude/projects/F--Projects-aramid/update-proofs`:
  `progress.md` (the ledger, with every ruling), `answers.md` (what the screen
  showed), `log/` (401 record files), `drive/analysis.txt` (every reading taken
  from the records and the transcripts), `drive/run/<label>/` (each session's
  printed output and keystrokes, timed, and every screen that was read).

## 1. Who watched the screen

The plan gave the session steps to the operator, because only a person sees the
screen. On 2026-12-19 the operator said, word for word: "Run the checklist
yourself". The agent then ran every session and read the screen itself. What
that changes:

- Each session ran in a Windows pseudo-console, started in the scratch repo with
  the user's default environment (what a newly opened terminal gets). The agent
  typed each line from the checklist file and read a terminal emulation of the
  screen. **No person looked at a terminal window.** Every "the screen showed"
  below means "the emulated screen showed".
- The hook records and the transcripts are written by Claude Code and by the
  kit's hook, and do not depend on the emulation. Wherever a prompt was read on
  the screen, a `PermissionRequest` hook record for the same call exists as a
  second reading from the harness's side.
- The agent answered the folder-trust question and the one-time Yes / No
  permission prompts, as the checklist says. It accepted no other consent on the
  operator's behalf: session E's warning was declined (P1, below).
- The three terminal probes ran in real windows that the agent opened through
  Explorer shortcuts. Nobody typed them.

A person can re-check the screen side in a few minutes if wanted: session E, the
three typed probes, and any one "ask" line. The checklist in `KIT` still works
by hand.

## 2. Results

Sessions: 0 `df09bc36`, A `feff8bf0` (after `/clear`: `1263f060`), B `890f30d1`,
C `3dd07ab7`, D `78e3ca90`, F `0086cab9`, G `18acc453`, H `215b5032` (added
control). E `f6f86306` never started: its only record is a `session-end`.

| Proof | Claim | Result | What was seen | Consequence for the design |
|---|---|---|---|---|
| P1 | A hook's "ask" produces a prompt, per mode | **PROVEN** in `default`, `auto`, `acceptEdits`, `dontAsk`. **NOT MEASURED** in `bypassPermissions`. | The `PROOF_ASK` line prompted in A, B, C and D with "Hook PreToolUse:Bash requires confirmation for this command: PROOF-REASON"; each call's `pre` record shows the mode under test and has a `perm-request` record. Control: the `PROOF-CONTROL` line of the same session ran unprompted (a `post` record). The dialog offers only "Yes" and "No". Session E opened with a consent warning ("By proceeding, you accept all responsibility…"); the agent chose "No, exit". | The hook may ask in those four modes. `dontAsk` DIFFERS from the documentation row in 8.3 ("every call that would prompt is denied"): it prompted, and Yes ran the command. `bypassPermissions` and `plan` stay on the "deny" side until measured. |
| P1-ps | The same through the PowerShell tool | **PROVEN** | A11 prompted with "Hook PreToolUse:PowerShell requires confirmation… PROOF-REASON"; its `pre` record has `tool_name` `PowerShell`. Control A10 ran unprompted. | One matcher, `Bash\|PowerShell`, covers both shells. |
| P2 | "ask" beats another hook's "allow" | **PROVEN** | A6 prompted; the second hook's record for the same `tool_use_id` holds an "allow" reply. Control A3 (ask alone). | Design row 14.1 holds with a second hook present. |
| P3 | "ask" against a matching allow rule | **PROVEN** | F2 prompted, with the hook's reason, although the allow rule covered the command. F1 (no marker) ran unprompted and left a `ran` record. Added control H: the same command with no rule prompted by itself, with the ordinary four-option dialog, and did not run. | An allow rule does not silence the question. Row 14.2's fallback is not needed. |
| P4 | A refusal leaves nothing | **PROVEN** | A4 and A7 have no `post` record; A5 (the same line again) prompted again; A7's `REWRITTEN-28175fcf` is nowhere in the session's transcript. Control: A8's value is found there. After No the screen read "Did not run 1 call … Interrupted" and the session did not retry. | A refused update question changes nothing and is asked again next time. |
| P4b | An approved rewrite runs the rewritten command | **PROVEN** | A7 and A8's prompts showed `echo REWRITTEN-<value>`, not the command the model sent. A8's `post` record holds `REWRITTEN-584e763e` as output and the rewritten command as `tool_input.command`; `five` is in no output. | What the user approves is what runs. The transcript line above the dialog still shows the model's original command. |
| P5 | Hook input and environment | **PROVEN** on the seven session ids that made a tool call (0, A, A after `/clear`, B, C, D, F: `readlog.py p5` exit 0, 48 `pre` records) | Each `pre` record has `session_id`, `transcript_path`, `permission_mode`, `tool_use_id`, `tool_name`; `CLAUDE_CODE_SESSION_ID` equals the payload's `session_id` in all 395 hook records of every kind; `CLAUDE_PID` names `claude.exe`; `CLAUDECODE=1`. Control: the same check exits 1 on the self-test records. Session G made no tool call by design, so the plan's "eight ids" could not be met as written. | `/clear` gives a NEW `session_id` (and the environment variable follows it); the session-start hooks run again with `source` `clear`. A lock keyed on the session id must expect that. |
| P6 | Subagents | **PROVEN** | A14: a `sub-start` and a `sub-stop` record with `agent_type` `general-purpose`; the subagent's `pre` and `post` records carry `agent_id` and `agent_type`, the main session's do not. A15's prompt was shown in the main session, headed "Bash command · from the general-purpose agent". | A hook can tell a subagent's call from the main session's. Two things to hold: the Agent tool started all three subagents in the background though the foreground was asked for; and `SubagentStop` ALSO fires about once per turn with an `agent_id`, an EMPTY `agent_type` and no `SubagentStart` (26 such records). Only a `SubagentStart`, or a non-empty `agent_type`, marks a user's subagent. |
| P6b | A denial inside a subagent | **PROVEN** | A16: a `pre` record with the "deny" reply and an `agent_id`, no `post` record, and `PROOF-DENIED` in the subagent's own transcript (`agent_transcript_path`). No prompt was shown. A15 (No at the prompt): the subagent received "Permission for this tool use was denied" and did not retry. | A deny reaches the subagent as an error it reports upward. |
| P7 | `systemMessage` with context at session start | **PROVEN** | The screen showed `SessionStart:startup says: PROOF-SYSTEM-MESSAGE-583d`, 3.7 s after start; `583d` is the value in session A's record. The transcript holds `PROOF-CONTEXT-SYNC-583d` and `PROOF-CONTEXT-END-583d` in `attachment` entries (9,661 characters delivered whole). Control: session B's value is not in A's transcript. | One hook reply can both show the user a line and give Claude context. After `/clear` the line is shown again (`SessionStart:clear says: …`). |
| P8 | A background session-start hook | **PROVEN** | (a) A's first prompt record is 16.1 s BEFORE the background hook's end. (b) In G, with the blocking hook made slow, the prompt record is 0.5 s AFTER that hook's end, 20.0 s after its start. (c) A's `PROOF-CONTEXT-ASYNC-eb469635` is in an `attachment` entry stamped with the second prompt, 10.5 s after the hook ended. The background hook's system message was never drawn on screen; its text reached Claude as context. | The release check can run in the background without holding the session, and its result arrives on the next prompt. It cannot show the user anything itself. With a slow BLOCKING hook the input box is there at once, but a sent prompt waits ("running SessionStart hooks…"). |
| P9 | `!` lines | Recorded | A17 printed `PROOF_ASK bang` with no prompt, and no hook record of any kind mentions it: no `UserPromptSubmit`, no `PreToolUse`, no `PostToolUse`. | Hooks do not see `!` lines. Anything the update must refuse there has to be refused by the command itself (P11). |
| P10 | `SessionEnd` | **PROVEN** | A `session-end` record for each of the nine session ids that took a prompt, none earlier than its session's last prompt. `/clear` ends the old id with reason `clear`; `/exit` gives `prompt_input_exit`. Session E, declined at its warning before any session-start hook ran, still left one, with reason `other`. | A session's lock can be released on `SessionEnd`, including at `/clear`. `SessionEnd` can arrive for a session id that never had a `SessionStart`. One other plugin's `SessionEnd` hook was reported "cancelled" at exit: the shared time limit is real. |
| P11 | A person at a terminal can be told from a `!` line | **PROVEN**, on windows the agent opened | `windows-terminal` and `cmd`: `GetConsoleMode` succeeds on standard input, output and error. `bang-line`: it fails on all three, and `CLAUDECODE` and 14 other names (`CLAUDE_*`, `AI_AGENT`, `CODEX_COMPANION_SESSION_ID`) are set that no terminal has. `git-bash`: succeeds on all three here. Not measured: an editor's terminal, a Codex session. | The console test works and row 14.11's fallback is not needed on this machine. `isatty()` is NOT the test: it is True for a `!` line's standard input. The residual for agent tools with their own terminal (row 14.10) stands. |
| P12 | The release check's two sources agree | **PROVEN** | PyPI and the GitHub release both answer without a login; the 0.21.9 wheel's sha256 is the same in five readings (stated by each, computed from each one's bytes, and through pip). A release that does not exist answers 404. GitHub's no-login limit is 60 an hour per address; 43 were already used. (`KIT/net_check.txt`) | As designed. The check must treat "limit reached" as "check failed", not as "no release". |
| P13 | What replacing the installed package does | **MEASURED** | pip in place, while processes keep starting: failed 2 of 5, one install left broken; 20 of 204 starts during the swap failed. A package file held open: pip failed 5 of 5, broken every time, not repairable while held. Rename switch: completed in about 20 ms with nothing open (5 of 5); refused whole with a file held (5 of 5), the old version left working; under starting processes refused whole 9 of 15 and completed 6 of 15, with 18 of 75 in-flight starts failing. Every failed start exited 1, except two `aramid status` starts in the one-trial smoke run, which exited 3. A waiting `aramid.exe` hook and a running `ruff server` did not stop pip (5 of 5 each). (`KIT/switch_summary.txt`) | The step 3 plan chooses the mechanism from these counts. |
| P14 | A hook that outlasts its time limit | Recorded | A12 (hook sleeps 15 s, limit 3 s): NO prompt. The command ran 3.7 s after the hook started; the hook has a start record and no end record. | A hook that runs out of time fails OPEN: the call goes ahead without the question. The asking hook must answer well inside its limit, and never do slow work before it answers. |

## 3. Gates

| Gate | State | From |
|---|---|---|
| `G-async` | OPEN | P8 PROVEN |
| `G-sysmsg` | OPEN | P7 PROVEN |
| `G-digest` | OPEN | P12 PROVEN |
| `G-ask` | `default`, `auto`, `acceptEdits`, `dontAsk`. Not `bypassPermissions` (not measured), not `plan` (not measured). | P1 |
| `G-allow` | OPEN | P3 PROVEN |
| `G-refuse` | OPEN, for the mechanism only. The design's own acceptance test in 9.4 is the step 3 plan's. | P4 and P4b PROVEN |
| `G-session` | OPEN | P5 PROVEN |
| `G-subagent` | OPEN | P6 and P6b PROVEN |
| `G-terminal` | OPEN | P11 PROVEN |

P1-ps, P9, P10, P13 and P14 open no gate: the step 3 plan reads their rows.

Every gate above rests on section 1: the screen was read by the agent.

## 4. Where the harness differs from the design's table in 8.3

1. **`dontAsk`.** The table says a call that would prompt is denied. A hook's
   "ask" prompted there, and Yes ran the command.
2. **`default` and `acceptEdits`** were undocumented: both prompt.
3. **A timed-out hook** lets the call proceed, as documented, and that means
   without the question (P14).
4. **`!` lines** fire no hooks at all (P9).
5. **`SubagentStop` without a subagent**: about one per turn, empty `agent_type`.
6. **A blocking session-start hook** does not hold the input box, only the
   prompt that is sent into it.

Also seen, for the builder: a plain `claude` on this machine starts in auto
mode; Claude Code itself wrote `.claude/settings.local.json` into the scratch
repo the moment the folder was trusted (one `enabledPlugins` entry), so that
file appearing is not a sign of tampering; no hook ran before the trust question
was answered (the first record is 2.7 s after the answer).

## 5. Departures from the plan

- The agent ran the operator's steps (section 1).
- Session E was not run: its consent warning was declined.
- Session H was added as a control for P3.
- Session 0 holds one stray prompt, the agent's mistake: the shell rewrote
  `/hooks` into a file path before it reached the session, and the session ran
  one harmless command for it. The real `/hooks` was typed afterwards.
- The kit's set-up script was changed mid-run so that session F ADDS its allow
  rule to the `settings.local.json` Claude Code had written and puts the earlier
  bytes back afterwards. Both files had their recorded hashes after every
  session.
- `readlog.py p5` was run on the seven ids with tool calls, not on eight.
- The package measurements with a held file ran without the start loops; the
  rename measurement under starting processes ran 15 trials, not 5.
- The first four pip commands of the package work read the operator's pip cache
  before `--no-cache-dir` was added. Nothing of aramid's was written.

## 6. Other hooks that were loaded

`/hooks` in session 0 listed 38 hooks on 10 events; 12 are the kit's. The other 26:
a user hook on `PostToolUse` (Write|Edit), `UserPromptSubmit` and `SessionStart`;
and plugin hooks from hookify (`PreToolUse`, `PostToolUse`, `UserPromptSubmit`,
`Stop`), security-guidance (`PostToolUse` x6, `UserPromptSubmit`, `SessionStart`,
`Stop`), vercel (`PostToolUse` on Skill, `SessionStart` x4, `SessionEnd`), codex
(`SessionStart`, `Stop`, `SessionEnd`) and superpowers (`SessionStart`). No
control line prompted or was refused, so none of them is the source of any
prompt recorded above.

## 7. Not measured

`bypassPermissions` (session E); an editor's built-in terminal and a Codex
session (P11); teammates and forked subagents; session starts by resume,
compaction or fork; a background subagent's prompt that nobody answers; `plan`
mode; a `-p` run; reconnecting an MCP server from `/mcp`; session-start output
above 10,000 characters (the design stays under 9,500); the design's acceptance
test for a refused update (9.4), which needs the update command and is the
step 3 plan's.

## 8. The machine afterwards

Checked 2026-12-19 15:30Z. No process with the kit folder in its command line;
all nine session programs had exited. The kit's allow rule and slow flag are
gone. The operator's `~/.claude/settings.json` has the sha256 it had before the
first session, and no `settings.local.json` appeared beside it. Declining
session E's warning left no acceptance behind.

What stays: the `KIT` folder (about 100 MB, including the driver's own Python
environment), because this record points at it; it can be deleted when the
feature ships. Claude Code remembers that the scratch repo was trusted, keeps
that repo's `settings.local.json`, and keeps the nine sessions' transcripts in
its own project folder.
