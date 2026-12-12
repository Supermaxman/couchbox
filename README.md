# Couchbox

**An open-source TV box you own end to end.** Couchbox turns a Raspberry Pi 5 into a TV box you control with a remote. It replaces a Fire TV Stick or Roku. One HDMI cable to the TV carries the picture, the sound and HDMI-CEC, so the TV turns on and off with the box.

> **Status: preview.** The code is ported from a prototype that runs a real TV every day, and CI builds and tests it, including a bootable image. Fresh-hardware validation (milestone M8) comes before 1.0. See [docs/PLAN.md](docs/PLAN.md).

## Install

**→ [The install guide](docs/install.md)**. It takes about 20 minutes, with no keyboard or monitor:
1. Write Couchbox onto a USB stick with Raspberry Pi Imager.
2. Plug the stick into the Pi and the Pi into the TV.
3. Follow the setup on the TV, using the TV's remote, a Fire TV remote or your phone (scan the QR code). The setup copies Couchbox onto the SSD for you.

## What it does

- **Flash and go.** You write the image to a USB stick, plug the box into the TV, and follow the on-screen setup with your TV's remote, a Fire TV remote or your phone. The setup installs Couchbox onto the SSD. You don't need a keyboard, a monitor, SSH or a config file.
- **TV interface:** KDE Plasma Bigscreen on Ubuntu, with a home row you can reorder and hide apps in. It shows a clock and the weather, and under the apps a Continue watching row: what's part-watched in Jellyfin, Dropout, 2nd Try, Nebula and YouTube, and followed Twitch channels that are live, newest first; OK resumes it in its app.
- **Apps:**
  - YouTube: Couchbox's own TV app in YouTube's TV look (Who's watching, Home, Search, Subscriptions, Library, Shorts, live streams with rewind, comments, the card menu, Cast from phones), with no ads and VacuumTube's extras (SponsorBlock, DeArrow, Return YouTube Dislike, Hide Shorts), Restricted mode with a parent code, and captions always on if you like ([how it works](docs/design/youtube.md)); VacuumTube stays as a fallback in Settings → Apps → YouTube app;
  - Jellyfin with hardware HEVC decoding on the Pi 5 and [SyncPlay for watching together](#watch-together-with-jellyfin);
  - native TV apps for Seerr, Frigate (your cameras: live view, alerts, recordings, and a camera popping up over whatever is on when it sees someone), Spotify (search, your library, playlists, played on the TV; bring your own Spotify developer app and Premium), Maps (drive times, directions, when to leave; OpenStreetMap, or Google with your key), Twitch (chat overlay, emotes), Nebula, Dropout and 2nd Try;
  - Search: Google and the pages it finds, made for the remote (link-hopping, a reader view, and assistant summaries when the assistant is set up), with "On this TV" above the results: the same search in Jellyfin, Movies & TV, Dropout, 2nd Try, Nebula, Twitch and YouTube, each opening in its app;
  - any website as a remote-friendly web app;
  - AirPlay and FCast receivers.
- **Remotes:**
  - The Fire TV remote pairs over Bluetooth. Its mic and its TV power and volume keys work.
  - The TV's own remote works over CEC.
  - A phone page lets you type and dictate, and send a link to the TV: YouTube, Twitch, Nebula, Dropout and Jellyfin links play in their apps (from an iPhone's Share button too, with a Shortcut the page explains).
- **Settings on the TV for everything:**
  - Wi-Fi, time zone and location, and the home screen layout;
  - media servers (Jellyfin, Seerr) and cameras (Frigate);
  - voice (any OpenAI-compatible speech-to-text and model endpoint);
  - Tailscale, SSH, disk encryption (with Tang network unlock, over Wi-Fi too);
  - updates.
- **Moments:** teach the TV something by showing it. While a video, show or stream plays, hold the mic and say "remember this as pet music"; then "play pet music", its tile on the home row or a button on the phone page starts it again, with its own volume, repeat and a dark screen if you want one. Settings → Moments changes them.
- **A morning show:** each morning until noon, a tile at the front of the home row plays about a minute and a half, silent with captions, made overnight: yesterday's backyard sped up, the night's camera moments and the pets' best (Frigate), the radar with today's forecast, and new videos from your YouTube subscriptions. OK on a moment opens it in the Frigate app, OK on a video plays it.
- **Customizable home row:** reorder, hide, rename apps, add websites as apps (Settings → Home screen, or hold OK on a tile).
- **Everything optional:** with no AI endpoint, no Jellyfin, no Tailscale and no encryption, it's still a complete TV box. Each of those turns on in Settings when you want it.
- **Updates:** signed releases from GitHub Releases. Updates install automatically when you're not watching, which is the default, or only when you choose (Manual). You can roll back to the previous version.

## Watch together with Jellyfin

Sign in to the same Jellyfin server on Couchbox and in your phone's browser. Both viewers need access to the movie or episode and permission to use SyncPlay.

1. On the TV, open Jellyfin and choose **SyncPlay** (the people icon) → **New group**.
2. On the phone, tap **SyncPlay** and choose the TV viewer's group.
3. Start the movie or episode on either screen. You can both pause, resume and seek. Choose **SyncPlay** → **Leave group** to watch separately again.

## Hardware

Couchbox targets the **Raspberry Pi 5 (8 GB recommended)** with an NVMe SSD on the M.2 HAT+ (or an SD card), the Active Cooler, the official 27 W power supply and a micro-HDMI to HDMI cable. The full reference list is in [docs/design/first-boot.md](docs/design/first-boot.md#reference-hardware).

## Docs

| Doc | What |
|---|---|
| [docs/install.md](docs/install.md) | **Install**: USB stick → TV → phone or remote, step by step, with troubleshooting |
| [docs/hardware-test.md](docs/hardware-test.md) | The checklist for testing a release on fresh hardware |
| [docs/recording.md](docs/recording.md) | Recording the TV screen: clips for the README and release notes, screenshots |
| [docs/dev-box.md](docs/dev-box.md) | A second box for development: SSH, Manual updates, pushing a checkout onto it, the box checks |
| [docs/PLAN.md](docs/PLAN.md) | The plan: goals, decisions, milestones with done-when criteria, risks, progress |
| [docs/design/architecture.md](docs/design/architecture.md) | Components, processes, privilege and security model, file layout |
| [docs/design/settings.md](docs/design/settings.md) | Every setting, the Settings app, and home screen customization |
| [docs/design/first-boot.md](docs/design/first-boot.md) | From a fresh Pi to a working TV: image, preseed, setup wizard, remote pairing |
| [docs/design/image-and-packaging.md](docs/design/image-and-packaging.md) | Debian packages, the flashable image, the installer for existing Ubuntu |
| [docs/design/updates-and-releases.md](docs/design/updates-and-releases.md) | Versioning, releases, signing, the on-device updater, rollback |
| [docs/design/encryption.md](docs/design/encryption.md) | Optional disk encryption, Tang network unlock, Wi-Fi at boot |
| [docs/design/ci-and-testing.md](docs/design/ci-and-testing.md) | CI/CD pipelines and the test plan, from unit tests to hardware |
| [docs/design/porting.md](docs/design/porting.md) | What moves over from the prototype, what changes, what's dropped; licensing |

## Unofficial clients

Couchbox includes **unofficial** TV clients for services that have no Linux TV app:
- Twitch;
- Nebula;
- Dropout and 2nd Try (Vimeo OTT).

These clients are not affiliated with or endorsed by those services, and they use your own account. Service names and logos belong to their owners and are used only to identify the services.

## License

Apache License 2.0 (see [LICENSE](LICENSE)). The files that change KDE Plasma Bigscreen's home screen keep their upstream GPL-2.0-or-later or LGPL-2.0-or-later license. [NOTICE](NOTICE) lists these and other third-party parts.
