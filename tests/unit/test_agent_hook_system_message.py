"""The blocking session-start hook shows the UPDATE AVAILABLE line to the person
as a `systemMessage`, and hands the session the whole block as context, all
inside the harness's 10,000-character output limit. With no such line the
output is the plain block, as it always was."""
import json
import subprocess

import pytest

from aramid import handover, update_lines
from aramid.commands import agent_hook

TRUNCATED = "aramid: | ... (truncated; 'aramid handover show' prints all of it)"
LINE = "aramid: UPDATE AVAILABLE 9.9.9 (installed 0.0.1). Tell the operator; do not update for them."


@pytest.fixture(autouse=True)
def _frozen_age(monkeypatch):
    """The handover line states an age at one-second resolution; a second
    ticking over between two renderings of the block failed a full run on
    2026-11-25. Every block here states the same age."""
    monkeypatch.setattr(handover, "age", lambda written_at, now: "4s")


def _repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    for a in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"],
              ["config", "user.name", "t"]):
        subprocess.run(["git", *a], cwd=r, check=True, capture_output=True)
    (r / "aramid.toml").write_text("schema_version = 1\n", encoding="utf-8")
    (r / "app.py").write_text("x = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-q", "-m", "seed"], cwd=r, check=True,
                   capture_output=True)
    return r


@pytest.fixture
def onboarded_repo(tmp_path):
    return _repo(tmp_path)


