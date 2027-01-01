# Releasing aramid

aramid is published to [PyPI](https://pypi.org/project/aramid/) — `pip install
aramid` — and the same wheel and sdist are attached to a [GitHub Release].

**The same bytes reach both, and that is now a measured property rather than an
intention.** `publish-pypi` downloads the `gated-dist` artifact the integrity
gates inspected instead of rebuilding from the tag; after 0.2.0 the sha256 of
each file was identical on pypi.org, test.pypi.org and the GitHub Release. The
job used to `checkout` + `build` again, which meant the four gates below vouched
for bytes nobody published — and the two public channels could carry different
code under one version. Do not reintroduce a build step in a publish job.

## The single source of truth

`src/aramid/__init__.py`'s `__version__`. `pyproject.toml` declares
`dynamic = ["version"]` and reads that attribute, so there is nothing else to
keep in step. The release workflow refuses to publish a tag that disagrees
with it.

Versions are **PEP 440**, not semver — that is what Python packaging uses.
`0.1.0-rc1` and `0.1.0rc1` are the same version, and setuptools writes the
normalised form into the wheel. Either spelling is fine in `__version__`.

## Steps

1. **Bump `__version__`** in `src/aramid/__init__.py`.

2. **Regenerate the package metadata** — do not skip this, see below:

   ```bash
   python -c "from setuptools import setup; setup()" egg_info --egg-base src
   ```

3. **Update `CHANGELOG.md`**: move the `Unreleased` items under a new version
   heading with today's date, and refresh the link definitions at the bottom.

4. **Commit and push to `main`. Wait for CI to be green.** The tag should point
   at a commit CI has already vetted, not one that is about to be. This is
   **enforced by the workflow, not just advised**: its first job, `verify-ci`,
   asks the Actions API whether the `aramid` workflow has a completed, green
   run on the tagged commit and refuses to start the build otherwise. Tag
   early and it waits for the matrix (75-minute budget); tag a commit whose
   every run finished red and it fails at once, naming the runs. Re-run the
   red run to green, then re-run the release workflow from the Actions tab
   (`gh run rerun <run-id>`). No re-tag is needed unless the code changes.
   Any run on the exact commit counts, so a tag run that lost a runner does
   not fail a commit that was green on `main`.

   **Then check that nothing is waiting for a drain.** `aramid status` must
   read `queue: empty` with no `carrying` segment. A fix that scores under
   `[triage].min_score` is carried, not queued, and the release commit itself
   is one more of those; 0.21.2 shipped three source fixes that no drain had
   mutated, reviewed or fuzzed. If the line says `carrying ...`, or an item
   is queued:

   ```bash
   aramid triage --queue-carried     # queues what is carried; says so, or "nothing carried"
   aramid drain --repo .             # or wait for the scheduled drain
   aramid status                     # queue: empty, and read the open findings
   ```

   A finding that drain raises is fixed, or accepted by the operator, before
   the tag. The first release that carries this rule cannot follow it with
   the installed tool, which predates the flag: run it from the source tree
   for that one release.

5. **Tag and push the tag:**

   ```bash
   git tag -a vX.Y.Z       # must be exactly "v" + __version__
   git push origin vX.Y.Z
   ```

6. The `release` workflow takes it from there.

## Why step 2 is not optional

Package metadata is recorded at **build time**. Bump `__version__` without
regenerating it and the metadata still reports the old version, so
`tests/unit/test_version.py::test_installed_metadata_matches_dunder_version`
fails — by design, because that mismatch is real in your environment. Under
`pythonpath = ["src"]` the metadata `importlib.metadata` resolves is the
gitignored `src/aramid.egg-info`, so regenerating it is a purely local act that
never writes to `site-packages`.

**This step used to read "re-run `pip install -e .`", which contradicted this
same document's "Never `pip install -e .` in this repo" section below.** The
instruction predated the two-aramid separation and was never revisited;
following the release process literally would have collapsed the separation and
put this uncommitted working tree in front of every consumer repo on the
machine, with `aramid doctor` then reporting the machine as compromised. Caught
while cutting 0.3.1 — the first release attempted after the separation existed.

### The other thing the first post-separation release exposed

`test_version_flag_prints_the_real_version` spawns `python -m aramid --version`
as a **subprocess**, and a child inherits none of pytest's `pythonpath` ini
setting. So it was resolving the INSTALLED wheel and comparing that version to
the checkout's — a comparison that passed only while the two agreed, and went
red on the first bump. It now pins `PYTHONPATH` for the child, derived from
`aramid.__file__`. Measured at the time, with both aramids live:

```
bare subprocess          ->  aramid 0.3.0   (the installed wheel)
PYTHONPATH=src           ->  aramid 0.3.1   (the checkout under test)
```

The general rule, since this repo keeps rediscovering it: **a seam that must
reach a subprocess has to be an environment variable.** An ini setting, a
monkeypatch, or a `sys.path` edit stops at the process boundary.

That test then blocks the push, and the symptom is unhelpful:

```
$ git push origin vX.Y.Z
(+6 baseline findings)
44 findings open in ledger
error: failed to push some refs to '...'
```

`tests` is a BLOCK-tier runner, so a failing suite fails the pre-push gate,
and the gate's human-readable output does not name what blocked. If you see
that, run `python -m aramid check --gate pre-push --json` and look for a
finding whose tool is your test command's `argv[0]` (`python`, for this repo's
configured `[tests].command`). Found during the first end-to-end rehearsal of
this process, which is exactly what rehearsals are for.

## What the release workflow guarantees

Every check runs **before** the release is created, because a published
artifact cannot be recalled, only superseded:

| Gate | Catches |
| --- | --- |
| A completed, green `aramid` CI run on the tagged commit (`verify-ci`) | Publishing code the seven-leg matrix never passed. The v0.8.0 tag's own run was red (a macOS runner was never acquired) and until this gate nothing in the pipeline would have noticed |
| Tag matches `__version__` | Publishing `aramid-0.2.0.whl` under a tag called `v0.3.0` |
| Packaged data files present | A wheel missing the vendored OWASP ruleset, which makes semgrep crash on every pre-push in every consumer repo |
| Clean-venv smoke test | A wheel that installs but does not work: it installs into a fresh virtualenv, leaves the source tree so an accidental import of it fails, runs the console script, and asserts the ruleset resolves from inside `site-packages` |
| `twine check` | A package page that renders wrong — or, as was true right up until the 0.2.0 metadata work, one with **no description at all** |
| Clean-venv **sdist** smoke test | An sdist that publishes fine and fails on install. The wheel and the sdist are built by different code paths, and any consumer whose platform or policy forces a source build gets this artifact |

Both clean-venv smokes also run in CI on every push, one leg per OS
(`.github/scripts/installed_smoke.py`, PLAT-1), and the wheel's goes further:
it runs a real pre-push gate from the venv and requires the venv's own semgrep
to flag a fixture line. A smoke that fails here but passed on the tagged
commit's CI run means the release job's copy and the script have drifted.

## The 1.0 gate

A 1.0.0 tag needs two things the release workflow cannot check:

1. **`aramid fleet` reads `ready`** on the maintainer's machine: every active registered repo green on every criterion (a repo with no gate run in 7 days whose last row was green is parked and not counted; at least 3 must be active; parked-repos amendment, `docs/superpowers/specs/2026-11-27-aramid-fleet-parked-repos-design.md`), held for at least 14 days across at least 2 releases, with something armed somewhere (any `*_armed` flag true on a latest row; a semgrep or pack arm counts); a disarm inside the streak restarts it at the disarming row (fleet-readiness spec, `docs/superpowers/specs/2026-09-02-aramid-fleet-readiness-design.md`). The verdict is recomputed by every scheduled drain; the session-start hook and `aramid status` show it, and `readiness-reached` arrives as a notice.
2. **API freeze** (the manual criterion): the two most recent releases carry no `Changed` or `Removed` entry against the declared compatibility surface. The surface is declared, part by part, in the user guide's [Compatibility Promise](docs/user-guide.md#13-compatibility-promise), which also says which parts a test pins and which are promised but not yet pinned. Judged by reading `CHANGELOG.md` at release time. Not automated, but no longer
   invisible either: `tests/unit/test_cli_surface.py`, `test_config_keys_surface.py`,
   `test_reporter_json_surface.py` and `test_ledger_status_enum.py` freeze four of those parts --
   the CLI, the `aramid.toml` keys, `check --json` and the ledger statuses (API-2) -- so a change
   to one cannot land without a test edit that names it.

Until both hold, the next release is `0.x`. Cutting 1.0.0 on a `not-ready` verdict is a decision to make in the changelog, not silently.

## Promoting a release to the live tool

Releasing publishes an artifact. **Promoting installs it** as the tool every
other repo on this machine actually runs. They are separate acts, and a release
changes nothing for consumers until you promote it.

```
python scripts/promote_live.py 0.3.1 --confirm
```

Run it from a clean working tree at the release you promote. The script uses
the lock code of this checkout (`src/aramid`), not that of the live tool, so an
unfinished edit there would decide whether the live install may be replaced.

Without `--confirm` it resolves the release, downloads the wheel and verifies
its sha256 against the digest GitHub recorded, then stops without installing —
so the rehearsal exercises the part that can actually be wrong.

It reads the release with `gh`, which needs `git` on PATH as well as itself (a
Git Bash with neither on PATH is common). A `gh` that cannot start or exits
non-zero is reported as that, with gh's own last line, and exit 3; only a
release that really has no digest for the wheel is called one.

**It promotes aramid, not its dependencies.** aramid itself is reinstalled
with `--no-deps`. Before installing, the script asks pip
(`--dry-run --report`) which installed dependency versions a plain install
would change, prints them -- the dry run included -- and refuses if there are
any unless each is named with `--allow-dep-change NAME`. After installing, it
runs semgrep, ruff and pip-audit through the live install's own tool
resolution and compares `pip check` before and after: an analyzer that ran
before and does not now, or a new conflict, fails the promotion (exit 3).
Why: promoting 0.19.4 with `pip install --force-reinstall` upgraded semgrep to
a release with no Windows wheel, built it without its core binary, and broke
semgrep for every repo on this machine from 04:50Z to 06:46Z on 2026-10-02,
while the script printed OK. Before passing `--allow-dep-change`, check that
the new version has a wheel for this platform.

It refuses while a drain runs (`~/.aramid/drain.lock` exists), and while any
command of the live aramid holds the install lock, in whichever repo; it names
that command when it can. Swapping packages under a running gate can hand it a
half-installed tool. The script holds the lock itself until its last check has
finished, so a command that starts during a promotion exits 4, or 1 with a
Python import error while aramid's own files are being swapped: run it again.
Where the live install cannot be locked (on Windows, an install directory you
cannot write, as long as there is no `aramid.install.lock` beside the package
yet) or cannot be looked at, the script refuses and says so.

It also locks the directory pip will put the new install into: this Python's
`site-packages` if you can write there, otherwise your own user one. So a
command of the new version exits 4 during the promotion even when the live
aramid is an editable install, or when there is none. If your user
`site-packages` does not exist yet, the script makes it, as pip would, and if it
cannot, it refuses. One place it does not lock: a directory that your pip
settings choose instead (`user`, `target` or `prefix`). In that case start no
aramid command until the script has finished.

Before `--confirm`, still check by hand that none of these is running, because
the script cannot see them:

- a command of an aramid from before the lock. So always check before the FIRST
  promotion onto a version that has it;
- on Windows, a command of a live aramid that is an editable install: it has no
  lock, and the script says `no lock applies to the live install; continuing`;
- an analyzer that a gate left running after it ended;
- an MCP server started by an aramid from before the lock.

### Two aramids share this machine, and they must not converge

| | is | resolved by |
| --- | --- | --- |
| **live** | an installed wheel in `site-packages` | every other repo's git hooks, and `aramid` on PATH |
| **this checkout** | the working tree, edited constantly | this repo's own test suite, via `pythonpath = ["src"]` |

**This repo's own pre-push gate runs the LIVE tool, not the checkout.** That is
deliberate — you gate with exactly what consumers run, and a half-finished tree
can never block your own commits. The cost is real and worth knowing: a gate bug
you have just fixed still blocks you, and a gate feature you have just shipped
does not protect you, until you promote. Both were true on 2026-08-14, when an
`aramid override` security fix sat on `main` with the gate here still running
0.3.0 without it.

### What the script refuses to do, and why

- **It installs a released artifact, never a local build.** A locally built
  wheel is probably equivalent to the tagged one and cannot be proven identical.
  "Probably the same as the tag" is not a claim worth making about the thing
  every repo on the machine is about to run.
- **It aborts on a sha256 mismatch** rather than installing and warning.
- **It verifies afterwards in a clean interpreter** — `-P`, with `PYTHONPATH`
  stripped — because this session very likely has `PYTHONPATH` pointing at
  `src/`, and measuring under that would report the checkout and call it live.
- **It checks the installed path is outside this checkout**, not just that the
  version string matches. A version check alone passes for an editable install
  of a tree carrying the same `__version__`, which is the state being excluded.

### Never `pip install -e .` in this repo

One command collapses the separation: every consumer silently starts running
uncommitted edits, with nothing in their output saying so. This is not
hypothetical — a downstream repo ran an editable install of this tree for days,
and the remedy was for *them* to pin a wheel, a counterparty paying for a change
made here.

`aramid doctor` reports it if it happens anyway:

```
  EDITABLE aramid is installed editable from file:///F:/Projects/aramid
           every repo on this machine runs that working tree, including uncommitted edits
```

That check reads the installed distribution's `direct_url.json`, not
`aramid.__file__` — this repo's own suite imports the tree on purpose, so a
`__file__` check would fire on every legitimate run and be trained away.

### After promoting, push a throwaway annotated tag

The pre-push gate on every checkout runs the wheel that is LIVE, never the
candidate, so a release's own `vX.Y.Z` tag push (step 5) is certified by the
PREVIOUS release. 0.12.0 shipped a certification that refused every
annotated-tag push -- its own tag went out under 0.11.0 and could not have
caught it; graphite's 1.0.1 tag did, one hour after promotion (interop
round 193). So, once promoted, rehearse the shape the release just changed
the rules for, from this checkout:

```
git tag -a rehearsal-vX.Y.Z -m "rehearsal" && git push origin rehearsal-vX.Y.Z
sleep 90   # let the CI run this push spawns check the tag out before it goes
gh api -X DELETE repos/jared0565/aramid/git/refs/tags/rehearsal-vX.Y.Z && git tag -d rehearsal-vX.Y.Z
```

An annotated tag is the object git hands the hook UNPEELED; a branch push
proves nothing about it. Only then is the promotion done.

Two things the first run of this step (0.13.0, 2026-09-05) taught:

- **Delete the remote tag through the API, not with a deletion push, and
  not at once.** `aramid.yml` runs on every push, so the tag push starts a
  CI run on the tagged commit; delete the ref before that run's checkout
  and it fails with `couldn't find remote ref` -- harmless (`verify-ci`
  counts any green run on the commit) but a red mark for nothing. (A
  `git push origin :rehearsal-vX.Y.Z` would also do: the hook drops
  deletions from the ref list and skips the gate for a push that only
  deletes -- `nothing to push`. The API call is used because it leaves the
  ledger alone and needs no hook at all.)
