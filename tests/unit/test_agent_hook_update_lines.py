"""The update lines in the SessionStart block (update notice plan, Task 5):
after the two fixed lines, built before the ledger is opened, costing nothing
when they fail, counted in the block's budget, and never loading the module
that makes requests."""
import json
import subprocess
import sys

import pytest

from aramid import agent_settings, handover, update_lines
from aramid.commands import agent_hook


@pytest.fixture(autouse=True)
def _frozen_age(monkeypatch):
    """Every block in this file states the same handover age. The age is in
    the block's first handover line at one-second resolution, and these
    tests compare one call's block with a later call's, or size a budget
    from its length: a second ticking over between the calls changed the
    line ("4s" -> "5s"), or its length ("9s" -> "10s"). It failed a full
    unit run 2026-11-25 (ValueError at the header lookup) and passes alone;
    with each age call one second later, three tests here failed exactly so.
    Operator decision 2026-11-25, "freeze the age in that file"."""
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
def repo_with_long_handover(tmp_path):
    """A verified handover with a 7,900-character body in 40-character lines
    holding arrows and quotation marks."""
    r = _repo(tmp_path)
    line = ('-> \u2192 "quoted" \u201cand\u201d ' * 3)[:39] + "\n"
    handover.write(r, (line * (7900 // 40 + 1))[:7900])
    return r


def lines(value):
    return lambda *a, **k: value


# Run in the child. The check thread's work (`release_check._run_check`, which
# `refresh` looks up when it runs) is replaced by a recorder first, so a hook
# that one day started a check would be counted and could not reach the
# network; `release_check` imports `release_fetch` only inside that function.
_CHILD = """\
import json, sys
from pathlib import Path
from aramid import release_check
calls = []
release_check._run_check = lambda *a, **k: (calls.append(1), (None, "timeout"))[1]
enabled = release_check.enabled()
from aramid.commands import agent_hook
agent_hook._session_context(Path(sys.argv[1]))
print(json.dumps({"enabled": enabled, "checks_started": len(calls),
                  "release_fetch_loaded": "aramid.release_fetch" in sys.modules}))
"""


def test_the_blocking_hook_never_loads_the_module_that_makes_requests(onboarded_repo, checkout_env,
                                                                     tmp_path):
    """In a child process: this process has imported it already, for other tests.
    The child runs with the check ON (the switch removed from its environment,
    and a home of its own, so no machine config can switch it off and nothing
    under the real `~/.aramid` is read or written), and proves it."""
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in checkout_env.items() if k != "ARAMID_UPDATE_CHECK"}
    env.update(USERPROFILE=str(home), HOME=str(home))
    out = subprocess.run(
        [sys.executable, "-P", "-c", _CHILD, str(onboarded_repo)],
        env=env, capture_output=True, text=True, check=True, timeout=120).stdout
    assert json.loads(out.strip().splitlines()[-1]) == {
        "enabled": True, "checks_started": 0, "release_fetch_loaded": False}


def test_the_update_line_comes_before_a_pending_handover(monkeypatch, repo_with_long_handover):
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: UPDATE-LINE"]))
    got = agent_hook._session_context(repo_with_long_handover).split("\n")
    assert got[:3] == [*agent_hook._FIXED, "aramid: UPDATE-LINE"]
    assert got[3].startswith("aramid: PENDING HANDOVER written ")


def test_a_raising_ledger_keeps_the_update_line_and_the_handover_in_order(monkeypatch,
                                                                         repo_with_long_handover):
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: UPDATE-LINE"]))
    monkeypatch.setattr(agent_hook, "_posture_context", lambda *a, **k: 1 / 0)
    got = agent_hook._session_context(repo_with_long_handover).splitlines()
    assert got[:3] == [*agent_hook._FIXED, "aramid: UPDATE-LINE"]
    assert got[3].startswith("aramid: PENDING HANDOVER written ")
    assert got[4].startswith("aramid: position now: ")
    assert got[5].startswith(agent_hook._BODY_PREFIX)
    assert got[-2] == agent_hook._TRUNCATED
    assert got[-1] == UNREAD


# The posture part when the ledger cannot be read and the block is printed
# anyway. Without it the block has no findings line and nothing saying why,
# which reads as "no open findings".
UNREAD = "aramid: the open findings could NOT be read, so none are shown here -- run: aramid status"


def test_a_raising_ledger_with_an_update_line_ends_the_block_saying_so(monkeypatch, onboarded_repo):
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: UPDATE-LINE"]))
    monkeypatch.setattr(agent_hook, "_posture_context", lambda *a, **k: 1 / 0)
    block = agent_hook._session_context(onboarded_repo)
    assert block == "".join(ln + "\n" for ln in [*agent_hook._FIXED, "aramid: UPDATE-LINE", UNREAD])


def test_a_raising_ledger_with_a_handover_alone_ends_the_block_saying_so(monkeypatch,
                                                                        repo_with_long_handover):
    monkeypatch.setattr(update_lines, "session_lines", lines([]))
    monkeypatch.setattr(agent_hook, "_posture_context", lambda *a, **k: 1 / 0)
    block = agent_hook._session_context(repo_with_long_handover)
    got = block.split("\n")
    assert got[2].startswith("aramid: PENDING HANDOVER written ")
    assert got[-3:] == [agent_hook._TRUNCATED, UNREAD, ""]
    assert block.count(UNREAD) == 1
    assert len(block) <= agent_hook._SESSION_BUDGET      # the line is counted in the budget


def test_a_raising_ledger_with_nothing_else_to_print_still_raises(monkeypatch, onboarded_repo):
    monkeypatch.setattr(update_lines, "session_lines", lines([]))
    monkeypatch.setattr(agent_hook, "_posture_context", lambda *a, **k: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        agent_hook._session_context(onboarded_repo)


def test_a_block_whose_ledger_was_read_does_not_say_it_could_not_be(monkeypatch,
                                                                   repo_with_long_handover):
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: UPDATE-LINE"]))
    block = agent_hook._session_context(repo_with_long_handover)
    assert "aramid: open findings" in block
    assert "could NOT be read" not in block


def test_the_update_lines_follow_the_two_fixed_lines(monkeypatch, onboarded_repo):
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: UPDATE-LINE"]))
    got = agent_hook._session_context(onboarded_repo).split("\n")
    assert got[:3] == [*agent_hook._FIXED, "aramid: UPDATE-LINE"]


def test_a_ledger_that_cannot_be_read_does_not_cost_the_update_lines(monkeypatch, onboarded_repo):
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: UPDATE-LINE"]))
    monkeypatch.setattr(agent_hook, "_posture_context", lambda *a, **k: 1 / 0)
    assert agent_hook._session_context(onboarded_repo).split("\n")[:3] == [*agent_hook._FIXED, "aramid: UPDATE-LINE"]


def test_update_lines_that_raise_cost_nothing_else(monkeypatch, onboarded_repo):
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: 1 / 0)
    assert agent_hook._session_context(onboarded_repo).startswith(agent_hook._FIXED[0])


def test_a_settings_grade_that_raises_costs_only_the_update_lines(monkeypatch, onboarded_repo):
    """The grade is read inside the update lines' guarded step. Moved out of
    it, a raising grade would take the whole blocking hook down."""
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: UPDATE-LINE"]))
    monkeypatch.setattr(agent_settings, "settings_state", lambda root: 1 / 0)
    block = agent_hook._session_context(onboarded_repo)
    got = block.split("\n")
    assert got[:2] == list(agent_hook._FIXED)
    assert got[2].startswith("aramid: open findings")
    assert "UPDATE-LINE" not in block


def test_the_session_is_told_a_background_check_runs_only_where_its_hook_is_installed(monkeypatch,
                                                                                      onboarded_repo):
    """Settings graded `ok` hold the background hook, so the blocking hook
    leaves the "call the tool" line to it; settings from before it (`stale`)
    do not, and the session is still asked."""
    asked = []
    monkeypatch.setattr(update_lines, "session_lines", lambda *a, **k: asked.append(k["background"]) or [])
    agent_settings.merge_claude_settings(onboarded_repo)
    agent_hook._session_context(onboarded_repo)
    data = json.loads((onboarded_repo / ".claude" / "settings.json").read_text(encoding="utf-8"))
    del data["hooks"]["SessionStart"][0]["hooks"][1]
    (onboarded_repo / ".claude" / "settings.json").write_text(json.dumps(data), encoding="utf-8")
    assert agent_settings.settings_state(onboarded_repo) == "stale"
    agent_hook._session_context(onboarded_repo)
    assert asked == [True, False]


def test_in_a_repo_with_nothing_to_say_the_block_is_what_it_was(onboarded_repo):
    block = agent_hook._session_context(onboarded_repo)
    assert block.split("\n")[2].startswith("aramid: open findings")


def test_the_block_stays_inside_its_budget_with_a_long_handover(monkeypatch, repo_with_long_handover):
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: " + "x" * 300] * 3))
    assert len(agent_hook._session_context(repo_with_long_handover)) <= agent_hook._SESSION_BUDGET
