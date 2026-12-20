"""Choose the newest aramid release that PyPI and GitHub agree on, and keep a
small record of the last check in the machine store.

The caller supplies ``fetch``, so this module makes no request and never
imports ``urllib`` at module level; ``refresh`` imports ``release_fetch`` (the
only module that makes a request) when no ``fetch`` is given.
"""
from __future__ import annotations

import functools
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, NamedTuple

from aramid import config, fleet, versions
from aramid.versions import Version

PYPI_URL = "https://pypi.org/pypi/aramid/json"
GITHUB_URL = "https://api.github.com/repos/jared0565/aramid/releases/tags/v{version}"
WHEEL = "aramid-{version}-py3-none-any.whl"
MAX_CANDIDATES = 5
# "timeout" is set by refresh, not here.
PROBLEMS = ("pypi-unreadable", "pypi-shape", "github-unreadable",
            "digest-mismatch", "none-verified", "timeout")

RECORD_FILE = "release.json"
MAX_RECORD_BYTES = 4096
AUTO_INTERVAL_S = 3600
DEMAND_INTERVAL_S = 60
STALE_AFTER_S = 21600
CHECK_BUDGET_S = 15.0
ENV_SWITCH = "ARAMID_UPDATE_CHECK"
THREAD_NAME = "aramid-release-check"

_OFF_VALUES = ("0", "off", "false", "no")
_RECORD_KEYS = {"schema_version", "newest", "checked_at", "attempted_at", "problem"}

_SHA256 = re.compile(r"[0-9a-f]{64}")

# (HTTP status, parsed JSON); status 0 means the request did not complete.
Fetch = Callable[[str], tuple[int, object | None]]


class CheckFailed(Exception):
    """The check could not be made; ``reason`` is one of the first three PROBLEMS."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Verdict(NamedTuple):
    newest: Version | None
    problem: str | None  # None, "digest-mismatch" or "none-verified"


def candidates(pypi: object) -> list[tuple[Version, str]]:
    """Plain, unyanked releases with a wheel and a well-formed sha256, highest first."""
    releases = pypi.get("releases") if isinstance(pypi, dict) else None
    if not isinstance(releases, dict):
        return []
    found = []
    for name, files in releases.items():
        version = versions.parse(name)
        if version is None or not isinstance(files, list):
            continue
        wheel = WHEEL.format(version=versions.fmt(version))
        for entry in files:
            if not isinstance(entry, dict) or entry.get("filename") != wheel or entry.get("yanked"):
                continue
            digests = entry.get("digests")
            sha = digests.get("sha256") if isinstance(digests, dict) else None
            if isinstance(sha, str) and _SHA256.fullmatch(sha):
                found.append((version, sha))
                break
    return sorted(found, reverse=True)


def github_sha256(release: object, version: Version) -> str | None:
    """The sha256 GitHub records for this version's wheel, or None."""
    assets = release.get("assets") if isinstance(release, dict) else None
    if not isinstance(assets, list):
        return None
    wheel = WHEEL.format(version=versions.fmt(version))
    for asset in assets:
        if not isinstance(asset, dict) or asset.get("name") != wheel:
            continue
        digest = asset.get("digest")
        if isinstance(digest, str) and digest.startswith("sha256:") and _SHA256.fullmatch(digest[7:]):
            return digest[7:]
    return None


def newest_verified(fetch: Fetch) -> Verdict:
    status, pypi = fetch(PYPI_URL)
    if status != 200 or not isinstance(pypi, dict):
        raise CheckFailed("pypi-unreadable")
    found = candidates(pypi)
    if not found:
        # aramid has had releases on PyPI since 0.2.0: none means the shape changed.
        raise CheckFailed("pypi-shape")
    mismatch = False
    for version, pypi_sha in found[:MAX_CANDIDATES]:
        status, release = fetch(GITHUB_URL.format(version=versions.fmt(version)))
        if status == 404:
            continue
        if status != 200 or not isinstance(release, dict):
            raise CheckFailed("github-unreadable")
        github_sha = github_sha256(release, version)
        if github_sha is None:
            continue
        if github_sha != pypi_sha:
            mismatch = True
            continue
        return Verdict(version, "digest-mismatch" if mismatch else None)
    return Verdict(None, "digest-mismatch" if mismatch else "none-verified")


@dataclass(frozen=True)
class Record:
    newest: Version | None
    checked_at: float | None    # the last check that got an answer
    attempted_at: float         # the last attempt, answered or not
    problem: str | None         # None or one of PROBLEMS


def record_path() -> Path:
    return fleet.store_dir() / RECORD_FILE


def clock() -> float:
    return time.time()


