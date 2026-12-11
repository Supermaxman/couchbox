"""Notification status and timed snooze RPCs for Settings and the TV apps.

Talks to the running couchbox-frigate-popup service over appctl when available, and falls back
to the shared cache state file (~/.cache/couchbox-popup/state.json) when the service isn't up
(e.g. demo mode or before the TV session starts).
"""

from __future__ import annotations

import time
from typing import Any

from couchbox import appctl, frigate_popup, notifications, settings

from . import events
from .api import UserError, method


def _clock_tz() -> tuple[str | None, bool]:
    s = settings.load()
    d = settings.derived(s)
    return s.get("time.timezone") or None, bool(d.get("clock24"))


@method("notifications.status", write=False)
def notifications_status() -> dict[str, Any]:
    """Live pop-up snooze state and while-watching preference."""
    s = settings.load()
    tz, clock24 = _clock_tz()
    try:
        st = appctl.call(frigate_popup.SITE, {"op": "status"}, timeout=5)
        snooze = st.get("snooze") if isinstance(st, dict) else None
        if isinstance(snooze, dict):
            return {
                "running": True,
                "snooze": snooze,
                "while_watching": s[notifications.WHILE_WATCHING_KEY],
            }
    except (appctl.NotRunning, OSError, RuntimeError, ValueError):
        pass
    until = float(notifications.load_state().get("snooze_until") or 0.0)
    return {
        "running": False,
        "snooze": notifications.snooze_info(until, time.time(), tz, clock24),
        "while_watching": s[notifications.WHILE_WATCHING_KEY],
    }


@method("notifications.snooze")
def notifications_snooze(duration: str = "off") -> dict[str, Any]:
    """Pause routine camera and rain pop-ups for a timed duration ("off", "30m", "1h", "2h",
    "morning", or minutes). Official weather warnings still break through."""
    tz, clock24 = _clock_tz()
    try:
        until = notifications.compute_snooze_until(duration, time.time(), tz)
    except ValueError as err:
        raise UserError(str(err)) from None

    snooze: dict[str, Any] | None = None
    running = False
    try:
        r = appctl.call(frigate_popup.SITE, {"op": "snooze", "duration": str(duration)}, timeout=5)
        if isinstance(r, dict) and r.get("error"):
            raise UserError(r["error"])
        if isinstance(r, dict) and isinstance(r.get("snooze"), dict):
            snooze = r["snooze"]
            running = True
    except appctl.NotRunning:
        pass
    except (OSError, RuntimeError, ValueError) as err:
        raise UserError(str(err)) from None

    if snooze is None:
        st = notifications.load_state()
        if until > 0:
            st["snooze_until"] = until
        else:
            st.pop("snooze_until", None)
        notifications.save_state(st)
        snooze = notifications.snooze_info(until, time.time(), tz, clock24)

    res = {"running": running, "snooze": snooze, "while_watching": settings.get(notifications.WHILE_WATCHING_KEY)}
    events.publish("notifications.changed", res)
    return res
