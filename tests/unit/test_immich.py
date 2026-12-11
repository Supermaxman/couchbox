"""The Immich app's back end & QML restoration against a synthetic fake Immich v3.4.2 server:
fail-closed read-only API key minting + immediate session logout, overprivileged/under-scoped
key refusal, timeline visibility filtering, Memories today + recent fallback, local 127.0.0.1
relay security & Range streaming, demo mode, and Back-key exact spot restoration."""

import http.server
import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

from couchbox.services import immich

ASSET_1 = "11111111-1111-4111-8111-111111111111"
ASSET_2 = "22222222-2222-4222-8222-222222222222"
ASSET_LOCKED = "33333333-3333-4333-8333-333333333333"
ASSET_ARCHIVE = "44444444-4444-4444-8444-444444444444"
ASSET_TRASHED = "55555555-5555-4555-8555-555555555555"
ASSET_NOPREVIEW = "66666666-6666-4666-8666-666666666666"


class FakeImmich:
    def __init__(self):
        self.sessions: set[str] = set()
        self.logged_out: list[str] = []
        self.pause_preview = False
        self.preview_requested = threading.Event()
        self.resume_preview = threading.Event()
        self.api_keys: dict[str, dict] = {}
        self.allow_key_create = True
        self.allow_logout = True
        self.created_key_perms_override: list[str] | None = None
        self.password_login = True
        self.memories_today: list[dict] = []
        self.memories_past: list[dict] = []
        self.got: list[tuple[str, str | None]] = []
        self._seq = 0
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=b"", ctype="application/json", headers=()):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in headers:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def _bearer(self):
                a = self.headers.get("Authorization", "")
                return a[7:].strip() if a.startswith("Bearer ") else ""

            def _key(self):
                return self.headers.get("x-api-key", "").strip()

            def _check_read_auth(self, needed_perms):
                k = self._key()
                if k and k in fake.api_keys:
                    perms = set(fake.api_keys[k]["permissions"])
                    if "all" in perms or set(needed_perms) <= perms:
                        return "ok"
                    return "forbidden"
                tok = self._bearer()
                if tok and tok in fake.sessions:
                    return "ok"
                return "unauth"

            def do_POST(self):
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                if self.path == "/api/auth/login":
                    if not fake.password_login:
                        return self._send(401, b'{"message":"Password login disabled"}')
                    if body == {"email": "alex@example.com", "password": "pw"}:
                        fake._seq += 1
                        tok = f"sess-{fake._seq}"
                        fake.sessions.add(tok)
                        return self._send(
                            200,
                            json.dumps(
                                {
                                    "accessToken": tok,
                                    "userId": "u-1",
                                    "userEmail": "alex@example.com",
                                    "name": "Alex",
                                }
                            ).encode(),
                            headers=[("Set-Cookie", f"immich_access_token={tok}; Path=/; HttpOnly")],
                        )
                    return self._send(401, b'{"message":"Incorrect email or password"}')
                if self.path == "/api/auth/logout":
                    if not fake.allow_logout:
                        return self._send(503)
                    tok = self._bearer()
                    if tok in fake.sessions:
                        fake.sessions.remove(tok)
                        fake.logged_out.append(tok)
                        return self._send(200, b'{"successful":true,"redirectUri":""}')
                    return self._send(401, b'{"message":"Unauthorized"}')
                if self.path == "/api/api-keys":
                    tok = self._bearer()
                    if tok not in fake.sessions:
                        return self._send(401, b'{"message":"Unauthorized"}')
                    if not fake.allow_key_create:
                        return self._send(403, b'{"message":"API key creation disabled"}')
                    fake._seq += 1
                    secret = f"immich-ro-secret-{fake._seq}"
                    perms = fake.created_key_perms_override if fake.created_key_perms_override is not None else body.get("permissions", [])
                    meta = {
                        "id": f"key-{fake._seq}",
                        "name": body.get("name", "API Key"),
                        "permissions": perms,
                    }
                    fake.api_keys[secret] = meta
                    return self._send(201, json.dumps({**meta, "secret": secret}).encode())
                self._send(404)

            def do_GET(self):
                u = urllib.parse.urlsplit(self.path)
                qs = urllib.parse.parse_qs(u.query)
                fake.got.append((self.path, self.headers.get("Range")))

                if u.path == "/api/server/version":
                    return self._send(200, b'{"major":3,"minor":4,"patch":2}')
                if u.path == "/api/server/features":
                    return self._send(200, json.dumps({"passwordLogin": fake.password_login, "oauth": not fake.password_login}).encode())
                if u.path == "/api/api-keys/me":
                    # Immich authenticates a session cookie ahead of x-api-key. This
                    # endpoint needs the key itself, even immediately after password login.
                    if self.headers.get("Cookie") or self._bearer():
                        return self._send(400, b'{"message":"Not authenticated with an API key"}')
                    k = self._key()
                    if k in fake.api_keys:
                        return self._send(200, json.dumps(fake.api_keys[k]).encode())
                    return self._send(401, b'{"message":"Invalid API key"}')
                if u.path == "/api/users/me":
                    st = self._check_read_auth(["user.read"])
                    if st != "ok":
                        return self._send(401 if st == "unauth" else 403)
                    return self._send(200, b'{"id":"u-1","email":"alex@example.com","name":"Alex"}')
                if u.path.startswith("/api/assets/"):
                    if not self._key() or self._bearer() or self.headers.get("Cookie") or fake.sessions:
                        return self._send(401)
                    if fake.pause_preview and qs.get("size") == ["preview"]:
                        fake.preview_requested.set()
                        if not fake.resume_preview.wait(8):
                            return self._send(504)
                if u.path == "/api/memories":
                    st = self._check_read_auth(["memory.read"])
                    if st != "ok":
                        return self._send(401 if st == "unauth" else 403)
                    rows = fake.memories_today if "for" in qs else fake.memories_past
                    return self._send(200, json.dumps(rows).encode())
                if u.path == "/api/timeline/buckets":
                    st = self._check_read_auth(["asset.read", "timeline.read"])
                    if st != "ok":
                        return self._send(401 if st == "unauth" else 403)
                    return self._send(200, json.dumps([{"timeBucket": "2026-12-01", "count": 2}]).encode())
                if u.path == "/api/timeline/bucket":
                    st = self._check_read_auth(["asset.read", "timeline.read"])
                    if st != "ok":
                        return self._send(401 if st == "unauth" else 403)
                    # Intentionally mix valid timeline assets with locked/archive/trashed fixtures
                    # to prove client-side defense-in-depth drops all non-timeline/trashed entries.
                    payload = {
                        "id": [ASSET_1, ASSET_2, ASSET_LOCKED, ASSET_ARCHIVE, ASSET_TRASHED],
                        "isImage": [True, False, True, True, True],
                        "ratio": [1.5, 1.778, 1.5, 1.5, 1.5],
                        "fileCreatedAt": [
                            "2026-12-10T23:15:00.000Z",
                            "2026-12-09T20:00:00.000Z",
                            "2026-12-08T12:00:00.000Z",
                            "2026-12-07T12:00:00.000Z",
                            "2026-12-06T12:00:00.000Z",
                        ],
                        "localOffsetHours": [-8, -8, -8, -8, -8],
                        "duration": [None, 18400, None, None, None],
                        "visibility": ["timeline", "timeline", "locked", "archive", "timeline"],
                        "isTrashed": [False, False, False, False, True],
                        "city": ["Pacific Coast", "Cascade Ridge", "Hidden", "Hidden", "Hidden"],
                        "country": ["US", "US", "US", "US", "US"],
                    }
                    return self._send(200, json.dumps(payload).encode())
                if u.path.startswith("/api/assets/") and u.path.endswith("/thumbnail"):
                    st = self._check_read_auth(["asset.view"])
                    if st != "ok":
                        return self._send(401 if st == "unauth" else 403)
                    aid = u.path.split("/")[3]
                    sz = (qs.get("size") or ["thumbnail"])[0]
                    if aid == ASSET_NOPREVIEW and sz == "preview":
                        return self._send(404, b"no preview")
                    return self._send(200, f"IMG:{aid}:{sz}".encode(), "image/webp")
                if u.path.startswith("/api/assets/") and u.path.endswith("/video/playback"):
                    st = self._check_read_auth(["asset.view"])
                    if st != "ok":
                        return self._send(401 if st == "unauth" else 403)
                    body = bytes(range(256)) * 8
                    rng = self.headers.get("Range")
                    if rng and rng.startswith("bytes="):
                        a, b = rng.removeprefix("bytes=").split("-")
                        start = int(a)
                        end = int(b) if b else len(body) - 1
                        part = body[start : end + 1]
                        return self._send(
                            206,
                            part,
                            "video/mp4",
                            [("Content-Range", f"bytes {start}-{start + len(part) - 1}/{len(body)}"), ("Accept-Ranges", "bytes")],
                        )
                    return self._send(200, body, "video/mp4", [("Accept-Ranges", "bytes")])
                self._send(404)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    s = FakeImmich()
    yield s
    s.srv.shutdown()