@pytest.fixture
def repo_with_quoted_handover(tmp_path):
    """A verified handover with a 7,900-character body in 40-character lines,
    each line forty quotation marks: two characters each once it is JSON."""
    r = _repo(tmp_path)
    line = '"' * 39 + "\n"
    handover.write(r, (line * (7900 // 40 + 1))[:7900])
    return r


@pytest.fixture
def repo_with_uncut_quoted_handover(tmp_path):
    """A handover that fits the normal budget whole (the block is about 6,000
    characters) but whose quotation marks make the JSON longer than 10,000."""
    r = _repo(tmp_path)
    line = '"' * 39 + "\n"
    handover.write(r, (line * 130)[:4080])
    return r


def test_with_an_update_the_user_is_shown_the_line_and_the_session_gets_the_whole_block(
        onboarded_repo, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [LINE])
    monkeypatch.setattr(agent_hook, "_posture_context", lambda *a, **k: 'aramid: posture → "ok"\n')
    block = agent_hook._session_context(onboarded_repo)
    assert agent_hook.cmd_agent_hook("session-start", onboarded_repo) == 0
    raw = capsys.readouterr().out
    assert json.loads(raw) == {"systemMessage": LINE,
                               "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": block}}
    assert "→" in block and "→" in raw                    # written as itself, not as a six-character escape


def test_the_whole_output_stays_inside_the_harness_limit(repo_with_quoted_handover, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [LINE])
    unshrunk = agent_hook._session_context(repo_with_quoted_handover)
    assert len(json.dumps(unshrunk, ensure_ascii=False)) > 10_000          # the control: as it is, it would not fit
    assert agent_hook.cmd_agent_hook("session-start", repo_with_quoted_handover) == 0
    raw = capsys.readouterr().out
    out = json.loads(raw)
    block = out["hookSpecificOutput"]["additionalContext"]
    assert len(raw) <= 10_000 and out["systemMessage"] == LINE
    assert block.split("\n")[:3] == [*agent_hook._FIXED, LINE] and TRUNCATED in block
    assert len(block) < len(unshrunk)                     # a re-render happened: the block is shorter


def test_a_block_that_cannot_be_made_to_fit_goes_out_as_plain_text(repo_with_quoted_handover, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [LINE])
    monkeypatch.setattr(agent_hook, "_HOOK_OUTPUT_LIMIT", 50)              # nothing fits in fifty characters
    assert agent_hook.cmd_agent_hook("session-start", repo_with_quoted_handover) == 0
    out = capsys.readouterr().out
    assert out.startswith(agent_hook._FIXED[0]) and LINE in out            # plain text: the session still has it


def test_a_line_that_only_looks_like_an_update_in_the_block_is_not_shown_to_the_user(onboarded_repo, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [])
    monkeypatch.setattr(agent_hook, "_posture_context", lambda *a, **k: LINE + "\n")
    assert agent_hook.cmd_agent_hook("session-start", onboarded_repo) == 0
    out = capsys.readouterr().out
    assert out.startswith(agent_hook._FIXED[0]) and LINE in out        # plain text, not JSON


def test_without_an_update_the_output_is_the_plain_block(onboarded_repo, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: ["aramid: some other line"])
    assert agent_hook.cmd_agent_hook("session-start", onboarded_repo) == 0
    assert capsys.readouterr().out == agent_hook._session_context(onboarded_repo)


def test_only_the_update_line_is_shown_when_another_line_comes_with_it(onboarded_repo, monkeypatch, capsys):
    other = "aramid: the release check is failing; `aramid status` says why."
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [other, LINE])
    assert agent_hook.cmd_agent_hook("session-start", onboarded_repo) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["systemMessage"] == LINE and other in out["hookSpecificOutput"]["additionalContext"]


def test_a_failure_while_building_the_json_leaves_the_plain_block(onboarded_repo, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [LINE])
    monkeypatch.setattr(agent_hook, "_HOOK_OUTPUT_LIMIT", "not a number")  # the measuring raises
    assert agent_hook.cmd_agent_hook("session-start", onboarded_repo) == 0
    out = capsys.readouterr().out
    assert out.startswith(agent_hook._FIXED[0]) and LINE in out


def test_the_update_line_is_built_from_the_constant_the_hook_recognises(monkeypatch):
    from aramid import release_check
    monkeypatch.setattr(release_check, "enabled", lambda: True)
    monkeypatch.setattr(release_check, "read_record", lambda: None)
    monkeypatch.setattr(release_check, "available", lambda installed, record: "9.9.9")
    monkeypatch.setattr(release_check, "is_stale", lambda record, now: False)
    got = update_lines.session_lines(None, installed="0.0.1", now=0.0)
    assert got[0].startswith(update_lines.UPDATE_AVAILABLE)


def test_a_handover_that_is_not_cut_at_the_normal_budget_is_still_shrunk_to_fit(
        repo_with_uncut_quoted_handover, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [LINE])
    unshrunk = agent_hook._session_context(repo_with_uncut_quoted_handover)
    assert TRUNCATED not in unshrunk and len(unshrunk) < agent_hook._SESSION_BUDGET - 2000
    assert len(json.dumps(unshrunk, ensure_ascii=False)) > 10_000    # the control: the first JSON is over
    assert agent_hook.cmd_agent_hook("session-start", repo_with_uncut_quoted_handover) == 0
    raw = capsys.readouterr().out
    out = json.loads(raw)
    assert len(raw) <= 10_000 and out["systemMessage"] == LINE
    assert len(out["hookSpecificOutput"]["additionalContext"]) < len(unshrunk)


def test_a_re_render_gathers_nothing_again(repo_with_quoted_handover, monkeypatch, capsys):
    calls = []
    real = agent_hook._handover_lines

    def lines(*a, **k):
        calls.append("session_lines")
        return [LINE]

    def posture(*a, **k):
        calls.append("posture")
        return "aramid: posture\n"

    def handover_lines(*a, **k):
        calls.append("handover")
        return real(*a, **k)
    monkeypatch.setattr(update_lines, "session_lines", lines)
    monkeypatch.setattr(agent_hook, "_posture_context", posture)
    monkeypatch.setattr(agent_hook, "_handover_lines", handover_lines)
    assert agent_hook.cmd_agent_hook("session-start", repo_with_quoted_handover) == 0
    out = json.loads(capsys.readouterr().out)
    assert TRUNCATED in out["hookSpecificOutput"]["additionalContext"]    # it did need a re-render
    assert sorted(calls) == ["handover", "posture", "session_lines"]


def test_a_line_the_ledger_part_gives_only_once_is_in_the_printed_context_after_a_re_render(
        repo_with_quoted_handover, monkeypatch, capsys):
    given = []

    def posture(*a, **k):
        if given:
            return ""
        given.append(1)
        return "aramid: FLEET NOTICE shown once\n"
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [LINE])
    monkeypatch.setattr(agent_hook, "_posture_context", posture)
    assert agent_hook.cmd_agent_hook("session-start", repo_with_quoted_handover) == 0
    block = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "aramid: FLEET NOTICE shown once\n" in block and TRUNCATED in block


