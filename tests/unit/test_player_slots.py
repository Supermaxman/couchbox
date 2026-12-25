"""Every MpvVideo function the QML calls (video.x(...), Y.video.x(...)) is one QML can call: a Slot
of couchbox.player.MpvVideo (the stop() that lost its decorator stopped no video in any app)."""

import re
from pathlib import Path

import pytest

UI = Path(__file__).resolve().parents[2] / "ui"


def called():
    names = set()
    for f in UI.rglob("*.qml"):
        if "stubs" in f.parts:
            continue
        names |= set(re.findall(r"\bvideo\.([a-zA-Z]+)\(", f.read_text()))
    return names


def test_qml_calls_only_slots():
    player = pytest.importorskip("couchbox.player")
    mo = player.MpvVideo.staticMetaObject
    slots = {bytes(mo.method(i).name()).decode() for i in range(mo.methodCount())}
    missing = sorted(n for n in called() if n not in slots)
    assert not missing, f"called from QML but not Slots: {missing}"


def test_the_stub_has_them_too():
    stub = (UI / "stubs/CouchPlayer/MpvVideo.qml").read_text()
    missing = sorted(n for n in called() if not re.search(rf"function {n}\(", stub))
    assert not missing, f"missing from the QML stub (screenshots): {missing}"


def test_a_new_file_is_covered_until_its_own_first_picture():
    """hasFrame: false from a new file's load until a render after mpv has its picture, so the apps
    cover the item meanwhile (it still holds the file before's last picture)."""
    import types

    player = pytest.importorskip("couchbox.player")
    emitted = []
    v = types.SimpleNamespace(_has_frame=True, _await_frame="", hasFrameChanged=types.SimpleNamespace(emit=lambda: emitted.append(1)))
    player.MpvVideo._new_file(v)  # loadfile: waiting for mpv's playback-restart
    assert (v._has_frame, v._await_frame, len(emitted)) == (False, "restart", 1)
    player.MpvVideo._on_prop(v, "frame", True)  # (a stray report before then: still covered)
    assert not v._has_frame
    v._await_frame = ""  # (the render after playback-restart drew it, and says so)
    player.MpvVideo._on_prop(v, "frame", True)
    assert v._has_frame and len(emitted) == 2
    player.MpvVideo._new_file(v, "")  # stop(): nothing shown, nothing awaited
    assert (v._has_frame, v._await_frame) == (False, "")


def done():
    from concurrent.futures import Future

    f = Future()
    f.set_result(None)
    return f


def preview_player():
    """MpvVideo's slots on a pretend mpv that does what's queued only when it's waited for (`result`) or
    `idle()`: anything given to it directly gets there first, as measured with the real one."""
    import types

    player = pytest.importorskip("couchbox.player")

    class Mpv(dict):
        def __init__(self):
            self.todo, self.did = [], []
            self.__dict__.update(mute=True, pause=True)

        def __setattr__(self, name, value):
            if name in ("pause", "mute"):
                self.did.append((name, value))
            self.__dict__[name] = value

        def command(self, *a):
            self.did.append(a[:2])
            if a[0] == "loadfile":
                self.opening = "pause=yes" in a[4]

        def opens(self):
            """The file given last, a moment later: its own options count from here on."""
            self.idle()
            if self.opening:
                self.pause = self.mute = True
            v._pictured = True
            v._on_prop("restarted", None)
            self.idle()

        def command_async(self, *a):
            self.todo.append(a)
            return types.SimpleNamespace(result=lambda timeout: self.idle())

        def idle(self):
            todo, self.todo = self.todo, []
            for a in todo:
                if a[0] == "set" and a[1] in ("pause", "mute"):
                    setattr(self, a[1], a[2] == "yes")
                else:
                    self.did.append(a[:2])

    emit = types.SimpleNamespace(emit=lambda *a: None)
    P = player.MpvVideo
    v = types.SimpleNamespace(
        mpv=Mpv(), _preloaded=None, _previewing=False, _pictured=False, _ended=True, _paused=True, _pos=0.0, _loads=0, _muted=False, _error="",
        _rate=types.SimpleNamespace(suspend=lambda on: None), endedChanged=emit, frameReady=emit, positionChanged=emit, hasFrameChanged=emit,
        PRELOAD_CACHE="4MiB", PREVIEW_CACHE="16MiB", _has_frame=False, _await_frame="", _leaving=False, _pos_pending=True, _debug=lambda what: None,
        _queued=None, _warm_at=-1, _warm_done=lambda: None, _start_as="",
    )  # fmt: skip
    for name in ("_new_file", "_cover", "_to_start", "_on_prop", "_queue", "_settle", "_cancel_preload", "_play_preloaded",
                 "preload", "preview", "endPreview", "loadWith", "setPaused", "togglePause", "warmUp"):  # fmt: skip
        setattr(v, name, types.MethodType(getattr(P, name), v))
    return v