def test_login_mints_readonly_key_logs_out_session_and_stores_private(server, tmp_path):
    im = immich.Immich(server.url)
    assert not im.status()["signedIn"]
    with pytest.raises(RuntimeError, match="didn't work"):
        im.login("alex@example.com", "wrong")

    st = im.login("alex@example.com", "pw")
    assert st["signedIn"] is True and st["user"] == "Alex" and st["readOnly"] is True
    # Temporary password session was immediately revoked
    assert server.sessions == set()
    assert len(server.logged_out) == 1

    p = tmp_path / ".local/share/couchbox-immich/session.json"
    assert p.stat().st_mode & 0o777 == 0o600
    assert p.parent.stat().st_mode & 0o777 == 0o700
    stored = json.loads(p.read_text())
    assert stored["kind"] == "api_key"
    assert set(stored["permissions"]) == set(immich.READ_PERMISSIONS)
    assert "password" not in stored and "accessToken" not in stored and "pw" not in p.read_text()

    # Session is bound to the configured URL
    assert immich.Immich(server.url).signed_in
    assert not immich.Immich("https://other.example").signed_in


def test_login_fails_closed_when_api_key_creation_disallowed(server, tmp_path):
    server.allow_key_create = False
    im = immich.Immich(server.url)
    with pytest.raises(RuntimeError, match="read-only device key"):
        im.login("alex@example.com", "pw")
    # Temporary session must still be logged out and nothing written to disk
    assert server.sessions == set()
    assert len(server.logged_out) == 1
    assert not im.signed_in
    assert not (tmp_path / ".local/share/couchbox-immich/session.json").exists()


