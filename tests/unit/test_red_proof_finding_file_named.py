"""Red proof when the test command names the finding's own file (channel
round 366, graphite, 2026-12-07).

A checker run as `python check.py .github/workflows/publish.yml` names the
file it checks. Red proof keeps every file the command names at HEAD -- a
named file is normally the test -- so the fixed file was never backed out:

  - a fix commit that changed only that file was refused as changing "no
    existing source file";
  - one that changed it and a doc backed out the doc alone, the check still
    passed, and the close was refused as "the test does not detect what
    that commit fixed" -- false, the check fails on the parent's file.

The finding's own file is where the defect was. When the fix commit
modified it, it is backed out with the fix even if the command names it.
Every OTHER named file still stays at HEAD (`test_a_named_checker_that_is_not_
the_findings_file_still_stays_at_head` holds that line).

Seams as in test_ledger_resolve_fixed.py: a small real git repo per test,
checks are tiny scripts run with this interpreter."""
import shlex
import subprocess
import sys

import pytest

from aramid import evidenced_close
from aramid.commands import ledger_cmd as lc
from aramid.commands.ledger_cmd import cmd_ledger_resolve_fixed
from aramid.ledger import Ledger
from aramid.models import EventType, Finding, Gate, Severity, Source, Verdict

FID = "wf1"
WF = ".github/workflows/publish.yml"
CHECKER = "scripts/check_pins.py"
# Passes when the file named on the command line pins its action by sha.
_CHECK = ("import sys\n"
          f"path = sys.argv[1] if len(sys.argv) > 1 else {WF!r}\n"
          "text = open(path, encoding='utf-8').read()\n"
          "sys.exit(0 if '@sha' in text else 1)\n")
_BUG = "uses: a/b@v7\n"
_FIXED = "uses: a/b@sha # v7\n"


def _git(root, *args):
    cp = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
        cwd=root, capture_output=True, text=True)
    assert cp.returncode == 0, cp.stderr
    return cp.stdout.strip()


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(root, files, message):
    for rel, text in files.items():
        _write(root, rel, text)
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    root, empty = tmp_path / "repo", tmp_path / "empty-template"
    root.mkdir()
    empty.mkdir()
    _git(root, "init", "-q", f"--template={empty}", "-b", "main")
    c1 = _commit(root, {".gitignore": ".aramid/\n__pycache__/\n", WF: _BUG,
                        CHECKER: _CHECK, "DOC.md": "doc\n"}, "c1: the bug")
    return root, c1


def _argv(*named):
    return [sys.executable, CHECKER, *named]


def _seed(root, head):
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        f = Finding(FID, "llm-review", "llm/a05", "high", Severity.HIGH, Verdict.WARN,
                    WF, 1, "action not pinned by sha", "uses: a/b@v7", Gate.PRE_PUSH,
                    source=Source.LLM)
        led.record_run("r1", "2026-12-07T00:00:00+00:00", "pre-push",
                       {"llm-review"}, {WF}, [f], head=head)
    finally:
        led.close()


def _closes(root):
    led = Ledger(root / ".aramid" / "ledger.db")
    try:
        return [e for e in led.events()
                if e.type is EventType.FINDING_RESOLVED
                and e.payload.get("auto_resolved") == "evidenced_close"]
    finally:
        led.close()


def test_a_fix_to_the_named_finding_file_alone_is_proven_through_the_command(repo, capsys):
    """Round 366 case 1, end to end: `ledger resolve --fixed --red-proof`
    hands the finding's file to red proof, which backs it out although the
    command names it. Before the fix this was refused as changing "no
    existing source file"."""
    root, c1 = repo
    c2 = _commit(root, {WF: _FIXED}, "c2: pin by sha")
    _seed(root, c1)

    rc = cmd_ledger_resolve_fixed(root, FID, c2, shlex.join(_argv(WF)), "pinned",
                                  red_proof=True)

    out, err = capsys.readouterr()
    assert (rc, err) == (0, "")
    [close] = _closes(root)
    proof = close.payload["red_proof"]
    assert (proof["at"], proof["backed_out"], proof["pre_fix_rc"]) == ("head", 1, 1)
    assert proof["finding_file"] == WF


def test_a_fix_with_docs_and_a_later_edit_is_proven_at_the_fix_commit(repo):
    """Round 366 case 2 (graphite b6819b9): the fix changed the workflow and a
    doc, and a later commit edited the workflow again. The doc alone used to
    be backed out, the check passed, and the close was refused as a test
    that does not detect the fix. Now the workflow is backed out too; the
    later edit conflicts with that, so the proof is shown at the fix
    commit."""
    root, _c1 = repo
    c2 = _commit(root, {WF: _FIXED, "DOC.md": "doc, pinned\n"}, "c2: the fix")
    head = _commit(root, {WF: _FIXED + "more: 1\n"}, "c3: later edit")

    proof = evidenced_close.red_proof(root, c2, head, _argv(WF), 60, finding_file=WF)

    assert (proof["at"], proof["backed_out"], proof["pre_fix_rc"]) == ("commit", 2, 1)
    assert proof["finding_file"] == WF


