#!/bin/sh
# Render every Settings page and the setup wizard off screen (demo mode: a fake system),
# into $1 (default build/shots). Fails on QML errors, and on a focused card that grows past whatever
# clips it (src/couchbox/qtcheck.py).
set -eu
OUT=${1:-build/shots}
make -s stage >/dev/null
mkdir -p "$OUT"
export COUCHBOX_SHARE="$PWD/build/share" PYTHONPATH="$PWD/src" QT_QPA_PLATFORM=offscreen LANG=C.UTF-8
fail=0
shot() {  # shot NAME APP ARGS...
  name=$1; app=$2; shift 2
  case "$name" in ${ONLY:-}*) ;; *) return 0;; esac   # ONLY=spotify: just those
  if ! python3 "bin/$app" --demo --shot "$OUT/$name.png" "$@" >"$OUT/$name.log" 2>&1 || grep -qE "qrc:|file:.*(Error|TypeError|ReferenceError)|is not defined|Cannot assign|Unable to assign|focus-clip:" "$OUT/$name.log"; then
    echo "!! $name"; grep -E "Error|error|not defined|Cannot|focus-clip:" "$OUT/$name.log" | head -5; fail=1
  else
    echo "ok $name"
  fi
}
for p in network home moments apps voice remote display time access security updates system; do
  shot "settings-$p" couchbox-settings --page "$p" --in
