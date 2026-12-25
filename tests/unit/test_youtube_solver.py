"""The YouTube app's challenge solver (ytjs) and yt-dlp's scripts, whose shape changed with EJS 0.9
(yt-dlp 2026.12.06): made-up scripts of each shape, on the box's real JavaScript runtimes. And
couchbox-yt-dlp, which keeps an installed release that works over a new one that doesn't, and
takes only releases that have been out for a day."""

import hashlib
import json
import os
import shutil
import subprocess
import time
import zipfile
from pathlib import Path

import pytest

from couchbox.services import ytjs, ytstream

ROOT = Path(__file__).resolve().parents[2]
RUNTIMES = {name: cfg["path"] for name, cfg in ytstream.js_runtimes().items() if name in ("quickjs", "node")}
needs_js = pytest.mark.skipif(not RUNTIMES, reason="no JavaScript runtime")

PARTS = "{meriyah: {parse: js => js.length}, astring: {generate: n => `_result.n = c => c + ${n}`}}"
SOLVE = "req => ({preprocessed_player: astring.generate(meriyah.parse(req.player))})"
REQUIRE = 'const meriyah = require("meriyah"), astring = require("astring");'
OLD = f"var lib = {PARTS};", f"var jsc = function(meriyah, astring) {{ return {SOLVE}; }}(meriyah, astring);"
NEW = OLD[0], f"var jsc = (() => {{ {REQUIRE} return {{default: {SOLVE}}}; }})();"
NESTED = f"var lib = {{lib: {PARTS}}};", NEW[1]
MISSING = NEW[0], NEW[1].replace('require("astring")', 'require("other")')
NOT_A_FUNCTION = NEW[0], "var jsc = {default: 1};"
HANGS = NEW[0], "for (;;) {}"


@pytest.fixture(autouse=True)
def fresh():
    ytjs.Node.recycle()
    yield
    ytjs.Node.recycle()
    ytjs.Node.sandbox = True


@pytest.mark.parametrize("runtime", RUNTIMES)
@pytest.mark.parametrize("scripts", [OLD, NEW, NESTED], ids=["ejs-0.8", "ejs-0.9", "ejs-0.9-nested"])
def test_a_challenge_is_solved_with_either_shape_of_scripts(scripts, runtime):
    def ask(**req):
        return ytjs.Node.ask(RUNTIMES[runtime], ytjs.server_script(*scripts), req)

    n = {"player_url": "p", "requests": [{"type": "n", "challenges": ["ab"]}]}
    assert ask(check=True)["ok"] is True
    assert ask(**n)["need_player"]
    first = ask(**n, player="12345")
    assert first["responses"] == [{"type": "result", "data": {"ab": "ab5"}}]
    ytjs.Node.recycle()
    assert ask(**n, prepared=first["prepared"])["responses"] == first["responses"]


@pytest.mark.parametrize("runtime", RUNTIMES)
def test_scripts_that_give_no_solver_are_noticed(runtime):
    def ask(scripts):
        return ytjs.Node.ask(RUNTIMES[runtime], ytjs.server_script(*scripts), {"check": True})

    with pytest.raises(ytjs.SolverError):
        ask(MISSING)
    assert ytjs.Node.proc is None  # (so the next question can't go to one that's stopping)
    assert ask(NOT_A_FUNCTION)["ok"] is False


@needs_js
def test_quickjs_keeps_its_sandbox_when_the_scripts_are_at_fault(tmp_path, monkeypatch, capfd):
    if "quickjs" not in RUNTIMES:
        pytest.skip("no QuickJS")
    bwrap = tmp_path / "bwrap"
    monkeypatch.setattr(ytjs, "BWRAP", str(bwrap))
    monkeypatch.setattr(ytjs, "sandboxed", lambda cmd: [str(bwrap), *cmd])

    def ask(scripts):
        return ytjs.Node.ask(RUNTIMES["quickjs"], ytjs.server_script(*scripts), {"check": True})

    bwrap.write_text('#!/bin/sh\nexec "$@"\n')
    bwrap.chmod(0o755)
    with pytest.raises(ytjs.SolverError):
        ask(MISSING)
    assert ytjs.Node.sandbox and "bubblewrap" not in capfd.readouterr().err
    assert ask(NEW)["ok"] and ytjs.Node.stats["sandboxed"]
    # one that can't run here is still done without, and said
    ytjs.Node.recycle()
    bwrap.write_text("#!/bin/sh\nexit 1\n")
    assert ask(NEW)["ok"] and not ytjs.Node.stats["sandboxed"]
    assert "wouldn't run in bubblewrap" in capfd.readouterr().err


