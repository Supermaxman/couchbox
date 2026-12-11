"""Demo mode for the Settings app and setup wizard (screenshots, CI, development):
the real couchboxd, in this process, against a throwaway root and a fake system whose
commands answer with plausible output. Nothing on the machine is touched.

For the setup wizard's screenshots, COUCHBOX_DEMO picks a state (comma-separated):
  pair:searching | pair:found | pair:pairing | pair:failed   remote pairing stops there
  offline | hotspot      no network: the phone card waits for the setup Wi-Fi / it's open
  install:prepare | install:format | install:copy | install:finish   Install to the SSD under way
  install:ends           copying, then done a second later (an event only)

    from couchbox import demo
    demo.start()        # sets COUCHBOX_ROOT / COUCHBOX_SOCKET, starts the daemon thread
"""

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

ANSWERS = {
    ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION"): "eth0:ethernet:unavailable:\nwlan0:wifi:connected:couchbox-Home\n",
    ("nmcli", "-t", "networking"): "full\n",
    ("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ"): (
        "*:Home:84:WPA2:5180 MHz\n :Home:61:WPA2:2437 MHz\n :Neighbours 5G:48:WPA2 WPA3:5745 MHz\n"
        " :Coffee Shop:35::2412 MHz\n :DIRECT-printer:22:WPA2:2462 MHz\n"
    ),
    (
        "ip",
        "-4",
        "-o",
        "addr",
    ): "1: lo    inet 127.0.0.1/8 scope host lo\n3: wlan0    inet 192.168.1.42/24 brd 192.168.1.255 scope global wlan0\n",
    ("ip", "-4", "-o", "route", "get"): "1.1.1.1 via 192.168.1.1 dev wlan0 src 192.168.1.42 uid 0\n",
    # the setup wizard's view: running from a USB stick, an SSD to install to
    ("findmnt", "-n", "-o", "SOURCE", "/"): "/dev/sda2\n",
    ("lsblk", "-n", "-d", "-o", "PKNAME"): "sda\n",
    ("lsblk", "-J"): json.dumps(
        {
            "blockdevices": [
                {
                    "name": "sda",
                    "path": "/dev/sda",
                    "type": "disk",
                    "size": 32 * 10**9,
                    "model": "USB Stick",
                    "tran": "usb",
                    "mountpoints": [None],
                    "children": [{"name": "sda2", "mountpoints": ["/"]}],
                },
                {
                    "name": "nvme0n1",
                    "path": "/dev/nvme0n1",
                    "type": "disk",
                    "size": 256 * 10**9,
                    "model": "PM9C1a",
                    "tran": "nvme",
                    "mountpoints": [None],
                },
            ]
        }
    ),
    ("timedatectl", "show"): "Timezone=America/Chicago\nNTPSynchronized=yes\n",
    ("timedatectl", "list-timezones"): "\n".join(
        [
            "Africa/Cairo",
            "America/Chicago",
            "America/Denver",
            "America/Los_Angeles",
            "America/New_York",
            "America/Toronto",
            "Asia/Tokyo",
            "Australia/Sydney",
            "Europe/Berlin",
            "Europe/London",
            "Europe/Paris",
            "Pacific/Auckland",
            "UTC",
        ]
    ),
    ("nmcli", "-t", "-f", "DEVICE,TYPE", "device"): "eth0:ethernet\nwlan0:wifi\n",
    ("tailscale", "status", "--json"): json.dumps({"BackendState": "NeedsLogin", "Self": {}}),
    ("systemctl", "is-active", "couchbox-reencrypt.service"): "inactive\n",
    ("systemctl", "is-active", "couchbox-updater.service"): "inactive\n",
    ("systemctl", "is-active"): "active\n",
    ("vcgencmd", "get_throttled"): "throttled=0x0\n",
    ("findmnt", "-no", "SOURCE", "/"): "/dev/mapper/root\n",
    ("cryptsetup", "status"): "/dev/mapper/root is active and is in use.\n  type:    LUKS2\n  device:  /dev/nvme0n1p2\n",
    ("cryptsetup", "luksDump"): json.dumps({"keyslots": {"0": {}}, "tokens": {}, "config": {}}),
    ("cryptsetup", "open", "--test-passphrase"): "",
    ("pgrep",): "1234\n",
    ("rsvg-convert",): "",
}


