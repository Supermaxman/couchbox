"""Exercise Description and its moment panel using remote keys, including late model replies."""

import fcntl
import json
import socket
import stat
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QImage, QKeyEvent, QWindow
from PySide6.QtNetwork import QLocalServer
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow

from couchbox import appctl, paths, settings
from couchbox.ytmomentdictation import FindDictation
from couchbox.ytmomentpanel import MomentLookup

UI = Path(__file__).resolve().parents[2] / "ui"
SCENE = """
import QtQuick
import CouchPlayer
import "youtube" as Yt
Window {
    id: win
    width: 1920; height: 1080; visible: true
    property int jumps: 0
    function profileChange() { Yt.Y.profile = {id: "other", account: "another"}; }
    MpvVideo {
        id: vid; objectName: "media"
        function seekToCue(p) { if (!seekable) return false; win.jumps++; seekTo(p); return true; }
        property real side: 0
    }
    Loader { id: page; anchors.fill: parent; active: false; focus: true; sourceComponent: Yt.PlayerPage { videoId: "one" } }
    Component.onCompleted: {
        Yt.Y.video = vid; Yt.Y.settings = {captions_always: false}; Yt.Y.shot = true;
        page.active = true; page.forceActiveFocus();
    }
}
"""


class Backend(QObject):
    demo = True
    reply = Signal(int, str)
    captionSource = Signal(str, str, str)

    def __init__(self, marker):
        super().__init__()
        self.find_dictation = FindDictation(self, marker)

    @Slot(result=QObject)
    def momentDictation(self):
        return self.find_dictation

    @Slot(result=QObject)
    def newMomentLookup(self):
        return MomentLookup(self)

    @Slot(int, str, str)
    def call(self, rid, op, args):
        response = {}
        if op == "stream":
            response = {
                "url": "demo://stream",
                "duration": 3600,
                "captions": [
                    {"name": "English", "lang": "en", "url": "demo://captions/en"},
                    {"name": "French", "lang": "fr", "url": "demo://captions/fr"},
                ],
            }
        QTimer.singleShot(0, lambda: self.reply.emit(rid, json.dumps(response)))


@pytest.fixture
def scene(monkeypatch, box):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QML_XHR_ALLOW_FILE_READ", "1")  # As in the real YouTube launcher.
    settings.update({"voice.llm.url": "http://localhost/v1", "voice.llm.model": "demo"})
    app = QGuiApplication.instance() or QGuiApplication([])
    backend = Backend(box / "run/yt-find-editor")
    daemon = QLocalServer()
    assert daemon.listen(str(paths.socket_path()))
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(UI))
    engine.addImportPath(str(UI / "stubs"))
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("hasVideo", False)
    engine.loadData(SCENE.encode(), QUrl.fromLocalFile(str(UI / "scene.qml")))
    win = engine.rootObjects()[0]
    assert isinstance(win, QQuickWindow)
    player = win.findChild(QObject, "player")
    video = win.findChild(QObject, "media")
    panel = win.findChild(QObject, "moments")
    phone_dir = box / "run/phone"
    phone_dir.mkdir(parents=True)
    (phone_dir / "phone.url").write_text("https://phone.example.invalid/")
    image = QImage(32, 32, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    assert image.save(str(phone_dir / "phone.png"))
    win.findChild(QObject, "momentEditor").setProperty("phoneDir", str(phone_dir))

    def wait(check):
        end = time.monotonic() + 3
        while not check() and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.002)
        assert check(), (player.focusDetail().toVariant(), win.activeFocusItem().objectName())

    def press(key, char="", repeat=False):
        for event in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            app.sendEvent(win, QKeyEvent(event, key, Qt.KeyboardModifier.NoModifier, char, repeat))
        app.processEvents()

    wait(lambda: player.property("momentEligible"))
    video.setPaused(True)
    video.seekTo(2.0)
    win.requestActivate()
    player.forceActiveFocus()
    app.processEvents()
    for key in (Qt.Key_Left, Qt.Key_Left, Qt.Key_Left, Qt.Key_Return, Qt.Key_Down, Qt.Key_Return):
        press(key)
    wait(lambda: panel.property("ready"))
    press(Qt.Key_Return)
    for ch in "good":
        press(getattr(Qt, "Key_" + ch.upper()), ch)
    press(Qt.Key_Enter)
    assert panel.property("zone") == 1
    wait(lambda: not panel.property("running"))
    yield win, player, video, panel, daemon, press, wait
    win.close()
    backend.find_dictation.close()
    daemon.close()


