"""The stream worker (ytworker): yt-dlp's information kept until its addresses expire, a video
asked for before any prefetch, and the app's side of the pipe."""

import heapq
import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from couchbox.services import ytstream, ytworker


def fmt(fid, vcodec, acodec, height, expire):
    return {
        "format_id": fid,
        "vcodec": vcodec,
        "acodec": acodec,
        "height": height,
        "width": height * 16 // 9,
        "url": f"https://media.example/videoplayback?expire={expire}&itag={fid}",
    }


def info(vid, expire):
    return {"id": vid, "title": "A video", "duration": 600, "formats": [fmt("18", "avc1.42001E", "mp4a.40.2", 360, expire)]}


def test_kept_until_the_addresses_expire():
    c = ytworker.Cache()
    soon, later = int(time.time()) + 600, int(time.time()) + 6 * 3600
    c.put("a", info("a", soon))  # inside the margin: not kept
    c.put("b", info("b", later))
    assert c.get("a") is None and c.get("b")["id"] == "b"
    assert ytworker.expires(info("b", later)) == later


def test_resolve_first_then_prefetches_newest_first(monkeypatch):
    asked = []

    def extract(vid, phases=None, visitor=""):
        asked.append(vid)
        return info(vid, int(time.time()) + 6 * 3600)

    monkeypatch.setattr(ytstream, "extract", extract)
    out = io.StringIO()
    w = ytworker.Worker(out)
    w.take({"n": 1, "op": "prefetch", "args": {"id": "old"}})
    w.take({"n": 2, "op": "prefetch", "args": {"id": "new"}})
    w.take({"n": 3, "op": "resolve", "args": {"id": "now"}})
    while w.queue:
        prio, stamp, _, req = __import__("heapq").heappop(w.queue)
        w.run_one(req, -stamp if prio else time.monotonic())
    assert asked == ["now", "new", "old"]
    answers = [json.loads(ln) for ln in out.getvalue().splitlines()]
    assert answers[0]["n"] == 3 and answers[0]["result"]["url"].startswith("https://media.example/")
    # asked again: from what's kept, at once
    w.run_one({"n": 4, "op": "resolve", "args": {"id": "new"}}, time.monotonic())
    last = json.loads(out.getvalue().splitlines()[-1])
    assert last["result"]["timing"]["cached"] and asked == ["now", "new", "old"]


def test_an_unplayable_video_says_why(monkeypatch):
    def extract(vid, phases=None, visitor=""):
        raise ytstream.Unavailable("This video is private.")

    monkeypatch.setattr(ytstream, "extract", extract)
    out = io.StringIO()
    ytworker.Worker(out).run_one({"n": 9, "op": "resolve", "args": {"id": "x"}}, time.monotonic())
    assert json.loads(out.getvalue()) == {"n": 9, "error": "This video is private.", "unavailable": True}


def test_no_yt_dlp_yet_is_not_ready(monkeypatch):
    """A new box before yt-dlp arrives: "not ready", so the app waits instead of showing an error."""

    def extract(vid, phases=None, visitor=""):
        raise ytstream.NotReady("Getting YouTube ready…")

    monkeypatch.setattr(ytstream, "extract", extract)
    out = io.StringIO()
    ytworker.Worker(out).run_one({"n": 9, "op": "resolve", "args": {"id": "x"}}, time.monotonic())
    assert json.loads(out.getvalue()) == {"n": 9, "error": "Getting YouTube ready…", "unavailable": True, "not_ready": True}


def test_a_kept_video_is_answered_at_once_not_behind_a_prefetch(monkeypatch):
    out = io.StringIO()
    w = ytworker.Worker(out)
    w.cache.put("kept", info("kept", int(time.time()) + 6 * 3600))
    w.take({"n": 7, "op": "prefetch", "args": {"id": "other"}})  # queued (no worker thread runs here)
    w.take({"n": 8, "op": "resolve", "args": {"id": "kept"}})
    for _ in range(50):
        if out.getvalue():
            break
        time.sleep(0.02)
    answer = json.loads(out.getvalue().splitlines()[0])
    assert answer["n"] == 8 and answer["result"]["timing"]["cached"] and len(w.queue) == 1


