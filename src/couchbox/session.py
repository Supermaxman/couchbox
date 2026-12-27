"""The TV session, seen from root services: its user, D-Bus, and what's playing (MPRIS)."""

import os
import pwd
import re
import subprocess
import time

from couchbox import mediakeys, paths

TV_USER = "tv"
LAST_KEY = "last-key"  # /run/couchbox/last-key: touched by couchbox-input on every press


def tv_env() -> tuple[pwd.struct_passwd, dict[str, str]]:
    pw = pwd.getpwnam(TV_USER)
    run = f"/run/user/{pw.pw_uid}"
    env = {
        "HOME": pw.pw_dir,
        "XDG_RUNTIME_DIR": run,
        "DBUS_SESSION_BUS_ADDRESS": f"unix:path={run}/bus",
        "WAYLAND_DISPLAY": "wayland-0",
        "USER": pw.pw_name,
    }
    return pw, env


def _gdbus(*args: str, timeout: int = 2) -> subprocess.CompletedProcess:
    pw, env = tv_env()
    cmd = ["gdbus", "call", "--session", "--timeout", str(timeout), *args]
    if os.geteuid() == 0:
        cmd = ["runuser", "-u", pw.pw_name, "--", "env", f"DBUS_SESSION_BUS_ADDRESS={env['DBUS_SESSION_BUS_ADDRESS']}", *cmd]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 3)


def players() -> list[str]:
    try:
        r = _gdbus("--dest", "org.freedesktop.DBus", "--object-path", "/org/freedesktop/DBus", "--method", "org.freedesktop.DBus.ListNames")
    except (KeyError, OSError, subprocess.TimeoutExpired):
        return []
    return [n for n in re.findall(r"'(org\.mpris\.MediaPlayer2\.[^']+)'", r.stdout) if "kdeconnect" not in n.lower()]


def _player_property(name: str, prop: str) -> str:
    """One property of an MPRIS player as gdbus prints it ("(<'Playing'>,)"); "" when it doesn't answer."""
    try:
        r = _gdbus(
            "--dest",
            name,
            "--object-path",
            "/org/mpris/MediaPlayer2",
            "--method",
            "org.freedesktop.DBus.Properties.Get",
            "org.mpris.MediaPlayer2.Player",
            prop,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout


def playback_status(name: str) -> str:
    m = re.search(r"'(Playing|Paused|Stopped)'", _player_property(name, "PlaybackStatus"))
    if not m or m.group(1) != "Playing":
        return m.group(1) if m else ""
    # YouTube's TV page keeps saying "Playing" after its video is paused, with a rate of 0
    rate = re.search(r"<(?:\w+ )?(-?[\d.]+)", _player_property(name, "Rate"))
    return mediakeys.effective({"status": "Playing", "rate": float(rate.group(1)) if rate else 1.0})[0]


def set_paused(name: str, paused: bool) -> str:
    """Set one active MPRIS player's state and return the state it actually reports."""
    wanted = "Paused" if paused else "Playing"
    status = playback_status(name)
    if status not in ("Playing", "Paused") or status == wanted:
        return status

    method = "Pause" if paused else "Play"
    try:
        _gdbus("--dest", name, "--object-path", "/org/mpris/MediaPlayer2", "--method", f"org.mpris.MediaPlayer2.Player.{method}")
    except (OSError, subprocess.TimeoutExpired):
        # A lost reply doesn't tell us whether the command was applied.
        pass
    # Qt applies the command asynchronously. Read back from this same player without resending.
    deadline = time.monotonic() + 1
    while True:
        status = playback_status(name)
        if status in (wanted, "Stopped", "") or time.monotonic() >= deadline:
            return status
        time.sleep(0.05)


def anything_playing() -> bool:
    if any(playback_status(p) == "Playing" for p in players()):
        return True
    # apps without MPRIS (web pages): couchbox-memory's last look
    try:
        import json

        st = json.loads((paths.run() / "memory/state.json").read_text())
        if time.time() - st.get("t", 0) < 120 and any(a.get("playing") for a in st.get("apps", {}).values()):
            return True
    except (OSError, ValueError):
        pass
    return False


def pause_all(but: str = "") -> list[str]:
    """Pause every player on the TV (but the one named: "couchbox_yt")."""
    paused = []
    for name in players():
        if but and name == f"org.mpris.MediaPlayer2.{but}":
            continue
        try:
            r = _gdbus("--dest", name, "--object-path", "/org/mpris/MediaPlayer2", "--method", "org.mpris.MediaPlayer2.Player.Pause")
        except (OSError, subprocess.TimeoutExpired):  # (one that hangs: the others still pause)
            continue
        if r.returncode == 0:
            paused.append(name.split(".", 3)[-1])
    return paused


def seconds_since_input() -> float:
    try:
        return time.time() - (paths.run() / LAST_KEY).stat().st_mtime
    except OSError:
        try:
            with open("/proc/uptime") as f:
                return float(f.read().split()[0])
        except OSError:
            return 1e9