def test_login_requires_confirmation_that_the_temporary_session_ended(server, tmp_path):
    server.allow_logout = False
    im = immich.Immich(server.url)
    with pytest.raises(RuntimeError, match="confirm sign-out"):
        im.login("alex@example.com", "pw")
    assert not im.signed_in
    assert not im.s.cookies
    assert not (tmp_path / ".local/share/couchbox-immich/session.json").exists()


def test_login_fails_closed_if_server_grants_overprivileged_key(server, tmp_path):
    server.created_key_perms_override = ["all"]
    im = immich.Immich(server.url)
    with pytest.raises(RuntimeError, match="extra permissions"):
        im.login("alex@example.com", "pw")
    assert server.sessions == set()
    assert len(server.logged_out) == 1
    assert not im.signed_in
    assert not (tmp_path / ".local/share/couchbox-immich/session.json").exists()


def test_api_key_login_refuses_overprivileged_and_underscoped_keys(server, tmp_path):
    server.api_keys["key-all"] = {"id": "k1", "name": "Admin", "permissions": ["all"]}
    server.api_keys["key-delete"] = {"id": "k2", "name": "Write", "permissions": [*immich.READ_PERMISSIONS, "asset.delete"]}
    server.api_keys["key-download"] = {"id": "k3", "name": "DL", "permissions": [*immich.READ_PERMISSIONS, "asset.download"]}
    server.api_keys["key-missing"] = {"id": "k4", "name": "Partial", "permissions": ["asset.read", "asset.view"]}
    server.api_keys["key-ok"] = {"id": "k5", "name": "TV Read-Only", "permissions": list(immich.READ_PERMISSIONS)}

    im = immich.Immich(server.url)
    for bad in ("key-all", "key-delete", "key-download"):
        with pytest.raises(RuntimeError, match="extra permissions"):
            im.login_api_key(bad)
    with pytest.raises(RuntimeError, match="missing read permissions"):
        im.login_api_key("key-missing")
    with pytest.raises(RuntimeError, match="didn't work"):
        im.login_api_key("key-unknown")
    assert not (tmp_path / ".local/share/couchbox-immich/session.json").exists()

    st = im.login_api_key("key-ok")
    assert st["signedIn"] is True and st["keyName"] == "TV Read-Only"
    assert (tmp_path / ".local/share/couchbox-immich/session.json").exists()


