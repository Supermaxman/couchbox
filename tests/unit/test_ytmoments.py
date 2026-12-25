"""Caption times, full-track candidate selection and the native player's cancellable lookup."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from couchbox import paths, settings
from couchbox.daemon import api, server
from couchbox.services import ytmoments as moments

TRACK = """WEBVTT

intro
00:00:00.320 --> 00:00:02.960 align:start
we're<00:00:01.040><c> cooking</c>

00:00:02.960 --> 00:00:02.970
we're cooking

00:00:02.970 --> 00:00:05.200
we're cooking
pancakes from scratch

00:00:05.210 --> 00:00:08.000
mmm that's good

00:04:12.375 --> 00:04:17.840
mmm that's good
"""


def test_source_quotes_carry_original_milliseconds_and_distant_repeats():
    cues = moments.parse(TRACK, automatic=True)
    assert [(c.start, c.end, c.text) for c in cues] == [
        (320, 2960, "we're cooking"),
        (2970, 5200, "pancakes from scratch"),
        (5210, 8000, "mmm that's good"),
        (252375, 257840, "mmm that's good"),
    ]
    assert [moments.clock(c.start) for c in moments.literal(cues, "GOOD")] == ["0:05.210", "4:12.375"]
    assert moments.literal(cues, "taste reaction") == []
    assert moments.shortlist(cues, "taste reaction") == cues


def test_multiline_manual_cue_and_bad_or_unspoken_cues():
    vtt = "WEBVTT\r\n\r\n01:04:12.375 --> 01:04:17.840\r\n<i>bread &amp;</i>\r\nbutter\r\n"
    vtt += "\n\n02:00:00.000 --> 02:00:01.000\n[Music]\n\n01:01:10.000 --> 01:01:09.000\ninvalid\n"
    vtt += "\n\nNOTE ignore a note\n\n00:02:03.000 --> broken\nNo usable time."
    got = moments.parse(vtt)
    assert len(got) == 1
    assert (moments.clock(got[0].start), got[0].text) == ("1:04:12.375", "bread & butter")


def test_shortlist_uses_query_terms_across_the_whole_track_and_respects_both_caps():
    cues = [moments.Cue(i, i + 1, f"Finding a peak in the data {i}") for i in range(978)]
    target = moments.Cue(2874050, 2882480, "I'm going to find the global maximum on column j.")
    cues[856] = target
    cues[904] = moments.Cue(2970670, 2975670, "It was the maximum element in that column.")
    assert moments.shortlist(cues, "largest in column") == [target, cues[904]]
    assert moments.shortlist(cues, "why sourdough?") == []
    for text in ("a peak", "a peak" * 30):
        many = [moments.Cue(i, i + 1, text) for i in range(1000)]
        chosen = moments.shortlist(many, "peak")
        assert 0 < len(chosen) <= moments.MAX_CUES
        assert sum(len(c.text) for c in chosen) <= moments.MAX_CHARS


@pytest.mark.parametrize(
    "url", ["https://8.8.8.8/v1", "file:///private", "https://user@localhost/v1", "http://169.254.169.254", "https://[::ffff:8.8.8.8]"]
)
def test_disallowed_model_destinations(url):
    assert not moments.destination({"voice.llm.url": url, "voice.llm.model": "demo"})


@pytest.mark.parametrize(
    "first,second,allowed",
    [
        (9, 255, False),
        (10, 255, True),
        (11, 0, False),
        (172, 15, False),
        (172, 16, True),
        (172, 31, True),
        (172, 32, False),
        (192, 167, False),
        (192, 168, True),
        (192, 169, False),
        (192, 0, False),
    ],
)
def test_rfc1918_boundaries(first, second, allowed):
    assert moments.home_address(f"{first}.{second}.2.1") is allowed


@pytest.mark.parametrize("dismiss", [True, False], ids=["cancel", "deadline"])
def test_panel_and_daemon_cancel_the_http_connection_and_keep_literal_lookup(box, monkeypatch, dismiss):
    """A real Qt Unix socket → daemon → stalled HTTP server. Back/clear must reach the HTTP peer."""
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QObject
    from PySide6.QtGui import QGuiApplication

    from couchbox.ytmomentpanel import MomentLookup

    app = QGuiApplication.instance() or QGuiApplication([])
    backend = QObject()
    backend.demo = False
    lookup = MomentLookup(backend)
    replies = []
    ready = asyncio.Event()
    answered = asyncio.Event()
    lookup.trackReady.connect(lambda usable, _host: ready.set() if usable else None)

    def result(rows, note):
        replies.append((rows, note))
        answered.set()

    lookup.result.connect(result)

    async def check():
        seen = asyncio.Event()
        disconnected = asyncio.Event()
        received = []

        async def model(reader, writer):
            try:
                header = await reader.readuntil(b"\r\n\r\n")
                size = next(int(h.split(b":")[1]) for h in header.splitlines() if h.lower().startswith(b"content-length:"))
                received.append(json.loads(await reader.readexactly(size)))
                seen.set()
                assert await reader.read(1) == b""
                disconnected.set()
            finally:
                writer.close()

        async def until(event, timeout=3):
            async with asyncio.timeout(timeout):
                while not event.is_set():
                    app.processEvents()
                    await asyncio.sleep(0.005)

        http = await asyncio.start_server(model, "127.0.0.1", 0)
        daemon = await asyncio.start_unix_server(server.handle, path=str(paths.socket_path()))
        async with http, daemon:
            host = f"127.0.0.1:{http.sockets[0].getsockname()[1]}"
            settings.update({"voice.llm.url": f"http://{host}/v1", "voice.llm.model": "demo"})
            lookup.openTrack("", True, TRACK)
            await until(ready)
            lookup.search("taste reaction", True)
            await until(seen)
            body = received[0]
            prompt = json.loads(body["messages"][1]["content"])
            assert prompt == {
                "question": "taste reaction",
                "captions": {f"C{i}": c.text for i, c in enumerate(moments.parse(TRACK, True), 1)},
            }
            assert set(body) == {"model", "messages", "temperature", "stream", "max_tokens", "chat_template_kwargs"}
            if dismiss:
                lookup.clear()
                await until(disconnected)
                assert not replies
            else:
                await until(answered, timeout=10.5)
                await until(disconnected)
                assert replies.pop() == ([], "Home model unavailable. Try exact words.")
                answered.clear()
            assert lookup.seconds(0) == -1
            if dismiss:
                ready.clear()
                lookup.openTrack("", True, TRACK)
                await until(ready)
            lookup.search("good", False)
            await until(answered)
            rows, _ = replies.pop()
            assert [r["time"] for r in rows] == ["0:05.210", "4:12.375"]
            assert lookup.seconds(0) == 5.21
            assert len(received) == 1

    asyncio.run(check())


def test_model_reply_must_be_an_offered_id_and_http_redirect_is_never_followed(monkeypatch):
    async def check():
        responses = [("200 OK", "C2"), ("200 OK", "NONE"), ("200 OK", "C9"), ("200 OK", "0:05.210"), ("307 Temporary Redirect", "")]
        calls = []

        async def model(reader, writer):
            header = await reader.readuntil(b"\r\n\r\n")
            calls.append(header.splitlines()[0])
            status, content = responses.pop(0)
            data = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
            writer.write(f"HTTP/1.1 {status}\r\nLocation: /other\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)
            await writer.drain()
            writer.close()

        http = await asyncio.start_server(model, "127.0.0.1", 0)
        async with http:
            host = f"localhost:{http.sockets[0].getsockname()[1]}"
            config = {"voice.llm.url": f"http://{host}/v1", "voice.llm.model": "demo"}
            monkeypatch.setattr(settings, "load", lambda: config)
            rank = api.METHODS["assistant.findMoment"].fn
            assert await rank("question", ["first", "second"], host) == {"id": "C2"}
            assert await rank("question", ["first", "second"], host) == {"id": ""}
            for _ in range(3):
                with pytest.raises(api.UserError):
                    await rank("question", ["first", "second"], host)
            with pytest.raises(api.UserError):
                await rank("question", ["not sent"], "previous-host")
            assert calls == [b"POST /v1/chat/completions HTTP/1.1"] * 5

    asyncio.run(check())


def test_only_cue_selection_uses_fractional_exact_seek():
    from couchbox.player import MpvVideo

    log = []
    mpv = SimpleNamespace(seekable=True, command=lambda *args: log.append(args))
    video = SimpleNamespace(mpv=mpv, _has_frame=True, _dur=30, _after_seek=lambda _detail: None, _settle=lambda: None)
    assert MpvVideo.seekToCue(video, 5.21) is True
    mpv.seekable = False
    assert MpvVideo.seekToCue(video, 8) is False
    assert log == [("seek", 5.21, "absolute+exact")]
