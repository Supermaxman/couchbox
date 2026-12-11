"""couchboxd's methods. Each is registered with @method(name, write=...); write methods
need root or the couchbox group (checked by the server). Raise UserError with a message
fit for the TV screen; anything else is logged and reported as "<method> failed"."""

import base64
import binascii
import hashlib
import json
import logging
import os
import platform
import re
import secrets as pysecrets
import subprocess
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from couchbox import __version__, apps, home, paths, secrets, settings
from couchbox.system import CommandError, out, sh

from . import apply, events

log = logging.getLogger("couchboxd")


class UserError(Exception):
    pass


@dataclass
class Method:
    fn: Callable[..., Any]
    write: bool


METHODS: dict[str, Method] = {}


def method(name: str, write: bool = True):
    def deco(fn):
        METHODS[name] = Method(fn, write)
        return fn

    return deco


def _user_errors(fn):
    def wrapped(*a, **kw):
        try:
            return fn(*a, **kw)
        except (settings.SettingsError, CommandError) as e:
            raise UserError(str(e)) from None

    wrapped.__name__ = fn.__name__
    return wrapped


async def startup() -> None:
    """Make sure generated files exist (first start, after an update), then do the jobs the
    first boot left for when the network is up."""
    import asyncio

    try:
        settings.write_env()
    except OSError as e:
        log.warning("env file: %s", e)
    loop = asyncio.get_running_loop()
    loop.run_in_executor(None, _safe(home.build))
    loop.run_in_executor(None, _safe(wifi_region))
    loop.run_in_executor(None, pending_jobs)


def wifi_region() -> None:
    """The kernel forgets the Wi-Fi region at every restart ("country 00"): set it again."""
    apply._wifi_country(settings.load())


def _safe(fn):
    def run():
        try:
            fn()
        except Exception:  # noqa: BLE001
            log.exception("%s", fn.__name__)

    return run


def geocode(name: str) -> dict[str, Any] | None:
    """A place name -> {name, lat, lon, country, timezone} (Open-Meteo, no key)."""
    import urllib.parse
    import urllib.request

    q = urllib.parse.urlencode({"name": name.split(",")[0].strip(), "count": 8, "language": "en", "format": "json"})
    with urllib.request.urlopen(f"https://geocoding-api.open-meteo.com/v1/search?{q}", timeout=15) as r:
        res = json.load(r).get("results") or []
    if not res:
        return None
    hint = name.split(",", 1)[1].strip().lower() if "," in name else ""
    best = next(
        (x for x in res if hint and hint in (x.get("admin1", "") + " " + x.get("country_code", "") + " " + x.get("country", "")).lower()),
        res[0],
    )
    label = ", ".join(v for v in (best.get("name"), best.get("admin1") if best.get("country_code") == "US" else best.get("country")) if v)
    return {
        "name": label,
        "lat": round(best["latitude"], 4),
        "lon": round(best["longitude"], 4),
        "country": best.get("country_code", ""),
        "timezone": best.get("timezone", ""),
    }


@method("location.search", write=False)
def location_search(name: str) -> list[dict[str, Any]]:
    import urllib.parse
    import urllib.request

    q = urllib.parse.urlencode({"name": name.strip(), "count": 10, "language": "en", "format": "json"})
    try:
        with urllib.request.urlopen(f"https://geocoding-api.open-meteo.com/v1/search?{q}", timeout=15) as r:
            res = json.load(r).get("results") or []
    except OSError as e:
        raise UserError(f"Couldn't look that up: {e}") from None
    return [
        {
            "name": ", ".join(v for v in (x.get("name"), x.get("admin1"), x.get("country")) if v),
            "lat": round(x["latitude"], 4),
            "lon": round(x["longitude"], 4),
            "timezone": x.get("timezone", ""),
            "country": x.get("country_code", ""),
        }
        for x in res
    ]


def pending_jobs() -> None:
    """Jobs couchbox-firstboot left (pending.json), retried until the network is up."""
    f = paths.state() / "state/pending.json"
    for _ in range(120):
        try:
            jobs = json.loads(f.read_text())
        except (OSError, ValueError):
            return
        left = []
        for j in jobs:
            try:
                if j["job"] == "geocode":
                    g = geocode(j["name"])
                    if g:
                        settings.update({"location.name": g["name"], "location.lat": g["lat"], "location.lon": g["lon"]})
                        home.build()
                elif j["job"] == "ssh_github":
                    ssh_import_github(j["user"])
                    settings.update({"ssh.enabled": True})
                    apply.apply({"ssh.enabled": True}, settings.load())
                elif j["job"] == "tailscale_up":
                    tailscale_up()
            except Exception as e:  # noqa: BLE001 - offline yet: keep it for the next round
                log.info("pending %s: %s", j["job"], e)
                left.append(j)
        if not left:
            f.unlink(missing_ok=True)
            return
        f.write_text(json.dumps(left) + "\n")
        time.sleep(30)


# ------------------------------------------------------------------ settings and secrets
@method("ping", write=False)
def ping() -> dict[str, Any]:
    return {"version": __version__, "time": time.time()}


@method("settings.schema", write=False)
def settings_schema() -> dict[str, Any]:
    return settings.schema()


@method("settings.get", write=False)
def settings_get(keys: list[str] | None = None) -> dict[str, Any]:
    s = settings.load()
    if keys:
        unknown = [k for k in keys if k not in s]
        if unknown:
            raise UserError(f"Unknown setting: {unknown[0]}")
        return {k: s[k] for k in keys}
    return s