def test_tampered_session_file_rejected_on_startup(server, tmp_path):
    d = tmp_path / ".local/share/couchbox-immich"
    d.mkdir(parents=True)
    # Full session token or extra permission must never be accepted from disk
    (d / "session.json").write_text(
        json.dumps({"url": server.url, "kind": "session", "key": "x", "permissions": list(immich.READ_PERMISSIONS)})
    )
    assert not immich.Immich(server.url).signed_in
    (d / "session.json").write_text(
        json.dumps({"url": server.url, "kind": "api_key", "key": "x", "permissions": [*immich.READ_PERMISSIONS, "asset.delete"]})
    )
    assert not immich.Immich(server.url).signed_in


def test_sign_out_and_401_wipe_session_and_show_revocation_hint(server, tmp_path):
    im = immich.Immich(server.url)
    im.login("alex@example.com", "pw")
    p = tmp_path / ".local/share/couchbox-immich/session.json"
    assert p.exists()

    out = im.sign_out()
    assert not out["signedIn"] and not p.exists()
    assert "Couchbox TV (" in out["revokedHint"] and "Account Settings → API Keys" in out["revokedHint"]

    # Revoked key on server -> 401 wipes local session and asks to sign in again
    im.login("alex@example.com", "pw")
    server.api_keys.clear()
    with pytest.raises(immich.SignInNeeded, match="expired or was revoked"):
        im.recent()
    assert not im.signed_in and not p.exists()


def test_signout_cancels_pending_preview_and_retires_its_url(server):
    im = immich.Immich(server.url)
    im.login("alex@example.com", "pw")
    preview = im.relay_url(f"preview/{ASSET_1}")
    server.pause_preview = True
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(urllib.request.urlopen, preview, timeout=10)
            try:
                assert server.preview_requested.wait(3)
                im.sign_out()
                im.login("alex@example.com", "pw")
            finally:
                server.resume_preview.set()
            with pytest.raises(urllib.error.HTTPError) as expired:
                pending.result(timeout=5)
            assert expired.value.code == 401
        with pytest.raises(urllib.error.HTTPError) as retired:
            urllib.request.urlopen(preview)
        assert retired.value.code == 404
        with urllib.request.urlopen(im.relay_url(f"preview/{ASSET_1}")) as current:
            assert current.headers["Cache-Control"] == "no-store"
            assert current.read() == f"IMG:{ASSET_1}:preview".encode()
    finally:
        im.relay.close()


def test_recent_enforces_timeline_visibility_and_normalizes_columnar_data(server):
    im = immich.Immich(server.url)
    im.login("alex@example.com", "pw")
    r = im.recent()

    # Verify server received visibility=timeline&isTrashed=false
    bucket_calls = [p for p, _ in server.got if p.startswith("/api/timeline/bucket")]
    assert bucket_calls and all("visibility=timeline" in p and "isTrashed=false" in p for p in bucket_calls)

    # Locked, archived, and trashed fixtures must never appear
    ids = [x["id"] for x in r["items"]]
    assert ids == [ASSET_1, ASSET_2]
    assert r["items"][0]["kind"] == "image" and r["items"][0]["dateLabel"] == "Dec 10, 2026"
    assert r["items"][0]["timeLabel"] == "3:15 PM" and "T" not in r["items"][0]["dateLabel"]
    assert r["items"][1]["kind"] == "video" and r["items"][1]["durationLabel"] == "0:18" and r["items"][1]["video"]


