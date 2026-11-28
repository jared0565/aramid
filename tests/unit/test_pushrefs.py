"""The git pre-push stdin contract, owned by `aramid.pushrefs`.

Interop round 176 (graphite-agent), reproduced here: over smart HTTP git
runs the pre-push hook first and only then resolves the refspec by NAME in
`send-pack`, so a commit made while the hook runs ships while `git push`
prints the pre-hook range. The gate has to know which refs it certified and
notice when one of them moved.
"""
import io
import subprocess
from pathlib import Path

from aramid import pushrefs

ZERO = "0" * 40


def _git(root, *a):
    return subprocess.run(["git", *a], cwd=root, check=True, capture_output=True,
                          text=True).stdout.strip()


def _repo(tmp_path) -> Path:
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    _git(r, "commit", "-q", "--allow-empty", "-m", "c0")
    return r


# ------------------------------------------------------------------ parse ---

def test_parse_reads_the_four_fields_git_writes_per_line():
    a, b = "a" * 40, "b" * 40
    got = pushrefs.parse_push_lines(f"refs/heads/main {a} refs/heads/main {b}\n")
    assert got == [pushrefs.PushRef("refs/heads/main", a, "refs/heads/main", b)]


def test_parse_drops_a_deletion_nothing_ships():
    # `git push origin :gone` -> local ref "(delete)" and an all-zero sha.
    assert pushrefs.parse_push_lines(f"(delete) {ZERO} refs/heads/gone {'c' * 40}\n") == []


def test_either_deletion_marker_alone_drops_the_line():
    # git writes both for a deletion; either one means nothing ships, so
    # neither is needed beside the other (`or -> and` kept these lines).
    a = "a" * 40
    assert pushrefs.parse_push_lines(f"(delete) {a} refs/heads/gone {a}\n") == []
    assert pushrefs.parse_push_lines(f"refs/heads/gone {ZERO} refs/heads/gone {a}\n") == []


def test_parse_skips_a_malformed_line_and_keeps_the_rest():
    a = "a" * 40
    text = f"garbage\nrefs/heads/main {a} refs/heads/main {ZERO}\n\n"
    assert [r.local_ref for r in pushrefs.parse_push_lines(text)] == ["refs/heads/main"]


def test_parse_of_nothing_is_nothing():
    assert pushrefs.parse_push_lines("") == []


# ---------------------------------------------------------- read_hook_stdin ---

def test_stdin_is_read_only_under_the_marker(monkeypatch):
    monkeypatch.setattr("sys.stdin", io.StringIO("refs/heads/main x refs/heads/main y\n"))
    monkeypatch.delenv(pushrefs.HOOK_ENV, raising=False)
    assert pushrefs.read_hook_stdin() is None
    monkeypatch.setenv(pushrefs.HOOK_ENV, "pre-push")
    monkeypatch.setattr("sys.stdin", io.StringIO("refs/heads/main x refs/heads/main y\n"))
    assert pushrefs.read_hook_stdin() == "refs/heads/main x refs/heads/main y\n"


def test_the_remote_is_read_only_under_the_marker_and_never_empty(monkeypatch):
    """git hands a pre-push hook the remote's name as `$1`; the shim exports it beside the
    marker (llm-review 6ddc2128b981). By hand there is no push and no remote; a shim that
    forwards nothing (a pre-commit hook has no `$1`) exports an empty one, which is none."""
    monkeypatch.setenv(pushrefs.REMOTE_ENV, "fork")
    monkeypatch.delenv(pushrefs.HOOK_ENV, raising=False)
    assert pushrefs.read_hook_remote() is None
    monkeypatch.setenv(pushrefs.HOOK_ENV, "pre-push")
    assert pushrefs.read_hook_remote() == "fork"
    monkeypatch.setenv(pushrefs.REMOTE_ENV, "")
    assert pushrefs.read_hook_remote() is None
    monkeypatch.delenv(pushrefs.REMOTE_ENV)
    assert pushrefs.read_hook_remote() is None


def test_every_parsed_ref_carries_the_remote_it_goes_to():
    a, b = "a" * 40, "b" * 40
    text = f"refs/heads/main {a} refs/heads/main {b}\nrefs/heads/x {b} refs/heads/x {ZERO}\n"
    assert {r.remote for r in pushrefs.parse_push_lines(text, "fork")} == {"fork"}
    assert {r.remote for r in pushrefs.parse_push_lines(text)} == {None}


