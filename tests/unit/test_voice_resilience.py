"""Local voice fast-path, bounded cancellable model waits, outage cooldown, and no-replay safety.

Uses only fictional fixtures and real local in-process HTTP servers (no external network, no
paid APIs, no live server dependencies). Proves real socket-level cancellation against a slow
HTTP endpoint that holds the connection open without writing headers.
"""

import importlib.machinery
import importlib.util
import io
import json
import socket
import subprocess
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from couchbox import appctl, moments, session, settings
from couchbox.voice import agent, tools
from couchbox.voice import moments as moment_player

REPO = Path(__file__).resolve().parents[2]


def load_voice():
    loader = importlib.machinery.SourceFileLoader("couchbox_voice_bin", str(REPO / "bin/couchbox-voice"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class StubModelServer:
    """Real local HTTP server speaking OpenAI /v1/chat/completions for deterministic tests."""

    def __init__(self, handler_fn):
        self.handler_fn = handler_fn
        self.requests = []
        self.request_received = threading.Event()
        self.client_disconnected = threading.Event()
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw.decode("utf-8"))
                outer.requests.append(body)
                outer.request_received.set()
                outer.handler_fn(self, body, outer)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.port = self.srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/v1"
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def send_json(handler, status, obj):
    data = json.dumps(obj).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)


def hold_until_disconnect(handler, outer, seconds=15.0):
    """Hold the TCP connection open without writing headers until the client disconnects or timeout."""
    handler.connection.settimeout(0.05)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            peek = handler.connection.recv(1, socket.MSG_PEEK)
            if peek == b"":
                outer.client_disconnected.set()
                return True
        except TimeoutError:
            continue
        except OSError:
            outer.client_disconnected.set()
            return True
    return False


def voice_http(port, path, body=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"Content-Type": "application/json", "X-Couchbox": "1"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.load(r)


@pytest.fixture
def stubs(monkeypatch):
    """Stub playback/TV/app side effects so tests record every call deterministically."""
    recorded = []

    def fake_media(action, seconds=None):
        recorded.append(("media", action, seconds))
        if action == "forward":
            return f"“Crumbs” in Jellyfin: playing at 13:04 of 45:00 (+{seconds or 30}s)"
        if action == "back":
            return f"“Crumbs” in Jellyfin: playing at 10:34 of 45:00 (-{seconds or 10}s)"
        if action == "restart":
            return "“Crumbs” in Jellyfin: playing at 00:00 of 45:00"
        return f"“Crumbs” in Jellyfin: {'paused' if action == 'pause' else 'playing'} at 12:34 of 45:00"

    def fake_tv(action, times=1):
        recorded.append(("tv", action, times))
        return f"TV {action.replace('_', ' ')}" + (f" x{times}" if action.startswith("volume") and times > 1 else "") + "."

    def fake_press(keys):
        recorded.append(("key", list(keys)))
        return "Pressed " + ", ".join(keys) + "."

    def fake_open_app(name, wait=True):
        recorded.append(("open_app", name))
        return f"Opened {name}."

    def fake_youtube(action, query=None, id=None):
        recorded.append(("youtube", action, query, id))
        return "ok"

    monkeypatch.setattr(tools, "media", fake_media)
    monkeypatch.setattr(tools, "tv", fake_tv)
    monkeypatch.setattr(tools, "press", fake_press)
    monkeypatch.setattr(tools, "open_app", fake_open_app)
    monkeypatch.setattr(tools, "youtube", fake_youtube)
    monkeypatch.setattr(tools, "enter_text", lambda words: None)
    monkeypatch.setattr(tools, "screen_summary", lambda: "Screen: Jellyfin in front; “Crumbs” playing at 12:34 of 45:00.")
    return recorded


def configure(mode, llm_url="", llm_model="demo-model"):
    settings.update(
        {
            "voice.mode": mode,
            "voice.stt.url": "http://127.0.0.1:1/v1",
            "voice.llm.url": llm_url,
            "voice.llm.model": llm_model,
            "media.jellyfin.url": "https://jf.example",
            "moments.list": [
                {"name": "Pet music", "app": "youtube", "target": "video:dQw4w9WgXcQ", "title": "Calm piano for dogs"},
            ],
        }
    )


def test_native_search_dictation_submits_once_without_keyboard_or_result_lookup(monkeypatch):
    configure("dictation")
    svc = load_voice().Service()
    svc.typing_until = time.time() + 120
    sent = []

    def control(site, req, timeout):
        assert site == "yt"
        if req["op"] == "state":
            return {"page": "search"}
        sent.append(req)
        return {"ok": True}

    monkeypatch.setattr(appctl, "call", control)
    monkeypatch.setattr(tools, "active_window", lambda: {"class": "couchbox-yt"})
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: pytest.fail("unexpected virtual keyboard"))
    monkeypatch.setattr(svc, "transcribe", lambda *a: "Planet Earth 2.")
    svc.handle(bytes(32000), None)
    assert sent == [{"op": "open", "target": "search:Planet Earth 2"}]
    assert svc.state["phase"] == "done"
    assert svc.state["reply"] == "Typed “Planet Earth 2”."


