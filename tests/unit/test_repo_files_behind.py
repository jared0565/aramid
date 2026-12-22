"""`repo_files.behind`: which of a repo's aramid-written files differ from what the
installed tool writes, and `init.aramid_md_as_recorded`, the text it compares
ARAMID.md with. The helpers and the `onboard` fixture are copied from
test_init_onboarding.py, which this file does not import."""
import subprocess
import sys

import pytest

from aramid import agent_files, agent_mcp, agent_settings, repo_files
from aramid.commands import doctor, init
from aramid.pipeline import GateResult
from aramid.runners.base import RunnerResult, ToolState


def _git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True)


def _repo(tmp_path, name="repo", *, seed="app.py"):
    r = tmp_path / name
    r.mkdir(parents=True)
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    if seed:
        (r / seed).write_text("def run(cmd):\n    exec(cmd)\n", encoding="utf-8")
        _git(r, "add", seed)
        _git(r, "commit", "-q", "-m", "seed")
    return r


def _present(root):
    return {
        "gitleaks": doctor.ToolStatus("gitleaks", True, "8.21.2"),
        "semgrep": doctor.ToolStatus("semgrep", True, "1.100.0"),
        "ruff": doctor.ToolStatus("ruff", True, "0.6.0"),
        "pip-audit": doctor.ToolStatus("pip-audit", True, "2.7.0"),
        "interpreter": doctor.ToolStatus("interpreter", True, sys.executable),
    }


@pytest.fixture
def onboard(monkeypatch):
    """Every tool run answered, so an onboarding costs no tool run."""
    monkeypatch.setattr(doctor, "probe_toolchain", _present)
    monkeypatch.setattr(init, "cmd_doctor",
                        lambda root, fix=False, during_init=False: 0)
    monkeypatch.setattr(init.gitleaks_runner, "run",
                        lambda ctx: RunnerResult("gitleaks", ToolState.MISSING))
    monkeypatch.setattr(init, "run_gate",
                        lambda root, gate, mode, cfg, ledger, *a, **kw:
                        GateResult(0, [], [], [], [], "f" * 32))


@pytest.fixture
def init_repo(tmp_path, onboard):
    r = _repo(tmp_path)
    assert init._init_one(r) == 0
    return r


def states(monkeypatch, *, blocks, settings, mcp, shims=(), relocated=(), md=None):
    monkeypatch.setattr(agent_files, "agent_block_states", lambda root: blocks)
    monkeypatch.setattr(agent_settings, "settings_state", lambda root: settings)
    monkeypatch.setattr(agent_mcp, "mcp_state", lambda root: mcp)
    monkeypatch.setattr(doctor, "probe_stale_shims", lambda root: list(shims))
    monkeypatch.setattr(doctor, "probe_relocated_shims", lambda root: list(relocated))
    monkeypatch.setattr(init, "aramid_md_as_recorded", lambda root: md)


def test_each_stale_surface_is_named_in_order(monkeypatch, tmp_path):
    states(monkeypatch, blocks=[("CLAUDE.md", "stale"), ("AGENTS.md", "ok")], settings="stale", mcp="stale")
    assert repo_files.behind(tmp_path) == ["CLAUDE.md block", "agent hooks", "MCP entry"]


@pytest.mark.parametrize("state", ["absent", "damaged", "unreadable", "tampered", "unparseable", "ok"])
def test_any_state_but_stale_is_left_to_doctor(monkeypatch, tmp_path, state):
    states(monkeypatch, blocks=[("CLAUDE.md", state)], settings=state, mcp=state)
    assert repo_files.behind(tmp_path) == []


def test_the_shims_and_aramid_md_are_named_too(monkeypatch, tmp_path):
    states(monkeypatch, blocks=[], settings="ok", mcp="ok", shims=["stale"], md="new\n")
    (tmp_path / "ARAMID.md").write_text("old\n", encoding="utf-8")
    assert repo_files.behind(tmp_path) == ["git hook shims", "ARAMID.md"]


def test_line_endings_alone_do_not_count(monkeypatch, tmp_path):
    states(monkeypatch, blocks=[], settings="ok", mcp="ok", md="a\nb\n")
    (tmp_path / "ARAMID.md").write_bytes(b"a\r\nb\r\n")
    assert repo_files.behind(tmp_path) == []


def test_an_aramid_md_that_is_missing_or_records_no_stack_is_left_to_doctor(monkeypatch, tmp_path):
    states(monkeypatch, blocks=[], settings="ok", mcp="ok", md=None)
    (tmp_path / "ARAMID.md").write_text("old\n", encoding="utf-8")
    assert repo_files.behind(tmp_path) == []


@pytest.mark.parametrize("relocated, want", [
    (["pre-commit in /elsewhere/hooks is STALE (written by 0.20.0)"], ["git hook shims"]),
    (["hooks directory is /elsewhere/hooks (moved by husky)"], [])])        # a line that reports, not a stale shim
def test_a_stale_shim_in_a_moved_hooks_directory_counts_too(monkeypatch, tmp_path, relocated, want):
    states(monkeypatch, blocks=[], settings="ok", mcp="ok", relocated=relocated)
    assert repo_files.behind(tmp_path) == want


