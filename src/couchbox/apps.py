"""The apps registry: one manifest per app (share/apps/<id>.json), plus the user's websites
(settings home.web_apps). The home screen, Settings, voice and the memory manager read it.

Manifest fields:
  id, name, desktop (the .desktop id the TV shell launches), tile (share/tiles/<tile>.svg),
  kind (native | flatpak | web | system), requires (settings that must be set),
  requires_any (one of these must be set: settings, or "secret:<name>" for a secret),
  default_order, default_visible, unofficial, hideable (default true), settings_page
"""

import json
import os
import re
from dataclasses import dataclass, field
from typing import Any

from couchbox import paths, settings


@dataclass
class App:
    id: str
    name: str
    desktop: str
    kind: str = "native"
    tile: str = ""
    icon: str = ""
    url: str = ""
    requires: list[str] = field(default_factory=list)
    requires_any: list[str] = field(default_factory=list)
    default_order: int = 500
    default_visible: bool = True
    unofficial: bool = False
    hideable: bool = True
    settings_page: str = ""

    def available(self, s: dict[str, Any]) -> bool:
        """Installed requirements met (its settings are set) and not turned off."""
        if self.id in s["apps.disabled"]:
            return False
        return not self.missing(s)

    def missing(self, s: dict[str, Any]) -> list[str]:
        out = [k for k in self.requires if not s.get(k)]
        if self.requires_any and not any(_is_set(k, s) for k in self.requires_any):
            out.append(" or ".join(k.removeprefix("secret:") for k in self.requires_any))
        return out

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _is_set(key: str, s: dict[str, Any]) -> bool:
    if key.startswith("secret:"):
        from couchbox import secrets

        try:
            return secrets.is_set(key[7:])
        except OSError:  # not root: the secrets aren't ours to see
            return False
    return bool(s.get(key))


def _manifests() -> list[App]:
    out = []
    d = paths.share() / "apps"
    for f in sorted(d.glob("*.json")):
        m = json.loads(f.read_text())
        out.append(App(**{k: v for k, v in m.items() if k in App.__dataclass_fields__}))
    return out


def all_apps(s: dict[str, Any] | None = None) -> list[App]:
    s = s or settings.load()
    apps = _manifests()
    for w in s["home.web_apps"]:
        apps.append(
            App(
                id=w["id"],
                name=w["name"],
                desktop=f"couchbox-web-{w['id']}.desktop",
                kind="web",
                url=w["url"],
                icon="applications-internet",
                default_order=900,
            )
        )
    return apps


VACUUMTUBE = "/var/lib/flatpak/app/rocks.shy.VacuumTube"
VACUUMTUBE_ID = "rocks.shy.VacuumTube"


def youtube_native(s: dict[str, Any] | None = None) -> bool:
    """The YouTube tile opens couchbox-yt, Couchbox's own app, unless Settings → Apps → YouTube app
    says VacuumTube and it's installed (bin/couchbox-youtube-tv decides the same way)."""
    s = s or settings.load()
    return s.get("media.youtube.client", "native") != "vacuumtube" or not (paths.root() / VACUUMTUBE.lstrip("/")).is_dir()


def queue_hint(s: dict[str, Any] | None = None) -> str:
    """How to get a YouTube queue, said while no video plays in Couchbox's own app: in this home
    row's names, and with VacuumTube's own tile if it has one (nothing there can queue)."""
    row = home_row(s)
    name = next((a.name for a in row if a.id == "youtube"), "YouTube")
    old = next((a.name for a in row if a.desktop == f"{VACUUMTUBE_ID}.desktop"), "")
    where = f"{name}, not in {old}" if old else f"{name} on the TV"
    return f"The queue works in {where}. Start a video in {name} first."


def get(app_id: str, s: dict[str, Any] | None = None) -> App | None:
    return next((a for a in all_apps(s) if a.id == app_id), None)


