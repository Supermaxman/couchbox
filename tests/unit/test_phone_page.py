"""The phone page: pairing by typed code (for phones that can't scan, like an iPhone home-screen
app), and key taps slow enough that apps don't drop characters."""

import importlib.machinery
import importlib.util
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from couchbox import secrets

REPO = Path(__file__).resolve().parents[2]
pytest.importorskip("evdev")


@pytest.fixture
def phone():
    loader = importlib.machinery.SourceFileLoader("phone", str(REPO / "bin/couchbox-phone"))
    spec = importlib.util.spec_from_loader("phone", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    m.phone_youtube.reset_state()
    yield m
    m.phone_youtube.reset_state()


@pytest.fixture
def server(phone):
    srv = phone.Server(("::1", 0), phone.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield phone, f"http://[::1]:{srv.server_address[1]}"
    srv.shutdown()


def post(url, body, token=""):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", "X-Couchbox-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as err:
        return err.code, json.load(err)


def test_page_offers_a_code_when_it_has_no_token(server):
    _, base = server
    page = urllib.request.urlopen(base + "/", timeout=5).read().decode()
    assert 'id="pair"' in page and "/pair" in page


def test_typed_code_pairs_the_phone(server):
    _, base = server
    token = secrets.ensure_token()
    assert post(base + "/key", {"key": "up"})[0] == 401
    status, res = post(base + "/pair", {"code": secrets.pair_code(token).lower()})
    assert status == 200 and res["token"] == token


def test_wrong_codes_are_limited(server):
    phone, base = server
    token = secrets.ensure_token()
    for _ in range(phone.PAIR_TRIES):
        assert post(base + "/pair", {"code": "AAAA-AAAA"})[0] == 403
    # even the right code waits out the minute: guessing can't go faster than 5 a minute
    assert post(base + "/pair", {"code": secrets.pair_code(token)})[0] == 429


class FakeKeyboard:
    def __init__(self):
        self.log = []

    def write(self, kind, key, value):
        self.log.append((key, value))

    def syn(self):
        self.log.append("syn")


def test_first_phone_entry_waits_for_new_keyboard_once(phone, monkeypatch):
    kb = FakeKeyboard()
    monkeypatch.setattr(phone, "UInput", lambda *args, **kwargs: kb)
    monkeypatch.setattr(phone.time, "sleep", kb.log.append)
    monkeypatch.setattr(phone.tools, "typing_target", lambda: ("", None))
    monkeypatch.setattr(phone.tools, "foreground", lambda **kwargs: ("", None))
    monkeypatch.setattr(phone, "used", lambda: None)
    assert phone._ui is None
    phone.type_text("j")
    assert kb.log[0] == 1.0 and kb.log[1] == (phone.e.KEY_J, 1)
    kb.log.clear()
    phone.type_text("c")
    assert kb.log[0] == (phone.e.KEY_C, 1)
    assert 1.0 not in kb.log


def test_taps_hold_each_key_and_shift_separately(phone, monkeypatch):
    kb = FakeKeyboard()
    sleeps = []
    monkeypatch.setattr(phone, "ui", lambda: kb)
    monkeypatch.setattr(phone.time, "sleep", sleeps.append)
    e = phone.e
    phone.tap(e.KEY_A, shift=True)
    # Shift goes down in its own frame, the key is held, then released before Shift
    assert kb.log == [(e.KEY_LEFTSHIFT, 1), "syn", (e.KEY_A, 1), "syn", (e.KEY_A, 0), "syn", (e.KEY_LEFTSHIFT, 0), "syn"]
    assert sum(sleeps) >= 0.04
    kb.log.clear()
    sleeps.clear()
    phone.tap(e.KEY_L)
    phone.tap(e.KEY_L)  # double letters: a gap between the release and the next press
    assert kb.log == [(e.KEY_L, 1), "syn", (e.KEY_L, 0), "syn"] * 2
    assert sleeps == [phone.HOLD, phone.GAP] * 2 and phone.GAP >= 0.02


# ------------------------------------------------------------------ Send to TV


def send(url, data, token="", ctype="application/json"):
    req = urllib.request.Request(url, data, {"Content-Type": ctype, "X-Couchbox-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as err:
        return err.code, json.load(err)


@pytest.fixture
def opened(server, monkeypatch):
    """Links the page sends, opened nowhere: [text]."""
    phone, base = server
    got = []

    def open_link(text):
        got.append(text)
        if "fail" in text:
            return phone.links.Result(False, "YouTube didn't start on the TV.", "youtube")
        try:
            phone.links.parse(text)
        except phone.links.BadLink as err:
            return phone.links.Result(False, str(err))
        return phone.links.Result(True, "Playing on the TV: “A video” by Someone", "youtube")

    monkeypatch.setattr(phone.links, "open_link", open_link)
    return phone, base, got


def test_the_page_has_send_to_tv_and_the_shortcut_steps(server):
    _, base = server
    page = urllib.request.urlopen(base + "/", timeout=5).read().decode()
    assert 'id="sendtv"' in page and 'fetch("/send"' in page
    assert "Get Contents of URL" in page and "X-Couchbox-Token" in page and "Shortcut Input" in page


def test_only_paired_phones_send(opened):
    _, base, got = opened
    token = secrets.ensure_token()
    assert send(base + "/send", b'{"url": "https://youtu.be/dQw4w9WgXcQ"}')[0] == 401
    assert send(base + "/send", b'{"url": "https://youtu.be/dQw4w9WgXcQ"}', token="wrong")[0] == 401
    assert got == []
    status, res = send(base + "/send", b'{"url": "https://youtu.be/dQw4w9WgXcQ"}', token=token)
    assert status == 200 and res == {"ok": True, "result": "Playing on the TV: “A video” by Someone"}
    assert got == ["https://youtu.be/dQw4w9WgXcQ"]


def test_send_takes_json_only(opened):
    # a form or text/plain post is what another web page could make a browser send without asking
    _, base, got = opened
    token = secrets.ensure_token()
    assert send(base + "/send", b"url=https://example.com", token=token, ctype="application/x-www-form-urlencoded")[0] == 415
    assert send(base + "/send", b'{"url": "https://example.com"}', token=token, ctype="text/plain")[0] == 415
    assert send(base + "/send", b"{nope", token=token)[0] == 400
    assert send(base + "/send", b'{"url": 42}', token=token)[0] == 400
    assert send(base + "/send", b'["https://example.com"]', token=token)[0] == 400
    assert send(base + "/send", b'{"url": "x" }'.replace(b"x", b"x" * 20000), token=token)[0] == 413
    assert got == []
    # Android shares text; a Shortcut may hand over a list
    assert send(base + "/send", b'{"text": "Look https://example.com/a"}', token=token)[0] == 200
    assert send(base + "/send", b'{"url": ["https://example.com/b"]}', token=token)[0] == 200
    assert got == ["Look https://example.com/a", "https://example.com/b"]


def test_send_says_what_went_wrong(opened):
    _, base, _ = opened
    token = secrets.ensure_token()
    status, res = send(base + "/send", b'{"url": "javascript:alert(1)"}', token=token)
    assert status == 400 and not res["ok"] and "link" in res["result"]
    status, res = send(base + "/send", b'{"url": "https://youtu.be/fail"}', token=token)
    assert status == 502 and res == {"ok": False, "result": "YouTube didn't start on the TV."}


def test_sending_is_rate_limited(opened):
    phone, base, got = opened
    token = secrets.ensure_token()
    for i in range(phone.SEND_LIMIT):
        assert send(base + "/send", b'{"url": "https://example.com/%d"}' % i, token=token)[0] == 200
    status, res = send(base + "/send", b'{"url": "https://example.com/more"}', token=token)
    assert status == 429 and "minute" in res["result"]
    assert len(got) == phone.SEND_LIMIT


def test_paired_phone_queue_route_uses_only_the_native_socket(server, monkeypatch):
    phone, base = server
    token = secrets.ensure_token()
    seen = []
    session = "a" * 32
    body = {"url": "https://youtu.be/demo0000002?t=1m30s&list=PLdemo123", "session": session, "requestId": "b" * 32}

    def native(site, request, timeout):
        assert site == "yt" and 0 < timeout < 5
        seen.append(request)
        if request["op"] == "queueSession":
            return {"ok": True, "session": session}
        return {"ok": True, "result": "Added to the YouTube queue."}

    monkeypatch.setattr(phone.appctl, "call", native)
    monkeypatch.setattr(phone, "used", lambda: pytest.fail("a queue action counted as remote input"))
    monkeypatch.setattr(phone.links, "open_link", lambda _: pytest.fail("a queue action opened an app"))
    req = urllib.request.Request(base + "/queue")
    with pytest.raises(urllib.error.HTTPError, match="401"):
        urllib.request.urlopen(req, timeout=5)
    assert post(base + "/queue", body)[0] == 401
    assert seen == []
    req.add_header("X-Couchbox-Token", token)
    with urllib.request.urlopen(req, timeout=5) as r:
        assert json.load(r) == {"ok": True, "session": session}
    assert post(base + "/queue", body, token) == (200, {"ok": True, "result": "Added to the YouTube queue."})
    assert seen == [
        {"op": "queueSession"},
        {"op": "queueAppend", "id": "demo0000002", "start": 90, "session": session, "requestId": "b" * 32},
    ]

    for url in ("https://youtube.com/playlist?list=PLdemo123", "https://youtube.com/@someone", "https://twitch.tv/fixture"):
        assert post(base + "/queue", dict(body, url=url), token)[0] == 422
    assert post(base + "/queue", dict(body, requestId=""), token)[0] == 400
    monkeypatch.setattr(phone.apps, "youtube_native", lambda config: False)
    assert post(base + "/queue", body, token)[0] == 409
    assert len(seen) == 2


def test_queue_reports_an_unavailable_player_and_shares_send_limits(server, monkeypatch):
    phone, base = server
    token = secrets.ensure_token()
    body = {"url": "https://youtu.be/demo0000001", "session": "a" * 32, "requestId": "b" * 32}

    def unavailable(site, req, timeout):
        raise phone.appctl.NotRunning(site)

    monkeypatch.setattr(phone.appctl, "call", unavailable)
    status, result = post(base + "/queue", body, token)
    assert status == 503 and not result["ok"] and "Start a video in YouTube" in result["result"]
    assert send(base + "/queue", b"{}", token, "text/plain")[0] == 415
    assert send(base + "/queue", b"x" * (phone.SEND_BODY + 1), token)[0] == 413
    monkeypatch.setattr(phone, "SEND_LIMIT", 1)
    assert post(base + "/send", {"url": body["url"]}, token)[0] == 429


def test_one_link_opens_at_a_time(opened):
    phone, base, _ = opened
    token = secrets.ensure_token()
    with phone._opening:
        status, res = send(base + "/send", b'{"url": "https://example.com/"}', token=token)
    assert status == 429 and "still opening" in res["result"]


def test_moments_list_and_start_through_the_voice_service(server, monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from couchbox import settings

    phone, base = server
    asked = []

    class Voice(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            asked.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))), self.headers.get("X-Couchbox")))
            out = json.dumps({"ok": True, "result": "Playing Pet music."}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

    voice = ThreadingHTTPServer(("127.0.0.1", 0), Voice)
    threading.Thread(target=voice.serve_forever, daemon=True).start()
    monkeypatch.setattr(phone, "VOICE", f"http://127.0.0.1:{voice.server_address[1]}")
    settings.update({"moments.list": [{"name": "Pet music", "app": "youtube", "target": "video:dQw4w9WgXcQ", "title": "Calm"}]})
    assert post(base + "/moments", {})[0] == 401
    token = secrets.ensure_token()
    assert post(base + "/moments", {}, token) == (
        200,
        {"moments": [{"id": "pet-music", "name": "Pet music", "plays": "YouTube"}], "active": None},
    )
    assert post(base + "/moments/start", {"id": "pet-music"}, token) == (200, {"ok": True, "result": "Playing Pet music."})
    assert asked == [("/moments/start", {"id": "pet-music"}, "1")]
    page = urllib.request.urlopen(base + "/", timeout=5).read().decode()
    assert 'id="momentscard"' in page
    voice.shutdown()


# ------------------------------------------------------------------ SSH key upload (/key)


def raw_post(url, data, headers=None):
    req = urllib.request.Request(url, data, headers or {"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read().decode()
    except urllib.error.HTTPError as err:
        return err.code, err.headers.get("Content-Type", ""), err.read().decode()


def test_ssh_key_page_and_upload(server, monkeypatch):
    phone, base = server
    state = {"open": False, "offers": []}

    def fake_daemon(method, **params):
        if method == "ssh.receive_status":
            return {"open": state["open"], "pending": False, "offer": None}
        if method == "ssh.receive_offer":
            if not state["open"]:
                return {"ok": False, "code": 403, "message": "Not waiting for a key."}
            if not params["key"].startswith("ssh-mldsa44-ed25519 "):
                return {"ok": False, "code": 400, "message": "Only post-quantum keys work."}
            state["offers"].append(params["key"].strip())
            return {
                "ok": True,
                "code": 202,
                "offer_id": "off1",
                "comment": "sam@laptop",
                "fingerprint": "SHA256:abc",
                "message": "Sent sam@laptop (SHA256:abc). Confirm on the TV.",
            }
        raise AssertionError(method)

    monkeypatch.setattr(phone, "call_daemon", fake_daemon)

    # closed initially
    closed_html = urllib.request.urlopen(base + "/key", timeout=5).read().decode()
    assert "Add an SSH key" in closed_html and "tvOpen = false" in closed_html
    code, ctype, body = raw_post(base + "/key", b"ssh-mldsa44-ed25519 AAAA sam@laptop\n")
    assert code == 403 and "text/plain" in ctype and "Not waiting" in body

    # open: curl --data-binary sends application/x-www-form-urlencoded and gets plain text
    state["open"] = True
    open_html = urllib.request.urlopen(base + "/key", timeout=5).read().decode()
    assert "tvOpen = true" in open_html
    code, ctype, body = raw_post(base + "/key", b"ssh-mldsa44-ed25519 AAAA sam@laptop\n")
    assert code == 202 and "text/plain" in ctype and "SHA256:abc" in body

    # browser gets JSON with Accept: application/json and passes same-origin Origin check
    host = base.removeprefix("http://")
    code, ctype, body = raw_post(
        base + "/key",
        b"ssh-ed25519 AAAA old@laptop",
        {"Content-Type": "text/plain", "Accept": "application/json", "Origin": f"http://{host}"},
    )
    assert code == 400 and "application/json" in ctype and "post-quantum" in json.loads(body)["message"]

    # cross-origin browser post is refused
    code, _, _ = raw_post(
        base + "/key",
        b"ssh-mldsa44-ed25519 AAAA evil@site",
        {"Content-Type": "text/plain", "Origin": "https://evil.example"},
    )
    assert code == 403

    # oversized body is refused
    code, _, _ = raw_post(base + "/key", b"x" * (phone.KEY_BODY + 1))
    assert code == 413

    # phone remote POST /key with X-Couchbox-Token still requires a valid pairing token
    assert post(base + "/key", {"key": "up"})[0] == 401
    assert state["offers"] == ["ssh-mldsa44-ed25519 AAAA sam@laptop"]


def test_ssh_key_upload_is_rate_limited(server, monkeypatch):
    phone, base = server
    monkeypatch.setattr(phone, "call_daemon", lambda method, **kw: {"ok": False, "code": 403, "message": "Closed."})
    for _ in range(phone.KEY_LIMIT):
        assert raw_post(base + "/key", b"ssh-mldsa44-ed25519 AAAA a@b")[0] == 403
    assert raw_post(base + "/key", b"ssh-mldsa44-ed25519 AAAA a@b")[0] == 429


# ------------------------------------------------------------------ Read-only status (GET /status)


def get_json(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers.get("Content-Type", ""), json.load(r)
    except urllib.error.HTTPError as err:
        return err.code, err.headers.get("Content-Type", ""), json.load(err)


def test_status_requires_pairing_and_is_strictly_read_only(server, monkeypatch):
    phone, base = server
    token = secrets.ensure_token()
    used_calls = []
    snapshot_calls = []
    monkeypatch.setattr(phone, "used", lambda: used_calls.append(1))
    monkeypatch.setattr(phone, "read_active_window", lambda timeout=phone.STATUS_TIMEOUT: {"shell": True, "class": "plasmashell"})
    monkeypatch.setattr(phone, "read_media_state", lambda timeout=1.0: None)
    real_snapshot = phone.status_snapshot

    def spy_snapshot(*a, **kw):
        snapshot_calls.append(1)
        return real_snapshot(*a, **kw)

    monkeypatch.setattr(phone, "status_snapshot", spy_snapshot)

    # Unpaired requests (missing header, wrong token, proxied X-Couchbox) are rejected before probing state
    assert get_json(base + "/status")[0] == 401
    assert get_json(base + "/status", {"X-Couchbox-Token": "wrong"})[0] == 401
    assert get_json(base + "/status", {"X-Couchbox": "1", "X-Forwarded-For": "100.64.0.2"})[0] == 401
    assert snapshot_calls == []
    assert used_calls == []

    # Paired via X-Couchbox-Token
    code, ctype, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200 and "application/json" in ctype and data["ok"] is True

    # Paired via loopback X-Couchbox: 1
    code, ctype, data = get_json(base + "/status", {"X-Couchbox": "1"})
    assert code == 200 and "application/json" in ctype and data["ok"] is True

    # Strictly read-only: never touches input activity
    assert used_calls == []


def test_status_idle_home(server, monkeypatch):
    import datetime
    import socket

    from couchbox import settings

    phone, base = server
    token = secrets.ensure_token()
    settings.update({"moments.list": [{"name": "Pet music", "app": "youtube", "target": "video:dQw4w9WgXcQ", "title": "Calm"}]})
    monkeypatch.setattr(
        phone,
        "read_active_window",
        lambda timeout=phone.STATUS_TIMEOUT: {
            "class": "plasmashell",
            "app": "org.kde.plasmashell",
            "caption": "Desktop — Plasma",
            "fullscreen": False,
            "shell": True,
        },
    )
    monkeypatch.setattr(phone, "read_media_state", lambda timeout=1.0: {"window": {"shell": True}, "players": []})

    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert set(data.keys()) == {
        "ok",
        "at",
        "inUse",
        "state",
        "app",
        "windowClass",
        "caption",
        "fullscreen",
        "shell",
        "playing",
        "activeMoment",
        "momentsCount",
        "hostname",
        "features",
    }
    assert data["features"] == ["youtube.search", "youtube.queue"]
    assert data["at"].endswith("Z")
    datetime.datetime.fromisoformat(data["at"].replace("Z", "+00:00"))
    assert data["ok"] is True
    assert data["inUse"] is False
    assert data["state"] == "home"
    assert data["app"] == "org.kde.plasmashell"
    assert data["windowClass"] == "plasmashell"
    assert data["caption"] == "Desktop — Plasma"
    assert data["fullscreen"] is False
    assert data["shell"] is True
    assert data["playing"] is False
    assert data["activeMoment"] is None
    assert data["momentsCount"] == 1
    assert data["hostname"] == socket.gethostname()


def test_status_active_app(server, monkeypatch):
    phone, base = server
    token = secrets.ensure_token()
    monkeypatch.setattr(
        phone,
        "read_active_window",
        lambda timeout=phone.STATUS_TIMEOUT: {
            "class": "couchbox-yt",
            "app": "couchbox-yt",
            "caption": "YouTube",
            "fullscreen": True,
            "shell": False,
        },
    )
    # Chromium player claiming Playing with rate 0 is effectively Paused
    monkeypatch.setattr(
        phone,
        "read_media_state",
        lambda timeout=1.0: {"window": {"class": "couchbox-yt", "shell": False}, "players": [{"status": "Playing", "rate": 0.0}]},
    )

    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["ok"] is True
    assert data["inUse"] is True
    assert data["state"] == "app"
    assert data["app"] == "couchbox-yt"
    assert data["windowClass"] == "couchbox-yt"
    assert data["caption"] == "YouTube"
    assert data["fullscreen"] is True
    assert data["shell"] is False
    assert data["playing"] is False

    # Window with only windowClass (empty app) still classifies as "app"
    monkeypatch.setattr(
        phone,
        "read_active_window",
        lambda timeout=phone.STATUS_TIMEOUT: {"class": "chromium", "app": "", "caption": "", "fullscreen": False, "shell": False},
    )
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200 and data["state"] == "app" and data["inUse"] is True
    assert data["app"] is None and data["windowClass"] == "chromium" and data["caption"] is None


def test_status_active_playback_mpris_and_memory_state(server, monkeypatch):
    import time

    from couchbox import paths

    phone, base = server
    token = secrets.ensure_token()
    monkeypatch.setattr(
        phone,
        "read_active_window",
        lambda timeout=phone.STATUS_TIMEOUT: {
            "class": "plasmashell",
            "app": "org.kde.plasmashell",
            "caption": "Desktop — Plasma",
            "fullscreen": False,
            "shell": True,
        },
    )
    # MPRIS playback active (e.g. background Spotify while on Home screen)
    monkeypatch.setattr(
        phone,
        "read_media_state",
        lambda timeout=1.0: {
            "window": {"shell": True},
            "players": [{"name": "org.mpris.MediaPlayer2.couchbox_spotify", "effective": "Playing"}],
        },
    )
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["inUse"] is True and data["state"] == "playing" and data["playing"] is True and data["shell"] is True

    # Non-MPRIS web playback via fresh /run/couchbox/memory/state.json
    monkeypatch.setattr(phone, "read_media_state", lambda timeout=1.0: {"window": {"shell": False}, "players": []})
    monkeypatch.setattr(
        phone,
        "read_active_window",
        lambda timeout=phone.STATUS_TIMEOUT: {
            "class": "chrome-watch.dropout.tv__-Default",
            "app": "couchbox-dropout",
            "caption": "Dropout",
            "fullscreen": True,
            "shell": False,
        },
    )
    mem_file = paths.run() / "memory/state.json"
    mem_file.parent.mkdir(parents=True, exist_ok=True)
    mem_file.write_text(json.dumps({"t": time.time(), "apps": {"web:1": {"name": "Dropout", "focus": True, "playing": True}}}))
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["inUse"] is True and data["state"] == "playing" and data["playing"] is True and data["app"] == "couchbox-dropout"

    # Stale memory/state.json is ignored (reverts to "app" rather than stale "playing")
    mem_file.write_text(
        json.dumps({"t": time.time() - phone.MEMORY_FRESH - 30, "apps": {"web:1": {"name": "Dropout", "focus": True, "playing": True}}})
    )
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["inUse"] is True and data["state"] == "app" and data["playing"] is False


def test_status_active_moment_takes_precedence(server, monkeypatch):
    from couchbox import moments, settings

    phone, base = server
    token = secrets.ensure_token()
    settings.update(
        {
            "moments.list": [
                {"name": "Pet music", "app": "youtube", "target": "video:dQw4w9WgXcQ", "title": "Calm"},
                {"name": "Morning jazz", "app": "youtube", "target": "video:abc123def45", "title": "Jazz"},
            ]
        }
    )
    moments.write_state({"active": {"id": "pet-music"}, "started": {"pet-music": 1700000000}, "left": None})
    monkeypatch.setattr(phone, "read_active_window", lambda timeout=phone.STATUS_TIMEOUT: {"shell": True, "class": "plasmashell"})
    monkeypatch.setattr(
        phone,
        "read_media_state",
        lambda timeout=1.0: {"window": {"shell": True}, "players": [{"effective": "Playing"}]},
    )

    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["ok"] is True
    assert data["inUse"] is True
    assert data["state"] == "moment"
    assert data["activeMoment"] == "pet-music"
    assert data["momentsCount"] == 2
    assert data["playing"] is True


def test_status_graceful_degradation_and_timeouts(server, monkeypatch):
    import subprocess

    from couchbox import appctl, paths

    phone, base = server
    token = secrets.ensure_token()

    # Corrupt memory state, mediakeys offline, and couchbox-active-window timing out
    mem_file = paths.run() / "memory/state.json"
    mem_file.parent.mkdir(parents=True, exist_ok=True)
    mem_file.write_text("{not valid json")
    seen_timeouts = []

    def fake_run(cmd, **kw):
        seen_timeouts.append(kw.get("timeout"))
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout", 1.5))

    def fake_appctl(site, req, timeout=30):
        seen_timeouts.append(timeout)
        raise appctl.NotRunning(site)

    monkeypatch.setattr(phone.subprocess, "run", fake_run)
    monkeypatch.setattr(phone.appctl, "call", fake_appctl)
    monkeypatch.setattr(phone.os, "geteuid", lambda: 1000)

    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["ok"] is True
    assert data["state"] == "standby"
    assert data["inUse"] is False
    assert data["app"] is None
    assert data["windowClass"] is None
    assert data["caption"] is None
    assert data["fullscreen"] is False
    assert data["shell"] is False
    assert data["playing"] is False
    assert data["activeMoment"] is None
    assert data["momentsCount"] == 0
    assert seen_timeouts and all(t is not None and t <= 1.5 for t in seen_timeouts)

    # When couchbox-active-window fails but mediakeys has a cached window, fall back to mediakeys
    monkeypatch.setattr(
        phone,
        "read_media_state",
        lambda timeout=1.0: {"window": {"class": "couchbox-twitch", "app": "couchbox-twitch", "shell": False}, "players": []},
    )
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["state"] == "app" and data["inUse"] is True and data["app"] == "couchbox-twitch"

    # When KWin explicitly returns {} (no active window), stay standby rather than using stale mediakeys window
    monkeypatch.setattr(phone, "read_active_window", lambda timeout=phone.STATUS_TIMEOUT: {})
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["state"] == "standby" and data["inUse"] is False and data["app"] is None

    # When both KWin and mediakeys are unavailable, fresh memory/state.json focused app still marks inUse
    import time

    monkeypatch.setattr(phone, "read_active_window", lambda timeout=phone.STATUS_TIMEOUT: None)
    monkeypatch.setattr(phone, "read_media_state", lambda timeout=1.0: None)
    mem_file.write_text(json.dumps({"t": time.time(), "apps": {"YouTube": {"name": "YouTube", "focus": True, "playing": False}}}))
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200
    assert data["state"] == "app" and data["inUse"] is True and data["app"] == "YouTube" and data["playing"] is False


def test_read_active_window_runs_as_tv_user_when_root(phone, monkeypatch):
    import subprocess
    from types import SimpleNamespace

    seen = []

    def fake_run(cmd, **kw):
        seen.append((cmd, kw.get("timeout")))
        return subprocess.CompletedProcess(
            cmd,
            0,
            '{"class": "couchbox-yt", "app": "couchbox-yt", "caption": "YouTube", "fullscreen": true, "shell": false}\n',
            "",
        )

    monkeypatch.setattr(phone.os, "geteuid", lambda: 0)
    monkeypatch.setattr(
        phone.tools,
        "tv_env",
        lambda: (
            SimpleNamespace(pw_name="tv", pw_uid=1000),
            {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus", "XDG_RUNTIME_DIR": "/run/user/1000", "PATH": "/usr/bin:/bin"},
        ),
    )
    monkeypatch.setattr(phone.subprocess, "run", fake_run)

    win = phone.read_active_window()
    assert win == {"class": "couchbox-yt", "app": "couchbox-yt", "caption": "YouTube", "fullscreen": True, "shell": False}
    cmd, timeout = seen[0]
    assert cmd[:4] == ["runuser", "-u", "tv", "--"] and cmd[-1].endswith("couchbox-active-window")
    assert "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus" in cmd
    assert timeout is not None and timeout <= 1.5

    # Error JSON or non-zero exit returns None cleanly
    monkeypatch.setattr(
        phone.subprocess,
        "run",
        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, '{"error": "org.freedesktop.DBus.Error.ServiceUnknown"}\n', ""),
    )
    assert phone.read_active_window() is None
    monkeypatch.setattr(phone.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "boom"))
    assert phone.read_active_window() is None


# ------------------------------------------------------------------ YouTube search, suggest, and queue


def test_status_features_hide_youtube_when_not_native_or_hidden(server, monkeypatch):
    from couchbox import settings

    phone, base = server
    token = secrets.ensure_token()
    monkeypatch.setattr(phone, "read_active_window", lambda timeout=phone.STATUS_TIMEOUT: {"shell": True})
    monkeypatch.setattr(phone, "read_media_state", lambda timeout=1.0: None)

    monkeypatch.setattr(phone.apps, "youtube_native", lambda config: False)
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200 and data["features"] == []

    monkeypatch.setattr(phone.apps, "youtube_native", lambda config: True)
    settings.update({"home.hidden": ["youtube"]})
    code, _, data = get_json(base + "/status", {"X-Couchbox-Token": token})
    assert code == 200 and data["features"] == []


def test_youtube_suggest_and_search_guest_isolation_filtering_and_restricted(server, monkeypatch):
    import urllib.parse

    import requests

    from couchbox import home, paths
    from couchbox.services import youtube as yt_mod

    phone, base = server
    token = secrets.ensure_token()
    headers = {"X-Couchbox-Token": token}
    monkeypatch.setattr(phone, "used", lambda: pytest.fail("search/suggest counted as TV input"))
    monkeypatch.setattr(phone.links, "open_link", lambda _: pytest.fail("search/suggest opened an app"))

    # Unpaired requests are rejected with contract error shape
    code, _, data = get_json(base + "/youtube/suggest?q=nasa")
    assert code == 401 and data == {"ok": False, "result": "Not paired."}
    code, _, data = get_json(base + "/youtube/search?q=nasa")
    assert code == 401 and data == {"ok": False, "result": "Not paired."}

    # Query length validation (1..100 characters)
    for bad in ("", "   ", "a" * 101):
        q = urllib.parse.urlencode({"q": bad})
        assert get_json(f"{base}/youtube/suggest?{q}", headers)[0] == 400
        assert get_json(f"{base}/youtube/search?{q}", headers)[0] == 400
    assert get_json(f"{base}/youtube/search", headers)[0] == 400

    created = []
    search_calls = []
    suggest_calls = []

    class FakeYouTube:
        def __init__(self, data_dir=None, hl="en", gl="US", client=None, timeout=None):
            self.dir = data_dir
            self.restricted = False
            self.profile = {}
            self.timeout = timeout
            self.use_cache = True
            self.pool = type("P", (), {"shutdown": lambda *a, **kw: None})()
            self.s = type("S", (), {"close": lambda *a, **kw: None})()
            created.append(self)

        def remember_search(self, q):
            pytest.fail("guest search must never record TV recent searches")

        def suggest(self, q, timeout=None):
            suggest_calls.append((self.restricted, q, timeout))
            if q == "boom":
                raise requests.Timeout("timed out")
            return [f"{q} one", f" {q}\x00\nONE ", *[f"{q} {i}" for i in range(15)]]

        def search(self, q):
            search_calls.append((self.restricted, q))
            if q == "boom":
                raise yt_mod.YouTubeError("YouTube said 503", 503)
            items = [
                {
                    "type": "video",
                    "id": "vid00000001",
                    "title": "NASA\x00\nLaunch",
                    "lines": ["Space Channel", "1.2M views • 3 days ago"],
                    "badges": ["4K"],
                    "duration": "12:34",
                    "live": False,
                },
                # duplicate ID should be skipped
                {
                    "type": "video",
                    "id": "vid00000001",
                    "title": "Duplicate",
                    "lines": ["Space Channel"],
                    "badges": [],
                    "duration": "1:00",
                    "live": False,
                },
                {
                    "type": "live",
                    "id": "vid00000002",
                    "title": "Earth Live Cam",
                    "lines": ["Orbit TV • 3.4K watching"],
                    "badges": ["LIVE", "Broadcast", "Made for Kids", "Recently uploaded", "Current"],
                    "duration": "",
                    "live": True,
                },
                # Extremely long duration (> MAX_SECONDS) stays playable with seconds=None so queueing won't 400
                {
                    "type": "video",
                    "id": "vid00000008",
                    "title": "Ten Day Stream Archive",
                    "lines": ["Archive TV • 90K views"],
                    "badges": ["Radio"],
                    "duration": "200:00:00",
                    "live": False,
                },
                # Filtered out: channel, playlist, short, ad, paid, members, upcoming
                {"type": "channel", "id": "UC0000000000000000000001", "title": "Chan", "lines": []},
                {"type": "playlist", "id": "PL1234567890", "title": "List", "lines": []},
                {"type": "short", "id": "vid00000003", "title": "Short", "lines": []},
                {"type": "video", "id": "vid00000004", "title": "Ad", "lines": [], "badges": ["Sponsored"]},
                {"type": "video", "id": "vid00000005", "title": "Movie", "lines": [], "pay": ["Buy or rent"]},
                {"type": "video", "id": "vid00000006", "title": "VIP", "lines": [], "badges": ["Members only"]},
                {"type": "video", "id": "vid00000007", "title": "Soon", "lines": [], "duration": "UPCOMING"},
            ]
            # Add >30 playable items to verify cap at 30
            for i in range(35):
                items.append(
                    {
                        "type": "video",
                        "id": f"cap{i:08d}",
                        "title": f"Extra {i}",
                        "lines": ["Maker", "500 views • 1 week ago"],
                        "badges": [],
                        "duration": "1:05:00",
                        "live": False,
                    }
                )
            return {
                "shelves": [
                    {"title": "Shorts", "items": [{"type": "video", "id": "sht00000001", "title": "Short shelf", "lines": []}]},
                    {"title": "Results", "items": items},
                ]
            }

    monkeypatch.setattr(phone.phone_youtube.youtube, "YouTube", FakeYouTube)

    tv_yt_dir = home.tv_home() / ".local/share/couchbox-yt"
    assert not tv_yt_dir.exists()

    # Missing settings.json -> restricted=False, never creates TV user's YouTube folder
    code, _, data = get_json(base + "/youtube/search?q=nasa+live", headers)
    assert code == 200 and data["ok"] is True and data["restricted"] is False
    assert len(data["results"]) == 30
    assert data["results"][0] == {
        "id": "vid00000001",
        "title": "NASA Launch",
        "channel": "Space Channel",
        "seconds": 754,
        "live": False,
        "published": "3 days ago",
        "views": "1.2M views",
    }
    assert data["results"][1] == {
        "id": "vid00000002",
        "title": "Earth Live Cam",
        "channel": "Orbit TV",
        "seconds": None,
        "live": True,
        "published": None,
        "views": "3.4K watching",
    }
    assert data["results"][2] == {
        "id": "vid00000008",
        "title": "Ten Day Stream Archive",
        "channel": "Archive TV",
        "seconds": None,
        "live": False,
        "published": None,
        "views": "90K views",
    }
    assert phone.phone_youtube.validate_video(data["results"][2])[1] is None
    assert all(
        r["id"] not in ("vid00000003", "vid00000004", "vid00000005", "vid00000006", "vid00000007", "sht00000001") for r in data["results"]
    )
    assert not tv_yt_dir.exists()
    assert created[0].dir.startswith(str(paths.run() / "phone"))
    assert created[0].profile == {}
    assert created[0].use_cache is False

    # Cached repeat does not re-hit InnerTube
    assert get_json(base + "/youtube/search?q=NASA+LIVE", headers)[0] == 200
    assert len(search_calls) == 1

    # Enabling Restricted mode in TV settings.json takes effect immediately on the next request
    tv_yt_dir.mkdir(parents=True)
    settings_file = tv_yt_dir / "settings.json"
    settings_file.write_text(json.dumps({"restricted": True}))
    before_files = sorted(p.name for p in tv_yt_dir.iterdir())
    code, _, data = get_json(base + "/youtube/search?q=nasa+live", headers)
    assert code == 200 and data["restricted"] is True
    assert search_calls[-1] == (True, "nasa live")
    assert sorted(p.name for p in tv_yt_dir.iterdir()) == before_files  # never writes into tv's YouTube dir

    # Corrupt / wrong-type settings.json fails closed to Restricted=True
    settings_file.write_text("{not valid json")
    code, _, data = get_json(base + "/youtube/search?q=corrupt+check", headers)
    assert code == 200 and data["restricted"] is True
    settings_file.write_text(json.dumps({"restricted": "no"}))
    code, _, data = get_json(base + "/youtube/search?q=badtype+check", headers)
    assert code == 200 and data["restricted"] is True

    # Suggest: deduped, control chars stripped, capped at 10, cached
    settings_file.write_text(json.dumps({"restricted": False}))
    code, _, data = get_json(base + "/youtube/suggest?q=nasa", headers)
    assert code == 200 and data["ok"] is True and len(data["suggestions"]) == 10
    assert data["suggestions"][0] == "nasa one" and data["suggestions"][1] == "nasa 0"
    assert get_json(base + "/youtube/suggest?q=NASA", headers)[0] == 200
    assert len(suggest_calls) == 1

    # Upstream errors answer 503 and are not cached
    assert get_json(base + "/youtube/suggest?q=boom", headers)[0] == 503
    assert get_json(base + "/youtube/search?q=boom", headers)[0] == 503
    assert get_json(base + "/youtube/search?q=boom", headers)[0] == 503
    assert sum(1 for _, q in search_calls if q == "boom") == 2

    # Separate rate limits from /send
    monkeypatch.setattr(phone.phone_youtube, "SEARCH_LIMIT", 1)
    phone.phone_youtube.reset_state()
    assert get_json(base + "/youtube/search?q=one", headers)[0] == 200
    assert get_json(base + "/youtube/search?q=two", headers)[0] == 429
    monkeypatch.setattr(phone.links, "open_link", lambda text: phone.links.Result(True, "Playing", "youtube"))
    monkeypatch.setattr(phone, "used", lambda: None)
    assert post(base + "/send", {"url": "https://youtu.be/dQw4w9WgXcQ"}, token)[0] == 200

    # Disabled when YouTube tile is not native
    monkeypatch.setattr(phone.apps, "youtube_native", lambda config: False)
    assert get_json(base + "/youtube/suggest?q=nasa", headers)[0] == 409
    assert get_json(base + "/youtube/search?q=nasa", headers)[0] == 409


def test_youtube_queue_endpoints_validation_limits_and_ipc(server, monkeypatch):
    phone, base = server
    token = secrets.ensure_token()
    headers = {"X-Couchbox-Token": token}
    session = "a" * 32
    rid = "b" * 32
    entry = "c" * 32
    monkeypatch.setattr(phone, "used", lambda: pytest.fail("queue endpoint counted as TV input"))
    monkeypatch.setattr(phone.links, "open_link", lambda _: pytest.fail("queue endpoint opened an app"))

    assert get_json(base + "/youtube/queue")[0] == 401
    assert post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "clear"})[0] == 401

    # NotRunning: GET returns 200 empty queue; POST returns 409 with empty queue body
    monkeypatch.setattr(phone.appctl, "call", lambda site, req, timeout=3: (_ for _ in ()).throw(phone.appctl.NotRunning(site)))
    code, _, data = get_json(base + "/youtube/queue", headers)
    assert code == 200 and data["ok"] is True and data["session"] is None and data["canEdit"] is False
    assert data["current"] is None and data["entries"] == [] and isinstance(data["reason"], str) and data["reason"]
    assert data["reason"] == "The queue works in YouTube on the TV. Start a video in YouTube first."
    code, data = post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "clear"}, token)
    assert code == 409 and data["ok"] is False and data["session"] is None and data["entries"] == [] and data["result"]

    # Socket failure / timeout -> 503
    monkeypatch.setattr(phone.appctl, "call", lambda site, req, timeout=3: (_ for _ in ()).throw(OSError("timeout")))
    assert get_json(base + "/youtube/queue", headers)[0] == 503
    assert post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "clear"}, token)[0] == 503

    # Validation checks on POST /youtube/queue
    seen = []

    def fake_appctl(site, req, timeout=3):
        assert site == "yt" and 0 < timeout <= 5
        seen.append(req)
        if req["op"] == "queueRead":
            return {"ok": True, "session": session, "canEdit": True, "reason": None, "current": None, "entries": []}
        return {
            "ok": True,
            "result": "Added to the YouTube queue.",
            "session": session,
            "canEdit": True,
            "reason": None,
            "current": None,
            "entries": [],
        }

    monkeypatch.setattr(phone.appctl, "call", fake_appctl)
    assert send(base + "/youtube/queue", b"{}", token, "text/plain")[0] == 415
    assert send(base + "/youtube/queue", b"x" * (phone.phone_youtube.QUEUE_BODY + 1), token)[0] == 413
    assert send(base + "/youtube/queue", b"{bad", token)[0] == 400
    assert post(base + "/youtube/queue", {"session": "short", "requestId": rid, "op": "clear"}, token)[0] == 400
    assert post(base + "/youtube/queue", {"session": session, "requestId": "bad", "op": "clear"}, token)[0] == 400
    assert post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "nope"}, token)[0] == 400
    assert (
        post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "add", "video": {"id": "short", "title": "x"}}, token)[0]
        == 400
    )
    assert (
        post(
            base + "/youtube/queue",
            {"session": session, "requestId": rid, "op": "add", "video": {"id": "vid00000001", "title": "x", "seconds": True}},
            token,
        )[0]
        == 400
    )
    assert post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "remove", "entry": "bad"}, token)[0] == 400
    assert (
        post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "move", "entry": entry, "before": "bad"}, token)[0]
        == 400
    )
    assert seen == []

    # Sanitization of title/channel and live->seconds=None on add
    code, res = post(
        base + "/youtube/queue",
        {
            "session": session,
            "requestId": rid,
            "op": "add",
            "video": {
                "id": "vid00000001",
                "title": "A\x00\n" + "x" * 250,
                "channel": "Chan\x07\tName",
                "seconds": 999,
                "live": True,
            },
            "before": None,
        },
        token,
    )
    assert code == 200 and res["ok"] is True
    assert seen[-1]["op"] == "queueEdit" and seen[-1]["action"] == "add"
    sent_video = seen[-1]["video"]
    assert len(sent_video["title"]) == 200 and "\x00" not in sent_video["title"] and "\n" not in sent_video["title"]
    assert sent_video["channel"] == "Chan Name"
    assert sent_video["live"] is True and sent_video["seconds"] is None

    # Queue mutation rate limit is independent of SEND_LIMIT
    monkeypatch.setattr(phone.phone_youtube, "QUEUE_EDIT_LIMIT", 2)
    phone.phone_youtube.reset_state()
    assert post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "clear"}, token)[0] == 200
    assert post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "clear"}, token)[0] == 200
    assert post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "clear"}, token)[0] == 429
    monkeypatch.setattr(phone.links, "open_link", lambda text: phone.links.Result(True, "Playing", "youtube"))
    monkeypatch.setattr(phone, "used", lambda: None)
    assert post(base + "/send", {"url": "https://youtu.be/dQw4w9WgXcQ"}, token)[0] == 200

    # Non-native YouTube returns 409
    monkeypatch.setattr(phone.apps, "youtube_native", lambda config: False)
    phone.phone_youtube.reset_state()
    assert get_json(base + "/youtube/queue", headers)[0] == 409
    assert post(base + "/youtube/queue", {"session": session, "requestId": rid, "op": "clear"}, token)[0] == 409
