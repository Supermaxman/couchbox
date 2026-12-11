"""Immich (self-hosted photo and video library) for the couchbox TV app: Memories, Recent photos
and videos, and fullscreen slideshows.

  sign-in    Read-only device-scoped API key only (strictly fail-closed).
             Primary path (when passwordLogin is enabled): email + password via POST /api/auth/login
             immediately mints a dedicated read-only API key ("Couchbox TV (<hostname>)") via
             POST /api/api-keys scoped to the exact 5 read-only permissions (asset.read,
             timeline.read, asset.view, memory.read, user.read), verifies the minted key's scopes
             via GET /api/api-keys/me, and IMMEDIATELY revokes the temporary login session via
             POST /api/auth/logout. Neither password nor full session token is ever written to disk.
             If minting the scoped key is unavailable or disallowed, the temporary session is
             logged out, nothing is persisted, and the user is guided to provide a read-only API key.
             Secondary path (OAuth-only servers or user choice): paste a pre-created read-only API
             key; verified via GET /api/api-keys/me and refused if it grants any extra/write/admin
             permission or lacks any required read scope.
             Persisted at ~/.local/share/couchbox-immich/session.json (dir 0700, file 0600), bound
             to media.immich.url so changing the server invalidates the old session.
  relay      Ephemeral HTTP server on 127.0.0.1 behind a random 16-byte URL-safe path token, which
             QML (images) and mpv (video) use instead of Immich directly so neither sees the key:
               <relay>/thumb/<uuid>     GET /api/assets/<uuid>/thumbnail?size=thumbnail
               <relay>/preview/<uuid>   GET /api/assets/<uuid>/thumbnail?size=preview (1440px)
               <relay>/video/<uuid>     GET /api/assets/<uuid>/video/playback (Range passthrough)
             GET-only (405 otherwise); strict UUID validation (400 otherwise); bad token -> 404.
  privacy    Timeline requests always filter visibility=timeline&isTrashed=false, and client-side
             normalization also drops any trashed or non-timeline asset so locked, archived, and
             hidden items never appear on a living-room TV.

Demo mode (tests, screenshots) serves a deterministic fictional scenic library with zero network.
"""

import datetime
import http.server
import json
import os
import re
import secrets
import socket
import socketserver
import threading
import time

import requests

TIMEOUT = (8, 30)
READ_PERMISSIONS = (
    "asset.read",
    "timeline.read",
    "asset.view",
    "memory.read",
    "user.read",
)
ALLOWED_PERMISSIONS = frozenset(READ_PERMISSIONS)
REQUIRED_PERMISSIONS = frozenset(READ_PERMISSIONS)
SLIDESHOW_INTERVALS = (5, 8, 15, 30)
DEFAULT_PREFS = {"slideshowSeconds": 8, "showInfo": True}

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_DEMO_ID_RE = re.compile(r"^demo-[a-z0-9-]+$")
_HOST_CLEAN_RE = re.compile(r"[^A-Za-z0-9._-]+")


class SignInNeeded(Exception):
    pass


def validate_permissions(perms) -> list[str]:
    """Fail closed unless perms grants exactly the 5 required read-only scopes (no write, delete,
    download, admin, locked, or wildcard permissions, and no missing read scopes)."""
    if not isinstance(perms, list) or not all(isinstance(p, str) for p in perms):
        raise RuntimeError("Immich did not report the API key's permissions.")
    granted = set(perms)
    extra = sorted(granted - ALLOWED_PERMISSIONS)
    if extra:
        raise RuntimeError(
            f"Refused API key with extra permissions ({', '.join(extra)}). Use a read-only key with only: {', '.join(READ_PERMISSIONS)}."
        )
    missing = sorted(REQUIRED_PERMISSIONS - granted)
    if missing:
        raise RuntimeError(
            f"This API key is missing read permissions ({', '.join(missing)}). "
            f"Required read-only permissions: {', '.join(READ_PERMISSIONS)}."
        )
    return list(READ_PERMISSIONS)


def device_key_name(hostname: str = "") -> str:
    """Human-readable label for Immich's Account Settings -> API Keys list."""
    raw = hostname
    if not raw:
        try:
            from couchbox import settings

            raw = settings.get("network.hostname") or ""
        except Exception:  # noqa: BLE001
            raw = ""
    if not raw:
        try:
            raw = socket.gethostname() or ""
        except OSError:
            raw = ""
    clean = _HOST_CLEAN_RE.sub("", raw.strip())[:32] or "couchbox"
    return f"Couchbox TV ({clean})"


def parse_duration_ms(value) -> int:
    """Parse either an integer millisecond duration (time-bucket API) or Immich's 'H:MM:SS.fff'
    string (AssetResponseDto inside memories) into whole milliseconds."""
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return max(0, int(round(value)))
    if isinstance(value, str):
        s = value.strip()
        if not s or s == "0:00:00.00000":
            return 0
        parts = s.split(":")
        try:
            if len(parts) == 3:
                h, m, sec = int(parts[0]), int(parts[1]), float(parts[2])
                return max(0, int(round((h * 3600 + m * 60 + sec) * 1000)))
            if len(parts) == 2:
                m, sec = int(parts[0]), float(parts[1])
                return max(0, int(round((m * 60 + sec) * 1000)))
            return max(0, int(round(float(s) * 1000)))
        except ValueError:
            return 0
    return 0


def format_duration(ms: int) -> str:
    """18400 -> '0:18', 3661000 -> '1:01:01', 0 -> ''."""
    if not ms or ms < 500:
        return ""
    total = max(1, int(round(ms / 1000)))
    h, rem = divmod(total, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def _parse_local_dt(iso_str: str, offset_hours=None) -> datetime.datetime | None:
    """Turn Immich's ISO timestamp (+ optional photographer localOffsetHours) into a naive local
    datetime for display so raw UTC strings never reach the UI."""
    if not iso_str or not isinstance(iso_str, str):
        return None
    s = iso_str.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    if offset_hours is not None:
        try:
            off = datetime.timezone(datetime.timedelta(hours=float(offset_hours)))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.UTC)
            return dt.astimezone(off).replace(tzinfo=None)
        except (TypeError, ValueError, OverflowError):
            pass
    if dt.tzinfo is not None:
        return dt.astimezone().replace(tzinfo=None)
    return dt


