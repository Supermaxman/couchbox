"""The whole description on the TV: its text as rows with what can be pressed in them, read to the end
with the remote, a time played from, a link opened or handed to a phone; and what the bar shows while
its marker moves: the most-replayed curve, a picture at any speed, an even pace on long videos."""

import pytest
from test_youtube_remote import VIDEO, near, tv  # noqa: F401
from test_youtube_viewing import demo_window  # noqa: F401

from couchbox.services import youtube, ytstream


# ------------------------------------------------------------------ what YouTube sends
def test_times_and_addresses_in_the_text():
    rows = youtube.text_rows(
        "\nWe built it.\n\n1:44 Intro 🎧\n(1:02:03) and 4:59.\nLive at 10:30 PM, 16:9, 1:2:3:4\nSee https://a.example/c?t=1:20). Then 0:07\n"
    )
    assert rows == [
        {"text": "We built it.\n"},
        {"parts": [{"text": "1:44", "start": 104}, {"text": " Intro 🎧"}]},
        {"parts": [{"text": "("}, {"text": "1:02:03", "start": 3723}, {"text": ") and "}, {"text": "4:59", "start": 299}, {"text": "."}]},
        {"text": "Live at 10:30 PM, 16:9, 1:2:3:4"},
        {
            "parts": [
                {"text": "See "},
                {"text": "https://a.example/c?t=1:20", "url": "https://a.example/c?t=1:20"},
                {"text": "). Then "},
                {"text": "0:07", "start": 7},
            ]
        },
    ]
    assert youtube.text_rows("") == youtube.text_rows("\n \n") == []
    clock = "Doors 7:30pm, on at 8:05 a.m. or 9:15 AM"
    assert youtube.text_rows(clock) == [{"text": clock}]
    assert youtube.text_rows("1:44 Am I Evil?")[0]["parts"][0] == {"text": "1:44", "start": 104}


def button(title, **command):
    return {
        "sectionRenderer": {
            "buttonViewModel": {"title": title, "onTap": {"innertubeCommand": command}, "iconImage": {"url": "https://i.example/yt.png"}}
        }
    }


def test_the_whole_description_with_its_links_and_videos():
    qr = {"qrCodeRenderer": {"labels": [{"runs": [{"text": "or go to:"}]}, {"simpleText": "http://www.youtube.com/approachingnirvana"}]}}
    lockup = {
        "contentId": "abcdefghijk",
        "contentType": "LOCKUP_CONTENT_TYPE_VIDEO",
        "metadata": {"lockupMetadataViewModel": {"title": {"content": "Supernova"}}},
        "rendererContext": {"commandContext": {"onTap": {"innertubeCommand": {"watchEndpoint": {"videoId": "abcdefghijk"}}}}},
    }
    on_now = {"thumbnailBadgeViewModel": {"text": "LIVE", "badgeStyle": "THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE"}}
    live = {**lockup, "contentImage": {"thumbnailViewModel": {"overlays": [{"thumbnailBottomOverlayViewModel": {"badges": [on_now]}}]}}}
    segments = [
        {"sectionString": {"content": "Playlist:\n"}},
        button("The Podcast", commandExecutorCommand={"commands": [{"browseEndpoint": {"browseId": "VLPL123"}}]}),
        button("http://www.youtube.com/approachingnir...", showEngagementPanelEndpoint={"engagementPanel": qr}),
        {"sectionRenderer": {"lockupViewModel": lockup}},
        {"sectionRenderer": {"lockupViewModel": live}},
        button("#coasts", browseEndpoint={"browseId": "FEhashtag"}),
        {"sectionRenderer": {"somethingNew": {}}},
        {"sectionString": {"content": "\n0:00 Start"}},
    ]
    panel = {"identifier": {"tag": "expanded-description-engagement-panel"}, "content": {"richTextListViewModel": {"segments": segments}}}
    body = {"expandableVideoDescriptionBodyRenderer": {"descriptionBodyText": {"simpleText": "Playlist: 2:00"}}}
    answer = {
        "engagementPanels": [{"engagementPanelSectionListRenderer": {"content": body}}, {"engagementPanelSectionListRenderer": panel}]
    }
    rows = youtube.description(answer)["rows"]
    assert rows[0] == {"text": "Playlist:"}
    assert rows[1] == {"button": "The Podcast", "icon": "https://i.example/yt.png", "item": {"type": "playlist", "id": "PL123"}}
    assert rows[2]["button"] == rows[2]["url"] == "http://www.youtube.com/approachingnirvana"  # whole, not as cut in the title
    assert (rows[3]["card"]["id"], rows[3]["card"]["title"]) == ("abcdefghijk", "Supernova")
    assert (rows[4]["card"]["id"], rows[4]["card"]["type"], rows[4]["card"]["live"]) == ("abcdefghijk", "live", True)
    assert rows[5] == {"text": "#coasts"}  # no page for it here: its words
    assert rows[6:] == [{"parts": [{"text": "0:00", "start": 0}, {"text": " Start"}]}]
    # without that panel: the text there is
    assert youtube.description({"engagementPanels": answer["engagementPanels"][:1]})["rows"] == youtube.text_rows("Playlist: 2:00")


