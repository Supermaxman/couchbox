"""TV home screen (shell/home/): remote navigation predictability, monotonic physical scaling
across 100% (1920x1080), 150% (1280x720), and 200% (960x540), static-size dual-ring focus,
zero chevron/header/margin overlaps, WCAG contrast, and zero QML warnings."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from enum import IntEnum
from pathlib import Path

import pytest

pytest.importorskip("PySide6.QtQuick")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
os.environ["QML_XHR_ALLOW_FILE_READ"] = "1"

from PySide6.QtCore import (  # noqa: E402
    Property,
    QByteArray,
    QEnum,
    QEvent,
    QEventLoop,
    QMetaObject,
    QObject,
    QRectF,
    Qt,
    QTimer,
    QUrl,
    Signal,
    qInstallMessageHandler,
)
from PySide6.QtGui import QColor, QGuiApplication, QImage, QKeyEvent  # noqa: E402
from PySide6.QtQml import QmlAttached, QQmlApplicationEngine, qmlRegisterType  # noqa: E402
from PySide6.QtQuick import QQuickWindow  # noqa: E402

from couchbox import qtcheck  # noqa: E402

_ = QQuickWindow  # keep QQuickWindow typed in PySide6 for win.contentItem()

REPO = Path(__file__).resolve().parents[2]
SHELL_HOME = REPO / "shell/home"
TILES_DIR = REPO / "shell/theme/tiles"


class _KirigamiThemeAttached(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._inherit = True
        self._color_set = 0

    @Property(bool)
    def inherit(self):
        return self._inherit

    @inherit.setter
    def inherit(self, v):
        self._inherit = bool(v)

    @Property(int)
    def colorSet(self):
        return self._color_set

    @colorSet.setter
    def colorSet(self, v):
        self._color_set = int(v)


@QmlAttached(_KirigamiThemeAttached)
class _KirigamiTheme(QObject):
    class ColorSet(IntEnum):
        View = 0
        Window = 1
        Button = 2
        Selection = 3
        Tooltip = 4
        Complementary = 5
        Header = 6

    QEnum(ColorSet)

    @staticmethod
    def qmlAttachedProperties(*a):
        return _KirigamiThemeAttached(a[-1] if a else None)


_BACK_HANDLERS: list[_BackHandlerAttached] = []


class _BackHandlerAttached(QObject):
    enabledChanged = Signal()
    acceptedChanged = Signal()
    activated = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._enabled = False
        self._accepted = True
        _BACK_HANDLERS.append(self)
        self.destroyed.connect(lambda: _BACK_HANDLERS.remove(self) if self in _BACK_HANDLERS else None)

    @Property(bool, notify=enabledChanged)
    def enabled(self):
        return self._enabled

    @enabled.setter
    def enabled(self, v):
        v = bool(v)
        if self._enabled != v:
            self._enabled = v
            self.enabledChanged.emit()

    @Property(bool, notify=acceptedChanged)
    def accepted(self):
        return self._accepted

    @accepted.setter
    def accepted(self, v):
        v = bool(v)
        if self._accepted != v:
            self._accepted = v
            self.acceptedChanged.emit()


@QmlAttached(_BackHandlerAttached)
class _BackHandler(QObject):
    @staticmethod
    def qmlAttachedProperties(*a):
        return _BackHandlerAttached(a[-1] if a else None)


_THEME_REGISTERED = False


def _ensure_theme_registered():
    global _THEME_REGISTERED
    if not _THEME_REGISTERED:
        qmlRegisterType(_KirigamiTheme, "org.kde.kirigami", 1, 0, "Theme")
        qmlRegisterType(_BackHandler, "org.kde.bigscreen", 1, 0, "BackHandler")
        _THEME_REGISTERED = True


def _to_py(v):
    return v.toVariant() if hasattr(v, "toVariant") else v


def _walk(item, out=None):
    out = [] if out is None else out
    if item is not None:
        out.append(item)
        if hasattr(item, "childItems"):
            for c in item.childItems():
                _walk(c, out)
    return out


def _is_descendant(item, anc) -> bool:
    p = item.parentItem()
    while p is not None:
        if p == anc:
            return True
        p = p.parentItem()
    return False


def _scene_rect(item) -> QRectF:
    return item.mapRectToScene(item.boundingRect())


def _overlaps(a: QRectF, b: QRectF) -> bool:
    inter = a.intersected(b)
    return (not inter.isEmpty()) and inter.width() > 0.5 and inter.height() > 0.5


def _wait_ms(ms: int):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _rel_lum(r: float, g: float, b: float) -> float:
    def ch(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _contrast(c1: QColor, c2: QColor) -> float:
    l1 = _rel_lum(c1.redF(), c1.greenF(), c1.blueF())
    l2 = _rel_lum(c2.redF(), c2.greenF(), c2.blueF())
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


HOST_QML = """
import QtQuick
import QtQuick.Window

