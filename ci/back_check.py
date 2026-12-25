#!/usr/bin/env python3
"""The remote's Back key (Escape) in every app, off screen with made-up data.

Each case opens a page, presses its keys, and is shot twice: as is, and with Back pressed
after. Back must change what's on screen ("moves": up a level, out of an overlay) or close
the app ("quits"), never do nothing.

  python3 ci/back_check.py [OUT]     (ci/screenshots.sh runs it, after its shots)
"""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

ROUTE = 'to:{"place":{"name":"Ferry Building","lat":37.7955,"lon":-122.3937}}'

YT_SETTINGS = "right,right,right,right,right,right,right,right,ok"

# name, app, arguments, keys before Back, what Back must do
CASES = [
    ("movies-title", "couchbox-movies", ["--open", "movie:101"], "", "moves"),
    ("movies-title-cast", "couchbox-movies", ["--open", "movie:101"], "down", "moves"),
    ("movies-person-from-title", "couchbox-movies", ["--open", "movie:101"], "down,ok", "moves"),
    ("movies-person", "couchbox-movies", ["--open", "person:303"], "", "moves"),
    ("movies-season", "couchbox-movies", ["--open", "season:201:1"], "", "moves"),
    ("movies-search", "couchbox-movies", ["--open", "search:harbor"], "", "moves"),
    ("movies-top", "couchbox-movies", ["--open", "top:movie"], "", "moves"),
    ("movies-home", "couchbox-movies", [], "", "quits"),
    ("weather-week", "couchbox-weather", ["--open", "week"], "down,down", "moves"),
    ("weather-day", "couchbox-weather", ["--open", "day:tomorrow"], "", "moves"),
    ("weather-alerts", "couchbox-weather", ["--open", "alerts"], "", "moves"),
    ("weather-radar", "couchbox-weather", ["--open", "radar"], "", "moves"),
    ("weather-today", "couchbox-weather", [], "", "quits"),
    ("search-keyboard", "couchbox-search", [], "ok", "moves"),
    ("search-results", "couchbox-search", ["--open", "search:eiffel tower height"], "", "moves"),
    ("search-toolbar", "couchbox-search", ["--open", "search:eiffel tower height"], "up,up", "moves"),
    ("search-on-this-tv", "couchbox-search", ["--open", "search:eiffel tower height"], "up,right", "moves"),
    ("search-reader", "couchbox-search", ["--open", "reader"], "", "moves"),
    ("search-summary", "couchbox-search", ["--open", "summary"], "", "moves"),
    ("search-start", "couchbox-search", [], "", "quits"),
    ("spotify-search", "couchbox-spotify", ["--open", "search:midnight"], "down", "moves"),
    ("spotify-library", "couchbox-spotify", ["--open", "library"], "", "moves"),
    ("spotify-album", "couchbox-spotify", ["--open", "album:al0"], "", "moves"),
    ("spotify-artist", "couchbox-spotify", ["--open", "artist:ar1"], "down", "moves"),
    ("spotify-now", "couchbox-spotify", ["--open", "now"], "", "moves"),
    ("spotify-menu", "couchbox-spotify", ["--open", "menu"], "", "moves"),
    ("spotify-picker", "couchbox-spotify", ["--open", "picker"], "", "moves"),
    ("spotify-home", "couchbox-spotify", [], "", "quits"),
    ("maps-place-actions", "couchbox-maps", [], "right,ok", "moves"),
    ("maps-search", "couchbox-maps", ["--open", "search:ferry"], "", "moves"),
    ("maps-directions", "couchbox-maps", ["--open", ROUTE], "", "moves"),
    ("maps-directions-steps", "couchbox-maps", ["--open", ROUTE], "down,down,down,down", "moves"),
    ("maps-directions-map", "couchbox-maps", ["--open", ROUTE], "right,ok,up", "moves"),
    ("maps-places", "couchbox-maps", [], "", "quits"),
    ("frigate-camera", "couchbox-frigate", [], "down,ok", "moves"),
    ("frigate-camera-strip", "couchbox-frigate", [], "down,ok,down", "moves"),
    ("frigate-review", "couchbox-frigate", ["--open", "review"], "", "moves"),
    ("frigate-recording", "couchbox-frigate", ["--open", "review"], "right,ok", "moves"),
    ("frigate-timeline", "couchbox-frigate", ["--open", "timeline"], "", "moves"),
    ("frigate-timeline-camera", "couchbox-frigate", ["--open", "timeline:driveway"], "", "moves"),
    ("frigate-popups", "couchbox-frigate", ["--open", "popups"], "", "moves"),
    ("frigate-popups-rows", "couchbox-frigate", ["--open", "popups"], "down,down,down,down,down", "moves"),
    ("frigate-live", "couchbox-frigate", [], "", "quits"),
    ("immich-viewer-hud", "couchbox-immich", ["--open", "viewer"], "", "moves"),
    ("immich-viewer-exit", "couchbox-immich", ["--open", "viewer"], "back", "moves"),
    ("immich-memory-detail", "couchbox-immich", ["--open", "memory:demo-mem-1"], "", "moves"),
    ("immich-memory-to-viewer-back", "couchbox-immich", ["--open", "memory:demo-mem-1"], "right,ok,back", "moves"),
    ("immich-recent", "couchbox-immich", ["--open", "recent"], "", "moves"),
    ("immich-recent-to-viewer-back", "couchbox-immich", ["--open", "recent"], "down,right,ok,back", "moves"),
    ("immich-memories", "couchbox-immich", [], "", "quits"),
    ("immich-signin", "couchbox-immich", ["--signin"], "", "quits"),
    ("settings-page", "couchbox-settings", ["--page", "network", "--in"], "", "moves"),
    ("settings-access", "couchbox-settings", ["--page", "access", "--in"], "", "moves"),
    ("settings-menu", "couchbox-settings", [], "", "quits"),
    ("settings-dialog", "couchbox-settings", ["--page", "time", "--in"], "ok", "moves"),
    ("setup-step", "couchbox-setup", ["--step", "3"], "", "moves"),
    ("home-continue", "couchbox-ontv", [], "down,right", "moves"),
    ("home-header", "couchbox-ontv", [], "up,right,right", "moves"),
    ("home-tilemenu", "couchbox-ontv", [], "right,right,menu", "moves"),
    ("home-move", "couchbox-ontv", [], "right,right,menu,ok,right", "moves"),
    ("yt-home", "couchbox-yt", [], "", "moves"),
    ("yt-guide", "couchbox-yt", [], "left", "quits"),
    ("yt-guide-tab", "couchbox-yt", [], "left,down,down,down,down,down,down", "moves"),
    ("yt-tab", "couchbox-yt", ["--open", "gaming"], "", "moves"),
    ("yt-search-keys", "couchbox-yt", ["--open", "typing:sky"], "", "moves"),
    ("yt-results", "couchbox-yt", ["--open", "search:sky"], "", "moves"),
    ("yt-channel", "couchbox-yt", ["--open", "channel:UCdemo0000000000000orbit"], "", "moves"),
    ("yt-channel-from-results", "couchbox-yt", ["--open", "search:sky"], "right,ok", "moves"),
    ("yt-player", "couchbox-yt", ["--open", "video:demo0000003"], "", "moves"),
    ("yt-player-related", "couchbox-yt", ["--open", "video:demo0000003"], "down", "moves"),
    ("yt-player-from-home", "couchbox-yt", [], "ok", "moves"),
    ("yt-settings", "couchbox-yt", ["--open", "settings"], "", "moves"),
    ("yt-profiles-start", "couchbox-yt", ["--profile", "pick"], "", "quits"),
    ("yt-profiles-menu", "couchbox-yt", ["--profile", "pick"], "down,ok", "moves"),
    ("yt-profiles-from-guide", "couchbox-yt", ["--open", "profiles"], "", "moves"),
    ("yt-signin", "couchbox-yt", ["--open", "signin"], "", "moves"),
    ("yt-subscriptions", "couchbox-yt", ["--open", "subscriptions"], "", "moves"),
    ("yt-subscriptions-feed", "couchbox-yt", ["--open", "subscriptions"], "right", "moves"),
    ("yt-library", "couchbox-yt", ["--open", "library"], "", "moves"),
    ("yt-library-list", "couchbox-yt", ["--open", "library"], "ok", "moves"),
    ("yt-player-panel", "couchbox-yt", ["--open", "video:demo0000006"], "left,left,left,left,ok", "moves"),
    ("yt-shorts", "couchbox-yt", ["--open", "shorts:"], "", "moves"),
    ("yt-shorts-side", "couchbox-yt", ["--open", "shorts:"], "right", "moves"),
    ("yt-shorts-comments", "couchbox-yt", ["--open", "shorts:"], "right,down,right,right,ok", "moves"),
    ("yt-player-chapters", "couchbox-yt", ["--open", "video:demo0000003"], "up,right,up", "moves"),
    ("yt-player-description", "couchbox-yt", ["--open", "video:demo0000003"], "left,left,left,ok", "moves"),
    ("yt-player-comments", "couchbox-yt", ["--open", "video:demo0000003"], "left,left,left,ok,down,down,down,down,ok", "moves"),
    ("yt-player-quality", "couchbox-yt", ["--open", "video:demo0000003"], YT_SETTINGS + ",ok", "moves"),
    (
        "yt-player-caption-style",
        "couchbox-yt",
        ["--open", "video:demo0000003"],
        YT_SETTINGS + ",down,down,ok,up,up,ok",
        "moves",
    ),
    ("yt-player-end", "couchbox-yt", ["--open", "video:demo0000003@3598"], "wait:3", "moves"),  # (Back on Up next: after the end)
    ("yt-card-menu", "couchbox-yt", [], "menu", "moves"),
    ("yt-player-scrub", "couchbox-yt", ["--open", "video:demo0000003@1500"], "back,right,right", "moves"),
    ("yt-results-cluster", "couchbox-yt", ["--open", "search:sky"], "down,down,right", "moves"),
    ("yt-search-landing", "couchbox-yt", [], "left,up,ok,down,down,down", "moves"),
    ("yt-player-description-back", "couchbox-yt", ["--open", "video:demo0000003"], "left,left,left,ok,back", "moves"),
    ("yt-shorts-tab", "couchbox-yt", [], "left,down,ok", "moves"),
    ("yt-library-guest", "couchbox-yt", ["--profile", "guest", "--open", "library"], "", "moves"),
    # what the voice assistant, links sent to the TV and Continue watching open (M5)
    ("yt-history", "couchbox-yt", ["--open", "history"], "", "moves"),
    ("yt-history-player", "couchbox-yt", ["--open", "history"], "ok", "moves"),
    ("yt-playlist", "couchbox-yt", ["--open", "playlist:PLdemo123"], "", "moves"),
    ("yt-video-at", "couchbox-yt", ["--open", "video:demo0000006@65"], "", "moves"),
    ("settings-apps-youtube", "couchbox-settings", ["--page", "apps", "--in", "--wait", "5000"], "down,down,down,ok", "moves"),
]
STEP = 8  # compare every 8th pixel
MIN_CHANGED = 50  # samples: a moved focus ring alone changes a few hundred