class Updater:
    """couchbox-yt-dlp in a folder of its own, its downloads from a folder of made-up releases."""

    def __init__(self, tmp):
        self.dir, self.releases, bin_ = tmp / "yt-dlp", tmp / "releases", tmp / "bin"
        self.releases.mkdir()
        bin_.mkdir()
        self.env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}")
        script = (ROOT / "bin/couchbox-yt-dlp").read_text()
        for a, b in (
            ("DIR=/opt/couchbox/yt-dlp\n", f"DIR={self.dir}\n"),
            ('[ "$(id -u)" -eq 0 ] || exec sudo "$0" "$@"\n', ""),
            ("timeout -k 5 60", "timeout -k 1 5"),
        ):
            assert script.count(a) == 1
            script = script.replace(a, b)
        self.script = tmp / "couchbox-yt-dlp"
        self.script.write_text(script)
        for name, body in {
            # curl ... -o OUT URL: GitHub's list of releases, or a release's file
            "curl": f'for a; do case "$p" in -o) out=$a;; esac; p=$a; done\n'
            f'case "$p" in */releases) p=api/releases.json;; esac\n'
            f'cp "{self.releases}/$(basename "$(dirname "$p")")/$(basename "$p")" "$out"',
            # (the package installs couchbox where python3 -I finds it)
            "python3": f'shift; PYTHONPATH={ROOT / "src"} exec {shutil.which("python3")} "$@"',
        }.items():
            (bin_ / name).write_text(f"#!/bin/sh\n{body}\n")
            (bin_ / name).chmod(0o755)

        (self.releases / "api").mkdir()
        self.api = self.releases / "api/releases.json"
        self.listed = []

    def release(self, version, scripts=NEW, hours=48, replaced=None, prerelease=False):
        """One that came out that many hours ago, its files replaced since (replaced: hours ago)."""
        d = self.releases / version
        d.mkdir()
        with zipfile.ZipFile(d / "yt-dlp", "w") as z:
            z.writestr("yt_dlp/__init__.py", "from . import version")
            z.writestr("yt_dlp/version.py", f"__version__ = {version!r}")
            z.writestr("yt_dlp_ejs/__init__.py", "")
            z.writestr("yt_dlp_ejs/yt/__init__.py", "")
            z.writestr("yt_dlp_ejs/yt/solver/__init__.py", f"lib = lambda: {scripts[0]!r}\ncore = lambda: {scripts[1]!r}")
        sums = subprocess.run(["sha256sum", "yt-dlp"], cwd=d, capture_output=True, text=True, check=True).stdout
        (d / "SHA2-256SUMS").write_text(sums)

        def ago(h):
            return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - h * 3600))

        assets = [
            {"name": f.name, "updated_at": ago(replaced or hours), "digest": f"sha256:{hashlib.sha256(f.read_bytes()).hexdigest()}"}
            for f in sorted(d.iterdir())
        ]
        self.listed.insert(0, {"tag_name": version, "draft": False, "prerelease": prerelease, "published_at": ago(hours), "assets": assets})
        self.api.write_text(json.dumps(self.listed))

    def run(self, *args):
        r = subprocess.run(["sh", self.script, *args], env=self.env, capture_output=True, text=True, timeout=60)
        return r.returncode, (self.dir / "version").read_text().strip(), r.stderr


@pytest.fixture
def updater(tmp_path):
    return Updater(tmp_path)