def format_date_parts(iso_str: str, offset_hours=None) -> dict[str, str]:
    """Human-readable date pieces from an Immich timestamp."""
    dt = _parse_local_dt(iso_str, offset_hours)
    if dt is None:
        return {"shortDate": "", "dateLabel": "", "timeLabel": "", "monthLabel": ""}
    hour12 = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    return {
        "shortDate": f"{dt.strftime('%b')} {dt.day}",
        "dateLabel": f"{dt.strftime('%b')} {dt.day}, {dt.year}",
        "timeLabel": f"{hour12}:{dt.minute:02d} {ampm}",
        "monthLabel": dt.strftime("%B %Y"),
    }


def format_bucket_label(bucket_str: str) -> str:
    """'2026-12-01' or '2026-12-01T00:00:00.000Z' -> 'December 2026'."""
    try:
        d = datetime.date.fromisoformat(str(bucket_str)[:10])
        return d.strftime("%B %Y")
    except ValueError:
        return str(bucket_str)[:7]


def _location_text(city: str | None, state: str | None = None, country: str | None = None) -> str:
    parts = [p.strip() for p in (city, state, country) if isinstance(p, str) and p.strip()]
    # keep concise: City, State or City, Country (at most 2 parts)
    if len(parts) >= 2:
        return f"{parts[0]}, {parts[1]}"
    return parts[0] if parts else ""


def _is_timeline_visible(visibility, is_trashed) -> bool:
    """Defense-in-depth visibility check: drop trashed, locked, archived, or hidden assets."""
    if is_trashed:
        return False
    if visibility is not None and str(visibility).lower() != "timeline":
        return False
    return True


def _is_valid_asset_id(asset_id: str, demo: bool = False) -> bool:
    if not isinstance(asset_id, str):
        return False
    if demo and _DEMO_ID_RE.fullmatch(asset_id):
        return True
    return bool(_UUID_RE.fullmatch(asset_id))


