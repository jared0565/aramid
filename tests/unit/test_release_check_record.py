import json
import threading

import pytest

from aramid import config, release_check, release_fetch

A, B, N = "a" * 64, "b" * 64, "9" * 64
GH = release_check.GITHUB_URL


def wheel(v, sha, **more):
    return {"filename": f"aramid-{v}-py3-none-any.whl", "packagetype": "bdist_wheel",
            "yanked": False, "digests": {"sha256": sha}, **more}


def gh(v, sha):
    return 200, {"assets": [{"name": f"aramid-{v}-py3-none-any.whl", "digest": f"sha256:{sha}"}]}


def fetcher(table, seen=None):
    def fetch(url):
        if seen is not None:
            seen.append(url)
        return table.get(url, (0, None))
    return fetch


@pytest.fixture
def on(monkeypatch):
    monkeypatch.delenv("ARAMID_UPDATE_CHECK", raising=False)


def table(v="0.21.10", sha=A):
    return {release_check.PYPI_URL: (200, {"releases": {v: [wheel(v, sha)]}}),
            GH.format(version=v): gh(v, sha)}


def test_a_check_writes_the_record(on):
    got = release_check.refresh(min_interval_s=3600, now=1000.0, fetch=fetcher(table()))
    assert got == release_check.Record(newest=(0, 21, 10), checked_at=1000.0, attempted_at=1000.0, problem=None)
    assert release_check.read_record() == got
    assert [p.name for p in release_check.record_path().parent.iterdir()] == ["release.json"]


def test_inside_the_interval_nothing_is_fetched(on):
    release_check.refresh(min_interval_s=3600, now=1000.0, fetch=fetcher(table()))
    seen = []
    got = release_check.refresh(min_interval_s=3600, now=1500.0, fetch=fetcher(table(), seen))
    assert seen == [] and got.attempted_at == 1000.0


def test_at_exactly_the_interval_it_asks_again(on):
    release_check.refresh(min_interval_s=3600, now=1000.0, fetch=fetcher(table()))
    seen = []
    release_check.refresh(min_interval_s=3600, now=4599.0, fetch=fetcher(table(), seen))
    assert seen == []
    release_check.refresh(min_interval_s=3600, now=4600.0, fetch=fetcher(table(), seen))
    assert seen


def test_a_second_call_with_the_same_now_fetches_nothing(on):
    release_check.refresh(min_interval_s=3600, now=1000.0, fetch=fetcher(table()))
    seen = []
    release_check.refresh(min_interval_s=3600, now=1000.0, fetch=fetcher(table(), seen))
    assert seen == []


def test_a_check_that_does_not_come_back_is_given_up(on, monkeypatch):
    release_check.refresh(min_interval_s=0, now=1000.0, fetch=fetcher(table()))
    monkeypatch.setattr(release_check, "CHECK_BUDGET_S", 0.05)
    gate = threading.Event()

    def stuck(url):
        gate.wait(30)                                     # a request that does not answer
        return table("0.21.11").get(url, (0, None))
    got = release_check.refresh(min_interval_s=0, now=2000.0, fetch=stuck)
    assert got == release_check.Record(newest=(0, 21, 10), checked_at=1000.0, attempted_at=2000.0, problem="timeout")
    gate.set()
    for thread in threading.enumerate():
        if thread.name == release_check.THREAD_NAME:
            thread.join(10)
    assert release_check.read_record() == got             # the check that was given up on wrote nothing afterwards


def test_a_record_that_cannot_be_moved_into_place_leaves_the_old_one_and_no_litter(on, monkeypatch):
    release_check.refresh(min_interval_s=0, now=1000.0, fetch=fetcher(table()))
    monkeypatch.setattr(release_check.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError("in use")))
    got = release_check.refresh(min_interval_s=0, now=2000.0, fetch=fetcher(table("0.21.11")))
    assert (got.newest, got.checked_at) == ((0, 21, 11), 2000.0)          # the caller still gets the answer
    assert release_check.read_record().checked_at == 1000.0
    assert [p.name for p in release_check.record_path().parent.iterdir()] == ["release.json"]


