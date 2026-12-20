"""The scheduled drain refreshes the release record once per run, so the
blocking session-start hook (which never asks the network) has a recent one."""
import subprocess

import pytest

from aramid import registry, release_check
from aramid.commands import drain
from aramid.ledger import Ledger


def _git(root, *a):
    subprocess.run(["git", *a], cwd=root, check=True, capture_output=True, text=True)


@pytest.fixture
def one_registered_repo(tmp_path, monkeypatch):
    """One registered repo with an empty queue; the lock on tmp_path."""
    monkeypatch.setattr(drain, "_lock_path", lambda: tmp_path / "central" / "drain.lock")
    monkeypatch.setattr(drain, "CONSUMERS", {})
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty",
         "-m", "benign HEAD")
    (r / ".aramid").mkdir()
    registry.register(r, "t0")
    Ledger(r / ".aramid" / "ledger.db").close()
    return r


def test_a_drain_refreshes_the_release_record_once(one_registered_repo, monkeypatch):
    calls = []
    monkeypatch.setattr(release_check, "refresh", lambda **kw: calls.append(kw))
    assert drain.cmd_drain([]) == 0
    assert len(calls) == 1 and calls[0]["min_interval_s"] == 3600


def test_a_release_check_that_raises_does_not_fail_the_drain(one_registered_repo, monkeypatch, capsys):
    monkeypatch.setattr(release_check, "refresh", lambda **kw: 1 / 0)
    assert drain.cmd_drain([]) == 0
    assert "release check skipped" in capsys.readouterr().err


def test_a_dry_run_checks_nothing(one_registered_repo, monkeypatch):
    calls = []
    monkeypatch.setattr(release_check, "refresh", lambda **kw: calls.append(kw))
    assert drain.cmd_drain([], dry_run=True) == 0
    assert calls == []
