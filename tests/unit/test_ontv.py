"""What's on this TV (couchbox.ontv): the apps' answers shaped into one kind of item, the
Continue watching row's order across apps, which apps are asked, and how each item opens."""

import json
import os

import pytest

from couchbox import home, ontv, settings
from couchbox.services import vhx

NOW = 1_800_000_000.0
SERVER = "http://jf.example:8096"


# ------------------------------------------------------------------ shaping
def test_dates_and_minutes_left():
    assert ontv.when_of("2027-01-15T10:00:00.1234567Z") == pytest.approx(1800007200.123456)
    assert ontv.when_of("2027-01-15T10:00:00") == ontv.when_of("2027-01-15T10:00:00Z")
    assert ontv.when_of("") == 0 and ontv.when_of("yesterday") == 0
    assert ontv.minutes_left(3000, 1140) == "31 min left"
    assert ontv.minutes_left(7200, 1680) == "1 h 32 min left"
    assert ontv.minutes_left(600, 600) == ""


def test_episode_labels_match_the_streaming_app():
    assert ontv.ep_label({"episode": 1, "seasonName": "Fantasy High", "seasonNumber": 4}) == "Fantasy High · E1"
    assert ontv.ep_label({"episode": 2, "seasonName": "Season 5", "seasonNumber": 5}) == "S5 · E2"
    assert ontv.ep_label({"episode": 3}) == "Episode 3"
    assert ontv.ep_label({"episode": 0, "seasonNumber": 2}) == ""


def jf_episode(**kw):
    it = {
        "Id": "ep1",
        "Type": "Episode",
        "Name": "Low Tide",
        "SeriesName": "The Long Harbor",
        "SeriesId": "s1",
        "ParentIndexNumber": 2,
        "IndexNumber": 4,
        "RunTimeTicks": 3000 * 10**7,
        "ImageTags": {"Primary": "t1"},
        "UserData": {"PlaybackPositionTicks": 1140 * 10**7, "PlayedPercentage": 38.0, "LastPlayedDate": "2027-01-15T10:00:00.0000000Z"},
    }
    it.update(kw)
    return it


def test_a_jellyfin_episode_as_an_item():
    it = ontv.jellyfin_item(jf_episode(), SERVER)
    assert it["key"] == "jellyfin:ep1" and it["app"] == "jellyfin" and it["name"] == "Jellyfin"
    assert it["title"] == "The Long Harbor" and it["subtitle"] == "S2 · E4 · Low Tide"
    assert it["progress"] == 0.38 and it["left"] == "31 min left"
    assert it["when"] == ontv.when_of("2027-01-15T10:00:00Z")
    assert it["target"] == "jellyfin:ep1" and it["desktop"] == "couchbox-jellyfin.desktop"
    assert it["art"].startswith(f"{SERVER}/Items/ep1/Images/Primary?") and "tag=t1" in it["art"] and not it["fit"]


def test_jellyfin_pictures_prefer_wide_ones():
    movie = {
        "Id": "m1",
        "Type": "Movie",
        "Name": "Paper Moons",
        "ProductionYear": 2019,
        "ImageTags": {"Primary": "p"},
        "BackdropImageTags": ["b"],
    }
    it = ontv.jellyfin_item(movie, SERVER)
    assert "/Items/m1/Images/Backdrop/0?" in it["art"] and not it["fit"] and it["subtitle"] == "2019"
    poster_only = dict(movie, BackdropImageTags=[])
    assert ontv.jellyfin_art(poster_only, SERVER) == (f"{SERVER}/Items/m1/Images/Primary?maxWidth=560&quality=85&tag=p", True)
    # an episode without a still: the show's thumb, else its poster
    ep = jf_episode(ImageTags={}, ParentThumbItemId="s1", ParentThumbImageTag="th")
    assert "/Items/s1/Images/Thumb?" in ontv.jellyfin_art(ep, SERVER)[0]
    ep = jf_episode(ImageTags={}, SeriesPrimaryImageTag="sp")
    assert ontv.jellyfin_art(ep, SERVER) == (f"{SERVER}/Items/s1/Images/Primary?maxWidth=560&quality=85&tag=sp", True)
    assert ontv.jellyfin_art({"Id": "x", "Type": "Movie"}, SERVER) == ("", False)
    # progress from the position when Jellyfin gives no percentage
    it = ontv.jellyfin_item(jf_episode(UserData={"PlaybackPositionTicks": 750 * 10**7}), SERVER)
    assert it["progress"] == 0.25 and it["when"] == 0


