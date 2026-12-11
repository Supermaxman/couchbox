"""TV-initiated, single-phone-authorized settings backup and safe-merge restore RPCs.

Security model:
- Settings -> System opens a short-lived transfer session (TTL = 600s) with a high-entropy
  single-claim secret (carried only in the QR fragment #s=...) and an 8-character claim code.
- The first phone/browser to claim the session atomically receives an ephemeral client token
  (X-Couchbox-Backup-Token). Any second device attempting to claim is rejected (409).
- Both export and import preview/offer require that bound client token (unauthorized LAN
  requests fail with 401/403).
- No settings are modified until the viewer explicitly confirms on the TV (OK).
- Canceling, completing a restore, or timing out immediately invalidates the session and token.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets as pysecrets
import threading
import time
from typing import Any

from couchbox import secrets, settings
from couchbox.settings import backup

from . import api, api_setup, apply, events
from .api import UserError, _user_errors, method

log = logging.getLogger("couchboxd.backup")

BACKUP_SESSION_TTL = 600  # seconds the TV keeps a backup/restore window open
BACKUP_OFFER_KEEP = 60  # keep a terminal offer outcome briefly for the claiming browser's poll

_backup_lock = threading.Lock()
_backup_wait: dict[str, Any] | None = None
_backup_timer: threading.Timer | None = None
_backup_offers: dict[str, dict[str, Any]] = {}


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def claim_code_for(secret: str) -> str:
    """8-character typable claim code derived from a session's single-claim secret."""
    if not secret:
        return ""
    digest = hmac.new(secret.encode("utf-8"), b"couchbox-backup-code", hashlib.sha256).digest()
    chars = "".join(secrets.PAIR_ALPHABET[b % 32] for b in digest[:8])
    return f"{chars[:4]}-{chars[4:]}"


def _norm_code(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", raw or "").upper()


def _clean_device_label(raw: str) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(raw or "")).strip()
    return text[:32] or "Phone or browser"


def _backup_bases(s: dict[str, Any]) -> tuple[str, str, str]:
    """(display_base, qr_base, fallback_base) for /backup on port 8791 (or Tailscale HTTPS)."""
    local = f"http://{s['network.hostname']}.local:8791"
    ts = api.tailscale_status() if s["tailscale.enabled"] else {}
    if ts.get("state") == "Running" and ts.get("name") and s["tailscale.serve_phone_page"]:
        https = f"https://{ts['name']}"
        return https, https, local
    ip = api_setup.lan_ip()
    if ip:
        ip_base = f"http://{ip}:8791"
        return local, ip_base, ip_base
    return local, local, ""


def _record_closed_offer(pend: dict[str, Any], message: str, now: float) -> None:
    _backup_offers[pend["offer_id"]] = {
        "status": "closed",
        "message": message,
        "applied_count": 0,
        "notes": [],
        "token_hash": pend["token_hash"],
        "until": now + BACKUP_OFFER_KEEP,
    }


def _prune_backup_state(now: float | None = None) -> None:
    """Caller holds _backup_lock."""
    global _backup_wait, _backup_timer
    now = time.monotonic() if now is None else now
    if _backup_wait and now >= _backup_wait["expires"]:
        pend = _backup_wait.get("pending")
        if pend:
            _record_closed_offer(pend, "Stopped waiting on the TV.", now)
        _backup_wait = None
        if _backup_timer:
            _backup_timer.cancel()
            _backup_timer = None
    expired = [oid for oid, info in _backup_offers.items() if now >= info["until"]]
    for oid in expired:
        del _backup_offers[oid]


def _expire_backup_wait(session: str) -> None:
    expired = False
    with _backup_lock:
        global _backup_wait, _backup_timer
        if _backup_wait and _backup_wait["session"] == session:
            pend = _backup_wait.get("pending")
            now = time.monotonic()
            if pend:
                _record_closed_offer(pend, "Timed out waiting on the TV.", now)
            _backup_wait = None
            _backup_timer = None
            expired = True
    if expired:
        events.publish("settings.backup_closed", {"session": session, "reason": "timeout"})


