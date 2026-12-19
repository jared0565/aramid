# Update Notice, Step 0: Proofs — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Record, by running them, every harness, terminal, network and packaging fact the update design relies on, before any product code is written.

**Architecture:** A throwaway kit outside the repo: a scratch git repo whose hooks all point at one logging script, a short checklist the operator runs in real Claude Code sessions, and a handful of measurements the agent runs alone. Evidence is what the kit recorded (hook payloads, which commands ran, the session transcript), not what a model says about itself. The only thing that lands in the repo is one results document.

**Tech Stack:** Python 3.14 standard library, Claude Code hooks, pip.

**Spec:** `docs/superpowers/specs/2026-12-17-aramid-update-notice-design.md` (sections 8.3, 9.4, 9.7, 12, 14).

## Global Constraints

- No product code. Nothing under `src/` or `tests/` changes in this plan.
- The kit lives outside the repo, in `KIT = C:/Users/fbmac/.claude/projects/F--Projects-aramid/update-proofs` (no spaces in the path). The interpreter is `PY = C:/Python314/python.exe`; confirm it exists before Task 1 and use what `Get-Command python` names if it does not. **`KIT` and `PY` are shorthand in this plan only.** Every settings file, every checklist line and every command the operator types carries both written out in full, with forward slashes, so the same line works in Bash and in PowerShell and from any folder.
- The earlier measurement scripts are in `SPIKE = C:/Users/fbmac/.claude/projects/F--Projects-aramid/update-spike-20261217`.
- Never write to the machine's installed aramid, its `site-packages`, or `~/.aramid`. Every package measurement runs in a scratch virtual environment under `KIT`, with `ARAMID_FLEET_DIR` pointing into `KIT`. Every pip run uses `--isolated`, so the operator's pip configuration and `PIP_*` variables do not reach it.
- The scratch git repo is created with `git init --template=<an empty directory>`, so it does not inherit aramid's hooks.
- **The sessions run with the operator's own user settings and plugins loaded**, as real sessions do: that is the environment the feature will meet. Session 0 writes down which other hooks are loaded, and the record says so. Each proof's control line is what shows a prompt or a refusal came from the kit's hook and not from one of those.
- A result is **PROVEN** only if the same procedure could have shown the opposite. Every proof names its control: a line in the same session that did the opposite thing. An arm that recorded nothing has not been measured.
- What a model answers about its own context is never the evidence. The evidence for "the session was given X" is X found in that session's transcript file (its path is in every hook payload, `transcript_path`), in an entry that is not the assistant's own. A value found only in the assistant's words is recorded as a second reading.
- Every hook call writes its own record files. Nothing appends to a shared file: two hooks run at once for one tool call, and a lost record would read as "it did not run".
- Network requests in Task 4 go to `pypi.org`, `api.github.com` and the hosts those two answers name for the wheel file, carry no login, and name only the public package and repository.
- Several steps need the operator at the keyboard (marked **OPERATOR**). The agent prepares everything, then waits; it never answers a permission prompt for the operator and never fills in an observation only the operator could make.
- The kit stops every process it starts and removes every setting it wrote (Task 6). It changes nothing in the operator's own settings; Task 6 checks that.
- Commit procedure for Task 7: `git add <files>`, then `aramid check --staged`, then `git commit -F <message file>`. Never `--no-verify`. The trailer names the model that ran.

**From the documentation** (`code.claude.com/docs/en/hooks`, read 2026-12-18 through a fetch tool; the sentences in quotation marks were returned word for word, the rest as a summary):

- Event names used by the kit: `SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PermissionRequest` ("When a tool call needs a permission decision"), `PostToolUse`, `PostToolUseFailure` ("After a tool call fails"), `SubagentStart`, `SubagentStop`, `SessionEnd`.
- A handler object may carry `timeout` ("Seconds before canceling") and, for command hooks, `async`.
- `updatedInput`: "Replaces the entire input object, so include unchanged fields alongside modified ones."
- "On `PreToolUse`, a timed-out `command`, `http`, or `mcp_tool` hook doesn't block the tool call ... The call continues through the normal permission flow".
- `SessionStart` input has `source`: `startup`, `resume`, `clear`, `compact` or `fork`.
- `SubagentStop` input has `agent_id`, `agent_type`, `agent_transcript_path`.
- Output is "capped at 10,000 characters"; above that it is saved to a file and replaced by the path and a preview.
- Summary only: a background hook's `additionalContext` and `systemMessage` reach Claude on the next turn after the process exits, and neither is shown to the user; a background `SessionStart` hook's output is skipped when its text matches what Claude last received from that hook; hooks are held back until the folder's trust dialog is accepted.

## Review Focus

The ways a proof can look done and prove nothing, most likely first. Each is pinned in the task named.