def vhx_video(vid, tc, dur=1800, done=False, series="Game Changer"):
    return vhx.card(
        {
            "entity": {
                "id": vid,
                "type": "video",
                "title": "Sam Says",
                "duration": {"seconds": dur},
                "metadata": {"series_name": series, "season_number": 6, "episode_number": 3},
                "thumbnail": {"source": "https://vhx.imgix.net/x/thumb.jpg"},
            },
            "entity_type": "video",
            "play_state": {"timecode": tc, "completed": done},
        }
    )


def test_continue_watching_from_dropout_keeps_what_is_started_and_not_finished():
    cards = [
        vhx_video(101, 1080),
        vhx_video(102, 1790),
        vhx_video(103, 50, done=True),
        {"kind": "series", "id": 7, "title": "Dimension 20"},
    ]
    items = ontv.watching("dropout", cards)
    assert [i["key"] for i in items] == ["dropout:101", "dropout:7"]
    a = items[0]
    assert a["title"] == "Game Changer" and a["subtitle"] == "S6 · E3 · Sam Says" and a["left"] == "12 min left"
    assert a["progress"] == 0.6 and a["target"] == "dropout:play:101" and a["position"] == 1080
    assert "w=560" in a["art"] and "h=315" in a["art"]
    assert items[1]["target"] == "dropout:series:7"


def test_twitch_live_channels_and_search_cards():
    live = {
        "kind": "video",
        "id": "live:northcliff",
        "slug": "northcliff",
        "live": True,
        "series": "Northcliff",
        "title": "Speedrun",
        "description": "Retro",
        "viewers": "4.2K viewers",
        "landscape": "https://img/live.jpg",
        "started": "2027-01-15T08:00:00Z",
    }
    vod = {"kind": "video", "id": "vod:9", "title": "Old", "live": False}
    other = dict(live, id="live:followedonce", slug="followedonce")
    # only channels watched on this TV lately: not every followed channel that happens to be live
    watched = {"northcliff": NOW - 3600, "followedonce": NOW - ontv.TWITCH_RECENT - 60}
    items = ontv.watching("twitch", [live, vod, other], watched, now=NOW)
    assert len(items) == 1
    assert ontv.watching("twitch", [live], {}, now=NOW) == []
    it = items[0]
    assert it["watched"] == NOW - 3600
    assert it["target"] == "twitch:play:live:northcliff" and it["live"] and it["viewers"] == "4.2K viewers"
    assert it["title"] == "Northcliff" and it["subtitle"] == "Speedrun" and it["when"] == ontv.when_of("2027-01-15T08:00:00Z")
    cat = ontv.stream_item("twitch", {"kind": "category", "id": "cat:Minecraft", "slug": "Minecraft", "title": "Minecraft", "poster": "p"})
    assert cat["target"] == "twitch:category:Minecraft" and cat["fit"]
    chan = ontv.stream_item(
        "twitch", {"kind": "series", "id": "northcliff", "title": "Northcliff", "description": "Offline", "square": "a"}
    )
    assert chan["target"] == "twitch:series:northcliff" and chan["art"] == "a" and chan["fit"]
    assert ontv.stream_item("nebula", {"kind": "video", "id": ""}) is None


def test_movies_and_shows_from_movies_and_tv():
    found = {
        "movies": [{"type": "movie", "id": 1, "title": "Quiet", "year": "2001", "popularity": 3, "backdrop": "", "poster": "po"}],
        "tv": [{"type": "tv", "id": 2, "title": "Loud", "year": "2010", "popularity": 9, "score": 8.1, "backdrop": "bd"}],
        "people": [{"type": "person", "id": 3}],
    }
    items = ontv.movies_items(found)
    assert [i["target"] for i in items] == ["movies:tv:2", "movies:movie:1"]
    assert items[0]["subtitle"] == "2010 · Show · ★ 8.1" and items[0]["art"] == "bd" and not items[0]["fit"]
    assert items[1]["subtitle"] == "2001 · Movie" and items[1]["fit"]
    yt = ontv.youtube_item("  lofi beats ")
    assert yt["target"] == "youtube:search:lofi beats" and yt["title"] == "Search YouTube for “lofi beats”"


