"""Where the machine store is, and how a line gets into one of its files."""
import subprocess
import sys
from pathlib import Path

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