def home_row(s: dict[str, Any] | None = None) -> list[App]:
    """The home row, left to right: the user's order first, then the rest by default order.
    Hidden and unavailable apps are left out; Settings is always last."""
    s = s or settings.load()
    apps = {a.id: a for a in all_apps(s)}
    order = [i for i in s["home.layout"] if i in apps]
    rest = sorted((a for a in apps.values() if a.id not in order), key=lambda a: (a.default_order, a.name))
    hidden = set(s["home.hidden"])
    row = []
    for a in [apps[i] for i in order] + rest:
        if not a.hideable:
            continue
        if a.id in hidden or not a.available(s):
            continue
        if a.id not in s["home.layout"] and not a.default_visible:
            continue
        row.append(a)
    row += [a for a in apps.values() if not a.hideable]
    names = s["home.names"]
    for a in row:
        if a.id in names:
            a.name = names[a.id]
    return row


def move(layout: list[str], app_id: str, to_index: int, s: dict[str, Any] | None = None) -> list[str]:
    """A new home.layout with app_id moved to to_index of the visible row."""
    s = s or settings.load()
    current = [a.id for a in home_row(s) if a.hideable]
    if app_id not in current:
        raise settings.SettingsError(f"{app_id} isn't on the home row")
    current.remove(app_id)
    current.insert(max(0, min(to_index, len(current))), app_id)
    # keep ids the user ordered that are hidden right now, after the visible ones
    return current + [i for i in layout if i not in current]


# ------------------------------------------------------------------ running apps
def unit_app(unit: str) -> str:
    """The .desktop name of a unit the home screen started an app in (app-couchbox\\x2dtwitch@<id>.service
    -> couchbox-twitch, app-flatpak-<id>-<n>.scope -> <id>), else "" (KDE's own, autostarted, or
    not an app). couchbox-memory groups the TV user's processes by it."""
    if not unit.startswith("app-") or "@autostart." in unit or unit.startswith("app-org.kde."):
        return ""
    if unit.endswith(".scope"):
        name = unit[len("app-") : -len(".scope")]
        name = name.removeprefix("flatpak-").rsplit("-", 1)[0]
    elif unit.endswith(".service") and "@" in unit:
        name = unit[len("app-") :].split("@", 1)[0]
    else:
        return ""
    return re.sub(r"\\x([0-9a-f]{2})", lambda m: chr(int(m.group(1), 16)), name)


def app_units(app: App, s: dict[str, Any] | None = None, proc: str = "/proc") -> list[str]:
    """The systemd units this user's processes of app run in (the home screen's app-<desktop>@...,
    a Flatpak's own scope; the YouTube tile's VacuumTube when it's the YouTube app)."""
    names = {app.desktop.removesuffix(".desktop")}
    if app.id == "youtube" and not youtube_native(s):
        names.add(VACUUMTUBE_ID)
    out, me = set(), os.geteuid()
    for d in os.listdir(proc):
        if not d.isdigit():
            continue
        try:
            if os.stat(f"{proc}/{d}").st_uid != me:
                continue
            with open(f"{proc}/{d}/cgroup") as f:
                unit = f.read().strip().rsplit("/", 1)[-1]
        except OSError:
            continue
        if unit_app(unit) in names:
            out.add(unit)
    return sorted(out)


def quit_app(app_id: str) -> list[str]:
    """Close an app (the home tile's Restart; the tile then starts it fresh): its units stopped
    (systemd ends every process in them), a website's Chromium page closed. What was closed."""
    import subprocess
    import urllib.request

    s = settings.load()
    app = get(app_id, s)
    if not app:
        raise ValueError(f"No app {app_id}")
    if app.kind == "web":
        from couchbox.voice import cdp

        host = app.url.split("//", 1)[-1].split("/")[0]
        closed = []
        for p in cdp.pages(cdp.WEB_PORT):
            if p.get("url", "").split("//", 1)[-1].split("/")[0] == host:
                urllib.request.urlopen(f"http://127.0.0.1:{cdp.WEB_PORT}/json/close/{p['id']}", timeout=5).read()
                closed.append(p.get("url", ""))
        return closed
    units = app_units(app, s)
    if units:
        try:  # (an app that won't quit in 8 s is killed)
            subprocess.run(["systemctl", "--user", "stop", *units], capture_output=True, timeout=8)
        except subprocess.TimeoutExpired:
            subprocess.run(["systemctl", "--user", "kill", "--signal=SIGKILL", *units], capture_output=True, timeout=5)
    return units
