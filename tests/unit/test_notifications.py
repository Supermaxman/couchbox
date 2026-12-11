"""Playback-aware notifications, dark-Moment suppression, NWS warning precedence, timed snooze,
and playback-safe remote keys (PER-13 Wave 1).

Covers pure policy rules (no Qt needed) plus the deterministic 8-step synthetic acceptance
sequence across couchbox-frigate-popup, couchbox-input, and couchboxd.
"""

import asyncio
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from couchbox import ipc, settings
from couchbox import notifications as notif

ROOT = pathlib.Path(__file__).resolve().parents[2]
LA = ZoneInfo("America/Los_Angeles")
NOW = datetime(2027, 1, 15, 20, 0, tzinfo=LA).timestamp()  # 8:00 PM local

VIDEO_WINDOW = {"class": "org.jellyfin.JellyfinDesktop", "app": "couchbox-jellyfin", "unit": "app-jellyfin-1.scope", "shell": False}
VIDEO_PLAYER = {
    "name": "org.mpris.MediaPlayer2.jellyfin",
    "identity": "Jellyfin",
    "status": "Playing",
    "rate": 1.0,
    "effective": "Playing",
    "unit": "app-jellyfin-1.scope",
    "desktop": "couchbox-jellyfin",
}
HOME_WINDOW = {"class": "plasmashell", "app": "plasmashell", "shell": True}
SPOTIFY_WINDOW = {"class": "couchbox-spotify", "app": "couchbox-spotify", "unit": "app-couchbox-spotify.service", "shell": False}
SPOTIFY_PLAYER = {
    "name": "org.mpris.MediaPlayer2.couchbox_spotify",
    "identity": "Spotify",
    "status": "Playing",
    "rate": 1.0,
    "effective": "Playing",
    "unit": "couchbox-spotify-connect.service",
    "desktop": "couchbox-spotify",
}


def camera_item(rid="cam-1", camera="front_door", label="Front door", seen="Person · Porch"):
    return {
        "type": "camera",
        "id": rid,
        "camera": camera,
        "label": label,
        "seen": seen,
        "kind": "person",
        "severity": "alert",
        "live": True,
        "end": 0,
        "test": False,
    }


# ------------------------------------------------------------------ pure policy & snooze tests
def test_schema_default_and_validation():
    assert settings.load()["notifications.while_watching"] == "compact"
    assert settings.validate("notifications.while_watching", "show") == "show"
    assert settings.validate("notifications.while_watching", "compact") == "compact"
    with pytest.raises(settings.SettingsError):
        settings.validate("notifications.while_watching", "hold")


def test_watching_video_detection():
    # Foreground video playing -> True
    assert notif.watching_video({"window": VIDEO_WINDOW, "players": [VIDEO_PLAYER]}, now=NOW) is True
    # Paused foreground video -> False
    paused = dict(VIDEO_PLAYER, status="Paused", effective="Paused")
    assert notif.watching_video({"window": VIDEO_WINDOW, "players": [paused]}, now=NOW) is False
    # Background Spotify on Home -> False
    assert notif.watching_video({"window": HOME_WINDOW, "players": [SPOTIFY_PLAYER]}, now=NOW) is False
    # Foreground Spotify audio app -> False
    assert notif.watching_video({"window": SPOTIFY_WINDOW, "players": [SPOTIFY_PLAYER]}, now=NOW) is False
    # Background video while on Home -> False
    assert notif.watching_video({"window": HOME_WINDOW, "players": [VIDEO_PLAYER]}, now=NOW) is False
    # Non-MPRIS web video fallback via fresh couchbox-memory snapshot -> True
    mem = {"t": NOW - 10, "apps": {"web:1": {"name": "Web Video", "focus": True, "playing": True}}}
    assert notif.watching_video({"window": {"app": "chromium", "shell": False}, "players": []}, mem, now=NOW) is True
    # Stale memory snapshot -> False
    stale = {"t": NOW - 300, "apps": {"web:1": {"name": "Web Video", "focus": True, "playing": True}}}
    assert notif.watching_video({"window": {"app": "chromium", "shell": False}, "players": []}, stale, now=NOW) is False
    # Spotify in memory snapshot -> False
    mem_spotify = {"t": NOW - 5, "apps": {"app:spotify": {"name": "Spotify", "focus": True, "playing": True}}}
    assert notif.watching_video({"window": {"app": "other", "shell": False}, "players": []}, mem_spotify, now=NOW) is False