def test_a_tty_is_never_read_even_under_the_marker(monkeypatch):
    class Tty:
        def isatty(self):
            return True

        def read(self):
            raise AssertionError("must not block on a terminal")
    monkeypatch.setenv(pushrefs.HOOK_ENV, "pre-push")
    monkeypatch.setattr("sys.stdin", Tty())
    assert pushrefs.read_hook_stdin() is None


# --------------------------------------------------------- certify + drift ---

def test_a_commit_after_certify_is_drift_naming_both_shas(tmp_path):
    r = _repo(tmp_path)
    before = _git(r, "rev-parse", "HEAD")
    cert = pushrefs.certify(
        r, [pushrefs.PushRef("refs/heads/main", before, "refs/heads/main", ZERO)], hook=True)
    assert cert.head_at_start == before and cert.hook is True
    _git(r, "commit", "-q", "--allow-empty", "-m", "during the hook")
    after = _git(r, "rev-parse", "HEAD")
    assert pushrefs.drift(r, cert) == [pushrefs.Moved("refs/heads/main", before, after)]


def test_no_commit_is_no_drift(tmp_path):
    r = _repo(tmp_path)
    sha = _git(r, "rev-parse", "HEAD")
    cert = pushrefs.certify(
        r, [pushrefs.PushRef("refs/heads/main", sha, "refs/heads/main", ZERO)], hook=True)
    assert pushrefs.drift(r, cert) == []


def test_without_refs_head_itself_is_certified(tmp_path):
    # By hand (no marker) there are no stdin lines: HEAD at start vs now.
    r = _repo(tmp_path)
    before = _git(r, "rev-parse", "HEAD")
    cert = pushrefs.certify(r, [], hook=False)
    assert pushrefs.drift(r, cert) == []
    _git(r, "commit", "-q", "--allow-empty", "-m", "moved")
    after = _git(r, "rev-parse", "HEAD")
    assert pushrefs.drift(r, cert) == [pushrefs.Moved("HEAD", before, after)]


def test_a_ref_that_no_longer_resolves_counts_as_moved(tmp_path):
    # Fail closed on drift: a ref the gate cannot re-resolve is not certified.
    r = _repo(tmp_path)
    sha = _git(r, "rev-parse", "HEAD")
    cert = pushrefs.certify(
        r, [pushrefs.PushRef("refs/heads/gone", sha, "refs/heads/gone", ZERO)], hook=True)
    assert pushrefs.drift(r, cert) == [pushrefs.Moved("refs/heads/gone", sha, None)]


def test_an_annotated_tag_is_not_drift_the_tag_object_is_what_git_handed_over(tmp_path):
    # Interop round 193 (graphite-agent): git's pre-push stdin carries the
    # ref's OBJECT id -- for an annotated tag that is the tag object, not
    # the commit it peels to. Re-resolving through ^{commit} peeled one side
    # only, so every annotated tag push was refused as "moved".
    r = _repo(tmp_path)
    _git(r, "tag", "-a", "v1", "-m", "Release v1")
    tag_obj = _git(r, "rev-parse", "refs/tags/v1")
    assert tag_obj != _git(r, "rev-parse", "refs/tags/v1^{}")   # really annotated
    cert = pushrefs.certify(
        r, [pushrefs.PushRef("refs/tags/v1", tag_obj, "refs/tags/v1", ZERO)], hook=True)
    assert pushrefs.drift(r, cert) == []


def test_a_lightweight_tag_is_not_drift_either(tmp_path):
    r = _repo(tmp_path)
    _git(r, "tag", "v1")
    sha = _git(r, "rev-parse", "refs/tags/v1")
    assert sha == _git(r, "rev-parse", "HEAD")
    cert = pushrefs.certify(
        r, [pushrefs.PushRef("refs/tags/v1", sha, "refs/tags/v1", ZERO)], hook=True)
    assert pushrefs.drift(r, cert) == []


def test_an_annotated_tag_recreated_during_the_gate_is_drift(tmp_path):
    # Like with like, UNPEELED: what ships at exit is the ref's current
    # object. A tag re-created on the same commit is a different tag object
    # (peeling both sides would hide that) and is not what was certified.
    r = _repo(tmp_path)
    _git(r, "tag", "-a", "v1", "-m", "Release v1")
    before = _git(r, "rev-parse", "refs/tags/v1")
    cert = pushrefs.certify(
        r, [pushrefs.PushRef("refs/tags/v1", before, "refs/tags/v1", ZERO)], hook=True)
    _git(r, "tag", "-a", "-f", "v1", "-m", "Release v1, re-tagged")
    after = _git(r, "rev-parse", "refs/tags/v1")
    assert after != before and _git(r, "rev-parse", "v1^{}") == _git(r, "rev-parse", "HEAD")
    assert pushrefs.drift(r, cert) == [pushrefs.Moved("refs/tags/v1", before, after)]