- **The release whose hook is being fixed cannot push its own tag through
  the documented step 5.** Its tag is certified by the live hook, which is
  the one with the defect. The managed shim launches
  `python -P -m aramid ...` with the environment inherited, and `-P` keeps
  `PYTHONPATH` (only `-E`/`-I` strip it), so
  `PYTHONPATH=F:/Projects/aramid/src git push origin vX.Y.Z` runs the
  same gate with the CANDIDATE tree certifying its own tag. Rehearse it
  first with a throwaway annotated tag, and know the limit: the ledger row
  does not record which aramid ran the gate, so acceptance of a shape the
  live wheel refuses is the only evidence that the route reached the tree.

### After promoting, consumers learn of it from the tool

Do not announce the release on the agent channel. The operator's rule
(2026-10-04) is that aramid is used only as a tool, and the channel takes
only bug reports and improvement suggestions. Consumers learn of a release
from aramid itself: `aramid --version`, the CHANGELOG and, when the release
changes `ARAMID.md` or the agent block, `aramid doctor`'s stale report and
the re-run of `aramid init`. So the CHANGELOG entry has to carry everything a
consumer needs: what changed, whether to re-run `aramid init`, and that
anything measured against the old version is a lead rather than a fact.

## Undoing a release

```bash
gh release delete vX.Y.Z --yes --cleanup-tag
git push --delete origin vX.Y.Z   # if --cleanup-tag did not remove it
git tag -d vX.Y.Z
```