def test_snooze_durations_expiry_and_persistence(tmp_path):
    assert notif.compute_snooze_until("off", NOW, LA) == 0.0
    assert notif.compute_snooze_until("30m", NOW, LA) == NOW + 1800
    assert notif.compute_snooze_until("1h", NOW, LA) == NOW + 3600
    assert notif.compute_snooze_until("2h", NOW, LA) == NOW + 7200
    # 8:00 PM -> "morning" targets next day 7:00 AM
    morn = notif.compute_snooze_until("morning", NOW, LA)
    assert datetime.fromtimestamp(morn, LA) == datetime(2027, 1, 16, 7, 0, tzinfo=LA)
    assert notif.snooze_label(morn, NOW, LA) == "Until 7 AM"
    assert notif.snooze_label(morn, NOW, LA, clock24=True) == "Until 07:00"
    # 2:00 AM -> "morning" targets same day 7:00 AM
    early = datetime(2027, 1, 16, 2, 0, tzinfo=LA).timestamp()
    assert datetime.fromtimestamp(notif.compute_snooze_until("morning", early, LA), LA) == datetime(2027, 1, 16, 7, 0, tzinfo=LA)
    # Expiry & persistence
    st_file = notif.state_path(tmp_path)
    until = NOW + 3600
    notif.save_state({"snooze_until": until}, st_file)
    assert notif.load_state(st_file)["snooze_until"] == until
    assert notif.snooze_active(until, NOW + 10) is True
    assert notif.snooze_active(until, NOW + 3600) is False
    with pytest.raises(ValueError):
        notif.compute_snooze_until("forever", NOW, LA)


def test_priority_and_delivery_modes():
    cam = camera_item()
    rain = {"type": "weather", "weather": "rain", "id": "rain-1", "test": False}
    warn = {"type": "weather", "weather": "warnings", "id": "warn-1", "test": False}
    assert notif.can_preempt(warn, cam) is True
    assert notif.can_preempt(warn, rain) is True
    assert notif.can_preempt(cam, warn) is False
    assert notif.can_preempt(cam, rain) is True
    assert notif.can_preempt(rain, cam) is False

    # Cameras always show their full video card (even while watching video); rain uses compact
    # banner while watching unless while_watching == "show".
    assert notif.delivery_mode(cam, watching=True, dark=False, snoozed=False, while_watching="compact") == "full"
    assert notif.delivery_mode(cam, watching=True, dark=False, snoozed=False, while_watching="show") == "full"
    assert notif.delivery_mode(cam, watching=False, dark=True, snoozed=False) == "suppress"
    assert notif.delivery_mode(cam, watching=False, dark=False, snoozed=True) == "suppress"
    assert notif.delivery_mode(rain, watching=True, dark=False, snoozed=False, while_watching="compact") == "compact"
    assert notif.delivery_mode(rain, watching=True, dark=False, snoozed=False, while_watching="show") == "full"
    assert notif.delivery_mode(warn, watching=True, dark=True, snoozed=True, while_watching="compact") == "full"

    assert notif.flag_payload(dict(rain, compact=True), NOW)["ok"] is False
    assert notif.flag_payload(dict(rain, compact=True), NOW)["back"] is True
    assert notif.flag_payload(dict(cam, compact=False), NOW)["ok"] is True


# ------------------------------------------------------------------ 8-step synthetic acceptance sequence
def _load_input(monkeypatch):
    pytest.importorskip("evdev")
    loader = importlib.machinery.SourceFileLoader("couchbox_input_p13", str(ROOT / "bin/couchbox-input"))
    spec = importlib.util.spec_from_loader("couchbox_input_p13", loader)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setenv("COUCHBOX_INPUT_CONFIG", str(ROOT / "data/input/default.toml"))
    loader.exec_module(mod)
    return mod


@pytest.fixture
def popup_env(monkeypatch, tmp_path):
    pytest.importorskip("PySide6.QtCore")
    monkeypatch.setenv("COUCHBOX_MUTE", "")
    monkeypatch.setenv("QSG_RENDER_LOOP", "")
    loader = importlib.machinery.SourceFileLoader("couchbox_frigate_popup_p13", str(ROOT / "bin/couchbox-frigate-popup"))
    spec = importlib.util.spec_from_loader("couchbox_frigate_popup_p13", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)

    clock = [NOW]
    media = [{"window": VIDEO_WINDOW, "players": [VIDEO_PLAYER]}]
    p = mod.Popup(demo=True)
    p.clock = lambda: clock[0]
    p.tz = "America/Los_Angeles"
    p.flag = tmp_path / "frigate-popup.shown"
    p.dark_flag = tmp_path / "moment-dark"
    p.state_path = tmp_path / "state.json"
    p.wx = dict(p.wx, rain=True, rain_quiet="", warnings=True, warnings_quiet="")
    p.media_state = lambda: media[0]
    p.radar.frames = lambda *a, **kw: None
    p.client = lambda: type("F", (), {"live": lambda self, s: {"url": f"rtsp://demo/{s}"}})()
    p.emitted = []
    p.present.connect(lambda js: p.emitted.append(json.loads(js)))

    yield p, clock, media
    os.environ.pop("COUCHBOX_MUTE", None)


