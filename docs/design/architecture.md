# Architecture

## Overview

```
┌──────────────────────────────── TV ─────────────────────────────────┐
│  HDMI ◄── one cable: 1080p60 picture + sound + CEC     IR ◄── remote │
└──────────────────────────────────────────────────────────────────────┘
                ▲ micro-HDMI → HDMI (CEC: /dev/cec0)
┌───────────────┴──────────────── Couchbox (Raspberry Pi 5) ──────────────────────────┐
│ Ubuntu 26.10 arm64 · KWin Wayland · SDDM auto-login "tv" · Plasma Bigscreen         │
│                                                                                     │
│ TV session (user "tv", unprivileged)                                                │
│  ├─ Bigscreen shell + Couchbox home (shell/home: clock, weather, home row from      │
│  │                                   settings, Menu-key tile options)               │
│  ├─ couchbox-setup ...... first-boot wizard (QML), then never again                 │
│  ├─ couchbox-settings ... Settings app (QML)                                        │
│  ├─ native apps ......... YouTube, Seerr, Twitch, Nebula, Dropout... (QML + libmpv) │
│  ├─ Flatpak apps ........ Chromium web apps, Jellyfin, FCast, VacuumTube (fallback) │
│  ├─ couchbox-airplay .... UxPlay                                                    │
│  ├─ couchbox-mediakeys .. Play/Pause, Rewind, FF → whatever is playing (MPRIS)      │
│  ├─ couchbox-frigate-popup  a camera's live picture over anything (layer-shell QML) │
│  ├─ couchbox-ontv ....... Continue watching for the home screen; opens items in apps│
│  ├─ couchbox-away ....... While you were out: a reel of what the cameras saw        │
│  ├─ couchbox-morning .... the morning show, made overnight (couchbox-show plays it) │
│  └─ voice overlay ....... the pill at the bottom of the screen (layer-shell QML)    │
│                │  Unix socket /run/couchbox/couchboxd.sock (group couchbox)         │
│                ▼                                                                    │
│ System services (root unless noted)                                                 │
│  ├─ couchboxd ........... settings, secrets, Wi-Fi, Tailscale, SSH, time, encryption│
│  │                        remote pairing, update control: the only privileged API   │
│  ├─ couchbox-input ...... BT remotes + CEC keys → actions (evdev → uinput)          │
│  ├─ couchbox-cec ........ TV power, input and volume over CEC; IR tables on the remote │
│  ├─ couchbox-tv-watch ... TV switched off (HDMI-CEC) → pause what is playing        │
│  ├─ couchbox-voice ...... remote mic → STT → dictation or assistant (optional)      │
│  ├─ couchbox-phone ...... phone typing/remote page, :8791 (user couchbox-phone)     │
│  ├─ couchbox-updater .... timer: check, download, verify, install when idle, roll back │
│  ├─ couchbox-memory ..... closes idle apps, swap file, cache caps                   │
│  └─ tailscaled (opt) .... only when turned on in Settings                           │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

## Components

| Component | Language | Runs as | Purpose | Prototype origin |
|---|---|---|---|---|
| `couchbox` Python package | Python 3 | — | Shared code: settings, IPC client, CEC, apps registry, logging | `voice/`, `dropout/`, bin scripts |
| `couchboxd` | Python | root | The privileged API (below) | new (some of `bootstrap.sh` and `mtv-update` at run time) |
| `couchbox` CLI | Python | any (privileged commands go through couchboxd) | `config`, `doctor`, `update`, `pair-remote`, `tv`, `logs`, `import-mtv` | `mtv-check`, `mtv-pair-remote`, `mtv-tv`, `mtv-update` |
| `couchbox-input` | Python | root | Grabs remotes, maps keys per focused app, emits uinput | `mtv-input` |
| `couchbox-cec` | Python | root | TV on/standby, active source, volume, input cycling; Fire remote IR programming | `mtv-tv`, `mtv-remote-ir` |
| `couchbox-tv-watch` | bash (`couchbox-tv watch`) | root | Listens on HDMI-CEC for the TV being switched off (the TV says so to every device on its HDMI ports; or this box did it) and pauses what's playing, as the Home button does (`couchbox-pause-all`). Only while "Control the TV (HDMI-CEC)" is on | new |
| `couchbox-voice` | Python | root (hidraw) | Mic capture, STT, dictation, assistant tools | `mtv-voice`, `voice/` |
| `couchbox-phone` | Python | own user | Phone typing and remote page, QR | `mtv-type` |
| `couchbox-updater` | Python | root | [updates-and-releases.md](updates-and-releases.md) | `mtv-update` (manual) |
| `couchbox-memory` | Python | root | Idle app shutdown, swap, caches | `mtv-memory`, `mtv-swap`, `mtv-clean-caches` |
| `couchbox-mediakeys` | Python | tv | The remote's media keys for whatever is playing: the app in front's player, else the one playing, else the one paused last, over MPRIS (couchbox-input hands it the keys) | new |
| `couchbox-frigate-popup` | Python + QML (PySide6, libmpv) | tv | Frigate pop-ups: polls Frigate's review items with the Frigate app's sign-in; a matching new one shows its camera live in a corner, over whatever is on, in a layer-shell overlay that never takes the keyboard. Weather pop-ups in the same corner (rain due soon from Open-Meteo's 15-minute forecast, US National Weather Service warnings) with a radar loop; a camera always comes first and weather waits for it. While it shows, couchbox-input hands it OK (open the camera) and Back (dismiss) over its appctl socket, only while its flag file exists | new |
| `couchbox-ontv` | Python (+ QML for its screenshots) | tv | "On this TV" (`couchbox.ontv`): every 5 minutes, and when the home screen comes to the front, asks the apps on the home row what's part-watched (Jellyfin's Resume list with the Jellyfin app's own sign-in, read over DevTools while it runs and kept; Dropout, 2nd Try and Nebula's Continue Watching; Twitch's followed channels live now) and writes one row, newest first, to `~/.cache/couchbox-ontv/continue.json` for the home screen. Opens items in their app: the streaming apps and Movies & TV with `--open` (or their appctl socket when running), Jellyfin and YouTube through couchbox-voice's `/play/jellyfin` and `/search/youtube`. The Search app uses the same module for "On this TV" | new |
| `couchbox-away` | Python | tv | While you were out (`couchbox.away`): notes when the household is out (a Moment marked for leaving started, or the TV unused for 3 hours) from `/run/couchbox/last-key`, MPRIS and `moments.json`; while they're out, every 10 minutes, reads Frigate's review items with the Frigate app's sign-in, picks outside ones (people, packages, cars) and pets (dogs and cats inside, animals outside) and asks couchbox-voice's `/look` (the assistant's model, refused while the assistant is in use) to score and caption three frames of each; downloads the chosen clips ahead. When the remote is pressed again it writes `~/.cache/couchbox-away/reel.json`, whose card the home screen shows first under the apps; the Frigate app plays the reel (`--open reel`) | new |
| `couchbox-morning` | Python | tv | The morning show (`couchbox.show`): from 04:00, once the TV has been idle 20 minutes and the updater isn't running, makes this morning's show once: yesterday at the backyard camera as ~240 stills from Frigate's recordings (Frigate decodes them; nothing is encoded on the box), the night's camera moments and the pets' best of yesterday (`couchbox.away`'s picking, `/look` captions, clips Frigate cuts), and the YouTube subscriptions' new videos. Writes `~/.cache/couchbox-morning/show.json`, whose tile the home screen shows first on the app row until noon; `couchbox-show` plays it (the radar and today's forecast fetched as it plays). While you were out's reel leaves out the night the show covers | new |
| Home screen | QML (GPL files) | tv | Bigscreen home overrides, built from settings | `theme/home` |
| `couchbox-settings`, `couchbox-setup` | QML + PySide6 | tv | Settings app and first-boot wizard | new |
| Native apps | QML + PySide6 + libmpv (Search: Qt WebEngine) | tv | Seerr, Frigate, Weather, Search, Spotify, Maps, Movies & TV, Twitch, Nebula, Dropout, 2nd Try | `mtv-seerr`, `mtv-dropout` + `dropout/` |
| `CouchKit` QML module | QML | tv | Shared TV controls: keyboard popup with QR, buttons, pages | `tvkit/MtvKit` |

### Voice assistant

The assistant mode of `couchbox-voice` sends the transcript to an OpenAI-compatible model with tools (`src/couchbox/voice/`).

- **Tools follow the home row.** Each app's tool is offered only while its tile is shown, so hiding Dropout removes the `dropout` tool. Jellyfin, Seerr and Frigate also need their servers set; Weather needs a town (Settings → Time). `open_app` lists only the visible apps.
- **The tools:**
  - `youtube`: Couchbox's YouTube app through its control socket (VacuumTube, when it's the tile's choice, over DevTools).
  - `jellyfin`: the web client's API over DevTools.
  - `seerr`: its API.
  - `frigate`: shows a camera live (by spoken name), all cameras, the alerts, or the last day's timeline (of a camera or all), through the Frigate app's control socket.
  - `weather`: the forecast as text for the model to answer from (now, a spoken day such as "this weekend", or the fortnight), fetched by the tool itself (Open-Meteo); `show` also opens the Weather app at that day, `radar` opens its rain radar, and `air` and `pollen` answer about air quality (now and the next days) and pollen (today or a day).
  - `search`: shows Google's results for a query, opens an address, or reads the page in front as text (so the assistant can summarize it or answer about it), through the Search app's control socket.
  - `spotify`: plays a song, artist, album or one of your playlists on this TV, what's playing, like, add to a playlist, and a new playlist from songs the model picks, through `couchbox-spotify --connect`'s control socket (`spotify-connect`). See [spotify.md](spotify.md).
  - `maps`: drive time to a saved place or any place ("how long to get to work"), directions, when to leave to arrive by a time, place search; it answers in words and opens the route in the Maps app (its control socket).
  - `movies`: facts about a movie, show or person (who made it, the cast, IMDb / Rotten Tomatoes / TMDB ratings, a filmography by department, the top rated), answered from TMDB (through Seerr, or a TMDB key) and IMDb's daily ratings dataset, and opened in the Movies & TV app. Offered when Seerr (with its key) or a TMDB key is set up.
  - `dropout`, `second_try`, `nebula`, `twitch`: the native apps, through their control socket.
  - `page`: web apps.
  - `media`, `remote`, `tv` and `say`.
- **The native apps' control socket** (`couchbox.appctl`) is `$XDG_RUNTIME_DIR/couchbox/app-<site>.sock`, mode 0600. It runs inside `couchbox-streaming`:
  - Back-end calls run with the app's own sign-in: search, Continue Watching, a show's seasons and episodes.
  - The assistant can open things in the app, control its player, and read what the app shows.
  - Starting a second copy of the app hands its `--open` to the running one.
- **The app in front** comes from KWin (`couchbox-active-window`: a one-off KWin script reports `workspace.activeWindow` over D-Bus), so it works for every app, native or web. Each request carries one bracketed line after the user's words, e.g. `[Screen: Dropout in front: Game Changer S7E3 "…" playing at 1:15 of 40:00. Now: Sat Oct 25, 4:10 PM.]`. "Play the newest one" then means the app in front.
- **Prompt caching:**
  - The system prompt holds only stable text: the short rules (`prompt.md`), the household notes, and a summary after compaction.
  - The tool list stays fixed for a whole request.
  - The screen and the time go in the user message.
  - Measured on llama.cpp (Qwen3.8-27B): after the first request, about 1,740 of 1,780 prompt tokens come from cache.
  - The descriptions are short: each tool's own text says what its actions do, so the prompt doesn't repeat it.

## couchboxd API

- **Transport:** JSON-RPC 2.0 over `/run/couchbox/couchboxd.sock`.
  - The socket is mode 0660, group `couchbox`. The `tv` user is in that group.
  - Every call checks the caller with `SO_PEERCRED`.
  - Calls that change the system, such as Wi-Fi or encryption, are allowed only from members of `couchbox` or from root.
  - Read-only status calls are allowed for any local user.
- **No HTTP.** Web pages in Chromium can reach `localhost` ports, but they can't reach a Unix socket.

| Namespace | Methods (examples) |
|---|---|
| `settings` | `get(keys)`, `set(changes)` (validated against the schema, atomically written, change events), `schema()`, `reset(key)`, `export()`, `import(file)` |
| `secrets` | `set(name, value)`, `clear(name)`, `status()` → `{name: set/unset}`. **No read.** Services read secret files directly |
| `network` | `wifi.scan/connect/forget/list`, `status`, `hostname.set` (NetworkManager over D-Bus) |
| `time` | `timezone.set`, `zones()`, `ntp.status` |
| `tailscale` | `up(authkey?)` → login URL for the QR, `down`, `status`, `serve.phone(on)`, `logout` |
| `ssh` | `enable/disable`, `add_key(key)` (post-quantum keys only), `keys.list/remove` |
| `remote` | `pair.start/stop` (events stream progress), `devices`, `forget`, `ir.program(brand)` |
| `display` | `modes()` (from EDID), `set(mode, scale)` |
| `updates` | `status`, `check`, `install(version)`, `rollback`, `history` |
| `encryption` | `status`, `encrypt(passphrase, tang[], wifi)`, `progress`, `passphrase.change`, `tang.add/remove`, `wifi_unlock.set` |
| `system` | `reboot`, `restart_ui`, `logs.bundle`, `factory_reset(keep_wifi)` |
| `events` | `subscribe(topics)`: settings changes, pairing, update and encryption progress |

Services that need settings read the files themselves and reload on `SIGHUP`. couchboxd sends that signal after a change. This keeps couchboxd off the critical path: if the daemon is down, the TV still works.

## Settings and state on disk

| Path | Owner / mode | What |
|---|---|---|
| `/usr/share/couchbox/defaults.json` | root 0644 (package) | Default values. Can change in updates |
| `/usr/share/couchbox/schema.json` | root 0644 (package) | JSON Schema: types, ranges, enums, which page shows the key, restart hints |
| `/etc/couchbox/settings.json` | root 0644 | **Only keys the user changed.** Written atomically (temp file + rename) and versioned (`"version": N`, with migrations in the package) |
| `/etc/couchbox/couchbox.env` | root 0644 | Generated `KEY=value` view for systemd `EnvironmentFile=` and shell |
| `/var/lib/couchbox/secrets/<name>` | root 0600, dir 0700 | API keys, Tailscale auth key, phone pairing secret. Never in settings.json |
| `/var/lib/couchbox/state/` | root | Updater state, remote pairing records, last-good version |
| `/var/lib/couchbox/updates/` | root | Downloaded and kept packages (current + previous) |
| `/boot/firmware/couchbox.toml` | FAT | Optional preseed, read once at first boot, secrets wiped ([first-boot.md](first-boot.md#preseed)) |
| `~tv/.local/share/couchbox/` | tv | App data: logins and caches for the native apps |

## Security model

- **Assets on the box:**
  - streaming-service sessions (cookies, tokens);
  - API keys;
  - the Tailscale node key;
  - Wi-Fi credentials;
  - SSH host keys.
- **Exposure:**
  - The box is on a home LAN.
  - The phone page is on `:8791`.
  - AirPlay and FCast are open on the LAN.
  - With Tailscale on, the box is also on the tailnet.

| Rule | Detail |
|---|---|
| Least privilege | Only couchboxd, the input mapper, CEC, the updater and voice (hidraw) run as root. Apps run as `tv`. The phone page runs as its own user and talks to couchboxd and the session over narrow calls |
| No secret leaves the box through the UI | Secrets are write-only through the API. Settings shows "set" or "not set" |
| Phone page pairing | The QR code on the TV holds `https://<name>/#t=<token>`. The token is random, stored root-only and can be rotated in Settings. Without the token the page asks to pair: scan the QR, or type the 8-character code shown under it (derived from the token, so New pairing code changes it; wrong codes are limited to 5 a minute). That covers an iPhone home-screen app, which keeps its own storage and can't scan. The token lives in the fragment, so it never reaches proxies or logs |
| Send to TV | `POST /send {"url"}` on the phone page needs the token in the `X-Couchbox-Token` header (never a cookie, so other web pages can't send; the page answers no CORS preflight). JSON only, 10 links a minute, one at a time, each logged. Addresses are checked and tidied (http and https only, no user name or password, not the box itself) and only reach DevTools calls and the apps' control sockets, never a shell |
| Localhost services | Every HTTP endpoint the prototype had on localhost (voice, typing) either moves to the Unix socket or requires the token, plus an `Origin` check against browser cross-site requests |
| SSH | Off by default. When on: keys only (from a GitHub user or pasted), modern ciphers, no root login |
| AirPlay | Optional PIN in Settings |
| Updates | Signed manifest, pinned key, hashes checked before install ([updates-and-releases.md](updates-and-releases.md)) |
| Logs | Always on (journald, capped at 200 MB). Secrets are masked by the shared logging helper. `couchbox logs bundle` writes a redacted archive for bug reports |

## Repository layout

```
couchbox/
├─ README.md  LICENSE  NOTICE  CHANGELOG.md  SECURITY.md  CONTRIBUTING.md  REUSE.toml
├─ docs/                    user guides (install, settings, troubleshooting) + design/
├─ src/couchbox/            Python package
│  ├─ settings/  ipc/  daemon/  cli/  updater/  input/  cec/  voice/  phone/  memory/
│  └─ services/             unofficial clients: vhx.py, nebula.py, twitch.py (+ adfilter), seerr.py, frigate.py (sign-in + a local relay: pictures, recordings, live MSE → fMP4), weather.py (Open-Meteo, NWS alerts), radar.py (NEXRAD via IEM or RainViewer; a tile relay with a cache), air.py (Google Air Quality and Pollen APIs with a key, else Open-Meteo), spotify.py + soloist.py + spotify_tv.py (Web API with PKCE, Spotify's Soloist player), maps.py (Google Maps Platform with a key, else Photon + FOSSGIS OSRM + OSM tiles; places; a tile relay with a cache), movies.py (TMDB via Seerr or a key, IMDb ratings index)
├─ apps/                    QML apps (each: main.py + qml/)
│  ├─ settings/  setup/  seerr/  frigate/  weather/  maps/  movies/  streaming/ (Dropout, 2nd Try, Nebula, Twitch)  voice-overlay/
│  └─ CouchKit/             shared QML module (keyboard + QR, buttons, pages)
├─ shell/                   Plasma Bigscreen home overrides + theme (GPL files live here)
├─ system/                  systemd units, udev rules, dracut module, sddm/kwin/logind snippets,
│                           Chromium policy and web extension, desktop files, polkit (if needed)
├─ helpers/                 couchbox-screencast.c (C: KWin's screen stream for couchbox-record)
├─ packaging/debian/        couchbox (arm64: Python and data, plus that helper) and couchbox-media (arm64)
├─ image/                   build-image.sh, rootfs overlay, rpi-imager.json template
├─ media/                   rpi-ffmpeg and jellyfin-desktop build recipes
├─ installer/install.sh     for an existing Ubuntu Server 26.10 Pi 5
├─ tests/                   unit/, qml/ (+ golden/), fixtures/, package/, image/, hardware/
└─ .github/                 workflows/, ISSUE_TEMPLATE/, dependabot.yml, release-please config
```

## Apps registry

Each app has a manifest in `/usr/share/couchbox/apps/<id>.json`. The home screen, Settings, the voice assistant and `couchbox-memory` all read it.

```json
{
  "id": "twitch",
  "name": "Twitch",
  "tile": "tiles/twitch.svg",
  "exec": "couchbox-app streaming --site twitch",
  "kind": "native",
  "requires": [],
  "settings_page": "apps/twitch",
  "default_visible": true,
  "default_order": 60,
  "unofficial": true
}
```

- **`requires`** lists settings that must be set before the tile shows, for example `["media.jellyfin.url"]` for Jellyfin. Tiles whose requirements aren't met are hidden. Settings shows "Set up Jellyfin to show it on the home screen."
- **User web apps** (Settings → Home screen → Add a website) become manifests in `/etc/couchbox/apps/`.

## Maps: where its data comes from

The Maps app (`couchbox-maps`, `services/maps.py`) works with no account and gets better with a Google key:

| | No key (default) | Google Maps Platform key (Settings → Apps → Maps) |
|---|---|---|
| Search | [Photon](https://photon.komoot.io) (OpenStreetMap), biased to Home | Places API (New) Text Search, biased to Home |
| Routes | FOSSGIS OSRM (`routing.openstreetmap.de`): car, bike, foot; no traffic, no transit | Routes API `computeRoutes`: traffic-aware drive times, alternatives, transit, bike, walk |
| Map | OpenStreetMap's standard tiles, dimmed | Map Tiles API 2D roadmap tiles in a dark style |
| Leave by | arrival minus the drive time | the traffic expected at the departure it works out (a few `computeRoutes` calls); transit by arrival time |

The free services are run by volunteers for light use. Couchbox sends an identifying User-Agent, only asks for what's on screen (no pre-fetching), keeps tiles on the box for a week (150 MB at most), caches the places board's drive times for four minutes, and credits OpenStreetMap and OSRM on the map. The Google key is a root-only secret; the TV user's app gets it from couchboxd (`maps.google_key`, a write method like `phone.pairing`). Saved places and recent destinations are the TV user's (`~/.local/share/couchbox-maps/places.json`); Home starts as Settings → Time → Location (a town) until its address is set in Maps.

## Weather: air quality and pollen

The Weather app shows air quality on Today (the AQI, its category and main pollutant) and pollen for tree, grass and weed with the plants in season; a day in detail shows that day's worst air and its pollen. The voice assistant's `weather` tool answers from the same data (`air`, `pollen`).

| | No key | Google Maps Platform key (Settings → Apps → Maps and Weather) |
|---|---|---|
| Air quality | Open-Meteo's air-quality API: US AQI (US units) or European AQI, the main pollutant from its sub-indices, 4 days ahead | Air Quality API `currentConditions` (the place's own index, e.g. the US EPA AQI, with Google's advice) and `forecast:lookup` (96 hours) |
| Pollen | Open-Meteo (CAMS) in Europe only: alder, birch, olive, grass, mugwort, ragweed. Elsewhere none, and the app hides it | Pollen API `forecast:lookup`, 5 days, in the countries Google covers |

It's the same secret as Maps' (`apps.maps.google_api_key`); the TV user's app asks couchboxd for it (`weather.google_key`, a write method like `maps.google_key`) and the voice service, which runs as root, reads it itself. Answers are cached in each process: air quality for 30 minutes, pollen for 6 hours (with the app open all day: about 100 Air Quality and 4 Pollen calls a day, about 3,000 a month; Google bills past each API's free monthly allowance). When Google refuses (an API not turned on for the key, a place it doesn't cover), Weather falls back to Open-Meteo and logs it once, without the key.

## Weather radar: where its pictures come from

The Weather app's Radar page (`services/radar.py`) loops the last two hours of rain over a darkened OpenStreetMap, centred on Settings → Time → Location. Neither source needs a key:

| Where | Source | Detail | Limits |
|---|---|---|---|
| The lower 48 US states | NWS NEXRAD base reflectivity mosaic (`USCOMP-N0Q`) as tiles from the [Iowa Environmental Mesonet](https://mesonet.agron.iastate.edu/ogc/) | about 1 km; a scan every 5 minutes, the loop takes one every 10 | public domain; radar tiles asked for up to zoom 8 |
| Everywhere else (and Alaska, Hawaii) | [RainViewer](https://www.rainviewer.com/api.html)'s public Weather Maps API | 512 px tiles in its Universal Blue colours; a frame every 10 minutes, future frames when it has them (it stopped publishing them in 2026) | personal use; zoom 7 at most; 100 requests a minute per address |

The page asks only for the tiles on screen, newest frame first, and plays what's in while the older frames arrive. Radar tiles are fetched one or two zooms out from the map's and drawn larger (fewer requests; the data is coarser than the map anyway). Tiles go through a relay on 127.0.0.1 with a cache in `~/.cache/couchbox-weather/tiles`: radar frames never change and are kept six hours, the map a week, 120 MB at most. The relay keeps RainViewer under its rate limit.
