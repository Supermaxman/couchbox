#!/bin/bash
# A dev box's power, through a Shelly smart plug (docs/dev-box.md#remote-console-and-power).
#
#   ci/box-power.sh HOST status            on or off, the power it draws, the plug's Wi-Fi signal
#   ci/box-power.sh HOST on | off
#   ci/box-power.sh HOST cycle [SECONDS]   off for SECONDS (default 10), then back on by itself
#
# Cutting the power is what you do when the box doesn't answer. When it does, shut it down
# first (box-recover.sh --force does both). HOST's settings: ci/box-lib.sh.
set -euo pipefail
here=$(dirname "$0")
# shellcheck source=ci/box-lib.sh
. "$here/box-lib.sh"
[[ $# -ge 2 && $1 != -* ]] || { sed -n '2,9p' "$0" >&2; exit 2; }
box_load "$1"
box_need power

case $2 in
  status)
    sw=$(box_plug "Switch.GetStatus?id=0")
    wifi=$(box_plug "Wifi.GetStatus" || echo '{}')
    jq -rn --argjson s "$sw" --argjson w "$wifi" \
      '"\(if $s.output then "on" else "off" end), \($s.apower) W; plug Wi-Fi \($w.rssi // "?") dBm on \($w.ssid // "?")"'
    ;;
  on) box_plug "Switch.Set?id=0&on=true" >/dev/null && echo "$BOX: power on" ;;
  off) box_plug "Switch.Set?id=0&on=false" >/dev/null && echo "$BOX: power off" ;;
  cycle)
    box_power_cycle "${3:-10}"
    echo "$BOX: power off for ${3:-10} s, then on"
    ;;
  *)
    sed -n '2,9p' "$0" >&2
    exit 2
    ;;
esac