def test_most_replayed():
    def answer(kind, marks):
        return {"frameworkUpdates": {"x": [{"macroMarkersListEntity": {"markersList": {"markerType": kind, "markers": marks}}}]}}

    marks = [{"startMillis": str(i * 1000), "intensityScoreNormalized": v} for i, v in enumerate((1, 0.25, 0, 1.2))] + [{}]
    assert youtube.parse_watch(answer("MARKER_TYPE_HEATMAP", marks))["replayed"] == [1, 0.25, 0, 1, 0]
    assert youtube.most_replayed(answer("MARKER_TYPE_CHAPTERS", marks)) == youtube.most_replayed({}) == []


def test_what_an_address_opens(tmp_path, monkeypatch):
    yt, asked = youtube.YouTube(data_dir=str(tmp_path)), []

    def call(ep, body, **kw):
        asked.append((ep, body["url"], kw))
        known = {"https://www.youtube.com/lexclips": {"browseEndpoint": {"browseId": "UCJIfeSCssxSC_Dhc5s7woww"}}}
        return {"endpoint": known.get(body["url"], {"urlEndpoint": {"url": body["url"]}})}

    monkeypatch.setattr(yt, "call", call)
    assert yt.link("https://youtu.be/dQw4w9WgXcQ?t=43") == {"type": "video", "id": "dQw4w9WgXcQ", "start": 43}
    assert yt.link("https://www.youtube.com/playlist?list=PL123") == {"type": "playlist", "id": "PL123"}
    assert yt.link("https://example.com/parts") == yt.link("https://www.youtube.com/watch") == {} and not asked
    # a channel's other names: YouTube says whose, asked as nobody in particular
    assert yt.link("https://www.youtube.com/lexclips") == {"type": "channel", "id": "UCJIfeSCssxSC_Dhc5s7woww"}
    assert asked == [("navigation/resolve_url", "https://www.youtube.com/lexclips", {"profile": {}})]
    assert yt.link("https://www.youtube.com/creators") == {}


def test_small_storyboard():
    def form(name, w, fragments):
        return {
            "format_id": name,
            "format_note": "storyboard",
            "width": w,
            "height": w * 9 // 16,
            "columns": 3,
            "rows": 3,
            "fragments": fragments,
        }

    large, small = (
        form("sb0", 320, [{"url": "a", "duration": 45.0}, {"url": "b", "duration": 10.0}]),
        form("sb3", 48, [{"url": "s", "duration": 90.0}]),
    )
    for forms in ([small, form("sb1", 160, [{"url": "m", "duration": 90.0}]), large], [large, small]):
        board = ytstream.storyboard(forms)
        assert (board["width"], board["small"]["width"], board["small"]["sheets"]) == (320, 48, [{"url": "s", "start": 0.0, "end": 90.0}])
    assert ytstream.storyboard([large])["small"] is None and ytstream.storyboard([]) is None


# ------------------------------------------------------------------ with the remote
@pytest.fixture
def page(tv):  # noqa: F811
    """The Description panel's page open over a playing video."""
    player = tv.watch(VIDEO, 1500)
    player.openPanel("description")
    while tv.card != 1:
        tv.keys("down")
    tv.keys("ok")
    assert (tv.description["page"], tv.description["at"], tv.description["y"]) == ("text", -1, 0)
    tv.ticks(0.5)
    return tv


def test_a_long_description_is_read_to_its_last_line_and_back(page):
    tv, seen, places = page, [], [0]  # noqa: F811
    for _ in range(60):
        tv.keys("down")
        d = tv.description
        seen.append(d["on"])
        places.append(d["y"])
        assert tv.panel == "description" and tv.card == 1  # not on to Comments
    on = [s for i, s in enumerate(seen) if s and s != (seen[i - 1] if i else "")]
    assert on[:4] == ["0:00", "8:34", "17:08", "25:42"] and "https://example.com/parts" in on and "youtube.com/@quietviewer" in on
    view = tv.win.property("height") - 112 * tv.win.property("height") / 1080
    assert places[-1] == tv.description["end"] > view * 0.9  # about two screens of it, all seen:
    assert max(b - a for a, b in zip(places, places[1:], strict=False)) < view / 2
    for _ in range(60):
        tv.keys("up")
    assert (tv.description["y"], tv.description["on"]) == (0, "0:00")
    tv.keys("back")
    assert (tv.panel, tv.card, tv.description["page"]) == ("description", 1, "")
    tv.keys("back")
    assert tv.panel == ""