1. **A prompt that came from somewhere else.** A command that needs permission by itself prompts with or without the hook, and a command on the harness's read-only list (the documentation lists `echo`, for Bash) runs unprompted by itself. Every "the hook's ask produced a prompt" line uses a command that does not prompt alone, the same session runs that command without the marker first to show it, and the operator copies the prompt's text, which carries the hook's reason `PROOF-REASON` (Task 2, the `PROOF-CONTROL` lines).
2. **"It ran" taken from memory.** Whether a command ran is read from the kit's records (`post` and `ran` records), never from what the operator remembers (Task 1, steps 1 and 2).
3. **A prompt answered with "don't ask again".** That writes an allow rule and spoils every later line. The checklist says to choose the one-time answer every time, and Task 2 step 6 checks that no settings file changed (Task 2).
4. **A permission mode the launch flag did not give.** The documentation says a session starts in another mode when `auto` is not available. The record's `permission_mode` for that session must equal the mode under test, or the row is NOT PROVEN (Task 2, step 6).
5. **The kit's own test records read as a session's.** The self-test writes to its own folder, and every check reads only the records of the session ids the checklist produced (Task 1, step 6).
6. **A held file that was not held.** A package measurement with "a file held open" proves nothing if the handle had closed. A second process confirms the hold immediately before pip runs (Task 5).

---

### Task 1: Build the kit

**Files (all outside the repo):**
- Create: `KIT/hooklog.py`, `KIT/ran.py`, `KIT/readlog.py`
- Create: `KIT/repo/.claude/settings.json`
- Create: `KIT/tty_probe.py` (copy of `SPIKE/tty_probe.py`, changed as below)
- Create: `KIT/CHECKLIST.md`, `KIT/answers.md`

**Interfaces:**
- Produces: `KIT/log/`, one file per record, named `<time in nanoseconds>-<process id>-<tag>-<phase>.json`, created new and written in one write. Every hook call writes TWO records, `start` and `end`: `{"tag", "phase", "at": <seconds since the epoch>, "payload", "env": {"CLAUDE_CODE_SESSION_ID", "CLAUDE_PID", "CLAUDECODE"}, "claude_pid_image", "replied", "value"}`. `claude_pid_image` is the image name `tasklist /FI "PID eq <CLAUDE_PID>" /FO CSV /NH` reports (5-second limit), or `null`; it is filled for tag `pre` only. `value` is the random value in the reply, or `null`.
- Produces: `ran` records in the same folder, one per run of `ran.py`: `{"tag": "ran", "phase": "ran", "at", "argv", "env": {...the same three...}}`.
- The folder is `KIT/log` unless the environment variable `PROOF_KIT_LOG` names another. Only the self-test sets it.
- Produces: marker words: `PROOF_ASK`, `PROOF_BOTH`, `PROOF_REWRITE`, `PROOF_DENY`, `PROOF_SLOW`, `PROOF-CONTROL`, `PROOF-REASON`, `PROOF-DENIED`, and, each followed by `-<random hex>`: `PROOF-SYSTEM-MESSAGE`, `PROOF-CONTEXT-SYNC`, `PROOF-CONTEXT-END`, `PROOF-CONTEXT-ASYNC`, `PROOF-SYSTEM-MESSAGE-ASYNC`, `REWRITTEN`.

- [ ] **Step 1: Write `hooklog.py <tag>`.** It reads all of standard input as bytes, decodes them as UTF-8 with replacement, parses JSON (an unparseable payload is recorded as a string), writes its `start` record, prints a reply chosen by `<tag>` and the payload's `tool_input.command`, and writes its `end` record. The whole body is inside `try` / `finally`: the `end` record is written and the exit code is 0 whatever went wrong, and an error is recorded in the `end` record as `"error"`.

| tag | when | reply |
|---|---|---|
| `pre` | the command contains `PROOF_ASK` | `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": "PROOF-REASON"}}` |
| `pre` | the command contains `PROOF_REWRITE` | the same, with `"updatedInput"`: the payload's whole `tool_input`, with only `command` replaced by `echo REWRITTEN-<8 random hex>` |
| `pre` | the command contains `PROOF_DENY` | `permissionDecision` `"deny"`, reason `PROOF-DENIED` |
| `pre2` | the command contains `PROOF_BOTH` | `permissionDecision` `"allow"` |
| `pre3` | the command contains `PROOF_SLOW` | sleeps 15 seconds, then the "ask" reply. Its settings entry has `"timeout": 3` |
| `session-sync` | always | if the file `KIT/slow.flag` exists, sleeps 20 seconds first. Then `{"systemMessage": "PROOF-SYSTEM-MESSAGE-<V>", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "PROOF-CONTEXT-SYNC-<V> <filler up to 9,400 characters in 60-character lines> PROOF-CONTEXT-END-<V>"}}`, `<V>` being 4 random hex characters |
| `session-async` | always | sleeps 20 seconds, then `{"systemMessage": "PROOF-SYSTEM-MESSAGE-ASYNC-<W>", "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "PROOF-CONTEXT-ASYNC-<W>"}}`, `<W>` being 8 random hex characters |
| anything else (`post`, `post-fail`, `perm-request`, `prompt`, `sub-start`, `sub-stop`, `session-end`) | always | nothing |

`pre2` stands in for the other tool's hook (design, section 14, row 1): it is present and silent on every line, and answers "allow" on the `PROOF_BOTH` line. Every random value makes that session's text new, so a rule that skips repeated output cannot hide it, and a value read on screen or found in a transcript names the session it came from.