def test_without_the_finding_file_the_named_file_still_stays_at_head(repo):
    """The old rule, unchanged when the caller says nothing of the finding's
    file: the named workflow stays, and nothing is left to back out. The
    refusal now says why the workflow stayed (round 366 item 2)."""
    root, _c1 = repo
    c2 = _commit(root, {WF: _FIXED}, "c2: pin by sha")

    with pytest.raises(evidenced_close.Refused) as exc:
        evidenced_close.red_proof(root, c2, c2, _argv(WF), 60)

    c = c2[:12]
    assert str(exc.value) == (
        f"{c} changes no existing source file -- only tests, or only new files. Red "
        f"proof backs the commit out and reruns the test, so there is nothing it could "
        f"take away -- the test command names {WF}, which {c} changed: red proof keeps "
        f"a file the command names at HEAD, as the test, unless it is the finding's own "
        f"file")


def test_a_passing_run_names_the_changed_file_the_command_kept(repo):
    """Round 366 item 2: the doc was backed out, the named workflow stayed,
    and the check passed. The refusal no longer only blames the test: it
    names the file that stayed because the command names it."""
    root, _c1 = repo
    c2 = _commit(root, {WF: _FIXED, "DOC.md": "doc, pinned\n"}, "c2: the fix")

    with pytest.raises(evidenced_close.Refused) as exc:
        evidenced_close.red_proof(root, c2, c2, _argv(WF), 60)

    c = c2[:12]
    assert str(exc.value) == (
        f"the test also passes with {c} backed out -- it does not detect what that "
        f"commit fixed, so it is not evidence that the finding is fixed -- the test "
        f"command names {WF}, which {c} changed: red proof keeps a file the command "
        f"names at HEAD, as the test, unless it is the finding's own file")


def test_a_named_checker_that_is_not_the_findings_file_still_stays_at_head(repo):
    """Only the finding's own file leaves the named set. The fix commit also
    rewrote the checker, which the command names: it stays at HEAD. Backed
    out, it would be c1's checker, which passes on anything -- and the close
    would be refused as a test that does not detect the fix."""
    root, _c1 = repo
    _commit(root, {CHECKER: "import sys\nsys.exit(0)\n"}, "c1b: a checker that checks nothing")
    c2 = _commit(root, {WF: _FIXED, CHECKER: _CHECK}, "c2: the fix and a real checker")

    proof = evidenced_close.red_proof(root, c2, c2, _argv(WF), 60, finding_file=WF)

    assert (proof["at"], proof["backed_out"], proof["pre_fix_rc"]) == ("head", 1, 1)


@pytest.mark.parametrize("at, line", [
    ("head", "red proof: exit 1 with that commit backed out against b0 -- 1 of its path(s), "
             f"among them {WF}, the finding's own file, though the command names it; its "
             "tests, the files it added and the other files the command names stayed"),
    ("commit", "red proof at the fix commit (it can no longer be backed out of HEAD: 1 "
               "file(s) in conflict): exit 1 with it backed out against b0 -- 2 of its "
               f"path(s), among them {WF}, the finding's own file, though the command "
               "names it; 1 test file(s) brought in from HEAD"),
])
def test_ledger_show_names_the_finding_file_backed_out_though_named(at, line):
    """`ledger show` said "the files the command names stayed", which is no
    longer so when the finding's own file was among them."""
    proof = {"at": at, "base": "b0", "control_rc": 0, "pre_fix_rc": 1,
             "backed_out": 1 if at == "head" else 2, "finding_file": WF,
             "head_conflicts": 1, "brought": 1}
    assert lc._red_line(proof) == line


@pytest.mark.parametrize("bad", [7, ["x.yml"], {"path": "x.yml"}])
def test_ledger_show_ignores_a_finding_file_that_is_not_a_string(bad):
    """The log is read back as written, by any version: a `finding_file` that
    is not a non-empty string names nothing, and the line reads as a proof
    without one (drain mutant `and -> or` at ledger_cmd.py:222)."""
    proof = {"at": "head", "base": "b0", "control_rc": 0, "pre_fix_rc": 1,
             "backed_out": 1}
    line = lc._red_line({**proof, "finding_file": bad})
    assert "the finding's own file" not in line
    assert line == lc._red_line(proof)


def test_a_finding_file_the_fix_did_not_touch_records_nothing(repo):
    """The fix landed elsewhere: the finding's file is not among what the
    commit changed, so the event does not claim it was backed out."""
    root, _c1 = repo
    c2 = _commit(root, {WF: _FIXED}, "c2: pin by sha")

    proof = evidenced_close.red_proof(root, c2, c2, _argv(), 60, finding_file="other.yml")

    assert "finding_file" not in proof
    assert (proof["at"], proof["backed_out"]) == ("head", 1)
