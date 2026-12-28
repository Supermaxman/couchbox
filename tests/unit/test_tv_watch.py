"""couchbox-tv watch: the TV being switched off pauses what's playing, and nothing else does. A
stand-in cec-ctl prints what the real one's --monitor printed for a Samsung TV and for the
kernel's test TV (vivid)."""

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from couchbox import session, settings
from couchbox.daemon import apply

REPO = Path(__file__).resolve().parents[2]

CEC_CTL = """#!/bin/bash
echo "cec-ctl $*" >> "$T/calls"
case "$*" in
  *--monitor*) cat "$T/monitor-$(basename "$2")"; [ -e "$T/gone" ] || sleep 30 ;;
esac
"""
PAUSE_ALL = """#!/bin/bash
echo pause-all >> "$T/calls"
cat > /dev/null   # what a careless helper would eat of the listener's lines
echo "paused: MPRIS couchbox_yt; 0 page media element(s)"
"""

START = "\nInitial Event: State Change: PA: 3.0.0.0, LA mask: 0x0010\n"
TV_OFF = "Received from TV to all (0 to 15): STANDBY (0x36)\n"
TV_OFF_TO_US = "Received from TV to Playback Device 1 (0 to 4): STANDBY (0x36)\n"
BOX_TURNS_TV_OFF = "Transmitted by Playback Device 1 to TV (4 to 0): STANDBY (0x36)\n"
NOT_TAKEN = "\tTx, Not Acknowledged (4), Max Retries\n"
TV_STAYS_ON = {
    "volume": "Transmitted by Playback Device 1 to TV (4 to 0): USER_CONTROL_PRESSED (0x44):\n\tui-cmd: volume-up (0x41)\n"
    "Received from TV to Playback Device 1 (0 to 4): REPORT_AUDIO_STATUS (0x7a):\n\taud-mute-status: off (0x00)\n\taud-vol-status: 51 (0x33)\n"
    "Transmitted by Playback Device 1 to TV (4 to 0): USER_CONTROL_RELEASED (0x45)\n",
    "another input": "Received from TV to all (0 to 15): ROUTING_CHANGE (0x80):\n\torig-phys-addr: 1.0.0.0\n\tnew-phys-addr: 2.0.0.0\n"
    "Received from TV to all (0 to 15): SET_STREAM_PATH (0x86):\n\tphys-addr: 2.0.0.0\n",
    "asking its power state": "Transmitted by Playback Device 1 to TV (4 to 0): GIVE_DEVICE_POWER_STATUS (0x8f)\n"
    "Received from TV to Playback Device 1 (0 to 4): REPORT_POWER_STATUS (0x90):\n\tpwr-state: on (0x00)\n",
    "a soundbar going to sleep": "Received from Audio System to all (5 to 15): STANDBY (0x36)\n",
    "a standby for the soundbar": "Transmitted by Playback Device 1 to Audio System (4 to 5): STANDBY (0x36)\n" + NOT_TAKEN,
    "a standby the TV didn't take": BOX_TURNS_TV_OFF + NOT_TAKEN,
    "a standby the TV refused": BOX_TURNS_TV_OFF + "Received from TV to Playback Device 1 (0 to 4): FEATURE_ABORT (0x00):\n"
    "\tabort-msg: 54 (0x36, STANDBY)\n\treason: incorrect-mode (0x01)\n",
    "refusing a standby": "Transmitted by Playback Device 1 to TV (4 to 0): FEATURE_ABORT (0x00):\n\tabort-msg: 54 (0x36, STANDBY)\n"
    "\treason: unrecognized-op (0x00)\n",
}


