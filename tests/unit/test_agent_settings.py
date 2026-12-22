"""unit: agent_settings -- aramid's entries in .claude/settings.json.
Own-entry-by-marker merge: foreign hook entries are preserved structurally
intact, aramid's own entry is rewritten to the current template, and a file
that cannot be parsed is never written."""
import json
import shutil

import pytest

from aramid import agent_settings
from aramid.commands import doctor as doctor_cmd


def _read(tmp_path):
    return json.loads(
        (tmp_path / ".claude" / "settings.json").read_text(encoding="utf-8"))


def _write(tmp_path, data):
    p = tmp_path / ".claude" / "settings.json"
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return p


GRAPHITE_PRE = {"matcher": "Grep|Glob|Bash|PowerShell", "hooks": [
    {"type": "command",
     "command": "python -P -m graphite agent-hook pre-tool-use --mode strict"}]}
GRAPHITE_SESSION = {"hooks": [
    {"type": "command",
     "command": "python -P -m graphite agent-hook session-start"}]}


def test_created_when_absent(tmp_path):
    assert agent_settings.merge_claude_settings(tmp_path) == "created"
    data = _read(tmp_path)
    assert data == {"hooks": {
        "SessionStart": [
            {"hooks": [{"type": "command",
                        "command": agent_settings.SESSION_START_COMMAND},
                       {"type": "command",
                        "command": agent_settings.RELEASE_CHECK_COMMAND,
                        "async": True}]}],
        "PreToolUse": [
            {"matcher": "Bash|PowerShell",
             "hooks": [{"type": "command",
                        "command": agent_settings.PRE_TOOL_USE_COMMAND}]}],
    }}


def test_merge_preserves_foreign_entries(tmp_path):
    _write(tmp_path, {"hooks": {"PreToolUse": [GRAPHITE_PRE],
                                "SessionStart": [GRAPHITE_SESSION]}})

    assert agent_settings.merge_claude_settings(tmp_path) == "updated"

    data = _read(tmp_path)
    assert data["hooks"]["PreToolUse"] == [GRAPHITE_PRE,
        {"matcher": "Bash|PowerShell",
         "hooks": [{"type": "command",
                    "command": agent_settings.PRE_TOOL_USE_COMMAND}]}]
    assert data["hooks"]["SessionStart"][0] == GRAPHITE_SESSION
    assert data["hooks"]["SessionStart"][1]["hooks"][0]["command"] == (
        agent_settings.SESSION_START_COMMAND)


def test_second_merge_is_unchanged_and_byte_identical(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)
    first = (tmp_path / ".claude" / "settings.json").read_bytes()

    assert agent_settings.merge_claude_settings(tmp_path) == "unchanged"
    assert (tmp_path / ".claude" / "settings.json").read_bytes() == first


def test_tampered_own_entry_is_rewritten(tmp_path):
    # The -P-stripping attack: an aramid-named entry whose command lost the
    # flag is rewritten to the template on the next init.
    _write(tmp_path, {"hooks": {"SessionStart": [
        {"hooks": [{"type": "command",
                    "command": "python -m aramid agent-hook session-start"}]}]}})

    assert agent_settings.merge_claude_settings(tmp_path) == "updated"
    cmds = [h["command"]
            for e in _read(tmp_path)["hooks"]["SessionStart"]
            for h in e["hooks"]]
    assert cmds == [agent_settings.SESSION_START_COMMAND,
                    agent_settings.RELEASE_CHECK_COMMAND]


def test_unparseable_is_never_written(tmp_path):
    p = tmp_path / ".claude" / "settings.json"
    p.parent.mkdir()
    p.write_text("{not json", encoding="utf-8")

    assert agent_settings.merge_claude_settings(tmp_path) == "unparseable"
    assert p.read_text(encoding="utf-8") == "{not json"


def test_wrong_shape_is_never_written(tmp_path):
    p = _write(tmp_path, {"hooks": {"SessionStart": "a string, not a list"}})
    before = p.read_bytes()

    assert agent_settings.merge_claude_settings(tmp_path) == "unparseable"
    assert p.read_bytes() == before