Window {
    id: win
    width: winWidth
    height: winHeight
    visible: true
    color: "#0b0d12"
    property var unhandledKeys: []
    property var harnessLog: []

    Item {
        anchors.fill: parent
        Keys.onPressed: (event) => { unhandledKeys.push(event.key); }
        HomeScreen {
            id: homeScreen
            objectName: "homeScreen"
            anchors.fill: parent
        }
    }
}
"""


def _stage_home(tmp: Path) -> tuple[Path, Path]:
    home_dir = tmp / "home"
    shutil.copytree(SHELL_HOME, home_dir)

    # Create lightweight dummy 16:9 PNGs so Image.status === Image.Ready without rsvg-convert
    art_dir = tmp / "art"
    art_dir.mkdir()
    tile_png = art_dir / "tile.png"
    img = QImage(320, 180, QImage.Format_ARGB32)
    img.fill(QColor("#203050"))
    img.save(str(tile_png))
    bright_png = art_dir / "bright.png"
    bimg = QImage(320, 180, QImage.Format_ARGB32)
    bimg.fill(QColor("#eef4fb"))
    bimg.save(str(bright_png))

    apps = [
        {
            "id": "moment:evening-jazz",
            "app": "moment:evening-jazz",
            "moment": "evening-jazz",
            "plays": "spotify",
            "name": "Evening Jazz",
            "title": "Late Night Trio",
            "art": f"file://{tile_png}",
            "icon": "",
            "tile": "",
            "glow": "#3a5bff",
            "badge": str(tile_png),
            "hideable": False,
        }
    ]
    for aid, name, glow, hideable in (
        ("youtube", "YouTube", "#ff1f1f", True),
        ("jellyfin", "Jellyfin", "#8a5cff", True),
        ("spotify", "Spotify", "#1fd760", True),
        ("dropout", "Dropout", "#ffe23a", True),
        ("2ndtry", "2nd Try", "#14bdb5", True),
        ("nebula", "Nebula", "#3a5bff", True),
        ("twitch", "Twitch", "#9146ff", True),
        ("movies", "Movies & TV", "#f5b301", True),
        ("weather", "Weather", "#38bdf8", True),
        ("maps", "Maps", "#10b981", True),
        ("settings", "Settings", "#7aa2ff", False),
    ):
        apps.append(
            {
                "id": f"couchbox-{aid}.desktop",
                "app": aid,
                "name": name,
                "icon": "",
                "tile": str(tile_png),
                "glow": glow,
                "hideable": hideable,
            }
        )

    c_items = [
        {
            "key": f"jellyfin:ep{i}",
            "app": "jellyfin" if i % 2 == 0 else "twitch",
            "name": "Jellyfin" if i % 2 == 0 else "Twitch",
            "title": "Severance" if i == 0 else f"Episode {i + 1}",
            "subtitle": f"S2 · E{i + 1} · Sample Chapter",
            "art": f"file://{bright_png if i == 0 else tile_png}",
            "fit": False,
            "progress": 0.0 if i == 3 else 0.55,
            "left": "" if i == 3 else "21 min left",
            "live": i == 3,
            "viewers": "9.4K" if i == 3 else "",
            "target": f"jellyfin:ep{i}",
        }
        for i in range(8)
    ]

    continue_file = tmp / "continue.json"
    continue_file.write_text(json.dumps({"items": c_items, "removed": {}}))
    home_json = tmp / "home.json"
    home_data = {
        "apps": apps,
        "weather": None,
        "clock24": False,
        "units": "imperial",
        "continueWatching": {"file": str(continue_file), "off": []},
        "away": None,
        "day": None,
        "morning": None,
    }
    home_json.write_text(json.dumps(home_data))
    (home_dir / "couchbox/home-data.js").write_text(".pragma library\nvar data = " + json.dumps(home_data) + ";\n")
    # Point HomeData to temp home.json and keep Weather offline in unit tests
    hd_path = home_dir / "couchbox/HomeData.qml"
    hd_path.write_text(hd_path.read_text().replace("/var/lib/couchbox/home/home.json", str(home_json)))
    w_path = home_dir / "couchbox/Weather.qml"
    w_path.write_text(w_path.read_text().replace("function refresh() {", "function refresh() { return;"))

    ind_dir = home_dir / "indicators"
    for fname, obj_name, icon_name, label in (
        ("Settings.qml", "settingsIndicator", "configure", "Settings"),
        ("Volume.qml", "volumeIndicator", "audio-volume-high", "Audio Settings"),
        ("Wifi.qml", "wifiIndicator", "network-wireless-connected-100", "Internet Settings"),
        ("Shutdown.qml", "shutdownIndicator", "system-shutdown", "Power"),
    ):
        (ind_dir / fname).write_text(
            f'import QtQuick\nAbstractIndicator {{\n    objectName: "{obj_name}"\n'
            f'    icon.name: "{icon_name}"\n    text: "{label}"\n'
            f'    onClicked: harnessLog.push("click:{obj_name}")\n}}\n'
        )

    stubs = tmp / "stubs"
    files = {
        "org/kde/plasma/plasmoid/qmldir": "module org.kde.plasma.plasmoid\nsingleton Plasmoid 1.0 Plasmoid.qml\n",
        "org/kde/plasma/plasmoid/Plasmoid.qml": (
            "pragma Singleton\nimport QtQuick\nQtObject {\n"
            "    property var runningApps: ({'couchbox-spotify.desktop': true})\n"
            "    property var applicationListModel: QtObject {\n"
            "        function isApplicationRunning(id) { return !!runningApps[id]; }\n"
            "        function maximizeApplication(id) {}\n"
            "        function runApplication(id) {}\n"
            "    }\n"
            "    function executeCommand(cmd) {}\n"
            "    function showAppLaunchScreen(name, icon) {}\n"
            "}\n"
        ),
        "org/kde/plasma/plasma5support/qmldir": "module org.kde.plasma.plasma5support\nDataSource 1.0 DataSource.qml\n",
        "org/kde/plasma/plasma5support/DataSource.qml": (
            "import QtQuick\nQtObject {\n    property string engine: ''\n"
            "    signal newData(string source, var data)\n"
            "    function connectSource(src) {\n"
            "        if (typeof harnessLog !== 'undefined') harnessLog.push('exec:' + src);\n"
            "        Qt.callLater(() => newData(src, {}));\n"
            "    }\n    function disconnectSource(src) {}\n}\n"
        ),
        "org/kde/plasma/clock/qmldir": "module org.kde.plasma.clock\nClock 1.0 Clock.qml\n",
        "org/kde/plasma/clock/Clock.qml": (
            "import QtQuick\nQtObject {\n    property bool trackSeconds: false\n"
            "    property date dateTime: new Date(2026, 8, 30, 22, 42, 0)\n}\n"
        ),
        "org/kde/bigscreen/qmldir": ("module org.kde.bigscreen\nsingleton NavigationSoundEffects 1.0 NavigationSoundEffects.qml\n"),
        "org/kde/bigscreen/NavigationSoundEffects.qml": (
            "pragma Singleton\nimport QtQuick\nQtObject {\n    function playMovingSound() {}\n    function playClickedSound() {}\n}\n"
        ),
        "org/kde/plasma/components/qmldir": "module org.kde.plasma.components\nToolButton 1.0 ToolButton.qml\n",
        "org/kde/plasma/components/ToolButton.qml": (
            "import QtQuick\nimport QtQuick.Templates as T\nT.ToolButton { hoverEnabled: true }\n"
        ),
        "org/kde/kirigami/qmldir": "module org.kde.kirigami\nIcon 1.0 Icon.qml\n",
        "org/kde/kirigami/Icon.qml": (
            "import QtQuick\nRectangle { property var source: ''; property bool isMask: false; property color color: 'white' }\n"
        ),
    }
    for rel, content in files.items():
        p = stubs / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    return home_dir, stubs


class _HomeHarness:
    def __init__(self, width: int = 1280, height: int = 720):
        self.app = QGuiApplication.instance() or QGuiApplication([])
        _ensure_theme_registered()
        _BACK_HANDLERS.clear()
        self.tmp = Path(tempfile.mkdtemp(prefix="couchbox-home-test-"))
        self.home_dir, self.stubs = _stage_home(self.tmp)
        self.warnings: list[str] = []
        self._old_handler = qInstallMessageHandler(self._on_msg)

        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(self.stubs))
        ctx = self.engine.rootContext()
        ctx.setContextProperty("winWidth", width)
        ctx.setContextProperty("winHeight", height)
        self.engine.loadData(QByteArray(HOST_QML.encode()), QUrl.fromLocalFile(str(self.home_dir / "Host.qml")))
        assert self.engine.rootObjects(), f"HomeScreen failed to load: {self.warnings}"
        self.win = self.engine.rootObjects()[0]

        self.header = self.home = self.weather = self.tile_menu = self.continue_row = None
        for it in _walk(self.win.contentItem()):
            cls = it.metaObject().className()
            if cls.startswith("HomeHeader"):
                self.header = it
            elif cls.startswith("Home_QMLTYPE") or cls == "Home":
                self.home = it
            elif cls.startswith("Weather"):
                self.weather = it
            elif cls.startswith("TileMenu"):
                self.tile_menu = it
            elif cls.startswith("ContinueRow"):
                self.continue_row = it

        self.row = next(
            it for it in _walk(self.home) if "QQuickListView" in it.metaObject().className() and not _is_descendant(it, self.continue_row)
        )
        self.clist = next(it for it in _walk(self.continue_row) if "QQuickListView" in it.metaObject().className())

        # Populate stress weather and let HomeData load continue.json
        self.weather.setProperty("place", {"lat": 38.83, "lon": -104.82, "name": "Colorado Springs", "units": "imperial"})
        self.weather.setProperty("now", {"temp": 102, "code": 95, "day": True, "hi": 104, "lo": 78})
        QMetaObject.invokeMethod(self.home, "becameVisible")
        _wait_ms(120)

    def _on_msg(self, mode, ctx, msg):
        if any(k in msg for k in ("Binding loop", "Error", "TypeError", "ReferenceError", "Warning")):
            self.warnings.append(msg)

    def tap(self, key):
        QGuiApplication.sendEvent(self.win, QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier))
        self.app.processEvents()
        QGuiApplication.sendEvent(self.win, QKeyEvent(QEvent.KeyRelease, key, Qt.NoModifier))
        self.app.processEvents()

    def trigger_back_handler(self) -> bool:
        """Simulate Plasma Bigscreen's window-level BackHandler firing the topmost enabled handler."""
        self.app.processEvents()
        for h in reversed(list(_BACK_HANDLERS)):
            if h.enabled:
                h.activated.emit()
                self.app.processEvents()
                return True
        return False

    def find(self, name: str):
        return next((it for it in _walk(self.win.contentItem()) if it.objectName() == name), None)

    def close(self):
        self.win.close()
        self.engine.deleteLater()
        self.app.processEvents()
        qInstallMessageHandler(self._old_handler)
        shutil.rmtree(self.tmp, ignore_errors=True)