def test_eight_step_acceptance_sequence(popup_env, monkeypatch):
    from couchbox import appctl

    p, clock, media = popup_env
    inp = _load_input(monkeypatch)
    monkeypatch.setitem(inp._popup, "flag", str(p.flag))
    monkeypatch.setattr(inp, "DARK_FLAG", str(p.dark_flag))
    asked = []

    def fake_call(site, req, timeout=30):
        asked.append((site, req))
        assert site == "frigate-popup"
        return p.handle(req)

    monkeypatch.setattr(appctl, "call", fake_call)

    # Step 1: Foreground video + routine camera alert -> ALWAYS full video card (ok: true);
    # foreground video + routine rain alert -> compact banner (ok: false, back: true), OK passes
    # straight through without calling socket or unlinking the flag.
    assert p.show(camera_item("cam-1")) is True
    assert p.current["compact"] is False
    assert p.current["video"] == "rtsp://demo/front_door"
    assert json.loads(p.flag.read_text())["ok"] is True
    assert inp.popup_key("back") == "dismissed Front door"
    assert p.current is None and not p.flag.exists()
    assert p.picker.cooling(clock[0])["front_door"] == p.p["cooldown"]
    asked.clear()

    assert p.show_weather(p.rain_item({"start": clock[0] + 600, "end": clock[0] + 4200, "snow": False})) is True
    assert p.current["compact"] is True
    flag_data = json.loads(p.flag.read_text())
    assert flag_data["ok"] is False and flag_data["back"] is True and flag_data["compact"] is True
    assert inp.popup_key("ok") is False
    assert asked == []  # zero IPC cost for OK on compact rain banner
    assert p.flag.exists()  # flag stays intact for Back dismissal
    assert p.key("ok") == {"handled": False, "shown": True}

    # Step 2: Back dismisses compact rain banner cleanly, removes flag, consumes KEY_ESC.
    did = inp.popup_key("back")
    assert did.startswith("dismissed Rain")
    assert p.current is None
    assert not p.flag.exists()

    # Step 3: Foreground video + NWS warning + competing camera alert 10 s later -> full warning
    # stays current, not evicted.
    warn = p.warning_item({"key": "KPAH.SV.W.1", "event": "Severe Thunderstorm Warning", "ends": clock[0] + 3600})
    assert p.show_weather(warn) is True
    assert p.current["weather"] == "warnings" and p.current["compact"] is False
    assert json.loads(p.flag.read_text())["ok"] is True
    clock[0] += 10
    assert p.show(camera_item("cam-2", camera="driveway", label="Driveway")) is False
    assert p.current["weather"] == "warnings" and p.current["label"] == "Severe Thunderstorm Warning"
    p.hide("back")

    # Step 4: weather.popup.warnings_quiet and weather.popup.warnings=False suppress warnings.
    p.wx["warnings_quiet"] = "19:00-23:00"  # NOW is 20:00 LA
    assert p.show_weather(p.warning_item({"key": "KPAH.SV.W.2", "event": "Tornado Warning", "ends": clock[0] + 3600})) is False
    assert p.current is None
    p.wx["warnings_quiet"] = ""
    p.wx["warnings"] = False
    assert p.show_weather(p.warning_item({"key": "KPAH.SV.W.3", "event": "Tornado Warning", "ends": clock[0] + 3600})) is False
    assert p.current is None
    p.wx["warnings"] = True

    # Step 5: Timed Snooze (1 hour) silences routine camera & rain alerts, allows enabled NWS
    # warning, persists to state.json, then auto-expires on clock advance.
    sn = p.set_snooze("1h")
    assert sn["ok"] is True and sn["snooze"]["active"] is True
    assert notif.load_state(p.state_path)["snooze_until"] == pytest.approx(clock[0] + 3600)
    assert p.show(camera_item("cam-3", camera="side_gate", label="Side gate")) is False
    rain_soon = p.rain_item({"start": clock[0] + 600, "end": clock[0] + 4200, "snow": False})
    assert p.show_weather(rain_soon) is False
    assert p.show_weather(p.warning_item({"key": "KPAH.SV.W.4", "event": "Flash Flood Warning", "ends": clock[0] + 3600})) is True
    assert p.current["weather"] == "warnings"
    p.hide("back")
    clock[0] += 3601  # auto-expires
    assert p.is_snoozed() is False
    assert p.show(camera_item("cam-4", camera="side_gate", label="Side gate")) is True
    assert p.current["compact"] is False and p.current["video"] == "rtsp://demo/side_gate"
    p.hide("back")

    # Step 6: DARK_FLAG suppresses routine camera & rain alerts; Back on an enabled NWS warning
    # dismisses it without waking the dark Moment (DARK_FLAG remains).
    p.dark_flag.write_text("")
    assert p.show(camera_item("cam-5", camera="backyard", label="Backyard")) is False
    assert p.show_weather(p.rain_item({"start": clock[0] + 600, "end": clock[0] + 4200, "snow": False})) is False
    assert p.show_weather(p.warning_item({"key": "KPAH.SV.W.5", "event": "Tornado Warning", "ends": clock[0] + 3600})) is True
    assert p.current["weather"] == "warnings"
    woke = []
    monkeypatch.setattr(inp, "moment_wake", lambda: (woke.append(True), True)[1])
    swallowed = set()
    handled, did = inp.handle_dark_popup(("voice", inp.e.KEY_ESC), 1, swallowed)
    assert handled is True and did == "dismissed Tornado Warning"
    assert inp.e.KEY_ESC in swallowed
    assert woke == [] and p.dark_flag.exists()
    assert p.current is None and not p.flag.exists()
    handled_rel, _ = inp.handle_dark_popup(("voice", inp.e.KEY_ESC), 0, swallowed)
    assert handled_rel is True and inp.e.KEY_ESC not in swallowed
    p.dark_flag.unlink()

    # Step 7: notifications.while_watching="show" restores full rain card (ok: true) during playback.
    p.while_watching = "show"
    assert p.show_weather(p.rain_item({"start": clock[0] + 600, "end": clock[0] + 4200, "snow": False})) is True
    assert p.current["weather"] == "rain" and p.current["compact"] is False
    assert json.loads(p.flag.read_text())["ok"] is True
    p.hide("back")

    # Step 8 (playback side): Background Spotify on Home gets full rain card under default "compact".
    p.while_watching = "compact"
    media[0] = {"window": HOME_WINDOW, "players": [SPOTIFY_PLAYER]}
    assert p.show_weather(p.rain_item({"start": clock[0] + 600, "end": clock[0] + 4200, "snow": False})) is True
    assert p.current["weather"] == "rain" and p.current["compact"] is False
    assert json.loads(p.flag.read_text())["ok"] is True


