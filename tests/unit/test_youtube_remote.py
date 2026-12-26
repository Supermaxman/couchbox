"""The remote on YouTube's core views, as YouTube's own TV app has it: Left / Right move a marker on
the bar and OK plays from there, the menu's order fits one screen, Back from Search keeps its place."""

import json
import time

import pytest
from test_youtube_viewing import demo_window  # noqa: F401

from couchbox.services import youtube, ytextras, ytstream

VIDEO, NO_CHAPTERS = "demo0000003", "demo0000009"


@pytest.fixture
def tv(demo_window):  # noqa: F811
    """The offline app with the remote's keys by name, and the player's state."""
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QGuiApplication, QKeyEvent
    from PySide6.QtQuick import QQuickItem

    win, backend, control, wait_for, press = demo_window
    names = {"left": "Left", "right": "Right", "up": "Up", "down": "Down", "ok": "Return", "back": "Escape", "play": "MediaTogglePlayPause"}
    names |= {"rewind": "AudioRewind", "forward": "AudioForward"}

    class TV:
        def __getattr__(self, name):  # tv.mode, tv.scrub, tv.paused... of the page on screen
            return win.focusState().toVariant()["detail"][name]

        @property
        def state(self):
            return win.focusState().toVariant()

        def keys(self, *keys):
            press(*(getattr(Qt, "Key_" + names[k]) for k in keys))

        def held(self, key, times):
            for _ in range(times):
                QGuiApplication.sendEvent(win, QKeyEvent(QEvent.KeyPress, getattr(Qt, "Key_" + names[key]), Qt.NoModifier, "", True))
                self.ticks(0.1)

        def watch(self, video=VIDEO, at=1500):
            """A video playing with nothing over it."""
            win.openTarget(f"video:{video}@{at}")
            wait_for(lambda: self.state["detail"].get("videoId") == video and self.height and self.position > at)  # (its clock runs)
            self.keys("back")
            assert (self.mode, self.paused, self.scrub) == ("hidden", False, -1)
            return win.findChild(QQuickItem, "player")

        def ticks(self, seconds=0.2):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                QGuiApplication.processEvents()
                time.sleep(0.01)

    tv = TV()
    tv.win, tv.wait, tv.control = win, wait_for, control
    return tv


def near(value, wanted):
    """The stand-in video plays on a second at a time while a test runs."""
    return wanted <= value <= wanted + 6


def test_first_press_only_shows_the_bar_and_ok_there_pauses(tv):
    tv.watch()
    for key in ("left", "right"):
        tv.keys(key)
        assert (tv.mode, tv.scrub, tv.paused) == ("bar", -1, False) and near(tv.position, 1500)
        tv.keys("back")
        assert (tv.mode, tv.paused) == ("hidden", False)
    tv.keys("right", "ok")
    assert (tv.mode, tv.scrub, tv.paused) == ("bar", -1, True) and near(tv.position, 1500)
    tv.keys("ok")
    assert (tv.mode, tv.paused) == ("bar", False)
    tv.keys("down")
    assert (tv.mode, tv.button) == ("controls", "play")
    tv.keys("up")
    assert tv.mode == "bar"
    tv.keys("up")  # no marker: back to the video
    assert (tv.mode, tv.paused) == ("hidden", False)


@pytest.mark.parametrize("keys, to", [(("right",) * 3, 1520), (("left",) * 3, 1480), (("right", "right", "left", "left"), 1490)])
def test_marker_waits_for_ok(tv, keys, to):
    tv.watch()
    tv.keys(*keys)
    at = tv.position
    assert (tv.mode, tv.paused, tv.scrub) == ("bar", True, at + to - 1500) and near(at, 1500)
    tv.ticks(1.3)
    assert tv.position == at and tv.paused  # the video waits, however long it takes
    tv.keys("ok")
    assert (tv.mode, tv.paused, tv.scrub) == ("hidden", False, -1) and near(tv.position, to)


def test_marker_stays_put_while_the_bar_fades_out(tv):
    """The video needs a moment to get there: no marker back at the old place, no title and buttons."""
    player, seen = tv.watch(), []

    def landing():
        if player.property("landing") >= 0:
            player.setProperty("pos", 1500.0)  # the video's old place, once more
        seen.append((player.property("seeking"), player.property("shownPos")))

    player.landingChanged.connect(landing)
    tv.keys("right", "right", "right", "right", "ok")
    tv.wait(lambda: len(seen) == 2)
    assert seen[0][0] and near(seen[0][1], 1530) and not seen[1][0]