def test_a_preloaded_video_plays_with_sound_after_the_warm_up():
    """warmUp()'s clip is opened muted and stays loaded 2.5 s; a card preloaded meanwhile used to
    take that mute for the viewer's, and its video played silent. Only toggleMute is the viewer's."""
    import types

    player = pytest.importorskip("couchbox.player")

    class FakeMpv(dict):
        mute = True  # warmUp's clip is loaded: mute=yes for that file
        pause = True

        def command(self, *a):
            pass

        def command_async(self, _set, name, value):
            setattr(self, name.replace("-", "_"), value == "yes")
            return done()

    v = types.SimpleNamespace(
        mpv=FakeMpv(), _preloaded=None, _ended=True, _paused=True, _pos=0.0, _loads=0, _muted=False, PRELOAD_CACHE="10MiB", _cover=lambda: None, _leaving=False,
        _rate=types.SimpleNamespace(suspend=lambda on: None), _error="", endedChanged=types.SimpleNamespace(emit=lambda: None),
        frameReady=types.SimpleNamespace(emit=lambda: None), _new_file=lambda *a: None, _queued=None, _warm_at=-1, _start_as="",
    )  # fmt: skip
    v._queue, v._settle = types.MethodType(player.MpvVideo._queue, v), types.MethodType(player.MpvVideo._settle, v)
    player.MpvVideo.preload(v, "https://v/1", 0.0, "")
    v._play_preloaded = lambda start: player.MpvVideo._play_preloaded(v, start)
    player.MpvVideo._play_preloaded(v, 0.0)
    assert v.mpv.mute is False and v.mpv.pause is False
    v._muted = True  # the viewer turned the sound off (M): a preloaded video keeps it off
    player.MpvVideo.preload(v, "https://v/2", 0.0, "")
    player.MpvVideo._play_preloaded(v, 0.0)
    assert v.mpv.mute is True


def test_a_previewed_video_plays_from_its_start_with_sound():
    """preview(): the focused card's file moves without sound; OK (loadWith) goes back to where it was
    asked to start, unless the preview has hardly begun, and a preview that ends leaves a playing video be."""
    v = preview_player()
    assert v.preview("https://v/1") is False and v.mpv.pause  # nothing ready
    v.preload("https://v/1", 40.0, "")
    assert v.preview("https://v/2") is False
    assert v.preview("https://v/1") is True
    v.mpv.idle()
    assert not v.mpv.pause and v.mpv.mute  # moving, silent
    assert v._await_frame == "restart"  # mpv has no picture of it yet: the card's stays
    v._pos, v._pictured, v._has_frame = 52.0, True, True
    v.endPreview()  # the focus left: back at its start, still
    assert not v._has_frame
    v.mpv.idle()
    assert v.mpv.pause and v.mpv.did[-1] == ("seek", 40.0) and v._pos == 40.0 and not v._pictured
    v._on_prop("time-pos", 52.1)  # a last position of the place it leaves: not the clock's
    assert v._pos == 40.0
    v._pictured = True  # (mpv has that picture now)
    v._on_prop("restarted", None)
    v._on_prop("time-pos", 40.1)
    assert v._pos == 40.1
    v.mpv.did.clear()
    v.loadWith("https://v/1", 40.0, "")  # OK: it plays from there at once, with sound
    assert v._await_frame == "render" and not v.mpv.did  # nothing waited for
    v.mpv.idle()
    assert not [a for a in v.mpv.did if a[0] in ("seek", "loadfile")] and not v.mpv.pause and v.mpv.mute is False
    v.endPreview()  # the card's end, after OK: the video plays on
    v.mpv.idle()
    assert not v.mpv.pause

    v = preview_player()  # played while it still moves (a phone casts the same video): from its start too
    v.preload("https://v/1", 0.0, "")
    v._pictured = True
    v.preview("https://v/1")
    assert v._await_frame == "render"  # it had a picture: shown at once
    v._pos = 12.0
    v.loadWith("https://v/1", 0.0, "")
    v.mpv.idle()
    assert ("seek", 0.0) in v.mpv.did and v._pos == 0.0 and v._await_frame == "restart" and v.mpv.mute is False and not v.mpv.pause


