import functools
import hashlib
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from couchbox import updater

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "ci/make-release.py"


def _load():
    loader = importlib.machinery.SourceFileLoader("make_release", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


mr = _load()


def _build_deb(tmp_path: Path, pkg: str, version: str, arch: str, out: Path) -> Path:
    tree = tmp_path / f"build-{pkg}"
    debian = tree / "DEBIAN"
    debian.mkdir(parents=True)
    (debian / "control").write_text(
        f"Package: {pkg}\nVersion: {version}\nArchitecture: {arch}\nMaintainer: Couchbox <couchbox@localhost>\nDescription: test package\n"
    )
    subprocess.run(["dpkg-deb", "--build", "--root-owner-group", str(tree), str(out)], check=True, capture_output=True)
    return out


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("openssh-client_10.6p2-1ubuntu1~couchbox1_arm64.deb", "openssh-client_10.6p2-1ubuntu1.couchbox1_arm64.deb"),
        ("openssh-common_10.6p2-1ubuntu1~couchbox1_arm64.deb", "openssh-common_10.6p2-1ubuntu1.couchbox1_arm64.deb"),
        ("openssh-server_10.6p2-1ubuntu1~couchbox1_arm64.deb", "openssh-server_10.6p2-1ubuntu1.couchbox1_arm64.deb"),
        ("openssh-sftp-server_10.6p2-1ubuntu1~couchbox1_arm64.deb", "openssh-sftp-server_10.6p2-1ubuntu1.couchbox1_arm64.deb"),
        ("couchbox_0.36.0~beta.1_arm64.deb", "couchbox_0.36.0.beta.1_arm64.deb"),
        ("openssh-client_10.6p2-1ubuntu1+deb13u1~couchbox1_arm64.deb", "openssh-client_10.6p2-1ubuntu1.deb13u1.couchbox1_arm64.deb"),
        ("pkg_1.0+~2_arm64.deb", "pkg_1.0.2_arm64.deb"),
        ("pkg_1.0.~2_arm64.deb", "pkg_1.0.2_arm64.deb"),
        (".hidden.deb", "hidden.deb"),
        ("trailing.", "trailing"),
        ("couchbox_0.35.2_arm64.deb", "couchbox_0.35.2_arm64.deb"),
        ("couchbox-media_0.31.1_arm64.deb", "couchbox-media_0.31.1_arm64.deb"),
        ("couchbox-0.35.2-rpi5.img.xz", "couchbox-0.35.2-rpi5.img.xz"),
        ("couchbox-0.35.2-rpi5.img.xz.sha256", "couchbox-0.35.2-rpi5.img.xz.sha256"),
        ("install.sh", "install.sh"),
        ("convert-mtv.sh", "convert-mtv.sh"),
        ("rpi-imager.json", "rpi-imager.json"),
    ],
)
def test_github_safe_name_normalizes_debian_and_unsafe_chars(raw, expected):
    safe = mr.github_safe_name(raw)
    assert safe == expected
    assert mr.is_github_safe(safe)
    assert mr.github_safe_name(safe) == safe


@pytest.mark.parametrize("bad", ["", ".", "...", "~~~", "+~+"])
def test_github_safe_name_rejects_empty_results(bad):
    with pytest.raises(ValueError, match="cannot normalize"):
        mr.github_safe_name(bad)