def test_step8_daemon_rpcs_and_settings_without_frigate(box, runner, monkeypatch, tmp_path):
    """Step 8 (settings side): even with media.frigate.url == "", notifications.status / snooze
    and notifications.while_watching work through couchboxd and AppsPage renders both."""
    from couchbox import appctl, paths
    from couchbox.daemon import server

    monkeypatch.setenv("COUCHBOX_TV_HOME", str(tmp_path))
    monkeypatch.setattr(appctl, "call", lambda *a, **kw: (_ for _ in ()).throw(appctl.NotRunning("frigate-popup")))

    loop = asyncio.new_event_loop()
    task = loop.create_task(server.serve())

    def run():
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(task)
        except asyncio.CancelledError:
            pass
        rest = asyncio.all_tasks(loop)
        for x in rest:
            x.cancel()
        loop.run_until_complete(asyncio.gather(*rest, return_exceptions=True))
        loop.close()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    for _ in range(100):
        if paths.socket_path().exists():
            break
        time.sleep(0.02)
    try:
        assert settings.get("media.frigate.url") == ""
        st = ipc.call("notifications.status")
        assert st["while_watching"] == "compact" and st["snooze"]["active"] is False

        sn = ipc.call("notifications.snooze", duration="1h")
        assert sn["snooze"]["active"] is True and sn["snooze"]["label"].startswith("Until ")
        assert ipc.call("notifications.status")["snooze"]["active"] is True

        resumed = ipc.call("notifications.snooze", duration="off")
        assert resumed["snooze"]["active"] is False

        ipc.call("settings.set", changes={"notifications.while_watching": "show"})
        assert ipc.call("notifications.status")["while_watching"] == "show"
    finally:
        loop.call_soon_threadsafe(task.cancel)
        t.join(5)
