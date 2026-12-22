"""`aramid status` shows the update lines (update notice plan, Task 5): it reads
the release record and never runs a check, and a record it cannot read does not
fail the command."""
import subprocess

import pytest

from aramid import release_check
from aramid.commands import status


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
def on(monkeypatch):
    monkeypatch.delenv("ARAMID_UPDATE_CHECK", raising=False)


def test_status_reads_the_record_and_never_checks(on, onboarded_repo, monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(release_check, "refresh", lambda *a, **k: calls.append(1))
    assert status.cmd_status(onboarded_repo) == 0
    assert "update: not checked yet" in capsys.readouterr().out
    assert calls == []


def test_a_record_that_cannot_be_read_does_not_fail_status(on, onboarded_repo, monkeypatch, capsys):
    monkeypatch.setattr(release_check, "read_record", lambda: 1 / 0)
    assert status.cmd_status(onboarded_repo) == 0
    assert "update: could not be read" in capsys.readouterr().out
