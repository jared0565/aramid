"""A refusal answered by a real `python -P -m aramid.mcp` process.

Run that way mcp.py is `__main__`, and a double load once broke an `except`
here (src/aramid/mcp_errors.py)."""
import json
import subprocess
import sys
import threading
import time

from aramid import install_lock

_READLINE_TIMEOUT = 60


def free(target):
    """True when nobody holds the lock: the exclusive lock could be taken (and was given straight back)."""
    fd = install_lock.try_exclusive(target)
    if fd is not None:
        install_lock.release(fd)
    return fd is not None


def status_call(proc, id_):
    msg = {"jsonrpc": "2.0", "id": id_, "method": "tools/call",
           "params": {"name": "aramid_status", "arguments": {}}}
    proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
    proc.stdin.flush()
    # A server that hangs is killed, and the empty line then fails the parse.
    watchdog = threading.Timer(_READLINE_TIMEOUT, proc.kill)
    watchdog.start()
    try:
        line = proc.stdout.readline()
    finally:
        watchdog.cancel()
    out = json.loads(line.decode("utf-8"))
    assert out["id"] == id_
    return out


def refusal(text):
    return {"content": [{"type": "text", "text": f"aramid: {text}"}], "isError": True}


def test_a_running_server_refuses_during_an_update_and_after_it(scratch_install, tmp_path):
    bare = tmp_path / "bare"            # no repo: a call that did run would do no work
    bare.mkdir()
    server = subprocess.Popen([sys.executable, "-P", "-m", "aramid.mcp"], cwd=bare, env=scratch_install.env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        updater = scratch_install.holder("exclusive")
        assert status_call(server, 1)["result"] == refusal("aramid is being updated; try again in a minute")

        updater.stdin.close()
        assert updater.wait(30) == 0
        deadline = time.monotonic() + 5     # Windows frees a lock on close only eventually
        while not free(scratch_install.target):
            assert time.monotonic() < deadline, "the lock did not come free"
            time.sleep(0.05)
        scratch_install.set_version("999.0.0")
        assert status_call(server, 2)["result"] == refusal(
            "aramid was updated to 999.0.0; reconnect this server from /mcp, or restart the session")

        server.stdin.close()
        assert server.wait(30) == 0
    finally:
        server.kill()
        server.wait(10)
        server.stdin.close()
        server.stdout.close()
