"""Notification interruption rules and timed snooze state.

Decides whether an incoming camera or weather pop-up shows in full, shows as a compact
playback-safe banner, or is suppressed (dark Moment or active snooze); enforces emergency
weather warning precedence over routine alerts; and stores runtime snooze state with
automatic expiry. No Qt and no network here, so couchbox-frigate-popup, couchbox-input,
couchboxd, and unit tests can all import it cleanly.
"""

from __future__ import annotations

import json
import os
import pwd
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from couchbox import mediakeys

DARK_FLAG = Path("/run/couchbox/voice/moment-dark")
MEMORY_STATE = Path("/run/couchbox/memory/state.json")
MEMORY_FRESH = 120  # seconds a couchbox-memory snapshot counts as current
COMPACT_SECONDS = 15  # compact banners during playback stay brief

TIER_RAIN = 1
TIER_CAMERA = 2
TIER_WARNING = 3

WHILE_WATCHING_KEY = "notifications.while_watching"
AUDIO_ONLY_APPS = frozenset({"couchbox-spotify"})
AUDIO_ONLY_PLAYERS = frozenset({"org.mpris.MediaPlayer2.couchbox_spotify"})

SNOOZE_PRESETS = {
    "off": 0,
    "30m": 30 * 60,
    "1h": 60 * 60,
    "2h": 2 * 60 * 60,
}


# ------------------------------------------------------------------ state file (timed snooze)
def _tv_home() -> Path:
    env = os.environ.get("COUCHBOX_TV_HOME")
    if env:
        return Path(env)
    if os.geteuid() == 0:
        try:
            return Path(pwd.getpwnam("tv").pw_dir)
        except KeyError:
            pass
    return Path.home()


def state_path(home: Path | None = None) -> Path:
    """Runtime cache file holding timed snooze state (~/.cache/couchbox-popup/state.json)."""
    return (home or _tv_home()) / ".cache/couchbox-popup/state.json"


def load_state(path: Path | None = None) -> dict[str, Any]:
    p = path or state_path()
    try:
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict[str, Any], path: Path | None = None) -> None:
    p = path or state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f)
            f.write("\n")
        os.chmod(tmp, 0o644)
        if os.geteuid() == 0 and not os.environ.get("COUCHBOX_TV_HOME"):
            try:
                pw = pwd.getpwnam("tv")
                os.chown(p.parent, pw.pw_uid, pw.pw_gid)
                os.chown(tmp, pw.pw_uid, pw.pw_gid)
            except (KeyError, OSError):
                pass
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def _tzinfo(tz: str | ZoneInfo | None) -> ZoneInfo | None:
    if isinstance(tz, ZoneInfo):
        return tz
    if isinstance(tz, str) and tz:
        try:
            return ZoneInfo(tz)
        except (ValueError, KeyError):
            return None
    return None


def compute_snooze_until(duration: str | int | float, now: float | None = None, tz: str | ZoneInfo | None = None) -> float:
    """Turn a snooze duration ("off", "30m", "1h", "2h", "morning", or minutes) into a unix
    timestamp (0.0 for off). Raises ValueError on an unrecognised value."""
    now = time.time() if now is None else float(now)
    if isinstance(duration, int | float) and not isinstance(duration, bool):
        mins = float(duration)
        if mins <= 0:
            return 0.0
        if mins > 24 * 60:
            raise ValueError("Snooze can't be longer than 24 hours.")
        return now + mins * 60
    raw = str(duration or "off").strip().lower()
    if raw in ("", "off", "0", "none", "resume"):
        return 0.0
    if raw in SNOOZE_PRESETS:
        return now + SNOOZE_PRESETS[raw]
    if raw in ("morning", "7am", "until-7am", "until_7am"):
        z = _tzinfo(tz)
        dt = datetime.fromtimestamp(now, z) if z else datetime.fromtimestamp(now)
        target = dt.replace(hour=7, minute=0, second=0, microsecond=0)
        if target <= dt:
            target += timedelta(days=1)
        return target.timestamp()
    if raw.endswith("m") and raw[:-1].isdigit():
        return compute_snooze_until(int(raw[:-1]), now, tz)
    if raw.endswith("h") and raw[:-1].isdigit():
        return compute_snooze_until(int(raw[:-1]) * 60, now, tz)
    if raw.isdigit():
        return compute_snooze_until(int(raw), now, tz)
    raise ValueError(f"Unknown snooze duration: {duration!r}")


def snooze_active(until: float | None, now: float | None = None) -> bool:
    now = time.time() if now is None else float(now)
    return bool(until and float(until) > now)


def snooze_label(until: float | None, now: float | None = None, tz: str | ZoneInfo | None = None, clock24: bool = False) -> str:
    """Human-readable end time while snoozed: "Until 9:30 PM", "Until 7:00 AM", or ""."""
    now = time.time() if now is None else float(now)
    if not snooze_active(until, now):
        return ""
    z = _tzinfo(tz)
    end = datetime.fromtimestamp(float(until), z) if z else datetime.fromtimestamp(float(until))
    cur = datetime.fromtimestamp(now, z) if z else datetime.fromtimestamp(now)
    if clock24:
        t = end.strftime("%H:%M")
    else:
        t = end.strftime("%I:%M %p").lstrip("0")
        if end.minute == 0:
            t = end.strftime("%I %p").lstrip("0")
    if end.date() == cur.date() or (end - cur).total_seconds() < 24 * 3600:
        return f"Until {t}"
    return f"Until {end.strftime('%a')} {t}"


