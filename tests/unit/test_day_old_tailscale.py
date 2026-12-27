"""New images and installs take the newest Tailscale that has been out for 24 hours: the lines of
image/build-image.sh and installer/install.sh that pick and install it, with fake apt and curl."""

import os
import re
import subprocess
import time
from email.utils import formatdate
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
SCRIPTS = {"image": ROOT / "image/build-image.sh", "installer": ROOT / "installer/install.sh"}
FAKES = {
    # as apt prints them: newest first, and a version of the same name from somewhere else
    "apt-cache": """echo " tailscale | 9.9.9 | http://archive.example/ubuntu stonking/universe arm64 Packages"
for v in $VERSIONS; do echo " tailscale | $v | https://pkgs.tailscale.com/stable/ubuntu stonking/main arm64 Packages"; done""",
    "apt-get": """case "$*" in
*--print-uris*) v=${!#}; v=${v#*=}; echo "'https://pkgs.tailscale.com/stable/ubuntu/pool/tailscale_${v}_arm64.deb' tailscale_${v}_arm64.deb 1 SHA256:0" ;;
*) echo "$*" >> "$T/installed" ;;
esac""",
    "curl": """v=${!#}; v=${v##*tailscale_}; v=${v%_arm64.deb}
[ -e "$T/$v" ] || exit 22
printf 'HTTP/2 200 \\r\\n'
[ ! -s "$T/$v" ] || printf 'Last-Modified: %s\\r\\n' "$(cat "$T/$v")"
printf 'server: x\\r\\n\\r\\n'""",
    "dpkg-query": '[ -n "$HAVE" ] && echo "$HAVE"',
}


def function(name):
    return re.search(r"^day_old_tailscale\(\) \{\n.*?^\}\n", SCRIPTS[name].read_text(), re.S | re.M).group()


def install_lines(name):
    """From picking the version to the apt-get that installs it."""
    start, end = {"image": ("ts=$(", "in_root sh -c 'apt-get install"), "installer": ("ts=()", "apt-get -o")}[name]
    return re.search(rf"^{re.escape(start)}.*?^{re.escape(end)}[^\n]*\n", SCRIPTS[name].read_text(), re.S | re.M).group()


@pytest.fixture(params=SCRIPTS)
def run(request, tmp_path):
    for name, body in FAKES.items():
        (tmp_path / name).write_text(f"#!/bin/bash\n{body}\n")
        (tmp_path / name).chmod(0o755)

    def go(hours, have=""):
        """hours: version -> hours since its package came out, or None for no date. Newest first."""
        for v, h in hours.items():
            (tmp_path / v).write_text("" if h is None else formatdate(time.time() - h * 3600, usegmt=True))
        script = (
            'set -euo pipefail\nW=/w\nin_root() { "$@"; }\ndie() { echo "$*" >&2; exit 1; }\n'
            + function(request.param)
            + install_lines(request.param)
        )
        env = dict(os.environ, PATH=f"{tmp_path}:{os.environ['PATH']}", T=str(tmp_path), VERSIONS=" ".join(hours), HAVE=have)
        r = subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, timeout=30)
        log = tmp_path / "installed"
        return r, re.findall(r"tailscale\S*", log.read_text()) if log.exists() else None

    go.script = request.param
    return go


def test_the_newest_day_old_version(run):
    r, installed = run({"1.106.6": 23.9, "1.106.5": 24.1, "1.104.7": 900})
    assert r.returncode == 0, r.stderr
    assert installed == ["tailscale=1.106.5"]


def test_the_newest_when_it_is_old_enough(run):
    assert run({"1.106.6": 300, "1.106.5": 400})[1] == ["tailscale=1.106.6"]


@pytest.mark.parametrize(
    ("hours", "why"),
    [
        ({"1.106.6": 1, "1.106.5": 2}, "No Tailscale version is known to have been out for 24 hours"),
        ({}, "No Tailscale version is known to have been out for 24 hours"),
        ({"1.106.6": None, "1.106.5": 400}, "gives no date for 1.106.6"),
    ],
)
def test_nothing_is_installed_without_one(run, hours, why):
    r, installed = run(hours)
    assert r.returncode != 0 and installed is None
    assert why in r.stderr


def test_an_installed_tailscale_stays(run):
    if run.script == "image":
        pytest.skip("a new image has none")
    r, installed = run({"1.106.6": 300}, have="installed")
    assert r.returncode == 0 and installed == []


def test_a_removed_tailscale_counts_as_none(run):
    assert run({"1.106.6": 300}, have="config-files")[1] == ["tailscale=1.106.6"]


def test_both_scripts_pick_alike():
    assert function("image") == function("installer")