def test_ok_on_a_time_plays_from_there(page):
    tv = page  # noqa: F811
    tv.win.findChild(type(tv.win.contentItem()), "player").setProperty("mode", "controls")
    tv.keys("down", "down", "down", "right")
    assert (tv.description["on"], tv.description["pick"]) == ("21:30", 1)  # the line's second one
    tv.keys("right")
    assert tv.description["on"] == "21:30"
    tv.keys("left", "right", "ok")
    assert (tv.panel, tv.mode, tv.paused) == ("", "hidden", False) and near(tv.position, 1290)


def test_ok_on_a_time_plays_a_paused_video(page):
    tv = page  # noqa: F811
    tv.keys("play")
    assert tv.paused and tv.panel == "description"
    tv.keys("down", "down", "ok")
    assert not tv.paused and near(tv.position, 514)


def test_a_time_pressed_while_youtube_holds_the_video_back_starts_it_there(page):
    tv = page  # noqa: F811
    player = tv.win.findChild(type(tv.win.contentItem()), "player")
    player.setProperty("waitLeft", 2)  # "Starting in 2 s"
    tv.keys("down", "down", "ok")
    assert tv.panel == "" and player.property("startAt") == 514
    tv.wait(lambda: player.property("waitLeft") == 0)
    tv.wait(lambda: near(tv.position, 514))


def test_up_on_a_page_just_opened_stays_at_its_top(page):
    page.keys("up")
    assert (page.description["at"], page.description["y"]) == (-1, 0)
    page.keys("down", "up", "up")
    assert (page.description["on"], page.description["y"]) == ("0:00", 0)


def test_a_live_video_in_the_description_has_its_badge_and_opens(page):
    tv, item = page, type(page.win.contentItem())  # noqa: F811
    reader = tv.win.findChild(item, "descriptionPage")
    card = youtube.item(type="live", id="demo0000009", title="Harbor cam", live=True)
    reader.show("Description", [{"text": "Watch:"}, {"card": card}], True, 3600)
    tv.ticks(0.1)

    def texts(within):
        for c in within.childItems():
            if c.isVisible() and c.property("text"):
                yield c.property("text")
            yield from texts(c)

    assert "LIVE" in list(texts(reader))
    tv.keys("down", "ok")
    tv.wait(lambda: tv.videoId == "demo0000009")
    assert tv.panel == ""


def test_no_times_on_a_live_stream_or_past_the_end(tv):  # noqa: F811
    player = tv.watch()
    reader = tv.win.findChild(type(tv.win.contentItem()), "descriptionPage")
    rows = youtube.text_rows("0:10 a\n59:59 b, 1:00:00 c\n2:00:00 d")
    reader.show("Description", rows, True, 3600)
    shown = reader.property("rows").toVariant()
    assert [len(r.get("links", [])) for r in shown] == [1, 1, 0] and shown[2]["text"] == "2:00:00 d"
    reader.show("Description", rows, False, 3600)
    assert not any("links" in r for r in reader.property("rows").toVariant()) and player


def test_what_can_be_pressed_shows_and_no_line_is_lost(page):
    tv, item = page, type(page.win.contentItem())  # noqa: F811

    def lines():
        """The page's text rows, top to bottom."""
        flick = tv.win.findChild(item, "descriptionText")

        def words(within):
            for c in within.childItems():
                if c.objectName() == "words" and c.isVisible():
                    yield c
                yield from words(c)

        return sorted(words(flick), key=lambda w: w.mapToItem(flick, 0, 0).y())

    first, second, third, fourth = lines()[:4]
    assert first.property("text").startswith("We tried it")
    unit = tv.win.property("height") / 1080
    assert first.height() == pytest.approx((first.property("lineCount")) * 33 * unit) and first.property("text").endswith(
        "\n "
    )  # the blank line
    assert [w.property("text") for w in (second, third)] == [
        '<font color="#3ea6ff">0:00</font> Intro',
        '<font color="#3ea6ff">8:34</font> The question',
    ]
    tv.keys("down", "down", "down", "right")  # the lit line: only the chosen one of its two
    assert fourth.property("text") == '17:08 First try, and <font color="#065fd4"><u>21:30</u></font> the part everyone asks about'