def test_header_navigation_ok_keys_back_and_focus_memory():
    h = _HomeHarness(1280, 720)
    try:
        # Initial focus lands on first app (after Moment at index 0)
        assert h.row.property("activeFocus")
        assert int(h.row.property("currentIndex")) == 1

        # Up enters HomeHeader FocusScope on settingsIndicator
        h.tap(Qt.Key_Up)
        assert h.header.property("activeFocus")
        assert h.win.activeFocusItem().objectName() == "settingsIndicator"

        # Traverse across all 4 indicators and back to Wi-Fi
        for want in ("volumeIndicator", "wifiIndicator", "shutdownIndicator"):
            h.tap(Qt.Key_Right)
            assert h.win.activeFocusItem().objectName() == want
        h.tap(Qt.Key_Left)
        assert h.win.activeFocusItem().objectName() == "wifiIndicator"

        # Key_Select, Key_Return, and Key_Enter each trigger clicked() exactly once
        h.win.setProperty("harnessLog", [])
        h.tap(Qt.Key_Select)
        assert len(_to_py(h.win.property("harnessLog"))) == 1
        h.tap(Qt.Key_Return)
        assert len(_to_py(h.win.property("harnessLog"))) == 2
        h.tap(Qt.Key_Enter)
        assert len(_to_py(h.win.property("harnessLog"))) == 3

        # Back returns cleanly to app row without leaking unhandled keys
        h.win.setProperty("unhandledKeys", [])
        h.tap(Qt.Key_Back)
        assert h.row.property("activeFocus")
        assert _to_py(h.win.property("unhandledKeys")) == []

        # Re-entering header remembers wifiIndicator; Escape also returns cleanly
        h.tap(Qt.Key_Up)
        assert h.win.activeFocusItem().objectName() == "wifiIndicator"
        h.win.setProperty("unhandledKeys", [])
        h.tap(Qt.Key_Escape)
        assert h.row.property("activeFocus")
        assert _to_py(h.win.property("unhandledKeys")) == []

        # Down from header preserves non-first app index
        h.row.setProperty("currentIndex", 4)
        h.app.processEvents()
        h.tap(Qt.Key_Up)
        h.tap(Qt.Key_Down)
        assert h.row.property("activeFocus")
        assert int(h.row.property("currentIndex")) == 4
        assert h.warnings == []
    finally:
        h.close()