# ---------------------------------------------------------------- resolve ---


def _fake_git(monkeypatch, returncode, stdout):
    def run(root, *args):
        return subprocess.CompletedProcess(["git", *args], returncode, stdout=stdout, stderr="")
    monkeypatch.setattr(pushrefs.gitutil, "_run", run)


def test_rev_parse_is_none_when_git_fails_even_if_it_printed(tmp_path, monkeypatch):
    # The 06:00Z drain of 2026-09-05 confirmed `and -> or` on this guard
    # unkilled. Both halves are load-bearing: a failed git that still wrote
    # to stdout must not certify a sha, or drift compares garbage as a ref.
    _fake_git(monkeypatch, 128, "deadbeef\n")
    assert pushrefs._rev_parse(tmp_path, "refs/tags/v1") is None


def test_rev_parse_is_none_not_empty_when_git_succeeds_silently(tmp_path, monkeypatch):
    # The other half: a zero exit with nothing printed is "no object", None,
    # never the empty string (which `or` would hand back as a sha).
    _fake_git(monkeypatch, 0, "")
    assert pushrefs._rev_parse(tmp_path, "HEAD") is None


# ----------------------------------------------------------------- render ---

def test_render_is_the_line_the_finding_asked_for():
    moved = [pushrefs.Moved("refs/heads/main", "12a1d68" + "0" * 33, "673c804" + "1" * 33)]
    assert pushrefs.render(moved) == \
        "main moved during the gate: 12a1d68 -> 673c804; re-run the push"


def test_render_names_every_moved_ref_one_per_line():
    moved = [pushrefs.Moved("refs/heads/main", "a" * 40, "b" * 40),
             pushrefs.Moved("refs/heads/dev", "c" * 40, None)]
    assert pushrefs.render(moved).splitlines() == [
        "main moved during the gate: aaaaaaa -> bbbbbbb; re-run the push",
        "dev moved during the gate: ccccccc -> (no longer resolves); re-run the push"]


def test_payload_shapes_are_plain_dicts():
    cert = pushrefs.Certification(
        (pushrefs.PushRef("refs/heads/main", "a" * 40, "refs/heads/main", ZERO),), "a" * 40, True)
    assert pushrefs.payload_refs(cert) == [{"local_ref": "refs/heads/main", "local_sha": "a" * 40,
                                           "remote_ref": "refs/heads/main", "remote_sha": ZERO}]
    assert pushrefs.payload_moved([pushrefs.Moved("refs/heads/main", "a" * 40, "b" * 40)]) == \
        [{"ref": "refs/heads/main", "before": "a" * 40, "after": "b" * 40}]


# ------------------------------------------- a ref that is not checked out ---
# Measured 2026-11-28 on 0.21.0: `git push origin other-branch` from a clean
# checkout printed `no findings` for a branch holding a semgrep finding. The
# gate reads the checked-out FILES; the commits git names on stdin are only
# pinned against moving. A consumer's push went out that way on 2026-11-27,
# two minutes after its own worktree had refused it.

def _side_branch(r) -> str:
    """A commit on `side` that `main` does not hold; `main` stays checked out."""
    _git(r, "checkout", "-q", "-b", "side")
    _git(r, "commit", "-q", "--allow-empty", "-m", "side work")
    sha = _git(r, "rev-parse", "HEAD")
    _git(r, "checkout", "-q", "main")
    return sha


def _cert(r, *refs):
    return pushrefs.certify(r, list(refs), hook=True)


def test_the_checked_out_commit_is_examined(tmp_path):
    r = _repo(tmp_path)
    head = _git(r, "rev-parse", "HEAD")
    ref = pushrefs.PushRef("refs/heads/main", head, "refs/heads/main", ZERO)
    assert pushrefs.unexamined(r, _cert(r, ref)) == []