def _atomic_write_json(path: str, data: dict, mode: int = 0o600) -> None:
    tmp = f"{path}.tmp.{os.getpid()}.{threading.get_ident()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
            f.flush()
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class Immich:
    def __init__(self, url: str = "", demo: bool = False, demo_mode: str = "", on_expired=None):
        self.on_expired = on_expired
        self.demo = demo
        self.demo_mode = demo_mode  # "" | "empty-memories" | "empty-recent" | "offline"
        self._demo_signed_out = False
        self.dir = os.path.expanduser("~/.local/share/couchbox-immich")
        if not demo:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            try:
                os.chmod(self.dir, 0o700)
            except OSError:
                pass
        self.url = (url or "").rstrip("/")
        self.auth: dict = {}
        if not demo:
            self._load_session()
        self.prefs = dict(DEFAULT_PREFS)
        if not demo:
            self._load_prefs()
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "couchbox-immich"
        self.lock = threading.Lock()
        self.relay: Relay | None = None
        self._buckets_cache: list[dict] | None = None

    # ------------------------------------------------------------------ session & prefs
    @property
    def session_file(self) -> str:
        return os.path.join(self.dir, "session.json")

    @property
    def prefs_file(self) -> str:
        return os.path.join(self.dir, "prefs.json")

    def _load_session(self) -> None:
        try:
            with open(self.session_file) as f:
                raw = json.load(f)
        except (OSError, ValueError):
            self.auth = {}
            return
        if not isinstance(raw, dict):
            self.auth = {}
            return
        # Bound to configured server URL; refuse anything that isn't a strictly read-only API key
        if raw.get("url") != self.url or raw.get("kind") != "api_key" or not raw.get("key"):
            self.auth = {}
            return
        try:
            validate_permissions(raw.get("permissions"))
        except RuntimeError:
            self.auth = {}
            return
        self.auth = raw

    def _save_session(self, auth: dict) -> None:
        with self.lock:
            _atomic_write_json(self.session_file, auth, mode=0o600)
            self.auth = auth
            self._buckets_cache = None

    def _load_prefs(self) -> None:
        try:
            with open(self.prefs_file) as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            sec = raw.get("slideshowSeconds")
            if sec in SLIDESHOW_INTERVALS:
                self.prefs["slideshowSeconds"] = sec
            if isinstance(raw.get("showInfo"), bool):
                self.prefs["showInfo"] = raw["showInfo"]

    def get_prefs(self) -> dict:
        return dict(self.prefs)

    def set_prefs(self, changes: dict) -> dict:
        if not isinstance(changes, dict):
            return self.get_prefs()
        if "slideshowSeconds" in changes and changes["slideshowSeconds"] in SLIDESHOW_INTERVALS:
            self.prefs["slideshowSeconds"] = int(changes["slideshowSeconds"])
        if "showInfo" in changes and isinstance(changes["showInfo"], bool):
            self.prefs["showInfo"] = changes["showInfo"]
        if not self.demo:
            try:
                _atomic_write_json(self.prefs_file, self.prefs, mode=0o600)
            except OSError:
                pass
        return self.get_prefs()

    @property
    def signed_in(self) -> bool:
        if self.demo:
            return not self._demo_signed_out
        return self.auth.get("kind") == "api_key" and bool(self.auth.get("key"))

    def status(self) -> dict:
        return {
            "configured": bool(self.url) or self.demo,
            "url": self.url or ("https://photos.example.ts.net" if self.demo else ""),
            "signedIn": self.signed_in,
            "user": "Alex" if self.demo else self.auth.get("user", ""),
            "keyName": "Couchbox TV (couchbox)" if self.demo else self.auth.get("keyName", device_key_name()),
            "readOnly": True,
            "requiredPermissions": list(READ_PERMISSIONS),
        }

    def probe(self) -> dict:
        """Public server check (/api/server/version, /api/server/features); no credentials needed."""
        if self.demo:
            if self.demo_mode == "offline":
                return {
                    "reachable": False,
                    "version": "",
                    "passwordLogin": True,
                    "oauth": False,
                    "error": "Can't reach Immich right now.",
                }
            return {
                "reachable": True,
                "version": "3.4.2",
                "passwordLogin": True,
                "oauth": False,
                "error": "",
            }
        if not self.url:
            return {"reachable": False, "version": "", "passwordLogin": True, "oauth": False, "error": ""}
        version = ""
        try:
            rv = self.s.get(f"{self.url}/api/server/version", timeout=TIMEOUT)
            if rv.ok:
                v = rv.json()
                version = f"{v.get('major', 0)}.{v.get('minor', 0)}.{v.get('patch', 0)}"
            rf = self.s.get(f"{self.url}/api/server/features", timeout=TIMEOUT)
            if not rf.ok:
                return {
                    "reachable": False,
                    "version": version,
                    "passwordLogin": True,
                    "oauth": False,
                    "error": f"Immich answered {rf.status_code}.",
                }
            feat = rf.json()
            return {
                "reachable": True,
                "version": version,
                "passwordLogin": bool(feat.get("passwordLogin", True)),
                "oauth": bool(feat.get("oauth", False)),
                "error": "",
            }
        except (requests.RequestException, ValueError):
            return {
                "reachable": False,
                "version": version,
                "passwordLogin": True,
                "oauth": False,
                "error": f"Can't reach Immich at {self.url}.",
            }

    def _logout_session(self, access_token: str) -> None:
        try:
            response = requests.post(
                f"{self.url}/api/auth/logout",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=TIMEOUT,
                allow_redirects=False,
            )
        except requests.RequestException as err:
            raise RuntimeError("Couldn't confirm sign-out of the temporary Immich session. Check your Immich account sessions.") from err
        if not 200 <= response.status_code < 300 and response.status_code != 401:
            raise RuntimeError("Couldn't confirm sign-out of the temporary Immich session. Check your Immich account sessions.")

    def _verify_api_key(self, api_key: str) -> tuple[dict, dict]:
        """Verify an API key with GET /api/api-keys/me (fail-closed permissions) and /api/users/me."""
        hdr = {"x-api-key": api_key}
        try:
            rk = self.s.get(f"{self.url}/api/api-keys/me", headers=hdr, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as err:
            raise RuntimeError(f"Can't reach Immich at {self.url}.") from err
        if rk.status_code == 401:
            raise RuntimeError("That API key didn't work.")
        if rk.status_code in (403, 404):
            raise RuntimeError("This Immich server couldn't verify the API key's permissions.")
        if not 200 <= rk.status_code < 300:
            raise RuntimeError(f"Immich said {rk.status_code}.")
        try:
            key_info = rk.json()
        except ValueError as err:
            raise RuntimeError("Immich returned an unexpected API key response.") from err
        validate_permissions(key_info.get("permissions"))

        try:
            ru = self.s.get(f"{self.url}/api/users/me", headers=hdr, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as err:
            raise RuntimeError(f"Can't reach Immich at {self.url}.") from err
        if ru.status_code == 401:
            raise RuntimeError("That API key didn't work.")
        if ru.status_code == 403:
            raise RuntimeError(
                f"This API key is missing read permissions (user.read). Required read-only permissions: {', '.join(READ_PERMISSIONS)}."
            )
        if not 200 <= ru.status_code < 300:
            raise RuntimeError(f"Immich said {ru.status_code}.")
        try:
            user_info = ru.json()
        except ValueError:
            user_info = {}
        return key_info, user_info

    def login(self, email: str, password: str) -> dict:
        """Sign in with email + password, immediately mint a strictly read-only named API key,
        verify its scopes, and immediately log out the temporary full session. Fail closed if
        scoped key creation is unavailable or returns unexpected permissions: nothing is persisted."""
        if self.demo:
            self._demo_signed_out = False
            return self.status()
        if not self.url:
            raise RuntimeError("Set the Immich server in Settings → Apps first.")
        email = (email or "").strip()
        if not email or not password:
            raise RuntimeError("Enter your email and password first.")
        try:
            # Immich also sends a login cookie, which takes precedence over an API key.
            # Keep the password exchange out of the long-lived read-only HTTP session.
            r = requests.post(
                f"{self.url}/api/auth/login",
                json={"email": email, "password": password},
                timeout=TIMEOUT,
                allow_redirects=False,
            )
        except requests.RequestException as err:
            raise RuntimeError(f"Can't reach Immich at {self.url}.") from err
        if r.status_code in (400, 401):
            raise RuntimeError("That email and password didn't work.")
        if r.status_code == 429:
            raise RuntimeError("Too many tries: Immich wants a minute's rest.")
        if not 200 <= r.status_code < 300:
            raise RuntimeError(f"Immich said {r.status_code}.")
        try:
            login_data = r.json()
        except ValueError as err:
            raise RuntimeError("Immich returned an unexpected sign-in response.") from err
        access_token = login_data.get("accessToken") or ""
        if not access_token:
            raise RuntimeError("Immich didn't return a sign-in token.")

        key_name = device_key_name()
        try:
            try:
                rk = requests.post(
                    f"{self.url}/api/api-keys",
                    headers={"Authorization": f"Bearer {access_token}"},
                    json={"name": key_name, "permissions": list(READ_PERMISSIONS)},
                    timeout=TIMEOUT,
                    allow_redirects=False,
                )
            except requests.RequestException as err:
                raise RuntimeError(f"Can't reach Immich at {self.url}.") from err
            if not 200 <= rk.status_code < 300:
                raise RuntimeError(
                    "Couldn't create a read-only device key on this Immich server. "
                    "Sign in with a read-only API key instead (permissions: "
                    f"{', '.join(READ_PERMISSIONS)})."
                )
            try:
                created = rk.json()
            except ValueError as err:
                raise RuntimeError("Immich returned an unexpected API key response.") from err
            secret = created.get("secret") or ""
            if not secret:
                raise RuntimeError("Immich didn't return a secret for the read-only device key.")
            validate_permissions(created.get("permissions"))
        finally:
            self._logout_session(access_token)

        key_info, user_info = self._verify_api_key(secret)
        display_user = (
            user_info.get("name") or login_data.get("name") or user_info.get("email") or login_data.get("userEmail") or email
        ).strip()
        auth = {
            "url": self.url,
            "kind": "api_key",
            "key": secret,
            "keyId": key_info.get("id") or created.get("id") or "",
            "keyName": key_info.get("name") or key_name,
            "user": display_user,
            "email": user_info.get("email") or login_data.get("userEmail") or email,
            "permissions": list(READ_PERMISSIONS),
            "t": time.time(),
        }
        self._save_session(auth)
        return self.status()

    def login_api_key(self, api_key: str) -> dict:
        """Sign in with a pre-created read-only API key (OAuth-only servers or user preference).
        Refuses overprivileged or under-scoped keys without writing anything to disk."""
        if self.demo:
            self._demo_signed_out = False
            return self.status()
        if not self.url:
            raise RuntimeError("Set the Immich server in Settings → Apps first.")
        key = (api_key or "").strip()
        if not key:
            raise RuntimeError("Enter a read-only API key first.")
        key_info, user_info = self._verify_api_key(key)
        display_user = (user_info.get("name") or user_info.get("email") or "Immich").strip()
        auth = {
            "url": self.url,
            "kind": "api_key",
            "key": key,
            "keyId": key_info.get("id") or "",
            "keyName": key_info.get("name") or "API key",
            "user": display_user,
            "email": user_info.get("email") or "",
            "permissions": list(READ_PERMISSIONS),
            "t": time.time(),
        }
        self._save_session(auth)
        return self.status()

    def sign_out(self, expected_auth: dict | None = None) -> dict:
        """Forget local credentials immediately and return status + server-side revocation hint."""
        with self.lock:
            if expected_auth is not None and expected_auth is not self.auth:
                return self.status()
            key_name = self.auth.get("keyName") or device_key_name()
            self.auth = {}
            self._buckets_cache = None
            if self.relay:
                self.relay.secret = secrets.token_urlsafe(16)
            if self.demo:
                self._demo_signed_out = True
            else:
                try:
                    os.remove(self.session_file)
                except FileNotFoundError:
                    pass
        st = self.status()
        st["revokedHint"] = (
            f"Signed out. To remove this device's read-only key from your server too, "
            f"delete “{key_name}” in Immich → Account Settings → API Keys."
        )
        return st

    # ------------------------------------------------------------------ authenticated HTTP
    def request(self, method: str, path: str, stream: bool = False, auth: dict | None = None, **kw):
        """Authenticated read-only request to Immich. 401/403 wipes local session and raises SignInNeeded."""
        if method != "GET":
            raise RuntimeError("Immich TV viewer is read-only.")
        if not self.url:
            raise SignInNeeded("Set the Immich server in Settings → Apps.")
        if auth is None:
            auth = self.auth
        key = auth.get("key")
        if auth is not self.auth or auth.get("kind") != "api_key" or not key:
            raise SignInNeeded("Sign in to Immich.")
        headers = dict(kw.pop("headers", None) or {})
        headers["x-api-key"] = key
        try:
            r = self.s.request(
                "GET",
                f"{self.url}{path}",
                headers=headers,
                stream=stream,
                allow_redirects=False,
                timeout=kw.pop("timeout", TIMEOUT),
                **kw,
            )
        except requests.RequestException as err:
            raise RuntimeError("Can't reach Immich right now.") from err
        if auth is not self.auth:
            r.close()
            raise SignInNeeded("This Immich session has ended.")
        if r.is_redirect:
            r.close()
            raise RuntimeError("Set the final Immich server address in Settings.")
        if r.status_code == 401:
            r.close()
            self.sign_out(expected_auth=auth)
            message = "Your Immich sign-in expired or was revoked. Sign in again."
        elif r.status_code == 403:
            r.close()
            self.sign_out(expected_auth=auth)
            message = "This Immich key doesn't have permission to view photos and memories. Sign in again."
        else:
            return r
        if self.on_expired and not self.signed_in:
            self.on_expired(message)
        raise SignInNeeded(message)

    def get_json(self, path: str, **params):
        r = self.request("GET", path, params=params or None)
        if not r.ok:
            code = r.status_code
            r.close()
            raise RuntimeError(f"Immich returned an error ({code}).")
        try:
            return r.json()
        except ValueError as err:
            raise RuntimeError("Immich returned something unexpected.") from err

    # ------------------------------------------------------------------ normalization
    def _asset_urls(self, asset_id: str, is_video: bool) -> dict[str, str]:
        return {
            "thumb": self.relay_url(f"thumb/{asset_id}"),
            "preview": self.relay_url(f"preview/{asset_id}"),
            "video": self.relay_url(f"video/{asset_id}") if is_video else "",
        }

    def _normalize_memory_asset(self, a: dict) -> dict | None:
        if not isinstance(a, dict) or not a.get("id"):
            return None
        if not _is_timeline_visible(a.get("visibility"), a.get("isTrashed")):
            return None
        aid = str(a["id"])
        kind = "video" if str(a.get("type", "IMAGE")).upper() == "VIDEO" else "image"
        iso = a.get("localDateTime") or a.get("fileCreatedAt") or a.get("createdAt") or ""
        # localDateTime from Immich is already in capture-local time (strip Z so it isn't shifted)
        if a.get("localDateTime") and isinstance(iso, str) and iso.endswith("Z"):
            iso = iso[:-1]
        parts = format_date_parts(iso)
        exif = a.get("exifInfo") or {}
        loc = _location_text(exif.get("city"), exif.get("state"), exif.get("country"))
        dur_ms = parse_duration_ms(a.get("duration")) if kind == "video" else 0
        w = exif.get("exifImageWidth") or 0
        h = exif.get("exifImageHeight") or 0
        ratio = round(w / h, 3) if w and h else 1.5
        return {
            "id": aid,
            "kind": kind,
            "shortDate": parts["shortDate"],
            "dateLabel": parts["dateLabel"],
            "timeLabel": parts["timeLabel"],
            "monthLabel": parts["monthLabel"],
            "location": loc,
            "durationMs": dur_ms,
            "durationLabel": format_duration(dur_ms),
            "ratio": ratio,
            **self._asset_urls(aid, kind == "video"),
        }

    def _normalize_memory(self, m: dict, today: bool, now_year: int) -> dict | None:
        assets = [x for x in (self._normalize_memory_asset(a) for a in (m.get("assets") or [])) if x]
        if not assets:
            return None
        mtype = m.get("type") or "on_this_day"
        data = m.get("data") or {}
        year = data.get("year")
        if mtype == "birthday":
            person = (data.get("personName") or "").strip()
            title = f"{person}'s birthday" if person else "Birthday"
        elif isinstance(year, int) and 1900 <= year <= now_year:
            diff = now_year - year
            title = "1 year ago" if diff == 1 else f"{diff} years ago" if diff > 1 else str(year)
        else:
            title = (m.get("title") or "Memory").strip()
        first = assets[0]
        sub_parts = [p for p in (first["dateLabel"], first["location"]) if p]
        return {
            "id": str(m["id"]),
            "type": mtype,
            "title": title,
            "subtitle": "  ·  ".join(sub_parts),
            "today": today,
            "count": len(assets),
            "cover": first["thumb"],
            "assets": assets,
        }

    def _parse_bucket_assets(self, raw) -> list[dict]:
        """Parse Immich v3.4.2 columnar TimeBucketAssetResponseDto (or legacy list of dicts),
        enforcing timeline-only & non-trashed visibility client-side too."""
        out: list[dict] = []
        if isinstance(raw, list):
            for a in raw:
                item = self._normalize_memory_asset(a)
                if item:
                    out.append(item)
            return out
        if not isinstance(raw, dict):
            return out
        ids = raw.get("id") or []
        is_image = raw.get("isImage") or []
        ratios = raw.get("ratio") or []
        created = raw.get("fileCreatedAt") or raw.get("createdAt") or []
        offsets = raw.get("localOffsetHours") or []
        durations = raw.get("duration") or []
        visibilities = raw.get("visibility") or []
        trashed = raw.get("isTrashed") or []
        cities = raw.get("city") or []
        countries = raw.get("country") or []

        for i, aid in enumerate(ids):
            vis = visibilities[i] if i < len(visibilities) else None
            tr = trashed[i] if i < len(trashed) else False
            if not _is_timeline_visible(vis, tr):
                continue
            img_flag = is_image[i] if i < len(is_image) else True
            kind = "image" if img_flag else "video"
            iso = created[i] if i < len(created) else ""
            off = offsets[i] if i < len(offsets) else None
            parts = format_date_parts(iso, off)
            city = cities[i] if i < len(cities) else None
            country = countries[i] if i < len(countries) else None
            dur_ms = parse_duration_ms(durations[i] if i < len(durations) else 0) if kind == "video" else 0
            ratio = float(ratios[i]) if i < len(ratios) and ratios[i] else 1.5
            out.append(
                {
                    "id": str(aid),
                    "kind": kind,
                    "shortDate": parts["shortDate"],
                    "dateLabel": parts["dateLabel"],
                    "timeLabel": parts["timeLabel"],
                    "monthLabel": parts["monthLabel"],
                    "location": _location_text(city, None, country),
                    "durationMs": dur_ms,
                    "durationLabel": format_duration(dur_ms),
                    "ratio": round(ratio, 3),
                    **self._asset_urls(str(aid), kind == "video"),
                }
            )
        return out

    # ------------------------------------------------------------------ data
    def memories(self) -> dict:
        """Today's active Memories first, plus recent past Memories when today has few/none."""
        if self.demo:
            if self.demo_mode == "offline":
                raise RuntimeError("Can't reach Immich right now.")
            if self.demo_mode == "empty-memories":
                return {"items": [], "todayCount": 0}
            return self._demo_memories()

        today_str = time.strftime("%Y-%m-%d")
        now_year = int(today_str[:4])
        today_raw = self.get_json("/api/memories", **{"for": today_str, "order": "desc"})
        items: list[dict] = []
        seen: set[str] = set()
        today_count = 0
        for m in today_raw if isinstance(today_raw, list) else []:
            norm = self._normalize_memory(m, today=True, now_year=now_year)
            if norm and norm["id"] not in seen:
                seen.add(norm["id"])
                items.append(norm)
                today_count += 1
        # Supplement with recent past memories so the TV is rewarding even on days without "On this day"
        if len(items) < 12:
            past_raw = self.get_json("/api/memories", isUpcoming="false", order="desc", size=24)
            for m in past_raw if isinstance(past_raw, list) else []:
                norm = self._normalize_memory(m, today=False, now_year=now_year)
                if norm and norm["id"] not in seen:
                    seen.add(norm["id"])
                    items.append(norm)
                    if len(items) >= 24:
                        break
        return {"items": items, "todayCount": today_count}

    def buckets(self, refresh: bool = False) -> list[dict]:
        """Timeline time-buckets (newest first), strictly timeline-visible and non-trashed."""
        if self.demo:
            if self.demo_mode == "offline":
                raise RuntimeError("Can't reach Immich right now.")
            if self.demo_mode == "empty-recent":
                return []
            return [{"timeBucket": "2026-12-01", "count": 12, "label": "December 2026"}]
        if self._buckets_cache is not None and not refresh:
            return self._buckets_cache
        auth = self.auth
        raw = self.get_json("/api/timeline/buckets", visibility="timeline", isTrashed="false", order="desc")
        out = []
        for b in raw if isinstance(raw, list) else []:
            tb = b.get("timeBucket")
            if tb:
                out.append({"timeBucket": str(tb), "count": int(b.get("count") or 0), "label": format_bucket_label(str(tb))})
        with self.lock:
            if self.auth is not auth:
                raise SignInNeeded("This Immich session has ended.")
            self._buckets_cache = out
        return out

    def recent(self, bucket_index: int = 0, min_items: int = 48, refresh: bool = False) -> dict:
        """Load the next batch of Recent photos & videos starting at bucket_index."""
        if self.demo:
            if self.demo_mode == "offline":
                raise RuntimeError("Can't reach Immich right now.")
            if self.demo_mode == "empty-recent":
                return {"items": [], "nextBucket": 0, "hasMore": False, "total": 0}
            return self._demo_recent()

        bks = self.buckets(refresh=refresh)
        total = sum(b["count"] for b in bks)
        items: list[dict] = []
        idx = max(0, int(bucket_index))
        while idx < len(bks) and len(items) < min_items:
            tb = bks[idx]["timeBucket"]
            raw = self.get_json(
                "/api/timeline/bucket",
                timeBucket=tb,
                visibility="timeline",
                isTrashed="false",
                order="desc",
                withCoordinates="true",
            )
            items.extend(self._parse_bucket_assets(raw))
            idx += 1
        return {
            "items": items,
            "nextBucket": idx,
            "hasMore": idx < len(bks),
            "total": total,
        }

    # ------------------------------------------------------------------ relay
    def relay_url(self, rest: str) -> str:
        with self.lock:
            if self.relay is None:
                self.relay = Relay(self)
            return f"{self.relay.base}/{rest}"

    # ------------------------------------------------------------------ demo data
    def _demo_asset(
        self, aid: str, scene: str, date_label: str, short_date: str, time_label: str, month_label: str, loc: str, dur_ms: int = 0
    ):
        is_video = dur_ms > 0
        return {
            "id": aid,
            "kind": "video" if is_video else "image",
            "shortDate": short_date,
            "dateLabel": date_label,
            "timeLabel": time_label,
            "monthLabel": month_label,
            "location": loc,
            "durationMs": dur_ms,
            "durationLabel": format_duration(dur_ms),
            "ratio": 1.5,
            **self._asset_urls(aid, is_video),
        }

    def _demo_memories(self) -> dict:
        mems = [
            (
                "demo-mem-1",
                "3 years ago",
                "Dec 10, 2023  ·  Pacific Coast",
                True,
                [
                    ("demo-m1-1", "coast", "Dec 10, 2023", "Dec 10", "4:18 PM", "December 2023", "Pacific Coast, California", 0),
                    ("demo-m1-2", "alpine", "Dec 10, 2023", "Dec 10", "5:02 PM", "December 2023", "Cascade Ridge, Washington", 0),
                    ("demo-m1-3", "harbor", "Dec 10, 2023", "Dec 10", "5:40 PM", "December 2023", "Pacific Coast, California", 18000),
                    ("demo-m1-4", "fjord", "Dec 10, 2023", "Dec 10", "6:12 PM", "December 2023", "Headlands, Oregon", 0),
                ],
            ),
            (
                "demo-mem-2",
                "2 years ago",
                "Dec 10, 2024  ·  Alpine Pass",
                True,
                [
                    ("demo-m2-1", "alpine", "Dec 10, 2024", "Dec 10", "3:45 PM", "December 2024", "Alpine Pass, Colorado", 0),
                    ("demo-m2-2", "snow", "Dec 10, 2024", "Dec 10", "4:15 PM", "December 2024", "Alpine Pass, Colorado", 0),
                    ("demo-m2-3", "forest", "Dec 10, 2024", "Dec 10", "4:55 PM", "December 2024", "Pine Valley, Colorado", 0),
                ],
            ),
            (
                "demo-mem-3",
                "1 year ago",
                "Dec 10, 2025  ·  Northern Lake",
                True,
                [
                    ("demo-m3-1", "aurora", "Dec 10, 2025", "Dec 10", "9:20 PM", "December 2025", "Northern Lake, Alaska", 0),
                    ("demo-m3-2", "stars", "Dec 10, 2025", "Dec 10", "10:05 PM", "December 2025", "Northern Lake, Alaska", 0),
                    ("demo-m3-3", "snow", "Dec 10, 2025", "Dec 10", "11:10 PM", "December 2025", "Northern Lake, Alaska", 0),
                ],
            ),
            (
                "demo-mem-4",
                "Autumn Road Trip",
                "Oct 18, 2025  ·  Redwood Canyon",
                False,
                [
                    ("demo-m4-1", "autumn", "Oct 18, 2025", "Oct 18", "2:30 PM", "October 2025", "Redwood Canyon, Oregon", 0),
                    ("demo-m4-2", "canyon", "Oct 18, 2025", "Oct 18", "4:45 PM", "October 2025", "Redwood Canyon, Oregon", 0),
                ],
            ),
        ]
        items = []
        for mid, title, sub, today, raw_assets in mems:
            assets = [self._demo_asset(*a) for a in raw_assets]
            items.append(
                {
                    "id": mid,
                    "type": "on_this_day",
                    "title": title,
                    "subtitle": sub,
                    "today": today,
                    "count": len(assets),
                    "cover": assets[0]["thumb"],
                    "assets": assets,
                }
            )
        return {"items": items, "todayCount": sum(1 for x in items if x["today"])}

    def _demo_recent(self) -> dict:
        rows = [
            ("demo-r-1", "autumn", "Dec 10, 2026", "Dec 10", "4:12 PM", "December 2026", "Maple Ridge, Oregon", 0),
            ("demo-r-2", "desert", "Dec 9, 2026", "Dec 9", "5:30 PM", "December 2026", "Red Rock Mesa, Utah", 18000),
            ("demo-r-3", "fjord", "Dec 8, 2026", "Dec 8", "11:05 AM", "December 2026", "Misty Sound, Washington", 0),
            ("demo-r-4", "meadow", "Dec 7, 2026", "Dec 7", "2:18 PM", "December 2026", "Golden Valley, Montana", 0),
            ("demo-r-5", "snow", "Dec 5, 2026", "Dec 5", "1:40 PM", "December 2026", "Timberline Pass, Colorado", 42000),
            ("demo-r-6", "harbor", "Dec 4, 2026", "Dec 4", "6:08 PM", "December 2026", "Beacon Harbor, Maine", 0),
            ("demo-r-7", "forest", "Dec 2, 2026", "Dec 2", "9:22 AM", "December 2026", "Cedar Trail, Vermont", 0),
            ("demo-r-8", "canyon", "Nov 29, 2026", "Nov 29", "4:55 PM", "November 2026", "Copper Canyon, Arizona", 0),
            ("demo-r-9", "stars", "Nov 26, 2026", "Nov 26", "10:14 PM", "November 2026", "High Desert, Nevada", 0),
            ("demo-r-10", "alpine", "Nov 24, 2026", "Nov 24", "5:10 PM", "November 2026", "Summit Lake, Wyoming", 0),
            ("demo-r-11", "coast", "Nov 21, 2026", "Nov 21", "7:45 AM", "November 2026", "Point Reyes, California", 14000),
            ("demo-r-12", "aurora", "Nov 18, 2026", "Nov 18", "11:30 PM", "November 2026", "Glacier Bay, Alaska", 0),
            ("demo-r-13", "meadow", "Nov 14, 2026", "Nov 14", "3:05 PM", "November 2026", "Skyline Trail, Montana", 0),
            ("demo-r-14", "desert", "Nov 10, 2026", "Nov 10", "5:42 PM", "November 2026", "Painted Mesa, New Mexico", 0),
            ("demo-r-15", "fjord", "Nov 6, 2026", "Nov 6", "10:15 AM", "November 2026", "North Sound, Washington", 27000),
            ("demo-r-16", "forest", "Nov 2, 2026", "Nov 2", "8:50 AM", "November 2026", "Birch Hollow, Maine", 0),
        ]
        items = [self._demo_asset(*r) for r in rows]
        return {"items": items, "nextBucket": 1, "hasMore": False, "total": len(items)}


# ------------------------------------------------------------------ local 127.0.0.1 relay
class _Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        import sys

        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def _send(h, status: int, headers, chunks) -> None:
    h.send_response(status)
    for k in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges", "Cache-Control"):
        if k in headers:
            h.send_header(k, headers[k])
    sized = "Content-Length" in headers
    if not sized:
        h.send_header("Transfer-Encoding", "chunked")
    h.end_headers()
    for chunk in chunks:
        if not chunk:
            continue
        h.wfile.write(chunk if sized else b"%x\r\n%s\r\n" % (len(chunk), chunk))
    if not sized:
        h.wfile.write(b"0\r\n\r\n")


class Relay:
    """127.0.0.1:<port>/<secret>/{thumb|preview|video}/<uuid> -> Immich with x-api-key."""

    def __init__(self, client: Immich):
        self.c = client
        self.secret = secrets.token_urlsafe(16)
        relay = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _method_not_allowed(self):
                self.send_response(405)
                self.send_header("Allow", "GET")
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_POST = _method_not_allowed
            do_PUT = _method_not_allowed
            do_PATCH = _method_not_allowed
            do_DELETE = _method_not_allowed

            def _fail(self, code: int):
                try:
                    self.send_response(code)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                except OSError:
                    pass

            def do_GET(self):
                auth = relay.c.auth
                prefix = f"/{relay.secret}/"
                path_only = self.path.split("?", 1)[0]
                if not path_only.startswith(prefix):
                    self._fail(404)
                    return
                rest = path_only[len(prefix) :]
                parts = rest.split("/")
                if len(parts) != 2 or parts[0] not in ("thumb", "preview", "video"):
                    self._fail(404)
                    return
                kind, asset_id = parts
                if not _is_valid_asset_id(asset_id, demo=relay.c.demo):
                    self._fail(400)
                    return
                try:
                    if relay.c.demo:
                        relay.serve_demo(self, kind, asset_id)
                    else:
                        relay.proxy(self, kind, asset_id, auth)
                except SignInNeeded:
                    self._fail(401)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception:  # noqa: BLE001 - never log credentials or take relay down
                    self._fail(502)

        self.server = _Server(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/{self.secret}"

    def proxy(self, h, kind: str, asset_id: str, auth: dict) -> None:
        if kind == "thumb":
            upstream = f"/api/assets/{asset_id}/thumbnail?size=thumbnail"
        elif kind == "preview":
            upstream = f"/api/assets/{asset_id}/thumbnail?size=preview"
        else:
            upstream = f"/api/assets/{asset_id}/video/playback"
        rng = h.headers.get("Range")
        hdrs = {"Range": rng} if rng and kind == "video" else None
        r = self.c.request("GET", upstream, stream=True, headers=hdrs, auth=auth)
        if kind == "preview" and r.status_code == 404:
            r.close()
            r = self.c.request("GET", f"/api/assets/{asset_id}/thumbnail?size=thumbnail", stream=True, auth=auth)
        with r:

            def chunks():
                for chunk in r.iter_content(64 * 1024):
                    if self.c.auth is not auth:
                        h.close_connection = True
                        return
                    yield chunk

            r.headers["Cache-Control"] = "no-store"
            _send(h, r.status_code, r.headers, chunks())

    def serve_demo(self, h, kind: str, asset_id: str) -> None:
        body = demo_scene_svg(asset_id, full=(kind == "preview"))
        hdrs = {
            "Content-Type": "image/svg+xml",
            "Content-Length": str(len(body)),
            "Cache-Control": "public, max-age=3600",
        }
        _send(h, 200, hdrs, [body])

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


# ------------------------------------------------------------------ deterministic fictional demo SVG art
_SCENES = {
    "coast": ("#18345c", "#4886b0", "#eec69c", "#364860", "#222e3e", "#fff2d0", 0.52, 0.34, True),
    "alpine": ("#1c2248", "#94486c", "#f2985c", "#5f3a5c", "#1a182c", "#ffe4a8", 0.66, 0.32, False),
    "aurora": ("#081024", "#102e44", "#1c8076", "#122634", "#0a1420", "#b8ffe0", 0.45, 0.28, False),
    "autumn": ("#426e9e", "#a6c6de", "#eed4b2", "#a85422", "#5c2a16", "#fff5da", 0.38, 0.36, False),
    "desert": ("#261a40", "#843e60", "#e2804e", "#a85634", "#4c2222", "#ffd492", 0.56, 0.30, False),
    "fjord": ("#364a60", "#8098ac", "#bacad4", "#4c5e72", "#18222e", "#ecf4fa", 0.36, 0.34, True),
    "meadow": ("#2c609e", "#86b8e0", "#f2e0b0", "#6a8444", "#344e22", "#fff6cc", 0.44, 0.38, False),
    "snow": ("#18366c", "#5c92ce", "#c6e0f6", "#4a6286", "#2a3a58", "#fffcee", 0.58, 0.30, False),
    "harbor": ("#121834", "#403a6c", "#ce7672", "#2a2c48", "#161a2e", "#ffd2a6", 0.64, 0.35, True),
    "forest": ("#305258", "#7ea89c", "#d8e2c2", "#385644", "#142820", "#fcf8de", 0.48, 0.36, False),
    "canyon": ("#365688", "#8ea4c0", "#ecac7e", "#a85838", "#52241c", "#ffe4b2", 0.50, 0.32, False),
    "stars": ("#080c1c", "#141e3e", "#263660", "#18223c", "#080c18", "#e8f0ff", 0.34, 0.26, False),
}

_ASSET_SCENE = {
    "demo-m1-1": "coast",
    "demo-m1-2": "alpine",
    "demo-m1-3": "harbor",
    "demo-m1-4": "fjord",
    "demo-m2-1": "alpine",
    "demo-m2-2": "snow",
    "demo-m2-3": "forest",
    "demo-m3-1": "aurora",
    "demo-m3-2": "stars",
    "demo-m3-3": "snow",
    "demo-m4-1": "autumn",
    "demo-m4-2": "canyon",
    "demo-r-1": "autumn",
    "demo-r-2": "desert",
    "demo-r-3": "fjord",
    "demo-r-4": "meadow",
    "demo-r-5": "snow",
    "demo-r-6": "harbor",
    "demo-r-7": "forest",
    "demo-r-8": "canyon",
    "demo-r-9": "stars",
    "demo-r-10": "alpine",
    "demo-r-11": "coast",
    "demo-r-12": "aurora",
    "demo-r-13": "meadow",
    "demo-r-14": "desert",
    "demo-r-15": "fjord",
    "demo-r-16": "forest",
}


def demo_scene_svg(asset_id: str, full: bool = False) -> bytes:
    """Crisp synthetic landscape SVG for --demo mode (zero external deps, zero private media)."""
    name = _ASSET_SCENE.get(asset_id, "alpine")
    sky0, sky1, sky2, hill1, hill2, sun, sx_f, sy_f, water = _SCENES[name]
    w, h = (1280, 720) if full else (480, 320)
    sx, sy = int(w * sx_f), int(h * sy_f)
    sr = int(min(w, h) * 0.055)
    gr = int(min(w, h) * 0.34)
    if water:
        hy = int(h * 0.62)
        extra = (
            f'<rect x="0" y="{hy}" width="{w}" height="{h - hy}" fill="{hill1}" opacity="0.88"/>'
            f'<path d="M0 {h} L0 {int(h * 0.50)} Q{int(w * 0.25)} {int(h * 0.44)} {int(w * 0.52)} {hy + 4} L{int(w * 0.52)} {h} Z" fill="{hill2}"/>'
            f'<path d="M{w} {h} L{w} {int(h * 0.66)} L{int(w * 0.72)} {int(h * 0.76)} L{int(w * 0.58)} {h} Z" fill="{hill2}"/>'
            f'<rect x="{sx - int(w * 0.08)}" y="{hy + 12}" width="{int(w * 0.16)}" height="4" rx="2" fill="{sun}" opacity="0.55"/>'
            f'<rect x="{sx - int(w * 0.05)}" y="{hy + 26}" width="{int(w * 0.10)}" height="3" rx="2" fill="{sun}" opacity="0.38"/>'
        )
    else:
        extra = (
            f'<path d="M0 {h} L0 {int(h * 0.62)} Q{int(w * 0.24)} {int(h * 0.42)} {int(w * 0.48)} {int(h * 0.56)} '
            f'T{w} {int(h * 0.50)} L{w} {h} Z" fill="{hill1}"/>'
            f'<path d="M0 {h} L0 {int(h * 0.74)} Q{int(w * 0.30)} {int(h * 0.58)} {int(w * 0.60)} {int(h * 0.70)} '
            f'T{w} {int(h * 0.66)} L{w} {h} Z" fill="{hill2}"/>'
        )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f"<defs>"
        f'<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="{sky0}"/><stop offset="52%" stop-color="{sky1}"/><stop offset="100%" stop-color="{sky2}"/>'
        f"</linearGradient>"
        f'<radialGradient id="glow" cx="{sx_f}" cy="{sy_f}" r="0.45">'
        f'<stop offset="0%" stop-color="{sun}" stop-opacity="0.55"/><stop offset="100%" stop-color="{sun}" stop-opacity="0"/>'
        f"</radialGradient>"
        f"</defs>"
        f'<rect width="{w}" height="{h}" fill="url(#sky)"/>'
        f'<circle cx="{sx}" cy="{sy}" r="{gr}" fill="url(#glow)"/>'
        f'<circle cx="{sx}" cy="{sy}" r="{sr}" fill="{sun}" opacity="0.92"/>'
        f"{extra}"
        f"</svg>"
    )
    return svg.encode("utf-8")