def test_native_search_in_background_leaves_dictation_in_foreground_field(monkeypatch):
    configure("dictation")
    svc = load_voice().Service()
    svc.typing_until = time.time() + 120
    monkeypatch.setattr(tools.ytnative, "state", lambda: {"page": "search"})
    monkeypatch.setattr(tools, "active_window", lambda: {"class": "couchbox-search"})
    sent = []

    def receive(req, timeout):
        sent.append((req.selector, json.loads(req.data)))
        return io.BytesIO()

    monkeypatch.setattr(urllib.request, "urlopen", receive)
    assert svc.dictate("Planet Earth 2.")
    assert sent == [("/key", {"key": "clear"}), ("/type", {"text": "Planet Earth 2", "enter": True})]


@pytest.mark.parametrize("interruption", ["closed", "cancelled", "timeout"])
def test_interrupted_search_never_executes_the_words_as_a_command(stubs, monkeypatch, interruption):
    configure("dictation")
    svc = load_voice().Service()
    svc.typing_until = time.time() + 120
    monkeypatch.setattr(svc, "transcribe", lambda *a: "pause")
    attempts = []

    def check_search():
        if interruption == "closed":
            svc.typing_until = 0
        if interruption == "cancelled":
            svc.cancel_all()
        return True

    def lost_reply(site, req, timeout):
        attempts.append(req["target"])
        raise TimeoutError

    monkeypatch.setattr(tools, "native_youtube_search_active", check_search)
    monkeypatch.setattr(appctl, "call", lost_reply)
    svc.handle(bytes(32000), None)
    assert attempts == (["search:pause"] if interruption == "timeout" else [])
    assert svc.state["phase"] == ("error" if interruption == "timeout" else "idle")
    assert stubs == []


def test_voice_mode_off_is_preserved(stubs):
    voice = load_voice()
    settings.update({"voice.mode": "off"})
    svc = voice.Service()
    svc.on_press()
    assert svc.state["phase"] == "done" and svc.state["reply"] == voice.SETUP_HINT
    svc.on_release(b"\x00" * 32000)
    assert stubs == []


def test_dictation_mode_runs_all_playback_controls_locally(stubs):
    voice = load_voice()
    configure("dictation")
    svc = voice.Service()

    for spoken, expected in [
        ("pause", ("media", "pause", None)),
        ("resume", ("media", "play", None)),
        ("skip ahead 30 seconds", ("media", "forward", 30)),
        ("rewind 2 minutes", ("media", "back", 120)),
        ("restart", ("media", "restart", None)),
        ("volume up 3", ("tv", "volume_up", 3)),
        ("turn it down 2", ("tv", "volume_down", 2)),
        ("mute", ("tv", "mute", 1)),
        ("go home", ("key", ["home"])),
        ("open Jellyfin", ("open_app", "Jellyfin")),
    ]:
        svc.handle(None, spoken)
        assert svc.state["phase"] == "done", spoken
        assert svc.state["source"] == "local", spoken
        assert svc.state["dispatch_ms"] is not None and svc.state["response_ms"] is not None
        assert svc.state["response_ms"] >= svc.state["dispatch_ms"]
        assert stubs[-1] == expected