# A changed picture can still be the wrong page. Check both ends of Back,
# including the selected card when two results are on the same shelf.
ORBIT = "UCdemo0000000000000orbit"
SHORT_HEADER = "right,down,right,right,right,ok,wait:0.5,up"
PLAYER_HEADER = "left,left,left,left,ok,down,ok,wait:0.5,up"
SEARCH_SKY = ",ok,t:sky,enter,wait:0.8"  # let the asynchronous result shelf appear before activating a card
QUERY = {"focus": "search/keys", "query": "sky"}
CHANNEL_RESULT = {"focus": "search/results", "card": ORBIT}
VIDEO_RESULT = {"focus": "search/results", "card": "demo0000000"}
for name, target, keys, before, after in [
    ("home", "home", "up,ok", {"focus": "search/keys"}, {"focus": "home/searchButton"}),
    ("music", "music", "up,ok", {"focus": "search/keys"}, {"focus": "tab/searchButton", "section": "music"}),
    ("channel", "channel:" + ORBIT, "up,ok", {"focus": "search/keys"}, {"focus": "channel/searchButton", "channelId": ORBIT}),
    ("card", "music", "up" + SEARCH_SKY + ",right,ok", {"focus": "channel", "channelId": ORBIT}, CHANNEL_RESULT),
    ("query", "music", "up" + SEARCH_SKY + ",right,ok,back", CHANNEL_RESULT, QUERY),
    ("short-video", "shorts:", SHORT_HEADER + SEARCH_SKY + ",ok", {"videoId": "demo0000000"}, VIDEO_RESULT),
    ("short-query", "shorts:", SHORT_HEADER + SEARCH_SKY + ",ok,back", VIDEO_RESULT, QUERY),
    ("short-origin", "shorts:", SHORT_HEADER + SEARCH_SKY + ",ok,back,back", QUERY, {"focus": "channel/searchButton"}),
    (
        "same-short",
        "shorts:",
        SHORT_HEADER + SEARCH_SKY + ",ok,back,back,back",
        {"focus": "channel/searchButton"},
        {"focus": "shorts", "videoId": "demo0000100", "paused": False, "area": "side", "side": 4},
    ),
    (
        "paused-short",
        "shorts:",
        "down,ok," + SHORT_HEADER + SEARCH_SKY + ",right,ok,back,back,back",
        {"focus": "channel/searchButton"},
        {"focus": "shorts", "videoId": "demo0000101", "paused": True, "index": 1, "side": 4},
    ),
    (
        "paused-video",
        "video:demo0000003@70",
        "play," + PLAYER_HEADER + SEARCH_SKY + ",ok,back,back,back",
        {"focus": "channel/searchButton"},
        {"focus": "player/controls", "videoId": "demo0000003", "button": "channel", "paused": True},
    ),
    # Play the channel's six-video mix. Add a result to the viewer's manual queue.
    # Leaving the original player discards its five automatic entries only.
    (
        "playlist-manual",
        "channel:" + ORBIT,
        "ok," + PLAYER_HEADER + SEARCH_SKY + ",menu,down,ok,back,back,back,back",
        {"focus": "player/controls", "videoId": "demo0000000", "queue": 6},
        {"focus": "channel", "channelId": ORBIT, "queue": 1},
    ),
]:
    CASES.append(("yt-header-" + name, "couchbox-yt", ["--open", target], keys, (before, after)))