def test_tile_move_mode_locks_up_down_and_blocks_non_hideable():
    h = _HomeHarness(1280, 720)
    try:
        # Hold Key_Select (>550ms) on Spotify (index 3) opens TileMenu unarmed
        h.row.setProperty("currentIndex", 3)
        h.app.processEvents()
        QGuiApplication.sendEvent(h.win, QKeyEvent(QEvent.KeyPress, Qt.Key_Select, Qt.NoModifier))
        _wait_ms(620)
        assert h.tile_menu.property("visible")
        assert not h.tile_menu.property("armed")
        QGuiApplication.sendEvent(h.win, QKeyEvent(QEvent.KeyRelease, Qt.Key_Select, Qt.NoModifier))
        h.app.processEvents()
        assert h.tile_menu.property("visible") and h.tile_menu.property("armed")

        # Choose Move, carry right, verify Up and Down stay locked in Move mode
        h.tap(Qt.Key_Select)
        assert h.home.property("moving")
        cur_badge = next(c for c in h.row.property("currentItem").childItems() if c.objectName() == "moveBadge")
        assert cur_badge.isVisible()
        h.tap(Qt.Key_Right)
        assert int(h.row.property("currentIndex")) == 4

        h.tap(Qt.Key_Up)
        assert h.home.property("moving") and h.row.property("activeFocus") and not h.header.property("activeFocus")
        h.tap(Qt.Key_Down)
        assert h.home.property("moving") and h.row.property("activeFocus") and not h.clist.property("activeFocus")

        # Back cancels move and restores original position
        h.tap(Qt.Key_Back)
        assert not h.home.property("moving")
        assert int(h.row.property("currentIndex")) == 3

        # Confirmed drop invokes couchbox home move with index - lead
        h.win.setProperty("harnessLog", [])
        h.tap(Qt.Key_Menu)
        h.tap(Qt.Key_Return)  # Move
        h.tap(Qt.Key_Right)
        h.tap(Qt.Key_Select)  # Drop
        assert not h.home.property("moving")
        logs = _to_py(h.win.property("harnessLog"))
        assert any("couchbox home move spotify 3" in entry for entry in logs), logs

        # Settings (last tile, hideable: false) must NOT offer Move
        h.row.setProperty("currentIndex", int(h.row.property("count")) - 1)
        h.app.processEvents()
        h.tap(Qt.Key_Menu)
        opts = [o["label"] for o in _to_py(h.tile_menu.property("options"))]
        assert "Move" not in opts and "Hide from the home screen" not in opts
        assert "More in Settings" in opts
        h.tap(Qt.Key_Escape)
        assert h.warnings == []
    finally:
        h.close()


