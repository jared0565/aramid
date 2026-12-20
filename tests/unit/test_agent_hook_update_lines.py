"""The update lines in the SessionStart block (update notice plan, Task 5):
after the two fixed lines, built before the ledger is opened, costing nothing
when they fail, counted in the block's budget, and never loading the module
that makes requests."""
import subprocess
import sys

import pytest

from aramid import handover, update_lines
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


def test_the_blocking_hook_never_loads_the_module_that_makes_requests(onboarded_repo, checkout_env):
    """In a child process: this process has imported it already, for other tests.
    The child runs with the check ON (the switch removed from its environment),
    or the path that could load the request module never runs there."""
    env = {k: v for k, v in checkout_env.items() if k != "ARAMID_UPDATE_CHECK"}
    out = subprocess.run(
        [sys.executable, "-P", "-c",
         "import sys; from pathlib import Path; from aramid.commands import agent_hook;"
         " agent_hook._session_context(Path(sys.argv[1])); print('aramid.release_fetch' in sys.modules)",
         str(onboarded_repo)],
        env=env, capture_output=True, text=True, check=True, timeout=120).stdout.strip()
    assert out == "False"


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


def test_in_a_repo_with_nothing_to_say_the_block_is_what_it_was(onboarded_repo):
    block = agent_hook._session_context(onboarded_repo)
    assert block.split("\n")[2].startswith("aramid: open findings")


def test_the_block_stays_inside_its_budget_with_a_long_handover(monkeypatch, repo_with_long_handover):
    monkeypatch.setattr(update_lines, "session_lines", lines(["aramid: " + "x" * 300] * 3))
    assert len(agent_hook._session_context(repo_with_long_handover)) <= agent_hook._SESSION_BUDGET