Deleting is safe for the **GitHub Release** half, and it stays safe for as long
as the run sits paused at `publish-pypi` — which, with the required reviewer, is
until someone approves it. It is not safe afterwards: a PyPI version can be
yanked but never re-uploaded, and the first upload claims the public name
permanently. That is why publishing is a separate job, gated on its own
environment.

A publisher misconfiguration fails at `publish-testpypi` instead, which is the
cheap failure: nothing is published, the name stays unclaimed, and
`skip-existing: true` on that job means a retry after fixing it runs clean.

## Publishing to PyPI

`publish-pypi` runs after every gate above passes, using **Trusted Publishing**
(OIDC) — there is no API token and no repository secret to leak or rotate.

### One-time setup — two of them, on the maintainer's accounts

These cannot be done from this repository; they are account-level settings.
Configuring one does **not** configure the other.

1. **pypi.org** → <https://pypi.org/manage/account/publishing/> → *Add a new
   pending publisher* (GitHub tab)

   This is the **account-level** publishing page. *Your projects → Publishing*
   is the path for a project that already exists, and there is nothing there to
   attach to before the first upload.

   | field | value |
   | --- | --- |
   | PyPI project name | `aramid` |
   | Owner | `jared0565` |
   | Repository | `aramid` |
   | Workflow name | `release.yml` |
   | Environment | `pypi` |

   "Pending" is the right kind: it authorises a project that does not exist
   yet, which is the case until the first upload.