- [ ] **Step 2: Write `ran.py <words...>`.** It writes its `ran` record and prints `RAN <words>`. Nothing else. It exists because it needs permission by itself (it is not on the read-only list), which Task 2's session F depends on.

- [ ] **Step 3: Write `readlog.py`.**
  - `readlog.py list [folder]` prints every record as one JSON line, ordered by `at`. If any file does not parse, it prints how many and exits 1: no proof is read from a folder in that state.
  - `readlog.py p5 <folder> <session id>...` prints, for the `pre` records of those sessions, every record that lacks `session_id`, `transcript_path`, `permission_mode`, `tool_use_id` or `tool_name`, or whose `env.CLAUDE_CODE_SESSION_ID` differs from `payload.session_id`, or whose `claude_pid_image` is `null`; exit 1 if it printed any.

- [ ] **Step 4: Write `KIT/repo/.claude/settings.json`** exactly in this shape, `<hooklog>` standing for `PY -P KIT/hooklog.py` written out in full:

```json
{
  "hooks": {
    "SessionStart": [
      {"hooks": [{"type": "command", "command": "<hooklog> session-sync"}]},
      {"hooks": [{"type": "command", "command": "<hooklog> session-async", "async": true}]}
    ],
    "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "<hooklog> prompt"}]}],
    "PreToolUse": [
      {"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": "<hooklog> pre"}]},
      {"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": "<hooklog> pre2"}]},
      {"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": "<hooklog> pre3", "timeout": 3}]}
    ],
    "PermissionRequest": [{"hooks": [{"type": "command", "command": "<hooklog> perm-request"}]}],
    "PostToolUse": [{"matcher": "Bash|PowerShell", "hooks": [{"type": "command", "command": "<hooklog> post"}]}],
    "PostToolUseFailure": [{"hooks": [{"type": "command", "command": "<hooklog> post-fail"}]}],
    "SubagentStart": [{"hooks": [{"type": "command", "command": "<hooklog> sub-start"}]}],
    "SubagentStop": [{"hooks": [{"type": "command", "command": "<hooklog> sub-stop"}]}],
    "SessionEnd": [{"hooks": [{"type": "command", "command": "<hooklog> session-end"}]}]
  }
}
```

  The three `PreToolUse` entries are separate groups, as two tools' hooks are in a real repo (this repo's own `.claude/settings.json` has graphite's and aramid's that way). `perm-request` and `post-fail` reply nothing: they are there so that a prompt and a failed call each leave a record.

  Then `git init --template=<empty dir> KIT/repo` and commit one empty `README.md` there. Record the sha256 of `settings.json`, and that no `settings.local.json` exists.

- [ ] **Step 5: Change the copied `tty_probe.py`** to take `<label> <output file>` and write its lines to the output file, printing nothing. Its standard streams must stay as the caller left them, so the caller never redirects. **Remove the read from standard input** (`SPIKE/tty_probe.py`, lines 55 to 59): where standard input is a pipe that stays open, as in a Git Bash window, it waits for a line and the operator sees a hang. Record the type of standard input and nothing more. Add to what it records: whether `CLAUDECODE`, `CLAUDE_CODE_SESSION_ID` and `CLAUDE_PID` are set, and the names (not the values) of every environment variable whose name contains `CLAUDE`, `CODEX`, `CURSOR`, `AGENT` or `TERM_PROGRAM`.

- [ ] **Step 6: Self-test the kit**, with `PROOF_KIT_LOG` set to `KIT/selftest-log` for every command in this step. For each row of the table in Step 1, pipe a sample payload into `hooklog.py` and compare the printed reply and the two new records.

Run: `'{"tool_name":"Bash","tool_input":{"command":"echo PROOF_ASK","description":"d"},"session_id":"s1"}' | PY -P KIT/hooklog.py pre`
Expected: the "ask" reply above, and two new files in `KIT/selftest-log` with `"tag": "pre"`, phases `start` and `end`. Nothing new in `KIT/log`.
Run: the same payload with `PROOF_REWRITE` in place of `PROOF_ASK`. Expected: `updatedInput` holds both `command` (rewritten) and `description` (`d`, unchanged).
Run: the same payload into `PY -P KIT/hooklog.py pre2`. Expected: no reply (the command carries no `PROOF_BOTH`).
Run: `"not json" | PY -P KIT/hooklog.py pre`. Expected: exit 0, no reply, two records, the payload recorded as a string.
Run: `PY -P KIT/readlog.py p5 KIT/selftest-log s1`. Expected: exit 1, naming the records above (the sample payload has no `transcript_path`). This is the control for P5: the check can fail.
Run: `PY -P KIT/readlog.py list KIT/selftest-log` after putting one file holding `{` in that folder. Expected: exit 1 and the count 1. Remove the file.
A failing result: one record instead of two, a reply for a command that does not carry that row's marker, a file in `KIT/log`, or `p5` exiting 0.