# ------------------------------------------------------------------ order
def it(app, key, when=0.0, pos=None, live=False, **kw):
    out = ontv.item(app, key, key, f"{app}:play:{key}", when=when, live=live, **kw)
    if pos is not None:
        out["position"] = pos
    return out


def test_first_look_puts_undated_items_after_dated_ones_in_the_apps_order():
    seen = {}
    jf = [it("jellyfin", "j1", when=NOW - 86400)]
    d = [it("dropout", "d1", pos=100), it("dropout", "d2", pos=50)]
    ontv.place("jellyfin", jf, seen, NOW, first=True)
    ontv.place("dropout", d, seen, NOW, first=True)
    assert [x["key"] for x in ontv.merge({"jellyfin": jf, "dropout": d})] == ["jellyfin:j1", "dropout:d1", "dropout:d2"]
    assert "position" not in d[0] and seen["dropout:d1"]["pos"] == 100


def test_an_item_that_moved_on_was_just_watched():
    seen = {}
    ontv.place("dropout", [it("dropout", "d1", pos=100), it("dropout", "d2", pos=50)], seen, NOW, first=True)
    later = NOW + 3600
    d = [it("dropout", "d2", pos=900), it("dropout", "d1", pos=100), it("dropout", "d3", pos=10)]
    jf = [it("jellyfin", "j1", when=NOW + 1800)]
    ontv.place("dropout", d, seen, later, first=False)
    row = ontv.merge({"jellyfin": jf, "dropout": d})
    # d2 moved on and d3 is new (both just now, in Dropout's order); d1 sat still
    assert [x["key"] for x in row] == ["dropout:d2", "dropout:d3", "jellyfin:j1", "dropout:d1"]
    assert seen["dropout:d1"]["at"] == -0.0 and seen["dropout:d2"]["at"] == later


def test_positions_are_forgotten_after_a_month_away():
    seen = {"dropout:old": {"pos": 1, "at": 5.0, "seen": NOW - ontv.FORGET - 1}, "nebula:x": {"pos": 1, "at": 5.0, "seen": 0}}
    ontv.place("dropout", [], seen, NOW, first=False)
    assert "dropout:old" not in seen and "nebula:x" in seen


def test_merge_caps_live_channels_and_the_row():
    lives = [it("twitch", f"live:{i}", when=NOW - i, live=True) for i in range(10)]
    vids = [it("nebula", f"v{i}", when=NOW - 100 - i) for i in range(30)]
    row = ontv.merge({"twitch": lives, "nebula": vids})
    assert len(row) == ontv.MAX_ITEMS
    assert sum(1 for x in row if x["live"]) == ontv.MAX_LIVE
    assert [x["key"] for x in row[:2]] == ["twitch:live:0", "twitch:live:1"]
    # ties: the order of the apps, then each app's own order; the same item once
    tie = ontv.merge({"nebula": [it("nebula", "a", when=5)], "jellyfin": [it("jellyfin", "b", when=5), it("jellyfin", "b", when=5)]})
    assert [x["key"] for x in tie] == ["jellyfin:b", "nebula:a"]


def test_removed_cards_stay_off_until_watched_again():
    gone = ontv.remove({"jellyfin:old": NOW - ontv.REMOVED_KEEP - 1}, "jellyfin:j1", NOW)
    assert gone == {"jellyfin:j1": NOW}  # (long-removed ones forgotten)
    gone = ontv.remove(gone, "twitch:live:x", NOW)
    row = ontv.merge(
        {
            "jellyfin": [it("jellyfin", "j1", when=NOW - 50), it("jellyfin", "j2", when=NOW - 60)],
            "twitch": [it("twitch", "live:x", when=NOW + 900, live=True, watched=NOW - 10)],
        },
        gone=gone,
    )
    assert [x["key"] for x in row] == ["jellyfin:j2"]  # a new stream of x: still off, not watched here since
    # watched again after it was removed: back
    again = ontv.merge(
        {"jellyfin": [it("jellyfin", "j1", when=NOW + 60)], "twitch": [it("twitch", "live:x", when=NOW, live=True, watched=NOW + 5)]},
        gone=gone,
    )
    assert {x["key"] for x in again} == {"jellyfin:j1", "twitch:live:x"}