def shoot(out, name, app, args, keys):
    cmd = ["python3", f"bin/{app}", "--demo", "--shot", f"{out}/{name}.png", *args]
    if keys:
        cmd += ["--keys", keys]
    with open(f"{out}/{name}.log", "w") as log:
        subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=120, check=False)
    return os.path.exists(f"{out}/{name}.png")


def changed(a, b):
    from PySide6.QtGui import QImage

    ia, ib = QImage(a), QImage(b)
    if ia.size() != ib.size():
        return 1 << 30
    return sum(1 for y in range(0, ia.height(), STEP) for x in range(0, ia.width(), STEP) if ia.pixel(x, y) != ib.pixel(x, y))


def check(out, case):
    name, app, args, keys, want = case
    if not shoot(out, f"{name}-before", app, args, keys):
        return f"!! {name}: no shot before Back (see {out}/{name}-before.log)"
    after = shoot(out, f"{name}-after", app, args, f"{keys},back" if keys else "back")
    if want == "quits":
        return f"ok {name}: Back closes the app" if not after else f"!! {name}: Back should close the app"
    if not after:
        return f"!! {name}: Back closed the app instead of going back"
    if isinstance(want, tuple):
        for step, expected in zip(("before", "after"), want, strict=True):
            with open(f"{out}/{name}-{step}.png.focus.json") as f:
                state = json.load(f)
            actual = state | (state.get("detail") or {})
            actual["card"] = (state.get("card") or {}).get("id")
            actual["focus"] = state["focus"].split("/ApplicationWindow/")[-1]
            if not state["shown"] or any(actual.get(k) != v for k, v in expected.items()):
                return f"!! {name} {step} Back: wanted visible {expected}, got {state}"
        return f"ok {name}: Back restored visible focus"
    n = changed(f"{out}/{name}-before.png", f"{out}/{name}-after.png")
    return f"ok {name}: Back moved ({n})" if n >= MIN_CHANGED else f"!! {name}: Back did nothing"


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "build/back"
    os.makedirs(out, exist_ok=True)
    with ThreadPoolExecutor(max_workers=max(2, min(8, (os.cpu_count() or 2) // 2))) as pool:
        results = list(pool.map(lambda c: check(out, c), CASES))
    print("\n".join(results))
    sys.exit(1 if any(r.startswith("!!") for r in results) else 0)


if __name__ == "__main__":
    main()
