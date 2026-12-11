"""Portable Couchbox settings backup, migration, and safe-merge restore.

Only portable viewer preferences leave or enter a box through backups:
- Secrets (/var/lib/couchbox/secrets/* and schema["secrets"]) are never exported or imported.
- Credential- or token-bearing URLs (userinfo or token/key/auth/secret query or fragment params)
  are omitted on export and cleanly excluded on import without echoing the URL or token.
- Device identity (network.*, AirPlay/CEC names, CEC device, HDMI/audio outputs, system.* tuning),
  access controls (access page, AirPlay/FCast enable/PIN), parental controls, and security/update
  trust settings are always excluded.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import re
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from couchbox import __version__, settings

BACKUP_FORMAT = "couchbox-settings"
BACKUP_MAX_BYTES = 256 * 1024  # 256 KiB

# Excluded pages: never portable across boxes or re-flashes.
EXCLUDED_PAGES: dict[str, tuple[str, str]] = {
    "network": ("device", "Network and device identity stay on this box."),
    "access": ("access", "Remote access controls stay on this box."),
    "security": ("security", "Security settings stay on this box."),
    "updates": ("updates", "Update trust settings stay on this box."),
}

# Explicit non-portable keys (in addition to page and pattern rules).
EXCLUDED_KEYS: dict[str, tuple[str, str]] = {
    "network.hostname": ("device", "Device identity stays on this box."),
    "network.wifi_country": ("device", "Device identity stays on this box."),
    "apps.airplay.name": ("device", "Device identity stays on this box."),
    "tv.cec.name": ("device", "Device identity stays on this box."),
    "tv.cec.device": ("device", "Device hardware settings stay on this box."),
    "display.outputs": ("device", "Device hardware settings stay on this box."),
    "audio.output": ("device", "Device hardware settings stay on this box."),
    "apps.airplay.enabled": ("access", "Access controls stay on this box."),
    "apps.airplay.pin": ("access", "Access and PIN controls stay on this box."),
    "apps.fcast.enabled": ("access", "Access controls stay on this box."),
}

EXCLUDED_PREFIXES: tuple[tuple[str, str, str], ...] = (
    ("network.", "device", "Network and device identity stay on this box."),
    ("system.", "device", "Hardware tuning stays on this box."),
    ("tailscale.", "access", "Remote access controls stay on this box."),
    ("ssh.", "access", "Remote access controls stay on this box."),
    ("phone.", "access", "Remote access controls stay on this box."),
    ("parental.", "parental", "Parental protections stay on this box."),
    ("kids.", "parental", "Parental protections stay on this box."),
    ("security.", "security", "Security settings stay on this box."),
    ("privacy.", "security", "Security and privacy settings stay on this box."),
    ("updates.", "updates", "Update trust settings stay on this box."),
)

# Future-proof segment match for parental/lock/PIN keys (never matches e.g. home.clock).
_PARENTAL_KEY_RE = re.compile(r"(^|\.)(parental|kids|pin|passcode|password|lock[a-z0-9_]*)(\.|$)")

# Normalized query/fragment parameter names that indicate credentials or tokens.
_CRED_PARAM_EXACT = frozenset(
    {
        "token",
        "apikey",
        "key",
        "secret",
        "password",
        "passwd",
        "pass",
        "pwd",
        "auth",
        "authorization",
        "accesstoken",
        "idtoken",
        "refreshtoken",
        "authtoken",
        "sig",
        "signature",
        "session",
        "sessionid",
        "sid",
        "jwt",
        "bearer",
        "xapikey",
        "plextoken",
        "xplextoken",
        "embytoken",
        "xembytoken",
        "mediabrowsertoken",
        "xmediabrowsertoken",
        "credential",
        "credentials",
        "creds",
        "privatekey",
        "clientsecret",
        "apisecret",
        "appkey",
        "accesskey",
        "secretkey",
        "oauth",
        "oauthtoken",
        "cookie",
    }
)
_CRED_PARAM_SUFFIXES = (
    "token",
    "apikey",
    "secret",
    "password",
    "passwd",
    "signature",
    "credential",
    "accesskey",
    "privatekey",
    "authkey",
    "sessionid",
)
_CRED_PARAM_PREFIXES = ("xapi", "xauth", "xtoken", "xplex", "xemby")

# Migration descriptions shown in preview/confirmation summaries.
_MIGRATION_NOTES: dict[int, str] = {
    1: "Updated legacy YouTube (beta) tile to YouTube",
}

_V2_COUCHBOX_VERSION = (0, 20, 0)

_ENUM_LABELS: dict[str, str] = {
    "off": "Off",
    "on": "On",
    "auto": "Automatic",
    "12h": "12-hour",
    "24h": "24-hour",
    "dictation": "Dictation",
    "assistant": "Assistant",
    "native": "Native",
    "web": "Web app",
    "vacuumtube": "VacuumTube",
    "overlay": "Over the video",
    "side": "Beside the video",
    "tv": "TV volume",
    "box": "Box volume",
    "imperial": "°F, miles",
    "metric": "°C, km",
    "graphite": "Graphite",
    "neon": "Neon",
    "amber": "Amber",
    "sakura": "Sakura",
    "matrix": "Matrix",
    "fast": "Fast",
    "quality": "Quality",
    "alert": "Alerts only",
    "any": "Alerts and detections",
    "small": "Small",
    "medium": "Medium",
    "large": "Large",
    "live": "Live video",
    "snapshots": "Snapshots",
    "top-right": "Top right",
    "top-left": "Top left",
    "bottom-right": "Bottom right",
    "bottom-left": "Bottom left",
}


def _norm_param(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _is_cred_param(name: str, *, in_fragment: bool = False) -> bool:
    norm = _norm_param(name)
    if not norm:
        return False
    if in_fragment and norm in {"t", "s"}:  # Phone pairing and backup claim fragments.
        return True
    if norm in _CRED_PARAM_EXACT:
        return True
    if norm.endswith(_CRED_PARAM_SUFFIXES):
        return True
    if norm.startswith(_CRED_PARAM_PREFIXES):
        return True
    return False


def url_has_credentials(raw: Any) -> bool:
    """True when a URL carries userinfo (user:pass@) or token/credential query/fragment params."""
    if not isinstance(raw, str):
        return False
    text = raw.strip()
    if not text:
        return False
    try:
        u = urlsplit(text)
    except ValueError:
        return "@" in text or "=" in text
    if u.username is not None or u.password is not None or "@" in u.netloc:
        return True
    if u.query:
        for k, _ in parse_qsl(u.query, keep_blank_values=True):
            if _is_cred_param(k, in_fragment=False):
                return True
    if u.fragment:
        # Fragments may contain a route, followed by its own query.
        frag = re.sub(r"[?#;,]", "&", u.fragment)
        for k, _ in parse_qsl(frag, keep_blank_values=True):
            if _is_cred_param(k, in_fragment=True):
                return True
    return False


def _setting_has_credential_url(key: str, value: Any, spec: dict[str, Any]) -> bool:
    """True when a setting value contains a credential- or token-bearing URL."""
    if spec.get("type") == "url":
        return url_has_credentials(value)
    if key == "home.web_apps" and isinstance(value, list):
        return any(
            isinstance(item, dict) and (url_has_credentials(item.get("url")) or url_has_credentials(item.get("icon"))) for item in value
        )
    if key == "moments.list" and isinstance(value, list):
        return any(
            isinstance(item, dict)
            and (url_has_credentials(item.get("art")) or url_has_credentials(item.get("target")) or url_has_credentials(item.get("url")))
            for item in value
        )
    return False


def exclusion_reason(key: str, sch: dict[str, Any] | None = None) -> tuple[str, str] | None:
    """If `key` is non-portable, return (category, user-facing reason); else None."""
    sch = sch or settings.schema()
    if key in sch.get("secrets", {}):
        return ("secret", "Secrets are never included in settings backups.")
    if key in EXCLUDED_KEYS:
        return EXCLUDED_KEYS[key]
    for prefix, cat, reason in EXCLUDED_PREFIXES:
        if key.startswith(prefix):
            return (cat, reason)
    if _PARENTAL_KEY_RE.search(key):
        return ("parental", "Parental and PIN controls stay on this box.")
    spec = sch.get("settings", {}).get(key)
    if spec and spec.get("page") in EXCLUDED_PAGES:
        return EXCLUDED_PAGES[spec["page"]]
    return None


def is_portable_key(key: str, sch: dict[str, Any] | None = None) -> bool:
    sch = sch or settings.schema()
    return key in sch.get("settings", {}) and exclusion_reason(key, sch) is None


def _filter_export_value(key: str, value: Any, spec: dict[str, Any]) -> tuple[bool, Any, int]:
    """Filter a portable setting for export.

    Returns (include_key, filtered_value, omitted_cred_items).
    """
    if spec.get("type") == "url":
        if url_has_credentials(value):
            return (False, None, 1)
        return (True, value, 0)
    if key == "home.web_apps" and isinstance(value, list):
        kept = [
            item
            for item in value
            if not (isinstance(item, dict) and (url_has_credentials(item.get("url")) or url_has_credentials(item.get("icon"))))
        ]
        omitted = len(value) - len(kept)
        return (bool(kept), kept, omitted)
    if key == "moments.list" and isinstance(value, list):
        kept = [
            item
            for item in value
            if not (
                isinstance(item, dict)
                and (
                    url_has_credentials(item.get("art")) or url_has_credentials(item.get("target")) or url_has_credentials(item.get("url"))
                )
            )
        ]
        omitted = len(value) - len(kept)
        return (bool(kept), kept, omitted)
    return (True, value, 0)


def export_backup_report(*, now: _dt.datetime | None = None) -> dict[str, Any]:
    """Build the versioned portable backup plus safe non-leaking counts for UI feedback."""
    sch = settings.schema()
    overrides = settings.changed()
    portable: dict[str, Any] = {}
    excluded_count = 0
    credential_url_omitted = 0
    for key in sorted(overrides):
        if not is_portable_key(key, sch):
            excluded_count += 1
            continue
        spec = sch["settings"][key]
        keep, filtered, cred_omitted = _filter_export_value(key, overrides[key], spec)
        credential_url_omitted += cred_omitted
        if not keep:
            continue
        # A hand-edited settings file can contain obsolete fields inside saved
        # websites or Moments. Export the supported record shape only.
        try:
            value = settings.validate(key, filtered)
        except (TypeError, ValueError, OverflowError):
            excluded_count += 1
            continue
        if value != spec["default"]:
            portable[key] = value
    ts = (now or _dt.datetime.now(_dt.UTC)).astimezone(_dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    backup = {
        "format": BACKUP_FORMAT,
        "version": settings.current_version(),
        "couchbox": __version__,
        "exported_at": ts,
        "settings": portable,
    }
    return {
        "backup": backup,
        "filename": backup_filename(now=now),
        "included_count": len(portable),
        "excluded_count": excluded_count,
        "credential_url_omitted": credential_url_omitted,
    }


def export_backup(*, now: _dt.datetime | None = None) -> dict[str, Any]:
    """Build a versioned, secret-free JSON backup of portable viewer preferences.

    Never includes secrets, device identity (including hostname), access/parental controls,
    security/update trust settings, or credential-bearing URLs.
    """
    return export_backup_report(now=now)["backup"]


def backup_filename(*, now: _dt.datetime | None = None) -> str:
    day = (now or _dt.datetime.now(_dt.UTC)).astimezone(_dt.UTC).strftime("%Y-%m-%d")
    return f"couchbox-settings-backup-{day}.json"


def _parse_semver(raw: Any) -> tuple[int, int, int] | None:
    if not isinstance(raw, str):
        return None
    m = re.match(r"^\s*v?([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})\b", raw)
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def _has_v1_youtube_marker(values: dict[str, Any]) -> bool:
    for key in ("home.layout", "home.hidden", "apps.disabled"):
        v = values.get(key)
        if isinstance(v, list) and "youtube-beta" in v:
            return True
    names = values.get("home.names")
    if isinstance(names, dict) and "youtube-beta" in names:
        return True
    return False


def parse_backup_payload(raw: str | bytes | dict[str, Any]) -> dict[str, Any]:
    """Parse and structurally validate a backup JSON payload.

    Accepts:
    - Versioned exports: {"format": "couchbox-settings", "version": N, "settings": {...}, ...}
    - Legacy versionless exports: {"couchbox": "...", "settings": {...}}
    - Raw /etc/couchbox/settings.json: {"version": N, "values": {...}}
    - Flat maps: {"appearance.theme": "amber", ...}
    """
    if isinstance(raw, bytes):
        if len(raw) > BACKUP_MAX_BYTES:
            raise settings.SettingsError("Backup file is too large (max 256 KB).")
        try:
            raw = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise settings.SettingsError("Backup file isn't UTF-8 JSON text.") from None
    if isinstance(raw, str):
        if len(raw.encode("utf-8", errors="ignore")) > BACKUP_MAX_BYTES:
            raise settings.SettingsError("Backup file is too large (max 256 KB).")
        if not raw.strip():
            raise settings.SettingsError("Backup file is empty.")
        try:
            data = json.loads(raw)
        except (ValueError, RecursionError):
            raise settings.SettingsError("That file isn't valid JSON.") from None
    else:
        data = raw
        try:
            encoded = json.dumps(data).encode("utf-8")
        except (TypeError, ValueError, RecursionError):
            raise settings.SettingsError("Backup data must be a JSON object.") from None
        if len(encoded) > BACKUP_MAX_BYTES:
            raise settings.SettingsError("Backup file is too large (max 256 KB).")

    if not isinstance(data, dict):
        raise settings.SettingsError("Backup file must be a JSON object.")

    fmt = data.get("format")
    if fmt is not None and (not isinstance(fmt, str) or fmt != BACKUP_FORMAT):
        raise settings.SettingsError("Unrecognized backup format.")

    has_secrets_section = bool(data.get("secrets"))
    couchbox_ver = data.get("couchbox") if isinstance(data.get("couchbox"), str) else ""
    exported_at = data.get("exported_at") if isinstance(data.get("exported_at"), str) else ""

    if "settings" in data:
        values = data["settings"]
        wrapper = "settings"
    elif "values" in data:
        values = data["values"]
        wrapper = "values"
    else:
        values = {k: v for k, v in data.items() if k not in ("version", "couchbox", "exported_at", "format", "secrets", "hostname")}
        wrapper = "flat"

    if not isinstance(values, dict):
        raise settings.SettingsError(f"Backup '{wrapper}' field must be a JSON object.")
    if any(not isinstance(k, str) for k in values):
        raise settings.SettingsError("Backup setting names must be text.")

    explicit_version = "version" in data
    if explicit_version:
        ver = data["version"]
        if type(ver) is not int or ver < 1:
            raise settings.SettingsError("Backup version must be a positive whole number.")
        source_version = ver
    else:
        # Legacy exports before PER-15 omitted "version". Only infer v1 when a v1 marker
        # ("youtube-beta") is present or the Couchbox version predates v0.20.0, so a
        # versionless v2 export that intentionally hid "youtube" never re-runs MIGRATIONS[1].
        sv = _parse_semver(couchbox_ver)
        if _has_v1_youtube_marker(values) or (sv is not None and sv < _V2_COUCHBOX_VERSION):
            source_version = 1
        else:
            source_version = settings.current_version()

    return {
        "source_version": source_version,
        "explicit_version": explicit_version,
        "wrapper": wrapper,
        "couchbox": couchbox_ver,
        "exported_at": exported_at,
        "has_secrets_section": has_secrets_section,
        "values": dict(values),
    }


def _safe_migrate(source_version: int, values: dict[str, Any]) -> tuple[int, dict[str, Any], list[dict[str, Any]]]:
    """Use the same migrations as an installed box and summarize their effect."""
    guarded = dict(values)
    held = {}
    if source_version == 1:
        for key, expected in (("home.layout", list), ("home.hidden", list), ("apps.disabled", list), ("home.names", dict)):
            if key in guarded and not isinstance(guarded[key], expected):
                held[key] = guarded.pop(key)
    result = settings.migrate({"version": source_version, "values": guarded})
    target = result["version"]
    updated = {**result["values"], **held}
    specs = settings.schema()["settings"]
    description = _MIGRATION_NOTES.get(source_version) if target == source_version + 1 else None
    changes = [
        {
            "key": key,
            "label": specs.get(key, {}).get("label", key),
            "from_version": source_version,
            "to_version": target,
            "note": description or f"Migrated from v{source_version} to v{target}",
        }
        for key in sorted(values.keys() | updated.keys())
        if key not in values or key not in updated or values[key] != updated[key]
    ]
    return target, updated, changes


def _format_value(key: str, value: Any, spec: dict[str, Any]) -> str:
    """Human-readable value preview for phone and TV confirmation screens."""
    t = spec.get("type", "")
    if t == "bool":
        return "On" if value else "Off"
    if value == "" or value is None:
        return "Not set"
    if key == "moments.list" and isinstance(value, list):
        if not value:
            return "None"
        names = [str(m.get("name", "")).strip() for m in value if isinstance(m, dict) and m.get("name")]
        head = ", ".join(names[:3])
        more = f" +{len(names) - 3} more" if len(names) > 3 else ""
        return f"{len(value)} ({head}{more})" if head else f"{len(value)} Moments"
    if key == "home.web_apps" and isinstance(value, list):
        if not value:
            return "None"
        names = [str(w.get("name", "")).strip() for w in value if isinstance(w, dict) and w.get("name")]
        head = ", ".join(names[:3])
        more = f" +{len(names) - 3} more" if len(names) > 3 else ""
        return f"{len(value)} ({head}{more})" if head else f"{len(value)} websites"
    if isinstance(value, list):
        if not value:
            return "Default" if key == "home.layout" else "None"
        shown = ", ".join(str(x) for x in value[:5])
        return shown + (f" (+{len(value) - 5})" if len(value) > 5 else "")
    if isinstance(value, dict):
        if not value:
            return "None"
        pairs = [f"{k}: {v}" for k, v in list(value.items())[:3]]
        return ", ".join(pairs) + (f" (+{len(value) - 3})" if len(value) > 3 else "")
    if t == "enum" and isinstance(value, str):
        return _ENUM_LABELS.get(value, value)
    text = str(value)
    if t == "text":
        first = text.splitlines()[0] if text else ""
        if len(first) > 48 or "\n" in text:
            return first[:45].rstrip() + "…"
        return first
    if len(text) > 64:
        return text[:61] + "…"
    return text


def plan_import(raw: str | bytes | dict[str, Any]) -> dict[str, Any]:
    """Parse, migrate, and validate a backup into a safe-merge dry-run preview.

    Writes nothing to disk. Collects ALL changes, exclusions, unknown keys, migrations,
    and validation errors at once.
    """
    parsed = parse_backup_payload(raw)
    sch = settings.schema()
    pages = sch.get("pages", {})
    specs = sch.get("settings", {})
    current = settings.load()

    source_version = parsed["source_version"]
    target_version, migrated_values, migrated = _safe_migrate(source_version, parsed["values"])

    changes: list[dict[str, Any]] = []
    apply_values: dict[str, Any] = {}
    unchanged: list[str] = []
    unknown: list[str] = []
    excluded: list[dict[str, str]] = []
    invalid: list[dict[str, str]] = []
    warnings: list[str] = []

    if source_version > settings.current_version():
        warnings.append(
            f"This backup came from a newer Couchbox format (v{source_version} vs v{settings.current_version()}). Newer settings may be skipped."
        )

    if parsed["has_secrets_section"]:
        excluded.append(
            {
                "key": "secrets",
                "label": "Secrets",
                "category": "secret",
                "reason": "Secrets are never restored from backups.",
            }
        )

    for key in sorted(migrated_values):
        val = migrated_values[key]
        excl = exclusion_reason(key, sch)
        if excl is not None:
            cat, reason = excl
            label = specs.get(key, {}).get("label") or sch.get("secrets", {}).get(key, {}).get("label") or key
            excluded.append({"key": key, "label": label, "category": cat, "reason": reason})
            continue
        if key not in specs:
            unknown.append(key)
            continue
        spec = specs[key]
        label = spec.get("label", key)
        page = spec.get("page", "")
        if _setting_has_credential_url(key, val, spec) or _setting_has_credential_url(key, current.get(key), spec):
            excluded.append(
                {
                    "key": key,
                    "label": label,
                    "category": "credential_url",
                    "reason": "Contains a URL with credentials or a token (excluded for safety).",
                }
            )
            continue
        try:
            clean = settings.validate(key, val)
            if isinstance(clean, float) and not math.isfinite(clean):
                raise settings.SettingsError(f"{label}: expected a finite number")
        except settings.SettingsError as e:
            err = str(e)
            if re.search(r"[a-zA-Z][a-zA-Z0-9+.-]*://\S", err):
                err = f"{label}: invalid value"
            invalid.append({"key": key, "label": label, "page": page, "error": err})
            continue
        except (ValueError, TypeError, OverflowError):
            invalid.append({"key": key, "label": label, "page": page, "error": f"{label}: invalid value"})
            continue
        # Re-check normalized URLs (e.g. home.web_apps / moments.list) for credentials.
        if _setting_has_credential_url(key, clean, spec):
            excluded.append(
                {
                    "key": key,
                    "label": label,
                    "category": "credential_url",
                    "reason": "Contains a URL with credentials or a token (excluded for safety).",
                }
            )
            continue
        if current.get(key) == clean:
            unchanged.append(key)
            continue
        apply_values[key] = clean
        changes.append(
            {
                "key": key,
                "label": label,
                "page": page,
                "page_label": pages.get(page, page),
                "before": current.get(key),
                "after": clean,
                "before_text": _format_value(key, current.get(key), spec),
                "after_text": _format_value(key, clean, spec),
            }
        )

    # Side-effect warnings for changes that restart the home screen or alter display output.
    if any(specs[c["key"]].get("restart") == "session" for c in changes):
        warnings.append("Restarts the home screen to apply theme or interface size.")
    if any(c["key"] == "display.mode" for c in changes):
        warnings.append("Changes the TV's display resolution.")

    # Only keep migration notes for keys that survived as portable settings.
    portable_migrated = [m for m in migrated if is_portable_key(m["key"], sch)]

    parts: list[str] = []
    if changes:
        parts.append(f"{len(changes)} change{'s' if len(changes) != 1 else ''}")
    else:
        parts.append("No changes")
    if unchanged:
        parts.append(f"{len(unchanged)} unchanged")
    if portable_migrated:
        parts.append(f"{len(portable_migrated)} migrated from v{source_version}")
    if unknown:
        parts.append(f"{len(unknown)} unknown skipped")
    if excluded:
        parts.append(f"{len(excluded)} excluded")
    if invalid:
        parts.append(f"{len(invalid)} invalid")

    can_apply = not invalid and bool(changes)
    return {
        "ok": True,
        "can_apply": can_apply,
        "source_version": source_version,
        "target_version": target_version,
        "couchbox": parsed["couchbox"],
        "exported_at": parsed["exported_at"],
        "changes": changes,
        "apply_values": apply_values,
        "unchanged": unchanged,
        "unchanged_count": len(unchanged),
        "migrated": portable_migrated,
        "unknown": unknown,
        "excluded": excluded,
        "invalid": invalid,
        "warnings": warnings,
        "summary": " · ".join(parts),
    }


def tv_summary_lines(plan: dict[str, Any], max_lines: int = 7) -> list[str]:
    """Short, non-overflowing lines for the TV confirmation dialog."""
    changes = plan.get("changes") or []
    lines = [f"{c['label']}: {c['before_text']} → {c['after_text']}" for c in changes[:max_lines]]
    extra = len(changes) - len(lines)
    if extra > 0:
        lines.append(f"… and {extra} more setting{'s' if extra != 1 else ''}")
    return lines