done
# the Frigate app with made-up cameras: dashboard, a camera full screen (and its strip),
# review, a recording, the timeline (the group's lanes, one camera), sign-in
shot frigate-live couchbox-frigate
shot frigate-camera couchbox-frigate --keys down,ok
shot frigate-camera-strip couchbox-frigate --keys down,ok,down
shot frigate-review couchbox-frigate --open review
shot frigate-recording couchbox-frigate --open review --keys right,ok
# its controls (CouchKit's PlayerControls, shared with the streaming apps): a button in focus, the bar
# scrubbing, a 10 s skip from the hidden controls, paused with the controls away (the pause mark)
shot frigate-recording-button couchbox-frigate --open review --keys right,ok,wait:1,right
shot frigate-recording-scrub couchbox-frigate --open review --keys right,ok,wait:1,up,right,right,right
shot frigate-recording-skip couchbox-frigate --open review --keys right,ok,wait:1,back,right
shot frigate-recording-paused couchbox-frigate --open review --keys right,ok,wait:1,ok,back
shot frigate-timeline couchbox-frigate --open timeline
shot frigate-timeline-camera couchbox-frigate --open timeline:driveway
shot frigate-signin couchbox-frigate --signin
# Timelapse: what's offered, yesterday's choices, being made
shot frigate-timelapse couchbox-frigate --open timelapse
shot frigate-timelapse-yesterday couchbox-frigate --open timelapse --keys down,right,right,down
shot frigate-timelapse-making couchbox-frigate --open timelapse --keys down,down,down,ok,wait:3
# the kept ones (Saved), and the day's directed one playing (its camera and time, top left)
shot frigate-timelapse-saved couchbox-frigate --open timelapse --keys down,down,down,right,down
shot frigate-timelapse-directed couchbox-frigate --open timelapse --keys down,down,down,right,down,ok,wait:1,back
# one still being saved to the TV: plays from Frigate's copy meanwhile
shot frigate-timelapse-copying couchbox-frigate --open timelapse --keys down,down,down,right,down,down,down
shot frigate-timelapse-copying-play couchbox-frigate --open timelapse --keys down,down,down,right,down,down,down,ok,wait:1
shot frigate-timelapse-failed couchbox-frigate --open timelapse --keys down,down,down,right,down,down,down,down
shot frigate-timelapse-scrolled couchbox-frigate --open timelapse --keys down,down,down,right,down,down,down,down,down
# While you were out: the reel (made-up clips: their stills), a few clips in
shot frigate-reel couchbox-frigate --open reel
shot frigate-reel-pets couchbox-frigate --open reel --keys right,right,right,right
# its Pop-ups page (the top, a camera switched off, scrolled to the last rows), and the pop-up itself over a
# stand-in for the TV (a matching alert; a test, small, bottom left; snapshots, large)
d30=down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down,down
shot frigate-popups couchbox-frigate --open popups
shot frigate-popups-camera couchbox-frigate --open popups --keys down,down,down,down,ok
shot frigate-popups-last couchbox-frigate --open popups --keys $d30
shot frigate-popup couchbox-frigate-popup
shot frigate-popup-test couchbox-frigate-popup --test --size small --position bottom-left
# weather in the same corner: rain due soon, an official warning, snow in a small one, compact rain banner
shot weather-popup-rain couchbox-frigate-popup --weather rain
shot weather-popup-rain-compact couchbox-frigate-popup --weather rain --compact
shot weather-popup-warning couchbox-frigate-popup --weather warning
shot weather-popup-snow couchbox-frigate-popup --weather snow --size small --position bottom-left
shot frigate-popup-snapshots couchbox-frigate-popup --picture snapshots --size large --position top-left
# Immich with fictional scenic photos: Memories (left rail), Memory detail, Recent grid,
# fullscreen slideshow with HUD and hidden HUD, sign-in (email + API key), empty & offline states
shot immich-memories couchbox-immich
shot immich-memory-detail couchbox-immich --open memory:demo-mem-1
shot immich-recent couchbox-immich --open recent
shot immich-viewer-hud couchbox-immich --open viewer
shot immich-viewer-clean couchbox-immich --open viewer --keys back
shot immich-viewer-interval couchbox-immich --open viewer --keys right,right,ok
shot immich-signin couchbox-immich --signin
shot immich-signin-apikey couchbox-immich --signin-apikey
shot immich-empty-memories couchbox-immich --open empty-memories
shot immich-empty-recent couchbox-immich --open empty-recent
shot immich-offline couchbox-immich --open offline
# the Weather app with a made-up fortnight: Today, the 14 days, a day in detail (from an hour
# picked on Today, and from the list), the alert, the radar (playing; paused a frame back, zoomed in)
shot weather-today couchbox-weather
shot weather-week couchbox-weather --open week --keys down,down
shot weather-day couchbox-weather --open day:tomorrow
shot weather-day-hour couchbox-weather --keys right,right,right,ok
shot weather-alerts couchbox-weather --open alerts
shot weather-radar couchbox-weather --open radar
shot weather-radar-paused couchbox-weather --open radar --keys up,ok,left,left
# Search with made-up pages: the start page, results (with the AI answer and On this TV), On this
# TV in focus, the toolbar, the reader and a summary
shot search-start couchbox-search
shot search-results couchbox-search --open "search:eiffel tower height"
shot search-on-this-tv couchbox-search --open "search:eiffel tower height" --keys up,right
shot search-toolbar couchbox-search --open "search:eiffel tower height" --keys up,up
shot search-reader couchbox-search --open reader
shot search-summary couchbox-search --open summary
# the Spotify app with made-up music: home, search, library, an album, a playlist Spotify won't
# list, an artist, Now Playing, the song menu, adding to a playlist, setup
shot spotify-home couchbox-spotify
shot spotify-search couchbox-spotify --open search:midnight --keys down
shot spotify-library couchbox-spotify --open library
shot spotify-album couchbox-spotify --open album:al0 --keys right,right,right,down
shot spotify-playlist-made-for-you couchbox-spotify --open playlist:pl10
shot spotify-artist couchbox-spotify --open artist:ar1 --keys down
shot spotify-now-playing couchbox-spotify --open now
shot spotify-menu couchbox-spotify --open menu
shot spotify-add-to-playlist couchbox-spotify --open picker
shot spotify-setup couchbox-spotify --setup --keys down,down,down,down
# Maps with made-up places (OpenStreetMap, then as Google: traffic, transit): places and drive
# times, search, directions (routes, the turns, the map moving), leave by, a place's actions
shot maps-places couchbox-maps
shot maps-place-actions couchbox-maps --keys right,ok
shot maps-search couchbox-maps --open search:ferry
shot maps-directions couchbox-maps --open 'to:{"place":{"name":"Ferry Building","address":"1 Ferry Building, San Francisco","lat":37.7955,"lon":-122.3937}}'
shot maps-directions-steps couchbox-maps --open 'to:{"place":{"name":"Ferry Building","lat":37.7955,"lon":-122.3937}}' --keys down,down,down,down
shot maps-directions-map couchbox-maps --open 'to:{"place":{"name":"Ferry Building","lat":37.7955,"lon":-122.3937}}' --keys right,ok,up
export COUCHBOX_MAPS_DEMO_GOOGLE=1
shot maps-google-places couchbox-maps
shot maps-google-transit couchbox-maps --open 'to:{"place":{"name":"Airport","lat":37.6213,"lon":-122.379},"mode":"transit"}'
shot maps-leave-by couchbox-maps --open 'leave:{"place":{"name":"Airport","address":"San Francisco International Airport","lat":37.6213,"lon":-122.379}}'
unset COUCHBOX_MAPS_DEMO_GOOGLE
# the home screen (real HomeScreen.qml): apps, header focus, scrolled row, TileMenu, Move mode,
# Continue watching, and 150%/200% interface scales
shot home-continue couchbox-ontv
shot home-continue-card couchbox-ontv --keys down,right
shot home-continue-empty couchbox-ontv --empty
shot home-header couchbox-ontv --keys up,right,right
shot home-scrolled couchbox-ontv --keys right,right,right,right,right,right,right
shot home-tilemenu couchbox-ontv --keys right,right,menu
shot home-move couchbox-ontv --keys right,right,menu,ok,right
shot home-150 couchbox-ontv --size 1280x720
shot home-200 couchbox-ontv --size 960x540
shot home-200-move couchbox-ontv --size 960x540 --keys right,right,menu,ok,right
shot home-200-tilemenu couchbox-ontv --size 960x540 --keys right,right,menu
shot home-away couchbox-ontv --away --keys down
shot home-away-only couchbox-ontv --away --empty --keys down
# Today at home: its card first in that row (in focus; with While you were out's before it)
shot home-day couchbox-ontv --day --empty --keys down
shot home-day-away couchbox-ontv --day --away --keys down
# the Reels app with made-up reels: the list, further down it, a reel playing
shot reels couchbox-show --reels
shot reels-down couchbox-show --reels --keys down,down,right
shot reels-play couchbox-show --reels --keys ok
# the morning show: its tile first on the home row (in focus), then each part of a made-up show
shot home-morning couchbox-ontv --morning
shot home-morning-tile couchbox-ontv --morning --keys left
shot show-yard couchbox-show
shot show-night couchbox-show --part night
shot show-pets couchbox-show --part pets
shot show-weather couchbox-show --part weather
shot show-videos couchbox-show --part videos --keys right
# Movies & TV with made-up titles: home, a movie, a show (and its seasons row), a season,
# a person (known for, a filmography), search, the top-rated grid
shot movies-home couchbox-movies
shot movies-movie couchbox-movies --open movie:101
shot movies-movie-cast couchbox-movies --open movie:101 --keys down
shot movies-show couchbox-movies --open tv:201 --keys down,down,down
shot movies-season couchbox-movies --open season:201:1
shot movies-person couchbox-movies --open person:303
shot movies-person-work couchbox-movies --open person:303:directing
shot movies-search couchbox-movies --open search:harbor
shot movies-top couchbox-movies --open top:movie
# YouTube with made-up videos: Home, the guide open, a tab, Search (the keys, typing),
# results and down to the chips, a channel, the player (controls, the related rows, the bar),
# Settings
shot yt-home couchbox-yt
shot yt-guide couchbox-yt --keys left
# a row scrolled two cards: the passed card at 10% under the guide's fade; that row under the current one (passed cards gone)
shot yt-home-passed couchbox-yt --keys right,right
shot yt-home-passed-below couchbox-yt --keys down,right,right,up
# Home's end: "Explore more topics" (under the current row, current, its second card), YouTube's
# Refresh tile (current), and Home again after OK on it
shot yt-home-topics-below couchbox-yt --keys down,down,down
shot yt-home-topics couchbox-yt --keys down,down,down,down
shot yt-home-topics-second couchbox-yt --keys down,down,down,down,right
shot yt-home-refresh couchbox-yt --keys down,down,down,down,down
shot yt-home-refreshed couchbox-yt --keys down,down,down,down,down,ok,wait:1
shot yt-guide-tab couchbox-yt --keys left,down,down,down,down
shot yt-gaming couchbox-yt --open gaming
shot yt-search couchbox-yt --keys left,up,ok
shot yt-search-typed couchbox-yt --open typing:sky --keys down
shot yt-results couchbox-yt --open "search:sky"
shot yt-results-chips couchbox-yt --open "search:sky" --keys down
shot yt-channel couchbox-yt --open channel:UCdemo0000000000000orbit
shot yt-player couchbox-yt --open video:demo0000003
# a new box still getting yt-dlp: it waits with a spinner and asks again
shot yt-player-getting-ready couchbox-yt --open video:demowait001
shot yt-player-related couchbox-yt --open video:demo0000003 --keys down
shot yt-player-bar couchbox-yt --open video:demo0000003 --keys up,right,right
shot yt-settings couchbox-yt --open settings
# ... signed in (made-up profiles): Who's watching (and its gear's menu), adding an account, Home as a
# guest, Subscriptions (the channels, the feed), Library (its tiles, History), the player's panels
# (the channel, notifications, Save), the open guide down to Settings
shot yt-profiles couchbox-yt --profile pick
shot yt-profiles-menu couchbox-yt --profile pick --keys down,ok
shot yt-signin couchbox-yt --open signin
shot yt-home-guest couchbox-yt --profile guest
shot yt-subscriptions couchbox-yt --open subscriptions
shot yt-subscriptions-feed couchbox-yt --open subscriptions --keys down,right
shot yt-library couchbox-yt --open library
shot yt-library-history couchbox-yt --open library --keys ok
shot yt-player-channel couchbox-yt --open video:demo0000006 --keys left,left,left,left,ok
shot yt-player-notify couchbox-yt --open video:demo0000006 --keys left,left,ok
yt_settings=right,right,right,right,right,right,right,right,ok
shot yt-player-save couchbox-yt --open video:demo0000006 --keys right,right,right,right,right,ok
# a video YouTube auto-dubs: Settings with its Audio track row, and the tracks (the original, then "Auto-dubbed")
shot yt-player-settings-audio couchbox-yt --open video:demo0000003 --keys $yt_settings,down,down,down
shot yt-player-audio couchbox-yt --open video:demo0000003 --keys $yt_settings,down,down,down,ok
shot yt-guide-settings couchbox-yt --keys left,down,down,down,down,down,down,down,down,down,down,down
# ... the player's M3 parts: Shorts (and its buttons), seeking with the chapters' pictures (and picking
# one), the Description panel, comments, the settings menu (quality), captions on, the end screen with
# Up next; a card's menu (Play next, Add to queue); the Movies & TV tab's large title and posters, and
# Music's square albums
shot yt-shorts couchbox-yt --open shorts:
shot yt-shorts-side couchbox-yt --open shorts: --keys right
shot yt-shorts-comments couchbox-yt --open shorts: --keys right,down,right,right,ok
shot yt-player-seek couchbox-yt --open video:demo0000003 --keys up
shot yt-player-chapters couchbox-yt --open video:demo0000003 --keys up,right,up,right,right
shot yt-player-description couchbox-yt --open video:demo0000003 --keys left,left,left,ok
# ... the description's own page: the top, a time lit (two on its line), further down with a link and a
# video, an address's QR code
shot yt-player-description-page couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,ok
shot yt-player-description-time couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,ok,wait:1,down,down,down,right
shot yt-player-description-links couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,ok,wait:1,down,down,down,down,down,down,down,down,down,down,down,down
shot yt-player-description-phone couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,ok,wait:1,down,down,down,down,down,down,down,down,ok
shot yt-player-comments couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,down,down,ok
# a comment's own page (OK on it): Like, Dislike and Report under it, the focus on Like, then the
# mobile-app row and the replies; liked (OK); a reply's own page (Down past the row to it, OK); a
# comment without replies opens too (Right: Dislike)
shot yt-player-comment-open couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,down,down,ok,down,down,ok
shot yt-player-comment-liked couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,down,down,ok,down,down,ok,wait:1,ok
shot yt-player-comment-reply couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,down,down,ok,down,down,ok,wait:1,down,down,ok
shot yt-player-comment-plain couchbox-yt --open video:demo0000003 --keys left,left,left,ok,down,down,down,down,ok,down,down,down,down,ok,wait:1,right
shot yt-player-settings couchbox-yt --open video:demo0000003 --keys $yt_settings
shot yt-player-quality couchbox-yt --open video:demo0000003 --keys $yt_settings,ok
shot yt-player-captions couchbox-yt --open video:demo0000003 --keys $yt_settings,down,down,ok
shot yt-player-caption-style couchbox-yt --open video:demo0000003 --keys $yt_settings,down,down,ok,up,up,ok
shot yt-player-caption-color couchbox-yt --open video:demo0000003 --keys $yt_settings,down,down,ok,up,up,ok,down,ok
shot yt-player-stats couchbox-yt --open video:demo0000003 --keys $yt_settings,down,down,down,down,down,down,ok,back
shot yt-player-cc couchbox-yt --open video:demo0000003 --keys right,right,right,right,right,right,ok
# Exercise the actual picker and settings write using the demo app's isolated settings.
size_shot() { # name, video, remote keys, expected player state (jq)
  case "$1" in ${ONLY:-}*) ;; *) return 0;; esac
  shot "$1" couchbox-yt --open "video:$2" --keys "$3"
  if ! jq -e ".detail | (.paused == false) and ($4)" "$OUT/$1.png.focus.json" >/dev/null; then
    echo "!! $1: expected $4"; fail=1
  fi
}
# The initial Back sets up hidden controls.
preview150=back,up,right,right,right,right,right,right,right,ok,right
size_shot yt-size-preview demo0000003 "$preview150,wait:6" \
  '.mode == "captionSize" and .captionSize == "100" and .previewSize == "150" and .position >= 6'
