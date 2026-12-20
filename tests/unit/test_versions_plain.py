import pytest

from aramid import versions


@pytest.mark.parametrize("text, want", [("0.21.10", (0, 21, 10)), ("1.0.0", (1, 0, 0)), ("0.0.0", (0, 0, 0))])
def test_a_plain_version_parses(text, want):
    assert versions.parse(text) == want
    assert versions.fmt(want) == text


@pytest.mark.parametrize("text", [
    "0.21.10rc1", "1.0", "0.21.10.post1", " 0.21.10", "0.21.10\n", "0.21.010", "v0.21.10",
    "٠.٢١.١٠", "0.21.-1", "1234567.0.0", "", None, 3, b"0.21.10"])
def test_anything_else_is_not_a_version(text):
    assert versions.parse(text) is None