@pytest.mark.parametrize("context", ["back", "track", "video", "profile"])
def test_late_answer_cannot_appear_or_seek_in_another_context(scene, context):
    win, player, video, panel, daemon, press, wait = scene
    press(Qt.Key_Right)
    press(Qt.Key_Return)
    wait(daemon.hasPendingConnections)
    peer = daemon.nextPendingConnection()
    wait(peer.canReadLine)
    assert json.loads(bytes(peer.readLine()))["method"] == "assistant.findMoment"
    assert player.property("panel") == "moments" and panel.property("running")
    if context == "back":
        press(Qt.Key_Escape)
    elif context == "track":
        player.setProperty("captionsOn", "French")
    elif context == "video":
        player.start("two", 0)
    else:
        win.profileChange()
    wait(lambda: not panel.property("open"))
    if context == "back":
        assert player.property("panel") == "description" and win.findChild(QObject, "description").property("index") == 5
        press(Qt.Key_Return)  # reopen before the previous server answers
        wait(lambda: panel.property("ready"))
    peer.write(b'{"jsonrpc":"2.0","id":1,"result":{"id":"C2"}}\n')
    peer.flush()
    wait(lambda: peer.state() == peer.LocalSocketState.UnconnectedState)
    assert panel.property("rows").toVariant() == []
    if context != "video":
        assert video.property("position") == 2 and video.property("paused")
    assert win.property("jumps") == 0


def test_review_and_held_ok_dispatch_one_seek_only(scene):
    win, player, video, panel, _, press, _wait = scene
    press(Qt.Key_Down)
    assert panel.property("zone") == 3 and video.property("position") == 2
    assert panel.property("rows") == [{"time": "0:05.210", "quote": "mmm that's good"}]
    press(Qt.Key_Return, repeat=True)
    assert win.property("jumps") == 0
    press(Qt.Key_Return)
    assert player.property("panel") == "" and video.property("position") == 5.21
    press(Qt.Key_Return, repeat=True)
    assert player.property("panel") == ""
    assert video.property("paused") and win.property("jumps") == 1


def test_find_editor_opens_phone_typing_and_waits_for_remote_confirmation(scene):
    win, player, video, panel, _, press, wait = scene
    editor = win.findChild(QObject, "momentEditor")

    press(Qt.Key_Escape)
    press(Qt.Key_Return)
    wait(lambda: panel.property("ready"))
    press(Qt.Key_Return)
    wait(lambda: editor.property("phoneUrl") == "https://phone.example.invalid/")
    assert editor.property("activeFocus")
    assert any(item.property("visible") and item.property("text") == "Or type on your phone" for item in editor.findChildren(QObject))
    for ch in "good":
        press(getattr(Qt, "Key_" + ch.upper()), ch)
    press(Qt.Key_Enter)  # Enter sent by the paired phone.
    wait(lambda: not panel.property("running"))
    assert not editor.property("visible") and panel.property("query") == "good"
    assert panel.property("rows") == [{"time": "0:05.210", "quote": "mmm that's good"}]
    assert video.property("position") == 2 and win.property("jumps") == 0
    press(Qt.Key_Escape)
    assert player.property("panel") == "description"


@pytest.fixture
def find_socket(scene, box, monkeypatch):
    """The real Unix request path and Qt delivery; neither socket nor marker belongs to the host."""
    win, _, _, panel, _, press, wait = scene
    marker = box / "run/yt-find-editor"
    monkeypatch.setattr(appctl, "sock_path", lambda site: marker.with_name("app-" + site + ".sock"))
    dictation = panel.property("dictation")
    queued = threading.Event()
    dictation.delivery.connect(lambda *_: queued.set(), Qt.ConnectionType.DirectConnection)
    server = appctl.Server("yt", lambda req, peer: {"accepted": dictation.submit(req, peer)}, with_peer=True)
    server.start()
    press(Qt.Key_Escape)
    press(Qt.Key_Return)
    wait(lambda: panel.property("ready"))
    assert not marker.exists()
    press(Qt.Key_Return)
    assert win.findChild(QObject, "momentEditor").property("activeFocus")
    try:
        yield marker, queued
    finally:
        server.close()


