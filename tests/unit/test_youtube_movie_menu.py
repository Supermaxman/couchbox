"""Drive the real trailer menu and its native bridge, with only Seerr and the OS launch replaced."""

import os
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtQuick")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QObject, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QGuiApplication, QKeyEvent  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

from couchbox import ontv, settings  # noqa: E402
from couchbox.services import ytmovie  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SCENE = b"""
import QtQuick
import "youtube"
Window {
    width: 1920; height: 1080; visible: true
    property string notice: ""
    property bool backOnCard: card.activeFocus
    function showTrailer() {
        menu.open({type: "video", title: "Arrival | Official Trailer", id: "ExampleTrl2"}, card);
    }
    function switchViewer() { Y.profile = {id: "next:"}; }
    function restrict() { Y.settings = {restricted: true}; }
    Component.onCompleted: Y.settings = {restricted: false}
    FocusScope { id: card; anchors.fill: parent; focus: true }
    CardMenu { id: menu; anchors.fill: parent }
    Connections { target: Y; function onToast(message) { notice = message; } }
}
"""


@pytest.fixture
def scene(box, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("QML_DISK_CACHE_PATH", str(tmp_path / "qml"))
    app = QGuiApplication.instance() or QGuiApplication([])
    cls = runpy.run_path(str(ROOT / "bin/couchbox-yt"))["Backend"]
    backend = cls.__new__(cls)
    QObject.__init__(backend)
    backend.demo = False
    backend.yt = SimpleNamespace(restricted=False, profile={})
    backend.settings = SimpleNamespace(get=lambda: {"restricted": backend.yt.restricted})
    settings.update({"media.seerr.url": "https://catalog.example"})
    jobs, launches, reads = [], [], []
    backend.pool = SimpleNamespace(submit=jobs.append)
    backend.trailer_lookup = None
    monkeypatch.setattr(ontv, "open_target", launches.append)

    def proxy(prefix, timeout):
        def get(path):
            reads.append(path)
            if path.startswith("/search?"):
                return {"totalPages": 1, "results": [{"mediaType": "movie", "id": 329865}]}
            return {
                "id": 329865,
                "title": "Arrival",
                "releaseDate": "2016-11-10",
                "relatedVideos": [{"site": "YouTube", "type": "Teaser", "key": "ExampleTrl2"}],
            }

        return get

    monkeypatch.setattr(ytmovie.movies, "proxy_get", proxy)
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(ROOT / "ui"))
    engine.rootContext().setContextProperty("backend", backend)
    engine.loadData(SCENE, QUrl.fromLocalFile(str(ROOT / "ui/trailer-test.qml")))
    win = engine.rootObjects()[0]
    app.processEvents()
    menu = win.findChild(QObject, "cardmenu")

    def press(key):
        for kind in (QEvent.KeyPress, QEvent.KeyRelease):
            app.sendEvent(win, QKeyEvent(kind, key, Qt.NoModifier))
        app.processEvents()

    def select():
        win.showTrailer()
        keys = [row["key"] for row in menu.property("options").toVariant()]
        for _ in range(keys.index("trailerMovie")):
            press(Qt.Key_Down)

    yield SimpleNamespace(win=win, menu=menu, backend=backend, select=select, press=press, jobs=jobs, launches=launches, reads=reads)
    win.close()


@pytest.mark.parametrize("signed_in", [False, True])
def test_explicit_lookup_then_separate_open(scene, signed_in):
    s = scene
    if signed_in:
        s.backend.yt.profile = {"id": "viewer:"}
        s.win.switchViewer()
    s.select()
    assert not s.jobs and not s.reads
    s.press(Qt.Key_Return)
    s.press(Qt.Key_Return)
    assert len(s.jobs) == 1
    selected = s.menu.property("index")
    assert s.menu.property("options").toVariant()[selected]["busy"]
    s.jobs.pop()()
    assert s.menu.property("movieLabel") == "Arrival (2016)"
    assert not s.menu.property("options").toVariant()[selected]["busy"]
    assert s.reads == ["/search?query=Arrival&page=1", "/movie/329865"]
    assert not s.launches
    s.press(Qt.Key_Return)
    s.jobs.pop()()
    assert s.launches == ["movies:movie:329865"]
    assert s.win.property("backOnCard")
    # The request is invalid now. Its label stays visible until the outgoing sheet finishes fading.
    assert s.backend.trailer_lookup is None
    assert s.menu.property("movieStage") == "opening" and s.menu.property("movieLabel") == "Arrival (2016)"
    s.win.showTrailer()
    assert not s.menu.property("movieStage") and not s.menu.property("movieLabel")


@pytest.mark.parametrize("leave", ["back", "reopen", "profile", "restricted"])
def test_leaving_a_lookup_discards_queued_work(scene, leave):
    s = scene
    s.select()
    s.press(Qt.Key_Return)
    serial = s.menu.property("movieSerial")
    if leave == "profile":
        s.win.switchViewer()
    elif leave == "restricted":
        s.win.restrict()
    elif leave == "reopen":
        s.win.showTrailer()
    else:
        s.press(Qt.Key_Escape)
    s.jobs.pop()()
    # A completed worker can already have a Qt signal queued when this menu leaves.
    s.backend.trailerResult.emit(serial, {"title": "Arrival", "year": "2016"})
    assert not s.launches and not s.reads and not s.win.property("notice") and not s.menu.property("movieLabel")


def test_confirmation_rechecks_the_movie_catalog(scene):
    s = scene
    s.select()
    s.press(Qt.Key_Return)
    s.jobs.pop()()
    assert s.menu.property("movieStage") == "found"
    settings.update({"apps.disabled": ["seerr"]})
    s.press(Qt.Key_Return)
    s.jobs.pop()()
    assert not s.launches and s.win.property("backOnCard")


def test_unmatched_cut_restores_the_original_card(scene, monkeypatch):
    monkeypatch.setattr(ytmovie.movies, "proxy_get", lambda *args, **kwargs: lambda path: {"totalPages": 0, "results": []})
    scene.select()
    scene.press(Qt.Key_Return)
    scene.jobs.pop()()
    assert scene.win.property("backOnCard") and scene.win.property("notice") == ytmovie.UNVERIFIED
    assert not scene.launches
    assert scene.backend.trailer_lookup is None and scene.menu.property("movieStage") == "checking"


def test_disabled_restricted_and_missing_service(scene):
    s = scene
    for disabled in (["movies"], ["seerr"]):
        settings.update({"apps.disabled": disabled})
        s.win.showTrailer()
        assert not s.menu.property("movieOffered")
    settings.update({"apps.disabled": [], "media.seerr.url": ""})
    s.win.showTrailer()
    assert not s.menu.property("movieOffered")
    settings.update({"media.seerr.url": "https://catalog.example"})
    s.backend.yt.restricted = True
    s.win.showTrailer()
    assert not s.menu.property("movieOffered") and not s.reads


def test_service_failure_restores_focus_and_suppresses_private_errors(scene, monkeypatch):
    def refused(*args, **kwargs):
        raise RuntimeError("private fixture detail")

    monkeypatch.setattr(ytmovie.movies, "proxy_get", refused)
    scene.select()
    scene.press(Qt.Key_Return)
    scene.jobs.pop()()
    assert scene.win.property("backOnCard") and scene.win.property("notice") == ytmovie.UNAVAILABLE
    assert not scene.launches
