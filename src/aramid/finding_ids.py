"""Turn the finding id a person or agent typed into the ledger's full id.

Interop round 358: `aramid status` prints a finding as its first 12
characters, and every command that takes an id refused exactly that.
"""
from __future__ import annotations

from collections.abc import Mapping

# The shortest id aramid itself prints (`status`'s re-test line, `fid[:8]`).
MIN_PREFIX = 8


def _unknown(given: str) -> str:
    return (f"unknown finding id {given} -- give the full id from `aramid ledger filter`, "
            f"or at least its first {MIN_PREFIX} characters")


def expand(state: Mapping[str, object], given: str) -> tuple[str | None, str]:
    """`(full id, "")`, or `(None, why)` to print after the command's name.

    An exact id wins. Otherwise a prefix of at least `MIN_PREFIX` characters
    that starts exactly one finding expands to it. Every finding counts,
    whatever its status: `reopen` acts on fixed ones, so a prefix shared with
    a closed finding is not unique. Ids stay exact everywhere else
    (suppressions, overrides, the baseline); only what was typed is expanded."""
    if given in state:
        return given, ""
    if len(given) < MIN_PREFIX:
        return None, _unknown(given)
    matches = sorted(fid for fid in state if fid.startswith(given))
    if len(matches) == 1:
        return matches[0], ""
    if matches:
        return None, (f"finding id {given} is ambiguous -- {len(matches)} findings start "
                      f"with it: {', '.join(matches)}; give more characters")
    return None, _unknown(given)
