"""Viewer selection, local preferences and cached Home through the native app's backend."""

import json
import runpy
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from couchbox.services import youtube, ytextras

ROOT = Path(__file__).resolve().parents[2]
PRIMARY, BRAND, OTHER = "first:", "first:studio", "second:"
HOME = {"shelves": [{"items": [{"type": "short", "id": "s"}, {"type": "video", "id": "v"}]}]}


@pytest.fixture
def native(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtQuick")
    monkeypatch.setenv("QML_DISK_CACHE_PATH", str(tmp_path / "qt"))
    app = runpy.run_path(str(ROOT / "bin/couchbox-yt"))
    data = tmp_path / "youtube"
    data.mkdir()
    accounts = data / "accounts"
    accounts.mkdir()
    for aid, channels in (
        ("first", [{"main": True, "name": "Primary"}, {"pageId": "studio", "name": "Studio"}]),
        ("second", [{"main": True, "name": "Second"}]),
    ):
        (accounts / f"{aid}.json").write_text(json.dumps({"id": aid, "access_token": "fixture", "channels": channels}))
    # An upgrade with both legacy values different from a fresh install.
    (data / "settings.json").write_text(json.dumps({"hide_shorts": True, "autoplay": False, "cast": False}))
    real = youtube.YouTube
    monkeypatch.setattr(youtube, "YouTube", lambda **kw: real(str(data), **kw))
    monkeypatch.setattr(real, "refresh_channels", lambda self: None)
    instances = []

    def start():
        backend = app["Backend"](False)
        instances.append(backend)
        return backend

    yield start
    for backend in instances:
        backend.local_pool.shutdown()
        backend.pool.shutdown()
        backend.worker.close()


def use(backend, pid):
    return backend.run("use", {"id": pid})["settings"]


def set_pref(backend, key, value):
    return backend.run("setting", {"key": key, "value": value})


def pair(st):
    return st["hide_shorts"], st["autoplay"]


def test_existing_values_brand_guest_defaults_and_restart(native):
    b = native()
    saved = Path(b.settings.path).read_bytes()
    assert pair(use(b, "first")) == (True, False)
    use(b, BRAND)
    set_pref(b, "hide_shorts", False)
    set_pref(b, "autoplay", True)
    for pid, expected in [(PRIMARY, (True, False)), (BRAND, (False, True)), (PRIMARY, (True, False)), (BRAND, (False, True))]:
        assert pair(use(b, pid)) == expected
    assert Path(b.settings.path).read_bytes() == saved

    use(b, "")
    set_pref(b, "autoplay", True)
    b.run("profiles", {})  # visiting/canceling the picker
    assert pair(b.run("settings", {})) == (True, True)
    assert pair(use(b, "guest")) == (True, True)
    assert pair(use(b, PRIMARY)) == (True, False)
    assert pair(use(b, "guest")) == (True, False)
    set_pref(b, "hide_shorts", False)
    after = native()
    assert pair(use(after, "guest")) == (True, False)
    assert pair(use(after, BRAND)) == (False, True)
    set_pref(after, "default.hide_shorts", False)
    set_pref(after, "default.autoplay", True)
    assert pair(use(after, PRIMARY)) == (False, True)
    set_pref(after, "default.hide_shorts", True)
    set_pref(after, "default.autoplay", False)
    assert pair(use(after, BRAND)) == (False, True)
    assert pair(set_pref(after, "viewing.reset", True)) == (True, False)


def test_failed_or_late_writes_and_failed_selection_preserve_confirmed_viewer(native, monkeypatch):
    b = native()
    first = use(b, PRIMARY)
    use(b, BRAND)
    set_pref(b, "autoplay", True)
    use(b, PRIMARY)
    with pytest.raises(ValueError, match="viewer changed"):
        b.run("setting", {"key": "hide_shorts", "value": False, "viewer_epoch": first["viewer_epoch"]})
    assert pair(b.effective) == (True, False)

    def full(*_args):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(ytextras.os, "replace", full)
        with pytest.raises(ValueError, match="save"):
            set_pref(b, "autoplay", True)
        with pytest.raises(OSError):
            use(b, BRAND)
        assert b.yt.profile["id"] == PRIMARY
        assert b.yt.auth.last_profile() == PRIMARY

    path = Path(b.viewing.path("first"))
    path.write_text("{broken")
    assert pair(use(b, OTHER)) == (True, False)
    with pytest.raises(ValueError, match="read"):
        use(b, BRAND)
    assert b.yt.profile["id"] == OTHER
    assert path.read_text() == "{broken"
    assert b.run("settings", {})["viewer_epoch"] == b.viewer_epoch


def test_removal_offline_preserves_unrelated_channels_and_tv_lock(native, monkeypatch):
    b = native()
    b.net.online = False
    for pid in [PRIMARY, BRAND, OTHER]:
        use(b, pid)
        set_pref(b, "autoplay", True)
    set_pref(b, "parent_code", "1234")
    with pytest.raises(ValueError, match="parent code"):
        set_pref(b, "restricted", True)
    assert "parent_code" not in b.effective
    with monkeypatch.context() as m:

        def fail(_account):
            raise PermissionError("cannot remove preferences")

        m.setattr(ytextras.ViewingPreferences, "forget", lambda self, account: fail(account))
        with pytest.raises(PermissionError):
            b.run("signOut", {"account": "first"})
    assert {p["id"] for p in b.yt.auth.profiles()} == {PRIMARY, BRAND, OTHER}
    assert Path(b.viewing.path("first")).is_file()
    assert b.run("signOut", {"account": "first"})["ok"]
    assert not Path(b.viewing.path("first")).exists()
    assert b.yt.profile["id"] == OTHER and b.run("settings", {})["autoplay"]
    removed = b.run("signOut", {"account": "second"})
    assert removed["profile"] is None and pair(removed["settings"]) == (True, False)
    assert removed["settings"]["parent_lock"]
    tv = Path(b.settings.path)
    tv.write_text("corrupt")
    with pytest.raises(ValueError, match="read"):
        set_pref(b, "parent_code", "")
    assert tv.read_text() == "corrupt"


def test_first_home_reuses_only_the_confirmed_viewer_and_filter(native, monkeypatch):
    b = native()
    use(b, PRIMARY)
    monkeypatch.setattr(b.yt, "home", lambda: HOME)
    assert b.home()["shelves"][0]["items"] == [HOME["shelves"][0]["items"][1]]
    cache = Path(b.home_file())
    set_pref(b, "hide_shorts", False)
    assert b.home_cached()["page"] == HOME  # the previously filtered-out Short returns even offline
    use(b, BRAND)
    assert b.home_cached() == {}
    Path(b.home_file()).write_bytes(cache.read_bytes())  # wrong identity
    assert b.home_cached() == {}
    Path(b.home_file()).write_text(json.dumps(HOME))  # a pre-upgrade, already-filtered copy
    assert b.home_cached() == {}
    assert b.run("use", {"id": PRIMARY})["homeCopy"] == HOME
    set_pref(b, "restricted", True)
    assert b.home_cached() == {}


def test_delayed_home_cannot_replace_another_viewers_copy_even_after_switching_back(native, monkeypatch):
    b = native()
    use(b, PRIMARY)
    fetching = threading.Event()
    finish = threading.Event()

    def delayed():
        fetching.set()
        assert finish.wait(5)
        return HOME

    monkeypatch.setattr(b.yt, "home", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        old = pool.submit(b.home)
        assert fetching.wait(5)
        try:
            for pid in (BRAND, PRIMARY, BRAND):
                use(b, pid)
        finally:
            finish.set()
        with pytest.raises(ValueError, match="changed"):
            old.result(timeout=5)
    assert not list(Path(b.yt.dir).glob("home-*.json"))


@pytest.fixture
def demo_window(tmp_path, monkeypatch):
    """Load QML with invented channels, temporary storage and the local stand-in player."""
    pytest.importorskip("PySide6.QtQuick")
    from PySide6.QtCore import QEvent, Qt, QUrl
    from PySide6.QtGui import QGuiApplication, QKeyEvent
    from PySide6.QtQml import QQmlApplicationEngine

    from couchbox import keyguard

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QT_QUICK_BACKEND", "software")
    monkeypatch.setenv("QML_DISK_CACHE_PATH", str(tmp_path / "qt"))
    app = QGuiApplication.instance() or QGuiApplication([])
    module = runpy.run_path(str(ROOT / "bin/couchbox-yt"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(youtube.YouTube, "__init__", lambda *_a, **_kw: pytest.fail("demo opened a real credential store"))
    backend = module["Backend"](True)
    control = module["Control"](backend)
    guard = keyguard.KeyGuard()
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(ROOT / "ui"))
    engine.addImportPath(str(ROOT / "ui/stubs"))
    ctx = engine.rootContext()
    for key, value in {"backend": backend, "control": control, "keyfilter": guard, "hasVideo": False, "demo": True}.items():
        ctx.setContextProperty(key, value)
    monkeypatch.setattr(
        backend.yt, "home", lambda: {"shelves": [backend.yt._shelf("Videos", 0), backend.yt._shelf("Shorts", 4, kind="short")]}
    )
    real_watch = backend.yt.watch
    monkeypatch.setattr(backend.yt, "watch", lambda vid: dict(real_watch(vid), countdown=1))
    engine.load(QUrl.fromLocalFile(str(ROOT / "ui/youtube/Main.qml")))
    win = engine.rootObjects()[0]

    def wait_for(check):
        for _ in range(400):
            app.processEvents()
            if check():
                return
            time.sleep(0.01)
        pytest.fail(f"TV did not reach expected state: {win.focusState().toVariant()}")

    def press(*keys):
        for key in keys:
            for event in (QEvent.KeyPress, QEvent.KeyRelease):
                QGuiApplication.sendEvent(win, QKeyEvent(event, key, Qt.NoModifier))
            app.processEvents()

    try:
        wait_for(lambda: win.focusState().toVariant()["profile"] == "demo1:" and win.focusState().toVariant()["detail"].get("loaded"))
        yield win, backend, control, wait_for, press
    finally:
        win.close()
        backend.local_pool.shutdown()
        backend.reports.shutdown()
        backend.pool.shutdown()


def test_large_playlist_menu_follows_focus_and_saves_by_id(demo_window, monkeypatch):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtQuick import QQuickItem

    win, backend, _, wait_for, press = demo_window
    choices = [{"id": f"PL{i}", "title": f"Playlist {i}", "saved": False} for i in range(100)]
    choices[-2]["title"] = choices[-1]["title"]
    monkeypatch.setattr(backend.yt, "save_options", lambda _vid: {"playlists": choices})
    menu = win.findChild(QQuickItem, "cardmenu")
    down, up, ok, back = Qt.Key_Down, Qt.Key_Up, Qt.Key_Return, Qt.Key_Escape
    wait_for(lambda: (win.focusState().toVariant()["card"] or {}).get("id") == "demo0000000")
    press(Qt.Key_Menu, down, down, down, ok)
    wait_for(lambda: menu.property("mode") == "playlists")

    def labels(item):
        for child in item.childItems():
            if child.isVisible():
                if child.property("text"):
                    yield child
                yield from labels(child)

    def visible_row(index):
        if win.focusState().toVariant()["detail"].get("atId") != f"PL{index}":
            return False
        for text in labels(menu):
            if text.property("text") == choices[index]["title"]:
                top = text.mapToScene(QPointF()).y()
                if 0 <= top <= win.height() - text.height():
                    return True
        return False

    wait_for(lambda: visible_row(0))
    press(*([down] * 50))
    wait_for(lambda: visible_row(50))
    press(*([down] * 50))
    wait_for(lambda: visible_row(99))
    press(ok)
    wait_for(lambda: menu.property("playlists").toVariant()[-1]["saved"])
    assert backend.yt.state["saved"]["PL99"] == {"demo0000000"}
    assert visible_row(99)
    press(ok)
    wait_for(lambda: not menu.property("playlists").toVariant()[-1]["saved"])
    press(*([up] * 100))
    wait_for(lambda: visible_row(0))
    press(back, back)
    assert win.focusState().toVariant()["card"]["id"] == "demo0000000"


@pytest.mark.parametrize("shortcut", ["header", "menu"])
def test_play_queue_starts_first_added_video_and_advances(demo_window, shortcut):
    from PySide6.QtCore import Qt

    win, _, _, wait_for, press = demo_window
    down, up, right, ok, menu = Qt.Key_Down, Qt.Key_Up, Qt.Key_Right, Qt.Key_Return, Qt.Key_Menu

    def state():
        return win.focusState().toVariant()

    wait_for(lambda: (state()["card"] or {}).get("id") == "demo0000000")
    press(menu)
    assert "playQueue" not in state()["detail"]["keys"]
    press(down, ok, right, menu, down, ok, right)
    assert state()["queue"] == 2 and state()["card"]["id"] == "demo0000002"
    if shortcut == "header":
        press(up, right)
        assert state()["focus"].endswith("/playQueueButton")
    else:
        press(menu, down, down)
        assert state()["detail"]["at"] == "playQueue"
    press(ok)
    wait_for(lambda: state()["detail"].get("videoId") == "demo0000000" and state()["detail"]["position"] > 0)
    assert state()["queue"] == 1
    press(right, ok)
    wait_for(lambda: state()["detail"].get("videoId") == "demo0000001" and state()["detail"]["position"] > 0)
    assert state()["queue"] == 0
    press(Qt.Key_Escape, Qt.Key_Escape)
    wait_for(lambda: state()["detail"].get("key") == "home")
    if shortcut == "menu":
        assert state()["card"]["id"] == "demo0000002"
        press(up)
    press(right)
    assert state()["focus"].endswith("/searchButton")


def test_play_queue_honors_phone_start_and_continues_at_video_end(demo_window):
    from PySide6.QtCore import Qt

    win, _, _, wait_for, press = demo_window

    def detail():
        return win.focusState().toVariant()["detail"]

    wait_for(lambda: win.focusState().toVariant()["card"])
    win.appendPhoneVideo("demo0000003", 3599)  # one second from the end
    win.appendPhoneVideo("demo0000005", 42)
    press(Qt.Key_Up, Qt.Key_Right, Qt.Key_Return)
    wait_for(lambda: detail().get("ending"))
    assert detail()["videoId"] == "demo0000003" and detail()["end"]["counting"]
    wait_for(lambda: detail().get("videoId") == "demo0000005" and detail()["position"] >= 42)
    assert win.focusState().toVariant()["queue"] == 0


def test_remote_settings_and_unqueued_player_end_for_two_channels(demo_window):
    """Drive Settings and the picker with remote keys, then let the demo video end."""
    from PySide6.QtCore import QEventLoop, Qt, QTimer

    win, backend, control, wait_for, press = demo_window
    down, right, ok, back = Qt.Key_Down, Qt.Key_Right, Qt.Key_Return, Qt.Key_Escape
    first, brand = "demo1:", "demo1:brand1"
    win.openTarget("settings")
    wait_for(lambda: win.focusState().toVariant()["detail"].get("item") == "accounts")
    press(down)
    wait_for(lambda: win.focusState().toVariant()["detail"].get("item") == "viewing")
    press(right, ok)
    wait_for(lambda: backend.effective["hide_shorts"])
    press(down, ok)
    wait_for(lambda: not backend.effective["autoplay"])
    press(down, ok, back)
    assert pair(backend.effective) == (True, False)
    for pid, autoplay in [(brand, True), (first, False), (brand, True)]:
        win.openTarget("profiles")
        wait_for(
            lambda: (
                win.focusState().toVariant()["detail"].get("loaded")
                and win.focusState().toVariant()["detail"].get("area") == "row"
                and win.focusState().toVariant()["detail"].get("id") == backend.yt.profile["id"]
            )
        )
        press(right, ok)
        wait_for(lambda: win.focusState().toVariant()["profile"] == pid and control.state.get("page") == "home")
        assert pair(backend.effective) == (not autoplay, autoplay)
        wait_for(lambda: backend.shown.get("op") == "home")
        cards = [card for shelf in backend.shown["page"]["shelves"] for card in shelf["items"]]
        assert any(card.get("type") == "short" for card in cards) == autoplay
        win.openTarget("video:demo0000003@3599")
        wait_for(lambda: win.focusState().toVariant()["detail"].get("ending"))
        countdown = QEventLoop()
        QTimer.singleShot(1600, countdown.quit)
        countdown.exec()
        state = win.focusState().toVariant()
        assert state["queue"] == 0
        if autoplay:
            wait_for(lambda: control.state.get("videoId") == "demo0000004")
        else:
            assert state["detail"]["ending"] and control.state.get("videoId") == "demo0000003"
        win.openTarget("home")

    win.openTarget("as:" + first)
    wait_for(lambda: win.focusState().toVariant()["profile"] == first and control.state.get("page") == "home")
    win.openTarget("settings")
    press(down, right, down, down, ok)
    assert win.focusState().toVariant()["detail"]["confirm"] == "viewing.reset"
    press(down, ok)
    wait_for(lambda: pair(backend.effective) == (False, True))


@pytest.mark.parametrize("guest", [False, True], ids=["brand-channel", "guest"])
def test_retry_keeps_focus_on_the_viewer_whose_selection_failed(demo_window, monkeypatch, guest):
    from PySide6.QtCore import QObject, Qt

    win, backend, control, wait_for, press = demo_window
    picker = win.findChild(QObject, "profiles")
    requested = "" if guest else "demo1:brand1"
    area = "guest" if guest else "row"
    real_get = backend.viewing.get

    def unavailable(profile):
        if (profile or {}).get("id", "") == requested:
            raise ValueError("Couldn’t read viewing preferences.")
        return real_get(profile)

    win.appendPhoneVideo("demo0000002", 0)
    previous_session = control.queue_session
    win.openTarget("profiles")
    wait_for(lambda: picker.property("loaded") and picker.property("count") > 1)
    if guest:
        press(Qt.Key_Down, Qt.Key_Down)
    else:
        press(Qt.Key_Right)
    with monkeypatch.context() as patch:
        patch.setattr(backend.viewing, "get", unavailable)
        refreshed = threading.Event()
        picker.profilesChanged.connect(refreshed.set)
        press(Qt.Key_Return)
        wait_for(lambda: refreshed.is_set() and "Couldn’t read" in win.focusState().toVariant()["toast"])
        state = win.focusState().toVariant()
        assert state["profile"] == "demo1:" and control.state["page"] == "profiles"
        assert state["queue"] == 1 and control.queue_session != previous_session
        assert state["detail"]["area"] == area
        if not guest:
            assert state["detail"]["id"] == requested
    press(Qt.Key_Return)
    wait_for(lambda: control.state["page"] == "home" and win.focusState().toVariant()["profile"] == requested)
    assert win.focusState().toVariant()["queue"] == 0


def test_viewer_picker_from_contextual_search(demo_window):
    """Cancel returns to the same results. Choosing a viewer starts their own Home."""
    from PySide6.QtCore import Qt
    from PySide6.QtQuick import QQuickItem

    win, backend, control, wait_for, press = demo_window
    up, down, right, ok, back = Qt.Key_Up, Qt.Key_Down, Qt.Key_Right, Qt.Key_Return, Qt.Key_Escape

    def state():
        return win.focusState().toVariant()

    def open_picker():
        previous_session = control.queue_session
        win.openTarget("profiles")
        wait_for(lambda: state()["shown"] and state()["focus"].endswith("/profiles") and state()["detail"].get("count", 0) > 1)
        assert not win.findChild(QQuickItem, "guide").isVisible()
        assert control.queue_session != previous_session

    win.openTarget("settings")
    wait_for(lambda: state()["detail"].get("item") == "accounts")
    press(down, right, ok)
    wait_for(lambda: backend.effective["hide_shorts"])
    press(down, ok)
    wait_for(lambda: not backend.effective["autoplay"])
    win.openTarget("home")
    wait_for(lambda: state()["detail"].get("loaded"))
    press(up, ok)
    wait_for(lambda: state()["focus"].endswith("/search/keys") and state()["detail"].get("area") == "list")
    press(ok)
    wait_for(lambda: state()["focus"].endswith("/search/results") and state()["card"])
    result = state()["card"]["id"]
    query = state()["detail"]["query"]
    win.appendPhoneVideo("demo0000002", 90)

    open_picker()
    press(back)
    wait_for(lambda: state()["shown"] and state()["focus"].endswith("/search/results"))
    assert state()["card"]["id"] == result and state()["detail"]["query"] == query
    assert state()["queue"] == 1 and pair(backend.effective) == (True, False)

    open_picker()
    press(right, ok)
    wait_for(lambda: state()["profile"] == "demo1:brand1" and state()["detail"].get("loaded"))
    assert state()["section"] == "home" and state()["queue"] == 0 and pair(backend.effective) == (False, True)
    press(up, ok)
    wait_for(lambda: state()["shown"] and state()["focus"].endswith("/search/keys"))
    assert state()["detail"]["query"] == ""
    press(back)
    wait_for(lambda: state()["focus"].endswith("/home/searchButton"))


@pytest.mark.parametrize("destination", ["home", "new-viewer", "new-viewer-before-result-starts"])
def test_discarding_search_finishes_both_started_videos(demo_window, monkeypatch, destination):
    from PySide6.QtCore import Qt
    from PySide6.QtQuick import QQuickItem

    win, backend, control, wait_for, press = demo_window
    original, result = "demo0000003", "demo0000000"
    viewer = "demo1:"
    reports = []
    release = threading.Event()
    tracking_timed_out = threading.Event()

    def send(profile, video_id, nonce, event, position, duration):
        reports.append((video_id, nonce, event, profile["id"], position, duration))
        if destination != "home" and event == "stop" and not release.wait(5):
            tracking_timed_out.set()
        return {"ok": True}

    monkeypatch.setattr(backend.yt, "send_watch_report", send)

    def state():
        return win.focusState().toVariant()

    def play_to(video_id, position, duration):
        wait_for(lambda: state()["detail"].get("videoId") == video_id and state()["detail"].get("duration", 0) > 0)
        # Give the stand-in decoder different lengths for the two videos.
        decoder = next(item for item in win.findChildren(QQuickItem) if hasattr(item, "loadWith"))
        decoder.setProperty("duration", duration)
        for action in ("seek", "pause"):
            control.command.emit(json.dumps({"op": "media", "action": action, "seconds": position}))
        wait_for(lambda: any(r[0] == video_id and r[2] == "pause" for r in reports))

    left, ok = Qt.Key_Left, Qt.Key_Return
    win.openTarget("video:" + original)
    play_to(original, 93, 600)
    press(left, left, left, left, ok, Qt.Key_Down, ok)
    wait_for(lambda: state()["focus"].endswith("/channel"))
    press(Qt.Key_Up, ok)
    wait_for(lambda: state()["focus"].endswith("/search/keys") and state()["detail"].get("area") == "list")
    press(ok)
    wait_for(lambda: (state().get("card") or {}).get("id") == result)
    press(ok)
    played_result = destination != "new-viewer-before-result-starts"
    if played_result:
        play_to(result, 25, 240)
    else:
        wait_for(lambda: state()["detail"].get("videoId") == result and state()["detail"].get("duration", 0) > 0)
        control.command.emit(json.dumps({"op": "media", "action": "pause"}))
    win.appendPhoneVideo("demo0000042", 90)
    assert state()["queue"] == 1 and all(r[2] not in ("stop", "end") for r in reports)

    if destination == "home":
        win.openTarget("home")
        wait_for(lambda: state()["detail"].get("loaded"))
    else:
        session = control.queue_session
        win.openTarget("profiles")
        wait_for(lambda: state()["focus"].endswith("/profiles") and state()["detail"].get("id") == viewer)
        try:
            press(Qt.Key_Right, ok)
            wait_for(lambda: state()["profile"] == "demo1:brand1" and state()["detail"].get("loaded"))
            wait_for(lambda: any(r[2] == "stop" for r in reports))
            assert not tracking_timed_out.is_set()
            assert state()["queue"] == 0 and control.queue_session != session
        finally:
            release.set()

    wait_for(lambda: sum(r[2] in ("stop", "end") for r in reports) == (2 if played_result else 1))
    backend.reports.submit(lambda: None).result(timeout=2)
    starts = {vid: nonce for vid, nonce, event, *_ in reports if event == "start"}
    finals = sorted(r for r in reports if r[2] in ("stop", "end"))
    expected = [(original, starts[original], "stop", viewer, 93, 600)]
    if played_result:
        expected.append((result, starts[result], "stop", viewer, 25, 240))
    assert finals == sorted(expected)
    if destination != "home":
        late = dict(id=original, profile=viewer, cpn=starts[original], event="stop", position=800)
        assert not backend.run("report", late)["ok"]


def test_guest_player_shortcut_and_picker_cancel(demo_window):
    from PySide6.QtCore import Qt

    win, backend, _, wait_for, press = demo_window
    down, right, ok, back = Qt.Key_Down, Qt.Key_Right, Qt.Key_Return, Qt.Key_Escape

    def detail():
        return win.focusState().toVariant()["detail"]

    win.openTarget("as:guest")
    wait_for(lambda: not win.focusState().toVariant()["profile"] and detail().get("loaded"))
    win.openTarget("video:demo0000003")
    wait_for(lambda: detail().get("height", 0) > 0)
    for _ in range(12):
        if detail()["button"] == "settings":
            break
        press(right)
    assert detail()["button"] == "settings"
    press(ok)
    for _ in range(8):
        if detail()["panelItem"] == "Autoplay next video":
            break
        press(down)
    assert detail()["panelItem"] == "Autoplay next video"
    press(ok)
    wait_for(lambda: backend.effective["autoplay"] is False)
    win.openTarget("settings")
    press(down, right, down)
    assert detail()["row"] == "autoplay" and not detail()["on"]
    win.openTarget("profiles")
    wait_for(lambda: detail().get("count", 0) > 0)
    press(back)
    assert not win.property("picking")
    assert pair(backend.effective) == (False, False)
    win.openTarget("as:demo1:")
    wait_for(lambda: win.focusState().toVariant()["profile"] == "demo1:")
    assert backend.effective["autoplay"]
    win.openTarget("as:guest")
    wait_for(lambda: not win.focusState().toVariant()["profile"])
    assert backend.effective["autoplay"]


def test_channel_page_scrolls_videos_into_view_and_preserves_state(demo_window, monkeypatch):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtQuick import QQuickItem

    win, backend, _, wait_for, press = demo_window
    down, up, left, right, back = Qt.Key_Down, Qt.Key_Up, Qt.Key_Left, Qt.Key_Right, Qt.Key_Escape

    def state():
        return win.focusState().toVariant()

    def detail():
        return state()["detail"]

    def focused_card_item(root):
        for child in root.childItems():
            if child.isVisible() and child.property("on") is True and child.property("item") is not None:
                return child
            found = focused_card_item(child)
            if found is not None:
                return found
        return None

    def card_fully_visible(channel):
        card = focused_card_item(channel)
        if card is None:
            return False
        top = card.mapToScene(QPointF()).y()
        return 0 <= top and top + card.height() <= win.height()

    def channel_item(cid):
        return next(c for c in win.findChildren(QQuickItem, "channel") if c.property("channelId") == cid)

    u = win.height() / 1080.0

    # 1. Hero channel with multiple shelves: Videos (row 0) scrolls fully into view on first Down.
    win.openTarget("channel:UCdemo0000000000000orbit")
    wait_for(lambda: state().get("channelId") == "UCdemo0000000000000orbit" and detail().get("loaded"))
    channel = channel_item("UCdemo0000000000000orbit")
    feed = channel.findChild(QQuickItem, "feed")
    back_btn = channel.findChild(QQuickItem, "backButton")
    assert detail()["hero"] and not detail()["scrolled"] and not detail()["inFeed"]
    assert feed.y() == pytest.approx(870.0 * u)

    # Search pill Left -> Back aligned at y=66*u -> Right returns to Search -> Down back to buttons.
    press(up)
    wait_for(lambda: state()["focus"].endswith("/searchButton"))
    press(left)
    wait_for(lambda: detail().get("back") and not detail().get("scrolled"))
    assert back_btn.y() == pytest.approx(66.0 * u)
    press(right)
    wait_for(lambda: state()["focus"].endswith("/searchButton"))
    press(down)
    wait_for(lambda: state()["focus"].endswith("/channel") and not detail().get("inFeed"))

    # First Down enters Videos (row 0) and scrolls the overview out so the full card is on screen.
    press(down)
    wait_for(lambda: detail().get("inFeed") and detail().get("scrolled") and detail().get("row") == 0)
    wait_for(lambda: abs(feed.y() - 40.0 * u) < 1.0 and card_fully_visible(channel))
    first_id = state()["card"]["id"]

    # Horizontal browsing stays scrolled; CardMenu keeps the scrolled feed still behind the scrim.
    press(right)
    wait_for(lambda: state()["card"]["id"] != first_id and card_fully_visible(channel))
    second_id = state()["card"]["id"]
    press(Qt.Key_Menu)
    wait_for(lambda: state()["focus"].endswith("/cardmenu"))
    assert channel.property("scrolled") is True
    assert abs(feed.y() - 40.0 * u) < 1.0
    press(back)
    wait_for(lambda: detail().get("inFeed") and state()["card"]["id"] == second_id)
    assert detail()["scrolled"] and abs(feed.y() - 40.0 * u) < 1.0

    # Left off card 0 focuses Back without dropping the scroll; Right returns straight to Videos.
    press(left)
    wait_for(lambda: state()["card"]["id"] == first_id)
    press(left)
    wait_for(lambda: detail().get("back"))
    assert detail()["scrolled"] and abs(feed.y() - 40.0 * u) < 1.0
    assert back_btn.y() == pytest.approx(504.0 * u)
    back_icon = back_btn.childItems()[0]
    assert back_btn.property("color").name() == "#f1f1f1"
    assert back_icon.property("color").name() == "#0f0f0f"
    press(right)
    wait_for(lambda: detail().get("inFeed") and detail().get("row") == 0 and detail().get("scrolled"))
    # Hero Back button fades out keeping its dark arrow on white (no white-on-white flash).
    assert back_icon.property("color").name() == "#0f0f0f"

    # Down to shelf 1, then Up back to Videos keeps Videos scrolled in full view; next Up restores header.
    press(down)
    wait_for(lambda: detail().get("row") == 1 and detail().get("scrolled"))
    press(up)
    wait_for(lambda: detail().get("row") == 0 and detail().get("scrolled") and card_fully_visible(channel))
    press(up)
    wait_for(lambda: not detail().get("inFeed") and not detail().get("scrolled"))
    wait_for(lambda: abs(feed.y() - 870.0 * u) < 1.0)

    # 2. Single-shelf hero channel (only Videos) still scrolls fully into view and back up.
    real_channel = backend.yt.channel

    def custom_channel(cid, params=""):
        data = real_channel(cid, params)
        if cid == "UCdemo0000000000000single":
            data["shelves"] = data["shelves"][:1]
        elif cid == "VLdemo0000000000000plain":
            data["header"] = dict(data["header"], banner="", mix=None)
        return data

    monkeypatch.setattr(backend.yt, "channel", custom_channel)

    win.openTarget("channel:UCdemo0000000000000single")
    wait_for(lambda: state().get("channelId") == "UCdemo0000000000000single" and detail().get("loaded"))
    channel = channel_item("UCdemo0000000000000single")
    feed = channel.findChild(QQuickItem, "feed")
    assert detail()["hero"] and detail()["rows"] == 1 and not detail()["scrolled"]
    press(down)
    wait_for(lambda: detail().get("inFeed") and detail().get("scrolled") and detail().get("row") == 0)
    wait_for(lambda: abs(feed.y() - 40.0 * u) < 1.0 and card_fully_visible(channel))
    press(up)
    wait_for(lambda: not detail().get("inFeed") and not detail().get("scrolled"))
    wait_for(lambda: abs(feed.y() - 870.0 * u) < 1.0)

    # 3. Plain-header page (playlist / channel without banner or mix) stays at y=205*u in full view.
    win.openTarget("channel:VLdemo0000000000000plain")
    wait_for(lambda: state().get("channelId") == "VLdemo0000000000000plain" and detail().get("loaded"))
    channel = channel_item("VLdemo0000000000000plain")
    feed = channel.findChild(QQuickItem, "feed")
    assert not detail()["hero"] and not detail()["scrolled"] and detail()["inFeed"]
    assert feed.y() == pytest.approx(205.0 * u)
    wait_for(lambda: card_fully_visible(channel))


def test_pending_catch_up_cannot_cross_brand_switch_or_parked_history(native, monkeypatch):
    from test_youtube_catchup import CID, grid, rail

    backend = native()
    old_epoch = use(backend, PRIMARY)["feed_epoch"]
    pending, resume = threading.Event(), threading.Event()

    def browse(ep, body, cache, profile):
        assert ep == "browse" and not cache and profile["id"] == PRIMARY
        if body == {"browseId": "FEsubscriptions"}:
            return rail()
        pending.set()
        assert resume.wait(3)
        return grid(["stale-upload"])

    history = []
    monkeypatch.setattr(backend.yt, "call", browse)
    monkeypatch.setattr(backend.yt, "send_watch_report", lambda profile, *report: history.append((profile["id"], report)))

    def act(action, **args):
        return backend.run("catchUp", dict(profile=PRIMARY, action=action, feed_epoch=old_epoch, **args))

    scan = backend.run("catchUpScan", {"profile": PRIMARY, "feed_epoch": old_epoch})
    act("apply", **scan)
    act("choose", channel=CID, on=True)
    with ThreadPoolExecutor(1) as pool:
        scan = pool.submit(backend.run, "catchUpScan", {"profile": PRIMARY, "seed": CID, "feed_epoch": old_epoch})
        try:
            assert pending.wait(3)
            settings = use(backend, BRAND)
            assert backend.yt.profile["id"] == BRAND and settings["hide_shorts"] is True
            assert not backend.run("catchUp", {"profile": BRAND, "action": "read"})["chosen"]
            snapshots = [{"profile": PRIMARY, "id": "parked", "cpn": "session", "event": "stop", "position": 42, "duration": 90}]
            backend.finishViewerHistory(settings["viewer_epoch"], json.dumps(snapshots))
            backend.reports.submit(lambda: None).result(timeout=3)
            assert history == [(PRIMARY, ("parked", "session", "stop", 42, 90))]
            use(backend, PRIMARY)
        finally:
            resume.set()
        assert scan.result(timeout=3) == {}
    with pytest.raises(ValueError, match="changed"):
        act("hide", ids=["stale-upload"])
    restored = backend.run("catchUp", {"action": "read", "profile": PRIMARY})
    assert list(restored["chosen"]) == [CID] and not restored["items"] and not restored["ready"]


def test_leaving_catch_up_for_a_channel_shows_placeholders_where_its_videos_land(demo_window, monkeypatch):
    """Catch up hides the feed while it still holds All: a channel picked next must never show All's
    cards, and its placeholders sit where its untitled rows of videos then appear."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtQuick import QQuickItem

    win, backend, _, wait_for, press = demo_window
    release, real = threading.Event(), backend.yt.channel

    def channel(cid, params=""):
        assert release.wait(5)
        page = real(cid, params)
        for shelf in page["shelves"]:
            shelf["title"] = ""  # YouTube's own channel view: rows of three without titles
        return page

    monkeypatch.setattr(backend.yt, "channel", channel)

    def tops(root, card):
        out = []
        for child in root.childItems():
            if child.isVisible():
                if card(child):
                    out.append(child.mapToScene(QPointF()).y())
                out += tops(child, card)
        return out

    win.openTarget("subscriptions")
    wait_for(lambda: win.findChild(QQuickItem, "subscriptions") is not None)
    page = win.findChild(QQuickItem, "subscriptions")
    wait_for(lambda: page.property("loaded") and win.focusState().toVariant()["detail"]["rows"] > 0)
    press(Qt.Key_Down)
    wait_for(lambda: page.property("catching"))
    press(Qt.Key_Down)
    wait_for(lambda: not page.property("catching") and page.property("channelLoading"))
    placeholders = page.findChild(QQuickItem, "channelLoading")
    assert placeholders.isVisible() and win.focusState().toVariant()["detail"]["rows"] == 0  # nothing of All's
    placeholder_top = min(tops(placeholders, lambda c: c.metaObject().className() == "QQuickRectangle" and c.height() > 100))
    release.set()
    wait_for(lambda: not page.property("channelLoading") and win.focusState().toVariant()["detail"]["rows"] > 0)
    card_top = min(tops(page, lambda c: c.property("item") is not None and c.height() > 100))
    assert not placeholders.isVisible()
    assert abs(card_top - placeholder_top) <= 2


def test_tv_remote_card_menu_queue_entries_have_distinct_ids_and_metadata(demo_window):
    """Adding the same video via the TV remote's CardMenu (Add to queue + Play next) assigns distinct
    32-hex entry IDs and exposes real title, channel, and duration to queueRead."""
    from PySide6.QtCore import Qt

    win, _, control, wait_for, press = demo_window
    control.window = win

    def state():
        return win.focusState().toVariant()

    wait_for(lambda: state()["card"] and state()["card"]["type"] == "video")
    card_id = state()["card"]["id"]
    # Open CardMenu -> Play next (first option)
    press(Qt.Key_Menu)
    wait_for(lambda: state()["focus"].endswith("/cardmenu") and state()["detail"]["at"] == "next")
    press(Qt.Key_Return)
    wait_for(lambda: state()["queue"] == 1 and not state()["focus"].endswith("/cardmenu"))
    # Open CardMenu again -> Down to Add to queue
    press(Qt.Key_Menu)
    wait_for(lambda: state()["focus"].endswith("/cardmenu") and state()["detail"]["at"] == "next")
    press(Qt.Key_Down, Qt.Key_Return)
    wait_for(lambda: state()["queue"] == 2 and not state()["focus"].endswith("/cardmenu"))

    win.openTarget("video:demo0000009")
    wait_for(lambda: control.apply_queue({"op": "queueRead"}).get("canEdit"))
    snap = control.apply_queue({"op": "queueRead"})
    assert snap["ok"] and len(snap["entries"]) == 2
    e0, e1 = snap["entries"]
    assert e0["id"] == card_id and e1["id"] == card_id
    assert len(e0["entry"]) == 32 and len(e1["entry"]) == 32 and e0["entry"] != e1["entry"]
    assert e0["title"] and e0["channel"] and isinstance(e0["seconds"], int) and e0["seconds"] > 0


def test_queue_state_reports_loading_not_ended_when_advancing_with_autoplay_off(demo_window, monkeypatch):
    """When advancing into the last queued video with autoplay off, stale video.ended during stream load
    must report 'Loading the video on the TV.', not 'This video ended...'."""
    win, backend, control, wait_for, _ = demo_window
    control.window = win
    # Turn autoplay off for the current viewer and reload viewer settings into QML
    backend.run("setting", {"key": "autoplay", "value": False})
    win.use("demo1:", "video:demo0000001")
    wait_for(lambda: control.apply_queue({"op": "queueRead"}).get("canEdit"))
    session = control.apply_queue({"op": "queueRead"})["session"]
    add = control.apply_queue(
        {
            "op": "queueEdit",
            "action": "add",
            "session": session,
            "requestId": "d1" * 16,
            "video": {"id": "demo0000002", "title": "Last Queued", "channel": "Demo", "seconds": 60, "live": False},
            "before": None,
        }
    )
    assert add["ok"] and len(add["entries"]) == 1

    # Hold the stream reply for demo0000002 so we can inspect queueStateJson while p.s is null and video.ended is still true
    hold = threading.Event()
    loading_seen = threading.Event()
    real_stream = backend.stream

    def slow_stream(vid, max_height=None, audio=""):
        if vid == "demo0000002":
            loading_seen.set()
            assert hold.wait(5)
        return real_stream(vid, max_height, audio)

    monkeypatch.setattr(backend, "stream", slow_stream)
    try:
        control.command.emit(json.dumps({"op": "media", "action": "seek", "seconds": 3599}))
        wait_for(lambda: loading_seen.is_set())
        snap = control.apply_queue({"op": "queueRead"})
        assert snap["ok"] and snap["session"] == session and snap["canEdit"] is False
        assert snap["reason"] == "Loading the video on the TV."
        assert snap["current"]["id"] == "demo0000002" and snap["entries"] == []
    finally:
        hold.set()
    wait_for(
        lambda: control.apply_queue({"op": "queueRead"}).get("canEdit")
        and (control.apply_queue({"op": "queueRead"}).get("current") or {}).get("id") == "demo0000002"
    )