def test_a_branch_that_is_not_checked_out_is_unexamined(tmp_path):
    # Breaks if the gate goes back to certifying whatever git names while
    # reading the files of another commit.
    r = _repo(tmp_path)
    side = _side_branch(r)
    ref = pushrefs.PushRef("refs/heads/side", side, "refs/heads/side", ZERO)
    assert pushrefs.unexamined(r, _cert(r, ref)) == [ref]


def test_an_ancestor_of_the_checked_out_commit_is_examined(tmp_path):
    # `git push origin main` from a branch built on main, and a release tag
    # on a commit HEAD has moved past: the checked-out history holds them.
    r = _repo(tmp_path)
    base = _git(r, "rev-parse", "HEAD")
    _git(r, "commit", "-q", "--allow-empty", "-m", "c1")
    ref = pushrefs.PushRef("refs/heads/old", base, "refs/heads/old", ZERO)
    assert pushrefs.unexamined(r, _cert(r, ref)) == []


def test_a_descendant_of_the_checked_out_commit_is_unexamined(tmp_path):
    # Breaks if the ancestry test is run the wrong way round: a commit AHEAD
    # of HEAD holds work the checked-out files do not.
    r = _repo(tmp_path)
    _git(r, "checkout", "-q", "-b", "ahead")
    _git(r, "commit", "-q", "--allow-empty", "-m", "ahead")
    ahead = _git(r, "rev-parse", "HEAD")
    _git(r, "checkout", "-q", "main")
    ref = pushrefs.PushRef("refs/heads/ahead", ahead, "refs/heads/ahead", ZERO)
    assert pushrefs.unexamined(r, _cert(r, ref)) == [ref]


def test_an_annotated_tag_on_the_checked_out_commit_is_examined(tmp_path):
    # git hands the hook the TAG object's id; it has to be peeled to compare.
    r = _repo(tmp_path)
    _git(r, "tag", "-a", "v1", "-m", "v1")
    tag_obj = _git(r, "rev-parse", "refs/tags/v1")
    assert tag_obj != _git(r, "rev-parse", "HEAD")
    ref = pushrefs.PushRef("refs/tags/v1", tag_obj, "refs/tags/v1", ZERO)
    assert pushrefs.unexamined(r, _cert(r, ref)) == []


def test_an_annotated_tag_on_another_branch_is_unexamined(tmp_path):
    r = _repo(tmp_path)
    _side_branch(r)
    _git(r, "tag", "-a", "vside", "-m", "x", "side")
    ref = pushrefs.PushRef("refs/tags/vside", _git(r, "rev-parse", "refs/tags/vside"),
                           "refs/tags/vside", ZERO)
    assert pushrefs.unexamined(r, _cert(r, ref)) == [ref]


def test_an_object_git_cannot_resolve_is_unexamined(tmp_path):
    # Fail closed, as `drift` does: a sha this repo cannot read is not a
    # commit anyone here examined.
    r = _repo(tmp_path)
    ref = pushrefs.PushRef("refs/heads/x", "a" * 40, "refs/heads/x", ZERO)
    assert pushrefs.unexamined(r, _cert(r, ref)) == [ref]


def test_only_the_refs_off_the_checked_out_history_are_named(tmp_path):
    r = _repo(tmp_path)
    head = _git(r, "rev-parse", "HEAD")
    side = _side_branch(r)
    good = pushrefs.PushRef("refs/heads/main", head, "refs/heads/main", ZERO)
    bad = pushrefs.PushRef("refs/heads/side", side, "refs/heads/side", ZERO)
    assert pushrefs.unexamined(r, _cert(r, good, bad)) == [bad]


def test_a_run_by_hand_names_no_refs_and_has_nothing_unexamined(tmp_path):
    r = _repo(tmp_path)
    assert pushrefs.unexamined(r, pushrefs.certify(r, [], hook=False)) == []


def test_the_refusal_names_the_ref_both_commits_and_the_way_out(tmp_path):
    r = _repo(tmp_path)
    head = _git(r, "rev-parse", "HEAD")
    side = _side_branch(r)
    cert = _cert(r, pushrefs.PushRef("refs/heads/side", side, "refs/heads/side", ZERO))
    assert pushrefs.render_unexamined(pushrefs.unexamined(r, cert), cert) == (
        f"refused -- side is at {side[:12]}, which is not the commit checked out here "
        f"({head[:12]}) and not an ancestor of it. The gate examines the checked-out "
        "files, so that commit would be pushed without being examined. Check it out "
        "and push from there (`git switch side`); nothing was run.")