class Runner:
    def __call__(self, cmd, input, timeout):
        cmd = list(cmd)
        for prefix, out in sorted(ANSWERS.items(), key=lambda kv: -len(kv[0])):
            if tuple(cmd[: len(prefix)]) == prefix:
                return subprocess.CompletedProcess(cmd, 0, out, "")
        if cmd[0] == "rsvg-convert" and shutil.which("rsvg-convert"):
            return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return subprocess.CompletedProcess(cmd, 0, "", "")


# Made-up Moments (Settings → Moments, the home screen's tiles): the first one playing
DEMO_MOMENTS = [
    {
        "name": "Pet music",
        "app": "youtube",
        "target": "video:AAAAAAAAAAA",
        "title": "Calm piano for dogs, 10 hours",
        "volume": 40,
        "repeat": True,
        "dark": True,
        "leaving": True,
    },
    {"name": "Rainy evening", "app": "jellyfin", "target": "0123456789abcdef0123456789abcdef", "title": "Rain on a tin roof"},
    {"name": "Speedrun marathon", "app": "twitch", "target": "play:live:example", "title": "Speedrun marathon, live"},
]


def demo_moments() -> None:
    from couchbox import moments, settings

    if not settings.get("moments.list"):
        settings.update({"moments.list": DEMO_MOMENTS})
    st = moments.read_state()
    st["active"] = {"id": "pet-music", "name": "Pet music", "app": "youtube", "target": "video:AAAAAAAAAAA", "since": time.time()}
    moments.write_state(st)