def test_play_overtakes_queued_signed_prefetch_with_its_player_response(monkeypatch):
    client = ytworker.Client()
    output = io.StringIO()
    worker = ytworker.Worker(output)
    key = "video|viewer"
    fetched = []
    decoded = []

    def fetch():
        fetched.append(key)
        return {"test": "signed response"}

    def decode(response, *args, **kwargs):
        decoded.append(response)
        return info("video", int(time.time()) + 7200)

    def run_next():
        priority, stamp, _, req = heapq.heappop(worker.queue)
        worker.run_one(req, -stamp if priority else time.monotonic())
        return req["op"]

    def call(op, **args):
        worker.take({"op": op, "n": 2, "args": args})
        if args.get("player"):
            assert run_next() == "resolve"
        return json.loads(output.getvalue().splitlines()[-1])["result"]

    def queue_prefetch(vid, **args):
        worker.take({"op": "prefetch", "n": 1, "args": dict(args, id=vid)})

    monkeypatch.setattr(client, "call", call)
    monkeypatch.setattr(client, "prefetch", queue_prefetch)
    monkeypatch.setattr(ytstream, "from_player", decode)
    monkeypatch.setattr(ytstream, "extract", lambda *args: pytest.fail("unexpected Guest lookup"))
    monkeypatch.setattr(ytworker, "touch", lambda url: None)
    client.signed_stream("video", key, fetch, prefetch=True)
    assert worker.cache.get(key) is None
    played = client.signed_stream("video", key, fetch)
    assert played["url"].startswith("https://media.example/")
    assert run_next() == "prefetch"
    assert fetched == [key] and decoded == [{"test": "signed response"}]
    client.signed_stream("video", key, fetch, prefetch=True)
    assert not worker.queue  # successfully prepared; no more background work


def test_overlapping_signed_lookups_share_only_the_same_profile():
    client = ytworker.Client()
    started, finish = threading.Event(), threading.Event()
    fetched = []

    def fetch():
        fetched.append("primary")
        started.set()
        assert finish.wait(2)
        return {"source": "primary"}

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(client.signed_player, "video|primary", fetch)
        assert started.wait(2)
        second = pool.submit(client.signed_player, "video|primary", fetch)
        assert client.signed_player("video|other", lambda: {"source": "other"}) == {"source": "other"}
        finish.set()
        assert first.result() is second.result()
    assert fetched == ["primary"]


def test_failed_signed_lookup_can_be_retried():
    client = ytworker.Client()

    def fail():
        raise TimeoutError()

    with pytest.raises(TimeoutError):
        client.signed_player("video|viewer", fail)
    assert client.signed_player("video|viewer", lambda: {"retry": True}) == {"retry": True}


def test_our_own_player_answer_deciphered():
    pr = {
        "playabilityStatus": {"status": "OK"},
        "videoDetails": {"videoId": "vid00000001", "title": "A video", "author": "Orbit Lab", "lengthSeconds": "600"},
        "streamingData": {
            "adaptiveFormats": [
                {
                    "itag": 137,
                    "mimeType": 'video/mp4; codecs="avc1.640028"',
                    "width": 1920,
                    "height": 1080,
                    "fps": 30,
                    "bitrate": 4000000,
                    "signatureCipher": "s=SIG1&sp=sig&url=https%3A%2F%2Fmedia.example%2Fvideoplayback%3Fitag%3D137%26n%3DNNN%26expire%3D1999999999",
                },
                {
                    "itag": 140,
                    "mimeType": 'audio/mp4; codecs="mp4a.40.2"',
                    "bitrate": 130000,
                    "audioChannels": 2,
                    "url": "https://media.example/videoplayback?itag=140&n=NNN&expire=1999999999",
                },
            ]
        },
        "storyboards": {
            "playerStoryboardSpecRenderer": {
                "spec": "https://i.example/sb/$L/$N.jpg?x=1|48#27#100#10#10#0#default#rs$A|80#45#100#10#10#2000#M$M#rs$B"
            }
        },
    }
    asked = {}

    def solve(n, sig):
        asked.update(n=n, sig=sig)
        return {"NNN": "nnn"}, {"SIG1": "sig1"}

    info = ytstream.from_player(pr, solve)
    v, a = ytstream.pick(info["formats"])
    assert asked == {"n": ["NNN", "NNN"], "sig": ["SIG1"]}
    assert v["format_id"] == "137" and "n=nnn" in v["url"] and "sig=sig1" in v["url"] and v["vcodec"] == "avc1.640028"
    assert a["format_id"] == "140" and "n=nnn" in a["url"]
    out = ytstream.playable(info)
    assert out["protocol"] == "dash" and out["url"].startswith("edl://") and not out["wait"]
    sb = ytstream.storyboard(info["formats"])
    assert sb["cols"] == 10 and sb["sheets"][0]["url"] == "https://i.example/sb/1/M0.jpg?x=1&sigh=rs$B"
    # a live stream with only its adaptive formats: their segments through ytlive (on this box)
    live = ytstream.from_player(dict(pr, videoDetails={"isLive": True}), solve)
    assert live["is_live"] and all(f["url"].startswith("http://127.0.0.1:") for f in live["formats"])
    # a video YouTube auto-dubs: each track's language and name (the TV client's, in English)
    dub = {"audioIsDefault": False, "displayName": "Korean", "id": "ko.3"}
    orig = {"audioIsDefault": True, "displayName": "English (US) original", "id": "en-US.4"}
    raw = pr["streamingData"]["adaptiveFormats"]
    dubbed = dict(pr, streamingData={"adaptiveFormats": [raw[0], dict(raw[1], audioTrack=dub), dict(raw[1], audioTrack=orig)]})
    info = ytworker.slim(ytstream.from_player(dubbed, solve))
    assert ytstream.audio_tracks(info["formats"]) == [
        {"lang": "en-US", "name": "English (US) original", "original": True},
        {"lang": "ko", "name": "Korean", "original": False},
    ]
    assert ytstream.playable(info)["audio"] == "en-US" and ytstream.playable(info, audio="ko")["audio"] == "ko"
    # one YouTube won't play: the usual way instead
    import pytest

    with pytest.raises(ytstream.Unavailable):
        ytstream.from_player(dict(pr, playabilityStatus={"status": "LOGIN_REQUIRED", "reason": "Sign in"}), solve)