def test_text_dictation_still_runs_before_playback_controls(stubs, monkeypatch):
    voice = load_voice()
    configure("assistant", llm_url="http://127.0.0.1:1/v1")
    typed = []
    monkeypatch.setattr(tools, "enter_text", lambda w: typed.append(w) or "typed")
    svc = voice.Service()
    monkeypatch.setattr(svc, "transcribe", lambda pcm, cancel=None: "pause")

    svc.handle(b"\x00" * 32000, None)
    assert typed == ["pause"]
    assert stubs == []  # typed into text box, did not pause playback
    assert svc.state["reply"] == "Typed “pause”."


@pytest.mark.parametrize("mode", ["assistant", "dictation"])
@pytest.mark.parametrize(
    ("spoken", "statuses", "method", "reply"),
    [
        ("pause", ["Playing", "Playing", "Paused"], "Pause", "Paused."),
        ("resume", ["Paused", "Playing"], "Play", "Resumed."),
        ("pause", ["Paused"], None, "Paused."),
        ("resume", ["Playing"], None, "Resumed."),
        ("pause", ["Stopped"], None, "Nothing is playing in Photos."),
        ("resume", ["Stopped"], None, "Nothing is playing in Photos."),
        ("pause", ["Playing", "Stopped"], "Pause", "Nothing is playing in Photos."),
        ("pause", ["Playing", ""], "Pause", "Photos didn't confirm the playback change."),
        ("resume", [""], None, "Photos didn't confirm the playback change."),
    ],
)
def test_foreground_photos_uses_only_its_named_player(monkeypatch, mode, spoken, statuses, method, reply):
    configure(mode, llm_url="http://127.0.0.1:1/v1")
    svc = load_voice().Service()
    monkeypatch.setattr(tools, "active_window", lambda: {"app": "couchbox-immich.desktop", "class": "couchbox-immich"})
    monkeypatch.setattr(tools, "yt_native", lambda: pytest.fail("routed to background YouTube"))
    monkeypatch.setattr(svc.agent, "run", lambda *a, **kw: pytest.fail("called the assistant"))
    observed = iter(statuses)
    sent = []

    def bus(*args):
        assert args[:5] == ("--dest", "org.mpris.MediaPlayer2.couchbox_immich", "--object-path", "/org/mpris/MediaPlayer2", "--method")
        if args[5:] == ("org.freedesktop.DBus.Properties.Get", "org.mpris.MediaPlayer2.Player", "Rate"):
            return subprocess.CompletedProcess(args, 0, "(<1.0>,)", "")
        if args[5:] == ("org.freedesktop.DBus.Properties.Get", "org.mpris.MediaPlayer2.Player", "PlaybackStatus"):
            status = next(observed)
            return subprocess.CompletedProcess(args, 0 if status else 1, f"(<'{status}'>,)" if status else "", "")
        sent.append(args[5:])
        return subprocess.CompletedProcess(args, 0, "()", "")

    monkeypatch.setattr(session, "_gdbus", bus)
    svc.handle(None, spoken)
    assert svc.state["reply"] == reply
    assert list(observed) == []
    assert sent == ([(f"org.mpris.MediaPlayer2.Player.{method}",)] if method else [])


