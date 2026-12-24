"""install -- which aramid is on disk, read from its metadata directory, and
where the lock of that install lives.

Standard library and `aramid.versions` only: the MCP server imports this when it
starts and asks it again on a call, and a module it loads then would be the new
code if an update is under way.
"""
from __future__ import annotations

import sys
from pathlib import Path

from aramid import versions

LOCK_NAME = "aramid.install.lock"
_WIN = sys.platform == "win32"
_READ_LIMIT = 65536     # the headers come first; the long description after them is not needed


def package_dir() -> Path:
    """The directory this aramid was imported from."""
    return Path(__file__).resolve().parent


def lock_target(pkg_dir: Path | None = None) -> Path:
    """What the install lock is taken on. It follows from where the package is
    and never from the metadata directory, which is gone for a moment while
    the package is being replaced."""
    base = (package_dir() if pkg_dir is None else pkg_dir).parent
    # flock holds a directory, and a lock file could be deleted while held and
    # no longer exclude anyone. Windows locks files only.
    return base / LOCK_NAME if _WIN else base


def dist_info_dir(pkg_dir: Path | None = None) -> Path | None:
    """The one ``aramid-*.dist-info`` directory beside the package; None when
    there is none (a source checkout) or more than one (no single answer)."""
    base = (package_dir() if pkg_dir is None else pkg_dir).parent
    try:
        found = [p for p in base.glob("aramid-*.dist-info") if p.is_dir()]
    except OSError:
        return None
    return found[0] if len(found) == 1 else None


def installed_version(pkg_dir: Path | None = None) -> str | None:
    """The ``Version:`` of that directory's METADATA, read from disk on every
    call and returned only when it is a plain release version."""
    meta = dist_info_dir(pkg_dir)
    if meta is None:
        return None
    try:
        with open(meta / "METADATA", encoding="utf-8") as f:
            head = f.read(_READ_LIMIT)
    except (OSError, UnicodeError):
        return None
    for line in head.splitlines():
        if line.startswith("Version:"):
            text = line[len("Version:"):].strip()
            return text if versions.parse(text) is not None else None
        if not line.strip():
            break
    return None
