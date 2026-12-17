"""Catch up is local to one YouTube viewer, with an explicit baseline and bounded, verified reads."""

import base64
import copy

import pytest

from couchbox.services import youtube as yt
from couchbox.services import ytcatchup as catch

CID = "UC" + "a" * 22
OTHER = "UC" + "b" * 22
PARAMS = base64.urlsafe_b64encode(b"\x12\x18" + CID.encode()).decode().rstrip("=")
TAB = {"id": "FEsubscriptions", "channelId": CID, "params": PARAMS, "title": "Orbit"}
PROFILE = {"id": "test:", "account": "test"}


def tile(vid, kind="video"):
    overlay = {"style": "LIVE", "text": {"simpleText": "LIVE"}} if kind == "live" else {"text": {"simpleText": "4:13"}}
    return {
        "tileRenderer": {
            "contentType": "TILE_CONTENT_TYPE_VIDEO",
            "onSelectCommand": {"watchEndpoint": {"videoId": vid}},
            "header": {"tileHeaderRenderer": {"thumbnailOverlays": [{"thumbnailOverlayTimeStatusRenderer": overlay}]}},
            "metadata": {"tileMetadataRenderer": {"title": {"simpleText": vid}}},
        }
    }


def grid(ids, more="", continued=False):
    items = [tile(*i) if isinstance(i, tuple) else tile(i) for i in ids]
    g = {"items": items, "continuations": [{"nextContinuationData": {"continuation": more}}] if more else []}
    if continued:
        return {"continuationContents": {"gridContinuation": g}}
    g["header"] = {"gridHeaderRenderer": {"title": {"simpleText": "Latest uploads"}}}
    return {"contents": {"tvBrowseRenderer": {"content": {"tvSurfaceContentRenderer": {"content": {"gridRenderer": g}}}}}}


def rail():
    def tab(name, params=""):
        return {
            "tabRenderer": {
                "title": {"simpleText": name},
                "thumbnail": {"thumbnails": [{"url": "https://example.test/t.png"}]},
                "endpoint": {"browseEndpoint": {"browseId": "FEsubscriptions", "params": params}},
            }
        }

    return {
        "contents": {
            "tvSecondaryNavRenderer": {"sections": [{"tvSecondaryNavSectionRenderer": {"tabs": [tab("All"), tab("Orbit", PARAMS)]}}]}
        }
    }


class Source:
    def __init__(self, *pages):
        self.pages = list(pages)
        self.calls = []

    def call(self, ep, body, cache, profile):
        assert ep == "browse" and cache is False and profile is PROFILE
        self.calls.append(body)
        return rail() if body == {"browseId": "FEsubscriptions"} else self.pages.pop(0)


def refresh(store, *pages):
    scanned = store.scan(Source(*pages), PROFILE)
    return store.act(PROFILE, {"action": "apply", **scanned})


def test_subscription_identity_and_safe_feed_shapes():
    channels = yt.parse_subscriptions(rail())["channels"]
    assert channels[0]["all"] and not channels[0]["channelId"]
    assert (channels[1]["id"], channels[1]["params"], channels[1]["channelId"]) == ("FEsubscriptions", PARAMS, CID)
    assert yt.subscription_owner({"browseId": CID}) == CID
    incidental = base64.urlsafe_b64encode(("tracking=" + CID).encode()).decode()
    assert not yt.subscription_owner({"browseId": "FEsubscriptions", "params": incidental})
    for params in ("@@bad", "Orbit", base64.urlsafe_b64encode((CID + " " + OTHER).encode()).decode()):
        assert not yt.subscription_owner({"browseId": "FEsubscriptions", "params": params})
    with pytest.raises(catch.Incomplete):
        catch.read_feed(Source(grid(["external"])), PROFILE, dict(TAB, id=CID), None)
    with pytest.raises(catch.Incomplete):
        catch.read_feed(Source({"contents": {"surprise": [tile("x")]}}), PROFILE, TAB, None)
    unlabeled = grid(["video"])
    del unlabeled["contents"]["tvBrowseRenderer"]["content"]["tvSurfaceContentRenderer"]["content"]["gridRenderer"]["header"]
    with pytest.raises(catch.Incomplete):
        catch.read_feed(Source(unlabeled), PROFILE, TAB, None)


