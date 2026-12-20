"""`hooks.hooks_dir_once`: inside the block `hooks_dir` asks git once per root;
outside it, every time. Git questions are counted with fakes that record a
call and return a fixed answer."""
from pathlib import Path

import pytest

from aramid import hooks


@pytest.fixture
def asked(monkeypatch):
    calls = []

    def config(root, key):
        calls.append(("config", root))
        return None

    def path(root):
        calls.append(("path", root))
        return root / "gitdir-hooks"

    monkeypatch.setattr(hooks, "_git_config", config)
    monkeypatch.setattr(hooks, "_git_hooks_path", path)
    return calls


def test_inside_a_block_git_is_asked_once(asked, tmp_path):
    with hooks.hooks_dir_once():
        first = hooks.hooks_dir(tmp_path)
        assert len(asked) == 2                      # unset: both questions, the first time
        second = hooks.hooks_dir(tmp_path)
    assert first == second == tmp_path / "gitdir-hooks"
    assert len(asked) == 2                          # the second call asked neither


def test_outside_a_block_every_call_asks(asked, tmp_path):
    hooks.hooks_dir(tmp_path)
    hooks.hooks_dir(tmp_path)
    assert len(asked) == 4


def test_nothing_outlives_the_block(asked, tmp_path):
    with hooks.hooks_dir_once():
        hooks.hooks_dir(tmp_path)
    asked.clear()
    hooks.hooks_dir(tmp_path)
    assert len(asked) == 2


def test_nothing_outlives_a_block_left_by_an_exception(asked, tmp_path):
    with pytest.raises(RuntimeError):
        with hooks.hooks_dir_once():
            hooks.hooks_dir(tmp_path)
            raise RuntimeError("boom")
    asked.clear()
    hooks.hooks_dir(tmp_path)
    assert len(asked) == 2


def test_each_root_gets_its_own_answer(asked, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    with hooks.hooks_dir_once():
        assert hooks.hooks_dir(a) == a / "gitdir-hooks"
        assert hooks.hooks_dir(b) == b / "gitdir-hooks"
        assert hooks.hooks_dir(a) == a / "gitdir-hooks"
    assert [c[1] for c in asked] == [a, a, b, b]


def test_a_block_inside_a_block_shares_and_leaves_the_answers(asked, tmp_path):
    with hooks.hooks_dir_once():
        hooks.hooks_dir(tmp_path)
        with hooks.hooks_dir_once():
            hooks.hooks_dir(tmp_path)
            assert len(asked) == 2                  # the inner block reused the outer's
        hooks.hooks_dir(tmp_path)
        assert len(asked) == 2                      # and the answer is still there
    asked.clear()
    hooks.hooks_dir(tmp_path)
    assert len(asked) == 2                          # the outermost block removed it