# ------------------------------------------------------------------ which apps
def write_home(box, ids):
    f = box / "var/lib/couchbox/home/home.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"apps": [{"app": a} for a in ids]}))


def test_only_apps_on_the_home_row_are_asked(box):
    write_home(box, ["youtube", "twitch", "nebula", "jellyfin", "settings"])
    assert ontv.sources("continue") == ["jellyfin", "nebula", "twitch", "youtube"]  # YouTube: the app's History
    write_home(box, ["youtube", "twitch", "nebula", "jellyfin", "settings"])
    assert ontv.sources("search") == ["jellyfin", "nebula", "twitch", "youtube"]
    # no home.json yet: the registry's row (Jellyfin needs its server set)
    (box / "var/lib/couchbox/home/home.json").unlink()
    settings.update({"apps.disabled": ["twitch"], "home.hidden": ["nebula"]})
    assert ontv.sources("continue") == ["dropout", "2ndtry", "youtube"]
    # left out of Continue watching (a card's "Don't show ... here"): still searched
    settings.update({"home.continue_off": ["dropout"]})
    assert ontv.sources("continue") == ["2ndtry", "youtube"]
    assert "dropout" in ontv.sources("search")


def test_home_json_names_the_rows_file_unless_turned_off(box, runner):
    data = home.row_json()
    assert data["continueWatching"] == {"file": str(box / "home/tv/.cache/couchbox-ontv/continue.json"), "off": []}
    settings.update({"home.continue": False})
    assert home.row_json()["continueWatching"] is None


# ------------------------------------------------------------------ opening
def test_targets_are_checked_before_anything_runs():
    assert ontv.split_target("dropout:play:123") == ("dropout", "play:123")
    assert ontv.split_target("nebula:play:video_episode:abc") == ("nebula", "play:video_episode:abc")
    assert ontv.split_target("twitch:category:Just Chatting") == ("twitch", "category:Just Chatting")
    assert ontv.split_target("movies:tv:1399") == ("movies", "tv:1399")
    assert ontv.split_target("jellyfin:0f3a9c2e8b7d4e10") == ("jellyfin", "0f3a9c2e8b7d4e10")
    assert ontv.split_target("youtube:video:dQw4w9WgXcQ@182") == ("youtube", "video:dQw4w9WgXcQ@182")
    assert ontv.split_target("youtube:search:tides") == ("youtube", "search:tides")
    for bad in ("youtube:video:x y", "youtube:search:", "youtube:video:dQw4w9WgXcQ@1;rm"):
        with pytest.raises(ValueError):
            ontv.split_target(bad)
    for bad in ("", "dropout", "dropout:", "spotify:play:1", "dropout:rm -rf", "movies:person:3", "jellyfin:../x", "youtube:play:x"):
        with pytest.raises(ValueError):
            ontv.split_target(bad)


def test_how_each_app_is_opened():
    cmd = ontv.launch_command("dropout", "play:123", unit="app-couchbox-dropout@t.service")
    assert cmd == [
        "systemd-run",
        "--user",
        "--quiet",
        "--collect",
        "--unit=app-couchbox-dropout@t.service",
        "--",
        "/usr/lib/couchbox/bin/couchbox-dropout",
        "--open",
        "play:123",
    ]
    assert ontv.launch_command("twitch", "play:live:x")[4].startswith("--unit=app-couchbox-twitch@ontv-")
    assert ontv.voice_request("jellyfin", "ep1") == ("/play/jellyfin", {"id": "ep1"})
    assert ontv.voice_request("youtube", "search:lofi beats") == ("/search/youtube", {"query": "lofi beats"})


def test_open_uses_the_running_app_or_starts_it(monkeypatch):
    from couchbox import appctl

    calls, ran = [], []
    monkeypatch.setattr(appctl, "running", lambda site: site == "nebula")
    monkeypatch.setattr(appctl, "call", lambda site, req, timeout=0: calls.append((site, req)))
    monkeypatch.setattr(ontv, "kwin_raise", lambda app_id: calls.append(("raise", app_id)))
    monkeypatch.setattr(ontv.subprocess, "run", lambda cmd, **kw: ran.append(cmd))
    ontv.open_target("nebula:play:v9")
    assert calls == [("nebula", {"op": "open", "target": "play:v9"}), ("raise", "couchbox-nebula")]
    ontv.open_target("dropout:series:7")
    assert ran[0][-3:] == ["/usr/lib/couchbox/bin/couchbox-dropout", "--open", "series:7"]


