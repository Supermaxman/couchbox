#!/bin/bash
# Build the Couchbox image: Ubuntu 26.10 for Raspberry Pi + the Couchbox packages.
#   sudo image/build-image.sh VERSION DEBDIR OUTDIR [--luks]
# Runs natively on arm64 (GitHub's ubuntu-24.04-arm runners): loop devices, chroot, no emulation.
#   DEBDIR   couchbox_*.deb (and couchbox-media_*.deb if built)
#   OUTDIR   gets couchbox-VERSION-rpi5.img.xz and its .sha256
#   --luks   (planned) root on LUKS2 opened by the image key, "not protected" until Settings →
#            Security encrypts it (docs/design/encryption.md). Waits for the hardware test (M6a).
set -euo pipefail
VERSION=$1 DEBS=$(readlink -f "$2") OUT=$(readlink -f "$3")
if [[ ${4:-} == --luks ]]; then
  echo "--luks (root on LUKS2 from the start) waits for the hardware test of online re-encryption (M6a)." >&2
  exit 2
fi
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=/dev/null
. "$HERE/base.lock"
CACHE=${COUCHBOX_IMAGE_CACHE:-/var/cache/couchbox-image}
W=$(mktemp -d /tmp/couchbox-image.XXXX)
R=$W/root
SIZE=${COUCHBOX_IMAGE_SIZE:-9G}
step() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
cleanup() {
  set +e
  for m in boot/firmware dev/pts dev proc sys run; do mountpoint -q "$R/$m" && umount -l "$R/$m"; done
  mountpoint -q "$R" && umount -l "$R"
  [[ -n ${LOOP:-} ]] && losetup -d "$LOOP"
  rm -rf "$W"
}
trap cleanup EXIT
[[ $EUID -eq 0 ]] || { echo "run as root"; exit 1; }
[[ $(uname -m) == aarch64 ]] || { echo "build on arm64"; exit 1; }
ls "$DEBS"/couchbox_*.deb >/dev/null
for t in xz losetup parted e2fsck resize2fs rsync cryptsetup curl; do command -v $t >/dev/null || NEED=1; done
command -v zerofree >/dev/null || NEED=1
[[ -z ${NEED:-} ]] || apt-get install -y -qq xz-utils parted e2fsprogs rsync cryptsetup-bin curl zerofree >/dev/null
for i in $(seq 0 31); do [[ -e /dev/loop$i ]] || mknod -m 660 "/dev/loop$i" b 7 "$i"; done

step "Base: $(basename "$BASE_URL")"
mkdir -p "$CACHE" "$OUT"
base=$CACHE/$(basename "$BASE_URL")
if [[ ! -f $base ]] || ! echo "$BASE_SHA256  $base" | sha256sum -c --quiet; then
  curl -fL --retry 3 -o "$base.part" "$BASE_URL" && mv "$base.part" "$base"
  echo "$BASE_SHA256  $base" | sha256sum -c --quiet || { echo "!! base image checksum mismatch"; exit 1; }
fi
img=$W/couchbox.img
xz -dc -T0 "$base" > "$img"
truncate -s "$SIZE" "$img"
parted -s "$img" resizepart 2 100%
LOOP=$(losetup -f -P --show "$img")
partprobe "$LOOP" 2>/dev/null || true
BOOT=${LOOP}p1 ROOTP=${LOOP}p2
e2fsck -fy "$ROOTP" >/dev/null || [[ $? -le 1 ]]
resize2fs "$ROOTP" >/dev/null