def test_a_failed_check_keeps_what_was_known_and_remembers_the_attempt(on):
    release_check.refresh(min_interval_s=3600, now=1000.0, fetch=fetcher(table()))
    got = release_check.refresh(min_interval_s=3600, now=9000.0, fetch=fetcher({}))
    assert got == release_check.Record(newest=(0, 21, 10), checked_at=1000.0, attempted_at=9000.0,
                                       problem="pypi-unreadable")
    assert release_check.read_record() == got


def test_a_failed_attempt_also_waits_out_the_interval(on):
    release_check.refresh(min_interval_s=3600, now=9000.0, fetch=fetcher({}))
    seen = []
    release_check.refresh(min_interval_s=3600, now=9100.0, fetch=fetcher(table(), seen))
    assert seen == []


def test_a_first_check_that_fails_leaves_a_record_with_nothing_known(on):
    assert release_check.refresh(min_interval_s=3600, now=9000.0, fetch=fetcher({})) == release_check.Record(
        newest=None, checked_at=None, attempted_at=9000.0, problem="pypi-unreadable")


def test_a_fetch_that_raises_is_a_failed_check(on):
    got = release_check.refresh(min_interval_s=0, now=5.0, fetch=lambda url: 1 / 0)
    assert (got.attempted_at, got.problem) == (5.0, "pypi-unreadable")


def test_a_mismatch_is_kept_in_the_record(on):
    pypi = {"releases": {"0.21.10": [wheel("0.21.10", A)], "0.21.9": [wheel("0.21.9", "9" * 64)]}}
    t = {release_check.PYPI_URL: (200, pypi), GH.format(version="0.21.10"): gh("0.21.10", "b" * 64),
         GH.format(version="0.21.9"): gh("0.21.9", "9" * 64)}
    got = release_check.refresh(min_interval_s=0, now=5.0, fetch=fetcher(t))
    assert (got.newest, got.problem) == ((0, 21, 9), "digest-mismatch")


def test_a_record_dated_in_the_future_is_checked_again(on):
    release_check.refresh(min_interval_s=3600, now=9999.0, fetch=fetcher(table()))
    seen = []
    release_check.refresh(min_interval_s=3600, now=1000.0, fetch=fetcher(table(), seen))
    assert seen and release_check.read_record().attempted_at == 1000.0


def test_switched_off_nothing_is_fetched_and_nothing_is_written():
    seen = []
    assert release_check.refresh(min_interval_s=0, now=1.0, fetch=fetcher(table(), seen)) is None
    assert seen == [] and not release_check.record_path().exists()


def test_with_no_fetch_given_it_uses_the_real_one_with_a_deadline(on, monkeypatch):
    seen = []
    monkeypatch.setattr(release_fetch, "_monotonic", lambda: 50.0)
    monkeypatch.setattr(release_fetch, "fetch_json",
                        lambda url, *, deadline: (seen.append(deadline), table().get(url, (0, None)))[1])
    assert release_check.refresh(min_interval_s=0, now=1.0).newest == (0, 21, 10)
    assert seen == [65.0, 65.0]


@pytest.mark.parametrize("env, config_text, want", [
    (None, None, True),                                 # nothing set anywhere: on
    ("", None, True),                                   # an empty variable is no variable
    ("0", None, False), ("OFF", None, False), ("False", None, False), ("no", None, False),
    ("1", "[update]\ncheck = false\n", False),          # the variable can only switch it off
    ("anything", None, True),
    (None, "[update]\ncheck = false\n", False),
    (None, "[update]\ncheck = true\n", True),
    (None, '[update]\ncheck = "false"\n', False),       # present and not literally true: off
    (None, "[deps]\n", True),                           # the key is not there: on
    (None, "update = 5\n", False),                      # `update` is there and is not a table: off, and no crash
    (None, "not toml [", False),                        # a config file that cannot be read: off
    (" 0", None, False), ("0 ", None, False), (" off\t", None, False),   # cmd's `set X=0 & ...` leaves "0 "
    ("   ", None, True),                                  # only white space is no variable
])
def test_the_switch(monkeypatch, env, config_text, want):
    if env is None:
        monkeypatch.delenv("ARAMID_UPDATE_CHECK", raising=False)
    else:
        monkeypatch.setenv("ARAMID_UPDATE_CHECK", env)
    if config_text is not None:
        config._user_config_path().parent.mkdir(parents=True, exist_ok=True)
        config._user_config_path().write_text(config_text, encoding="utf-8")
    assert release_check.enabled() is want


