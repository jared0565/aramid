"""The one request the release check makes, and the only module that imports urllib.

https to two hosts, a size cap, a socket timeout, a courtesy deadline, and no
redirects. Anything that goes wrong is a status of 0 and no value: the caller
decides what a missing answer means.
"""
from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.request

ALLOWED_HOSTS = ("pypi.org", "api.github.com")
TIMEOUT_S = 5.0          # one socket operation, not the whole request
MAX_BODY_BYTES = 2_000_000
CHUNK = 65_536
USER_AGENT = "aramid-release-check"

_monotonic = time.monotonic    # a seam for tests


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could send the request to a host that was never checked."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _build_opener():
    # The default handlers stay (the proxy handler included, so a machine
    # behind a proxy can reach either host); only the redirect handler is ours.
    return urllib.request.build_opener(_NoRedirect)


_opener = _build_opener


def _open(request, timeout):
    # Looked up on the module at every call so a test can replace `_opener`.
    return _opener().open(request, timeout=timeout)


def _allowed(request) -> bool:
    # Checked on the request that is opened, not on a second parse of the text:
    # `.host` keeps a user name, a port and any control character, so an exact
    # match against the two hosts rules every one of them out.
    return request.type == "https" and request.host in ALLOWED_HOSTS


def _read_body(answer, deadline: float) -> bytes | None:
    """The whole body, or None when it is too big or the deadline passed.

    `read1`, not `read`: `read(n)` on a real answer waits until it has all n
    bytes, so a body that trickles would never reach the deadline check.
    """
    body = bytearray()
    while True:
        if _monotonic() >= deadline:
            return None
        piece = answer.read1(CHUNK)
        if not piece:
            return bytes(body)
        body += piece
        if len(body) > MAX_BODY_BYTES:
            return None


def fetch_json(url: str, *, deadline: float) -> tuple[int, object | None]:
    """(HTTP status, parsed JSON), or (0, None) when the request did not complete.

    `deadline` is a value of `_monotonic()`. A body that is not JSON keeps its
    status and has no value. This is a courtesy that stops a slow body early;
    it does not bound a check (one blocking step is outside it).
    """
    if _monotonic() >= deadline:
        return 0, None
    try:
        # S310 justification: the request is opened only if its own scheme is
        # https and its own host is exactly one of ALLOWED_HOSTS (checked below),
        # and redirects are refused, so no URL taken from the network is opened.
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    except ValueError:
        return 0, None
    if not _allowed(request):
        return 0, None
    try:
        answer = _open(request, TIMEOUT_S)
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, None
    except (OSError, ValueError, http.client.HTTPException):
        return 0, None
    try:
        status = answer.status
        body = _read_body(answer, deadline)
    except (OSError, ValueError, http.client.HTTPException):
        return 0, None
    finally:
        answer.close()
    if body is None:
        return 0, None
    try:
        return status, json.loads(body)
    except (ValueError, RecursionError):
        return status, None
