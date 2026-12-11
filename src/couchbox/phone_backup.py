"""Phone/browser /backup page and HTTP handlers for couchbox-phone (port 8791).

Security controls (mirroring /key plus single-phone session binding):
- Handler.allowed() restricts access to LAN, loopback, and Tailscale (100.64.0.0/10).
- Every POST enforces same-origin (_same_origin) against cross-site requests.
- POST /backup/claim atomically binds the TV session to one phone/browser (409 on a second
  device) and rate-limits wrong 8-char codes to CLAIM_FAIL_LIMIT/min (429).
- GET /backup/export, POST /backup/preview, and POST /backup/offer require the bound
  X-Couchbox-Backup-Token header (401/403 without it), enforce BACKUP_BODY (256 KiB, 413),
  and rate-limit to BACKUP_LIMIT/min (429).
- Secrets, claim codes, and client tokens are never placed in query params, localStorage,
  or logs.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

from couchbox.settings.backup import BACKUP_MAX_BYTES

BACKUP_BODY = BACKUP_MAX_BYTES  # 256 KiB
BACKUP_LIMIT = 20  # export / preview / offer calls per minute
CLAIM_FAIL_LIMIT = 5  # wrong claim codes per minute

_claim_fails: list[float] = []
_claim_lock = threading.Lock()
_backup_calls: list[float] = []
_rate_lock = threading.Lock()


def reset_rate_limits() -> None:
    """Clear in-memory rate limits (used by unit tests)."""
    with _claim_lock:
        _claim_fails.clear()
    with _rate_lock:
        _backup_calls.clear()


def _device_from_ua(ua: str) -> str:
    low = (ua or "").lower()
    if "iphone" in low:
        return "iPhone"
    if "ipad" in low:
        return "iPad"
    if "android" in low:
        return "Android phone"
    if "macintosh" in low or "mac os" in low:
        return "Mac browser"
    if "windows" in low:
        return "Windows browser"
    if "linux" in low:
        return "Linux browser"
    return "Phone or browser"


def _take_rate_slot() -> bool:
    with _rate_lock:
        now = time.monotonic()
        _backup_calls[:] = [t for t in _backup_calls if now - t < 60]
        if len(_backup_calls) >= BACKUP_LIMIT:
            return False
        _backup_calls.append(now)
        return True


def _sender(handler: Any) -> str:
    return str(handler.headers.get("X-Forwarded-For") or handler.client_address[0]).split(",")[0].strip()


def _read_body(handler: Any, max_bytes: int) -> tuple[bytes | None, tuple[int, str] | None]:
    try:
        size = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        return None, (400, "Bad Content-Length.")
    if size < 0:
        return None, (400, "Bad Content-Length.")
    if size > max_bytes:
        return None, (413, "Backup file is too large (max 256 KB).")
    raw = handler.rfile.read(size) if size > 0 else b""
    return raw, None


def handle_get(handler: Any, path: str, call_daemon: Any) -> bool:
    """Handle GET /backup, /backup/status, /backup/export. Returns True if handled."""
    if path in ("/backup", "/backup/"):
        try:
            st = call_daemon("settings.backup_status")
            is_open = bool(st.get("open"))
            is_claimed = bool(st.get("claimed"))
        except Exception:  # noqa: BLE001
            is_open, is_claimed = False, False
        init_view = "taken" if (is_open and is_claimed) else "claim" if is_open else "closed"
        conn_label = "TV ready" if init_view == "claim" else "Not connected"
        body = (
            BACKUP_PAGE.replace("__CLOSED_HIDDEN__", "" if init_view == "closed" else " hidden")
            .replace("__TAKEN_HIDDEN__", "" if init_view == "taken" else " hidden")
            .replace("__CLAIM_HIDDEN__", "" if init_view == "claim" else " hidden")
            .replace("__INIT_CONN__", conn_label)
        )
        handler.reply(200, body, "text/html; charset=utf-8")
        return True
    if path == "/backup/status":
        q = parse_qs(urlparse(handler.path).query)
        oid = (q.get("id") or [""])[0][:64]
        token = handler.headers.get("X-Couchbox-Backup-Token", "").strip()
        try:
            st = call_daemon("settings.backup_status", token=token, offer_id=oid)
        except Exception as err:  # noqa: BLE001
            handler.reply(503, {"open": False, "claimed": False, "authorized": False, "pending": False, "offer": None, "error": str(err)})
            return True
        handler.reply(200, st)
        return True
    if path == "/backup/export":
        token = handler.headers.get("X-Couchbox-Backup-Token", "").strip()
        if not token:
            handler.reply(401, {"ok": False, "message": "Connect this phone or browser from the TV first."})
            return True
        if not _take_rate_slot():
            handler.reply(429, {"ok": False, "message": "Too many requests. Wait a minute."})
            return True
        try:
            res = call_daemon("settings.backup_export", token=token)
        except Exception as err:  # noqa: BLE001
            handler.reply(503, {"ok": False, "message": f"The TV service isn't answering: {err}"})
            return True
        code = int(res.get("code") or (200 if res.get("ok") else 401))
        if not res.get("ok"):
            print(f"{handler.client_address[0]} /backup/export {code}", flush=True)
            handler.reply(code, {"ok": False, "message": res.get("message") or "Not authorized."})
            return True
        data = (json.dumps(res["backup"], indent=2) + "\n").encode("utf-8")
        fname = str(res.get("filename") or "couchbox-settings-backup.json").replace('"', "")
        handler.send_response(200)
        handler.send_header("Content-Type", "application/json; charset=utf-8")
        handler.send_header("Content-Length", str(len(data)))
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Content-Disposition", f'attachment; filename="{fname}"')
        handler.send_header("X-Couchbox-Included", str(int(res.get("included_count", 0))))
        handler.send_header("X-Couchbox-Excluded", str(int(res.get("excluded_count", 0))))
        handler.send_header("X-Couchbox-Credential-Omitted", str(int(res.get("credential_url_omitted", 0))))
        handler.end_headers()
        handler.wfile.write(data)
        print(f"{handler.client_address[0]} /backup/export 200", flush=True)
        return True
    return False


def handle_post(handler: Any, path: str, call_daemon: Any) -> bool:
    """Handle POST /backup/claim, /backup/preview, /backup/offer. Returns True if handled."""
    if path not in ("/backup/claim", "/backup/preview", "/backup/offer"):
        return False
    if not handler._same_origin():
        handler.reply(403, {"ok": False, "message": "Cross-site requests aren't allowed."})
        return True
    if path == "/backup/claim":
        _handle_claim(handler, call_daemon)
        return True
    if path == "/backup/preview":
        _handle_upload(handler, call_daemon, method="settings.backup_preview", log_tag="/backup/preview")
        return True
    if path == "/backup/offer":
        _handle_upload(handler, call_daemon, method="settings.backup_offer", log_tag="/backup/offer", with_sender=True)
        return True
    return False


def _handle_claim(handler: Any, call_daemon: Any) -> None:
    if handler.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
        handler.reply(415, {"ok": False, "message": "Send JSON."})
        return
    with _claim_lock:
        now = time.monotonic()
        _claim_fails[:] = [t for t in _claim_fails if now - t < 60]
        if len(_claim_fails) >= CLAIM_FAIL_LIMIT:
            handler.reply(429, {"ok": False, "message": "Too many wrong codes. Wait a minute."})
            return
    raw, err = _read_body(handler, 1024)
    if err:
        handler.reply(err[0], {"ok": False, "message": err[1]})
        return
    try:
        body = json.loads((raw or b"{}").decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        handler.reply(400, {"ok": False, "message": "Invalid JSON."})
        return
    if not isinstance(body, dict):
        handler.reply(400, {"ok": False, "message": "Expected a JSON object."})
        return
    secret = str(body.get("secret") or "").strip()
    code = str(body.get("code") or "").strip()
    if not secret and not code:
        handler.reply(400, {"ok": False, "message": "Scan the TV QR code or enter the code shown on screen."})
        return
    device = _device_from_ua(handler.headers.get("User-Agent", ""))
    try:
        res = call_daemon("settings.backup_claim", secret=secret, code=code, sender=_sender(handler), device=device)
    except Exception as exc:  # noqa: BLE001
        handler.reply(503, {"ok": False, "message": f"The TV service isn't answering: {exc}"})
        return
    status = int(res.get("code") or (200 if res.get("ok") else 403))
    if res.get("bad_code"):
        with _claim_lock:
            _claim_fails.append(time.monotonic())
    print(f"{handler.client_address[0]} /backup/claim {status}", flush=True)
    out = {k: v for k, v in res.items() if k not in ("code", "bad_code")}
    handler.reply(status, out)


def _handle_upload(handler: Any, call_daemon: Any, *, method: str, log_tag: str, with_sender: bool = False) -> None:
    token = handler.headers.get("X-Couchbox-Backup-Token", "").strip()
    if not token:
        handler.reply(401, {"ok": False, "message": "Connect this phone or browser from the TV first."})
        return
    if not _take_rate_slot():
        handler.reply(429, {"ok": False, "message": "Too many requests. Wait a minute."})
        return
    raw, err = _read_body(handler, BACKUP_BODY)
    if err:
        handler.reply(err[0], {"ok": False, "message": err[1]})
        return
    try:
        text = (raw or b"").decode("utf-8")
    except UnicodeDecodeError:
        handler.reply(400, {"ok": False, "message": "Backup file isn't UTF-8 JSON text."})
        return
    kwargs: dict[str, Any] = {"token": token, "payload": text}
    if with_sender:
        kwargs["sender"] = _sender(handler)
    try:
        res = call_daemon(method, **kwargs)
    except Exception as exc:  # noqa: BLE001
        handler.reply(503, {"ok": False, "message": f"The TV service isn't answering: {exc}"})
        return
    status = int(res.get("code") or (200 if res.get("ok") else 400))
    print(f"{handler.client_address[0]} {log_tag} {status}", flush=True)
    out = {k: v for k, v in res.items() if k != "code"}
    handler.reply(status, out)


BACKUP_PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0e1222">
<title>Settings backup — Couchbox</title>
<style>
  :root {
    color-scheme: dark;
    --bg: #0e1222;
    --surface: #181e3c;
    --elevated: #222a52;
    --line: #2c3566;
    --text: #eef0ff;
    --dim: #9aa3d0;
    --accent: #8f7cf8;
    --accent2: #b3a6ff;
    --good: #4ade80;
    --warn: #fbbf24;
    --bad: #ff9b9b;
  }
  * { box-sizing: border-box; }
  ::selection { background: rgba(143, 124, 248, .35); color: var(--text); }
  html, body {
    margin: 0; min-height: 100%; background: var(--bg); color: var(--text);
    font: 16px/1.45 -apple-system, BlinkMacSystemFont, "Inter", system-ui, sans-serif;
    font-variant-numeric: tabular-nums;
    overflow-x: hidden;
  }
  body {
    display: flex; align-items: flex-start; justify-content: center;
    padding: max(28px, env(safe-area-inset-top)) max(16px, env(safe-area-inset-right))
             max(56px, env(safe-area-inset-bottom)) max(16px, env(safe-area-inset-left));
  }
  main {
    width: 100%; max-width: 680px; min-width: 0;
    display: flex; flex-direction: column; gap: 18px;
  }
  header {
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px; flex-wrap: wrap; min-width: 0;
  }
  h1 {
    margin: 0; font-size: clamp(22px, 4vw, 30px); font-weight: 750;
    letter-spacing: -0.02em; line-height: 1.15; white-space: nowrap;
  }
  .conn {
    display: inline-flex; align-items: center; gap: 7px; flex: 0 0 auto;
    min-inline-size: 9.5em;
    font-size: 14px; font-weight: 600; color: var(--dim); white-space: nowrap;
  }
  .conn .dot {
    width: 8px; height: 8px; border-radius: 50%; background: var(--line); flex: 0 0 8px;
  }
  .conn.on { color: var(--good); }
  .conn.on .dot { background: var(--good); }
  .panel {
    background: var(--surface); border: 1px solid var(--line); border-radius: 18px;
    padding: 22px; min-width: 0; min-height: 360px;
    display: flex; flex-direction: column; gap: 20px;
    transition: border-color .15s, background .15s;
  }
  .panel.drag { border-color: var(--accent); background: #1d2448; }
  .state-view {
    flex: 1; min-height: 314px; display: flex; flex-direction: column;
    align-items: center; justify-content: center; text-align: center;
    gap: 14px; padding: 18px 8px;
  }
  .state-view p { margin: 0; max-width: 38ch; font-size: 17px; font-weight: 550; text-wrap: balance; }
  .state-view small { color: var(--dim); font-size: 14px; max-width: 44ch; }
  .claim-form {
    width: 100%; max-width: 340px; display: flex; flex-direction: column; gap: 12px;
  }
  .claim-form input {
    width: 100%; font: inherit; font-size: 24px; letter-spacing: .12em;
    text-transform: uppercase; text-align: center;
    color: var(--text); background: var(--bg); caret-color: var(--accent);
    border: 1.5px solid var(--line); border-radius: 14px; padding: 12px 14px; outline: none;
  }
  .claim-form input:focus { border-color: var(--accent); }
  .section { display: flex; flex-direction: column; gap: 14px; min-width: 0; }
  .section + .section { margin-top: 8px; padding-top: 22px; border-top: 1px solid var(--line); }
  .sec-head {
    display: flex; align-items: center; justify-content: space-between;
    gap: 12px; flex-wrap: wrap; min-width: 0;
  }
  h2 { margin: 0; font-size: 18px; font-weight: 700; letter-spacing: -0.01em; }
  .sub { margin: 0; color: var(--dim); font-size: 14.5px; max-width: 62ch; }
  button, .pick {
    font: inherit; font-size: 15.5px; font-weight: 650;
    min-height: 46px; padding: 10px 18px; border-radius: 12px;
    border: 1px solid var(--line); background: var(--elevated); color: var(--text);
    display: inline-flex; align-items: center; justify-content: center; gap: 8px;
    cursor: pointer; touch-action: manipulation;
    transition: background .12s, border-color .12s, transform .06s, opacity .12s;
  }
  button:hover:not(:disabled), .pick:hover { border-color: var(--accent); }
  button:active:not(:disabled), .pick:active { transform: scale(0.985); }
  button:disabled, .pick.disabled { opacity: .45; cursor: default; pointer-events: none; }
  textarea:disabled { opacity: .55; cursor: default; }
  button:focus-visible, .pick:focus-visible, textarea:focus-visible, input:focus-visible, summary:focus-visible {
    outline: 2px solid var(--accent); outline-offset: 2px;
  }
  .primary {
    background: var(--accent); border-color: var(--accent); color: #0e1222; font-weight: 700;
  }
  .primary:hover:not(:disabled) { background: var(--accent2); border-color: var(--accent2); }
  .full { width: 100%; }
  svg.ic {
    width: 18px; height: 18px; flex: 0 0 18px; fill: none; stroke: currentColor;
    stroke-width: 2; stroke-linecap: round; stroke-linejoin: round;
  }
  .filebar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; min-width: 0; }
  .fname {
    color: var(--dim); font-size: 14px; min-width: 0; flex: 1 1 160px;
    overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  details { min-width: 0; }
  details summary {
    color: var(--dim); font-size: 14.5px; font-weight: 550; cursor: pointer;
    padding: 4px 0; list-style-position: inside;
  }
  details[open] summary { color: var(--text); margin-bottom: 8px; }
  textarea {
    width: 100%; min-height: 120px; resize: vertical; padding: 12px 14px;
    border-radius: 12px; background: var(--bg); border: 1.5px solid var(--line);
    color: var(--text); caret-color: var(--accent);
    font: 13px/1.45 ui-monospace, SFMono-Regular, Menlo, Consolas, "DejaVu Sans Mono", monospace;
    overflow-wrap: anywhere; scrollbar-color: var(--line) var(--bg);
  }
  textarea:focus { border-color: var(--accent); outline: none; }
  textarea::placeholder { color: var(--dim); opacity: .8; }
  .paste-actions { display: flex; gap: 10px; margin-top: 8px; flex-wrap: wrap; }
  .preview {
    display: flex; flex-direction: column; gap: 14px;
    padding-top: 14px; border-top: 1px solid var(--line); min-width: 0;
  }
  .summary-line { font-size: 15px; font-weight: 600; color: var(--text); overflow-wrap: anywhere; }
  .meta-line { font-size: 13.5px; color: var(--dim); margin-top: -8px; overflow-wrap: anywhere; }
  .banner {
    padding: 11px 14px; border-radius: 12px; font-size: 14px; line-height: 1.45;
    border: 1px solid var(--line); background: var(--bg); overflow-wrap: anywhere;
  }
  .banner.warn { border-color: rgba(251, 191, 36, .45); color: var(--warn); background: rgba(251, 191, 36, .08); }
  .banner.bad { border-color: rgba(255, 155, 155, .45); color: var(--bad); background: rgba(255, 155, 155, .08); }
  .banner ul { margin: 6px 0 0; padding-left: 18px; display: flex; flex-direction: column; gap: 4px; }
  .group { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .group-title {
    font-size: 12.5px; font-weight: 700; letter-spacing: .04em; text-transform: uppercase;
    color: var(--accent2); margin-top: 4px;
  }
  .diff-list {
    display: flex; flex-direction: column; border: 1px solid var(--line);
    border-radius: 12px; background: var(--bg); overflow: hidden; min-width: 0;
  }
  .diff-row {
    display: grid; grid-template-columns: minmax(0, 1fr); gap: 4px;
    padding: 10px 13px; border-bottom: 1px solid rgba(44, 53, 102, .55); min-width: 0;
  }
  .diff-row:last-child { border-bottom: none; }
  .diff-label { font-weight: 600; font-size: 14.5px; color: var(--text); overflow-wrap: anywhere; }
  .diff-vals {
    display: flex; align-items: baseline; gap: 6px; flex-wrap: wrap;
    font-size: 14px; min-width: 0; overflow-wrap: anywhere;
  }
  .val-before { color: var(--dim); text-decoration: line-through; overflow-wrap: anywhere; }
  .val-arrow { color: var(--dim); }
  .val-after { color: var(--good); font-weight: 600; overflow-wrap: anywhere; }
  @media (min-width: 560px) {
    .diff-row { grid-template-columns: minmax(0, 190px) minmax(0, 1fr); gap: 12px; align-items: baseline; }
  }
  .note-list {
    margin: 0; padding: 10px 14px 10px 28px; border-radius: 12px;
    background: var(--bg); border: 1px solid var(--line);
    color: var(--dim); font-size: 13.5px; display: flex; flex-direction: column; gap: 5px;
    overflow-wrap: anywhere;
  }
  .note-list b { color: var(--text); font-weight: 600; }
  .status {
    display: flex; align-items: flex-start; gap: 10px; min-height: 24px;
    font-size: 14.5px; color: var(--dim); min-width: 0;
  }
  .status.export-status { min-height: 48px; }
  .status.restore-status { min-height: 76px; }
  @media (min-width: 560px) {
    .status.export-status { min-height: 24px; }
    .status.restore-status { min-height: 52px; }
  }
  .status-icon { position: relative; width: 18px; height: 18px; flex: 0 0 18px; margin-top: 2px; }
  .status-icon > * { position: absolute; inset: 0; margin: 0; }
  .status-body { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .status.good { color: var(--good); font-weight: 600; }
  .status.bad { color: var(--bad); }
  .status.wait { color: var(--text); }
  .spin {
    width: 18px; height: 18px; flex: 0 0 18px; border-radius: 50%;
    border: 2.5px solid rgba(143, 124, 248, .25); border-top-color: var(--accent);
    animation: rot .9s linear infinite;
  }
  .off { visibility: hidden; animation: none; }
  @keyframes rot { to { transform: rotate(360deg); } }
  [hidden] { display: none !important; }
</style></head><body><main>
  <header>
    <h1>Settings backup</h1>
    <div class="conn" id="conn"><span class="dot" aria-hidden="true"></span><span id="conntext">__INIT_CONN__</span></div>
  </header>

  <section class="panel" id="panel">
    <div class="state-view" id="closedview"__CLOSED_HIDDEN__>
      <div class="spin" aria-hidden="true"></div>
      <p>Open Settings → System → Back up or restore settings on the TV.</p>
      <small>This page unlocks for your phone or browser once that screen is open.</small>
    </div>

    <div class="state-view" id="takenview"__TAKEN_HIDDEN__>
      <p>Another phone or browser is already connected to this TV session.</p>
      <small>Close and reopen Back up or restore settings on the TV to connect this device instead.</small>
    </div>

    <div class="state-view" id="claimview"__CLAIM_HIDDEN__>
      <p>Enter the code shown on the TV</p>
      <form class="claim-form" id="claimform" novalidate onsubmit="event.preventDefault(); claimWithCode()">
        <input id="codeinput" type="text" inputmode="text" autocomplete="one-time-code"
               autocapitalize="characters" autocorrect="off" spellcheck="false"
               maxlength="12" placeholder="ABCD-EFGH" aria-label="TV backup code">
        <button class="primary full" id="claimbtn" type="submit">Connect</button>
      </form>
      <small id="claimerr" style="color:var(--bad);min-height:18px;"></small>
    </div>

    <div id="workview" hidden>
      <div class="section">
        <div class="sec-head">
          <h2>Back up</h2>
          <button id="exportbtn" type="button">
            <svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>
            Download backup
          </button>
        </div>
        <p class="sub">Saves portable viewer preferences as JSON. Secrets, device identity, access controls, and update trust stay on the TV.</p>
        <div class="status export-status" id="exportstatus" role="status" aria-live="polite">
          <div class="status-body" id="exportstatustext"></div>
        </div>
      </div>

      <div class="section">
        <h2>Restore</h2>
        <p class="sub">Choose a saved backup or raw settings.json. Older files migrate automatically; nothing changes until you press OK on the TV.</p>
        <div class="filebar">
          <label class="pick" tabindex="0" for="file" id="pickbtn">
            <svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
            Choose .json file
          </label>
          <input id="file" type="file" accept=".json,application/json,text/plain" hidden>
          <span class="fname" id="fname">or drop a file here</span>
        </div>
        <details id="pastedetails">
          <summary>Or paste JSON</summary>
          <textarea id="rawjson" autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false"
                    aria-label="Backup JSON" placeholder='{"format":"couchbox-settings","version":2,"settings":{...}}'></textarea>
          <div class="paste-actions">
            <button type="button" id="previewbtn">Preview changes</button>
          </div>
        </details>

        <div class="preview" id="previewbox" hidden>
          <div class="summary-line" id="summaryline"></div>
          <div class="meta-line" id="metaline" hidden></div>
          <div class="banner warn" id="warnbox" hidden></div>
          <div class="banner bad" id="invalidbox" hidden></div>
          <div id="groupsbox" style="display:flex;flex-direction:column;gap:12px;min-width:0;"></div>
          <details id="migratedbox" hidden><summary id="migratedsum"></summary><ul class="note-list" id="migratedlist"></ul></details>
          <details id="excludedbox" hidden><summary id="excludedsum"></summary><ul class="note-list" id="excludedlist"></ul></details>
          <details id="unknownbox" hidden><summary id="unknownsum"></summary><ul class="note-list" id="unknownlist"></ul></details>
          <button class="primary full" id="sendbtn" type="button" disabled>Send to TV to confirm</button>
        </div>

        <div class="status restore-status" id="restorestatus" role="status" aria-live="polite">
          <div class="status-icon" aria-hidden="true">
            <div class="spin off" id="waitspin"></div>
            <svg class="ic off" id="goodicon" viewBox="0 0 24 24"><polyline points="20 6 9 17 4 12"/></svg>
            <svg class="ic off" id="badicon" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
          </div>
          <div class="status-body" id="restorestatustext"></div>
        </div>
      </div>
    </div>
  </section>
</main>
<script>
(() => {
  // Single-claim secret arrives only in the QR fragment (#s=...). Keep it strictly in JS memory
  // and strip it from the address bar immediately; never persist tokens in browser storage or queries.
  let pendingSecret = "";
  let clientToken = "";
  let offerId = "";
  let currentPayload = "";
  let previewRequest = 0;
  let finished = false;
  let claiming = false;
  let sending = false;

  function readHashSecret() {
    const m = location.hash.match(/(?:^#|&)s=([A-Za-z0-9_-]+)/);
    if (m) {
      pendingSecret = m[1];
      finished = false;
      try { history.replaceState(null, "", location.pathname); } catch (e) {}
      return true;
    }
    return false;
  }
  readHashSecret();

  const $ = id => document.getElementById(id);
  const panel = $("panel"), conn = $("conn"), connText = $("conntext");
  const closedView = $("closedview"), takenView = $("takenview"), claimView = $("claimview"), workView = $("workview");
  const codeInput = $("codeinput"), claimBtn = $("claimbtn"), claimErr = $("claimerr");
  const exportBtn = $("exportbtn"), exportStatus = $("exportstatus"), exportStatusText = $("exportstatustext");
  const fileEl = $("file"), pickBtn = $("pickbtn"), fname = $("fname"), rawJson = $("rawjson"), previewBtn = $("previewbtn");
  const previewBox = $("previewbox"), summaryLine = $("summaryline"), metaLine = $("metaline");
  const warnBox = $("warnbox"), invalidBox = $("invalidbox"), groupsBox = $("groupsbox");
  const migratedBox = $("migratedbox"), migratedSum = $("migratedsum"), migratedList = $("migratedlist");
  const excludedBox = $("excludedbox"), excludedSum = $("excludedsum"), excludedList = $("excludedlist");
  const unknownBox = $("unknownbox"), unknownSum = $("unknownsum"), unknownList = $("unknownlist");
  const sendBtn = $("sendbtn"), restoreStatus = $("restorestatus"), restoreStatusText = $("restorestatustext");
  const waitSpin = $("waitspin"), goodIcon = $("goodicon"), badIcon = $("badicon");

  function showView(name) {
    closedView.hidden = name !== "closed";
    takenView.hidden = name !== "taken";
    claimView.hidden = name !== "claim";
    workView.hidden = name !== "work";
    conn.classList.toggle("on", name === "work");
    connText.textContent = name === "work" ? "Connected" : name === "claim" ? "TV ready" : "Not connected";
  }

  function setRestoreStatus(kind, text) {
    restoreStatus.className = "status restore-status" + (kind ? " " + kind : "");
    waitSpin.classList.toggle("off", kind !== "wait");
    goodIcon.classList.toggle("off", kind !== "good");
    badIcon.classList.toggle("off", kind !== "bad");
    restoreStatusText.textContent = text || "";
  }

  function setSessionEnded() {
    offerId = ""; finished = true; clientToken = "";
    conn.classList.remove("on"); connText.textContent = "Session ended";
    exportBtn.disabled = true; sendBtn.disabled = true;
    setRestoreInputsDisabled(true);
  }

  function setRestoreInputsDisabled(disabled) {
    fileEl.disabled = disabled; previewBtn.disabled = disabled; rawJson.disabled = disabled;
    pickBtn.classList.toggle("disabled", disabled);
    pickBtn.setAttribute("aria-disabled", String(disabled));
    pickBtn.tabIndex = disabled ? -1 : 0;
  }

  function setExportStatus(kind, text) {
    exportStatus.className = "status export-status" + (kind ? " " + kind : "");
    exportStatusText.textContent = text || "";
  }

  function authHeaders(extra) {
    return Object.assign({"X-Couchbox-Backup-Token": clientToken}, extra || {});
  }

  async function doClaim(body) {
    if (claiming) return;
    claiming = true; claimBtn.disabled = true; claimErr.textContent = "";
    try {
      const r = await fetch("/backup/claim", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(body),
      });
      const res = await r.json();
      if (!r.ok || !res.ok || !res.token) {
        if (body.secret) pendingSecret = "";
        if (r.status === 409) { showView("taken"); return; }
        if (body.secret) {
          showView(r.status === 403 ? "claim" : "closed");
        }
        claimErr.textContent = res.message || "Couldn't connect.";
        return;
      }
      pendingSecret = "";
      clientToken = res.token;
      codeInput.value = "";
      finished = false;
      clearPreview();
      fileEl.value = "";
      rawJson.value = "";
      fname.textContent = "or drop a file here";
      setExportStatus("", "");
      setRestoreStatus("", "");
      exportBtn.disabled = false;
      setRestoreInputsDisabled(false);
      showView("work");
    } catch (e) {
      claimErr.textContent = "The TV isn't answering.";
    } finally {
      claiming = false; claimBtn.disabled = false;
    }
  }

  window.claimWithCode = () => {
    const val = codeInput.value.trim();
    if (!val) { codeInput.focus(); return; }
    doClaim({code: val});
  };

  exportBtn.addEventListener("click", async () => {
    if (!clientToken) return;
    exportBtn.disabled = true;
    setExportStatus("wait", "Preparing backup…");
    try {
      const r = await fetch("/backup/export", {headers: authHeaders(), cache: "no-store"});
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        setExportStatus("bad", err.message || "Couldn't download backup.");
        if (r.status === 401 || r.status === 403) { clientToken = ""; showView("closed"); }
        return;
      }
      const disp = r.headers.get("Content-Disposition") || "";
      const fm = disp.match(/filename="([^"]+)"/);
      const filename = fm ? fm[1] : "couchbox-settings-backup.json";
      const included = parseInt(r.headers.get("X-Couchbox-Included") || "0", 10);
      const excluded = parseInt(r.headers.get("X-Couchbox-Excluded") || "0", 10);
      const credOmitted = parseInt(r.headers.get("X-Couchbox-Credential-Omitted") || "0", 10);
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = filename;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      let msg = included > 0
        ? "Downloaded " + included + " portable setting" + (included === 1 ? "" : "s") + "."
        : "Downloaded backup (all portable settings are at defaults).";
      const leftOut = excluded + credOmitted;
      if (leftOut > 0) msg += " " + leftOut + " non-portable item" + (leftOut === 1 ? "" : "s") + " omitted.";
      setExportStatus("good", msg);
    } catch (e) {
      setExportStatus("bad", "The TV isn't answering.");
    } finally {
      exportBtn.disabled = finished || !clientToken;
    }
  });

  function clearPreview() {
    previewRequest++;
    currentPayload = "";
    previewBox.hidden = true;
    sendBtn.disabled = true;
    groupsBox.replaceChildren();
  }

  function renderPreview(plan) {
    previewBox.hidden = false;
    summaryLine.textContent = plan.summary || "";
    const metaParts = [];
    if (plan.couchbox) metaParts.push("Couchbox " + plan.couchbox);
    if (plan.source_version) {
      metaParts.push(plan.source_version !== plan.target_version
        ? "Format v" + plan.source_version + " → v" + plan.target_version
        : "Format v" + plan.source_version);
    }
    metaLine.textContent = metaParts.join(" · ");
    metaLine.hidden = !metaParts.length;

    // Warnings
    if (plan.warnings && plan.warnings.length) {
      warnBox.hidden = false;
      warnBox.replaceChildren(...plan.warnings.map(w => { const d = document.createElement("div"); d.textContent = w; return d; }));
    } else {
      warnBox.hidden = true;
    }

    // Invalid fields (all reported at once)
    if (plan.invalid && plan.invalid.length) {
      invalidBox.hidden = false;
      const head = document.createElement("div");
      head.style.fontWeight = "650";
      head.textContent = plan.invalid.length + " invalid setting" + (plan.invalid.length === 1 ? "" : "s") + " must be fixed before restoring:";
      const ul = document.createElement("ul");
      for (const inv of plan.invalid) {
        const li = document.createElement("li");
        li.textContent = inv.error || (inv.label + ": invalid");
        ul.appendChild(li);
      }
      invalidBox.replaceChildren(head, ul);
    } else {
      invalidBox.hidden = true;
    }

    // Changes grouped by Settings page
    groupsBox.replaceChildren();
    const byPage = new Map();
    for (const ch of (plan.changes || [])) {
      const pg = ch.page_label || ch.page || "Settings";
      if (!byPage.has(pg)) byPage.set(pg, []);
      byPage.get(pg).push(ch);
    }
    for (const [pg, items] of byPage.entries()) {
      const g = document.createElement("div"); g.className = "group";
      const t = document.createElement("div"); t.className = "group-title"; t.textContent = pg;
      const list = document.createElement("div"); list.className = "diff-list";
      for (const ch of items) {
        const row = document.createElement("div"); row.className = "diff-row";
        const lbl = document.createElement("div"); lbl.className = "diff-label"; lbl.textContent = ch.label;
        const vals = document.createElement("div"); vals.className = "diff-vals";
        const b = document.createElement("span"); b.className = "val-before"; b.textContent = ch.before_text;
        const ar = document.createElement("span"); ar.className = "val-arrow"; ar.textContent = "→";
        const a = document.createElement("span"); a.className = "val-after"; a.textContent = ch.after_text;
        vals.append(b, ar, a);
        row.append(lbl, vals);
        list.appendChild(row);
      }
      g.append(t, list);
      groupsBox.appendChild(g);
    }

    // Disclosures: migrated, excluded, unknown
    const mig = plan.migrated || [];
    migratedBox.hidden = !mig.length;
    if (mig.length) {
      migratedSum.textContent = "Migrated (" + mig.length + ")";
      migratedList.replaceChildren(...mig.map(x => {
        const li = document.createElement("li");
        const b = document.createElement("b"); b.textContent = x.label + ": ";
        li.append(b, x.note);
        return li;
      }));
    }
    const exc = plan.excluded || [];
    excludedBox.hidden = !exc.length;
    if (exc.length) {
      excludedSum.textContent = "Excluded — stays on this box (" + exc.length + ")";
      excludedList.replaceChildren(...exc.map(x => {
        const li = document.createElement("li");
        const b = document.createElement("b"); b.textContent = x.label + ": ";
        li.append(b, x.reason);
        return li;
      }));
    }
    const unk = plan.unknown || [];
    unknownBox.hidden = !unk.length;
    if (unk.length) {
      unknownSum.textContent = "Unknown settings skipped (" + unk.length + ")";
      unknownList.replaceChildren(...unk.map(k => {
        const li = document.createElement("li"); li.textContent = k; return li;
      }));
    }

    sendBtn.disabled = !plan.can_apply || !!offerId;
  }

  async function runPreview(text) {
    if (!clientToken || finished || sending || offerId) return;
    if (!text.trim()) { clearPreview(); setRestoreStatus("bad", "Choose a backup file or paste JSON first."); return; }
    if (new Blob([text]).size > 262144) { clearPreview(); setRestoreStatus("bad", "Backup file is too large (max 256 KB)."); return; }
    setRestoreStatus("wait", "Checking backup…");
    clearPreview();
    const request = previewRequest;
    try {
      const r = await fetch("/backup/preview", {
        method: "POST",
        headers: authHeaders({"Content-Type": "application/json; charset=utf-8"}),
        body: text,
      });
      const res = await r.json();
      if (request !== previewRequest || !clientToken || finished) return;
      if (!r.ok || !res.ok) {
        setRestoreStatus("bad", res.message || "Couldn't read that backup.");
        if (r.status === 401 || r.status === 403) { clientToken = ""; showView("closed"); }
        return;
      }
      setRestoreStatus("", "");
      currentPayload = text;
      renderPreview(res);
      requestAnimationFrame(() => {
        try { summaryLine.scrollIntoView({block: "start", behavior: "instant"}); } catch (e) {}
      });
    } catch (e) {
      if (request === previewRequest) setRestoreStatus("bad", "The TV isn't answering.");
    }
  }

  function loadFile(f) {
    if (!f || !clientToken || finished || sending || offerId) return;
    clearPreview();
    const request = previewRequest;
    if (f.size > 262144) { clearPreview(); setRestoreStatus("bad", "Backup file is too large (max 256 KB)."); return; }
    fname.textContent = f.name;
    const reader = new FileReader();
    reader.onload = () => {
      if (request !== previewRequest) return;
      const txt = String(reader.result || "");
      rawJson.value = txt;
      runPreview(txt);
    };
    reader.readAsText(f);
  }

  pickBtn.addEventListener("keydown", ev => { if (!fileEl.disabled && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); fileEl.click(); } });
  fileEl.addEventListener("change", () => loadFile(fileEl.files[0]));
  previewBtn.addEventListener("click", () => runPreview(rawJson.value));
  rawJson.addEventListener("input", () => {
    if (!sending && !offerId) { clearPreview(); setRestoreStatus("", ""); }
  });
  for (const ev of ["dragenter", "dragover"]) panel.addEventListener(ev, e => { e.preventDefault(); if (clientToken && !finished) panel.classList.add("drag"); });
  for (const ev of ["dragleave", "drop"]) panel.addEventListener(ev, e => { e.preventDefault(); panel.classList.remove("drag"); });
  panel.addEventListener("drop", e => { if (clientToken && !finished && e.dataTransfer.files.length) loadFile(e.dataTransfer.files[0]); });

  sendBtn.addEventListener("click", async () => {
    if (!clientToken || !currentPayload || sending) return;
    sending = true; sendBtn.disabled = true; finished = false;
    setRestoreInputsDisabled(true);
    setRestoreStatus("wait", "Sending to TV…");
    try {
      const r = await fetch("/backup/offer", {
        method: "POST",
        headers: authHeaders({"Content-Type": "application/json; charset=utf-8"}),
        body: currentPayload,
      });
      const res = await r.json();
      if (!r.ok || !res.ok) {
        setRestoreStatus("bad", res.message || "Couldn't send backup to TV.");
        if (r.status === 401 || r.status === 403) { clientToken = ""; showView("closed"); }
        else sendBtn.disabled = false;
        return;
      }
      offerId = res.offer_id || "";
      setRestoreStatus("wait", "Waiting for OK on the TV…");
    } catch (e) {
      setRestoreStatus("bad", "The TV isn't answering.");
      sendBtn.disabled = false;
    } finally {
      sending = false;
      if (!offerId && clientToken && !finished) setRestoreInputsDisabled(false);
    }
  });

  async function poll() {
    if (document.hidden || claiming || sending) return;
    const token = clientToken, offer = offerId;
    try {
      const q = offerId ? "?id=" + encodeURIComponent(offerId) : "";
      const headers = clientToken ? authHeaders() : {};
      const r = await fetch("/backup/status" + q, {headers, cache: "no-store"});
      if (!r.ok) return;
      const st = await r.json();
      if (claiming || sending || token !== clientToken || offer !== offerId) return;
      if (offerId && st.offer) {
        const o = st.offer;
        if (o.status === "applying") {
          setRestoreStatus("wait", o.message || "Applying settings on the TV…");
          exportBtn.disabled = true; sendBtn.disabled = true;
          return;
        }
        if (o.status !== "waiting") {
          const notes = (o.notes || []).length ? " " + o.notes.join(" ") : "";
          setRestoreStatus(o.status === "applied" ? "good" : "bad", (o.message || "") + notes);
          setSessionEnded();
          return;
        }
      }
      if (clientToken) {
        if (!st.authorized) {
          if (offerId) {
            setRestoreStatus("bad", "Closed on the TV.");
            setSessionEnded();
            return;
          }
          clientToken = "";
          showView(st.open ? (st.claimed ? "taken" : "claim") : "closed");
        }
        return;
      }
      if (finished) return;
      if (pendingSecret && st.open && !st.claimed) {
        await doClaim({secret: pendingSecret});
        return;
      }
      if (!st.open) showView("closed");
      else if (st.claimed) showView("taken");
      else showView("claim");
    } catch (e) {}
  }

  poll();
  setInterval(poll, 1500);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });
  window.addEventListener("hashchange", () => { if (readHashSecret() && !clientToken) poll(); });
})();
</script></body></html>
"""
