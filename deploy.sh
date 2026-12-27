#!/bin/bash
# Build the .deb on the device, install it and start the logger.
# usage: ./deploy.sh user@host   (sudo on the device may ask for a password)
set -euo pipefail
cd "$(dirname "$0")"
host=${1:?usage: ./deploy.sh user@host}
root=$(mktemp -d); trap 'rm -rf "$root"' EXIT
r=$root/sgp30-viewer
install -Dm644 packaging/control "$r/DEBIAN/control"
install -Dm644 -t "$r/usr/lib/sgp30-viewer/sgp30app" sgp30app/*.py
install -Dm644 -t "$r/usr/lib/systemd/user" packaging/sgp30-logger.service
install -Dm755 -t "$r/usr/share/APPLaunch/bin" packaging/sgp30-viewer
install -Dm644 -t "$r/usr/share/APPLaunch/applications" packaging/sgp30.desktop
install -Dm644 -t "$r/usr/share/APPLaunch/share/images" packaging/sgp30.png
chmod -R u=rwX,go=rX "$r"
tar -C "$root" -cz sgp30-viewer | ssh "$host" 'set -e
  rm -rf ~/.cache/sgp30-build; mkdir -p ~/.cache/sgp30-build; cd ~/.cache/sgp30-build
  tar xz; dpkg-deb --root-owner-group -b sgp30-viewer sgp30-viewer.deb'
ssh ${SSH_TTY_OPT--t} "$host" "${SUDO:-sudo} dpkg -i ~/.cache/sgp30-build/sgp30-viewer.deb"
ssh "$host" 'systemctl --user daemon-reload && systemctl --user enable sgp30-logger && systemctl --user restart sgp30-logger'