@pytest.mark.parametrize("video, key", [(VIDEO, "back"), (VIDEO, "down"), (NO_CHAPTERS, "up"), (VIDEO, "play")])
def test_leaving_the_marker_plays_on_from_where_it_was(tv, video, key):
    tv.watch(video)
    tv.keys("right", "right", "right", key)
    assert (tv.mode, tv.paused, tv.scrub) == ("bar", False, -1) and near(tv.position, 1500)
    tv.keys("back")
    assert tv.mode == "hidden" and tv.state["detail"]["videoId"] == video


def test_marker_from_a_paused_video_and_held(tv):
    tv.watch()
    tv.keys("play")
    assert (tv.mode, tv.paused) == ("controls", True)
    tv.keys("up", "right", "ok")
    assert (tv.mode, tv.paused) == ("hidden", False) and near(tv.position, 1510)
    tv.keys("right")
    tv.ticks(0.1)
    tv.held("right", 1)
    first = tv.scrub
    tv.held("right", 16)
    slow = tv.scrub
    assert slow == first + 160 and tv.paused  # ten seconds a time at first, then evenly faster (test_youtube_description)
    tv.held("right", 8)
    assert slow + 90 < tv.scrub < slow + 400


def test_chapters_from_the_marker(tv):
    player = tv.watch()
    starts = [c["start"] for c in player.property("chapters").toVariant()]
    tv.keys("right", "right", "up")
    assert (tv.mode, tv.paused) == ("chapters", True)
    here = max(i for i, s in enumerate(starts) if s <= 1510)
    tv.keys("right", "ok")
    assert (tv.mode, tv.paused) == ("hidden", False) and near(tv.position, round(starts[here + 1]))
    tv.keys("right", "right", "up", "back")  # back on the bar, the marker where it was
    assert (tv.mode, tv.paused) == ("bar", True) and tv.scrub >= 0
    tv.keys("up", "up")
    assert (tv.mode, tv.paused, tv.scrub) == ("hidden", False, -1)


def test_rewind_forward_and_skips_from_elsewhere_stay_at_once(tv):
    tv.watch()
    tv.keys("forward")
    assert near(tv.position, 1510) and not tv.paused and tv.scrub == -1
    tv.keys("rewind", "rewind", "back")
    assert near(tv.position, 1490)
    at = tv.position
    # voice, a phone and Home (the control socket), with the marker up: the video, and the marker goes
    for action, to in (("forward", at + 30), ("back", at), ("toggle", at)):
        tv.keys("right", "right", "right")
        assert tv.paused and tv.scrub >= 0
        tv.control.command.emit(json.dumps({"op": "media", "action": action, "seconds": 30}))
        tv.ticks(0.05)
        assert not tv.paused and tv.scrub == -1 and near(tv.position, to)
        tv.keys("back")
    tv.keys("right", "right", "up")
    assert tv.mode == "chapters"
    tv.control.command.emit(json.dumps({"op": "media", "action": "play"}))
    tv.ticks(0.05)
    assert (tv.mode, tv.paused) == ("bar", False)  # the chapters don't stay over a playing video
    tv.keys("right")
    tv.control.command.emit(json.dumps({"op": "media", "action": "pause"}))
    tv.ticks(0.05)
    assert tv.paused


def test_first_press_on_a_live_stream_only_shows_the_bar(tv):
    player = tv.watch(NO_CHAPTERS, 100)
    player.setProperty("s", player.property("s").toVariant() | {"live": True, "dvr": 3600.0})
    at = tv.position
    tv.keys("left")
    assert tv.mode == "bar" and tv.liveTarget == -1 and near(tv.position, at)
    tv.keys(*["left"] * 6)  # then ten seconds each, with no marker to confirm
    assert tv.liveTarget >= 30 and tv.scrub == -1 and not tv.paused
    tv.keys("up")
    assert tv.mode == "hidden"


def test_buttons_do_what_they_show(tv):
    """YouTube's order, and each place in the row its own button."""
    tv.watch()
    tv.keys("ok")
    seen = [tv.button]
    for _ in range(8):
        tv.keys("right")
        seen.append(tv.button)
    assert seen == ["play", "next", "like", "dislike", "comments", "save", "cc", "captionSize", "settings"]
    tv.keys("ok")
    assert tv.panel == "settings"
    tv.keys("back", "left", "left")
    was = tv.captions
    tv.keys("ok")
    assert tv.captions != was
    tv.keys("left", "left", "ok")
    assert tv.panel == "comments"