def test_dictation_submits_once_to_the_original_field_and_waits_for_ok(scene, find_socket):
    win, _, video, panel, _, press, wait = scene
    marker, _ = find_socket
    session = marker.read_text()
    assert len(session) == 32 and stat.S_IMODE(marker.stat().st_mode) == 0o600
    with marker.open("rb") as file, pytest.raises(BlockingIOError):
        fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
    request = {"op": "submitDictation", "session": session, "text": "good", "expires": time.monotonic() + 0.45}
    with ThreadPoolExecutor() as pool:
        accepted = pool.submit(appctl.call, "yt", request)
        wait(accepted.done)
        assert accepted.result() == {"accepted": True}
        assert not marker.exists()
        replay = pool.submit(appctl.call, "yt", request)
        wait(replay.done)
        assert replay.result() == {"accepted": False}
    wait(lambda: not panel.property("running"))
    assert panel.property("query") == "good" and panel.property("zone") == 1
    assert panel.property("rows") == [{"time": "0:05.210", "quote": "mmm that's good"}]
    assert win.property("jumps") == 0 and video.property("position") == 2
    press(Qt.Key_Down)
    press(Qt.Key_Return)
    assert win.property("jumps") == 1 and video.property("position") == 5.21 and video.property("paused")


@pytest.mark.parametrize("change", ["back-reopen", "track", "video", "profile", "focus", "disconnect", "expired"])
def test_late_dictation_never_reaches_another_target(scene, find_socket, change):
    win, player, video, panel, _, press, wait = scene
    marker, queued = find_socket
    session = marker.read_text()
    request = {"op": "submitDictation", "session": session, "text": "pause", "expires": time.monotonic() + 0.45}
    with socket.socket(socket.AF_UNIX) as peer:
        peer.settimeout(2)
        peer.connect(str(appctl.sock_path("yt")))
        peer.sendall(json.dumps(request).encode() + b"\n")
        assert queued.wait(0.4)  # The GUI hasn't processed the delivery yet.
        if change == "disconnect":
            peer.shutdown(socket.SHUT_RDWR)
        elif change == "expired":
            time.sleep(max(0, request["expires"] - time.monotonic()) + 0.01)
        elif change == "back-reopen":
            press(Qt.Key_Escape)
            press(Qt.Key_Return)
            wait(lambda: panel.property("ready"))
            press(Qt.Key_Return)
            assert marker.read_text() != session
        elif change == "video":
            player.start("two", 0)
        elif change == "track":
            player.setProperty("captionsOn", "French")
        elif change == "profile":
            win.profileChange()
        else:
            win.findChild(QObject, "controls").forceActiveFocus()
            assert not win.findChild(QObject, "momentEditor").property("activeFocus")
        QGuiApplication.processEvents()
        if change != "disconnect":
            assert json.loads(peer.makefile("rb").readline()) == {"accepted": False}
    assert win.property("jumps") == 0 and not panel.property("query")
    if change != "video":
        assert video.property("position") == 2 and video.property("paused")
    if change in {"video", "profile", "track", "focus"}:
        assert not marker.exists()


def test_keyboard_reports_failed_registration_and_allows_retry(scene, monkeypatch):
    win, _, _, panel, _, press, wait = scene
    press(Qt.Key_Escape)
    press(Qt.Key_Return)
    wait(lambda: panel.property("ready"))

    def unavailable(*args, **kwargs):
        raise PermissionError

    with monkeypatch.context() as change:
        change.setattr("couchbox.ytmomentdictation.tempfile.NamedTemporaryFile", unavailable)
        press(Qt.Key_Return)
    editor = win.findChild(QObject, "momentEditor")
    assert not editor.property("visible") and "Try again" in panel.property("notice")
    press(Qt.Key_Return)
    assert editor.property("activeFocus")


def test_switching_away_from_the_native_window_retires_dictation(scene, find_socket):
    win, player, _, _, _, _, wait = scene
    marker, _ = find_socket
    other = QWindow()
    try:
        other.show()
        other.requestActivate()
        wait(lambda: other.isActive() and not marker.exists())
        assert not win.findChild(QObject, "momentEditor").property("visible")
        assert player.property("panel") == "description"
    finally:
        other.close()
