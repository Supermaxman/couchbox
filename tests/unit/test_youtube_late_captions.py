"""A video's own captions that run behind the speech (a TV station's, typed live for the broadcast):
told by YouTube's generated ones, and left out where the player, Find a moment and the voice
assistant pick a track by themselves."""

import json
import re
import runpy
import time
import types
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

from couchbox.services import ytstream as S
from couchbox.voice import watching

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "ui"
SPEECH = [f"{a} {b}" for a in ("red", "green", "blue", "white", "black") for b in ("snow", "ice", "hat", "nose", "coal", "scarf")]


def at(x):
    return S._vtt_stamp(x)


def generated(words, start=0.0, step=0.5):
    """YouTube's: two words a line, each word's time in it, the line before carried above."""
    out, above = ["WEBVTT\nKind: captions\nLanguage: en"], " "
    for i in range(0, len(words), 2):
        t = start + i * step
        a, b = words[i], words[i + 1]
        out.append(f"{at(t)} --> {at(t + 2 * step)} align:start position:0%\n{above}\n{a}<{at(t + step)}><c> {b}</c>")
        above = f"{a} {b}"
    return "\n\n".join(out) + "\n"


def own(words, late=0.0, step=0.5, line=4):
    """A channel's: a line at a time, in capitals, shown as its first word starts (and `late`)."""
    out = ["WEBVTT\nKind: captions\nLanguage: en"]
    for i in range(0, len(words), line):
        t = max(0.0, i * step + late)
        out.append(f"{at(t)} --> {at(t + line * step)}\n{' '.join(words[i : i + line]).upper()}.")
    return "\n\n".join(out) + "\n"


WORDS = " ".join(SPEECH).split()
SPOKEN = generated(WORDS)


def test_how_late_a_videos_own_captions_run():
    assert -2 < S.late_by(own(WORDS), SPOKEN) <= 0  # in time: a line comes as its first word is said
    assert S.late_by(own(WORDS, late=6), SPOKEN) >= 4
    assert S.late_by(own(WORDS, late=1), SPOKEN) < S.LATE
    # another language, too few words, or nothing at all: can't tell
    assert S.late_by(own(["mot", "un", "deux", "trois"] * 15), SPOKEN) is None
    assert S.late_by(own(WORDS[:8], late=6), SPOKEN) is None
    assert S.late_by("", SPOKEN) is None and S.late_by("<html>", "") is None


def test_words_cut_in_two_count_from_their_first_part():
    # a broadcast's letters come in pairs, and its lines roll up: "SN" "OW", then the line again, above
    rows = ["WEBVTT"]
    for i, w in enumerate(WORDS):
        t = i * 0.5 + 5
        rows.append(f"{at(t)} --> {at(t + 0.4)}\n \n{w[:2].upper()}<{at(t + 0.2)}><c>{w[2:].upper()} </c>")
        rows.append(f"{at(t + 0.4)} --> {at(t + 0.5)}\n{w.upper()}\n ")
    assert S.late_by("\n\n".join(rows), SPOKEN) == 5.0


def test_italics_are_not_words():
    italic = re.sub(r"(?m)^([A-Z ]+\.)$", r"<i>\1</i>", own(WORDS, late=6))
    assert "<i>RED" in italic and S.late_by(italic, SPOKEN) == S.late_by(own(WORDS, late=6), SPOKEN)


def test_phrases_said_twice_are_left_out():
    chorus = ["one", "two", "three", "four", "five"] * 12
    assert S.late_by(own(chorus, late=6), generated(chorus)) is None


def test_only_the_start_of_hours_of_captions_is_compared():
    many = [f"w{i}" for i in range(6000)]  # 50 minutes, the second half out of time
    text = own(many[:3000]) + "\n" + "\n\n".join(own(many, late=60).split("\n\n")[751:])
    began = time.monotonic()
    assert S.late_by(text, generated(many)) < S.LATE
    assert time.monotonic() - began < 2