def test_photos_does_not_replay_or_confirm_an_unobserved_pause(monkeypatch):
    monkeypatch.setattr(tools, "active_window", lambda: {"app": "couchbox-immich"})
    monkeypatch.setattr(session, "playback_status", lambda name: "Playing")
    sent = []

    def lose_reply(*args):
        sent.append(args)
        raise subprocess.TimeoutExpired(args, 2)

    monkeypatch.setattr(session, "_gdbus", lose_reply)
    with pytest.raises(RuntimeError, match="Photos didn't confirm"):
        tools.media("pause")
    assert len(sent) == 1


def test_assistant_warm_fastpath_uses_zero_llm_calls_and_reports_timings(stubs):
    def ok_handler(h, body, outer):
        send_json(h, 200, {"choices": [{"message": {"role": "assistant", "content": "LLM answered."}}], "usage": {}})

    llm = StubModelServer(ok_handler)
    try:
        voice = load_voice()
        configure("assistant", llm_url=llm.url)
        svc = voice.Service()

        cases = [
            ("pause", ("media", "pause", None), "Paused."),
            ("resume", ("media", "play", None), "Resumed."),
            ("skip ahead 30 seconds", ("media", "forward", 30), "Skipped ahead 30 seconds."),
            ("rewind 2 minutes", ("media", "back", 120), "Rewound 2 minutes."),
            ("start over", ("media", "restart", None), "Restarted."),
            ("volume up 3", ("tv", "volume_up", 3), "TV volume up x3."),
            ("turn it down 4", ("tv", "volume_down", 4), "TV volume down x4."),
            ("mute", ("tv", "mute", 1), "TV mute."),
        ]
        for spoken, expected, want_reply in cases:
            svc.handle(None, spoken)
            assert svc.state["phase"] == "done"
            assert svc.state["source"] == "local"
            assert svc.state["reply"] == want_reply
            assert svc.state["dispatch_ms"] < 50.0
            assert svc.state["response_ms"] >= svc.state["dispatch_ms"]
            assert stubs[-1] == expected

        assert len(llm.requests) == 0, "exact playback controls must make 0 LLM calls"
    finally:
        llm.close()


def test_local_media_reply_reports_nothing_playing_truthfully(stubs, monkeypatch):
    voice = load_voice()
    configure("assistant", llm_url="http://127.0.0.1:1/v1")
    monkeypatch.setattr(tools, "media", lambda action, seconds=None: "Nothing is playing.")
    svc = voice.Service()
    svc.handle(None, "pause")
    assert svc.state["phase"] == "done"
    assert svc.state["source"] == "local"
    assert svc.state["reply"] == "Nothing is playing."


def test_stop_stops_active_moment_locally_in_assistant_mode(stubs, monkeypatch):
    llm = StubModelServer(lambda h, b, o: send_json(h, 200, {"choices": [{"message": {"role": "assistant", "content": "no"}}]}))
    try:
        voice = load_voice()
        configure("assistant", llm_url=llm.url)
        stopped = []
        monkeypatch.setattr(moments, "active_id", lambda: "pet-music")
        monkeypatch.setattr(moment_player, "stop", lambda: stopped.append(1) or "Stopped Pet music.")
        svc = voice.Service()

        svc.handle(None, "stop")
        assert stopped == [1]
        assert len(llm.requests) == 0
        assert svc.state["source"] == "local"
        assert svc.state["reply"] == "Stopped Pet music."
    finally:
        llm.close()


