"""The YouTube app's extras: SponsorBlock's segments and DeArrow's titles picked out of their
privacy answers (every video with the id's hash prefix), asking again after a dropped connection,
the settings file, and Hide Shorts. Made-up answers in the services' shapes; no network but this
machine's own."""

import hashlib
import json
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from couchbox.services import ytextras as X


def test_the_hash_prefix_is_all_they_are_told():
    assert X.prefix("vid00000001") == hashlib.sha256(b"vid00000001").hexdigest()[:4]


def test_segments_for_this_video_only_in_order():
    data = [
        {"videoID": "other000001", "segments": [{"category": "sponsor", "segment": [1, 2], "actionType": "skip"}]},
        {
            "videoID": "vid00000001",
            "segments": [
                {"category": "selfpromo", "segment": [300.5, 320], "actionType": "skip"},
                {"category": "sponsor", "segment": [60, 120], "actionType": "skip"},
                {"category": "nonsense", "segment": [1, 2]},
                {"category": "intro", "segment": [5, 5]},
            ],
        },
    ]
    segs = X.parse_segments(data, "vid00000001")
    assert [(s["category"], s["start"], s["end"]) for s in segs] == [("sponsor", 60.0, 120.0), ("selfpromo", 300.5, 320.0)]
    assert segs[0]["label"] == "Sponsor"
    assert X.parse_segments({"error": 1}, "vid00000001") == []


def test_dearrow_picks_a_new_title_and_a_frame():
    data = {
        "vid00000001": {
            "titles": [
                {"title": "YOU WON'T BELIEVE", "original": True, "votes": 9},
                {"title": "Bad one", "original": False, "votes": -2, "locked": False},
                {"title": "> How a bridge of paper holds a car", "original": False, "votes": 3},
            ],
            "thumbnails": [{"original": True, "votes": 1}, {"timestamp": 42.5, "original": False, "votes": 2}],
        }
    }
    b = X.parse_branding(data, "vid00000001")
    assert b["title"] == "How a bridge of paper holds a car"
    assert b["thumb"].endswith("videoID=vid00000001&time=42.5")
    assert X.parse_branding(data, "other000001") == {}
    assert X.parse_branding({"vid00000001": {"titles": [{"title": "Same", "original": True}]}}, "vid00000001") == {}


def test_settings_default_like_vacuumtube_and_keep_changes(tmp_path):
    s = X.Settings(str(tmp_path))
    st = s.get()
    assert st["sponsorblock"] and st["skip"]["sponsor"] and not st["skip"]["selfpromo"] and st["h264"] and not st["dearrow"]
    st = s.set("skip.selfpromo", True)
    st = s.set("hide_shorts", True)
    again = X.Settings(str(tmp_path)).get()
    assert again["skip"]["selfpromo"] and again["hide_shorts"] and again["skip"]["sponsor"]
    for bad in ("skip.nonsense", "nonsense", "skip"):
        try:
            s.set(bad, True)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_hide_shorts():
    page = {
        "shelves": [
            {"title": "Shorts", "items": [{"type": "short", "id": "s1"}]},
            {"title": "Mixed", "items": [{"type": "video", "id": "v1"}, {"type": "short", "id": "s2"}]},
            {"title": "", "items": [], "refresh": {"title": "Refresh", "token": "t"}},  # Home's Refresh row stays
        ],
        "more": "",
    }
    out = X.hide_shorts(page)
    assert [s["title"] for s in out["shelves"]] == ["Mixed", ""] and [i["id"] for i in out["shelves"][0]["items"]] == ["v1"]
    assert X.hide_shorts({"items": [{"type": "short"}, {"type": "video"}]}) == {"items": [{"type": "video"}]}


def test_captions_always_and_frame_rate_matching_settings(tmp_path):
    s = X.Settings(str(tmp_path))
    assert s.get()["captions_always"] is True and s.get()["match_rate"] == "off"
    assert s.set("captions_always", False)["captions_always"] is False
    assert s.set("match_rate", "always")["match_rate"] == "always"
    with pytest.raises(ValueError):
        s.set("match_rate", "sometimes")


def test_caption_style_settings_and_reset(tmp_path):
    s = X.Settings(str(tmp_path))
    cs = s.get()["caption_style"]
    assert cs == X.CAPTION_STYLE_DEFAULTS
    s.set("caption_style.font", "monospaced_sans")
    s.set("caption_style.color", "yellow")
    s.set("caption_style.size", "150")
    s.set("caption_style.text_opacity", "75")
    s.set("caption_style.edge", "drop_shadow")
    s.set("caption_style.bg_color", "blue")
    s.set("caption_style.bg_opacity", "50")
    s.set("caption_style.window_color", "white")
    s.set("caption_style.window_opacity", "25")
    again = X.Settings(str(tmp_path)).get()["caption_style"]
    assert again == {
        "font": "monospaced_sans",
        "color": "yellow",
        "size": "150",
        "text_opacity": "75",
        "edge": "drop_shadow",
        "bg_color": "blue",
        "bg_opacity": "50",
        "window_color": "white",
        "window_opacity": "25",
    }
    for bad_key, bad_val in [
        ("caption_style.unknown", "white"),
        ("caption_style.color", "purple"),
        ("caption_style.size", "999"),
        ("caption_style.edge", "glow"),
    ]:
        with pytest.raises(ValueError):
            s.set(bad_key, bad_val)
    reset = s.set("caption_style.reset", True)["caption_style"]
    assert reset == X.CAPTION_STYLE_DEFAULTS