def test_its_own_captions_name_the_generated_ones_in_their_language():
    def vtt(url, **more):
        return [{"ext": "vtt", "url": url, **more}]

    caps = S.captions({"subtitles": {"en-US": vtt("own"), "de": vtt("german")}, "automatic_captions": {"en": vtt("asr", orig=True)}})
    assert [(c["url"], c.get("spoken")) for c in caps] == [("own", "asr"), ("german", None), ("asr", None)]
    # a translation isn't what is said
    info = {"subtitles": {"en": vtt("own")}, "automatic_captions": {"es-orig": vtt("spanish"), "en": vtt("translated")}}
    caps = S.captions(info)
    assert [(c["url"], c["translated"], c.get("spoken")) for c in caps] == [
        ("own", False, None),
        ("translated", True, None),
        ("spanish", False, None),
    ]


def test_the_generated_ones_stay_among_many_languages():
    def vtt(url, **more):
        return [{"ext": "vtt", "url": url, **more}]

    many = {lang: vtt(f"own-{lang}") for lang in "en de fr es it ja ko pt ru zh nl pl sv da".split()}
    caps = S.captions({"subtitles": many, "automatic_captions": {"en": vtt("asr", orig=True)}})
    assert len(caps) == 12 and caps[0]["spoken"] == caps[-1]["url"] == "asr"
    caps = S.captions({"subtitles": many, "automatic_captions": {}})
    assert len(caps) == 12 and not any(c["auto"] for c in caps)


def test_the_generated_ones_as_ytdlp_lists_them():
    # as yt-dlp had them for a dubbed video (Dec 2026): HLS playlists first, then every dub's
    # captions translated to English, the spoken ones among them; those are "en-orig"
    def track(url, **more):
        return {"ext": "vtt", "url": url, "name": "English", **more}

    info = {
        "subtitles": {"en-nP7-2PuUl7o": [track("own", name="English - en")]},
        "automatic_captions": {
            "en": [track("playlist", name=None, protocol="m3u8_native"), track("arabic"), track("asr")],
            "en-orig": [track("asr", name="English (Original)")],
        },
    }
    caps = S.captions(info)
    assert [(c["name"], c["url"], c.get("spoken")) for c in caps] == [
        ("English - en", "own", "asr"),
        ("English (auto-generated)", "asr", None),
    ]
    del info["automatic_captions"]["en-orig"], info["subtitles"]["en-nP7-2PuUl7o"]
    info["automatic_captions"]["en"] = [
        track("https://m/hls_timedtext_playlist", protocol="m3u8_native"),
        track("https://y/timedtext?lang=en"),
    ]
    assert [c["url"] for c in S.captions(info)] == ["https://y/timedtext?lang=en"] == [S.translate_base(info)]


# ------------------------------------------------------------------ the app's back end
@pytest.fixture(scope="module")
def backend_class():
    return runpy.run_path(str(ROOT / "bin/couchbox-yt"))["Backend"]


class Web:
    """YouTube's caption server: {url: text, or a status}; counts what's asked."""

    def __init__(self, **tracks):
        self.tracks, self.asked = {f"https://c/{k}": v for k, v in tracks.items()}, []

    def get(self, url, timeout=0):
        self.asked.append(url)
        got = self.tracks[url]
        return types.SimpleNamespace(status_code=got if isinstance(got, int) else 200, text="" if isinstance(got, int) else got)


@pytest.fixture
def app(backend_class, monkeypatch, tmp_path):
    import threading

    def make(web):
        monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))
        me = types.SimpleNamespace(demo=False, yt=types.SimpleNamespace(s=web), vtts={}, vtt_lock=threading.Lock(), sent=[])
        me.captionSource = types.SimpleNamespace(emit=lambda *a: me.sent.append(a))
        for name in ("vtt", "captions_late", "captions"):
            setattr(me, name, types.MethodType(getattr(backend_class, name), me))
        return me

    return make