def test_remove_strips_only_aramid_entries(tmp_path):
    _write(tmp_path, {"hooks": {"PreToolUse": [GRAPHITE_PRE],
                                "SessionStart": [GRAPHITE_SESSION]}})
    agent_settings.merge_claude_settings(tmp_path)

    assert agent_settings.remove_claude_settings(tmp_path) == "removed"

    data = _read(tmp_path)
    assert data == {"hooks": {"PreToolUse": [GRAPHITE_PRE],
                              "SessionStart": [GRAPHITE_SESSION]}}


def test_remove_deletes_file_that_was_only_aramid(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)

    assert agent_settings.remove_claude_settings(tmp_path) == "removed"
    assert not (tmp_path / ".claude" / "settings.json").exists()
    assert (tmp_path / ".claude").is_dir()  # the directory is not ours to delete


def test_remove_absent_and_unparseable(tmp_path):
    assert agent_settings.remove_claude_settings(tmp_path) == "absent"

    p = tmp_path / ".claude" / "settings.json"
    p.parent.mkdir()
    p.write_text("{not json", encoding="utf-8")
    assert agent_settings.remove_claude_settings(tmp_path) == "unparseable"
    assert p.read_text(encoding="utf-8") == "{not json"


def test_settings_state_grades_every_shape(tmp_path):
    assert agent_settings.settings_state(tmp_path) == "absent"

    agent_settings.merge_claude_settings(tmp_path)
    assert agent_settings.settings_state(tmp_path) == "ok"

    # tampered: aramid-named entry, command differs from every known template
    _write(tmp_path, {"hooks": {"SessionStart": [
        {"hooks": [{"type": "command",
                    "command": "python -m aramid agent-hook session-start"}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"

    p = tmp_path / ".claude" / "settings.json"
    p.write_text("{not json", encoding="utf-8")
    assert agent_settings.settings_state(tmp_path) == "unparseable"


def test_settings_state_stale_via_known_prior(tmp_path, monkeypatch):
    # Simulate a future template change: the old command joins
    # KNOWN_PRIOR_COMMANDS and grades "stale", not "tampered".
    old = "python -P -m aramid agent-hook session-start --old-flag"
    monkeypatch.setattr(agent_settings, "KNOWN_PRIOR_COMMANDS",
                        {"SessionStart": (old,)})
    _write(tmp_path, {"hooks": {"SessionStart": [
        {"hooks": [{"type": "command", "command": old}]}]}})

    assert agent_settings.settings_state(tmp_path) == "stale"


def test_settings_states_constant_is_exhaustive():
    assert set(agent_settings.SETTINGS_STATES) == {
        "ok", "absent", "stale", "tampered", "unparseable"}


def test_every_settings_state_has_a_doctor_detail():
    assert set(doctor_cmd._AGENT_SETTINGS_DETAIL) == set(agent_settings.SETTINGS_STATES)


def test_doctor_settings_lines_render_ok_and_tampered(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)
    assert doctor_cmd.agent_settings_lines(tmp_path) == [
        "  OK   settings   ok: aramid agent hooks registered (SessionStart"
        " + PreToolUse, .claude/settings.json)",
    ]

    _write(tmp_path, {"hooks": {"SessionStart": [
        {"hooks": [{"type": "command",
                    "command": "python -m aramid agent-hook session-start"}]}]}})
    assert doctor_cmd.agent_settings_lines(tmp_path) == [
        "  WARN settings   tampered: an aramid-named hook entry differs"
        " from the template for its event -- treat as tampering; re-run"
        " `aramid init` to rewrite it and investigate how it changed",
    ]


@pytest.mark.real_interpreter_probe
def test_agent_interpreter_lines_no_python_on_path(monkeypatch):
    # PATH has no `python` at all -- the generated hook command cannot run,
    # and nothing else would say why. Marked real_interpreter_probe: this
    # calls agent_interpreter_lines() directly and must bypass the
    # suite-wide autouse stub (tests/conftest.py) to exercise it for real.
    monkeypatch.setattr(shutil, "which", lambda name: None)

    assert doctor_cmd.agent_interpreter_lines() == [
        "  WARN interpreter no `python` on PATH -- the generated"
        " agent-hook command cannot run; install one or adjust PATH",
    ]


def test_template_covers_both_events():
    assert set(agent_settings.TEMPLATE_COMMANDS) == {"SessionStart", "PreToolUse"}
    assert agent_settings.TEMPLATE_COMMANDS["SessionStart"] == (
        agent_settings.SESSION_START_COMMAND,
        agent_settings.RELEASE_CHECK_COMMAND)
    assert (agent_settings.RELEASE_CHECK_COMMAND
            == "python -P -m aramid agent-hook release-check")
    assert agent_settings.TEMPLATE_HOOK_EXTRAS == {
        agent_settings.RELEASE_CHECK_COMMAND: {"async": True}}
    assert agent_settings.TEMPLATE_COMMANDS["PreToolUse"] == (
        agent_settings.PRE_TOOL_USE_COMMAND,)
    assert (agent_settings.PRE_TOOL_USE_COMMAND
            == "python -P -m aramid agent-hook pre-tool-use")
    # Nothing joins the prior set for session-start: it stays current.
    assert agent_settings.KNOWN_PRIOR_COMMANDS == {}


def test_merge_writes_both_events(tmp_path):
    assert agent_settings.merge_claude_settings(tmp_path) == "created"
    data = json.loads((tmp_path / ".claude" / "settings.json")
                      .read_text(encoding="utf-8"))
    assert data["hooks"]["SessionStart"] == [
        {"hooks": [{"type": "command",
                    "command": agent_settings.SESSION_START_COMMAND},
                   {"type": "command",
                    "command": agent_settings.RELEASE_CHECK_COMMAND,
                    "async": True}]}]
    assert data["hooks"]["PreToolUse"] == [
        {"matcher": "Bash|PowerShell",
         "hooks": [{"type": "command",
                    "command": agent_settings.PRE_TOOL_USE_COMMAND}]}]


def test_merge_repairs_entry_moved_to_wrong_event(tmp_path):
    """An owned entry hand-moved under a foreign event is swept, and the
    template entries land under their own events -- init repairs the move."""
    _write(tmp_path, {"hooks": {"Stop": [
        {"hooks": [{"type": "command",
                    "command": agent_settings.SESSION_START_COMMAND}]}]}})
    assert agent_settings.merge_claude_settings(tmp_path) == "updated"
    data = json.loads((tmp_path / ".claude" / "settings.json")
                      .read_text(encoding="utf-8"))
    assert "Stop" not in data["hooks"]          # emptied foreign array dropped
    assert set(data["hooks"]) == {"SessionStart", "PreToolUse"}


def test_sub2_consumer_grades_stale_not_ok_not_tampered(tmp_path):
    """The designed rollout: a repo that ran the sub-2 init has only the
    SessionStart entry -- every owned command is known for its event, the
    per-event sets differ -> stale (re-run init), never tampered."""
    _write(tmp_path, {"hooks": {"SessionStart": [
        {"hooks": [{"type": "command",
                    "command": agent_settings.SESSION_START_COMMAND}]}]}})
    assert agent_settings.settings_state(tmp_path) == "stale"


def test_moved_entry_grades_tampered(tmp_path):
    """Event-bound grading: the session-start command sitting under
    PreToolUse matches no known template FOR THAT EVENT -> tampered."""
    _write(tmp_path, {"hooks": {"PreToolUse": [
        {"matcher": "Bash|PowerShell",
         "hooks": [{"type": "command",
                    "command": agent_settings.SESSION_START_COMMAND}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_respaced_owned_command_still_owned_and_ok(tmp_path):
    """Whitespace-variant ownership gap (carried hard requirement): a
    command respaced by another tool still carries the marker after
    normalization and grades against the template on normalized text."""
    _write(tmp_path, {"hooks": {
        "SessionStart": [{"hooks": [{
            "type": "command",
            "command": "python  -P  -m aramid   agent-hook session-start"}, {
            "type": "command",
            "command": "python -P -m aramid  agent-hook   release-check",
            "async": True}]}],
        "PreToolUse": [{"matcher": "Bash|PowerShell",
                        "hooks": [{
            "type": "command",
            "command": "python -P -m  aramid agent-hook  pre-tool-use"}]}],
    }})
    assert agent_settings.settings_state(tmp_path) == "ok"


def test_uninstall_sweeps_pre_tool_use_entry_too(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)
    assert agent_settings.remove_claude_settings(tmp_path) == "removed"
    assert not (tmp_path / ".claude" / "settings.json").exists()


def test_pre_tool_use_narrowed_matcher_grades_tampered(tmp_path):
    """Matcher divergence is the same defeat class as stripping -P: the
    command text is untouched, but the entry now fires on fewer tool
    calls (PowerShell drops off Windows)."""
    _write(tmp_path, {"hooks": {"PreToolUse": [
        {"matcher": "Bash",
         "hooks": [{"type": "command",
                    "command": agent_settings.PRE_TOOL_USE_COMMAND}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_pre_tool_use_missing_matcher_grades_tampered(tmp_path):
    """A PreToolUse entry with no matcher key at all fires on every tool
    call, not just Bash|PowerShell -- also tampered, not merely stale."""
    _write(tmp_path, {"hooks": {"PreToolUse": [
        {"hooks": [{"type": "command",
                    "command": agent_settings.PRE_TOOL_USE_COMMAND}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_session_start_added_matcher_grades_tampered(tmp_path):
    """SessionStart entries carry no matcher in the template; one added by
    hand grades tampered even though the command is exactly current."""
    _write(tmp_path, {"hooks": {"SessionStart": [
        {"matcher": "startup",
         "hooks": [{"type": "command",
                    "command": agent_settings.SESSION_START_COMMAND}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_pre_tool_use_hook_timeout_grades_tampered(tmp_path):
    """A hand-added `timeout` starves the deny path (config load + git
    subprocess) until the harness's own hook timeout fails it open -- same
    command text, same matcher, defeated anyway. Full-object style: the
    whole owned entry is written exactly as an operator's hand-edit would
    leave it, not just the one key under test."""
    _write(tmp_path, {"hooks": {"PreToolUse": [
        {"matcher": "Bash|PowerShell",
         "hooks": [{"type": "command",
                    "command": agent_settings.PRE_TOOL_USE_COMMAND,
                    "timeout": 1}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_pre_tool_use_disabled_type_grades_tampered(tmp_path):
    """A hook `type` other than "command" never fires at all -- command
    text and matcher are both untouched."""
    _write(tmp_path, {"hooks": {"PreToolUse": [
        {"matcher": "Bash|PowerShell",
         "hooks": [{"type": "disabled",
                    "command": agent_settings.PRE_TOOL_USE_COMMAND}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_pre_tool_use_hook_extra_key_grades_tampered(tmp_path):
    """An extra hook-level key (e.g. `env`) is the same defeat class as
    `timeout`: this repo's own template never writes one."""
    _write(tmp_path, {"hooks": {"PreToolUse": [
        {"matcher": "Bash|PowerShell",
         "hooks": [{"type": "command",
                    "command": agent_settings.PRE_TOOL_USE_COMMAND,
                    "env": {}}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_pre_tool_use_entry_level_extra_key_grades_tampered(tmp_path):
    """An extra ENTRY-level key (sitting beside `matcher`/`hooks`, not
    inside a hook dict) grades tampered too."""
    _write(tmp_path, {"hooks": {"PreToolUse": [
        {"matcher": "Bash|PowerShell", "timeout": 5,
         "hooks": [{"type": "command",
                    "command": agent_settings.PRE_TOOL_USE_COMMAND}]}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_session_start_entry_level_extra_key_grades_tampered(tmp_path):
    _write(tmp_path, {"hooks": {"SessionStart": [
        {"hooks": [{"type": "command",
                    "command": agent_settings.SESSION_START_COMMAND}],
         "env": {}}]}})
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_exact_template_shape_still_grades_ok(tmp_path):
    """The shape check must not false-positive on the shape init itself
    writes -- the merge's own template is the ground truth."""
    agent_settings.merge_claude_settings(tmp_path)
    assert agent_settings.settings_state(tmp_path) == "ok"


def test_merge_leaves_untouched_foreign_array_alone(tmp_path):
    """An empty foreign event array holding nothing of ours is preserved,
    not swept and rewritten just because the merge looked at it."""
    _write(tmp_path, {"hooks": {"Stop": []}})
    assert agent_settings.merge_claude_settings(tmp_path) == "updated"
    data = _read(tmp_path)
    assert data["hooks"]["Stop"] == []


def test_the_session_start_entry_carries_the_background_check(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)
    assert _read(tmp_path)["hooks"]["SessionStart"][0]["hooks"] == [
        {"type": "command", "command": agent_settings.SESSION_START_COMMAND},
        {"type": "command", "command": agent_settings.RELEASE_CHECK_COMMAND, "async": True}]
    assert agent_settings.settings_state(tmp_path) == "ok"


def test_settings_from_before_the_background_check_are_stale_and_a_merge_repairs_them(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)
    data = _read(tmp_path)
    del data["hooks"]["SessionStart"][0]["hooks"][1]            # what an aramid from before this task wrote
    _write(tmp_path, data)
    assert agent_settings.settings_state(tmp_path) == "stale"
    agent_settings.merge_claude_settings(tmp_path)
    assert agent_settings.settings_state(tmp_path) == "ok"


def test_the_background_check_made_blocking_by_hand_is_tampering(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)
    data = _read(tmp_path)
    del data["hooks"]["SessionStart"][0]["hooks"][1]["async"]
    _write(tmp_path, data)
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_the_background_check_switched_to_false_by_hand_is_tampering(tmp_path):
    """Added beside the brief's tests: the key is still there, its value is
    not the template's."""
    agent_settings.merge_claude_settings(tmp_path)
    data = _read(tmp_path)
    data["hooks"]["SessionStart"][0]["hooks"][1]["async"] = False
    _write(tmp_path, data)
    assert agent_settings.settings_state(tmp_path) == "tampered"


@pytest.mark.parametrize("value", [1, 1.0])
def test_a_background_flag_that_only_equals_true_is_tampering(tmp_path, value):
    """`1 == True` and `1.0 == True` in Python: the value must be the
    template's own, type included."""
    agent_settings.merge_claude_settings(tmp_path)
    data = _read(tmp_path)
    data["hooks"]["SessionStart"][0]["hooks"][1]["async"] = value
    _write(tmp_path, data)
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_the_blocking_hook_made_background_by_hand_is_tampering(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)
    data = _read(tmp_path)
    data["hooks"]["SessionStart"][0]["hooks"][0]["async"] = True
    _write(tmp_path, data)
    assert agent_settings.settings_state(tmp_path) == "tampered"


def test_a_respaced_background_command_still_finds_its_extras(tmp_path):
    agent_settings.merge_claude_settings(tmp_path)
    data = _read(tmp_path)
    data["hooks"]["SessionStart"][0]["hooks"][1]["command"] = agent_settings.RELEASE_CHECK_COMMAND.replace(" ", "  ")
    _write(tmp_path, data)
    assert agent_settings.settings_state(tmp_path) == "ok"


@pytest.mark.real_interpreter_probe
def test_agent_interpreter_lines_cannot_import_aramid(monkeypatch):
    # PATH's `python` exists but can't import aramid -- the session-start
    # entry would error at every session start, outside the fail-open
    # boundary `agent_hook.cmd_agent_hook` itself provides. Marked
    # real_interpreter_probe: see test_agent_interpreter_lines_no_python_on_path.
    exe = r"C:\fake\python.exe"
    monkeypatch.setattr(shutil, "which", lambda name: exe)

    class _Stub:
        returncode = 1

    monkeypatch.setattr(doctor_cmd.subprocess, "run", lambda *a, **k: _Stub())

    assert doctor_cmd.agent_interpreter_lines() == [
        f"  WARN interpreter `python` on PATH ({exe}) cannot import"
        f" aramid -- the agent-hook entry in .claude/settings.json will"
        f" error at every session start; `pip install aramid` into that"
        f" interpreter or fix PATH",
    ]


def test_an_event_the_template_has_no_hook_for_is_refused():
    with pytest.raises(ValueError, match="NoSuchEvent"):
        agent_settings._template_entry("NoSuchEvent")