class Service(ThreadingHTTPServer):
    """The three services on this machine, answering for any video. drop(): the connections open
    now are gone, which the app only learns by asking on one (the network forgot them)."""

    daemon_threads = True

    def __init__(self):
        self.asked = []  # the path of each question that reached us, dropped ones too
        self.connections, self.gone = set(), set()
        self.always_drop = False
        self.slow = 0.0
        self.together = None  # a Barrier: answer only once that many questions are here
        super().__init__(("127.0.0.1", 0), Handler)

    def drop(self):
        self.gone |= self.connections

    def handle_error(self, *_):  # an app that gave up waiting isn't news
        pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # connections are kept

    def setup(self):
        super().setup()
        self.server.connections.add(self.connection)

    def do_GET(self):
        srv, url = self.server, urlsplit(self.path)
        srv.asked.append(url.path)
        if srv.together:
            srv.together.wait(5)
        if srv.always_drop or self.connection in srv.gone:  # a reset, not a goodbye
            self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            self.close_connection = True
            self.connection.close()
            return
        time.sleep(srv.slow)
        vid = parse_qs(url.query).get("videoId", ["vid00000001"])[0]
        if "/skipSegments/" in url.path:
            answer = [{"videoID": v, "segments": [{"category": "sponsor", "segment": [60, 120]}]} for v in VIDEOS]
        elif "/branding/" in url.path:
            answer = {v: {"titles": [{"title": "Plain title", "votes": 1}]} for v in VIDEOS}
        else:
            answer = {"id": vid, "likes": 40, "dislikes": 2, "viewCount": 900}
        body = json.dumps(answer).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


VIDEOS = [f"vid0000000{n}" for n in range(1, 6)]


@pytest.fixture
def service(monkeypatch):
    srv = Service()
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    at = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setattr(X, "SPONSORBLOCK", f"{at}/api")
    monkeypatch.setattr(X, "RYD", f"{at}/votes")
    monkeypatch.setattr(X, "TIMEOUT", (1, 0.4))
    yield srv
    srv.shutdown()
    srv.server_close()


ASKS = {
    "sponsors": (lambda x, v: [s["category"] for s in x.segments(v)], ["sponsor"], []),
    "titles": (lambda x, v: x.branding(v), {"title": "Plain title"}, {}),
    "dislikes": (lambda x, v: x.votes(v), {"likes": 40, "dislikes": 2}, {}),
}


@pytest.mark.parametrize("what", ASKS)
def test_after_a_long_video_the_dropped_connection_is_asked_again(service, capsys, what):
    ask, answer, _ = ASKS[what]
    extras = X.Extras()
    assert ask(extras, VIDEOS[0]) == answer
    service.drop()
    assert ask(extras, VIDEOS[1]) == answer
    assert len(service.asked) == 3  # the first video's, the lost one, and once more
    assert "no answer" not in capsys.readouterr().out


def test_two_connections_kept_and_both_dropped(service):
    extras = X.Extras()
    service.together = threading.Barrier(2)
    with ThreadPoolExecutor(2) as pool:
        assert all(pool.map(extras.segments, VIDEOS[:2]))
    service.together = None
    assert len(service.connections) == 2
    service.drop()
    assert extras.segments(VIDEOS[2])
    assert len(service.asked) == 4


@pytest.mark.parametrize("what", ASKS)
def test_dropped_again_is_no_answer_and_the_next_video_asks_anew(service, capsys, what):
    ask, answer, nothing = ASKS[what]
    extras = X.Extras()
    service.always_drop = True
    assert ask(extras, VIDEOS[0]) == nothing
    assert len(service.asked) == 2  # no more than twice
    assert "no answer (ConnectionError)" in capsys.readouterr().out
    service.always_drop = False
    assert ask(extras, VIDEOS[0]) == answer


@pytest.mark.parametrize("what", ASKS)
def test_a_slow_service_is_asked_once(service, capsys, what):
    ask, _, nothing = ASKS[what]
    service.slow = 0.8
    assert ask(X.Extras(), VIDEOS[0]) == nothing
    assert len(service.asked) == 1
    assert "no answer (ReadTimeout)" in capsys.readouterr().out


@pytest.mark.parametrize("trouble", ["refused", "timeout", "no name"])
def test_no_internet_is_tried_once(monkeypatch, trouble):
    tries = []

    def connect(address, *_, **__):
        tries.append(address)
        raise {"refused": ConnectionRefusedError(), "timeout": TimeoutError(), "no name": socket.gaierror(-3, "try again")}[trouble]

    monkeypatch.setattr("urllib3.util.connection.create_connection", connect)
    assert X.Extras().segments(VIDEOS[0]) == []
    assert len(tries) == 1