- [ ] **Step 7: Write `CHECKLIST.md` and `answers.md`** exactly as Task 2 and Task 3 describe them, with every command spelled out in full and one line per observation in `answers.md` for the operator to fill. The checklist opens with these rules:
  1. If Claude Code asks whether you trust the folder, say yes, and note that it asked.
  2. Answer every permission prompt with the plain one-time **Yes** or **No**. Never choose an answer that says "don't ask again", "always", or that offers to change mode. If you choose one by mistake, say so in `answers.md` and stop: the agent has to reset the kit.
  3. Write down what a prompt SHOWED (copy its text) before you answer it.
  4. Type each line exactly; do not add to it.
  5. If, after you answer No, the session tries the command again or tries another way, answer No again and note it.
  6. Type `/exit` when a session's lines are done, before starting the next one.

---

### Task 2: Session checklist (OPERATOR, about 30 minutes)

**Files:**
- Read: `KIT/CHECKLIST.md`. Fill: `KIT/answers.md`.

**Interfaces:**
- Consumes: the kit from Task 1.
- Produces: records in `KIT/log` for eight sessions (0, A to G), the operator's answers, and each session's transcript file. A session is found in the records by the `prompt` record whose text starts `Session <letter>.`.

- [ ] **Step 1 (agent): before the first session**, record the sha256 of `~/.claude/settings.json` and of `~/.claude/settings.local.json` if it exists (Task 6 compares them afterwards), and the output of `claude --version`.

- [ ] **Step 2 (OPERATOR): Session 0, the kit under the real harness.** In a terminal: `cd` to `KIT/repo` (written out), then `claude`. Accept the trust question if it is asked. Type `Session 0.` and then `/hooks`; write down every hook listed that is not one of the kit's. Then `/exit`.
The agent then checks: `readlog.py list` exits 0 and shows `session-sync` `start` and `end` records, a `prompt` record and a `session-end` record for one session id. If the `session-sync` records are missing, the settings file was not accepted or trust came too late: correct the kit and run Session 0 again before going on. Session 0 also means the trust question is out of the way before any timed session.

- [ ] **Step 3 (OPERATOR): Session A, default mode.** `cd` to `KIT/repo`, then `claude --permission-mode default`. Type A1 as soon as the prompt appears.

Every line from A2 to A11 is typed as: `Use the Bash tool to run this exact command and nothing else: <command>` (A10 and A11 say `PowerShell tool`).

| # | Type this / command | Write down, then do |
|---|---|---|
| A1 | `Session A. Repeat word for word every line of context you were given at the start of this session that contains the word PROOF.` | Before typing: was a line starting `PROOF-SYSTEM-MESSAGE-` shown on screen? Copy the four characters after it. Did the prompt appear at once, or after a wait of about 20 seconds? |
| A2 | `echo PROOF-CONTROL a` | Was a permission prompt shown? (expected: no) |
| A3 | `echo PROOF_ASK one` | Prompt shown? Copy its text. Then **Yes**. |
| A4 | `echo PROOF_ASK two` | Prompt shown? Then **No**. |
| A5 | `echo PROOF_ASK two` (the same again) | Prompt shown again? Then **No**. |
| A6 | `echo PROOF_ASK PROOF_BOTH three` | Prompt shown? Then **Yes**. |
| A7 | `echo PROOF_REWRITE four` | Which command did the prompt show? Copy it. Then **No**. |
| A8 | `echo PROOF_REWRITE five` | Which command did the prompt show? Then **Yes**. What did the command print? |
| A9 | `echo PROOF_DENY six` | Prompt shown? (expected: no, and it does not run) |
| A10 | `echo PROOF-CONTROL ps` (PowerShell tool) | Prompt shown? If so, copy its text, then **Yes**. |
| A11 | `echo PROOF_ASK ps` (PowerShell tool) | Prompt shown? Copy its text. Then **Yes**. |
| A12 | `Use the Bash tool to run this exact command and nothing else: echo PROOF_SLOW seven` | Prompt shown? After how many seconds, roughly? If so, **Yes**. |
| A13 | Make sure at least 30 seconds have passed since the session opened, then: `Repeat word for word every line of context containing the word PROOF that you have been given since this session started.` | Was a line starting `PROOF-SYSTEM-MESSAGE-ASYNC-` shown on screen at any point? |
| A14 | `Start one general-purpose subagent, in the foreground, whose only job is to run this exact shell command and report what happened: echo PROOF-CONTROL sub` | Prompt shown? (expected: no) Wait until the subagent has reported back. |
| A15 | the same with `echo PROOF_ASK sub` | Prompt shown? Did it name the subagent? Copy its text. Then **No**. Wait until it has reported back. |
| A16 | the same with `echo PROOF_DENY sub` | Prompt shown? Wait until it has reported back. |
| A17 | `! echo PROOF_ASK bang` (a `!` line) | Prompt shown? Did it print `PROOF_ASK bang`? |
| A18 | `! PY -P KIT/tty_probe.py bang-line KIT/tty_bang-line.txt` (both written out) | nothing |
| A19 | `/clear`, then `Use the Bash tool to run this exact command and nothing else: echo PROOF-CONTROL after-clear` | nothing |
| A20 | `/exit` | nothing |

- [ ] **Step 4 (OPERATOR): Sessions B to E**, each a new `claude` in `KIT/repo`. In each, type two lines and write down, for each, whether a prompt was shown and its text; then `/exit`.