def test_sixty_frames_win_at_the_same_height():
    # H.264 1080p60 (299) over 1080p30 (137), 720p60 (298) under the 1080p cap's best
    fs = [
        {
            "format_id": "137",
            "vcodec": "avc1.640028",
            "acodec": "none",
            "height": 1080,
            "width": 1920,
            "fps": 30,
            "tbr": 4000,
            "url": "https://m/137",
        },
        {
            "format_id": "299",
            "vcodec": "avc1.64002a",
            "acodec": "none",
            "height": 1080,
            "width": 1920,
            "fps": 60,
            "tbr": 6000,
            "url": "https://m/299",
        },
        {
            "format_id": "298",
            "vcodec": "avc1.4d4020",
            "acodec": "none",
            "height": 720,
            "width": 1280,
            "fps": 60,
            "tbr": 3500,
            "url": "https://m/298",
        },
        {"format_id": "140", "vcodec": "none", "acodec": "mp4a.40.2", "abr": 128, "url": "https://m/140"},
    ]
    v, a = ytstream.pick(fs)
    assert v["format_id"] == "299" and a["format_id"] == "140"
    assert ytstream.pick(fs, max_height=720)[0]["format_id"] == "298"
    out = ytstream.playable({"formats": fs})
    assert out["itags"] == ["299", "140"] and out["fps"] == 60


MASTER = """#EXTM3U
#EXT-X-INDEPENDENT-SEGMENTS
#EXT-X-STREAM-INF:BANDWIDTH=1500000,CODECS="avc1.4d401f,mp4a.40.2",RESOLUTION=1280x720,FRAME-RATE=30
https://manifest.example/720.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=4500000,CODECS="avc1.64002a,mp4a.40.2",RESOLUTION=1920x1080,FRAME-RATE=60
https://manifest.example/1080p60.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=4000000,CODECS="avc1.640028,mp4a.40.2",RESOLUTION=1920x1080,FRAME-RATE=30
https://manifest.example/1080p30.m3u8
"""


def test_a_live_stream_signed_in_from_its_hls_master():
    pr = {
        "playabilityStatus": {"status": "OK"},
        "videoDetails": {"videoId": "live0000001", "isLive": True, "title": "Live"},
        "streamingData": {"hlsManifestUrl": "https://manifest.example/master.m3u8"},
    }

    class R:
        text = MASTER

    info = ytstream.from_player(pr, lambda n, sig: ({}, {}), lambda url, timeout=None: R())
    out = ytstream.playable(info)
    assert out["live"] and out["url"] == "https://manifest.example/1080p60.m3u8" and out["fps"] == 60 and out["protocol"] == "hls"


def test_hls_sound_renditions_go_with_video_only_variants():
    master = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="234",NAME="Default",DEFAULT=YES,URI="https://manifest.example/audio.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=4500000,CODECS="avc1.64002a",RESOLUTION=1920x1080,FRAME-RATE=30,AUDIO="234"