def test_make_release_normalizes_filenames_and_preserves_deb_version(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    raw_client = dist / "openssh-client_10.6p2-1ubuntu1~couchbox1_arm64.deb"
    if shutil.which("dpkg-deb"):
        _build_deb(tmp_path, "openssh-client", "1:10.6p2-1ubuntu1~couchbox1", "arm64", raw_client)
    else:
        raw_client.write_bytes(b"client deb")
    orig_bytes = raw_client.read_bytes()
    orig_sha = hashlib.sha256(orig_bytes).hexdigest()

    for pkg in ("openssh-common", "openssh-server", "openssh-sftp-server"):
        (dist / f"{pkg}_10.6p2-1ubuntu1~couchbox1_arm64.deb").write_bytes(f"deb-{pkg}".encode())
    (dist / "couchbox_0.35.2_arm64.deb").write_bytes(b"couchbox deb")
    (dist / "install.sh").write_bytes(b"#!/bin/bash\n")

    env = {**os.environ, "GITHUB_SHA": "deadbeef" * 5}
    r = subprocess.run([sys.executable, str(SCRIPT), "v0.35.2", str(dist)], env=env, capture_output=True, text=True, check=True)
    assert "openssh-client_10.6p2-1ubuntu1~couchbox1_arm64.deb -> openssh-client_10.6p2-1ubuntu1.couchbox1_arm64.deb" in r.stdout

    safe_client = dist / "openssh-client_10.6p2-1ubuntu1.couchbox1_arm64.deb"
    assert not raw_client.exists()
    assert safe_client.exists()
    assert safe_client.read_bytes() == orig_bytes

    if shutil.which("dpkg-deb"):
        meta = subprocess.run(
            ["dpkg-deb", "-W", "--showformat=${Package} ${Version} ${Architecture}", str(safe_client)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        assert meta == "openssh-client 1:10.6p2-1ubuntu1~couchbox1 arm64"

    manifest = json.loads((dist / "release.json").read_text())
    expected_names = sorted(
        [
            "couchbox_0.35.2_arm64.deb",
            "install.sh",
            "openssh-client_10.6p2-1ubuntu1.couchbox1_arm64.deb",
            "openssh-common_10.6p2-1ubuntu1.couchbox1_arm64.deb",
            "openssh-server_10.6p2-1ubuntu1.couchbox1_arm64.deb",
            "openssh-sftp-server_10.6p2-1ubuntu1.couchbox1_arm64.deb",
        ]
    )
    disk_assets = sorted(f.name for f in dist.iterdir() if f.is_file() and f.name not in {"release.json", "SHA256SUMS"})
    assert list(manifest["assets"]) == expected_names
    assert disk_assets == expected_names
    assert all(mr.is_github_safe(name) for name in manifest["assets"])
    assert manifest["assets"][safe_client.name] == {"sha256": orig_sha, "size": len(orig_bytes)}

    sums = (dist / "SHA256SUMS").read_text().splitlines()
    assert sums == [f"{manifest['assets'][n]['sha256']}  {n}" for n in expected_names]
    if shutil.which("sha256sum"):
        subprocess.run(["sha256sum", "-c", "--quiet", "SHA256SUMS"], cwd=dist, check=True)

    # Re-running against an already-normalized directory is a clean no-op for filenames.
    r2 = subprocess.run([sys.executable, str(SCRIPT), "v0.35.2", str(dist)], env=env, capture_output=True, text=True, check=True)
    assert "renamed " not in r2.stdout


@pytest.mark.parametrize(
    "first,second",
    [
        ("openssh-client_10.6p2-1ubuntu1~couchbox1_arm64.deb", "openssh-client_10.6p2-1ubuntu1.couchbox1_arm64.deb"),
        ("pkg_1.0+1_arm64.deb", "pkg_1.0.1_arm64.deb"),
        ("pkg_1.0+1_arm64.deb", "pkg_1.0~1_arm64.deb"),
    ],
)
def test_normalize_assets_refuses_collisions_without_clobbering(tmp_path, first, second):
    (tmp_path / first).write_bytes(b"first")
    (tmp_path / second).write_bytes(b"second")
    with pytest.raises(ValueError, match="both normalize to"):
        mr.normalize_assets(tmp_path)
    assert (tmp_path / first).read_bytes() == b"first"
    assert (tmp_path / second).read_bytes() == b"second"


@pytest.mark.parametrize("name", ["release~json", ".release.json.sig", ".SHA256SUMS"])
def test_normalize_assets_refuses_reserved_targets(tmp_path, name):
    (tmp_path / name).write_bytes(b"x")
    with pytest.raises(ValueError, match="reserved name"):
        mr.normalize_assets(tmp_path)
    assert (tmp_path / name).exists()


def test_updater_downloads_normalized_openssh_assets(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in (
        "couchbox_0.35.2_arm64.deb",
        "openssh-client_10.6p2-1ubuntu1~couchbox1_arm64.deb",
        "openssh-common_10.6p2-1ubuntu1~couchbox1_arm64.deb",
        "openssh-server_10.6p2-1ubuntu1~couchbox1_arm64.deb",
        "openssh-sftp-server_10.6p2-1ubuntu1~couchbox1_arm64.deb",
    ):
        (dist / name).write_bytes(f"payload:{name}".encode())

    manifest = mr.make_release("v0.35.2", dist, commit="deadbeef" * 5)

    root = tmp_path / "root"
    info = root / "var/lib/dpkg/info"
    info.mkdir(parents=True)
    (info / "openssh-server.list").touch()
    monkeypatch.setattr(updater.paths, "root", lambda: root)
    monkeypatch.setattr(updater.paths, "state", lambda: tmp_path / "state")

    wanted = updater.wanted_assets(manifest)
    assert wanted == [
        "couchbox_0.35.2_arm64.deb",
        "openssh-client_10.6p2-1ubuntu1.couchbox1_arm64.deb",
        "openssh-common_10.6p2-1ubuntu1.couchbox1_arm64.deb",
        "openssh-server_10.6p2-1ubuntu1.couchbox1_arm64.deb",
    ]

    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(dist))
    handler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        manifest["_url"] = f"http://127.0.0.1:{srv.server_port}"
        out = updater.download(manifest)
    finally:
        srv.shutdown()

    for name in wanted:
        assert (out / name).exists()
        assert updater.sha256(out / name) == manifest["assets"][name]["sha256"]