def test_picture_at_the_marker(tv, tmp_path):
    """The bar's picture is the marker's moment, not its sheet's first one; the last sheet is short."""
    from PySide6.QtGui import QImage

    urls = []
    for name, w, h in (("full", 96, 54), ("last", 64, 18)):
        image = QImage(w, h, QImage.Format.Format_RGB32)
        image.fill(0x336699)
        image.save(str(tmp_path / f"{name}.png"))
        urls.append((tmp_path / f"{name}.png").as_uri())
    sheets = [{"url": urls[0], "start": 0.0, "end": 45.0}, {"url": urls[1], "start": 45.0, "end": 55.0}]
    player = tv.watch(NO_CHAPTERS, 0)
    stream = player.property("s").toVariant()
    board = {"width": 32, "height": 18, "cols": 3, "rows": 3, "step": 5.0, "sheets": sheets}
    small = {"width": 32, "height": 18, "cols": 3, "rows": 3, "step": 55 / 9, "sheets": [{"url": urls[0], "start": 0.0, "end": 55.0}]}
    player.setProperty("s", stream | {"duration": 55.0, "storyboard": board | {"small": small}})
    tv.keys("right", "right")

    def find(item, name):
        return next((f for c in item.childItems() if (f := c if c.objectName() == name else find(c, name))), None)

    picture = find(player, "barSheet")

    def shown():
        tile = picture.parentItem()
        return round(-picture.x() / tile.width()), round(-picture.y() / tile.height())

    for at, tile, size in ((21, (1, 1), (3, 3)), (44, (2, 2), (3, 3)), (47, (0, 0), (2, 1)), (54, (1, 0), (2, 1)), (55, (1, 0), (2, 1))):
        player.setProperty("scrub", at)
        tv.wait(lambda size=size: round(picture.width() / picture.parentItem().width()) == size[0])
        assert shown() == tile, at
        assert round(picture.height() / picture.parentItem().height()) == size[1]
    # a large sheet that hasn't come (the marker moves on before it): the small one's picture, not a grey card
    late = [{"url": (tmp_path / "missing.png").as_uri(), "start": 0.0, "end": 55.0}]
    player.setProperty("s", stream | {"duration": 55.0, "storyboard": board | {"sheets": late, "small": small}})
    player.setProperty("scrub", 30.0)
    picture = find(player, "barSmall")
    tv.wait(lambda: picture.isVisible() and not find(player, "barSheet").isVisible())
    assert shown() == (1, 1)


def test_storyboard_step_counts_a_short_last_sheet():
    fragments = [{"url": "a", "duration": 45.0}, {"url": "b", "duration": 10.0}]
    form = {"format_note": "storyboard", "width": 320, "height": 180, "columns": 3, "rows": 3, "fragments": fragments}
    assert ytstream.storyboard([form])["step"] == 5
    assert ytstream.storyboard([form | {"fragments": fragments[1:], "fps": 0.2}])["step"] == 5  # a short video's only sheet
    pr = {"storyboards": {"playerStoryboardSpecRenderer": {"spec": "https://i.example/$L/$N.jpg?x=1|320#180#2#3#3#5000#M$M#s"}}}
    assert ytstream.storyboard(ytstream._storyboard_formats(pr, 9))["step"] == 5


def test_menu_order_fits_one_screen_and_back_from_search_keeps_its_place(tv):
    from PySide6.QtQuick import QQuickItem

    labels = [label for key, label, _ in youtube.GUIDE if ytextras.DEFAULTS["guide_tabs"].get(key) is not False]
    assert labels == "Search, Home, Shorts, Library, Subscriptions, Music, Live, Movies & TV, Gaming, Podcasts, Settings".split(", ")
    guide = tv.win.findChild(QQuickItem, "guide")
    tv.wait(lambda: tv.state["guideAt"] == "home" or tv.keys("left"))
    for _ in range(9):
        tv.keys("down")
    assert tv.state["guideAt"] == "settings"
    tv.ticks(0.4)

    def texts(item):
        for c in item.childItems():
            if c.isVisible() and c.property("text") in labels:
                yield c.property("text"), c.mapToItem(guide, 0, 0).y(), c.height()
            yield from texts(c)

    places = list(texts(guide))
    assert [p[0] for p in places] == labels  # nothing scrolled away, Settings reached
    assert all(0 < y and y + h < guide.height() for _, y, h in places)
    tv.keys(*["up"] * 10)
    tv.keys("ok")
    tv.wait(lambda: tv.state["section"] == "search" and not tv.state["guideAt"])
    tv.keys("back")
    assert (tv.state["section"], tv.state["guideAt"]) == ("search", "search")
    tv.keys("back")
    assert (tv.state["section"], tv.state["guideAt"]) == ("home", "home")


