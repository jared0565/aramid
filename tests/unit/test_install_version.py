"""install: the installed version, read from the metadata directory beside the package."""
from pathlib import Path

import pytest

import aramid
from aramid import install


def fake(tmp_path, *versions_):
    pkg = tmp_path / "site" / "aramid"
    pkg.mkdir(parents=True)
    for v in versions_:
        d = tmp_path / "site" / f"aramid-{v}.dist-info"
        d.mkdir()
        (d / "METADATA").write_text(f"Metadata-Version: 2.1\nName: aramid\nVersion: {v}\n", encoding="utf-8")
    return pkg


def test_a_source_checkout_has_no_installed_version(tmp_path):
    pkg = fake(tmp_path)
    (tmp_path / "site" / "aramid.egg-info").mkdir()
    assert install.dist_info_dir(pkg) is None and install.installed_version(pkg) is None


def test_an_install_states_its_version(tmp_path):
    assert install.installed_version(fake(tmp_path, "0.21.9")) == "0.21.9"


def test_two_metadata_directories_are_not_an_answer(tmp_path):
    assert install.installed_version(fake(tmp_path, "0.21.9", "0.21.10")) is None


def test_the_version_is_read_from_disk_each_time(tmp_path):
    pkg = fake(tmp_path, "0.21.9")
    meta = tmp_path / "site" / "aramid-0.21.9.dist-info" / "METADATA"
    meta.write_text("Name: aramid\nVersion: 0.21.10\n", encoding="utf-8")
    assert install.installed_version(pkg) == "0.21.10"


@pytest.mark.parametrize("text", ["Name: aramid\n", "Version: 9.9.9\x1b[31m\n", "Version: 1.0\n", ""])
def test_a_version_line_that_is_not_plain_is_no_version(tmp_path, text):
    pkg = fake(tmp_path, "0.21.9")
    (tmp_path / "site" / "aramid-0.21.9.dist-info" / "METADATA").write_text(text, encoding="utf-8")
    assert install.installed_version(pkg) is None


def test_a_metadata_file_that_cannot_be_read_is_no_version(tmp_path):
    pkg = fake(tmp_path, "0.21.9")
    meta = tmp_path / "site" / "aramid-0.21.9.dist-info" / "METADATA"
    meta.unlink()
    meta.mkdir()
    assert install.installed_version(pkg) is None


def test_the_package_directory_is_where_this_aramid_was_imported_from():
    assert install.package_dir() == Path(aramid.__file__).resolve().parent


def test_a_version_line_after_the_headers_is_not_read(tmp_path):
    pkg = fake(tmp_path, "0.21.9")
    meta = tmp_path / "site" / "aramid-0.21.9.dist-info" / "METADATA"
    meta.write_text("Name: aramid\n\nVersion: 0.21.10\n", encoding="utf-8")
    assert install.installed_version(pkg) is None