def test_compound_queries_and_active_followups_stay_on_assistant_path(stubs):
    def ok_handler(h, body, outer):
        user_msg = body["messages"][-1]["content"].splitlines()[0]
        reply = "Pause or open Jellyfin?" if "ambiguous" in user_msg else f"AI handled: {user_msg}"
        send_json(h, 200, {"choices": [{"message": {"role": "assistant", "content": reply}}], "usage": {}})

    llm = StubModelServer(ok_handler)
    try:
        voice = load_voice()
        configure("assistant", llm_url=llm.url)
        svc = voice.Service()

        ai_queries = [
            "who is this guy?",
            "what did I miss?",
            "skip to where she tastes the bread",
            "pause and tell me who this actor is",
            "open YouTube and find pancakes",
            "play pet music at 30 percent volume",
        ]
        for q in ai_queries:
            svc.handle(None, q)
            assert svc.state["phase"] == "done"
            assert svc.state["source"] == "ai"
            assert svc.state["reply"].startswith("AI handled:")

        assert len(llm.requests) == len(ai_queries)
        assert stubs == []

        # Active conversation follow-up: assistant asked a question -> "pause" goes to LLM, not fast-path
        svc.handle(None, "something ambiguous")
        assert svc.state["question"] is True and svc.agent.awaiting_answer()
        before = len(llm.requests)
        svc.handle(None, "pause")
        assert len(llm.requests) == before + 1
        assert svc.state["source"] == "ai"
        assert stubs == []
    finally:
        llm.close()


def test_real_slow_http_endpoint_cancellation_via_post_cancel(stubs, monkeypatch):
    """Prove POST /cancel genuinely aborts an active blocking HTTP read against a real slow server."""

    def slow_handler(h, body, outer):
        if hold_until_disconnect(h, outer, seconds=15.0):
            return
        send_json(h, 200, {"choices": [{"message": {"role": "assistant", "content": "too late"}}]})

    llm = StubModelServer(slow_handler)
    voice = load_voice()
    monkeypatch.setattr(voice, "SLOW_AFTER", 0.08)
    configure("assistant", llm_url=llm.url)
    svc = voice.Service()
    http_srv = svc.make_server(0)
    http_port = http_srv.server_address[1]
    threading.Thread(target=http_srv.serve_forever, daemon=True).start()

    try:
        voice_http(http_port, "/ask", {"text": "who is this guy?"})
        assert llm.request_received.wait(2.0), "slow HTTP server never received request"

        # Wait for the slow watchdog to show truthful waiting status + Back-to-cancel hint
        deadline = time.monotonic() + 2.0
        st = {}
        while time.monotonic() < deadline:
            st = voice_http(http_port, "/state")
            if st.get("slow"):
                break
            time.sleep(0.02)
        assert st["phase"] == "thinking"
        assert st["slow"] is True
        assert st["hint"] == voice.CANCEL_HINT
        assert st["status"] == "Still waiting for the assistant"

        # Press Back (POST /cancel): must abort the active blocking socket read promptly
        t0 = time.monotonic()
        res = voice_http(http_port, "/cancel", {})
        assert res == {"cancelled": True}
        assert llm.client_disconnected.wait(1.0), "blocking HTTP socket was NOT closed on /cancel"
        cancel_ms = (time.monotonic() - t0) * 1000
        assert cancel_ms < 500.0, f"cancel took too long: {cancel_ms:.1f}ms"

        st_after = voice_http(http_port, "/state")
        assert st_after["phase"] == "idle"
        assert st_after["slow"] is False
        assert st_after["hint"] == ""
        assert svc.agent.turns == []
        assert not svc.agent.in_cooldown(), "user cancellation must not trip outage cooldown"
        assert stubs == []
    finally:
        http_srv.shutdown()
        http_srv.server_close()
        llm.close()


def test_new_mic_press_cancels_slow_wait_and_runs_local_pause(stubs):
    def slow_handler(h, body, outer):
        hold_until_disconnect(h, outer, seconds=15.0)

    llm = StubModelServer(slow_handler)
    try:
        voice = load_voice()
        configure("assistant", llm_url=llm.url)
        svc = voice.Service()
        t = threading.Thread(target=svc.handle, args=(None, "who is this guy?"), daemon=True)
        t.start()
        assert llm.request_received.wait(2.0)

        t0 = time.monotonic()
        svc.on_press()
        assert llm.client_disconnected.wait(1.0), "new mic press did not abort slow LLM socket"
        t.join(1.0)
        assert not t.is_alive()
        assert (time.monotonic() - t0) * 1000 < 500.0

        svc.handle(None, "pause")
        assert svc.state["phase"] == "done" and svc.state["source"] == "local"
        assert stubs[-1] == ("media", "pause", None)
    finally:
        llm.close()