def to(tv, name):  # noqa: F811
    for _ in range(60):
        if tv.description["on"] == name:
            return
        tv.keys("down")
    pytest.fail(f"{name} was never reached")


def test_an_address_opens_on_a_phone_and_back_is_the_same_place(page):
    tv = page  # noqa: F811
    to(tv, "https://example.com/plans/second-try")
    was = tv.description
    tv.keys("ok")
    tv.wait(lambda: tv.description["page"] == "link")
    assert tv.description["url"] == "https://example.com/plans/second-try"
    tv.keys("down", "ok")  # nothing else there
    assert tv.description["page"] == "link"
    tv.keys("back")
    assert tv.description == was
    tv.keys("ok", "back")  # gone before the answer: it doesn't open over the cards
    tv.ticks(0.5)
    assert (tv.panel, tv.description["page"]) == ("description", "")


def test_a_channel_opens_in_the_app_and_back_plays_on(page):
    tv = page  # noqa: F811
    to(tv, "youtube.com/@quietviewer")
    at = tv.position
    tv.keys("ok")
    tv.wait(lambda: "videoId" not in tv.state["detail"])
    assert tv.control.state["page"] == "channel"
    tv.ticks(0.6)
    tv.keys("back")
    tv.wait(lambda: tv.state["detail"].get("videoId") == VIDEO)
    tv.wait(lambda: not tv.paused)
    assert tv.panel == "" and near(tv.position, at)


def test_a_video_in_the_description_plays_instead(page):
    tv = page  # noqa: F811
    for _ in range(60):
        if tv.description["at"] >= 0 and tv.description["on"] and tv.description["on"].startswith("youtube.com"):
            break
        tv.keys("down")
    tv.keys("down", "ok")
    tv.wait(lambda: tv.videoId not in ("", VIDEO))
    assert tv.panel == ""


def test_the_summary_has_a_page_too(tv):  # noqa: F811
    tv.watch().openPanel("description")
    while tv.card != 2:
        tv.keys("down")
    tv.keys("ok", "down", "ok")
    assert (tv.description["page"], tv.description["rows"], tv.description["at"]) == ("text", 1, -1)
    tv.keys("back")
    assert (tv.panel, tv.card, tv.description["page"]) == ("description", 2, "")


def test_the_curve_shows_with_the_marker_and_is_cut_at_the_chapters(tv):  # noqa: F811
    player = tv.watch()
    curve = player.findChild(type(player), "replayed")
    chapters = len(player.property("chapters").toVariant())
    assert curve.property("outline").count("M") == chapters and not curve.isVisible()
    tv.keys("right", "right")
    tv.wait(lambda: curve.property("opacity") == 1 and abs(curve.mapToItem(player, 0, 0).y() - 666 * player.height() / 1080) < 1)
    bar = curve.parentItem()
    assert bar.property("ends") == 0  # square under the curve
    tv.keys("back")
    tv.wait(lambda: not curve.isVisible())
    player.setProperty("meta", {**player.property("meta").toVariant(), "replayed": []})  # YouTube has none: the bar as ever
    tv.keys("right", "right")
    tv.wait(lambda: curve.property("opacity") == 1)
    assert not curve.isVisible() and bar.property("ends") > 0


def test_holding_speeds_up_evenly_whatever_the_length(tv):  # noqa: F811
    """The pace after two seconds has no jumps, and ends at YouTube's TV app's."""
    player = tv.watch()
    for length, full in ((14758, 1822), (7404, 1291), (1200, 240), (300, 100)):
        player.property("video").setProperty("duration", length)
        steps, last = [], 0
        for held in range(40, 6001, 40):  # six seconds of a held button, a repeat every 40 ms (the remote's)
            step = player.heldStep(held, held - last)
            if step:
                steps.append((held, step, held - last))
                last = held
        assert sum(s for t, s, _ in steps if t <= 2000) == pytest.approx(250, abs=10), length
        paces = [1000 * s / since for t, s, since in steps if t > 2000][1:]
        assert all(0 <= b - a < full * 0.03 for a, b in zip(paces, paces[1:], strict=False)), length  # no lurch
        assert paces[-1] == pytest.approx(full, rel=0.01), length
    # the button let go: slow again
    player.property("video").setProperty("duration", 3600)
    tv.keys("right", "right")
    was = player.property("scrub")
    player.setProperty("heldSince", 1.0)
    tv.keys("right")
    assert player.property("scrub") == was + 10 and player.property("heldSince") == 0