def test_memories_today_recent_fallback_and_visibility_filtering(server):
    server.memories_today = [
        {
            "id": "m-today",
            "type": "on_this_day",
            "data": {"year": 2023},
            "assets": [
                {
                    "id": ASSET_1,
                    "type": "IMAGE",
                    "localDateTime": "2023-12-10T16:18:00.000Z",
                    "visibility": "timeline",
                    "isTrashed": False,
                    "exifInfo": {"city": "Pacific Coast", "state": "California"},
                },
                {
                    "id": ASSET_2,
                    "type": "VIDEO",
                    "localDateTime": "2023-12-10T17:00:00.000Z",
                    "duration": "0:00:42.100",
                    "visibility": "timeline",
                    "isTrashed": False,
                },
                {"id": ASSET_LOCKED, "type": "IMAGE", "visibility": "locked", "isTrashed": False},
                {"id": "77777777-7777-4777-8777-777777777777", "type": "IMAGE", "visibility": "hidden", "isTrashed": False},
                {"id": ASSET_TRASHED, "type": "IMAGE", "visibility": "timeline", "isTrashed": True},
            ],
        }
    ]
    server.memories_past = [
        server.memories_today[0],  # duplicate should be deduplicated
        {
            "id": "m-past",
            "type": "on_this_day",
            "data": {"year": 2024},
            "assets": [{"id": ASSET_2, "type": "IMAGE", "localDateTime": "2024-10-05T10:00:00", "visibility": "timeline"}],
        },
    ]
    im = immich.Immich(server.url)
    im.login("alex@example.com", "pw")
    res = im.memories()
    assert res["todayCount"] == 1
    assert [m["id"] for m in res["items"]] == ["m-today", "m-past"]
    assert [a["id"] for a in res["items"][0]["assets"]] == [ASSET_1, ASSET_2]
    assert res["items"][0]["assets"][1]["durationLabel"] == "0:42"
    assert res["items"][0]["today"] is True and res["items"][1]["today"] is False

    # Empty memories
    server.memories_today = []
    server.memories_past = []
    assert im.memories() == {"items": [], "todayCount": 0}


def test_relay_security_preview_fallback_and_video_ranges(server):
    im = immich.Immich(server.url)
    im.login("alex@example.com", "pw")

    assert urllib.request.urlopen(im.relay_url(f"thumb/{ASSET_1}")).read() == f"IMG:{ASSET_1}:thumbnail".encode()
    assert urllib.request.urlopen(im.relay_url(f"preview/{ASSET_1}")).read() == f"IMG:{ASSET_1}:preview".encode()
    # Preview 404 falls back cleanly to thumbnail
    assert urllib.request.urlopen(im.relay_url(f"preview/{ASSET_NOPREVIEW}")).read() == f"IMG:{ASSET_NOPREVIEW}:thumbnail".encode()

    # Video Range passthrough for mpv
    req = urllib.request.Request(im.relay_url(f"video/{ASSET_2}"), headers={"Range": "bytes=256-511"})
    with urllib.request.urlopen(req) as r:
        assert r.status == 206 and r.headers["Content-Range"] == "bytes 256-511/2048"
        assert r.read() == bytes(range(256))

    base_host = im.relay.base.rsplit("/", 1)[0]
    # Wrong path secret -> 404
    with pytest.raises(urllib.error.HTTPError) as e1:
        urllib.request.urlopen(f"{base_host}/wrong-secret/thumb/{ASSET_1}")
    assert e1.value.code == 404
    # Path traversal / non-UUID -> 400
    with pytest.raises(urllib.error.HTTPError) as e2:
        urllib.request.urlopen(im.relay_url("thumb/not-a-uuid"))
    assert e2.value.code == 400
    # Unlisted route -> 404
    with pytest.raises(urllib.error.HTTPError) as e3:
        urllib.request.urlopen(im.relay_url(f"original/{ASSET_1}"))
    assert e3.value.code == 404
    # Non-GET method -> 405
    with pytest.raises(urllib.error.HTTPError) as e4:
        urllib.request.urlopen(urllib.request.Request(im.relay_url(f"thumb/{ASSET_1}"), method="DELETE"))
    assert e4.value.code == 405