def test_the_app_compares_the_two_and_fetches_each_once(app, capsys):
    web = Web(own=own(WORDS, late=6), asr=SPOKEN)
    me = app(web)
    assert me.captions_late("abc", "https://c/own", "https://c/asr") == {"late": True}
    assert "yt abc: captions: the channel's run" in capsys.readouterr().out
    got = me.captions("https://c/asr", "scope")
    assert Path(got["path"]).read_text() == S.rolling_vtt(SPOKEN)
    assert me.sent == [("scope", "https://c/asr", SPOKEN)]  # as YouTube has it: Find a moment reads that
    assert sorted(web.asked) == ["https://c/asr", "https://c/own"]
    me.captions("https://c/asr", "scope")
    assert len(web.asked) == 2
    assert app(Web(own=own(WORDS), asr=SPOKEN)).captions_late("abc", "https://c/own", "https://c/asr") == {"late": False}


@pytest.mark.parametrize("missing", [{"own": 429, "asr": SPOKEN}, {"own": own(WORDS, late=6), "asr": 429}])
def test_one_that_doesnt_come_leaves_it_open(app, missing):
    web = Web(**missing)
    assert app(web).captions_late("abc", "https://c/own", "https://c/asr") == {"late": False, "unsure": True}
    assert len(web.asked) == 2  # one try each: the captions wait for the answer


def test_the_last_two_tracks_are_kept(app):
    me = app(Web(a=SPOKEN, b=SPOKEN, c=SPOKEN))
    for name in "abc":
        assert me.vtt(f"https://c/{name}") == (SPOKEN, "")
    assert list(me.vtts) == ["https://c/b", "https://c/c"]


# ------------------------------------------------------------------ the voice assistant
def voice(monkeypatch, tracks, **texts):
    asked = []

    def get(url, headers=None, timeout=20):
        asked.append(url)
        if isinstance(texts[url], Exception):
            raise texts[url]
        return types.SimpleNamespace(text=texts[url])

    watching._cache.clear()
    monkeypatch.setattr(watching, "http_get", get)
    p = watching.YouTubePlaying("abc", "Snowman", 20, 60, False, native=True)
    monkeypatch.setattr(p, "info", lambda: {"captions": tracks, "chapters": []})
    return p, asked


TRACKS = [
    {"url": "own", "lang": "en", "auto": False, "spoken": "asr"},
    {"url": "own2", "lang": "en", "auto": False, "spoken": "asr"},
    {"url": "asr", "lang": "en", "auto": True},
]


def test_voice_reads_the_generated_ones_when_its_own_run_late(monkeypatch):
    p, asked = voice(monkeypatch, TRACKS, own=own(WORDS, late=6), asr=SPOKEN)
    first = p.cues()
    assert first[0][0] == 0.0 and first[0][2] == "red snow"
    assert p.cues() is first and asked == ["own", "asr"]  # each fetched once, for the comparison and the reading


def test_voice_keeps_its_own_when_they_are_in_time(monkeypatch):
    p, asked = voice(monkeypatch, TRACKS, own=own(WORDS), asr=SPOKEN)
    assert p.cues()[0][2] == "RED SNOW RED ICE."
    p, asked = voice(monkeypatch, [{"url": "own", "lang": "en", "auto": False}], own=own(WORDS, late=6))
    assert p.cues()[0][2] == "RED SNOW RED ICE." and asked == ["own"]  # nothing to compare them with


def test_voice_asks_again_when_the_comparison_didnt_come(monkeypatch):
    texts = {"own": own(WORDS, late=6), "asr": TimeoutError()}
    p, asked = voice(monkeypatch, TRACKS, **texts)
    assert p.cues()[0][2] == "RED SNOW RED ICE."  # its own, rather than none
    p, asked = voice(monkeypatch, TRACKS, own=own(WORDS, late=6), asr=SPOKEN)
    watching._cache.clear()
    monkeypatch.setattr(
        watching,
        "http_get",
        lambda url, **k: (_ for _ in ()).throw(TimeoutError()) if url == "asr" else types.SimpleNamespace(text=texts[url]),
    )
    p.cues()
    monkeypatch.setattr(watching, "http_get", lambda url, **k: types.SimpleNamespace(text=SPOKEN if url == "asr" else texts[url]))
    assert p.cues()[0][2] == "red snow"  # not kept for the session


