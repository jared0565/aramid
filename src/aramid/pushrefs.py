"""The git pre-push stdin contract: what a pre-push gate certifies.

git hands every pre-push hook one line per ref on stdin --
`<local ref> <local sha> <remote ref> <remote sha>` -- and, over a native
transport, ships exactly those local shas. Over smart HTTP it does not:
the parent runs the hook first, then `git-remote-http` spawns
`git send-pack --stdin`, which is handed the refspec by NAME and resolves
it itself, at hook EXIT. A commit made on the branch while the hook runs
therefore ships, ungated, while `git push` prints the pre-hook range.
Measured 2026-09-04 (git 2.53.0.windows.1, `file://` control vs a
`git http-backend` shim; interop round 176 saw it first, in production:
an 18-minute gate certified `12a1d68`, GitHub received `673c804`).

So the gate has to (1) know which refs it certified -- the lines above --
and (2) re-resolve them when it is done, and fail if one moved. This
module owns both halves; `commands.check` calls `certify` before the
runners and `pipeline.run_gate` calls `drift` after the last one.

Stdin is read ONLY under `ARAMID_HOOK` (the managed shim exports it).
By hand and in CI the process may have an empty non-tty stdin too, and
reading it there would turn CI's pre-push-tier run into "nothing to push".
So is `ARAMID_PUSH_REMOTE`, the remote's name git hands the hook as `$1`,
which the pre-push shim exports beside it: the departure reader judges
against THAT remote (llm-review 6ddc2128b981). A shim generated before it
exports nothing, and the reader guesses origin, as it did.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from aramid import gitutil

HOOK_ENV = "ARAMID_HOOK"
REMOTE_ENV = "ARAMID_PUSH_REMOTE"
_ZERO = "0" * 40
_DELETE = "(delete)"


@dataclass(frozen=True)
class PushRef:
    local_ref: str
    local_sha: str
    remote_ref: str
    remote_sha: str
    remote: str | None = None   # the remote's name, when the hook said; None: unknown


@dataclass(frozen=True)
class Certification:
    refs: tuple[PushRef, ...]
    head_at_start: str | None
    hook: bool          # True when the refs came from git's stdin under the marker


@dataclass(frozen=True)
class Moved:
    ref: str
    before: str
    after: str | None   # None: the ref no longer resolves -- also not certified


def parse_push_lines(text: str, remote: str | None = None) -> list[PushRef]:
    """One `PushRef` per well-formed stdin line, each going to `remote`. A
    malformed line is skipped rather than raised on -- this runs inside a
    gate -- and a deletion (`(delete)` / all-zero local sha) is dropped:
    nothing ships, nothing to certify."""
    out: list[PushRef] = []
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        local_ref, local_sha, remote_ref, remote_sha = parts
        if local_ref == _DELETE or local_sha == _ZERO:
            continue
        out.append(PushRef(local_ref, local_sha, remote_ref, remote_sha, remote))
    return out


def read_hook_stdin() -> str | None:
    """The whole of stdin when the managed shim says git is on the other end
    of it (`ARAMID_HOOK` set) and it is not a terminal; else None. Never
    blocks: git closes the pipe after writing the lines, and a terminal is
    never read."""
    if not os.environ.get(HOOK_ENV):
        return None
    stream = sys.stdin
    if stream is None:
        return None
    try:
        if stream.isatty():
            return None
        return stream.read()
    except (OSError, ValueError, AttributeError):
        return None


def read_hook_remote() -> str | None:
    """The remote's name the pre-push shim exported, under the same marker
    as stdin; None by hand, or when the shim exported none or an empty one."""
    if not os.environ.get(HOOK_ENV):
        return None
    return os.environ.get(REMOTE_ENV) or None


def _rev_parse(root: Path, spec: str) -> str | None:
    try:
        cp = gitutil._run(root, "rev-parse", "--verify", "--quiet", spec)
    except Exception:
        return None
    sha = (cp.stdout or "").strip()
    return sha if cp.returncode == 0 and sha else None


def _resolve(root: Path, ref: str) -> str | None:
    """The COMMIT a rev peels to -- right for HEAD, wrong for a pushed ref."""
    return _rev_parse(root, f"{ref}^{{commit}}")


def _resolve_object(root: Path, ref: str) -> str | None:
    """The object a ref names, UNPEELED: for an annotated tag the tag object,
    which is what git's pre-push stdin carries and what send-pack ships at
    exit. Comparing a peeled re-resolution against it read every annotated
    tag push as "moved" (interop round 193)."""
    return _rev_parse(root, ref)


def head(root: Path) -> str | None:
    """HEAD's commit sha now, or None outside a repo / on an unborn branch."""
    return _resolve(Path(root), "HEAD")