def start(share: str | None = None) -> Path:
    root = Path(tempfile.mkdtemp(prefix="couchbox-demo-"))
    src = Path(share or os.environ.get("COUCHBOX_SHARE") or "/usr/share/couchbox")
    os.environ["COUCHBOX_ROOT"] = str(root)
    os.environ["COUCHBOX_SHARE"] = str(src)
    os.environ["COUCHBOX_SOCKET"] = str(root / "couchboxd.sock")
    os.environ["COUCHBOX_TV_HOME"] = str(root / "home/tv")
    (root / "etc/couchbox/luks").mkdir(parents=True)
    (root / "etc/couchbox/luks/image.key").write_text("demo")  # "not protected", as a fresh image
    (root / "etc/os-release").parent.mkdir(parents=True, exist_ok=True)
    (root / "etc/os-release").write_text('PRETTY_NAME="Ubuntu 26.10"\nVERSION_ID="26.10"\n')
    for n, v in (
        ("proc/device-tree/model", "Raspberry Pi 5 Model B Rev 1.0"),
        ("proc/stat", "cpu  1200 0 300 18500 0 0 0 0 0 0\n"),
        ("sys/class/thermal/thermal_zone0/temp", "52300"),
        ("proc/meminfo", "MemTotal:        8130000 kB\nMemAvailable:    5210000 kB\n"),
        ("sys/class/drm/card1-HDMI-A-1/status", "connected"),
        ("sys/class/drm/card1-HDMI-A-1/modes", "3840x2160\n2560x1440\n1920x1080\n1280x720\n"),
    ):
        f = root / n
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(v)
    from couchbox import remote, settings, system

    system.RUNNER = Runner()
    paired: list[dict] = []

    want = set(filter(None, os.environ.get("COUCHBOX_DEMO", "").split(",")))
    failed_once: list[bool] = []

    async def fake_pair(progress, mac="", seconds=45, stop=None):
        progress("searching", {"seconds": seconds})
        if "pair:searching" in want or "pair:failed" in want and failed_once:
            await asyncio.Event().wait()  # keeps looking
        await asyncio.sleep(1)
        d = {
            "address": "AA:BB:CC:00:11:22",
            "name": "AR Remote",
            "paired": True,
            "connected": True,
            "trusted": True,
            "battery": 90,
            "remote": True,
        }
        progress("found", {**d, "paired": False})
        if "pair:found" in want:
            await asyncio.Event().wait()
        await asyncio.sleep(0.5)
        progress("pairing", {"attempt": 2, **d, "paired": False})
        if "pair:pairing" in want:
            await asyncio.Event().wait()
        if "pair:failed" in want:
            failed_once.append(True)
            progress(
                "failed",
                {"reason": "pairing refused", "error": "org.bluez.Error.AuthenticationCanceled", "why": remote.why("Authentication"), **d},
            )
            return None
        await asyncio.sleep(0.5)
        paired[:] = [d]
        progress("paired", d)
        return d

    async def fake_devices():
        return list(paired)

    async def fake_forget(address):
        paired.clear()

    remote.pair, remote.list_devices, remote.forget = fake_pair, fake_devices, fake_forget
    if want & {"offline", "hotspot"}:
        ANSWERS[("ip", "-4", "-o", "route", "get")] = ""
        from couchbox.daemon import api_setup

        if "hotspot" in want:
            api_setup.OFFLINE_GRACE = 0
            api_setup._creds.update({"ssid": "Couchbox-6G8P", "password": "k7mq2xr9tp"})
    if "install:ends" in want:  # copying, then done a second later: told by an event only
        from couchbox import install_disk
        from couchbox.daemon import events

        install_disk._job.update(
            {"state": "running", "stage": "copy", "label": "SSD PM9C1a (256 GB)", "percent": 90, "copied": 9e9, "total": 9.8e9}
        )

        def ends():
            install_disk._job.update({"state": "done", "percent": 100, "step": "Done", "next": "restart"})
            events.publish("install.progress", dict(install_disk._job))

        threading.Timer(1.0, ends).start()
    for stage in ("prepare", "format", "copy", "finish"):
        if f"install:{stage}" in want:
            from couchbox import install_disk

            install_disk._job.update(
                {
                    "state": "running",
                    "stage": stage,
                    "label": "SSD PM9C1a (256 GB)",
                    "device": "/dev/nvme0n1",
                    "detail": {"prepare": "Erasing"}.get(stage, ""),
                    "fraction": {"format": 0.62, "copy": 0.37}.get(stage, 0),
                    "percent": install_disk.overall(stage, {"format": 0.62, "copy": 0.37}.get(stage, 0)),
                    "copied": 3.6e9,
                    "total": 9.8e9,
                }
            )
    settings._schema_cache.clear()
    demo_moments()
    if want & {"backup:waiting", "backup:connected", "backup:confirm", "backup:restored"}:
        from couchbox.daemon import api_backup, events

        _real_start = api_backup.settings_backup_start

        def demo_backup_start():
            res = _real_start()
            # Synthetic demo-only values so screenshots never contain a live token.
            res["url"] = "http://couchbox.local:8791/backup"
            res["qr_url"] = "http://192.168.1.42:8791/backup#s=demo-session-not-live"
            res["fallback_url"] = "http://192.168.1.42:8791/backup"
            res["code"] = "DEMO-2468"
            sid = res["session"]
            if "backup:connected" in want:
                threading.Timer(0.4, lambda: events.publish("settings.backup_claimed", {"session": sid, "device": "iPhone"})).start()
            elif want & {"backup:confirm", "backup:restored"}:
                offer = {
                    "session": sid,
                    "offer_id": "demo-offer",
                    "device": "iPhone",
                    "change_count": 5,
                    "unchanged_count": 2,
                    "migrated_count": 1,
                    "unknown_count": 1,
                    "excluded_count": 2,
                    "source_version": 1,
                    "summary": "5 changes · 2 unchanged · 1 migrated from v1 · 1 unknown skipped · 2 excluded",
                    "lines": [
                        "Theme: Graphite → Amber",
                        "Clock: Automatic → 12-hour",
                        "Order: Default → youtube, jellyfin, twitch, frigate",
                        "Jellyfin server: Not set → http://192.168.1.20:8096",
                        "Twitch chat: Over the video → Beside the video",
                    ],
                    "warnings": ["Restarts the home screen to apply theme or interface size."],
                }
                with api_backup._backup_lock:
                    if api_backup._backup_wait and api_backup._backup_wait["session"] == sid:
                        api_backup._backup_wait["claimed"] = True
                        api_backup._backup_wait["pending"] = {
                            "offer_id": "demo-offer",
                            "apply_values": {
                                "appearance.theme": "amber",
                                "home.clock": "12h",
                                "home.layout": ["youtube", "jellyfin", "twitch", "frigate"],
                                "media.jellyfin.url": "http://192.168.1.20:8096",
                                "apps.twitch.chat": "side",
                            },
                            "change_count": 5,
                            "summary": offer["summary"],
                            "lines": offer["lines"],
                            "warnings": offer["warnings"],
                            "token_hash": "demo",
                            "sender": "127.0.0.1",
                        }
                threading.Timer(0.4, lambda: events.publish("settings.backup_offer", offer)).start()
            return res

        api_backup.settings_backup_start = demo_backup_start
        from couchbox.daemon import api as daemon_api

        daemon_api.METHODS["settings.backup_start"].fn = demo_backup_start
    from couchbox.daemon import server

    loop = asyncio.new_event_loop()
    threading.Thread(target=lambda: loop.run_until_complete(server.serve()), daemon=True).start()
    for _ in range(200):
        if (root / "couchboxd.sock").exists():
            break
        time.sleep(0.02)
    return root