step "Chroot"
mkdir -p "$R"
mount "$ROOTP" "$R"
mkdir -p "$R/boot/firmware"         # systemd makes mount points at boot; the image may not have it
mount "$BOOT" "$R/boot/firmware"
for m in dev dev/pts proc sys run; do mount --bind "/$m" "$R/$m"; done
cp --remove-destination /etc/resolv.conf "$R/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$R/usr/sbin/policy-rc.d"; chmod 755 "$R/usr/sbin/policy-rc.d"
mkdir -p "$R/tmp/debs" && cp "$DEBS"/*.deb "$R/tmp/debs/"
in_root() { chroot "$R" env DEBIAN_FRONTEND=noninteractive COUCHBOX_IMAGE_BUILD=1 LANG=C.UTF-8 "$@"; }
# The newest Tailscale whose package has been out for 24 hours, by the date Tailscale's site gives the
# file. Without a date it stops rather than guess. The arguments go before apt (the image's chroot).
day_old_tailscale() {
  local v url t
  for v in $("$@" apt-cache madison tailscale | awk '/pkgs\.tailscale\.com/ {print $3}'); do  # newest first
    url=$("$@" apt-get download --print-uris "tailscale=$v" | cut -d"'" -f2)
    t=$(curl -fsSLI --retry 3 "$url" | tr -d '\r' | sed -n 's/^last-modified: *//Ip')
    t=$([[ -n $t ]] && date -d "$t" +%s) || { echo "!! Tailscale's site gives no date for $v." >&2; return 1; }
    (( $(date +%s) - t < 86400 )) || { echo "$v"; return; }
  done
  echo "!! No Tailscale version is known to have been out for 24 hours." >&2
  return 1
}