def test_continue_watching_navigation_and_card_menu():
    h = _HomeHarness(1280, 720)
    try:
        h.row.setProperty("currentIndex", 2)
        h.app.processEvents()
        h.tap(Qt.Key_Down)
        assert h.clist.property("activeFocus")
        h.tap(Qt.Key_Right)
        assert int(h.clist.property("currentIndex")) == 1

        h.tap(Qt.Key_Menu)
        assert h.tile_menu.property("visible")
        h.tap(Qt.Key_Back)
        assert not h.tile_menu.property("visible") and h.clist.property("activeFocus")

        h.tap(Qt.Key_Back)
        assert h.row.property("activeFocus") and int(h.row.property("currentIndex")) == 2

        h.tap(Qt.Key_Down)
        h.tap(Qt.Key_Up)
        assert h.row.property("activeFocus") and int(h.row.property("currentIndex")) == 2
        assert h.warnings == []
    finally:
        h.close()


def test_monotonic_physical_scaling_zero_overlaps_and_static_focus():
    phys_by_scale: dict[float, dict[str, float]] = {}

    for scale, width, height in ((1.0, 1920, 1080), (1.5, 1280, 720), (2.0, 960, 540)):
        h = _HomeHarness(width, height)
        try:
            # Static focus: zero items may grow past 1.0x
            grown = [it for it in _walk(h.win.contentItem()) if it.isVisible() and it.opacity() > 0 and it.scale() > 1.001]
            assert grown == [], f"scale {scale}: unexpected expanding items {grown}"

            # Header flex layout: zero overlap even with long date + Thunderstorms + Colorado Springs
            bar = next(c for c in h.header.childItems() if "RowLayout" in c.metaObject().className())
            kids = list(bar.childItems())
            clock_r = _scene_rect(kids[0])
            weather_r = _scene_rect(h.weather)
            ind_r = _scene_rect(kids[2])
            assert not _overlaps(clock_r, weather_r), f"scale {scale}: clock overlaps weather"
            assert not _overlaps(weather_r, ind_r), f"scale {scale}: weather overlaps indicators"

            # Measure physical 1080p-equivalent text sizes across roles
            sizes: dict[str, float] = {}
            for it in _walk(h.win.contentItem()):
                if "QQuickText" in it.metaObject().className():
                    txt = str(it.property("text") or "")
                    px = int(it.property("font").pixelSize()) * scale
                    if txt == "LIVE":
                        sizes["badge"] = px
                    elif txt == "Internet Settings":
                        sizes["meta"] = px
                    elif txt == "YouTube":
                        sizes["body"] = px
                    elif txt == "Continue watching":
                        sizes["heading"] = px
                    elif txt == "10:42":
                        sizes["clock"] = px
            assert sizes["badge"] >= 20.0, f"scale {scale}: badge {sizes['badge']} < 20"
            assert sizes["meta"] >= 22.0, f"scale {scale}: meta {sizes['meta']} < 22"
            assert sizes["body"] >= 24.0, f"scale {scale}: body {sizes['body']} < 24"
            phys_by_scale[scale] = sizes

            # Focused header label pill stays clamped inside header right edge
            h.tap(Qt.Key_Up)
            h.tap(Qt.Key_Right)
            h.tap(Qt.Key_Right)  # Wi-Fi ("Internet Settings")
            _wait_ms(180)
            wifi = h.win.activeFocusItem()
            pills = [c for c in wifi.childItems() if c.isVisible() and c.opacity() > 0.5 and c.y() > wifi.height() * 0.8]
            assert pills and _scene_rect(pills[0]).right() <= _scene_rect(h.header).right() + 0.5
            h.tap(Qt.Key_Back)

            # Scrolled app row: clipped track never overlaps outer-gutter chevrons
            h.row.setProperty("currentIndex", 7)
            _wait_ms(220)
            row_clip = h.row.parentItem()
            assert row_clip.clip()
            clip_r = _scene_rect(row_clip)
            for name in ("appMoreLeft", "appMoreRight"):
                m = h.find(name)
                assert m is not None and m.opacity() > 0.5
                assert not _overlaps(clip_r, _scene_rect(m)), f"scale {scale}: {name} overlaps app row"

            # TileMenu proportions stay compact across 100%-200%
            h.row.setProperty("currentIndex", 3)
            h.app.processEvents()
            h.tap(Qt.Key_Menu)
            panel = h.find("tileMenuPanel")
            pr = _scene_rect(panel)
            assert pr.width() / width <= 0.45, f"scale {scale}: TileMenu too wide ({pr.width()}/{width})"
            assert pr.height() / height <= 0.50, f"scale {scale}: TileMenu too tall ({pr.height()}/{height})"

            # Move mode: badge clears header bottom with zero collision
            h.tap(Qt.Key_Return)
            _wait_ms(120)
            badge = next(c for c in h.row.property("currentItem").childItems() if c.objectName() == "moveBadge")
            assert badge.isVisible()
            assert _scene_rect(badge).top() > _scene_rect(h.header).bottom() + 4
            h.tap(Qt.Key_Escape)

            # Continue watching: compact scaled badge (<=22% card W), zero chevron overlap, fits viewport
            h.tap(Qt.Key_Down)
            _wait_ms(180)
            cc = h.clist.property("currentItem")
            cbadge = next(c for c in cc.childItems() if c.objectName() == "continueAppBadge")
            assert cbadge.width() / cc.width() <= 0.22
            c_clip = h.clist.parentItem()
            assert c_clip.clip()
            cmr = h.find("continueMoreRight")
            assert cmr is not None and cmr.opacity() > 0.5
            assert not _overlaps(_scene_rect(c_clip), _scene_rect(cmr))

            max_bottom = max(_scene_rect(it).bottom() for it in _walk(h.continue_row) if it.isVisible() and it.opacity() > 0)
            assert max_bottom <= height, f"scale {scale}: ContinueRow bottom {max_bottom} > {height}"
            assert qtcheck.clipped(h.win) == []
            assert h.warnings == [], f"scale {scale}: QML warnings {h.warnings}"
        finally:
            h.close()

    # Verify strictly monotonic physical readability growth 100% -> 150% -> 200%
    for role in ("badge", "meta", "body", "heading", "clock"):
        p100, p150, p200 = phys_by_scale[1.0][role], phys_by_scale[1.5][role], phys_by_scale[2.0][role]
        assert p100 < p150 < p200, f"{role} not strictly monotonic across 100%/150%/200%: {p100} -> {p150} -> {p200}"