def test_probe_demo_mode_and_prefs(server, tmp_path):
    im = immich.Immich(server.url)
    p = im.probe()
    assert p["reachable"] and p["version"] == "3.4.2" and p["passwordLogin"] is True

    server.password_login = False
    p2 = im.probe()
    assert p2["reachable"] and p2["passwordLogin"] is False and p2["oauth"] is True

    assert im.set_prefs({"slideshowSeconds": 15, "showInfo": False}) == {"slideshowSeconds": 15, "showInfo": False}
    assert immich.Immich(server.url).get_prefs() == {"slideshowSeconds": 15, "showInfo": False}
    assert (tmp_path / ".local/share/couchbox-immich/prefs.json").stat().st_mode & 0o777 == 0o600

    # Demo mode works with zero server and serves synthetic SVG art via relay
    d = immich.Immich("", demo=True)
    assert d.signed_in
    mems = d.memories()
    assert len(mems["items"]) == 4
    svg = urllib.request.urlopen(mems["items"][0]["cover"]).read()
    assert svg.startswith(b"<svg")
    assert d.recent()["items"]
    assert immich.Immich("", demo=True, demo_mode="empty-memories").memories()["items"] == []
    assert immich.Immich("", demo=True, demo_mode="empty-recent").recent()["items"] == []
    with pytest.raises(RuntimeError, match="Can't reach Immich"):
        immich.Immich("", demo=True, demo_mode="offline").memories()
    if d.relay:
        d.relay.close()


