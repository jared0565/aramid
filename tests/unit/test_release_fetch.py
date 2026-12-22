"""The one request the release check makes: https to two hosts, capped, timed, no redirects."""
import http.client
import urllib.error
import urllib.request

import pytest

from aramid import release_check, release_fetch

FAR = float("inf")


class Answer:
    """What `_open` returns. It has `read1`, as a real answer does, and no `read`:
    `read(n)` on a real answer waits until it has all n bytes."""

    def __init__(self, status, body, on_read=None, piece=None):
        self.status, self._body, self._on_read, self._piece, self.closed = status, body, on_read, piece, False

    def read1(self, n=-1):
        if self._on_read:
            self._on_read()
        n = len(self._body) if n < 0 else n
        n = min(n, self._piece) if self._piece else n          # a real answer may hand over less than was asked
        chunk, self._body = self._body[:n], self._body[n:]
        return chunk

    def close(self):
        self.closed = True


def use(monkeypatch, answer, seen=None):
    def _open(request, timeout):
        if seen is not None:
            seen.append((request, timeout))
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(release_fetch, "_open", _open)


@pytest.mark.parametrize("url", [
    "http://pypi.org/pypi/aramid/json", "https://example.com/pypi/aramid/json",
    "https://pypi.org.example.com/x", "https://user@pypi.org/pypi/aramid/json",
    "https://pypi.org:8443/pypi/aramid/json", "file:///etc/passwd", "ftp://pypi.org/x", "",
    # characters urlsplit drops but the request keeps; an unclosed bracket
    "https://pypi.\norg/x", "https://pyp\ti.org/x", "https://pypi\n\t.org/x", "https://[pypi.org/x"])
def test_only_https_to_the_two_hosts_is_ever_opened(monkeypatch, url):
    seen = []
    use(monkeypatch, Answer(200, b"{}"), seen)
    assert release_fetch.fetch_json(url, deadline=FAR) == (0, None)
    assert seen == []


def test_a_good_answer_is_its_status_and_its_json(monkeypatch):
    seen, answer = [], Answer(200, b'{"a": 1}')
    use(monkeypatch, answer, seen)
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (200, {"a": 1})
    request, timeout = seen[0]
    assert request.get_header("User-agent") == "aramid-release-check"
    assert timeout == 5.0 and answer.closed


def test_an_answer_that_comes_a_few_bytes_at_a_time_is_put_together(monkeypatch):
    use(monkeypatch, Answer(200, b'{"a": [1, 2, 3]}', piece=3))
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (200, {"a": [1, 2, 3]})


def test_an_answer_given_up_on_is_closed_too(monkeypatch):
    answer = Answer(200, b"[" + b"1," * 1_000_001 + b"1]")
    use(monkeypatch, answer)
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (0, None) and answer.closed


def test_a_404_is_reported_as_a_404(monkeypatch):
    use(monkeypatch, urllib.error.HTTPError(release_check.PYPI_URL, 404, "Not Found", {}, None))
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (404, None)


@pytest.mark.parametrize("failure", [OSError("down"), TimeoutError(), urllib.error.URLError("dns"), ValueError("x")])
def test_a_request_that_does_not_complete_is_status_zero(monkeypatch, failure):
    use(monkeypatch, failure)
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (0, None)


def test_a_body_that_is_not_json_keeps_its_status_and_has_no_value(monkeypatch):
    use(monkeypatch, Answer(200, b"<html>busy</html>"))
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (200, None)


def test_a_body_past_the_cap_is_given_up(monkeypatch):
    use(monkeypatch, Answer(200, b"[" + b"1," * 1_000_001 + b"1]"))
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (0, None)


def test_an_answer_that_trickles_is_given_up_at_the_deadline(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(release_fetch, "_monotonic", lambda: clock[0])
    use(monkeypatch, Answer(200, b"[" + b"1," * 300_000 + b"1]", on_read=lambda: clock.__setitem__(0, clock[0] + 10)))
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=115.0) == (0, None)


def test_past_the_deadline_nothing_is_opened(monkeypatch):
    seen = []
    monkeypatch.setattr(release_fetch, "_monotonic", lambda: 200.0)
    use(monkeypatch, Answer(200, b"{}"), seen)
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=115.0) == (0, None)
    assert seen == []


def test_a_redirect_is_never_followed():
    assert release_fetch._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://example.com/") is None
    assert any(isinstance(h, release_fetch._NoRedirect) for h in release_fetch._build_opener().handlers)


def test_the_opener_holds_no_stock_redirect_handler():
    """Beside ours, a stock handler would still follow a redirect to a host
    that was never checked. `_NoRedirect` is a subclass of it, so the type is
    compared exactly."""
    handlers = release_fetch._build_opener().handlers
    assert not any(type(h) is urllib.request.HTTPRedirectHandler for h in handlers)
    assert sum(isinstance(h, urllib.request.HTTPRedirectHandler) for h in handlers) == 1


def test_open_goes_through_that_opener(monkeypatch):
    calls = []

    class Opener:
        def open(self, request, timeout):
            calls.append((request, timeout))
            return "answer"
    monkeypatch.setattr(release_fetch, "_opener", lambda: Opener())
    assert release_fetch._open("request", 5.0) == "answer"
    assert calls == [("request", 5.0)]


def test_an_answer_that_breaks_while_it_is_read_is_status_zero(monkeypatch):
    class Broken(Answer):
        def read1(self, n=-1):
            raise http.client.IncompleteRead(b"")
    answer = Broken(200, b"")
    use(monkeypatch, answer)
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (0, None) and answer.closed


def test_a_parser_that_runs_out_of_depth_keeps_its_status_and_has_no_value(monkeypatch):
    use(monkeypatch, Answer(200, b'{"a": 1}'))

    def deep(_text):
        raise RecursionError
    monkeypatch.setattr(release_fetch.json, "loads", deep)
    assert release_fetch.fetch_json(release_check.PYPI_URL, deadline=FAR) == (200, None)


def test_a_deeply_nested_answer_is_never_a_release(monkeypatch):
    # Whether the parser gives up on this body is not stated: on Python 3.14 the
    # nesting limit depends on the size of the stack. Either way it names no release.
    use(monkeypatch, Answer(200, b"[" * 100_000 + b"]" * 100_000))
    with pytest.raises(release_check.CheckFailed) as caught:
        release_check.newest_verified(lambda url: release_fetch.fetch_json(url, deadline=FAR))
    assert caught.value.reason == "pypi-unreadable"
