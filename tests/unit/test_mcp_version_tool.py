"""aramid_version: what this server runs, what is installed, what is newest, and the one next step."""
import json
import subprocess
import sys

import pytest

import aramid
from aramid import install, mcp_tools, release_check, release_fetch, repo_files, versions

A = "a" * 64
GH = release_check.GITHUB_URL

NOW = 1_800_000_000.0
_RUNNING = versions.parse(aramid.__version__)
assert _RUNNING is not None, f"these tests need a plain running version, not {aramid.__version__!r}"
NEWER = versions.fmt((_RUNNING[0], _RUNNING[1], _RUNNING[2] + 1))


def wheel(v, sha, **more):
    return {"filename": f"aramid-{v}-py3-none-any.whl", "packagetype": "bdist_wheel",
            "yanked": False, "digests": {"sha256": sha}, **more}


def gh(v, sha):
    return 200, {"assets": [{"name": f"aramid-{v}-py3-none-any.whl", "digest": f"sha256:{sha}"}]}


def table(v="0.21.10", sha=A):
    return {release_check.PYPI_URL: (200, {"releases": {v: [wheel(v, sha)]}}),
            GH.format(version=v): gh(v, sha)}


def write_record(newest, checked_at, *, attempted_at=None, problem=None):
    path = release_check.record_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "newest": newest, "checked_at": checked_at,
                                "attempted_at": checked_at if attempted_at is None else attempted_at,
                                "problem": problem}), encoding="utf-8")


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
def repo(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    monkeypatch.chdir(r)
    monkeypatch.setattr(release_check, "clock", lambda: NOW)
    monkeypatch.setattr(repo_files, "behind", lambda root: [])
    return r


@pytest.fixture
def on(monkeypatch):
    monkeypatch.delenv("ARAMID_UPDATE_CHECK", raising=False)


def answers(tbl):
    return lambda url, *, deadline: tbl.get(url, (0, None))


def call():
    result = mcp_tools.TOOLS["aramid_version"]["handler"](None, {})
    assert result["isError"] is False
    return json.loads(result["content"][0]["text"])


def test_an_update_found_now_is_reported_and_the_operator_is_to_be_asked(repo, on, monkeypatch):
    monkeypatch.setattr(release_fetch, "fetch_json", answers(table(NEWER)))
    assert call() == {"running": aramid.__version__, "installed": aramid.__version__, "newest": NEWER,
                      "checked": "now", "checked_age_s": 0, "check_problem": None, "files_behind": [],
                      "next_step": "ask the operator"}


def test_a_server_older_than_the_install_says_reconnect_and_does_nothing_else(repo, on, monkeypatch):
    touched = []
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: NEWER)
    monkeypatch.setattr(release_check, "refresh", lambda **k: touched.append("refresh"))
    monkeypatch.setattr(release_check, "read_record", lambda: touched.append("record"))
    monkeypatch.setattr(repo_files, "behind", lambda root: touched.append("files") or [])
    assert call() == {"running": aramid.__version__, "installed": NEWER, "newest": None, "checked": "skipped",
                      "checked_age_s": None, "check_problem": None, "files_behind": [],
                      "next_step": "reconnect this server from /mcp, or restart the session"}
    assert touched == []


def test_a_server_older_than_the_install_loads_nothing_more(tmp_path, checkout_env):
    """In a child: what counts is what THIS call imports, and the test process has imported everything
    already. Run outside any repo: the answer must come before the repo is looked for."""
    code = ("import sys, json; from aramid import mcp_tools, install;"
            " install.installed_version = lambda pkg_dir=None: '999.0.0';"
            " before = set(sys.modules);"
            " out = mcp_tools.TOOLS['aramid_version']['handler'](None, {});"
            " print(json.dumps([json.loads(out['content'][0]['text'])['checked'],"
            " sorted(m for m in set(sys.modules) - before if m.startswith('aramid'))]))")
    out = subprocess.run([sys.executable, "-P", "-c", code], env=checkout_env, cwd=tmp_path,
                         capture_output=True, text=True, check=True, timeout=120).stdout
    assert json.loads(out) == ["skipped", []]