@needs_js
def test_a_release_the_solver_starts_with_is_installed(updater):
    updater.release("2026.01.01", OLD)
    assert updater.run()[:2] == (0, "2026.01.01")
    updater.release("2026.02.01", NEW)
    assert updater.run()[:2] == (0, "2026.02.01")
    assert (updater.dir / "yt-dlp.previous").read_bytes() == (updater.releases / "2026.01.01/yt-dlp").read_bytes()
    assert not (updater.dir / "waiting").exists()


@needs_js
@pytest.mark.parametrize("scripts", [MISSING, NOT_A_FUNCTION, HANGS], ids=["missing-part", "not-a-function", "no-answer"])
def test_a_release_the_solver_cant_use_waits_for_a_week(updater, scripts):
    updater.release("2026.01.01", OLD)
    updater.run()
    updater.release("2026.02.01", scripts)
    code, have, err = updater.run()
    assert (code, have) == (1, "2026.01.01") and "can't use 2026.02.01 yet" in err and "keeping 2026.01.01" in err
    assert (updater.dir / "yt-dlp").read_bytes() == (updater.releases / "2026.01.01/yt-dlp").read_bytes()
    waiting = updater.dir / "waiting"
    os.utime(waiting, (time.time() - 5 * 86400,) * 2)
    assert updater.run()[:2] == (1, "2026.01.01")  # (the first refusal's date counts)
    os.utime(waiting, (time.time() - 8 * 86400,) * 2)
    code, have, err = updater.run()
    assert (code, have) == (0, "2026.02.01") and "after a week" in err and not waiting.exists()


@needs_js
def test_a_release_doesnt_wait_when_the_installed_one_is_no_better_or_its_asked_for(updater):
    updater.release("2026.01.01", MISSING)
    assert updater.run()[:2] == (0, "2026.01.01")  # nothing installed yet: guests can watch with it
    updater.release("2026.02.01", MISSING)
    assert updater.run()[:2] == (0, "2026.02.01")
    updater.release("2026.03.01", NEW)
    assert updater.run()[:2] == (0, "2026.03.01")
    assert updater.run("2026.02.01")[:2] == (0, "2026.02.01")


@needs_js
def test_the_newest_release_that_is_a_day_old_is_taken(updater):
    updater.release("2026.01.01", hours=900)
    updater.release("2026.02.01", hours=25)
    updater.release("2026.03.01", hours=23)
    updater.release("2026.03.02", hours=48, prerelease=True)
    assert updater.run()[:2] == (0, "2026.02.01")  # (a new box too)
    assert updater.run("2026.03.01")[:2] == (0, "2026.03.01")  # by name: right away
    assert updater.run() == (0, "2026.03.01", "")  # and it stays: never back to an older one


@needs_js
def test_a_release_whose_files_were_just_replaced_isnt_a_day_old(updater):
    updater.release("2026.01.01", hours=900)
    updater.release("2026.02.01", hours=90, replaced=3)
    assert updater.run()[:2] == (0, "2026.01.01")


@needs_js
def test_a_file_other_than_the_listed_one_isnt_installed(updater):
    updater.release("2026.01.01")
    updater.run()
    updater.release("2026.02.01")
    listed = updater.api.read_text()
    updater.release("2026.03.01")  # (swapped after the list was read: file and checksums agree, the list doesn't)
    updater.api.write_text(listed)
    for name in ("yt-dlp", "SHA2-256SUMS"):
        shutil.copy(updater.releases / "2026.03.01" / name, updater.releases / "2026.02.01" / name)
    code, have, err = updater.run()
    assert (code, have) == (1, "2026.01.01") and "doesn't match" in err


@needs_js
@pytest.mark.parametrize("answer", [None, '{"message": "API rate limit exceeded"}'], ids=["no-answer", "refused"])
def test_the_installed_release_stays_when_the_list_cant_be_read(updater, answer):
    updater.release("2026.01.01")
    updater.run()
    updater.release("2026.02.01")
    updater.api.unlink() if answer is None else updater.api.write_text(answer)
    code, have, err = updater.run()
    assert (code, have) == (1, "2026.01.01") and "keeping 2026.01.01" in err
