"""Choose the newest aramid release that PyPI and GitHub agree on.

Pure logic: the caller supplies ``fetch``, so this module makes no request and
never imports ``urllib``.
"""
from __future__ import annotations

import re
from typing import Callable, NamedTuple

from aramid import versions
from aramid.versions import Version

PYPI_URL = "https://pypi.org/pypi/aramid/json"
GITHUB_URL = "https://api.github.com/repos/jared0565/aramid/releases/tags/v{version}"
WHEEL = "aramid-{version}-py3-none-any.whl"
MAX_CANDIDATES = 5
# "timeout" is set by refresh, not here.
PROBLEMS = ("pypi-unreadable", "pypi-shape", "github-unreadable",
            "digest-mismatch", "none-verified", "timeout")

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