@method("settings.set")
@_user_errors
def settings_set(changes: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(changes, dict) or not changes:
        raise UserError("Nothing to change.")
    before = settings.load()
    clean = settings.update(changes)
    changed = {k: v for k, v in clean.items() if before.get(k) != v}
    notes = apply.apply(changed, settings.load())
    events.publish("settings.changed", changed)
    return {"changed": changed, "notes": notes}


@method("settings.reset")
@_user_errors
def settings_reset(key: str) -> dict[str, Any]:
    settings.reset(key)
    value = settings.get(key)
    apply.apply({key: value}, settings.load())
    events.publish("settings.changed", {key: value})
    return {key: value}


@method("settings.export", write=False)
def settings_export() -> dict[str, Any]:
    from couchbox.settings import backup

    return backup.export_backup()


@method("settings.import")
@_user_errors
def settings_import(data: Any) -> dict[str, Any]:
    from couchbox.settings import backup

    plan = backup.plan_import(data)
    if plan["invalid"]:
        errs = "; ".join(x["error"] for x in plan["invalid"])
        raise UserError(errs)
    res = settings_set(plan["apply_values"]) if plan["apply_values"] else {"changed": {}, "notes": []}
    return {
        **res,
        "unchanged": plan["unchanged"],
        "migrated": plan["migrated"],
        "unknown": plan["unknown"],
        "excluded": plan["excluded"],
        "warnings": plan["warnings"],
        "source_version": plan["source_version"],
        "target_version": plan["target_version"],
    }


@method("secrets.status", write=False)
def secrets_status() -> dict[str, bool]:
    return secrets.status()


@method("secrets.set")
@_user_errors
def secrets_set(name: str, value: str) -> dict[str, bool]:
    secrets.put(name, value)
    apply.secret_changed(name)
    events.publish("secrets.changed", {name: bool(value.strip())})
    return {name: secrets.is_set(name)}


@method("secrets.clear")
@_user_errors
def secrets_clear(name: str) -> dict[str, bool]:
    secrets.clear(name)
    apply.secret_changed(name)
    events.publish("secrets.changed", {name: False})
    return {name: False}


# ------------------------------------------------------------------ apps and home screen
@method("apps.list", write=False)
def apps_list() -> list[dict[str, Any]]:
    s = settings.load()
    row = [a.id for a in apps.home_row(s)]
    out_ = []
    for a in apps.all_apps(s):
        d = a.to_dict()
        d.update(
            available=a.available(s),
            missing=a.missing(s),
            on_home=a.id in row,
            position=row.index(a.id) if a.id in row else -1,
            hidden=a.id in s["home.hidden"],
            display_name=s["home.names"].get(a.id, a.name),
        )
        out_.append(d)
    return sorted(out_, key=lambda d: (d["position"] < 0, d["position"], d["default_order"]))


@method("home.row", write=False)
def home_row() -> dict[str, Any]:
    return home.row_json()


def _set(changes: dict[str, Any]) -> dict[str, Any]:
    return settings_set(changes)


@method("home.move")
@_user_errors
def home_move(app: str, index: int) -> dict[str, Any]:
    s = settings.load()
    return _set({"home.layout": apps.move(s["home.layout"], app, int(index), s)})


@method("home.hide")
@_user_errors
def home_hide(app: str, hidden: bool = True) -> dict[str, Any]:
    s = settings.load()
    a = apps.get(app, s)
    if not a:
        raise UserError(f"No app {app}")
    if not a.hideable:
        raise UserError(f"{a.name} always stays on the home screen.")
    h = [x for x in s["home.hidden"] if x != app] + ([app] if hidden else [])
    changes: dict[str, Any] = {"home.hidden": h}
    if not hidden and app not in s["home.layout"] and not a.default_visible:
        changes["home.layout"] = [x.id for x in apps.home_row(s) if x.hideable] + [app]
    return _set(changes)


@method("home.continue_app")
@_user_errors
def home_continue_app(app: str, shown: bool = True) -> dict[str, Any]:
    """Continue watching shows (or leaves out) an app's cards (home.continue_off)."""
    s = settings.load()
    off = [x for x in s["home.continue_off"] if x != app] + ([] if shown else [app])
    return _set({"home.continue_off": off})


@method("home.rename")
@_user_errors
def home_rename(app: str, name: str) -> dict[str, Any]:
    s = settings.load()
    if not apps.get(app, s):
        raise UserError(f"No app {app}")
    names = dict(s["home.names"])
    name = name.strip()[:40]
    if name:
        names[app] = name
    else:
        names.pop(app, None)
    return _set({"home.names": names})


@method("home.add_web")
@_user_errors
def home_add_web(name: str, url: str) -> dict[str, Any]:
    s = settings.load()
    web = list(s["home.web_apps"])
    entry = settings.validate("home.web_apps", [{"name": name, "url": url}])[0]
    if any(w["id"] == entry["id"] for w in web) or apps.get(entry["id"], s):
        entry["id"] = f"{entry['id'][:26]}-{len(web) + 2}"
    web.append(entry)
    layout = [x.id for x in apps.home_row(s) if x.hideable] + [entry["id"]]
    return _set({"home.web_apps": web, "home.layout": layout})


@method("home.remove_web")
@_user_errors
def home_remove_web(app: str) -> dict[str, Any]:
    s = settings.load()
    web = [w for w in s["home.web_apps"] if w["id"] != app]
    if len(web) == len(s["home.web_apps"]):
        raise UserError("Only websites you added can be removed.")
    return _set(
        {
            "home.web_apps": web,
            "home.layout": [x for x in s["home.layout"] if x != app],
            "home.hidden": [x for x in s["home.hidden"] if x != app],
        }
    )


@method("home.reset")
@_user_errors
def home_reset() -> dict[str, Any]:
    return _set({"home.layout": [], "home.hidden": [], "home.names": {}})


@method("home.rebuild")
def home_rebuild(restart_shell: bool = False) -> dict[str, Any]:
    return home.build(restart_shell=restart_shell)


# ------------------------------------------------------------------ network
def _nm_fields(line: str) -> list[str]:
    """Split nmcli -t output (':' separated, '\\:' escaped)."""
    return [p.replace("\\:", ":") for p in re.split(r"(?<!\\):", line)]


@method("network.status", write=False)
def network_status() -> dict[str, Any]:
    devs = []
    for line in out(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"], check=False).splitlines():
        f = _nm_fields(line)
        if len(f) >= 4 and f[1] in ("ethernet", "wifi"):
            devs.append({"device": f[0], "type": f[1], "state": f[2], "connection": f[3]})
    ips = {}
    for line in out(["ip", "-4", "-o", "addr", "show"], check=False).splitlines():
        m = re.match(r"\d+: (\S+)\s+inet (\S+)/", line)
        if m and m.group(1) != "lo":
            ips[m.group(1)] = m.group(2)
    online = sh(["nmcli", "-t", "networking", "connectivity"], check=False).stdout.strip()
    return {"devices": devs, "ips": ips, "connectivity": online or "unknown", "hostname": platform.node()}


@method("network.wifi_scan", write=False)
def wifi_scan(rescan: bool = True, bounce: bool = False) -> list[dict[str, Any]]:
    """bounce: while the setup hotspot is up, take it down for a real scan ("Look again")."""
    if api_setup.hotspot_active():
        return api_setup.rescan() if bounce else api_setup.cached_scan()
    r = out(
        ["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ", "device", "wifi", "list", "--rescan", "yes" if rescan else "no"],
        check=False,
        timeout=30,
    )
    nets: dict[str, dict[str, Any]] = {}
    for line in r.splitlines():
        f = _nm_fields(line)
        if len(f) < 5 or not f[1]:
            continue
        n = {
            "ssid": f[1],
            "signal": int(f[2] or 0),
            "secure": bool(f[3].strip() and f[3] != "--"),
            "connected": f[0] == "*",
            "band": "5 GHz" if f[4].startswith("5") else "2.4 GHz",
        }
        if f[1] not in nets or n["signal"] > nets[f[1]]["signal"] or n["connected"]:
            nets[f[1]] = n
    return sorted(nets.values(), key=lambda n: (not n["connected"], -n["signal"]))


@method("network.wifi_connect")
@_user_errors
def wifi_connect(ssid: str, password: str = "", hidden: bool = False) -> dict[str, Any]:
    if not ssid or len(ssid) > 32:
        raise UserError("Network names are 1 to 32 characters.")
    if password and not 8 <= len(password) <= 63:
        raise UserError("Wi-Fi passwords are 8 to 63 characters.")
    if any(ord(c) < 32 for c in ssid + password):
        raise UserError("Network names and passwords can't contain control characters.")
    con = f"couchbox-{re.sub(r'[^A-Za-z0-9_-]', '_', ssid)}"
    had_hotspot = api_setup.hotspot_active()
    api_setup.hotspot_stop()  # one radio: the setup hotspot makes way (and comes back on failure)
    sh(["nmcli", "connection", "delete", "id", con], check=False)
    # A keyfile written root-only: the password never appears on a command line.
    esc = ssid.replace("\\", "\\\\")
    lines = [
        "[connection]",
        f"id={con}",
        f"uuid={uuid.uuid4()}",
        "type=wifi",
        "autoconnect=true",
        "",
        "[wifi]",
        "mode=infrastructure",
        f"ssid={esc}",
        f"hidden={'true' if hidden else 'false'}",
        "",
    ]
    if password:
        lines += ["[wifi-security]", "key-mgmt=wpa-psk", f"psk={password}", ""]
    lines += ["[ipv4]", "method=auto", "", "[ipv6]", "method=auto", ""]
    kf = paths.root() / f"etc/NetworkManager/system-connections/{con}.nmconnection"
    kf.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(kf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(lines))
    sh(["nmcli", "connection", "load", str(kf)], check=False)
    r = sh(["nmcli", "--wait", "40", "connection", "up", "id", con], check=False, timeout=60)
    if r.returncode != 0:
        sh(["nmcli", "connection", "delete", "id", con], check=False)
        if had_hotspot:
            try:
                api_setup.hotspot_start()
            except UserError:
                pass
        msg = (r.stderr or r.stdout).lower()
        if "secrets" in msg or "password" in msg or "802-1x" in msg:
            raise UserError("Wrong password, or the network refused it.")
        raise UserError("Couldn't join that network. Move closer, or check its name.")
    apply.wifi_changed()
    events.publish("network.changed", {"ssid": ssid})
    return network_status()


@method("network.wifi_forget")
@_user_errors
def wifi_forget(ssid: str) -> dict[str, Any]:
    for line in out(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], check=False).splitlines():
        f = _nm_fields(line)
        if len(f) >= 2 and f[1] == "802-11-wireless":
            got = out(["nmcli", "-g", "802-11-wireless.ssid", "connection", "show", "id", f[0]], check=False)
            if got == ssid:
                sh(["nmcli", "connection", "delete", "id", f[0]], check=False)
    events.publish("network.changed", {"forgot": ssid})
    return network_status()


# ------------------------------------------------------------------ time
@method("time.zones", write=False)
def time_zones() -> list[str]:
    z = out(["timedatectl", "list-timezones"], check=False)
    return z.splitlines() if z else []


@method("time.status", write=False)
def time_status() -> dict[str, Any]:
    r = out(["timedatectl", "show"], check=False)
    kv = dict(line.split("=", 1) for line in r.splitlines() if "=" in line)
    return {"timezone": kv.get("Timezone", ""), "synced": kv.get("NTPSynchronized") == "yes", "now": time.time()}


# ------------------------------------------------------------------ tailscale
_ts_login: dict[str, Any] = {}


@method("tailscale.status", write=False)
def tailscale_status() -> dict[str, Any]:
    r = sh(["tailscale", "status", "--json"], check=False)
    if r.returncode == 127:
        return {"installed": False, "state": "not installed"}
    try:
        st = json.loads(r.stdout)
    except ValueError:
        return {"installed": True, "state": "stopped", "login_url": _ts_login.get("url", "")}
    me = st.get("Self") or {}
    return {
        "installed": True,
        "state": st.get("BackendState", "unknown"),
        "name": (me.get("DNSName") or "").rstrip("."),
        "ips": me.get("TailscaleIPs") or [],
        "tailnet": (st.get("CurrentTailnet") or {}).get("Name", ""),
        "login_url": st.get("AuthURL") or _ts_login.get("url", ""),
    }


@method("tailscale.up")
@_user_errors
def tailscale_up(auth_key: str = "") -> dict[str, Any]:
    """Start tailscaled and sign in. Without a key, returns the login URL for the QR code."""
    if auth_key:
        secrets.put("tailscale.auth_key", auth_key)
    s = settings.load()
    if not s["tailscale.enabled"]:
        settings.update({"tailscale.enabled": True})
    sh(["systemctl", "enable", "--now", "tailscaled"], check=False)
    cmd = ["tailscale", "up", f"--hostname={s['network.hostname']}"]
    if s["tailscale.tags"]:
        cmd.append(f"--advertise-tags={s['tailscale.tags']}")
    key = secrets.get("tailscale.auth_key")
    if key:
        sh([*cmd, f"--auth-key=file:{paths.secrets_dir() / 'tailscale.auth_key'}"], timeout=90)
        secrets.clear("tailscale.auth_key")  # one-off: the node key is what persists
        apply.tailscale_serve(settings.load())
        events.publish("tailscale.changed", {"state": "Running"})
        return tailscale_status()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    found = threading.Event()

    def reader():
        for line in proc.stdout:
            m = re.search(r"https://login\.tailscale\.com/\S+", line)
            if m:
                _ts_login["url"] = m.group(0)
                found.set()
                events.publish("tailscale.login", {"url": m.group(0)})
        proc.wait()
        _ts_login.clear()
        apply.tailscale_serve(settings.load())
        events.publish("tailscale.changed", tailscale_status())

    threading.Thread(target=reader, daemon=True).start()
    found.wait(20)
    return tailscale_status()


@method("tailscale.down")
@_user_errors
def tailscale_down(logout: bool = False) -> dict[str, Any]:
    sh(["tailscale", "logout" if logout else "down"], check=False)
    settings.update({"tailscale.enabled": False})
    if logout:
        sh(["systemctl", "disable", "--now", "tailscaled"], check=False)
    events.publish("tailscale.changed", {"state": "Stopped"})
    return tailscale_status()


# ------------------------------------------------------------------ ssh
ADMIN = "admin"


def _authorized_keys():
    import pwd

    try:
        home_ = pwd.getpwnam(ADMIN).pw_dir
    except KeyError:
        raise UserError("The admin account is missing (reinstall the couchbox package).") from None
    return paths.root() / home_.lstrip("/") / ".ssh/authorized_keys"


@method("ssh.status", write=False)
def ssh_status() -> dict[str, Any]:
    active = sh(["systemctl", "is-active", "ssh"], check=False).stdout.strip() == "active"
    try:
        keys = [k for k in _authorized_keys().read_text().splitlines() if k.strip() and not k.startswith("#")]
    except (OSError, UserError):
        keys = []
    keys = [k for k in keys if len(k.split()) >= 2]
    try:
        pq_only = "PubkeyAcceptedAlgorithms ssh-mldsa44-ed25519" in (paths.root() / SSHD_CONF.lstrip("/")).read_text()
    except OSError:
        pq_only = False
    return {
        "enabled": settings.get("ssh.enabled"),
        "active": active,
        "user": ADMIN,
        "keys": [{"type": k.split()[0], "comment": " ".join(k.split()[2:]) or k.split()[1][-12:]} for k in keys],
        # older keys sshd no longer accepts, once a post-quantum key moved the box over
        "older_off": sum(1 for k in keys if not PQ_KEY.match(k)) if pq_only else 0,
    }


# Post-quantum login keys only (OpenSSH 10.6: ssh-keygen -t mldsa44-ed25519).
PQ_KEY = re.compile(r"^ssh-mldsa44-ed25519 [A-Za-z0-9+/=]+( [^\r\n\x00-\x1f\x7f]*)?$")
SSHD_CONFIG = "/usr/lib/couchbox/bin/couchbox-sshd-config"
SSHD_CONF = "/etc/ssh/sshd_config.d/00-couchbox.conf"
GITHUB_API = "https://api.github.com"
GIST_RAW_PREFIX = "https://gist.githubusercontent.com/"
GIST_KEYS_FILE = "couchbox.keys"
GIST_MAX_BYTES = 65536
SSH_RECEIVE_TTL = 600  # seconds the TV accepts a key sent from a computer
SSH_OFFER_KEEP = 60  # keep a decided offer's status briefly for the browser page
SSH_KEY_MAX_BYTES = 32768
_ssh_lock = threading.Lock()
_ssh_wait: dict[str, Any] | None = None
_ssh_timer: threading.Timer | None = None
_ssh_offers: dict[str, dict[str, Any]] = {}


def _existing_key_blobs() -> set[str]:
    f = _authorized_keys()
    if not f.exists():
        return set()
    blobs = set()
    for ln in f.read_text().splitlines():
        ln = ln.strip()
        if ln and not ln.startswith("#"):
            parts = ln.split()
            if len(parts) >= 2:
                blobs.add(parts[1])
    return blobs


def ssh_fingerprint(key: str) -> str:
    """OpenSSH SHA256:... fingerprint of a public key line."""
    parts = key.strip().split()
    if len(parts) < 2:
        raise UserError("That's not a valid SSH public key.")
    try:
        raw = base64.b64decode(parts[1], validate=True)
    except (ValueError, binascii.Error):
        raise UserError("That's not a valid SSH public key.") from None
    if not raw:
        raise UserError("That's not a valid SSH public key.")
    digest = base64.b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode("ascii")
    return f"SHA256:{digest}"


def ssh_key_comment(key: str) -> str:
    parts = key.strip().split()
    if len(parts) < 3:
        return ""
    return re.sub(r"[\x00-\x1f\x7f]+", " ", " ".join(parts[2:])).strip()[:80]


def _ssh_note(added: int, before_older_off: int, st: dict[str, Any], skipped: int = 0, single: bool = False) -> str:
    if added == 0:
        note = "That key is already there." if single else "Those keys are already there."
    elif single:
        note = "Key added."
    else:
        note = f"{added} key{'s' if added != 1 else ''} added."
    if skipped:
        note += f" {skipped} older skipped."
    if st["older_off"] > before_older_off:
        note += " Older keys no longer work: SSH is post-quantum only now."
    return note


def add_ssh_keys(keys: list[str]) -> int:
    """Authorize these public keys for admin. Every one must be post-quantum; returns how many
    were new."""
    keys = [k.strip() for k in keys if k.strip()]
    if not keys:
        raise UserError("That's not an SSH public key.")
    for k in keys:
        if not PQ_KEY.match(k):
            raise UserError("Only post-quantum keys work (ssh-mldsa44-ed25519, from OpenSSH 10.6).")
    f = _authorized_keys()
    have = _existing_key_blobs()
    new = []
    for k in keys:
        blob = k.split()[1]
        if blob not in have:
            have.add(blob)
            new.append(k)
    if new:
        f.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(f, "a") as fh:
            fh.write("".join(k + "\n" for k in new))
        os.chmod(f, 0o600)
        sh(["chown", "-R", f"{ADMIN}:{ADMIN}", str(f.parent)], check=False)
        if os.path.exists(SSHD_CONFIG) and not os.environ.get("COUCHBOX_ROOT"):
            sh([SSHD_CONFIG], check=False)  # a box still on older keys moves to post-quantum only
    return len(new)


@method("ssh.add_key")
@_user_errors
def ssh_add_key(key: str) -> dict[str, Any]:
    before = ssh_status()["older_off"]
    n = add_ssh_keys([key])
    if not n:
        raise UserError("That key is already there.")
    st = ssh_status()
    return {"added": n, "note": _ssh_note(n, before, st, single=True), **st}


def _github_get(url: str, max_bytes: int = 1024 * 1024) -> bytes:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"couchbox/{__version__} (+https://github.com/Supermaxman/couchbox)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read(max_bytes + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise FileNotFoundError(url) from None
        if e.code in (403, 429):
            raise UserError("GitHub rate limit reached. Try again later, or use Add a key.") from None
        raise UserError(f"Couldn't reach GitHub (HTTP {e.code}).") from None
    except OSError as e:
        raise UserError(f"Couldn't reach GitHub: {e}") from None
    if len(data) > max_bytes:
        raise UserError(f"{GIST_KEYS_FILE} is too large.")
    return data


@method("ssh.import_github")
@_user_errors
def ssh_import_github(user: str) -> dict[str, Any]:
    """Import post-quantum SSH keys from a user's public GitHub gist containing couchbox.keys."""
    import urllib.parse

    user = str(user or "").strip().lstrip("@")
    if not user:
        raise UserError("Enter a GitHub username.")
    settings.validate("ssh.github_user", user)
    raw_url = ""
    quoted = urllib.parse.quote(user, safe="")
    for page in (1, 2, 3):
        try:
            payload = _github_get(f"{GITHUB_API}/users/{quoted}/gists?per_page=100&page={page}")
        except FileNotFoundError:
            raise UserError(f"GitHub user {user} wasn't found.") from None
        try:
            gists = json.loads(payload.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise UserError("GitHub sent an unexpected reply.") from None
        if not isinstance(gists, list):
            raise UserError("GitHub sent an unexpected reply.")
        for g in gists:
            files = g.get("files") if isinstance(g, dict) else None
            entry = files.get(GIST_KEYS_FILE) if isinstance(files, dict) else None
            if isinstance(entry, dict) and isinstance(entry.get("raw_url"), str):
                raw_url = entry["raw_url"]
                break
        if raw_url or len(gists) < 100:
            break
    if not raw_url:
        raise UserError(f"No public gist named {GIST_KEYS_FILE} for {user}.")
    if not raw_url.startswith(GIST_RAW_PREFIX):
        raise UserError("GitHub returned an unexpected gist address.")
    try:
        raw_text = _github_get(raw_url, max_bytes=GIST_MAX_BYTES).decode("utf-8")
    except FileNotFoundError:
        raise UserError(f"Couldn't read {user}'s {GIST_KEYS_FILE} gist.") from None
    except UnicodeDecodeError:
        raise UserError(f"{user}'s {GIST_KEYS_FILE} gist isn't plain text.") from None
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    pq = [ln for ln in lines if PQ_KEY.match(ln)]
    skipped = len(lines) - len(pq)
    if not pq:
        if skipped:
            raise UserError(f"{user}'s {GIST_KEYS_FILE} has no post-quantum keys.")
        raise UserError(f"{user}'s {GIST_KEYS_FILE} gist is empty.")
    before = ssh_status()["older_off"]
    n = add_ssh_keys(pq)
    settings.update({"ssh.github_user": user})
    st = ssh_status()
    note = _ssh_note(n, before, st, skipped=skipped, single=len(pq) == 1)
    return {"added": n, "skipped": skipped, "note": note, **st}


def _prune_ssh_state(now: float | None = None) -> None:
    """Caller holds _ssh_lock."""
    global _ssh_wait, _ssh_timer
    now = time.monotonic() if now is None else now
    if _ssh_wait and now >= _ssh_wait["expires"]:
        pend = _ssh_wait.get("pending")
        if pend:
            _ssh_offers[pend["offer_id"]] = {
                "status": "closed",
                "message": "Stopped waiting on the TV.",
                "comment": pend["comment"],
                "fingerprint": pend["fingerprint"],
                "until": now + SSH_OFFER_KEEP,
            }
        _ssh_wait = None
        if _ssh_timer:
            _ssh_timer.cancel()
            _ssh_timer = None
    expired = [oid for oid, info in _ssh_offers.items() if now >= info["until"]]
    for oid in expired:
        del _ssh_offers[oid]


def _expire_ssh_wait(session: str) -> None:
    expired = False
    with _ssh_lock:
        global _ssh_wait, _ssh_timer
        if _ssh_wait and _ssh_wait["session"] == session:
            pend = _ssh_wait.get("pending")
            now = time.monotonic()
            if pend:
                _ssh_offers[pend["offer_id"]] = {
                    "status": "closed",
                    "message": "Timed out waiting on the TV.",
                    "comment": pend["comment"],
                    "fingerprint": pend["fingerprint"],
                    "until": now + SSH_OFFER_KEEP,
                }
            _ssh_wait = None
            _ssh_timer = None
            expired = True
    if expired:
        events.publish("ssh.key_closed", {"session": session, "reason": "timeout"})


def _phone_bases(s: dict[str, Any]) -> tuple[str, str]:
    """Primary address for the port-8791 server, plus a LAN fallback when useful."""
    local = f"http://{s['network.hostname']}.local:8791"
    ts = tailscale_status() if s["tailscale.enabled"] else {}
    if ts.get("state") == "Running" and ts.get("name") and s["tailscale.serve_phone_page"]:
        return f"https://{ts['name']}", local
    ip = api_setup.lan_ip()
    return local, (f"http://{ip}:8791" if ip else "")


@method("ssh.receive_start")
@_user_errors
def ssh_receive_start() -> dict[str, Any]:
    """Open a temporary window to receive a post-quantum SSH key over port 8791."""
    global _ssh_wait, _ssh_timer
    s = settings.load()
    if not s["phone.enabled"]:
        raise UserError("Turn on Phone remote and typing above first.")
    base, fallback = _phone_bases(s)
    session = pysecrets.token_urlsafe(9)
    now = time.monotonic()
    with _ssh_lock:
        _prune_ssh_state(now)
        if _ssh_wait and _ssh_wait.get("pending"):
            pend = _ssh_wait["pending"]
            _ssh_offers[pend["offer_id"]] = {
                "status": "closed",
                "message": "Closed on the TV.",
                "comment": pend["comment"],
                "fingerprint": pend["fingerprint"],
                "until": now + SSH_OFFER_KEEP,
            }
        if _ssh_timer:
            _ssh_timer.cancel()
        _ssh_wait = {"session": session, "expires": now + SSH_RECEIVE_TTL, "pending": None}
        _ssh_timer = threading.Timer(SSH_RECEIVE_TTL, _expire_ssh_wait, args=(session,))
        _ssh_timer.daemon = True
        _ssh_timer.start()
    url = f"{base}/key"
    return {
        "session": session,
        "url": url,
        "fallback_url": f"{fallback}/key" if fallback else "",
        "command": f"curl --data-binary @$HOME/.ssh/id_mldsa44_ed25519.pub {url}",
        "expires_in": SSH_RECEIVE_TTL,
    }


@method("ssh.receive_stop")
def ssh_receive_stop(session: str = "") -> dict[str, Any]:
    """Close the temporary SSH key receive window."""
    global _ssh_wait, _ssh_timer
    now = time.monotonic()
    with _ssh_lock:
        _prune_ssh_state(now)
        if _ssh_wait and (not session or _ssh_wait["session"] == session):
            pend = _ssh_wait.get("pending")
            if pend:
                _ssh_offers[pend["offer_id"]] = {
                    "status": "closed",
                    "message": "Closed on the TV.",
                    "comment": pend["comment"],
                    "fingerprint": pend["fingerprint"],
                    "until": now + SSH_OFFER_KEEP,
                }
            _ssh_wait = None
            if _ssh_timer:
                _ssh_timer.cancel()
                _ssh_timer = None
    return {"open": False}


@method("ssh.receive_status", write=False)
def ssh_receive_status(offer_id: str = "") -> dict[str, Any]:
    """Whether the TV is waiting for a key, and (when offer_id is given) that offer's outcome."""
    with _ssh_lock:
        _prune_ssh_state()
        out_offer = None
        if offer_id and offer_id in _ssh_offers:
            o = _ssh_offers[offer_id]
            out_offer = {
                "status": o["status"],
                "message": o["message"],
                "comment": o["comment"],
                "fingerprint": o["fingerprint"],
            }
        return {"open": bool(_ssh_wait), "pending": bool(_ssh_wait and _ssh_wait["pending"]), "offer": out_offer}


@method("ssh.receive_offer")
def ssh_receive_offer(key: str, sender: str = "") -> dict[str, Any]:
    """Offer a public key from a computer while Add a key is open on the TV."""
    if not isinstance(key, str):
        return {"ok": False, "code": 400, "message": "That's not an SSH public key."}
    if len(key.encode("utf-8", errors="ignore")) > SSH_KEY_MAX_BYTES:
        return {"ok": False, "code": 413, "message": "Too large for a single SSH public key."}
    with _ssh_lock:
        _prune_ssh_state()
        if not _ssh_wait:
            return {
                "ok": False,
                "code": 403,
                "message": "Not waiting for a key. Open Settings → Remote access → Add a key on the TV first.",
            }
        session = _ssh_wait["session"]
        if _ssh_wait["pending"]:
            return {"ok": False, "code": 409, "message": "A key is already waiting on the TV. Press OK or Back there first."}

    def reject(code: int, client_msg: str, tv_msg: str | None = None) -> dict[str, Any]:
        events.publish("ssh.key_error", {"session": session, "message": tv_msg or client_msg})
        return {"ok": False, "code": code, "message": client_msg}

    if re.search(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----", key):
        return reject(
            400,
            "That looks like a private key. Never share it — send your .pub public key instead.",
            "That was a private key — send the .pub file instead.",
        )
    lines = [ln.strip() for ln in key.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return reject(400, "That's not an SSH public key.")
    if len(lines) > 1:
        return reject(400, "Send one public key at a time.")
    line = lines[0]
    if not PQ_KEY.match(line):
        kind = line.split()[0]
        if kind.startswith(("ssh-", "ecdsa-", "sk-")):
            return reject(
                400,
                "Only post-quantum keys work (ssh-mldsa44-ed25519, from OpenSSH 10.6).",
                "Only post-quantum keys work (OpenSSH 10.6 or later).",
            )
        return reject(
            400,
            "Only post-quantum keys work (ssh-mldsa44-ed25519, from OpenSSH 10.6).",
            "That's not a post-quantum SSH public key.",
        )
    try:
        fp = ssh_fingerprint(line)
    except UserError as e:
        return reject(400, str(e))
    try:
        if line.split()[1] in _existing_key_blobs():
            return reject(409, "That key is already there.")
    except UserError as e:
        return {"ok": False, "code": 500, "message": str(e)}

    comment = ssh_key_comment(line)
    st = ssh_status()
    has_old = any(k["type"] != "ssh-mldsa44-ed25519" for k in st["keys"])
    will_disable_older = bool(has_old and st["older_off"] == 0)
    offer_id = pysecrets.token_urlsafe(12)
    now = time.monotonic()
    with _ssh_lock:
        _prune_ssh_state(now)
        if not _ssh_wait or _ssh_wait["session"] != session:
            return {"ok": False, "code": 403, "message": "Closed on the TV."}
        if _ssh_wait["pending"]:
            return {"ok": False, "code": 409, "message": "A key is already waiting on the TV. Press OK or Back there first."}
        _ssh_wait["pending"] = {
            "offer_id": offer_id,
            "key": line,
            "comment": comment,
            "fingerprint": fp,
            "sender": sender,
        }
        _ssh_offers[offer_id] = {
            "status": "waiting",
            "message": "Press OK on the TV to add it.",
            "comment": comment,
            "fingerprint": fp,
            "until": _ssh_wait["expires"] + SSH_OFFER_KEEP,
        }
    log.info("ssh key offered from %s (%s %s)", sender or "unknown", comment or "unnamed", fp)
    events.publish(
        "ssh.key_offer",
        {
            "session": session,
            "offer_id": offer_id,
            "comment": comment,
            "fingerprint": fp,
            "will_disable_older": will_disable_older,
        },
    )
    who = f"{comment} " if comment else ""
    return {
        "ok": True,
        "code": 202,
        "offer_id": offer_id,
        "comment": comment,
        "fingerprint": fp,
        "message": f"Sent {who}({fp}). Confirm on the TV.",
    }


@method("ssh.receive_decide")
@_user_errors
def ssh_receive_decide(accept: bool, session: str = "", offer_id: str = "") -> dict[str, Any]:
    """Confirm or decline the pending SSH key shown on the TV."""
    global _ssh_wait, _ssh_timer
    now = time.monotonic()
    with _ssh_lock:
        _prune_ssh_state(now)
        if not _ssh_wait or (session and _ssh_wait["session"] != session):
            raise UserError("No key is waiting anymore.")
        pend = _ssh_wait.get("pending")
        if not pend or (offer_id and pend["offer_id"] != offer_id):
            raise UserError("No key is waiting anymore.")
        _ssh_wait = None
        if _ssh_timer:
            _ssh_timer.cancel()
            _ssh_timer = None
    oid = pend["offer_id"]
    if accept:
        before = ssh_status()["older_off"]
        n = add_ssh_keys([pend["key"]])
        st = ssh_status()
        note = _ssh_note(n, before, st, single=True)
        with _ssh_lock:
            _ssh_offers[oid] = {
                "status": "added",
                "message": note,
                "comment": pend["comment"],
                "fingerprint": pend["fingerprint"],
                "until": time.monotonic() + SSH_OFFER_KEEP,
            }
        return {"accepted": True, "added": n, "note": note, **st}
    with _ssh_lock:
        _ssh_offers[oid] = {
            "status": "declined",
            "message": "Turned down on the TV.",
            "comment": pend["comment"],
            "fingerprint": pend["fingerprint"],
            "until": time.monotonic() + SSH_OFFER_KEEP,
        }
    return {"accepted": False, "added": 0, "note": "Key turned down.", **ssh_status()}


@method("ssh.remove_keys")
@_user_errors
def ssh_remove_keys() -> dict[str, Any]:
    f = _authorized_keys()
    if f.exists():
        f.write_text("")
    return ssh_status()


# ------------------------------------------------------------------ phone page
@method("phone.pairing", write=False)
def phone_pairing() -> dict[str, Any]:
    """URL for the QR code. Read-only callers get it only when they may write too (the
    server checks write access for this method below)."""
    token = secrets.ensure_token()
    s = settings.load()
    base, _ = _phone_bases(s)
    return {"url": f"{base}/#t={token}", "base": base, "code": secrets.pair_code(token)}


METHODS["phone.pairing"].write = True  # the token is a credential


@method("phone.rotate")
def phone_rotate() -> dict[str, Any]:
    secrets.clear("phone.token")
    secrets.ensure_token()
    events.publish("phone.rotated")
    return phone_pairing()


# ------------------------------------------------------------------ system
@method("system.info", write=False)
def system_info() -> dict[str, Any]:
    def read(p, default=""):
        try:
            return (paths.root() / p.lstrip("/")).read_text().strip("\x00\n ")
        except OSError:
            return default

    osr = dict(line.split("=", 1) for line in read("/etc/os-release").splitlines() if "=" in line)
    temp = read("/sys/class/thermal/thermal_zone0/temp")
    mem = dict(line.split(":", 1) for line in read("/proc/meminfo").splitlines() if ":" in line)
    st = os.statvfs(str(paths.root()))
    return {
        "version": __version__,
        "os": osr.get("PRETTY_NAME", "").strip('"'),
        "model": read("/proc/device-tree/model"),
        "kernel": platform.release(),
        "temp_c": round(int(temp) / 1000, 1) if temp.isdigit() else None,
        "mem_total_mb": int(mem.get("MemTotal", "0 kB").split()[0]) // 1024,
        "mem_free_mb": int(mem.get("MemAvailable", "0 kB").split()[0]) // 1024,
        "disk_total_gb": round(st.f_blocks * st.f_frsize / 1e9, 1),
        "disk_free_gb": round(st.f_bavail * st.f_frsize / 1e9, 1),
        "throttled": out(["vcgencmd", "get_throttled"], check=False).split("=")[-1] or None,
        "uptime_s": float(read("/proc/uptime", "0 0").split()[0]),
    }


@method("system.perf", write=False)
def system_perf() -> dict[str, Any]:
    """Processor and graphics load since the last call, the fan, the clock, the busiest apps."""
    from couchbox import perf

    return dict(perf.sample(), temp_c=system_info()["temp_c"])


@method("system.doctor", write=False)
def system_doctor() -> dict[str, Any]:
    from couchbox import doctor

    return doctor.run()


@method("system.reboot")
def system_reboot() -> dict[str, Any]:
    threading.Timer(2, lambda: sh(["systemctl", "reboot"], check=False)).start()
    return {"rebooting": True}


@method("system.restart_ui")
def system_restart_ui() -> dict[str, Any]:
    home.restart_plasmashell()
    return {"restarted": True}


@method("system.factory_reset")
@_user_errors
def system_factory_reset(keep_wifi: bool = True, confirm: str = "") -> dict[str, Any]:
    if confirm != "RESET":
        raise UserError("Confirm with RESET.")
    for f in [paths.settings_file()]:
        f.unlink(missing_ok=True)
    for n in secrets.names():
        secrets.clear(n)
    (paths.state() / "state/setup.json").unlink(missing_ok=True)
    tvdata = home.tv_home() / ".local/share/couchbox"
    sh(["rm", "-rf", str(tvdata)], check=False)
    if not keep_wifi:
        for line in out(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], check=False).splitlines():
            f = _nm_fields(line)
            if len(f) >= 2 and f[1] == "802-11-wireless":
                sh(["nmcli", "connection", "delete", "id", f[0]], check=False)
    settings.write_env()
    threading.Timer(2, lambda: sh(["systemctl", "reboot"], check=False)).start()
    return {"reset": True}


# ------------------------------------------------------------------ first-boot setup
def _setup_file():
    return paths.state() / "state/setup.json"


@method("setup.state", write=False)
def setup_state() -> dict[str, Any]:
    try:
        return json.loads(_setup_file().read_text())
    except (OSError, ValueError):
        return {"done": False, "step": 0, "completed": []}


@method("setup.save")
def setup_save(step: int, completed: list[str] | None = None, done: bool = False) -> dict[str, Any]:
    st = {"done": bool(done), "step": int(step), "completed": completed or [], "time": time.time()}
    f = _setup_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(st) + "\n")
    if done:
        api_setup.hotspot_stop()
        events.publish("setup.done")
        # the apps waited while setup ran from a USB stick or SD card (install_disk.downloads_held)
        sh(["systemctl", "start", "--no-block", "couchbox-apps.service"], check=False)
    return st


# ------------------------------------------------------------------ the rest lives in modules
from . import (  # noqa: E402,F401
    api_assistant,
    api_backup,
    api_display,
    api_encryption,
    api_extra,
    api_moments,
    api_notifications,
    api_remote,
    api_setup,
    api_updates,
    api_weather,
    api_ytmoments,
)