def certify(root: Path, refs, hook: bool) -> Certification:
    """Pin what this gate run is certifying: the refs git named (already
    carrying the shas git resolved) and HEAD as of now."""
    return Certification(tuple(refs), _resolve(Path(root), "HEAD"), bool(hook))


def drift(root: Path, cert: Certification) -> list[Moved]:
    """Every certified ref re-resolved, unpeeled, like with like: git handed
    the hook each ref's object id (a tag object for an annotated tag) and
    ships whatever the ref names at exit. A ref whose object differs from the
    one git handed the hook has moved; one that no longer resolves is reported
    moved with `after=None` -- fail closed, it is not what was certified.
    With no refs (by hand, no marker) HEAD at start is compared with HEAD
    now, under the name `HEAD`."""
    root = Path(root)
    moved: list[Moved] = []
    if cert.refs:
        for r in cert.refs:
            now = _resolve_object(root, r.local_ref)
            if now != r.local_sha:
                moved.append(Moved(r.local_ref, r.local_sha, now))
        return moved
    if cert.head_at_start is None:
        return moved
    now = _resolve(root, "HEAD")
    if now != cert.head_at_start:
        moved.append(Moved("HEAD", cert.head_at_start, now))
    return moved


def _is_ancestor(root: Path, commit: str, of: str) -> bool:
    try:
        cp = gitutil._run(root, "merge-base", "--is-ancestor", commit, of)
    except Exception:
        return False
    return cp.returncode == 0


def unexamined(root: Path, cert: Certification) -> list[PushRef]:
    """The certified refs whose commit is not in the checked-out history.

    The gate reads the checked-out FILES. git's stdin lines say which commits
    ship, and nothing ties the two together: `git push origin other-branch`
    from a clean checkout printed `no findings` for a branch holding a finding
    (measured on 0.21.0, 2026-11-28; a consumer's push went out that way the
    day before, two minutes after its own worktree had refused it). So a ref
    passes only when its commit IS the checked-out one or an ancestor of it.

    An ancestor passes because the checked-out history holds it: `git push
    origin main` from a branch built on main, a tag on a commit HEAD has moved
    past. That is a judgement about reach, not proof: the files of the
    ancestor's own tree are not the ones read.

    Fails closed, like `drift`: a sha that does not peel to a commit here, or
    no HEAD to compare with, is unexamined. No refs (a run by hand) is no
    claim about any commit, so nothing is unexamined."""
    root = Path(root)
    out: list[PushRef] = []
    for r in cert.refs:
        commit = _resolve(root, r.local_sha)
        if commit is None or cert.head_at_start is None:
            out.append(r)
        elif commit != cert.head_at_start and not _is_ancestor(root, commit, cert.head_at_start):
            out.append(r)
    return out


def render_unexamined(refs, cert: Certification) -> str:
    """One refusal sentence per ref, each complete by itself."""
    head = (cert.head_at_start or "nothing")[:12]
    lines = []
    for r in refs:
        name = short_ref(r.local_ref)
        switch = (f"git switch {name}" if r.local_ref.startswith("refs/heads/")
                  else f"git switch --detach {name}")
        lines.append(
            f"refused -- {name} is at {r.local_sha[:12]}, which is not the commit checked "
            f"out here ({head}) and not an ancestor of it. The gate examines the "
            "checked-out files, so that commit would be pushed without being examined. "
            f"Check it out and push from there (`{switch}`); nothing was run.")
    return "\n".join(lines)


def short_ref(ref: str) -> str:
    for prefix in ("refs/heads/", "refs/tags/"):
        if ref.startswith(prefix):
            return ref[len(prefix):]
    return ref


def render(moved) -> str:
    """One line per moved ref, the shape round 176 asked for."""
    lines = []
    for m in moved:
        after = m.after[:7] if m.after else "(no longer resolves)"
        lines.append(f"{short_ref(m.ref)} moved during the gate: {m.before[:7]} -> {after}; "
                     f"re-run the push")
    return "\n".join(lines)


def payload_refs(cert: Certification) -> list[dict]:
    return [{"local_ref": r.local_ref, "local_sha": r.local_sha,
             "remote_ref": r.remote_ref, "remote_sha": r.remote_sha} for r in cert.refs]


def payload_moved(moved) -> list[dict]:
    return [{"ref": m.ref, "before": m.before, "after": m.after} for m in moved]
