#!/bin/bash
# A dev box's serial console, through a Raspberry Pi Debug Probe (docs/dev-box.md#remote-console-and-power).
#
#   ci/box-console.sh HOST [tail [LINES]]   the console's last lines (default 50)
#   ci/box-console.sh HOST boot             everything since the box last started
#   ci/box-console.sh HOST follow           live, until Ctrl-C
#   ci/box-console.sh HOST install          set up the recording on the computer the probe is in
#
# The console shows what the screen can't when a start fails: the bootloader, the kernel, an
# emergency shell. A service on the probe's computer records it all the time, so the last failed
# start is always there to read. HOST's settings: ci/box-lib.sh.
set -euo pipefail
here=$(dirname "$0")
# shellcheck source=ci/box-lib.sh
. "$here/box-lib.sh"
[[ $# -ge 1 && $1 != -* ]] || { sed -n '2,10p' "$0" >&2; exit 2; }
box_load "$1"
cmd=${2:-tail}
box_need console

case $cmd in
  tail)
    box_console_since 0 | tail -n "${3:-50}"
    ;;
  boot)
    # The Pi's bootloader prints its banner first on every start.
    box_console_since 0 | awk '/RPi: BOOTLOADER/ {buf = ""} {buf = buf $0 "\n"} END {printf "%s", buf}'
    ;;
  follow)
    box_console_ssh -t "sudo tail -n 20 -f $(printf %q "$CONSOLE_LOG")"
    ;;
  install)
    unit=couchbox-console-$BOX
    # shellcheck disable=SC2016  # expanded on the probe's computer
    box_console_ssh sudo bash -s -- "$unit" "$CONSOLE_DEV" "$CONSOLE_LOG" <<'PROBE'
set -euo pipefail
unit=$1 dev=$2 log=$3
[ -e "$dev" ] || { echo "no $dev here: is the probe plugged in?" >&2; exit 1; }
if pids=$(fuser "$dev" 2>/dev/null) && [ -n "$pids" ] && ! systemctl is-active -q "$unit"; then
  echo "something else has $dev open (PIDs$pids): stop it first, two readers split the console" >&2
  exit 1
fi
install -d -m 755 "$(dirname "$log")"
cat >"/etc/systemd/system/$unit.service" <<UNIT
[Unit]
Description=Record a Couchbox dev box's serial console to $log

[Service]
ExecStart=/bin/sh -c 'stty -F $dev 115200 raw -echo && exec cat $dev >>$log'
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
cat >"/etc/logrotate.d/$unit" <<ROTATE
$log {
  size 5M
  rotate 2
  copytruncate
  missingok
  notifempty
}
ROTATE
systemctl daemon-reload
systemctl enable --now "$unit.service"
systemctl restart "$unit.service"
sleep 1
systemctl is-active "$unit.service"
PROBE
    echo "recording $BOX's console to $CONSOLE_HOST:$CONSOLE_LOG"
    ;;
  *)
    sed -n '2,10p' "$0" >&2
    exit 2
    ;;
esac
