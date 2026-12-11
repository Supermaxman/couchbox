"""A focused YouTube video card fills in missing stats once, including on saved Home cards."""

import json
import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtQuick")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QByteArray, QEventLoop, QObject, QTimer, QUrl, Signal, Slot  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402
from PySide6.QtQuick import QQuickItem  # noqa: E402

UI = Path(__file__).resolve().parents[2] / "ui"


class WatchPage(QObject):
    reply = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.requests = []

    @Slot(int, str, str)
    def call(self, request, op, args):
        self.requests.append((request, op, json.loads(args)))


def visible_lines(item):
    lines = []
    if item.isVisible() and item.property("text"):
        lines.append(item.property("text"))
    for child in item.childItems():
        lines.extend(visible_lines(child))
    return lines


@pytest.mark.parametrize(
    ("supplied", "initial", "after_reply"),
    [
        (["NASA 1.3M 7d ago"], ["NASA", "1.3M views • 7d ago"], None),
        (["NASA", "1.3M views • 7d ago"], ["NASA", "1.3M views • 7d ago"], None),
        (["NASA"], ["NASA"], ["NASA", "1.3M views • 7d ago"]),
        (["NASA 1.2M views"], ["NASA", "1.2M views"], ["NASA", "1.2M views • 7d ago"]),
        (["NASA 1.3M"], ["NASA 1.3M"], ["NASA", "1.3M views • 7d ago"]),
        (["Studio 54 • 8d ago"], ["Studio 54", "8d ago"], ["Studio 54", "1.3M views • 8d ago"]),
        (["NASA", "7d ago"], ["NASA", "7d ago"], ["NASA", "1.3M views • 7d ago"]),
        (["1.3M views • 7d ago"], ["1.3M views • 7d ago"], None),
    ],
)
def test_card_before_and_after_focus(supplied, initial, after_reply):
    app = QGuiApplication.instance() or QGuiApplication([])
    engine = QQmlApplicationEngine()
    backend = WatchPage()
    engine.rootContext().setContextProperty("backend", backend)
    scene = b"""import QtQuick
import "youtube"
Window { width: 700; height: 600; visible: true
    VideoCard { objectName: "videoCard"; w: 600 }
}"""
    engine.loadData(QByteArray(scene), QUrl.fromLocalFile(str(UI / "card-test.qml")))
    window = engine.rootObjects()[0]
    card = window.findChild(QQuickItem, "videoCard")
    card.setProperty("item", {"id": "example", "type": "video", "lines": supplied})
    app.processEvents()
    assert visible_lines(card) == initial
    height = card.height()
    card.setProperty("on", True)
    focus_wait = QEventLoop()
    QTimer.singleShot(820, focus_wait.quit)  # let the real 700 ms focus timer fire
    focus_wait.exec()
    if after_reply is None:
        assert not backend.requests
        assert visible_lines(card) == initial
    else:
        [(request, op, args)] = backend.requests
        assert (op, args) == ("cardStats", {"id": "example"})
        backend.reply.emit(request, json.dumps({"id": "example", "channel": "NASA", "views": "1.3M views", "date": "7d ago"}))
        app.processEvents()
        assert visible_lines(card) == after_reply
    assert card.height() == height
    window.close()