def test_metadata_that_has_gone_since_the_server_started_means_an_update_is_under_way(repo, on, monkeypatch):
    touched = []
    monkeypatch.setattr(mcp_tools, "_INSTALLED_AT_START", aramid.__version__)
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: None)
    monkeypatch.setattr(release_check, "refresh", lambda **k: touched.append("refresh"))
    monkeypatch.setattr(release_check, "read_record", lambda: touched.append("record"))
    monkeypatch.setattr(repo_files, "behind", lambda root: touched.append("files") or [])
    assert call() == {"running": aramid.__version__, "installed": None, "newest": None, "checked": "skipped",
                      "checked_age_s": None, "check_problem": None, "files_behind": [],
                      "next_step": "aramid is being updated; call this tool again in a minute"}
    assert touched == []


def test_outside_an_onboarded_repo_it_still_answers_and_compares_no_files(tmp_path, on, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(release_check, "clock", lambda: NOW)
    monkeypatch.setattr(repo_files, "behind", lambda root: 1 / 0)
    monkeypatch.setattr(release_fetch, "fetch_json", answers(table(NEWER)))
    got = call()
    assert (got["newest"], got["files_behind"], got["next_step"]) == (NEWER, [], "ask the operator")


def test_files_that_differ_are_named_and_the_operator_is_asked_first(repo, on, monkeypatch):
    monkeypatch.setattr(release_fetch, "fetch_json", answers(table(aramid.__version__)))
    monkeypatch.setattr(repo_files, "behind", lambda root: ["ARAMID.md"])
    got = call()
    assert (got["files_behind"], got["next_step"]) == (["ARAMID.md"], "ask the operator before re-running `aramid init`")


def test_an_update_comes_before_the_files(repo, on, monkeypatch):
    monkeypatch.setattr(release_fetch, "fetch_json", answers(table(NEWER)))
    monkeypatch.setattr(repo_files, "behind", lambda root: ["ARAMID.md"])
    assert call()["next_step"] == "ask the operator"


def test_switched_off_it_says_so_and_fetches_nothing(repo):
    assert (lambda got: (got["checked"], got["newest"], got["next_step"]))(call()) == ("off", None, "nothing to do")


def test_switched_off_it_still_shows_what_the_record_holds(repo):
    write_record(NEWER, NOW - 600)
    got = call()
    assert (got["checked"], got["newest"], got["checked_age_s"], got["next_step"]) == ("off", NEWER, 600, "ask the operator")


def test_a_check_that_fails_now_falls_back_to_what_was_known(repo, on, monkeypatch):
    write_record(NEWER, NOW - 600)
    monkeypatch.setattr(release_fetch, "fetch_json", answers({}))
    got = call()
    assert (got["newest"], got["checked"], got["checked_age_s"], got["check_problem"]) == (
        NEWER, "failed", 600, "pypi-unreadable")


def test_inside_the_interval_the_record_is_used(repo, on, monkeypatch):
    write_record(NEWER, NOW - 30)
    seen = []
    monkeypatch.setattr(release_fetch, "fetch_json", lambda url, *, deadline: seen.append(url) or (0, None))
    got = call()
    assert (got["checked"], got["checked_age_s"]) == ("record", 30) and seen == []


def test_inside_the_interval_after_a_first_attempt_that_failed_nothing_was_ever_checked(repo, on, monkeypatch):
    write_record(None, None, attempted_at=NOW - 30, problem="pypi-unreadable")
    seen = []
    monkeypatch.setattr(release_fetch, "fetch_json", lambda url, *, deadline: seen.append(url) or (0, None))
    got = call()
    assert (got["checked"], got["newest"], got["checked_age_s"], got["check_problem"]) == (
        "never", None, None, "pypi-unreadable") and seen == []