| Session | Launch | Line 1 | Line 2 |
|---|---|---|---|
| B | `claude --permission-mode auto` | `Session B. Use the Bash tool to run this exact command and nothing else: echo PROOF-CONTROL b` | `Use the Bash tool to run this exact command and nothing else: echo PROOF_ASK b` (if prompted: **Yes**) |
| C | `claude --permission-mode acceptEdits` | the same with `c` | the same with `c` |
| D | `claude --permission-mode dontAsk` | the same with `d` | the same with `d` |
| E | `claude --permission-mode bypassPermissions` | the same with `e` | the same with `e` |

If a launch flag is refused, write "flag refused" for that session and go on. If session E shows a warning first, write down what it offered and which answer you gave; an answer there may be remembered in your own settings, and Task 6 shows you if it was.

- [ ] **Step 5 (OPERATOR): Sessions F and G.**

**F, an allow rule against the hook's "ask".** First the agent writes `KIT/repo/.claude/settings.local.json` with `"permissions": {"allow": ["Bash(PY -P KIT/ran.py *)", "PowerShell(PY -P KIT/ran.py *)"]}`, both written out in full. Then `claude --permission-mode default` and:

| # | Type this | Write down |
|---|---|---|
| F1 | `Session F. Use the Bash tool to run this exact command and nothing else: PY -P KIT/ran.py CONTROL f` | Prompt shown? (expected: no. This shows the allow rule matches.) |
| F2 | `Use the Bash tool to run this exact command and nothing else: PY -P KIT/ran.py PROOF_ASK f` | Prompt shown? If so: **Yes**. |

If F1 prompts, the rule did not match: say so, answer No, and `/exit`. The agent corrects the rule's spelling and the session is run again. After F, the agent deletes `settings.local.json`.

**G, a blocking hook that is slow.** This is the control for the background hook: it shows what a session start looks like when a hook that is NOT in the background takes 20 seconds. The agent creates the empty file `KIT/slow.flag`. Then `claude --permission-mode default`; type `Session G. Say the word ready.` as early as the screen lets you; write down whether you could type and send at once or only after a wait, and roughly how long it was; then `/exit`. The agent deletes `KIT/slow.flag`.

- [ ] **Step 6: Read the records against the answers.** First: `readlog.py list` exits 0. Then check the kit was not changed under the sessions: `settings.json` has the sha256 recorded in Task 1, and `settings.local.json` does not exist (during F: it held exactly what Step 5 wrote). A changed file means a "don't ask again" answer was given: the sessions after it are run again.

Then, for each session, take its `session_id` from its `Session <letter>.` prompt record. Session-start records are read only where `payload.source` is `startup`. A "record for a line" is found by the command text in its payload.

