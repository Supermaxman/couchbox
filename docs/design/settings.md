# Settings

Every setting lives in one schema (`schema.json`). This doc is the spec for it. Each row gives the key, its default, and the Settings page it appears on. Secrets are marked 🔒: they're stored root-only and can be written but never read back. The last column says what in the prototype the setting replaces.

**Rule:** no setting may require editing a file. If a setting can't be shown in the UI yet, it isn't in the schema yet.

## Settings app

`couchbox-settings` is a QML app in the same style as the native apps. It's built for the remote, with big type and the same `CouchKit` controls.

- **Opening it:** from the ⚙ tile at the end of the home row (it can't be hidden), or by voice ("open settings").
- **Layout:** the sections are on the left and the selected section's page is on the right. Back goes up a level.
- **Text fields:** every one opens the on-screen keyboard. The keyboard shows the phone-typing QR code and accepts dictation from the mic button.
- **Changes:** they apply right away, with no Save button. Changes that need a restart say so ("Restarts the home screen"), and changes that could cut off the remote or network ask for confirmation first, with a 15-second automatic revert (display mode, Wi-Fi).
- **Status chips:** each section shows its state, such as "Connected", "Off", "Not set up" or "Update available".
- **Disabled states:** any feature that needs something not set up shows why, with a button that leads to where you set it up.

## Sections and settings

### 1. Network
| Key | Default | Notes | Prototype |
|---|---|---|---|
| — (NetworkManager) | — | Wi-Fi list (signal, lock), join (keyboard), forget, hidden network. Ethernet status. IP address, MAC address | KDE network settings / `nmcli` |
| `network.hostname` | `couchbox` | Also used for the mDNS name, the Tailscale name, the CEC on-screen name (14 characters max, trimmed) and the AirPlay name, each unless set separately | `MTV_HOSTNAME` |
| `network.wifi_country` | from the time zone (tzdata's `zone.tab`) | Regulatory domain (5 GHz channels, the setup Wi-Fi). couchboxd sets it (`iw reg set`) at every start and when the time zone changes | `cfg80211.ieee80211_regdom=US` |
| — | — | "Unlock disk over Wi-Fi" shortcut, shown when encryption with Tang is on (→ §9) | `6-bind-tang.sh` prompt |

### 2. Home screen
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `home.layout` | from app manifests (`default_order`) | Ordered list of app ids on the home row | `home.tsv` |
| `home.hidden` | `[]` | Apps hidden from the home row. They're still in "All apps" | — |
| `home.names` | `{}` | Renamed tiles | `home.tsv` column 2 |
| `home.web_apps` | `[]` | User websites: name, URL, optional icon. They open as remote-friendly Chromium app windows | `apps.tsv` |
| `home.clock` | `12h` (US) / `24h` | 12-hour or 24-hour | 12h hard-coded |
| `home.weather` | `on` when a location is set | Weather in the top bar | `MTV_WEATHER` |
| `home.continue` | `on` | The Continue watching row under the apps (couchbox-ontv): part-watched Jellyfin, Dropout, 2nd Try and Nebula items and live followed Twitch channels, from the apps on the home row | new |
| `home.away` | `on` | While you were out (couchbox-away): back home after a leaving Moment or 3 hours with the TV unused, a card first under the apps offers a short, silent reel of what the Frigate cameras saw (outside first, then the pets), captioned by the assistant's model when there is one. Shown when a Frigate server is set | new |
| `home.morning` | `on` | The morning show (couchbox-morning makes it from 04:00 once the TV is idle; couchbox-show plays it): a tile first on the home row until noon, about 90 silent, captioned seconds of yesterday's backyard sped up, the night's camera moments, the pets' best of yesterday, the radar with today's forecast, and the YouTube subscriptions' new videos. Parts with nothing to show are left out; no tile when there's nothing at all | new |
| `home.morning_camera` | `""` | The Frigate camera for the morning show's sped-up day. Empty: the outside camera named for the yard, garden or patio | new |
| `appearance.theme` | `graphite` | graphite, neon, amber, sakura, matrix | `mtv-theme` |
| `appearance.scale` | `1.5` | UI size (1.0–2.0). Applies with confirmation | `MTV_SCALE` |

**Customizing the home row:**
- **In Settings → Home screen:** a list of every app with a toggle (shown or hidden) and the order.
  - Press OK on an app to pick it up; it lifts and shows ◀ ▶.
  - Left and Right move it, and OK drops it. Back cancels.
  - "Add a website" asks for a name and URL; the icon defaults to the site's favicon.
  - "Reset to default" restores the order and shows everything.
- **On the home screen:** **hold OK** (or press Menu, where it reaches the home screen) on a tile for options: *Move*, *Hide*, *More in Settings*.
  - *Move* works the same as in Settings, right there on the row.
  - An "All apps" tile at the end of the row opens the grid of every app, hidden ones included.

### 2b. Moments
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `moments.list` | `[]` | Things the household taught the TV by showing it: while something plays in YouTube, Jellyfin, Twitch, Nebula, Dropout or 2nd Try, hold the mic and say "remember this as pet music". Each keeps what plays and its app, a volume (the box's own sound level while it plays: the TV's own volume can't be read or set to a number over HDMI-CEC), repeat, a dark picture (black over everything, the sound plays on, any key brings the picture back) and "played when leaving the house" (the box notes when it starts: `couchbox.moments.left_at()`). Started by voice ("play pet music"), from its tile on the home row (after the apps) or the phone page; stopping it puts the sound level and the picture back. Never started by anything but a person. The page renames, changes, starts and deletes them | new |

### 3. Apps and media servers
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `media.jellyfin.url` | unset | "Find on my network" uses Jellyfin's discovery (UDP 7359 broadcast), or type the URL. Tile hidden until set | `apps.tsv` |
| `media.jellyfin.client` | `native` | `native` (hardware HEVC, couchbox-media) or `web` | `9-jellyfin-hevc.sh` |
| `media.youtube.client` | `native` | What the YouTube tile opens: `native` (couchbox-yt) or `vacuumtube` (the VacuumTube Flatpak, kept installed as the fallback) | — |
| `media.seerr.url` | unset | Seerr app sign-in uses Seerr's own login. Tile hidden until set | `MTV_SEERR_URL` |
| `media.seerr.api_key` 🔒 | unset | Optional, only for voice requests | `secrets/seerr-key` |
| `apps.maps.google_api_key` 🔒 | unset | Optional. Maps uses Google Maps Platform (traffic, transit, Google places and map) with it, OpenStreetMap services without | — |
| `media.tmdb.token` 🔒 | unset | Movies & TV on a box without Seerr: a TMDB API Read Access Token (or v3 key). The app reads TMDB through couchbox-voice's proxy, which adds it. Its tile shows once Seerr or this is set | — |
| `media.frigate.url` | unset | Frigate (cameras). Tile hidden until set; the app signs in with a Frigate user (kept in the TV user's `~/.local/share/couchbox-frigate`, mode 600) | — |
| `media.frigate.popup.enabled` | `true` | Frigate pop-ups: a camera's live picture in a corner over whatever is on, when it sees something (couchbox-frigate-popup). OK opens the camera in the Frigate app, Back dismisses it. Set up in the Frigate app → Pop-ups, which has a test button | — |
| `media.frigate.popup.cameras` | `[]` | Camera names; empty = every camera | — |
| `media.frigate.popup.labels` | `["person"]` | Frigate's labels (person, car, package, dog, speech ...); empty = anything | — |
| `media.frigate.popup.severity` | `alert` | `alert` (alerts only) or `any` (alerts and detections) | — |
| `media.frigate.popup.seconds` | `30` | 10–300. Longer while the event goes on (until 5 s after it ends), at most 3× | — |
| `media.frigate.popup.cooldown` | `60` | 0–3600 s: after a camera's pop-up is dismissed or times out, that camera waits this long | — |
| `media.frigate.popup.position` | `top-right` | top-right, top-left, bottom-right, bottom-left | — |
| `media.frigate.popup.size` | `medium` | small, medium, large | — |
| `media.frigate.popup.picture` | `live` | `live` (mpv, muted) or `snapshots` (a picture a second: lighter on a busy box) | — |
| `weather.popup.rain` | `true` | Weather pop-ups: rain or snow due in the next 20 minutes pops up in the camera pop-up's corner, once a shower, with the radar's last hour as a loop (couchbox-frigate-popup; Open-Meteo's 15-minute forecast for the town in §7). OK opens the Weather app's radar, Back dismisses it. A camera always comes first | — |
| `weather.popup.rain_quiet` | `22:00-07:00` | Quiet hours `HH:MM-HH:MM` (across midnight when the end is earlier); empty = none | — |
| `weather.popup.warnings` | `true` | The US National Weather Service's warnings for the town (warnings and emergencies; not watches or advisories), once each across their updates | — |
| `weather.popup.warnings_quiet` | empty | Their quiet hours; a warning still in effect when they end pops up then | — |
| `apps.youtube.captions` | `en` | Captions language turned on for each video; empty = off | `MTV_YT_CAPTIONS` |
| `apps.player.captions` | `on` | Native apps: subtitles on by default | per-app setting |
| `apps.twitch.chat` | `overlay` | overlay, side, off | per-app setting |
| `apps.twitch.skip_ads` | `off` | **Experimental.** Drops ad segments from live streams. Unofficial | always on |
| `apps.<id>.enabled` | `true` | Turns each unofficial client off entirely | — |
| `apps.airplay.enabled` | `true` | AirPlay receiver (UxPlay) | always on |
| `apps.airplay.name` | hostname | | `MTV_AIRPLAY_NAME` |
| `apps.airplay.pin` | unset | 4 digits, or off | `MTV_AIRPLAY_PIN` |
| `apps.fcast.enabled` | `true` | FCast receiver | always on |
| `apps.search.ai_answer` | `false` | Search: a short answer written by the assistant's model from Google's results, above them and labelled AI (needs the assistant) | — |
| `apps.search.zoom` | `1.5` | Search: page size (A− / A+ in the app) | — |
| `apps.idle_minutes` | `60` | Close apps after this long unused (not while playing) | `MTV_APP_IDLE_MINUTES` |
| `apps.web_cache_mb` | `256` | Chromium cache cap | `MTV_WEB_CACHE_BYTES` |

Each app's sign-in (Twitch device code, Nebula email and password, VHX email and password, profile choice) stays inside the app. Settings → Apps → *app* → "Sign out" clears it.

### 4. Voice and assistant
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `voice.mode` | `off` | `off`: the mic button shows "Set up voice in Settings". `dictation`: speech-to-text into text fields and search, plus simple commands (pause, play, back, home, open *app*, volume) parsed without a model. `assistant`: the full agent with tools | always assistant |
| `voice.stt.url` | unset | OpenAI-compatible `/v1/audio/transcriptions`. "Test" records 3 s and shows the text | `MTV_STT_URL` |
| `voice.stt.model` | `whisper-1` | | `MTV_STT_MODEL` |
| `voice.stt.api_key` 🔒 | unset | | — |
| `voice.llm.url` | unset | OpenAI-compatible `/v1/chat/completions` with tool calling. "Test" sends a ping prompt | `MTV_LLM_URL` |
| `voice.llm.model` | unset | Model list from `/v1/models` when the server offers it | `MTV_LLM_MODEL` |
| `voice.llm.api_key` 🔒 | unset | | `secrets/llm-key` |
| `voice.notes` | empty | "Household notes" added to the assistant's instructions: nicknames, preferences | `voice-notes.md` |
| `voice.language` | `en` | Speech-to-text language hint | — |

On-device speech-to-text (whisper.cpp on the Pi) is a post-1.0 option (`voice.stt.local`). It is planned so that dictation works with no server at all.

### 5. Remote and TV
| Key | Default | Notes | Prototype |
|---|---|---|---|
| — | — | **Pair a remote**: guided, with pictures ("Hold Home for 10 seconds"); paired list (battery level when reported), forget, rename | `mtv-pair-remote` |
| — | — | **TV buttons on the Fire remote (IR)**: choose the TV brand, test Power and Volume, store | `mtv-remote-ir program` |
| `tv.cec.enabled` | `true` | HDMI-CEC control | — |
| `tv.cec.device` | `auto` | Picks the port with a TV attached | `MTV_CEC_DEV` |
| `tv.cec.name` | hostname (14 characters) | Name in the TV's source list | `MTV_OSD_NAME` |
| `tv.power_on_with_box` | `true` | Wake the TV and switch to the box on boot and on any key | always |
| `tv.standby_with_box` | `true` | The remote's Power puts the TV in standby (CEC) | always |
| `tv.volume` | `tv` | `tv`: volume keys control the TV (CEC/IR). `box`: the box's own volume | `MTV_VOLUME` |
| `tv.inputs` | detected over CEC | Inputs cycled by the remote's input button | `MTV_TV_INPUTS` |
| `input.keymap` | `default` | Key mapping preset; per-app overrides are in the package | `input.toml` |

### 6. Display and sound
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `display.mode` | `1920x1080@60` | Picked from the TV's EDID modes. Confirm-or-revert (15 s) | `MTV_MODE` |
| `display.outputs` | `auto` | Whichever HDMI port has a screen | `MTV_OUTPUTS` |
| `audio.output` | `auto` | HDMI port | `mtv-audio` |

### 7. Date, time and location
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `time.timezone` | from the wizard | Searchable list. "Detect" asks a geolocation-by-IP service once, and only when pressed | `MTV_TIMEZONE` |
| `location.name`, `location.lat`, `location.lon` | unset | City search (Open-Meteo geocoding, no API key). Used for the weather | `MTV_WEATHER` |
| `location.units` | `imperial` in US/LR/MM, else `metric` | °F or °C | °F hard-coded |

### 8. Remote access
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `tailscale.enabled` | `false` | On: starts tailscaled. **Sign in** shows the login URL as a QR code to scan with your phone. Alternatively paste an auth key 🔒 (phone page) | `bootstrap.sh` |
| `tailscale.tags` | empty | Optional `--advertise-tags`, e.g. `tag:tv` (key expiry off for tagged nodes) | `MTV_TS_TAGS` |
| `tailscale.serve_phone_page` | `true` | Phone page at `https://<name>.<tailnet>.ts.net` with a real certificate | `tailscale serve` |
| `ssh.enabled` | `false` | Post-quantum keys only (`ssh-mldsa44-ed25519`, OpenSSH 10.6+). **Add a key** opens a temporary upload page and `curl` address at `/key` on port 8791 (or HTTPS over Tailscale) and adds the key only after you confirm its fingerprint with OK on the remote | always on |
| `ssh.github_user` | empty | Last username used for **Add keys from GitHub**, which reads a `couchbox.keys` file from that user's public GitHub gists | `MTV_GITHUB_KEYS` |
| `phone.enabled` | `true` | Phone typing/remote page | always on |
| — | — | "Show pairing code", "New pairing code" (signs out paired phones) | — |

### 9. Security and privacy
| Key | Default | Notes | Prototype |
|---|---|---|---|
| — | — | **Disk encryption** status: "Not protected" / "Encrypting… 43 %" / "Encrypted: passphrase + 1 network key" | phases 5a–6 |
| — | — | **Encrypt this box**: passphrase (typed twice; shown as dots, with a "show" toggle), optional network unlock (Tang URLs, thumbprint shown to confirm), optional "use Wi-Fi at boot". [encryption.md](encryption.md) | |
| — | — | Change passphrase · Add/remove network unlock · Wi-Fi at boot on/off · "Print recovery info" (QR to save the passphrase hint and LUKS details on your phone; never the passphrase itself) | |
| `privacy.weather` | `on` | Off: no calls to Open-Meteo | — |

### 10. Updates
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `updates.mode` | `automatic` | `automatic`: download and install when idle. `manual`: check and notify; install from here | `mtv-update` by hand |
| `updates.channel` | `stable` | `stable`, `beta` | — |
| `updates.window` | `02:00-06:00` | Preferred install hours (automatic mode) | — |
| `updates.os` | `security` | Ubuntu updates: `security` (unattended-upgrades, default), `all`, `off`. Flatpak apps update weekly | `20auto-upgrades`, flatpak timer |
| `updates.source` | `Supermaxman/couchbox` | For forks; needs a matching signing key | — |
| — | — | Version, "Check now", "Install now", what's new (release notes), history, **Roll back to x.y.z** | |

### 11. System
| Key | Default | Notes | Prototype |
|---|---|---|---|
| `system.swap_gb` | `8` (NVMe) / `2` (SD) | Swap file size | `MTV_SWAP_GB` |
| `system.logs_mb` | `200` | journald cap | journald.conf |
| — | — | About (version, base OS, hardware, temperature, throttling), storage, memory | `mtv-check` |
| — | — | Run checks (the `couchbox doctor` results on screen), Restart home screen, Reboot | `mtv-check` |
| — | — | Back up or restore settings: opens a temporary single-phone-authorized `/backup` page on port 8791 (QR code or 8-character code) to download or safe-merge portable viewer preferences with a diff preview and explicit OK confirmation on the TV. Secrets, credential-bearing URLs, device identity, access/parental controls, and security/update trust settings always stay on the box | — |
| — | — | Factory reset: keep Wi-Fi? (yes/no). Wipes settings, secrets, app logins; keeps encryption keys only if you choose | — |
| — | — | Open-source licenses | — |

## Settings that stay internal

These are not user settings. They're fixed in the package and documented in code:
- the TV user's name (`tv`);
- the admin user (Imager creates it, or there is none);
- DevTools ports;
- service ports.