def test_wcag_contrast_tokens_and_moment_pills():
    """Verify Style.qml tokens and Moment 'Playing' pill contrast across every built-in tile glow."""
    app = QGuiApplication.instance() or QGuiApplication([])
    tmp = Path(tempfile.mkdtemp(prefix="couchbox-contrast-test-"))
    try:
        home_dir, _ = _stage_home(tmp)
        engine = QQmlApplicationEngine()
        qml = """
import QtQuick
import "couchbox" as Couch
QtObject {
    property var result: ({
        text: String(Couch.Style.text),
        textDim: String(Couch.Style.textDim),
        ring: String(Couch.Style.ring),
        ringHalo: String(Couch.Style.ringHalo),
        moveAccent: String(Couch.Style.moveAccent),
        moveInk: String(Couch.Style.moveInk),
    })
    function checkGlow(hex) {
        const bg = Couch.Style.pillColor(hex);
        const ink = Couch.Style.inkFor(bg);
        return Couch.Style.contrast(bg, ink);
    }
}
"""
        engine.loadData(QByteArray(qml.encode()), QUrl.fromLocalFile(str(home_dir / "contrast_check.qml")))
        obj = engine.rootObjects()[0]
        res = _to_py(obj.property("result"))

        # Dual focus ring isolation (>= 15:1 between ring and dark halo -> visible on both #000 and #fff art)
        assert _contrast(QColor(res["ring"]), QColor(res["ringHalo"])) >= 15.0
        # Move accent badge contrast (>= 7:1 AAA)
        assert _contrast(QColor(res["moveAccent"]), QColor(res["moveInk"])) >= 7.0
        # LIVE badge (#ffffff on #dc2626) >= 4.5:1 AA
        assert _contrast(QColor("#ffffff"), QColor("#dc2626")) >= 4.5

        # textDim over Graphite horizon + 0.4 scrim + brightest yellow glow (#ffe23a at 0.22 opacity) >= 4.5:1
        bg_scrim = QColor(13, 15, 20)
        glow_bg = QColor(
            round(255 * 0.22 + bg_scrim.red() * 0.78),
            round(226 * 0.22 + bg_scrim.green() * 0.78),
            round(58 * 0.22 + bg_scrim.blue() * 0.78),
        )
        assert _contrast(QColor(res["textDim"]), glow_bg) >= 4.5
        assert _contrast(QColor(res["text"]), glow_bg) >= 7.0

        # Every tile SVG's data-couchbox-glow produces a Moment "Playing" pill >= 4.5:1 WCAG AA
        glows = set()
        for svg in sorted(TILES_DIR.glob("*.svg")):
            m = re.search(r'data-couchbox-glow="([^"]+)"', svg.read_text())
            if m:
                glows.add(m.group(1))
        assert glows, "no tile SVGs found"
        for hex_col in sorted(glows):
            ratio = float(obj.checkGlow(hex_col))
            assert ratio >= 4.5, f"Moment Playing pill for glow {hex_col} contrast {ratio:.2f} < 4.5"
        obj.deleteLater()
        engine.deleteLater()
        app.processEvents()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_bigscreen_back_handler_intercepts_inner_layers():
    """Verify Plasma Bigscreen's window-level BackHandler steps back one level from Header,
    Continue watching, TileMenu, and Move mode without falling through to Bigscreen's sidebar,
    while remaining disabled at rest on the top-level app row."""
    h = _HomeHarness(1280, 720)
    try:
        # At rest on top-level app row: no inner BackHandler active
        assert h.row.property("activeFocus")
        assert not h.trigger_back_handler()

        # Header active: BackHandler intercepts and returns to app row
        h.tap(Qt.Key_Up)
        assert h.header.property("activeFocus")
        assert h.trigger_back_handler()
        assert h.row.property("activeFocus")
        assert not h.trigger_back_handler()

        # Continue watching active: BackHandler intercepts and returns to app row
        h.tap(Qt.Key_Down)
        assert h.clist.property("activeFocus")
        assert h.trigger_back_handler()
        assert h.row.property("activeFocus")
        assert not h.trigger_back_handler()

        # TileMenu open: BackHandler intercepts and closes TileMenu
        h.row.setProperty("currentIndex", 3)
        h.app.processEvents()
        h.tap(Qt.Key_Menu)
        assert h.tile_menu.property("visible")
        assert h.trigger_back_handler()
        assert not h.tile_menu.property("visible")
        assert h.row.property("activeFocus")

        # Move mode active: BackHandler intercepts and cancels Move mode
        h.tap(Qt.Key_Menu)
        h.tap(Qt.Key_Select)
        assert h.home.property("moving")
        h.tap(Qt.Key_Right)
        assert int(h.row.property("currentIndex")) == 4
        assert h.trigger_back_handler()
        assert not h.home.property("moving")
        assert int(h.row.property("currentIndex")) == 3
        assert h.warnings == []
    finally:
        h.close()