step "Packages: upgrade, drop snapd, add Tailscale's repo, install Couchbox"
# A TV box doesn't need manuals, docs or other languages' messages (copyrights stay)
cat > "$R/etc/dpkg/dpkg.cfg.d/90-couchbox-small" <<'X'
path-exclude=/usr/share/doc/*
path-include=/usr/share/doc/*/copyright
path-exclude=/usr/share/man/*
path-exclude=/usr/share/info/*
path-exclude=/usr/share/locale/*
path-include=/usr/share/locale/en*
path-include=/usr/share/locale/locale.alias
X
in_root apt-get -qq update
in_root apt-get -y -qq -o Dpkg::Options::=--force-confold full-upgrade >/dev/null
in_root apt-get -y -qq purge snapd lxd-installer 2>/dev/null || true
rm -rf "$R/var/lib/snapd" "$R/snap" "$R/var/snap"
codename=$(. "$R/etc/os-release" && echo "$VERSION_CODENAME")
tsc=$codename
curl -fsI "https://pkgs.tailscale.com/stable/ubuntu/$tsc.noarmor.gpg" >/dev/null || tsc=resolute
curl -fsSL "https://pkgs.tailscale.com/stable/ubuntu/$tsc.noarmor.gpg" > "$R/usr/share/keyrings/tailscale-archive-keyring.gpg"
curl -fsSL "https://pkgs.tailscale.com/stable/ubuntu/$tsc.tailscale-keyring.list" > "$R/etc/apt/sources.list.d/tailscale.list"
in_root apt-get -qq update
ts=$(day_old_tailscale in_root)
echo "Tailscale $ts"
in_root sh -c 'apt-get install -y -qq --no-install-recommends /tmp/debs/*.deb "$1" openssh-server rpi-eeprom raspi-utils-core >/dev/null' sh "tailscale=$ts"
in_root systemctl disable tailscaled.service ssh.service ssh.socket 2>/dev/null || true
# The boot screen from the first start (the package's postinst leaves it for a real boot, as
# flash-kernel's test boot can't be made in a chroot)
in_root couchbox boot-screen apply --image
# Not needed on a Pi 5 TV box: firmware for other hardware (the Pi's Wi-Fi/Bluetooth firmware
# is in linux-firmware-raspi, plus the Broadcom files it points at in -broadcom-wireless),
# every locale prebuilt, cloud SDKs. Each removal is simulated
# first and skipped if it would take the kernel, Couchbox or Plasma with it.
mapfile -t extra < <(in_root dpkg-query -W -f '${Package}\n' | grep -E '^(linux-firmware($|-)|firmware-sof-signed$|locales-all$|python3-(boto3|botocore|s3transfer)$)' | grep -vxE 'linux-firmware-(raspi|broadcom-wireless)')
for p in "${extra[@]}"; do
  if in_root apt-get -s purge "$p" 2>/dev/null | grep -qE '^Remv (linux-(image|raspi|modules)|couchbox|plasma|kwin|sddm|linux-firmware-raspi|cloud-init)'; then
    echo "keeping $p (needed)"
  else
    in_root apt-get -y -qq purge "$p" >/dev/null 2>&1 && echo "removed $p"
  fi
done
in_root sh -c 'grep -q "^en_US.UTF-8" /etc/locale.gen 2>/dev/null || echo "en_US.UTF-8 UTF-8" >> /etc/locale.gen; locale-gen >/dev/null 2>&1 || true' 
find "$R/usr/share/doc" -mindepth 1 -maxdepth 2 ! -name copyright ! -type d -delete 2>/dev/null || true
rm -rf "$R"/usr/share/man/* "$R"/usr/share/info/*
echo "biggest packages (MB):"
in_root dpkg-query -W -f '${Installed-Size} ${Package}\n' | sort -rn | awk 'NR <= 25 {printf "  %6.0f %s\n", $1/1024, $2}' || true
echo "$VERSION" > "$R/etc/couchbox/image-version"

step "First boot: cloud-init only for Raspberry Pi Imager's settings, no default user"
cat > "$R/etc/cloud/cloud.cfg.d/90-couchbox.cfg" <<'X'
# Couchbox: no default "ubuntu" user (Imager can still add one); NetworkManager renders Wi-Fi.
users: []
X
rm -f "$R/etc/cloud/cloud.cfg.d/99-couchbox-no-network.cfg"
cp "$HERE/couchbox.toml.example" "$R/boot/firmware/couchbox.toml.example"

step "Clean up"
in_root apt-get -y -qq autoremove --purge >/dev/null
in_root apt-get -qq clean
rm -rf "$R"/var/lib/apt/lists/* "$R/tmp/debs" "$R/usr/sbin/policy-rc.d" "$R"/etc/ssh/ssh_host_* "$R"/var/log/*.log "$R/root/.bash_history"
: > "$R/etc/machine-id"; rm -f "$R/var/lib/dbus/machine-id"
ln -sf ../run/systemd/resolve/stub-resolv.conf "$R/etc/resolv.conf"
du -shx "$R" 2>/dev/null | sed "s/^/root filesystem: /" || true

step "Shrink"
for m in boot/firmware dev/pts dev proc sys run; do umount -l "$R/$m"; done
umount "$R"
e2fsck -fy "$ROOTP" >/dev/null || [[ $? -le 1 ]]
resize2fs -M "$ROOTP" >/dev/null
zerofree "$ROOTP"                     # free blocks to zeros, so they compress to nothing
blocks=$(dumpe2fs -h "$ROOTP" 2>/dev/null | awk -F': *' '/^Block count/ {print $2}')
bs=$(dumpe2fs -h "$ROOTP" 2>/dev/null | awk -F': *' '/^Block size/ {print $2}')
start=$(parted -sm "$img" unit B print | awk -F: '$1 == 2 {sub("B", "", $2); print $2}')
end=$(( start + blocks * bs + 64 * 1024 * 1024 ))     # some slack; first boot grows it to the disk
losetup -d "$LOOP"; LOOP=
parted -s "$img" unit B resizepart 2 "$((end - 1))" 2>/dev/null || echo yes | parted ---pretend-input-tty "$img" unit B resizepart 2 "$((end - 1))"
truncate -s "$end" "$img"

step "Compress"
name=couchbox-$VERSION-rpi5.img
mv "$img" "$OUT/$name"
( cd "$OUT" && sha256sum "$name" | awk '{print $1}' > "$name.extract.sha256" && stat -c %s "$name" > "$name.extract.size" )
xz -T0 -9 -f "$OUT/$name"
( cd "$OUT" && sha256sum "$name.xz" > "$name.xz.sha256" )
ls -la "$OUT"
size=$(stat -c %s "$OUT/$name.xz")
(( size < 2000000000 )) || { echo "!! $name.xz is $size bytes: over GitHub's 2 GB release asset limit"; exit 1; }