def _check_authorized(token: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Caller holds _backup_lock. Returns (active_wait, error_response)."""
    _prune_backup_state()
    if not _backup_wait:
        return None, {
            "ok": False,
            "code": 403,
            "message": "Not waiting for a backup. Open Settings → System → Back up or restore settings on the TV first.",
        }
    if not _backup_wait["claimed"] or not _backup_wait["client_token"]:
        return None, {"ok": False, "code": 401, "message": "Connect this phone or browser first using the QR code or TV code."}
    if not token or not hmac.compare_digest(_backup_wait["client_token"], token):
        return None, {"ok": False, "code": 401, "message": "This browser isn't authorized for the active TV session."}
    return _backup_wait, None


def _public_plan(plan: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in plan.items() if k != "apply_values"}


@method("settings.import_preview", write=False)
@_user_errors
def settings_import_preview(data: Any) -> dict[str, Any]:
    return _public_plan(backup.plan_import(data))


@method("settings.backup_start")
@_user_errors
def settings_backup_start() -> dict[str, Any]:
    """Open a short-lived, single-phone-authorized backup/restore session on port 8791."""
    global _backup_wait, _backup_timer
    s = settings.load()
    if not s["phone.enabled"]:
        raise UserError("Turn on Phone remote and typing in Remote access first.")
    display_base, qr_base, fallback_base = _backup_bases(s)
    session = pysecrets.token_urlsafe(12)
    claim_secret = pysecrets.token_urlsafe(24)
    claim_code = claim_code_for(claim_secret)
    now = time.monotonic()
    with _backup_lock:
        _prune_backup_state(now)
        if _backup_wait and _backup_wait.get("pending"):
            _record_closed_offer(_backup_wait["pending"], "Closed on the TV.", now)
        if _backup_timer:
            _backup_timer.cancel()
        _backup_wait = {
            "session": session,
            "claim_secret": claim_secret,
            "claim_code": claim_code,
            "claimed": False,
            "client_token": "",
            "device": "",
            "expires": now + BACKUP_SESSION_TTL,
            "pending": None,
        }
        _backup_timer = threading.Timer(BACKUP_SESSION_TTL, _expire_backup_wait, args=(session,))
        _backup_timer.daemon = True
        _backup_timer.start()
    return {
        "session": session,
        "url": f"{display_base}/backup",
        "qr_url": f"{qr_base}/backup#s={claim_secret}",
        "fallback_url": f"{fallback_base}/backup" if fallback_base else "",
        "code": claim_code,
        "expires_in": BACKUP_SESSION_TTL,
    }


@method("settings.backup_stop")
def settings_backup_stop(session: str = "") -> dict[str, Any]:
    """Close the active transfer session and immediately invalidate its client token."""
    global _backup_wait, _backup_timer
    now = time.monotonic()
    with _backup_lock:
        _prune_backup_state(now)
        if _backup_wait and (not session or _backup_wait["session"] == session):
            pend = _backup_wait.get("pending")
            if pend:
                _record_closed_offer(pend, "Closed on the TV.", now)
            _backup_wait = None
            if _backup_timer:
                _backup_timer.cancel()
                _backup_timer = None
    return {"open": False}


@method("settings.backup_claim")
def settings_backup_claim(secret: str = "", code: str = "", sender: str = "", device: str = "") -> dict[str, Any]:
    """Atomically bind the open TV backup session to one phone or browser."""
    now = time.monotonic()
    with _backup_lock:
        _prune_backup_state(now)
        if not _backup_wait:
            return {
                "ok": False,
                "code": 403,
                "message": "Not waiting for a backup. Open Settings → System → Back up or restore settings on the TV first.",
            }
        if _backup_wait["claimed"]:
            return {"ok": False, "code": 409, "message": "Another phone or browser is already connected to this session."}
        matched = False
        if secret and _backup_wait["claim_secret"]:
            matched = hmac.compare_digest(_backup_wait["claim_secret"], str(secret))
        elif code and _backup_wait["claim_code"]:
            matched = hmac.compare_digest(_norm_code(_backup_wait["claim_code"]), _norm_code(str(code)))
        if not matched:
            return {"ok": False, "code": 403, "bad_code": True, "message": "That code doesn't match. Check the TV screen."}
        client_token = pysecrets.token_urlsafe(24)
        device_label = _clean_device_label(device)
        session = _backup_wait["session"]
        _backup_wait["claimed"] = True
        _backup_wait["claim_secret"] = ""
        _backup_wait["claim_code"] = ""
        _backup_wait["client_token"] = client_token
        _backup_wait["device"] = device_label
    log.info("backup session claimed by %s (%s)", device_label, sender or "unknown")
    events.publish("settings.backup_claimed", {"session": session, "device": device_label})
    return {"ok": True, "code": 200, "token": client_token, "device": device_label}


@method("settings.backup_status", write=False)
def settings_backup_status(token: str = "", offer_id: str = "") -> dict[str, Any]:
    """Session openness and, only for the authorized client, pending/offer state."""
    tok_hash = _hash_token(token) if token else ""
    with _backup_lock:
        _prune_backup_state()
        is_open = bool(_backup_wait)
        claimed = bool(_backup_wait and _backup_wait["claimed"])
        authorized = bool(
            _backup_wait
            and _backup_wait["claimed"]
            and token
            and _backup_wait["client_token"]
            and hmac.compare_digest(_backup_wait["client_token"], token)
        )
        pending = bool(authorized and _backup_wait and _backup_wait["pending"])
        out_offer = None
        if offer_id and tok_hash and offer_id in _backup_offers:
            o = _backup_offers[offer_id]
            if hmac.compare_digest(o["token_hash"], tok_hash):
                out_offer = {
                    "status": o["status"],
                    "message": o["message"],
                    "applied_count": o["applied_count"],
                    "notes": o["notes"],
                }
        return {"open": is_open, "claimed": claimed, "authorized": authorized, "pending": pending, "offer": out_offer}


@method("settings.backup_export")
def settings_backup_export(token: str = "") -> dict[str, Any]:
    """Export portable viewer preferences for the authorized phone/browser only."""
    with _backup_lock:
        _, err = _check_authorized(token)
        if err:
            return err
    report = backup.export_backup_report()
    return {"ok": True, "code": 200, **report}


@method("settings.backup_preview")
def settings_backup_preview(token: str = "", payload: str = "") -> dict[str, Any]:
    """Dry-run parse, migration, and validation preview for the authorized phone/browser."""
    with _backup_lock:
        _, err = _check_authorized(token)
        if err:
            return err
    try:
        plan = backup.plan_import(payload)
    except settings.SettingsError as e:
        return {"ok": False, "code": 400, "message": str(e)}
    return {"code": 200, **_public_plan(plan)}


@method("settings.backup_offer")
def settings_backup_offer(token: str = "", payload: str = "", sender: str = "") -> dict[str, Any]:
    """Validate a backup and stage it for explicit OK confirmation on the TV."""
    with _backup_lock:
        wait, err = _check_authorized(token)
        if err or wait is None:
            return err or {"ok": False, "code": 401, "message": "Not authorized."}
        session = wait["session"]
        device = wait["device"]
        if wait["pending"]:
            return {
                "ok": False,
                "code": 409,
                "message": "A restore is already waiting on the TV. Press OK or Back there first.",
            }

    def reject(code: int, message: str, *, extra: dict[str, Any] | None = None, notify_tv: bool = False) -> dict[str, Any]:
        if notify_tv:
            events.publish("settings.backup_error", {"session": session, "message": message})
        out: dict[str, Any] = {"ok": False, "code": code, "message": message}
        if extra:
            out.update(extra)
        return out

    try:
        plan = backup.plan_import(payload)
    except settings.SettingsError as e:
        return reject(400, str(e), notify_tv=True)

    if plan["invalid"]:
        n = len(plan["invalid"])
        return reject(
            400,
            f"{n} invalid setting{'s' if n != 1 else ''} in this backup. Fix the file before restoring.",
            extra={"invalid": plan["invalid"]},
            notify_tv=True,
        )

    if not plan["changes"]:
        if plan["unchanged_count"] > 0:
            return reject(400, "Nothing to change: portable settings in this backup already match this box.")
        return reject(400, "No portable settings to restore from this file.")

    offer_id = pysecrets.token_urlsafe(12)
    lines = backup.tv_summary_lines(plan)
    tok_hash = _hash_token(token)

    with _backup_lock:
        wait, err = _check_authorized(token)
        if err or wait is None:
            return err or {"ok": False, "code": 401, "message": "Not authorized."}
        if wait["session"] != session:
            return {"ok": False, "code": 403, "message": "Closed on the TV."}
        if wait["pending"]:
            return {
                "ok": False,
                "code": 409,
                "message": "A restore is already waiting on the TV. Press OK or Back there first.",
            }
        wait["pending"] = {
            "offer_id": offer_id,
            "apply_values": dict(plan["apply_values"]),
            "before_values": {change["key"]: change["before"] for change in plan["changes"]},
            "change_count": len(plan["changes"]),
            "summary": plan["summary"],
            "lines": lines,
            "warnings": list(plan["warnings"]),
            "token_hash": tok_hash,
            "sender": sender,
        }
        _backup_offers[offer_id] = {
            "status": "waiting",
            "message": "Press OK on the TV to restore.",
            "applied_count": 0,
            "notes": [],
            "token_hash": tok_hash,
            "until": wait["expires"] + BACKUP_OFFER_KEEP,
        }

    log.info("settings restore offered from %s (%d change(s))", sender or "unknown", len(plan["changes"]))
    events.publish(
        "settings.backup_offer",
        {
            "session": session,
            "offer_id": offer_id,
            "device": device,
            "change_count": len(plan["changes"]),
            "unchanged_count": plan["unchanged_count"],
            "migrated_count": len(plan["migrated"]),
            "unknown_count": len(plan["unknown"]),
            "excluded_count": len(plan["excluded"]),
            "source_version": plan["source_version"],
            "summary": plan["summary"],
            "lines": lines,
            "warnings": plan["warnings"],
        },
    )
    return {
        "ok": True,
        "code": 202,
        "offer_id": offer_id,
        "change_count": len(plan["changes"]),
        "summary": plan["summary"],
        "message": "Sent to TV. Press OK on the remote to restore.",
    }


@method("settings.backup_decide")
@_user_errors
def settings_backup_decide(accept: bool, session: str = "", offer_id: str = "") -> dict[str, Any]:
    """Confirm or cancel the staged settings restore shown on the TV."""
    global _backup_wait, _backup_timer
    now = time.monotonic()
    with _backup_lock:
        _prune_backup_state(now)
        if not _backup_wait or (session and _backup_wait["session"] != session):
            raise UserError("No restore is waiting anymore.")
        pend = _backup_wait.get("pending")
        if not pend or (offer_id and pend["offer_id"] != offer_id):
            raise UserError("No restore is waiting anymore.")
        _backup_wait = None
        if _backup_timer:
            _backup_timer.cancel()
            _backup_timer = None
        oid = pend["offer_id"]
        tok_hash = pend["token_hash"]
        if accept:
            _backup_offers[oid] = {
                "status": "applying",
                "message": "Applying settings on the TV…",
                "applied_count": 0,
                "notes": [],
                "token_hash": tok_hash,
                "until": now + BACKUP_OFFER_KEEP,
            }

    if accept:
        try:
            changed = settings.update(pend["apply_values"], expected=pend["before_values"])
            notes = apply.apply(changed, settings.load())
            events.publish("settings.changed", changed)
            n = len(changed)
            msg = f"Restored {n} setting{'s' if n != 1 else ''}." if n else "Settings already matched."
            with _backup_lock:
                _backup_offers[oid] = {
                    "status": "applied",
                    "message": msg,
                    "applied_count": n,
                    "notes": notes,
                    "token_hash": tok_hash,
                    "until": time.monotonic() + BACKUP_OFFER_KEEP,
                }
            return {"accepted": True, "applied_count": n, "changed": changed, "notes": notes, "message": msg}
        except Exception as exc:  # noqa: BLE001
            with _backup_lock:
                _backup_offers[oid] = {
                    "status": "failed",
                    "message": f"Couldn't apply settings: {exc}",
                    "applied_count": 0,
                    "notes": [],
                    "token_hash": tok_hash,
                    "until": time.monotonic() + BACKUP_OFFER_KEEP,
                }
            raise

    with _backup_lock:
        _backup_offers[oid] = {
            "status": "declined",
            "message": "Canceled on the TV.",
            "applied_count": 0,
            "notes": [],
            "token_hash": tok_hash,
            "until": time.monotonic() + BACKUP_OFFER_KEEP,
        }
    return {"accepted": False, "applied_count": 0, "changed": {}, "notes": [], "message": "Restore canceled."}