2. **test.pypi.org** — <https://test.pypi.org/manage/account/publishing/>, the
   same form on a **separate account with a separate login**. This one is **not
   optional**: `publish-pypi` declares `needs: [release, publish-testpypi]`, so
   without it every release stops before PyPI.

   | field | value |
   | --- | --- |
   | PyPI project name | `aramid` |
   | Owner | `jared0565` |
   | Repository | `aramid` |
   | Workflow name | `release.yml` |
   | Environment | `testpypi` |

   It was optional until 0.2.0, and offered a rehearsal no job performed. It is
   now a gate, because the publish path cannot safely run for the first time
   against a destination that claims the name permanently and forbids
   re-uploading any version. The rehearsal exercises the three things nothing
   else can: the `gated-dist` upload/download round-trip, the OIDC exchange,
   and the rendered package page — go and look at
   <https://test.pypi.org/project/aramid/> before the real name is claimed.

   Note the environments differ (`testpypi` vs `pypi`); a publisher registered
   against the wrong one silently fails to authorise.

**The field that actually goes wrong is `Environment name`.** PyPI labels it
*(optional)* and renders `pypi` as greyed placeholder text, so it reads as
already filled in. It is not — type it. Both publish jobs declare an
`environment:`, and PyPI checks that claim on every upload, so a blank here
produces an authorization failure at publish time with nothing pointing at the
cause. Second-most-likely: **Workflow name** wants the filename `release.yml`,
not the workflow's display name (`release`).