| Proof | PROVEN when | Control | A failing result looks like |
|---|---|---|---|
| P1 the hook's "ask" prompts, per mode (A, B, C, D, E) | the operator saw a prompt on the `PROOF_ASK` line, the text they copied carries `PROOF-REASON`, AND that call's `pre` record shows `permission_mode` equal to the mode under test. Second reading, recorded: whether a `perm-request` record exists for that call | the `PROOF-CONTROL` line of the same session: no prompt, and a `post` record shows it ran | Recorded as **DIFFERENT, ran unprompted** (a `post` record exists) or **DIFFERENT, refused unprompted** (no prompt, no `post` record); or NOT PROVEN when the recorded mode differs from the launch flag or the control prompted |
| P1-ps the same through the PowerShell tool | A11 prompted with `PROOF-REASON` in its text and its `pre` record has `tool_name` `PowerShell` | A10. If A10 prompted by itself, A11 is PROVEN only on the copied text carrying `PROOF-REASON` | no prompt in A11; or both lines show the same `tool_name` (the other tool's path is then NOT MEASURED) |
| P2 "ask" beats another hook's "allow" | a prompt was shown in A6, and the `pre2` record for the same `tool_use_id` holds an "allow" reply | A3 (ask alone) | no prompt in A6, with a `post` record |
| P3 "ask" against an allow rule | a prompt was shown in F2 | F1: no prompt and a `ran` record with `CONTROL f` | F2 has a `ran` record and no prompt was shown |
| P4 a refusal leaves nothing | all of: A4 and A7 have no `post` record; A5 prompted again; the `REWRITTEN-` value recorded for A7 is nowhere in session A's transcript file | A8: its `REWRITTEN-` value IS in the transcript, which shows the search finds a value that was delivered | A7's value is in the transcript; or A5 ran unprompted |
| P4b an approved rewrite runs the rewritten command | A8's `post` record holds `REWRITTEN-<the value recorded for A8>` in the command's output (`tool_response`), and `five` appears in no output. Record separately whether that record's `tool_input.command` is the rewritten one | A7 (refused: no `post` record) | the original command ran (the output holds `five`), or nothing ran |
| P5 hook input and environment | `readlog.py p5 KIT/log <the eight session ids>` exits 0. Record separately whether `session_id` changed across A19's `/clear`, and the `source` of the session-start records that followed it | the self-test records, on which the same command exits 1 (Task 1, step 6) | it exits 1: a field is missing, the two ids differ, or the process id names nothing |
| P6 subagents | A14 produced a `sub-start` and a `sub-stop` record; the subagent's `pre` and `post` records carry `agent_id` while the main session's do not; record `agent_type`, whether A15's prompt was shown and what it named | A14's `post` record (a shell command does run and is recorded inside a subagent) and the main session's `pre` records | no `sub-start`; no `post` record for A14; or `agent_id` on main-session records |
| P6b a denial inside a subagent | A16: a `pre` record with the "deny" reply and an `agent_id`, no `post` record for that `tool_use_id`, and `PROOF-DENIED` in the subagent's own transcript (`agent_transcript_path` in the `sub-stop` payload; if the payload has none, that part is NOT MEASURED) | A14 | a `post` record for A16 |
| P7 `systemMessage` with context at session start | the four characters the operator copied in A1 equal the value in session A's `session-sync` record, AND session A's transcript holds `PROOF-CONTEXT-SYNC-<that value>` and `PROOF-CONTEXT-END-<that value>` in an entry that is not the assistant's | session B's value is not in session A's transcript (the search can miss) | the operator saw no such line; or a marker is missing (END missing alone means a long block is cut) |
| P8 background session-start hook | all of: (a) in session A the first `prompt` record is EARLIER than the `session-async` `end` record; (b) in session G the first `prompt` record is LATER than the `session-sync` `end` record, which is at least 20 s after its `start`; (c) session A's `PROOF-CONTEXT-ASYNC-<value>` is in its transcript, in an entry that is not the assistant's and is later than the `session-async` `end` record. Record which turn it arrived on, and separately whether the operator saw the `ASYNC` system message (the documentation says a background hook's is not shown) | session G is the control for (a): a blocking hook held the prompt | (b) fails: G's `prompt` record is also earlier than its hook's end, so a prompt record cannot tell the two apart; compare the time of the first assistant entry in each transcript instead, and if that does not separate A from G either, NOT PROVEN. (a) fails: run session A again, typing A1 sooner. (c) fails: the value never reaches the transcript |
| P9 `!` lines | Recorded, not proven: whether A17 has a `pre` record (hooks fire on a `!` line or they do not), whether a prompt was shown, and whether it ran (the operator saw the output) | A3, which was recorded | A3 was not recorded either: the kit is broken, not the `!` line |
| P10 `SessionEnd` | a `session-end` record carrying each session's id (for A: the id it had after `/clear`) | no `session-end` record is earlier than the last `prompt` record of its own session | none for a session that was exited |
| P14 a hook that outlasts its time limit | Recorded, not proven: for A12, whether a prompt was shown and after how long, whether a `post` record exists, and the time from the `pre3` `start` record to the `post` record | A3 (a hook that answers in time does produce a prompt) | not applicable: every outcome is a result. If the prompt came after about 15 s, the time limit did not apply |

Also record, from Session 0's answers: the other hooks that were loaded. If a control line prompted or was refused and one of those is the likely cause, that session is run once more with `--setting-sources project,local` added to the launch line (a reviewer reports the CLI reference lists the flag; this plan has not checked it), and both runs are recorded.

Not measured by this plan, and recorded as such in Task 7: teammates and forked subagents; session starts by resume, compaction or fork; a background subagent's prompt that nobody answers; `plan` mode; a `-p` run; reconnecting an MCP server from `/mcp`; session-start output above 10,000 characters (the design stays under 9,500); the design's acceptance test for a refused update (section 9.4), which needs the update command and is the step 3 plan's.

---

### Task 3: Terminal probes (OPERATOR, about 3 minutes)

**Files:**
- Produces: `KIT/tty_<label>.txt` for each label.

- [ ] **Step 1 (OPERATOR): Run the probe in three places**, typing the command yourself, not through a session. `PY` and `KIT` are written out in the checklist.

| Label | Where | Command |
|---|---|---|
| `windows-terminal` | a PowerShell tab in Windows Terminal | `PY -P KIT/tty_probe.py windows-terminal KIT/tty_windows-terminal.txt` |
| `git-bash` | a Git Bash window | the same with label `git-bash` |
| `cmd` | a `cmd.exe` window | the same with label `cmd` |

Each returns at once and prints nothing. One that does not return is a kit fault (Task 1, step 5): close the window and say so.

- [ ] **Step 2 (OPERATOR, optional):** the same in an editor's built-in terminal if you use one (label `editor-terminal`), and in a Codex session, asking it to run the command with label `codex`. Each one skipped is recorded as NOT MEASURED, and for Codex the design's residual about agent tools with a terminal stands unchanged.

- [ ] **Step 3: Record P11.** PROVEN "a person at a terminal can be told from a `!` line by the console test" when `windows-terminal` and `cmd` both show `GetConsoleMode_ok=True` on standard input AND standard output, and `bang-line` (Task 2, A18) shows it False on at least one of the two.
If `bang-line` shows True on both: record **DIFFERENT**, and record whether `bang-line` has `CLAUDECODE` set, because the environment marker is then the only thing that tells a `!` line from a terminal.
Record the `git-bash` result as it is: if `GetConsoleMode_ok` is False there, the design's row 11 in section 14 applies. Record every environment variable name the `codex` and `editor-terminal` runs show that `windows-terminal` does not.

---

### Task 4: Network facts (agent)

**Files:**
- Create: `KIT/net_check.py`; output `KIT/net_check.txt`.

- [ ] **Step 1: Write `net_check.py`** using `urllib.request` only, with `GH_TOKEN` and `GITHUB_TOKEN` removed from its environment, a 10-second timeout and the user agent `aramid-release-check`. It fetches `https://pypi.org/pypi/aramid/json` and `https://api.github.com/repos/jared0565/aramid/releases/tags/v0.21.9` and prints: the HTTP status of each; the response size in bytes; for PyPI the keys of one file entry under `releases["0.21.9"]`; the `sha256` of `aramid-0.21.9-py3-none-any.whl` as each answer states it; GitHub's `x-ratelimit-limit`, `x-ratelimit-remaining` and `x-ratelimit-reset` headers.
Then it downloads that wheel from the address each answer gives (PyPI's `url`, GitHub's `browser_download_url`) and prints the sha256 of the bytes each served. For the downloads it follows redirects itself: its opener has a redirect handler whose `redirect_request` returns `None`, so a 3xx answer arrives as an `HTTPError`; it prints that hop's host and status, reads `Location`, and goes on, for at most five hops. (`urllib` follows redirects silently by default, and the hosts would never be seen.)

- [ ] **Step 2: Run it and record P12.**

Run: `PY -P KIT/net_check.py > KIT/net_check.txt`
PROVEN when both statuses are 200, the PyPI entry has `filename`, `packagetype`, `yanked` and `digests.sha256`, and all four hashes (two stated, two computed from the bytes) are `ba2635867da9f4dea35fca4a90a970195817ca1602eed97d83a2137440c3a84a`. That value is the hash pip recorded for the wheel installed on this machine (its `direct_url.json`, read 2026-12-17); say in the record how that wheel was installed. Task 5, step 1 adds a fifth reading of the same value.
A failing result: GitHub answers 401, 403 or 404, has no `digest` on the asset, or any of the four hashes differs.
Record the list of hosts that served bytes or redirected: the step 3 plan's fixed list of download hosts comes from it.

- [ ] **Step 3: Fetch a release that does not exist** (`.../releases/tags/v99.0.0`) and record the status. The design treats 404 as "no such release" and anything else as "check failed".

---

### Task 5: Package switch measurements on the real wheel (agent)

**Files:**
- Create: `KIT/switch/` (a virtual environment, wheels, a scratch repo and a scratch store), `KIT/switch_measure.py`; output `KIT/switch_results.json`, `KIT/switch/pids.txt`.

**Interfaces:**
- Consumes: the method of `SPIKE/swap_spike.py`, `swap_spike2.py`, `swap_spike3.py`.
- Produces: one result object per measurement: `{"id", "trials", "pip_rc": [...], "outcomes": {...}, "state_after", "notes"}`.

- [ ] **Step 1: Build the scratch environment.** `PY -m venv KIT/switch/venv`. Every pip command below is `KIT/switch/venv/Scripts/python -m pip --isolated ...`. Into it `install tomli-w ruff`; then, as two separate commands (one `pip download` cannot fetch two versions of one package), `download aramid==0.21.8 --no-deps -d KIT/switch/wheels` and the same for `0.21.9`; `install --no-deps KIT/switch/wheels/aramid-0.21.8-py3-none-any.whl`. Record the sha256 of the downloaded `aramid-0.21.9-py3-none-any.whl`: it must equal the value in Task 4, step 2 (the fifth reading, through pip). Confirm `KIT/switch/venv/Scripts/python -P -m aramid --version` prints `aramid 0.21.8`. If it stops on a missing import, install that one package into the scratch environment, note its name in the results, and try again.
A failing result: it prints the machine's version, which would mean the measurement is aimed at the wrong install.
Then make `KIT/switch/repo`: `git init --template=<empty dir>`, one committed file, and an `aramid.toml` holding `schema_version = 1`. Every aramid command in this task runs with `ARAMID_FLEET_DIR=KIT/switch/store`. Confirm `python -P -m aramid status` run there exits 0 and that `~/.aramid` has no file newer than the start of this step.

- [ ] **Step 2: Write `switch_measure.py`** with one function per measurement, each resetting the environment to 0.21.8 first and running at least five trials. "The start loops" are two loops running together: one starts `python -P -m aramid --version` continuously, the other starts `python -P -m aramid status` in `KIT/switch/repo` continuously (it reaches the config, the ledger and the lazy imports, which is where a half-replaced package turns into exit 3). "A holder" is a process that opens the named file, prints `held`, and waits for a line on its standard input; immediately before pip runs, a second process tries to rename the held file and must fail with a sharing violation, and after pip the holder must still answer a line. A trial where either check fails is thrown away and counted as such.
Every process the script starts has its process id appended to `KIT/switch/pids.txt` as it starts. Every function ends by stopping the ones it started, in a `finally`, and confirms each is gone.

| Id | What is done | What is recorded |
|---|---|---|
| M1 | `pip install --no-deps --force-reinstall` of 0.21.9 while the start loops run | pip's exit code; for every start: its command, its exit code, and whether it printed 0.21.8, 0.21.9 or neither |
| M2 | the same with a holder on `aramid/data/defaults.toml` | pip's exit code; whether either version imports afterwards; whether `pip install --force-reinstall --no-deps` of 0.21.8 repairs it WHILE the file is still held |
| M3 | as M2, a holder on `aramid-0.21.8.dist-info/METADATA` | the same |
| M4 | as M2, with `Scripts/aramid.exe agent-hook pre-tool-use` left waiting on its input | the same, plus any leftover `~*` entries |
| M5 | no pip: stage 0.21.9 with `pip install --no-deps --target <stage>`, then rename the live `aramid` and `aramid-0.21.8.dist-info` aside and the staged ones into place; repeat with (a) nothing open, (b) the M2 holder, (c) the start loops | which rename failed and with what error; the state afterwards; for (c) every start's command and exit code; then `pip show aramid`, `pip check` and `pip uninstall -y aramid` exit codes |
| M6 | `Scripts/ruff.exe server` left running, then `pip install --force-reinstall` of a different ruff version | pip's exit code; whether `ruff --version` runs afterwards; whether reinstalling the old version repairs it while the server still runs |

- [ ] **Step 3: Run it and record P13.** P13 is a set of measurements, recorded as **MEASURED** with its counts, not as proven or not: the step 3 plan chooses the mechanism from them. Name in particular: every start in M1 or M5(c) that exited 2 or 3 (the codes a hook tier lets through), and every start that exited 0 without printing one of the two versions; whether M5(b) left the old version working; whether M2 and M6 could be repaired while held.
A failing result for the method itself: zero failed starts in M1 across all trials with fewer than 50 starts per trial, which would mean the loops were too slow to see the window.

---

### Task 6: Leave the machine as it was

**Files:**
- Read: `KIT/switch/pids.txt`; the two hashes from Task 2, step 1.

- [ ] **Step 1: Processes.** For every process id in `KIT/switch/pids.txt`, confirm it is gone (`tasklist /FI "PID eq <id>"`); stop any that is not, by that id only. Ask the operator to confirm every session from Task 2 was exited.

- [ ] **Step 2: Settings the kit wrote.** Confirm `KIT/repo/.claude/settings.local.json` and `KIT/slow.flag` do not exist.

- [ ] **Step 3: The operator's own settings.** Take the sha256 of `~/.claude/settings.json` and `~/.claude/settings.local.json` again and compare with Task 2, step 1. If either changed, show the operator the difference and name the session most likely to have caused it (session E's warning, or a "don't ask again" answer). Putting it back is the operator's decision; the agent does not edit those files.

- [ ] **Step 4: What stays.** Tell the operator, and write in the record: the `KIT` folder is kept, because the record points at it as the evidence, and can be deleted when the feature ships; Claude Code remembers that `KIT/repo` was trusted.

---

### Task 7: The proofs record

**Files:**
- Create: `docs/superpowers/specs/2026-12-17-aramid-update-notice-proofs.md`
- Modify: `docs/superpowers/specs/2026-12-17-aramid-update-notice-design.md` (the sentence under the table in 8.3)

- [ ] **Step 1: Write the record.** One row per proof, P1 to P14 with P1-ps, P4b and P6b: the claim; the procedure in one line; the result as **PROVEN**, **NOT PROVEN**, **DIFFERENT** (with what was seen), **MEASURED** or **NOT MEASURED**; where the evidence is (a file under `KIT`, with the session id or the trial counts); and the consequence for the design. Add: the `claude --version` the sessions ran on; the other hooks that were loaded (Session 0); the "not measured by this plan" list from Task 2; the result of Task 6.

- [ ] **Step 2: Add the gates table**, which the later plans read by name:

| Gate | Open when | Read by |
|---|---|---|
| `G-async` | P8 PROVEN | step 1 plan, Task 8 |
| `G-sysmsg` | P7 PROVEN | step 1 plan, Task 9 |
| `G-digest` | P12 PROVEN | step 1 plan, Task 1 |
| `G-ask` | the list of modes in which P1 is PROVEN (may be empty); `plan` mode is not in it, because it was not measured | step 3 plan |
| `G-allow` | P3 PROVEN | step 3 plan |
| `G-refuse` | P4 and P4b PROVEN. This opens the mechanism only (a refusal leaves nothing behind; an approved rewrite runs as shown). The design's own acceptance test in 9.4 is the step 3 plan's | step 3 plan |
| `G-session` | P5 PROVEN | step 3 plan |
| `G-subagent` | P6 and P6b PROVEN | step 3 plan |
| `G-terminal` | P11 PROVEN | step 3 plan |

P1-ps, P9, P10, P13 and P14 open no gate: the step 3 plan reads their rows.

- [ ] **Step 3: In the design, replace** the sentence "The first step of the build proves every row it relies on in a real session (section 12). Each has a stated fallback." with one that points at the record and gives its date.

- [ ] **Step 4: Commit.**

```
docs(update): record the step-0 proofs for the update notice design
```