def test_bounded_read_timeout_fails_cleanly_without_retry_storm(stubs, monkeypatch):
    def hung_handler(h, body, outer):
        hold_until_disconnect(h, outer, seconds=10.0)

    llm = StubModelServer(hung_handler)
    try:
        voice = load_voice()
        monkeypatch.setattr(agent, "READ_TIMEOUT", 0.25)
        monkeypatch.setattr(agent, "REQUEST_BUDGET", 0.5)
        monkeypatch.setattr(voice, "SLOW_AFTER", 10.0)
        configure("assistant", llm_url=llm.url)
        svc = voice.Service()

        t0 = time.monotonic()
        svc.handle(None, "who is this guy?")
        elapsed = time.monotonic() - t0

        assert elapsed < 1.5, f"hung read took {elapsed:.2f}s"
        assert len(llm.requests) == 1, "read timeout must not trigger a retry storm"
        assert svc.state["phase"] == "error"
        assert svc.state["reply"] == voice.TIMEOUT_REPLY
        assert svc.state["hint"] == voice.LOCAL_STILL_WORKS_HINT
        assert svc.agent.in_cooldown()
    finally:
        llm.close()


def test_offline_cooldown_and_safe_local_fallback_and_recovery(stubs, monkeypatch):
    # Pick a guaranteed closed localhost port
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    closed_port = s.getsockname()[1]
    s.close()

    voice = load_voice()
    monkeypatch.setattr(agent, "COOLDOWN_SECONDS", 30.0)
    configure("assistant", llm_url=f"http://127.0.0.1:{closed_port}/v1")
    svc = voice.Service()

    # 1. Connection refused fails fast (<=1s), opens cooldown, no retry storm
    t0 = time.monotonic()
    svc.handle(None, "who is this guy?")
    assert time.monotonic() - t0 < 1.5
    assert svc.state["phase"] == "error"
    assert svc.state["reply"] == voice.OFFLINE_REPLY
    assert svc.state["hint"] == voice.LOCAL_STILL_WORKS_HINT
    assert svc.agent.in_cooldown()

    # 2. During cooldown: exact playback still runs locally (<50ms)
    svc.handle(None, "skip ahead 30 seconds")
    assert svc.state["phase"] == "done" and svc.state["source"] == "local"
    assert stubs[-1] == ("media", "forward", 30)

    # 3. During cooldown: unambiguous single-intent non-playback falls back locally with truthful cue
    svc.handle(None, "open Jellyfin")
    assert svc.state["phase"] == "done" and svc.state["source"] == "fallback"
    assert svc.state["hint"] == voice.FALLBACK_HINT
    assert stubs[-1] == ("open_app", "Jellyfin")

    # 4. During cooldown: compound query NEVER executes a partial local action
    before = len(stubs)
    t1 = time.monotonic()
    svc.handle(None, "open YouTube and find pancakes")
    assert (time.monotonic() - t1) * 1000 < 50.0
    assert len(stubs) == before
    assert svc.state["phase"] == "error"
    assert svc.state["reply"] == voice.OFFLINE_REPLY

    # 5. Once cooldown expires and server is reachable again, assistant auto-recovers
    llm = StubModelServer(lambda h, b, o: send_json(h, 200, {"choices": [{"message": {"role": "assistant", "content": "Back online."}}]}))
    try:
        svc.agent.url = llm.url
        svc.agent.cooldown_until = time.monotonic() - 1.0
        svc.handle(None, "who is this guy?")
        assert svc.state["phase"] == "done" and svc.state["source"] == "ai"
        assert svc.state["reply"] == "Back online."
        assert not svc.agent.in_cooldown()
    finally:
        llm.close()