# ------------------------------------------------------------------ the player
SCENE = """
import QtQuick
import QtQuick.Controls.Basic
import CouchPlayer
import "youtube" as Yt
Window {
    id: win
    width: 1920; height: 1080; visible: true
    MpvVideo { id: vid; objectName: "media"; subtitles: []; property real side: 0 }
    StackView { id: stack; anchors.fill: parent; pushEnter: null; pushExit: null; popEnter: null; popExit: null }
    Component { id: playerC; Yt.PlayerPage { videoId: "one" } }
    Component { id: otherC; Item {} }
    function begin(always) {
        Yt.Y.video = vid; Yt.Y.settings = {captions_always: always}; Yt.Y.shot = true;
        stack.push(playerC, {}, StackView.Immediate);
        stack.currentItem.forceActiveFocus();
    }
    function away() { Yt.Y.playbackOwner.suspendPlayback(); stack.push(otherC, {}, StackView.Immediate); }  // (a Short, Search)
    function back() { stack.pop(StackView.Immediate); }
}
"""


class Backend(QObject):
    """The app's back end: the check's answer waits in `held` until the test gives it."""

    demo = True
    reply = Signal(int, str)
    captionSource = Signal(str, str, str)

    def __init__(self):
        super().__init__()
        self.held, self.calls = [], []

    @Slot(result=QObject)
    def momentDictation(self):
        return None

    @Slot(result=QObject)
    def newMomentLookup(self):
        return None

    def answer(self, late):
        self.reply.emit(self.held.pop(0), json.dumps(late))

    @Slot(int, str, str)
    def call(self, rid, op, args):
        self.calls.append((op, json.loads(args or "{}")))
        if op == "captionsLate":
            self.held.append(rid)
            return
        out = {}
        if op == "stream":
            out = {
                "url": "demo://stream",
                "duration": 3600,
                "captions": [
                    {"name": "English - CC1", "lang": "en", "url": "demo://captions/own", "auto": False, "spoken": "demo://captions/asr"},
                    {"name": "German", "lang": "de", "url": "demo://captions/de", "auto": False},
                    {"name": "English (auto-generated)", "lang": "en", "url": "demo://captions/asr", "auto": True},
                ],
            }
        elif op == "captions":
            out = {"path": json.loads(args)["url"]}
        QTimer.singleShot(0, lambda: self.reply.emit(rid, json.dumps(out)))


@pytest.fixture
def player(monkeypatch, box):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QGuiApplication.instance() or QGuiApplication([])
    backend = Backend()
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(UI))
    engine.addImportPath(str(UI / "stubs"))
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("hasVideo", False)
    engine.loadData(SCENE.encode(), QUrl.fromLocalFile(str(UI / "scene.qml")))
    win = engine.rootObjects()[0]

    def wait(check):
        end = time.monotonic() + 4
        while not check() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.002)
        assert check(), backend.calls

    def begin(always=True):
        win.begin(always)
        page = win.findChild(QObject, "player")
        wait(lambda: page.property("duration"))
        return page

    yield begin, backend, wait, win
    win.close()


def shown(page):
    return page.property("captionsOn")


def labels(page):
    return {o["label"]: o.get("sub") for o in page.optionsFor("captions").toVariant()}


def test_late_captions_give_way_to_the_generated_ones(player):
    begin, backend, wait, _ = player
    page = begin()
    wait(lambda: backend.held)
    assert shown(page) == "" and page.property("captionsChoosing")  # neither shows until it's known
    backend.answer({"late": True})
    wait(lambda: shown(page) == "English (auto-generated)")
    assert labels(page)["English - CC1"] == "From the channel, late on this video"
    assert labels(page)["German"] == "From the channel"
    assert labels(page)["English (auto-generated)"] == "Generated by YouTube"
    assert page.property("momentTrack").toVariant()["url"] == "demo://captions/asr"
    page.toggleCaptions()
    assert shown(page) == "" and page.property("momentTrack").toVariant()["url"] == "demo://captions/asr"  # off: Find a moment too
    page.toggleCaptions()
    assert shown(page) == "English (auto-generated)"  # known by now: at once
    assert [op for op, _ in backend.calls].count("captionsLate") == 1