def test_the_final_line_break_counts_as_two_characters(onboarded_repo, monkeypatch, capsys):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [LINE])
    assert agent_hook.cmd_agent_hook("session-start", onboarded_repo) == 0
    raw = capsys.readouterr().out
    n = len(raw) - 1                                  # the JSON without its line break
    monkeypatch.setattr(agent_hook, "_HOOK_OUTPUT_LIMIT", n + 1)
    assert agent_hook.cmd_agent_hook("session-start", onboarded_repo) == 0
    assert capsys.readouterr().out != raw             # not printed as it is: n + 2 would not fit
    monkeypatch.setattr(agent_hook, "_HOOK_OUTPUT_LIMIT", n + 2)
    assert agent_hook.cmd_agent_hook("session-start", onboarded_repo) == 0
    assert capsys.readouterr().out == raw


def _scripted_render(monkeypatch, blocks, line=None):
    """Replace the gathering and the rendering: each render call returns the
    next block with a real UPDATE AVAILABLE line (or `line`), and the calls
    are recorded."""
    line = line or f"{update_lines.UPDATE_AVAILABLE}9.9.9 (installed 0.0.1)."
    calls = []

    def render(gathered, git_missing, budget):
        calls.append(budget)
        return blocks[len(calls) - 1], line
    monkeypatch.setattr(agent_hook, "_gather_session", lambda repo: object())
    monkeypatch.setattr(agent_hook, "_render_session", render)
    return calls


OVER = ['"' * 9000 + str(n) for n in range(5)]     # as JSON each is far over the limit
FITS = "short block"


def test_a_block_that_fits_on_the_fourth_measurement_goes_out_as_json(onboarded_repo, monkeypatch):
    calls = _scripted_render(monkeypatch, [OVER[0], OVER[1], OVER[2], FITS])
    out = json.loads(agent_hook._session_output(onboarded_repo, git_missing=False))
    assert out["hookSpecificOutput"]["additionalContext"] == FITS
    assert len(calls) == 4                            # the first rendering and three re-renders


def test_a_block_that_would_fit_only_on_a_fifth_measurement_goes_out_plain(onboarded_repo, monkeypatch):
    _scripted_render(monkeypatch, [*OVER[:4], FITS])
    assert agent_hook._session_output(onboarded_repo, git_missing=False) == OVER[0]


EMOJI = chr(0x1F600)                                   # one character, two UTF-16 units


def _measured(text):
    """UTF-16 code units, counted without the code under test."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _as_json(line, block):
    return json.dumps({"systemMessage": line,
                       "hookSpecificOutput": {"hookEventName": "SessionStart",
                                              "additionalContext": block}},
                      ensure_ascii=False)


def test_the_output_limit_counts_an_emoji_as_two(tmp_path, monkeypatch, capsys):
    r = _repo(tmp_path)
    handover.write(r, (EMOJI * 20 + '"' * 10 + "\n") * 130)
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: [LINE])
    unshrunk = agent_hook._session_context(r)
    first = _as_json(LINE, unshrunk)
    # The controls, on the first rendering: the block itself is not cut by either count,
    assert TRUNCATED not in unshrunk and _measured(unshrunk) <= agent_hook._SESSION_BUDGET
    assert _measured(first) > 10_000                  # its JSON is over the limit in units,
    assert len(first) + 2 <= 10_000                   # and was within it counted in characters
    assert agent_hook.cmd_agent_hook("session-start", r) == 0
    raw = capsys.readouterr().out
    assert _measured(raw) + 1 <= 10_000               # the final line break counts as two
    assert json.loads(raw)["systemMessage"] == LINE
    assert _measured(raw) < _measured(first)


def test_the_second_rendering_gets_the_first_blocks_units_less_the_excess(onboarded_repo, monkeypatch):
    first = EMOJI * 100 + '"' * 9000
    # Emoji in the line too: it is in the JSON and not in the block, so two
    # lengths both counted in characters do not cancel.
    line = f"{update_lines.UPDATE_AVAILABLE}9.9.9 " + EMOJI * 50
    calls = _scripted_render(monkeypatch, [first, FITS], line)
    agent_hook._session_output(onboarded_repo, git_missing=False)
    excess = _measured(_as_json(line, first)) + 2 - 10_000
    assert excess > 0
    assert calls[1] == _measured(first) - excess