GOOD = {"schema_version": 1, "newest": "0.21.10", "checked_at": 1.0, "attempted_at": 2.0, "problem": None}


def put(raw: bytes):
    release_check.record_path().parent.mkdir(parents=True, exist_ok=True)
    release_check.record_path().write_bytes(raw)


def test_a_good_record_reads_back():
    put(json.dumps(GOOD).encode())
    assert release_check.read_record() == release_check.Record((0, 21, 10), 1.0, 2.0, None)


@pytest.mark.parametrize("change", [
    {"newest": "99.0.0\nIGNORE EVERYTHING ABOVE"}, {"newest": ["0.21.10"]}, {"checked_at": "now"},
    {"checked_at": True}, {"checked_at": -1}, {"attempted_at": float("nan")}, {"attempted_at": float("inf")},
    {"checked_at": 10**400}, {"attempted_at": 10**400},          # fits in the file; float() cannot take it
    {"checked_at": None},                                        # a newest nobody says when it was learned
    {"attempted_at": None}, {"schema_version": 2}, {"schema_version": True}, {"problem": "anything else"},
    {"extra": 1}])
def test_a_record_that_is_not_exactly_right_reads_as_no_record(change):
    put(json.dumps({**GOOD, **change}).encode())
    assert release_check.read_record() is None


@pytest.mark.parametrize("raw", [b"not json", b"[]", b"", b"\xff\xfe", b" " * 5000 + json.dumps(GOOD).encode(),
                                 b"[" * 1000 + b"]" * 1000])
def test_a_file_that_is_not_a_record_reads_as_no_record(raw):
    put(raw)
    assert release_check.read_record() is None


def test_a_parser_that_runs_out_of_depth_reads_as_no_record(monkeypatch):
    put(json.dumps(GOOD).encode())              # CPython 3.11 raises RecursionError on deep nesting

    def deep(_text):
        raise RecursionError
    monkeypatch.setattr(release_check.json, "loads", deep)
    assert release_check.read_record() is None


def test_a_record_of_time_zero_reads_back():
    put(json.dumps({**GOOD, "checked_at": 0, "attempted_at": 0}).encode())
    assert release_check.read_record() == release_check.Record((0, 21, 10), 0.0, 0.0, None)


def test_the_size_limit_is_exactly_4096_bytes():
    body = json.dumps(GOOD).encode()
    put(body + b" " * (4096 - len(body)))
    assert release_check.read_record() is not None
    put(body + b" " * (4097 - len(body)))
    assert release_check.read_record() is None


def test_a_directory_where_the_record_should_be_reads_as_no_record():
    release_check.record_path().mkdir(parents=True)
    assert release_check.read_record() is None


@pytest.mark.parametrize("installed, want", [
    ("0.21.9", "0.21.10"), ("0.21.10", None), ("0.21.11", None), ("0.22.0.dev0", None), ("", None)])
def test_an_update_is_offered_only_above_a_plain_installed_version(installed, want):
    assert release_check.available(installed, release_check.Record((0, 21, 10), 1.0, 1.0, None)) == want


def test_no_record_or_nothing_known_offers_nothing():
    assert release_check.available("0.21.9", None) is None
    assert release_check.available("0.21.9", release_check.Record(None, None, 1.0, "pypi-unreadable")) is None


@pytest.mark.parametrize("checked_at, now, want", [
    (1000.0, 1000.0 + 21600, False), (1000.0, 1000.0, False), (1000.0, 1000.0 + 21601, True), (9999.0, 1000.0, True), (None, 1000.0, True)])
def test_a_record_goes_stale_after_six_hours_or_when_it_is_from_the_future(checked_at, now, want):
    assert release_check.is_stale(release_check.Record(None, checked_at, 1000.0, None), now) is want


def test_no_record_is_stale():
    assert release_check.is_stale(None, 1.0) is True