size_shot yt-size-applied demo0000003 "$preview150,ok,wait:1,back" \
  '.mode == "hidden" and .captionSize == "150" and .captions == "English" and (.subText | length) > 0'
size_shot yt-size-cancelled demo0000003 "$preview150,back" \
  '.mode == "controls" and .button == "captionSize" and .captionSize == "100" and .previewSize == ""'
size_shot yt-size-captions-off demo0000003 right,right,right,right,right,right,ok,right,ok,right,ok \
  '.mode == "controls" and .button == "captionSize" and .captionSize == "150" and .captions == ""'
size_shot yt-size-no-tracks demonocaps1 right,right,right,right,right,right,ok,right,ok,right,right,right,right \
  '.mode == "captionSize" and .previewSize == "300" and .captionSize == "100" and .captions == ""'
# ... Autoplay next video in it (the same switch as Settings'), focused, and flipped off
shot yt-player-autoplay couchbox-yt --open video:demo0000003 --keys $yt_settings,down,down,down,down
shot yt-player-autoplay-off couchbox-yt --open video:demo0000003 --keys $yt_settings,down,down,down,down,ok,wait:1
shot yt-player-end couchbox-yt --open video:demo0000003@3598
# ... with autoplay turned off in the player first: no countdown, AUTOPLAY IS OFF beside UP NEXT
shot yt-player-end-autoplay-off couchbox-yt --open video:demo0000003@3592 --keys $yt_settings,down,down,down,down,ok,back,back,wait:6
# ... its Replay focused (Left), the row of more videos (Down)
shot yt-player-end-replay couchbox-yt --open video:demo0000003@3598 --keys wait:3,left
shot yt-player-end-more couchbox-yt --open video:demo0000003@3598 --keys wait:3,down,right
shot yt-card-menu couchbox-yt --keys menu
shot yt-movies couchbox-yt --open movies
shot yt-music couchbox-yt --open music
# ... round 1's fixes: scrubbing with the controls hidden (the chapters' strip over the bar), the
# search results' channel section (the large card, the list in columns), the shelf under Search's
# keys, the open guide scrolled down to Movies & TV (Settings kept at the bottom)
shot yt-player-scrub couchbox-yt --open video:demo0000003@1500 --keys back,right
shot yt-results-cluster couchbox-yt --open "search:sky" --keys down,down,right
shot yt-search-landing couchbox-yt --keys left,up,ok,down,down,down
shot yt-guide-movies couchbox-yt --keys left,down,down,down,down,down,down
# ... round 2's, with the keys as the box sends them (press, release, gaps; ok@1.5 held with its
# repeats): Search opened from the guide with OK held (nothing typed), typing on a keyboard and
# Enter, Description and Back (the focus on Description), the related row and Up, the Shorts tab
# straight into Shorts, Settings beside the open guide, a guest's Library tiles
shot yt-search-held couchbox-yt --keys left,up,ok@1.5
shot yt-search-enter couchbox-yt --keys left,up,ok,t:sky,enter
shot yt-player-description-back couchbox-yt --open video:demo0000003 --keys left,left,left,ok,back
shot yt-player-related-up couchbox-yt --open video:demo0000003 --keys down,up
shot yt-shorts-tab couchbox-yt --keys left,down,ok
# ... and before OK: the Short waits beside the guide
shot yt-shorts-guide couchbox-yt --keys left,down,wait:2
shot yt-library-guest couchbox-yt --profile guest --open library
# what the voice assistant, links sent to the TV and Continue watching open; the tile's app choice
shot yt-history couchbox-yt --open history
shot yt-playlist couchbox-yt --open playlist:PLdemo123
shot settings-apps-youtube couchbox-settings --page apps --in --wait 4500 --keys down,down,down,ok
# ... M4: Settings' SponsorBlock rows (switches), the player skipping a sponsor (the notice, OK to
# undo) and the bar with the segments in SponsorBlock's colours
shot yt-settings-sponsorblock couchbox-yt --open settings --keys down,down,down,down,down,down,down,down,down,down,down,down,down,down,ok
shot yt-settings-captions couchbox-yt --open settings --keys down,down,down,down,down,down,down,down,down,right
shot yt-player-sponsor-skip couchbox-yt --open video:demo0000003@1799 --keys wait:3
shot yt-player-segments couchbox-yt --open video:demo0000003@1700 --keys up
# focus at the edges: the first, last and bottom cards and rows (each shot also fails if a
# focused card grows past whatever clips it)
d13=down,down,down,down,down,down,down,down,down,down,down,down,down
r6=right,right,right,right,right,right
shot edge-weather-week-last couchbox-weather --open week --keys $d13
shot edge-weather-hours-first couchbox-weather --keys down
shot edge-weather-hours-far couchbox-weather --keys down,$r6,$r6,$r6
shot edge-frigate-live-last couchbox-frigate --keys down,down,down,$r6
shot edge-frigate-review-last couchbox-frigate --open review --keys $r6,down,down,down
shot edge-immich-memories-last couchbox-immich --keys $r6
shot edge-immich-recent-last couchbox-immich --open recent --keys $r6,down,down,down
shot edge-spotify-home-far couchbox-spotify --keys down,$r6,$r6
shot edge-spotify-artist-shelves couchbox-spotify --open artist:ar1 --keys down,down,down,right
shot edge-maps-places-last couchbox-maps --keys $r6,down,down,down
shot edge-movies-home-rows couchbox-movies --keys down,down,$r6
shot edge-movies-top-last couchbox-movies --open top:movie --keys $d13,$r6
shot edge-movies-person-work couchbox-movies --open person:303 --keys down,$r6
shot edge-search-recent couchbox-search --keys down,down
shot edge-search-on-this-tv-last couchbox-search --open "search:eiffel tower height" --keys up,$r6,$r6
shot edge-home-continue-last couchbox-ontv --keys down,$r6,$r6
shot edge-yt-home-far couchbox-yt --keys $r6,$r6,down,down,down
shot edge-yt-results-far couchbox-yt --open "search:sky" --keys $r6,$r6
[ -f bin/couchbox-setup ] && for s in 0 1 2 3 4 5 6 7 8 9 10; do shot "setup-$s" couchbox-setup --step "$s"; done
# the wizard in states the demo holds (COUCHBOX_DEMO, see couchbox.demo): Hello while the remote
# is found, pairs, fails and is paired, with the phone codes still to come and then shown;
# Install to the SSD at each stage
dshot() { COUCHBOX_DEMO=$1; export COUCHBOX_DEMO; shift; shot "$@"; unset COUCHBOX_DEMO; }
dshot pair:searching,offline setup-hello-looking couchbox-setup --step 0
dshot pair:pairing,offline setup-hello-pairing couchbox-setup --step 0
dshot pair:failed,hotspot setup-hello-failed couchbox-setup --step 0
dshot hotspot setup-hello-paired couchbox-setup --step 0
dshot pair:searching setup-remote-looking couchbox-setup --step 1
for st in prepare format copy finish; do dshot "install:$st" "setup-install-$st" couchbox-setup --step 2; done
# Settings -> System -> Back up or restore settings: focused row, waiting QR, connected phone, confirm restore, restored toast
shot settings-system-backup-row couchbox-settings --page system --in --wait 5000 --keys down,down,down,down,down
dshot backup:waiting settings-system-backup-waiting couchbox-settings --page system --in --wait 5500 --keys down,down,down,down,down,ok
dshot backup:connected settings-system-backup-connected couchbox-settings --page system --in --wait 6000 --keys down,down,down,down,down,ok
dshot backup:confirm settings-system-backup-confirm couchbox-settings --page system --in --wait 6000 --keys down,down,down,down,down,ok
dshot backup:restored settings-system-backup-restored couchbox-settings --page system --in --wait 7500 --keys down,down,down,down,down,ok,wait,ok
# the keyboard (Name): its phone code is the card's, on the home network
shot setup-keyboard couchbox-setup --step 5 --wait 15000 --keys ok,down,down,right,right,right,right,right,right,right,right,right,right,right,right,down
# the remote's Back key on every app's pages: it goes back a level or closes the app
python3 ci/back_check.py "$OUT/back" || fail=1
exit $fail
