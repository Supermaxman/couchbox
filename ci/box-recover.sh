#!/bin/bash
# Bring back a dev box that stopped answering, with nobody at it (docs/dev-box.md#remote-console-and-power).
#
#   ci/box-recover.sh HOST [--force]
#
# If `ssh HOST` answers, there's nothing to do (--force restarts it anyway: a clean shutdown,
# then a power cycle). Otherwise it saves the console's last lines, cuts the power for 10 s and
# watches the box start on the console, until the login prompt and SSH answering again. An
# emergency shell or no start gets one more power cycle. When that fails too, it prints what
# the console showed and exits 1. Everything it saw is in build/box-recover/HOST-<time>/ (or $OUT).
set -euo pipefail
here=$(dirname "$0")
# shellcheck source=ci/box-lib.sh
. "$here/box-lib.sh"
[[ $# -ge 1 && $1 != -* ]] || { sed -n '2,10p' "$0" >&2; exit 2; }
box_load "$1"
FORCE=0
[[ ${2:-} == --force ]] && FORCE=1
box_need power
out=${OUT:-build/box-recover/$BOX-$(date +%Y%m%d-%H%M%S)}
mkdir -p "$out"

if ssh -o ConnectTimeout=10 -o BatchMode=yes "$BOX" true 2>/dev/null; then
  if [[ $FORCE == 0 ]]; then
    echo "$BOX answers over SSH: nothing to recover (--force restarts it anyway)"
    exit 0
  fi
  echo "$BOX answers: shutting it down first"
  offset=0
  box_has_console && offset=$(box_console_offset)
  ssh "$BOX" 'sudo systemd-run --on-active=2 --quiet systemctl poweroff'
  for _ in $(seq 24); do
    sleep 5
    if box_has_console; then
      box_console_since "$offset" | grep -aq 'reboot: Power down' && break
    elif ! ssh -o ConnectTimeout=5 -o BatchMode=yes "$BOX" true 2>/dev/null; then
      sleep 15 # SSH goes before the system has finished stopping
      break
    fi
  done
fi

if box_has_console; then
  box_console_since 0 | tail -n 200 >"$out/console-before.txt"
  echo "--- $BOX's console, last lines before the power cycle (all in $out/console-before.txt):"
  grep -av 'brcmf_set_channel' "$out/console-before.txt" | tail -n 15
  echo "---"
fi

for try in 1 2; do
  offset=0
  box_has_console && offset=$(box_console_offset)
  box_power_cycle 10
  echo "$BOX: power cycled ($try of 2), watching it start"
  if box_has_console; then
    result=0
    box_console_wait "$offset" 300 || result=$?
    box_console_since "$offset" >"$out/console-start-$try.txt"
    case $result in
      0) echo "$BOX reached its login prompt" ;;
      3) echo "$BOX stopped in an emergency shell or a kernel panic"; continue ;;
      *) echo "$BOX didn't start within 5 minutes"; continue ;;
    esac
  fi
  if box_wait_ssh 180; then
    echo "$BOX is back: SSH answers"
    exit 0
  fi
  echo "$BOX started but SSH doesn't answer"
done

echo "$BOX didn't come back after two power cycles." >&2
if box_has_console; then
  echo "--- what its console showed on the last start ($out/console-start-2.txt):" >&2
  grep -av 'brcmf_set_channel' "$out/console-start-2.txt" | tail -n 40 >&2
fi
exit 1