def test_seed_return_repeat_dismissal_and_profile_boundaries(tmp_path):
    store = catch.CatchUp(tmp_path)
    assert not refresh(store)["items"]
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    first = refresh(store, grid(["old", ("already-live", "live")]))
    assert [(it["id"], it["type"], it["new"]) for it in first["items"]] == [("already-live", "live", False)]
    assert not first["guide"] and not store.view("test:brand")["items"]
    store = catch.CatchUp(tmp_path)
    assert not store.view(PROFILE["id"])["items"]  # A restart alone cannot confirm the stream is still live.
    assert not store.view("guest")["items"]
    again = refresh(store, grid([("already-live", "live"), "old"]))
    assert [(it["id"], it["new"]) for it in again["items"]] == [("already-live", False)]
    source = Source(grid([("broadcast", "live"), "upload"], more="more"), grid(["old"], continued=True))
    scan = store.scan(source, PROFILE)
    assert source.calls[-1] == {"continuation": "more"}
    assert store.view(PROFILE["id"])["items"] == again["items"]  # leaving without presenting cannot apply a scan
    added = store.act(PROFILE, {"action": "apply", **scan})
    assert [(i["id"], i["new"]) for i in added["items"]] == [("broadcast", True), ("upload", True)]
    assert not added["guide"]
    for _ in range(3):
        r = refresh(store, grid([("broadcast", "live"), "upload", "upload", "old"]))
        assert len(r["items"]) == 2
    store.act(PROFILE, {"action": "guide", "on": True})
    r = store.act(PROFILE, {"action": "ack", "ids": ["upload"]})
    assert [x["id"] for x in r["items"] if x["new"]] == ["broadcast"]
    r = store.act(PROFILE, {"action": "guide", "on": False})
    assert len(r["items"]) == 2 and not any(x["new"] for x in r["items"])
    store.act(PROFILE, {"action": "hide", "ids": ["broadcast"]})
    store = catch.CatchUp(tmp_path)
    assert not store.view(PROFILE["id"])["ready"]
    assert not store.act({"id": "test:brand"}, {})["chosen"]
    r = refresh(store, grid(["broadcast", "upload", "old"]))
    assert [i["id"] for i in r["items"]] == ["upload"]
    scan = store.scan(Source(grid(["another", "upload", "old"])), PROFILE)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": False})
    assert not store.act(PROFILE, {"action": "apply", **scan})["items"]
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    assert not refresh(store, grid(["another", "upload", "old"]))["items"]
    store.remove_account("test")
    assert not catch.CatchUp(tmp_path).view("test:")["chosen"]


def test_gap_failure_preserves_uploads_and_head_but_never_exposes_stale_live(tmp_path, monkeypatch):
    clock = [1000]
    monkeypatch.setattr(catch.time, "time", lambda: clock[0])
    store = catch.CatchUp(tmp_path)
    refresh(store)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    refresh(store, grid(["a"]))
    r = refresh(store, grid(["b", ("a", "live")]))
    assert {x["id"] for x in r["items"]} == {"a", "b"}
    clock[0] += catch.LIVE_SECONDS + 1
    assert [x["id"] for x in store.view("test:")["items"]] == ["b"]
    gap = refresh(store, grid(["x"], "loop"), grid(["y"], "loop", continued=True))
    assert not gap["ready"] and gap["unavailable"] == ["Orbit"]
    assert [x["id"] for x in gap["items"]] == ["b"]
    assert {x["id"] for x in refresh(store, grid(["c", "b", "a"]))["items"]} == {"b", "c"}
    scan = store.scan(Source(grid(["late", "c"])), PROFILE)
    store.reset()
    assert not store.act(PROFILE, {"action": "apply", **scan})["ready"]
    assert "late" not in {x["id"] for x in store.view("test:")["items"]}