def test_another_video_right_after_a_preview_plays_from_its_own_start(monkeypatch):
    """A phone casts another video while a card moves: the preview's pause and seek don't reach it."""
    player = pytest.importorskip("couchbox.player")
    monkeypatch.setattr(player.QTimer, "singleShot", lambda *a: None)
    v = preview_player()
    v.preload("https://v/1", 40.0, "")
    v.preview("https://v/1")
    v.endPreview()
    v.loadWith("https://v/2", 0.0, "")
    v.mpv.idle()
    assert v.mpv.did.index(("seek", 40.0)) < v.mpv.did.index(("loadfile", "https://v/2")) and v.mpv.pause is False


def test_a_preview_or_ok_before_the_file_has_opened_moves_it():
    """A stream that comes late is opened and moved, or played, at once: the file's own options (paused,
    silent) count only once mpv opens it, after that."""
    v = preview_player()
    v.preload("https://v/1", 0.0, "")
    v.preview("https://v/1")
    v.mpv.opens()
    assert v.mpv.pause is False and v.mpv.mute is True  # moving, silent

    for keys, paused in (((), False), (("setPaused",), True), (("togglePause",), True), (("togglePause", "togglePause"), False)):
        v = preview_player()
        v.preload("https://v/1", 0.0, "")
        v.loadWith("https://v/1", 0.0, "")
        for key in keys:
            v.setPaused(True) if key == "setPaused" else v.togglePause()
        v.mpv.opens()
        assert (v.mpv.pause, v.mpv.mute) == (paused, False), keys
        v.mpv.pause = True  # paused by the viewer later: a seek leaves it so
        v._on_prop("restarted", None)
        v.mpv.idle()
        assert v.mpv.pause is True


def test_a_pause_right_after_ok_on_a_moving_card_holds():
    v = preview_player()
    for pause in (lambda: v.setPaused(True), v.togglePause):
        v.preload("https://v/1", 0.0, "")
        v.preview("https://v/1")
        v.loadWith("https://v/1", 0.0, "")
        pause()
        v.mpv.idle()
        assert v.mpv.pause is True


def test_the_warm_up_leaves_the_video_waiting_under_a_card(monkeypatch):
    """At the start, the first card's video may be ready before the warm-up, or come while its clip plays."""
    player = pytest.importorskip("couchbox.player")
    monkeypatch.setattr(player.QTimer, "singleShot", lambda *a: None)
    v = preview_player()
    v.preload("https://v/1", 0.0, "")
    v.warmUp()  # (its black clip replaced the video: OK played that)
    assert [a[1] for a in v.mpv.did if a[0] == "loadfile"] == ["https://v/1"] and v._preloaded

    v = preview_player()
    v.warmUp()
    v._ended, v._paused, v._pos = False, False, 0.3  # the clip is playing
    v.preload("https://v/1", 0.0, "")
    assert v._preloaded == ("https://v/1", 0.0) and v.mpv.did[-1] == ("loadfile", "https://v/1")
    v = preview_player()
    v._ended, v._paused, v._pos = False, False, 0.3  # a video is: left alone
    v.preload("https://v/1", 0.0, "")
    assert v._preloaded is None


def test_mpv_is_asked_nothing_before_the_first_picture():
    """The YouTube app reports what's playing every 0.3 s: right after OK, mpv may itself wait for the
    thread that asks (nothing moved for 0.4 s, and the video came later)."""
    import types

    P = pytest.importorskip("couchbox.player").MpvVideo

    class Mpv:
        asked = 0

        def __getattr__(self, name):
            Mpv.asked += 1
            return {"video_params": {"w": 1920, "h": 1080}, "container_fps": 24, "video_codec": "h264"}.get(name, 7)

    v = types.SimpleNamespace(mpv=Mpv(), _has_frame=False)
    assert (P.videoInfo(v), P.cacheTime(v), P.subText(v)) == ("", 0.0, "") and Mpv.asked == 0
    v._has_frame = True
    assert (P.videoInfo(v), P.cacheTime(v), P.subText(v)) == ("1920x1080@24 h264", 7.0, "7")
