# shellcheck shell=bash
# Shared by box-console.sh, box-power.sh, box-recover.sh and box-reset.sh: a dev box's remote
# console and power (docs/dev-box.md#remote-console-and-power). Source it; don't run it.
#
# Each box's settings live outside the repo, in ~/.config/couchbox/boxes/HOST.env (HOST as you
# pass it to the scripts; $COUCHBOX_BOXES overrides the directory):
#
#   POWER_PLUG=192.168.1.50     a Shelly Gen2 or later smart plug the box's power supply is in
#   POWER_VIA=lan-host          optional: an ssh host on the plug's network that sends its commands
#   CONSOLE_HOST=probe-host     the ssh host the Raspberry Pi Debug Probe is plugged into (sudo)
#   CONSOLE_DEV=/dev/serial/by-id/usb-Raspberry_Pi_Debug_Probe__CMSIS-DAP__<serial>-if01
#   CONSOLE_LOG=/var/log/couchbox-console/HOST.log   (the default; written by `box-console.sh HOST install`)

box_load() {
  BOX=$1
  POWER_PLUG="" POWER_VIA="" CONSOLE_HOST="" CONSOLE_DEV="" CONSOLE_LOG=""
  local f=${COUCHBOX_BOXES:-$HOME/.config/couchbox/boxes}/$BOX.env
  # shellcheck disable=SC1090  # the box's own settings
  [[ -f $f ]] && . "$f"
  CONSOLE_LOG=${CONSOLE_LOG:-/var/log/couchbox-console/$BOX.log}
  BOX_ENV=$f
}

box_has_power() { [[ -n $POWER_PLUG ]]; }
box_has_console() { [[ -n $CONSOLE_HOST && -n $CONSOLE_DEV ]]; }

box_need() {
  local what=$1
  if [[ $what == power ]] && ! box_has_power; then
    echo "$BOX has no power plug set up: add POWER_PLUG to $BOX_ENV (docs/dev-box.md#remote-console-and-power)" >&2
    exit 2
  fi
  if [[ $what == console ]] && ! box_has_console; then
    echo "$BOX has no console set up: add CONSOLE_HOST and CONSOLE_DEV to $BOX_ENV (docs/dev-box.md#remote-console-and-power)" >&2
    exit 2
  fi
}

# The plug's RPC (Shelly Gen2+: GET /rpc/<Method>?<params>), retried: a plug on weak Wi-Fi drops
# requests. Prints the JSON answer.
box_plug() {
  local url="http://$POWER_PLUG/rpc/$1" out t
  for t in 1 2 3 4 5; do
    if [[ -n $POWER_VIA ]]; then
      out=$(ssh -o ConnectTimeout=10 "$POWER_VIA" "curl -fsS -m 15 $(printf %q "$url")" 2>/dev/null) || out=""
    else
      out=$(curl -fsS -m 15 "$url" 2>/dev/null) || out=""
    fi
    if [[ -n $out ]]; then
      echo "$out"
      return 0
    fi
    sleep "$t"
  done
  echo "the power plug $POWER_PLUG didn't answer ($1)" >&2
  return 1
}

# Cut the power for SECONDS, then the plug turns it back on by itself (so a lost answer can't
# leave the box off).
box_power_cycle() {
  box_plug "Switch.Set?id=0&on=false&toggle_after=${1:-10}" >/dev/null
}

box_console_ssh() { ssh -o ConnectTimeout=10 "$CONSOLE_HOST" "$@"; }

# The console log's size now: pass it to box_console_wait to watch only what comes after.
box_console_offset() {
  box_console_ssh "sudo stat -c %s $(printf %q "$CONSOLE_LOG") 2>/dev/null || echo 0"
}

# The console log from byte OFFSET on, readable: no carriage returns or terminal escapes.
box_console_since() {
  box_console_ssh "sudo tail -c +$(($1 + 1)) $(printf %q "$CONSOLE_LOG")" |
    tr -d '\r\000' | sed -E 's/\x1b\[[0-9;?!]*[A-Za-z]//g; s/\x1b\][^\\]*\\//g; s/\x1bP[^\\]*\\//g; s/\x1b[78]//g'
}

# Watch the console from OFFSET for up to SECONDS. Returns 0 at the login prompt (the box
# started), 3 in an emergency shell or a kernel panic, 1 if neither came in time.
box_console_wait() {
  local offset=$1 end=$((SECONDS + $2)) text
  while ((SECONDS < end)); do
    text=$(box_console_since "$offset" 2>/dev/null || true)
    if grep -aqiE 'emergency mode|emergency shell|give root password|kernel panic' <<<"$text"; then
      return 3
    fi
    if grep -aqE ' login: ?' <<<"$text"; then
      return 0
    fi
    sleep 5
  done
  return 1
}

# Wait up to SECONDS for `ssh HOST` to answer.
box_wait_ssh() {
  local end=$((SECONDS + $1))
  while ((SECONDS < end)); do
    ssh -o ConnectTimeout=5 -o BatchMode=yes "$BOX" true 2>/dev/null && return 0
    sleep 5
  done
  return 1
}