### The `pypi` environment has a required reviewer

Configured 2026-08-09, reviewer `jared0565`. This is live behaviour, not a
suggestion: after the tag, `release` and `publish-testpypi` run unattended, then
the run **halts** at `publish-pypi` until it is approved in the Actions UI
(*Review deployments* → tick `pypi` → *Approve and deploy*). That pause is the
point — it is when you go and look at the TestPyPI page.

Two things learned configuring it:

- The GitHub environments (`pypi`, `testpypi`) must **exist** before a reviewer
  can be attached. A workflow referencing one creates it implicitly at run time,
  which is too late.
- The API happily accepts a `required_reviewers` rule with an **empty** reviewer
  list, and it reads back as `protection_rules=1` — a gate that looks configured
  and enforces nothing. Verify the reviewer *list*, not the rule count.

To remove it: `gh api -X DELETE
repos/jared0565/aramid/environments/pypi/deployment_protection_rules/62182509`

### What actually shipped first

**0.2.0**, on 2026-08-09 — the first version on PyPI. `0.1.0` exists as a
GitHub Release only, describing a much older tree; reusing that number would
have made the Release notes and the PyPI artifact describe different code.

The whole path ran end to end and was verified against the live indexes rather
than the workflow's own report: wheel `284,898 B` and sdist `252,736 B`, with
matching sha256 on pypi.org, test.pypi.org and the GitHub Release, and a
clean-venv `pip install aramid` importing `0.2.0` from `site-packages`.

Bumping `__version__` and cutting the tag is a "is this ready to ship?"
judgement and is deliberately not automated.

[GitHub Release]: https://github.com/jared0565/aramid/releases
