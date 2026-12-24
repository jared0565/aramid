import subprocess
import sys
from pathlib import Path

import aramid
from aramid import install


def test_on_linux_and_macos_the_lock_is_the_directory_that_holds_the_package(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "_WIN", False)
    assert install.lock_target(tmp_path / "site" / "aramid") == tmp_path / "site"


def test_on_windows_it_is_a_file_in_that_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "_WIN", True)
    assert install.lock_target(tmp_path / "site" / "aramid") == tmp_path / "site" / "aramid.install.lock"


def test_it_does_not_depend_on_the_metadata_directory(tmp_path):
    (tmp_path / "site" / "aramid").mkdir(parents=True)
    before = install.lock_target(tmp_path / "site" / "aramid")
    (tmp_path / "site" / "aramid-0.21.9.dist-info").mkdir()
    assert install.lock_target(tmp_path / "site" / "aramid") == before


def test_two_installs_have_two_locks(tmp_path):
    assert install.lock_target(tmp_path / "a" / "aramid") != install.lock_target(tmp_path / "b" / "aramid")


def test_with_no_argument_it_is_this_aramid():
    assert install.lock_target() == install.lock_target(install.package_dir())


def test_the_scratch_install_is_what_a_child_imports(scratch_install, tmp_path):
    out = subprocess.run([sys.executable, "-P", "-c",
                          "import aramid, aramid.install as i; print(aramid.__file__); print(i.lock_target());"
                          " print(i.installed_version())"],
                         env=scratch_install.env, cwd=tmp_path, capture_output=True, text=True, check=True,
                         timeout=120).stdout.splitlines()
    assert Path(out[0]).parent == scratch_install.site / "aramid"
    assert Path(out[1]) == scratch_install.target
    assert out[2] == aramid.__version__


def test_the_scratch_install_can_change_and_lose_its_metadata(scratch_install):
    scratch_install.set_version("9.9.9")
    assert install.installed_version(scratch_install.site / "aramid") == "9.9.9"
    scratch_install.hide_metadata()
    assert install.installed_version(scratch_install.site / "aramid") is None
