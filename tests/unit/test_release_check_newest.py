import pytest

from aramid import release_check

A, B, N = "a" * 64, "b" * 64, "9" * 64
GH = release_check.GITHUB_URL
Verdict = release_check.Verdict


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


PYPI = {"releases": {
    "0.21.9": [wheel("0.21.9", N)],
    "0.21.10": [wheel("0.21.10", A)],
    "0.21.11": [wheel("0.21.11", B, yanked=True)],
    "0.22.0rc1": [wheel("0.22.0rc1", B)],
    "0.23.0": [{"filename": "aramid-0.23.0.tar.gz", "packagetype": "sdist",
                "yanked": False, "digests": {"sha256": B}}],
}}


def test_candidates_are_plain_unyanked_wheels_highest_first():
    assert release_check.candidates(PYPI) == [((0, 21, 10), A), ((0, 21, 9), N)]


@pytest.mark.parametrize("pypi", ["<html>", None, {"releases": "x"}, {"releases": {"0.21.10": "x"}},
                                  {"releases": {"0.21.10": [wheel("0.21.10", "A" * 64)]}},
                                  {"releases": {"0.21.10": [wheel("0.21.10", "a" * 63)]}}])
def test_an_answer_of_the_wrong_shape_has_no_candidates(pypi):
    assert release_check.candidates(pypi) == []


def test_the_newest_is_the_highest_release_both_origins_agree_on():
    seen = []
    table = {release_check.PYPI_URL: (200, PYPI), GH.format(version="0.21.10"): gh("0.21.10", A),
             GH.format(version="0.21.9"): gh("0.21.9", N)}
    assert release_check.newest_verified(fetcher(table, seen)) == Verdict((0, 21, 10), None)
    assert GH.format(version="0.21.9") not in seen          # it stops at the first one verified


def test_a_release_on_pypi_alone_is_passed_over_and_hides_nothing():
    pypi = {"releases": {"99.0.0": [wheel("99.0.0", B)], "0.21.10": [wheel("0.21.10", A)]}}
    table = {release_check.PYPI_URL: (200, pypi), GH.format(version="99.0.0"): (404, None),
             GH.format(version="0.21.10"): gh("0.21.10", A)}
    assert release_check.newest_verified(fetcher(table)) == Verdict((0, 21, 10), None)


def test_a_github_release_without_that_wheel_or_its_digest_is_passed_over():
    table = {release_check.PYPI_URL: (200, PYPI),
             GH.format(version="0.21.10"): (200, {"assets": [{"name": "aramid-0.21.10.tar.gz", "digest": f"sha256:{A}"}]}),
             GH.format(version="0.21.9"): gh("0.21.9", N)}
    assert release_check.newest_verified(fetcher(table)) == Verdict((0, 21, 9), None)


def test_a_digest_that_differs_is_passed_over_and_reported():
    table = {release_check.PYPI_URL: (200, PYPI), GH.format(version="0.21.10"): gh("0.21.10", B),
             GH.format(version="0.21.9"): gh("0.21.9", N)}
    assert release_check.newest_verified(fetcher(table)) == Verdict((0, 21, 9), "digest-mismatch")


def test_when_every_digest_differs_nothing_is_offered_and_the_mismatch_is_reported():
    """The one tamper signal: PyPI and the GitHub release disagree on the
    wheel's digest for every release asked about. Reported as "no GitHub
    release yet", a swapped wheel would read as a release still on its way."""
    table = {release_check.PYPI_URL: (200, PYPI), GH.format(version="0.21.10"): gh("0.21.10", B),
             GH.format(version="0.21.9"): gh("0.21.9", B)}
    assert release_check.newest_verified(fetcher(table)) == Verdict(None, "digest-mismatch")


@pytest.mark.parametrize("pypi_answer, reason", [
    ((0, None), "pypi-unreadable"), ((500, None), "pypi-unreadable"), ((200, "<html>"), "pypi-unreadable"),
    ((301, None), "pypi-unreadable"), ((200, {"releases": {}}), "pypi-shape"), ((200, {"info": {}}), "pypi-shape")])
def test_pypi_unread_or_empty_is_a_failed_check_not_an_all_clear(pypi_answer, reason):
    with pytest.raises(release_check.CheckFailed) as caught:
        release_check.newest_verified(fetcher({release_check.PYPI_URL: pypi_answer}))
    assert caught.value.reason == reason


@pytest.mark.parametrize("answer", [(0, None), (403, None), (500, None), (200, "<html>"), (200, None)])
def test_github_unread_is_a_failed_check_not_a_no(answer):
    table = {release_check.PYPI_URL: (200, PYPI), GH.format(version="0.21.10"): answer}
    with pytest.raises(release_check.CheckFailed) as caught:
        release_check.newest_verified(fetcher(table))
    assert caught.value.reason == "github-unreadable"


def test_only_the_five_highest_are_asked_about_and_it_says_none_was_verified():
    pypi = {"releases": {f"1.0.{n}": [wheel(f"1.0.{n}", A)] for n in range(7)}}
    table = {release_check.PYPI_URL: (200, pypi),
             **{GH.format(version=f"1.0.{n}"): (404, None) for n in range(7)}}
    seen = []
    assert release_check.newest_verified(fetcher(table, seen)) == Verdict(None, "none-verified")
    assert [u for u in seen if "api.github.com" in u] == [GH.format(version=f"1.0.{n}") for n in (6, 5, 4, 3, 2)]


@pytest.mark.parametrize("release", [
    None, "<html>", {}, {"assets": "x"}, {"assets": ["x"]},
    {"assets": [{"name": "aramid-1.0.0-py3-none-any.whl"}]},
    {"assets": [{"name": "aramid-1.0.0-py3-none-any.whl", "digest": f"md5:{A}"}]},
    {"assets": [{"name": "aramid-1.0.0-py3-none-any.whl", "digest": f"sha256:{'A' * 64}"}]},
    {"assets": [{"name": "aramid-1.0.1-py3-none-any.whl", "digest": f"sha256:{A}"}]}])
def test_github_gives_no_digest_for_anything_but_a_well_formed_one_on_that_wheel(release):
    assert release_check.github_sha256(release, (1, 0, 0)) is None


def test_github_gives_the_digest_of_the_named_wheel():
    release = {"assets": [{"name": "aramid-1.0.0.tar.gz", "digest": f"sha256:{B}"},
                          {"name": "aramid-1.0.0-py3-none-any.whl", "digest": f"sha256:{A}"}]}
    assert release_check.github_sha256(release, (1, 0, 0)) == A