# ------------------------------------------------------------------ Jellyfin's sign-in
class FakeResponse:
    def __init__(self, code, body):
        self.status_code, self.body = code, body

    def json(self):
        return self.body

    def raise_for_status(self):
        import requests

        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


def test_jellyfin_keeps_the_apps_sign_in_and_sends_only_the_token(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    auth = {"server": SERVER + "/", "token": "tok", "user": "u1"}
    monkeypatch.setattr(ontv.Jellyfin, "from_app", staticmethod(lambda: auth))
    j = ontv.Jellyfin.from_tv()
    f = tmp_path / ".local/share/couchbox-ontv/jellyfin.json"
    assert json.loads(f.read_text()) == auth and oct(os.stat(f).st_mode & 0o777) == "0o600"
    assert j.server == SERVER and j.s.headers["Authorization"] == 'MediaBrowser Token="tok"'
    # Jellyfin not running: the kept copy
    monkeypatch.setattr(ontv.Jellyfin, "from_app", staticmethod(lambda: None))
    assert ontv.Jellyfin.from_tv().user == "u1"
    f.unlink()
    assert ontv.Jellyfin.from_tv() is None

    asked = []

    def get(url, params=None, timeout=None):
        asked.append(url)
        if url.endswith("/UserItems/Resume"):  # an older server
            return FakeResponse(404, {})
        return FakeResponse(200, {"Items": [jf_episode()]})

    monkeypatch.setattr(j.s, "get", get)
    assert [x["key"] for x in j.resume()] == ["jellyfin:ep1"]
    assert asked == [f"{SERVER}/UserItems/Resume", f"{SERVER}/Users/u1/Items/Resume", f"{SERVER}/Shows/NextUp"]
    monkeypatch.setattr(j.s, "get", lambda *a, **kw: FakeResponse(401, {}))
    with pytest.raises(ontv.NotSignedIn):
        j.resume()


EXPECTED_KEYS = {
    "key",
    "app",
    "name",
    "desktop",
    "title",
    "subtitle",
    "art",
    "fit",
    "progress",
    "left",
    "live",
    "viewers",
    "when",
    "target",
}


def test_jellyfin_next_up_merges_deduplicates_and_preserves_schema(monkeypatch):
    j = ontv.Jellyfin({"server": SERVER, "token": "tok", "user": "u1"})
    calls = []

    resume_items = [
        jf_episode(Id="ep4", SeriesId="s-harbor", SeriesName="The Long Harbor", ParentIndexNumber=2, IndexNumber=4, Name="Low Tide"),
        {"Id": "m1", "Type": "Movie", "Name": "Paper Moons", "ProductionYear": 2019, "UserData": {"PlaybackPositionTicks": 600 * 10**7}},
    ]
    next_up_items = [
        # Same series as in-progress Resume ep4 -> Resume must win
        {
            "Id": "ep5",
            "Type": "Episode",
            "SeriesId": "s-harbor",
            "SeriesName": "The Long Harbor",
            "ParentIndexNumber": 2,
            "IndexNumber": 5,
            "Name": "High Water",
            "UserData": {},
        },
        # Finished show with next episode ready -> included as Next up
        {
            "Id": "ep3",
            "Type": "Episode",
            "SeriesId": "s-northwind",
            "SeriesName": "Northwind Station",
            "ParentIndexNumber": 1,
            "IndexNumber": 3,
            "Name": "Signal Loss",
            "RunTimeTicks": 2700 * 10**7,
            "ImageTags": {"Primary": "t3"},
            "UserData": {"PlayedPercentage": 2.0, "PlaybackPositionTicks": 50 * 10**7},
        },
        # Duplicate of same Next Up series -> skipped
        {
            "Id": "ep4b",
            "Type": "Episode",
            "SeriesId": "s-northwind",
            "SeriesName": "Northwind Station",
            "ParentIndexNumber": 1,
            "IndexNumber": 4,
            "Name": "Afterglow",
            "UserData": {},
        },
        # Next Up episode without episode Name
        {
            "Id": "ep9",
            "Type": "Episode",
            "SeriesId": "s-beacon",
            "SeriesName": "Beacon Ridge",
            "ParentIndexNumber": 3,
            "IndexNumber": 1,
            "Name": "",
            "UserData": {},
        },
    ]

    def get(url, params=None, timeout=None):
        calls.append((url, dict(params or {})))
        if url.endswith("/UserItems/Resume"):
            return FakeResponse(200, {"Items": resume_items})
        if url.endswith("/Shows/NextUp"):
            return FakeResponse(200, {"Items": next_up_items})
        return FakeResponse(404, {})

    monkeypatch.setattr(j.s, "get", get)
    items = j.resume(limit=12)
    assert [x["key"] for x in items] == ["jellyfin:ep4", "jellyfin:m1", "jellyfin:ep3", "jellyfin:ep9"]
    next_ep = items[2]
    assert set(next_ep) == EXPECTED_KEYS
    assert next_ep["title"] == "Northwind Station"
    assert next_ep["subtitle"] == "Next up · S1 · E3 · Signal Loss"
    assert next_ep["progress"] == 0.0 and next_ep["left"] == "" and next_ep["when"] == 0.0
    assert next_ep["target"] == "jellyfin:ep3"
    assert items[3]["subtitle"] == "Next up · S3 · E1"
    nu_call = [p for u, p in calls if u.endswith("/Shows/NextUp")][0]
    assert nu_call["enableResumable"] == "false" and nu_call["userId"] == "u1"
    # limit caps combined Resume + Next Up
    assert len(j.resume(limit=3)) == 3


def test_jellyfin_next_up_degrades_cleanly_on_errors(monkeypatch):
    import requests

    j = ontv.Jellyfin({"server": SERVER, "token": "tok", "user": "u1"})
    resume_only = [jf_episode(Id="ep1", SeriesId="s1")]

    class BadJsonResponse(FakeResponse):
        def json(self):
            raise ValueError("not json")

    failures = [
        lambda: FakeResponse(404, {}),
        lambda: FakeResponse(500, {}),
        lambda: (_ for _ in ()).throw(requests.Timeout("slow")),
        lambda: (_ for _ in ()).throw(requests.ConnectionError("down")),
        lambda: BadJsonResponse(200, {}),
    ]
    for fail in failures:

        def get(url, params=None, timeout=None, _fail=fail):
            if url.endswith("/UserItems/Resume"):
                return FakeResponse(200, {"Items": resume_only})
            return _fail()

        monkeypatch.setattr(j.s, "get", get)
        assert [x["key"] for x in j.resume()] == ["jellyfin:ep1"]


def test_jellyfin_next_up_ordering_remove_and_continue_off(box):
    seen = {}
    in_prog = ontv.jellyfin_item(jf_episode(Id="ep4", SeriesId="s1"), SERVER)
    # Cold start (first=True): dated Resume item sits ahead of undated Next Up item
    nu_cold = ontv.jellyfin_item(
        {
            "Id": "ep3",
            "Type": "Episode",
            "SeriesId": "s2",
            "SeriesName": "Northwind Station",
            "ParentIndexNumber": 1,
            "IndexNumber": 3,
            "Name": "Signal Loss",
            "UserData": {},
        },
        SERVER,
        next_up=True,
    )
    ontv.place("jellyfin", [in_prog, nu_cold], seen, NOW, first=True)
    assert [x["key"] for x in ontv.merge({"jellyfin": [in_prog, nu_cold]})] == ["jellyfin:ep4", "jellyfin:ep3"]

    # Steady state (first=False): viewer finishes ep4; ep5 appears as brand-new Next Up at the front
    later = NOW + 7200
    nu_new = ontv.jellyfin_item(
        {
            "Id": "ep5",
            "Type": "Episode",
            "SeriesId": "s1",
            "SeriesName": "The Long Harbor",
            "ParentIndexNumber": 2,
            "IndexNumber": 5,
            "Name": "High Water",
            "UserData": {},
        },
        SERVER,
        next_up=True,
    )
    other_dated = it("dropout", "d1", when=NOW + 3600)
    ontv.place("jellyfin", [nu_new, dict(nu_cold, when=0.0)], seen, later, first=False)
    row = ontv.merge({"jellyfin": [nu_new, dict(nu_cold, when=0.0)], "dropout": [other_dated]})
    assert [x["key"] for x in row] == ["jellyfin:ep5", "dropout:d1", "jellyfin:ep3"]

    # Next refresh keeps ep5's discovery timestamp (doesn't keep jumping to the front)
    even_later = later + 3600
    nu_new_again = dict(nu_new, when=0.0)
    ontv.place("jellyfin", [nu_new_again], seen, even_later, first=False)
    assert nu_new_again["when"] == later

    # Remove hides Next Up ep5 across refreshes until ep5 is actually played, while ep6 still shows
    gone = ontv.remove({}, "jellyfin:ep5", even_later)
    assert ontv.merge({"jellyfin": [nu_new_again]}, gone=gone) == []
    nu_ep6 = ontv.jellyfin_item(
        {
            "Id": "ep6",
            "Type": "Episode",
            "SeriesId": "s1",
            "SeriesName": "The Long Harbor",
            "ParentIndexNumber": 2,
            "IndexNumber": 6,
            "Name": "Open Sea",
            "UserData": {},
        },
        SERVER,
        next_up=True,
    )
    ontv.place("jellyfin", [nu_ep6], seen, even_later + 60, first=False)
    assert [x["key"] for x in ontv.merge({"jellyfin": [nu_new_again, nu_ep6]}, gone=gone)] == ["jellyfin:ep6"]

    # home.continue_off suppresses Jellyfin (Resume + Next Up) while leaving Search intact
    write_home(box, ["jellyfin", "youtube"])
    settings.update({"home.continue_off": ["jellyfin"]})
    assert "jellyfin" not in ontv.sources("continue")
    assert "jellyfin" in ontv.sources("search")


def test_demo_items_open_like_real_ones():
    for x in ontv.demo_continue(NOW) + [y for s in ontv.SEARCH_APPS for y in ontv.demo_search(s, "harbor")]:
        assert ontv.split_target(x["target"])[0] == x["app"]


def test_clients_are_made_again_only_for_a_new_sign_in(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    made = []

    class Fake:
        def __init__(self, site):
            made.append(site)

    monkeypatch.setattr(vhx, "Vhx", Fake)
    c = ontv.Clients()
    a = c.get("dropout")
    f = tmp_path / ".local/share/couchbox-dropout/session.json"
    f.parent.mkdir(parents=True)
    f.write_text("{}")  # the client saved a refreshed token while in use
    c.done("dropout")
    assert c.get("dropout") is a
    os.utime(f, (1, 1))  # the app signed in again
    assert c.get("dropout") is not a and made == ["dropout", "dropout"]


def test_youtube_beta_continues_the_part_watched_videos_of_its_history():
    from couchbox.services import youtube

    items = ontv.youtube_continue(youtube.Demo("demo1:").browse("FEhistory"))
    assert [i["key"] for i in items] == ["youtube:demo0000006", "youtube:demo0000010"]
    it = items[0]
    assert it["app"] == "youtube" and it["desktop"] == "couchbox-yt.desktop" and it["progress"] == 0.35
    secs = ontv.length("46:18")
    assert it["target"] == f"youtube:video:demo0000006@{int(secs * 0.35) - 3}"  # where it was left
    assert ontv.split_target(it["target"])[0] == "youtube"


def test_youtube_beta_opens_in_the_running_app_or_starts_it(monkeypatch):
    from couchbox import appctl

    calls, ran = [], []
    monkeypatch.setattr(appctl, "running", lambda site: site == "yt" and not ran)
    monkeypatch.setattr(appctl, "call", lambda site, req, timeout=0: calls.append((site, req)))
    monkeypatch.setattr(ontv, "kwin_raise", lambda app_id: calls.append(("raise", app_id)))
    ontv.open_target("youtube:video:dQw4w9WgXcQ@182")
    assert calls == [("yt", {"op": "open", "target": "video:dQw4w9WgXcQ@182"}), ("raise", "couchbox-yt")]
    monkeypatch.setattr(appctl, "running", lambda site: False)
    monkeypatch.setattr(ontv.subprocess, "run", lambda cmd, **kw: ran.append(cmd))
    ontv.open_target("youtube:video:dQw4w9WgXcQ@182")
    assert ran[0][-3:] == ["/usr/lib/couchbox/bin/couchbox-yt", "--open", "video:dQw4w9WgXcQ@182"]
    assert ran[0][4].startswith("--unit=app-couchbox-yt@ontv-")


def test_youtube_beta_needs_a_signed_in_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(ontv.NotSignedIn):
        ontv.fetch_continue("youtube", ontv.Clients())