def test_a_check_that_raises_contributes_nothing_and_stops_nothing_after_it(monkeypatch, tmp_path):
    states(monkeypatch, blocks=[("CLAUDE.md", "stale")], settings="ok", mcp="stale")
    monkeypatch.setattr(agent_settings, "settings_state", lambda root: 1 / 0)
    assert repo_files.behind(tmp_path) == ["CLAUDE.md block", "MCP entry"]


def test_an_aramid_md_that_cannot_be_read_contributes_nothing(monkeypatch, tmp_path):
    states(monkeypatch, blocks=[], settings="ok", mcp="ok", md="new\n")
    (tmp_path / "ARAMID.md").mkdir()
    assert repo_files.behind(tmp_path) == []


def test_it_renders_for_the_stack_the_file_records_and_never_detects(init_repo, monkeypatch):
    monkeypatch.setattr(init, "detect_stacks", lambda root: 1 / 0)
    monkeypatch.setattr(init, "detect_package_manager", lambda root: 1 / 0)
    text = (init_repo / "ARAMID.md").read_text(encoding="utf-8")
    assert init.aramid_md_as_recorded(init_repo).replace("\r\n", "\n") == text.replace("\r\n", "\n")


def test_what_else_is_on_this_disk_does_not_change_the_answer(init_repo):
    before = init.aramid_md_as_recorded(init_repo)
    (init_repo / "package.json").write_text("{}", encoding="utf-8")        # untracked: another machine has no such file
    (init_repo / "uv.lock").write_text("", encoding="utf-8")
    assert init.aramid_md_as_recorded(init_repo) == before


def test_a_file_that_records_no_stack_gives_no_text(init_repo, tmp_path):
    (init_repo / "ARAMID.md").write_text("# something else\n", encoding="utf-8")
    assert init.aramid_md_as_recorded(init_repo) is None
    assert init.aramid_md_as_recorded(tmp_path / "nowhere") is None


@pytest.mark.parametrize("only", [
    "- **Detected stack:** python\n",
    "- **Package manager:** uv\n"])
def test_a_file_that_records_only_one_of_the_two_header_lines_gives_no_text(tmp_path, only):
    # `or` -> `and` in the guard passed every other test here: each of them
    # gives the function both lines or neither.
    (tmp_path / "ARAMID.md").write_text("# ARAMID\n\n" + only, encoding="utf-8")
    assert init.aramid_md_as_recorded(tmp_path) is None


def test_a_recorded_stack_of_several_and_a_package_manager_are_rendered_back(tmp_path):
    init._write_aramid_md(tmp_path, {"python", "node"}, "uv")
    text = (tmp_path / "ARAMID.md").read_text(encoding="utf-8")
    assert init.aramid_md_as_recorded(tmp_path) == text
    init._write_aramid_md(tmp_path, set(), None)
    text = (tmp_path / "ARAMID.md").read_text(encoding="utf-8")
    assert init.aramid_md_as_recorded(tmp_path) == text


def test_a_freshly_onboarded_repo_has_nothing_behind(init_repo):
    assert repo_files.behind(init_repo) == []


def test_one_changed_line_in_aramid_md_is_named(init_repo):
    path = init_repo / "ARAMID.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nextra\n", encoding="utf-8")
    assert repo_files.behind(init_repo) == ["ARAMID.md"]


def test_the_hooks_directory_is_asked_of_git_once(init_repo, monkeypatch):
    from aramid import hooks
    real, keys = hooks._git_config, []
    monkeypatch.setattr(hooks, "_git_config", lambda root, key: keys.append(key) or real(root, key))
    repo_files.behind(init_repo)
    assert keys.count("core.hooksPath") == 1


def test_a_wanted_text_with_crlf_against_an_lf_file_does_not_count(monkeypatch, tmp_path):
    # The file is read in text mode, so CRLF on disk never reaches the compare;
    # this arm puts the CRLF on the wanted side, where only the normalising can help.
    states(monkeypatch, blocks=[], settings="ok", mcp="ok", md="a\r\nb\r\n")
    (tmp_path / "ARAMID.md").write_bytes(b"a\nb\n")
    assert repo_files.behind(tmp_path) == []


def test_a_module_that_cannot_be_imported_costs_only_its_own_check(monkeypatch, tmp_path):
    import aramid.commands
    states(monkeypatch, blocks=[("CLAUDE.md", "stale")], settings="stale", mcp="stale",
           shims=["stale"], md="new\n")
    (tmp_path / "ARAMID.md").write_text("old\n", encoding="utf-8")
    # `from aramid.commands import doctor` takes the package attribute first, and
    # the module is already imported here: remove both so the import really fails.
    monkeypatch.delattr(aramid.commands, "doctor")
    monkeypatch.setitem(sys.modules, "aramid.commands.doctor", None)
    assert repo_files.behind(tmp_path) == ["CLAUDE.md block", "agent hooks", "MCP entry", "ARAMID.md"]


def test_a_claude_md_block_edited_by_hand_inside_its_fence_is_named(init_repo):
    # The real functions, no fakes: `behind` swallows every exception, so only a
    # test that sees a real file reported would notice a check that always fails.
    path = init_repo / "CLAUDE.md"
    text = path.read_text(encoding="utf-8")
    assert "Read `ARAMID.md` before your first commit." in text
    path.write_text(text.replace("Read `ARAMID.md` before", "Skim `ARAMID.md` before"), encoding="utf-8")
    assert agent_files.agent_block_states(init_repo)[0] == ("CLAUDE.md", "stale")
    assert repo_files.behind(init_repo) == ["CLAUDE.md block"]