def test_qml_back_restores_exact_card_and_scroll_position():
    """Opening a photo from Recent or a Memory, stepping forward in the fullscreen viewer, and
    pressing Back twice (hide HUD, then exit viewer) must return to the exact card index and
    scroll offset."""
    import os
    import time
    from pathlib import Path

    pytest.importorskip("PySide6.QtQuick")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QUrl, Signal, Slot
    from PySide6.QtGui import QGuiApplication, QKeyEvent
    from PySide6.QtQml import QQmlApplicationEngine

    repo = Path(__file__).resolve().parents[2]
    ui = repo / "ui"

    class DemoBackend(QObject):
        reply = Signal(int, str)
        expired = Signal(str)

        def __init__(self):
            super().__init__()
            self.im = immich.Immich("", demo=True)
            self.delay_library = False
            self.delayed_replies = []

        @Slot(int, str, str)
        def call(self, rid, op, args):
            a = json.loads(args or "{}")
            ops = {
                "status": self.im.status,
                "probe": self.im.probe,
                "prefs": self.im.get_prefs,
                "setPrefs": lambda: self.im.set_prefs(a),
                "memories": self.im.memories,
                "recent": lambda: self.im.recent(a.get("bucketIndex", 0), a.get("minItems", 48), a.get("refresh", False)),
                "signout": self.im.sign_out,
            }
            payload = json.dumps(ops[op]())
            if self.delay_library and op in ("memories", "recent"):
                self.delayed_replies.append((rid, payload))
            else:
                self.reply.emit(rid, payload)

    class DummyControl(QObject):
        command = Signal(str)

        @Slot(str)
        def setState(self, js):
            pass

    app = QGuiApplication.instance() or QGuiApplication(["couchbox-immich", "--demo"])
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(ui))
    engine.addImportPath(str(ui / "stubs"))
    be = DemoBackend()
    ctl = DummyControl()
    ctx = engine.rootContext()
    ctx.setContextProperty("backend", be)
    ctx.setContextProperty("control", ctl)
    ctx.setContextProperty("shooter", QObject())
    ctx.setContextProperty("mpris", None)
    ctx.setContextProperty("demo", True)
    ctx.setContextProperty("noVideo", True)
    engine.load(QUrl.fromLocalFile(str(ui / "immich/Main.qml")))
    assert engine.rootObjects()
    win = engine.rootObjects()[0]
    win.setVisibility(win.Visibility.Windowed)
    win.resize(1920, 1080)

    def pump(ms=80):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    def press(key):
        for t in (QEvent.KeyPress, QEvent.KeyRelease):
            QCoreApplication.sendEvent(win, QKeyEvent(t, key, Qt.NoModifier))
        pump(60)

    pump(200)
    mem_page = win.findChild(QObject, "memoriesPage")
    mem_detail = win.findChild(QObject, "memoryDetail")
    recent_page = win.findChild(QObject, "recentPage")
    viewer = win.findChild(QObject, "viewer")

    # 1. Start on Memories card 0, move to card 1, open MemoryDetail, move to tile 2, open Viewer
    assert mem_page.property("zone") == 1 and mem_page.property("mi") == 0
    press(Qt.Key_Right)
    assert mem_page.property("mi") == 1
    press(Qt.Key_Return)
    assert win.property("detailOpen") is True
    assert mem_detail.property("ci") == 0
    press(Qt.Key_Right)
    press(Qt.Key_Right)
    assert mem_detail.property("ci") == 2
    press(Qt.Key_Return)
    assert win.property("viewerOpen") is True and viewer.property("index") == 2 and viewer.property("hudVisible") is True

    # Step in viewer (HUD hidden first via Back, then Left/Right steps cleanly, then Back exits)
    press(Qt.Key_Escape)  # hides HUD
    assert win.property("viewerOpen") is True and viewer.property("hudVisible") is False
    press(Qt.Key_Right)  # steps to slide 0 (wraps around 3-item memory)
    assert viewer.property("index") == 0
    press(Qt.Key_Escape)  # exits viewer back to exact tile ci == 2
    assert win.property("viewerOpen") is False and win.property("detailOpen") is True
    assert mem_detail.property("ci") == 2

    # Back from MemoryDetail returns to MemoriesPage at exact mi == 1
    press(Qt.Key_Escape)
    assert win.property("detailOpen") is False
    assert mem_page.property("zone") == 1 and mem_page.property("mi") == 1

    # 2. Switch to Recent via rail, scroll down to row 4 col 2 (ci == 13), open Viewer, step, Back twice
    press(Qt.Key_Left)  # mi -> 0
    press(Qt.Key_Left)  # to rail
    press(Qt.Key_Down)  # Recent in rail
    press(Qt.Key_Return)
    assert win.property("section") == 1
    press(Qt.Key_Down)  # ci -> 4
    press(Qt.Key_Down)  # ci -> 8
    press(Qt.Key_Down)  # ci -> 12 (scrolls recentFlick)
    press(Qt.Key_Right)  # ci -> 13
    pump(260)  # let smooth scroll animation settle
    recent_flick = recent_page.findChild(QObject, "recentFlick")
    scroll_before = recent_flick.property("contentY")
    assert recent_page.property("ci") == 13 and scroll_before > 0
    press(Qt.Key_Return)  # open viewer on index 13 (photo)
    assert win.property("viewerOpen") is True and viewer.property("index") == 13
    press(Qt.Key_Escape)  # hide HUD
    press(Qt.Key_Left)  # step to photo index 12
    assert viewer.property("index") == 12 and viewer.property("isVideo") is False
    press(Qt.Key_Escape)  # exit viewer -> exact spot ci == 13 and exact scroll offset preserved
    pump(120)
    assert win.property("viewerOpen") is False and win.property("section") == 1
    assert recent_page.property("ci") == 13
    assert recent_flick.property("contentY") == pytest.approx(scroll_before, abs=1.0)

    # 3. Stepping from photo (13) to video (14) shows video controls; Back hides them, next Back restores exact spot
    press(Qt.Key_Return)
    assert win.property("viewerOpen") is True and viewer.property("index") == 13
    press(Qt.Key_Escape)  # hide photo HUD
    press(Qt.Key_Right)  # step to video index 14
    assert viewer.property("index") == 14 and viewer.property("isVideo") is True
    press(Qt.Key_Escape)  # hide video PlayerControls
    assert win.property("viewerOpen") is True
    press(Qt.Key_Escape)  # exit video viewer -> exact spot ci == 13 and exact scroll offset preserved
    pump(120)
    assert win.property("viewerOpen") is False and win.property("section") == 1
    assert recent_page.property("ci") == 13
    assert recent_flick.property("contentY") == pytest.approx(scroll_before, abs=1.0)

    # A slow previous-account response must not recreate either the gallery or
    # the hidden preloaded photo after the sign-in screen has appeared.
    press(Qt.Key_Return)
    assert viewer.property("item").toVariant()
    be.delay_library = True
    win.loadMemoriesAndPreview()
    assert len(be.delayed_replies) == 2
    win.signOutNow()
    for rid, payload in be.delayed_replies:
        be.reply.emit(rid, payload)
    pump(100)
    assert win.property("mode") == "signin" and not win.property("viewerOpen")
    assert not viewer.property("list").toVariant()
    assert not win.findChild(QObject, "memoryDetail").property("items").toVariant()
    assert not mem_page.property("memories").toVariant()
    assert not mem_page.property("recentItems").toVariant()
    assert not recent_page.property("items").toVariant()

    win.close()
    if be.im.relay:
        be.im.relay.close()
