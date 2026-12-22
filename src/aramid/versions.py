"""Plain release versions, ``N.N.N``, and nothing else.

Release text from PyPI or GitHub is untrusted: only an exact plain version is
accepted, and callers print a version formatted back from the parsed value.
"""
from __future__ import annotations

import re

Version = tuple[int, int, int]

# [0-9], not \d: \d also matches the digits of other scripts. No leading zero
# unless the part is 0, and at most six digits a part.
_PART = r"(0|[1-9][0-9]{0,5})"
_PLAIN = re.compile(rf"{_PART}\.{_PART}\.{_PART}")


def parse(text: object) -> Version | None:
    if not isinstance(text, str):
        return None
    found = _PLAIN.fullmatch(text)
    if found is None:
        return None
    major, minor, patch = found.groups()
    return int(major), int(minor), int(patch)


def fmt(v: Version) -> str:
    return f"{v[0]}.{v[1]}.{v[2]}"