def enabled() -> bool:
    """Whether the release check may run. Never raises. The environment can
    only switch it off (a repo can set the environment of its own hooks); the
    machine's own config file decides the rest, and a file it cannot read is
    off."""
    try:
        if os.environ.get(ENV_SWITCH, "").strip().lower() in _OFF_VALUES:
            return False
        path = config._user_config_path()
        if not path.exists():
            return True
        raw = config._read_toml_file(path)
        if "update" not in raw:
            return True
        table = raw["update"]
        if not isinstance(table, dict):
            return False
        return table.get("check", True) is True
    except Exception:
        return False


def _number(value: object) -> float | None:
    """A finite, non-negative int or float (never a bool), as a float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)             # an int of 400 digits raises OverflowError
    except (OverflowError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def read_record() -> Record | None:
    """The record on disk, or None when it is absent or is not exactly right."""
    try:
        with open(record_path(), "rb") as handle:
            raw = handle.read(MAX_RECORD_BYTES + 1)
        if len(raw) > MAX_RECORD_BYTES:
            return None
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or set(data) != _RECORD_KEYS:
            return None
        if type(data["schema_version"]) is not int or data["schema_version"] != 1:
            return None
        newest = None
        if data["newest"] is not None:
            newest = versions.parse(data["newest"]) if isinstance(data["newest"], str) else None
            if newest is None:
                return None
        checked_at = None
        if data["checked_at"] is not None:
            checked_at = _number(data["checked_at"])
            if checked_at is None:
                return None
        attempted_at = _number(data["attempted_at"])
        problem = data["problem"]
        if attempted_at is None or (problem is not None and problem not in PROBLEMS):
            return None
        if newest is not None and checked_at is None:
            return None                   # nothing says when it was learned
        return Record(newest, checked_at, attempted_at, problem)
    except (OSError, ValueError, OverflowError, RecursionError):
        return None


def _write_record(record: Record) -> None:
    """Write beside the record and move into place; on failure the old record
    stands and no temporary file is left."""
    path = record_path()
    tmp = path.with_name(f"{RECORD_FILE}.{os.getpid()}.tmp")
    body = {"schema_version": 1,
            "newest": None if record.newest is None else versions.fmt(record.newest),
            "checked_at": record.checked_at, "attempted_at": record.attempted_at,
            "problem": record.problem}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(body, allow_nan=False), encoding="utf-8")
        os.replace(tmp, path)
    except (OSError, ValueError, OverflowError):
        try:
            tmp.unlink()
        except OSError:
            pass


def _run_check(fetch: Fetch | None) -> tuple[Verdict | None, str | None]:
    """The verdict, or the reason it failed; gives up after CHECK_BUDGET_S.
    The thread only works the verdict out and never writes anything, so a
    check that was given up on cannot touch the record afterwards."""
    outcome: list = []

    def work() -> None:
        try:
            outcome.append((newest_verified(fetch), None))
        except CheckFailed as failed:
            outcome.append((None, failed.reason))
        except Exception:
            outcome.append((None, "pypi-unreadable"))

    try:
        if fetch is None:
            from aramid import release_fetch
            fetch = functools.partial(release_fetch.fetch_json,
                                      deadline=release_fetch._monotonic() + CHECK_BUDGET_S)
        thread = threading.Thread(target=work, name=THREAD_NAME, daemon=True)
        thread.start()
        thread.join(CHECK_BUDGET_S)
    except Exception:
        return None, "pypi-unreadable"
    if not outcome:
        return None, "timeout"
    return outcome[0]


def refresh(*, min_interval_s: int, now: float, fetch: Fetch | None = None) -> Record | None:
    """Ask again unless the last attempt is newer than ``min_interval_s``
    (a record dated in the future counts as old). Never raises. Returns what
    it worked out even when the record could not be written."""
    if not enabled():
        return None
    old = read_record()
    if old is not None and 0 <= now - old.attempted_at < min_interval_s:
        return old
    verdict, reason = _run_check(fetch)
    if verdict is not None:
        record = Record(verdict.newest, now, now, verdict.problem)
    else:
        record = Record(old.newest if old else None, old.checked_at if old else None, now, reason)
    _write_record(record)
    return record


def available(installed: str, record: Record | None) -> str | None:
    """The record's newest release, formatted, when ``installed`` is a plain
    version below it."""
    have = versions.parse(installed)
    if have is None or record is None or record.newest is None:
        return None
    return versions.fmt(record.newest) if have < record.newest else None


def is_stale(record: Record | None, now: float) -> bool:
    if record is None or record.checked_at is None:
        return True
    age = now - record.checked_at
    return age < 0 or age > STALE_AFTER_S