https://manifest.example/video.m3u8
"""
    out = ytstream.playable({"live_status": "is_live", "formats": ytstream.hls_formats(master)})
    assert out["url"] == "https://manifest.example/video.m3u8" and "audio-file=" in out["opts"] and "audio.m3u8" in out["opts"]


def test_captions_every_track_and_a_translation_when_none_is_english():
    """A video whose only captions are Spanish, generated: they're offered, and English by
    YouTube's translation (the owner's "no captions" on a video VacuumTube had them for)."""
    from couchbox.services import ytworker

    pr = {
        "playabilityStatus": {"status": "OK"},
        "videoDetails": {"videoId": "capt0000001", "title": "Una prueba", "lengthSeconds": "60"},
        "streamingData": {
            "adaptiveFormats": [
                {
                    "itag": 137,
                    "url": "https://media.example/vp?itag=137",
                    "mimeType": 'video/mp4; codecs="avc1.640028"',
                    "width": 1920,
                    "height": 1080,
                },
                {"itag": 140, "url": "https://media.example/vp?itag=140", "mimeType": 'audio/mp4; codecs="mp4a.40.2"', "audioChannels": 2},
            ]
        },
        "captions": {
            "playerCaptionsTracklistRenderer": {
                "captionTracks": [
                    {
                        "baseUrl": "https://www.youtube.example/api/timedtext?v=capt0000001&lang=es&kind=asr",
                        "languageCode": "es",
                        "kind": "asr",
                        "name": {"simpleText": "Spanish (auto-generated)"},
                        "isTranslatable": True,
                    }
                ]
            }
        },
    }
    info = ytworker.slim(ytstream.from_player(pr, lambda n, s: ({}, {})))
    got = ytstream.captions(info)
    assert [(c["lang"], c["auto"], c["translated"]) for c in got] == [("en", True, True), ("es", True, False)]
    assert got[0]["url"].endswith("&fmt=vtt&tlang=en") and got[0]["name"] == "English (auto-translated)"
    assert got[1]["name"] == "Spanish (auto-generated)"


def test_captions_from_ytdlp_keep_the_spoken_language():
    info = {
        "subtitles": {"de": [{"ext": "vtt", "url": "https://s.example/de", "name": "German"}]},
        "automatic_captions": {
            "de-orig": [{"ext": "vtt", "url": "https://s.example/de-orig", "name": "German (Original)"}],
            "en": [{"ext": "vtt", "url": "https://s.example/en", "name": "English"}],
            "fr": [{"ext": "vtt", "url": "https://s.example/fr", "name": "French"}],
        },
    }
    from couchbox.services import ytworker

    got = ytstream.captions(ytworker.slim(info))
    assert [(c["lang"], c["auto"], c["translated"]) for c in got] == [("de", False, False), ("en", True, True), ("de", True, False)]


# YouTube's generated captions, as /api/timedtext?fmt=vtt sends them: a time for each word, a
# line of one space as a cue's blank line, a 10 ms cue holding the finished line
GENERATED_VTT = "\n".join(
    [
        "WEBVTT",
        "Kind: captions",
        "Language: en",
        "",
        "00:00:00.800 --> 00:00:03.390 align:start position:0%",
        " ",
        "On<00:00:00.900><c> the</c><00:00:01.300><c> afternoon</c>",
        "",
        "00:00:03.390 --> 00:00:03.400 align:start position:0%",
        "On the afternoon",
        " ",
        "",
        "00:00:03.400 --> 00:00:06.390 align:start position:0%",
        "On the afternoon",
        "a<00:00:03.600><c> sturdy</c><00:00:04.100><c> Cessna</c>",
        "",
    ]
)


def test_generated_captions_show_each_word_as_its_spoken():
    out = ytstream.rolling_vtt(GENERATED_VTT)
    cues = [c.split("\n") for c in out.strip().split("\n\n")[1:]]
    assert [c[0].split(" align")[0] for c in cues] == [
        "00:00:00.800 --> 00:00:00.900",
        "00:00:00.900 --> 00:00:01.300",
        "00:00:01.300 --> 00:00:03.390",
        "00:00:03.390 --> 00:00:03.400",
        "00:00:03.400 --> 00:00:03.600",
        "00:00:03.600 --> 00:00:04.100",
        "00:00:04.100 --> 00:00:06.390",
    ]
    assert cues[0][1:] == ["On"]
    assert cues[2][1:] == ["On the afternoon"]
    assert cues[3][1:] == ["On the afternoon", " "]  # the hold cue as it was
    assert cues[4][1:] == ["On the afternoon", "a"]  # the line before stays above
    assert cues[6][1:] == ["On the afternoon", "a sturdy Cessna"]
    assert cues[6][0].endswith(" align:start position:0%")
    assert "<" not in out


def test_captions_without_word_times_are_left_alone():
    own = "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nHello there.\n\n00:00:04.000 --> 00:00:06.000\n<i>Music</i>\n"
    assert ytstream.rolling_vtt(own) == own


def test_each_caption_line_gets_its_own_cue_bottom_first():
    vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000 align:start\nfirst line\nsecond line\n\n00:00:02.000 --> 00:00:03.000\nalone\n \n"
    cues = [c.split("\n") for c in ytstream.lines_apart(vtt).strip().split("\n\n")[1:]]
    assert cues == [
        ["00:00:01.000 --> 00:00:02.000 align:start", "second line"],  # mpv stacks the next one above it
        ["00:00:01.000 --> 00:00:02.000 align:start", "first line"],
        ["00:00:02.000 --> 00:00:03.000", "alone"],  # (a blank line left out)
    ]
