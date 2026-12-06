#!/bin/bash
# OpenSSH 10.6 for Ubuntu 26.10 (arm64): Ubuntu 27.04's own openssh source package, rebuilt
# here. 10.6 is the first OpenSSH with the standard post-quantum host and login keys
# (ssh-mldsa44-ed25519), and 26.10 only has 10.5. Every release rebuilds it from 27.04's
# newest source, so Ubuntu's fixes to it arrive with Couchbox updates. Drop this once the
# image is on Ubuntu 27.04.
#   ci/build-openssh.sh OUTDIR
# Run as root in an ubuntu:26.10 container: arm64 builds natively (CI), amd64 cross-builds.
# apt checks the source against Ubuntu's archive signature.
set -euo pipefail
OUT=$(mkdir -p "$1" && cd "$1" && pwd)
SUITE=${OPENSSH_SUITE:-tenacious}   # Ubuntu 27.04
export DEBIAN_FRONTEND=noninteractive
REL=$(. /etc/os-release && echo "$VERSION_CODENAME")
cat > /etc/apt/sources.list.d/openssh-src.sources <<X
Types: deb-src
URIs: http://archive.ubuntu.com/ubuntu/
Suites: $SUITE
Components: main
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
X
cross=() profiles=nocheck,noudeb
if [[ $(dpkg --print-architecture) != arm64 ]]; then
  # amd64 (a developer's machine): the archive's own architecture only, arm64 from ports
  sed -i 's/^\(URIs: .*archive.ubuntu.com.*\)$/\1\nArchitectures: amd64/; s/^\(URIs: .*security.ubuntu.com.*\)$/\1\nArchitectures: amd64/' \
    /etc/apt/sources.list.d/ubuntu.sources
  cat > /etc/apt/sources.list.d/ports.sources <<X
Types: deb
URIs: http://ports.ubuntu.com/ubuntu-ports/
Suites: $REL $REL-updates $REL-security
Components: main universe
Architectures: arm64
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
X
  dpkg --add-architecture arm64
  cross=(-aarm64) profiles=cross,nocheck,noudeb
fi
apt-get update -qq
apt-get install -y -qq --no-install-recommends devscripts equivs dpkg-dev build-essential fakeroot >/dev/null
[[ ${#cross[@]} -eq 0 ]] || apt-get install -y -qq --no-install-recommends crossbuild-essential-arm64 >/dev/null
W=$(mktemp -d) && cd "$W"
apt-get source -qq "openssh/$SUITE" >/dev/null
cd openssh-*/
upstream=$(dpkg-parsechangelog -S Version)
dpkg --compare-versions "$upstream" ge 1:10.6 || { echo "!! $SUITE has openssh $upstream, not 10.6 or later" >&2; exit 1; }
# a missing include that only a cross-build trips over
f=$(find . -name sshd-socket-generator.c | head -1)
[[ -z $f ]] || grep -q "<stdlib.h>" "$f" || sed -i '1i #include <stdlib.h>' "$f"
if [[ ${#cross[@]} -eq 0 ]]; then
  mk-build-deps -i -r -t 'apt-get -y -qq --no-install-recommends' debian/control >/dev/null
else
  DEB_BUILD_PROFILES="cross nocheck" mk-build-deps --host-arch arm64 --build-arch amd64 -i -r \
    -t 'apt-get -y -qq --no-install-recommends' debian/control >/dev/null
  # autoconf can't run test programs when cross-building
  export ac_cv_func_malloc_0_nonnull=yes ac_cv_func_calloc_0_nonnull=yes ac_cv_func_realloc_0_nonnull=yes
fi
DEBEMAIL="couchbox@localhost" DEBFULLNAME="Couchbox" \
  dch --force-distribution -D "$REL" -l "~couchbox" "Rebuilt for Ubuntu $REL by Couchbox (post-quantum keys need 10.6)." </dev/null
DEB_BUILD_OPTIONS="nocheck parallel=$(nproc)" dpkg-buildpackage -us -uc -B -P"$profiles" "${cross[@]}" >"$W/build.log" 2>&1 \
  || { tail -80 "$W/build.log"; exit 1; }
# only what a box has: the client, the server and the files they share
cp ../openssh-client_*_arm64.deb ../openssh-server_*_arm64.deb ../openssh-sftp-server_*_arm64.deb "$OUT/"
ls ../openssh-common_*_arm64.deb >/dev/null 2>&1 && cp ../openssh-common_*_arm64.deb "$OUT/"
ls -1 "$OUT"/openssh-*.deb
