#!/usr/bin/env python3
"""Write release.json for a directory of release assets (then sign it: ssh-keygen -Y sign).

Renames non-GitHub-safe asset filenames in place (e.g. `~` -> `.` on Debian
packages such as OpenSSH rebuilds or beta debs) before hashing so the signed
manifest, SHA256SUMS, attestations and uploaded GitHub Release URLs match
verbatim without altering internal .deb metadata.

  ci/make-release.py VERSION DIR [--notes FILE] [--min-from VERSION]
"""

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

_UNSAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DOTS_RE = re.compile(r"\.{2,}")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9_-](?:[A-Za-z0-9._-]*[A-Za-z0-9_-])?$")


def _is_reserved(name: str) -> bool:
    return name.startswith("release.json") or name == "SHA256SUMS"


def is_github_safe(name: str) -> bool:
    return bool(_SAFE_NAME_RE.fullmatch(name)) and ".." not in name


def github_safe_name(name: str) -> str:
    """Normalize an asset filename the way GitHub Releases does on upload."""
    safe = _DOTS_RE.sub(".", _UNSAFE_RE.sub(".", name)).strip(".")
    if not is_github_safe(safe):
        raise ValueError(f"cannot normalize asset filename: {name!r}")
    return safe


def normalize_assets(d: Path) -> list[tuple[str, str]]:
    """Rename non-GitHub-safe asset files in place, refusing collisions."""
    files = [f for f in sorted(d.iterdir()) if f.is_file() and not _is_reserved(f.name)]
    seen: dict[str, str] = {}
    renames: list[tuple[Path, Path]] = []
    for f in files:
        safe = github_safe_name(f.name)
        if _is_reserved(safe):
            raise ValueError(f"asset {f.name!r} normalizes to reserved name {safe!r}")
        if safe in seen:
            raise ValueError(f"assets {seen[safe]!r} and {f.name!r} both normalize to {safe!r}")
        seen[safe] = f.name
        if safe != f.name:
            target = d / safe
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError(f"cannot rename {f.name!r} to existing non-file {safe!r}")
            renames.append((f, target))
    for src, dst in renames:
        src.rename(dst)
    return [(src.name, dst.name) for src, dst in renames]


def make_release(version: str, directory: Path, *, notes: str = "", min_from: str = "", base: str = "26.10", commit: str = "") -> dict:
    v = version.lstrip("v")
    d = Path(directory)
    for old, new in normalize_assets(d):
        print(f"renamed {old} -> {new}")
    assets = {}
    for f in sorted(d.iterdir()):
        if f.is_file() and not _is_reserved(f.name):
            if not is_github_safe(f.name):
                raise ValueError(f"asset filename is not GitHub-safe: {f.name!r}")
            h = hashlib.sha256()
            with open(f, "rb") as fh:
                for b in iter(lambda: fh.read(1 << 20), b""):
                    h.update(b)
            assets[f.name] = {"sha256": h.hexdigest(), "size": f.stat().st_size}
    if not commit:
        commit = os.environ.get("GITHUB_SHA") or subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    m = {
        "schema": 1,
        "version": v,
        "channel": "beta" if "-" in v else "stable",
        "commit": commit,
        "date": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "base": {"os": "ubuntu", "version": base},
        "min_from": min_from or None,
        "assets": assets,
        "notes_md": Path(notes).read_text() if notes and Path(notes).exists() else "",
        "restart": ["services", "session"],
        "reboot": False,
        "next_key": None,
    }
    (d / "release.json").write_text(json.dumps(m, indent=2) + "\n")
    (d / "SHA256SUMS").write_text("".join(f"{x['sha256']}  {n}\n" for n, x in assets.items()))
    print(f"release.json: {v}, {len(assets)} assets")
    return m


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("version")
    p.add_argument("dir")
    p.add_argument("--notes", default="")
    p.add_argument("--min-from", default="")
    p.add_argument("--base", default="26.10")
    a = p.parse_args()
    make_release(a.version, Path(a.dir), notes=a.notes, min_from=a.min_from, base=a.base)


if __name__ == "__main__":
    main()