def test_news_and_sports_are_left_out_until_chosen(tmp_path):
    def tabs():
        return {k for k, on in ytextras.Settings(str(tmp_path)).get()["guide_tabs"].items() if on}

    usual, every = {"music", "live", "movies", "gaming", "podcasts"}, dict.fromkeys(ytextras.DEFAULTS["guide_tabs"], True)
    saved = tmp_path / "settings.json"
    assert tabs() == usual
    saved.write_text(json.dumps({"guide_tabs": every}))  # 0.40 wrote every tab with any setting
    assert tabs() == usual
    saved.write_text(json.dumps({"guide_tabs": every | {"gaming": False}}))  # chosen there: kept as it was
    assert tabs() == set(every) - {"gaming"}
    for tab in ("gaming", "sports", "news"):
        ytextras.Settings(str(tmp_path)).set("tab." + tab, True)
    ytextras.Settings(str(tmp_path)).set("autoplay", False)
    assert tabs() == set(every)  # every tab turned on stays on


@pytest.fixture
def shorts(tv):
    """The menu resting on Shorts, the first one beside it."""
    tv.wait(lambda: tv.state["card"])
    tv.keys("left", "down")
    assert tv.state["guideAt"] == "shorts" and not tv.win.property("playing")  # not while just passing
    tv.wait(lambda: tv.win.property("playing") and tv.state["detail"].get("videoId"))
    return tv


def shown(tv, item):
    from PySide6.QtQuick import QQuickItem

    return next(i for i in tv.win.findChildren(QQuickItem, item))


def test_a_short_waits_beside_the_menu_and_ok_plays_it(shorts):
    tv = shorts
    assert tv.state["guideOpen"] and tv.behind and shown(tv, "guide").isVisible()
    tv.wait(lambda: tv.paused)  # still, as in YouTube's TV app
    short = tv.videoId
    tv.keys("ok")
    # the same one, playing now
    assert (tv.videoId, tv.behind, tv.paused) == (short, False, False) and tv.state["focus"].endswith("/shorts")
    assert not shown(tv, "guide").isVisible()
    tv.keys("down")
    another = tv.videoId
    assert another != short
    tv.keys("back")  # the menu again, over the one it got to
    assert tv.state["guideAt"] == "shorts" and tv.behind and tv.videoId == another
    tv.wait(lambda: tv.paused)
    tv.keys("back")
    assert tv.state["guideAt"] == "home" and tv.state["section"] == "home" and not tv.win.property("playing")


@pytest.mark.parametrize("keys, at", [(("down",), "library"), (("up",), "home"), (("up", "up", "up"), "who")])
def test_moving_on_in_the_menu_stops_the_short(shorts, keys, at):
    tv = shorts
    tv.keys(*keys)
    tv.wait(lambda: not tv.win.property("playing"))
    assert tv.state["guideAt"] == at and tv.state["guideOpen"]
    tv.ticks(0.4)
    assert tv.state["section"] == ("home" if at == "who" else at)
    if at != "who":
        tv.keys("ok")
        assert not tv.state["guideOpen"] and not tv.win.property("playing")


def test_play_by_voice_goes_to_the_short_beside_the_menu(shorts):
    tv = shorts
    tv.wait(lambda: tv.paused)
    tv.control.command.emit('{"op": "media", "action": "pause"}')
    assert tv.behind and tv.paused
    tv.control.command.emit('{"op": "media", "action": "play"}')
    assert (tv.behind, tv.paused) == (False, False) and not tv.state["guideOpen"]


def leave_the_player(tv):
    """Back once, or twice while its controls still show."""
    for _ in range(2):
        if tv.win.property("playing"):
            tv.keys("back")


def test_a_video_from_a_phone_takes_over_from_the_short(shorts):
    tv = shorts
    tv.win.openTarget(f"video:{VIDEO}@1500")
    tv.wait(lambda: tv.state["detail"].get("videoId") == VIDEO)
    assert "player" in tv.state["focus"] and not tv.state["guideOpen"]
    leave_the_player(tv)
    assert not tv.win.property("playing") and tv.state["section"] == "home" and not tv.state["guideOpen"]


def test_back_from_a_short_opened_elsewhere_leaves_the_menu_closed(shorts):
    """Only a Short opened from the menu goes back to it: not one a link opened afterwards."""
    tv = shorts
    tv.keys("ok")
    tv.win.openTarget("shorts:demo0000101")
    tv.wait(lambda: tv.videoId == "demo0000101")
    tv.keys("back")
    assert not tv.win.property("playing") and not tv.state["guideOpen"] and tv.state["section"] == "home"