def test_captions_in_time_stay(player):
    begin, backend, wait, _ = player
    page = begin()
    wait(lambda: backend.held)
    backend.answer({"late": False})
    wait(lambda: shown(page) == "English - CC1")
    assert labels(page)["English - CC1"] == "From the channel"


def test_what_the_viewer_does_during_the_check_stands(player):
    begin, backend, wait, _ = player
    page = begin()
    wait(lambda: backend.held)
    page.toggleCaptions()  # CC, lit while it's worked out: off
    backend.answer({"late": True})
    QGuiApplication.processEvents()
    assert shown(page) == "" and page.property("captionsOffHere")


def test_late_ones_picked_in_the_menu_are_shown(player):
    begin, backend, wait, _ = player
    page = begin()
    wait(lambda: backend.held)
    options = page.optionsFor("captions").toVariant()
    page.setProperty("panel", "captions")
    page.panelPick(next(i for i, o in enumerate(options) if o["label"] == "English - CC1"))
    assert shown(page) == "English - CC1"
    backend.answer({"late": True})
    QGuiApplication.processEvents()
    assert shown(page) == "English - CC1"


def test_another_page_during_the_check_doesnt_lose_them(player):
    begin, backend, wait, win = player
    page = begin()
    wait(lambda: backend.held)
    assert page.property("captionsLit") and page.optionsFor("settings").toVariant()[2]["sub"] == "On"
    assert not any(o.get("checked") for o in page.optionsFor("captions").toVariant())  # not "Off", nor one of them yet
    win.away()
    backend.answer({"late": True})  # nobody's asking now
    QGuiApplication.processEvents()
    win.back()
    wait(lambda: backend.held)
    backend.answer({"late": True})
    wait(lambda: shown(page) == "English (auto-generated)")
    win.away()
    win.back()
    wait(lambda: page.property("ownsPlayback"))
    assert shown(page) == "English (auto-generated)" and not backend.held  # known by now
    fetched = [args["url"] for op, args in backend.calls if op == "captions"]
    assert fetched and set(fetched) == {"demo://captions/asr"}


def test_the_next_video_is_checked_afresh(player):
    begin, backend, wait, _ = player
    page = begin()
    wait(lambda: backend.held)
    backend.answer({"late": True})
    wait(lambda: shown(page))
    page.start("two", 0)
    assert not page.property("ownLate") and not page.property("captionsChoosing")
    wait(lambda: backend.held)
    page.start("three", 0)  # its answer comes after the next one began
    backend.answer({"late": True})
    QGuiApplication.processEvents()
    assert not page.property("ownLate") and shown(page) == ""
    wait(lambda: backend.held)
    backend.answer({"late": False})
    wait(lambda: shown(page) == "English - CC1")


def test_without_an_answer_its_own_show_and_the_next_press_asks_again(player):
    begin, backend, wait, _ = player
    page = begin()
    wait(lambda: backend.held)
    backend.answer({"late": False, "unsure": True})
    wait(lambda: shown(page) == "English - CC1")
    page.toggleCaptions()
    page.toggleCaptions()
    wait(lambda: backend.held)
    backend.answer({"late": True})
    wait(lambda: shown(page) == "English (auto-generated)")


def test_find_a_moment_is_checked_with_captions_off(player):
    begin, backend, wait, _ = player
    page = begin(always=False)
    wait(lambda: page.property("momentEligible"))
    assert not backend.held and shown(page) == ""
    page.openPanel("description")
    page.findChild(QObject, "description").findMoment.emit()
    assert page.property("panel") == "description" and len(backend.held) == 1
    backend.answer({"late": True})
    wait(lambda: page.property("panel") == "moments")
    assert page.property("momentTrack").toVariant()["url"] == "demo://captions/asr"