def snooze_info(until: float | None, now: float | None = None, tz: str | ZoneInfo | None = None, clock24: bool = False) -> dict[str, Any]:
    now = time.time() if now is None else float(now)
    active = snooze_active(until, now)
    end = float(until) if active else 0.0
    return {
        "active": active,
        "until": round(end, 1) if active else 0.0,
        "remaining": max(0, round(end - now)) if active else 0,
        "label": snooze_label(end, now, tz, clock24) if active else "",
    }


# ------------------------------------------------------------------ playback and dark Moment
def is_dark(flag: Path | str | None = None) -> bool:
    """Whether a dark Moment currently has the screen blacked out."""
    return os.path.exists(flag or DARK_FLAG)


def read_memory_state(path: Path | str | None = None) -> dict[str, Any] | None:
    """Read couchbox-memory's latest snapshot (fallback for non-MPRIS web video)."""
    try:
        data = json.loads(Path(path or MEMORY_STATE).read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _is_audio_only(player: dict[str, Any], window: dict[str, Any]) -> bool:
    desk = (player.get("desktop") or "").lower().removesuffix(".desktop")
    win_app = (window.get("app") or window.get("class") or "").lower().removesuffix(".desktop")
    return desk in AUDIO_ONLY_APPS or (player.get("name") or "") in AUDIO_ONLY_PLAYERS or win_app in AUDIO_ONLY_APPS


def watching_video(
    media_state: dict[str, Any] | None,
    memory_state: dict[str, Any] | None = None,
    now: float | None = None,
) -> bool:
    """True when a foreground video app is actively playing.

    Excludes the Home screen (shell) and audio-only Spotify (whether in the background or in
    front), and falls back to couchbox-memory's snapshot for non-MPRIS web video.
    """
    window = (media_state or {}).get("window") or {}
    if window.get("shell"):
        return False
    win_app = (window.get("app") or window.get("class") or "").lower().removesuffix(".desktop")
    if win_app in AUDIO_ONLY_APPS:
        return False

    for p in (media_state or {}).get("players") or []:
        eff = p.get("effective") or mediakeys.effective(p)[0]
        if eff != "Playing":
            continue
        if _is_audio_only(p, window):
            continue
        if mediakeys.belongs(p, window):
            return True

    if isinstance(memory_state, dict):
        now = time.time() if now is None else float(now)
        if now - float(memory_state.get("t") or 0) < MEMORY_FRESH:
            for app in (memory_state.get("apps") or {}).values():
                if not isinstance(app, dict):
                    continue
                if str(app.get("name") or "").lower() == "spotify":
                    continue
                if app.get("focus") and app.get("playing"):
                    return True
    return False


# ------------------------------------------------------------------ priority & delivery policy
def tier_of(item: dict[str, Any] | None) -> int:
    if not item:
        return 0
    if item.get("type") == "weather" and item.get("weather") == "warnings":
        return TIER_WARNING
    if item.get("type") == "camera":
        return TIER_CAMERA
    return TIER_RAIN


def is_emergency(item: dict[str, Any] | None) -> bool:
    return tier_of(item) == TIER_WARNING


def can_preempt(incoming: dict[str, Any], current: dict[str, Any] | None) -> bool:
    """Whether `incoming` may take the corner from `current`.

    Official NWS weather warnings outrank routine cameras and rain and are never evicted by
    them; cameras still outrank rain; a manual test pop-up always shows immediately.
    """
    if not current:
        return True
    if incoming.get("test"):
        return True
    return tier_of(incoming) >= tier_of(current)


def delivery_mode(
    item: dict[str, Any],
    *,
    watching: bool,
    dark: bool,
    snoozed: bool,
    while_watching: str = "compact",
) -> str:
    """How `item` should be presented: "full", "compact", or "suppress".

    Camera pop-ups always show their live picture/video (unless suppressed by a dark Moment or
    active snooze). Official weather warnings always show in full. During foreground video
    playback, rain pop-ups show as a compact banner when while_watching is "compact".
    """
    is_rain = item.get("type") == "weather" and item.get("weather") == "rain"
    if item.get("test"):
        return "compact" if (is_rain and item.get("compact")) else "full"
    if is_emergency(item):
        return "full"
    if dark or snoozed:
        return "suppress"
    if watching and while_watching == "compact" and is_rain:
        return "compact"
    return "full"


def flag_payload(item: dict[str, Any], now: float | None = None) -> dict[str, Any]:
    """Metadata written to frigate-popup.shown so couchbox-input knows which keys are active."""
    compact = bool(item.get("compact"))
    return {
        "id": item["id"],
        "type": item["type"],
        "camera": item.get("camera", ""),
        "compact": compact,
        "ok": not compact,
        "back": True,
        "t": time.time() if now is None else float(now),
    }
