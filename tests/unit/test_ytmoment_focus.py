"""Exercise Description and its moment panel using remote keys, including late model replies."""

import json
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtNetwork import QLocalServer
from PySide6.QtQml import QQmlApplicationEngine

from couchbox import paths, settings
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
    settings.update({"voice.llm.url": "http://localhost/v1", "voice.llm.model": "demo"})
    app = QGuiApplication.instance() or QGuiApplication([])
    backend = Backend()
    daemon = QLocalServer()
    assert daemon.listen(str(paths.socket_path()))
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(UI))
    engine.addImportPath(str(UI / "stubs"))
    engine.rootContext().setContextProperty("backend", backend)
    engine.rootContext().setContextProperty("hasVideo", False)
    engine.loadData(SCENE.encode(), QUrl.fromLocalFile(str(UI / "scene.qml")))
    win = engine.rootObjects()[0]
    player = win.findChild(QObject, "player")
    video = win.findChild(QObject, "media")
    panel = win.findChild(QObject, "moments")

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
