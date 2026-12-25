"""couchbox.flatpaks on real Flatpak repositories, made here: "Flathub" is a folder, its commits as old as each test says."""

import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP, RUN, EXT = "org.example.App", "org.example.Run", "org.example.Run.Codecs"

pytestmark = pytest.mark.skipif(not shutil.which("flatpak") or os.geteuid() != 0, reason="needs flatpak, as root")


class Box:
    """A box's Flatpak installation, and the Flathub it installs from."""

    def __init__(self, tmp):
        self.tmp, self.hub, self.n = tmp, tmp / "flathub", 0
        self.env = dict(os.environ, LC_ALL="C", PYTHONPATH=str(ROOT / "src"))
        for name in ("system", "user", "config", "run"):
            (tmp / name).mkdir()
            self.env[f"FLATPAK_{name.upper()}_DIR"] = str(tmp / name)

    def sh(self, *cmd):
        return subprocess.run(cmd, env=self.env, capture_output=True, text=True, check=True, timeout=60).stdout

    def publish(self, name, hours, runtime="1", subject="An update", broken=False):
        """A new version of name on Flathub, that many hours ago (broken: it can't be installed here). Its commit."""
        self.n += 1
        build, branch = self.tmp / f"build{self.n}", "stable" if name == APP else "1"
        for d in ("files", "usr", "export"):
            (build / d).mkdir(parents=True)
        for d in ("files", "usr"):
            (build / d / "n").write_text(str(self.n))
        arch = self.sh("flatpak", "--default-arch").strip()
        kind = "Application" if name == APP else "Runtime"
        meta = f"[{kind}]\nname={name}\nruntime={RUN}/{arch}/{runtime}\nsdk={RUN}/{arch}/{runtime}\n"
        if name == RUN:
            branch = runtime
            meta += f"\n[Extension {EXT}]\nversion=1\ndirectory=codecs\n"
        if broken:
            meta = meta.replace("\nsdk=", "\nrequired-flatpak=99.0\nsdk=", 1)
        (build / "metadata").write_text(meta)
        when = (datetime.now(UTC) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.sh(
            *("flatpak", "build-export", "--disable-sandbox", f"--timestamp={when}", f"--subject={subject}"),
            *([] if name == APP else ["--runtime"]),
            *(self.hub, build, branch),
        )
        self.sh("flatpak", "remote-add", "--system", "--if-not-exists", "--no-gpg-verify", "flathub", self.hub)
        ref = f"{'app' if name == APP else 'runtime'}/{name}/{arch}/{branch}"
        return self.sh("flatpak", "remote-info", "--system", "--show-commit", "flathub", ref).strip()

    def run(self, *apps):
        r = subprocess.run([sys.executable, "-m", "couchbox.flatpaks", *apps], env=self.env, capture_output=True, text=True, timeout=60)
        # (after an install flatpak refreshes the desktop's menus in a sandbox, which a container has none of)
        return r.returncode, "\n".join(line for line in r.stderr.splitlines() if not line.startswith("bwrap: "))

    def has(self):
        """What's installed: {name/branch: commit}."""
        out = self.sh("flatpak", "list", "--system", "--all", "--columns=application,branch,active")
        return {f"{a}/{b}": c for a, b, c in (line.split("\t") for line in out.splitlines())}


@pytest.fixture
def tv(tmp_path):
    """A box with the app, its runtime and the runtime's codecs, each out for weeks."""
    box = Box(tmp_path)
    box.first = {
        f"{RUN}/1": box.publish(RUN, 900)[:12],
        f"{EXT}/1": box.publish(EXT, 900)[:12],
        f"{APP}/stable": box.publish(APP, 900)[:12],
    }
    assert box.run(APP) == (0, "")
    assert box.has() == box.first
    return box


def test_the_newest_that_has_been_out_for_a_day_is_taken(tv):
    app = tv.publish(APP, 30)
    run = tv.publish(RUN, 25)
    tv.publish(APP, 2)
    tv.publish(RUN, 23)
    tv.publish(EXT, 1)  # (nothing between: stays)
    assert tv.run() == (0, "")
    assert tv.has() == {**tv.first, f"{APP}/stable": app[:12], f"{RUN}/1": run[:12]}


def test_an_installed_version_newer_than_that_stays(tv):
    tv.publish(APP, 30)
    new = tv.publish(APP, 2)
    tv.sh("flatpak", "update", "--system", "--noninteractive", "-y", APP)
    assert tv.has()[f"{APP}/stable"] == new[:12]
    assert tv.run() == (0, "")
    assert tv.has()[f"{APP}/stable"] == new[:12]


def test_everything_stays_when_flathub_cant_be_reached(tv):
    tv.publish(APP, 30)
    tv.hub.rename(tv.tmp / "gone")
    code, err = tv.run()
    assert code == 1 and "stays as it is" in err
    assert tv.has() == tv.first


def test_an_app_no_longer_on_flathub_doesnt_hold_up_the_others(tv):
    run = tv.publish(RUN, 30)
    app = f"refs/heads/app/{APP}/{tv.sh('flatpak', '--default-arch').strip()}/stable"
    (tv.hub / app).unlink()
    tv.sh("flatpak", "build-update-repo", tv.hub)
    code, err = tv.run()
    assert code == 0 and f"{APP}" in err and "stays as it is" in err
    assert tv.has() == {**tv.first, f"{RUN}/1": run[:12]}


def test_a_made_up_date_in_a_commits_subject_isnt_believed(tv):
    fake = "Fixes\n          Date: 2020-01-01 00:00:00 +0000\n\n        Commit: " + "0" * 64
    tv.publish(APP, 2, subject=fake)
    assert tv.run() == (0, "")
    assert tv.has() == tv.first


def test_a_version_on_a_new_runtime_brings_it_at_a_day_old_too(tv):
    run = tv.publish(RUN, 30, runtime="2")
    tv.publish(RUN, 2, runtime="2")
    app = tv.publish(APP, 26, runtime="2")
    assert tv.run() == (0, "")
    assert tv.has() == {**tv.first, f"{APP}/stable": app[:12], f"{RUN}/2": run[:12]}


def test_a_new_runtime_that_is_all_under_a_day_old_waits(tv):
    tv.publish(RUN, 2, runtime="2")
    tv.publish(APP, 26, runtime="2")
    code, err = tv.run()
    assert code == 1 and f"{RUN}/" in err and "no version has been out for 24 hours" in err
    assert tv.has() == tv.first


def test_a_new_box_gets_day_old_versions_and_what_it_has_stays(tmp_path):
    box = Box(tmp_path)
    run, ext, app = box.publish(RUN, 40), box.publish(EXT, 40), box.publish(APP, 40)
    for name in (RUN, EXT, APP):
        box.publish(name, 3)
    assert box.run(APP) == (0, "")
    assert box.has() == {f"{RUN}/1": run[:12], f"{EXT}/1": ext[:12], f"{APP}/stable": app[:12]}
    # another app's install leaves the runtime they share alone
    box.sh("flatpak", "uninstall", "--system", "--noninteractive", "-y", APP)
    box.publish(RUN, 28)
    assert box.run(APP) == (0, "")
    assert box.has() == {f"{RUN}/1": run[:12], f"{EXT}/1": ext[:12], f"{APP}/stable": app[:12]}


def test_a_failed_update_leaves_nothing_under_a_day_old(tv):
    run = tv.publish(RUN, 30, runtime="2")
    tv.publish(RUN, 2, runtime="2")
    app = tv.publish(APP, 26, runtime="2")
    tv.publish(EXT, 26, broken=True)
    code, err = tv.run()
    assert code == 1 and EXT in err
    assert tv.has() == {**tv.first, f"{APP}/stable": app[:12], f"{RUN}/2": run[:12]}


def test_a_new_box_with_an_extension_that_fails_still_gets_day_old_versions(tmp_path):
    box = Box(tmp_path)
    run, app = box.publish(RUN, 40), box.publish(APP, 40)
    box.publish(EXT, 40, broken=True)
    box.publish(APP, 2)
    code, err = box.run(APP)
    assert code == 1 and EXT in err
    assert box.has() == {f"{RUN}/1": run[:12], f"{APP}/stable": app[:12]}