def watch(tmp: Path, *monitors: str, env_file: str = "", gone=False, until="switched off", wait=10.0):
    """Runs `couchbox-tv watch` with one stand-in CEC port per monitor text, until it printed
    `until` for each switch-off (or ended); (its lines, the commands it ran, its exit code)."""
    bin_ = tmp / "bin"
    bin_.mkdir()
    ports = []
    for i, text in enumerate(monitors):
        (tmp / f"cec{i}").touch()
        ports.append(str(tmp / f"cec{i}"))
        (tmp / f"monitor-cec{i}").write_text(START + text)
    (tmp / "couchbox.env").write_text(env_file or "COUCHBOX_TV_CEC_DEVICE=auto\nCOUCHBOX_CEC_NAME=box\n")
    script = (REPO / "bin/couchbox-tv").read_text().replace("/etc/couchbox/couchbox.env", str(tmp / "couchbox.env"))
    script = script.replace("/dev/cec", str(tmp / "cec"))
    for name, body in (("couchbox-tv", script), ("couchbox-pause-all", PAUSE_ALL), ("cec-ctl", CEC_CTL)):
        (bin_ / name).write_text(body)
        (bin_ / name).chmod(0o755)
    if gone:
        (tmp / "gone").touch()
    calls, out = tmp / "calls", tmp / "out"
    calls.touch()
    env = {**os.environ, "T": str(tmp), "PATH": f"{bin_}:{os.environ['PATH']}"}
    with out.open("w") as f:
        p = subprocess.Popen([bin_ / "couchbox-tv", "watch"], env=env, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        deadline = time.time() + wait
        while until not in out.read_text() and p.poll() is None and time.time() < deadline:
            time.sleep(0.02)
        time.sleep(0.1)
        rc = p.poll()
    finally:
        try:
            os.killpg(p.pid, signal.SIGTERM)  # (as systemd does)
        except ProcessLookupError:
            pass
        p.wait(timeout=5)
    return out.read_text().splitlines(), calls.read_text().splitlines(), rc


@pytest.mark.parametrize("switched_off", [TV_OFF, TV_OFF_TO_US, BOX_TURNS_TV_OFF], ids=["the TV says so", "to this box", "by this box"])
def test_the_tv_going_off_pauses_what_is_playing(tmp_path, switched_off):
    out, calls, _ = watch(tmp_path, TV_STAYS_ON["volume"] + switched_off)
    assert out == ["TV switched off; paused: MPRIS couchbox_yt; 0 page media element(s)"]
    assert calls.count("pause-all") == 1


@pytest.mark.parametrize("name", TV_STAYS_ON)
def test_nothing_pauses_while_the_tv_is_on(tmp_path, name):
    # the switch-off after it shows the listener got that far
    out, calls, _ = watch(tmp_path, TV_STAYS_ON[name] + TV_OFF)
    assert calls.count("pause-all") == 1 and len(out) == 1


def test_a_tv_that_answers_our_standby_with_its_own_is_one_switch_off(tmp_path):
    out, calls, _ = watch(tmp_path, BOX_TURNS_TV_OFF + TV_OFF)
    assert len(out) == 1 and calls.count("pause-all") == 1


def test_every_switch_off_counts_and_the_pause_does_not_eat_lines(tmp_path):
    again = "\n".join(["TV switched off; paused: MPRIS couchbox_yt; 0 page media element(s)"] * 3)
    out, calls, _ = watch(tmp_path, (TV_OFF + TV_STAYS_ON["volume"]) * 3, until=again)
    assert calls.count("pause-all") == 3


def test_listens_on_every_port_and_registers_so_the_tv_is_heard(tmp_path):
    out, calls, _ = watch(tmp_path, "", TV_OFF)
    assert len(out) == 1
    for port in (tmp_path / "cec0", tmp_path / "cec1"):
        assert f"cec-ctl -d {port} --playback --osd-name box" in calls
        assert f"cec-ctl -d {port} --monitor --skip-info" in calls


def test_a_chosen_port_is_the_only_one(tmp_path):
    env = f"COUCHBOX_TV_CEC_DEVICE={tmp_path}/cec1\nCOUCHBOX_CEC_NAME=box\n"
    out, calls, _ = watch(tmp_path, TV_OFF, TV_OFF, env_file=env)
    assert len(out) == 1 and not [c for c in calls if f"{tmp_path}/cec0" in c]


def test_with_tv_control_off_it_does_nothing(tmp_path):
    out, calls, rc = watch(tmp_path, TV_OFF, env_file="COUCHBOX_TV_CEC_ENABLED=0\n")
    assert out == ["HDMI-CEC control is off in Settings."] and calls == [] and rc == 0


def test_a_listener_that_stops_ends_it_so_systemd_starts_it_again(tmp_path):
    out, _, rc = watch(tmp_path, "", gone=True, until="stopped hearing")
    assert out == ["stopped hearing the TV"] and rc == 1


def test_without_hdmi_cec_it_ends_quietly(tmp_path):
    out, calls, rc = watch(tmp_path, until="no HDMI-CEC")
    assert rc == 0 and calls == [] and len(out) == 1


@pytest.mark.parametrize("key,value", [("tv.cec.enabled", False), ("tv.cec.enabled", True), ("tv.cec.device", "/dev/cec1")])
def test_the_setting_takes_effect_at_once(runner, key, value):
    apply.apply({key: value}, settings.load())
    assert runner.ran("systemctl", "restart", "couchbox-tv-watch.service")


# ------------------------------------------------------------------ paused means paused
def player(monkeypatch, status: str, rate: str | None):
    """One MPRIS player on the bus, answering as gdbus prints it (rate None: it has no Rate)."""

    def bus(*args):
        if args[-1].endswith("ListNames"):
            return subprocess.CompletedProcess(args, 0, "(['org.freedesktop.DBus', 'org.mpris.MediaPlayer2.chromium.instance2'],)", "")
        value = {"PlaybackStatus": f"'{status}'", "Rate": rate}[args[-1]]
        return subprocess.CompletedProcess(args, 0 if value else 1, f"(<{value}>,)\n" if value else "", "")

    monkeypatch.setattr(session, "_gdbus", bus)


@pytest.mark.parametrize(
    "status,rate,playing",
    [
        ("Playing", "0.0", False),  # YouTube's TV page after a pause
        ("Playing", "1.0", True),
        ("Playing", "0.25", True),
        ("Playing", None, True),
        ("Paused", "1.0", False),
        ("Stopped", "0.0", False),
    ],
)
def test_a_paused_page_that_still_says_playing_does_not_hold_the_update(monkeypatch, status, rate, playing):
    import datetime as dt

    from couchbox import updater

    player(monkeypatch, status, rate)
    assert session.anything_playing() is playing
    night = dt.datetime(2026, 12, 26, 2, 10)
    reason = updater.idle_reason(settings.load(), {}, night, tv_on=False, input_age=50 * 60)
    assert reason == ("something is playing" if playing else "")