def test_http_503_retries_at_most_once_then_enters_cooldown(stubs, monkeypatch):
    llm = StubModelServer(lambda h, b, o: send_json(h, 503, {"error": "loading model"}))
    try:
        voice = load_voice()
        monkeypatch.setattr(agent, "TRANSIENT_RETRY_DELAY", 0.05)
        configure("assistant", llm_url=llm.url)
        svc = voice.Service()

        svc.handle(None, "who is this guy?")
        assert len(llm.requests) == 2
        assert svc.state["phase"] == "error"
        assert svc.agent.in_cooldown()
    finally:
        llm.close()


def test_no_action_replay_after_mid_turn_cancel_or_post_tool_failure(stubs, monkeypatch):
    # Case A: two tool calls returned, cancel fires during tool #1 -> tool #2 must NEVER run
    call_log = []
    cancel_tok = agent.Cancel()

    def two_tool_llm(h, body, outer):
        send_json(
            h,
            200,
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {"id": "c1", "function": {"name": "media", "arguments": '{"action":"pause"}'}},
                                {"id": "c2", "function": {"name": "tv", "arguments": '{"action":"volume_up","times":2}'}},
                            ],
                        }
                    }
                ]
            },
        )

    def fake_run_tool_cancel(name, args):
        call_log.append((name, args))
        cancel_tok.set()  # user pressed Back while tool #1 ran
        return "paused"

    llm = StubModelServer(two_tool_llm)
    try:
        monkeypatch.setattr(tools, "run_tool", fake_run_tool_cancel)
        a = agent.Agent(llm.url, "demo-model", "", lambda *_: None)
        with pytest.raises(agent.Cancelled):
            a.run("pause and turn it up", lambda *_: None, cancel_tok)
        assert call_log == [("media", {"action": "pause"})]  # tool #2 never executed!
    finally:
        llm.close()

    # Case B: step 0 executes a tool, step 1 gets HTTP 502 -> NO retry and NO fallback replay!
    step_calls = []

    def fail_after_tool(h, body, outer):
        if len(outer.requests) == 1:
            send_json(
                h,
                200,
                {
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": "",
                                "tool_calls": [{"id": "c1", "function": {"name": "open_app", "arguments": '{"name":"Jellyfin"}'}}],
                            }
                        }
                    ]
                },
            )
        else:
            send_json(h, 502, {"error": "bad gateway"})

    llm2 = StubModelServer(fail_after_tool)
    try:
        voice = load_voice()
        configure("assistant", llm_url=llm2.url)
        monkeypatch.setattr(tools, "run_tool", lambda name, args: step_calls.append((name, args)) or "Error: uncertain")
        svc = voice.Service()

        svc.handle(None, "open Jellyfin")  # goes to LLM (not playback fast-path)
        assert step_calls == [("open_app", {"name": "Jellyfin"})]  # ran once via tool
        assert stubs == []  # did NOT replay via local fallback!
        assert len(llm2.requests) == 2  # step 1 did NOT retry after tool ran
        assert svc.state["phase"] == "error"
        assert svc.state["reply"] == voice.PARTIAL_REPLY
    finally:
        llm2.close()


def test_warming_state_shows_truthful_warming_status(stubs, monkeypatch):
    def slow_handler(h, body, outer):
        hold_until_disconnect(h, outer, seconds=10.0)

    llm = StubModelServer(slow_handler)
    try:
        voice = load_voice()
        monkeypatch.setattr(voice, "SLOW_AFTER", 0.05)
        configure("assistant", llm_url=llm.url)
        svc = voice.Service()
        svc.agent.warming = True

        t = threading.Thread(target=svc.handle, args=(None, "who is this guy?"), daemon=True)
        t.start()
        assert llm.request_received.wait(2.0)

        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not svc.state["slow"]:
            time.sleep(0.02)
        assert svc.state["status"] == "Warming up the assistant"
        assert svc.state["hint"] == voice.CANCEL_HINT

        svc.cancel_all()
        t.join(1.0)
    finally:
        llm.close()
