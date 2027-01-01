"""Where the machine store is, and how a line gets into one of its files."""
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from aramid import fleet, storefile


def test_the_store_is_the_one_fleet_uses(monkeypatch, tmp_path):
    assert storefile.store_dir() == fleet.store_dir()                  # the suite's own, from the environment
    assert (fleet.store_dir, fleet.append_line, fleet.FLEET_DIR_ENV) == (
        storefile.store_dir, storefile.append_line, storefile.FLEET_DIR_ENV)
    monkeypatch.delenv(storefile.FLEET_DIR_ENV)
    assert storefile.store_dir() == Path.home() / ".aramid"


def test_a_line_is_appended_whole(tmp_path):
    path = tmp_path / "deep" / "x.jsonl"
    storefile.append_line(path, {"b": 1, "a": "é"})
    storefile.append_line(path, {"c": 2})
    assert path.read_bytes() == b'{"a": "\\u00e9", "b": 1}\n{"c": 2}\n'


def test_the_lock_code_loads_none_of_the_heavy_modules(checkout_env):
    out = subprocess.run([sys.executable, "-P", "-c",
                          "import sys, aramid.install, aramid.install_lock, aramid.work_registry;"
                          " print(sorted(m for m in sys.modules if m in"
                          " ('aramid.fleet', 'aramid.pipeline', 'aramid.ledger', 'sqlite3', 'tomli_w')))"],
                         env=checkout_env, capture_output=True, text=True, check=True, timeout=60).stdout.strip()
    assert out == "[]"


def test_a_regular_file_is_opened_to_read(tmp_path):
    path = tmp_path / "x"
    path.write_bytes(b"one\n")
    with open(path, "rb", opener=storefile.regular_only) as f:
        assert f.read() == b"one\n"


def test_what_turns_out_not_to_be_a_regular_file_is_refused_and_closed(tmp_path, monkeypatch):
    path, seen, real = tmp_path / "x", [], os.fstat
    path.write_bytes(b"")

    def fstat(fd):
        seen.append(fd)
        return os.stat_result((stat.S_IFIFO | 0o600, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    monkeypatch.setattr(storefile.os, "fstat", fstat)
    with pytest.raises(OSError, match="is not a regular file"):
        storefile.regular_only(str(path), os.O_RDONLY)
    assert len(seen) == 1
    with pytest.raises(OSError):
        real(seen[0])


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="named pipes in the file system")
@pytest.mark.parametrize("use", ["open(p, 'rb', opener=storefile.regular_only)", "storefile.append_line(p, {})"])
def test_a_named_pipe_is_an_error_and_not_a_wait(tmp_path, checkout_env, use):
    """In a child with a time limit: opening one waits for somebody at the other end."""
    os.mkfifo(tmp_path / "pipe")
    got = subprocess.run([sys.executable, "-P", "-c",
                          "from pathlib import Path; from aramid import storefile\n"
                          "p = Path('pipe')\n"
                          f"try: {use}\n"
                          "except OSError: print('refused')\n"],
                         env=checkout_env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert (got.returncode, got.stdout.strip(), got.stderr) == (0, "refused", "")
