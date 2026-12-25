"""The TV apps from Flathub (Flatpak) and their runtimes, each version once it has been out for a day.

  python3 -m couchbox.flatpaks           update what's installed (couchbox-flatpak-update.service, weekly)
  python3 -m couchbox.flatpaks ID...     install these apps (couchbox-apps)

A bad version is usually noticed and pulled within hours. So each ref goes to its newest commit that is at
least 24 hours old, and never to an older one than is installed; what can't be read stays as it is.
libflatpak rather than `flatpak update`: one transaction takes a commit for every ref, so nothing is
updated past its own, and still adds the runtimes and extensions the new versions need. Those can only be
added at their newest: one that is under a day old goes back to its older commit right after.
"""

import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta

WAIT = timedelta(hours=24)


def flatpak(*args: str) -> str:
    env = {**os.environ, "LC_ALL": "C"}
    r = subprocess.run(["flatpak", args[0], "--system", *args[1:]], env=env, capture_output=True, text=True)
    if r.returncode:
        raise LookupError(r.stderr.strip() or f"flatpak {args[0]} failed")
    return r.stdout


def date(info: str) -> datetime:
    """The commit's date in what flatpak prints. The last one: above it is the commit's subject, which can
    hold any text its publisher likes, a made-up date too."""
    return datetime.strptime(re.findall(r"^ *Date: (.+)$", info, re.M)[-1], "%Y-%m-%d %H:%M:%S %z")


def day_old(remote: str, ref: str) -> tuple[str, datetime]:
    """ref's newest commit that has been out for a day, and its date."""
    commit = flatpak("remote-info", "--show-commit", remote, ref).strip()
    while re.fullmatch("[0-9a-f]{64}", commit):
        when = date(flatpak("remote-info", f"--commit={commit}", remote, ref))
        if when <= datetime.now(UTC) - WAIT:
            return commit, when
        commit = flatpak("remote-info", "--show-parent", f"--commit={commit}", remote, ref).strip()
    raise LookupError("no version has been out for 24 hours")


def transact(inst, pins: dict[str, str], apps: list[str]) -> tuple[bool, dict[str, str]]:
    """Every installed ref to its commit in pins, and apps installed. Whether all of it worked, and the refs
    this set out to add, each with the commit it belongs at."""
    from gi.repository import Flatpak, GLib

    added: dict[str, str] = {}
    errors: list[str] = []

    def ready(t) -> bool:
        for op in t.get_operations():
            ref = op.get_ref()
            try:
                if ref not in pins:
                    added[ref] = day_old(op.get_remote(), ref)[0]
                elif op.get_commit() != pins[ref]:
                    raise LookupError(f"it would go to {op.get_commit()}")
            except LookupError as e:
                errors.append(f"{ref}: {e}")
        return not errors

    def failed(_t, op, error, _details) -> bool:
        print(f"{op.get_ref()}: {error.message}", file=sys.stderr)
        errors.append(error.message)
        return True  # the others go on

    t = Flatpak.Transaction.new_for_installation(inst, None)
    t.connect("ready", ready)
    t.connect("operation-error", failed)
    t.connect("new-operation", lambda _t, op, _p: print(op.get_operation_type().value_nick, op.get_ref(), op.get_commit(), flush=True))
    try:
        for ref, commit in pins.items():
            t.add_update(ref, None, commit)
        for app in apps:
            t.add_install("flathub", f"app/{app}/{Flatpak.get_default_arch()}/stable", None)
        t.run(None)
    except GLib.Error as e:
        print(f"couchbox: the TV apps' update stopped: {'; '.join(errors) or e.message}", file=sys.stderr)
        return False, added
    return not errors, added


def main(apps: list[str]) -> int:
    import gi

    gi.require_version("Flatpak", "1.0")
    from gi.repository import Flatpak

    inst = Flatpak.Installation.new_system(None)

    def installed() -> dict:
        inst.drop_caches(None)
        return {r.format_ref(): r for r in inst.list_installed_refs(None)}

    pins = {ref: r.get_commit() for ref, r in installed().items()}
    if not apps:
        unread = 0
        for ref, r in installed().items():
            try:
                commit, when = day_old(r.get_origin(), ref)
                if when > date(flatpak("info", ref)):
                    pins[ref] = commit
            except LookupError as e:
                unread += 1
                print(f"{ref} stays as it is: {e}", file=sys.stderr)
        if unread and unread == len(pins):
            return 1
    ok, added = transact(inst, pins, apps)
    # What it added goes to its day-old commit, also when something else failed. That one can need a
    # runtime of its own, so again until nothing is new.
    while new := {ref: commit for ref, commit in added.items() if ref not in pins and ref in installed()}:
        pins |= new
        went, added = transact(inst, pins, [])
        ok = ok and went
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
