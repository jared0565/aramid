"""Every tool call of aramid's own MCP server runs inside the install guard.

The server lives for hours, so it can be older than the package on disk."""
import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from aramid import install, install_lock, mcp, mcp_errors, work_registry


def free(target):
    """True when nobody holds the lock: the exclusive lock could be taken (and was given straight back)."""
    fd = install_lock.try_exclusive(target)
    if fd is not None:
        install_lock.release(fd)
    return fd is not None


def send(params, tools):
    return mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}, tools)


def call(name, tools):
    return send({"name": name, "arguments": {}}, tools)


def tool(handler):
    return {"description": "", "inputSchema": {"type": "object", "properties": {}}, "handler": handler}


def logging(log):
    def handler(_, args):
        log.append("ran")
        return {"content": [{"type": "text", "text": "ok"}], "isError": False}
    return tool(handler)


def raising(exc):
    def handler(_, args):
        raise exc
    return tool(handler)


def started(lock_target):
    """The start lines of the registry as written: `holders` escapes and cuts their text."""
    lines = (json.loads(raw) for raw in work_registry._path().read_bytes().splitlines())
    return [line for line in lines if line["kind"] == "start" and line["lock"] == str(lock_target)]


def test_a_server_older_than_the_install_answers_reconnect_and_runs_nothing(lock_here, monkeypatch):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    log = []
    result = call("aramid_status", {"aramid_status": logging(log)})["result"]
    assert result == {"content": [{"type": "text", "text":
        "aramid: aramid was updated to 9.9.9; reconnect this server from /mcp, or restart the session"}],
        "isError": True}
    assert log == []


def test_during_an_update_it_says_try_again(lock_here, monkeypatch):
    monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
    log = []
    result = call("aramid_status", {"aramid_status": logging(log)})["result"]
    assert result["content"][0]["text"] == "aramid: aramid is being updated; try again in a minute"
    assert result["isError"] is True and log == []


@pytest.mark.parametrize("name", ["aramid_status", "aramid_version"])
def test_during_an_update_it_does_not_look_up_who_is_updating(lock_here, monkeypatch, name):
    """Its answer names nobody, and on Windows the listing takes seconds."""
    asked = []
    monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
    monkeypatch.setattr(work_registry, "exclusive_holder", lambda now, *, lock: asked.append(lock))
    assert call(name, {name: logging([])})["result"]["isError"] is True
    assert asked == []


def test_the_version_tool_answers_across_a_version_change(lock_here, monkeypatch):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    log = []
    assert call("aramid_version", {"aramid_version": logging(log)})["result"]["isError"] is False
    assert log == ["ran"]


def test_the_version_tool_waits_out_an_update_like_every_other_tool(lock_here, monkeypatch):
    monkeypatch.setattr(install_lock, "try_shared", lambda target: None)
    log = []
    result = call("aramid_version", {"aramid_version": logging(log)})["result"]
    assert result["content"][0]["text"] == "aramid: aramid is being updated; try again in a minute"
    assert result["isError"] is True and log == []


def test_the_version_tool_holds_the_lock_while_it_answers(lock_here):
    seen = []

    def handler(_, args):
        seen.append(free(lock_here))
        return {"content": [], "isError": False}
    call("aramid_version", {"aramid_version": tool(handler)})
    assert seen == [False] and free(lock_here)


def test_a_call_holds_the_lock_and_is_listed_while_it_runs(lock_here, monkeypatch):
    monkeypatch.setattr(work_registry, "_alive", lambda pids: set(pids))
    seen = []

    def handler(_, args):
        seen.append(free(lock_here))
        seen.append([e["cmd"] for e in work_registry.holders(time.time(), lock=lock_here)])
        return {"content": [], "isError": False}
    call("aramid_status", {"aramid_status": tool(handler)})
    assert seen == [False, ["mcp:aramid_status"]]
    assert free(lock_here)


def test_a_call_is_listed_with_the_directory_the_server_runs_in(lock_here, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    call("aramid_status", {"aramid_status": logging([])})
    assert [line["repo"] for line in started(lock_here)] == [str(Path.cwd())]


def test_with_the_working_directory_deleted_the_call_runs_and_is_listed_without_a_repo(lock_here, monkeypatch):
    def gone():
        raise FileNotFoundError("the working directory has been deleted")
    monkeypatch.setattr(mcp.Path, "cwd", gone)
    log = []
    assert call("aramid_status", {"aramid_status": logging(log)})["result"]["isError"] is False
    assert log == ["ran"]
    assert [line["repo"] for line in started(lock_here)] == [None]


@pytest.mark.parametrize("params", [
    {"name": "no_such_tool"}, {"name": 1}, [1], {"name": "aramid_status", "arguments": [1]}])
def test_a_call_that_names_no_tool_to_run_is_answered_as_before_the_guard(lock_here, monkeypatch, params):
    monkeypatch.setattr(install, "installed_version", lambda pkg_dir=None: "9.9.9")
    log = []
    assert send(params, {"aramid_status": logging(log)})["error"]["code"] == -32602
    assert log == []


@pytest.mark.parametrize("exc, error", [
    (mcp_errors.InvalidParams("bad"), {"code": -32602, "message": "bad"}),
    (ZeroDivisionError(), {"code": -32603, "message": "Internal error while executing the tool"})])
def test_a_handler_that_raises_is_answered_as_before_and_leaves_the_lock_free(lock_here, exc, error):
    assert call("aramid_status", {"aramid_status": raising(exc)})["error"] == error
    assert free(lock_here)


def test_the_server_has_the_lock_code_from_its_start(checkout_env, tmp_path):
    out = subprocess.run([sys.executable, "-P", "-c",
                          "import sys, aramid.mcp; print(all(m in sys.modules for m in"
                          " ('aramid.install', 'aramid.install_lock', 'aramid.work_registry')))"],
                         env=checkout_env, cwd=tmp_path, capture_output=True, text=True, check=True,
                         timeout=60).stdout.strip()
    assert out == "True"
