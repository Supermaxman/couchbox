# A dev box

A dev box is a second Couchbox that stays on all the time for development. You push changed files onto it from a checkout over SSH, run the box checks against it, and capture its screen, with nobody at it. It's also the box for the fresh-hardware test ([hardware-test.md](hardware-test.md), milestone M8).

Keep it separate from the box your household watches. Pushed files and scripted remote presses don't belong on a TV someone is using.

- [Hardware](#hardware)
- [Set it up](#set-it-up)
- [The accounts on the box](#the-accounts-on-the-box)
- [The dev loop](#the-dev-loop)
- [Testing the setup again](#testing-the-setup-again)
- [Remote console and power](#remote-console-and-power)
- [Screenshots and recordings](#screenshots-and-recordings)
- [Running all the time](#running-all-the-time)

## Hardware

Use the [reference hardware](design/first-boot.md#reference-hardware), so that what passes on the dev box passes on a user's box. On a box that never turns off, these parts matter:
- **The official 27 W power supply.** Weaker supplies cause undervoltage under load, and the Pi slows itself down.
- **The Active Cooler.** Without it, long playback throttles.
- **Ethernet.** SSH and pushes don't depend on Wi-Fi.
- **A Raspberry Pi Debug Probe and a Shelly smart plug** (optional, about $30 together), so a box that stops answering comes back without anyone at it: [Remote console and power](#remote-console-and-power).

A PC monitor works as its screen. It has no HDMI-CEC, so the TV-remote and TV power checks (CEC) need a real TV.

## Set it up

1. **Install it the way a user would**, from the latest release image: follow [the install guide](install.md). Don't build your own image. The release image is what users get, and anything not released yet gets pushed over SSH.
2. **Updates: Manual.** Settings → Updates → Updates: Manual. The automatic updater installs every new release when the box is idle, and a dev box is idle most of the time. That would overwrite the files you pushed. With Manual, Settings → Updates shows "Update available" and you install it when you're ready.
   - **Channel: beta**, if the box should also get prereleases (`vX.Y.Z-beta.N`, from the Beta release workflow) to test before a stable release. They show up as available too, and wait for you.
3. **SSH.** Settings → Remote access → SSH: on. Then **Add a key**, pasting your public key. Open the phone page to paste it from a computer or phone. SSH is post-quantum: it takes `ssh-mldsa44-ed25519 …` keys only, made with OpenSSH 10.6 or later (`ssh-keygen -t mldsa44-ed25519`), and older SSH clients can't connect.

   You log in as **admin**: `ssh admin@<name>.local`. It takes keys only, never a password.
4. **Tailscale (optional)**, to reach it from outside your network: Settings → Remote access → Tailscale, then sign in with the QR code. SSH then works on its Tailscale name too.
5. **A short name for it** in `~/.ssh/config` on your computer, so the scripts can use it:
   ```
   Host couchbox-dev
       HostName <name>.local
       User admin
   ```
6. **YouTube: sign in with a test Google account**, not your own. The box check signs in by default (YouTube bot-checks a box that starts many guest streams), it fills that account's History with test plays, and `--menu-test` saves to and removes from its Watch later. `--profile guest` runs without an account.

## The accounts on the box

| Account | What it's for |
|---|---|
| `tv` | The TV session: Plasma, the apps, PipeWire. Logs in by itself. Its user ID differs between boxes: `id -u tv` |
| `admin` | SSH. Keys only (its password is locked), and sudo without a password |
| (Imager's user) | Only if you set a user name in Raspberry Pi Imager. Couchbox doesn't use it |

To run something in the TV session, as `tv`, with its session bus and display:

```sh
u=$(id -u tv)
sudo -u tv env XDG_RUNTIME_DIR=/run/user/$u DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$u/bus WAYLAND_DISPLAY=wayland-0 <command>
```

The remote and the screen tools need no wrapper: `/usr/lib/couchbox/bin/couchbox-remote down ok`.

## The dev loop

No package and no CI run for each change. Push files from a checkout, run the check on the box, and release once at the end.

```sh
ci/box-push.sh couchbox-dev          # this checkout onto the box
ci/box-check.sh couchbox-dev         # the YouTube app's box check; results in build/box-check/
ci/box-check.sh couchbox-dev --perf  # any ci/yt-box-check.py arguments pass through
```

- **`ci/box-push.sh HOST [CHECKOUT]`** copies the Python package (`src/couchbox`), the YouTube app (`ui/youtube`, `bin/couchbox-yt`, its cast service), CouchKit and the settings schema over the installed ones. The next launch of the app picks them up. It records the commit in `/var/lib/couchbox/state/yt-dev`.
- **`ci/box-check.sh HOST [ARGS…]`** copies `ci/yt-box-check.py` to the box and runs it there, muted, then pulls the screenshots and results to `build/box-check/HOST-<time>/` (or `$OUT`). It refuses (exit 3) while someone is using the box: a remote press in the last 10 minutes, an app in front other than the home screen or YouTube, sound playing, or a Frigate pop-up. `FORCE=1` skips the 10 minutes.
- **Push a checkout that has everything already on the box.** A push replaces whole files, so pushing a branch without another branch's changes that you pushed earlier takes those changes off the box.
- **Undo a push** by reinstalling the release's package, then checking that nothing differs from it:
  ```sh
  v=$(couchbox version)
  curl -fLO https://github.com/Supermaxman/couchbox/releases/download/v$v/couchbox_${v}_arm64.deb
  sudo apt install --reinstall ./couchbox_${v}_arm64.deb
  sudo rm -f /var/lib/couchbox/state/yt-dev
  dpkg --verify couchbox   # no output: the box runs the release as shipped
  ```
- **Releases:** with updates on Manual, a new release never lands on the box by itself. Install it from Settings → Updates (or `couchbox update install`) when you're ready. It replaces everything you pushed.

## Testing the setup again

Keep a USB stick in one of the box's blue ports and the Ethernet cable in: the stick is the box's installer, and Ethernet is always the way back in. Nothing here needs anyone at the box.

```sh
ci/box-reset.sh couchbox-dev --quick --keep-remote      # setup from Hello again, in about two minutes
ci/box-reset.sh couchbox-dev --image latest --preseed couchbox.toml --keys ~/.ssh/id_mldsa44_ed25519.pub
ci/box-wifi-check.sh couchbox-dev MyWiFi wifi-password.txt --hotspot --scan-from laptop
```

- **`--quick`** clears the setup's progress, saved Wi-Fi and (without `--keep-remote`) the paired remotes, then restarts. The system and its apps stay.
- **`--image VERSION|latest`** is a first start as on a new box: it writes that release onto the stick (checked against its published checksum), adds the preseed and the admin keys, blanks the SSD's partition table and start-up partition, and restarts at once. The Pi tries the SSD before USB, so the box starts from the stick, and the setup runs from Hello, Install to SSD included. The preseed needs `[ssh] keys` (SSH is off on a new box) and, to find the box on Tailscale, a `[tailscale] auth_key`.
- **`box-wifi-check.sh`** joins a Wi-Fi network the way the setup does, with Ethernet off, checks it's online over Wi-Fi, and (`--hotspot`) starts the setup's own Wi-Fi while another Linux host with Wi-Fi scans for it on a timer. A timer on the box brings Ethernet back whatever happens (`--lifeline MINUTES`). The password is read from a file and never put on a command line.
- Drive the setup's screens with `couchbox-remote` and check each one with a screenshot (below). Only pairing a remote needs a hand on it.

## Remote console and power

Two cheap parts make the dev box recoverable from anywhere. The console shows why a start failed (the bootloader, the kernel, an emergency shell), which the screen and SSH can't. The plug cuts the power when the box doesn't answer at all.

- **Console: a [Raspberry Pi Debug Probe](https://www.raspberrypi.com/products/debug-probe/).** Its 3-pin cable goes into the Pi 5's UART socket, between the two micro-HDMI ports, and its USB end into a computer that's always on. Couchbox already writes its console there (`console=serial0,115200`), with a login prompt once the box has started.
- **Power: a Shelly Gen2 or later smart plug** (Plug US Gen4, Plug S Gen3, …) on your Wi-Fi, with the box's power supply in it. The scripts use its local HTTP API, without the cloud. In the Shelly app, check it's on your network (Settings → Device information shows its IP address).
  - Put the plug where its Wi-Fi is good: on a weak signal it drops most requests. `ci/box-power.sh HOST status` shows its signal.
  - Set it to come back on after a power cut: `curl "http://PLUG/rpc/Switch.SetConfig?id=0&config=%7B%22initial_state%22%3A%22on%22%7D"`. It comes back off by default, which leaves the box dark.
  - A factory reset only works in the first minute after plugging the plug into the wall (hold its button 10 s). At other times the button only turns the outlet on or off.

Tell the scripts about them in a file on your computer, outside the repo: `~/.config/couchbox/boxes/HOST.env`, where HOST is the name you give the scripts.

```sh
POWER_PLUG=192.168.1.50      # the plug's IP address
POWER_VIA=lan-host           # optional: an ssh host on the plug's network, if this computer can't reach it
CONSOLE_HOST=probe-host      # the ssh host the probe is plugged into (with sudo)
CONSOLE_DEV=/dev/serial/by-id/usb-Raspberry_Pi_Debug_Probe__CMSIS-DAP__<serial>-if01
```

Then, once, start the recording on the probe's computer: a service that writes the console to `/var/log/couchbox-console/HOST.log` all the time (rotated at 5 MB), so the last failed start is always there to read.

```sh
ci/box-console.sh couchbox-dev install
```

Using them:

```sh
ci/box-console.sh couchbox-dev            # the console's last 50 lines (tail N for more)
ci/box-console.sh couchbox-dev boot       # everything since the box last started
ci/box-console.sh couchbox-dev follow     # live
ci/box-power.sh couchbox-dev status       # on or off, the power it draws, the plug's Wi-Fi signal
ci/box-power.sh couchbox-dev cycle        # off for 10 s, then back on by itself
ci/box-recover.sh couchbox-dev            # bring back a box that doesn't answer
```

- **`box-recover.sh HOST`** is for a box that stopped answering. It saves the console's last lines, cuts the power for 10 s and watches the box start on the console, until the login prompt and SSH answering again (about a minute). An emergency shell, or no start in 5 minutes, gets one more power cycle. If that fails too, it prints what the console showed. Everything it saw is in `build/box-recover/`. If the box still answers, it does nothing. `--force` restarts it anyway: a clean shutdown first, then the power cycle.
- **`box-power.sh cycle`** has the plug turn itself back on, so a lost reply can't leave the box off. Use it on a box that answers only after shutting it down (`--force` does both).
- **`box-reset.sh --image`** watches the box start from the stick on the console, and power-cycles it once if the start hangs or stops in an emergency shell.

## Screenshots and recordings

```sh
ssh couchbox-dev /usr/lib/couchbox/bin/couchbox-screenshot --width 960 /tmp/shot.png
scp couchbox-dev:/tmp/shot.png .
ssh couchbox-dev /usr/lib/couchbox/bin/couchbox-record start --remote "wait:1 down ok wait:3"
```

The recipes for clips, and the limits, are in [recording.md](recording.md). The remote's buttons are in [ci-and-testing.md](design/ci-and-testing.md#on-the-box-the-remote-screenshots-and-recordings).

## Running all the time

- **Temperature and power:** `vcgencmd get_throttled` should say `throttled=0x0`. Anything else means undervoltage or overheating since the last start. `vcgencmd measure_temp` shows the chip's temperature. Settings → System → Fan: Quiet (the default) lets the chip reach about 80 °C before the fan speeds up. Normal is the Pi's own, cooler curve.
- **Logs:** the journal is kept across restarts, up to Settings → System → Log space (200 MB by default). Raise it for a dev box, to keep a few weeks: `sudo couchbox config set system.logs_mb 1000`. Then `journalctl -b -1 -u 'couchbox*'` shows the previous start.
- **Health:** `couchbox doctor` checks the whole box. Settings → System → Run checks shows the same.
- **The screen stays on.** Couchbox never blanks it, so screenshots and recordings always have a picture. Apps close by themselves after an hour unused (Settings → System).
