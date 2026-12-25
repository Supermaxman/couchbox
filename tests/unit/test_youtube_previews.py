"""Home's previews: a video card that keeps the focus plays its video in its own picture, without sound,
until the focus leaves it; OK plays the video from its start."""

import pytest
from test_youtube_remote import leave_the_player, tv  # noqa: F401
from test_youtube_viewing import demo_window  # noqa: F401


@pytest.fixture
def home(tv):  # noqa: F811
    """Home with the focus on a row's video card, the app's video and the card at hand."""
    from PySide6.QtQuick import QQuickItem

    tv.wait(lambda: (tv.state["card"] or {}).get("id"))
    for _ in range(6):
        if tv.state["card"]["type"] == "video" and not tv.state["card"]["live"]:
            break
        tv.keys("down")
    assert tv.state["card"]["type"] == "video"
    tv.video = next(i for i in tv.win.findChildren(QQuickItem) if i.property("previewing") is not None and i.property("ready") is not None)
    return tv


def card(home):
    return home.win.property("restingCard")


def moving(home):
    for _ in range(90):  # 3 s on the card, and the warm-up over
        if card(home) is not None and card(home).property("still") == 0:
            return card(home)
        home.ticks(0.1)
    pytest.fail(f"no preview: {home.state}")


def test_the_selected_video_moves_in_its_own_picture_without_being_watched(home):
    home.ticks(1.5)
    assert not home.video.property("previewing") and card(home).property("still") == 1  # not while someone's just passing
    c = moving(home)
    video, picture = home.video, c.property("picture")
    at = picture.mapToScene(picture.boundingRect().topLeft())
    assert video.property("previewing") and video.isVisible() and not video.property("paused")
    assert (round(video.x()), round(video.y()), round(video.width())) == (round(at.x()), round(at.y()), round(picture.width()))
    assert home.state["section"] == "home" and not home.win.property("playing")


@pytest.mark.parametrize("key", ["right", "down", "left"])
def test_leaving_the_card_ends_it_at_once(home, key):
    c = moving(home)
    home.keys(key)
    home.wait(lambda: not home.video.isVisible())
    assert home.video.property("paused") and c.property("still") == 1


def test_ok_plays_it_from_its_start(home):
    moving(home)
    home.video.setProperty("position", home.video.property("position") + 30)
    wanted = home.state["card"]["id"]
    home.keys("ok")
    home.wait(lambda: home.state["detail"].get("videoId") == wanted and home.video.property("hasFrame"))
    assert home.video.width() == home.win.width() and not home.video.property("paused")
    assert home.position < 10  # not from where the silent preview got to
    leave_the_player(home)
    home.wait(lambda: home.state["card"] and home.state["card"]["id"] == wanted)
    moving(home)  # back on Home it moves again


def test_the_first_card_keeps_its_picture_through_the_warm_up(home):
    """At the start, mpv is warmed up with the app's video 2 pixels wide: no preview until it's over."""
    seen = []
    for _ in range(80):
        home.ticks(0.1)
        if card(home):
            seen.append((home.video.property("warming"), card(home).property("still") < 1, home.video.width()))
        if seen and seen[-1][1]:
            break
    assert any(warming for warming, _, _ in seen) and seen[-1][1]  # it was warmed up, and then the card moved
    assert all(width > 2 for _, moving_, width in seen if moving_)


def test_none_when_turned_off(home):
    from PySide6.QtQml import QQmlExpression, qmlContext

    QQmlExpression(qmlContext(home.win), home.win, "Y.settings = Object.assign({}, Y.settings, {previews: false})").evaluate()
    home.keys("right")
    home.ticks(4.5)
    assert not home.video.isVisible() and card(home).property("still") == 1