def test_old_scan_cannot_publish_after_account_brand_account_switch(tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    store = catch.CatchUp(tmp_path)
    refresh(store)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    refresh(store, grid(["known"]))
    started, resume = threading.Event(), threading.Event()

    class Delayed(Source):
        def call(self, ep, body, cache, profile):
            if body.get("params"):
                started.set()
                assert resume.wait(3)
            return super().call(ep, body, cache, profile)

    with ThreadPoolExecutor(1) as pool:
        old = pool.submit(store.scan, Delayed(grid(["wrong-visit", "known"])), PROFILE)
        assert started.wait(3)
        store.reset()  # A -> its brand -> A while A's first network request is in flight
        assert not store.act({"id": "test:brand"}, {})["items"]
        store.reset()
        current = refresh(store, grid(["current-visit", "known"]))
        resume.set()
        assert old.result() == {}
    assert [it["id"] for it in current["items"]] == ["current-visit"]
    assert store.act(PROFILE, {"action": "read"})["items"] == current["items"]


def test_reordered_or_ranked_feed_is_unavailable(tmp_path):
    store = catch.CatchUp(tmp_path)
    refresh(store)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    refresh(store, grid(["first", "second"]))
    reordered = refresh(store, grid(["false-new", "second", "first"]))
    assert reordered["unavailable"] and not reordered["items"]
    ranked = grid(["false-new", "first"])
    ranked["contents"]["tvBrowseRenderer"]["content"]["tvSurfaceContentRenderer"]["content"]["gridRenderer"]["header"] = {
        "gridHeaderRenderer": {"title": {"simpleText": "Most relevant"}}
    }
    assert not refresh(store, ranked)["ready"]
    assert [it["id"] for it in refresh(store, grid(["actual-new", "first", "second"]))["items"]] == ["actual-new"]


def test_live_only_first_page_needs_an_upload_anchor_or_the_end(tmp_path):
    store = catch.CatchUp(tmp_path)
    refresh(store)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    first = grid([("pinned", "live")], "next-page")
    result = refresh(store, first, grid(["history"], continued=True))
    assert result["ready"] and [(v["id"], v["new"]) for v in result["items"]] == [("pinned", False)]
    result = refresh(store, first, grid(["new", "history", "older"], continued=True))
    assert {v["id"]: v["new"] for v in result["items"]} == {"pinned": False, "new": True}
    result = refresh(store, grid(["gap1"], "p2"), grid(["gap2"], "p3", True), grid(["gap3"], "p4", True))
    assert not result["ready"] and [v["id"] for v in result["items"]] == ["new"]

    class Unreadable(Source):
        def call(self, ep, body, cache, profile):
            return {"contents": {}}

    with pytest.raises(yt.YouTubeError):
        store.scan(Unreadable(), PROFILE)


def test_seeded_live_is_hidden_after_unavailable_index_and_dismissal(tmp_path, monkeypatch):
    clock = [1000]
    monkeypatch.setattr(catch.time, "time", lambda: clock[0])
    store = catch.CatchUp(tmp_path)
    refresh(store)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    first = grid([("already-live", "live"), "existing"])
    assert [(c["id"], c["new"]) for c in refresh(store, first)["items"]] == [("already-live", False)]

    clock[0] += catch.LIVE_SECONDS + 1
    assert not store.view(PROFILE["id"])["items"]
    confirmed = refresh(store, first)
    assert [(c["id"], c["new"]) for c in confirmed["items"]] == [("already-live", False)]

    class DeniedIndex(Source):
        def call(self, ep, body, cache, profile):
            raise yt.YouTubeError("Unavailable", 403)

    with pytest.raises(yt.YouTubeError):
        store.scan(DeniedIndex(), PROFILE)
    assert not store.view(PROFILE["id"])["items"] and not store.view(PROFILE["id"])["ready"]
    assert [c["id"] for c in refresh(store, first)["items"]] == ["already-live"]
    store.act(PROFILE, {"action": "hide", "ids": ["already-live"]})
    restarted = catch.CatchUp(tmp_path)
    for page in (first, grid(["already-live", "existing"])):
        assert refresh(restarted, page)["items"] == []


def test_conflicting_owner_missing_feed_and_current_live_becomes_replay(tmp_path):
    src = grid(["foreign"])
    row = src["contents"]["tvBrowseRenderer"]["content"]["tvSurfaceContentRenderer"]["content"]["gridRenderer"]["items"][0]
    row["tileRenderer"]["onLongPressCommand"] = {
        "showMenuCommand": {
            "menu": {
                "menuRenderer": {"items": [{"menuNavigationItemRenderer": {"navigationEndpoint": {"browseEndpoint": {"browseId": OTHER}}}}]}
            }
        }
    }
    with pytest.raises(catch.Incomplete):
        catch.read_feed(Source(src), PROFILE, TAB, None)
    card_grid = src["contents"]["tvBrowseRenderer"]["content"]["tvSurfaceContentRenderer"]["content"]["gridRenderer"]
    card_grid["items"] = [
        {
            "videoRenderer": {
                "videoId": "foreign",
                "title": {"simpleText": "Upload"},
                "lengthText": {"simpleText": "4:13"},
                "shortBylineText": {"runs": [{"text": "Orbit", "navigationEndpoint": {"browseEndpoint": {"browseId": OTHER}}}]},
            }
        }
    ]
    assert not yt.parse_any(card_grid["items"][0]).get("channelId")
    with pytest.raises(catch.Incomplete):
        catch.read_feed(Source(src), PROFILE, TAB, None)

    store = catch.CatchUp(tmp_path)
    refresh(store)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    scheduled = grid(["stream", "old"])
    scheduled["contents"]["tvBrowseRenderer"]["content"]["tvSurfaceContentRenderer"]["content"]["gridRenderer"]["items"][0]["tileRenderer"][
        "upcomingEventData"
    ] = {}
    assert not refresh(store, scheduled)["items"]
    live = refresh(store, grid([("stream", "live"), "old"]))
    assert [(x["id"], x["type"]) for x in live["items"]] == [("stream", "live")]
    replay = refresh(store, grid(["stream", "old"]))
    assert not replay["items"]
    assert not refresh(store, grid(["stream", "old"]))["items"]

    class Inaccessible(Source):
        def call(self, ep, body, cache, profile):
            if body.get("params"):
                raise yt.YouTubeError("Unavailable", 403)
            return super().call(ep, body, cache, profile)

    refresh(store, grid(["kept", "stream", "old"]))
    denied = store.scan(Inaccessible(), PROFILE)
    result = store.act(PROFILE, {"action": "apply", **denied})
    assert result["unavailable"] == ["Orbit"] and not result["ready"]
    assert [v["id"] for v in result["items"]] == ["kept"]
    assert [v["id"] for v in refresh(store, grid(["after", "kept", "old"]))["items"]] == ["after", "kept"]


def test_two_same_name_subscriptions_are_separate_and_missing_tab_is_not_replaced(tmp_path):
    other_params = base64.urlsafe_b64encode(b"\x12\x18" + OTHER.encode()).decode().rstrip("=")

    class TwoChannels(Source):
        def call(self, ep, body, cache, profile):
            if body == {"browseId": "FEsubscriptions"}:
                r = super().call(ep, body, cache, profile)
                tabs = r["contents"]["tvSecondaryNavRenderer"]["sections"][0]["tvSecondaryNavSectionRenderer"]["tabs"]
                tabs.append(
                    {
                        "tabRenderer": {
                            "title": {"simpleText": "Orbit"},
                            "thumbnail": tabs[1]["tabRenderer"]["thumbnail"],
                            "endpoint": {"browseEndpoint": {"browseId": "FEsubscriptions", "params": other_params}},
                        }
                    }
                )
                return r
            return super().call(ep, body, cache, profile)

    store = catch.CatchUp(tmp_path)

    def scan(source):
        stage = store.scan(source, PROFILE)
        return store.act(PROFILE, {"action": "apply", **stage})

    scan(TwoChannels())
    for cid in (CID, OTHER):
        store.act(PROFILE, {"action": "choose", "on": True, "channel": cid})
    baseline = TwoChannels(grid(["a"]), grid(["b"]))
    assert not scan(baseline)["items"]
    assert [b["params"] for b in baseline.calls if "params" in b] == [PARAMS, other_params]
    additions = scan(TwoChannels(grid(["a2", "a"]), grid(["b2", "b"])))
    assert {(v["id"], v["channelId"]) for v in additions["items"]} == {("a2", CID), ("b2", OTHER)}
    missing = scan(Source(grid(["a2", "a"])))
    assert missing["unavailable"] == ["Orbit"] and not missing["ready"]
    assert set(missing["chosen"]) == {CID, OTHER}
    store.act(PROFILE, {"action": "guide", "on": True})
    store.act(PROFILE, {"action": "choose", "channel": OTHER, "on": False})
    scan(TwoChannels(grid(["a2", "a"])))
    store.act(PROFILE, {"action": "choose", "channel": OTHER, "on": True})
    seed_source = TwoChannels(grid([("stream", "live"), "existing-upload"]))
    staged = store.scan(seed_source, PROFILE, seed=OTHER)
    seeded = store.act(PROFILE, {"action": "apply", **staged})
    assert seeded["guide"] and seeded["ready"]
    assert {(c["channelId"], c["id"], c["new"]) for c in seeded["items"]} == {(CID, "a2", True), (OTHER, "stream", False)}
    refreshed = scan(TwoChannels(grid(["a2", "a"]), grid(["stream", "existing-upload"])))
    assert [(v["id"], v["new"]) for v in refreshed["items"]] == [("a2", True)]


def byline(row, channel):
    """A card credited to `channel` (a collaboration credits its partner first)."""
    row["tileRenderer"]["onLongPressCommand"] = {
        "showMenuCommand": {
            "menu": {
                "menuRenderer": {
                    "items": [{"menuNavigationItemRenderer": {"navigationEndpoint": {"browseEndpoint": {"browseId": channel}}}}]
                }
            }
        }
    }
    return row


def shelves(rows, more="", continued=False, shorts=()):
    """The TV's own one-channel Subscriptions answer, as YouTube sends it: an "All" tab naming no
    channel, untitled rows of three newest first, a Shorts row after the first, and a token for older rows."""

    def shelf(ids, title=""):
        head = {"headerRenderer": {"shelfHeaderRenderer": {"title": {"simpleText": title}}}} if title else {}
        items = [tile(*i) if isinstance(i, tuple) else i if isinstance(i, dict) else tile(i) for i in ids]
        return {"shelfRenderer": {**head, "content": {"horizontalListRenderer": {"items": items}}}}

    contents = [shelf(r) for r in rows]
    if shorts:
        reels = [tile(s) for s in shorts]
        for reel in reels:
            reel["tileRenderer"]["contentType"] = "TILE_CONTENT_TYPE_SHORTS"
        contents.insert(1, shelf(reels, "Shorts"))
    section = {"contents": contents, "continuations": [{"nextContinuationData": {"continuation": more}}] if more else []}
    if continued:
        return {"continuationContents": {"sectionListContinuation": section}}
    tabs = [
        {
            "tabRenderer": {
                "title": {"simpleText": "All"},
                "selected": True,
                "endpoint": {"browseEndpoint": {"browseId": "FEsubscriptions"}},
                "content": {"tvSurfaceContentRenderer": {"content": {"sectionListRenderer": section}}},
            }
        },
        {"tabRenderer": {"title": {"simpleText": "A-Z"}, "unselectable": True}},
    ]
    nav = {"sections": [{"tvSecondaryNavSectionRenderer": {"tabs": tabs}}]}
    return {"contents": {"tvBrowseRenderer": {"content": {"tvSecondaryNavRenderer": nav}}}}


def test_youtubes_own_channel_view_seeds_quietly_and_finds_later_uploads(tmp_path):
    store = catch.CatchUp(tmp_path)
    refresh(store)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    collab = byline(tile("collab"), OTHER)
    first = refresh(store, shelves([["v3", "v2", collab], ["v1", ("streaming", "live"), "v0"]], more="older", shorts=["s1"]))
    assert first["ready"] and [(it["id"], it["new"]) for it in first["items"]] == [("streaming", False)]
    head = store.data[PROFILE["id"]]["channels"][CID]["head"]
    assert [v for v, kind in head.items() if kind == "video"] == ["v3", "v2", "collab", "v1", "v0"]
    later = refresh(store, shelves([["new", "v3", "v2"], [collab, "v1", "v0"]], more="older", shorts=["s2", "s1"]))
    assert [(it["id"], it["new"]) for it in later["items"]] == [("new", True)]

    # More new uploads than the first page: the older rows' page finds the previous head.
    source = Source(shelves([["n4", "n3", "n2"]], more="page2"), shelves([["n1", "new", "v3"]], continued=True))
    scan = store.scan(source, PROFILE)
    assert source.calls[-1] == {"continuation": "page2"}
    paged = store.act(PROFILE, {"action": "apply", **scan})
    assert {it["id"] for it in paged["items"] if it["new"]} == {"n4", "n3", "n2", "n1", "new"}


def test_a_channel_with_no_videos_yet_is_checked_not_unavailable(tmp_path):
    """YouTube answers a channel that has never uploaded with an empty list (seen on a real account)."""
    empty = shelves([])
    tab = empty["contents"]["tvBrowseRenderer"]["content"]["tvSecondaryNavRenderer"]["sections"][0]["tvSecondaryNavSectionRenderer"][
        "tabs"
    ][0]
    tab["tabRenderer"]["content"]["tvSurfaceContentRenderer"]["content"]["sectionListRenderer"] = {}
    store = catch.CatchUp(tmp_path)
    refresh(store)
    store.act(PROFILE, {"action": "choose", "channel": CID, "on": True})
    first = refresh(store, copy.deepcopy(empty))
    assert first["ready"] and not first["unavailable"] and first["items"] == []
    later = refresh(store, shelves([["v1"]]))
    assert [(it["id"], it["new"]) for it in later["items"]] == [("v1", True)]
    # Once the channel has videos, an empty answer is a gap: it says so and keeps what was new.
    gap = refresh(store, copy.deepcopy(empty))
    assert gap["unavailable"] and [it["id"] for it in gap["items"]] == ["v1"]


def test_an_answer_listing_channels_ignored_the_channel_filter(tmp_path):
    whole = shelves([["v3", "v2", "v1"]])
    whole["contents"]["tvBrowseRenderer"]["content"]["tvSecondaryNavRenderer"]["sections"][0]["tvSecondaryNavSectionRenderer"][
        "tabs"
    ].append(rail()["contents"]["tvSecondaryNavRenderer"]["sections"][0]["tvSecondaryNavSectionRenderer"]["tabs"][1])
    with pytest.raises(catch.Incomplete):
        catch.read_feed(Source(whole), PROFILE, TAB, None)
    with pytest.raises(catch.Incomplete):  # not this channel's own tab
        catch.read_feed(Source(shelves([["v1"]])), PROFILE, dict(TAB, params=""), None)
    odd = shelves([["v1"]])
    tab = odd["contents"]["tvBrowseRenderer"]["content"]["tvSecondaryNavRenderer"]["sections"][0]["tvSecondaryNavSectionRenderer"]["tabs"][
        0
    ]
    tab["tabRenderer"]["content"]["tvSurfaceContentRenderer"]["content"]["sectionListRenderer"]["contents"].append({"messageRenderer": {}})
    with pytest.raises(catch.Incomplete):
        catch.read_feed(Source(odd), PROFILE, TAB, None)
